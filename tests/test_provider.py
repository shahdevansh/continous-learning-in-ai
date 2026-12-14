"""Offline tests: no credentials, paid calls, or external network needed."""

import asyncio
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lwim.provider import BudgetExceeded, BudgetLedger, ModelOutputError, NebiusProvider, ProviderError


def response(value="OK", usage=True):
    row = {"id": "test-completion", "model": "test-model", "choices": [
        {"finish_reason": "stop", "message": {"role": "assistant", "content": value}}]}
    if usage:
        row["usage"] = {"prompt_tokens": 100, "completion_tokens": 10}
    return 200, {}, json.dumps(row)


class ProviderTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "configs").mkdir()
        (self.root / "configs/models.json").write_text(json.dumps({"models": {"qwen": {
            "model_id": "test-model", "display_name": "test-model", "verified": True,
            "input_usd_per_million": 1.0, "output_usd_per_million": 2.0}}}))

    def tearDown(self):
        self.temp.cleanup()

    def provider(self, transport, **kwargs):
        return NebiusProvider(project_root=self.root, api_key="sensitive-test-api-key", transport=transport,
                              adaptive_concurrency=False, **kwargs)

    async def test_cache_resume_and_real_repetitions(self):
        calls = []
        def transport(*args):
            calls.append(args)
            return response()
        async with self.provider(transport) as p:
            first = await p.complete([{"role": "user", "content": "Test"}], model="qwen", metadata={"repetition": 1})
            cached = await p.complete([{"role": "user", "content": "Test"}], model="qwen", metadata={"repetition": 1})
            repeat = await p.complete([{"role": "user", "content": "Test"}], model="qwen", metadata={"repetition": 2})
            self.assertEqual(len(calls), 2)
            self.assertTrue(cached["_lwim"]["cached"])
            self.assertEqual(cached["_lwim"]["cost_usd"], 0)
            self.assertEqual(cached["_lwim"]["logical_cost_usd"], first["_lwim"]["cost_usd"])
            self.assertNotEqual(repeat["_lwim"]["cache_key"], first["_lwim"]["cache_key"])
        async with self.provider(transport) as restarted:
            cached = await restarted.complete([{"role": "user", "content": "Test"}], model="qwen", metadata={"repetition": 1})
            self.assertTrue(cached["_lwim"]["cached"])
            self.assertEqual(len(calls), 2)

    async def test_inflight_budget_is_reserved(self):
        called = 0
        def transport(*args):
            nonlocal called
            called += 1
            time.sleep(.05)
            return response()
        async with self.provider(transport, budget_usd=.023, concurrency=10) as p:
            outputs = await asyncio.gather(*(p.complete([{"role": "user", "content": str(i)}], model="qwen")
                                             for i in range(5)), return_exceptions=True)
            self.assertEqual(called, 1)
            self.assertEqual(sum(isinstance(o, BudgetExceeded) for o in outputs), 4)
            self.assertLessEqual(p.stats()["accounted_usd"], .023)

    async def test_run_namespace_isolates_old_cache_but_preserves_within_run_reuse(self):
        calls = []
        def transport(*args):
            calls.append(args)
            return response()
        messages = [{"role": "user", "content": "Test"}]
        async with self.provider(transport, cache_namespace="old-infrastructure-run") as old:
            original = await old.complete(messages, model="qwen", metadata={"repetition": 0})
        async with self.provider(transport, cache_namespace="main-v2") as clean:
            fresh = await clean.complete(messages, model="qwen", metadata={"repetition": 0, "experiment": "e2"})
            reused = await clean.complete(messages, model="qwen", metadata={"repetition": 0, "experiment": "e3"})
            self.assertFalse(fresh["_lwim"]["cached"])
            self.assertTrue(reused["_lwim"]["cached"])
            self.assertNotEqual(original["_lwim"]["cache_key"], fresh["_lwim"]["cache_key"])
            self.assertEqual(len(calls), 2)

    async def test_traced_trials_resume_individually_and_audit_time_before_dispatch(self):
        def transport(method, endpoint, payload):
            if method == "GET":
                item = {"id": "test-model", "pricing": {"prompt": "0.000001", "completion": "0.000002",
                        "request": "0.001"}, "context_length": 200_000}
                return 200, {}, json.dumps({"data": [item]})
            status, headers, body = response()
            return status, headers, json.dumps({**json.loads(body), "system_fingerprint": "backend-1"})

        async with self.provider(transport, trace_stages=True, concurrency=8, max_concurrency=16) as p:
            await p.discover_models(save=False)
            async def trial(case):
                return await p.complete([{"role": "user", "content": "same text"}], model="qwen",
                                        metadata={"cohort": "repair", "case_id": case, "repetition": 0})
            one = await trial("first")
            two = await trial("second")
            resumed = await trial("first")
            self.assertFalse(two["_lwim"]["cached"])
            self.assertTrue(resumed["_lwim"]["cached"])
            self.assertNotEqual(one["_lwim"]["cache_key"], two["_lwim"]["cache_key"])
            self.assertEqual(one["_lwim"]["system_fingerprint"], "backend-1")
            self.assertAlmostEqual(one["_lwim"]["cost_usd"], .00112)
        log = [json.loads(line) for line in (self.root / "results/calls.jsonl").read_text().splitlines()]
        rows = [r for r in log if r["cache_key"] == two["_lwim"]["cache_key"]]
        self.assertEqual([r.get("phase", r["event"]) for r in rows],
                         ["waiting_for_cache_lock", "reading_cache", "waiting_for_concurrency",
                          "waiting_for_rate_admission", "reserving_budget", "request", "response"])
        phases = [r["elapsed_ms"] for r in rows if r["event"] == "phase"]
        self.assertEqual(phases, sorted(phases))
        request = next(r for r in rows if r["event"] == "request")
        self.assertAlmostEqual(request["reservation_usd"], .2 + .016384 + .001)

    async def test_cancel_while_waiting_for_admission_releases_gate_without_dispatch(self):
        async with self.provider(lambda *args: response(), trace_stages=True) as p:
            p.models["qwen"]["per_request_limits"] = {"requests_per_minute": 1}
            p.ledger.rate_reserve("other-trial", "test-model", 1, {"requests_per_minute": 1})
            task = asyncio.create_task(p.complete([], model="qwen"))
            async with asyncio.timeout(3):
                while p.gate.active == 0:
                    await asyncio.sleep(.005)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(p.gate.active, 0)
            self.assertEqual(p.stats()["accounted_usd"], 0)
            rows = [json.loads(s) for s in (self.root / "results/calls.jsonl").read_text().splitlines()]
            self.assertEqual(rows[-1]["phase"], "cancelled")
            self.assertFalse(rows[-1]["dispatched"])

    async def test_worker_timing_excludes_event_loop_callback_delay(self):
        entered = threading.Event()
        def transport(*args):
            entered.set()
            time.sleep(.02)
            return response()
        async with self.provider(transport) as p:
            task = asyncio.create_task(p.complete([{"role": "user", "content": "Test"}], model="qwen"))
            while not entered.is_set():
                await asyncio.sleep(.001)
            # Mimic synchronous work blocking callbacks after network completion.
            time.sleep(.08)
            result = await task
            meta = result["_lwim"]
            self.assertGreater(meta["latency_ms"], meta["network_latency_ms"] + 30)
            self.assertGreater(meta["network_latency_ms"], 10)
            cached = await p.complete([{"role": "user", "content": "Test"}], model="qwen")
            self.assertEqual(cached["_lwim"]["network_latency_ms"], 0)
            self.assertEqual(cached["_lwim"]["logical_network_latency_ms"], meta["network_latency_ms"])

    async def test_429_retries_are_charged_conservatively(self):
        calls = 0
        def transport(*args):
            nonlocal calls
            calls += 1
            if calls == 1:
                return 429, {"Retry-After": "0"}, json.dumps({"error": {"message": "rate limit"}})
            return response()
        async with self.provider(transport) as p:
            out = await p.complete([{"role": "user", "content": "Test"}], model="qwen")
            self.assertEqual(calls, 2)
            self.assertEqual(out["_lwim"]["attempts"], 2)
            self.assertFalse(out["_lwim"]["usage_complete"])
            self.assertEqual(p.stats()["by_status"]["unknown_usage"]["attempts"], 1)

    async def test_usage_totals_include_billed_retry_attempts(self):
        calls = 0
        def transport(*args):
            nonlocal calls
            calls += 1
            if calls == 1:
                return 429, {"Retry-After": "0"}, json.dumps({
                    "error": {"message": "rate limit"},
                    "usage": {"prompt_tokens": 50, "completion_tokens": 3}})
            return response()
        async with self.provider(transport) as p:
            out = await p.complete([{"role": "user", "content": "Test"}], model="qwen")
            self.assertEqual(out["usage"]["prompt_tokens"], 100)
            self.assertEqual(out["_lwim"]["input_tokens"], 150)
            self.assertEqual(out["_lwim"]["output_tokens"], 13)
            self.assertAlmostEqual(out["_lwim"]["cost_usd"], .000176)

    async def test_invalid_envelope_not_retried_and_usage_charged(self):
        calls = 0
        def transport(*args):
            nonlocal calls
            calls += 1
            return 200, {}, json.dumps({"usage": {"prompt_tokens": 100, "completion_tokens": 10}})
        async with self.provider(transport) as p:
            with self.assertRaises(ModelOutputError) as error:
                await p.complete([{"role": "user", "content": "Test"}], model="qwen")
            self.assertEqual(calls, 1)
            self.assertGreater(error.exception.metadata["cost_usd"], 0)
            self.assertEqual(p.stats()["by_status"]["settled"]["attempts"], 1)

    async def test_unexpected_transport_error_keeps_conservative_cost(self):
        def transport(*args):
            raise RuntimeError("adapter failed after possible dispatch")
        async with self.provider(transport) as p:
            with self.assertRaises(ProviderError) as error:
                await p.complete([{"role": "user", "content": "Test"}], model="qwen")
            meta = error.exception.metadata
            self.assertGreater(meta["cost_usd"], 0)
            self.assertEqual(meta["cost_usd"], p.stats()["accounted_usd"])
            self.assertTrue(meta["cost_is_upper_bound"])
            self.assertEqual(len(meta["attempt_ids"]), 1)

    async def test_redaction_in_journal_and_cached_response(self):
        def transport(*args):
            return response("sensitive-test-api-key")
        async with self.provider(transport) as p:
            out = await p.complete([{"role": "user", "content": "Test"}], model="qwen",
                                   metadata={"api_key": "secret", "nested": {"authorization": "Bearer secret"}})
            self.assertEqual(out["choices"][0]["message"]["content"], "[REDACTED]")
            text = (self.root / "results/calls.jsonl").read_text()
            self.assertNotIn("sensitive-test-api-key", text)
            self.assertNotIn("Bearer secret", text)
            self.assertIn("[REDACTED]", text)

    async def test_discovery_is_read_only_and_requires_unambiguous_model(self):
        calls = []
        def transport(method, endpoint, payload):
            calls.append((method, endpoint, payload))
            return 200, {}, json.dumps({"data": [{"id": "test-model", "pricing": {"prompt": "0.0000002", "completion": "0.0000005"}}]})
        async with self.provider(transport) as p:
            found = await p.discover_models()
            self.assertTrue(found["qwen"]["available"])
            self.assertAlmostEqual(p.models["qwen"]["input_usd_per_million"], .2)
            self.assertEqual(calls[0][0], "GET")
            self.assertEqual(p.stats()["accounted_usd"], 0)


class LedgerTest(unittest.TestCase):
    def test_rate_allowance_shared_and_reconciled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "budget.sqlite"
            a, b = BudgetLedger(path), BudgetLedger(path)
            limits = {"requests_per_minute": 10, "tokens_per_minute": 1000}
            self.assertEqual(a.rate_reserve("a", "model", 600, limits, now=100), 0)
            self.assertGreater(b.rate_reserve("b", "model", 600, limits, now=100), 0)
            a.rate_reconcile("a", {"total_tokens": 100})
            self.assertEqual(b.rate_reserve("b", "model", 600, limits, now=100), 0)
            self.assertEqual(a.rate_reserve("c", "other-model", 600, limits, now=100), 0)
            self.assertEqual(a.rate_reserve("d", "model", 600, limits, now=161), 0)

    def test_atomic_reservations_across_instances_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "budget.sqlite"
            a = BudgetLedger(path, 1)
            b = BudgetLedger(path, 1000)
            self.assertEqual(b.cap_usd, 1)
            def reserve(i):
                try:
                    return (a if i % 2 else b).reserve(.3, str(i))
                except BudgetExceeded:
                    return None
            with ThreadPoolExecutor(max_workers=10) as executor:
                result = list(executor.map(reserve, range(10)))
            self.assertEqual(sum(x is not None for x in result), 3)
            self.assertAlmostEqual(BudgetLedger(path).stats()["accounted_usd"], .9)
            a.settle(next(x for x in result if x), None, None)
            self.assertAlmostEqual(a.stats()["accounted_usd"], .9)


if __name__ == "__main__":
    unittest.main()
