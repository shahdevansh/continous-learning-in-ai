#!/usr/bin/env python3
"""Run the preregistered GPT-OSS E1/E3 matrix using the production preflight."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import random
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYDANTIC_DISABLE_PLUGINS", "__all__")
sys.path[:0] = list(map(str, (ROOT/"src", ROOT/"vendor/eal-bench", ROOT/"vendor/eal-bench/src")))
from lwim.eal import run_eal
from lwim.personal import run_personal
from lwim.provider import NebiusProvider

COHORT = "gptoss_repair_20261213"
SEED = 20261213
REPETITIONS = 3


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze(path, study):
    if path.exists() and json.loads(path.read_text()) != study:
        raise ValueError(f"Refusing to mix contracts in {path.parent}")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(study, indent=2) + "\n")
    tmp.replace(path)


async def run(out):
    gate_path = out / "preflight/gate.json"
    gate = json.loads(gate_path.read_text())
    selected = gate["selected_variants"]
    allowed = ("schema_text", "strict_json")
    if not any(selected.get(e) in allowed for e in ("e1", "e3")):
        raise ValueError("No writer passed the production preflight")
    names = ["src/lwim/" + x + ".py" for x in ("eal", "eal_policies", "langmem_adapter", "personal", "personal_policies", "provider")]
    names += ["data/synthetic/personal_eval.jsonl", "uv.lock", "scripts/run_repair.py"]
    out.mkdir(parents=True, exist_ok=True)
    async with NebiusProvider(output_dir=out/"provider", budget_path=out/"budget.sqlite",
                              budget_usd=100, concurrency=8, max_concurrency=16, trace_stages=True,
                              cache_namespace=COHORT) as provider:
        discovery = await provider.discover_models(save=False)
        if not discovery["gptoss"].get("available"):
            raise ValueError("GPT-OSS could not be resolved")
        model = provider.models["gptoss"]
        lock = dict(cohort=COHORT, repetitions=REPETITIONS, seed=SEED, variants=selected,
                    model_id=model["model_id"], temperature=1.0, max_tokens=8192,
                    input_price=model["input_usd_per_million"], output_price=model["output_usd_per_million"],
                    original_git_revision="df1e62070f00b4a6773477ab2ee2b881882272bd",
                    expected_decisions={"e1":1296 if selected.get("e1") in allowed else 0,
                                        "e3":864 if selected.get("e3") in allowed else 0},
                    gate_sha256=sha(gate_path), input_sha256={n:sha(ROOT/n) for n in names})
        freeze(out/"protocol.json", lock)
        jobs = []
        if selected.get("e1") in allowed:
            jobs.append(("e1",run_eal(provider, out/"e1/combined", models=["gptoss"],
                policies=["rolling","typed","event"], repetitions=REPETITIONS, include_one_shot=False,
                event_variants=["legacy",selected["e1"]], controls=["faithful_text","faithful_typed"],
                cohort=COHORT, schedule_seed=SEED)))
        if selected.get("e3") in allowed:
            for variant, policy, writer in [("legacy","event","gptoss"),(selected["e3"],"event","gptoss"),("faithful","faithful","oracle")]:
                jobs.append(("e3/"+variant,run_personal(provider, out/"e3"/variant, mode="e3",
                    conditions=[(policy,writer)], protocol_variant="legacy" if variant=="faithful" else variant,
                    cohort=COHORT, repetitions=REPETITIONS, concurrency=5)))
        random.Random(SEED).shuffle(jobs)
        started = time.monotonic()
        tasks = [asyncio.create_task(j) for _,j in jobs]
        while any(not t.done() for t in tasks):
            await asyncio.wait([t for t in tasks if not t.done()],timeout=30)
            counts = {str(p.relative_to(out)):sum(1 for _ in p.open()) for p in
                      [*out.glob("e3/*/decisions.jsonl"), *out.glob("e1/*/eal_results.jsonl")]}
            print(json.dumps(dict(elapsed_seconds=round(time.monotonic()-started), counts=counts,
                                  accounted_usd=provider.stats()["accounted_usd"])),flush=True)
        results = {}
        for (name,_), task in zip(jobs,tasks):
            try:
                result = task.result()
                results[name] = {k:result[k] for k in ("decision_rows","recorded_decisions",
                    "provider_errors","provider_error_decisions","job_errors","coverage_complete") if k in result}
            except Exception as exc:
                results[name] = {"failure":f"{type(exc).__name__}: {exc}"}
        summary = dict(conditions=results,ledger=provider.stats(),elapsed_seconds=time.monotonic()-started)
        (out/"completion.json").write_text(json.dumps(summary,indent=2)+"\n")
        print(json.dumps(summary),flush=True)
        recorded=sum(r.get("decision_rows",r.get("recorded_decisions",0)) for r in results.values())
        return int(recorded != 2160 or any(r.get("job_errors") or r.get("failure") for r in results.values()))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=ROOT/"results/repair")
    sys.exit(asyncio.run(run(parser.parse_args().output)))
