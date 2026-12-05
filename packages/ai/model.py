"""模型调用层：各家厂商的后端适配器（ModelBackend 及其实现）+ 统一门面 ModelClient。

两者永远一起改——加一个 provider 就是"写一个 backend + 在 create_model_backend 里登记"，
所以放同一个文件，调用方只需要认识 ModelClient。
"""

import asyncio
import inspect
import json
import os
import random
import time
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, AsyncIterator, Iterator, TypeVar

from anthropic import APIConnectionError as AnthropicConnectionError, AsyncAnthropic
from dotenv import load_dotenv
from openai import APIConnectionError as OpenAIConnectionError, AsyncOpenAI

from core.errors import ModelError, SettingsError
from core.protocol import Completion, DEFAULT_THINKING_BUDGETS, StreamSummary, ThinkingLevel, ToolCompletion, ToolInvocation

from .providers import get_provider_preset

# reasoning_effort（旧扁平机制）的三个字面量档位和 thinking_level 七档之间的等价映射：
# 既用于从构造期的 reasoning_effort 折算出一个初始 thinking_level（向后兼容），也用于把
# thinking_level 降维映射回 OpenAI 兼容后端只认识的三个字符串（绝不发送新字符串给供应商）。
_REASONING_EFFORT_TO_THINKING_LEVEL: dict[str, ThinkingLevel] = {"low": "low", "high": "high", "max": "max"}
_THINKING_LEVEL_TO_REASONING_EFFORT: dict[ThinkingLevel, str] = {
    "minimal": "low", "low": "low",
    "medium": "high", "high": "high",
    "xhigh": "max", "max": "max",
}

DEFAULT_TIMEOUT_SECONDS = 60

T = TypeVar("T")

# 可重试的瞬时错误：两家 SDK 的连接/超时错误（APITimeoutError 是 APIConnectionError 的子类），
# 以及任何带 status_code 且为 429 / 5xx 的错误。4xx（除 429）是请求本身有问题，重试无意义。
_RETRYABLE_EXCEPTIONS = (OpenAIConnectionError, AnthropicConnectionError, asyncio.TimeoutError)


def _is_retryable(error: BaseException) -> bool:
    if isinstance(error, _RETRYABLE_EXCEPTIONS):
        return True
    status = getattr(error, "status_code", None)
    return isinstance(status, int) and (status == 429 or status >= 500)

# 任何构造 ModelClient 的脚本都经过这个模块，所以在这里统一加载一次 .env 里的模型配置，而不是
# 指望每个脚本自己记得 --env-file/load_dotenv。已存在于进程环境里的变量优先级更高（override
# 默认 False），跟 .env.example 里说的"shell 环境优先"保持一致；.env 不存在时静默跳过。
load_dotenv(Path(__file__).resolve().parents[2] / ".env")


class ModelBackend(ABC):
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None,
        timeout: int,
        model_name: str,
        default_headers: dict[str, str] | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.timeout = timeout
        self.model_name = model_name
        self.default_headers = dict(default_headers or {})
        self.last_stream_summary: StreamSummary | None = None

    @abstractmethod
    async def acomplete(self, messages: list[dict], **kwargs: Any) -> Completion: ...

    @abstractmethod
    async def astream(self, messages: list[dict], **kwargs: Any) -> AsyncIterator[str]: ...

    @abstractmethod
    async def acomplete_with_tools(self, messages: list[dict], tools: list[dict], **kwargs: Any) -> ToolCompletion: ...

    @abstractmethod
    async def astream_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        *,
        on_text_delta: Callable[[str], Awaitable[None]] | None = None,
        on_reasoning_delta: Callable[[str], Awaitable[None]] | None = None,
        **kwargs: Any,
    ) -> ToolCompletion: ...

    async def aclose(self) -> None:
        """释放后端持有的网络客户端；默认无操作，具体后端按需覆盖。"""
        return None


class FakeModelBackend(ModelBackend):
    def __init__(
        self,
        *,
        api_key: str = "mock",
        base_url: str | None = None,
        timeout: int = 60,
        model_name: str = "mock-model",
        response: Completion | None = None,
        responder: Callable[[list[dict]], Completion] | None = None,
        default_headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            model_name=model_name,
            default_headers=default_headers,
        )
        self._response = response
        self._responder = responder

    def _resolve_response(self, messages: list[dict]) -> Completion:
        if self._responder is not None:
            return self._responder(messages)
        if self._response is not None:
            return self._response
        return Completion(text="", model_id=self.model_name)

    async def acomplete(self, messages: list[dict], **kwargs: Any) -> Completion:
        return self._resolve_response(messages)

    async def astream(self, messages: list[dict], **kwargs: Any) -> AsyncIterator[str]:
        response = self._resolve_response(messages)
        for char in response.text:
            yield char
        self.last_stream_summary = StreamSummary(
            model_id=response.model_id,
            token_usage=response.token_usage,
            duration_ms=response.duration_ms,
            thinking_trace=response.thinking_trace,
            finish_reason=response.finish_reason,
        )

    async def acomplete_with_tools(self, messages: list[dict], tools: list[dict], **kwargs: Any) -> ToolCompletion:
        response = self._resolve_response(messages)
        return ToolCompletion(
            text=response.text,
            requested_tools=[],
            model_id=response.model_id,
            token_usage=response.token_usage,
            duration_ms=response.duration_ms,
            finish_reason=response.finish_reason,
        )

    async def astream_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        *,
        on_text_delta: Callable[[str], Awaitable[None]] | None = None,
        on_reasoning_delta: Callable[[str], Awaitable[None]] | None = None,
        **kwargs: Any,
    ) -> ToolCompletion:
        response = self._resolve_response(messages)
        if on_text_delta is not None:
            for char in response.text:
                await on_text_delta(char)
        return ToolCompletion(
            text=response.text,
            requested_tools=[],
            model_id=response.model_id,
            token_usage=response.token_usage,
            duration_ms=response.duration_ms,
            finish_reason=response.finish_reason,
        )


class OpenAICompatibleBackend(ModelBackend):
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None,
        timeout: int,
        model_name: str,
        supports_stream_usage: bool | None = None,
        default_headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            model_name=model_name,
            default_headers=default_headers,
        )
        client_kwargs: dict[str, Any] = {"api_key": api_key, "timeout": timeout}
        if base_url is not None:
            client_kwargs["base_url"] = base_url
        if default_headers:
            client_kwargs["default_headers"] = dict(default_headers)
        self._client = AsyncOpenAI(**client_kwargs)
        # 是否随流式请求发送 stream_options={include_usage}。None（默认）= 不知道，用现状的反应
        # 式学习（先试、首次被拒后置 False 不再重试）；声明了 True/False 时直接采用，首次请求就
        # 生效，不需要试探（User Story 3）。
        self._stream_usage_enabled = True if supports_stream_usage is None else supports_stream_usage

    @staticmethod
    def _extract_usage(usage: Any) -> dict[str, int]:
        if usage is None:
            return {}
        return {
            "prompt_tokens": usage.prompt_tokens,
            "completion_tokens": usage.completion_tokens,
            "total_tokens": usage.total_tokens,
        }

    async def acomplete(self, messages: list[dict], **kwargs: Any) -> Completion:
        start = time.monotonic()
        response = await self._client.chat.completions.create(model=self.model_name, messages=messages, **kwargs)
        duration_ms = int((time.monotonic() - start) * 1000)
        choice = response.choices[0]
        return Completion(
            text=choice.message.content or "",
            model_id=self.model_name,
            token_usage=self._extract_usage(response.usage),
            duration_ms=duration_ms,
            thinking_trace=getattr(choice.message, "reasoning_content", None),
            finish_reason=getattr(choice, "finish_reason", None),
        )

    async def _create_stream(self, **params: Any) -> Any:
        """开启流式请求。优先带上 stream_options 以取回 usage；供应商不支持时（请求构造即
        报错）自动降级重试一次，并记住不再重试。"""
        if self._stream_usage_enabled:
            try:
                return await self._client.chat.completions.create(
                    stream=True, stream_options={"include_usage": True}, **params
                )
            except Exception:
                self._stream_usage_enabled = False
        return await self._client.chat.completions.create(stream=True, **params)

    async def astream(self, messages: list[dict], **kwargs: Any) -> AsyncIterator[str]:
        start = time.monotonic()
        stream = await self._create_stream(model=self.model_name, messages=messages, **kwargs)
        usage: dict[str, int] = {}
        finish_reason: str | None = None
        async for chunk in stream:
            # usage 只在开启 include_usage 后的终帧出现，且该帧 choices 为空——必须先读 usage
            # 再跳过空 choices，否则永远拿不到用量（进而让 token 预算在流式下失效）。
            chunk_usage = getattr(chunk, "usage", None)
            if chunk_usage is not None:
                usage = self._extract_usage(chunk_usage)
            if not getattr(chunk, "choices", None):
                continue
            choice = chunk.choices[0]
            content = getattr(choice.delta, "content", None)
            if content:
                yield content
            if getattr(choice, "finish_reason", None):
                finish_reason = choice.finish_reason
        self.last_stream_summary = StreamSummary(
            model_id=self.model_name,
            token_usage=usage,
            duration_ms=int((time.monotonic() - start) * 1000),
            finish_reason=finish_reason,
        )

    async def acomplete_with_tools(
        self, messages: list[dict], tools: list[dict], *, tool_choice: str | dict = "auto", **kwargs: Any
    ) -> ToolCompletion:
        start = time.monotonic()
        response = await self._client.chat.completions.create(
            model=self.model_name, messages=messages, tools=tools, tool_choice=tool_choice, **kwargs
        )
        duration_ms = int((time.monotonic() - start) * 1000)
        choice = response.choices[0]
        requested_tools = [
            ToolInvocation(call_id=call.id, tool_name=call.function.name, arguments_json=call.function.arguments)
            for call in (choice.message.tool_calls or [])
        ]
        return ToolCompletion(
            text=choice.message.content,
            requested_tools=requested_tools,
            model_id=self.model_name,
            token_usage=self._extract_usage(response.usage),
            duration_ms=duration_ms,
            finish_reason=getattr(choice, "finish_reason", None),
        )

    async def astream_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        *,
        tool_choice: str | dict = "auto",
        on_text_delta: Callable[[str], Awaitable[None]] | None = None,
        on_reasoning_delta: Callable[[str], Awaitable[None]] | None = None,
        **kwargs: Any,
    ) -> ToolCompletion:
        # 逐 chunk 累积文本增量和按 index 分片的 tool_call 增量（OpenAI 流式协议里，一次 tool_call
        # 的 name/arguments 会拆成多个 delta 陆续吐出，要按 index 拼回一个完整调用）。开启
        # stream_options 取回 usage；供应商不支持时由 _create_stream 自动降级重试。
        start = time.monotonic()
        stream = await self._create_stream(
            model=self.model_name, messages=messages, tools=tools, tool_choice=tool_choice, **kwargs
        )
        text_parts: list[str] = []
        pending_calls: dict[int, dict[str, str | None]] = {}
        usage: dict[str, int] = {}
        finish_reason: str | None = None
        async for chunk in stream:
            chunk_usage = getattr(chunk, "usage", None)
            if chunk_usage is not None:
                usage = self._extract_usage(chunk_usage)
            if not getattr(chunk, "choices", None):
                continue
            choice = chunk.choices[0]
            delta = choice.delta
            if getattr(choice, "finish_reason", None):
                finish_reason = choice.finish_reason
            # 推理模型（kimi-k3 等）先吐 reasoning_content 增量再吐正文——单独通道转出去，
            # 不混进 text_parts（正文要原样拼回，思维链混入会污染最终回复与工具回合上下文）。
            reasoning = getattr(delta, "reasoning_content", None)
            if reasoning and on_reasoning_delta is not None:
                await on_reasoning_delta(reasoning)
            content = getattr(delta, "content", None)
            if content:
                text_parts.append(content)
                if on_text_delta is not None:
                    await on_text_delta(content)
            for call_delta in getattr(delta, "tool_calls", None) or []:
                entry = pending_calls.setdefault(call_delta.index, {"id": None, "name": None, "arguments": ""})
                if call_delta.id:
                    entry["id"] = call_delta.id
                function = call_delta.function
                if function is not None:
                    if function.name:
                        entry["name"] = function.name
                    if function.arguments:
                        entry["arguments"] = (entry["arguments"] or "") + function.arguments
        duration_ms = int((time.monotonic() - start) * 1000)
        requested_tools = [
            ToolInvocation(
                call_id=pending_calls[index]["id"],
                tool_name=pending_calls[index]["name"],
                arguments_json=pending_calls[index]["arguments"] or "{}",
            )
            for index in sorted(pending_calls)
        ]
        return ToolCompletion(
            text="".join(text_parts) or None,
            requested_tools=requested_tools,
            model_id=self.model_name,
            token_usage=usage,
            duration_ms=duration_ms,
            finish_reason=finish_reason,
        )

    async def aclose(self) -> None:
        closer = getattr(self._client, "close", None)
        if closer is None:
            return
        result = closer()
        if inspect.isawaitable(result):
            await result


class ClaudeBackend(ModelBackend):
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None,
        timeout: int,
        model_name: str,
        default_headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            model_name=model_name,
            default_headers=default_headers,
        )
        client_kwargs: dict[str, Any] = {"api_key": api_key, "timeout": timeout}
        if base_url is not None:
            client_kwargs["base_url"] = base_url
        if default_headers:
            client_kwargs["default_headers"] = dict(default_headers)
        self._client = AsyncAnthropic(**client_kwargs)

    @staticmethod
    def _extract_system_prompt(messages: list[dict]) -> tuple[str | None, list[dict]]:
        system_parts = [m["content"] for m in messages if m["role"] == "system"]
        rest = [m for m in messages if m["role"] != "system"]
        return ("\n".join(system_parts) if system_parts else None), rest

    @staticmethod
    def _extract_usage(usage: Any) -> dict[str, int]:
        return {
            "prompt_tokens": usage.input_tokens,
            "completion_tokens": usage.output_tokens,
            "total_tokens": usage.input_tokens + usage.output_tokens,
        }

    @staticmethod
    def _to_backend_tool_choice(tool_choice: str | dict) -> dict:
        if tool_choice == "none":
            return {"type": "none"}
        if tool_choice == "required":
            return {"type": "any"}
        if isinstance(tool_choice, dict):
            return {"type": "tool", "name": tool_choice.get("function", {}).get("name")}
        return {"type": "auto"}

    async def acomplete(self, messages: list[dict], *, max_tokens: int = 4096, **kwargs: Any) -> Completion:
        start = time.monotonic()
        system_prompt, rest = self._extract_system_prompt(messages)
        response = await self._client.messages.create(
            model=self.model_name, max_tokens=max_tokens, system=system_prompt, messages=rest, **kwargs
        )
        duration_ms = int((time.monotonic() - start) * 1000)
        text = "".join(block.text for block in response.content if block.type == "text")
        return Completion(
            text=text,
            model_id=self.model_name,
            token_usage=self._extract_usage(response.usage),
            duration_ms=duration_ms,
            finish_reason=getattr(response, "stop_reason", None),
        )

    async def astream(self, messages: list[dict], *, max_tokens: int = 4096, **kwargs: Any) -> AsyncIterator[str]:
        start = time.monotonic()
        system_prompt, rest = self._extract_system_prompt(messages)
        async with self._client.messages.stream(
            model=self.model_name, max_tokens=max_tokens, system=system_prompt, messages=rest, **kwargs
        ) as stream:
            async for text in stream.text_stream:
                yield text
            final = await stream.get_final_message()
        self.last_stream_summary = StreamSummary(
            model_id=self.model_name,
            token_usage=self._extract_usage(final.usage),
            duration_ms=int((time.monotonic() - start) * 1000),
            finish_reason=getattr(final, "stop_reason", None),
        )

    async def acomplete_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        *,
        max_tokens: int = 4096,
        tool_choice: str | dict = "auto",
        **kwargs: Any,
    ) -> ToolCompletion:
        start = time.monotonic()
        system_prompt, rest = self._extract_system_prompt(messages)
        response = await self._client.messages.create(
            model=self.model_name,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=rest,
            tools=tools,
            tool_choice=self._to_backend_tool_choice(tool_choice),
            **kwargs,
        )
        duration_ms = int((time.monotonic() - start) * 1000)
        text = "".join(block.text for block in response.content if block.type == "text") or None
        requested_tools = [
            ToolInvocation(call_id=block.id, tool_name=block.name, arguments_json=json.dumps(block.input))
            for block in response.content
            if block.type == "tool_use"
        ]
        return ToolCompletion(
            text=text,
            requested_tools=requested_tools,
            model_id=self.model_name,
            token_usage=self._extract_usage(response.usage),
            duration_ms=duration_ms,
            finish_reason=getattr(response, "stop_reason", None),
        )

    async def astream_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        *,
        max_tokens: int = 4096,
        tool_choice: str | dict = "auto",
        on_text_delta: Callable[[str], Awaitable[None]] | None = None,
        on_reasoning_delta: Callable[[str], Awaitable[None]] | None = None,
        **kwargs: Any,
    ) -> ToolCompletion:
        # Anthropic 的流式 SDK 已经把 tool_use 块的增量 JSON 拼好了，get_final_message() 拿到的
        # （on_reasoning_delta 仅 openai-compatible 推理模型接线；Anthropic 思考块协议不同，暂不转发）
        # content 数组跟非流式 acomplete_with_tools 的响应形状一致，直接复用同一套解析逻辑即可。
        start = time.monotonic()
        system_prompt, rest = self._extract_system_prompt(messages)
        async with self._client.messages.stream(
            model=self.model_name,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=rest,
            tools=tools,
            tool_choice=self._to_backend_tool_choice(tool_choice),
            **kwargs,
        ) as stream:
            async for text in stream.text_stream:
                if on_text_delta is not None:
                    await on_text_delta(text)
            final = await stream.get_final_message()
        duration_ms = int((time.monotonic() - start) * 1000)
        text = "".join(block.text for block in final.content if block.type == "text") or None
        requested_tools = [
            ToolInvocation(call_id=block.id, tool_name=block.name, arguments_json=json.dumps(block.input))
            for block in final.content
            if block.type == "tool_use"
        ]
        return ToolCompletion(
            text=text,
            requested_tools=requested_tools,
            model_id=self.model_name,
            token_usage=self._extract_usage(final.usage),
            duration_ms=duration_ms,
            finish_reason=getattr(final, "stop_reason", None),
        )

    async def aclose(self) -> None:
        closer = getattr(self._client, "close", None)
        if closer is None:
            return
        result = closer()
        if inspect.isawaitable(result):
            await result


def create_model_backend(
    provider: str,
    *,
    api_key: str,
    base_url: str | None,
    timeout: int,
    model_name: str,
    default_headers: dict[str, str] | None = None,
) -> ModelBackend:
    # 未注册的 provider 名字在这里统一报错（get_provider_preset 内部实现），
    # ModelClient.__init__ 也会更早地调用同一个函数——两处都调用同一个单一来源，不是重复校验。
    preset = get_provider_preset(provider)
    if preset.backend == "anthropic":
        return ClaudeBackend(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            model_name=model_name,
            default_headers=default_headers,
        )
    if preset.backend == "openai-compatible":
        return OpenAICompatibleBackend(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            model_name=model_name,
            supports_stream_usage=preset.supports_stream_usage,
            default_headers=default_headers,
        )
    return FakeModelBackend(
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
        model_name=model_name,
        default_headers=default_headers,
    )


class ModelClient:
    def __init__(
        self,
        model_name: str | None = None,
        provider: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        max_retries: int | None = None,
        retry_base_seconds: float | None = None,
        retry_max_seconds: float | None = None,
        thinking_budgets: dict[ThinkingLevel, int] | None = None,
        default_headers: dict[str, str] | None = None,
    ) -> None:
        self.provider = provider or os.getenv("MODEL_PROVIDER")
        if not self.provider:
            raise SettingsError("必须提供 provider（provider 参数或 MODEL_PROVIDER 环境变量）")
        # 未注册的 provider 名字在这里就报错（构造阶段，不是第一次发请求时）；查到的 preset 同时
        # 驱动下面的密钥/base_url 解析优先级，以及后端构造时的声明式请求参数怪癖。
        preset = get_provider_preset(self.provider)
        self._preset = preset

        self.model_name = model_name or os.getenv("MODEL_NAME")
        self.api_key = (
            api_key
            or (os.getenv(preset.api_key_env_var) if preset.api_key_env_var else None)
            or os.getenv("MODEL_API_KEY")
        )
        if self.provider == "mock":
            self.model_name = self.model_name or "mock-model"
            self.api_key = self.api_key or "mock"
        else:
            if not self.model_name:
                raise SettingsError("必须提供模型名称（model_name 参数或 MODEL_NAME 环境变量）")
            if not self.api_key:
                raise SettingsError("必须提供 API 密钥（api_key 参数或 MODEL_API_KEY 环境变量）")

        self.base_url = base_url or os.getenv("MODEL_BASE_URL") or preset.default_base_url
        timeout_env = os.getenv("MODEL_TIMEOUT")
        self.timeout = timeout if timeout is not None else (int(timeout_env) if timeout_env else DEFAULT_TIMEOUT_SECONDS)

        # 没显式配置就是 None——请求里干脆不带 temperature，用服务端自己的默认值。框架不替用户
        # 挑一个采样温度：越来越多的模型（o 系列、kimi-k3 等）只接受它们自己的固定值，硬塞一个
        # 会被 400 拒掉。
        temperature_env = os.getenv("MODEL_TEMPERATURE")
        self.temperature = temperature if temperature is not None else (float(temperature_env) if temperature_env else None)
        self.max_tokens = max_tokens

        # 推理强度（kimi-k3 等 always-on thinking 模型用它控制思维链长度）：未配置就不发这个字段，
        # 让服务端用自己的默认档——跟 temperature 同一取舍，框架不替用户挑值。reasoning_effort
        # 构造参数保留（向后兼容现有脚本/.env），内部折算成等价的 thinking_level 初值，不再是
        # 请求参数拼装的唯一来源——thinking_level 才是运行期可读写的那个属性（FR-017）。
        self.reasoning_effort = reasoning_effort or os.getenv("MODEL_REASONING_EFFORT") or None
        self.thinking_level: ThinkingLevel = _REASONING_EFFORT_TO_THINKING_LEVEL.get(self.reasoning_effort or "", "off")
        self.thinking_budgets: dict[ThinkingLevel, int] = thinking_budgets or dict(DEFAULT_THINKING_BUDGETS)

        # 瞬态错误重试：默认最多 3 次重试，指数退避（base 0.5s，上限 8s）+ full jitter，
        # 优先遵循 Retry-After。设 max_retries=0 关闭重试。
        self.max_retries = max_retries if max_retries is not None else int(os.getenv("MODEL_MAX_RETRIES") or 3)
        self.retry_base_seconds = (
            retry_base_seconds if retry_base_seconds is not None else float(os.getenv("MODEL_RETRY_BASE_SECONDS") or 0.5)
        )
        self.retry_max_seconds = (
            retry_max_seconds if retry_max_seconds is not None else float(os.getenv("MODEL_RETRY_MAX_SECONDS") or 8.0)
        )

        self._backend: ModelBackend = create_model_backend(
            self.provider,
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self.timeout,
            model_name=self.model_name,
            default_headers=default_headers,
        )
        self.last_stream_summary: StreamSummary | None = None
        # Correlation headers are set per turn by the runtime; backends pass them as
        # provider request headers without changing the OpenAI/Anthropic payload.
        self.correlation_headers: dict[str, str] = {}
        self._closed = False

    def _ensure_open(self) -> None:
        if self._closed:
            raise ModelError("ModelClient is closed; create a new instance or call before aclose().")

    async def aclose(self) -> None:
        """释放后端持有的网络客户端（httpx 连接池）；幂等，可重复调用。"""
        if self._closed:
            return
        await self._backend.aclose()
        self._closed = True

    async def __aenter__(self) -> "ModelClient":
        self._ensure_open()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    def _build_call_kwargs(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        """把实例上的采样配置和单次调用的覆盖值合成一份请求参数——值为 None 的一律不发。"""
        call_kwargs: dict[str, Any] = {}
        temperature = kwargs.pop("temperature", self.temperature)
        if temperature is not None:
            call_kwargs["temperature"] = temperature
        max_tokens = kwargs.pop("max_tokens", self.max_tokens)
        if max_tokens is not None:
            call_kwargs["max_tokens"] = max_tokens
        thinking_level: ThinkingLevel = kwargs.pop("thinking_level", self.thinking_level)
        if thinking_level != "off":
            if isinstance(self._backend, ClaudeBackend):
                # Anthropic 原生支持"预算"概念：budget_tokens 来自 thinking_budgets 映射表。
                budget = self.thinking_budgets.get(thinking_level, DEFAULT_THINKING_BUDGETS[thinking_level])
                call_kwargs["thinking"] = {"type": "enabled", "budget_tokens": budget}
            else:
                # OpenAI 兼容后端（含 mock）只认识三个字面量——降维映射，绝不发送新字符串。字段
                # 名默认是 "reasoning_effort"，具名 provider 声明了 reasoning_param_name 时改用
                # 那个名字（User Story 3，首批全部留空，行为不变）。
                field_name = self._preset.reasoning_param_name or "reasoning_effort"
                call_kwargs[field_name] = _THINKING_LEVEL_TO_REASONING_EFFORT[thinking_level]
        call_kwargs.update(kwargs)
        if self.correlation_headers:
            headers = dict(call_kwargs.get("extra_headers") or {})
            headers.update(self.correlation_headers)
            call_kwargs["extra_headers"] = headers
        return call_kwargs

    @staticmethod
    def _retry_after_seconds(error: BaseException) -> float | None:
        response = getattr(error, "response", None)
        headers = getattr(response, "headers", None)
        if headers is None:
            return None
        value = headers.get("retry-after")
        if value is None:
            return None
        try:
            return max(0.0, float(value))
        except (TypeError, ValueError):
            return None

    def _backoff_seconds(self, attempt: int, error: BaseException) -> float:
        """第 attempt 次重试（0 起）前的等待：优先 Retry-After，否则指数退避 + full jitter。"""
        retry_after = self._retry_after_seconds(error)
        if retry_after is not None:
            return min(retry_after, self.retry_max_seconds)
        ceiling = min(self.retry_base_seconds * (2**attempt), self.retry_max_seconds)
        return random.uniform(0.0, ceiling)

    async def _run_with_retry(self, operation: Callable[[], Awaitable[T]]) -> T:
        attempt = 0
        while True:
            try:
                return await operation()
            except Exception as error:
                if attempt >= self.max_retries or not _is_retryable(error):
                    raise
                await asyncio.sleep(self._backoff_seconds(attempt, error))
                attempt += 1

    async def acomplete(self, messages: list[dict], **kwargs: Any) -> Completion:
        self._ensure_open()
        call_kwargs = self._build_call_kwargs(kwargs)
        return await self._run_with_retry(lambda: self._backend.acomplete(messages, **call_kwargs))

    async def astream(self, messages: list[dict], **kwargs: Any) -> AsyncIterator[str]:
        self._ensure_open()
        call_kwargs = self._build_call_kwargs(kwargs)
        # 流式只重试“还没吐出第一块”之前的失败（连接建立/建流阶段）。一旦有增量送到调用方，
        # 再重试会造成重复/错乱，因此不再重试。
        attempt = 0
        while True:
            iterator = self._backend.astream(messages, **call_kwargs).__aiter__()
            try:
                first = await iterator.__anext__()
            except StopAsyncIteration:
                self.last_stream_summary = self._backend.last_stream_summary
                return
            except Exception as error:
                try:
                    await iterator.aclose()
                except Exception:  # noqa: BLE001 - 关闭尽力而为
                    pass
                if attempt >= self.max_retries or not _is_retryable(error):
                    raise
                await asyncio.sleep(self._backoff_seconds(attempt, error))
                attempt += 1
                continue
            break
        yield first
        async for chunk in iterator:
            yield chunk
        self.last_stream_summary = self._backend.last_stream_summary

    async def acomplete_with_tools(
        self, messages: list[dict], tools: list[dict], tool_choice: str | dict = "auto", **kwargs: Any
    ) -> ToolCompletion:
        self._ensure_open()
        call_kwargs = self._build_call_kwargs(kwargs)
        call_kwargs["tool_choice"] = tool_choice
        return await self._run_with_retry(lambda: self._backend.acomplete_with_tools(messages, tools, **call_kwargs))

    async def astream_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        tool_choice: str | dict = "auto",
        on_text_delta: Callable[[str], Awaitable[None]] | None = None,
        on_reasoning_delta: Callable[[str], Awaitable[None]] | None = None,
        **kwargs: Any,
    ) -> ToolCompletion:
        self._ensure_open()
        call_kwargs = self._build_call_kwargs(kwargs)
        call_kwargs["tool_choice"] = tool_choice
        emitted = False

        async def track_text(chunk: str) -> None:
            nonlocal emitted
            emitted = True
            if on_text_delta is not None:
                await on_text_delta(chunk)

        async def track_reasoning(chunk: str) -> None:
            nonlocal emitted
            emitted = True
            if on_reasoning_delta is not None:
                await on_reasoning_delta(chunk)

        async def run() -> ToolCompletion:
            return await self._backend.astream_with_tools(
                messages,
                tools,
                on_text_delta=track_text if on_text_delta is not None else None,
                on_reasoning_delta=track_reasoning if on_reasoning_delta is not None else None,
                **call_kwargs,
            )

        attempt = 0
        while True:
            try:
                return await run()
            except Exception as error:
                # 已经吐过增量就不重试——重试会让调用方看到重复/错乱的内容。
                if emitted or attempt >= self.max_retries or not _is_retryable(error):
                    raise
                await asyncio.sleep(self._backoff_seconds(attempt, error))
                attempt += 1

    def complete(self, messages: list[dict], **kwargs: Any) -> Completion:
        return asyncio.run(self.acomplete(messages, **kwargs))

    def stream(self, messages: list[dict], **kwargs: Any) -> Iterator[str]:
        # 便捷同步包装：先在内部事件循环里把整个流收集完，再同步逐个吐出。不是真正的流式，
        # 仅供脚本/测试场景使用；服务代码请用 astream。
        async def _collect() -> list[str]:
            return [chunk async for chunk in self.astream(messages, **kwargs)]

        yield from asyncio.run(_collect())

    def complete_with_tools(
        self, messages: list[dict], tools: list[dict], tool_choice: str | dict = "auto", **kwargs: Any
    ) -> ToolCompletion:
        return asyncio.run(self.acomplete_with_tools(messages, tools, tool_choice, **kwargs))
