"""LLM backend layer: model provider — black box behind a unified interface.

Agents call ModelManager.call(role, …); it selects (backend, model) by active profile
and calls backend.chat(…). Add provider = new class here + line in profiles.py.
Each backend ITSELF translates provider-agnostic JSON schema to its own (Ollama format /
OpenAI response_format).

Key functions
-------------
OllamaBackend : Local Ollama backend with tuned adapters and strict JSON grammar.
OllamaBackend.available() -> bool : Check if Ollama is reachable.
OllamaBackend.chat(...) -> dict : Call Ollama with messages, schema, and streaming.
OpenAICompatBackend : OpenAI-compatible backend (DeepSeek, vLLM, llama.cpp).
OpenAICompatBackend.available() -> bool : Check if provider is available (key + httpx).
OpenAICompatBackend.chat(...) -> dict : Call OpenAI-compatible API with json_object format.
"""

from __future__ import annotations

from .. import config
from .client import LLMBadOutput, OllamaClient, OllamaError
from .structured import sanitize_for_ollama

try:
    import httpx
    _HAS_HTTPX = True
except ImportError:                                  # pragma: no cover
    _HAS_HTTPX = False


class OllamaBackend:
    """Local Ollama (current path): tuned adapters, grammar-strict JSON."""
    name = "ollama"
    parallel_enrich = 1          # Swap LoRA/models on single GPU → parallelism harmful (sequential)

    def __init__(self, client: OllamaClient | None = None) -> None:
        self.client = client or OllamaClient()
        self._models: set[str] = set()

    def available(self) -> bool:
        try:
            self._models = set(self.client.list_models())
            return True
        except OllamaError:
            return False

    def resolve(self, model: str) -> str:
        """Ollama model name: tolerates :latest tag; if fine-tuned missing → fallback to base."""
        ms = self._models
        if not ms or model in ms:
            return model
        if f"{model}:latest" in ms:
            return f"{model}:latest"
        return config.BASE_MODEL

    def chat(self, model, messages, *, schema=None, options=None, on_token=None, think=False) -> dict:
        tools = fmt = None
        if schema is True:
            fmt = "json"
        elif isinstance(schema, dict):               # schema → native tool OR guided-JSON
            if config.USE_NATIVE_TOOLS and "parameters" in schema:
                tools = [{"type": "function", "function": schema}]
            else:
                params = schema["parameters"] if "parameters" in schema else schema
                fmt = sanitize_for_ollama(params)
        if on_token is not None:
            return self.client.chat_stream(model, messages, on_token=on_token, tools=tools,
                                           fmt=fmt, options=options, think=think)
        return self.client.chat(model, messages, tools=tools, fmt=fmt, options=options, think=think)


class OpenAICompatBackend:
    """Any OpenAI-compatible provider (DeepSeek, vLLM, llama.cpp-server, …).
    schema → response_format=json_object (softer than Ollama grammar, but model follows prompt)."""

    def __init__(self, name: str, base: str, key: str, default_model: str) -> None:
        self.name = name
        self.base = base.rstrip("/")
        self.key = key
        self.default_model = default_model
        self.parallel_enrich = max(1, config.DEEPSEEK_CONCURRENCY)   # Cloud: network-bound → parallelize enrich
        self._http = (
            httpx.Client(
                timeout=config.HTTP_TIMEOUT,
                limits=httpx.Limits(max_connections=128, max_keepalive_connections=64),
            )
            if _HAS_HTTPX
            else None
        )

    def available(self) -> bool:
        return bool(self.key) and _HAS_HTTPX

    def resolve(self, model: str) -> str:
        return model or self.default_model

    def chat(self, model, messages, *, schema=None, options=None, on_token=None, think=False) -> dict:
        opts = options or {}
        body: dict = {"model": model or self.default_model, "messages": messages,
                      "temperature": opts.get("temperature", 0.0)}
        max_tok = opts.get("max_tokens") or opts.get("num_predict")
        if max_tok is not None:
            body["max_tokens"] = int(max_tok)
        if "top_p" in opts:
            body["top_p"] = opts["top_p"]
        if schema:
            body["response_format"] = {"type": "json_object"}
            if not any("json" in (m.get("content") or "").lower() for m in messages):
                body["messages"] = messages + [{"role": "system",   # json_object requires "json" in prompt
                    "content": "Ответь ОДНИМ валидным JSON-объектом по полям из инструкции, без иного текста."}]
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        r = self._http.post(f"{self.base}/chat/completions", json=body, headers=headers)
        if r.status_code != 200:
            retryable = r.status_code in (408, 429) or r.status_code >= 500
            raise OllamaError(f"{self.name} {r.status_code}: {r.text[:200]}", retryable=retryable)
        try:
            data = r.json()
            content = (data["choices"][0]["message"].get("content") or "")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMBadOutput(f"{self.name}: невалидный ответ 200 ({exc})") from exc
        if on_token and content:                     # No stream splitting (v1): one callback for all
            on_token(content)
        return {"content": content, "tool_calls": []}
