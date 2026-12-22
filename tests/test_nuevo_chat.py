"""Pruebas de la guardia anti-doble-chat (MATEO 1.4.5, arreglo 3).

Un doble clic en «Nueva conversación» creaba DOS chats con 1 s de diferencia
en la base de datos. La guardia vive en `Backend.newChat`: si el último chat
se creó hace menos de `NUEVO_CHAT_INTERVALO_MIN` (1,5 s) y sigue existiendo,
el segundo `newChat` devuelve ese mismo chat. El frontend también deshabilita
el botón; esto es la segunda línea de defensa.

`ui/webstudio.py` no se puede importar tal cual en esta VM (QtWidgets exige
`libEGL.so.1`, que no está), así que se importa con módulos Qt simulados,
igual que `test_ui.py` y `test_regresiones_142.py` evitan importar la UI real.
La base de datos sí es real (`core.storage.Store`).
"""
import sys
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PY = (ROOT / 'ui' / 'webstudio.py').read_text(encoding='utf-8')


def _instalar_stubs_qt():
    """Simula lo justo de PySide6 para importar `ui/webstudio` sin Qt real."""
    if 'PySide6.QtCore' in sys.modules:
        return
    for nombre in ('PySide6', 'PySide6.QtCore', 'PySide6.QtWidgets',
                   'PySide6.QtWebChannel', 'PySide6.QtWebEngineCore',
                   'PySide6.QtWebEngineWidgets'):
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

    class _SignalLike:
        def __init__(self):
            self.conectado = None

        def connect(self, fn):
            self.conectado = fn

    class QPushButton(_Widget):
        creados = []

        def __init__(self, texto='', padre=None):
            super().__init__()
            self.texto = texto
            self.clicked = _SignalLike()
            QPushButton.creados.append(self)

    class QDialog(_Widget):
        Accepted = 1
        Rejected = 0
        resultado_exec = Accepted
        ultimo = None

        def __init__(self, padre=None):
            super().__init__()
            self.padre = padre
            self.hoja = ''
            QDialog.ultimo = self

        def setStyleSheet(self, hoja):
            self.hoja = hoja

        def setWindowTitle(self, titulo):
            self.titulo = titulo

        def exec(self):
            return QDialog.resultado_exec

    class QMessageBox:
        Yes = 1
        No = 2

        @staticmethod
        def question(*args, **kwargs):
            return QMessageBox.No

    qtwidgets = sys.modules['PySide6.QtWidgets']
    qtwidgets.QApplication = _Widget
    qtwidgets.QDialog = QDialog
    qtwidgets.QFileDialog = _Widget
    qtwidgets.QHBoxLayout = _Widget
    qtwidgets.QLabel = _Widget
    qtwidgets.QMainWindow = _Widget
    qtwidgets.QMessageBox = QMessageBox
    qtwidgets.QPushButton = QPushButton
    qtwidgets.QVBoxLayout = _Widget

    sys.modules['PySide6.QtWebChannel'].QWebChannel = _Widget
    sys.modules['PySide6.QtWebEngineCore'].QWebEngineSettings = _Widget
    sys.modules['PySide6.QtWebEngineWidgets'].QWebEngineView = _Widget


def _cargar_webstudio():
    _instalar_stubs_qt()
    import ui.webstudio as webstudio
    return webstudio


@pytest.fixture
def backend(tmp_path, monkeypatch):
    """Un `Backend` sin `__init__` (que levantaría motor e índices), con una
    base de datos real y vacía, y `emit_state` anulado."""
    import core.storage as storage_module
    monkeypatch.setattr(storage_module, 'DB', tmp_path / 'mateo.db')
    webstudio = _cargar_webstudio()
    store = storage_module.Store()
    obj = webstudio.Backend.__new__(webstudio.Backend)
    obj.db = store
    obj.cid = ''
    obj._ultimo_nuevo_chat = 0.0
    obj._ultimo_nuevo_chat_id = None
    obj.emit_state = lambda: None
    yield obj
    store.close()


def test_doble_newchat_crea_un_solo_chat(backend):
    """El bug original: dos `newChat` seguidos (doble clic) → un solo chat."""
    backend.newChat()
    primero = backend.cid
    backend.newChat()
    assert backend.cid == primero
    assert len(backend.db.chats()) == 1


def test_newchat_tras_el_intervalo_crea_otro_chat(backend):
    # Con mensajes: al caducar la guardia, `newChat` crea otro. (Sin
    # mensajes manda la regla del chat vacío, que reutiliza el actual.)
    backend.newChat()
    primero = backend.cid
    backend.db.add_message(primero, 'user', 'hola')
    backend._ultimo_nuevo_chat = time.monotonic() - 2.0
    backend.newChat()
    assert backend.cid != primero
    assert len(backend.db.chats()) == 2


def test_newchat_si_el_anterior_fue_a_papelera_crea_otro(backend):
    """Si el usuario movió el chat a la papelera en esos 1,5 s, devolverlo
    sería resucitar un chat borrado: se crea uno nuevo."""
    backend.newChat()
    primero = backend.cid
    backend.db.trash(primero)
    backend.newChat()
    assert backend.cid != primero
    assert len(backend.db.chats()) == 1


def test_newchat_reutiliza_el_actual_vacio_con_guardia_caducada(backend):
    """Fallo G (1.5.1), con base de datos real: el chat automático se crea
    al arrancar y la UI tarda ~74 s en ser usable; al primer clic la
    guardia de 1,5 s ya caducó. Con el chat actual vacío, `newChat` debe
    quedarse en él y no crear un segundo chat vacío."""
    backend.newChat()
    primero = backend.cid
    backend._ultimo_nuevo_chat = time.monotonic() - 74.0
    backend.newChat()
    assert backend.cid == primero
    assert len(backend.db.chats()) == 1


def test_newchat_con_mensajes_crea_otro_con_guardia_caducada(backend):
    """Con mensajes en el chat actual, caducar la guardia sí crea otro."""
    backend.newChat()
    primero = backend.cid
    backend.db.add_message(primero, 'user', 'hola')
    backend._ultimo_nuevo_chat = time.monotonic() - 74.0
    backend.newChat()
    assert backend.cid != primero
    assert len(backend.db.chats()) == 2


def test_intervalo_minimo_es_1_5_segundos():
    webstudio = _cargar_webstudio()
    assert webstudio.NUEVO_CHAT_INTERVALO_MIN == 1.5


def test_init_inicializa_el_estado_de_la_guardia():
    """Sin esto, el primer `newChat` en la app real rompería con
    `AttributeError` (las pruebas de arriba lo ponen a mano)."""
    assert 'self._ultimo_nuevo_chat = 0.0' in PY
    assert 'self._ultimo_nuevo_chat_id = None' in PY
