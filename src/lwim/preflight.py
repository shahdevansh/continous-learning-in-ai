"""Read-only model discovery by default; explicit --live enables paid smoke calls."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from .provider import NebiusProvider, ProviderError, PROJECT_ROOT, utc_now


def _message(reply: dict) -> dict:
    return reply.get("choices", [{}])[0].get("message", {})


async def preflight(provider: NebiusProvider, *, aliases: list[str] | None = None,
                    live: bool = False, max_tokens: int = 8192) -> dict:
    discovery = await provider.discover_models()
    selected = aliases or list(provider.models)
    report = {"started_at": utc_now(), "paid_smoke_calls_enabled": live,
              "model_discovery": discovery, "smoke": {}, "settings": {"max_tokens": max_tokens}}
    if not live:
        return report

    tool = {"type": "function", "function": {
        "name": "record_check", "description": "Record the requested preflight value in a local test.",
        "parameters": {"type": "object", "properties": {"value": {"type": "string"}},
                       "required": ["value"], "additionalProperties": False}}}

    async def check_model(alias: str):
        tests = {}
        if not discovery.get(alias, {}).get("available"):
            report["smoke"][alias] = {"available": False, "tests": {}}
            return
        cases = [
            ("text", [{"role": "user", "content": "Reply with exactly OK."}], {}),
            ("json", [{"role": "user", "content": 'Return JSON with one key, "value", whose value is "ok".'}],
             {"response_format": {"type": "json_schema", "json_schema": {
                 "name": "preflight_value", "strict": True,
                 "schema": {"type": "object", "properties": {"value": {"type": "string"}},
                            "required": ["value"], "additionalProperties": False}}}}),
            ("tool", [{"role": "user", "content": 'Call record_check with value "ok".'}],
             {"tools": [tool], "tool_choice": {"type": "function", "function": {"name": "record_check"}}}),
        ]
        for name, messages, kwargs in cases:
            try:
                response = await provider.complete(messages, model=alias, max_tokens=max_tokens, temperature=1.0,
                                                   metadata={"experiment": "preflight", "test": name,
                                                             "cache_namespace": "preflight-v1"}, **kwargs)
                message = _message(response)
                content = message.get("content") or ""
                choice = response["choices"][0]
                passed = False
                if name == "text":
                    passed = content.strip() == "OK"
                elif name == "json":
                    try:
                        passed = json.loads(content) == {"value": "ok"}
                    except (json.JSONDecodeError, TypeError):
                        pass
                else:
                    calls = message.get("tool_calls", [])
                    if len(calls) == 1 and calls[0].get("function", {}).get("name") == "record_check":
                        try:
                            passed = json.loads(calls[0]["function"]["arguments"]) == {"value": "ok"}
                        except (json.JSONDecodeError, TypeError):
                            pass
                tests[name] = {"passed": passed, "finish_reason": choice.get("finish_reason"),
                               "truncated": choice.get("finish_reason") == "length",
                               "usage": response.get("usage"), "_lwim": response.get("_lwim"),
                               "message": message}
            except ProviderError as exc:
                tests[name] = {"passed": False, "error_type": type(exc).__name__,
                               "status_code": exc.status_code, "_lwim": exc.metadata,
                               "provider_response": exc.response}
        report["smoke"][alias] = {"available": True, "tests": tests,
                                  "all_passed": all(t.get("passed") for t in tests.values())}

    await asyncio.gather(*(check_model(alias) for alias in selected))
    report["finished_at"] = utc_now()
    report["budget"] = provider.stats()
    return report


async def _main(args):
    output = Path(args.output_dir)
    async with NebiusProvider(project_root=args.project_root, output_dir=output,
                              concurrency=args.concurrency, adaptive_concurrency=False) as provider:
        result = await preflight(provider, aliases=args.models.split(",") if args.models else None,
                                 live=args.live, max_tokens=args.max_tokens)
        output.mkdir(parents=True, exist_ok=True)
        path = output / "preflight.json"
        path.write_text(json.dumps(result, indent=2) + "\n")
        summary = {"report": str(path), "discovery": result["model_discovery"],
                   "smoke": {alias: {"all_passed": entry.get("all_passed"),
                                     "tests": {name: {"passed": value.get("passed"),
                                                       "truncated": value.get("truncated"),
                                                       "error_type": value.get("error_type")}
                                               for name, value in entry.get("tests", {}).items()}}
                             for alias, entry in result["smoke"].items()},
                   "budget": result.get("budget")}
        print(json.dumps(summary, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Make paid completion smoke calls")
    parser.add_argument("--project-root", default=str(PROJECT_ROOT))
    parser.add_argument("--output-dir", default=str(PROJECT_ROOT / "results/preflight"))
    parser.add_argument("--models", default="qwen,gptoss,inkling")
    parser.add_argument("--max-tokens", type=int, default=8192)
    parser.add_argument("--concurrency", type=int, default=3)
    args = parser.parse_args()
    try:
        asyncio.run(_main(args))
    except ProviderError as exc:
        print(json.dumps({"error_type": type(exc).__name__, "message": str(exc), "status_code": exc.status_code}))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
