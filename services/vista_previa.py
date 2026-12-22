"""Vista previa en vivo de las aplicaciones creadas con «Crear aplicación».

Por qué existe este módulo
---------------------------
Hoy «Crear aplicación» (`core/dev_agent.py::TIPOS_APP`, `ui/webstudio.py::
Backend.createApp`) genera la app dentro del proyecto abierto, pero no hay
forma de verla sin salir de MATEO. Este servicio da esa vista previa real,
sin salir del panel Developer.

Qué ofrece cada tipo (los 18 de `TIPOS_APP`)
--------------------------------------------
Vista previa web (iframe con la app servida en local):
  · web, juego, landing → se sirve la raíz del proyecto; la entrada es
    `index.html`.
  · react → necesita build: se sirve `dist/` y la entrada es
    `dist/index.html`. El build NO lo hace este servicio: el usuario ejecuta
    `npm install` y `npm run build` (es lo que dice `TIPOS_APP['react']
    ['arranque']`) y la vista previa sirve el resultado. Si `dist/` no
    existe o no tiene `index.html`, `previewStart` lo dice y no muestra un
    iframe roto. Hacer el build automático aquí sería lento, pediría red
    (npm) y fallaría a medias en PCs sin Node; el build manual es el
    camino fiable en esta ronda.
  · Multi-archivo [1.7.15]: el servidor sirve el DIRECTORIO entero, no un
    solo archivo: una app web con `index.html` + `styles.css` + `app.js` +
    `datos.js` se ve completa, con sus CSS y JS separados, porque cada
    petición se resuelve dentro de la raíz. La vista previa no necesita
    ningún cambio para las apps de varios archivos: es el mismo servidor.
Ejecución (botón «Ejecutar» + panel con la salida, sin iframe):
  · python → `python main.py`
  · cli → `python main.py --help`
  · sqlite → `python app.py --help`
  · inventario, clientes, gastos, citas, tienda → `python app.py --help`
    (mismo patrón que sqlite: app.py + db.py con SQLite local).
Respaldo `file://` (solo un archivo) [1.7.15]:
  · Si el servidor local no responde, el iframe cambia a `file://` con el
    archivo de entrada (`index.html`). Ese respaldo es SOLO-UN-ARCHIVO:
    solo garantiza ese archivo; una app de varios archivos necesita el
    servidor local (o «Abrir en el navegador») para verse completa, con
    sus CSS y JS separados. El respaldo no se rompe ni se quita: sigue
    ahí para el caso de un solo archivo, y su límite queda documentado
    aquí y en el texto de ayuda visible del panel Developer.
Sin vista previa (texto honesto + cómo arrancarla, del `arranque` de
`TIPOS_APP`):
  · escritorio → abre una ventana propia de PySide6: no cabe en un iframe.
  · pygame → abre una ventana propia de Pygame: no cabe en un iframe.
  · api → es un servidor de larga duración (`uvicorn main:app --reload`):
    servirlo como vista previa lo dejaría corriendo sin dueño y con puerto
    fijo; se arranca a mano.
  · discord → necesita un token real de bot (`DISCORD_TOKEN`): MATEO no lo
    tiene ni debe pedirlo para una vista previa.
  · telegram → igual que discord, necesita `TELEGRAM_TOKEN`.
  · extension → se carga a mano en chrome://extensions («Cargar
    descomprimida»): un iframe no puede instalar una extensión.

Seguridad (lo que este módulo garantiza y lo que NO garantiza)
--------------------------------------------------------------
Garantiza, para la vista previa web:
  · El servidor escucha SOLO en 127.0.0.1, en un puerto efímero, y sirve
    ÚNICAMENTE el proyecto abierto (o su `dist/` en react). Cualquier ruta
    con `..`, absoluta, o que escape de la raíz —también vía enlace
    simbólico— se rechaza con 404. No hay listado de directorios.
    [1.7.4 H-01] La contención se comprueba DESPUÉS de resolver cada
    ruta, TAMBIÉN para las rutas derivadas: el `index.html` que se añade
    a un directorio y la raíz `dist/` de react se resuelven y se vuelven
    a comprobar antes de servirse; un enlace simbólico a fuera nunca
    llega a leerse.
  · El servidor vive solo mientras la vista previa está abierta:
    `previewStop`, cerrar el proyecto o cerrar MATEO lo detienen.
  · El iframe que muestra la app apunta a http://127.0.0.1:puerto, un
    origen DISTINTO del `file://` del bundle de la interfaz. El puente
    QWebChannel vive en la página principal (`ui/web/index.html`); un
    documento de otro origen no puede alcanzarlo, así que el JavaScript
    generado por el modelo no puede llamar a los slots del backend
    (aplicar cambios, ejecutar pruebas, terminal…). Como capa extra el
    iframe lleva `sandbox="allow-scripts"` SIN `allow-same-origin`
    (ver `ui/react/src/pages/Developer.jsx`).
  · `ejecutar_artefacto` corre SOLO el comando de entrada del artefacto,
    con `shell=False`, `cwd` dentro del proyecto y timeout. Nunca ejecuta
    código fuera del proyecto.
NO garantiza (honestidad, igual que `AVISO_EJECUCION_PRUEBAS`):
  · Ejecutar la app es ejecutar código del propio proyecto con los
    permisos del usuario, sin sandbox: por eso `runArtifact` pide
    confirmación en `ui/webstudio.py` antes de correr nada, igual que
    `runTests`/`applyAndTestChanges`.
  · La vista previa web sirve archivos tal cual: un `index.html` generado
    con un `<script>` que haga peticiones a internet las hará (el
    navegador del usuario, no MATEO). El iframe no tiene acceso al
    puente, pero sí a la red como cualquier página local.

Contención de rutas
-------------------
`core/project_tools.py::_safe_target` ya hace esto mismo para las rutas de
los cambios (`Path.resolve()` + `relative_to()`). Aquí no se reutiliza
directamente porque trabaja sobre rutas relativas de cambios, no sobre
rutas de URL de un servidor; `_dentro_de` aplica el mismo criterio
(resolver + `relative_to`) a las rutas que pide el navegador.
"""
from __future__ import annotations

import mimetypes
import subprocess
from core import proceso
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

# Salida máxima que se devuelve de ejecutar un artefacto: suficiente para
# ver el resultado, sin dejar que un programa verboso inunde la interfaz.
MAX_SALIDA_CHARS = 20000

# Categorías de vista previa.
CATEGORIA_WEB = 'web'
CATEGORIA_WEB_BUILD = 'web-build'
CATEGORIA_EJECUTABLE = 'ejecutable'
CATEGORIA_NO_DISPONIBLE = 'no_disponible'

# tipo -> categoría. Los motivos de 'no_disponible' están en
# `_MOTIVOS_NO_DISPONIBLE` (documentados en el docstring del módulo).
_CATEGORIAS = {
    'web': CATEGORIA_WEB,
    'juego': CATEGORIA_WEB,
    'landing': CATEGORIA_WEB,
    'react': CATEGORIA_WEB_BUILD,
    'python': CATEGORIA_EJECUTABLE,
    'cli': CATEGORIA_EJECUTABLE,
    'sqlite': CATEGORIA_EJECUTABLE,
    # [1.7.15 creador] Los 5 tipos con persistencia local siguen el patrón
    # de sqlite (app.py + db.py): se ejecutan con `python app.py --help`.
    'inventario': CATEGORIA_EJECUTABLE,
    'clientes': CATEGORIA_EJECUTABLE,
    'gastos': CATEGORIA_EJECUTABLE,
    'citas': CATEGORIA_EJECUTABLE,
    'tienda': CATEGORIA_EJECUTABLE,
    'escritorio': CATEGORIA_NO_DISPONIBLE,
    'pygame': CATEGORIA_NO_DISPONIBLE,
    'api': CATEGORIA_NO_DISPONIBLE,
    'discord': CATEGORIA_NO_DISPONIBLE,
    'telegram': CATEGORIA_NO_DISPONIBLE,
    'extension': CATEGORIA_NO_DISPONIBLE,
}

_MOTIVOS_NO_DISPONIBLE = {
    # Ventana propia: no hay nada que meter en un iframe.
    'escritorio': ('Es una app de escritorio (PySide6): abre su propia '
                   'ventana, así que no se puede mostrar dentro de MATEO.'),
    'pygame': ('Es un juego de Pygame: abre su propia ventana, así que no '
               'se puede mostrar dentro de MATEO.'),
    # Servidor de larga duración con puerto fijo: no se lanza solo.
    'api': ('Es una API (FastAPI): es un servidor de larga duración y no se '
            'lanza solo como vista previa.'),
    # Necesitan un token real que MATEO no tiene ni debe pedir.
    'discord': ('Es un bot de Discord: necesita un token real '
                '(DISCORD_TOKEN) y no se puede previsualizar sin él.'),
    'telegram': ('Es un bot de Telegram: necesita un token real '
                 '(TELEGRAM_TOKEN) y no se puede previsualizar sin él.'),
    # Se instala a mano en el navegador: un iframe no puede cargarla.
    'extension': ('Es una extensión de Chrome: se carga a mano en el '
                  'navegador y un iframe no puede instalarla.'),
}

# Entrada web por tipo (solo para las categorías web / web-build).
_ENTRADAS_WEB = {
    'web': 'index.html',
    'juego': 'index.html',
    'landing': 'index.html',
    'react': 'dist/index.html',
}

# Comando de entrada de cada artefacto ejecutable (sin shell, ver
# `ejecutar_artefacto`). Se resuelve contra `sys.executable` en cada
# llamada, para no congelar el intérprete en el import.
_COMANDOS_ARTEFACTO = {
    'python': ['main.py'],
    'cli': ['main.py', '--help'],
    'sqlite': ['app.py', '--help'],
    # [1.7.15 creador] Igual que sqlite: app.py con --help.
    'inventario': ['app.py', '--help'],
    'clientes': ['app.py', '--help'],
    'gastos': ['app.py', '--help'],
    'citas': ['app.py', '--help'],
    'tienda': ['app.py', '--help'],
}


# Aviso visible sobre el respaldo `file://`: solo un archivo. El servidor
# local sirve la app multi-archivo completa; el `file://` solo garantiza
# el archivo de entrada. El texto vive aquí para que la interfaz y los
# tests usen la misma frase.
AVISO_FILE_SOLO_UN_ARCHIVO = (
    'Si el servidor local no responde, la vista previa usa el archivo de '
    'entrada por file://, y ese respaldo es solo-un-archivo: las apps de '
    'varios archivos (CSS y JS separados) necesitan el servidor local o '
    '«Abrir en el navegador» para verse completas.')


def clasificar_tipo(tipo):
    """Categoría de vista previa de un tipo de `TIPOS_APP`.

    'web' → iframe con la raíz del proyecto; 'web-build' → iframe con
    `dist/` (react, tras `npm run build`); 'ejecutable' → botón Ejecutar
    con salida capturada; 'no_disponible' → texto honesto (ver
    `motivo_no_disponible`). Un tipo desconocido no se inventa: es
    'no_disponible' con motivo genérico."""
    return _CATEGORIAS.get((tipo or '').strip().lower(), CATEGORIA_NO_DISPONIBLE)


def entrada_web(tipo):
    """Archivo de entrada que sirve el servidor para un tipo web.

    'index.html' para web/juego/landing; 'dist/index.html' para react.
    Devuelve None para los tipos que no tienen vista previa web."""
    return _ENTRADAS_WEB.get((tipo or '').strip().lower())


def motivo_no_disponible(tipo):
    """Por qué un tipo no tiene vista previa ('' si sí la tiene)."""
    tipo = (tipo or '').strip().lower()
    if tipo in _MOTIVOS_NO_DISPONIBLE:
        return _MOTIVOS_NO_DISPONIBLE[tipo]
    if tipo not in _CATEGORIAS:
        return f'Tipo de aplicación desconocido: {tipo!r}.'
    return ''


def raiz_dist(raiz):
    """Raíz `dist/` resuelta y validada dentro del proyecto, o None.

    [1.7.4 H-01] `dist/` puede ser un enlace simbólico a una carpeta
    fuera del proyecto: resolverlo y comprobar que la carpeta resuelta
    sigue dentro del proyecto resuelto. Si `dist/index.html` no existe
    dentro, tampoco hay build que servir. La vista previa usa esta
    raíz resuelta (ver `ui/webstudio.py::previewStart`); `dist_lista`
    es solo el envoltorio booleano de esta función."""
    try:
        raiz_res = Path(raiz).resolve()
        dist_res = (raiz_res / 'dist').resolve()
        dist_res.relative_to(raiz_res)
        entrada = dist_res / 'index.html'
        if not entrada.is_file():
            return None
        # [1.7.5 H-07] El propio `index.html` puede ser un enlace a un
        # archivo fuera de `dist/`: resolverlo y comprobar que sigue
        # dentro de `dist_res` antes de dar el build por válido. (El
        # servidor ya lo bloquearía con 404, pero la función no debe
        # anunciar como listo un build que no se puede servir.)
        entrada.resolve().relative_to(dist_res)
        return dist_res
    except (OSError, RuntimeError, ValueError):
        return None


def dist_lista(raiz):
    """¿Está el build de react listo para servirse? (`dist/index.html`)."""
    return raiz_dist(raiz) is not None


def _dentro_de(raiz, ruta):
    """True si `ruta` resuelta queda dentro de `raiz` resuelta.

    Mismo criterio que `core/project_tools._safe_target`: resolver (sigue
    enlaces simbólicos, así que un enlace que apunte fuera se detecta) y
    comprobar con `relative_to`. False si escapa o si la ruta no se puede
    resolver."""
    try:
        Path(ruta).resolve().relative_to(Path(raiz).resolve())
    except (ValueError, RuntimeError, OSError):
        return False
    return True


# ------------------------------------------------------------ servidor local
# Un solo servidor a la vez (una sola vista previa abierta): el estado vive
# en el módulo para que `iniciar_servidor`/`detener_servidor` sean
# funciones simples sin Qt y testeables sin abrir la ventana.
_SERVIDOR = None  # {'httpd': ..., 'hilo': ..., 'raiz': Path, 'puerto': int}
# RLock, no Lock: `iniciar_servidor` detiene el servidor anterior (que
# también toma el bloqueo) mientras ya lo tiene; con Lock sería un
# interbloqueo en la primera vista previa.
_BLOQUEO = threading.RLock()
# [1.7.3] Peticiones GET servidas por el servidor activo: señal de éxito
# del lado del servidor (el iframe no puede decir si cargó: su onload
# dispara también para la página de error y su documento es opaco por
# ser de otro origen). Si el contador no sube tras inyectar el iframe,
# la navegación no llegó al servidor.
_PETICIONES = 0


def peticiones_servidas():
    """Número de peticiones GET servidas desde que arrancó el servidor."""
    return _PETICIONES


def _fabrica_manejador(raiz):
    """Manejador HTTP que sirve SOLO archivos dentro de `raiz`.

    Sin listado de directorios (un directorio sirve su `index.html` o
    404), sin seguir rutas fuera de la raíz y sin log ruidoso."""
    raiz = Path(raiz).resolve()

    class ManejadorVistaPrevia(BaseHTTPRequestHandler):
        def log_message(self, formato, *args):  # noqa: A002 - firma stdlib
            pass

        def list_directory(self, ruta):
            self.send_error(404, 'No hay listado de directorios')
            return None

        def do_GET(self):  # noqa: N802 - nombre stdlib
            global _PETICIONES
            _PETICIONES += 1
            ruta_url = unquote(urlparse(self.path).path)
            relativo = ruta_url.lstrip('/')
            if not relativo:
                relativo = 'index.html'
            partes = Path(relativo).parts
            # '..' o ruta absoluta tras decodificar (%2e%2e, %2f…) fuera.
            if '..' in partes or Path(relativo).is_absolute():
                self.send_error(404, 'Ruta no permitida')
                return
            # (1.7.17, C-M2) El servidor sirve cualquier archivo bajo la
            # raiz sin autenticacion: un .env, una base de datos o la
            # configuracion con la clave de la API se servian igual que un
            # index.html a cualquier proceso local. Solo se sirven archivos
            # de proyecto normales; los sensibles son 404.
            nombre = Path(relativo).name.lower()
            partes_bajas = [parte.lower() for parte in Path(relativo).parts]
            if (nombre.startswith('.env') or nombre in {'settings.json'}
                    or nombre.endswith(('.db', '.sqlite', '.sqlite3', '.key', '.pem'))
                    or '.git' in partes_bajas):
                self.send_error(404, 'Archivo no permitido')
                return
            destino = (raiz / relativo).resolve()
            if not _dentro_de(raiz, destino):
                self.send_error(404, 'Ruta no permitida')
                return
            if destino.is_dir():
                destino = destino / 'index.html'
                # [1.7.4 H-01] La ruta derivada (el `index.html` del
                # directorio) puede ser un enlace simbólico a un archivo
                # fuera del proyecto: se vuelve a resolver y a comprobar
                # la contención ANTES de `is_file()` y `read_bytes()`.
                # Sin este segundo chequeo el servidor devolvía 200 con
                # contenido externo (reproducido en la auditoría 1.7.3).
                destino = destino.resolve()
                if not _dentro_de(raiz, destino):
                    self.send_error(404, 'Ruta no permitida')
                    return
            if not destino.is_file():
                self.send_error(404, 'Archivo no encontrado')
                return
            tipo_mime, _ = mimetypes.guess_type(str(destino))
            try:
                contenido = destino.read_bytes()
            except OSError:
                self.send_error(404, 'Archivo no encontrado')
                return
            self.send_response(200)
            self.send_header('Content-Type', tipo_mime or 'application/octet-stream')
            self.send_header('Content-Length', str(len(contenido)))
            self.end_headers()
            self.wfile.write(contenido)

    return ManejadorVistaPrevia


def iniciar_servidor(raiz):
    """Arranca el servidor de vista previa para `raiz` (proyecto abierto,
    o su `dist/` en react).

    Escucha SOLO en 127.0.0.1, en un puerto efímero. Si ya había un
    servidor, se detiene primero. Devuelve `(url, puerto)`. La raíz debe
    existir y ser un directorio."""
    raiz = Path(raiz).resolve()
    if not raiz.is_dir():
        raise ValueError(f'La carpeta no existe: {raiz}')
    with _BLOQUEO:
        detener_servidor()
        httpd = ThreadingHTTPServer(
            ('127.0.0.1', 0), _fabrica_manejador(raiz))
        httpd.daemon_threads = True
        hilo = threading.Thread(target=httpd.serve_forever, daemon=True)
        hilo.start()
        puerto = httpd.server_address[1]
        global _SERVIDOR
        _SERVIDOR = {'httpd': httpd, 'hilo': hilo, 'raiz': raiz, 'puerto': puerto}
    return f'http://127.0.0.1:{puerto}', puerto


def detener_servidor():
    """Detiene el servidor de vista previa y libera su puerto.

    Devuelve True si había un servidor corriendo. Es seguro llamarlo sin
    haber iniciado nada (devuelve False)."""
    global _SERVIDOR
    with _BLOQUEO:
        if _SERVIDOR is None:
            return False
        try:
            _SERVIDOR['httpd'].shutdown()
            _SERVIDOR['httpd'].server_close()
        except Exception:
            pass
        _SERVIDOR = None
        return True


def servidor_activo():
    """(url, puerto) del servidor en curso, o (None, None) si no hay."""
    if _SERVIDOR is None:
        return None, None
    return f"http://127.0.0.1:{_SERVIDOR['puerto']}", _SERVIDOR['puerto']


# --------------------------------------------------------- ejecutar artefacto
def _como_texto(valor):
    """Decodifica salida de subproceso que puede venir como bytes o str."""
    if not valor:
        return ''
    if isinstance(valor, bytes):
        return valor.decode('utf-8', 'replace')
    return str(valor)


def comando_artefacto(tipo):
    """Comando (lista, sin shell) que ejecuta un artefacto, o None si el
    tipo no es ejecutable."""
    tipo = (tipo or '').strip().lower()
    args = _COMANDOS_ARTEFACTO.get(tipo)
    if args is None:
        return None
    return [sys.executable, *args]


def ejecutar_artefacto(raiz, tipo, timeout=30):
    """Ejecuta el artefacto de `tipo` dentro del proyecto `raiz`.

    Corre el comando de entrada (`python main.py`, `python main.py
    --help`, `python app.py --help`) como subproceso con `cwd=raiz`,
    `shell=False`, timeout y salida capturada (stdout+stderr, truncada a
    `MAX_SALIDA_CHARS`). NUNCA ejecuta código fuera del proyecto.

    Devuelve {'ok', 'codigo', 'comando', 'salida', 'timeout', 'error'}.
    Sin aislamiento (ver `AVISO_EJECUCION_PRUEBAS`): el llamador
    (`Backend.runArtifact`) pide confirmación antes de ejecutar."""
    tipo = (tipo or '').strip().lower()
    comando = comando_artefacto(tipo)
    if comando is None:
        return {'ok': False, 'codigo': None, 'comando': '',
                'salida': '', 'timeout': False,
                'error': f'El tipo {tipo!r} no se ejecuta como artefacto.'}
    raiz = Path(raiz).resolve()
    entrada = raiz / comando[1]
    if not _dentro_de(raiz, entrada) or not entrada.is_file():
        return {'ok': False, 'codigo': None,
                'comando': subprocess.list2cmdline(comando),
                'salida': '', 'timeout': False,
                'error': f'No existe el archivo de entrada: {comando[1]}. '
                         'Aplica primero la aplicación creada.'}
    try:
        resultado = proceso.run(
            comando, shell=False, cwd=raiz, capture_output=True,
            text=True, timeout=timeout, errors='replace')
    except subprocess.TimeoutExpired as exc:
        # Ojo: en timeout, `exc.stdout`/`exc.stderr` llegan como BYTES
        # (CPython levanta con los trozos sin decodificar), aunque se haya
        # pedido `text=True`. Hay que decodificarlos a mano.
        salida = (_como_texto(exc.stdout) + _como_texto(exc.stderr)).strip()
        return {'ok': False, 'codigo': None,
                'comando': subprocess.list2cmdline(comando),
                'salida': salida[:MAX_SALIDA_CHARS], 'timeout': True,
                'error': f'La ejecución tardó más de {timeout} s y se canceló.'}
    except FileNotFoundError:
        return {'ok': False, 'codigo': None,
                'comando': subprocess.list2cmdline(comando),
                'salida': '', 'timeout': False,
                'error': f'No se encontró el ejecutable: {comando[0]}'}
    except Exception as exc:
        return {'ok': False, 'codigo': None,
                'comando': subprocess.list2cmdline(comando),
                'salida': '', 'timeout': False,
                'error': 'Error al ejecutar: ' + str(exc)}
    salida = ((resultado.stdout or '') + (resultado.stderr or '')).strip()
    return {'ok': resultado.returncode == 0, 'codigo': resultado.returncode,
            'comando': subprocess.list2cmdline(comando),
            'salida': salida[:MAX_SALIDA_CHARS] or '(sin salida)',
            'timeout': False, 'error': ''}
