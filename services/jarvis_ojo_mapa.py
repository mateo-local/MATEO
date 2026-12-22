"""Mapa HUD + «el ojo que todo lo ve» (1.7.42).

Todo local y opt-in, como el resto de Jarvis:

· Mapa: esquemático OFFLINE de Aguascalientes dibujado en el HUD
  (SVG, sin red). Los tiles reales de OpenStreetMap solo se piden
  si Mateo activa expresamente `jarvis_mapa_tiles`; por defecto
  cero red. Los lugares son referencias públicas conocidas, no la
  ubicación en vivo de Mateo: Jarvis no sabe dónde está y no finge
  saberlo.
· Ojo: visión de pantalla (la de siempre, `jarvis_ojos`) + webcam
  SOLO si Mateo activa `jarvis_ojo_camara` y confirma por el canal
  de origen. Indicador visible permanente mientras la cámara esté
  encendida, detección local de presencia/personas con detector
  inyectado, alertas con enfriamiento, y NUNCA se graba ni se
  guarda ningún fotograma: el análisis es en memoria y se descarta.
· MCP: servidor Model Context Protocol local opt-in, solo
  loopback/LAN privada con token, herramientas de solo lectura
  (estado, mapa, hora). Ninguna herramienta de control de PC.
· Satélites: micrófono remoto en la LAN opt-in con código de
  emparejamiento de un solo uso; solo IPs privadas, mensajes de
  texto ya transcritos por el satélite, sin audio guardado.
· WhatsApp como control remoto NO se implementa: exigiría una
  cuenta/servicio externo. El compañero iPhone LAN ya existe.
"""
from __future__ import annotations

import ipaddress
import importlib.util
import json
import math
import re
import secrets
import threading
import time
import urllib.request

from services.jarvis import detectar_activacion, normalizar

# --------------------------------------------------------------- mapa
CENTRO_AGS = {'nombre': 'Aguascalientes', 'lat': 21.8853,
              'lon': -102.2916}
# Referencias públicas aproximadas (no ubicación de Mateo).
LUGARES_AGS = (
    {'nombre': 'Centro / Plaza Patria', 'lat': 21.8819,
     'lon': -102.2947, 'tipo': 'centro'},
    {'nombre': 'Jesús María', 'lat': 21.9620, 'lon': -102.3436,
     'tipo': 'municipio'},
    {'nombre': 'San Francisco de los Romo', 'lat': 22.0722,
     'lon': -102.2722, 'tipo': 'municipio'},
    {'nombre': 'Pabellón de Arteaga', 'lat': 22.1494,
     'lon': -102.2764, 'tipo': 'municipio'},
    {'nombre': 'Calvillo', 'lat': 21.8469, 'lon': -102.7186,
     'tipo': 'municipio'},
    {'nombre': 'Aeropuerto AGU', 'lat': 21.7056, 'lon': -102.3178,
     'tipo': 'aeropuerto'},
    {'nombre': 'Parque Rodolfo Landeros', 'lat': 21.8836,
     'lon': -102.2669, 'tipo': 'parque'},
    {'nombre': 'Isla San Marcos', 'lat': 21.8625, 'lon': -102.3242,
     'tipo': 'parque'},
)


def proyectar(lat, lon, centro=None, escala=2600.0):
    """Proyección equirectangular simple a 0-1000 para el HUD."""
    c = centro or CENTRO_AGS
    x = 500 + (float(lon) - c['lon']) * escala * math.cos(
        math.radians(c['lat']))
    y = 500 - (float(lat) - c['lat']) * escala
    return {'x': round(max(0.0, min(1000.0, x)), 1),
            'y': round(max(0.0, min(1000.0, y)), 1)}


def distancia_km(a, b):
    r = 6371.0
    p1, p2 = math.radians(a['lat']), math.radians(b['lat'])
    dp = math.radians(b['lat'] - a['lat'])
    dl = math.radians(b['lon'] - a['lon'])
    h = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return round(2 * r * math.asin(math.sqrt(h)), 1)


def estado_mapa(tiles_permitidos=False, destino=None):
    lugares = []
    for lugar in LUGARES_AGS:
        item = dict(lugar)
        item.update(proyectar(lugar['lat'], lugar['lon']))
        item['distancia_km'] = distancia_km(CENTRO_AGS, lugar)
        lugares.append(item)
    return {
        'centro': dict(CENTRO_AGS, **proyectar(
            CENTRO_AGS['lat'], CENTRO_AGS['lon'])),
        'lugares': lugares,
        'destino': destino,
        'modo': 'tiles' if tiles_permitidos else 'offline',
        'tiles_url': ('https://tile.openstreetmap.org/{z}/{x}/{y}.png'
                      if tiles_permitidos else None),
        'tiles': tiles_osm() if tiles_permitidos else [],
        'tiles_atribucion': '© OpenStreetMap contributors',
        'nota': ('Mapa esquemático offline; no es tu ubicación en '
                 'vivo.' if not tiles_permitidos else
                 'Tiles de OpenStreetMap con tu permiso.'),
    }


def tiles_osm(centro=None, zoom=12, radio=1):
    """Tiles slippy-map reales alrededor del centro (solo se piden
    si Mateo dio permiso; aquí solo se calculan las URLs)."""
    c = centro or CENTRO_AGS
    n = 2 ** zoom
    xt = int((c['lon'] + 180.0) / 360.0 * n)
    lat_rad = math.radians(c['lat'])
    yt = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi)
             / 2.0 * n)
    salida = []
    for dy in range(-radio, radio + 1):
        for dx in range(-radio, radio + 1):
            salida.append({
                'url': (f'https://tile.openstreetmap.org/{zoom}/'
                        f'{xt + dx}/{yt + dy}.png'),
                'col': dx + radio, 'fila': dy + radio,
                'columnas': radio * 2 + 1})
    return salida


def buscar_lugar(texto):
    buscado = normalizar(texto or '')
    for lugar in LUGARES_AGS:
        if normalizar(lugar['nombre']).split(' /')[0] in buscado \
                or buscado in normalizar(lugar['nombre']):
            return lugar
    return None


def _contar_sin_solapar(cajas, umbral_iou=0.35):
    """Cuenta cajas fusionando las que se solapan (NMS simple)."""
    ordenadas = sorted(cajas, key=lambda c: c[2] * c[3],
                       reverse=True)
    quedan = []
    for caja in ordenadas:
        x, y, w, h = [float(v) for v in caja]
        if w <= 0 or h <= 0:
            continue
        duplicada = False
        for (qx, qy, qw, qh) in quedan:
            ix = max(0.0, min(x + w, qx + qw) - max(x, qx))
            iy = max(0.0, min(y + h, qy + qh) - max(y, qy))
            inter = ix * iy
            union = w * h + qw * qh - inter
            if union > 0 and inter / union > umbral_iou:
                duplicada = True
                break
        if not duplicada:
            quedan.append((x, y, w, h))
    return len(quedan)


# ---------------------------------------------------------------- ojo
class OjoQueTodoLoVe:
    """Webcam opt-in con indicador, sin grabación jamás."""

    def __init__(self, detector=None, reloj=time.monotonic,
                 enfriamiento=120.0, camara_factory=None,
                 importador=None):
        self._detector = detector
        self._reloj = reloj
        self._enfriamiento = float(enfriamiento)
        self._camara_factory = camara_factory
        self._importador = importador
        self._camara = None
        self.activo = False
        self.motivo = 'Ojo apagado.'
        self.ultima_deteccion = None
        self._ultima_alerta = None
        self.alertas = []
        self.detector_nombre = ('inyectado' if detector
                                else 'sin detector')

    @property
    def camara_real(self):
        return self._camara is not None

    def _cv2(self):
        if self._importador is not None:
            return self._importador('cv2')
        import importlib
        return importlib.import_module('cv2')

    def disponible(self):
        if self._detector is not None or self._camara_factory:
            return True
        try:
            return importlib.util.find_spec('cv2') is not None
        except (ImportError, ValueError):
            return False

    def _detector_haar(self, cv2):
        ruta = (cv2.data.haarcascades
                + 'haarcascade_frontalface_default.xml')
        cascada = cv2.CascadeClassifier(ruta)
        if cascada.empty():
            raise RuntimeError('clasificador no disponible')
        def detectar(frame):
            gris = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            caras = cascada.detectMultiScale(gris, 1.1, 5)
            return len(caras)
        return detectar

    def _detector_personas(self, cv2):
        """[1.7.47] Detector de personas mejor que Haar solo.

        HOG + SVM de peatones que trae OpenCV (cuerpo completo,
        cualquier orientación, no solo cara frontal) combinado
        con Haar de caras como respaldo para quien está sentado
        frente a la cámara. Modelo 100% local, sin descarga y
        sin grabar: el fotograma vive en memoria y se descarta.
        Las cajas que se solapan cuentan una sola vez."""
        hog = cv2.HOGDescriptor()
        hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
        haar = None
        try:
            ruta = (cv2.data.haarcascades
                    + 'haarcascade_frontalface_default.xml')
            cascada = cv2.CascadeClassifier(ruta)
            if not cascada.empty():
                haar = cascada
        except Exception:
            haar = None
        self.detector_nombre = ('HOG cuerpo completo + Haar caras'
                                if haar is not None
                                else 'HOG cuerpo completo')
        def detectar(frame):
            cajas = []
            try:
                # Redimensiona para que sea ligero en CPU.
                alto, ancho = frame.shape[:2]
                escala = 640.0 / max(ancho, 1)
                if escala < 1.0:
                    chico = cv2.resize(
                        frame, (640, max(1, int(alto * escala))))
                else:
                    chico, escala = frame, 1.0
                rects, pesos = hog.detectMultiScale(
                    chico, winStride=(8, 8), padding=(8, 8),
                    scale=1.05)
                for (x, y, w, h), peso in zip(rects, pesos):
                    if float(peso) < 0.35:
                        continue
                    cajas.append((x / escala, y / escala,
                                  w / escala, h / escala))
            except Exception:
                pass
            if haar is not None:
                try:
                    gris = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    for (x, y, w, h) in haar.detectMultiScale(
                            gris, 1.1, 5):
                        # Cara -> caja de persona aproximada.
                        cajas.append((x - w * 0.6, y - h * 0.4,
                                      w * 2.2, h * 4.5))
                except Exception:
                    pass
            return _contar_sin_solapar(cajas)
        return detectar

    def encender(self, confirmado=False):
        if not confirmado:
            return {'ok': False, 'confirmacion_requerida': True,
                    'respuesta': '¿Enciendo la cámara del ojo, '
                                 'Mateo? Se verá el indicador y '
                                 'nunca grabo nada.'}
        # [1.7.46] Cámara REAL o nada: sin OpenCV/cámara no se
        # finge «cámara activa» (hallazgo P2 de la auditoría).
        if self._camara_factory is not None or \
                self._detector is None:
            try:
                cv2 = None
                if self._camara_factory is not None:
                    camara = self._camara_factory()
                else:
                    cv2 = self._cv2()
                    camara = cv2.VideoCapture(0)
                if camara is None or not camara.isOpened():
                    raise RuntimeError('la cámara no respondió')
                if self._detector is None:
                    try:
                        self._detector = \
                            self._detector_personas(cv2)
                    except Exception:
                        self._detector = self._detector_haar(cv2)
                        self.detector_nombre = 'Haar caras'
                self._camara = camara
            except Exception as exc:
                self.activo = False
                self._camara = None
                self.motivo = (
                    'No pude abrir la webcam de verdad '
                    f'({type(exc).__name__}): falta OpenCV '
                    '(librerías de gestos en Ajustes) o la '
                    'cámara está en uso. No finjo que veo.')
                return {'ok': False, 'respuesta': self.motivo}
        self.activo = True
        self.motivo = ('Cámara real abierta, indicador visible, '
                       'cero grabación.' if self.camara_real
                       else 'Detector de prueba sin cámara.')
        return {'ok': True, 'camara_real': self.camara_real,
                'respuesta': 'Ojo encendido, Mateo. Indicador '
                             'visible y cero grabación.'}

    def apagar(self):
        self.activo = False
        if self._camara is not None:
            try:
                self._camara.release()
            except Exception:
                pass
            self._camara = None
        self.motivo = 'Ojo apagado.'
        return {'ok': True, 'respuesta': 'Ojo apagado, Mateo.'}

    def analizar(self, fotograma=None):
        """Analiza EN MEMORIA y descarta; nunca guarda el frame."""
        if not self.activo:
            return {'ok': False, 'personas': None,
                    'respuesta': 'El ojo está apagado, Mateo.'}
        if self._detector is None:
            return {'ok': False, 'personas': None,
                    'respuesta': 'No hay detector de personas '
                                 'disponible en esta PC, Mateo. '
                                 'No invento lo que veo.'}
        if fotograma is None and self._camara is not None:
            ok_frame, fotograma = self._camara.read()
            if not ok_frame or fotograma is None:
                return {'ok': False, 'personas': None,
                        'respuesta': 'La cámara no dio imagen, '
                                     'Mateo. No invento.'}
        try:
            personas = int(self._detector(fotograma))
        except Exception:
            return {'ok': False, 'personas': None,
                    'respuesta': 'El detector falló, Mateo.'}
        finally:
            fotograma = None  # se descarta, jamás a disco
        self.ultima_deteccion = {'personas': personas,
                                 'cuando': self._reloj()}
        alerta = None
        ahora = self._reloj()
        if personas > 0 and (self._ultima_alerta is None
                             or ahora - self._ultima_alerta
                             >= self._enfriamiento):
            self._ultima_alerta = ahora
            alerta = (f'Ojo: {personas} persona(s) frente a la '
                      'cámara.')
            self.alertas = (self.alertas + [alerta])[-10:]
        return {'ok': True, 'personas': personas, 'alerta': alerta,
                'respuesta': (f'Veo {personas} persona(s), Mateo.'
                              if personas else
                              'No veo a nadie, Mateo.')}

    def estado(self):
        return {'activo': self.activo,
                'camara_real': self.camara_real,
                'disponible': self.disponible(),
                'motivo': self.motivo,
                # El indicador «cámara activa» SOLO con cámara real.
                'indicador_visible': bool(self.activo
                                          and self.camara_real),
                'grabando': False,
                'detector': self.detector_nombre,
                'ultima_deteccion': self.ultima_deteccion,
                'alertas': list(self.alertas)}


# ---------------------------------------------------------------- MCP
HERRAMIENTAS_MCP = (
    {'name': 'mateo_estado',
     'description': 'Estado local de Jarvis (solo lectura).',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'mateo_mapa_aguascalientes',
     'description': 'Lugares de referencia de Aguascalientes.',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'mateo_hora',
     'description': 'Hora local de la PC.',
     'inputSchema': {'type': 'object', 'properties': {}}},
)


def es_ip_privada_o_loopback(ip):
    try:
        direccion = ipaddress.ip_address(str(ip))
    except ValueError:
        return False
    return direccion.is_private or direccion.is_loopback


class ServidorMCP:
    """JSON-RPC MCP de solo lectura, opt-in y con token."""

    def __init__(self, activo=False, token=None, ojo=None):
        self.activo = bool(activo)
        self._token = token or secrets.token_hex(16)
        self._ojo = ojo

    @property
    def token(self):
        return self._token

    def manejar(self, mensaje, ip='127.0.0.1', token=None):
        if not self.activo:
            return self._error(mensaje, -32000,
                               'MCP apagado en Ajustes.')
        if not es_ip_privada_o_loopback(ip):
            return self._error(mensaje, -32000,
                               'Solo red local.')
        if not token or not secrets.compare_digest(
                str(token), self._token):
            return self._error(mensaje, -32000, 'Token inválido.')
        metodo = (mensaje or {}).get('method')
        if metodo == 'tools/list':
            return self._ok(mensaje,
                            {'tools': list(HERRAMIENTAS_MCP)})
        if metodo == 'tools/call':
            nombre = ((mensaje.get('params') or {}).get('name'))
            if nombre == 'mateo_mapa_aguascalientes':
                datos = estado_mapa()
            elif nombre == 'mateo_hora':
                datos = {'hora': time.strftime('%H:%M:%S')}
            elif nombre == 'mateo_estado':
                datos = {'ojo': self._ojo.estado()
                         if self._ojo else {'activo': False}}
            else:
                return self._error(mensaje, -32602,
                                   'Herramienta desconocida.')
            return self._ok(mensaje, {'content': [{
                'type': 'text', 'text': str(datos)}],
                'datos': datos})
        return self._error(mensaje, -32601, 'Método no soportado.')

    @staticmethod
    def _ok(mensaje, resultado):
        return {'jsonrpc': '2.0', 'id': (mensaje or {}).get('id'),
                'result': resultado}

    @staticmethod
    def _error(mensaje, codigo, texto):
        return {'jsonrpc': '2.0', 'id': (mensaje or {}).get('id'),
                'error': {'code': codigo, 'message': texto}}


# ----------------------------------------------------------- satélites
class SatelitesLAN:
    """Micrófonos remotos LAN con emparejamiento de un solo uso."""

    def __init__(self, activo=False, reloj=time.monotonic):
        self.activo = bool(activo)
        self._reloj = reloj
        self._codigo = None
        self._codigo_vence = 0.0
        self.satelites = {}
        self.mensajes = []
        self._intentos = {}  # ip -> [instantes] anti fuerza bruta

    def generar_codigo(self):
        if not self.activo:
            return None
        self._codigo = f'{secrets.randbelow(1000000):06d}'
        self._codigo_vence = self._reloj() + 300
        return self._codigo

    def emparejar(self, nombre, ip, codigo):
        ahora = self._reloj()
        recientes = [t for t in self._intentos.get(str(ip), [])
                     if ahora - t < 300]
        if len(recientes) >= 8:
            self._intentos[str(ip)] = recientes
            return {'ok': False,
                    'respuesta': 'Demasiados intentos; espera '
                                 '5 minutos, Mateo.'}
        recientes.append(ahora)
        self._intentos[str(ip)] = recientes
        if not self.activo or not es_ip_privada_o_loopback(ip):
            return {'ok': False,
                    'respuesta': 'Satélites apagados o IP no local.'}
        if not self._codigo or self._reloj() > self._codigo_vence \
                or not secrets.compare_digest(
                    str(codigo), self._codigo):
            return {'ok': False, 'respuesta': 'Código inválido.'}
        self._codigo = None  # un solo uso
        token = secrets.token_hex(16)
        self.satelites[token] = {'nombre': str(nombre)[:40],
                                 'ip': str(ip),
                                 'ultimo': self._reloj()}
        return {'ok': True, 'token': token,
                'respuesta': 'Satélite emparejado, Mateo.'}

    def recibir_texto(self, token, ip, texto):
        satelite = self.satelites.get(str(token or ''))
        if not self.activo or satelite is None \
                or satelite['ip'] != str(ip):
            return {'ok': False, 'respuesta': 'Satélite no válido.'}
        limpio = str(texto or '').strip()[:500]
        if not limpio:
            return {'ok': False, 'respuesta': 'Texto vacío.'}
        satelite['ultimo'] = self._reloj()
        self.mensajes = (self.mensajes + [{
            'satelite': satelite['nombre'], 'texto': limpio}])[-20:]
        return {'ok': True, 'texto': limpio}

    def estado(self):
        return {'activo': self.activo,
                'satelites': [{'nombre': s['nombre']}
                              for s in self.satelites.values()],
                'mensajes': list(self.mensajes)}


# ------------------------------------------------------------- órdenes
def detectar_orden_ojo_mapa(texto):
    """Frases completas y conservadoras; ante la duda None."""
    _activado, resto = detectar_activacion(str(texto or ''))
    limpio = normalizar(resto).strip(' ¿?¡!.,')
    if limpio in ('muestrame el mapa', 'abre el mapa',
                  'ensename el mapa', 'mapa de aguascalientes',
                  'muestra el mapa'):
        return {'tipo': 'mapa'}
    m = re.match(r'^(?:donde esta|donde queda) (.+)$', limpio)
    if m and buscar_lugar(m.group(1)):
        return {'tipo': 'mapa_lugar', 'lugar': m.group(1)}
    if limpio in ('enciende el ojo', 'activa el ojo',
                  'ojo que todo lo ve', 'enciende la camara'):
        return {'tipo': 'ojo_encender'}
    if limpio in ('apaga el ojo', 'desactiva el ojo',
                  'apaga la camara'):
        return {'tipo': 'ojo_apagar'}
    if limpio in ('que ves por la camara', 'hay alguien ahi',
                  'hay alguien frente a la camara'):
        return {'tipo': 'ojo_mirar'}
    return None


# ------------------------------------------- ojo del mundo (1.7.42)
# Inspirado en el concepto público «God's Eye View»
# (github.com/bilawalsidhu/gods-eye-view, licencia MIT): globo con
# capas públicas en vivo. No se copia código ni marca; las capas se
# piden a fuentes públicas sin clave SOLO con opt-in + permiso de
# internet, con atribución. Sin permiso: globo offline esquemático.
FUENTES_MUNDO = {
    'terremotos': {
        'url': ('https://earthquake.usgs.gov/earthquakes/feed/'
                'v1.0/summary/2.5_day.geojson'),
        'atribucion': 'USGS Earthquake Hazards Program'},
    'vuelos': {
        'url': 'https://opensky-network.org/api/states/all',
        'atribucion': 'OpenSky Network'},
    'satelites': {
        'url': ('https://celestrak.org/NORAD/elements/gp.php'
                '?GROUP=stations&FORMAT=tle'),
        'atribucion': 'CelesTrak'},
    'radio': {
        'url': ('https://de1.api.radio-browser.info/json/'
                'stations/topvote/50'),
        'atribucion': 'Radio Browser'},
}
CAPAS_MUNDO = tuple(FUENTES_MUNDO)


def parsear_terremotos(datos, limite=50):
    salida = []
    for f in (datos or {}).get('features', [])[:limite]:
        coords = (f.get('geometry') or {}).get('coordinates') or []
        props = f.get('properties') or {}
        if len(coords) >= 2:
            salida.append({'lon': coords[0], 'lat': coords[1],
                           'magnitud': props.get('mag'),
                           'lugar': props.get('place')})
    return salida


def parsear_vuelos(datos, limite=200):
    salida = []
    for s in (datos or {}).get('states') or []:
        if len(s) > 6 and s[5] is not None and s[6] is not None:
            salida.append({'indicativo': str(s[1] or '').strip(),
                           'lon': s[5], 'lat': s[6],
                           'altitud_m': s[7] if len(s) > 7 else None})
            if len(salida) >= limite:
                break
    return salida


def parsear_radio(datos, limite=50):
    salida = []
    for e in (datos or [])[:limite]:
        try:
            lat, lon = float(e['geo_lat']), float(e['geo_long'])
        except (KeyError, TypeError, ValueError):
            continue
        salida.append({'nombre': e.get('name'), 'lat': lat,
                       'lon': lon, 'pais': e.get('country')})
    return salida


def parsear_satelites_tle(texto, limite=50):
    lineas = [l.strip() for l in str(texto or '').splitlines()
              if l.strip()]
    return [{'nombre': lineas[i]}
            for i in range(0, min(len(lineas), limite * 3), 3)]


class OjoDelMundo:
    """Capas públicas en vivo, opt-in con permiso de internet."""

    def __init__(self, activo=False, internet_permitido=False,
                 descargar=None, reloj=time.monotonic,
                 ttl=300.0):
        self.activo = bool(activo)
        self.internet_permitido = bool(internet_permitido)
        self._descargar = descargar or _descargar_publico
        self._reloj = reloj
        self._ttl = float(ttl)
        self._cache = {}

    def capa(self, nombre):
        if nombre not in FUENTES_MUNDO:
            return {'ok': False, 'respuesta': 'Capa desconocida.'}
        if not self.activo:
            return {'ok': False, 'puntos': [],
                    'respuesta': 'El ojo del mundo está apagado '
                                 'en Ajustes, Mateo.'}
        if not self.internet_permitido:
            return {'ok': False, 'puntos': [],
                    'respuesta': 'Sin tu permiso de internet no '
                                 'pido capas en vivo, Mateo. El '
                                 'globo offline sí funciona.'}
        ahora = self._reloj()
        cache = self._cache.get(nombre)
        if cache and ahora - cache[0] < self._ttl:
            return cache[1]
        if self._descargar is None:
            return {'ok': False, 'puntos': [],
                    'respuesta': 'No hay descargador disponible.'}
        try:
            crudo = self._descargar(FUENTES_MUNDO[nombre]['url'])
        except Exception:
            return {'ok': False, 'puntos': [],
                    'respuesta': f'No pude pedir la capa '
                                 f'{nombre} ahora, Mateo.'}
        if nombre == 'terremotos':
            puntos = parsear_terremotos(crudo)
        elif nombre == 'vuelos':
            puntos = parsear_vuelos(crudo)
        elif nombre == 'radio':
            puntos = parsear_radio(crudo)
        else:
            puntos = parsear_satelites_tle(crudo)
        for p in puntos:
            if p.get('lat') is not None and p.get('lon') is not None:
                p['x'] = round((float(p['lon']) + 180.0) / 360.0
                               * 1000, 1)
                p['y'] = round((90.0 - float(p['lat'])) / 180.0
                               * 500, 1)
        resultado = {'ok': True, 'capa': nombre, 'puntos': puntos,
                     'estado': 'disponible',
                     'atribucion':
                         FUENTES_MUNDO[nombre]['atribucion']}
        self._cache[nombre] = (ahora, resultado)
        return resultado

    def estado_capas(self):
        """Estado por capa sin red: lo que hay en caché o el
        motivo honesto (apagada / sin permiso / sin pedir aún)."""
        salida = {}
        for nombre in CAPAS_MUNDO:
            cache = self._cache.get(nombre)
            if not self.activo:
                salida[nombre] = {'estado': 'apagada', 'puntos': []}
            elif not self.internet_permitido:
                salida[nombre] = {'estado': 'sin_permiso',
                                  'puntos': []}
            elif cache:
                salida[nombre] = dict(cache[1])
            else:
                salida[nombre] = {'estado': 'sin_pedir',
                                  'puntos': []}
        return salida

    def refrescar(self):
        """Pide todas las capas (hilo de fondo en webstudio)."""
        if not (self.activo and self.internet_permitido):
            return self.estado_capas()
        for nombre in CAPAS_MUNDO:
            self.capa(nombre)
        return self.estado_capas()

    def estado(self):
        return {'activo': self.activo,
                'internet_permitido': self.internet_permitido,
                'capas': list(CAPAS_MUNDO),
                'capas_datos': self.estado_capas(),
                'atribuciones': {k: v['atribucion']
                                 for k, v in FUENTES_MUNDO.items()},
                'inspiracion': ('Concepto tipo God\'s Eye View '
                                '(MIT); sin código ni marca '
                                'copiados.')}


def _descargar_publico(url):
    """Descarga real de una fuente pública sin clave (1.7.46).
    Solo https de las fuentes conocidas; tope de tamaño."""
    permitidas = {v['url'] for v in FUENTES_MUNDO.values()}
    if url not in permitidas:
        raise ValueError('fuente no permitida')
    peticion = urllib.request.Request(url, headers={
        'User-Agent': 'MATEO-Jarvis/1.7.47 (uso personal)'})
    with urllib.request.urlopen(peticion, timeout=20) as r:
        datos = r.read(8 * 1024 * 1024)
    texto = datos.decode('utf-8', errors='replace')
    try:
        return json.loads(texto)
    except ValueError:
        return texto



# --------------------------------------- cliente satélite (1.7.47)
# Página LAN que se abre en el celular/tablet de otro cuarto: se
# empareja con el código de un solo uso del HUD y manda a Jarvis
# el texto de tu voz (reconocimiento del propio navegador) o
# texto escrito. No se guarda audio; el token vive solo en la
# sesión de esa pestaña. Solo IPs privadas, como todo satélite.
PAGINA_SATELITE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MATEO · Satélite</title>
<style>
body{background:#04121c;color:#dff6ff;font-family:system-ui,sans-serif;
margin:0;padding:24px;text-align:center}
h1{letter-spacing:.25em;font-size:20px;color:#7ee2ff}
input,button{font-size:18px;padding:14px;border-radius:12px;border:1px solid #1d5b73;
background:#072233;color:#dff6ff;width:100%;box-sizing:border-box;margin:8px 0}
button{background:#0e4d66;font-weight:700}
#hablar{background:#b8860b;color:#111;border:none;font-size:22px;padding:22px}
#estado{min-height:28px;color:#f5c542}
.oculto{display:none}
</style></head><body>
<h1>MATEO · SATÉLITE</h1>
<p>Micrófono de otro cuarto pa' Jarvis. No se guarda audio.</p>
<div id="emparejar">
<input id="nombre" placeholder="Nombre del cuarto (ej. Sala)" maxlength="40">
<input id="codigo" placeholder="Código de 6 dígitos del HUD" inputmode="numeric" maxlength="6">
<button id="btnEmparejar">Emparejar</button>
</div>
<div id="control" class="oculto">
<button id="hablar">🎙 Hablarle a Jarvis</button>
<input id="texto" placeholder="…o escribe: MATEO, ¿qué hora es?" maxlength="500">
<button id="btnEnviar">Enviar texto</button>
</div>
<p id="estado" role="status"></p>
<script>
const $=id=>document.getElementById(id);
let token=sessionStorage.getItem('mateo_satelite_token')||'';
function estado(t){$('estado').textContent=t}
function mostrar(){ $('emparejar').classList.toggle('oculto',!!token);
  $('control').classList.toggle('oculto',!token);
  if(token)estado('Emparejado. Dile MATEO y tu orden.'); }
async function post(ruta,datos){
  const r=await fetch(ruta,{method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify(datos)});
  return r.json(); }
$('btnEmparejar').onclick=async()=>{
  const r=await post('/satelite/emparejar',
    {nombre:$('nombre').value||'satélite',codigo:$('codigo').value.trim()});
  if(r.ok){token=r.token;sessionStorage.setItem('mateo_satelite_token',token);mostrar();}
  else estado(r.respuesta||'No se pudo emparejar.'); };
async function enviar(texto){
  if(!texto.trim())return;
  const r=await post('/satelite/texto',{token,texto});
  estado(r.ok?'Enviado a Jarvis: '+texto:(r.respuesta||'Error'));
  if(!r.ok){token='';sessionStorage.removeItem('mateo_satelite_token');mostrar();} }
$('btnEnviar').onclick=()=>enviar($('texto').value);
$('hablar').onclick=()=>{
  const SR=window.SpeechRecognition||window.webkitSpeechRecognition;
  if(!SR){estado('Este navegador no reconoce voz; escribe el texto.');return;}
  const rec=new SR(); rec.lang='es-MX'; rec.interimResults=false;
  estado('Escuchando… di MATEO y tu orden.');
  rec.onresult=e=>enviar(e.results[0][0].transcript);
  rec.onerror=()=>estado('No te escuché; inténtalo otra vez.');
  rec.start(); };
mostrar();
</script></body></html>"""

# -------------------------------- servidor local MCP+satélites
class ServidorLocalJarvis:
    """[1.7.46] Servidor HTTP real que expone MCP y satélites LAN.

    MCP: POST /mcp con token (X-Mateo-Token), solo loopback.
    Satélites: POST /satelite/emparejar y /satelite/texto, solo
    IPs privadas y código/token de un solo uso. Sin esto, los
    interruptores de Ajustes no hacían nada (hallazgo P2)."""

    def __init__(self, mcp=None, satelites=None, al_recibir=None):
        self.mcp = mcp
        self.satelites = satelites
        self._al_recibir = al_recibir
        self._httpd = None
        self._hilo = None
        self.puerto = None

    @property
    def corriendo(self):
        return self._httpd is not None

    def arrancar(self, puerto=0):
        if self.corriendo:
            return {'ok': True, 'puerto': self.puerto}
        from http.server import (BaseHTTPRequestHandler,
                                 ThreadingHTTPServer)
        servidor = self

        class Manejador(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _responder(self, codigo, datos):
                cuerpo = json.dumps(datos).encode()
                self.send_response(codigo)
                self.send_header('Content-Type',
                                 'application/json')
                self.send_header('Content-Length',
                                 str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)

            def do_GET(self):
                ip = self.client_address[0]
                if self.path in ('/satelite', '/satelite/'):
                    if servidor.satelites is None or \
                            not servidor.satelites.activo:
                        return self._responder(503, {
                            'ok': False,
                            'respuesta': 'Satélites apagados.'})
                    if not es_ip_privada_o_loopback(ip):
                        return self._responder(403, {
                            'ok': False,
                            'respuesta': 'Solo red local.'})
                    cuerpo = PAGINA_SATELITE.encode()
                    self.send_response(200)
                    self.send_header('Content-Type',
                                     'text/html; charset=utf-8')
                    self.send_header('Content-Length',
                                     str(len(cuerpo)))
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('X-Content-Type-Options',
                                     'nosniff')
                    self.send_header(
                        'Content-Security-Policy',
                        "default-src 'none'; style-src "
                        "'unsafe-inline'; script-src "
                        "'unsafe-inline'; connect-src 'self'")
                    self.end_headers()
                    self.wfile.write(cuerpo)
                    return
                return self._responder(404, {'ok': False})

            def do_POST(self):
                ip = self.client_address[0]
                try:
                    largo = min(int(self.headers.get(
                        'Content-Length') or 0), 65536)
                    datos = json.loads(
                        self.rfile.read(largo) or b'{}')
                except Exception:
                    return self._responder(
                        400, {'ok': False,
                              'respuesta': 'JSON inválido.'})
                if self.path == '/mcp':
                    if servidor.mcp is None:
                        return self._responder(503, {
                            'ok': False,
                            'respuesta': 'MCP apagado.'})
                    token = (self.headers.get('X-Mateo-Token')
                             or datos.get('token'))
                    return self._responder(200,
                        servidor.mcp.manejar(datos, ip=ip,
                                             token=token))
                if self.path == '/satelite/emparejar':
                    if servidor.satelites is None:
                        return self._responder(503, {
                            'ok': False,
                            'respuesta': 'Satélites apagados.'})
                    return self._responder(200,
                        servidor.satelites.emparejar(
                            datos.get('nombre', 'satélite'), ip,
                            datos.get('codigo', '')))
                if self.path == '/satelite/texto':
                    if servidor.satelites is None:
                        return self._responder(503, {
                            'ok': False,
                            'respuesta': 'Satélites apagados.'})
                    r = servidor.satelites.recibir_texto(
                        datos.get('token', ''), ip,
                        datos.get('texto', ''))
                    if r.get('ok') and servidor._al_recibir:
                        try:
                            servidor._al_recibir(r['texto'])
                        except Exception:
                            pass
                    return self._responder(200, r)
                return self._responder(404, {'ok': False})

        # LAN solo si hay satélites; MCP solo no sale de loopback.
        host = '0.0.0.0' if self.satelites is not None \
            else '127.0.0.1'
        self._httpd = ThreadingHTTPServer((host, int(puerto)),
                                          Manejador)
        self.puerto = self._httpd.server_address[1]
        self._hilo = threading.Thread(
            target=self._httpd.serve_forever, daemon=True)
        self._hilo.start()
        return {'ok': True, 'puerto': self.puerto, 'host': host}

    def detener(self):
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
            self.puerto = None
        return {'ok': True}

    def estado(self):
        return {'corriendo': self.corriendo,
                'puerto': self.puerto,
                'mcp': bool(self.mcp and self.mcp.activo),
                'satelites': bool(self.satelites
                                  and self.satelites.activo)}
