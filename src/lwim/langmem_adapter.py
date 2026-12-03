"""Actual LangMem profile updates over the shared, budgeted Nebius transport.

LangMem 0.0.30 and pinned EAL validation/session normalization are reused, not
reimplemented. This adapter changes transport, not profile extraction semantics.
One logical invocation is one model call; the caller owns the two-attempt repair
policy and the memory-capacity/source-reference checks.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, convert_to_openai_messages
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_openai.chat_models.base import _convert_dict_to_message
from langmem import create_memory_manager
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, ConfigDict, Field

IMPLEMENTATION_ID = "langmem_0.0.30_eal_profile_nebius_adapter_v1"
DEFAULT_INVOCATION_TIMEOUT_SECONDS = 600.0


class LangMemInvocationTimeout(TimeoutError):
    """Harness deadline, distinct from model rejection or provider HTTP failure."""

    def __init__(self, *, timeout_seconds: float, chat: Any):
        super().__init__(
            f"LangMem harness invocation exceeded {timeout_seconds:g}s wall time; "
            f"provider_calls_started={chat.calls_started}, responses_received={len(chat.responses)}"
        )
        self.response = chat.responses[-1] if chat.responses else None
        self.metadata = {
            "failure_origin": "harness_invocation_timeout",
            "invocation_timeout_seconds": timeout_seconds,
            "provider_calls_started": chat.calls_started,
            "responses_received": len(chat.responses),
        }


class BudgetedNebiusChatModel(BaseChatModel):
    """Async-only LangChain model; every inner call traverses NebiusProvider."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    provider: Any = Field(exclude=True)
    model_alias: str
    request_metadata: dict[str, Any] = Field(default_factory=dict)
    completion_limit: int = 8192
    sampling_temperature: float = 1.0
    responses: list[dict[str, Any]] = Field(default_factory=list, exclude=True)
    call_limit: int = 1
    calls_started: int = 0
    terminal_error: Any = Field(default=None, exclude=True)
    error_event: Any = Field(default_factory=asyncio.Event, exclude=True)

    @property
    def _llm_type(self) -> str:
        return "budgeted-nebius-langmem"

    @property
    def _identifying_params(self) -> Mapping[str, Any]:
        return {"model_alias": self.model_alias, "implementation": IMPLEMENTATION_ID}

    def bind_tools(self, tools: Sequence[Any], *, tool_choice: Any = None, **kwargs: Any):
        formatted = [convert_to_openai_tool(tool) for tool in tools]
        if tool_choice == "any":
            tool_choice = "required"
        elif isinstance(tool_choice, str) and tool_choice not in {"auto", "none", "required"}:
            tool_choice = {"type": "function", "function": {"name": tool_choice}}
        return self.bind(tools=formatted, tool_choice=tool_choice, **kwargs)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        raise NotImplementedError("Use ainvoke: shared Nebius transport is asynchronous")

    async def _agenerate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs):
        if self.calls_started >= self.call_limit:
            raise ValueError("LangMem exceeded its single-call structural-attempt allowance")
        if stop:
            raise ValueError("Stop sequences are not part of the frozen LangMem protocol")
        supported = {"tools", "tool_choice", "response_format", "parallel_tool_calls", "strict"}
        unknown = set(kwargs) - supported
        if unknown:
            raise ValueError(f"Unsupported LangMem model arguments: {sorted(unknown)}")
        extra = {}
        if "parallel_tool_calls" in kwargs:
            extra["parallel_tool_calls"] = kwargs["parallel_tool_calls"]
        request = dict(
            model=self.model_alias,
            tools=kwargs.get("tools"),
            tool_choice=kwargs.get("tool_choice"),
            response_format=kwargs.get("response_format"),
            max_tokens=self.completion_limit,
            temperature=self.sampling_temperature,
            metadata={**self.request_metadata, "memory_implementation": IMPLEMENTATION_ID,
                      "langmem_inner_call": len(self.responses) + 1},
        )
        if extra:
            request["extra_body"] = extra
        self.calls_started += 1
        try:
            raw = await self.provider.complete(convert_to_openai_messages(messages), **request)
        except Exception as error:
            self.terminal_error = error
            self.error_event.set()
            raise
        self.responses.append(raw)
        choices = raw.get("choices", [])
        if not choices:
            raise ValueError("Provider response lacks a choice")
        choice = choices[0]
        message = _convert_dict_to_message(choice["message"])
        message.response_metadata.update({"model_name": raw.get("model"),
                                          "finish_reason": choice.get("finish_reason")})
        return ChatResult(generations=[ChatGeneration(message=message)],
                          llm_output={"token_usage": raw.get("usage", {}),
                                      "model_name": raw.get("model")})


async def update_langmem(provider: Any, model: str, previous_payload: BaseModel | Mapping[str, Any],
                         visible_messages: Sequence[Mapping[str, Any]], instructions: str,
                         profile_schema: type[BaseModel], metadata: Mapping[str, Any],
                         max_tokens: int = 8192,
                         invocation_timeout_seconds: float = DEFAULT_INVOCATION_TIMEOUT_SECONDS) -> dict[str, Any]:
    """Return a validated profile dictionary, or an explicit invalid update.

    `previous_payload` must match `profile_schema`; the caller maps a domain state
    to/from its official typed profile. Use langmem.knowledge.extraction.Memory
    with its `content` field for the prose condition. Only visible messages and
    this previous profile enter the updater; no case/oracle object is accepted.
    Provider and budget errors propagate to the experiment runner.
    """
    from experiments.authorization_memory.langmem_writer import (
        _install_deterministic_session_id, _validate_underlying_call,
        _bounded_manager_invoke, _PermanentProviderRouteError,
    )

    if not 0 < invocation_timeout_seconds <= 900:
        raise ValueError("LangMem invocation timeout must be in (0, 900] seconds")
    previous = (previous_payload if isinstance(previous_payload, profile_schema)
                else profile_schema.model_validate(previous_payload))
    identity = json.dumps(dict(metadata), sort_keys=True, default=str)
    profile_id = str(metadata.get("profile_id") or "profile-" + str(uuid.uuid5(uuid.NAMESPACE_OID, identity)))
    session_id = str(uuid.uuid5(uuid.NAMESPACE_URL, identity))
    chat = BudgetedNebiusChatModel(provider=provider, model_alias=model,
                                  request_metadata=dict(metadata), completion_limit=max_tokens, cache=False)
    manager = create_memory_manager(
        chat, schemas=[profile_schema], instructions=instructions,
        enable_inserts=False, enable_updates=True, enable_deletes=False,
    )
    _install_deterministic_session_id(manager, session_id)
    result: dict[str, Any] = {
        "payload": previous.model_dump(mode="json"), "response_model": None,
        "attempts": chat.responses, "status": "invalid", "error": None,
        "implementation": IMPLEMENTATION_ID, "profile_id": profile_id,
        "invocation_timeout_seconds": invocation_timeout_seconds,
    }
    async def wait_for_provider_error():
        await chat.error_event.wait()
        return chat.terminal_error

    try:
        updated = await _bounded_manager_invoke(
            manager,
            {"messages": list(visible_messages), "existing": [(profile_id, previous)], "max_steps": 1},
            config={"metadata": dict(metadata), "configurable": {"max_attempts": 1}},
            timeout_seconds=invocation_timeout_seconds, permanent_error_waiter=wait_for_provider_error,
        )
        if len(updated) != 1 or updated[0].id != profile_id:
            raise ValueError("LangMem must return exactly the same single profile")
        if not isinstance(updated[0].content, profile_schema):
            raise ValueError("LangMem returned the wrong profile schema")
        if len(chat.responses) != 1:
            raise ValueError("Expected exactly one underlying LangMem model call")
        raw = chat.responses[0]
        ai_message = _convert_dict_to_message(raw["choices"][0]["message"])
        # Reuse the pinned benchmark's strict PatchDoc/round-trip validation.
        callback = SimpleNamespace(records_by_run_id={"inner": {
            "response": {"tool_calls": ai_message.tool_calls}, "error": None,
        }})
        _validate_underlying_call(
            callback, {"run_ids": ["inner"]}, profile_id=profile_id,
            existing_profile=previous, returned_profile=updated[0].content,
        )
        result.update(payload=updated[0].content.model_dump(mode="json"), status="ok")
    except _PermanentProviderRouteError:
        raise chat.terminal_error
    except TimeoutError as error:
        raise LangMemInvocationTimeout(timeout_seconds=invocation_timeout_seconds, chat=chat) from error
    except (ValueError, TypeError, KeyError, IndexError, GraphRecursionError) as error:
        result["error"] = f"{type(error).__name__}: {error}"
    finally:
        result["attempts"] = list(chat.responses)
        result["response_model"] = chat.responses[-1].get("model") if chat.responses else None
    return result
