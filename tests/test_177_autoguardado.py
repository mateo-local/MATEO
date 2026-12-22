"""Autoguardado continuo del chat (MATEO 1.7.7).

Antes, la respuesta del asistente solo se guardaba en SQLite al terminar
de generarse (`Backend.send` hacía `add_message` con el resultado
completo). Matar el proceso a mitad de una generación perdía toda la
respuesta aunque el usuario ya la estaba leyendo en pantalla.

Ahora la respuesta se inserta vacía antes de generar y se reescribe a
medida que llegan los tokens (como mucho una escritura cada 0,5 s). Si la
generación falla sin producir nada, el marcador vacío se retira para no
dejar una burbuja vacía; si produjo algo, ese algo se conserva.

`ui/webstudio.py` no se puede importar tal cual en esta VM (QtWidgets
exige `libEGL.so.1`, que no está), así que se importa con módulos Qt
simulados, igual que `test_nuevo_chat.py`. La base de datos sí es real
(`core.storage.Store`).
"""
import sys
import threading
import time
import types
from types import SimpleNamespace

import pytest

import core.storage as storage_module


def _instalar_stubs_qt():
    """Simula lo justo de PySide6 para importar `ui/webstudio` sin Qt real."""
    if 'PySide6.QtCore' in sys.modules:
        return
    for nombre in ('PySide6', 'PySide6.QtCore', 'PySide6.QtGui',
                   'PySide6.QtWidgets', 'PySide6.QtWebChannel',
                   'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets'):
        sys.modules[nombre] = types.ModuleType(nombre)

    class QObject:
        def __init__(self, *args, **kwargs):
            pass

    class _Signal:
        def __init__(self, *args, **kwargs):
            pass

        def emit(self, *args, **kwargs):
            pass

    def Slot(*args, **kwargs):
        def decorador(fn):
            return fn
        return decorador

    class QEventLoop:
        def exec(self):
            return 0

        def quit(self):
            pass

    class QTimer:
        @staticmethod
        def singleShot(msec, fn):
            pass

    class QUrl:
        @staticmethod
        def fromLocalFile(path):
            return path

    qtcore = sys.modules['PySide6.QtCore']
    qtcore.QObject = QObject
    qtcore.QEventLoop = QEventLoop
    qtcore.QTimer = QTimer
    qtcore.QUrl = QUrl
    qtcore.Signal = _Signal
    qtcore.Slot = Slot

    class _Widget:
        def __init__(self, *args, **kwargs):
            pass

        def __getattr__(self, nombre):
            def _nada(*args, **kwargs):
                return None
            return _nada

    qtwidgets = sys.modules['PySide6.QtWidgets']
    qtwidgets.QApplication = _Widget
    qtwidgets.QDialog = _Widget
    qtwidgets.QFileDialog = _Widget
    qtwidgets.QHBoxLayout = _Widget
    qtwidgets.QLabel = _Widget
    qtwidgets.QMainWindow = _Widget
    qtwidgets.QPushButton = _Widget
    qtwidgets.QVBoxLayout = _Widget

    sys.modules['PySide6.QtGui'].QDesktopServices = _Widget
    sys.modules['PySide6.QtWebChannel'].QWebChannel = _Widget
    sys.modules['PySide6.QtWebEngineCore'].QWebEnginePage = _Widget
    sys.modules['PySide6.QtWebEngineCore'].QWebEngineSettings = _Widget
    sys.modules['PySide6.QtWebEngineWidgets'].QWebEngineView = _Widget


def _cargar_webstudio():
    _instalar_stubs_qt()
    import ui.webstudio as webstudio
    return webstudio


def _esperar(condicion, timeout=10.0):
    fin = time.monotonic() + timeout
    while time.monotonic() < fin:
        if condicion():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def backend(tmp_path, monkeypatch):
    """`Backend` sin `__init__`, con base de datos real y vacía, y un motor
    simulado que se inyecta por test."""
    monkeypatch.setattr(storage_module, 'DB', tmp_path / 'mateo.db')
    webstudio = _cargar_webstudio()
    monkeypatch.setattr(webstudio, 'build_context', lambda *a, **k: [])
    store = storage_module.Store()
    cid = store.new_chat()
    obj = webstudio.Backend.__new__(webstudio.Backend)
    obj.window = SimpleNamespace()
    obj.attachments = []
    obj._previews = {}
    obj.emit_state = lambda: None
    obj.notice = SimpleNamespace(emit=lambda *a: None)
    obj.failed = SimpleNamespace(emit=lambda *a: None)
    obj.finished = SimpleNamespace(emit=lambda *a: None)
    obj.tool_mode = 'auto'
    obj.project = None
    obj.cid = cid
    obj.lock = threading.Lock()
    obj.stop_event = threading.Event()
    obj.cfg = {'tools_enabled': False, 'autoname': False}
    obj.db = store
    obj.token = SimpleNamespace(emit=lambda *a: None)
    obj.streamReset = SimpleNamespace(emit=lambda *a: None)
    obj.toolUsed = SimpleNamespace(emit=lambda *a: None)
    obj._store = store
    obj._cid = cid
    yield obj
    store.close()


def _con_motor(backend, chat):
    backend.ai = SimpleNamespace(
        models=lambda: ['mateo-general-7b-q5_k_m'],
        active=None,
        process=None,
        chat=chat,
    )


# ------------------------------------------------------------------- Store
def test_add_message_devuelve_id_y_update_persiste_tras_reabrir(tmp_path, monkeypatch):
    """El mecanismo en el que se apoya el autoguardado: `add_message`
    devuelve el id, `update_message` lo reescribe con commit, y al cerrar
    y reabrir la base (lo que pasa tras matar el proceso) el texto parcial
    sigue ahí."""
    monkeypatch.setattr(storage_module, 'DB', tmp_path / 'mateo.db')
    store = storage_module.Store()
    cid = store.new_chat()
    store.add_message(cid, 'user', 'hola')
    mid = store.add_message(cid, 'assistant', '')
    assert isinstance(mid, str) and mid
    store.update_message(mid, 'Hola MA')
    store.update_message(mid, 'Hola MATEO')
    store.close()
    reabierta = storage_module.Store()
    try:
        mensajes = reabierta.messages(cid)
    finally:
        reabierta.close()
    assert [m['content'] for m in mensajes] == ['hola', 'Hola MATEO']


def test_delete_message_retira_el_marcador_vacio(tmp_path, monkeypatch):
    monkeypatch.setattr(storage_module, 'DB', tmp_path / 'mateo.db')
    store = storage_module.Store()
    try:
        cid = store.new_chat()
        store.add_message(cid, 'user', 'hola')
        mid = store.add_message(cid, 'assistant', '')
        store.delete_message(mid)
        assert [m['role'] for m in store.messages(cid)] == ['user']
    finally:
        store.close()


# -------------------------------------------------------------------- send
def test_send_guarda_parcial_si_la_generacion_falla(backend):
    """El motor emite tokens y luego falla: lo generado hasta el fallo debe
    quedar guardado en disco, no perderse con el fallo."""
    fallos = []
    backend.failed = SimpleNamespace(emit=fallos.append)

    def chat_lento(*args, **kwargs):
        on_token = args[4]
        on_token('Hola ')
        time.sleep(0.7)  # pasa el tope de 0,5 s del autoguardado
        on_token('MATEO')
        time.sleep(0.7)
        raise RuntimeError('corte simulado')

    _con_motor(backend, chat_lento)
    backend.send('hola', 'mateo-general-7b-q5_k_m')
    assert _esperar(lambda: bool(fallos)), 'el fallo de generación no llegó'
    assert 'corte simulado' in fallos[0]
    mensajes = backend._store.messages(backend._cid)
    assert [m['role'] for m in mensajes] == ['user', 'assistant']
    assert mensajes[1]['content'] == 'Hola MATEO'


def test_send_guarda_respuesta_completa_al_terminar(backend):
    """Camino feliz: al terminar, el mensaje del asistente es el resultado
    completo y no queda ningún marcador vacío."""
    terminados = []
    backend.finished = SimpleNamespace(emit=terminados.append)

    def chat_ok(*args, **kwargs):
        on_token = args[4]
        on_token('Respuesta ')
        on_token('completa.')
        return 'Respuesta completa.'

    _con_motor(backend, chat_ok)
    backend.send('hola', 'mateo-general-7b-q5_k_m')
    assert _esperar(lambda: bool(terminados)), 'la generación no terminó'
    mensajes = backend._store.messages(backend._cid)
    assert [m['role'] for m in mensajes] == ['user', 'assistant']
    assert mensajes[1]['content'] == 'Respuesta completa.'
    assert terminados == ['Respuesta completa.']


def test_send_sin_tokens_borra_el_marcador_vacio(backend):
    """El motor falla antes de emitir nada: el chat queda solo con el
    mensaje del usuario, sin una burbuja vacía del asistente."""
    fallos = []
    backend.failed = SimpleNamespace(emit=fallos.append)

    def chat_roto(*args, **kwargs):
        raise RuntimeError('el motor no arranca')

    _con_motor(backend, chat_roto)
    backend.send('hola', 'mateo-general-7b-q5_k_m')
    assert _esperar(lambda: bool(fallos)), 'el fallo de generación no llegó'
    mensajes = backend._store.messages(backend._cid)
    assert [m['role'] for m in mensajes] == ['user']
    assert mensajes[0]['content'] == 'hola'


# ------------------------------------------- reinicio tras usar herramientas
def test_send_descarta_el_preambulo_si_la_segunda_ronda_falla(backend):
    """[1.7.8 H-01] El motor emite un preámbulo, usa una herramienta y
    reinicia el stream; si la segunda ronda falla, lo guardado debe ser
    solo lo de la segunda ronda, sin el preámbulo descartado."""
    fallos = []
    backend.failed = SimpleNamespace(emit=fallos.append)

    def chat_con_herramienta(*args, **kwargs):
        on_token = args[4]
        on_reset = kwargs['on_reset']
        on_token('Preámbulo ')
        time.sleep(0.7)  # se guarda en disco antes del reinicio
        on_token('descartado. ')
        time.sleep(0.7)
        on_reset()
        on_token('Respuesta real.')
        time.sleep(0.7)
        raise RuntimeError('falla en segunda ronda')

    _con_motor(backend, chat_con_herramienta)
    backend.send('hola', 'mateo-general-7b-q5_k_m')
    assert _esperar(lambda: bool(fallos)), 'el fallo de generación no llegó'
    assert 'falla en segunda ronda' in fallos[0]
    mensajes = backend._store.messages(backend._cid)
    assert [m['role'] for m in mensajes] == ['user', 'assistant']
    assert mensajes[1]['content'] == 'Respuesta real.'
    assert 'Preámbulo' not in mensajes[1]['content']


def test_send_borra_el_marcador_si_la_segunda_ronda_no_produce_nada(backend):
    """[1.7.8 H-01] Preámbulo ya guardado en disco, reinicio por uso de
    herramientas y segunda ronda que falla sin emitir nada: no debe quedar
    ni el preámbulo ni una burbuja vacía del asistente."""
    fallos = []
    backend.failed = SimpleNamespace(emit=fallos.append)

    def chat_solo_preambulo(*args, **kwargs):
        on_token = args[4]
        on_reset = kwargs['on_reset']
        on_token('Preámbulo ')
        time.sleep(0.7)  # se guarda en disco antes del reinicio
        on_token('descartado.')
        time.sleep(0.7)
        on_reset()
        raise RuntimeError('falla sin segunda ronda')

    _con_motor(backend, chat_solo_preambulo)
    backend.send('hola', 'mateo-general-7b-q5_k_m')
    assert _esperar(lambda: bool(fallos)), 'el fallo de generación no llegó'
    assert 'falla sin segunda ronda' in fallos[0]
    mensajes = backend._store.messages(backend._cid)
    assert [m['role'] for m in mensajes] == ['user']
    assert mensajes[0]['content'] == 'hola'
