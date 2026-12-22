"""Hallazgo 2 (1.6.9, observación del agente P0): el flujo de dictado de
`ui/webstudio.py` nunca llamaba a `close()` — soltaba el grabador y
confiaba en el recolector. Ahora `stopVoiceRecording()` cierra el
grabador de forma explícita y verificable, y `startVoiceRecording()`
también lo cierra si `start()` falla. Todo con mocks: nada abre el
micrófono de verdad ni transcribe nada.
"""
import logging
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import ui.webstudio as webstudio
from ui.webstudio import Backend


def _backend(**attrs):
    backend = Backend.__new__(Backend)
    backend.window = SimpleNamespace()
    backend.attachments = []
    backend._previews = {}
    backend._voice_thread = None
    backend.emit_state = lambda: None
    backend.notice = SimpleNamespace(emit=lambda *a: None)
    backend.failed = SimpleNamespace(emit=lambda *a: None)
    backend.voiceStopped = SimpleNamespace(emit=lambda *a: None)
    backend.voiceTranscribed = SimpleNamespace(emit=lambda *a: None)
    backend._voice_state = lambda: {'ready': True}
    for clave, valor in attrs.items():
        setattr(backend, clave, valor)
    return backend


class _GrabadorFalso:
    """Imita a VoiceRecorder: registra start/stop/close."""
    instancias = []

    def __init__(self, *, cerrar_ok=True, fallar_start=False):
        self.cerrar_ok = cerrar_ok
        self.fallar_start = fallar_start
        self.llamadas = []
        _GrabadorFalso.instancias.append(self)

    def start(self):
        self.llamadas.append('start')
        if self.fallar_start:
            raise RuntimeError('sin micrófono')

    def stop(self, ruta):
        self.llamadas.append('stop')
        return Path(ruta)

    def close(self):
        self.llamadas.append('close')
        return self.cerrar_ok


@pytest.fixture(autouse=True)
def _limpiar_instancias():
    _GrabadorFalso.instancias.clear()
    yield
    _GrabadorFalso.instancias.clear()


def test_stop_dictado_cierra_el_grabador(monkeypatch, tmp_path):
    """stopVoiceRecording() llama a close() tras stop()."""
    monkeypatch.setattr(webstudio, 'VoiceRecorder', _GrabadorFalso)
    monkeypatch.setattr(webstudio, 'transcribe', lambda wav: 'hola')
    monkeypatch.setattr(webstudio, 'DATA', tmp_path)
    backend = _backend()
    backend.startVoiceRecording()
    assert _GrabadorFalso.instancias[0].llamadas == ['start']
    backend.stopVoiceRecording()
    assert _GrabadorFalso.instancias[0].llamadas == ['start', 'stop', 'close']


def test_stop_dictado_avisa_si_el_cierre_no_se_confirma(monkeypatch, tmp_path, caplog):
    """Si close() devuelve False, queda advertencia en el log y el turno
    no se rompe (la transcripción sigue)."""
    monkeypatch.setattr(webstudio, 'VoiceRecorder',
                        lambda: _GrabadorFalso(cerrar_ok=False))
    monkeypatch.setattr(webstudio, 'transcribe', lambda wav: 'hola')
    monkeypatch.setattr(webstudio, 'DATA', tmp_path)
    backend = _backend()
    backend.startVoiceRecording()
    with caplog.at_level(logging.WARNING):
        backend.stopVoiceRecording()
    assert 'no se pudo cerrar' in caplog.text.lower()
    assert _GrabadorFalso.instancias[0].llamadas == ['start', 'stop', 'close']


def test_start_fallido_cierra_el_grabador(monkeypatch, tmp_path):
    """Si start() falla, el grabador se cierra en vez de soltarse sin más."""
    monkeypatch.setattr(webstudio, 'VoiceRecorder',
                        lambda: _GrabadorFalso(fallar_start=True))
    monkeypatch.setattr(webstudio, 'DATA', tmp_path)
    backend = _backend()
    backend.startVoiceRecording()
    assert _GrabadorFalso.instancias[0].llamadas == ['start', 'close']
    assert getattr(backend, '_voice_recorder', None) is None
