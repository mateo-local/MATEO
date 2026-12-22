"""Pruebas del flujo guiado «Crear aplicación» (Parte B).

El flujo se construye sobre el Developer existente: el plan se genera sin
modelo, la base sale de plantillas deterministas, el modelo real se sustituye
por un motor falso que devuelve JSON enlatado y el aplicar / probar / deshacer
reutiliza `project_tools` sin tocar. Ninguna prueba descarga modelos ni
runtimes.
"""
import json
from pathlib import Path

import pytest

import core.project_tools as pt
from core.dev_agent import (CREATE_APP_SCHEMA, CREATE_APP_SYSTEM,
                            crear_aplicacion, detectar_pruebas,
                            ejecutar_pruebas, generar_plan_aplicacion,
                            scaffold_changes)
from core.project_tools import (apply_changes, list_snapshots,
                                preview_changes, restore_snapshot)


class MotorFalso:
    """Motor que devuelve siempre la misma respuesta, como lo haría el modelo
    real con el esquema restringido. Guarda las llamadas para comprobar qué
    se le pidió."""

    def __init__(self, respuesta):
        self.respuesta = respuesta
        self.llamadas = []

    def chat(self, model, messages, options, stop, on_chunk, **kw):
        self.llamadas.append({'model': model, 'messages': messages, 'options': options})
        return self.respuesta


def _respuesta_modelo_web():
    cambios = [
        {'path': 'index.html',
         'content': '<!doctype html><title>Mi lista</title><h1>Mi lista de tareas</h1>\n'},
        {'path': 'app.js', 'content': '// lista de tareas\n'},
        {'path': 'extra.js', 'content': '// archivo extra del modelo\n'},
    ]
    return json.dumps({'changes': cambios, 'summary': 'Lista de tareas web',
                       'tests': ['npm test --silent'], 'app_type': 'web',
                       'name': 'mi-lista', 'steps': ['Crear archivos', 'Probar']},
                      ensure_ascii=False)


# ---------------------------------------------------------------------- plan
def test_plan_web_lista_archivos_y_pruebas():
    plan = generar_plan_aplicacion('una lista de tareas', 'web', 'mi-lista')
    assert plan['tipo'] == 'web'
    assert plan['nombre'] == 'mi-lista'
    assert plan['archivos'] == ['index.html', 'styles.css', 'app.js', 'package.json', 'README.md']
    assert plan['pruebas'] == ['npm test --silent']
    assert len(plan['pasos']) >= 4
    assert 'mi-lista' in plan['resumen']


def test_plan_python_lista_archivos_y_pruebas():
    plan = generar_plan_aplicacion('un conversor de monedas', 'python', 'conversor')
    assert plan['archivos'] == ['main.py', 'pyproject.toml', 'tests/test_app.py', 'README.md']
    assert plan['pruebas'] == ['python -m pytest -q']
    assert 'python main.py' in plan['arranque']


def test_plan_deduce_el_nombre_del_prompt():
    plan = generar_plan_aplicacion('Calculadora de propinas rápida', 'python')
    assert plan['nombre'] == 'calculadora-de-propinas-r-pida'


def test_plan_limpia_un_nombre_con_caracteres_peligrosos():
    plan = generar_plan_aplicacion('una app', 'web', 'Mi App!! ../fuera')
    assert plan['nombre'] == 'mi-app-fuera'
    assert '/' not in plan['nombre'] and '..' not in plan['nombre']


def test_plan_rechaza_tipo_no_soportado():
    with pytest.raises(ValueError, match='no soportado'):
        generar_plan_aplicacion('una app', 'rust')


def test_plan_rechaza_prompt_vacio():
    with pytest.raises(ValueError, match='Describe'):
        generar_plan_aplicacion('   ', 'web')


# ------------------------------------------------------------------ plantillas
def test_scaffold_web_tiene_contenido_funcional():
    cambios = scaffold_changes('web', 'mi-lista', 'una lista de tareas')
    por_ruta = {c['path']: c['content'] for c in cambios}
    assert set(por_ruta) == {'index.html', 'styles.css', 'app.js', 'package.json', 'README.md'}
    assert 'mi-lista' in por_ruta['index.html']
    assert 'una lista de tareas' in por_ruta['index.html']
    assert 'styles.css' in por_ruta['index.html'] and 'app.js' in por_ruta['index.html']
    package = json.loads(por_ruta['package.json'])
    assert package['scripts']['test'] == 'node --check app.js'
    assert 'node --check' in por_ruta['README.md'] or 'npm test' in por_ruta['README.md']


def test_scaffold_python_tiene_prueba_de_humo():
    cambios = scaffold_changes('python', 'conversor', 'un conversor de monedas')
    por_ruta = {c['path']: c['content'] for c in cambios}
    assert set(por_ruta) == {'main.py', 'pyproject.toml', 'tests/test_app.py', 'README.md'}
    assert 'def main' in por_ruta['main.py']
    assert 'conversor' in por_ruta['tests/test_app.py']
    assert 'testpaths' in por_ruta['pyproject.toml']


def test_scaffold_rechaza_tipo_no_soportado():
    with pytest.raises(ValueError, match='no soportado'):
        scaffold_changes('rust', 'app', 'una app')


# ------------------------------------------------------- crear sin y con motor
def test_crear_sin_motor_devuelve_solo_la_plantilla(tmp_path):
    resultado = crear_aplicacion(tmp_path, 'una lista de tareas', 'web', 'mi-lista')
    assert resultado['origen'] == 'plantilla'
    assert resultado['plan']['nombre'] == 'mi-lista'
    assert [c['path'] for c in resultado['changes']] == [
        'index.html', 'styles.css', 'app.js', 'package.json', 'README.md']


def test_crear_con_motor_mock_fusiona_plantilla_y_modelo(tmp_path):
    motor = MotorFalso(_respuesta_modelo_web())
    resultado = crear_aplicacion(tmp_path, 'una lista de tareas', 'web', 'mi-lista',
                                 engine=motor, model='mateo-coder')
    assert resultado['origen'] == 'modelo'
    por_ruta = {c['path']: c['content'] for c in resultado['changes']}
    # El modelo manda en los archivos que tocó…
    assert por_ruta['index.html'].startswith('<!doctype html><title>Mi lista</title>')
    assert por_ruta['app.js'] == '// lista de tareas\n'
    assert por_ruta['extra.js'] == '// archivo extra del modelo\n'
    # …y la plantilla cubre lo que no tocó.
    assert 'styles.css' in por_ruta and 'package.json' in por_ruta
    assert 'README.md' in por_ruta
    # El esquema restringido y el prompt de creación llegaron al motor.
    llamada = motor.llamadas[0]
    assert llamada['model'] == 'mateo-coder'
    assert llamada['messages'][0]['content'] == CREATE_APP_SYSTEM
    assert llamada['options']['json_schema'] == CREATE_APP_SCHEMA
    assert 'mi-lista' in llamada['messages'][1]['content']
    assert 'index.html' in llamada['messages'][1]['content']


def test_crear_con_motor_exige_modelo(tmp_path):
    with pytest.raises(ValueError, match='Falta el modelo'):
        crear_aplicacion(tmp_path, 'una app', 'web', engine=MotorFalso('{}'))


def test_crear_con_motor_invalido_falla_antes_de_tocar_el_disco(tmp_path):
    motor = MotorFalso('esto no es json ni cambios')
    with pytest.raises(ValueError, match='no devolvió cambios válidos'):
        crear_aplicacion(tmp_path, 'una app', 'web', engine=motor, model='mateo-coder')
    assert list(tmp_path.iterdir()) == []


def test_crear_con_motor_bloquea_rutas_fuera_del_proyecto(tmp_path):
    respuesta = json.dumps({'changes': [
        {'path': '../fuera.py', 'content': 'malo'}]})
    motor = MotorFalso(respuesta)
    with pytest.raises(ValueError, match='fuera del proyecto'):
        crear_aplicacion(tmp_path, 'una app', 'web', engine=motor, model='mateo-coder')
    assert list(tmp_path.iterdir()) == []


def test_crear_con_motor_rechaza_archivo_vacio(tmp_path):
    respuesta = json.dumps({'changes': [
        {'path': 'index.html', 'content': '   '}]})
    motor = MotorFalso(respuesta)
    with pytest.raises(ValueError, match='vacío'):
        crear_aplicacion(tmp_path, 'una app', 'web', engine=motor, model='mateo-coder')


# ------------------------------------------------- flujo completo: diff/aplicar/probar/deshacer
def test_flujo_completo_python_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()

    resultado = crear_aplicacion(root, 'un conversor de monedas', 'python', 'conversor')
    assert resultado['origen'] == 'plantilla'
    diff = preview_changes(root, resultado['changes'])
    assert '4 archivo(s) nuevo(s)' in diff
    assert 'main.py' in diff

    snapshot, escritos = apply_changes(root, resultado['changes'])
    assert sorted(escritos) == ['README.md', 'main.py', 'pyproject.toml', 'tests/test_app.py']
    assert (root / 'main.py').exists()
    assert snapshot is not None

    informe = ejecutar_pruebas(root)
    assert informe['ok'] is True, informe['salida']
    assert informe['estado'] == 'PASARON'

    # Deshacer borra los archivos creados por la aplicación.
    _, restaurados = restore_snapshot(list_snapshots()[0]['id'])
    assert sorted(restaurados) == sorted(escritos)
    assert not (root / 'main.py').exists()
    assert not (root / 'tests' / 'test_app.py').exists()


def test_deshacer_restaura_lo_modificado_y_borra_lo_creado(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'main.py').write_text('version original\n', encoding='utf-8')

    apply_changes(root, [{'path': 'main.py', 'content': 'version modificada\n'},
                         {'path': 'nuevo.py', 'content': 'print(1)\n'}])
    assert (root / 'nuevo.py').exists()

    _, restaurados = restore_snapshot(list_snapshots()[0]['id'])
    assert (root / 'main.py').read_text(encoding='utf-8') == 'version original\n'
    assert not (root / 'nuevo.py').exists()
    assert 'main.py' in restaurados and 'nuevo.py' in restaurados


# --------------------------------------------------------------- detectar/probar
def test_detectar_pruebas_python_y_web(tmp_path):
    assert detectar_pruebas(tmp_path) == []
    (tmp_path / 'pyproject.toml').write_text('[project]\nname="x"\n', encoding='utf-8')
    candidatos = detectar_pruebas(tmp_path)
    assert candidatos[0][-3:] == ['-m', 'pytest', '-q']
    (tmp_path / 'package.json').write_text('{"name":"x"}', encoding='utf-8')
    assert len(detectar_pruebas(tmp_path)) == 2
    assert detectar_pruebas(tmp_path)[1] == ['npm', 'test', '--silent']


def test_ejecutar_pruebas_sin_sistema_detectado(tmp_path):
    informe = ejecutar_pruebas(tmp_path)
    assert informe['ok'] is False
    assert informe['estado'] == 'SIN PRUEBAS'


def test_ejecutar_pruebas_detecta_el_fallo(tmp_path):
    (tmp_path / 'pyproject.toml').write_text('[project]\nname="x"\n', encoding='utf-8')
    (tmp_path / 'tests').mkdir()
    (tmp_path / 'tests' / 'test_roto.py').write_text(
        'def test_roto():\n    assert False\n', encoding='utf-8')
    informe = ejecutar_pruebas(tmp_path)
    assert informe['ok'] is False
    assert informe['estado'] == 'FALLARON'
    assert 'pytest' in informe['comando']


def test_ejecutar_pruebas_sin_ejecutable(tmp_path):
    (tmp_path / 'package.json').write_text('{"name":"x"}', encoding='utf-8')
    informe = ejecutar_pruebas(tmp_path, args=['no-existe-este-ejecutable-xyz', 'test'])
    assert informe['ok'] is False
    assert informe['estado'] == 'SIN EJECUTABLE'
