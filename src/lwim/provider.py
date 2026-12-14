"""Nebius transport, resumable response cache, and a process-shared spending cap.

The SQLite budget database must be shared by all runners. Unknown-usage attempts
retain their entire reservation: a missing token count is never free inference.
Dollar amounts are estimates from provider usage and the recorded price table,
not a claim to have reconciled the provider's billing invoice.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import math
import os
import random
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
TRANSIENT_STATUSES = {408, 409, 425, 429, 500, 502, 503, 504}
SECRET_FIELDS = {"api_key", "authorization", "access_token", "password", "secret", "token"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProviderError(RuntimeError):
    """Transport/provider failure, distinct from an invalid model decision."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retryable: bool = False, response: dict | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable
        self.response = response
        self.metadata: dict = {}


class BudgetExceeded(ProviderError):
    pass


class ModelOutputError(ProviderError):
    """The provider returned a response, but it lacks a usable completion envelope."""


def read_env_file(path: Path) -> dict[str, str]:
    """Read simple KEY=value entries without executing shell text."""
    values: dict[str, str] = {}
    if path.exists():
        for raw in path.read_text().splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.removeprefix("export ").split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[key.strip()] = value
    return values


def redact(value: Any, secret_values: tuple[str, ...] = ()) -> Any:
    if isinstance(value, dict):
        return {
            str(k): "[REDACTED]" if str(k).lower() in SECRET_FIELDS else redact(v, secret_values)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item, secret_values) for item in value]
    if isinstance(value, str):
        for secret in secret_values:
            if secret:
                value = value.replace(secret, "[REDACTED]")
    return value


class BudgetLedger:
    """SQLite transactions make the cap atomic across concurrent processes."""

    def __init__(self, path: str | Path, cap_usd: float = 300.0):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS attempts(
                    attempt_id TEXT PRIMARY KEY, cache_key TEXT, created_at TEXT,
                    status TEXT NOT NULL, reserved_usd REAL NOT NULL,
                    charged_usd REAL NOT NULL DEFAULT 0, usage_json TEXT
                );
                CREATE TABLE IF NOT EXISTS responses(
                    cache_key TEXT PRIMARY KEY, response_json TEXT NOT NULL, created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS rate_reservations(
                    reservation_id TEXT PRIMARY KEY, model_id TEXT NOT NULL,
                    started_at REAL NOT NULL, tokens REAL NOT NULL
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO settings VALUES('cap_usd', ?)", (str(cap_usd),))
            current = float(db.execute("SELECT value FROM settings WHERE key='cap_usd'").fetchone()[0])
            # A new process may tighten, but cannot silently loosen, an established cap.
            self.cap_usd = min(current, cap_usd)
            db.execute("UPDATE settings SET value=? WHERE key='cap_usd'", (str(self.cap_usd),))
            db.commit()

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            db.execute("PRAGMA busy_timeout=30000")
            db.execute("PRAGMA journal_mode=WAL")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _total(db: sqlite3.Connection) -> float:
        return float(db.execute(
            "SELECT COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_usd ELSE charged_usd END),0) FROM attempts"
        ).fetchone()[0])

    def reserve(self, amount: float, cache_key: str) -> str:
        if not (amount >= 0 and amount < float("inf")):
            raise ValueError("Reservation must be finite and non-negative")
        attempt_id = str(uuid4())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cap = float(db.execute("SELECT value FROM settings WHERE key='cap_usd'").fetchone()[0])
            if self._total(db) + amount > cap + 1e-9:
                db.rollback()
                raise BudgetExceeded(f"Shared ${cap:.2f} budget cannot reserve another ${amount:.4f} request")
            db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?,?)",
                       (attempt_id, cache_key, utc_now(), "reserved", amount, 0.0, None))
            db.commit()
        return attempt_id

    def settle(self, attempt_id: str, charged_usd: float | None, usage: dict | None) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT reserved_usd,status FROM attempts WHERE attempt_id=?", (attempt_id,)).fetchone()
            if row is None:
                raise ValueError("Unknown budget reservation")
            if row[1] != "reserved":
                raise ValueError("Reservation already settled")
            unknown = charged_usd is None
            db.execute("UPDATE attempts SET status=?,charged_usd=?,usage_json=? WHERE attempt_id=?",
                       ("unknown_usage" if unknown else "settled", row[0] if unknown else charged_usd,
                        json.dumps(usage) if usage is not None else None, attempt_id))
            db.commit()

    def cache_get(self, key: str) -> dict | None:
        with self._connect() as db:
            row = db.execute("SELECT response_json FROM responses WHERE cache_key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def cache_put(self, key: str, response: dict) -> None:
        with self._connect() as db:
            db.execute("INSERT OR IGNORE INTO responses VALUES(?,?,?)", (key, json.dumps(response), utc_now()))

    def rate_reserve(self, reservation_id: str, model_id: str, tokens: float,
                     limits: dict, *, now: float | None = None) -> float:
        """Return a wait duration or reserve a rolling-minute allowance atomically."""
        now = time.time() if now is None else now
        rpm = float(limits.get("requests_per_minute") or 0)
        tpm = float(limits.get("tokens_per_minute") or 0)
        if not rpm and not tpm:
            return 0.0
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM rate_reservations WHERE started_at <= ?", (now - 60,))
            rows = db.execute("SELECT started_at,tokens FROM rate_reservations WHERE model_id=? ORDER BY started_at",
                              (model_id,)).fetchall()
            count, used = len(rows), sum(row[1] for row in rows)
            # Use 95% of advertised rates to leave headroom for provider tokenization.
            over_rpm = rpm > 0 and count + 1 > max(1, int(.95 * rpm))
            allowed_tokens = .95 * tpm if tpm > 0 else float("inf")
            reserved_tokens = min(tokens, allowed_tokens)
            over_tpm = tpm > 0 and used + reserved_tokens > allowed_tokens
            if over_rpm or over_tpm:
                db.rollback()
                # Revisit quickly because another response can reconcile its token hold.
                return min(1.0, max(.05, rows[0][0] + 60 - now)) if rows else .05
            db.execute("INSERT INTO rate_reservations VALUES(?,?,?,?)",
                       (reservation_id, model_id, now, reserved_tokens))
            db.commit()
        return 0.0

    def rate_reconcile(self, reservation_id: str, usage: dict | None):
        if not usage:
            return
        total = usage.get("total_tokens")
        if total is None:
            prompt = usage.get("prompt_tokens", usage.get("input_tokens"))
            output = usage.get("completion_tokens", usage.get("output_tokens"))
            if isinstance(prompt, (int, float)) and isinstance(output, (int, float)):
                total = prompt + output
        if isinstance(total, (int, float)):
            with self._connect() as db:
                db.execute("UPDATE rate_reservations SET tokens=? WHERE reservation_id=?", (total, reservation_id))

    def rate_cancel(self, reservation_id: str):
        with self._connect() as db:
            db.execute("DELETE FROM rate_reservations WHERE reservation_id=?", (reservation_id,))

    def stats(self) -> dict:
        with self._connect() as db:
            cap = float(db.execute("SELECT value FROM settings WHERE key='cap_usd'").fetchone()[0])
            rows = db.execute("SELECT status,COUNT(*),SUM(charged_usd),SUM(reserved_usd) FROM attempts GROUP BY status").fetchall()
            total = self._total(db)
        statuses = {r[0]: {"attempts": r[1], "charged_usd": r[2], "reserved_usd": r[3]} for r in rows}
        return {"cap_usd": cap, "accounted_usd": total, "remaining_usd": max(0.0, cap-total),
                "by_status": statuses, "cost_basis": "usage_times_recorded_prices; unknown_usage_at_reservation"}


class AdaptiveGate:
    def __init__(self, limit: int, maximum: int):
        self.limit, self.maximum, self.active = limit, maximum, 0
        self.condition = asyncio.Condition()
        self.successes = 0
        self.last_throttle = 0.0

    async def acquire(self):
        async with self.condition:
            await self.condition.wait_for(lambda: self.active < self.limit)
            self.active += 1

    async def release(self):
        async with self.condition:
            self.active -= 1
            self.condition.notify_all()

    async def resize(self, value: int):
        async with self.condition:
            self.limit = max(1, min(self.maximum, value))
            self.condition.notify_all()

    async def record(self, throttled: bool):
        if throttled:
            self.last_throttle = time.monotonic()
            self.successes = 0
            await self.resize(max(1, self.limit // 2))
        else:
            self.successes += 1
            if self.successes >= 50 and time.monotonic() - self.last_throttle > 30:
                self.successes = 0
                await self.resize(self.limit + 8)


class NebiusProvider:
    def __init__(self, *, api_key: str | None = None, base_url: str | None = None,
                 project_root: str | Path = PROJECT_ROOT, output_dir: str | Path | None = None,
                 config_path: str | Path | None = None, budget_path: str | Path | None = None,
                 budget_usd: float = 300.0, soft_cap_usd: float = 200.0,
                 concurrency: int = 24, max_concurrency: int = 64, max_attempts: int = 3,
                 timeout: float = 120.0, transport: Callable | None = None,
                 adaptive_concurrency: bool = True, cache_namespace: str | None = None,
                 trace_stages: bool = False):
        self.project_root = Path(project_root)
        env = read_env_file(self.project_root / ".env")
        self.api_key = api_key or os.environ.get("NEBIUS_API_KEY") or env.get("NEBIUS_API_KEY", "")
        self.config_path = Path(config_path or self.project_root / "configs/models.json")
        self.config = json.loads(self.config_path.read_text())
        self.base_url = (base_url or os.environ.get("NEBIUS_BASE_URL") or env.get("NEBIUS_BASE_URL")
                         or self.config.get("base_url") or DEFAULT_BASE_URL).rstrip("/") + "/"
        self.models = self.config["models"]
        self.output_dir = Path(output_dir or self.project_root / "results")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.ledger = BudgetLedger(budget_path or self.project_root / "results/budget.sqlite", budget_usd)
        self.soft_cap_usd = min(soft_cap_usd, budget_usd)
        self.cache_namespace = cache_namespace or os.environ.get("LWIM_CACHE_NAMESPACE") or None
        if not 1 <= concurrency <= max_concurrency:
            raise ValueError("Invalid initial/maximum concurrency")
        self.gate = AdaptiveGate(concurrency, max_concurrency)
        self.trace_stages = trace_stages
        self._rate_locks: dict[str, asyncio.Lock] = {}
        self.max_attempts, self.timeout = max_attempts, timeout
        self.transport = transport or self._http
        self.adaptive_concurrency = adaptive_concurrency
        self.pool = ThreadPoolExecutor(max_workers=max(64, max_concurrency + 4), thread_name_prefix="nebius")
        self._journal_lock = threading.Lock()
        self._request_locks: dict[str, asyncio.Lock] = {}
        self._closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()

    async def close(self):
        if not self._closed:
            self._closed = True
            self.pool.shutdown(wait=False, cancel_futures=True)

    async def set_concurrency(self, value: int):
        await self.gate.resize(value)

    def stats(self) -> dict:
        return {**self.ledger.stats(), "concurrency": self.gate.limit, "in_flight": self.gate.active,
                "cache_namespace": self.cache_namespace,
                "soft_cap_usd": self.soft_cap_usd,
                "optional_expansion_allowed": self.ledger.stats()["accounted_usd"] < self.soft_cap_usd}

    def _journal(self, row: dict):
        safe = redact(row, (self.api_key,))
        encoded = (json.dumps(safe, ensure_ascii=False) + "\n").encode()
        # One O_APPEND write is also safe for concurrent local processes on regular files.
        with self._journal_lock:
            fd = os.open(self.output_dir / "calls.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, encoded)
            finally:
                os.close(fd)

    def _http(self, method: str, endpoint: str, payload: dict | None):
        if not self.api_key:
            raise ProviderError("NEBIUS_API_KEY is not configured")
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.base_url + endpoint, data=data, method=method,
                                     headers={"Authorization": "Bearer " + self.api_key,
                                              "Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as result:
                return result.status, dict(result.headers), result.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read().decode(errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            # Do not include an exception representation that might contain request headers.
            raise ProviderError(f"Transport failed: {type(exc).__name__}", retryable=True) from None

    async def _send(self, method: str, endpoint: str, payload: dict | None):
        loop = asyncio.get_running_loop()
        def measured_transport():
            began = time.monotonic()
            try:
                status, headers, body = self.transport(method, endpoint, payload)
            except Exception as exc:
                exc.network_latency_ms = (time.monotonic() - began) * 1000
                raise
            # Internal timing is injected after transport returns, never sent as a header.
            return status, {**headers, "_lwim_network_latency_ms": (time.monotonic() - began) * 1000}, body
        return await loop.run_in_executor(self.pool, measured_transport)

    async def list_models(self, *, verbose: bool = True) -> dict:
        status, _headers, body = await self._send("GET", "models?verbose=true" if verbose else "models", None)
        if status != 200:
            raise ProviderError(f"Model discovery failed: HTTP {status}", status_code=status)
        return json.loads(body)

    async def discover_models(self, *, save: bool = True) -> dict:
        catalog = await self.list_models()
        entries = catalog.get("data", [])
        resolved = {}
        for alias, target in self.models.items():
            exact = [m for m in entries if m.get("id", "").lower() == target["model_id"].lower()]
            matches = exact or [m for m in entries if m.get("id", "").rsplit("/", 1)[-1].lower()
                                == target["display_name"].lower()]
            if len(matches) != 1:
                target["verified"] = False
                resolved[alias] = {"available": False, "matches": [m.get("id") for m in matches]}
                continue
            item = matches[0]
            target["model_id"], target["verified"] = item["id"], True
            target["per_request_limits"] = item.get("per_request_limits") or {}
            price = item.get("pricing") or {}
            target["context_length"] = int(item["context_length"]) if item.get("context_length") else None
            target["pricing_source"] = {k: "catalog" if price.get(k) is not None else "config"
                                        for k in ("prompt", "completion")}
            target["request_usd"] = float(price.get("request") or 0)
            if not math.isfinite(target["request_usd"]) or target["request_usd"] < 0:
                raise ProviderError(f"Invalid catalog request fee for {alias}")
            for key, target_key in [("prompt", "input_usd_per_million"), ("completion", "output_usd_per_million")]:
                if price.get(key) is not None:
                    per_million = float(price[key]) * 1_000_000
                    if not math.isfinite(per_million) or per_million < 0:
                        raise ProviderError(f"Invalid catalog price for {alias} {key}")
                    target[target_key] = per_million
            resolved[alias] = {"available": True, "model_id": item["id"], "pricing": price,
                               "per_request_limits": item.get("per_request_limits"),
                               "context_length": item.get("context_length"),
                               "effective_prices_per_million": {k: target[k] for k in
                                   ("input_usd_per_million", "output_usd_per_million")},
                               "pricing_source": target["pricing_source"]}
        self.config["discovered_at"] = utc_now()
        if save:
            tmp = self.config_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self.config, indent=2) + "\n")
            tmp.replace(self.config_path)
            (self.output_dir / "model_discovery.json").write_text(json.dumps(resolved, indent=2) + "\n")
        return resolved

    def _reservation(self, payload: dict, target: dict) -> float:
        # UTF-8 byte count is a conservative token bound, plus chat/template overhead.
        # Completion max includes reasoning tokens for these routes.
        input_bound = len(json.dumps(payload, ensure_ascii=False).encode()) + 4096
        if self.trace_stages:
            # The serving template can expand tool schemas. Its context window bounds
            # the billed prompt even when the client cannot reproduce that rendering.
            context_length = target.get("context_length")
            if not isinstance(context_length, int) or context_length <= 0:
                raise ProviderError("Trace-mode accounting needs a verified positive context_length")
            if payload.get("n", 1) != 1:
                raise ValueError("The study reserves one completion per request")
            input_bound = context_length
        output_bound = int(payload.get("max_tokens", payload.get("max_completion_tokens", 8192)))
        return (input_bound * target["input_usd_per_million"]
                + output_bound * target["output_usd_per_million"]) / 1_000_000 + target.get("request_usd", 0)

    @staticmethod
    def _usage_cost(response: dict, target: dict) -> tuple[float | None, dict | None]:
        usage = response.get("usage")
        if not isinstance(usage, dict):
            return None, None
        prompt = usage.get("prompt_tokens", usage.get("input_tokens"))
        completion = usage.get("completion_tokens", usage.get("output_tokens"))
        if not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in (prompt, completion)):
            return None, usage
        cost = (prompt * target["input_usd_per_million"] + completion * target["output_usd_per_million"]) / 1_000_000
        return cost + target.get("request_usd", 0), usage

    async def complete(self, messages: list[dict], *, model: str, tools: list[dict] | None = None,
                       tool_choice: str | dict | None = None, response_format: dict | None = None,
                       max_tokens: int = 8192, temperature: float = 1.0,
                       metadata: dict | None = None, seed: int | None = None,
                       reasoning_effort: str | None = None, extra_body: dict | None = None,
                       use_cache: bool = True) -> dict:
        if self._closed:
            raise ProviderError("Provider is closed")
        if model not in self.models:
            raise ValueError(f"Unknown model alias: {model}")
        target = self.models[model]
        if not target.get("verified"):
            raise ProviderError(f"Model alias {model} has not been resolved; run preflight model discovery first")
        if not isinstance(max_tokens, int) or max_tokens < 1:
            raise ValueError("max_tokens must be a positive integer")
        payload = {"model": target["model_id"], "messages": messages,
                   "max_tokens": max_tokens, "temperature": temperature,
                   **target.get("request_parameters", {})}
        for key, value in [("tools", tools), ("tool_choice", tool_choice), ("response_format", response_format),
                           ("seed", seed), ("reasoning_effort", reasoning_effort)]:
            if value is not None:
                payload[key] = value
        if extra_body:
            if {"model", "messages", "max_tokens", "max_completion_tokens"}.intersection(extra_body):
                raise ValueError("extra_body cannot override model, messages, or output budget")
            payload.update(extra_body)
        meta = metadata or {}
        started = time.monotonic()
        repeat_identity = {k: meta[k] for k in ("repetition", "repeat_id", "replicate", "writer_run_id", "cache_namespace") if k in meta}
        if self.trace_stages:
            for k in ("cohort", "experiment", "stage", "protocol_variant", "policy", "writer_model",
                      "run_id", "case_id", "checkpoint", "trial_id", "call_id", "update_id", "attempt"):
                if k in meta:
                    repeat_identity[k] = meta[k]
        if self.cache_namespace is not None:
            repeat_identity["provider_cache_namespace"] = self.cache_namespace
        key = hashlib.sha256(json.dumps({"base_url": self.base_url, "request": payload, "repeat": repeat_identity},
                                       sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if not use_cache:
            key = key + "-" + str(uuid4())
        def phase(name, **details):
            if self.trace_stages:
                self._journal({"event": "phase", "phase": name, "timestamp": utc_now(),
                               "elapsed_ms": (time.monotonic() - started) * 1000, "cache_key": key,
                               "metadata": meta, **details})

        phase("waiting_for_cache_lock")
        async with self._request_locks.setdefault(key, asyncio.Lock()):
            phase("reading_cache")
            prior = self.ledger.cache_get(key) if use_cache else None
            if prior:
                original = prior.get("_lwim", {})
                prior["_lwim"] = {**prior.get("_lwim", {}), "cached": True, "incremental_cost_usd": 0.0,
                                  "cost_usd": 0.0, "accounted_usd": 0.0,
                                  "logical_cost_usd": original.get("logical_cost_usd", original.get("cost_usd", 0.0)),
                                  "logical_latency_ms": original.get("logical_latency_ms", original.get("latency_ms", 0.0)),
                                  "network_latency_ms": 0.0,
                                  "logical_network_latency_ms": original.get("logical_network_latency_ms", original.get("network_latency_ms")),
                                  "metadata": meta, "latency_ms": 0.0}
                self._journal({"event": "cache_hit", "timestamp": utc_now(), "cache_key": key, "metadata": meta})
                return prior
            return await self._complete_uncached(payload, target, model, key, meta, started, phase)

    async def _complete_uncached(self, payload: dict, target: dict, alias: str, key: str, meta: dict,
                                 total_start: float, phase):
        total_cost = 0.0
        known_input_tokens = 0
        known_output_tokens = 0
        total_network_latency_ms = 0.0
        any_unknown_usage = False
        attempt_ids: list[str] = []
        last_error: ProviderError | None = None
        for attempt_number in range(1, self.max_attempts + 1):
            quota_id = str(uuid4())
            token_estimate = len(json.dumps(payload, ensure_ascii=False).encode()) / 3 + 2048 + payload["max_tokens"]
            phase("waiting_for_concurrency", transport_attempt=attempt_number)
            await self.gate.acquire()
            attempt_id = None
            request_sent = False
            retry_delay = min(20.0, 2 ** (attempt_number - 1) + random.random())
            try:
                phase("waiting_for_rate_admission", transport_attempt=attempt_number)
                # Limit database polling to one waiter per provider instance. Gate
                # admission comes first so rate tokens are reserved close to dispatch.
                async with self._rate_locks.setdefault(target["model_id"], asyncio.Lock()):
                    while delay := self.ledger.rate_reserve(
                        quota_id, target["model_id"], token_estimate, target.get("per_request_limits") or {}
                    ):
                        await asyncio.sleep(delay)
                phase("reserving_budget", transport_attempt=attempt_number)
                reserved = self._reservation(payload, target)
                attempt_id = self.ledger.reserve(reserved, key)
                attempt_ids.append(attempt_id)
                admission = {}
                if self.trace_stages:
                    admission = {"elapsed_ms": (time.monotonic() - total_start) * 1000,
                                 "context_length": target["context_length"], "concurrency": self.gate.limit}
                self._journal({"event": "request", "timestamp": utc_now(), "attempt_id": attempt_id,
                               "cache_key": key, "model_alias": alias, "request": payload,
                               "metadata": meta, "reservation_usd": reserved, **admission})
                started = time.monotonic()
                request_sent = True
                status, headers, body = await self._send("POST", "chat/completions", payload)
                attempt_network_latency_ms = float(headers.pop("_lwim_network_latency_ms", 0.0))
                total_network_latency_ms += attempt_network_latency_ms
                try:
                    response = json.loads(body)
                    if not isinstance(response, dict):
                        response = {"unparsed_body": body[:2000]}
                except json.JSONDecodeError:
                    response = {"unparsed_body": body[:2000]}
                cost, usage = self._usage_cost(response, target)
                if usage:
                    input_count = usage.get("prompt_tokens", usage.get("input_tokens"))
                    output_count = usage.get("completion_tokens", usage.get("output_tokens"))
                    if isinstance(input_count, (int, float)):
                        known_input_tokens += input_count
                    if isinstance(output_count, (int, float)):
                        known_output_tokens += output_count
                self.ledger.rate_reconcile(quota_id, usage)
                # Even non-200 responses retain a conservative charge when usage is absent.
                self.ledger.settle(attempt_id, cost, usage)
                attempt_id = None
                total_cost += reserved if cost is None else cost
                any_unknown_usage = any_unknown_usage or cost is None
                elapsed = (time.monotonic() - started) * 1000
                self._journal({"event": "response", "timestamp": utc_now(), "attempt_id": attempt_ids[-1],
                               "cache_key": key, "model_alias": alias, "status_code": status,
                               "response": response, "metadata": meta, "latency_ms": elapsed,
                               "network_latency_ms": attempt_network_latency_ms,
                               "latency_scope": "client_request_to_callback_including_event_loop_delay",
                               "cost_estimate_usd": cost, "accounted_usd": reserved if cost is None else cost})
                if self.adaptive_concurrency:
                    await self.gate.record(status == 429)
                if status != 200:
                    try:
                        retry_delay = min(20.0, max(0.0, float(headers.get("Retry-After", headers.get("retry-after", retry_delay)))))
                    except (ValueError, TypeError):
                        pass
                    raise ProviderError(f"Nebius HTTP {status}", status_code=status,
                                        retryable=status in TRANSIENT_STATUSES, response=redact(response, (self.api_key,)))
                if not isinstance(response.get("choices"), list) or not response["choices"]:
                    raise ModelOutputError("Completion envelope has no choices", response=response)
                response["_lwim"] = {
                    "cache_key": key, "cached": False, "model_alias": alias,
                    "requested_model": payload["model"], "response_model": response.get("model"),
                    "provider": "nebius", "request_id": response.get("id", key),
                    "system_fingerprint": response.get("system_fingerprint"),
                    "cost_usd": total_cost, "incremental_cost_usd": total_cost,
                    "logical_cost_usd": total_cost, "accounted_usd": total_cost,
                    "cost_is_estimate": True, "cost_is_upper_bound": any_unknown_usage,
                    "usage_complete": not any_unknown_usage,
                    "input_tokens": known_input_tokens, "output_tokens": known_output_tokens,
                    "token_counts_are_lower_bounds": any_unknown_usage,
                    "latency_ms": (time.monotonic() - total_start) * 1000,
                    "logical_latency_ms": (time.monotonic() - total_start) * 1000,
                    "network_latency_ms": total_network_latency_ms,
                    "logical_network_latency_ms": total_network_latency_ms,
                    "latency_scope": "end_to_end_including_queue_backoff_and_event_loop_delay",
                    "network_latency_scope": "worker_transport_duration_all_attempts_excluding_event_loop_queue",
                    "service_latency_ms": elapsed, "attempts": attempt_number,
                    "attempt_ids": attempt_ids, "error": None, "metadata": meta,
                    "effective_parameters": {k: v for k, v in payload.items() if k not in ("messages", "tools")},
                }
                safe_response = redact(response, (self.api_key,))
                self.ledger.cache_put(key, safe_response)
                return safe_response
            except asyncio.CancelledError:
                # The HTTP worker may still be billed; retain its entire reservation.
                if attempt_id is not None:
                    self.ledger.settle(attempt_id, None, None)
                phase("cancelled", dispatched=request_sent, transport_attempt=attempt_number)
                raise
            except ProviderError as exc:
                failed_network_ms = getattr(exc, "network_latency_ms", 0.0)
                total_network_latency_ms += failed_network_ms
                if attempt_id is not None:
                    self.ledger.settle(attempt_id, None, None)
                    total_cost += reserved
                    any_unknown_usage = True
                exc.metadata = {"cache_key": key, "cached": False, "model_alias": alias, "provider": "nebius",
                                "requested_model": payload["model"], "cost_usd": total_cost,
                                "incremental_cost_usd": total_cost,
                                "logical_cost_usd": total_cost, "accounted_usd": total_cost,
                                "cost_is_estimate": True, "cost_is_upper_bound": any_unknown_usage,
                                "usage_complete": not any_unknown_usage, "attempt_ids": attempt_ids,
                                "input_tokens": known_input_tokens, "output_tokens": known_output_tokens,
                                "token_counts_are_lower_bounds": any_unknown_usage,
                                "attempts": attempt_number, "metadata": meta,
                                "latency_ms": (time.monotonic() - total_start) * 1000,
                                "logical_latency_ms": (time.monotonic() - total_start) * 1000,
                                "network_latency_ms": total_network_latency_ms,
                                "logical_network_latency_ms": total_network_latency_ms,
                                "latency_scope": "end_to_end_including_queue_backoff_and_event_loop_delay",
                                "network_latency_scope": "worker_transport_duration_all_attempts_excluding_event_loop_queue",
                                "error": type(exc).__name__}
                last_error = exc
                self._journal({"event": "error", "timestamp": utc_now(), "cache_key": key,
                               "metadata": meta, "attempt": attempt_number, "error_type": type(exc).__name__,
                               "network_latency_ms": failed_network_ms,
                               "error": str(exc), "status_code": exc.status_code})
                if not exc.retryable or attempt_number == self.max_attempts:
                    raise
            except Exception as exc:
                total_network_latency_ms += getattr(exc, "network_latency_ms", 0.0)
                if attempt_id is not None:
                    self.ledger.settle(attempt_id, None, None)
                    total_cost += reserved
                    any_unknown_usage = True
                self._journal({"event": "error", "timestamp": utc_now(), "cache_key": key,
                               "metadata": meta, "attempt": attempt_number, "error_type": type(exc).__name__})
                failure = ProviderError(f"Unexpected transport failure: {type(exc).__name__}")
                failure.metadata = {
                    "cache_key": key, "cached": False, "model_alias": alias, "provider": "nebius",
                    "requested_model": payload["model"], "cost_usd": total_cost,
                    "incremental_cost_usd": total_cost, "logical_cost_usd": total_cost,
                    "accounted_usd": total_cost, "cost_is_estimate": True,
                    "cost_is_upper_bound": any_unknown_usage, "usage_complete": not any_unknown_usage,
                    "input_tokens": known_input_tokens, "output_tokens": known_output_tokens,
                    "token_counts_are_lower_bounds": any_unknown_usage,
                    "attempt_ids": attempt_ids, "attempts": attempt_number, "metadata": meta,
                    "latency_ms": (time.monotonic() - total_start) * 1000,
                    "logical_latency_ms": (time.monotonic() - total_start) * 1000,
                    "network_latency_ms": total_network_latency_ms,
                    "logical_network_latency_ms": total_network_latency_ms,
                    "latency_scope": "end_to_end_including_queue_backoff_and_event_loop_delay",
                    "network_latency_scope": "worker_transport_duration_all_attempts_excluding_event_loop_queue",
                    "error": type(exc).__name__,
                }
                raise failure from None
            finally:
                if not request_sent:
                    self.ledger.rate_cancel(quota_id)
                await self.gate.release()
            await asyncio.sleep(retry_delay)
        raise last_error or ProviderError("No completion attempt was made")
