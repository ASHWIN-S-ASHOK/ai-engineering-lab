"""Switchable LLM (text, JSON schema, tool calling) and Embedder adapters."""

import asyncio
import json
from typing import Any, Protocol, runtime_checkable

from pydantic import SecretStr

from field_ops_bff.models import (
    ApiError,
    AssistantToolTurn,
    ConversationTurn,
    EmbeddingTask,
    EmbedProviderName,
    LlmProviderName,
    PreparedHttpRequest,
    ProviderRuntimeConfig,
    TokenUsage,
    ToolCallRequest,
    ToolResultTurn,
    ToolSpec,
    UserTurn,
)
from field_ops_bff.transport import ResilientHttpTransport

_GEMINI_TASKS: dict[EmbeddingTask, str] = {
    "document": "RETRIEVAL_DOCUMENT",
    "query": "RETRIEVAL_QUERY",
}


def _require_key(api_key: SecretStr | None, provider: str) -> str:
    if api_key is None or not api_key.get_secret_value().strip():
        raise ApiError(f"Missing API key for provider '{provider}'.", status_code=503)
    return api_key.get_secret_value()


@runtime_checkable
class LlmAdapter(Protocol):
    """Unified vendor adapter supporting plain text, structured JSON, and tool calls."""

    @property
    def provider_name(self) -> LlmProviderName: ...

    def build_request(
        self,
        *,
        system_prompt: str,
        turns: list[ConversationTurn],
        runtime: ProviderRuntimeConfig,
        api_key: SecretStr | None,
        json_schema: dict[str, Any] | None = None,
        schema_name: str | None = None,
        tools: list[ToolSpec] | None = None,
    ) -> PreparedHttpRequest: ...

    def parse_response(
        self, payload: dict[str, Any]
    ) -> tuple[str, list[ToolCallRequest], TokenUsage]: ...


class GeminiAdapter:
    """Google Gemini REST adapter."""

    provider_name: LlmProviderName = "gemini"

    def build_request(
        self,
        *,
        system_prompt: str,
        turns: list[ConversationTurn],
        runtime: ProviderRuntimeConfig,
        api_key: SecretStr | None,
        json_schema: dict[str, Any] | None = None,
        schema_name: str | None = None,
        tools: list[ToolSpec] | None = None,
    ) -> PreparedHttpRequest:
        del schema_name
        key = _require_key(api_key, self.provider_name)
        contents: list[dict[str, Any]] = []
        for turn in turns:
            if isinstance(turn, UserTurn):
                contents.append({"role": "user", "parts": [{"text": turn.text}]})
            elif isinstance(turn, AssistantToolTurn):
                parts = [
                    {"functionCall": {"name": tc.name, "args": tc.arguments}}
                    for tc in turn.tool_calls
                ]
                contents.append({"role": "model", "parts": parts})
            elif isinstance(turn, ToolResultTurn):
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {"functionResponse": {"name": r.name, "response": r.output}}
                            for r in turn.results
                        ],
                    }
                )

        gen_cfg: dict[str, Any] = {"temperature": 0.0, "maxOutputTokens": 512}
        if json_schema is not None:
            gen_cfg["responseMimeType"] = "application/json"
            gen_cfg["responseJsonSchema"] = json_schema

        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": gen_cfg,
        }
        if tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t.name,
                            "description": t.description,
                            "parameters": t.json_schema,
                        }
                        for t in tools
                    ]
                }
            ]
        return PreparedHttpRequest(
            url=f"{runtime.base_url}/v1beta/models/{runtime.model}:generateContent",
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            json_body=body,
        )

    def parse_response(
        self, payload: dict[str, Any]
    ) -> tuple[str, list[ToolCallRequest], TokenUsage]:
        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise ApiError("Gemini response missing 'candidates'.")
        parts = candidates[0].get("content", {}).get("parts", [])
        text_parts: list[str] = []
        tool_calls: list[ToolCallRequest] = []
        for idx, part in enumerate(parts, start=1):
            if "text" in part:
                text_parts.append(str(part["text"]))
            if "functionCall" in part:
                fc = part["functionCall"]
                tool_calls.append(
                    ToolCallRequest(
                        call_id=f"gem-call-{idx}",
                        name=str(fc["name"]),
                        arguments=dict(fc.get("args") or {}),
                    )
                )
        usage_raw = payload.get("usageMetadata", {})
        in_tok = int(usage_raw.get("promptTokenCount", 0))
        out_tok = int(usage_raw.get("candidatesTokenCount", 0))
        tot_tok = int(usage_raw.get("totalTokenCount", in_tok + out_tok))
        return (
            "".join(text_parts),
            tool_calls,
            TokenUsage(input_tokens=in_tok, output_tokens=out_tok, total_tokens=tot_tok),
        )


class OpenAIAdapter:
    """OpenAI Responses API adapter."""

    provider_name: LlmProviderName = "openai"

    def build_request(
        self,
        *,
        system_prompt: str,
        turns: list[ConversationTurn],
        runtime: ProviderRuntimeConfig,
        api_key: SecretStr | None,
        json_schema: dict[str, Any] | None = None,
        schema_name: str | None = None,
        tools: list[ToolSpec] | None = None,
    ) -> PreparedHttpRequest:
        key = _require_key(api_key, self.provider_name)
        items: list[dict[str, Any]] = []
        for turn in turns:
            if isinstance(turn, UserTurn):
                items.append({"role": "user", "content": turn.text})
            elif isinstance(turn, AssistantToolTurn):
                items.extend(
                    {
                        "type": "function_call",
                        "call_id": tc.call_id,
                        "name": tc.name,
                        "arguments": json.dumps(tc.arguments),
                    }
                    for tc in turn.tool_calls
                )
            elif isinstance(turn, ToolResultTurn):
                items.extend(
                    {
                        "type": "function_call_output",
                        "call_id": r.call_id,
                        "output": json.dumps(r.output),
                    }
                    for r in turn.results
                )

        body: dict[str, Any] = {
            "model": runtime.model,
            "instructions": system_prompt,
            "input": items,
            "temperature": 0.0,
            "max_output_tokens": 512,
        }
        if json_schema is not None:
            body["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": schema_name or "Output",
                    "strict": True,
                    "schema": json_schema,
                }
            }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.json_schema,
                    "strict": True,
                }
                for t in tools
            ]
        return PreparedHttpRequest(
            url=f"{runtime.base_url}/responses",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            json_body=body,
        )

    def parse_response(
        self, payload: dict[str, Any]
    ) -> tuple[str, list[ToolCallRequest], TokenUsage]:
        output_items = payload.get("output")
        if not isinstance(output_items, list):
            raise ApiError("OpenAI response missing 'output'.")
        text_parts: list[str] = []
        tool_calls: list[ToolCallRequest] = []
        for item in output_items:
            if item.get("type") == "message":
                for part in item.get("content", []):
                    if part.get("type") == "output_text" and "text" in part:
                        text_parts.append(str(part["text"]))
            elif item.get("type") == "function_call":
                raw_args = item.get("arguments", "{}")
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                tool_calls.append(
                    ToolCallRequest(
                        call_id=str(item["call_id"]),
                        name=str(item["name"]),
                        arguments=dict(args or {}),
                    )
                )
        usage_raw = payload.get("usage", {})
        in_tok = int(usage_raw.get("input_tokens", 0))
        out_tok = int(usage_raw.get("output_tokens", 0))
        tot_tok = int(usage_raw.get("total_tokens", in_tok + out_tok))
        return (
            "".join(text_parts),
            tool_calls,
            TokenUsage(input_tokens=in_tok, output_tokens=out_tok, total_tokens=tot_tok),
        )


class AnthropicAdapter:
    """Anthropic Messages API adapter."""

    provider_name: LlmProviderName = "anthropic"

    def build_request(
        self,
        *,
        system_prompt: str,
        turns: list[ConversationTurn],
        runtime: ProviderRuntimeConfig,
        api_key: SecretStr | None,
        json_schema: dict[str, Any] | None = None,
        schema_name: str | None = None,
        tools: list[ToolSpec] | None = None,
    ) -> PreparedHttpRequest:
        del schema_name
        key = _require_key(api_key, self.provider_name)
        messages: list[dict[str, Any]] = []
        for turn in turns:
            if isinstance(turn, UserTurn):
                messages.append({"role": "user", "content": turn.text})
            elif isinstance(turn, AssistantToolTurn):
                messages.append(
                    {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "tool_use",
                                "id": tc.call_id,
                                "name": tc.name,
                                "input": tc.arguments,
                            }
                            for tc in turn.tool_calls
                        ],
                    }
                )
            elif isinstance(turn, ToolResultTurn):
                messages.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": r.call_id,
                                "content": json.dumps(r.output),
                                "is_error": r.is_error,
                            }
                            for r in turn.results
                        ],
                    }
                )

        body: dict[str, Any] = {
            "model": runtime.model,
            "system": system_prompt,
            "max_tokens": 512,
            "temperature": 0.0,
            "messages": messages,
        }
        if json_schema is not None:
            body["output_config"] = {"format": {"type": "json_schema", "schema": json_schema}}
        if tools:
            body["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.json_schema}
                for t in tools
            ]
        return PreparedHttpRequest(
            url=f"{runtime.base_url}/messages",
            headers={
                "Content-Type": "application/json",
                "x-api-key": key,
                "anthropic-version": runtime.anthropic_version,
            },
            json_body=body,
        )

    def parse_response(
        self, payload: dict[str, Any]
    ) -> tuple[str, list[ToolCallRequest], TokenUsage]:
        blocks = payload.get("content")
        if not isinstance(blocks, list):
            raise ApiError("Anthropic response missing 'content'.")
        text_parts: list[str] = []
        tool_calls: list[ToolCallRequest] = []
        for b in blocks:
            if b.get("type") == "text" and "text" in b:
                text_parts.append(str(b["text"]))
            elif b.get("type") == "tool_use":
                tool_calls.append(
                    ToolCallRequest(
                        call_id=str(b["id"]),
                        name=str(b["name"]),
                        arguments=dict(b.get("input") or {}),
                    )
                )
        usage_raw = payload.get("usage", {})
        in_tok = int(usage_raw.get("input_tokens", 0))
        out_tok = int(usage_raw.get("output_tokens", 0))
        return (
            "".join(text_parts),
            tool_calls,
            TokenUsage(input_tokens=in_tok, output_tokens=out_tok, total_tokens=in_tok + out_tok),
        )


class OllamaAdapter:
    """Local Ollama ``/api/chat`` adapter."""

    provider_name: LlmProviderName = "ollama"

    def build_request(
        self,
        *,
        system_prompt: str,
        turns: list[ConversationTurn],
        runtime: ProviderRuntimeConfig,
        api_key: SecretStr | None,
        json_schema: dict[str, Any] | None = None,
        schema_name: str | None = None,
        tools: list[ToolSpec] | None = None,
    ) -> PreparedHttpRequest:
        del api_key, schema_name
        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for turn in turns:
            if isinstance(turn, UserTurn):
                messages.append({"role": "user", "content": turn.text})
            elif isinstance(turn, AssistantToolTurn):
                messages.append(
                    {
                        "role": "assistant",
                        "content": turn.text,
                        "tool_calls": [
                            {
                                "type": "function",
                                "function": {"name": tc.name, "arguments": tc.arguments},
                            }
                            for tc in turn.tool_calls
                        ],
                    }
                )
            elif isinstance(turn, ToolResultTurn):
                messages.extend(
                    {"role": "tool", "tool_name": r.name, "content": json.dumps(r.output)}
                    for r in turn.results
                )

        body: dict[str, Any] = {
            "model": runtime.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.0},
        }
        if json_schema is not None:
            body["format"] = json_schema
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.json_schema,
                    },
                }
                for t in tools
            ]
        return PreparedHttpRequest(
            url=f"{runtime.base_url}/api/chat",
            headers={"Content-Type": "application/json"},
            json_body=body,
        )

    def parse_response(
        self, payload: dict[str, Any]
    ) -> tuple[str, list[ToolCallRequest], TokenUsage]:
        message = payload.get("message")
        if not isinstance(message, dict):
            raise ApiError("Ollama response missing 'message'.")
        tool_calls = [
            ToolCallRequest(
                call_id=str(tc.get("id") or f"oll-call-{idx}"),
                name=str((tc.get("function") or {})["name"]),
                arguments=dict((tc.get("function") or {}).get("arguments") or {}),
            )
            for idx, tc in enumerate(message.get("tool_calls") or [], start=1)
        ]
        in_tok = int(payload.get("prompt_eval_count", 0))
        out_tok = int(payload.get("eval_count", 0))
        return (
            str(message.get("content", "")),
            tool_calls,
            TokenUsage(input_tokens=in_tok, output_tokens=out_tok, total_tokens=in_tok + out_tok),
        )


@runtime_checkable
class EmbedderAdapter(Protocol):
    """Unified embedding backend adapter."""

    @property
    def provider_name(self) -> EmbedProviderName: ...

    async def embed_batch(
        self,
        texts: list[str],
        *,
        task: EmbeddingTask,
        runtime: ProviderRuntimeConfig,
        api_key: SecretStr | None,
        transport: ResilientHttpTransport,
    ) -> list[list[float]]: ...


class GeminiEmbedder:
    """Gemini ``embedContent`` adapter."""

    provider_name: EmbedProviderName = "gemini"

    async def embed_batch(
        self,
        texts: list[str],
        *,
        task: EmbeddingTask,
        runtime: ProviderRuntimeConfig,
        api_key: SecretStr | None,
        transport: ResilientHttpTransport,
    ) -> list[list[float]]:
        if not texts:
            return []
        key = _require_key(api_key, self.provider_name)
        reqs = [
            PreparedHttpRequest(
                url=f"{runtime.base_url}/v1beta/models/{runtime.model}:embedContent",
                headers={"Content-Type": "application/json", "x-goog-api-key": key},
                json_body={
                    "model": f"models/{runtime.model}",
                    "content": {"parts": [{"text": t}]},
                    "taskType": _GEMINI_TASKS[task],
                },
            )
            for t in texts
        ]
        resps = await asyncio.gather(*(transport.post_json(r) for r in reqs))
        return [[float(v) for v in payload["embedding"]["values"]] for payload, _, _ in resps]


class OpenAIEmbedder:
    """OpenAI ``/v1/embeddings`` adapter."""

    provider_name: EmbedProviderName = "openai"

    async def embed_batch(
        self,
        texts: list[str],
        *,
        task: EmbeddingTask,
        runtime: ProviderRuntimeConfig,
        api_key: SecretStr | None,
        transport: ResilientHttpTransport,
    ) -> list[list[float]]:
        del task
        if not texts:
            return []
        key = _require_key(api_key, self.provider_name)
        prep = PreparedHttpRequest(
            url=f"{runtime.base_url}/embeddings",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            json_body={"model": runtime.model, "input": texts, "encoding_format": "float"},
        )
        payload, _, _ = await transport.post_json(prep)
        ordered = sorted(payload["data"], key=lambda e: int(e.get("index", 0)))
        return [[float(v) for v in e["embedding"]] for e in ordered]


class OllamaEmbedder:
    """Local Ollama ``/api/embed`` adapter."""

    provider_name: EmbedProviderName = "ollama"

    async def embed_batch(
        self,
        texts: list[str],
        *,
        task: EmbeddingTask,
        runtime: ProviderRuntimeConfig,
        api_key: SecretStr | None,
        transport: ResilientHttpTransport,
    ) -> list[list[float]]:
        del task, api_key
        if not texts:
            return []
        prep = PreparedHttpRequest(
            url=f"{runtime.base_url}/api/embed",
            headers={"Content-Type": "application/json"},
            json_body={"model": runtime.model, "input": texts},
        )
        payload, _, _ = await transport.post_json(prep)
        return [[float(v) for v in vec] for vec in payload["embeddings"]]


LLM_REGISTRY: dict[LlmProviderName, LlmAdapter] = {
    "gemini": GeminiAdapter(),
    "openai": OpenAIAdapter(),
    "anthropic": AnthropicAdapter(),
    "ollama": OllamaAdapter(),
}

EMBEDDER_REGISTRY: dict[EmbedProviderName, EmbedderAdapter] = {
    "gemini": GeminiEmbedder(),
    "openai": OpenAIEmbedder(),
    "ollama": OllamaEmbedder(),
}
