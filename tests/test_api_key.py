"""La API local siempre se publica con clave Bearer.

Antes, el único sitio que generaba una clave al publicar era el interruptor
de la interfaz (`ui/webstudio.py`, `setSetting`): cualquier otro camino que
activara la API — ajustes guardados con `api_enabled` a true y `api_key`
vacía, borrar la clave con la API ya publicada, o llamar directamente a
`LocalEngine.set_api`/`start` — arrancaba llama-server en el puerto fijo
sin `--api-key`, y cualquier programa del equipo podía usar el modelo.

La garantía vive ahora en el punto más bajo, `core/engine.py`:
`set_api` genera una clave si se publica sin ella, `start()` la asegura
antes de arrancar y `_launch_args` la asegura al construir la línea de
comandos. Estas pruebas cubren los tres niveles sin arrancar ningún proceso
real: `_try_start` se sustituye por un doble que captura los argumentos.
"""
import collections
import threading
from pathlib import Path

from core.engine import LocalEngine


class _StubManager:
    def runtime_path(self):
        return Path('C:/runtime/llama-server.exe')

    def list(self):
        return [{'name': 'modelo', 'path': 'C:/modelos/modelo.gguf'}]


def _engine():
    """Instancia sin `__init__`: no lanza PowerShell ni toca el disco."""
    engine = LocalEngine.__new__(LocalEngine)
    engine.manager = _StubManager()
    engine.port = 8123
    engine.api_enabled = False
    engine.api_port = 8080
    engine.api_key = ''
    engine.json_mode = 'auto'
    engine.process = None
    engine.active = None
    engine.lock = threading.RLock()
    engine.last_error = ''
    engine.profile_used = None
    engine.attempt_used = ''
    engine.requested_ctx = None
    engine.hardware = {'profile': {'ctx': 4096, 'gpu_layers': 0, 'threads': 8}}
    engine._stderr = collections.deque(maxlen=10)
    return engine


def _launch_args(engine):
    return engine._launch_args({'path': 'C:/modelos/modelo.gguf'},
                               {'ctx': 4096, 'gpu_layers': 0, 'threads': 8})


def _api_key_in(args):
    assert '--api-key' in args, 'la API publicada debe arrancar con --api-key'
    key = args[args.index('--api-key') + 1]
    assert key, 'la clave no puede ser vacía'
    return key


# ------------------------------------------------------- publicar sin clave
def test_publicar_sin_clave_genera_una():
    engine = _engine()
    assert engine.set_api(True, 8080) is True
    assert engine.api_enabled is True
    assert engine.api_key, 'publicar sin clave debe generar una'
    assert len(engine.api_key) >= 32


def test_publicar_con_clave_vacia_genera_una():
    engine = _engine()
    assert engine.set_api(True, 8080, '') is True
    assert engine.api_key, 'una clave vacía es lo mismo que no tener clave'
    assert len(engine.api_key) >= 32


def test_publicar_con_clave_de_espacios_genera_una():
    engine = _engine()
    assert engine.set_api(True, 8080, '   ') is True
    assert engine.api_key.strip(), 'una clave de solo espacios no protege nada'


def test_clave_generada_obliga_a_reiniciar_el_servidor_ya_publicado():
    # La API ya estaba publicada sin clave (el caso del fallo): generar la
    # clave tiene que devolver True para que el servidor se reinicie y
    # empiece a exigirla; si devolviera False, seguiría escuchando sin clave.
    engine = _engine()
    engine.api_enabled = True
    engine.api_key = ''
    assert engine.set_api(True, 8080) is True
    assert engine.api_key


def test_la_clave_explicita_se_respeta_y_no_se_regenera():
    engine = _engine()
    assert engine.set_api(True, 8080, 'mi-clave-secreta') is True
    assert engine.api_key == 'mi-clave-secreta'
    # Volver a llamar con la misma clave no cambia nada ni la regenera.
    assert engine.set_api(True, 8080, 'mi-clave-secreta') is False
    assert engine.api_key == 'mi-clave-secreta'


def test_apagar_la_api_no_genera_clave():
    # API apagada por defecto: desactivarla (o dejarla apagada) no debe
    # crear ninguna clave.
    engine = _engine()
    assert engine.set_api(False) is False
    assert engine.api_key == ''


# ------------------------------------------------- línea de comandos del motor
def test_launch_args_genera_clave_si_la_api_esta_publicada_sin_ella():
    # Activación directa, sin pasar por set_api ni por la interfaz.
    engine = _engine()
    engine.api_enabled = True
    engine.api_key = ''
    key = _api_key_in(_launch_args(engine))
    assert key == engine.api_key, 'la clave generada debe quedar guardada en el motor'


def test_launch_args_usa_la_clave_configurada():
    engine = _engine()
    engine.api_enabled = True
    engine.api_key = 'clave-del-usuario'
    assert _api_key_in(_launch_args(engine)) == 'clave-del-usuario'


def test_launch_args_sin_api_no_genera_clave():
    engine = _engine()
    engine.api_enabled = False
    engine.api_key = ''
    assert '--api-key' not in _launch_args(engine)
    assert engine.api_key == ''


# ------------------------------------------------------------- arranque real
def test_start_publica_siempre_con_api_key(monkeypatch):
    """El servidor no arranca publicado sin clave, venga de donde venga la
    activación: aquí la API se activa por asignación directa, como haría
    cualquier código que no pase por la interfaz."""
    engine = _engine()
    engine.api_enabled = True
    engine.api_key = ''
    captured = {}

    def fake_try_start(args, model, timeout=150):
        captured['args'] = list(args)
        return True

    monkeypatch.setattr(engine, '_try_start', fake_try_start)
    engine.start('modelo')

    key = _api_key_in(captured['args'])
    assert key == engine.api_key
    assert engine.port == 8080, 'al publicar, el puerto debe ser el fijo'


def test_start_sin_api_no_genera_clave():
    engine = _engine()
    engine.api_enabled = False
    engine.api_key = ''
    captured = {}

    def fake_try_start(args, model, timeout=150):
        captured['args'] = list(args)
        return True

    engine._try_start = fake_try_start
    engine.start('modelo')

    assert '--api-key' not in captured['args']
    assert engine.api_key == '', 'con la API apagada no se genera nada'
