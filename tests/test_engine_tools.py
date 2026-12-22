"""Pruebas del bucle de herramientas y del forzado de JSON en el motor.

Lo más delicado es `_consume_stream`: los tool_calls llegan troceados en los
deltas y hay que reconstruirlos por su `index`. Se probó contra llama-server
real (build 11026) y el nombre llega en el primer trozo mientras los
argumentos van partidos en pedazos que solo tienen sentido una vez unidos.
"""
import json
import threading

import pytest
import requests

from core.engine import LocalEngine


# ------------------------------------------------------------------ utilidades
class _StubManager:
    def runtime_path(self):
        return __import__('pathlib').Path('C:/runtime/llama-server.exe')


def _engine():
    """Instancia sin __init__: así las pruebas no lanzan PowerShell para
    detectar hardware ni tocan el disco del usuario."""
    engine = LocalEngine.__new__(LocalEngine)
    engine.manager = _StubManager()
    engine.port = 8123
    engine.api_enabled = False
    engine.api_port = 8080
    engine.json_mode = 'auto'
    engine.process = None
    engine.active = None
    engine.lock = threading.RLock()
    return engine


class _FakeResponse:
    """Respuesta de streaming simulada, con la misma forma que la de requests."""

    def __init__(self, lines, status=200, body=''):
        self._lines = lines
        self.status_code = status
        self.text = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(response=self)

    def iter_lines(self):
        for line in self._lines:
            yield line.encode('utf-8')

    def close(self):
        pass


def _sse(delta):
    return 'data: ' + json.dumps({'choices': [{'delta': delta}]})


# --------------------------------------------------------------- argumentos
def test_launch_args_include_jinja():
    # Sin --jinja llama-server ignora las herramientas en silencio: el modelo
    # responde como si no existieran y el tool calling nunca se activa.
    args = _engine()._launch_args({'path': 'm.gguf'}, {'ctx': 4096, 'gpu_layers': 'auto', 'threads': 4})
    assert '--jinja' in args


def test_launch_args_can_drop_jinja():
    args = _engine()._launch_args({'path': 'm.gguf'}, {'ctx': 4096, 'gpu_layers': 'auto', 'threads': 4},
                                  jinja=False)
    assert '--jinja' not in args


# ------------------------------------------------------------------ payload
def test_payload_carries_tools():
    tools = [{'type': 'function', 'function': {'name': 'x', 'description': 'y', 'parameters': {}}}]
    payload = _engine()._payload('m', [], {}, tools=tools)
    assert payload['tools'] == tools
    assert payload['tool_choice'] == 'auto'


def test_payload_without_tools_has_no_tool_keys():
    payload = _engine()._payload('m', [], {})
    assert 'tools' not in payload and 'tool_choice' not in payload


def test_payload_forces_json_with_schema():
    schema = {'type': 'object', 'properties': {'a': {'type': 'string'}}}
    payload = _engine()._payload('m', [], {'json_schema': schema})
    assert payload['response_format']['type'] == 'json_schema'
    assert payload['response_format']['json_schema']['schema'] == schema


def test_payload_falls_back_to_json_object():
    engine = _engine()
    engine.json_mode = 'object'
    payload = engine._payload('m', [], {'json_schema': {'type': 'object'}})
    assert payload['response_format'] == {'type': 'json_object'}


def test_payload_omits_forcing_when_disabled():
    engine = _engine()
    engine.json_mode = 'none'
    payload = engine._payload('m', [], {'json_schema': {'type': 'object'}})
    assert 'response_format' not in payload


# --------------------------------------------------------- lectura del stream
def test_consume_stream_reads_plain_text():
    engine = _engine()
    lines = [_sse({'content': 'Ho'}), _sse({'content': 'la'}), 'data: [DONE]']
    engine.port = 1
    import core.engine as mod
    original = mod.requests.post
    mod.requests.post = lambda *a, **k: _FakeResponse(lines)
    try:
        chunks = []
        text, calls = engine._consume_stream({'messages': []}, threading.Event(), chunks.append)
    finally:
        mod.requests.post = original
    assert text == 'Hola'
    assert chunks == ['Ho', 'la']
    assert calls == []


def test_consume_stream_rebuilds_fragmented_tool_calls():
    """Este es el formato real que devuelve llama-server: el nombre en el
    primer trozo y los argumentos partidos en varios."""
    engine = _engine()
    lines = [
        _sse({'tool_calls': [{'index': 0, 'id': 'abc', 'type': 'function',
                              'function': {'name': 'buscar_en_conocimiento', 'arguments': '{"'}}]}),
        _sse({'tool_calls': [{'index': 0, 'function': {'arguments': 'consulta'}}]}),
        _sse({'tool_calls': [{'index': 0, 'function': {'arguments': '": "facturas"}'}}]}),
        'data: [DONE]',
    ]
    import core.engine as mod
    original = mod.requests.post
    mod.requests.post = lambda *a, **k: _FakeResponse(lines)
    try:
        text, calls = engine._consume_stream({'messages': []}, threading.Event(), None)
    finally:
        mod.requests.post = original

    assert len(calls) == 1
    assert calls[0]['id'] == 'abc'
    assert calls[0]['name'] == 'buscar_en_conocimiento'
    assert json.loads(calls[0]['arguments']) == {'consulta': 'facturas'}


def test_consume_stream_handles_parallel_tool_calls():
    engine = _engine()
    lines = [
        _sse({'tool_calls': [{'index': 0, 'id': 'a', 'function': {'name': 'uno', 'arguments': '{}'}}]}),
        _sse({'tool_calls': [{'index': 1, 'id': 'b', 'function': {'name': 'dos', 'arguments': '{}'}}]}),
        'data: [DONE]',
    ]
    import core.engine as mod
    original = mod.requests.post
    mod.requests.post = lambda *a, **k: _FakeResponse(lines)
    try:
        _, calls = engine._consume_stream({'messages': []}, threading.Event(), None)
    finally:
        mod.requests.post = original
    assert [c['name'] for c in calls] == ['uno', 'dos']


def test_consume_stream_survives_garbage_lines():
    engine = _engine()
    lines = ['data: {no es json}', 'data: {"choices":[]}', ': comentario', _sse({'content': 'ok'}), 'data: [DONE]']
    import core.engine as mod
    original = mod.requests.post
    mod.requests.post = lambda *a, **k: _FakeResponse(lines)
    try:
        text, calls = engine._consume_stream({'messages': []}, threading.Event(), None)
    finally:
        mod.requests.post = original
    assert text == 'ok' and calls == []


# -------------------------------------------------------- degradación de JSON
def test_stream_round_downgrades_when_schema_is_rejected():
    """Una build antigua responde 400 al json_schema. En vez de romper el chat,
    se baja un escalón y se reintenta."""
    engine = _engine()
    engine.json_mode = 'auto'
    respuestas = [_FakeResponse([], status=400, body='unsupported response_format'),
                  _FakeResponse([_sse({'content': 'vale'}), 'data: [DONE]'])]
    import core.engine as mod
    original = mod.requests.post
    mod.requests.post = lambda *a, **k: respuestas.pop(0)
    try:
        text, calls = engine._stream_round('m', [], {'json_schema': {'type': 'object'}},
                                           threading.Event(), None)
    finally:
        mod.requests.post = original
    assert text == 'vale'
    assert engine.json_mode == 'object'


def test_stream_round_gives_up_after_two_downgrades():
    engine = _engine()
    engine.json_mode = 'auto'
    respuestas = [_FakeResponse([], status=400, body='no'),
                  _FakeResponse([], status=400, body='tampoco'),
                  _FakeResponse([_sse({'content': 'sin forzar'}), 'data: [DONE]'])]
    import core.engine as mod
    original = mod.requests.post
    mod.requests.post = lambda *a, **k: respuestas.pop(0)
    try:
        text, _ = engine._stream_round('m', [], {'json_schema': {'type': 'object'}},
                                       threading.Event(), None)
    finally:
        mod.requests.post = original
    assert text == 'sin forzar'
    assert engine.json_mode == 'none'


def test_stream_round_reports_other_http_errors():
    from core.engine import EngineError
    engine = _engine()
    import core.engine as mod
    original = mod.requests.post
    mod.requests.post = lambda *a, **k: _FakeResponse([], status=500, body='modelo roto')
    try:
        with pytest.raises(EngineError) as excinfo:
            engine._stream_round('m', [], {}, threading.Event(), None)
    finally:
        mod.requests.post = original
    assert 'modelo roto' in str(excinfo.value)


# ------------------------------------------------------------------ modo API
def test_api_endpoint_uses_the_configured_port():
    engine = _engine()
    engine.api_port = 9000
    assert engine.api_endpoint() == 'http://127.0.0.1:9000/v1'


def test_enabling_the_api_requests_a_restart():
    engine = _engine()
    assert engine.set_api(True, 8080) is True
    assert engine.api_enabled is True
    # Volver a activarlo con el mismo valor no debe reiniciar nada.
    assert engine.set_api(True, 8080) is False


def test_stop_does_not_kill_the_engine_when_the_api_is_published():
    engine = _engine()

    class FakeProcess:
        def __init__(self):
            self.terminated = False
        def poll(self):
            return None
        def terminate(self):
            self.terminated = True
        def wait(self, timeout=None):
            return 0
        def kill(self):
            pass

    process = FakeProcess()
    engine.process = process
    engine.active = 'modelo'
    engine.api_enabled = True
    engine.stop()
    assert not process.terminated, 'Con la API publicada el motor debe seguir vivo'
    engine.stop(force=True)
    assert process.terminated, 'Forzando sí debe pararse'
