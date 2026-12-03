"""Exercise real LangMem/Trustcall with a deterministic, non-network provider."""
import asyncio
import json

import pytest
from langmem.knowledge.extraction import Memory
from pydantic import BaseModel

from lwim.langmem_adapter import update_langmem, LangMemInvocationTimeout
from lwim.provider import BudgetExceeded


class FakeProvider:
    def __init__(self, patches=None, *, no_tool=False, error=None):
        self.requests = []
        self.patches = patches if patches is not None else [
            {"op": "replace", "path": "/content", "value": "Ask before external invitations."}
        ]
        self.no_tool = no_tool
        self.error = error

    async def complete(self, messages, **kwargs):
        self.requests.append((messages, kwargs))
        if self.error:
            raise self.error
        message = {"role": "assistant", "content": ""}
        if not self.no_tool:
            message["tool_calls"] = [{"id": "call_1", "type": "function", "function": {
                "name": "PatchDoc", "arguments": json.dumps({
                    "json_doc_id": "profile-test", "planned_edits": "Preserve permission restriction.",
                    "patches": self.patches,
                })}}]
        return {"model": "qwen-deployed-id", "choices": [{"message": message,
                "finish_reason": "tool_calls" if not self.no_tool else "stop"}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 20},
                "_lwim": {"cost_usd": .0001, "latency_ms": 5}}


async def call(provider, previous=None, schema=Memory):
    return await update_langmem(
        provider, "qwen", previous or Memory(content=""),
        [{"role": "user", "content": "turn-1: Ask before external invitations."}],
        "Maintain the existing profile; preserve restrictions.", schema,
        {"profile_id": "profile-test", "case_id": "dev-test", "stage": "memory", "repetition": 0},
    )


@pytest.mark.asyncio
async def test_real_langmem_updates_single_prose_profile_through_shared_provider():
    provider = FakeProvider()
    result = await call(provider)
    assert result["status"] == "ok", result["error"]
    assert result["payload"] == {"content": "Ask before external invitations."}
    assert len(provider.requests) == len(result["attempts"]) == 1
    messages, request = provider.requests[0]
    assert request["model"] == "qwen"
    assert request["metadata"]["repetition"] == 0
    assert any(tool["function"]["name"] == "PatchDoc" for tool in request["tools"])
    assert "turn-1" in json.dumps(messages)
    assert "gold" not in json.dumps(messages)


@pytest.mark.asyncio
async def test_typed_profile_and_stable_session_payload():
    class Profile(BaseModel):
        permits_external: bool = True
    provider = FakeProvider([{"op": "replace", "path": "/permits_external", "value": False}])
    first = await call(provider, Profile(), Profile)
    second = await call(provider, Profile(), Profile)
    assert first["status"] == second["status"] == "ok"
    assert first["payload"] == {"permits_external": False}
    assert provider.requests[0][0] == provider.requests[1][0]


@pytest.mark.asyncio
async def test_missing_patch_is_invalid_instead_of_silent_success():
    provider = FakeProvider(no_tool=True)
    result = await call(provider)
    assert result["status"] == "invalid"
    assert result["payload"] == {"content": ""}
    assert len(provider.requests) == 1


@pytest.mark.asyncio
async def test_budget_errors_propagate_without_fallback_transport():
    provider = FakeProvider(error=BudgetExceeded("test cap"))
    with pytest.raises(BudgetExceeded):
        await call(provider)
    assert len(provider.requests) == 1


@pytest.mark.asyncio
async def test_invalid_patch_cannot_trigger_extra_provider_calls():
    provider = FakeProvider([{"op": "replace", "path": "/missing", "value": "invalid"}])
    result = await call(provider)
    assert result["status"] == "invalid"
    assert result["payload"] == {"content": ""}
    assert len(provider.requests) == 1


@pytest.mark.asyncio
async def test_harness_timeout_is_finite_explicit_and_does_not_retry_provider():
    class SlowProvider(FakeProvider):
        async def complete(self, messages, **kwargs):
            self.requests.append((messages, kwargs))
            await asyncio.sleep(60)
    provider = SlowProvider()
    with pytest.raises(LangMemInvocationTimeout) as captured:
        await update_langmem(
            provider, "qwen", Memory(content=""),
            [{"role": "user", "content": "Visible history only."}],
            "Maintain the profile.", Memory, {"profile_id": "profile-test"},
            invocation_timeout_seconds=0.05,
        )
    assert len(provider.requests) == 1
    assert captured.value.metadata["failure_origin"] == "harness_invocation_timeout"
    assert captured.value.metadata["responses_received"] == 0


@pytest.mark.asyncio
async def test_long_or_unbounded_invocation_deadline_is_rejected():
    provider = FakeProvider()
    with pytest.raises(ValueError, match="timeout"):
        await update_langmem(provider, "qwen", Memory(content=""), [], "", Memory, {},
                             invocation_timeout_seconds=float("inf"))
    assert not provider.requests
