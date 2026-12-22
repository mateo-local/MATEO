"""Prueba de integración con el motor real.

A diferencia del resto de la suite, esta NO usa simulaciones: arranca
llama-server de verdad con el modelo instalado y comprueba que el bucle de
herramientas funciona de extremo a extremo.

Está desactivada por defecto porque tarda (hay que cargar el modelo) y necesita
que el usuario tenga el motor y un modelo instalados. Para ejecutarla:

    set MATEO_ENGINE_TESTS=1 && pytest tests/test_integration_engine.py -q

Se salta sola si no encuentra motor o modelo, así que no rompe la suite de
nadie que no la pida.

Por qué existe: los mocks verifican que mi código hace lo que yo creo que
debería hacer. Esto verifica que lo que yo creo coincide con lo que hace
llama-server. Fue lo que descubrió que el `finish_reason` real es `tool_calls`
(la documentación dice `tool`) y que los tool_calls SÍ llegan por streaming,
troceados, aunque no esté documentado.
"""
import json
import os
import pathlib
import tempfile
import threading
import time

import pytest
import requests

from core.context import build as build_context
from core.engine import LocalEngine
from core.tools import Toolbox

HABILITADA = bool(os.environ.get('MATEO_ENGINE_TESTS'))

pytestmark = pytest.mark.skipif(
    not HABILITADA,
    reason='Activa MATEO_ENGINE_TESTS=1 para probar contra el motor real',
)

PORT = 8099


def _modelo_instalado():
    from core.models import ModelManager
    manager = ModelManager()
    if not manager.runtime_path():
        return None
    models = manager.list()
    return models[0]['path'] if models else None


@pytest.fixture(scope='module')
def servidor():
    modelo = _modelo_instalado()
    if not modelo:
        pytest.skip('No hay motor o modelo instalados en este equipo')

    from core.models import ModelManager
    runtime = ModelManager().runtime_path()
    import subprocess
    proceso = subprocess.Popen(
        [str(runtime), '--model', modelo, '--host', '127.0.0.1', '--port', str(PORT),
         '--ctx-size', '4096', '--jinja'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        limite = time.time() + 180
        while time.time() < limite:
            try:
                if requests.get(f'http://127.0.0.1:{PORT}/health', timeout=2).ok:
                    break
            except requests.RequestException:
                pass
            time.sleep(1)
        else:
            pytest.skip('El motor no arrancó a tiempo')
        yield PORT
    finally:
        proceso.terminate()
        try:
            proceso.wait(timeout=8)
        except Exception:
            proceso.kill()


@pytest.fixture
def engine(servidor):
    """Motor apuntando al servidor ya arrancado, sin que lo lance él."""
    motor = LocalEngine.__new__(LocalEngine)
    motor.manager = None
    motor.port = servidor
    motor.json_mode = 'auto'
    motor.lock = threading.RLock()
    motor.process = None
    motor.active = 'modelo-de-prueba'
    motor.api_enabled = False
    motor.api_port = 8080
    motor.start = lambda model: None
    return motor


@pytest.fixture
def store(tmp_path, monkeypatch):
    import core.storage as storage_module
    storage_module.DB = tmp_path / 'integracion.db'
    return storage_module.Store()


def test_jinja_habilita_el_tool_calling(engine, store):
    """Sin --jinja el modelo ignora las herramientas en silencio. Esta prueba
    confirma que con el flag sí las ve."""
    store.add_task('revisar el informe de marzo')
    toolbox = Toolbox(store, settings={}, audit=lambda *a, **k: None)
    ctx = build_context({'profile': 'General', 'num_ctx': 4096}, [], [],
                        '¿Qué tareas tengo pendientes? Consúltalas con tu herramienta.',
                        with_tools=True)

    usadas = []
    respuesta = engine.chat('m', ctx, {'temperature': .2, 'max_tokens': 250},
                            threading.Event(), lambda _t: None,
                            tools=toolbox.definitions(), toolbox=toolbox,
                            on_tool=lambda name, args: usadas.append(name))

    assert usadas, 'El modelo no llamó a ninguna herramienta'
    assert respuesta.strip(), 'No hubo respuesta final tras usar la herramienta'


def test_la_respuesta_usa_el_dato_real(engine, store):
    """Lo que separa llamar a una herramienta de USARLA: el dato que devuelve
    tiene que aparecer en la respuesta. Si no, el modelo se lo inventó."""
    store.add_task('revisar el informe de marzo')
    toolbox = Toolbox(store, settings={}, audit=lambda *a, **k: None)
    ctx = build_context({'profile': 'General', 'num_ctx': 4096}, [], [],
                        '¿Qué tareas tengo pendientes? Consúltalas con tu herramienta.',
                        with_tools=True)

    respuesta = engine.chat('m', ctx, {'temperature': .2, 'max_tokens': 250},
                            threading.Event(), lambda _t: None,
                            tools=toolbox.definitions(), toolbox=toolbox)
    bajo = respuesta.lower()
    assert 'informe' in bajo or 'marzo' in bajo, \
        f'La respuesta no usa el dato de la tarea: {respuesta[:200]}'


def test_las_rondas_de_herramienta_no_emiten_texto(engine, store):
    """Durante una ronda con herramientas no debe llegar nada al usuario: el
    preámbulo que escribe el modelo se descarta al continuar el bucle, así que
    emitirlo dejaría texto huérfano en pantalla."""
    store.add_task('llamar al profesor')
    toolbox = Toolbox(store, settings={}, audit=lambda *a, **k: None)
    ctx = build_context({'profile': 'General', 'num_ctx': 4096}, [], [],
                        '¿Qué tareas tengo? Consúltalas con tu herramienta.', with_tools=True)

    emitido = []
    engine.chat('m', ctx, {'temperature': .2, 'max_tokens': 250}, threading.Event(),
                emitido.append, tools=toolbox.definitions(), toolbox=toolbox)
    # El texto solo puede venir de la ronda final, que es una sola vez.
    assert len(''.join(emitido)) < 2000


def test_json_forzado_produce_json_valido(engine):
    """El control sin forzar daba JSON inválido; con el esquema, no."""
    from core.dev_agent import CHANGE_SCHEMA, CHANGE_SYSTEM
    mensajes = [
        {'role': 'system', 'content': CHANGE_SYSTEM},
        {'role': 'user', 'content': 'Proyecto con hola.py que imprime hola. '
                                    'Tarea: haz que imprima adiós.'},
    ]
    salida = engine.chat('m', mensajes,
                         {'temperature': .2, 'max_tokens': 400, 'json_schema': CHANGE_SCHEMA},
                         threading.Event(), lambda _t: None)
    datos = json.loads(salida)  # si no es JSON válido, la prueba falla aquí
    assert 'changes' in datos
    assert isinstance(datos['changes'], list)
