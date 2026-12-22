from __future__ import annotations
import json
import re
import subprocess
from . import proceso
import sys
from pathlib import Path

from .project_tools import (ProjectIndex, _safe_target, apply_changes,
                          parse_changes)

PLAN_SYSTEM = """Eres MATEO Developer, un ingeniero de software senior que trabaja sobre el proyecto local del usuario.

Analiza el repositorio con rigor y responde en el mismo idioma del usuario con este formato:

1. Diagnóstico: qué está pasando realmente, citando los archivos y las líneas relevantes.
2. Archivos implicados: lista de rutas exactas que hay que tocar.
3. Plan: pasos concretos y mínimos, en orden.
4. Riesgos: qué podría romperse y cómo comprobarlo.
5. Pruebas: comandos exactos para verificar el cambio.

Reglas:
- No inventes archivos, funciones, APIs ni resultados de pruebas: si no aparece en el contexto, no existe.
- Si falta información para decidir, dilo explícitamente en vez de suponer.
- Prefiere el cambio más pequeño que resuelve el problema."""

CHANGE_SYSTEM = """Eres MATEO Developer. Devuelves un objeto JSON con los cambios propuestos.

Formato exacto:
{"changes":[{"path":"ruta/relativa.ext","content":"contenido COMPLETO del archivo"}],"summary":"resumen breve","tests":["comando de prueba"]}

Reglas:
- `content` debe contener el archivo ENTERO, no un fragmento ni un parche.
- Dentro de las cadenas JSON usa \\n para los saltos de línea y \\" para las comillas dobles. Nunca escribas un salto de línea real dentro de una cadena.
- Sin comas finales. Sin comentarios. Sin bloques de código alrededor.
- Usa solo rutas relativas al proyecto. Nunca rutas absolutas, nunca "..".
- Modifica únicamente archivos que aparezcan en el contexto o crea los estrictamente necesarios.
- Nunca incluyas secretos, tokens ni contraseñas.
- Si el cambio es imposible con la información disponible, devuelve {"changes":[],"summary":"motivo","tests":[]}."""

# Esquema que se le pasa al motor para forzar la salida. Con esto el modelo no
# puede emitir JSON inválido: la decodificación restringida hace imposible
# escribir una coma de más o dejar una llave sin cerrar. Antes se confiaba en
# el prompt y se reparaba la salida a posteriori; ahora el error no llega a
# producirse.
CHANGE_SCHEMA = {
    'type': 'object',
    'properties': {
        'changes': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string'},
                    'content': {'type': 'string'},
                },
                'required': ['path', 'content'],
            },
        },
        'summary': {'type': 'string'},
        'tests': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['changes'],
}


def project_context(root, task):
    index = ProjectIndex(root)
    files = index.relevant(task)
    text = index.summary() + '\n\nARCHIVOS RELEVANTES:\n'
    for item in files:
        text += f"\n--- {item['path']} ---\n{item['content']}\n"
    return text


# ============================================================ Crear aplicación
# Flujo guiado sobre el Developer existente: prompt → plan visible → archivos
# con diff previo, respaldo y aplicar atómico (project_tools) → pruebas del
# proyecto → deshacer con el snapshot. El modelo real no está disponible en
# pruebas, así que todo funciona también sin motor: la base se genera desde
# plantillas deterministas y el modelo, cuando existe, enriquece el contenido.
#
# Alcance deliberado: la aplicación se crea DENTRO del proyecto abierto
# (una carpeta vacía sirve como proyecto nuevo). El Developer solo sabe
# trabajar dentro de su raíz —las rutas se validan con `_safe_target` y
# cualquier ".." se bloquea— así que crear proyectos fuera de la carpeta
# abierta no encaja con la arquitectura actual y queda pendiente (ver
# `generar_plan_aplicacion` y el informe de la Parte B).

CREATE_APP_SYSTEM = """Eres MATEO Developer. Creas una aplicación completa desde la descripción del usuario.

Devuelves un objeto JSON con los archivos de la aplicación.

Formato exacto:
{"changes":[{"path":"ruta/relativa.ext","content":"contenido COMPLETO del archivo"}],"summary":"resumen breve","tests":["comando de prueba"],"app_type":"web|python|react|juego|escritorio|api|discord|telegram|extension|cli|pygame|sqlite|landing|inventario|clientes|gastos|citas|tienda","name":"nombre-de-la-app","steps":["paso 1","paso 2"]}

Reglas:
- `content` debe contener el archivo ENTERO, no un fragmento ni un parche.
- Dentro de las cadenas JSON usa \\n para los saltos de línea y \\" para las comillas dobles. Nunca escribas un salto de línea real dentro de una cadena.
- Sin comas finales. Sin comentarios. Sin bloques de código alrededor.
- Usa solo rutas relativas al proyecto. Nunca rutas absolutas, nunca "..".
- Incluye TODOS los archivos base del tipo pedido (te los dan en el mensaje) con su contenido completo y funcional, y añade solo los archivos extra que la aplicación necesite de verdad.
- La aplicación debe funcionar tal cual al aplicar los cambios: para "web" un index.html que se abre en el navegador; para "python" un main.py que se ejecuta con `python main.py`; para "react" un proyecto Vite con src/App.jsx que arranca con `npm install` y `npm run dev`; para "juego" un index.html con canvas y game.js que se abre en el navegador; para "escritorio" un main.py con PySide6 que se ejecuta con `python main.py` tras `pip install -r requirements.txt`; para "api" un main.py con FastAPI que arranca con `uvicorn main:app --reload`; para "discord" un bot.py con discord.py que lee el token de la variable de entorno DISCORD_TOKEN y responde a !hola; para "telegram" un bot.py con python-telegram-bot que lee el token de TELEGRAM_TOKEN y responde a /start; para "extension" un manifest.json Manifest V3 con popup.html y popup.js que se carga descomprimida en chrome://extensions; para "cli" un main.py con argparse y subcomandos que se ejecuta con `python main.py --help`; para "pygame" un main.py con Pygame que se ejecuta con `python main.py` tras `pip install -r requirements.txt`; para "sqlite" una app.py con db.py (SQLite) que se ejecuta con `python app.py --help`; para "landing" un index.html con hero, secciones y formulario que se abre en el navegador; para "inventario" una app.py con db.py (SQLite: productos con nombre, cantidad y precio, agregar/listar/buscar/retirar y valor total del stock); para "clientes" una app.py con db.py (SQLite: clientes con nombre, teléfono, email y notas, agregar/listar/buscar/eliminar); para "gastos" una app.py con db.py (SQLite: gastos con concepto, cantidad, categoría y fecha, agregar/listar y resumen por categoría con gráfica de barras en texto); para "citas" una app.py con db.py (SQLite: citas con cliente, fecha, hora y motivo, agendar/listar/hoy/cancelar, sin dos citas a la misma fecha y hora); para "tienda" una app.py con db.py (SQLite: productos con precio y stock, y carrito con agregar/ver/quitar/comprar; comprar descuenta el stock y vacía el carrito). Los datos de estos cinco tipos se guardan SOLO en local (archivo SQLite junto a la app, sin nube ni cuentas).
- Varios archivos: organiza el proyecto en varios archivos con la interfaz, la lógica y los datos separados (por ejemplo en "web" index.html + styles.css + app.js + datos.js con los datos aparte; en los tipos Python app.py + db.py + tests/test_app.py). Nunca metas toda la aplicación en un solo archivo cuando tenga partes distintas: cada archivo tiene un papel claro y la respuesta lista todos con sus rutas relativas.
- Incluye pruebas que comprueben que la aplicación arranca: para "python" un archivo tests/test_app.py; para "web" y "juego" un package.json con `"test": "node --check app.js"` (o game.js en el juego); para "react" un package.json con `"test": "node scripts/check.mjs"` y el archivo scripts/check.mjs que valida la estructura; para "escritorio" un archivo tests/test_app.py que crea la ventana sin mostrarla (QT_QPA_PLATFORM=offscreen); para "api" un tests/test_app.py que compila main.py y, si FastAPI está instalado, arranca la app con TestClient (si no está, la prueba se salta, no falla); para "discord" y "telegram" un tests/test_app.py que compila bot.py y comprueba que el token se lee de la variable de entorno (nunca un token real); para "extension" y "landing" un package.json con `"test": "node scripts/check.mjs"` y el archivo scripts/check.mjs que valida el manifiesto o el HTML y los archivos referenciados; para "cli" un tests/test_app.py que ejecuta el CLI con --help y con un subcomando real en subprocess; para "pygame" un tests/test_app.py que compila main.py y, si Pygame está instalado, abre la ventana con el driver dummy (si no está, se salta); para "sqlite" un tests/test_app.py que crea la base de datos en un directorio temporal, inserta y lee de vuelta; para "inventario", "clientes", "gastos", "citas" y "tienda" un tests/test_app.py que crea la base de datos en un directorio temporal, inserta y lee de vuelta (en "gastos" además comprueba el resumen por categoría y su gráfica; en "citas" que no se pueden agendar dos citas a la misma fecha y hora; en "tienda" que el carrito suma bien y que comprar descuenta el stock y vacía el carrito).
- `tests` lleva los comandos exactos para verificarla, en orden.
- Nunca incluyas secretos, tokens ni contraseñas.
- Si el cambio es imposible con la información disponible, devuelve {"changes":[],"summary":"motivo","tests":[],"app_type":"web","name":"","steps":[]}."""

CREATE_APP_SCHEMA = {
    'type': 'object',
    'properties': {
        'changes': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string'},
                    'content': {'type': 'string'},
                },
                'required': ['path', 'content'],
            },
        },
        'summary': {'type': 'string'},
        'tests': {'type': 'array', 'items': {'type': 'string'}},
        'app_type': {'type': 'string'},
        'name': {'type': 'string'},
        'steps': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['changes'],
}

# Tipos de aplicación que el flujo sabe crear. La lista es corta a propósito:
# cada tipo necesita su plantilla base, su comando de pruebas y su forma de
# arrancar, y añadir uno sin esas tres cosas dejaría el flujo a medias.
TIPOS_APP = {
    'web': {
        'etiqueta': 'App web (HTML/CSS/JS)',
        'descripcion': 'Página web que se abre en el navegador, con HTML, CSS y JavaScript.',
        'archivos': ['index.html', 'styles.css', 'app.js', 'package.json', 'README.md'],
        'pruebas': ['npm test --silent'],
        'arranque': 'Abre index.html en el navegador, o ejecuta `npm start` para servirla en http://localhost:8000.',
    },
    'python': {
        'etiqueta': 'Script Python',
        'descripcion': 'Programa de consola en Python, con su prueba de humo.',
        'archivos': ['main.py', 'pyproject.toml', 'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': 'Ejecuta `python main.py`.',
    },
    # [1.5.0 tipos-app] Tres tipos nuevos: react, juego y escritorio.
    'react': {
        'etiqueta': 'App React (Vite)',
        'descripcion': 'Aplicación React con Vite, lista para desarrollar en el navegador.',
        'archivos': ['package.json', 'index.html', 'vite.config.js', 'src/main.jsx',
                     'src/App.jsx', 'src/App.css', 'scripts/check.mjs', 'README.md'],
        'pruebas': ['npm test --silent'],
        'arranque': ('Instala las dependencias con `npm install` y ejecuta `npm run dev` '
                     '(abre http://localhost:5173). Necesita Node.js instalado.'),
    },
    'juego': {
        'etiqueta': 'Juego HTML5 (canvas)',
        'descripcion': 'Juego 2D en canvas con bucle de juego, controles de teclado y puntuación.',
        'archivos': ['index.html', 'game.js', 'styles.css', 'package.json', 'README.md'],
        'pruebas': ['npm test --silent'],
        'arranque': 'Abre index.html en el navegador para jugar.',
    },
    'escritorio': {
        'etiqueta': 'App de escritorio (PySide6)',
        'descripcion': 'Ventana de escritorio en PySide6, el mismo framework que usa MATEO.',
        'archivos': ['main.py', 'requirements.txt', 'pyproject.toml',
                     'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': ('Instala las dependencias con `pip install -r requirements.txt` '
                     'y ejecuta `python main.py`.'),
    },
    # [1.5.0 tipos-app-2] Ocho tipos nuevos: api, discord, telegram,
    # extension, cli, pygame, sqlite y landing.
    'api': {
        'etiqueta': 'API REST (FastAPI)',
        'descripcion': 'API REST en FastAPI con endpoints JSON y documentación automática.',
        'archivos': ['main.py', 'requirements.txt', 'pyproject.toml',
                     'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': ('Instala las dependencias con `pip install -r requirements.txt` '
                     'y ejecuta `uvicorn main:app --reload` '
                     '(abre http://127.0.0.1:8000/docs).'),
    },
    'discord': {
        'etiqueta': 'Bot de Discord',
        'descripcion': 'Bot de Discord con discord.py que responde al comando !hola.',
        'archivos': ['bot.py', 'requirements.txt', 'pyproject.toml',
                     'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': ('Crea el bot en el portal de Discord, define la variable '
                     'DISCORD_TOKEN con su token, instala con '
                     '`pip install -r requirements.txt` y ejecuta `python bot.py`.'),
    },
    'telegram': {
        'etiqueta': 'Bot de Telegram',
        'descripcion': 'Bot de Telegram con python-telegram-bot que responde a /start.',
        'archivos': ['bot.py', 'requirements.txt', 'pyproject.toml',
                     'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': ('Crea el bot con @BotFather, define la variable '
                     'TELEGRAM_TOKEN con su token, instala con '
                     '`pip install -r requirements.txt` y ejecuta `python bot.py`.'),
    },
    'extension': {
        'etiqueta': 'Extensión de Chrome',
        'descripcion': 'Extensión de Chrome (Manifest V3) con popup y contador.',
        'archivos': ['manifest.json', 'popup.html', 'popup.js',
                     'scripts/check.mjs', 'package.json', 'README.md'],
        'pruebas': ['npm test --silent'],
        'arranque': ('Abre chrome://extensions, activa el modo de desarrollador '
                     'y carga esta carpeta con «Cargar descomprimida».'),
    },
    'cli': {
        'etiqueta': 'App de consola / CLI',
        'descripcion': 'Aplicación de consola en Python con subcomandos (argparse).',
        'archivos': ['main.py', 'pyproject.toml', 'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': 'Ejecuta `python main.py --help` para ver los subcomandos.',
    },
    'pygame': {
        'etiqueta': 'Juego Pygame',
        'descripcion': 'Juego 2D en Pygame con ventana, controles de teclado y salida con ESC.',
        'archivos': ['main.py', 'requirements.txt', 'pyproject.toml',
                     'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': ('Instala las dependencias con `pip install -r requirements.txt` '
                     'y ejecuta `python main.py` (ESC o cerrar la ventana para salir).'),
    },
    'sqlite': {
        'etiqueta': 'App con base de datos SQLite',
        'descripcion': 'Aplicación de consola con persistencia en SQLite (crear, insertar, listar).',
        'archivos': ['app.py', 'db.py', 'pyproject.toml',
                     'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': 'Ejecuta `python app.py --help` para ver los comandos.',
    },
    'landing': {
        'etiqueta': 'Landing page',
        'descripcion': 'Página estática de presentación con hero, secciones y formulario de contacto.',
        'archivos': ['index.html', 'styles.css', 'scripts/check.mjs',
                     'package.json', 'README.md'],
        'pruebas': ['npm test --silent'],
        'arranque': 'Abre index.html en el navegador.',
    },
    # [1.7.15 creador] Cinco tipos con persistencia LOCAL (SQLite junto a
    # la app, sin nube ni cuentas): inventario, clientes, gastos, citas y
    # tienda. Siguen el mismo patrón del tipo 'sqlite' (app.py + db.py +
    # tests/test_app.py + README.md) para que la vista previa ejecutable
    # y las pruebas funcionen igual que en él.
    'inventario': {
        'etiqueta': 'Inventario (SQLite local)',
        'descripcion': 'Control de inventario con persistencia local en SQLite: productos con cantidad y precio, agregar, listar, buscar, retirar stock y valor total.',
        'archivos': ['app.py', 'db.py', 'pyproject.toml',
                     'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': 'Ejecuta `python app.py --help` para ver los comandos.',
    },
    'clientes': {
        'etiqueta': 'Lista de clientes (SQLite local)',
        'descripcion': 'Lista de clientes con persistencia local en SQLite: nombre, teléfono, email y notas, agregar, listar, buscar y eliminar.',
        'archivos': ['app.py', 'db.py', 'pyproject.toml',
                     'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': 'Ejecuta `python app.py --help` para ver los comandos.',
    },
    'gastos': {
        'etiqueta': 'Control de gastos (SQLite local)',
        'descripcion': 'Control de gastos con persistencia local en SQLite: concepto, cantidad, categoría y fecha, con resumen por categoría y gráfica de barras en texto.',
        'archivos': ['app.py', 'db.py', 'pyproject.toml',
                     'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': 'Ejecuta `python app.py --help` para ver los comandos.',
    },
    'citas': {
        'etiqueta': 'Sistema de citas (SQLite local)',
        'descripcion': 'Sistema de citas con persistencia local en SQLite: cliente, fecha, hora y motivo, agendar, listar, ver las de hoy y cancelar, sin dos citas a la misma hora.',
        'archivos': ['app.py', 'db.py', 'pyproject.toml',
                     'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': 'Ejecuta `python app.py --help` para ver los comandos.',
    },
    'tienda': {
        'etiqueta': 'Tienda con carrito (SQLite local)',
        'descripcion': 'Tienda con carrito y persistencia local en SQLite: productos con precio y stock, carrito con agregar, ver, quitar y comprar (comprar descuenta el stock).',
        'archivos': ['app.py', 'db.py', 'pyproject.toml',
                     'tests/test_app.py', 'README.md'],
        'pruebas': ['python -m pytest -q'],
        'arranque': 'Ejecuta `python app.py --help` para ver los comandos.',
    },
}


def _slug_nombre(nombre):
    """Convierte un nombre libre en un nombre de proyecto seguro: minúsculas,
    guiones en lugar de espacios y solo letras, números y guiones. Un nombre
    con "/" o ".." aquí acabaría en una ruta fuera del proyecto."""
    slug = re.sub(r'[^a-z0-9]+', '-', str(nombre or '').strip().lower()).strip('-')
    return slug[:40] or 'mi-app'


def _nombre_desde_prompt(prompt):
    palabras = re.findall(r'[\wáéíóúñ]+', str(prompt).lower())[:4]
    return _slug_nombre('-'.join(palabras))


def generar_plan_aplicacion(prompt, tipo='web', nombre=None):
    """Plan visible ANTES de aplicar nada: tipo, nombre, archivos que se
    crearán, pasos y comandos de prueba. No toca el disco ni necesita modelo.

    La aplicación se crea dentro del proyecto abierto: para empezar una app
    nueva, Mateo abre una carpeta vacía como proyecto. Crear la carpeta fuera
    del proyecto abierto no es posible con `project_tools`, que solo escribe
    dentro de su raíz."""
    prompt = (prompt or '').strip()
    if not prompt:
        raise ValueError('Describe qué aplicación quieres crear.')
    tipo = (tipo or 'web').strip().lower()
    if tipo not in TIPOS_APP:
        raise ValueError(
            f'Tipo de aplicación no soportado: {tipo!r}. '
            f'Tipos disponibles: {", ".join(sorted(TIPOS_APP))}.')
    info = TIPOS_APP[tipo]
    nombre = _slug_nombre(nombre) if (nombre or '').strip() else _nombre_desde_prompt(prompt)
    pasos = [
        'Crear la estructura base de la aplicación en el proyecto abierto.',
        'Escribir el contenido de cada archivo (con el modelo, si hay uno instalado).',
        'Validar los archivos generados (sintaxis y estructura) y corregirlos con el modelo si hace falta (hasta 3 vueltas).',
        'Revisar el diff antes de aplicar.',
        'Aplicar los cambios con respaldo.',
        'Ejecutar las pruebas: ' + '; '.join(info['pruebas']) + '.',
        info['arranque'],
    ]
    return {
        'tipo': tipo,
        'etiqueta': info['etiqueta'],
        'nombre': nombre,
        'descripcion': prompt,
        'archivos': list(info['archivos']),
        'estructura': [{'archivo': a, 'rol': _rol_archivo(a)} for a in info['archivos']],
        'pasos': pasos,
        'pruebas': list(info['pruebas']),
        'arranque': info['arranque'],
        'resumen': f"{info['etiqueta']} «{nombre}»: {prompt}",
    }


def _plantilla(texto, nombre, descripcion):
    slug = _slug_nombre(nombre)
    return (texto.replace('__NOMBRE__', nombre)
                 .replace('__SLUG__', slug)
                 .replace('__DESCRIPCION__', descripcion))


_PLANTILLAS = {
    'web': {
        'index.html': """<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>__NOMBRE__</title>
  <link rel="stylesheet" href="styles.css">
</head>
<body>
  <main class="app">
    <h1>__NOMBRE__</h1>
    <p>__DESCRIPCION__</p>
    <p class="contador">Clics: <strong id="contador">0</strong></p>
    <button id="boton" type="button">Haz clic</button>
  </main>
  <script src="app.js"></script>
</body>
</html>
""",
        'styles.css': """/* __NOMBRE__: estilos base. */
* { box-sizing: border-box; }

body {
  margin: 0;
  font-family: system-ui, sans-serif;
  background: #111;
  color: #f5f5f5;
}

.app {
  max-width: 640px;
  margin: 10vh auto;
  padding: 32px;
  text-align: center;
}

button {
  padding: 10px 22px;
  font-size: 16px;
  border: none;
  border-radius: 8px;
  background: #53fc18;
  color: #111;
  cursor: pointer;
}
""",
        'app.js': """// __NOMBRE__: lógica de la aplicación.
let clics = 0;
const contador = document.getElementById('contador');
const boton = document.getElementById('boton');
boton.addEventListener('click', () => {
  clics += 1;
  contador.textContent = clics;
});
""",
        'package.json': """{
  "name": "__SLUG__",
  "version": "0.1.0",
  "private": true,
  "description": "__DESCRIPCION__",
  "scripts": {
    "test": "node --check app.js",
    "start": "python3 -m http.server 8000"
  }
}
""",
        'README.md': """# __NOMBRE__

__DESCRIPCION__

## Cómo usarla

Abre `index.html` en el navegador, o ejecuta `npm start` y entra a http://localhost:8000.

## Pruebas

```
npm test
```

Comprueba que `app.js` no tiene errores de sintaxis (necesita Node.js instalado).
""",
    },
    'python': {
        'main.py': '''"""__NOMBRE__: __DESCRIPCION__

Ejecuta con: python main.py
Pruebas con: python -m pytest -q
"""


def main():
    """Punto de entrada de la aplicación."""
    print("Hola desde __NOMBRE__: __DESCRIPCION__")


if __name__ == "__main__":
    main()
''',
        'pyproject.toml': """[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"

[tool.pytest.ini_options]
testpaths = ["tests"]
""",
        'tests/test_app.py': '''"""Prueba de humo de __NOMBRE__: la aplicación arranca y responde."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import main


def test_main_no_falla(capsys):
    main()
    assert "__NOMBRE__" in capsys.readouterr().out
''',
        'README.md': """# __NOMBRE__

__DESCRIPCION__

## Cómo usarla

```
python main.py
```

## Pruebas

```
python -m pytest -q
```
""",
    },
    # [1.5.0 tipos-app] Plantillas de react, juego y escritorio.
    'react': {
        'package.json': """{
  "name": "__SLUG__",
  "version": "0.1.0",
  "private": true,
  "description": "__DESCRIPCION__",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "preview": "vite preview",
    "test": "node scripts/check.mjs"
  },
  "dependencies": {
    "react": "^18.3.1",
    "react-dom": "^18.3.1"
  },
  "devDependencies": {
    "@vitejs/plugin-react": "^4.3.0",
    "vite": "^5.4.0"
  }
}
""",
        'index.html': """<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>__NOMBRE__</title>
</head>
<body>
  <div id="root"></div>
  <script type="module" src="/src/main.jsx"></script>
</body>
</html>
""",
        'vite.config.js': """import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Configuración mínima de Vite para React.
export default defineConfig({
  plugins: [react()],
});
""",
        'src/main.jsx': """import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App.jsx';
import './App.css';

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
""",
        'src/App.jsx': """import { useState } from 'react';

// __NOMBRE__: __DESCRIPCION__
export default function App() {
  const [clics, setClics] = useState(0);
  return (
    <main className="app">
      <h1>__NOMBRE__</h1>
      <p>__DESCRIPCION__</p>
      <p className="contador">Clics: <strong>{clics}</strong></p>
      <button type="button" onClick={() => setClics(clics + 1)}>
        Haz clic
      </button>
    </main>
  );
}
""",
        'src/App.css': """/* __NOMBRE__: estilos base. */
* { box-sizing: border-box; }

body {
  margin: 0;
  font-family: system-ui, sans-serif;
  background: #111;
  color: #f5f5f5;
}

.app {
  max-width: 640px;
  margin: 10vh auto;
  padding: 32px;
  text-align: center;
}

button {
  padding: 10px 22px;
  font-size: 16px;
  border: none;
  border-radius: 8px;
  background: #53fc18;
  color: #111;
  cursor: pointer;
}
""",
        'scripts/check.mjs': """// Comprobación de la estructura de __NOMBRE__ (sin JSX compilado):
// verifica que los archivos base existen, que package.json declara React
// y que main.jsx / App.jsx se conectan entre sí. No necesita `npm install`.
// Uso: npm test
import { readFileSync, existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const raiz = join(dirname(fileURLToPath(import.meta.url)), '..');
const fallos = [];

function existe(ruta) {
  if (!existsSync(join(raiz, ruta))) {
    fallos.push(`falta el archivo ${ruta}`);
    return '';
  }
  return readFileSync(join(raiz, ruta), 'utf8');
}

const pkg = JSON.parse(existe('package.json') || '{}');
for (const dep of ['react', 'react-dom']) {
  if (!pkg.dependencies?.[dep]) fallos.push(`package.json no declara la dependencia ${dep}`);
}
if (!pkg.devDependencies?.vite) fallos.push('package.json no declara vite como dependencia de desarrollo');
if (pkg.scripts?.test !== 'node scripts/check.mjs') fallos.push('package.json no tiene el script "test" esperado');

const indexHtml = existe('index.html');
if (indexHtml && !indexHtml.includes('/src/main.jsx')) fallos.push('index.html no carga /src/main.jsx');
if (indexHtml && !indexHtml.includes('id="root"')) fallos.push('index.html no tiene el <div id="root">');

const main = existe('src/main.jsx');
if (main && !main.includes('createRoot')) fallos.push('src/main.jsx no usa createRoot');
if (main && !main.includes("from './App.jsx'")) fallos.push('src/main.jsx no importa App.jsx');

const app = existe('src/App.jsx');
if (app && !app.includes('export default')) fallos.push('src/App.jsx no exporta el componente por defecto');
if (app && !app.includes('function App')) fallos.push('src/App.jsx no define el componente App');

existe('vite.config.js');
existe('src/App.css');

if (fallos.length > 0) {
  console.error('Comprobación fallida:');
  for (const fallo of fallos) console.error(`- ${fallo}`);
  process.exit(1);
}
console.log('Estructura React correcta: package.json, index.html, vite.config.js, src/main.jsx y src/App.jsx.');
""",
        'README.md': """# __NOMBRE__

__DESCRIPCION__

## Requisitos

Node.js (https://nodejs.org) con npm. Sin Node.js no se puede instalar ni arrancar.

## Cómo usarla

```
npm install
npm run dev
```

Abre http://localhost:5173 en el navegador.

## Pruebas

```
npm test
```

Comprueba la estructura del proyecto (archivos base, dependencias React y
conexión entre main.jsx y App.jsx) sin necesidad de instalar nada.

## Construir para producción

```
npm run build
```
""",
    },
    'juego': {
        'index.html': """<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>__NOMBRE__</title>
  <link rel="stylesheet" href="styles.css">
</head>
<body>
  <main class="juego">
    <h1>__NOMBRE__</h1>
    <p>__DESCRIPCION__</p>
    <p class="hud">Puntos: <strong id="puntos">0</strong> · Vidas: <strong id="vidas">3</strong></p>
    <canvas id="juego" width="480" height="320"></canvas>
    <p class="ayuda">Muévete con las flechas o WASD. Recoge las monedas amarillas
      y esquiva el cuadrado rojo. Pulsa R o el botón para reiniciar.</p>
    <button id="reiniciar" type="button">Reiniciar</button>
    <p id="mensaje" class="mensaje"></p>
  </main>
  <script src="game.js"></script>
</body>
</html>
""",
        'game.js': """// __NOMBRE__: __DESCRIPCION__
// Juego 2D mínimo en canvas: recoge monedas y esquiva al enemigo.
const canvas = document.getElementById('juego');
const ctx = canvas.getContext('2d');
const puntosEl = document.getElementById('puntos');
const vidasEl = document.getElementById('vidas');
const mensajeEl = document.getElementById('mensaje');
const botonReiniciar = document.getElementById('reiniciar');

const ANCHO = canvas.width;
const ALTO = canvas.height;
const VELOCIDAD = 3;

let jugador;
let moneda;
let enemigo;
let puntos;
let vidas;
let teclas;
let terminado;
let ultimoTiempo;

function alAzar(min, max) {
  return Math.floor(Math.random() * (max - min + 1)) + min;
}

function nuevaMoneda() {
  return { x: alAzar(20, ANCHO - 20), y: alAzar(20, ALTO - 20), radio: 8 };
}

function reiniciar() {
  jugador = { x: ANCHO / 2, y: ALTO / 2, lado: 20 };
  moneda = nuevaMoneda();
  enemigo = { x: 40, y: 40, lado: 22, vx: 1.2, vy: 1 };
  puntos = 0;
  vidas = 3;
  teclas = {};
  terminado = false;
  ultimoTiempo = performance.now();
  puntosEl.textContent = puntos;
  vidasEl.textContent = vidas;
  mensajeEl.textContent = '';
}

function choca(a, b) {
  return a.x < b.x + b.lado && a.x + a.lado > b.x &&
         a.y < b.y + b.lado && a.y + a.lado > b.y;
}

function actualizar() {
  if (terminado) return;
  if (teclas.ArrowLeft || teclas.KeyA) jugador.x -= VELOCIDAD;
  if (teclas.ArrowRight || teclas.KeyD) jugador.x += VELOCIDAD;
  if (teclas.ArrowUp || teclas.KeyW) jugador.y -= VELOCIDAD;
  if (teclas.ArrowDown || teclas.KeyS) jugador.y += VELOCIDAD;
  jugador.x = Math.max(0, Math.min(ANCHO - jugador.lado, jugador.x));
  jugador.y = Math.max(0, Math.min(ALTO - jugador.lado, jugador.y));

  // El enemigo persigue al jugador.
  enemigo.vx += (jugador.x - enemigo.x) * 0.0004;
  enemigo.vy += (jugador.y - enemigo.y) * 0.0004;
  enemigo.x += enemigo.vx;
  enemigo.y += enemigo.vy;

  const centroMoneda = { x: moneda.x - moneda.radio, y: moneda.y - moneda.radio, lado: moneda.radio * 2 };
  if (choca(jugador, centroMoneda)) {
    puntos += 1;
    puntosEl.textContent = puntos;
    moneda = nuevaMoneda();
  }
  if (choca(jugador, enemigo)) {
    vidas -= 1;
    vidasEl.textContent = vidas;
    enemigo.x = 40;
    enemigo.y = 40;
    enemigo.vx = 1.2;
    enemigo.vy = 1;
    if (vidas <= 0) {
      terminado = true;
      mensajeEl.textContent = 'Fin del juego: conseguiste ' + puntos + ' puntos. Pulsa R para jugar otra vez.';
    }
  }
}

function dibujar() {
  ctx.fillStyle = '#111';
  ctx.fillRect(0, 0, ANCHO, ALTO);
  ctx.fillStyle = '#ffd23f';
  ctx.beginPath();
  ctx.arc(moneda.x, moneda.y, moneda.radio, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = '#e5484d';
  ctx.fillRect(enemigo.x, enemigo.y, enemigo.lado, enemigo.lado);
  ctx.fillStyle = '#53fc18';
  ctx.fillRect(jugador.x, jugador.y, jugador.lado, jugador.lado);
}

function bucle(tiempo) {
  const delta = tiempo - ultimoTiempo;
  ultimoTiempo = tiempo;
  if (delta < 100) actualizar();
  dibujar();
  requestAnimationFrame(bucle);
}

document.addEventListener('keydown', (evento) => {
  teclas[evento.code] = true;
  if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Space'].includes(evento.code)) {
    evento.preventDefault();
  }
  if (evento.code === 'KeyR' && terminado) reiniciar();
});
document.addEventListener('keyup', (evento) => {
  teclas[evento.code] = false;
});
botonReiniciar.addEventListener('click', reiniciar);

reiniciar();
requestAnimationFrame(bucle);
""",
        'styles.css': """/* __NOMBRE__: estilos base. */
* { box-sizing: border-box; }

body {
  margin: 0;
  font-family: system-ui, sans-serif;
  background: #111;
  color: #f5f5f5;
}

.juego {
  max-width: 520px;
  margin: 6vh auto;
  padding: 24px;
  text-align: center;
}

canvas {
  display: block;
  margin: 12px auto;
  border: 2px solid #53fc18;
  border-radius: 8px;
  background: #111;
}

button {
  padding: 10px 22px;
  font-size: 16px;
  border: none;
  border-radius: 8px;
  background: #53fc18;
  color: #111;
  cursor: pointer;
}

.ayuda { color: #bbb; font-size: 14px; }
.mensaje { min-height: 1.2em; font-weight: bold; }
""",
        'package.json': """{
  "name": "__SLUG__",
  "version": "0.1.0",
  "private": true,
  "description": "__DESCRIPCION__",
  "scripts": {
    "test": "node --check game.js",
    "start": "python3 -m http.server 8000"
  }
}
""",
        'README.md': """# __NOMBRE__

__DESCRIPCION__

## Cómo jugar

Abre `index.html` en el navegador. Muévete con las flechas o WASD, recoge las
monedas amarillas y esquiva el cuadrado rojo. Tienes 3 vidas; pulsa R o el
botón Reiniciar para volver a jugar.

## Pruebas

```
npm test
```

Comprueba que `game.js` no tiene errores de sintaxis (necesita Node.js instalado).
""",
    },
    'escritorio': {
        'main.py': '''"""__NOMBRE__: __DESCRIPCION__

App de escritorio en PySide6 (el mismo framework que usa MATEO).

Ejecuta con: python main.py
Pruebas con: python -m pytest -q
"""
import sys

from PySide6.QtWidgets import (QApplication, QLabel, QLineEdit, QMainWindow,
                               QPushButton, QStatusBar, QVBoxLayout, QWidget)


class VentanaPrincipal(QMainWindow):
    """Ventana principal: saludo, campo de nombre y botón."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("__NOMBRE__")
        self.resize(400, 200)

        self.etiqueta = QLabel("Hola desde __NOMBRE__")
        self.campo_nombre = QLineEdit()
        self.campo_nombre.setPlaceholderText("Escribe tu nombre…")
        self.boton = QPushButton("Saludar")
        self.boton.clicked.connect(self.saludar)

        contenido = QVBoxLayout()
        contenido.addWidget(self.etiqueta)
        contenido.addWidget(self.campo_nombre)
        contenido.addWidget(self.boton)
        central = QWidget()
        central.setLayout(contenido)
        self.setCentralWidget(central)
        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("__DESCRIPCION__")

    def saludar(self):
        """Actualiza el saludo con el nombre escrito, si hay uno."""
        nombre = self.campo_nombre.text().strip()
        if nombre:
            self.etiqueta.setText(f"Hola, {nombre}, desde __NOMBRE__")
        else:
            self.etiqueta.setText("Hola desde __NOMBRE__")


def crear_ventana():
    """Crea la ventana sin mostrarla (para pruebas y para `main`)."""
    return VentanaPrincipal()


def main():
    """Punto de entrada de la aplicación."""
    app = QApplication(sys.argv)
    ventana = crear_ventana()
    ventana.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
''',
        'requirements.txt': """PySide6>=6.5
""",
        'pyproject.toml': """[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"
dependencies = ["PySide6>=6.5"]

[tool.pytest.ini_options]
testpaths = ["tests"]
""",
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: compila, crea la ventana sin mostrarla y responde."""
import os
import py_compile
import sys
from pathlib import Path

# Sin ventana real: Qt dibuja fuera de pantalla (sirve también en Windows
# con `set QT_QPA_PLATFORM=offscreen` antes de ejecutar pytest).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from main import crear_ventana

pytest.importorskip("PySide6")


@pytest.fixture(scope="module")
def app_qt():
    """Una QApplication compartida para todas las pruebas del módulo."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


def test_main_compila_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    py_compile.compile(str(raiz / "main.py"), doraise=True)


def test_la_ventana_se_crea_sin_mostrarla(app_qt):
    ventana = crear_ventana()
    assert ventana.windowTitle() == "__NOMBRE__"
    assert ventana.etiqueta is not None
    assert ventana.campo_nombre is not None
    assert ventana.boton is not None
    assert not ventana.isVisible()


def test_el_boton_saluda_con_el_nombre(app_qt):
    ventana = crear_ventana()
    ventana.campo_nombre.setText("Mateo")
    ventana.boton.click()
    assert "Mateo" in ventana.etiqueta.text()
    assert "__NOMBRE__" in ventana.etiqueta.text()


def test_el_boton_sin_nombre_usa_el_saludo_base(app_qt):
    ventana = crear_ventana()
    ventana.boton.click()
    assert ventana.etiqueta.text() == "Hola desde __NOMBRE__"
''',
        'README.md': """# __NOMBRE__

__DESCRIPCION__

App de escritorio en PySide6 (el mismo framework que usa MATEO).

## Requisitos

Python 3.9 o superior y PySide6:

```
pip install -r requirements.txt
```

## Cómo usarla

```
python main.py
```

## Pruebas

```
python -m pytest -q
```

Las pruebas crean la ventana sin mostrarla (`QT_QPA_PLATFORM=offscreen`),
así que funcionan también sin monitor.
""",
    },
    # [1.5.0 tipos-app-2] Plantilla de API REST (FastAPI).
    'api': {
        'main.py': '''"""__NOMBRE__: __DESCRIPCION__

API REST en FastAPI.

Ejecuta con: uvicorn main:app --reload
Documentación: http://127.0.0.1:8000/docs
Pruebas con: python -m pytest -q
"""
from fastapi import FastAPI

app = FastAPI(title="__NOMBRE__", description="__DESCRIPCION__", version="0.1.0")


@app.get("/")
def raiz():
    """Endpoint raíz: saludo y descripción de la API."""
    return {"mensaje": "Hola desde __NOMBRE__", "descripcion": "__DESCRIPCION__"}


@app.get("/saludo")
def saludo(nombre: str = "Mateo"):
    """Saluda por nombre: GET /saludo?nombre=Mateo."""
    return {"saludo": f"¡Hola, {nombre}!"}
''',
        'requirements.txt': """fastapi>=0.110
uvicorn>=0.29
httpx>=0.27
""",
        'pyproject.toml': """[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"
dependencies = ["fastapi>=0.110", "uvicorn>=0.29", "httpx>=0.27"]

[tool.pytest.ini_options]
testpaths = ["tests"]
""",
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: compila y, si FastAPI está instalado, la API
responde en sus endpoints con TestClient. Sin FastAPI las pruebas de
respuesta se saltan (no fallan): solo se exige que main.py compile."""
import py_compile
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_main_compila_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    py_compile.compile(str(raiz / "main.py"), doraise=True)


def _cliente():
    """TestClient de la app, o salta si falta FastAPI o httpx."""
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from main import app

    return TestClient(app)


def test_raiz_responde_con_el_saludo():
    cliente = _cliente()
    respuesta = cliente.get("/")
    assert respuesta.status_code == 200
    assert "__NOMBRE__" in respuesta.json()["mensaje"]


def test_saludo_responde_con_el_nombre_por_defecto():
    cliente = _cliente()
    respuesta = cliente.get("/saludo")
    assert respuesta.status_code == 200
    assert respuesta.json() == {"saludo": "¡Hola, Mateo!"}


def test_saludo_usa_el_nombre_pedido():
    cliente = _cliente()
    respuesta = cliente.get("/saludo", params={"nombre": "Chapo"})
    assert respuesta.status_code == 200
    assert respuesta.json() == {"saludo": "¡Hola, Chapo!"}
''',
        'README.md': """# __NOMBRE__

__DESCRIPCION__

API REST en FastAPI.

## Requisitos

Python 3.9 o superior:

```
pip install -r requirements.txt
```

## Cómo usarla

```
uvicorn main:app --reload
```

Abre http://127.0.0.1:8000 en el navegador y
http://127.0.0.1:8000/docs para la documentación interactiva.

Endpoints:

- `GET /` — saludo y descripción de la API.
- `GET /saludo?nombre=Mateo` — saludo personalizado.

## Pruebas

```
python -m pytest -q
```

Comprueba que `main.py` compila y que los endpoints responden con
TestClient (necesita FastAPI y httpx instalados; si no están, esas
pruebas se saltan y solo se comprueba la compilación).
""",
    },
    # [1.5.0 tipos-app-2] Plantilla de bot de Discord.
    'discord': {
        'bot.py': '''"""__NOMBRE__: __DESCRIPCION__

Bot de Discord con discord.py. Responde "¡Hola!" al comando !hola.

Ejecuta con: python bot.py
Pruebas con: python -m pytest -q

El token NUNCA va en el código: se lee de la variable de entorno
DISCORD_TOKEN. Crea el bot en https://discord.com/developers/applications,
actívalo con el intent "Message Content" y copia su token.
"""
import os

try:
    import discord
except ImportError:  # Sin discord.py instalado: el bot avisa, no se rompe.
    discord = None

TOKEN = os.environ.get("DISCORD_TOKEN")


def es_comando_hola(contenido):
    """¿Es el mensaje el comando !hola (sin importar mayúsculas)?"""
    return isinstance(contenido, str) and contenido.strip().lower() == "!hola"


def mensaje_hola(autor="alguien"):
    """Respuesta del bot al comando !hola."""
    return f"¡Hola, {autor}! Soy __NOMBRE__."


def crear_cliente():
    """Crea el cliente de Discord con el comando !hola registrado."""
    if discord is None:
        raise RuntimeError(
            "discord.py no está instalado: ejecuta `pip install -r requirements.txt`.")
    if not TOKEN:
        raise RuntimeError(
            "Falta el token: define la variable de entorno DISCORD_TOKEN.")
    intents = discord.Intents.default()
    intents.message_content = True
    cliente = discord.Client(intents=intents)

    @cliente.event
    async def on_ready():
        print(f"__NOMBRE__ conectado como {cliente.user}")

    @cliente.event
    async def on_message(mensaje):
        if mensaje.author == cliente.user:
            return
        if es_comando_hola(mensaje.content):
            await mensaje.channel.send(mensaje_hola(mensaje.author.display_name))

    return cliente


def main():
    """Punto de entrada del bot."""
    if not TOKEN:
        print("Error: define la variable de entorno DISCORD_TOKEN con el token de tu bot.")
        raise SystemExit(2)
    crear_cliente().run(TOKEN)


if __name__ == "__main__":
    main()
''',
        'requirements.txt': """discord.py>=2.3
""",
        'pyproject.toml': """[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"
dependencies = ["discord.py>=2.3"]

[tool.pytest.ini_options]
testpaths = ["tests"]
""",
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: compila, el token se lee del entorno y el
comando !hola se reconoce. Sin discord.py instalado no se puede conectar
al servidor, pero la lógica del bot sí se prueba."""
import importlib
import importlib.util
import py_compile
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot


def test_bot_compila_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    py_compile.compile(str(raiz / "bot.py"), doraise=True)


def test_token_se_lee_de_la_variable_de_entorno(monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", "token-de-prueba")
    importlib.reload(bot)
    assert bot.TOKEN == "token-de-prueba"
    assert "token-de-prueba" not in Path(bot.__file__).read_text(encoding="utf-8")


def test_sin_token_main_avisa_y_falla(monkeypatch, capsys):
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    importlib.reload(bot)
    assert bot.TOKEN is None
    with pytest.raises(SystemExit):
        bot.main()
    assert "DISCORD_TOKEN" in capsys.readouterr().out


def test_es_comando_hola_reconoce_el_comando():
    assert bot.es_comando_hola("!hola")
    assert bot.es_comando_hola("  !HOLA  ")
    assert not bot.es_comando_hola("!hola a todos")
    assert not bot.es_comando_hola("hola")
    assert not bot.es_comando_hola("")


def test_mensaje_hola_saluda_por_nombre():
    assert bot.mensaje_hola("Mateo") == "¡Hola, Mateo! Soy __NOMBRE__."


def test_crear_cliente_sin_discord_avisa(monkeypatch):
    if importlib.util.find_spec("discord") is not None:
        pytest.skip("discord.py instalado: el aviso de falta no aplica")
    monkeypatch.setenv("DISCORD_TOKEN", "token-de-prueba")
    importlib.reload(bot)
    with pytest.raises(RuntimeError, match="no está instalado"):
        bot.crear_cliente()
''',
        'README.md': """# __NOMBRE__

__DESCRIPCION__

Bot de Discord con discord.py. Responde al comando `!hola`.

## Requisitos

Python 3.9 o superior y discord.py:

```
pip install -r requirements.txt
```

## Cómo crear el bot en Discord

1. Entra a https://discord.com/developers/applications y crea una aplicación.
2. En «Bot», pulsa «Reset Token» y copia el token.
3. Activa el intent **Message Content** (Privileged Gateway Intents).
4. En «OAuth2 → URL Generator», marca el scope `bot` y el permiso
   «Send Messages», abre la URL generada e invita al bot a tu servidor.

## Cómo usarlo

Define el token como variable de entorno (nunca lo escribas en el código
ni lo subas a ningún repositorio) y ejecuta el bot:

```
DISCORD_TOKEN=tu-token-aqui python bot.py
```

En Windows (PowerShell):

```
$env:DISCORD_TOKEN="tu-token-aqui"; python bot.py
```

Escribe `!hola` en un canal donde esté el bot y te responderá.

## Pruebas

```
python -m pytest -q
```

Comprueba que `bot.py` compila, que el token se lee de `DISCORD_TOKEN`
y que el comando `!hola` se reconoce. Conectar con Discord de verdad
no se prueba aquí: necesita un token válido y red.
""",
    },
    # [1.5.0 tipos-app-2] Plantilla de bot de Telegram.
    'telegram': {
        'bot.py': '''"""__NOMBRE__: __DESCRIPCION__

Bot de Telegram con python-telegram-bot. Responde al comando /start.

Ejecuta con: python bot.py
Pruebas con: python -m pytest -q

El token NUNCA va en el código: se lee de la variable de entorno
TELEGRAM_TOKEN. Crea el bot hablando con @BotFather en Telegram.
"""
import os

try:
    from telegram import Update
    from telegram.ext import (Application, CommandHandler, ContextTypes)
except ImportError:  # Sin python-telegram-bot: el bot avisa, no se rompe.
    Application = CommandHandler = ContextTypes = Update = None

TOKEN = os.environ.get("TELEGRAM_TOKEN")


def mensaje_inicio():
    """Texto que el bot responde al comando /start."""
    return "¡Hola! Soy __NOMBRE__. __DESCRIPCION__"


async def start(update, context):
    """Manejador del comando /start."""
    await update.message.reply_text(mensaje_inicio())


def crear_aplicacion():
    """Crea la aplicación de Telegram con el comando /start registrado."""
    if Application is None:
        raise RuntimeError(
            "python-telegram-bot no está instalado: "
            "ejecuta `pip install -r requirements.txt`.")
    if not TOKEN:
        raise RuntimeError(
            "Falta el token: define la variable de entorno TELEGRAM_TOKEN.")
    aplicacion = Application.builder().token(TOKEN).build()
    aplicacion.add_handler(CommandHandler("start", start))
    return aplicacion


def main():
    """Punto de entrada del bot."""
    if not TOKEN:
        print("Error: define la variable de entorno TELEGRAM_TOKEN con el token de tu bot.")
        raise SystemExit(2)
    crear_aplicacion().run_polling()


if __name__ == "__main__":
    main()
''',
        'requirements.txt': """python-telegram-bot>=20.0
""",
        'pyproject.toml': """[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"
dependencies = ["python-telegram-bot>=20.0"]

[tool.pytest.ini_options]
testpaths = ["tests"]
""",
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: compila, el token se lee del entorno y el
comando /start responde. Sin python-telegram-bot instalado no se puede
conectar a Telegram, pero el manejador sí se prueba con objetos falsos."""
import asyncio
import importlib
import importlib.util
import py_compile
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot


class _MensajeFalso:
    def __init__(self):
        self.enviado = None

    async def reply_text(self, texto):
        self.enviado = texto


class _UpdateFalso:
    def __init__(self):
        self.message = _MensajeFalso()


def test_bot_compila_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    py_compile.compile(str(raiz / "bot.py"), doraise=True)


def test_token_se_lee_de_la_variable_de_entorno(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "token-de-prueba")
    importlib.reload(bot)
    assert bot.TOKEN == "token-de-prueba"
    assert "token-de-prueba" not in Path(bot.__file__).read_text(encoding="utf-8")


def test_sin_token_main_avisa_y_falla(monkeypatch, capsys):
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)
    importlib.reload(bot)
    assert bot.TOKEN is None
    with pytest.raises(SystemExit):
        bot.main()
    assert "TELEGRAM_TOKEN" in capsys.readouterr().out


def test_mensaje_inicio_presenta_el_bot():
    texto = bot.mensaje_inicio()
    assert "__NOMBRE__" in texto
    assert "__DESCRIPCION__" in texto


def test_start_responde_con_el_mensaje_de_inicio():
    update = _UpdateFalso()
    asyncio.run(bot.start(update, None))
    assert update.message.enviado == bot.mensaje_inicio()


def test_crear_aplicacion_sin_libreria_avisa(monkeypatch):
    if importlib.util.find_spec("telegram") is not None:
        pytest.skip("python-telegram-bot instalado: el aviso de falta no aplica")
    monkeypatch.setenv("TELEGRAM_TOKEN", "token-de-prueba")
    importlib.reload(bot)
    with pytest.raises(RuntimeError, match="no está instalado"):
        bot.crear_aplicacion()
''',
        'README.md': """# __NOMBRE__

__DESCRIPCION__

Bot de Telegram con python-telegram-bot. Responde al comando `/start`.

## Requisitos

Python 3.9 o superior y python-telegram-bot:

```
pip install -r requirements.txt
```

## Cómo crear el bot en Telegram

1. Abre Telegram y habla con [@BotFather](https://t.me/BotFather).
2. Envía `/newbot`, elige un nombre y un usuario para el bot.
3. Copia el token que te da BotFather.

## Cómo usarlo

Define el token como variable de entorno (nunca lo escribas en el código
ni lo subas a ningún repositorio) y ejecuta el bot:

```
TELEGRAM_TOKEN=tu-token-aqui python bot.py
```

En Windows (PowerShell):

```
$env:TELEGRAM_TOKEN="tu-token-aqui"; python bot.py
```

Busca a tu bot en Telegram y envía `/start`.

## Pruebas

```
python -m pytest -q
```

Comprueba que `bot.py` compila, que el token se lee de `TELEGRAM_TOKEN`
y que el comando `/start` responde. Conectar con Telegram de verdad
no se prueba aquí: necesita un token válido y red.
""",
    },
    # [1.5.0 tipos-app-2] Plantilla de extensión de Chrome (Manifest V3).
    'extension': {
        'manifest.json': """{
  "manifest_version": 3,
  "name": "__NOMBRE__",
  "version": "0.1.0",
  "description": "__DESCRIPCION__",
  "action": {
    "default_popup": "popup.html",
    "default_title": "__NOMBRE__"
  },
  "permissions": ["storage"]
}
""",
        'popup.html': """<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <title>__NOMBRE__</title>
  <style>
    body { width: 240px; margin: 0; padding: 16px; font-family: system-ui, sans-serif; background: #111; color: #f5f5f5; text-align: center; }
    h1 { font-size: 18px; margin: 0 0 8px; }
    p { font-size: 14px; color: #bbb; }
    button { padding: 8px 18px; font-size: 14px; border: none; border-radius: 8px; background: #53fc18; color: #111; cursor: pointer; }
  </style>
</head>
<body>
  <h1>__NOMBRE__</h1>
  <p>__DESCRIPCION__</p>
  <p>Clics: <strong id="contador">0</strong></p>
  <button id="boton" type="button">Haz clic</button>
  <script src="popup.js"></script>
</body>
</html>
""",
        'popup.js': """// __NOMBRE__: lógica del popup. El contador se guarda con chrome.storage
// para que sobreviva al cerrar el popup.
const contadorEl = document.getElementById('contador');
const botonEl = document.getElementById('boton');

function mostrar(valor) {
  contadorEl.textContent = valor;
}

if (typeof chrome !== 'undefined' && chrome.storage) {
  chrome.storage.local.get(['clics'], (datos) => {
    mostrar(datos.clics || 0);
  });
  botonEl.addEventListener('click', () => {
    chrome.storage.local.get(['clics'], (datos) => {
      const clics = (datos.clics || 0) + 1;
      chrome.storage.local.set({ clics });
      mostrar(clics);
    });
  });
} else {
  // Fuera de Chrome (por ejemplo, abriendo popup.html directamente):
  // el contador solo vive en memoria.
  let clics = 0;
  botonEl.addEventListener('click', () => {
    clics += 1;
    mostrar(clics);
  });
}
""",
        'scripts/check.mjs': """// Comprobación de __NOMBRE__ (extensión de Chrome, Manifest V3):
// valida el manifiesto, que los archivos referenciados existan y que
// popup.js no tenga errores de sintaxis. No necesita instalar nada.
// Uso: npm test
import { readFileSync, existsSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const raiz = join(dirname(fileURLToPath(import.meta.url)), '..');
const fallos = [];

function existe(ruta) {
  if (!existsSync(join(raiz, ruta))) {
    fallos.push(`falta el archivo ${ruta}`);
    return '';
  }
  return readFileSync(join(raiz, ruta), 'utf8');
}

let manifiesto;
try {
  manifiesto = JSON.parse(existe('manifest.json') || '{}');
} catch (error) {
  fallos.push(`manifest.json no es JSON válido: ${error.message}`);
  manifiesto = {};
}
if (manifiesto.manifest_version !== 3) {
  fallos.push('manifest.json debe declarar "manifest_version": 3');
}
if (!manifiesto.name) fallos.push('manifest.json no tiene "name"');
if (!manifiesto.description) fallos.push('manifest.json no tiene "description"');
if (!Array.isArray(manifiesto.permissions)) {
  fallos.push('manifest.json no declara "permissions" como lista');
} else if (manifiesto.permissions.length > 2) {
  fallos.push('manifest.json pide demasiados permisos: usa solo los mínimos');
}
const popup = manifiesto.action?.default_popup;
if (!popup) {
  fallos.push('manifest.json no declara action.default_popup');
} else if (!existsSync(join(raiz, popup))) {
  fallos.push(`el popup declarado en el manifiesto no existe: ${popup}`);
}
const html = existe('popup.html');
if (html && !html.includes('popup.js')) {
  fallos.push('popup.html no carga popup.js');
}
if (html && !html.includes('id="contador"')) {
  fallos.push('popup.html no tiene el contador (id="contador")');
}
try {
  execFileSync('node', ['--check', join(raiz, 'popup.js')], { stdio: 'pipe' });
} catch (error) {
  fallos.push(`popup.js tiene errores de sintaxis: ${error.stderr || error.message}`);
}

if (fallos.length > 0) {
  console.error('Comprobación fallida:');
  for (const fallo of fallos) console.error(`- ${fallo}`);
  process.exit(1);
}
console.log('Extensión correcta: Manifest V3 válido, popup.html y popup.js presentes.');
""",
        'package.json': """{
  "name": "__SLUG__",
  "version": "0.1.0",
  "private": true,
  "description": "__DESCRIPCION__",
  "scripts": {
    "test": "node scripts/check.mjs"
  }
}
""",
        'README.md': """# __NOMBRE__

__DESCRIPCION__

Extensión de Chrome (Manifest V3) con un popup que cuenta clics y
guarda el contador con `chrome.storage`.

## Cómo instalarla

1. Abre `chrome://extensions` en Chrome.
2. Activa el **modo de desarrollador** (arriba a la derecha).
3. Pulsa **Cargar descomprimida** y elige esta carpeta.
4. Pulsa el icono de la extensión en la barra de herramientas.

Para publicarla en Chrome Web Store hace falta una cuenta de
desarrollador de pago (5 USD, pago único) y la revisión de Google:
eso no se puede hacer desde aquí.

## Pruebas

```
npm test
```

Comprueba que `manifest.json` es JSON válido con `manifest_version: 3`,
que los archivos referenciados existen y que `popup.js` no tiene
errores de sintaxis (necesita Node.js instalado).
""",
    },
    # [1.5.0 tipos-app-2] Plantilla de app de consola / CLI.
    'cli': {
        'main.py': '''"""__NOMBRE__: __DESCRIPCION__

Aplicación de consola con subcomandos (argparse).

Ejecuta con: python main.py --help
Pruebas con: python -m pytest -q
"""
import argparse


def saludar(nombre):
    """Devuelve el saludo para el nombre dado."""
    return f"¡Hola, {nombre}! Soy __NOMBRE__."


def sumar(a, b):
    """Suma dos números."""
    return a + b


def crear_parser():
    """Crea el parser de argumentos con sus subcomandos."""
    parser = argparse.ArgumentParser(
        prog="__SLUG__", description="__DESCRIPCION__")
    sub = parser.add_subparsers(dest="comando")

    p_saludar = sub.add_parser("saludar", help="Saluda por nombre")
    p_saludar.add_argument("--nombre", default="Mateo",
                           help="Nombre al que saludar")

    p_sumar = sub.add_parser("sumar", help="Suma dos números")
    p_sumar.add_argument("a", type=float, help="Primer número")
    p_sumar.add_argument("b", type=float, help="Segundo número")
    return parser


def main(argv=None):
    """Punto de entrada: ejecuta el subcomando pedido o muestra la ayuda."""
    args = crear_parser().parse_args(argv)
    if args.comando == "saludar":
        print(saludar(args.nombre))
    elif args.comando == "sumar":
        print(sumar(args.a, args.b))
    else:
        crear_parser().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
        'pyproject.toml': """[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"

[tool.pytest.ini_options]
testpaths = ["tests"]
""",
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: compila, la ayuda lista los subcomandos y
cada subcomando funciona de verdad en un proceso aparte."""
import py_compile
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import main, saludar, sumar


def _ejecutar(*args):
    raiz = Path(__file__).resolve().parents[1]
    return subprocess.run(
        [sys.executable, str(raiz / "main.py"), *args],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def test_main_compila_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    py_compile.compile(str(raiz / "main.py"), doraise=True)


def test_help_lista_los_subcomandos():
    resultado = _ejecutar("--help")
    assert resultado.returncode == 0
    assert "saludar" in resultado.stdout
    assert "sumar" in resultado.stdout


def test_saludar_responde_con_el_nombre():
    resultado = _ejecutar("saludar", "--nombre", "Mateo")
    assert resultado.returncode == 0
    assert resultado.stdout.strip() == "¡Hola, Mateo! Soy __NOMBRE__."


def test_sumar_responde_con_el_resultado():
    resultado = _ejecutar("sumar", "2", "3")
    assert resultado.returncode == 0
    assert resultado.stdout.strip() == "5.0"


def test_sin_subcomando_muestra_la_ayuda():
    resultado = _ejecutar()
    assert resultado.returncode == 0
    assert "saludar" in resultado.stdout


def test_funciones_puras():
    assert saludar("Chapo") == "¡Hola, Chapo! Soy __NOMBRE__."
    assert sumar(2, 3) == 5
    assert main(["saludar", "--nombre", "Mateo"]) == 0
''',
        'README.md': """# __NOMBRE__

__DESCRIPCION__

Aplicación de consola en Python con subcomandos (`argparse`).

## Cómo usarla

```
python main.py --help
python main.py saludar --nombre Mateo
python main.py sumar 2 3
```

## Pruebas

```
python -m pytest -q
```

Comprueba que `main.py` compila y que los subcomandos `saludar` y
`sumar` funcionan en un proceso aparte.
""",
    },
    # [1.5.0 tipos-app-2] Plantilla de juego Pygame.
    'pygame': {
        'main.py': '''"""__NOMBRE__: __DESCRIPCION__

Juego 2D en Pygame: mueve el cuadrado verde con las flechas izquierda
y derecha. Sal con ESC o cerrando la ventana.

Ejecuta con: python main.py
Pruebas con: python -m pytest -q
"""
import sys

try:
    import pygame
except ImportError:  # Sin Pygame instalado: el juego avisa, no se rompe.
    pygame = None

ANCHO, ALTO = 640, 480
TAM_JUGADOR = 40
VELOCIDAD = 5


def mover_jugador(x, dx, ancho=ANCHO, tam=TAM_JUGADOR):
    """Mueve al jugador dx píxeles sin salirse de la ventana (lógica pura,
    probada sin Pygame)."""
    return max(0, min(ancho - tam, x + dx))


def crear_ventana():
    """Inicializa Pygame y abre la ventana del juego."""
    pygame.init()
    pantalla = pygame.display.set_mode((ANCHO, ALTO))
    pygame.display.set_caption("__NOMBRE__")
    return pantalla


def main():
    """Punto de entrada: bucle de juego hasta ESC o cierre de ventana."""
    if pygame is None:
        print("Pygame no está instalado: ejecuta `pip install -r requirements.txt`.")
        raise SystemExit(2)
    pantalla = crear_ventana()
    reloj = pygame.time.Clock()
    x = ANCHO // 2
    corriendo = True
    while corriendo:
        for evento in pygame.event.get():
            if evento.type == pygame.QUIT:
                corriendo = False
            elif evento.type == pygame.KEYDOWN and evento.key == pygame.K_ESCAPE:
                corriendo = False
        teclas = pygame.key.get_pressed()
        if teclas[pygame.K_LEFT]:
            x = mover_jugador(x, -VELOCIDAD)
        if teclas[pygame.K_RIGHT]:
            x = mover_jugador(x, VELOCIDAD)
        pantalla.fill((17, 17, 17))
        pygame.draw.rect(pantalla, (83, 252, 24),
                         (x, ALTO // 2, TAM_JUGADOR, TAM_JUGADOR))
        pygame.display.flip()
        reloj.tick(60)
    pygame.quit()


if __name__ == "__main__":
    main()
''',
        'requirements.txt': """pygame>=2.5
""",
        'pyproject.toml': """[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"
dependencies = ["pygame>=2.5"]

[tool.pytest.ini_options]
testpaths = ["tests"]
""",
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: compila, la lógica de movimiento se prueba
sin Pygame y, si Pygame está instalado, la ventana se abre con el
driver dummy (sin monitor). Sin Pygame, las pruebas de ventana se
saltan y solo se exige que main.py compile y avise."""
import importlib.util
import os
import py_compile
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main as juego


def test_main_compila_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    py_compile.compile(str(raiz / "main.py"), doraise=True)


def test_mover_jugador_se_queda_dentro_de_la_ventana():
    assert juego.mover_jugador(100, -5) == 95
    assert juego.mover_jugador(100, 5) == 105
    assert juego.mover_jugador(0, -10) == 0
    assert juego.mover_jugador(600, 10) == 600  # 640 - 40 = 600


def test_sin_pygame_main_avisa_y_falla(capsys):
    if importlib.util.find_spec("pygame") is not None:
        pytest.skip("Pygame instalado: el aviso de falta no aplica")
    with pytest.raises(SystemExit):
        juego.main()
    assert "Pygame no está instalado" in capsys.readouterr().out


def test_ventana_se_abre_con_el_tamano_esperado():
    pygame = pytest.importorskip("pygame")
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pantalla = juego.crear_ventana()
    try:
        assert pantalla.get_size() == (640, 480)
        assert pygame.display.get_caption()[0] == "__NOMBRE__"
    finally:
        pygame.quit()
''',
        'README.md': """# __NOMBRE__

__DESCRIPCION__

Juego 2D en Pygame: mueve el cuadrado verde con las flechas izquierda
y derecha. Sal con ESC o cerrando la ventana.

## Requisitos

Python 3.9 o superior y Pygame:

```
pip install -r requirements.txt
```

## Cómo usarlo

```
python main.py
```

## Pruebas

```
python -m pytest -q
```

Comprueba que `main.py` compila, que el movimiento no saca al jugador
de la ventana y que la ventana se abre con el tamaño esperado (con el
driver `dummy`, sin monitor). Sin Pygame instalado, las pruebas de
ventana se saltan.
""",
    },
    # [1.5.0 tipos-app-2] Plantilla de app con base de datos SQLite.
    'sqlite': {
        'db.py': '''"""__NOMBRE__: persistencia en SQLite (solo biblioteca estándar).

La base de datos es un archivo (por defecto `notas.db` junto a app.py)
con una tabla `notas` (id, texto, creado). Las funciones abren y cierran
la conexión en cada operación: no hay estado global que limpiar.
"""
import sqlite3
from pathlib import Path

ESQUEMA = """CREATE TABLE IF NOT EXISTS notas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    texto TEXT NOT NULL,
    creado TEXT NOT NULL DEFAULT (datetime('now'))
)
"""


def conectar(ruta):
    """Abre la conexión y crea la tabla si no existe."""
    conexion = sqlite3.connect(str(ruta))
    conexion.execute(ESQUEMA)
    conexion.commit()
    return conexion


def agregar_nota(ruta, texto):
    """Guarda una nota y devuelve su id. La nota vacía se rechaza."""
    if not str(texto).strip():
        raise ValueError("La nota no puede estar vacía.")
    conexion = conectar(ruta)
    try:
        cursor = conexion.execute(
            "INSERT INTO notas (texto) VALUES (?)", (texto,))
        conexion.commit()
        return cursor.lastrowid
    finally:
        conexion.close()


def listar_notas(ruta):
    """Devuelve todas las notas en orden de creación."""
    conexion = conectar(ruta)
    try:
        filas = conexion.execute(
            "SELECT id, texto FROM notas ORDER BY id").fetchall()
        return [{"id": id_nota, "texto": texto} for id_nota, texto in filas]
    finally:
        conexion.close()


def ruta_por_defecto():
    """Ruta de la base de datos junto a app.py."""
    return Path(__file__).resolve().parent / "notas.db"
''',
        'app.py': '''"""__NOMBRE__: __DESCRIPCION__

App de consola con persistencia en SQLite.

Ejecuta con: python app.py --help
Pruebas con: python -m pytest -q
"""
import argparse
from pathlib import Path

import db


def crear_parser():
    """Crea el parser de argumentos con sus subcomandos."""
    parser = argparse.ArgumentParser(
        prog="__SLUG__", description="__DESCRIPCION__")
    parser.add_argument("--bd", default=str(db.ruta_por_defecto()),
                        help="Ruta del archivo de la base de datos")
    sub = parser.add_subparsers(dest="comando")

    p_agregar = sub.add_parser("agregar", help="Guarda una nota nueva")
    p_agregar.add_argument("texto", help="Texto de la nota")
    sub.add_parser("listar", help="Muestra todas las notas guardadas")
    return parser


def main(argv=None):
    """Punto de entrada: ejecuta el subcomando pedido o muestra la ayuda."""
    args = crear_parser().parse_args(argv)
    ruta_bd = Path(args.bd)
    if args.comando == "agregar":
        id_nota = db.agregar_nota(ruta_bd, args.texto)
        print(f"Nota {id_nota} guardada.")
    elif args.comando == "listar":
        notas = db.listar_notas(ruta_bd)
        if not notas:
            print("No hay notas guardadas.")
        for nota in notas:
            print(f"{nota['id']}. {nota['texto']}")
    else:
        crear_parser().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
        'pyproject.toml': """[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"

[tool.pytest.ini_options]
testpaths = ["tests"]
""",
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: la base de datos se crea en un directorio
temporal, lo que se inserta se lee de vuelta y el CLI funciona en un
proceso aparte. No toca ninguna base de datos real."""
import py_compile
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db
from app import main


def test_modulos_compilan_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    for nombre in ("app.py", "db.py"):
        py_compile.compile(str(raiz / nombre), doraise=True)


def test_insertar_y_leer_de_vuelta(tmp_path):
    ruta = tmp_path / "notas.db"
    assert db.agregar_nota(ruta, "primera nota") == 1
    assert db.agregar_nota(ruta, "segunda nota") == 2
    notas = db.listar_notas(ruta)
    assert [n["texto"] for n in notas] == ["primera nota", "segunda nota"]
    assert [n["id"] for n in notas] == [1, 2]


def test_la_base_de_datos_es_un_archivo_sqlite_real(tmp_path):
    ruta = tmp_path / "notas.db"
    db.agregar_nota(ruta, "nota")
    assert ruta.exists()
    conexion = sqlite3.connect(str(ruta))
    tablas = [f[0] for f in conexion.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    conexion.close()
    assert "notas" in tablas


def test_nota_vacia_se_rechaza(tmp_path):
    with pytest.raises(ValueError, match="vacía"):
        db.agregar_nota(tmp_path / "notas.db", "   ")


def test_listar_sin_notas_devuelve_lista_vacia(tmp_path):
    assert db.listar_notas(tmp_path / "notas.db") == []


def test_cli_agregar_y_listar_en_proceso_aparte(tmp_path):
    raiz = Path(__file__).resolve().parents[1]
    ruta = tmp_path / "notas.db"
    agregado = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta),
         "agregar", "nota desde el CLI"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert agregado.returncode == 0
    assert "Nota 1 guardada." in agregado.stdout
    listado = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta), "listar"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert listado.returncode == 0
    assert "1. nota desde el CLI" in listado.stdout


def test_main_sin_subcomando_muestra_la_ayuda(capsys):
    assert main([]) == 0
    assert "agregar" in capsys.readouterr().out
''',
        'README.md': """# __NOMBRE__

__DESCRIPCION__

Aplicación de consola con persistencia en SQLite (solo biblioteca
estándar, sin dependencias que instalar).

## Cómo usarla

```
python app.py --help
python app.py agregar "Comprar pan"
python app.py listar
```

Las notas se guardan en `notas.db` junto a `app.py`. Para usar otra
base de datos, pasa `--bd ruta/a/otra.db` antes del subcomando:

```
python app.py --bd mis-notas.db agregar "Otra nota"
```

## Pruebas

```
python -m pytest -q
```

Comprueba que los módulos compilan, que lo insertado se lee de vuelta
en una base de datos temporal y que el CLI funciona en un proceso aparte.
""",
    },
    # [1.5.0 tipos-app-2] Plantilla de landing page.
    'landing': {
        'index.html': """<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>__NOMBRE__ — __DESCRIPCION__</title>
  <meta name="description" content="__DESCRIPCION__">
  <link rel="stylesheet" href="styles.css">
</head>
<body>
  <header class="encabezado">
    <a class="logo" href="#inicio">__NOMBRE__</a>
    <nav>
      <a href="#inicio">Inicio</a>
      <a href="#caracteristicas">Características</a>
      <a href="#precios">Precios</a>
      <a href="#contacto">Contacto</a>
    </nav>
  </header>

  <main>
    <section id="inicio" class="hero">
      <h1>__NOMBRE__</h1>
      <p class="subtitulo">__DESCRIPCION__</p>
      <a class="boton" href="#contacto">Empezar ahora</a>
    </section>

    <section id="caracteristicas" class="seccion">
      <h2>Características</h2>
      <div class="tarjetas">
        <article>
          <h3>Rápida</h3>
          <p>Carga en un instante: solo HTML y CSS, sin nada que instalar.</p>
        </article>
        <article>
          <h3>Sencilla</h3>
          <p>Todo el contenido está en un solo archivo que puedes editar a mano.</p>
        </article>
        <article>
          <h3>Adaptable</h3>
          <p>Se ve bien en el móvil y en el escritorio, sin trabajo extra.</p>
        </article>
      </div>
    </section>

    <section id="precios" class="seccion">
      <h2>Precios</h2>
      <div class="tarjetas">
        <article>
          <h3>Básico</h3>
          <p class="precio">Gratis</p>
          <p>Para probar la idea.</p>
        </article>
        <article class="destacada">
          <h3>Pro</h3>
          <p class="precio">9 €/mes</p>
          <p>Para usarla en serio.</p>
        </article>
      </div>
    </section>

    <section id="contacto" class="seccion">
      <h2>Contacto</h2>
      <p>Escríbenos y te respondemos en menos de un día.</p>
      <form id="form-contacto" action="#" method="post">
        <label for="nombre">Nombre</label>
        <input id="nombre" name="nombre" type="text" required>
        <label for="email">Correo</label>
        <input id="email" name="email" type="email" required>
        <label for="mensaje">Mensaje</label>
        <textarea id="mensaje" name="mensaje" rows="4" required></textarea>
        <button type="submit">Enviar mensaje</button>
      </form>
      <p class="nota">Formulario de ejemplo: no envía nada a ningún servidor.</p>
    </section>
  </main>

  <footer class="pie">
    <p>__NOMBRE__ — Hecho con MATEO.</p>
  </footer>
</body>
</html>
""",
        'styles.css': """/* __NOMBRE__: estilos de la landing page. */
* { box-sizing: border-box; }

body {
  margin: 0;
  font-family: system-ui, sans-serif;
  background: #111;
  color: #f5f5f5;
  line-height: 1.5;
}

.encabezado {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 16px 24px;
  background: #1a1a1a;
}

.logo {
  font-size: 20px;
  font-weight: bold;
  color: #53fc18;
  text-decoration: none;
}

.encabezado nav a {
  color: #f5f5f5;
  text-decoration: none;
  margin-left: 16px;
}

.hero {
  text-align: center;
  padding: 80px 24px;
  background: linear-gradient(180deg, #1a1a1a, #111);
}

.hero h1 { font-size: 48px; margin: 0 0 16px; }
.subtitulo { font-size: 20px; color: #bbb; }

.boton {
  display: inline-block;
  margin-top: 24px;
  padding: 12px 28px;
  border-radius: 8px;
  background: #53fc18;
  color: #111;
  font-weight: bold;
  text-decoration: none;
}

.seccion { max-width: 800px; margin: 0 auto; padding: 48px 24px; }
.seccion h2 { text-align: center; font-size: 32px; }

.tarjetas {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
}

.tarjetas article {
  flex: 1 1 200px;
  padding: 20px;
  border: 1px solid #333;
  border-radius: 12px;
  background: #1a1a1a;
}

.tarjetas article.destacada { border-color: #53fc18; }
.precio { font-size: 24px; font-weight: bold; color: #53fc18; }

form { display: flex; flex-direction: column; gap: 8px; max-width: 480px; margin: 0 auto; }
input, textarea { padding: 10px; border: 1px solid #333; border-radius: 8px; background: #1a1a1a; color: #f5f5f5; }
button { padding: 12px; border: none; border-radius: 8px; background: #53fc18; color: #111; font-size: 16px; font-weight: bold; cursor: pointer; }
.nota { text-align: center; color: #bbb; font-size: 14px; }
.pie { text-align: center; padding: 24px; color: #bbb; border-top: 1px solid #333; }
""",
        'scripts/check.mjs': """// Comprobación de __NOMBRE__ (landing page): verifica que index.html
// referencia styles.css, que todos los enlaces internos (#seccion y
// archivos locales) existen y que el formulario de contacto está
// completo. No necesita instalar nada. Uso: npm test
import { readFileSync, existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const raiz = join(dirname(fileURLToPath(import.meta.url)), '..');
const fallos = [];

function existe(ruta) {
  if (!existsSync(join(raiz, ruta))) {
    fallos.push(`falta el archivo ${ruta}`);
    return '';
  }
  return readFileSync(join(raiz, ruta), 'utf8');
}

const html = existe('index.html');
const css = existe('styles.css');
if (css && css.trim().length < 50) fallos.push('styles.css está vacío o casi vacío');
if (html) {
  if (!html.includes('href="styles.css"')) {
    fallos.push('index.html no referencia styles.css');
  }
  if (!html.includes('class="hero"') && !html.includes('hero')) {
    fallos.push('index.html no tiene sección hero');
  }
  if (!html.includes('<form')) fallos.push('index.html no tiene formulario de contacto');
  if (!html.includes('type="email"')) fallos.push('el formulario no tiene campo de correo');
  if (!html.includes('required')) fallos.push('el formulario no marca los campos como obligatorios');

  // Enlaces internos con # deben apuntar a un id que existe en la página.
  const ids = new Set([...html.matchAll(/id="([^"]+)"/g)].map((m) => m[1]));
  for (const [, destino] of html.matchAll(/href="#([^"]*)"/g)) {
    if (destino && !ids.has(destino)) {
      fallos.push(`enlace interno roto: #${destino} no tiene ningún id en la página`);
    }
  }
  // Archivos locales referenciados deben existir en la carpeta.
  for (const [, archivo] of html.matchAll(/(?:href|src)="([^"#][^"]*)"/g)) {
    if (archivo.startsWith('http') || archivo.startsWith('mailto:')) continue;
    if (!existsSync(join(raiz, archivo))) {
      fallos.push(`archivo referenciado que no existe: ${archivo}`);
    }
  }
}

if (fallos.length > 0) {
  console.error('Comprobación fallida:');
  for (const fallo of fallos) console.error(`- ${fallo}`);
  process.exit(1);
}
console.log('Landing correcta: styles.css referenciado, enlaces internos válidos y formulario completo.');
""",
        'package.json': """{
  "name": "__SLUG__",
  "version": "0.1.0",
  "private": true,
  "description": "__DESCRIPCION__",
  "scripts": {
    "test": "node scripts/check.mjs",
    "start": "python3 -m http.server 8000"
  }
}
""",
        'README.md': """# __NOMBRE__

__DESCRIPCION__

Página estática de presentación (landing page): hero, características,
precios y formulario de contacto.

## Cómo usarla

Abre `index.html` en el navegador, o ejecuta `npm start` y entra a
http://localhost:8000.

El formulario de contacto es solo de ejemplo: no envía nada a ningún
servidor. Para recibir mensajes de verdad hace falta un backend (por
ejemplo, el tipo `api` de Crear aplicación) o un servicio de formularios.

## Pruebas

```
npm test
```

Comprueba que `index.html` referencia `styles.css`, que los enlaces
internos apuntan a secciones que existen y que el formulario está
completo (necesita Node.js instalado).
""",
    },
    # [1.7.15 creador] Plantillas con persistencia LOCAL (SQLite
    # junto a la app, sin nube ni cuentas). Mismo patrón que
    # 'sqlite': app.py (CLI) + db.py (SQLite) + tests.
    'inventario': {
        'app.py': '''"""__NOMBRE__: __DESCRIPCION__

App de consola con persistencia LOCAL en SQLite (sin nube ni cuentas).

Ejecuta con: python app.py --help
Pruebas con: python -m pytest -q
"""
import argparse
from pathlib import Path

import db


def crear_parser():
    """Crea el parser de argumentos con sus subcomandos."""
    parser = argparse.ArgumentParser(
        prog="__SLUG__", description="__DESCRIPCION__")
    parser.add_argument("--bd", default=str(db.ruta_por_defecto()),
                        help="Ruta del archivo de la base de datos")
    sub = parser.add_subparsers(dest="comando")

    p_agregar = sub.add_parser("agregar", help="Agrega un producto (o suma stock si ya existe)")
    p_agregar.add_argument("nombre", help="Nombre del producto")
    p_agregar.add_argument("cantidad", type=int, help="Cantidad a agregar")
    p_agregar.add_argument("precio", type=float, help="Precio por unidad")
    sub.add_parser("listar", help="Muestra todos los productos")
    p_buscar = sub.add_parser("buscar", help="Busca productos por nombre")
    p_buscar.add_argument("texto", help="Texto a buscar")
    p_retirar = sub.add_parser("retirar", help="Descuenta cantidad del stock")
    p_retirar.add_argument("nombre", help="Nombre del producto")
    p_retirar.add_argument("cantidad", type=int, help="Cantidad a retirar")
    sub.add_parser("total", help="Muestra el valor total del stock")
    return parser


def main(argv=None):
    """Punto de entrada: ejecuta el subcomando pedido o muestra la ayuda."""
    args = crear_parser().parse_args(argv)
    ruta_bd = Path(args.bd)
    if args.comando == "agregar":
        id_producto = db.agregar_producto(ruta_bd, args.nombre, args.cantidad, args.precio)
        print(f"Producto {id_producto} guardado: {args.nombre}.")
    elif args.comando == "listar":
        productos = db.listar_productos(ruta_bd)
        if not productos:
            print("Inventario vacío.")
        for p in productos:
            print(f"{p['id']}. {p['nombre']} — {p['cantidad']} x ${p['precio']:.2f}")
    elif args.comando == "buscar":
        productos = db.buscar_producto(ruta_bd, args.texto)
        if not productos:
            print("Sin coincidencias.")
        for p in productos:
            print(f"{p['id']}. {p['nombre']} — {p['cantidad']} x ${p['precio']:.2f}")
    elif args.comando == "retirar":
        db.retirar(ruta_bd, args.nombre, args.cantidad)
        print(f"Retirados {args.cantidad} de {args.nombre}.")
    elif args.comando == "total":
        print(f"Valor total del stock: ${db.valor_total(ruta_bd):.2f}")
    else:
        crear_parser().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
        'db.py': '''"""__NOMBRE__: base de datos local (SQLite) del inventario.

Los datos se guardan SOLO en local, en el archivo SQLite junto a app.py.
Sin nube ni cuentas.
"""
import sqlite3
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS productos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nombre TEXT NOT NULL UNIQUE,
  cantidad INTEGER NOT NULL DEFAULT 0,
  precio REAL NOT NULL DEFAULT 0,
  creado TEXT NOT NULL DEFAULT (datetime('now'))
)
"""


def conectar(ruta):
    """Abre la conexión y crea la tabla si no existe."""
    conexion = sqlite3.connect(str(ruta))
    conexion.execute(ESQUEMA)
    conexion.commit()
    return conexion


def agregar_producto(ruta, nombre, cantidad, precio):
    """Agrega un producto y devuelve su id. Si ya existe, suma la cantidad
    y actualiza el precio. La cantidad y el precio no pueden ser negativos."""
    nombre = str(nombre).strip()
    if not nombre:
        raise ValueError("El nombre del producto no puede estar vacío.")
    if int(cantidad) < 0:
        raise ValueError("La cantidad no puede ser negativa.")
    if float(precio) < 0:
        raise ValueError("El precio no puede ser negativo.")
    conexion = conectar(ruta)
    try:
        cursor = conexion.execute(
            """INSERT INTO productos (nombre, cantidad, precio) VALUES (?, ?, ?)
               ON CONFLICT(nombre) DO UPDATE SET
                 cantidad = productos.cantidad + excluded.cantidad,
                 precio = excluded.precio""",
            (nombre, int(cantidad), float(precio)))
        conexion.commit()
        return cursor.lastrowid
    finally:
        conexion.close()


def listar_productos(ruta):
    """Devuelve todos los productos ordenados por nombre."""
    conexion = conectar(ruta)
    try:
        filas = conexion.execute(
            "SELECT id, nombre, cantidad, precio FROM productos ORDER BY nombre"
        ).fetchall()
        return [{"id": i, "nombre": n, "cantidad": c, "precio": p}
                for i, n, c, p in filas]
    finally:
        conexion.close()


def buscar_producto(ruta, texto):
    """Devuelve los productos cuyo nombre contiene `texto`."""
    conexion = conectar(ruta)
    try:
        filas = conexion.execute(
            "SELECT id, nombre, cantidad, precio FROM productos "
            "WHERE nombre LIKE ? ORDER BY nombre",
            (f"%{texto}%",)).fetchall()
        return [{"id": i, "nombre": n, "cantidad": c, "precio": p}
                for i, n, c, p in filas]
    finally:
        conexion.close()


def retirar(ruta, nombre, cantidad):
    """Descuenta `cantidad` del stock. Falla si no hay suficiente o si el
    producto no existe."""
    if int(cantidad) <= 0:
        raise ValueError("La cantidad a retirar debe ser mayor que cero.")
    conexion = conectar(ruta)
    try:
        fila = conexion.execute(
            "SELECT cantidad FROM productos WHERE nombre = ?",
            (str(nombre).strip(),)).fetchone()
        if fila is None:
            raise ValueError(f"No existe el producto {nombre!r}.")
        if fila[0] < int(cantidad):
            raise ValueError(f"Solo quedan {fila[0]} de {nombre}.")
        conexion.execute(
            "UPDATE productos SET cantidad = cantidad - ? WHERE nombre = ?",
            (int(cantidad), str(nombre).strip()))
        conexion.commit()
    finally:
        conexion.close()


def valor_total(ruta):
    """Valor total del stock (cantidad x precio de cada producto)."""
    conexion = conectar(ruta)
    try:
        fila = conexion.execute(
            "SELECT SUM(cantidad * precio) FROM productos").fetchone()
        return float(fila[0] or 0)
    finally:
        conexion.close()


def ruta_por_defecto():
    """Ruta de la base de datos junto a app.py."""
    return Path(__file__).resolve().parent / "inventario.db"
''',
        'pyproject.toml': '''[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"

[tool.pytest.ini_options]
testpaths = ["tests"]
''',
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: la base de datos se crea en un directorio
temporal, lo que se inserta se lee de vuelta y el CLI funciona en un
proceso aparte. No toca ninguna base de datos real."""
import py_compile
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db
from app import main


def test_modulos_compilan_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    for nombre in ("app.py", "db.py"):
        py_compile.compile(str(raiz / nombre), doraise=True)


def test_insertar_y_leer_de_vuelta(tmp_path):
    ruta = tmp_path / "inventario.db"
    assert db.agregar_producto(ruta, "Martillo", 10, 150.0) == 1
    assert db.agregar_producto(ruta, "Clavos", 100, 0.5) == 2
    productos = db.listar_productos(ruta)
    assert [p["nombre"] for p in productos] == ["Clavos", "Martillo"]
    assert productos[1]["cantidad"] == 10
    assert productos[1]["precio"] == 150.0


def test_agregar_el_mismo_producto_suma_el_stock(tmp_path):
    ruta = tmp_path / "inventario.db"
    db.agregar_producto(ruta, "Martillo", 10, 150.0)
    db.agregar_producto(ruta, "Martillo", 5, 160.0)
    productos = db.listar_productos(ruta)
    assert len(productos) == 1
    assert productos[0]["cantidad"] == 15
    assert productos[0]["precio"] == 160.0


def test_la_base_de_datos_es_un_archivo_sqlite_real(tmp_path):
    ruta = tmp_path / "inventario.db"
    db.agregar_producto(ruta, "Martillo", 1, 1.0)
    assert ruta.exists()
    conexion = sqlite3.connect(str(ruta))
    tablas = [f[0] for f in conexion.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    conexion.close()
    assert "productos" in tablas


def test_retirar_descuenta_y_sin_stock_falla(tmp_path):
    ruta = tmp_path / "inventario.db"
    db.agregar_producto(ruta, "Martillo", 10, 150.0)
    db.retirar(ruta, "Martillo", 4)
    assert db.listar_productos(ruta)[0]["cantidad"] == 6
    with pytest.raises(ValueError, match="Solo quedan"):
        db.retirar(ruta, "Martillo", 7)
    with pytest.raises(ValueError, match="No existe"):
        db.retirar(ruta, "Sierra", 1)


def test_buscar_por_nombre(tmp_path):
    ruta = tmp_path / "inventario.db"
    db.agregar_producto(ruta, "Martillo", 10, 150.0)
    db.agregar_producto(ruta, "Clavos", 100, 0.5)
    assert [p["nombre"] for p in db.buscar_producto(ruta, "mart")] == ["Martillo"]
    assert db.buscar_producto(ruta, "zzz") == []


def test_valor_total_suma_cantidad_por_precio(tmp_path):
    ruta = tmp_path / "inventario.db"
    db.agregar_producto(ruta, "Martillo", 10, 150.0)
    db.agregar_producto(ruta, "Clavos", 100, 0.5)
    assert db.valor_total(ruta) == 1550.0
    assert db.valor_total(tmp_path / "vacia.db") == 0


def test_producto_sin_nombre_o_con_negativos_se_rechaza(tmp_path):
    ruta = tmp_path / "inventario.db"
    with pytest.raises(ValueError, match="vacío"):
        db.agregar_producto(ruta, "   ", 1, 1.0)
    with pytest.raises(ValueError, match="negativa"):
        db.agregar_producto(ruta, "Martillo", -1, 1.0)
    with pytest.raises(ValueError, match="negativo"):
        db.agregar_producto(ruta, "Martillo", 1, -5.0)


def test_cli_agregar_y_listar_en_proceso_aparte(tmp_path):
    raiz = Path(__file__).resolve().parents[1]
    ruta = tmp_path / "inventario.db"
    agregado = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta),
         "agregar", "Martillo", "10", "150"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert agregado.returncode == 0
    assert "Producto 1 guardado" in agregado.stdout
    listado = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta), "listar"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert listado.returncode == 0
    assert "Martillo" in listado.stdout
    total = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta), "total"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert total.returncode == 0
    assert "1500.00" in total.stdout


def test_main_sin_subcomando_muestra_la_ayuda(capsys):
    assert main([]) == 0
    assert "agregar" in capsys.readouterr().out
''',
        'README.md': '''# __NOMBRE__

__DESCRIPCION__

Los datos se guardan en local, en el archivo `inventario.db` junto a la app
(SQLite, sin nube ni cuentas).

## Cómo usarla

```
python app.py agregar Martillo 10 150
python app.py listar
python app.py buscar mart
python app.py retirar Martillo 4
python app.py total
```

## Pruebas

```
python -m pytest -q
```
''',
    },
    'clientes': {
        'app.py': '''"""__NOMBRE__: __DESCRIPCION__

App de consola con persistencia LOCAL en SQLite (sin nube ni cuentas).

Ejecuta con: python app.py --help
Pruebas con: python -m pytest -q
"""
import argparse
from pathlib import Path

import db


def crear_parser():
    """Crea el parser de argumentos con sus subcomandos."""
    parser = argparse.ArgumentParser(
        prog="__SLUG__", description="__DESCRIPCION__")
    parser.add_argument("--bd", default=str(db.ruta_por_defecto()),
                        help="Ruta del archivo de la base de datos")
    sub = parser.add_subparsers(dest="comando")

    p_agregar = sub.add_parser("agregar", help="Agrega un cliente nuevo")
    p_agregar.add_argument("nombre", help="Nombre del cliente")
    p_agregar.add_argument("--telefono", default="", help="Teléfono")
    p_agregar.add_argument("--email", default="", help="Correo electrónico")
    p_agregar.add_argument("--notas", default="", help="Notas sobre el cliente")
    sub.add_parser("listar", help="Muestra todos los clientes")
    p_buscar = sub.add_parser("buscar", help="Busca clientes por nombre, teléfono o email")
    p_buscar.add_argument("texto", help="Texto a buscar")
    p_eliminar = sub.add_parser("eliminar", help="Elimina un cliente por su id")
    p_eliminar.add_argument("id", type=int, help="Id del cliente")
    return parser


def main(argv=None):
    """Punto de entrada: ejecuta el subcomando pedido o muestra la ayuda."""
    args = crear_parser().parse_args(argv)
    ruta_bd = Path(args.bd)
    if args.comando == "agregar":
        id_cliente = db.agregar_cliente(
            ruta_bd, args.nombre, args.telefono, args.email, args.notas)
        print(f"Cliente {id_cliente} guardado: {args.nombre}.")
    elif args.comando == "listar":
        clientes = db.listar_clientes(ruta_bd)
        if not clientes:
            print("No hay clientes guardados.")
        for c in clientes:
            print(f"{c['id']}. {c['nombre']} — {c['telefono']} {c['email']}".rstrip())
    elif args.comando == "buscar":
        clientes = db.buscar_cliente(ruta_bd, args.texto)
        if not clientes:
            print("Sin coincidencias.")
        for c in clientes:
            print(f"{c['id']}. {c['nombre']} — {c['telefono']} {c['email']}".rstrip())
    elif args.comando == "eliminar":
        if db.eliminar_cliente(ruta_bd, args.id):
            print(f"Cliente {args.id} eliminado.")
        else:
            print(f"No existe el cliente {args.id}.")
    else:
        crear_parser().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
        'db.py': '''"""__NOMBRE__: base de datos local (SQLite) de clientes.

Los datos se guardan SOLO en local, en el archivo SQLite junto a app.py.
Sin nube ni cuentas.
"""
import sqlite3
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS clientes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nombre TEXT NOT NULL,
  telefono TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '',
  notas TEXT NOT NULL DEFAULT '',
  creado TEXT NOT NULL DEFAULT (datetime('now'))
)
"""


def conectar(ruta):
    """Abre la conexión y crea la tabla si no existe."""
    conexion = sqlite3.connect(str(ruta))
    conexion.execute(ESQUEMA)
    conexion.commit()
    return conexion


def agregar_cliente(ruta, nombre, telefono="", email="", notas=""):
    """Guarda un cliente y devuelve su id. El nombre no puede estar vacío;
    si se da un email, debe tener formato de correo (con @)."""
    nombre = str(nombre).strip()
    if not nombre:
        raise ValueError("El nombre del cliente no puede estar vacío.")
    if email and "@" not in str(email):
        raise ValueError("El email no tiene formato de correo.")
    conexion = conectar(ruta)
    try:
        cursor = conexion.execute(
            "INSERT INTO clientes (nombre, telefono, email, notas) "
            "VALUES (?, ?, ?, ?)",
            (nombre, str(telefono), str(email), str(notas)))
        conexion.commit()
        return cursor.lastrowid
    finally:
        conexion.close()


def listar_clientes(ruta):
    """Devuelve todos los clientes en orden de creación."""
    conexion = conectar(ruta)
    try:
        filas = conexion.execute(
            "SELECT id, nombre, telefono, email, notas FROM clientes ORDER BY id"
        ).fetchall()
        return [{"id": i, "nombre": n, "telefono": t, "email": e, "notas": no}
                for i, n, t, e, no in filas]
    finally:
        conexion.close()


def buscar_cliente(ruta, texto):
    """Devuelve los clientes cuyo nombre, teléfono o email contiene `texto`."""
    conexion = conectar(ruta)
    try:
        filas = conexion.execute(
            "SELECT id, nombre, telefono, email, notas FROM clientes "
            "WHERE nombre LIKE ? OR telefono LIKE ? OR email LIKE ? ORDER BY id",
            (f"%{texto}%", f"%{texto}%", f"%{texto}%")).fetchall()
        return [{"id": i, "nombre": n, "telefono": t, "email": e, "notas": no}
                for i, n, t, e, no in filas]
    finally:
        conexion.close()


def eliminar_cliente(ruta, id_cliente):
    """Elimina un cliente por su id. Devuelve True si existía."""
    conexion = conectar(ruta)
    try:
        cursor = conexion.execute(
            "DELETE FROM clientes WHERE id = ?", (int(id_cliente),))
        conexion.commit()
        return cursor.rowcount > 0
    finally:
        conexion.close()


def ruta_por_defecto():
    """Ruta de la base de datos junto a app.py."""
    return Path(__file__).resolve().parent / "clientes.db"
''',
        'pyproject.toml': '''[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"

[tool.pytest.ini_options]
testpaths = ["tests"]
''',
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: la base de datos se crea en un directorio
temporal, lo que se inserta se lee de vuelta y el CLI funciona en un
proceso aparte. No toca ninguna base de datos real."""
import py_compile
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db
from app import main


def test_modulos_compilan_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    for nombre in ("app.py", "db.py"):
        py_compile.compile(str(raiz / nombre), doraise=True)


def test_insertar_y_leer_de_vuelta(tmp_path):
    ruta = tmp_path / "clientes.db"
    assert db.agregar_cliente(ruta, "Mateo", "6671234567", "mateo@ejemplo.com", "VIP") == 1
    assert db.agregar_cliente(ruta, "Ana", "6677654321") == 2
    clientes = db.listar_clientes(ruta)
    assert [c["nombre"] for c in clientes] == ["Mateo", "Ana"]
    assert clientes[0]["telefono"] == "6671234567"
    assert clientes[0]["email"] == "mateo@ejemplo.com"
    assert clientes[0]["notas"] == "VIP"


def test_la_base_de_datos_es_un_archivo_sqlite_real(tmp_path):
    ruta = tmp_path / "clientes.db"
    db.agregar_cliente(ruta, "Mateo")
    assert ruta.exists()
    conexion = sqlite3.connect(str(ruta))
    tablas = [f[0] for f in conexion.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    conexion.close()
    assert "clientes" in tablas


def test_buscar_por_nombre_telefono_o_email(tmp_path):
    ruta = tmp_path / "clientes.db"
    db.agregar_cliente(ruta, "Mateo", "6671234567", "mateo@ejemplo.com")
    db.agregar_cliente(ruta, "Ana", "6677654321", "ana@ejemplo.com")
    assert [c["nombre"] for c in db.buscar_cliente(ruta, "mateo")] == ["Mateo"]
    assert [c["nombre"] for c in db.buscar_cliente(ruta, "7654321")] == ["Ana"]
    assert [c["nombre"] for c in db.buscar_cliente(ruta, "ejemplo.com")] == ["Mateo", "Ana"]
    assert db.buscar_cliente(ruta, "zzz") == []


def test_eliminar_por_id(tmp_path):
    ruta = tmp_path / "clientes.db"
    db.agregar_cliente(ruta, "Mateo")
    db.agregar_cliente(ruta, "Ana")
    assert db.eliminar_cliente(ruta, 1) is True
    assert [c["nombre"] for c in db.listar_clientes(ruta)] == ["Ana"]
    assert db.eliminar_cliente(ruta, 99) is False


def test_cliente_sin_nombre_o_email_mal_se_rechaza(tmp_path):
    ruta = tmp_path / "clientes.db"
    with pytest.raises(ValueError, match="vacío"):
        db.agregar_cliente(ruta, "   ")
    with pytest.raises(ValueError, match="correo"):
        db.agregar_cliente(ruta, "Mateo", email="sin-arroba")


def test_listar_sin_clientes_devuelve_lista_vacia(tmp_path):
    assert db.listar_clientes(tmp_path / "clientes.db") == []


def test_cli_agregar_y_listar_en_proceso_aparte(tmp_path):
    raiz = Path(__file__).resolve().parents[1]
    ruta = tmp_path / "clientes.db"
    agregado = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta),
         "agregar", "Mateo", "--telefono", "6671234567"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert agregado.returncode == 0
    assert "Cliente 1 guardado" in agregado.stdout
    listado = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta), "listar"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert listado.returncode == 0
    assert "Mateo" in listado.stdout
    assert "6671234567" in listado.stdout


def test_main_sin_subcomando_muestra_la_ayuda(capsys):
    assert main([]) == 0
    assert "agregar" in capsys.readouterr().out
''',
        'README.md': '''# __NOMBRE__

__DESCRIPCION__

Los datos se guardan en local, en el archivo `clientes.db` junto a la app
(SQLite, sin nube ni cuentas).

## Cómo usarla

```
python app.py agregar Mateo --telefono 6671234567 --email mateo@ejemplo.com
python app.py listar
python app.py buscar mateo
python app.py eliminar 1
```

## Pruebas

```
python -m pytest -q
```
''',
    },
    'gastos': {
        'app.py': '''"""__NOMBRE__: __DESCRIPCION__

App de consola con persistencia LOCAL en SQLite (sin nube ni cuentas).

Ejecuta con: python app.py --help
Pruebas con: python -m pytest -q
"""
import argparse
from pathlib import Path

import db


def crear_parser():
    """Crea el parser de argumentos con sus subcomandos."""
    parser = argparse.ArgumentParser(
        prog="__SLUG__", description="__DESCRIPCION__")
    parser.add_argument("--bd", default=str(db.ruta_por_defecto()),
                        help="Ruta del archivo de la base de datos")
    sub = parser.add_subparsers(dest="comando")

    p_agregar = sub.add_parser("agregar", help="Registra un gasto nuevo")
    p_agregar.add_argument("concepto", help="Concepto del gasto")
    p_agregar.add_argument("cantidad", type=float, help="Cantidad gastada")
    p_agregar.add_argument("--categoria", default="general",
                           help="Categoría (comida, transporte, ocio…)")
    p_agregar.add_argument("--fecha", default=None,
                           help="Fecha AAAA-MM-DD (hoy si no se da)")
    sub.add_parser("listar", help="Muestra todos los gastos")
    sub.add_parser("resumen", help="Muestra el total por categoría con gráfica")
    return parser


def main(argv=None):
    """Punto de entrada: ejecuta el subcomando pedido o muestra la ayuda."""
    args = crear_parser().parse_args(argv)
    ruta_bd = Path(args.bd)
    if args.comando == "agregar":
        id_gasto = db.agregar_gasto(
            ruta_bd, args.concepto, args.cantidad, args.categoria, args.fecha)
        print(f"Gasto {id_gasto} guardado: {args.concepto} ${args.cantidad:.2f}.")
    elif args.comando == "listar":
        gastos = db.listar_gastos(ruta_bd)
        if not gastos:
            print("No hay gastos registrados.")
        for g in gastos:
            print(f"{g['id']}. {g['fecha']} {g['categoria']} — {g['concepto']}: ${g['cantidad']:.2f}")
    elif args.comando == "resumen":
        print(f"Total gastado: ${db.total_general(ruta_bd):.2f}")
        print("Por categoría:")
        print(db.grafico_barras(ruta_bd))
    else:
        crear_parser().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
        'db.py': '''"""__NOMBRE__: base de datos local (SQLite) de gastos.

Los datos se guardan SOLO en local, en el archivo SQLite junto a app.py.
Sin nube ni cuentas.
"""
import sqlite3
from datetime import date, datetime
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS gastos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  concepto TEXT NOT NULL,
  cantidad REAL NOT NULL,
  categoria TEXT NOT NULL DEFAULT 'general',
  fecha TEXT NOT NULL,
  creado TEXT NOT NULL DEFAULT (datetime('now'))
)
"""


def conectar(ruta):
    """Abre la conexión y crea la tabla si no existe."""
    conexion = sqlite3.connect(str(ruta))
    conexion.execute(ESQUEMA)
    conexion.commit()
    return conexion


def _validar_fecha(fecha):
    """La fecha debe ser AAAA-MM-DD; si no se da, es hoy."""
    if fecha is None:
        return date.today().isoformat()
    try:
        datetime.strptime(str(fecha), "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"La fecha {fecha!r} no es válida (usa AAAA-MM-DD).")
    return str(fecha)


def agregar_gasto(ruta, concepto, cantidad, categoria="general", fecha=None):
    """Registra un gasto y devuelve su id. La cantidad debe ser mayor que
    cero y el concepto no puede estar vacío."""
    concepto = str(concepto).strip()
    if not concepto:
        raise ValueError("El concepto del gasto no puede estar vacío.")
    if float(cantidad) <= 0:
        raise ValueError("La cantidad debe ser mayor que cero.")
    fecha = _validar_fecha(fecha)
    conexion = conectar(ruta)
    try:
        cursor = conexion.execute(
            "INSERT INTO gastos (concepto, cantidad, categoria, fecha) "
            "VALUES (?, ?, ?, ?)",
            (concepto, float(cantidad), str(categoria).strip() or "general", fecha))
        conexion.commit()
        return cursor.lastrowid
    finally:
        conexion.close()


def listar_gastos(ruta):
    """Devuelve todos los gastos, los más recientes primero."""
    conexion = conectar(ruta)
    try:
        filas = conexion.execute(
            "SELECT id, concepto, cantidad, categoria, fecha FROM gastos "
            "ORDER BY fecha DESC, id DESC").fetchall()
        return [{"id": i, "concepto": c, "cantidad": ca, "categoria": cat, "fecha": f}
                for i, c, ca, cat, f in filas]
    finally:
        conexion.close()


def total_por_categoria(ruta):
    """Total gastado por categoría, de mayor a menor."""
    conexion = conectar(ruta)
    try:
        filas = conexion.execute(
            "SELECT categoria, SUM(cantidad) FROM gastos "
            "GROUP BY categoria ORDER BY SUM(cantidad) DESC").fetchall()
        return [{"categoria": cat, "total": float(total)}
                for cat, total in filas]
    finally:
        conexion.close()


def total_general(ruta):
    """Total gastado en todos los gastos."""
    conexion = conectar(ruta)
    try:
        fila = conexion.execute("SELECT SUM(cantidad) FROM gastos").fetchone()
        return float(fila[0] or 0)
    finally:
        conexion.close()


def grafico_barras(ruta, ancho=20):
    """Gráfica de barras en texto del gasto por categoría: una línea por
    categoría con barras de # proporcionales al mayor total. Es la gráfica
    de esta primera versión (consola); en una app web serían barras
    dibujadas en el navegador."""
    totales = total_por_categoria(ruta)
    if not totales:
        return "Sin gastos todavía."
    maximo = max(t["total"] for t in totales)
    lineas = []
    for t in totales:
        largo = int(round(t["total"] / maximo * ancho)) if maximo else 0
        lineas.append(f"{t['categoria']:<15} {'#' * max(1, largo)} {t['total']:.2f}")
    return chr(10).join(lineas)


def ruta_por_defecto():
    """Ruta de la base de datos junto a app.py."""
    return Path(__file__).resolve().parent / "gastos.db"
''',
        'pyproject.toml': '''[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"

[tool.pytest.ini_options]
testpaths = ["tests"]
''',
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: la base de datos se crea en un directorio
temporal, lo que se inserta se lee de vuelta y el CLI funciona en un
proceso aparte. No toca ninguna base de datos real."""
import py_compile
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db
from app import main


def test_modulos_compilan_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    for nombre in ("app.py", "db.py"):
        py_compile.compile(str(raiz / nombre), doraise=True)


def test_insertar_y_leer_de_vuelta(tmp_path):
    ruta = tmp_path / "gastos.db"
    assert db.agregar_gasto(ruta, "Tacos", 120.0, "comida", "2026-12-01") == 1
    assert db.agregar_gasto(ruta, "Camión", 15.0, "transporte", "2026-12-02") == 2
    gastos = db.listar_gastos(ruta)
    assert len(gastos) == 2
    assert gastos[0]["concepto"] == "Camión"
    assert gastos[1]["cantidad"] == 120.0
    assert gastos[1]["categoria"] == "comida"


def test_la_base_de_datos_es_un_archivo_sqlite_real(tmp_path):
    ruta = tmp_path / "gastos.db"
    db.agregar_gasto(ruta, "Tacos", 120.0, "comida")
    assert ruta.exists()
    conexion = sqlite3.connect(str(ruta))
    tablas = [f[0] for f in conexion.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    conexion.close()
    assert "gastos" in tablas


def test_resumen_por_categoria_y_total_general(tmp_path):
    ruta = tmp_path / "gastos.db"
    db.agregar_gasto(ruta, "Tacos", 120.0, "comida")
    db.agregar_gasto(ruta, "Refresco", 30.0, "comida")
    db.agregar_gasto(ruta, "Camión", 15.0, "transporte")
    totales = db.total_por_categoria(ruta)
    assert totales[0] == {"categoria": "comida", "total": 150.0}
    assert totales[1] == {"categoria": "transporte", "total": 15.0}
    assert db.total_general(ruta) == 165.0
    assert db.total_general(tmp_path / "vacia.db") == 0


def test_grafico_de_barras_en_texto(tmp_path):
    ruta = tmp_path / "gastos.db"
    db.agregar_gasto(ruta, "Tacos", 100.0, "comida")
    db.agregar_gasto(ruta, "Camión", 25.0, "transporte")
    grafico = db.grafico_barras(ruta)
    lineas = grafico.splitlines()
    assert len(lineas) == 2
    assert "comida" in lineas[0] and "#" in lineas[0]
    assert "transporte" in lineas[1]
    # La categoría con más gasto tiene la barra más larga.
    assert lineas[0].count("#") > lineas[1].count("#")
    assert db.grafico_barras(tmp_path / "vacia.db") == "Sin gastos todavía."


def test_gasto_sin_concepto_cantidad_invalida_o_fecha_mala_se_rechaza(tmp_path):
    ruta = tmp_path / "gastos.db"
    with pytest.raises(ValueError, match="vacío"):
        db.agregar_gasto(ruta, "   ", 10.0)
    with pytest.raises(ValueError, match="mayor que cero"):
        db.agregar_gasto(ruta, "Tacos", 0)
    with pytest.raises(ValueError, match="mayor que cero"):
        db.agregar_gasto(ruta, "Tacos", -5.0)
    with pytest.raises(ValueError, match="AAAA-MM-DD"):
        db.agregar_gasto(ruta, "Tacos", 10.0, fecha="01/12/2026")


def test_cli_agregar_y_resumen_en_proceso_aparte(tmp_path):
    raiz = Path(__file__).resolve().parents[1]
    ruta = tmp_path / "gastos.db"
    agregado = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta),
         "agregar", "Tacos", "120", "--categoria", "comida"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert agregado.returncode == 0
    assert "Gasto 1 guardado" in agregado.stdout
    resumen = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta), "resumen"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert resumen.returncode == 0
    assert "Total gastado: $120.00" in resumen.stdout
    assert "comida" in resumen.stdout
    assert "#" in resumen.stdout


def test_main_sin_subcomando_muestra_la_ayuda(capsys):
    assert main([]) == 0
    assert "agregar" in capsys.readouterr().out
''',
        'README.md': '''# __NOMBRE__

__DESCRIPCION__

Los datos se guardan en local, en el archivo `gastos.db` junto a la app
(SQLite, sin nube ni cuentas).

## Cómo usarla

```
python app.py agregar Tacos 120 --categoria comida
python app.py listar
python app.py resumen
```

El resumen muestra el total gastado y, por categoría, una gráfica de barras
en texto (la barra más larga es la categoría con más gasto).

## Pruebas

```
python -m pytest -q
```
''',
    },
    'citas': {
        'app.py': '''"""__NOMBRE__: __DESCRIPCION__

App de consola con persistencia LOCAL en SQLite (sin nube ni cuentas).

Ejecuta con: python app.py --help
Pruebas con: python -m pytest -q
"""
import argparse
from pathlib import Path

import db


def crear_parser():
    """Crea el parser de argumentos con sus subcomandos."""
    parser = argparse.ArgumentParser(
        prog="__SLUG__", description="__DESCRIPCION__")
    parser.add_argument("--bd", default=str(db.ruta_por_defecto()),
                        help="Ruta del archivo de la base de datos")
    sub = parser.add_subparsers(dest="comando")

    p_agendar = sub.add_parser("agendar", help="Agenda una cita nueva")
    p_agendar.add_argument("cliente", help="Nombre del cliente")
    p_agendar.add_argument("fecha", help="Fecha AAAA-MM-DD")
    p_agendar.add_argument("hora", help="Hora HH:MM (24 h)")
    p_agendar.add_argument("--motivo", default="", help="Motivo de la cita")
    sub.add_parser("listar", help="Muestra todas las citas")
    sub.add_parser("hoy", help="Muestra las citas de hoy")
    p_cancelar = sub.add_parser("cancelar", help="Cancela una cita por su id")
    p_cancelar.add_argument("id", type=int, help="Id de la cita")
    return parser


def main(argv=None):
    """Punto de entrada: ejecuta el subcomando pedido o muestra la ayuda."""
    args = crear_parser().parse_args(argv)
    ruta_bd = Path(args.bd)
    if args.comando == "agendar":
        id_cita = db.agendar_cita(
            ruta_bd, args.cliente, args.fecha, args.hora, args.motivo)
        print(f"Cita {id_cita} agendada: {args.cliente} el {args.fecha} a las {args.hora}.")
    elif args.comando == "listar":
        citas = db.listar_citas(ruta_bd)
        if not citas:
            print("No hay citas agendadas.")
        for c in citas:
            print(f"{c['id']}. {c['fecha']} {c['hora']} — {c['cliente']} ({c['motivo']})".rstrip())
    elif args.comando == "hoy":
        citas = db.citas_del_dia(ruta_bd, db.hoy())
        if not citas:
            print("No hay citas hoy.")
        for c in citas:
            print(f"{c['id']}. {c['hora']} — {c['cliente']} ({c['motivo']})".rstrip())
    elif args.comando == "cancelar":
        if db.cancelar_cita(ruta_bd, args.id):
            print(f"Cita {args.id} cancelada.")
        else:
            print(f"No existe la cita {args.id}.")
    else:
        crear_parser().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
        'db.py': '''"""__NOMBRE__: base de datos local (SQLite) de citas.

Los datos se guardan SOLO en local, en el archivo SQLite junto a app.py.
Sin nube ni cuentas.
"""
import sqlite3
from datetime import date, datetime
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS citas (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cliente TEXT NOT NULL,
  fecha TEXT NOT NULL,
  hora TEXT NOT NULL,
  motivo TEXT NOT NULL DEFAULT '',
  creado TEXT NOT NULL DEFAULT (datetime('now'))
)
"""


def conectar(ruta):
    """Abre la conexión y crea la tabla si no existe."""
    conexion = sqlite3.connect(str(ruta))
    conexion.execute(ESQUEMA)
    conexion.commit()
    return conexion


def hoy():
    """Fecha de hoy en AAAA-MM-DD."""
    return date.today().isoformat()


def _validar_fecha_y_hora(fecha, hora):
    try:
        datetime.strptime(str(fecha), "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"La fecha {fecha!r} no es válida (usa AAAA-MM-DD).")
    try:
        datetime.strptime(str(hora), "%H:%M")
    except ValueError:
        raise ValueError(f"La hora {hora!r} no es válida (usa HH:MM, 24 h).")


def agendar_cita(ruta, cliente, fecha, hora, motivo=""):
    """Agenda una cita y devuelve su id. No se pueden agendar dos citas a
    la misma fecha y hora."""
    cliente = str(cliente).strip()
    if not cliente:
        raise ValueError("El nombre del cliente no puede estar vacío.")
    _validar_fecha_y_hora(fecha, hora)
    conexion = conectar(ruta)
    try:
        ocupada = conexion.execute(
            "SELECT id FROM citas WHERE fecha = ? AND hora = ?",
            (str(fecha), str(hora))).fetchone()
        if ocupada is not None:
            raise ValueError(
                f"Ya hay una cita el {fecha} a las {hora}.")
        cursor = conexion.execute(
            "INSERT INTO citas (cliente, fecha, hora, motivo) VALUES (?, ?, ?, ?)",
            (cliente, str(fecha), str(hora), str(motivo)))
        conexion.commit()
        return cursor.lastrowid
    finally:
        conexion.close()


def listar_citas(ruta):
    """Devuelve todas las citas ordenadas por fecha y hora."""
    conexion = conectar(ruta)
    try:
        filas = conexion.execute(
            "SELECT id, cliente, fecha, hora, motivo FROM citas "
            "ORDER BY fecha, hora").fetchall()
        return [{"id": i, "cliente": c, "fecha": f, "hora": h, "motivo": m}
                for i, c, f, h, m in filas]
    finally:
        conexion.close()


def citas_del_dia(ruta, fecha):
    """Devuelve las citas de una fecha (AAAA-MM-DD), ordenadas por hora."""
    conexion = conectar(ruta)
    try:
        filas = conexion.execute(
            "SELECT id, cliente, fecha, hora, motivo FROM citas "
            "WHERE fecha = ? ORDER BY hora",
            (str(fecha),)).fetchall()
        return [{"id": i, "cliente": c, "fecha": f, "hora": h, "motivo": m}
                for i, c, f, h, m in filas]
    finally:
        conexion.close()


def cancelar_cita(ruta, id_cita):
    """Cancela una cita por su id. Devuelve True si existía."""
    conexion = conectar(ruta)
    try:
        cursor = conexion.execute(
            "DELETE FROM citas WHERE id = ?", (int(id_cita),))
        conexion.commit()
        return cursor.rowcount > 0
    finally:
        conexion.close()


def ruta_por_defecto():
    """Ruta de la base de datos junto a app.py."""
    return Path(__file__).resolve().parent / "citas.db"
''',
        'pyproject.toml': '''[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"

[tool.pytest.ini_options]
testpaths = ["tests"]
''',
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: la base de datos se crea en un directorio
temporal, lo que se inserta se lee de vuelta y el CLI funciona en un
proceso aparte. No toca ninguna base de datos real."""
import py_compile
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db
from app import main


def test_modulos_compilan_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    for nombre in ("app.py", "db.py"):
        py_compile.compile(str(raiz / nombre), doraise=True)


def test_insertar_y_leer_de_vuelta(tmp_path):
    ruta = tmp_path / "citas.db"
    assert db.agendar_cita(ruta, "Mateo", "2026-12-10", "10:00", "Corte") == 1
    assert db.agendar_cita(ruta, "Ana", "2026-12-10", "11:00", "Tinte") == 2
    citas = db.listar_citas(ruta)
    assert [c["cliente"] for c in citas] == ["Mateo", "Ana"]
    assert citas[0]["motivo"] == "Corte"
    assert citas[0]["hora"] == "10:00"


def test_la_base_de_datos_es_un_archivo_sqlite_real(tmp_path):
    ruta = tmp_path / "citas.db"
    db.agendar_cita(ruta, "Mateo", "2026-12-10", "10:00")
    assert ruta.exists()
    conexion = sqlite3.connect(str(ruta))
    tablas = [f[0] for f in conexion.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    conexion.close()
    assert "citas" in tablas


def test_no_se_pueden_agendar_dos_citas_a_la_misma_hora(tmp_path):
    ruta = tmp_path / "citas.db"
    db.agendar_cita(ruta, "Mateo", "2026-12-10", "10:00")
    with pytest.raises(ValueError, match="Ya hay una cita"):
        db.agendar_cita(ruta, "Ana", "2026-12-10", "10:00")
    # Otra hora el mismo día sí se puede.
    assert db.agendar_cita(ruta, "Ana", "2026-12-10", "11:00") == 2


def test_citas_del_dia(tmp_path):
    ruta = tmp_path / "citas.db"
    db.agendar_cita(ruta, "Mateo", "2026-12-10", "10:00")
    db.agendar_cita(ruta, "Ana", "2026-12-11", "09:00")
    citas = db.citas_del_dia(ruta, "2026-12-10")
    assert [c["cliente"] for c in citas] == ["Mateo"]
    assert db.citas_del_dia(ruta, "2026-12-12") == []


def test_cancelar_por_id(tmp_path):
    ruta = tmp_path / "citas.db"
    db.agendar_cita(ruta, "Mateo", "2026-12-10", "10:00")
    db.agendar_cita(ruta, "Ana", "2026-12-10", "11:00")
    assert db.cancelar_cita(ruta, 1) is True
    assert [c["cliente"] for c in db.listar_citas(ruta)] == ["Ana"]
    assert db.cancelar_cita(ruta, 99) is False


def test_fecha_u_hora_invalidas_se_rechazan(tmp_path):
    ruta = tmp_path / "citas.db"
    with pytest.raises(ValueError, match="AAAA-MM-DD"):
        db.agendar_cita(ruta, "Mateo", "10/12/2026", "10:00")
    with pytest.raises(ValueError, match="HH:MM"):
        db.agendar_cita(ruta, "Mateo", "2026-12-10", "10 de la mañana")
    with pytest.raises(ValueError, match="vacío"):
        db.agendar_cita(ruta, "   ", "2026-12-10", "10:00")


def test_cli_agendar_y_listar_en_proceso_aparte(tmp_path):
    raiz = Path(__file__).resolve().parents[1]
    ruta = tmp_path / "citas.db"
    agendada = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta),
         "agendar", "Mateo", "2026-12-10", "10:00", "--motivo", "Corte"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert agendada.returncode == 0
    assert "Cita 1 agendada" in agendada.stdout
    listado = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta), "listar"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert listado.returncode == 0
    assert "Mateo" in listado.stdout
    assert "10:00" in listado.stdout


def test_main_sin_subcomando_muestra_la_ayuda(capsys):
    assert main([]) == 0
    assert "agendar" in capsys.readouterr().out
''',
        'README.md': '''# __NOMBRE__

__DESCRIPCION__

Los datos se guardan en local, en el archivo `citas.db` junto a la app
(SQLite, sin nube ni cuentas).

## Cómo usarla

```
python app.py agendar Mateo 2026-12-10 10:00 --motivo Corte
python app.py listar
python app.py hoy
python app.py cancelar 1
```

No se pueden agendar dos citas a la misma fecha y hora.

## Pruebas

```
python -m pytest -q
```
''',
    },
    'tienda': {
        'app.py': '''"""__NOMBRE__: __DESCRIPCION__

App de consola con persistencia LOCAL en SQLite (sin nube ni cuentas).

Ejecuta con: python app.py --help
Pruebas con: python -m pytest -q
"""
import argparse
from pathlib import Path

import db


def crear_parser():
    """Crea el parser de argumentos con sus subcomandos."""
    parser = argparse.ArgumentParser(
        prog="__SLUG__", description="__DESCRIPCION__")
    parser.add_argument("--bd", default=str(db.ruta_por_defecto()),
                        help="Ruta del archivo de la base de datos")
    sub = parser.add_subparsers(dest="comando")

    p_producto = sub.add_parser("agregar-producto", help="Agrega un producto a la tienda")
    p_producto.add_argument("nombre", help="Nombre del producto")
    p_producto.add_argument("precio", type=float, help="Precio por unidad")
    p_producto.add_argument("stock", type=int, help="Unidades en stock")
    sub.add_parser("listar", help="Muestra los productos de la tienda")
    p_agregar = sub.add_parser("carrito-agregar", help="Agrega unidades al carrito")
    p_agregar.add_argument("id", type=int, help="Id del producto")
    p_agregar.add_argument("cantidad", type=int, help="Cantidad")
    sub.add_parser("carrito", help="Muestra el carrito y su total")
    p_quitar = sub.add_parser("carrito-quitar", help="Quita un producto del carrito")
    p_quitar.add_argument("id", type=int, help="Id del producto")
    sub.add_parser("comprar", help="Compra el carrito (descuenta el stock)")
    sub.add_parser("vaciar", help="Vacía el carrito sin comprar")
    return parser


def _mostrar_carrito(ruta_bd):
    carrito = db.ver_carrito(ruta_bd)
    if not carrito["items"]:
        print("El carrito está vacío.")
        return
    for item in carrito["items"]:
        print(f"{item['producto_id']}. {item['nombre']} — "
              f"{item['cantidad']} x ${item['precio']:.2f} = ${item['subtotal']:.2f}")
    print(f"Total: ${carrito['total']:.2f}")


def main(argv=None):
    """Punto de entrada: ejecuta el subcomando pedido o muestra la ayuda."""
    args = crear_parser().parse_args(argv)
    ruta_bd = Path(args.bd)
    if args.comando == "agregar-producto":
        id_producto = db.agregar_producto(
            ruta_bd, args.nombre, args.precio, args.stock)
        print(f"Producto {id_producto} guardado: {args.nombre}.")
    elif args.comando == "listar":
        productos = db.listar_productos(ruta_bd)
        if not productos:
            print("La tienda no tiene productos todavía.")
        for p in productos:
            print(f"{p['id']}. {p['nombre']} — ${p['precio']:.2f} (stock: {p['stock']})")
    elif args.comando == "carrito-agregar":
        db.agregar_al_carrito(ruta_bd, args.id, args.cantidad)
        print(f"Agregados {args.cantidad} del producto {args.id} al carrito.")
    elif args.comando == "carrito":
        _mostrar_carrito(ruta_bd)
    elif args.comando == "carrito-quitar":
        if db.quitar_del_carrito(ruta_bd, args.id):
            print(f"Producto {args.id} quitado del carrito.")
        else:
            print(f"El producto {args.id} no está en el carrito.")
    elif args.comando == "comprar":
        total = db.comprar(ruta_bd)
        print(f"Compra realizada. Total pagado: ${total:.2f}")
    elif args.comando == "vaciar":
        db.vaciar_carrito(ruta_bd)
        print("Carrito vaciado.")
    else:
        crear_parser().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
        'db.py': '''"""__NOMBRE__: base de datos local (SQLite) de la tienda.

Los datos se guardan SOLO en local, en el archivo SQLite junto a app.py.
Sin nube ni cuentas.
"""
import sqlite3
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS productos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nombre TEXT NOT NULL UNIQUE,
  precio REAL NOT NULL DEFAULT 0,
  stock INTEGER NOT NULL DEFAULT 0,
  creado TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS carrito (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  producto_id INTEGER NOT NULL UNIQUE,
  cantidad INTEGER NOT NULL DEFAULT 1,
  FOREIGN KEY (producto_id) REFERENCES productos(id)
)
"""


def conectar(ruta):
    """Abre la conexión y crea las tablas si no existen."""
    conexion = sqlite3.connect(str(ruta))
    conexion.executescript(ESQUEMA)
    conexion.commit()
    return conexion


def agregar_producto(ruta, nombre, precio, stock):
    """Agrega un producto y devuelve su id. Si ya existe, suma el stock y
    actualiza el precio. El precio y el stock no pueden ser negativos."""
    nombre = str(nombre).strip()
    if not nombre:
        raise ValueError("El nombre del producto no puede estar vacío.")
    if float(precio) < 0:
        raise ValueError("El precio no puede ser negativo.")
    if int(stock) < 0:
        raise ValueError("El stock no puede ser negativo.")
    conexion = conectar(ruta)
    try:
        cursor = conexion.execute(
            """INSERT INTO productos (nombre, precio, stock) VALUES (?, ?, ?)
               ON CONFLICT(nombre) DO UPDATE SET
                 stock = productos.stock + excluded.stock,
                 precio = excluded.precio""",
            (nombre, float(precio), int(stock)))
        conexion.commit()
        return cursor.lastrowid
    finally:
        conexion.close()


def listar_productos(ruta):
    """Devuelve todos los productos ordenados por nombre."""
    conexion = conectar(ruta)
    try:
        filas = conexion.execute(
            "SELECT id, nombre, precio, stock FROM productos ORDER BY nombre"
        ).fetchall()
        return [{"id": i, "nombre": n, "precio": p, "stock": s}
                for i, n, p, s in filas]
    finally:
        conexion.close()


def agregar_al_carrito(ruta, producto_id, cantidad):
    """Agrega unidades de un producto al carrito. Falla si el producto no
    existe, si la cantidad no es positiva o si supera el stock."""
    if int(cantidad) <= 0:
        raise ValueError("La cantidad debe ser mayor que cero.")
    conexion = conectar(ruta)
    try:
        fila = conexion.execute(
            "SELECT nombre, stock FROM productos WHERE id = ?",
            (int(producto_id),)).fetchone()
        if fila is None:
            raise ValueError(f"No existe el producto con id {producto_id}.")
        en_carrito = conexion.execute(
            "SELECT cantidad FROM carrito WHERE producto_id = ?",
            (int(producto_id),)).fetchone()
        ya = en_carrito[0] if en_carrito else 0
        if ya + int(cantidad) > fila[1]:
            raise ValueError(f"Solo quedan {fila[1]} de {fila[0]} en stock.")
        conexion.execute(
            """INSERT INTO carrito (producto_id, cantidad) VALUES (?, ?)
               ON CONFLICT(producto_id) DO UPDATE SET
                 cantidad = carrito.cantidad + excluded.cantidad""",
            (int(producto_id), int(cantidad)))
        conexion.commit()
    finally:
        conexion.close()


def ver_carrito(ruta):
    """Devuelve el carrito: sus líneas con subtotal y el total."""
    conexion = conectar(ruta)
    try:
        filas = conexion.execute(
            """SELECT c.producto_id, p.nombre, p.precio, c.cantidad
               FROM carrito c JOIN productos p ON p.id = c.producto_id
               ORDER BY p.nombre""").fetchall()
        items = [{"producto_id": pid, "nombre": n, "precio": p,
                  "cantidad": c, "subtotal": round(p * c, 2)}
                 for pid, n, p, c in filas]
        return {"items": items,
                "total": round(sum(i["subtotal"] for i in items), 2)}
    finally:
        conexion.close()


def quitar_del_carrito(ruta, producto_id):
    """Quita un producto del carrito. Devuelve True si estaba."""
    conexion = conectar(ruta)
    try:
        cursor = conexion.execute(
            "DELETE FROM carrito WHERE producto_id = ?", (int(producto_id),))
        conexion.commit()
        return cursor.rowcount > 0
    finally:
        conexion.close()


def vaciar_carrito(ruta):
    """Vacía el carrito sin comprar."""
    conexion = conectar(ruta)
    try:
        conexion.execute("DELETE FROM carrito")
        conexion.commit()
    finally:
        conexion.close()


def comprar(ruta):
    """Cobra el carrito: descuenta el stock de cada producto y vacía el
    carrito. Devuelve el total pagado. Falla si el carrito está vacío o
    si ya no hay stock suficiente."""
    carrito = ver_carrito(ruta)
    if not carrito["items"]:
        raise ValueError("El carrito está vacío.")
    conexion = conectar(ruta)
    try:
        for item in carrito["items"]:
            fila = conexion.execute(
                "SELECT stock FROM productos WHERE id = ?",
                (item["producto_id"],)).fetchone()
            if fila is None or fila[0] < item["cantidad"]:
                raise ValueError(
                    f"No hay suficiente stock de {item['nombre']}.")
        for item in carrito["items"]:
            conexion.execute(
                "UPDATE productos SET stock = stock - ? WHERE id = ?",
                (item["cantidad"], item["producto_id"]))
        conexion.execute("DELETE FROM carrito")
        conexion.commit()
        return carrito["total"]
    finally:
        conexion.close()


def ruta_por_defecto():
    """Ruta de la base de datos junto a app.py."""
    return Path(__file__).resolve().parent / "tienda.db"
''',
        'pyproject.toml': '''[project]
name = "__SLUG__"
version = "0.1.0"
description = "__DESCRIPCION__"
requires-python = ">=3.9"

[tool.pytest.ini_options]
testpaths = ["tests"]
''',
        'tests/test_app.py': '''"""Pruebas de __NOMBRE__: la base de datos se crea en un directorio
temporal, lo que se inserta se lee de vuelta y el CLI funciona en un
proceso aparte. No toca ninguna base de datos real."""
import py_compile
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db
from app import main


def _tienda_con_stock(tmp_path):
    """Base con dos productos y su carrito con algo dentro."""
    ruta = tmp_path / "tienda.db"
    db.agregar_producto(ruta, "Playera", 200.0, 10)
    db.agregar_producto(ruta, "Gorra", 150.0, 5)
    return ruta


def test_modulos_compilan_sin_errores():
    raiz = Path(__file__).resolve().parents[1]
    for nombre in ("app.py", "db.py"):
        py_compile.compile(str(raiz / nombre), doraise=True)


def test_insertar_y_leer_de_vuelta(tmp_path):
    ruta = _tienda_con_stock(tmp_path)
    productos = db.listar_productos(ruta)
    assert [p["nombre"] for p in productos] == ["Gorra", "Playera"]
    assert productos[1]["precio"] == 200.0
    assert productos[1]["stock"] == 10


def test_la_base_de_datos_es_un_archivo_sqlite_real(tmp_path):
    ruta = _tienda_con_stock(tmp_path)
    assert ruta.exists()
    conexion = sqlite3.connect(str(ruta))
    tablas = [f[0] for f in conexion.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    conexion.close()
    assert "productos" in tablas
    assert "carrito" in tablas


def test_carrito_suma_lineas_y_total(tmp_path):
    ruta = _tienda_con_stock(tmp_path)
    db.agregar_al_carrito(ruta, 1, 2)
    db.agregar_al_carrito(ruta, 2, 1)
    carrito = db.ver_carrito(ruta)
    assert len(carrito["items"]) == 2
    assert carrito["items"][0]["nombre"] == "Gorra"
    assert carrito["items"][0]["subtotal"] == 150.0
    assert carrito["items"][1]["subtotal"] == 400.0
    assert carrito["total"] == 550.0


def test_carrito_no_supera_el_stock(tmp_path):
    ruta = _tienda_con_stock(tmp_path)
    with pytest.raises(ValueError, match="stock"):
        db.agregar_al_carrito(ruta, 2, 6)
    db.agregar_al_carrito(ruta, 2, 3)
    with pytest.raises(ValueError, match="stock"):
        db.agregar_al_carrito(ruta, 2, 3)
    with pytest.raises(ValueError, match="No existe"):
        db.agregar_al_carrito(ruta, 99, 1)


def test_comprar_descuenta_el_stock_y_vacia_el_carrito(tmp_path):
    ruta = _tienda_con_stock(tmp_path)
    db.agregar_al_carrito(ruta, 1, 2)
    db.agregar_al_carrito(ruta, 2, 1)
    assert db.comprar(ruta) == 550.0
    assert db.ver_carrito(ruta) == {"items": [], "total": 0}
    productos = {p["nombre"]: p for p in db.listar_productos(ruta)}
    assert productos["Playera"]["stock"] == 8
    assert productos["Gorra"]["stock"] == 4
    with pytest.raises(ValueError, match="vacío"):
        db.comprar(ruta)


def test_quitar_y_vaciar_carrito(tmp_path):
    ruta = _tienda_con_stock(tmp_path)
    db.agregar_al_carrito(ruta, 1, 2)
    assert db.quitar_del_carrito(ruta, 1) is True
    assert db.ver_carrito(ruta)["items"] == []
    assert db.quitar_del_carrito(ruta, 1) is False
    db.agregar_al_carrito(ruta, 1, 1)
    db.vaciar_carrito(ruta)
    assert db.ver_carrito(ruta) == {"items": [], "total": 0}


def test_cli_comprar_en_proceso_aparte(tmp_path):
    raiz = Path(__file__).resolve().parents[1]
    ruta = tmp_path / "tienda.db"
    agregado = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta),
         "agregar-producto", "Playera", "200", "10"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert agregado.returncode == 0
    assert "Producto 1 guardado" in agregado.stdout
    al_carrito = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta),
         "carrito-agregar", "1", "2"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert al_carrito.returncode == 0
    carrito = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta), "carrito"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert carrito.returncode == 0
    assert "Playera" in carrito.stdout
    assert "Total: $400.00" in carrito.stdout
    compra = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta), "comprar"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert compra.returncode == 0
    assert "Total pagado: $400.00" in compra.stdout
    listado = subprocess.run(
        [sys.executable, str(raiz / "app.py"), "--bd", str(ruta), "listar"],
        capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert "stock: 8" in listado.stdout


def test_main_sin_subcomando_muestra_la_ayuda(capsys):
    assert main([]) == 0
    assert "carrito" in capsys.readouterr().out
''',
        'README.md': '''# __NOMBRE__

__DESCRIPCION__

Los datos se guardan en local, en el archivo `tienda.db` junto a la app
(SQLite, sin nube ni cuentas).

## Cómo usarla

```
python app.py agregar-producto Playera 200 10
python app.py listar
python app.py carrito-agregar 1 2
python app.py carrito
python app.py comprar
```

Comprar descuenta el stock de cada producto y vacía el carrito. Para
vaciarlo sin comprar: `python app.py vaciar`.

## Pruebas

```
python -m pytest -q
```
''',
    },
}


def scaffold_changes(tipo, nombre, descripcion):
    """Archivos base de una aplicación nueva, en el mismo formato de cambios
    del Developer (`{'path': ..., 'content': ...}`), listos para `preview_changes`
    y `apply_changes`. Es la base determinista que se crea aunque no haya
    modelo instalado; el modelo la enriquece, no la sustituye."""
    if tipo not in TIPOS_APP:
        raise ValueError(f'Tipo de aplicación no soportado: {tipo!r}.')
    nombre = _slug_nombre(nombre)
    descripcion = (descripcion or '').strip() or nombre
    return [{'path': ruta, 'content': _plantilla(texto, nombre, descripcion)}
            for ruta, texto in _PLANTILLAS[tipo].items()]


def crear_aplicacion(root, prompt, tipo='web', nombre=None, engine=None,
                     model=None, stop=None, on_token=None, autocorregir=True):
    """Orquesta el flujo «Crear aplicación» sobre el Developer existente.

    Sin motor (`engine=None`) devuelve la base de la plantilla, así el flujo
    funciona offline y las pruebas no necesitan descargar nada. Con motor, el
    modelo genera el contenido completo con `CREATE_APP_SYSTEM` y el esquema
    restringido; sus archivos sustituyen a los de la plantilla con el mismo
    nombre y los de la plantilla que el modelo no tocó se conservan.

    Antes de devolver nada, los archivos se validan (`validar_archivos`) y,
    si hay motor y `autocorregir` es True, los errores se corrigen con el
    modelo hasta 3 vueltas (`autocorregir_aplicacion`). Si tras las vueltas
    sigue roto, el resultado lleva `'valido': False` y el reporte claro en
    `'validacion'` en vez de entregar código roto en silencio.

    Devuelve `{'plan': ..., 'changes': [...], 'origen': 'plantilla'|'modelo',
    'valido': bool, 'validacion': {...}}`. Los cambios NO se aplican aquí:
    la UI los muestra con `preview_changes` y los aplica con `apply_changes`
    (respaldo + atómico), igual que el resto del Developer."""
    root = Path(root)
    plan = generar_plan_aplicacion(prompt, tipo, nombre)
    base = scaffold_changes(plan['tipo'], plan['nombre'], prompt)
    if engine is None:
        errores = validar_archivos(base)
        validacion = {'ok': not errores,
                      'changes': base, 'errores': errores,
                      'vueltas': 0, 'historial': [],
                      'reporte': ('La aplicación valida correctamente.'
                                  if not errores else
                                  'La aplicación tiene errores de validación: ' +
                                  '; '.join(f"{e['path']}: {e['error']}" for e in errores))}
        return {'plan': plan, 'changes': base, 'origen': 'plantilla',
                'valido': validacion['ok'], 'validacion': validacion}
    if not model:
        raise ValueError('Falta el modelo para generar la aplicación.')
    archivos_base = ', '.join(plan['archivos'])
    mensajes = [
        {'role': 'system', 'content': CREATE_APP_SYSTEM},
        {'role': 'user', 'content': (
            f'Crear aplicación {plan["tipo"]} llamada "{plan["nombre"]}": {prompt}\n\n'
            f'Archivos base obligatorios: {archivos_base}.\n\n'
            + project_context(root, prompt))},
    ]
    opciones = {'temperature': .2, 'max_tokens': 4096, 'json_schema': CREATE_APP_SCHEMA}
    respuesta = engine.chat(model, mensajes, opciones, stop, on_token)
    try:
        cambios_modelo = parse_changes(respuesta)
    except ValueError as exc:
        raise ValueError(f'El modelo no devolvió cambios válidos para la aplicación: {exc}')
    # El modelo manda en el contenido; la plantilla cubre lo que no tocó.
    combinados = {c['path']: c for c in base}
    for cambio in cambios_modelo:
        ruta = str(cambio.get('path', ''))
        contenido = str(cambio.get('content', ''))
        _safe_target(root, ruta)  # bloquea rutas fuera del proyecto
        if not contenido.strip():
            raise ValueError(f'El modelo devolvió vacío el archivo {ruta}; se cancela.')
        combinados[ruta] = {'path': ruta, 'content': contenido}
    cambios = list(combinados.values())
    if autocorregir:
        validacion = autocorregir_aplicacion(
            root, cambios, engine, model, prompt, plan['tipo'], stop=stop,
            on_token=on_token)
        cambios = validacion['changes']
    else:
        errores = validar_archivos(cambios)
        validacion = {'ok': not errores, 'changes': cambios, 'errores': errores,
                      'vueltas': 0, 'historial': [],
                      'reporte': ('La aplicación valida correctamente.'
                                  if not errores else
                                  'La aplicación tiene errores de validación: ' +
                                  '; '.join(f"{e['path']}: {e['error']}" for e in errores))}
    return {'plan': plan, 'changes': cambios,
            'origen': 'modelo', 'respuesta': respuesta,
            'valido': validacion['ok'], 'validacion': validacion}


# ------------------------------------------- [1.7.15 creador] validación,
# auto-corrección y cambios con palabras
#
# Tras generar una aplicación, sus archivos se validan ANTES de entregarla
# (ver `validar_archivos`): sintaxis Python con compile() y estructura
# básica para HTML/JS/JSON. Lo que el validador no puede comprobar (JSX,
# CSS, TOML, Markdown…) no bloquea: no se promete una comprobación que no
# existe. Si hay errores, `autocorregir_aplicacion` pide al modelo que los
# corrija con el mismo mecanismo de llamada que `crear_aplicacion`
# (`engine.chat` + esquema restringido) y revalida, hasta 3 vueltas. Si
# tras 3 vueltas sigue roto, el resultado lo dice claro y la aplicación
# NO se marca como válida: el código roto no se entrega en silencio.
# Queda registrado qué se intentó (`historial` de cada vuelta).
#
# Los cambios pedidos con palabras (`aplicar_cambio_con_palabras`) usan
# el mecanismo del Developer que ya existe (CHANGE_SYSTEM/CHANGE_SCHEMA +
# `project_context` + `apply_changes`): el modelo ve el proyecto entero
# (multi-archivo) y el respaldo lo crea `apply_changes` ANTES de escribir.
# No se inventa un segundo sistema de respaldo.

MAX_VUELTAS_AUTOCORRECCION = 3


def _rol_archivo(ruta):
    """Papel de un archivo dentro del proyecto generado: interfaz, lógica,
    datos, pruebas o documentación. Solo orienta al usuario en el plan;
    el modelo decide los archivos concretos."""
    ruta = str(ruta).replace('\\', '/')
    nombre = ruta.rsplit('/', 1)[-1].lower()
    if ruta.startswith('tests/') or ruta.startswith('scripts/check'):
        return 'pruebas'
    if nombre in ('db.py', 'datos.js', 'datos.json') or nombre.startswith('datos'):
        return 'datos'
    if nombre.endswith(('.html', '.css')):
        return 'interfaz'
    if nombre == 'readme.md':
        return 'documentación'
    if nombre.endswith(('.py', '.js', '.mjs', '.jsx')):
        return 'lógica'
    return 'otro'


def resumen_estructura(changes):
    """Estructura del proyecto: cada archivo con su papel (interfaz,
    lógica y datos separados)."""
    return [{'archivo': str(c.get('path', '')), 'rol': _rol_archivo(c.get('path', ''))}
            for c in (changes or [])]


def es_multiarchivo(changes):
    """True si el proyecto tiene 3 o más archivos distintos."""
    return len({str(c.get('path', '')) for c in (changes or [])}) >= 3


def _errores_html(ruta, contenido):
    """Estructura básica de un HTML: si abre <html>/<head>/<body>/
    <script>/<style>, que los cierre. Un fragmento sin esas etiquetas
    (como el que devuelve a veces el modelo) no se marca como error."""
    errores = []
    bajo = contenido.lower()
    for etiqueta in ('html', 'head', 'body', 'script', 'style'):
        if re.search(rf'<{etiqueta}[\s>]', bajo) and not re.search(
                rf'</{etiqueta}\s*>', bajo):
            errores.append({'path': ruta,
                            'error': f'falta el cierre </{etiqueta}>'})
    return errores


def _errores_delimitadores(ruta, contenido):
    """Delimitadores {}()[] desequilibrados en JS (.js/.mjs), ignorando
    cadenas, plantillas literales y comentarios. Lo que no se puede
    comprobar (el contenido de ${...} dentro de una plantilla, o una
    expresión regular con comillas) no se revisa: no bloquea."""
    errores = []
    pila = []  # (carácter, línea)
    pares = {')': '(', ']': '[', '}': '{'}
    estado = 'normal'
    linea = 1
    i = 0
    while i < len(contenido):
        ch = contenido[i]
        if ch == '\n':
            linea += 1
        if estado == 'normal':
            if ch == "'":
                estado = 'comilla_simple'
            elif ch == '"':
                estado = 'comilla_doble'
            elif ch == '`':
                estado = 'plantilla'
            elif contenido.startswith('//', i):
                estado = 'comentario_linea'
            elif contenido.startswith('/*', i):
                estado = 'comentario_bloque'
                i += 1
            elif ch in '([{':
                pila.append((ch, linea))
            elif ch in ')]}':
                if not pila or pila[-1][0] != pares[ch]:
                    errores.append({'path': ruta,
                                    'error': f'línea {linea}: {ch!r} sin apertura'})
                    return errores
                pila.pop()
        elif estado == 'comilla_simple':
            if ch == '\\':
                i += 1
            elif ch == "'" or ch == '\n':
                estado = 'normal'
        elif estado == 'comilla_doble':
            if ch == '\\':
                i += 1
            elif ch == '"' or ch == '\n':
                estado = 'normal'
        elif estado == 'plantilla':
            if ch == '\\':
                i += 1
            elif ch == '`':
                estado = 'normal'
        elif estado == 'comentario_linea':
            if ch == '\n':
                estado = 'normal'
        elif estado == 'comentario_bloque':
            if contenido.startswith('*/', i):
                estado = 'normal'
                i += 1
        i += 1
    if pila:
        ch, lin = pila[-1]
        errores.append({'path': ruta,
                        'error': f'línea {lin}: {ch!r} sin cierre'})
    return errores


def validar_archivos(changes):
    """Valida los archivos de una aplicación generada. Devuelve la lista
    de {'path', 'error'} (vacía si todo está bien).

    Qué se comprueba y qué no:
    - Python (.py): sintaxis con compile(). Un error de sintaxis es un
      error seguro, no una opinión.
    - JSON (.json): que se pueda leer con json.loads.
    - HTML (.html): estructura básica — si abre <html>/<head>/<body>/
      <script>/<style>, que los cierre.
    - JS (.js/.mjs): delimitadores {}()[] equilibrados, ignorando
      cadenas, plantillas y comentarios.
    - Lo demás (.jsx, .css, .md, .toml, .txt…) NO se valida: lo que el
      validador no puede comprobar, no bloquea. Validar es solo leer el
      texto: nunca se ejecuta el código generado."""
    errores = []
    for cambio in (changes or []):
        ruta = str(cambio.get('path', ''))
        contenido = str(cambio.get('content', ''))
        sufijo = Path(ruta).suffix.lower()
        if sufijo == '.py':
            try:
                compile(contenido, ruta, 'exec')
            except SyntaxError as exc:
                errores.append({'path': ruta,
                                'error': f'error de sintaxis en la línea {exc.lineno}: {exc.msg}'})
        elif sufijo == '.json':
            try:
                json.loads(contenido)
            except ValueError as exc:
                errores.append({'path': ruta, 'error': f'JSON no válido: {exc}'})
        elif sufijo == '.html':
            errores.extend(_errores_html(ruta, contenido))
        elif sufijo in ('.js', '.mjs'):
            errores.extend(_errores_delimitadores(ruta, contenido))
    return errores


CORRECCION_SYSTEM = """Eres MATEO Developer. Corriges los archivos de una aplicación que tienen errores de validación.

Devuelves un objeto JSON con los archivos CORREGIDOS COMPLETOS.

Formato exacto:
{"changes":[{"path":"ruta/relativa.ext","content":"contenido COMPLETO del archivo"}],"summary":"resumen breve","tests":["comando de prueba"]}

Reglas:
- `content` debe contener el archivo ENTERO, no un fragmento ni un parche.
- Dentro de las cadenas JSON usa \\n para los saltos de línea y \\" para las comillas dobles. Nunca escribas un salto de línea real dentro de una cadena.
- Sin comas finales. Sin comentarios. Sin bloques de código alrededor.
- Usa solo rutas relativas al proyecto. Nunca rutas absolutas, nunca "..".
- Corrige SOLO los errores listados: no cambies el diseño, no añadas funciones ni archivos nuevos, no toques los archivos que no tienen errores.
- Si un error no se puede corregir con la información disponible, devuelve el archivo tal cual y explica el motivo en "summary".
- Nunca incluyas secretos, tokens ni contraseñas."""


def autocorregir_aplicacion(root, changes, engine, model, prompt='', tipo='web',
                            max_vueltas=MAX_VUELTAS_AUTOCORRECCION,
                            stop=None, on_token=None):
    """Valida los archivos generados y, si hay errores, pide al modelo que
    los corrija y revalida, hasta 3 vueltas como máximo. El parámetro
    `max_vueltas` se limita internamente a 3 aunque se pida más
    (auditoría 1.7.15, H-01).

    Reutiliza el mismo mecanismo de llamada al modelo que
    `crear_aplicacion` (`engine.chat` con `CREATE_APP_SCHEMA` para la
    salida restringida). Devuelve {'ok', 'changes', 'errores', 'vueltas',
    'historial', 'reporte'}:
    - 'ok': True si al final todo valida.
    - 'vueltas': cuántas correcciones se pidieron (0 si ya estaba bien).
    - 'historial': qué se intentó en cada vuelta: [{'vuelta': n,
      'errores': [...]}, ...]. Queda registrado qué se intentó.
    - 'reporte': texto claro para el usuario. Si tras las 3 vueltas sigue
      roto, 'ok' es False y el reporte dice qué errores quedan y que la
      aplicación NO se entrega como válida: el código roto no se entrega
      en silencio."""
    # Límite absoluto de vueltas (auditoría 1.7.15, H-01): aunque quien
    # llame pida más, nunca se hacen más de MAX_VUELTAS_AUTOCORRECCION.
    max_vueltas = min(max(0, int(max_vueltas)), MAX_VUELTAS_AUTOCORRECCION)
    cambios = [{'path': str(c.get('path', '')), 'content': str(c.get('content', ''))}
               for c in (changes or [])]
    historial = []
    errores = validar_archivos(cambios)
    vueltas = 0
    while errores and vueltas < max_vueltas:
        vueltas += 1
        entrada = {'vuelta': vueltas, 'errores': list(errores)}
        historial.append(entrada)
        rotos = {e['path'] for e in errores}
        detalle = '\n'.join(f"- {e['path']}: {e['error']}" for e in errores)
        rotos_txt = ''
        for c in cambios:
            if c['path'] in rotos:
                rotos_txt += f"\n--- {c['path']} ---\n{c['content']}\n"
        mensajes = [
            {'role': 'system', 'content': CORRECCION_SYSTEM},
            {'role': 'user', 'content': (
                f'Corrige estos errores de la aplicación {tipo!r} ({prompt}):\n{detalle}\n'
                f'Archivos con errores (contenido completo):{rotos_txt}')},
        ]
        opciones = {'temperature': .2, 'max_tokens': 4096,
                    'json_schema': CREATE_APP_SCHEMA}
        try:
            respuesta = engine.chat(model, mensajes, opciones, stop, on_token)
            corregidos = parse_changes(respuesta)
        except Exception as exc:
            entrada['error'] = f'el modelo no devolvió correcciones válidas: {exc}'
            break
        combinados = {c['path']: c for c in cambios}
        ignorados = []
        for cambio in corregidos:
            ruta = str(cambio.get('path', ''))
            contenido = str(cambio.get('content', ''))
            if ruta not in rotos:
                # Solo se corrigen los archivos con errores (auditoría
                # 1.7.15, H-02): lo que el modelo devuelva de más se ignora
                # sin tocar el contenido original, y queda registrado.
                ignorados.append(ruta)
                continue
            _safe_target(Path(root), ruta)  # bloquea rutas fuera del proyecto
            if contenido.strip():
                combinados[ruta] = {'path': ruta, 'content': contenido}
        if ignorados:
            entrada['ignorados'] = sorted(set(ignorados))
        cambios = list(combinados.values())
        errores = validar_archivos(cambios)
    if not errores:
        reporte = ('La aplicación valida correctamente.'
                   if vueltas == 0 else
                   f'La aplicación se corrigió en {vueltas} vuelta(s) y ahora valida correctamente.')
        return {'ok': True, 'changes': cambios, 'errores': [], 'vueltas': vueltas,
                'historial': historial, 'reporte': reporte}
    detalle = '; '.join(f"{e['path']}: {e['error']}" for e in errores)
    reporte = (f'La aplicación sigue con errores tras {vueltas} vuelta(s) de corrección '
               f'(máximo {max_vueltas}): {detalle}. No se entrega como válida: '
               'revisa los archivos indicados o pide al modelo que los corrija de nuevo.')
    return {'ok': False, 'changes': cambios, 'errores': errores, 'vueltas': vueltas,
            'historial': historial, 'reporte': reporte}


def aplicar_cambio_con_palabras(root, descripcion, engine=None, model=None,
                                stop=None, on_token=None, aplicar_fn=None,
                                con_respaldo=True):
    """Aplica un cambio pedido con palabras sobre una app ya creada
    ("agrégale un botón de borrar").

    El modelo recibe el contexto del proyecto entero (multi-archivo:
    `project_context` le pasa los archivos relevantes, así que el cambio
    puede tocar uno o varios archivos) y devuelve los archivos completos
    con el mismo mecanismo que el Developer (`CHANGE_SYSTEM` /
    `CHANGE_SCHEMA`). Los cambios se aplican con `apply_changes`, que
    crea ANTES el respaldo (snapshot) con el contenido previo de cada
    archivo tocado: deshacer es `restore_snapshot`. No se inventa otro
    sistema de respaldo.

    Devuelve {'snapshot', 'archivos', 'summary', 'respaldo'}.
    - Sin modelo no hay quien escriba el cambio: ValueError.
    - Con `con_respaldo=False` no se aplica nada: ValueError sin tocar
      el disco (el respaldo es obligatorio).
    - Si el aplicar no devolvió respaldo habiendo archivos que escribir,
      se rechaza con ValueError: sin respaldo no se aplica.
    - Si el modelo no propone cambios, no se toca nada y se dice por qué."""
    root = Path(root)
    descripcion = (descripcion or '').strip()
    if not descripcion:
        raise ValueError('Describe el cambio que quieres hacerle a la aplicación.')
    if engine is None:
        raise ValueError('Falta el modelo para aplicar el cambio: instala un modelo Coder.')
    if not con_respaldo:
        raise ValueError('El cambio no se aplica sin respaldo: el respaldo es obligatorio.')
    if not model:
        raise ValueError('Falta el modelo para aplicar el cambio.')
    mensajes = [
        {'role': 'system', 'content': CHANGE_SYSTEM},
        {'role': 'user', 'content': descripcion + '\n\n' + project_context(root, descripcion)},
    ]
    opciones = {'temperature': .2, 'max_tokens': 4096, 'json_schema': CHANGE_SCHEMA}
    respuesta = engine.chat(model, mensajes, opciones, stop, on_token)
    try:
        cambios = parse_changes(respuesta)
    except ValueError as exc:
        # `parse_changes` rechaza una lista de cambios vacía, pero una
        # respuesta JSON válida con "changes": [] significa simplemente
        # que el modelo no propone cambios: no es un error.
        try:
            datos = json.loads(str(respuesta))
        except (ValueError, TypeError):
            datos = None
        if isinstance(datos, dict) and datos.get('changes') == []:
            return {'snapshot': None, 'archivos': [],
                    'summary': str(datos.get('summary', 'El modelo no propuso cambios.')),
                    'respaldo': False}
        raise ValueError(f'El modelo no devolvió cambios válidos: {exc}')
    if not cambios:
        return {'snapshot': None, 'archivos': [], 'summary': 'El modelo no propuso cambios.',
                'respaldo': False}
    aplicar = aplicar_fn or apply_changes
    snapshot, escritos = aplicar(root, cambios)
    if escritos and snapshot is None:
        raise ValueError('No se creó la copia de seguridad; el cambio no se aplica.')
    resumen = ''
    try:
        resumen = str(json.loads(respuesta).get('summary', ''))
    except (ValueError, TypeError):
        resumen = ''
    return {'snapshot': str(snapshot) if snapshot else None,
            'archivos': list(escritos), 'summary': resumen,
            'respaldo': snapshot is not None}


# ------------------------------------------------------------- probar el proyecto
# [D-03] Aislamiento de las pruebas: NO HAY sandbox.
#
# `ejecutar_pruebas` (y su gemelo con Qt, `Backend._execute_tests` en
# `ui/webstudio.py`) lanza el sistema de pruebas del proyecto —pytest, npm
# test, cargo test o go test— como un subproceso normal, en la carpeta del
# proyecto, con los permisos del usuario que abrió MATEO y con acceso a la
# red. Eso significa que ejecuta el código del propio proyecto: sus tests,
# su conftest.py, los scripts de `package.json` o el build.rs de un crate.
# En Windows no hay contenedores ni ningún otro aislamiento en MATEO, así
# que ese código puede leer, modificar o borrar cualquier archivo al que el
# usuario llegue. La protección es humana, no técnica: la interfaz avisa
# antes de ejecutar (ver `AVISO_EJECUCION_PRUEBAS`) y las pruebas solo se
# ejecutan cuando el usuario pulsa «Pruebas» o «Aplicar y probar», nunca
# solas al abrir un proyecto. No se promete sandboxing que no existe.
AVISO_EJECUCION_PRUEBAS = (
    'Las pruebas ejecutan el código del propio proyecto (sus tests, su '
    'conftest.py, los scripts de package.json o el build.rs) con tus '
    'permisos y con acceso a la red, sin aislamiento: MATEO no usa '
    'contenedores ni sandbox en Windows. Ejecuta pruebas solo de proyectos '
    'en los que confíes y revisa el diff antes de aplicar.')


def detectar_pruebas(root):
    """Detecta el sistema de pruebas del proyecto, igual que el puente del
    Developer (`Backend._test_candidates`): pytest, npm test, cargo test o
    go test. Devuelve la lista de comandos (cada uno, una lista de argumentos);
    vacía si no hay ninguno conocido.

    Solo mira si existen los archivos marcadores (`pyproject.toml`,
    `package.json`…): no ejecuta nada ni toca el disco del proyecto."""
    root = Path(root)
    candidatos = []
    if any((root / nombre).exists() for nombre in
           ('pyproject.toml', 'pytest.ini', 'tox.ini', 'setup.cfg')):
        candidatos.append([sys.executable, '-m', 'pytest', '-q'])
    if (root / 'package.json').exists():
        candidatos.append(['npm', 'test', '--silent'])
    if (root / 'Cargo.toml').exists():
        candidatos.append(['cargo', 'test'])
    if (root / 'go.mod').exists():
        candidatos.append(['go', 'test', './...'])
    return candidatos


def ejecutar_pruebas(root, args=None, timeout=300):
    """Ejecuta las pruebas del proyecto y devuelve un informe compacto:
    `{'ok': bool, 'comando': str, 'salida': str, 'estado': str}`. Es la
    versión pura —sin Qt— de `Backend._execute_tests`, para que el flujo
    «Crear aplicación» se pueda probar sin abrir la ventana.

    Sin aislamiento (ver `AVISO_EJECUCION_PRUEBAS` arriba): el comando se
    ejecuta como subproceso normal, en la carpeta del proyecto, con los
    permisos del usuario y con red. Solo se llama desde una acción explícita
    del usuario («Pruebas» / «Aplicar y probar»), nunca automáticamente."""
    root = Path(root)
    candidatos = [list(args)] if args else detectar_pruebas(root)
    if not candidatos:
        return {'ok': False, 'comando': '',
                'salida': ('No se detectó un sistema de pruebas conocido '
                           '(pytest, npm test, cargo test o go test).'),
                'estado': 'SIN PRUEBAS'}
    comando = candidatos[0]
    try:
        resultado = proceso.run(
            comando, shell=False, cwd=root, capture_output=True,
            text=True, timeout=timeout, errors='replace',
            check=False)
    except subprocess.TimeoutExpired:
        return {'ok': False, 'comando': ' '.join(comando),
                'salida': 'Las pruebas tardaron más de 5 minutos y se cancelaron.',
                'estado': 'TIEMPO AGOTADO'}
    except FileNotFoundError:
        return {'ok': False, 'comando': ' '.join(comando),
                'salida': f'No se encontró el ejecutable: {comando[0]}',
                'estado': 'SIN EJECUTABLE'}
    salida = ((resultado.stdout or '') + (resultado.stderr or '')).strip()
    ok = resultado.returncode == 0
    return {'ok': ok, 'comando': ' '.join(comando),
            'salida': salida or 'Las pruebas no produjeron salida.',
            'estado': 'PASARON' if ok else 'FALLARON',
            'codigo': resultado.returncode}
