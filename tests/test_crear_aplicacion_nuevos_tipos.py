"""Pruebas de los tipos nuevos de «Crear aplicación» (1.5.0, segunda tanda):
api, discord, telegram, extension, cli, pygame, sqlite y landing.

Cada tipo se verifica en tres niveles, como los tipos anteriores: el plan
lista sus archivos y pruebas, el scaffold trae el contenido completo y
funcional, y el flujo completo (aplicar → probar → deshacer) ejecuta sus
pruebas reales en un proyecto temporal. Las dependencias opcionales
(FastAPI, discord.py, python-telegram-bot, Pygame) NO están instaladas en
el entorno de pruebas: las plantillas lo prevén y sus pruebas se saltan
con motivo claro en vez de fallar, mientras la compilación y la lógica
pura sí se comprueban siempre. Ninguna prueba descarga paquetes ni usa
red: los bots nunca conectan con Discord/Telegram y la API solo se prueba
con TestClient en memoria.
"""
import json
import py_compile
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import core.project_tools as pt
from core.dev_agent import (crear_aplicacion, detectar_pruebas,
                            ejecutar_pruebas, generar_plan_aplicacion,
                            scaffold_changes)
from core.project_tools import (apply_changes, list_snapshots,
                                restore_snapshot)

TIPOS_NUEVOS = {
    'api': ['main.py', 'requirements.txt', 'pyproject.toml',
            'tests/test_app.py', 'README.md'],
    'discord': ['bot.py', 'requirements.txt', 'pyproject.toml',
                'tests/test_app.py', 'README.md'],
    'telegram': ['bot.py', 'requirements.txt', 'pyproject.toml',
                 'tests/test_app.py', 'README.md'],
    'extension': ['manifest.json', 'popup.html', 'popup.js',
                  'scripts/check.mjs', 'package.json', 'README.md'],
    'cli': ['main.py', 'pyproject.toml', 'tests/test_app.py', 'README.md'],
    'pygame': ['main.py', 'requirements.txt', 'pyproject.toml',
               'tests/test_app.py', 'README.md'],
    'sqlite': ['app.py', 'db.py', 'pyproject.toml',
               'tests/test_app.py', 'README.md'],
    'landing': ['index.html', 'styles.css', 'scripts/check.mjs',
                'package.json', 'README.md'],
}


def _tiene_npm():
    return shutil.which('npm') is not None


def _por_ruta(tipo, nombre, descripcion):
    cambios = scaffold_changes(tipo, nombre, descripcion)
    return {c['path']: c['content'] for c in cambios}


def _escribir(root, cambios):
    for cambio in cambios:
        ruta = root / cambio['path']
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(cambio['content'], encoding='utf-8')


def _aplicar(root, tipo, nombre, descripcion):
    resultado = crear_aplicacion(root, descripcion, tipo, nombre)
    assert resultado['origen'] == 'plantilla'
    snapshot, escritos = apply_changes(root, resultado['changes'])
    assert snapshot is not None
    return resultado, escritos


def _flujo_completo(tmp_path, monkeypatch, tipo, nombre, descripcion):
    """Aplica el tipo en un proyecto temporal, ejecuta sus pruebas reales
    y deshace: al final no queda ningún archivo de la aplicación."""
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    resultado, escritos = _aplicar(root, tipo, nombre, descripcion)
    assert sorted(escritos) == sorted(resultado['plan']['archivos'])
    informe = ejecutar_pruebas(root)
    assert informe['ok'] is True, informe['salida']
    assert informe['estado'] == 'PASARON'
    _, restaurados = restore_snapshot(list_snapshots()[0]['id'])
    assert sorted(restaurados) == sorted(escritos)
    for escrito in escritos:
        assert not (root / escrito).exists()
    return informe


# ---------------------------------------------------------------------- plan
@pytest.mark.parametrize('tipo', sorted(TIPOS_NUEVOS))
def test_plan_lista_archivos_de_cada_tipo_nuevo(tipo):
    plan = generar_plan_aplicacion('una app de prueba', tipo, 'prueba')
    assert plan['archivos'] == TIPOS_NUEVOS[tipo]
    assert plan['tipo'] == tipo
    assert plan['nombre'] == 'prueba'
    assert len(plan['pruebas']) == 1
    assert len(plan['pasos']) >= 4


def test_plan_api_arranque_con_uvicorn_y_docs():
    plan = generar_plan_aplicacion('una api', 'api', 'mi-api')
    assert plan['pruebas'] == ['python -m pytest -q']
    assert 'uvicorn main:app' in plan['arranque']


def test_plan_discord_y_telegram_piden_token_por_entorno():
    for tipo, variable in (('discord', 'DISCORD_TOKEN'),
                           ('telegram', 'TELEGRAM_TOKEN')):
        plan = generar_plan_aplicacion('un bot', tipo, 'mi-bot')
        assert variable in plan['arranque']
        assert 'pip install -r requirements.txt' in plan['arranque']


def test_plan_extension_y_landing_usan_npm_test():
    for tipo in ('extension', 'landing'):
        plan = generar_plan_aplicacion('una app', tipo, 'prueba')
        assert plan['pruebas'] == ['npm test --silent']
    assert 'chrome://extensions' in generar_plan_aplicacion(
        'una extension', 'extension', 'ext')['arranque']
    assert 'index.html' in generar_plan_aplicacion(
        'una landing', 'landing', 'land')['arranque']


def test_plan_cli_pygame_sqlite_arranque():
    assert 'python main.py --help' in generar_plan_aplicacion(
        'un cli', 'cli', 'cli')['arranque']
    assert 'python main.py' in generar_plan_aplicacion(
        'un juego', 'pygame', 'juego')['arranque']
    assert 'python app.py --help' in generar_plan_aplicacion(
        'una app con bd', 'sqlite', 'bd')['arranque']


# ------------------------------------------------------------------ plantillas
@pytest.mark.parametrize('tipo', sorted(TIPOS_NUEVOS))
def test_scaffold_cada_tipo_trae_sus_archivos(tipo):
    por_ruta = _por_ruta(tipo, 'prueba', 'descripcion de prueba')
    assert set(por_ruta) == set(TIPOS_NUEVOS[tipo])
    assert all(texto.strip() for texto in por_ruta.values())
    assert 'prueba' in ''.join(por_ruta.values())


def test_scaffold_api_tiene_endpoints_y_testclient():
    por_ruta = _por_ruta('api', 'mi-api', 'una api de prueba')
    assert '@app.get("/")' in por_ruta['main.py']
    assert '@app.get("/saludo")' in por_ruta['main.py']
    assert 'FastAPI' in por_ruta['main.py']
    assert 'fastapi' in por_ruta['requirements.txt']
    assert 'uvicorn' in por_ruta['requirements.txt']
    assert 'TestClient' in por_ruta['tests/test_app.py']
    assert 'importorskip' in por_ruta['tests/test_app.py']
    assert 'py_compile' in por_ruta['tests/test_app.py']
    assert 'uvicorn main:app' in por_ruta['README.md']


def test_scaffold_discord_token_por_entorno_y_comando_hola():
    por_ruta = _por_ruta('discord', 'mi-bot', 'un bot de prueba')
    assert 'os.environ.get("DISCORD_TOKEN")' in por_ruta['bot.py']
    assert 'DISCORD_TOKEN' in por_ruta['bot.py']
    assert 'es_comando_hola' in por_ruta['bot.py']
    assert '!hola' in por_ruta['bot.py']
    assert 'discord.py' in por_ruta['requirements.txt']
    # Ningún token real en la plantilla.
    assert 'DISCORD_TOKEN' in por_ruta['tests/test_app.py']
    assert 'token-de-prueba' in por_ruta['tests/test_app.py']
    assert por_ruta['bot.py'].count('DISCORD_TOKEN') >= 1
    assert 'token-de-prueba' not in por_ruta['bot.py']


def test_scaffold_telegram_token_por_entorno_y_comando_start():
    por_ruta = _por_ruta('telegram', 'mi-bot', 'un bot de prueba')
    assert 'os.environ.get("TELEGRAM_TOKEN")' in por_ruta['bot.py']
    assert 'CommandHandler("start", start)' in por_ruta['bot.py']
    assert 'python-telegram-bot' in por_ruta['requirements.txt']
    assert 'TELEGRAM_TOKEN' in por_ruta['tests/test_app.py']
    assert 'token-de-prueba' not in por_ruta['bot.py']


def test_scaffold_extension_manifiesto_v3_valido():
    por_ruta = _por_ruta('extension', 'mi-ext', 'una extension de prueba')
    manifiesto = json.loads(por_ruta['manifest.json'])
    assert manifiesto['manifest_version'] == 3
    assert manifiesto['action']['default_popup'] == 'popup.html'
    assert isinstance(manifiesto['permissions'], list)
    assert len(manifiesto['permissions']) <= 2
    assert 'popup.js' in por_ruta['popup.html']
    assert 'id="contador"' in por_ruta['popup.html']
    assert 'chrome.storage' in por_ruta['popup.js']
    package = json.loads(por_ruta['package.json'])
    assert package['scripts']['test'] == 'node scripts/check.mjs'
    assert 'chrome://extensions' in por_ruta['README.md']


def test_scaffold_cli_tiene_subcomandos():
    por_ruta = _por_ruta('cli', 'mi-cli', 'un cli de prueba')
    assert 'add_subparsers' in por_ruta['main.py']
    assert '"saludar"' in por_ruta['main.py']
    assert '"sumar"' in por_ruta['main.py']
    assert '--help' in por_ruta['README.md']
    assert 'subprocess' in por_ruta['tests/test_app.py']
    assert 'saludar' in por_ruta['tests/test_app.py']


def test_scaffold_pygame_tiene_bucle_y_salida_con_esc():
    por_ruta = _por_ruta('pygame', 'mi-juego', 'un juego de prueba')
    assert 'pygame.display.set_mode' in por_ruta['main.py']
    assert 'K_ESCAPE' in por_ruta['main.py']
    assert 'pygame.QUIT' in por_ruta['main.py']
    assert 'mover_jugador' in por_ruta['main.py']
    assert 'pygame' in por_ruta['requirements.txt']
    assert 'SDL_VIDEODRIVER' in por_ruta['tests/test_app.py']
    assert 'importorskip("pygame")' in por_ruta['tests/test_app.py']


def test_scaffold_sqlite_tiene_crud_y_cli():
    por_ruta = _por_ruta('sqlite', 'mis-notas', 'una app con bd')
    assert 'CREATE TABLE IF NOT EXISTS notas' in por_ruta['db.py']
    assert 'def agregar_nota' in por_ruta['db.py']
    assert 'def listar_notas' in por_ruta['db.py']
    assert 'sqlite3' in por_ruta['db.py']
    assert '"agregar"' in por_ruta['app.py']
    assert '"listar"' in por_ruta['app.py']
    assert 'tmp_path' in por_ruta['tests/test_app.py']
    assert 'notas.db' in por_ruta['README.md']


def test_scaffold_landing_diferente_de_web_generica():
    por_ruta = _por_ruta('landing', 'mi-landing', 'una landing de prueba')
    assert 'class="hero"' in por_ruta['index.html']
    assert 'id="caracteristicas"' in por_ruta['index.html']
    assert 'id="precios"' in por_ruta['index.html']
    assert '<form' in por_ruta['index.html']
    assert 'type="email"' in por_ruta['index.html']
    assert 'href="styles.css"' in por_ruta['index.html']
    assert 'href="#contacto"' in por_ruta['index.html']
    package = json.loads(por_ruta['package.json'])
    assert package['scripts']['test'] == 'node scripts/check.mjs'
    assert 'scripts/check.mjs' in por_ruta
    assert 'enlace interno roto' in por_ruta['scripts/check.mjs']


# ------------------------------------------- plantillas generadas de verdad
def test_plantillas_python_compilan_todas(tmp_path):
    for tipo in ('api', 'discord', 'telegram', 'cli', 'pygame', 'sqlite'):
        por_ruta = _por_ruta(tipo, 'prueba', 'descripcion')
        for ruta, texto in por_ruta.items():
            if ruta.endswith('.py'):
                destino = tmp_path / tipo / ruta
                destino.parent.mkdir(parents=True, exist_ok=True)
                destino.write_text(texto, encoding='utf-8')
                py_compile.compile(str(destino), doraise=True)


def test_cli_generado_funciona_de_verdad(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    _escribir(root, scaffold_changes('cli', 'mi-cli', 'un cli de prueba'))
    ayuda = subprocess.run([sys.executable, str(root / 'main.py'), '--help'],
                           capture_output=True, text=True, timeout=30)
    assert ayuda.returncode == 0
    assert 'saludar' in ayuda.stdout and 'sumar' in ayuda.stdout
    saludo = subprocess.run(
        [sys.executable, str(root / 'main.py'), 'saludar', '--nombre', 'Mateo'],
        capture_output=True, text=True, timeout=30)
    assert saludo.returncode == 0
    assert saludo.stdout.strip() == '¡Hola, Mateo! Soy mi-cli.'
    suma = subprocess.run(
        [sys.executable, str(root / 'main.py'), 'sumar', '2', '3'],
        capture_output=True, text=True, timeout=30)
    assert suma.returncode == 0
    assert suma.stdout.strip() == '5.0'


def test_sqlite_generado_guarda_y_lee_de_verdad(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    _escribir(root, scaffold_changes('sqlite', 'mis-notas', 'una app con bd'))
    sys.path.insert(0, str(root))
    import db
    ruta = tmp_path / 'notas.db'
    assert db.agregar_nota(ruta, 'primera') == 1
    assert db.agregar_nota(ruta, 'segunda') == 2
    assert [n['texto'] for n in db.listar_notas(ruta)] == ['primera', 'segunda']
    agregado = subprocess.run(
        [sys.executable, str(root / 'app.py'), '--bd', str(ruta),
         'agregar', 'tercera'],
        capture_output=True, text=True, timeout=30)
    assert agregado.returncode == 0
    assert 'Nota 3 guardada.' in agregado.stdout


def test_extension_check_pasa_y_detecta_el_fallo(tmp_path):
    if not shutil.which('node'):
        pytest.skip('sin Node.js en la máquina')
    root = tmp_path / 'proyecto'
    root.mkdir()
    _escribir(root, scaffold_changes('extension', 'mi-ext', 'una extension'))
    bueno = subprocess.run(['node', 'scripts/check.mjs'], cwd=root,
                           capture_output=True, text=True)
    assert bueno.returncode == 0, bueno.stdout + bueno.stderr
    assert 'correcta' in bueno.stdout
    # Roto: manifiesto con versión 2.
    manifiesto = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    manifiesto['manifest_version'] = 2
    (root / 'manifest.json').write_text(
        json.dumps(manifiesto), encoding='utf-8')
    roto = subprocess.run(['node', 'scripts/check.mjs'], cwd=root,
                          capture_output=True, text=True)
    assert roto.returncode != 0
    assert 'manifest_version' in roto.stderr


def test_landing_check_pasa_y_detecta_el_enlace_roto(tmp_path):
    if not shutil.which('node'):
        pytest.skip('sin Node.js en la máquina')
    root = tmp_path / 'proyecto'
    root.mkdir()
    _escribir(root, scaffold_changes('landing', 'mi-landing', 'una landing'))
    bueno = subprocess.run(['node', 'scripts/check.mjs'], cwd=root,
                           capture_output=True, text=True)
    assert bueno.returncode == 0, bueno.stdout + bueno.stderr
    assert 'correcta' in bueno.stdout
    # Roto: enlace interno a una sección que no existe.
    html = (root / 'index.html').read_text(encoding='utf-8')
    (root / 'index.html').write_text(
        html.replace('href="#precios"', 'href="#no-existe"'), encoding='utf-8')
    roto = subprocess.run(['node', 'scripts/check.mjs'], cwd=root,
                          capture_output=True, text=True)
    assert roto.returncode != 0
    assert 'no-existe' in roto.stderr


# ------------------------------------------------- flujo completo por cada tipo
def test_flujo_completo_api_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    informe = _flujo_completo(tmp_path, monkeypatch, 'api', 'mi-api', 'una api')
    assert 'skipped' in informe['salida'] or 'passed' in informe['salida']


def test_flujo_completo_discord_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    _flujo_completo(tmp_path, monkeypatch, 'discord', 'mi-bot', 'un bot')


def test_flujo_completo_telegram_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    _flujo_completo(tmp_path, monkeypatch, 'telegram', 'mi-bot', 'un bot')


def test_flujo_completo_cli_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    informe = _flujo_completo(tmp_path, monkeypatch, 'cli', 'mi-cli', 'un cli')
    assert '6 passed' in informe['salida']


def test_flujo_completo_pygame_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    _flujo_completo(tmp_path, monkeypatch, 'pygame', 'mi-juego', 'un juego')


def test_flujo_completo_sqlite_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    informe = _flujo_completo(tmp_path, monkeypatch, 'sqlite', 'mis-notas',
                              'una app con bd')
    assert '7 passed' in informe['salida']


def test_flujo_completo_extension_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    if not _tiene_npm():
        pytest.skip('sin npm en la máquina')
    _flujo_completo(tmp_path, monkeypatch, 'extension', 'mi-ext',
                    'una extension')


def test_flujo_completo_landing_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    if not _tiene_npm():
        pytest.skip('sin npm en la máquina')
    _flujo_completo(tmp_path, monkeypatch, 'landing', 'mi-landing',
                    'una landing')


# --------------------------------------------------------------- detectar/probar
@pytest.mark.parametrize('tipo,marcador', [
    ('api', 'pyproject.toml'), ('discord', 'pyproject.toml'),
    ('telegram', 'pyproject.toml'), ('cli', 'pyproject.toml'),
    ('pygame', 'pyproject.toml'), ('sqlite', 'pyproject.toml'),
    ('extension', 'package.json'), ('landing', 'package.json'),
])
def test_detectar_pruebas_reconoce_cada_tipo_nuevo(tmp_path, tipo, marcador):
    root = tmp_path / 'proyecto'
    root.mkdir()
    for cambio in scaffold_changes(tipo, 'prueba', 'descripcion'):
        ruta = root / cambio['path']
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(cambio['content'], encoding='utf-8')
    assert (root / marcador).exists()
    candidatos = detectar_pruebas(root)
    assert len(candidatos) == 1
    if marcador == 'pyproject.toml':
        assert candidatos[0][-3:] == ['-m', 'pytest', '-q']
    else:
        assert candidatos[0] == ['npm', 'test', '--silent']


def test_crear_con_motor_mock_fusiona_plantilla_api(tmp_path):
    class MotorFalsoLocal:
        def __init__(self, respuesta):
            self.respuesta = respuesta

        def chat(self, model, messages, options, stop, on_chunk, **kw):
            return self.respuesta

    respuesta = json.dumps({'changes': [
        {'path': 'main.py',
         'content': 'from fastapi import FastAPI\napp = FastAPI()\n'},
        {'path': 'extra.py', 'content': '# extra del modelo\n'}]})
    motor = MotorFalsoLocal(respuesta)
    resultado = crear_aplicacion(tmp_path, 'una api', 'api', 'mi-api',
                                 engine=motor, model='mateo-coder')
    assert resultado['origen'] == 'modelo'
    por_ruta = {c['path']: c['content'] for c in resultado['changes']}
    assert por_ruta['main.py'].startswith('from fastapi import FastAPI')
    assert 'extra.py' in por_ruta
    # La plantilla cubre lo que el modelo no tocó.
    assert 'tests/test_app.py' in por_ruta and 'requirements.txt' in por_ruta
