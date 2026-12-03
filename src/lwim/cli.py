"""Reproducible entry points for the three experimental studies."""
from __future__ import annotations

import argparse
import asyncio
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


async def run(args):
    from .provider import NebiusProvider
    from .eal import run_eal, plan_eal
    from .personal import run_personal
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
                                   models=args.models.split(","), policies=args.policies.split(","),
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
                reuse = args.reuse or (output / "e2" if (output / "e2/manifest.json").exists() else None)
                results["e3"] = await run_personal(provider, output / "e3", mode="e3", reuse_dir=reuse,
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
    p.add_argument("--models", default="qwen,gptoss,inkling"); p.add_argument("--policies", default="rolling,typed,event")
    p.add_argument("--no-one-shot", action="store_true")
    p.add_argument("--repetitions", type=int, default=1); p.add_argument("--concurrency", type=int, default=24)
    p.add_argument("--repetition-offset", type=int, default=0)
    p = sub.add_parser("analyze"); p.add_argument("--input", type=Path, default=ROOT / "results/primary")
    p.add_argument("--output", type=Path, default=ROOT / "reports"); p.add_argument("--bootstrap", type=int, default=2000)
    p = sub.add_parser("build-deck"); p.add_argument("--final", action="store_true")
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    if args.command == "run":
        return asyncio.run(run(args))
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
