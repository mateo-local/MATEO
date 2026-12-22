"""Pruebas de los 21 hallazgos de la revision profesional de la 1.7.16
(1.7.17). Cada arreglo lleva su regresion; los controles negativos se
hicieron revirtiendo el arreglo (ver CHANGELOG 1.7.17).

El cargador de `ui/webstudio` con Qt simulado se copia aqui a proposito
para que el archivo sea autocontenido (misma convencion que
tests/test_dialogo_confirmacion.py): no depende del orden de la suite.
"""
import ast
import json
import re
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PY = (ROOT / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
CSS = (ROOT / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')
STORE_JS = (ROOT / 'ui' / 'react' / 'src' / 'lib' / 'store.js').read_text(encoding='utf-8')
WELCOME = (ROOT / 'ui' / 'react' / 'src' / 'components' / 'Welcome.jsx').read_text(encoding='utf-8')
MODELS_JSX = (ROOT / 'ui' / 'react' / 'src' / 'pages' / 'Models.jsx').read_text(encoding='utf-8')


_AUSENTE = object()
_SNAPSHOT_WS = None


def _restaurar_qt():
    """Devuelve los globales de `ui.webstudio` a su estado anterior al
    stub. Solo se tocan los globales del modulo, nunca los modulos reales
    de PySide6 ni sys.modules: asi los archivos que corren despues siguen
    importando el QUrl real."""
    global _SNAPSHOT_WS
    if _SNAPSHOT_WS is None:
        return
    import ui.webstudio as webstudio
    for attr, valor in _SNAPSHOT_WS.items():
        if valor is _AUSENTE:
            try:
                delattr(webstudio, attr)
            except AttributeError:
                pass
        else:
            setattr(webstudio, attr, valor)
    _SNAPSHOT_WS = None


@pytest.fixture(autouse=True)
def _restaurar_qt_despues():
    yield
    _restaurar_qt()


def _cargar_webstudio():
    """Importa `ui/webstudio` con PySide6 REAL y parchea solo sus
    globales con stubs (QDialog, QFileDialog, QEventLoop...).

    Importar PySide6 no necesita QApplication; instanciar sus widgets
    si, por eso los metodos que abren dialogos usan los stubs. Los
    valores originales se guardan la primera vez que se llama en cada
    test y `_restaurar_qt` (fixture autouse) los devuelve al terminar.
    """
    global _SNAPSHOT_WS
    import PySide6.QtCore  # noqa: F401
    import PySide6.QtGui  # noqa: F401
    import PySide6.QtWebChannel  # noqa: F401
    import PySide6.QtWebEngineCore  # noqa: F401
    import PySide6.QtWebEngineWidgets  # noqa: F401
    import PySide6.QtWidgets  # noqa: F401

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

    class _Widget:
        def __init__(self, *args, **kwargs):
            pass

        def __getattr__(self, nombre):
            def _nada(*args, **kwargs):
                return None
            return _nada

    class _FileDialog(_Widget):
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

    import ui.webstudio as webstudio
    stubs = {
        'QObject': QObject, 'QEventLoop': QEventLoop, 'QTimer': QTimer,
        'QUrl': QUrl, 'Signal': _Signal, 'Slot': Slot,
        'QDesktopServices': _Widget,
        'QApplication': _Widget, 'QDialog': QDialog,
        'QFileDialog': _FileDialog, 'QHBoxLayout': _Widget, 'QLabel': _Widget,
        'QMainWindow': _Widget, 'QMessageBox': QMessageBox,
        'QPushButton': QPushButton, 'QVBoxLayout': _Widget,
        'QWebChannel': _Widget, 'QWebEngineSettings': _Widget,
        'QWebEnginePage': _Widget, 'QWebEngineView': _Widget,
    }
    if _SNAPSHOT_WS is None:
        _SNAPSHOT_WS = {nombre: getattr(webstudio, nombre, _AUSENTE)
                        for nombre in stubs}
    for _nombre, _stub in stubs.items():
        setattr(webstudio, _nombre, _stub)
    return webstudio


class _Pagina:
    def __init__(self, tema='dark'):
        self.tema = tema

    def runJavaScript(self, js, callback):
        callback(self.tema)


class _Vista:
    def __init__(self, pagina):
        self._pagina = pagina

    def page(self):
        return self._pagina


class _Ventana:
    def __init__(self, tema='dark'):
        self.web = _Vista(_Pagina(tema))


class _Emisor:
    """Senal Qt grabada: guarda lo emitido."""

    def __init__(self):
        self.emitidos = []

    def emit(self, *args):
        self.emitidos.append(args[0] if len(args) == 1 else args)


def _esperar_hasta(condicion, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condicion():
            return True
        time.sleep(0.05)
    return condicion()


@pytest.fixture
def backend():
    webstudio = _cargar_webstudio()
    obj = webstudio.Backend.__new__(webstudio.Backend)
    obj.window = _Ventana('dark')
    obj.db = None
    obj.emit_state = lambda: None
    obj.progress = _Emisor()
    obj.failed = _Emisor()
    obj.notice = _Emisor()
    webstudio.QDialog.resultado_exec = webstudio.QDialog.Accepted
    webstudio.QPushButton.creados.clear()
    yield obj


# ------------------------------------------------------- C-A1 / T1 / C-B5

def test_payload_progreso_usa_el_contrato_percent_text_con_gb():
    """C-A1: el contrato es {label, percent, text} con GB, no {label, value}."""
    webstudio = _cargar_webstudio()
    payload = webstudio._payload_progreso('Descargando modelo', int(3.2 * 1024 ** 3), int(17.28 * 1024 ** 3))
    assert set(payload) == {'label', 'percent', 'text'}
    assert payload['label'] == 'Descargando modelo'
    assert payload['percent'] == 18
    assert '3,2 GB / 17,3 GB' in payload['text']
    assert '18 %' in payload['text']
    assert 'value' not in payload


def test_install_emite_progreso_con_percent_y_text_y_completado(backend):
    """T1: `_install` emite progreso con el contrato que lee Models.jsx."""
    backend._limpiar_progreso_despues = lambda segundos=5.0: None

    def accion(installer):
        installer.progress('Descargando modelo', 3_200_000_000, 17_280_000_000)

    backend._install(accion)
    assert _esperar_hasta(lambda: len(backend.progress.emitidos) >= 2)
    parciales = [json.loads(p) for p in backend.progress.emitidos]
    assert parciales[0]['label'] == 'Descargando modelo'
    assert parciales[0]['percent'] == 18
    assert 'GB' in parciales[0]['text']
    assert parciales[-1] == {'label': 'Instalación completada',
                             'percent': 100, 'text': 'Listo'}


def test_install_limpia_el_progreso_al_fallar(backend):
    """C-B5: tras un fallo el progreso se limpia (null) y llega el error."""
    def accion(installer):
        raise RuntimeError('corte de red')

    backend._install(accion)
    assert _esperar_hasta(lambda: backend.failed.emitidos)
    assert 'null' in backend.progress.emitidos
    assert 'corte de red' in backend.failed.emitidos[0]


def test_install_repo_file_usa_el_mismo_contrato():
    """C-A1: `installRepoFile` comparte el contrato (fuente, sin duplicar)."""
    arbol = ast.parse(PY)
    backend_cls = next(n for n in arbol.body
                       if isinstance(n, ast.ClassDef) and n.name == 'Backend')
    for nombre in ('_install', 'installRepoFile', 'installImageModel'):
        metodo = next(n for n in backend_cls.body
                      if isinstance(n, ast.FunctionDef) and n.name == nombre)
        fuente = ast.get_source_segment(PY, metodo)
        assert "'value'" not in fuente and '"value"' not in fuente, nombre
        assert '_emitir_progreso' in fuente or '_payload_progreso' in fuente, nombre


# ------------------------------------------------------------- C-A2 / C-B2

class _MotorFalso:
    def __init__(self, activo='modelo'):
        self.active = activo
        self.paradas = []
        self.manager = self

    def stop(self, force=False):
        self.paradas.append(force)

    def delete(self, name):
        self.borrados = getattr(self, 'borrados', []) + [name]


def test_delete_model_para_el_motor_con_force_con_api_publicada(backend):
    """C-A2: borrar el modelo activo para el motor con force=True."""
    motor = _MotorFalso(activo='modelo')
    backend.ai = motor
    backend.deleteModel('modelo')
    assert _esperar_hasta(lambda: getattr(motor, 'borrados', []))
    assert motor.paradas == [True]
    assert motor.borrados == ['modelo']


def test_stop_engine_para_el_motor_con_force(backend):
    """C-A2: «Detener motor» tambien fuerza la parada con la API publicada."""
    motor = _MotorFalso()
    backend.ai = motor
    backend.stopEngine()
    assert _esperar_hasta(lambda: motor.paradas)
    assert motor.paradas == [True]
    assert 'Motor detenido' in backend.notice.emitidos[0]


def test_importaciones_borrado_y_parada_van_en_hilo():
    """C-B2: nada de copias de GB ni paradas en el hilo de la interfaz."""
    arbol = ast.parse(PY)
    backend_cls = next(n for n in arbol.body
                       if isinstance(n, ast.ClassDef) and n.name == 'Backend')
    for nombre in ('importModel', 'importRuntime', 'deleteModel', 'stopEngine'):
        metodo = next(n for n in backend_cls.body
                      if isinstance(n, ast.FunctionDef) and n.name == nombre)
        fuente = ast.get_source_segment(PY, metodo)
        assert 'threading.Thread' in fuente, nombre


# ------------------------------------------------------------- C-B3

class _MotorAvanzado:
    def __init__(self):
        self.limites = []
        self.process = None

    def set_context_limit(self, value):
        self.limites.append(value)
        return False


def test_save_advanced_rechaza_valores_no_numericos(backend, monkeypatch):
    """C-B3: un valor no numerico emite failed y no guarda nada."""
    webstudio = _cargar_webstudio()
    monkeypatch.setattr(webstudio, 'save_settings', lambda v: v)
    monkeypatch.setattr(webstudio, 'audit', lambda *a: None)
    backend.cfg = {'temperature': 0.7, 'top_p': 0.95, 'repeat_penalty': 1.1,
                   'max_tokens': 2048, 'num_ctx': 8192}
    backend.ai = _MotorAvanzado()
    backend.saveAdvanced('no-numero', 0.9, 1.1, 2048, 8192)
    assert backend.failed.emitidos
    assert 'números' in backend.failed.emitidos[0]
    assert backend.cfg['temperature'] == 0.7
    assert not backend.notice.emitidos


def test_save_advanced_acota_a_los_rangos_validos(backend, monkeypatch):
    """C-B3: los valores fuera de rango se acotan en vez de romper."""
    webstudio = _cargar_webstudio()
    monkeypatch.setattr(webstudio, 'save_settings', lambda v: v)
    monkeypatch.setattr(webstudio, 'audit', lambda *a: None)
    backend.cfg = {'temperature': 0.7, 'top_p': 0.95, 'repeat_penalty': 1.1,
                   'max_tokens': 2048, 'num_ctx': 8192}
    backend.ai = _MotorAvanzado()
    backend.saveAdvanced(9.9, 0.9, 1.1, 2048, 8192)
    assert backend.cfg['temperature'] == 2.0
    assert not backend.failed.emitidos
    assert backend.notice.emitidos == ['Parámetros guardados']


# ------------------------------------------------------------- C-M1

class _RespuestaFalsa:
    def __init__(self, total, trozos, status=200):
        self.headers = {'content-length': str(total)}
        self.status_code = status
        self._trozos = list(trozos)

    def raise_for_status(self):
        pass

    def iter_content(self, tamano):
        yield from self._trozos

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _get_truncado_y_reanudado():
    """Primera llamada: 4000 de 10000 bytes (corte limpio). Segunda, con
    Range: los 6000 restantes. Simula un servidor que si reanuda."""
    llamadas = {'n': 0}

    def get(url, stream=True, timeout=None, headers=None, allow_redirects=True):
        llamadas['n'] += 1
        if headers and 'Range' in headers:
            return _RespuestaFalsa(6000, [b'x' * 6000], status=206)
        return _RespuestaFalsa(10000, [b'x' * 4000])

    return get


def test_download_rechaza_y_reintenta_la_descarga_truncada(tmp_path, monkeypatch):
    """C-M1: un corte limpio no instala un archivo corto."""
    import services.downloader as dl
    monkeypatch.setattr(dl, 'MAX_RETRIES', 2)
    monkeypatch.setattr(dl, 'BACKOFF_BASE', 0)
    monkeypatch.setattr(dl, 'audit', lambda *a: None)
    monkeypatch.setattr(dl.requests, 'get', _get_truncado_y_reanudado())
    instalador = dl.Installer()
    destino = tmp_path / 'modelo.gguf'
    instalador._download('https://ejemplo/modelo.gguf', destino, 'Modelo')
    assert destino.exists()
    assert destino.stat().st_size == 10000


def test_download_aborta_si_nunca_llega_completa(tmp_path, monkeypatch):
    """C-M1 (control): si todos los intentos quedan cortos, no se instala."""
    import services.downloader as dl
    monkeypatch.setattr(dl, 'MAX_RETRIES', 2)
    monkeypatch.setattr(dl, 'BACKOFF_BASE', 0)
    monkeypatch.setattr(dl, 'audit', lambda *a: None)

    def get_siempre_corto(url, stream=True, timeout=None, headers=None,
                          allow_redirects=True):
        return _RespuestaFalsa(10000, [b'x' * 4000])

    monkeypatch.setattr(dl.requests, 'get', get_siempre_corto)
    instalador = dl.Installer()
    destino = tmp_path / 'modelo.gguf'
    with pytest.raises(RuntimeError, match='incompleta'):
        instalador._download('https://ejemplo/modelo.gguf', destino, 'Modelo')
    assert not destino.exists()


# ------------------------------------------------------------- C-M2

def _leer(url, timeout=5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status, resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode('utf-8', 'replace')


def test_vista_previa_deniega_archivos_sensibles(tmp_path):
    """C-M2: .env, bases de datos, claves y settings.json son 404."""
    from services.vista_previa import detener_servidor, iniciar_servidor
    (tmp_path / 'index.html').write_text('<h1>Hola</h1>', encoding='utf-8')
    (tmp_path / 'app.js').write_text('console.log(1);', encoding='utf-8')
    (tmp_path / '.env').write_text('CLAVE=secreta', encoding='utf-8')
    (tmp_path / '.env.local').write_text('CLAVE=secreta', encoding='utf-8')
    (tmp_path / 'datos.db').write_text('base de datos', encoding='utf-8')
    (tmp_path / 'clave.key').write_text('clave privada', encoding='utf-8')
    (tmp_path / 'settings.json').write_text('{"api_key": "secreta"}', encoding='utf-8')
    (tmp_path / '.git').mkdir()
    (tmp_path / '.git' / 'config').write_text('repo', encoding='utf-8')
    try:
        url, _ = iniciar_servidor(tmp_path)
        assert _leer(url + '/')[0] == 200
        assert _leer(url + '/app.js')[0] == 200
        for ruta in ('/.env', '/.env.local', '/datos.db', '/clave.key',
                     '/settings.json', '/.git/config'):
            codigo, cuerpo = _leer(url + ruta)
            assert codigo == 404, ruta
            assert 'secreta' not in cuerpo
    finally:
        detener_servidor()


# ------------------------------------------------------------- C-M3

def test_stop_responde_mientras_start_espera_salud():
    """C-M3: con el arranque esperando /health, stop() no se bloquea.

    Control negativo: con el lock retenido todo el arranque (1.7.16),
    stop() tardaba lo mismo que el intento (~3 s) y este test fallaba.
    """
    import collections
    from core.engine import EngineError, LocalEngine

    class _Gestor:
        def runtime_path(self):
            return Path('/tmp/runtime.exe')

        def list(self):
            return [{'name': 'modelo', 'path': '/tmp/modelo.gguf'}]

    motor = LocalEngine.__new__(LocalEngine)
    motor.manager = _Gestor()
    motor.process = None
    motor.active = None
    motor.port = 8123
    motor.lock = threading.RLock()
    motor.hardware = {'profile': {'ctx': 2048, 'gpu_layers': 0, 'threads': 4}}
    motor._stderr = collections.deque(maxlen=10)
    motor.last_error = ''
    motor.profile_used = None
    motor.attempt_used = ''
    motor.requested_ctx = None
    motor.api_enabled = False
    motor.api_key = ''
    motor._mmproj_for = lambda model: None
    motor._launch_args = lambda *a, **k: ['echo']
    empezo = threading.Event()

    def intento_falso(args, model, timeout=150):
        empezo.set()
        time.sleep(3.0)
        return False

    motor._try_start = intento_falso
    errores = []
    hilo = threading.Thread(target=lambda: _arrancar(motor, errores), daemon=True)
    hilo.start()
    assert empezo.wait(timeout=5.0)
    inicio = time.time()
    motor.stop(force=True)
    tardo = time.time() - inicio
    assert tardo < 1.5, f'stop() tardo {tardo:.2f} s bloqueado por start()'
    hilo.join(timeout=5.0)
    assert errores and isinstance(errores[0], EngineError)


def _arrancar(motor, errores):
    try:
        motor.start('modelo')
    except Exception as exc:  # noqa: BLE001 - el hilo guarda el error
        errores.append(exc)


# ------------------------------------------------------------- C-M4

def test_save_settings_deja_el_archivo_solo_para_el_usuario(tmp_path, monkeypatch):
    """C-M4: settings.json queda en modo 0o600 (POSIX)."""
    import os
    import stat
    import core.config as config
    if os.name == 'nt':
        pytest.skip('permisos POSIX, no Windows')
    destino = tmp_path / 'settings.json'
    destino.write_text('{}', encoding='utf-8')
    os.chmod(destino, 0o644)
    monkeypatch.setattr(config, 'SETTINGS', destino)
    config.save_settings({'temperature': 0.3})
    assert stat.S_IMODE(os.stat(destino).st_mode) == 0o600


# ------------------------------------------------------------- C-B4

def test_leer_archivo_usa_la_lectura_segura(tmp_path, monkeypatch):
    """C-B4: la herramienta lee por descriptor y rechaza enlaces fuera."""
    import json
    import core.storage as storage_module
    from core.tools import Toolbox
    proyecto = tmp_path / 'proyecto'
    proyecto.mkdir()
    (proyecto / 'main.py').write_text('print("hola")\n', encoding='utf-8')
    fuera = tmp_path / 'secreto.txt'
    fuera.write_text('no deberias leer esto', encoding='utf-8')
    (proyecto / 'enlace.txt').symlink_to(fuera)
    storage_module.DB = tmp_path / 'tools.db'
    caja = Toolbox(storage_module.Store(), project=proyecto,
                   settings={'terminal': False})
    assert 'hola' in caja.execute('leer_archivo', json.dumps({'ruta': 'main.py'}))
    resultado = caja.execute('leer_archivo', json.dumps({'ruta': 'enlace.txt'}))
    assert 'no deberias leer esto' not in resultado
    herramientas = (ROOT / 'core' / 'tools.py').read_text(encoding='utf-8')
    cuerpo = herramientas.split('def _t_leer_archivo', 1)[1].split('\n    def ', 1)[0]
    assert '_read_text_secure' in cuerpo


# ------------------------------------------------------------- C-B6

def test_audit_rota_al_superar_el_tope(tmp_path, monkeypatch):
    """C-B6: audit.jsonl rota a audit.jsonl.1 al pasar de 1 MB."""
    import core.security as seguridad
    archivo = tmp_path / 'audit.jsonl'
    archivo.write_bytes(b'x' * (seguridad.AUDIT_MAX_BYTES + 10))
    monkeypatch.setattr(seguridad, 'AUDIT', archivo)
    seguridad.audit('prueba_rotacion', 'detalle nuevo')
    rotado = tmp_path / 'audit.jsonl.1'
    assert rotado.exists()
    assert rotado.stat().st_size > seguridad.AUDIT_MAX_BYTES
    assert archivo.exists()
    assert archivo.stat().st_size < seguridad.AUDIT_MAX_BYTES
    assert 'prueba_rotacion' in archivo.read_text(encoding='utf-8')


def test_audit_no_guarda_texto_del_usuario():
    """C-B6: memory_add y chat_autoname ya no registran contenido."""
    assert "audit('memory_add', text[:80])" not in PY
    assert "audit('chat_autoname', title)" not in PY
    assert "audit('memory_add', f'{len(text)} caracteres')" in PY
    assert "audit('chat_autoname', f'{len(title)} caracteres')" in PY


# ------------------------------------------------------------- T3

def test_autocorreccion_ignora_archivo_inexistente(tmp_path):
    """T3: el modelo devuelve un cambio para un archivo que no existe en
    el proyecto: se ignora y queda registrado, no se crea el archivo."""
    from core.dev_agent import autocorregir_aplicacion
    import json

    class MotorFalso:
        def chat(self, model, messages, options, stop, on_chunk, **kw):
            return json.dumps({'changes': [
                {'path': 'x.py', 'content': 'def f():\n    pass\n'},
                {'path': 'inventado.py', 'content': 'print("inventado")\n'},
            ], 'summary': 'corregido', 'tests': []}, ensure_ascii=False)

    roto = 'def f(:\n    pass\n'
    resultado = autocorregir_aplicacion(
        tmp_path, [{'path': 'x.py', 'content': roto}],
        MotorFalso(), 'falso', 'app', 'python')
    assert resultado['ok'] is True
    por_ruta = {c['path']: c['content'] for c in resultado['changes']}
    assert por_ruta['x.py'] == 'def f():\n    pass\n'
    assert 'inventado.py' not in por_ruta
    assert 'inventado.py' in resultado['historial'][0].get('ignorados', [])


# ------------------------------------------------------------- diseno

def _luminancia(hex_color):
    hex_color = hex_color.lstrip('#')
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (0, 2, 4))
    canal = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = canal(r), canal(g), canal(b)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contraste(fg, bg):
    claro, oscuro = max(_luminancia(fg), _luminancia(bg)), min(_luminancia(fg), _luminancia(bg))
    return (claro + 0.05) / (oscuro + 0.05)


def _mezclar(fg, bg, alfa):
    f = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return '#%02x%02x%02x' % tuple(round(alfa * x + (1 - alfa) * y) for x, y in zip(f, b))


def _tokens(bloque):
    return dict(re.findall(r'(--[\w-]+):\s*(#[0-9a-fA-F]{6})', bloque))


def test_colores_semanticos_oscuros_cumplen_aa():
    """1.7.61 sin modo blanco: semánticos AA sobre fondo oscuro cálido."""
    assert ":root[data-theme='light']" not in CSS
    oscuro = _tokens(re.search(r':root\s*\{(.*?)\}', CSS, re.S).group(1))
    for token in ('--ok', '--warn', '--danger', '--brand'):
        assert token in oscuro
        for fondo in ('#14100c', '#1d1812', '#241d15'):
            assert _contraste(oscuro[token], fondo) >= 4.5, token


def test_pildora_privada_no_anima_su_entrada():
    """D-M1: la pildora «espacio privado» ya no es hija del stagger."""
    assert 'MATEO · espacio privado' in WELCOME
    assert re.search(r'<div className="eyebrow">\s*<span className="dot" />\s*'
                     r'MATEO · espacio privado', WELCOME)
    assert 'variants={hijoEscalonado} className="eyebrow"' not in WELCOME


def test_btn_danger_tiene_fondo_y_borde_propios():
    """D-M2: .btn-danger ya no es solo texto rosa."""
    regla = re.search(r'\.btn-danger \{([^}]*)\}', CSS).group(1)
    assert 'background:' in regla
    assert 'border-color:' in regla


def test_indicador_hay_mas_abajo_sin_gradiente():
    """D-B1: aviso de catalogo con fondo solido, sin degradado."""
    assert '.mas-abajo' in CSS
    assert 'Hay más modelos abajo' in MODELS_JSX
    assert 'visibles.length > 6' in MODELS_JSX
    assert 'linear-gradient' not in CSS
    assert 'radial-gradient' not in CSS
    regla = re.search(r'\.mas-abajo \{([^}]*)\}', CSS, re.S).group(1)
    assert 'position: sticky' in regla
    assert 'background: var(--glass-2)' in regla


def test_circulo_de_estado_vacio_visible():
    """D-B2: .vacio-ico ya no usa el fondo de la tarjeta."""
    regla = re.search(r'\.vacio \.vacio-ico \{([^}]*)\}', CSS, re.S).group(1)
    assert 'background: var(--glass-1)' not in regla
    assert 'background:' in regla


def test_campos_conservan_el_anillo_de_foco():
    """D-B3: inputs/textarea/select ya no pierden el outline."""
    assert 'outline: none' not in CSS
    assert re.search(r'input:focus-visible[^{]*\{[^}]*outline: none', CSS) is None


def test_btn_sm_mide_36_px():
    """D-B4: .btn-sm cumple la regla de 36 px del propio archivo."""
    regla = re.search(r'\.btn-sm \{([^}]*)\}', CSS).group(1)
    assert 'min-height: 36px' in regla


def test_em_del_titulo_acentua():
    """D-B5: el <em> de bienvenida usa el color de acento de marca."""
    regla = re.search(r'\.welcome h1 em \{([^}]*)\}', CSS, re.S).group(1)
    assert 'color: var(--brand)' in regla


def test_dialogo_confirmacion_tiene_borde_propio():
    """D-B6: el dialogo Qt se distingue de las tarjetas."""
    webstudio = _cargar_webstudio()
    for tema in ('dark', 'light'):
        hoja = webstudio._hoja_confirmacion(tema)
        assert 'border: 2px solid' in hoja, tema
        assert 'border-radius: 16px' in hoja, tema
