"""Pruebas de las herramientas que el modelo puede pedir usar.

El contrato importante: si algo falla, la herramienta devuelve TEXTO con la
explicación en lugar de lanzar. El modelo tiene que poder leer qué pasó y
corregir en la siguiente ronda; una excepción rompería el bucle entero.
"""
import json

import pytest

import core.storage as storage_module
from core.tools import MAX_RESULT_CHARS, Toolbox


@pytest.fixture
def store(tmp_path, monkeypatch):
    storage_module.DB = tmp_path / 'tools.db'
    return storage_module.Store()


@pytest.fixture
def toolbox(store, tmp_path):
    return Toolbox(store, project=None, settings={'terminal': False})


def names(tools):
    return [t['function']['name'] for t in tools]


# ------------------------------------------------------------ definiciones
def test_base_tools_are_always_offered(toolbox):
    assert set(names(toolbox.definitions())) >= {
        'buscar_en_conocimiento', 'buscar_en_conversaciones', 'consultar_memoria',
        'guardar_memoria', 'listar_tareas', 'crear_tarea',
    }


def test_project_tools_only_with_a_project(toolbox, store, tmp_path):
    assert 'leer_archivo' not in names(toolbox.definitions())
    (tmp_path / 'proyecto').mkdir()
    con_proyecto = Toolbox(store, project=tmp_path / 'proyecto', settings={})
    assert {'leer_archivo', 'listar_proyecto'} <= set(names(con_proyecto.definitions()))


def test_terminal_tool_only_when_enabled(store, tmp_path):
    apagada = Toolbox(store, settings={'terminal': False})
    encendida = Toolbox(store, settings={'terminal': True})
    assert 'ejecutar_comando' not in names(apagada.definitions())
    assert 'ejecutar_comando' in names(encendida.definitions())


def test_definitions_use_the_openai_shape(toolbox):
    for tool in toolbox.definitions():
        assert tool['type'] == 'function'
        fn = tool['function']
        assert fn['name'] and fn['description']
        assert fn['parameters']['type'] == 'object'
        # Una herramienta sin descripción clara no se llama nunca con un
        # modelo pequeño, así que la descripción es parte del contrato.
        assert len(fn['description']) > 40


# ---------------------------------------------------------------- ejecución
def test_unknown_tool_returns_text_not_exception(toolbox):
    result = toolbox.execute('no_existe', '{}')
    assert 'no existe' in result


def test_malformed_arguments_are_reported(toolbox):
    result = toolbox.execute('listar_tareas', '{esto no es json')
    assert 'JSON válido' in result


def test_non_dict_arguments_do_not_crash(toolbox):
    assert 'Tareas' in toolbox.execute('listar_tareas', '[]') or 'vacía' in toolbox.execute('listar_tareas', '[]')


def test_long_results_are_clipped(toolbox, store):
    # add_memory recorta a 2000 caracteres por entrada, así que hacen falta
    # varias para pasar del tope del resultado.
    for i in range(6):
        store.add_memory(f'{i}:' + 'x' * 1900)
    result = toolbox.execute('consultar_memoria', '{}')
    assert 'recortado' in result
    assert len(result) < MAX_RESULT_CHARS + 200


def test_successful_calls_are_recorded(toolbox):
    toolbox.execute('listar_tareas', '{}')
    assert toolbox.used and toolbox.used[0]['name'] == 'listar_tareas'


# ------------------------------------------------------------ herramientas
def test_memory_tools_round_trip(toolbox):
    assert 'vacía' in toolbox.execute('consultar_memoria', '{}').lower() or \
           'no hay' in toolbox.execute('consultar_memoria', '{}').lower()
    toolbox.execute('guardar_memoria', json.dumps({'texto': 'prefiere español'}))
    assert 'prefiere español' in toolbox.execute('consultar_memoria', '{}')


def test_task_tools_round_trip(toolbox):
    toolbox.execute('crear_tarea', json.dumps({'texto': 'revisar el informe'}))
    assert 'revisar el informe' in toolbox.execute('listar_tareas', '{}')


def test_missing_required_argument_is_explained(toolbox):
    assert 'falta' in toolbox.execute('crear_tarea', '{}').lower()
    assert 'falta' in toolbox.execute('guardar_memoria', '{}').lower()


def test_search_chats_finds_previous_conversation(toolbox, store):
    cid = store.new_chat()
    store.add_message(cid, 'user', 'hablamos de la factura de marzo')
    assert 'factura' in toolbox.execute('buscar_en_conversaciones',
                                        json.dumps({'consulta': 'factura'})).lower()
    assert 'Ninguna' in toolbox.execute('buscar_en_conversaciones',
                                        json.dumps({'consulta': 'ornitorrinco'}))


def test_project_listing_and_reading(store, tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'main.py').write_text('print("hola")\n', encoding='utf-8')
    box = Toolbox(store, project=root, settings={})

    listing = box.execute('listar_proyecto', '{}')
    assert 'main.py' in listing

    content = box.execute('leer_archivo', json.dumps({'ruta': 'main.py'}))
    assert 'print("hola")' in content


def test_reading_a_file_cannot_escape_the_project(store, tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    secret = tmp_path / 'secreto.txt'
    secret.write_text('no deberías leer esto', encoding='utf-8')
    box = Toolbox(store, project=root, settings={})

    for attempt in ('../secreto.txt', 'sub/../../secreto.txt', str(secret)):
        result = box.execute('leer_archivo', json.dumps({'ruta': attempt}))
        assert 'no deberías leer esto' not in result, attempt


def test_missing_file_is_reported(store, tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    box = Toolbox(store, project=root, settings={})
    assert 'No existe' in box.execute('leer_archivo', json.dumps({'ruta': 'nada.py'}))


def test_terminal_tool_refuses_when_disabled(toolbox):
    result = toolbox.execute('ejecutar_comando', json.dumps({'orden': 'git status'}))
    assert 'desactivada' in result.lower()


def test_terminal_tool_blocks_commands_outside_the_allowlist(store):
    box = Toolbox(store, settings={'terminal': True})
    result = box.execute('ejecutar_comando', json.dumps({'orden': 'rm -rf /'}))
    assert '⛔' in result or 'no permitida' in result.lower()


def test_knowledge_search_without_documents(store, monkeypatch):
    class FakeIndex:
        def search(self, query, limit=6):
            return []
        def stats(self):
            return {'documents': 0, 'chunks': 0, 'chars': 0}
    monkeypatch.setattr('core.tools.KnowledgeIndex.get', staticmethod(lambda: FakeIndex()))
    box = Toolbox(store, settings={})
    result = box.execute('buscar_en_conocimiento', json.dumps({'consulta': 'facturas'}))
    assert 'Conocimiento local' in result or 'indexado' in result


def test_knowledge_search_returns_sources(store, monkeypatch):
    class FakeIndex:
        def search(self, query, limit=6):
            return [{'path': 'apuntes.md', 'content': 'las facturas suman 4320 euros'}]
        def stats(self):
            return {'documents': 1, 'chunks': 1, 'chars': 100}
    monkeypatch.setattr('core.tools.KnowledgeIndex.get', staticmethod(lambda: FakeIndex()))
    box = Toolbox(store, settings={})
    result = box.execute('buscar_en_conocimiento', json.dumps({'consulta': 'facturas'}))
    assert 'apuntes.md' in result and '4320' in result


def test_audit_receives_every_call(store):
    seen = []
    box = Toolbox(store, settings={}, audit=lambda action, detail='': seen.append((action, detail)))
    box.execute('listar_tareas', '{}')
    assert any(action == 'tool_call' for action, _ in seen)
