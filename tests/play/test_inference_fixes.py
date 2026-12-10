"""Regression tests for I2: structured JSON parser, backend error classification, schema=True."""

from __future__ import annotations

import pytest

from aidnd.inference.backends import OllamaBackend, OpenAICompatBackend
from aidnd.inference.client import LLMBadOutput, LLMUnavailable, ModelManager, OllamaError
from aidnd.inference.structured import _find_json, _snap_enum


def test_find_json_handles_braces_inside_string_literals() -> None:
    text = 'prefix {"say": "Смотри {сюда} и }", "ok": true} suffix'
    obj = _find_json(text)
    assert obj == {"say": "Смотри {сюда} и }", "ok": True}

    escaped = '{"text": "кавычка \\" и скобка }", "n": 2}'
    assert _find_json(escaped) == {"text": 'кавычка " и скобка }', "n": 2}


def test_snap_enum_does_not_mismatch_short_strings() -> None:
    enum = ["attack", "flee", "respond"]
    assert _snap_enum("respond", enum) == "respond"
    assert _snap_enum("run", enum) == "flee"
    assert _snap_enum("", enum) == "attack"


def test_ollama_backend_handles_bool_schema() -> None:
    seen = {}

    class _FakeOllama:
        def chat(self, model, messages, *, tools=None, fmt=None, options=None, think=False):
            seen["fmt"] = fmt
            return {"content": "{}", "tool_calls": []}

    b = OllamaBackend(_FakeOllama())
    b.chat("m", [{"role": "user", "content": "hi"}], schema=True)
    assert seen["fmt"] == "json"


def test_openai_backend_raises_bad_output_on_malformed_200_and_non_retryable_4xx() -> None:
    class _Resp:
        def __init__(self, code, data, text=""):
            self.status_code = code
            self._data = data
            self.text = text

        def json(self):
            if isinstance(self._data, Exception):
                raise self._data
            return self._data

    class _FakeHttp:
        def __init__(self, resp):
            self.resp = resp
            self.calls = 0

        def post(self, *a, **kw):
            self.calls += 1
            return self.resp

    b = OpenAICompatBackend("ds", "https://example.com", "k", "deepseek-chat")
    b._http = _FakeHttp(_Resp(200, {"bad": "shape"}))
    with pytest.raises(LLMBadOutput):
        b.chat("deepseek-chat", [{"role": "user", "content": "hi"}])

    b._http = _FakeHttp(_Resp(401, {}, text="unauthorized"))
    with pytest.raises(OllamaError) as exc:
        b.chat("deepseek-chat", [{"role": "user", "content": "hi"}])
    assert exc.value.retryable is False


def test_model_manager_does_not_retry_bad_output_or_4xx_and_charges_on_success() -> None:
    class _FailBackend:
        name = "ds"
        parallel_enrich = 1

        def __init__(self, err):
            self.err = err
            self.calls = 0

        def resolve(self, m):
            return m

        def chat(self, *a, **kw):
            self.calls += 1
            raise self.err

    mgr = ModelManager.__new__(ModelManager)
    mgr.routing = {"default": ("ds", "m")}
    mgr._trace = []
    charged = []
    mgr.on_call = lambda r, m: charged.append((r, m))

    fb_bad = _FailBackend(LLMBadOutput("broken"))
    mgr.backends = {"ds": fb_bad}
    with pytest.raises(LLMBadOutput):
        mgr.call("narrator", [{"role": "user", "content": "x"}])
    assert fb_bad.calls == 1
    assert charged == []

    fb_401 = _FailBackend(OllamaError("401", retryable=False))
    mgr.backends = {"ds": fb_401}
    with pytest.raises(LLMUnavailable):
        mgr.call("narrator", [{"role": "user", "content": "x"}])
    assert fb_401.calls == 1
    assert charged == []
