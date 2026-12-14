"""Reproducible entry points for the three experimental studies."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("PYDANTIC_DISABLE_PLUGINS", "__all__")
for location in (ROOT / "vendor/eal-bench", ROOT / "vendor/eal-bench/src"):
    if str(location) not in sys.path:
        sys.path.insert(0, str(location))


def emit(value):
    print(json.dumps(value, default=str), flush=True)


def _choices(raw, allowed, option):
    values = [value.strip() for value in raw.split(",")] if raw is not None else list(allowed)
    unknown = set(values) - set(allowed)
    if unknown:
        raise ValueError(f"{option} includes unsupported values {sorted(unknown)}; choose from {', '.join(allowed)}")
    return values


def select_e3_conditions(models, policies):
    """None retains the published default matrix and exact E2 reuse semantics."""
    if models is None and policies is None:
        return None
    available = [("event", "qwen"), ("event", "gptoss"), ("event", "inkling"),
                 ("cascade", "qwen"), ("faithful", "oracle")]
    writers = _choices(models, ("qwen", "gptoss", "inkling", "oracle"), "--models")
    methods = _choices(policies, ("event", "cascade", "faithful"), "--policies")
    # Keep the historical condition list unless the caller positively selects
    # the faithful control by its policy or oracle pseudo-writer.
    if not ((policies is not None and "faithful" in methods) or (models is not None and "oracle" in writers)):
        available = available[:-1]
    selected = [(method, writer) for method, writer in available if method in methods and writer in writers]
    if not selected:
        raise ValueError("E3 filters match no supported writer/policy combination")
    return selected


async def run(args):
    from .provider import NebiusProvider
    from .eal import run_eal, plan_eal
    from .personal import run_personal
    selected_e3 = None
    e1_policy_filter = e3_policy_filter = args.policies
    if args.experiment == "all" and args.policies is not None:
        methods = _choices(args.policies, ("rolling", "typed", "event", "cascade", "faithful"), "--policies")
        e1_policy_filter = ",".join(p for p in methods if p in {"rolling", "typed", "event"})
        e3_policy_filter = ",".join(p for p in methods if p in {"event", "cascade", "faithful"})
        if not e1_policy_filter or (not args.smoke and not e3_policy_filter):
            raise ValueError("--experiment all needs a matching policy for each study; use --experiment e1 or e3")
    if args.experiment in {"all", "e3"} and not args.smoke:
        selected_e3 = select_e3_conditions(args.models, e3_policy_filter)
        if selected_e3 is not None and args.reuse is not None:
            raise ValueError("E3 writer/policy filters request fresh observations and are incompatible with --reuse")
    if args.experiment == "e3" and args.smoke:
        raise ValueError("the development smoke runs E1/E2; use --experiment e3 without --smoke for E3")
    if args.experiment in {"all", "e1"}:
        e1_models = _choices(args.models, ("qwen", "gptoss", "inkling"), "--models")
        e1_policies = _choices(e1_policy_filter, ("rolling", "typed", "event"), "--policies")
    output = args.output or ROOT / "results" / ("smoke" if args.smoke else "primary")
    output.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    async with NebiusProvider(output_dir=output / "provider", concurrency=args.concurrency) as provider:
        await provider.discover_models()
        stop = asyncio.Event()
        async def heartbeat():
            while not stop.is_set():
                emit({"status": "running", "elapsed_seconds": round(time.monotonic()-started), "budget": provider.stats()})
                try:
                    await asyncio.wait_for(stop.wait(), timeout=30)
                except asyncio.TimeoutError:
                    pass
        monitor = asyncio.create_task(heartbeat())
        async def e1():
            cases = args.cases.split(",") if args.cases else (plan_eal()["case_ids"][:1] if args.smoke else None)
            result = await run_eal(provider, output / "e1", case_ids=cases, repetitions=args.repetitions,
                                   repetition_offset=args.repetition_offset,
                                   models=e1_models, policies=e1_policies,
                                   include_one_shot=not (args.smoke or args.no_one_shot))
            emit({"completed": "e1", "decisions": result["recorded_decisions"], "errors": result["job_errors"],
                  "coverage_complete": result["coverage_complete"]})
            return result
        async def personal():
            results = {}
            if args.experiment in {"all", "e2"}:
                results["e2"] = await run_personal(provider, output / "e2", mode="smoke" if args.smoke else "e2",
                                                  repetitions=args.repetitions, repetition_offset=args.repetition_offset, concurrency=args.concurrency)
                emit({"completed": "e2", "decisions": results["e2"]["decision_rows"], "errors": results["e2"]["provider_errors"]})
            if args.experiment in {"all", "e3"} and not args.smoke:
                reuse = args.reuse
                if selected_e3 is None and reuse is None and (output / "e2/manifest.json").exists():
                    reuse = output / "e2"
                cohort = None
                if selected_e3 is not None:
                    cohort = os.environ.get("LWIM_CACHE_NAMESPACE") or (
                        "cli-" + hashlib.sha256(str(output.resolve()).encode()).hexdigest()[:16])
                results["e3"] = await run_personal(provider, output / "e3", mode="e3", reuse_dir=reuse,
                                                  conditions=selected_e3,
                                                  cohort=cohort,
                                                  repetitions=args.repetitions, repetition_offset=args.repetition_offset, concurrency=args.concurrency)
                emit({"completed": "e3", "decisions": results["e3"]["decision_rows"], "errors": results["e3"]["provider_errors"]})
            return results
        try:
            jobs = []
            if args.experiment in {"all", "e1"}:
                jobs.append(e1())
            if args.experiment in {"all", "e2", "e3"}:
                jobs.append(personal())
            outcomes = await asyncio.gather(*jobs, return_exceptions=True)
            report = {"elapsed_seconds": round(time.monotonic()-started), "budget": provider.stats(),
                      "outcomes": [str(x) if isinstance(x, BaseException) else x for x in outcomes]}
            (output / "run_summary.json").write_text(json.dumps(report, indent=2, default=str))
            emit({"status": "complete", "elapsed_seconds": report["elapsed_seconds"], "budget": report["budget"],
                  "output": output, "errors": [str(x) for x in outcomes if isinstance(x, BaseException)]})
            return 1 if any(isinstance(x, BaseException) for x in outcomes) else 0
        finally:
            stop.set()
            await monitor


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("preflight"); p.add_argument("--live", action="store_true")
    sub.add_parser("validate")
    p = sub.add_parser("run")
    p.add_argument("--experiment", choices=["all", "e1", "e2", "e3"], default="all")
    p.add_argument("--resume", action="store_true", help="Existing exact-config observations are always resumed safely")
    p.add_argument("--smoke", action="store_true"); p.add_argument("--output", type=Path)
    p.add_argument("--reuse", type=Path); p.add_argument("--cases")
    p.add_argument("--models", help="Comma-separated writer aliases for E1/E3 (E3 also accepts oracle)")
    p.add_argument("--policies", help="Comma-separated policies for E1/E3: E1 rolling,typed,event; E3 event,cascade,faithful")
    p.add_argument("--no-one-shot", action="store_true")
    p.add_argument("--repetitions", type=int, default=1); p.add_argument("--concurrency", type=int, default=24)
    p.add_argument("--repetition-offset", type=int, default=0)
    p = sub.add_parser("analyze"); p.add_argument("--input", type=Path, default=ROOT / "results/primary")
    p.add_argument("--output", type=Path, default=ROOT / "reports"); p.add_argument("--bootstrap", type=int, default=2000)
    p = sub.add_parser("build-deck"); p.add_argument("--final", action="store_true")
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    if args.command == "run":
        try:
            return asyncio.run(run(args))
        except ValueError as exc:
            parser.error(str(exc))
    if args.command == "preflight":
        from .preflight import preflight
        from .provider import NebiusProvider
        async def check():
            async with NebiusProvider(output_dir=ROOT / "results/preflight") as provider:
                result = await preflight(provider, live=args.live)
                (ROOT / "results/preflight/preflight.json").write_text(json.dumps(result, indent=2))
                emit({"models": result["model_discovery"], "budget": provider.stats()})
        asyncio.run(check()); return 0
    if args.command == "validate":
        environment = {**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTHONPATH": os.pathsep.join(str(p) for p in (ROOT / "src", ROOT / "vendor/eal-bench", ROOT / "vendor/eal-bench/src"))}
        for command in ([sys.executable, "-m", "eal_bench.eval.reference", "--verify"],
                        [sys.executable, "-m", "pytest", "-p", "pytest_asyncio.plugin", "-q"]):
            result = subprocess.run(command, env=environment)
            if result.returncode:
                return result.returncode
        return 0
    if args.command == "analyze":
        from .analysis import analyze
        files = sorted(p for p in args.input.rglob("*.jsonl") if p.name in {"decisions.jsonl", "updates.jsonl", "eal_results.jsonl", "eal_memories.jsonl"})
        logs = sorted(args.input.rglob("calls.jsonl"))
        summary = analyze(files, args.output, ROOT / "figures", n_boot=args.bootstrap, request_logs=logs)
        emit({"counts": summary["counts"], "audit": summary["audit"], "summary": args.output / "summary.json"})
        return 0 if summary["audit"]["passed"] else 2
    if args.command == "build-deck":
        node = shutil.which("node") or str(Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node")
        return subprocess.run([node, "scripts/build_deck.mjs"] + (["--final"] if args.final else [])).returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
