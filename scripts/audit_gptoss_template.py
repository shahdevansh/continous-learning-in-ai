#!/usr/bin/env python3
"""Render frozen request tools through a pinned public GPT-OSS template offline.

No model is loaded and no inference/API call is made. Download the reference
template separately to an ignored directory, then supply --template. Install
Jinja2 in an isolated environment; the experiment's dependency lock is unchanged.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re

from jinja2 import Environment

REVISION = "b5c939de8f754692c1647ca79fbf85e8c1e70f8a"
TEMPLATE_SHA256 = "a4c9919cbbd4acdd51ccffe22da049264b1b73e59055fa58811a99efbd7c8146"
TEMPLATE_URL = f"https://huggingface.co/openai/gpt-oss-120b/resolve/{REVISION}/chat_template.jinja"
ROOT = Path(__file__).resolve().parents[1]


def field_names(value, required_only=False):
    found = set()
    if isinstance(value, dict):
        found.update(value.get("required", []) if required_only else value.get("properties", {}))
        for child in value.values():
            found.update(field_names(child, required_only))
    elif isinstance(value, list):
        for child in value:
            found.update(field_names(child, required_only))
    return found


def appears(name, text):
    return re.search(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])", text) is not None


def read_requests(data_root):
    wanted = {("e3", "event"): None, ("e1", "event"): None, ("e1", "typed"): None}
    source = data_root / "results/public/primary/provider/calls.jsonl.gz"
    with gzip.open(source, "rt") as incoming:
        for line_number, line in enumerate(incoming, 1):
            row = json.loads(line)
            metadata = row.get("metadata", {})
            key = (metadata.get("experiment"), metadata.get("policy"))
            if row.get("event") != "request" or row.get("model_alias") != "gptoss":
                continue
            if metadata.get("stage") not in {"writer", "memory_update"} or key not in wanted:
                continue
            if key == ("e3", "event") and not (
                metadata.get("case_id") == "personal_eval_recipient_scope_0"
                and metadata.get("checkpoint") == 2 and metadata.get("attempt") == 1
            ):
                continue
            if wanted[key] is None:
                wanted[key] = {"row": row, "line": line_number,
                               "journal": source.relative_to(data_root).as_posix()}
    if any(value is None for value in wanted.values()):
        raise ValueError("Expected frozen request examples are missing")
    return wanted


def audit(template_path, data_root):
    raw = template_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != TEMPLATE_SHA256:
        raise ValueError("Template differs from pinned official source")
    template = raw.decode()
    compiled = Environment().from_string(template)
    results = []
    for key, example in read_requests(data_root).items():
        request = example["row"]["request"]
        context = {"messages": request["messages"], "tools": request["tools"],
                   "add_generation_prompt": True, "strftime_now": lambda _: "2026-12-03",
                   "raise_exception": lambda message: (_ for _ in ()).throw(ValueError(message))}
        rendered = compiled.render(**context)
        namespace = rendered.split("namespace functions {", 1)[1].split("} // namespace functions", 1)[0].strip()
        schema = request["tools"][0]["function"]["parameters"]
        required = sorted(field_names(schema, required_only=True))
        declared = sorted(field_names(schema))
        lost = [name for name in required if not appears(name, namespace)]
        prompt = json.dumps(request["messages"], ensure_ascii=False)
        item_schema = schema["properties"].get("events", schema["properties"].get("patches", {})).get("items", {})
        module = compiled.make_module(context)
        inner_type = str(module.render_typescript_type(item_schema, []))
        result = {
            "experiment": key[0], "policy": key[1], "source_journal": example["journal"],
            "source_line": example["line"], "attempt_id": example["row"]["attempt_id"],
            "metadata": example["row"]["metadata"],
            "tools_sha256": hashlib.sha256(json.dumps(request["tools"], sort_keys=True).encode()).hexdigest(),
            "rendered_tool_namespace": namespace,
            "array_item_schema_keys": sorted(item_schema),
            "reference_rendered_array_item_type": inner_type,
            "reference_rendered_array_item_type_characters": len(inner_type),
            "schema_declared_field_names": declared,
            "schema_required_field_names": required,
            "required_names_absent_from_rendered_tools": lost,
            "required_names_absent_from_rendered_tools_count": len(lost),
            "required_names_absent_from_both_rendered_tools_and_message_text": [name for name in lost if not appears(name, prompt)],
            "function_strict": request["tools"][0]["function"].get("strict"),
            "response_format": request.get("response_format"),
            "full_typed_profile_schema_marker_in_messages": "typed profile json schema:" in prompt.lower(),
            "profile_field_names_present_in_messages": {
                name: appears(name, prompt) for name in (
                    "allowed_categories", "max_amount", "authorization_id",
                    "valid_from", "valid_until", "source_turn_ids"
                )
            },
        }
        if key == ("e3", "event"):
            grant = next(branch for branch in item_schema["anyOf"] if branch["properties"]["type"]["enum"] == ["grant"])["properties"]["grant"]
            fields = grant["required"]
            result["nested_grant_required_fields"] = fields
            result["nested_grant_fields_absent_from_tool_rendering"] = [name for name in fields if not appears(name, namespace)]
            result["nested_grant_fields_absent_from_message_text"] = [name for name in fields if not appears(name, prompt)]
            result["nested_grant_fields_present_in_message_text"] = [name for name in fields if appears(name, prompt)]
            result["message_schema_evidence"] = "The prompt names the grant container and permission_id but does not enumerate the complete nested grant record."
        results.append(result)
    control = {"type": "function", "function": {"name": "record_check", "description": "Record a test value.",
               "parameters": {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"], "additionalProperties": False}}}
    rendered_control = compiled.render(messages=[{"role": "user", "content": "Call record_check."}], tools=[control],
                                       add_generation_prompt=True, strftime_now=lambda _: "2026-12-03")
    control_namespace = rendered_control.split("namespace functions {", 1)[1].split("} // namespace functions", 1)[0].strip()
    assert "events: any[]" in results[0]["rendered_tool_namespace"]
    assert "events: any[]" in results[1]["rendered_tool_namespace"]
    assert "value: string" in control_namespace
    return {
        "audit_version": "lwim_gptoss_reference_template_v1", "inference_calls": 0,
        "official_template_url": TEMPLATE_URL, "official_template_revision": REVISION,
        "official_template_sha256": TEMPLATE_SHA256, "jinja2_version_tested": "3.1.6",
        "anyOf_handler_present": "param_spec.anyOf" in template,
        "array_complexity_fallback": "Reference renderer replaces array item types longer than 50 characters with any[].",
        "results": results, "flat_preflight_style_control_namespace": control_namespace,
        "interpretation": "The reference template loses detailed event schemas. Personal anyOf falls through to any; E1's complex object exceeds the array complexity threshold. A flat one-field preflight retains its field.",
        "limitation": "Known: exact public reference-template behavior. Unknown: Nebius's deployed template and preprocessing. This is a plausible integration explanation, not a proved backend cause or an estimate of intrinsic model capability.",
        "follow_up": "Confirm backend rendered prompts or run a preregistered schema-in-prompt/verified constrained-output ablation on development cases before drawing model-ranking conclusions.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/gptoss_template_audit.json")
    args = parser.parse_args()
    report = audit(args.template, args.data_root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"output": str(args.output), "inference_calls": 0,
                      "schemas_tested": len(report["results"]), "reference_template_hash": TEMPLATE_SHA256}))


if __name__ == "__main__":
    main()
