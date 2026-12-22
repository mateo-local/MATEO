"""God's Eye View oficial dentro de Jarvis (1.7.43).

Mateo aceptó explícitamente el riesgo de integrar el repositorio
oficial ``bilawalsidhu/gods-eye-view`` (MIT, Bilawal Sidhu) y pidió
revisar muy bien la seguridad. El clon hecho durante el desarrollo
no pasó la revisión de riesgo de ejecución del entorno de build, así
que el código de terceros NO se procesó, compiló ni empaquetó dentro
del portable. En su lugar, MATEO lo descarga bajo demanda EN LA PC
DE MATEO, solo si él activa el opt-in, da permiso de internet y
confirma por el canal de origen:

· Descarga fijada a un commit exacto del repo oficial y solo desde
  ``codeload.github.com`` (host y ruta validados, HTTPS).
· SHA-256 del ZIP calculado y guardado en un manifiesto local; una
  re-descarga con hash distinto se rechaza. Si Mateo fija un hash
  esperado, también se exige.
· Extracción segura: sin zip-slip, sin enlaces simbólicos, topes de
  archivos/tamaño y ejecutables binarios (.exe/.dll/.bat/...) en
  cuarentena (no se extraen).
· Escaneo estático propio tras extraer: scripts de instalación de
  ``package.json``, dependencias, patrones sensibles y hosts
  salientes quedan en el manifiesto para que Mateo los vea.
· Dependencias con ``npm ci --ignore-scripts`` (ningún script de
  instalación de terceros se ejecuta) y entorno limpio: ninguna
  clave de API de MATEO se pasa al proceso.
· Servidor solo en ``127.0.0.1`` con puerto libre aleatorio, nunca
  en la LAN; al apagar Jarvis se detiene el proceso.
· Atribución MIT visible; la marca es de su autor, no de MATEO.

Vuelo por voz: «MATEO, llévame a <dirección/ciudad>» geocodifica
(lugares conocidos offline; Nominatim/OpenStreetMap solo con permiso
de internet) y pone el destino en el globo vía URL (lat/lon/q) y
``postMessage`` desde el HUD. Si el globo ignora esos parámetros,
Jarvis dice las coordenadas en voz alta: nunca finge el vuelo.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import socket
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from core import proceso
from services.jarvis import detectar_activacion, normalizar

REPO = 'bilawalsidhu/gods-eye-view'
AUTOR = 'Bilawal Sidhu'
LICENCIA = 'MIT'
# Commit fijado del repo oficial (2026-12-20). Fijar el commit es el
# ancla de integridad: siempre se descarga exactamente este código.
COMMIT_FIJADO = 'e13ba200970824152851831ede2cc1ea0f65c96a'
URL_REPO = f'https://github.com/{REPO}'
URL_DESCARGA = (f'https://codeload.github.com/{REPO}/zip/'
                f'{COMMIT_FIJADO}')
MAX_ZIP_BYTES = 600 * 1024 * 1024
MAX_EXTRAIDO_BYTES = 2 * 1024 * 1024 * 1024
MAX_ARCHIVOS = 30000
EXTENSIONES_CUARENTENA = {
    '.exe', '.dll', '.msi', '.bat', '.cmd', '.ps1', '.vbs', '.scr',
    '.com', '.sys', '.ocx', '.cpl', '.jar', '.apk'}
PATRONES_SENSIBLES = (
    'child_process', 'eval(', 'Function(', 'execSync', 'spawn(',
    'process.env', 'fs.rm', 'rmSync', 'unlinkSync', 'net.connect',
    'dgram', 'crypto.createDecipher', 'atob(')
# Variables de entorno que sí se pasan al proceso del globo. Todo lo
# demás (claves de API, tokens, rutas de MATEO) queda fuera.
ENV_PERMITIDAS = (
    'PATH', 'Path', 'SystemRoot', 'SYSTEMROOT', 'windir', 'TEMP',
    'TMP', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
    'ProgramFiles', 'ProgramFiles(x86)', 'ComSpec', 'PATHEXT',
    'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE', 'LANG',
    'LC_ALL', 'TZ')

# Lugares conocidos offline (referencias públicas, no ubicación de
# Mateo). Lo que no esté aquí se geocodifica con permiso de internet.
LUGARES_CONOCIDOS = {
    'aguascalientes': ('Aguascalientes', 21.8853, -102.2916),
    'centro de aguascalientes': ('Centro, Aguascalientes',
                                 21.8819, -102.2947),
    'calvillo': ('Calvillo', 21.8469, -102.7186),
    'jesus maria': ('Jesús María', 21.9620, -102.3436),
    'ciudad de mexico': ('Ciudad de México', 19.4326, -99.1332),
    'cdmx': ('Ciudad de México', 19.4326, -99.1332),
    'guadalajara': ('Guadalajara', 20.6597, -103.3496),
    'monterrey': ('Monterrey', 25.6866, -100.3161),
    'culiacan': ('Culiacán', 24.8091, -107.3940),
    'mazatlan': ('Mazatlán', 23.2494, -106.4111),
    'los angeles': ('Los Ángeles', 34.0522, -118.2437),
    'nueva york': ('Nueva York', 40.7128, -74.0060),
    'new york': ('Nueva York', 40.7128, -74.0060),
    'miami': ('Miami', 25.7617, -80.1918),
    'houston': ('Houston', 29.7604, -95.3698),
    'dallas': ('Dallas', 32.7767, -96.7970),
    'chicago': ('Chicago', 41.8781, -87.6298),
    'las vegas': ('Las Vegas', 36.1699, -115.1398),
    'madrid': ('Madrid', 40.4168, -3.7038),
    'barcelona': ('Barcelona', 41.3874, 2.1686),
    'londres': ('Londres', 51.5074, -0.1278),
    'london': ('Londres', 51.5074, -0.1278),
    'paris': ('París', 48.8566, 2.3522),
    'tokio': ('Tokio', 35.6762, 139.6503),
    'tokyo': ('Tokio', 35.6762, 139.6503),
    'dubai': ('Dubái', 25.2048, 55.2708),
    'sinaloa': ('Sinaloa', 24.8091, -107.3940),
}


def detectar_orden_globo(texto):
    """Órdenes del globo, conservadoras; ante la duda None."""
    _activado, resto = detectar_activacion(str(texto or ''))
    limpio = normalizar(resto).strip(' ¿?¡!.,')
    if limpio in ('abre el ojo del mundo', 'abre el globo',
                  'muestrame el mundo', 'muestra el mundo',
                  'abre gods eye', 'abre el gods eye',
                  'enciende el ojo del mundo',
                  'ojo del mundo'):
        return {'tipo': 'globo_abrir'}
    if limpio in ('cierra el ojo del mundo', 'cierra el globo',
                  'apaga el ojo del mundo', 'cierra gods eye'):
        return {'tipo': 'globo_cerrar'}
    patrones = (
        r'^(?:llevame|vuela|ve|vamos) a (.+)$',
        r'^(?:ponme|pon|muestrame|ensename) (.+?) '
        r'en el (?:globo|mundo|mapa del mundo)$',
        r'^(?:donde esta|donde queda) (.+?) '
        r'en el (?:globo|mundo)$',
        r'^busca (.+?) en el (?:globo|mundo)$',
    )
    for patron in patrones:
        m = re.match(patron, limpio)
        if m:
            destino = m.group(1).strip(' ¿?¡!.,')
            # «llévame a casa» y frases genéricas no son direcciones.
            if destino and destino not in (
                    'casa', 'la casa', 'dormir', 'la escuela'):
                return {'tipo': 'globo_destino',
                        'destino': destino}
    return None


def _validar_coordenadas(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return lat, lon


def geocodificar(nombre, internet_permitido=False,
                 descargar_json=None):
    """Nombre -> {nombre, lat, lon, fuente} o None. Sin inventar."""
    buscado = normalizar(nombre or '').strip()
    if not buscado:
        return None
    if buscado in LUGARES_CONOCIDOS:
        etiqueta, lat, lon = LUGARES_CONOCIDOS[buscado]
        return {'nombre': etiqueta, 'lat': lat, 'lon': lon,
                'fuente': 'offline'}
    for clave, (etiqueta, lat, lon) in LUGARES_CONOCIDOS.items():
        if clave in buscado:
            return {'nombre': etiqueta, 'lat': lat, 'lon': lon,
                    'fuente': 'offline'}
    if not internet_permitido:
        return None
    url = ('https://nominatim.openstreetmap.org/search?'
           + urllib.parse.urlencode({
               'q': str(nombre)[:200], 'format': 'jsonv2',
               'limit': 1}))
    try:
        if descargar_json is not None:
            datos = descargar_json(url)
        else:
            peticion = urllib.request.Request(url, headers={
                'User-Agent': 'MATEO-Jarvis/1.7.43 '
                              '(globo local, uso personal)'})
            with urllib.request.urlopen(peticion,
                                        timeout=15) as respuesta:
                datos = json.loads(
                    respuesta.read(200000).decode('utf-8'))
    except Exception:
        return None
    if not isinstance(datos, list) or not datos:
        return None
    coords = _validar_coordenadas(datos[0].get('lat'),
                                   datos[0].get('lon'))
    if coords is None:
        return None
    return {'nombre': str(datos[0].get('display_name')
                          or nombre)[:160],
            'lat': coords[0], 'lon': coords[1],
            'fuente': 'OpenStreetMap Nominatim'}


def url_con_destino(url_base, destino):
    """URL del globo con el destino en query y hash."""
    if not url_base:
        return None
    if not destino:
        return url_base
    consulta = urllib.parse.urlencode({
        'lat': destino['lat'], 'lon': destino['lon'],
        'q': destino['nombre']})
    return (f"{url_base}?{consulta}"
            f"#{destino['lat']},{destino['lon']},12")


def validar_url_descarga(url):
    partes = urllib.parse.urlparse(str(url or ''))
    return (partes.scheme == 'https'
            and partes.hostname == 'codeload.github.com'
            and partes.path == f'/{REPO}/zip/{COMMIT_FIJADO}')


def entorno_seguro(puerto):
    """Entorno mínimo: sin claves de MATEO, servidor en localhost."""
    entorno = {k: os.environ[k] for k in ENV_PERMITIDAS
               if k in os.environ}
    entorno.update({
        'HOST': '127.0.0.1', 'HOSTNAME': '127.0.0.1',
        'PORT': str(int(puerto)), 'NODE_ENV': 'production',
        'BROWSER': 'none', 'CI': 'true'})
    return entorno


def extraer_seguro(datos_zip, destino):
    """Extrae sin zip-slip/symlinks; ejecutables a cuarentena."""
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    raiz = destino.resolve()
    extraidos, cuarentena, total = 0, [], 0
    with zipfile.ZipFile(io.BytesIO(datos_zip)) as z:
        infos = z.infolist()
        if len(infos) > MAX_ARCHIVOS:
            raise ValueError('ZIP con demasiados archivos.')
        for info in infos:
            nombre = info.filename.replace('\\', '/')
            partes = [p for p in nombre.split('/')
                      if p not in ('', '.')]
            if not partes or '..' in partes:
                continue
            # GitHub envuelve todo en <repo>-<commit>/; se quita.
            if len(partes) > 1 and partes[0].startswith(
                    'gods-eye-view-'):
                partes = partes[1:]
            if not partes:
                continue
            # Enlaces simbólicos: nunca se crean.
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                cuarentena.append(nombre)
                continue
            objetivo = raiz.joinpath(*partes)
            if raiz not in objetivo.resolve().parents \
                    and objetivo.resolve() != raiz:
                cuarentena.append(nombre)
                continue
            if nombre.endswith('/'):
                objetivo.mkdir(parents=True, exist_ok=True)
                continue
            if objetivo.suffix.lower() in EXTENSIONES_CUARENTENA:
                cuarentena.append(nombre)
                continue
            total += info.file_size
            if total > MAX_EXTRAIDO_BYTES:
                raise ValueError('ZIP extraído demasiado grande.')
            objetivo.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as origen, \
                    open(objetivo, 'wb') as salida:
                shutil.copyfileobj(origen, salida, 1024 * 256)
            extraidos += 1
    return {'archivos': extraidos, 'cuarentena': cuarentena[:50],
            'bytes': total}


def escanear_codigo(carpeta):
    """Escaneo estático propio; solo lee texto, no ejecuta nada."""
    carpeta = Path(carpeta)
    resultado = {'scripts_instalacion': [], 'dependencias': 0,
                 'patrones': {}, 'hosts_salientes': [],
                 'ejecutables': []}
    paquete = carpeta / 'package.json'
    if paquete.is_file():
        try:
            datos = json.loads(paquete.read_text(
                encoding='utf-8', errors='replace'))
        except Exception:
            datos = {}
        scripts = datos.get('scripts') or {}
        resultado['scripts_instalacion'] = sorted(
            s for s in scripts if s in (
                'preinstall', 'install', 'postinstall', 'prepare'))
        resultado['scripts'] = sorted(scripts)
        resultado['dependencias'] = len(
            datos.get('dependencies') or {}) + len(
            datos.get('devDependencies') or {})
    hosts = set()
    conteo = {}
    for ruta in carpeta.rglob('*'):
        if 'node_modules' in ruta.parts or not ruta.is_file():
            continue
        if ruta.suffix.lower() in EXTENSIONES_CUARENTENA:
            resultado['ejecutables'].append(
                str(ruta.relative_to(carpeta)))
            continue
        if ruta.suffix.lower() not in (
                '.js', '.mjs', '.cjs', '.ts', '.json', '.html'):
            continue
        try:
            if ruta.stat().st_size > 2 * 1024 * 1024:
                continue
            texto = ruta.read_text(encoding='utf-8',
                                   errors='replace')
        except OSError:
            continue
        for patron in PATRONES_SENSIBLES:
            veces = texto.count(patron)
            if veces:
                conteo[patron] = conteo.get(patron, 0) + veces
        for host in re.findall(r'https://([a-z0-9.-]+)', texto):
            hosts.add(host)
    resultado['patrones'] = conteo
    resultado['hosts_salientes'] = sorted(hosts)[:80]
    resultado['ejecutables'] = resultado['ejecutables'][:50]
    return resultado


class GestorGodsEye:
    """Descarga/instala/arranca el globo oficial, todo opt-in."""

    def __init__(self, carpeta, activo=False,
                 internet_permitido=False, hash_esperado='',
                 descargar=None, ejecutar=None, lanzar=None):
        self.carpeta = Path(carpeta)
        self.activo = bool(activo)
        self.internet_permitido = bool(internet_permitido)
        self.hash_esperado = str(hash_esperado or '').strip().lower()
        self._descargar = descargar
        self._ejecutar = ejecutar or proceso.run
        self._lanzar = lanzar or proceso.Popen
        self.proceso = None
        self.puerto = None
        self.destino = None
        self.fase = 'apagado'  # apagado|instalando|listo|error
        self.mensaje = ''

    # -- rutas -----------------------------------------------------
    @property
    def codigo(self):
        return self.carpeta / 'codigo'

    @property
    def manifiesto(self):
        return self.carpeta / 'manifiesto.json'

    def instalado(self):
        return (self.codigo / 'package.json').is_file() \
            and self.manifiesto.is_file()

    def _leer_manifiesto(self):
        try:
            return json.loads(self.manifiesto.read_text(
                encoding='utf-8'))
        except Exception:
            return {}

    # -- descarga + instalación ------------------------------------
    def _descargar_zip(self):
        if not validar_url_descarga(URL_DESCARGA):
            raise ValueError('URL de descarga no válida.')
        if self._descargar is not None:
            datos = self._descargar(URL_DESCARGA)
        else:
            peticion = urllib.request.Request(URL_DESCARGA, headers={
                'User-Agent': 'MATEO-Jarvis/1.7.43'})
            trozos, total = [], 0
            with urllib.request.urlopen(peticion,
                                        timeout=120) as respuesta:
                while True:
                    trozo = respuesta.read(1024 * 256)
                    if not trozo:
                        break
                    total += len(trozo)
                    if total > MAX_ZIP_BYTES:
                        raise ValueError('Descarga demasiado grande.')
                    trozos.append(trozo)
            datos = b''.join(trozos)
        if len(datos) > MAX_ZIP_BYTES:
            raise ValueError('Descarga demasiado grande.')
        return datos

    def instalar(self, confirmado=False):
        if not self.activo:
            return {'ok': False, 'respuesta':
                    'El ojo del mundo oficial está apagado en '
                    'Ajustes → Jarvis Iron Man, Mateo.'}
        if not self.internet_permitido:
            return {'ok': False, 'respuesta':
                    'Sin tu permiso de internet no descargo el '
                    'globo, Mateo.'}
        if not confirmado:
            return {'ok': False, 'confirmacion_requerida': True,
                    'respuesta':
                    '¿Descargo e instalo God\'s Eye View oficial '
                    f'de {AUTOR} (MIT) en tu PC, Mateo? Es código '
                    'de terceros: lo fijo a un commit, verifico '
                    'su hash, lo escaneo y corre solo en tu PC '
                    '(127.0.0.1), sin tus claves.'}
        node = shutil.which('node')
        npm = shutil.which('npm')
        if not node or not npm:
            return {'ok': False, 'respuesta':
                    'Falta Node.js en tu PC, Mateo: el globo lo '
                    'necesita. Instálalo gratis de nodejs.org '
                    '(versión LTS) y dime «abre el ojo del '
                    'mundo» otra vez.'}
        self.fase = 'instalando'
        try:
            datos = self._descargar_zip()
            sha = hashlib.sha256(datos).hexdigest()
            previo = self._leer_manifiesto().get('sha256_zip')
            if self.hash_esperado and sha != self.hash_esperado:
                raise ValueError('El hash no coincide con el '
                                 'esperado; no instalo nada.')
            if previo and sha != previo:
                raise ValueError('El hash cambió respecto a la '
                                 'descarga anterior; no instalo '
                                 'nada sin que lo revises.')
            # [1.7.47] Sin hash confiable de fábrica ni previo, la
            # primera descarga NO se instala a ciegas: se enseña el
            # SHA-256 y Mateo lo confirma explícitamente; ese hash
            # confirmado queda como ancla y se exige en adelante.
            if not self.hash_esperado and not previo:
                if getattr(self, '_hash_confirmado', '') != sha:
                    self._hash_pendiente = sha
                    self.fase = 'esperando_hash'
                    return {'ok': False,
                            'confirmacion_hash_requerida': True,
                            'sha256_zip': sha,
                            'respuesta':
                            'Descargué el ZIP oficial fijado, '
                            'Mateo, pero aún no lo instalo. Su '
                            f'SHA-256 es {sha}. No hay un hash '
                            'confiable de fábrica contra el que '
                            'compararlo: si aceptas ESTE hash '
                            'como ancla, dime «sí» otra vez y lo '
                            'instalo verificándolo; si no, dime '
                            'no y no toco nada.'}
            # [1.7.47] Instalación atómica: todo en carpeta
            # temporal; la anterior solo se reemplaza al final,
            # ya verificado. Si algo falla, la vieja queda intacta.
            temporal = self.carpeta / 'codigo.tmp'
            if temporal.exists():
                shutil.rmtree(temporal)
            extraccion = extraer_seguro(datos, temporal)
            escaneo = escanear_codigo(temporal)
            # Dependencias sin scripts de instalación de terceros.
            self._ejecutar(
                [npm, 'ci', '--ignore-scripts', '--no-audit',
                 '--no-fund'],
                cwd=str(temporal), env=entorno_seguro(0),
                timeout=1200, check=True,
                stdout=-3, stderr=-3)
            scripts = escaneo.get('scripts') or []
            if 'build' in scripts:
                self._ejecutar(
                    [npm, 'run', 'build'], cwd=str(temporal),
                    env=entorno_seguro(0), timeout=1200,
                    check=True, stdout=-3, stderr=-3)
            # Reemplazo atómico al final (rename en el mismo disco).
            respaldo = self.carpeta / 'codigo.anterior'
            if respaldo.exists():
                shutil.rmtree(respaldo)
            if self.codigo.exists():
                self.codigo.rename(respaldo)
            try:
                temporal.rename(self.codigo)
            except Exception:
                if respaldo.exists() and not self.codigo.exists():
                    respaldo.rename(self.codigo)
                raise
            if respaldo.exists():
                shutil.rmtree(respaldo, ignore_errors=True)
            self.carpeta.mkdir(parents=True, exist_ok=True)
            manifiesto = {
                'repo': REPO, 'autor': AUTOR, 'licencia': LICENCIA,
                'commit': COMMIT_FIJADO, 'sha256_zip': sha,
                'bytes_zip': len(datos),
                'extraccion': extraccion, 'escaneo': escaneo,
                'instalado_en': time.strftime('%Y-%m-%d %H:%M:%S')}
            self.manifiesto.write_text(
                json.dumps(manifiesto, ensure_ascii=False,
                           indent=1), encoding='utf-8')
            self.fase = 'listo'
            self.mensaje = ''
            return {'ok': True, 'sha256_zip': sha,
                    'escaneo': escaneo,
                    'respuesta':
                    'God\'s Eye View oficial instalado, Mateo. '
                    f'Hash verificado {sha[:12]}…, '
                    f"{extraccion['archivos']} archivos, "
                    f"{len(extraccion['cuarentena'])} en "
                    'cuarentena y cero scripts de instalación '
                    'ejecutados.'}
        except Exception as error:
            temporal = self.carpeta / 'codigo.tmp'
            if temporal.exists():
                shutil.rmtree(temporal, ignore_errors=True)
            self.fase = 'error'
            self.mensaje = str(error)[:300]
            return {'ok': False, 'respuesta':
                    'No pude instalar el globo, Mateo: '
                    f'{self.mensaje}'}

    def confirmar_hash_pendiente(self):
        """Mateo aceptó el SHA-256 enseñado como ancla."""
        pendiente = getattr(self, '_hash_pendiente', '')
        if pendiente:
            self._hash_confirmado = pendiente
            self._hash_pendiente = ''
        return bool(pendiente)

    # -- arranque ---------------------------------------------------
    def _puerto_libre(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            return s.getsockname()[1]

    def _script_arranque(self):
        try:
            datos = json.loads((self.codigo / 'package.json')
                               .read_text(encoding='utf-8',
                                          errors='replace'))
            scripts = datos.get('scripts') or {}
        except Exception:
            scripts = {}
        for nombre in ('preview', 'start', 'dev'):
            if nombre in scripts:
                return nombre
        return None

    def arrancar(self):
        if not self.activo:
            return {'ok': False, 'respuesta':
                    'El ojo del mundo oficial está apagado en '
                    'Ajustes, Mateo.'}
        if self.proceso is not None \
                and self.proceso.poll() is None:
            return {'ok': True, 'url': self.url(),
                    'respuesta': 'El globo ya está abierto, Mateo.'}
        if not self.instalado():
            return {'ok': False, 'necesita_instalar': True,
                    'respuesta': 'El globo aún no está instalado, '
                                 'Mateo.'}
        npm = shutil.which('npm')
        script = self._script_arranque()
        if not npm or not script:
            return {'ok': False, 'respuesta':
                    'No encontré cómo arrancar el globo (falta '
                    'Node.js/npm o script de arranque), Mateo.'}
        self.puerto = self._puerto_libre()
        self.proceso = self._lanzar(
            [npm, 'run', script, '--', '--host', '127.0.0.1',
             '--port', str(self.puerto)],
            cwd=str(self.codigo),
            env=entorno_seguro(self.puerto),
            stdout=-3, stderr=-3)
        # Espera breve a que responda en localhost.
        limite = time.monotonic() + 30
        while time.monotonic() < limite:
            if self.proceso.poll() is not None:
                break
            try:
                with socket.create_connection(
                        ('127.0.0.1', self.puerto), timeout=1):
                    self.fase = 'listo'
                    return {'ok': True, 'url': self.url(),
                            'respuesta':
                            'Ojo del mundo abierto, Mateo: globo '
                            'vista satélite con vuelos, satélites, '
                            'radio y terremotos en vivo.'}
            except OSError:
                time.sleep(0.5)
        return {'ok': False, 'respuesta':
                'El globo no respondió en tu PC, Mateo. Puede '
                'que siga cargando; dime «abre el ojo del '
                'mundo» en un momento.'}

    def detener(self):
        if self.proceso is not None:
            try:
                self.proceso.terminate()
            except Exception:
                pass
            self.proceso = None
        self.fase = 'apagado'
        return {'ok': True, 'respuesta': 'Globo cerrado, Mateo.'}

    def url(self):
        if not self.puerto or self.proceso is None \
                or self.proceso.poll() is not None:
            return None
        return url_con_destino(
            f'http://127.0.0.1:{self.puerto}/', self.destino)

    def volar_a(self, destino):
        self.destino = destino
        return {'ok': True, 'url': self.url(),
                'destino': destino,
                'respuesta':
                f"Te llevo a {destino['nombre']}, Mateo "
                f"({destino['lat']:.4f}, {destino['lon']:.4f}). "
                'Si el globo no vuela solo, busca ese nombre '
                'en su buscador.'}

    def estado(self):
        manifiesto = self._leer_manifiesto()
        return {
            'activo': self.activo,
            'internet_permitido': self.internet_permitido,
            'instalado': self.instalado(),
            'corriendo': bool(self.proceso is not None
                              and self.proceso.poll() is None),
            'fase': self.fase, 'mensaje': self.mensaje,
            'url': self.url(), 'destino': self.destino,
            'repo': REPO, 'autor': AUTOR, 'licencia': LICENCIA,
            'commit': COMMIT_FIJADO,
            'sha256_zip': manifiesto.get('sha256_zip'),
            'atribucion': (f"God's Eye View de {AUTOR} "
                           f'({LICENCIA}) — {URL_REPO}'),
        }
