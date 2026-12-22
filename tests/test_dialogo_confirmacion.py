"""Pruebas del diálogo de confirmación propio (MATEO 1.4.5, arreglo 2).

`QMessageBox.question` en `trashChat` y `purgeChat` era un diálogo Qt blanco
con botones «Yes/No» en inglés. Ahora es un `QDialog` propio, en español
(«Sí, mover» / «Sí, borrar» / «Cancelar») y con los colores del tema actual
de la app (claro/oscuro), que el backend lee de la página web
(`localStorage`, clave `mateoTema`).

Los demás `QMessageBox.question` del archivo (Developer, modelos, etc.)
se convirtieron en la 1.7.7 al mismo diálogo propio en español: estas
pruebas lo dejan atado para que nadie vuelva a introducir un diálogo
nativo en inglés sin decidirlo.

Como en `test_nuevo_chat.py`, Qt va simulado (esta VM no tiene `libEGL.so.1`
y `QtWidgets` no carga). El cargador con stubs se duplica aquí a propósito
para que cada archivo de tests sea autocontenido: `tests/` es un paquete y
el import entre archivos de tests no resuelve al correr pytest.
"""
import ast
import re
import sys
import types
from pathlib import Path

import pytest


def _cargar_webstudio():
    """Importa `ui/webstudio` con módulos Qt simulados (ver test_nuevo_chat).

    Los stubs se instalan SIEMPRE, no solo cuando Qt aún no está cargado:
    si otro archivo de tests ya importó Qt real (p. ej. `core.dev_agent`
    lo importa al cargar y corre antes en la suite), el cargador viejo se
    saltaba los stubs y el `webstudio` real no tenía `QPushButton.creados`
    → los 4 errores de orden. Ahora los atributos Qt se sobrescriben en
    los módulos ya cargados y los nombres Qt del propio `webstudio` se
    parchean con los stubs, así que los tests no dependen del orden.
    """
    if 'PySide6.QtCore' not in sys.modules:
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

    class _FileDialog(_Widget):
        """Diálogo de archivos simulado con los métodos reales como
        atributos de clase: `monkeypatch.setattr` exige que el atributo
        exista para sobrescribirlo (el `_Widget` genérico solo resuelve
        atributos en la instancia, no en la clase). Sin diálogo, no hay
        selección: devuelve vacío, como «Cancelar»."""

        @staticmethod
        def getOpenFileNames(*args, **kwargs):
            return ([], '')

        @staticmethod
        def getOpenFileName(*args, **kwargs):
            return ('', '')

        @staticmethod
        def getSaveFileName(*args, **kwargs):
            return ('', '')

        @staticmethod
        def getExistingDirectory(*args, **kwargs):
            return ''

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
    qtwidgets.QFileDialog = _FileDialog
    qtwidgets.QHBoxLayout = _Widget
    qtwidgets.QLabel = _Widget
    qtwidgets.QMainWindow = _Widget
    qtwidgets.QMessageBox = QMessageBox
    qtwidgets.QPushButton = QPushButton
    qtwidgets.QVBoxLayout = _Widget

    sys.modules['PySide6.QtWebChannel'].QWebChannel = _Widget
    sys.modules['PySide6.QtWebEngineCore'].QWebEngineSettings = _Widget
    sys.modules['PySide6.QtWebEngineWidgets'].QWebEngineView = _Widget
    import ui.webstudio as webstudio
    # Parchea los nombres Qt del módulo: si `ui.webstudio` ya estaba
    # importado con Qt real (otro archivo de tests importó Qt antes), sus
    # globales seguirían apuntando a las clases reales: sin `creados` y sin
    # QApplication crear un QDialog fallaría. Con los stubs, los tests no
    # dependen del orden de ejecución de la suite.
    for _nombre, _stub in {
        'QObject': QObject, 'QEventLoop': QEventLoop, 'QTimer': QTimer,
        'QUrl': QUrl, 'Signal': _Signal, 'Slot': Slot,
        'QApplication': _Widget, 'QDialog': QDialog,
        'QFileDialog': _FileDialog, 'QHBoxLayout': _Widget, 'QLabel': _Widget,
        'QMainWindow': _Widget, 'QMessageBox': QMessageBox,
        'QPushButton': QPushButton, 'QVBoxLayout': _Widget,
        'QWebChannel': _Widget, 'QWebEngineSettings': _Widget,
        'QWebEngineView': _Widget,
    }.items():
        setattr(webstudio, _nombre, _stub)
    return webstudio

ROOT = Path(__file__).resolve().parents[1]
PY = (ROOT / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
CSS = (ROOT / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')


class _Pagina:
    """Página web simulada: responde al `runJavaScript` como la real."""

    def __init__(self, tema='dark'):
        self.tema = tema

    def runJavaScript(self, js, callback):
        assert 'mateoTema' in js
        callback(self.tema)


class _Vista:
    def __init__(self, pagina):
        self._pagina = pagina

    def page(self):
        return self._pagina


class _Ventana:
    def __init__(self, tema='dark'):
        self.web = _Vista(_Pagina(tema))


@pytest.fixture
def backend():
    webstudio = _cargar_webstudio()
    obj = webstudio.Backend.__new__(webstudio.Backend)
    obj.window = _Ventana('light')
    obj.db = None
    obj.emit_state = lambda: None
    webstudio.QDialog.resultado_exec = webstudio.QDialog.Accepted
    webstudio.QPushButton.creados.clear()
    yield obj


# ------------------------------------------------------------ hoja de estilos
def test_hoja_oscura_usa_colores_del_tema_oscuro():
    webstudio = _cargar_webstudio()
    hoja = webstudio._hoja_confirmacion('dark')
    assert '#241d15' in hoja  # superficie cálida 1.7.61
    assert '#f3ead9' in hoja  # texto
    assert '#e3c07f' in hoja  # acento dorado de confirmar
    assert '#3b5bdb' not in hoja  # ese acento era del tema claro anterior


def test_hoja_sin_modo_blanco_cae_a_oscuro_calido():
    # 1.7.61: 'light' ya no existe; cualquier tema da oscuro cálido.
    webstudio = _cargar_webstudio()
    assert webstudio._hoja_confirmacion('light') == webstudio._hoja_confirmacion('dark')
    assert 'light' not in webstudio._TEMAS_DIALOGO


def test_hoja_peligro_usa_rojo_para_borrado_definitivo():
    webstudio = _cargar_webstudio()
    hoja = webstudio._hoja_confirmacion('dark', peligro=True)
    assert '#fb7185' in hoja  # --danger de la app
    assert webstudio._hoja_confirmacion('dark').count('#e3c07f') >= 1


def test_hoja_tema_desconocido_cae_a_oscuro():
    webstudio = _cargar_webstudio()
    assert webstudio._hoja_confirmacion('raro') == webstudio._hoja_confirmacion('dark')


def test_colores_sincronizados_con_app_css():
    """Si alguien cambia un token en `app.css`, este test obliga a decidir si
    el diálogo de Qt cambia con él."""
    def tokens(bloque):
        return dict(re.findall(r'--([\w-]+):\s*([^;]+);', bloque))
    oscuro_css = tokens(re.search(r':root\s*\{(.*?)\}', CSS, re.S).group(1))
    webstudio = _cargar_webstudio()
    for tema, css in (('dark', oscuro_css),):
        colores = webstudio._TEMAS_DIALOGO[tema]
        assert colores['texto'] == css['text'].strip()
        assert colores['atenuado'] == css['muted'].strip()
        assert colores['acento'] == css['accent'].strip()
        assert colores['tinta_acento'] == css['accent-ink'].strip()
    # --danger solo se define en :root (oscuro); vale para los dos temas.
    assert webstudio._TEMAS_DIALOGO['dark']['peligro'] == oscuro_css['danger'].strip()


# ------------------------------------------------------------------- diálogo
def test_confirmar_aceptar_devuelve_true_y_usa_el_tema_de_la_pagina(backend):
    webstudio = _cargar_webstudio()
    assert backend._confirmar('Mover a la papelera', '¿Mover «X» a la papelera?',
                              'Sí, mover') is True
    dialogo = webstudio.QDialog.ultimo
    assert dialogo.titulo == 'Mover a la papelera'
    assert '#241d15' in dialogo.hoja  # 1.7.61 siempre oscuro cálido
    textos = [b.texto for b in webstudio.QPushButton.creados]
    assert textos == ['Sí, mover', 'Cancelar']


def test_confirmar_cancelar_devuelve_false(backend):
    webstudio = _cargar_webstudio()
    webstudio.QDialog.resultado_exec = webstudio.QDialog.Rejected
    assert backend._confirmar('Borrar definitivamente', 'Se eliminará para siempre.',
                              'Sí, borrar', peligro=True) is False
    dialogo = webstudio.QDialog.ultimo
    assert '#fb7185' in dialogo.hoja  # borrado irreversible, en rojo
    textos = [b.texto for b in webstudio.QPushButton.creados]
    assert textos == ['Sí, borrar', 'Cancelar']


def test_tema_web_siempre_oscuro_sin_modo_blanco(backend):
    # 1.7.61: aunque la página guardara 'light', manda oscuro cálido.
    assert backend._tema_web() == 'dark'
    backend.window = _Ventana('dark')
    assert backend._tema_web() == 'dark'


def test_tema_web_sin_pagina_cae_a_oscuro(backend):
    backend.window = object()  # sin .web: como en las pruebas, sin vista
    assert backend._tema_web() == 'dark'
    backend.window = _Ventana('oscuro')  # valor no válido
    assert backend._tema_web() == 'dark'


# -------------------------------------------------------------------- alcance
def _cuerpo_funcion(nombre):
    tree = ast.parse(PY)
    backend = next(n for n in tree.body
                   if isinstance(n, ast.ClassDef) and n.name == 'Backend')
    funcion = next(n for n in backend.body
                   if isinstance(n, ast.FunctionDef) and n.name == nombre)
    return ast.get_source_segment(PY, funcion)


def test_trash_y_purge_usan_el_dialogo_propio():
    for nombre in ('trashChat', 'purgeChat'):
        cuerpo = _cuerpo_funcion(nombre)
        assert '_confirmar' in cuerpo, f'{nombre} no usa el diálogo propio'
        assert 'QMessageBox' not in cuerpo, f'{nombre} sigue usando QMessageBox'


def test_todas_las_confirmaciones_usan_el_dialogo_propio():
    """1.7.7: los 12 `QMessageBox.question` que quedaban (Developer,
    modelos, conocimiento) se convirtieron al diálogo propio en español.

    El pin anterior (`test_los_demas_question_siguen_fuera_de_alcance`)
    ataba lo contrario a propósito; se sustituye deliberadamente en esta
    versión. La comprobación es por AST (llamadas reales), no por texto:
    la docstring de `_confirmar` sigue mencionando `QMessageBox.question`
    como lo que sustituye, y eso no es una llamada.
    """
    metodos = ('removeDocument', 'clearKnowledge', 'applyChanges',
               'runArtifact', 'applyAndTestChanges', 'undoChanges',
               'runTests', 'deleteModel', 'installCatalog', 'install',
               'installImageModel', 'installRepoFile')
    for nombre in metodos:
        cuerpo = _cuerpo_funcion(nombre)
        assert '_confirmar' in cuerpo, f'{nombre} no usa el diálogo propio'
        assert 'QMessageBox' not in cuerpo, f'{nombre} sigue usando QMessageBox'
    tree = ast.parse(PY)
    llamadas = [n for n in ast.walk(tree)
                if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == 'question'
                and isinstance(n.func.value, ast.Name)
                and n.func.value.id == 'QMessageBox']
    assert llamadas == [], 'queda una llamada a QMessageBox.question en webstudio.py'
