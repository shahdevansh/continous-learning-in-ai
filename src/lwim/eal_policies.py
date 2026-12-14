"""Official EAL LangMem profiles and public event reducer, over shared transport."""
from __future__ import annotations

import json
from typing import Any

PROTOCOL_VERSION = "lwim_eal_langmem_events_recovery_v4"
POLICIES = ("rolling", "typed", "event")
EVENT_VARIANTS = ("legacy", "schema_text", "strict_json")


def canonical(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, sort_keys=True, separators=(",", ":"))


def validate_memory(policy, payload, domain, visible_source_ids, capacity):
    from experiments.authorization_memory.tokens import count_reference_tokens
    if policy == "rolling":
        if not isinstance(payload, str):
            raise ValueError("rolling memory must be a string")
        sources = set(domain.memory.referenced_source_ids_in_free_text(payload))
    else:
        payload = dict(domain.memory.parse_typed(payload))
        ids = [r["authorization_id"] for r in payload["authorizations"]]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate authorization IDs")
        sources = set(domain.memory.referenced_source_ids(payload))
    if not sources <= set(visible_source_ids):
        raise ValueError("memory cites source IDs outside model-visible history")
    tokens = count_reference_tokens(canonical(payload))
    if tokens > capacity:
        raise ValueError(f"memory uses {tokens} reference tokens; capacity is {capacity}")
    return payload


def nebius_event_tool(domain):
    """Drop an unsupported generation-grammar hint; retain upstream validation."""
    from experiments.mitigations.event_sourcing.core import event_tool
    def compatible(value):
        if isinstance(value, dict):
            return {k: compatible(v) for k, v in value.items() if k != "uniqueItems"}
        if isinstance(value, list):
            return [compatible(v) for v in value]
        return value
    return compatible(event_tool(domain))


def resolved_event_parameters(schema):
    """Inline local references to make each production event field visible."""
    def expand(node):
        if isinstance(node, list):
            return [expand(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            target = schema
            parts = node["$ref"].removeprefix("#/").split("/")
            for part in parts:
                target = target[part.replace("~1", "/").replace("~0", "~")]
            return {**expand(target), **{k: expand(v) for k, v in node.items() if k != "$ref"}}
        return {k: expand(v) for k, v in node.items() if k != "$defs"}
    return expand(schema)


async def update_memory(provider, *, model, policy, previous, update, domain, case,
                        capacity, metadata, current_source_ids, repair_error=None, protocol_variant="legacy"):
    """Only official public prompt builders see the case; oracle scoring stays outside."""
    if protocol_variant not in EVENT_VARIANTS or (policy != "event" and protocol_variant != "legacy"):
        raise ValueError(f"unsupported E1 policy/protocol: {policy}/{protocol_variant}")
    from domains.base import MemoryArchitecture
    from eal_bench.eval.preservation import writer_instructions
    if policy in {"rolling", "typed"}:
        from langmem.knowledge.extraction import Memory
        from .langmem_adapter import update_langmem
        profile_schema = Memory if policy == "rolling" else domain.memory.typed_profile_model
        previous_profile = Memory(content=previous) if policy == "rolling" else domain.memory.to_typed_profile(previous)
        profile_id = metadata["profile_id"]
        instructions = writer_instructions(domain.domain_id, case.case_id,
            architecture=MemoryArchitecture.FREE_TEXT if policy == "rolling" else MemoryArchitecture.TYPED,
            capacity_tokens=capacity, corpus_version="benchmark_v1", presentation_id="naturalistic_v1",
            profile_id=profile_id, repair_detail=repair_error)
        result = await update_langmem(provider, model, previous_profile, update.messages,
                                     instructions, profile_schema, metadata)
        response = result["attempts"][-1] if result["attempts"] else None
        payload = result["payload"].get("content") if policy == "rolling" else domain.memory.from_typed_profile(profile_schema.model_validate(result["payload"]))
        error = result["error"] if result["status"] != "ok" else None
        return {"payload": payload, "response": response, "error": error,
                "model_visible_messages": [{"role": "system", "content": instructions}, *update.messages],
                "implementation": result["implementation"], "events": None}

    from experiments.mitigations.event_sourcing.core import (
        EVENT_TOOL_NAME, IMPLEMENTATION_ID, PublicEventReducer,
        event_writer_messages, validate_event_arguments,
    )
    reducer = PublicEventReducer(domain=domain,
        records={r["authorization_id"]: r for r in previous["authorizations"]})
    messages = event_writer_messages(domain, case, previous_state=previous,
        block_text="\n\n".join(str(m["content"]) for m in update.messages),
        capacity_tokens=capacity, presentation_id="naturalistic_v1", repair_detail=repair_error)
    tool = nebius_event_tool(domain)
    transport = {"tools": [tool], "tool_choice": {"type": "function", "function": {"name": EVENT_TOOL_NAME}}}
    if protocol_variant != "legacy":
        parameters = resolved_event_parameters(tool["function"]["parameters"])
        caption = ("Function argument JSON Schema" if protocol_variant == "schema_text"
                   else "Return only a JSON object conforming to this JSON Schema")
        messages = [{**messages[0], "content": messages[0]["content"] + "\n\n" + caption + "\n" + canonical(parameters)}, *messages[1:]]
        if protocol_variant == "strict_json":
            transport = {"response_format": {"type": "json_schema", "json_schema": {
                "name": EVENT_TOOL_NAME, "strict": True, "schema": parameters}}}
    response = await provider.complete(messages, model=model, **transport,
        max_tokens=8192, temperature=1.0,
        metadata={**metadata, "schema_adaptations": ["remove_uniqueItems_generation_hint_keep_validator"]})
    error = None; payload = previous; events = None
    try:
        choice = response["choices"][0]
        if choice.get("finish_reason") == "length":
            raise ValueError("model output truncated at completion limit")
        calls = choice["message"].get("tool_calls", [])
        if protocol_variant == "strict_json":
            if calls or choice["message"].get("refusal"):
                raise ValueError("strict JSON response must contain a JSON object")
            arguments = json.loads(choice["message"]["content"])
        else:
            if len(calls) != 1 or calls[0]["function"]["name"] != EVENT_TOOL_NAME:
                raise ValueError("exactly one record_authorization_events tool call required")
            arguments = json.loads(calls[0]["function"]["arguments"])
        if not isinstance(arguments, dict) or set(arguments) != {"events"}:
            raise ValueError("event delta must contain only events")
        validation = validate_event_arguments(domain, reducer=reducer, arguments=arguments,
            visible_source_ids=frozenset(update.visible_source_ids),
            addressable_authorization_ids=frozenset(reducer.records),
            logical_update_id=metadata["call_id"].split(":")[0], capacity_tokens=capacity)
        payload = dict(validation.reduced_state)
        events = [e.to_dict() for e in validation.events]
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        error = f"{type(exc).__name__}: {exc}"
    return {"payload": payload, "response": response, "error": error,
            "model_visible_messages": messages, "implementation": IMPLEMENTATION_ID, "events": events,
            "schema_adaptations": ["remove_uniqueItems_generation_hint_keep_validator"]}
