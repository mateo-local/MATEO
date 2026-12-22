"""Pruebas de los tipos nuevos de «Crear aplicación» (1.5.0): react, juego
y escritorio.

Cada tipo se verifica en tres niveles: el plan lista sus archivos y pruebas,
el scaffold trae el contenido completo y funcional, y el flujo completo
(aplicar → probar → deshacer) ejecuta sus pruebas reales en un proyecto
temporal. Las pruebas de JavaScript usan `node --check` (juego) o el
comprobador de estructura `scripts/check.mjs` (react) cuando Node.js está
disponible; sin Node, el juego cae a una validación sintáctica básica en
Python (`_js_sintaxis_basica`) y React queda en SIN EJECUTABLE, como el flujo
actual. Ninguna prueba descarga modelos, paquetes npm ni runtimes.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import core.project_tools as pt
from core.dev_agent import (crear_aplicacion, ejecutar_pruebas,
                            generar_plan_aplicacion, scaffold_changes)
from core.project_tools import (apply_changes, list_snapshots,
                                preview_changes, restore_snapshot)


def _tiene_node():
    return shutil.which('node') is not None


def _tiene_npm():
    return shutil.which('npm') is not None


def _js_sintaxis_basica(texto):
    """Validación sintáctica mínima de JavaScript sin Node: quita comentarios
    y cadenas de forma aproximada y comprueba que (), {} y [] cierran.
    No sustituye a `node --check`; solo evita que el scaffold se dé por
    bueno con un archivo roto cuando no hay Node.js en la máquina."""
    limpio = []
    i = 0
    while i < len(texto):
        dos = texto[i:i + 2]
        if dos == '//':
            while i < len(texto) and texto[i] != '\n':
                i += 1
        elif dos == '/*':
            fin = texto.find('*/', i + 2)
            i = len(texto) if fin < 0 else fin + 2
        elif texto[i] in ('"', "'", '`'):
            comilla = texto[i]
            i += 1
            while i < len(texto) and texto[i] != comilla:
                if texto[i] == '\\':
                    i += 1
                i += 1
            i += 1
        else:
            limpio.append(texto[i])
            i += 1
    pila = []
    pares = {')': '(', '}': '{', ']': '['}
    for caracter in ''.join(limpio):
        if caracter in '({[':
            pila.append(caracter)
        elif caracter in ')}]':
            if not pila or pila.pop() != pares[caracter]:
                return False
    return not pila


def _aplicar(root, tipo, nombre, descripcion):
    resultado = crear_aplicacion(root, descripcion, tipo, nombre)
    assert resultado['origen'] == 'plantilla'
    snapshot, escritos = apply_changes(root, resultado['changes'])
    assert snapshot is not None
    return resultado, escritos


# ---------------------------------------------------------------------- plan
def test_plan_react_lista_archivos_y_pruebas():
    plan = generar_plan_aplicacion('una app de notas', 'react', 'mis-notas')
    assert plan['archivos'] == ['package.json', 'index.html', 'vite.config.js',
                                'src/main.jsx', 'src/App.jsx', 'src/App.css',
                                'scripts/check.mjs', 'README.md']
    assert plan['pruebas'] == ['npm test --silent']
    assert 'npm install' in plan['arranque'] and 'npm run dev' in plan['arranque']


def test_plan_juego_lista_archivos_y_pruebas():
    plan = generar_plan_aplicacion('un juego de naves', 'juego', 'naves')
    assert plan['archivos'] == ['index.html', 'game.js', 'styles.css',
                                'package.json', 'README.md']
    assert plan['pruebas'] == ['npm test --silent']
    assert 'index.html' in plan['arranque']


def test_plan_escritorio_lista_archivos_y_pruebas():
    plan = generar_plan_aplicacion('una app de notas de escritorio', 'escritorio', 'notas')
    assert plan['archivos'] == ['main.py', 'requirements.txt', 'pyproject.toml',
                                'tests/test_app.py', 'README.md']
    assert plan['pruebas'] == ['python -m pytest -q']
    assert 'pip install -r requirements.txt' in plan['arranque']
    assert 'python main.py' in plan['arranque']


# ------------------------------------------------------------------ plantillas
def test_scaffold_react_tiene_contenido_funcional():
    cambios = scaffold_changes('react', 'mis-notas', 'una app de notas')
    por_ruta = {c['path']: c['content'] for c in cambios}
    assert set(por_ruta) == {'package.json', 'index.html', 'vite.config.js',
                             'src/main.jsx', 'src/App.jsx', 'src/App.css',
                             'scripts/check.mjs', 'README.md'}
    package = json.loads(por_ruta['package.json'])
    assert package['dependencies']['react'].startswith('^18')
    assert package['dependencies']['react-dom'].startswith('^18')
    assert package['devDependencies']['vite'].startswith('^5')
    assert package['scripts']['test'] == 'node scripts/check.mjs'
    assert package['scripts']['dev'] == 'vite'
    assert 'id="root"' in por_ruta['index.html']
    assert '/src/main.jsx' in por_ruta['index.html']
    assert 'createRoot' in por_ruta['src/main.jsx']
    assert "from './App.jsx'" in por_ruta['src/main.jsx']
    assert 'export default function App' in por_ruta['src/App.jsx']
    assert 'useState' in por_ruta['src/App.jsx']
    assert 'mis-notas' in por_ruta['src/App.jsx']
    assert 'npm install' in por_ruta['README.md']


def test_scaffold_react_check_pasa_y_detecta_el_fallo(tmp_path):
    if not _tiene_node():
        pytest.skip('sin Node.js en la máquina')
    root = tmp_path / 'proyecto'
    root.mkdir()
    for cambio in scaffold_changes('react', 'mis-notas', 'una app de notas'):
        ruta = root / cambio['path']
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(cambio['content'], encoding='utf-8')
    bueno = subprocess.run(['node', 'scripts/check.mjs'], cwd=root,
                           capture_output=True, text=True)
    assert bueno.returncode == 0, bueno.stdout + bueno.stderr
    assert 'correcta' in bueno.stdout
    # Roto: App.jsx sin exportar el componente.
    (root / 'src' / 'App.jsx').write_text(
        'import { useState } from "react";\nfunction App() { return null; }\n',
        encoding='utf-8')
    roto = subprocess.run(['node', 'scripts/check.mjs'], cwd=root,
                          capture_output=True, text=True)
    assert roto.returncode != 0
    assert 'export' in roto.stderr


def test_scaffold_juego_es_jugable_y_su_js_es_valido(tmp_path):
    cambios = scaffold_changes('juego', 'naves', 'un juego de naves')
    por_ruta = {c['path']: c['content'] for c in cambios}
    assert set(por_ruta) == {'index.html', 'game.js', 'styles.css',
                             'package.json', 'README.md'}
    js = por_ruta['game.js']
    assert 'requestAnimationFrame' in js
    assert "getElementById('juego')" in js
    assert 'keydown' in js and 'keyup' in js
    assert 'ArrowLeft' in js and 'KeyW' in js
    assert 'canvas' in por_ruta['index.html']
    assert 'juego' in por_ruta['index.html']
    package = json.loads(por_ruta['package.json'])
    assert package['scripts']['test'] == 'node --check game.js'
    if _tiene_node():
        ruta_js = tmp_path / 'game.js'
        ruta_js.write_text(js, encoding='utf-8')
        comprobado = subprocess.run(['node', '--check', str(ruta_js)],
                                    capture_output=True, text=True)
        assert comprobado.returncode == 0, comprobado.stderr
    else:
        # Sin Node: validación sintáctica básica en Python.
        assert _js_sintaxis_basica(js)


def test_js_sintaxis_basica_detecta_llaves_sin_cerrar():
    assert _js_sintaxis_basica('function f() { return 1; }')
    assert not _js_sintaxis_basica('function f() { return 1; ')
    assert not _js_sintaxis_basica('const a = [1, 2);')
    assert _js_sintaxis_basica('const s = "}"; // } comentario\n')


def test_scaffold_escritorio_tiene_ventana_y_pruebas():
    cambios = scaffold_changes('escritorio', 'notas', 'una app de notas de escritorio')
    por_ruta = {c['path']: c['content'] for c in cambios}
    assert set(por_ruta) == {'main.py', 'requirements.txt', 'pyproject.toml',
                             'tests/test_app.py', 'README.md'}
    assert 'QMainWindow' in por_ruta['main.py']
    assert 'def crear_ventana' in por_ruta['main.py']
    assert 'if __name__ == "__main__":' in por_ruta['main.py']
    assert 'PySide6' in por_ruta['requirements.txt']
    assert 'QT_QPA_PLATFORM' in por_ruta['tests/test_app.py']
    assert 'offscreen' in por_ruta['tests/test_app.py']
    assert 'boton.click()' in por_ruta['tests/test_app.py']
    assert 'py_compile' in por_ruta['tests/test_app.py']


# ------------------------------------------------- flujo completo por cada tipo
def test_flujo_completo_react_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    if not _tiene_npm():
        pytest.skip('sin npm en la máquina')
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()

    resultado, escritos = _aplicar(root, 'react', 'mis-notas', 'una app de notas')
    assert sorted(escritos) == sorted(resultado['plan']['archivos'])
    assert (root / 'src' / 'App.jsx').exists()

    informe = ejecutar_pruebas(root)
    assert informe['ok'] is True, informe['salida']
    assert informe['estado'] == 'PASARON'

    _, restaurados = restore_snapshot(list_snapshots()[0]['id'])
    assert sorted(restaurados) == sorted(escritos)
    assert not (root / 'src' / 'App.jsx').exists()
    assert not (root / 'package.json').exists()


def test_flujo_completo_juego_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    if not _tiene_npm():
        pytest.skip('sin npm en la máquina')
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()

    resultado, escritos = _aplicar(root, 'juego', 'naves', 'un juego de naves')
    assert sorted(escritos) == sorted(resultado['plan']['archivos'])

    informe = ejecutar_pruebas(root)
    assert informe['ok'] is True, informe['salida']
    assert informe['estado'] == 'PASARON'

    _, restaurados = restore_snapshot(list_snapshots()[0]['id'])
    assert sorted(restaurados) == sorted(escritos)
    assert not (root / 'game.js').exists()


def test_flujo_completo_escritorio_aplicar_probar_y_deshacer(tmp_path, monkeypatch):
    pytest.importorskip('PySide6')
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()

    resultado = crear_aplicacion(root, 'una app de notas de escritorio',
                                 'escritorio', 'notas')
    assert resultado['origen'] == 'plantilla'
    diff = preview_changes(root, resultado['changes'])
    assert '5 archivo(s) nuevo(s)' in diff
    snapshot, escritos = apply_changes(root, resultado['changes'])
    assert snapshot is not None
    assert sorted(escritos) == sorted(resultado['plan']['archivos'])

    informe = ejecutar_pruebas(root)
    assert informe['ok'] is True, informe['salida']
    assert informe['estado'] == 'PASARON'
    assert '4 passed' in informe['salida']

    _, restaurados = restore_snapshot(list_snapshots()[0]['id'])
    assert sorted(restaurados) == sorted(escritos)
    assert not (root / 'main.py').exists()
    assert not (root / 'tests' / 'test_app.py').exists()


def test_react_sin_node_informa_sin_ejecutable(tmp_path, monkeypatch):
    """Sin Node.js en el PATH, `npm test` no se puede lanzar y el informe lo
    dice sin romperse (el mismo comportamiento que el flujo actual)."""
    monkeypatch.setenv('PATH', str(tmp_path))  # PATH vacío de ejecutables
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'package.json').write_text('{"name":"x"}', encoding='utf-8')
    informe = ejecutar_pruebas(root)
    assert informe['ok'] is False
    assert informe['estado'] == 'SIN EJECUTABLE'


def test_crear_con_motor_mock_fusiona_plantilla_react(tmp_path):
    """La fusión plantilla + modelo es genérica: también funciona con react."""
    from core.dev_agent import crear_aplicacion as _crear  # noqa: F401 (claridad)

    class MotorFalsoLocal:
        def __init__(self, respuesta):
            self.respuesta = respuesta

        def chat(self, model, messages, options, stop, on_chunk, **kw):
            return self.respuesta

    respuesta = json.dumps({'changes': [
        {'path': 'src/App.jsx',
         'content': 'export default function App() { return <h1>Notas</h1>; }\n'},
        {'path': 'src/extra.jsx', 'content': '// extra del modelo\n'}]})
    motor = MotorFalsoLocal(respuesta)
    resultado = _crear(tmp_path, 'una app de notas', 'react', 'mis-notas',
                       engine=motor, model='mateo-coder')
    assert resultado['origen'] == 'modelo'
    por_ruta = {c['path']: c['content'] for c in resultado['changes']}
    assert por_ruta['src/App.jsx'].startswith('export default function App()')
    assert 'src/extra.jsx' in por_ruta
    # La plantilla cubre lo que el modelo no tocó.
    assert 'package.json' in por_ruta and 'scripts/check.mjs' in por_ruta
