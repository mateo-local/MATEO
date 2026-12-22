"""1.7.58: aviso visible si la voz de Jarvis/chat falla (P2 auditoría).

ChatGPT auditó la 1.7.57 y dejó un único P2: en ``ui/webstudio.py``
el hilo de voz llamaba ``Voice.get().speak(text)`` sin mirar su
``False`` y emitía ``voiceStopped`` con cadena vacía, así que si
pyttsx3 y el respaldo SAPI fallaban los dos, el usuario no veía
ningún aviso (el motivo quedaba solo en ``last_error``/log).

Estos tests fijan la corrección: el motivo viaja en
``voiceStopped``, el puente lo pasa y el store lo muestra como
toast de error. Parar la voz a propósito o no tener nada que
decir NO avisa (cadena vacía), y si la frase suena tampoco.
"""
import threading
from pathlib import Path
from types import SimpleNamespace

import ui.webstudio as webstudio
from ui.webstudio import Backend

RAIZ = Path(__file__).resolve().parent.parent


def _leer(rel):
    return (RAIZ / rel).read_text(encoding='utf-8', errors='ignore')


def _backend(monkeypatch, voz):
    backend = Backend.__new__(Backend)
    backend.window = SimpleNamespace()
    backend._voice_thread = None
    backend.cfg = {}
    emitidos = []
    backend.voiceStopped = SimpleNamespace(emit=emitidos.append)
    monkeypatch.setattr(webstudio, 'Voice', voz)
    monkeypatch.setattr(webstudio, 'stop_piper', lambda: None)
    return backend, emitidos


def _hablar(backend, texto='hola Mateo'):
    backend.speak(texto)
    hilo = backend._voice_thread
    assert hilo is not None
    hilo.join(timeout=5)
    assert not hilo.is_alive()


class _VozQueFalla:
    last_error = 'No se pudo reproducir la voz: pyttsx3 falló (roto)'

    @classmethod
    def get(cls):
        return cls

    @classmethod
    def stop(cls):
        pass

    @classmethod
    def speak(cls, texto):
        return False


class _VozQueSuena:
    last_error = None

    @classmethod
    def get(cls):
        return cls

    @classmethod
    def stop(cls):
        pass

    @classmethod
    def speak(cls, texto):
        return True


class _VozParada:
    """False sin motivo: parada pedida por el usuario, no fallo."""
    last_error = None

    @classmethod
    def get(cls):
        return cls

    @classmethod
    def stop(cls):
        pass

    @classmethod
    def speak(cls, texto):
        return False


class _VozQueExplota:
    last_error = None

    @classmethod
    def get(cls):
        return cls

    @classmethod
    def stop(cls):
        pass

    @classmethod
    def speak(cls, texto):
        raise RuntimeError('motor explotó')


def test_fallo_de_voz_avisa_con_motivo(monkeypatch):
    backend, emitidos = _backend(monkeypatch, _VozQueFalla)
    _hablar(backend)
    assert len(emitidos) == 1
    assert 'No se pudo reproducir la voz' in emitidos[0]
    assert 'pyttsx3 falló (roto)' in emitidos[0]
    assert 'sigue por texto' in emitidos[0]


def test_voz_que_suena_no_avisa(monkeypatch):
    backend, emitidos = _backend(monkeypatch, _VozQueSuena)
    _hablar(backend)
    assert emitidos == ['']


def test_parada_a_proposito_no_avisa(monkeypatch):
    backend, emitidos = _backend(monkeypatch, _VozParada)
    _hablar(backend)
    assert emitidos == ['']


def test_excepcion_de_voz_avisa_con_motivo(monkeypatch):
    backend, emitidos = _backend(monkeypatch, _VozQueExplota)
    _hablar(backend)
    assert len(emitidos) == 1
    assert 'motor explotó' in emitidos[0]


def test_piper_que_falla_cae_a_sapi_y_avisa(monkeypatch):
    backend, emitidos = _backend(monkeypatch, _VozQueFalla)
    backend.cfg = {'tts_engine': 'piper'}

    def piper_roto(texto):
        raise RuntimeError('piper no instalado')

    monkeypatch.setattr(webstudio, 'speak_piper', piper_roto)
    _hablar(backend)
    assert len(emitidos) == 1
    assert 'pyttsx3 falló (roto)' in emitidos[0]


def test_cancelar_no_deja_motivo_que_avisar():
    # services/voice.py: cancelar mientras espera turno o no tener
    # nada que decir limpia last_error, para que el aviso de
    # webstudio solo salte con fallos reales.
    fuente = _leer('services/voice.py')
    assert fuente.count('self.last_error = None') >= 4


def test_frontend_muestra_el_aviso():
    puente = _leer('ui/react/src/lib/bridge.js')
    assert "conectarSenal('voiceStopped', texto =>" in puente
    store = _leer('ui/react/src/lib/store.js')
    assert "on('voiceStopped'" in store
    assert "acciones.toast(textoSeguro(texto), 'error')" in store


def test_version_1758_consistente():
    actual = _leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 58)
    assert f"'{actual}'" in _leer('core/version.py')
    assert f'"{actual}"' in _leer('installer/MATEO.iss')
    assert f'{actual} · demo' in _leer('ui/react/src/lib/demoState.js')
    assert '1.7.58' in _leer('CHANGELOG.md')
