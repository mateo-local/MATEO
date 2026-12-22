"""Casa inteligente local — Home Assistant opt-in (1.7.32).

Backend puro y testeable, sin interfaz: la integración (Ajustes,
Jarvis) decide cuándo llamarlo. Reglas de la casa, como en el resto
de MATEO:

  · Opt-in de verdad: sin URL local y sin token no se toca la red y
    no se fingen dispositivos. `descubrir()` sin configurar devuelve
    el motivo y una lista vacía, nunca una luz de mentira.
  · Solo red local: la URL tiene que ser http/https a una IP privada
    (10/8, 172.16/12, 192.168/16), loopback, link-local, `localhost`
    o un nombre `.local`. IPs públicas y dominios de internet se
    rechazan con motivo: el token de Home Assistant no viaja a un
    servidor de fuera por un ajuste mal pegado.
  · El token nunca sale en `estado()` ni en los motivos de error.
  · Las órdenes de voz ambiguas («enciende la luz» con tres luces)
    piden aclaración y no ejecutan nada. Escenas, cerraduras y
    alarma piden confirmación antes de ejecutarse por voz.

No hay transporte inyectable arbitrario: la única salida a la red
es el transporte interno amarrado a la IP validada (abajo). Para
probar sin red real se inyecta `conexion_factory`, que recibe la
IP ya validada y el nombre original, nunca una URL sin fijar.

[1.7.33 P2-03] Pinning de destino: el nombre se resuelve UNA vez,
TODAS las IPs resultantes tienen que ser locales y la conexión se
abre contra una de esas IPs ya validadas, sin volver a resolver al
conectar (antes se validaba la resolución y luego urllib resolvía
otra vez: un mDNS/DNS que cambiara entre ambas podía llevar el
token Bearer fuera). El nombre original viaja en la cabecera Host
y, en https, como SNI/nombre a verificar contra el certificado
(verificación TLS completa, nunca desactivada): conectar a la IP
no baja la exigencia del certificado. Ninguna redirección se
sigue, así que el token tampoco salta a otro destino por un 3xx.
Si no se puede garantizar el destino local, se aborta sin mandar
el token. [1.7.34 P2-03] Se eliminó el `opener` inyectable tipo
urllib: un opener convencional podía seguir redirecciones por
dentro y reenviar el Bearer a otro destino. Ahora el único
transporte es el interno, que abre el socket él mismo a la IP
validada y nunca sigue un 3xx.
"""
from __future__ import annotations

import http.client
import ipaddress
import socket
import json
import re
import ssl
import unicodedata
import urllib.parse

# Dominios que Jarvis puede ver y controlar. Cerraduras (`lock`) y
# alarma (`alarm_panel`) NO están: no se descubren ni se controlan
# desde aquí; si quien llama pasa una entidad así a
# `ejecutar_orden_casa`, la respuesta es pedir confirmación y no
# ejecutar (ver `DOMINIOS_CONFIRMACION`).
DOMINIOS_UTILES = frozenset(
    {'light', 'switch', 'scene', 'climate', 'fan', 'cover'})
DOMINIOS_CONFIRMACION = frozenset({'scene', 'lock', 'alarm_panel'})
TIMEOUT_DEFECTO = 5
MAX_RESPUESTA_BYTES = 2 * 1024 * 1024

_REDES_LOCALES = tuple(ipaddress.ip_network(r) for r in (
    '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16',
    '127.0.0.0/8', '169.254.0.0/16',
    '::1/128', 'fe80::/10', 'fc00::/7',
))
_ENTIDAD_RE = re.compile(r'^([a-z][a-z0-9_]*)\.([a-z0-9_]+)$')
_NOMBRE_LOCAL_RE = re.compile(
    r'^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*'
    r'\.local$')


def normalizar_casa(texto):
    """Minúsculas sin acentos (ñ→n) ni puntuación, espacios colapsados.
    Para emparejar «la luz del baño» con `light.bano` venga como venga
    de la transcripción."""
    limpio = unicodedata.normalize('NFKD', str(texto or ''))
    limpio = ''.join(c for c in limpio if not unicodedata.combining(c))
    limpio = re.sub(r'[^a-z0-9 ]+', ' ', limpio.lower())
    return ' '.join(limpio.split())


def validar_url_ha(url):
    """Valida la URL base de Home Assistant. Solo red local.

    Devuelve {'ok': bool, 'motivo': str, 'url': str}: con `ok`, `url`
    es la base normalizada (sin barra final); sin `ok`, `url` es ''
    y `motivo` explica el rechazo en español. Acepta http/https a IP
    privada/loopback/link-local, `localhost` o nombre `.local`, con
    puerto y ruta opcional (proxy inverso local). Rechaza IPs
    públicas, dominios de internet, nombres sueltos sin `.local`,
    credenciales incrustadas y query/fragmento.
    """
    def rechazo(motivo):
        return {'ok': False, 'motivo': motivo, 'url': ''}

    texto = str(url or '').strip()
    if not texto:
        return rechazo('Falta la dirección de Home Assistant: sin ella '
                       'no hay casa que controlar y no me invento '
                       'dispositivos.')
    try:
        partes = urllib.parse.urlsplit(texto)
        puerto = partes.port  # ValueError si el puerto es imposible
    except ValueError:
        return rechazo('Esa dirección no se entiende (puerto o formato '
                       'inválido). Ejemplo válido: '
                       'http://192.168.1.10:8123')
    if partes.scheme not in ('http', 'https'):
        return rechazo('La dirección tiene que empezar por http:// o '
                       'https://, como http://192.168.1.10:8123.')
    if partes.username or partes.password:
        return rechazo('La dirección no puede llevar usuario ni '
                       'contraseña incrustados: el acceso va con el '
                       'token de Home Assistant, guardado aparte.')
    if partes.query or partes.fragment:
        return rechazo('La dirección base no puede llevar «?» ni «#»: '
                       'pon solo la raíz, como '
                       'http://192.168.1.10:8123.')
    host = (partes.hostname or '').lower().rstrip('.')
    if not host:
        return rechazo('Falta el equipo en la dirección, como '
                       'http://192.168.1.10:8123 o '
                       'http://homeassistant.local:8123.')
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if not any(ip in red for red in _REDES_LOCALES):
            return rechazo(
                f'«{host}» es una IP pública, no de tu red local: por '
                'seguridad el token solo viaja dentro de casa. Usa la '
                'IP local de Home Assistant (192.168…, 10… o '
                '172.16–31…).')
    elif host != 'localhost' and not _NOMBRE_LOCAL_RE.match(host):
        return rechazo(
            f'«{host}» no es un nombre de red local: solo acepto '
            'localhost, nombres terminados en .local o una IP privada '
            '(192.168…, 10… o 172.16–31…). Los dominios de internet '
            'quedan fuera para que el token no salga de casa.')
    if puerto is not None and not 1 <= puerto <= 65535:
        return rechazo('El puerto de la dirección no es válido.')
    ruta = partes.path.rstrip('/')
    base = f'{partes.scheme}://{partes.netloc}{ruta}'
    return {'ok': True, 'motivo': '', 'url': base}


def _destinos_validados(url, resolver=None):
    """[1.7.33 P2-03] Destinos (ip, scope_id) validados, o None.

    Resuelve el nombre UNA sola vez y devuelve la lista de IPs a
    las que está permitido conectar: una IP literal es ella misma
    si es local; un nombre (localhost/.local) solo vale si TODAS
    las IPs que devuelve la resolución son privadas/loopback/
    link-local (una sola fuera = DNS rebinding / mDNS envenenado
    y se rechaza todo). Fail-closed: sin resolución, sin IPs o
    con alguna fuera, None y no se manda el token. Quien llama
    conecta a una IP de esta lista sin volver a resolver.

    `resolver` inyectable con la firma de socket.getaddrinfo
    (host, puerto) para probar sin red."""
    host = (urllib.parse.urlsplit(str(url or '')).hostname
            or '').lower().rstrip('.')
    if not host:
        return None
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if any(ip in red for red in _REDES_LOCALES):
            return [(ip, 0)]
        return None
    resolver = resolver or socket.getaddrinfo
    try:
        infos = resolver(host, None)
    except Exception:
        return None
    destinos = []
    for info in infos or []:
        try:
            sockaddr = info[4]
            ip = ipaddress.ip_address(
                str(sockaddr[0]).split('%')[0])
            # scope_id IPv6 (link-local fe80::/10): sin él el socket
            # no sabe por qué interfaz salir.
            scope = int(sockaddr[3]) if len(sockaddr) > 3 else 0
        except Exception:
            return None
        if not any(ip in red for red in _REDES_LOCALES):
            return None
        if (ip, scope) not in destinos:
            destinos.append((ip, scope))
    return destinos or None


def destino_es_local(url, resolver=None):
    """[1.7.32 P2-03] True solo si el destino EFECTIVO es local.
    Ver `_destinos_validados`: es la misma comprobación, sin
    quedarse con las IPs (para conectar hay que usar aquellas,
    no volver a resolver)."""
    return _destinos_validados(url, resolver=resolver) is not None


# [1.7.34 P2-03] No hay handler de redirecciones que instalar: el
# transporte interno usa http.client, que nunca sigue un 3xx, y
# `_pedir` rechaza cualquier 3xx sin reenviar el token.


def _socket_a_ip(ip, puerto, scope_id, timeout):
    """Socket TCP conectado a la IP literal `ip` (ya validada).

    Nada de nombres aquí: `connect` recibe la IP, así que no hay
    segunda resolución que pueda cambiar el destino entre la
    validación y la conexión (P2-03)."""
    familia = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
    sock = socket.socket(familia, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        if ip.version == 6:
            sock.connect((str(ip), puerto, 0, scope_id or 0))
        else:
            sock.connect((str(ip), puerto))
    except Exception:
        sock.close()
        raise
    return sock


class _ConexionHTTPFijada(http.client.HTTPConnection):
    """HTTP a la IP validada; el Host lo pone quien llama con el
    nombre original. `connect()` no resuelve ningún nombre."""

    def __init__(self, ip, puerto, scope_id=0, timeout=None):
        super().__init__(str(ip), puerto, timeout=timeout)
        self._ip_destino = ip
        self._scope_id = scope_id

    def connect(self):
        self.sock = _socket_a_ip(self._ip_destino, self.port,
                                 self._scope_id, self.timeout)


class _ConexionHTTPSFijada(http.client.HTTPSConnection):
    """HTTPS a la IP validada verificando el certificado contra el
    NOMBRE original (`nombre_tls`: el .local/localhost o la IP
    literal de la URL), que también va como SNI.

    El contexto es el de por defecto de ssl: verificación de
    cadena y de nombre activadas, sin excepciones. Si el
    certificado de Home Assistant no vale para ese nombre (p. ej.
    autofirmado sin instalar, o emitido para otro nombre), la
    conexión falla y se aborta sin mandar el token: no se
    desactiva la verificación para «que funcione»."""

    def __init__(self, ip, puerto, nombre_tls, scope_id=0,
                 timeout=None):
        contexto = ssl.create_default_context()
        super().__init__(str(ip), puerto, timeout=timeout,
                         context=contexto)
        self._ip_destino = ip
        self._scope_id = scope_id
        self._nombre_tls = nombre_tls

    def connect(self):
        crudo = _socket_a_ip(self._ip_destino, self.port,
                             self._scope_id, self.timeout)
        try:
            self.sock = self._context.wrap_socket(
                crudo, server_hostname=self._nombre_tls)
        except Exception:
            crudo.close()
            raise


def _conexion_fijada(esquema, ip, puerto, nombre_host, scope_id,
                     timeout):
    """Fábrica por defecto de conexiones fijadas a la IP validada.
    Inyectable en tests con esta misma firma."""
    if esquema == 'https':
        return _ConexionHTTPSFijada(ip, puerto, nombre_host,
                                    scope_id=scope_id,
                                    timeout=timeout)
    return _ConexionHTTPFijada(ip, puerto, scope_id=scope_id,
                               timeout=timeout)


class CasaInteligente:
    """Cliente mínimo de Home Assistant local (REST, token Bearer).

    El único transporte es el interno fijado a la IP validada: abre
    el socket a esa IP (Host = nombre original; en https, SNI y
    verificación del certificado contra el nombre) y no sigue
    redirecciones. [1.7.34 P2-03] No se acepta un `opener` tipo
    urllib inyectado: podía seguir un 3xx por dentro y reenviar el
    token. `conexion_factory(esquema, ip, puerto, nombre_host,
    scope_id, timeout)` es la costura de tests: recibe la IP ya
    validada, nunca una URL sin fijar. Sin URL local válida o sin
    token, `configurada` es False y ningún método toca la red.
    """

    def __init__(self, url='', token='',
                 timeout=TIMEOUT_DEFECTO, resolver=None,
                 conexion_factory=None):
        validacion = validar_url_ha(url)
        self._url = validacion['url']
        self._motivo_url = validacion['motivo']
        self._token = str(token or '').strip()
        self._resolver = resolver
        self._conexion_factory = conexion_factory or _conexion_fijada
        try:
            self._timeout = max(1, float(timeout))
        except (TypeError, ValueError):
            self._timeout = TIMEOUT_DEFECTO

    @property
    def configurada(self):
        return bool(self._url and self._token)

    def _motivo_sin_configurar(self):
        if not self._url:
            return self._motivo_url
        return ('Falta el token de acceso de Home Assistant: sin él '
                'no puedo entrar ni fingir dispositivos. Crea uno en '
                'Home Assistant (tu perfil → Seguridad → tokens de '
                'larga duración) y pégalo en Ajustes.')

    def estado(self):
        """Foto del ajuste para la interfaz. NUNCA lleva el token.
        «Configurada» significa URL local + token guardados, no que
        se haya comprobado la conexión: eso lo dice `descubrir()`."""
        if self.configurada:
            motivo = ('Home Assistant local configurado (todavía sin '
                      'comprobar la conexión).')
        else:
            motivo = self._motivo_sin_configurar()
        return {'configurada': self.configurada, 'url': self._url,
                'tiene_token': bool(self._token), 'motivo': motivo}

    # ------------------------------------------------------------ red
    def _pedir_fijado(self, destinos, esquema, puerto, nombre_host,
                      metodo, ruta_completa, datos, cabeceras):
        """Transporte por defecto: socket a una IP ya validada, sin
        re-resolver y sin seguir redirecciones (http.client nunca
        las sigue). Si conectar a una IP validada falla ANTES de
        mandar la petición (token incluido), se prueba la
        siguiente IP validada; una vez mandada la petición no se
        reintenta (un POST podría haberse ejecutado). Devuelve
        (estado, crudo, error_de_conexion)."""
        ultimo_error = None
        for ip, scope_id in destinos:
            conexion = self._conexion_factory(
                esquema, ip, puerto, nombre_host, scope_id,
                self._timeout)
            try:
                conexion.connect()
            except Exception as error:  # aún no salió el token
                ultimo_error = error
                try:
                    conexion.close()
                except Exception:
                    pass
                continue
            try:
                conexion.request(metodo, ruta_completa, body=datos,
                                 headers=cabeceras)
                respuesta = conexion.getresponse()
                estado = respuesta.status
                crudo = respuesta.read(MAX_RESPUESTA_BYTES + 1)
                return estado, crudo, None
            finally:
                conexion.close()
        return None, b'', ultimo_error

    def _pedir(self, metodo, ruta, cuerpo=None):
        """(ok, datos_o_motivo). Lanza nada: todo fallo vuelve como
        motivo honesto sin token."""
        # [1.7.33 P2-03] Resolver UNA vez y quedarse con las IPs
        # validadas: se conecta a una de ellas, sin que el
        # transporte vuelva a resolver el nombre. Si alguna IP no
        # es local o no se puede resolver, no se toca la red y el
        # token no sale.
        destinos = _destinos_validados(self._url,
                                       resolver=self._resolver)
        if not destinos:
            return False, ('La dirección de Home Assistant no '
                           'resuelve a tu red local, Mateo: por '
                           'seguridad no mando el token. Usa la IP '
                           'local (192.168…, 10… o 172.16–31…).')
        partes = urllib.parse.urlsplit(self._url)
        puerto = partes.port or (443 if partes.scheme == 'https'
                                 else 80)
        nombre_host = (partes.hostname or '').lower().rstrip('.')
        datos = None
        # Host = nombre original (con puerto si lo llevaba): la
        # conexión va a la IP validada, pero Home Assistant y el
        # certificado siguen viendo el nombre de siempre.
        cabeceras = {'Authorization': f'Bearer {self._token}',
                     'Accept': 'application/json',
                     'Host': partes.netloc,
                     'Connection': 'close'}
        if cuerpo is not None:
            datos = json.dumps(cuerpo).encode('utf-8')
            cabeceras['Content-Type'] = 'application/json'
        try:
            # [1.7.34 P2-03] Único transporte: el fijado a la IP
            # validada. Sin opener alternativo que pueda seguir
            # redirecciones ni re-resolver el nombre con el token.
            estado, crudo, error_conexion = self._pedir_fijado(
                destinos, partes.scheme, puerto, nombre_host,
                metodo, f'{partes.path}{ruta}', datos, cabeceras)
            if estado is None:
                if isinstance(error_conexion, ssl.SSLError):
                    return False, (
                        'No pude verificar el certificado '
                        'seguro de Home Assistant para '
                        f'«{nombre_host}», Mateo: por seguridad '
                        'no mando el token a una conexión sin '
                        'verificar. Revisa que el certificado '
                        'sea válido para ese nombre.')
                return False, ('No pude hablar con Home '
                               'Assistant en '
                               f'{self._url}: ¿está encendido y '
                               'en la misma red? No he cambiado '
                               'nada.')
        except Exception:
            return False, ('No pude hablar con Home Assistant en '
                           f'{self._url}: ¿está encendido y en la '
                           'misma red? No he cambiado nada.')
        if 300 <= estado < 400:
            # Redirección no seguida: el token no salta a otro
            # destino, sea local o no.
            return False, ('Home Assistant respondió con una '
                           f'redirección ({estado}) y no la seguí, '
                           'Mateo: por seguridad el token no viaja '
                           'a otro destino. Revisa la dirección '
                           'configurada.')
        if estado in (401, 403):
            return False, ('Home Assistant rechazó el token '
                           f'({estado}): revisa que sea un token '
                           'de larga duración válido y sin espacios '
                           'al pegarlo.')
        if estado >= 400:
            return False, (f'Home Assistant respondió con error '
                           f'{estado} y no pude completar la orden.')
        if len(crudo) > MAX_RESPUESTA_BYTES:
            return False, ('Home Assistant devolvió una respuesta '
                           'demasiado grande y la descarté por '
                           'seguridad.')
        if not crudo.strip():
            return True, None
        try:
            return True, json.loads(crudo.decode('utf-8'))
        except Exception:
            return False, ('Home Assistant devolvió algo que no '
                           'entiendo (no es JSON) y no he cambiado '
                           'nada.')

    def descubrir(self):
        """Dispositivos útiles de la casa, o el motivo de no saberlos.

        GET /api/states y se quedan solo light/switch/scene/climate/
        fan/cover, como [{'entity_id', 'dominio', 'nombre',
        'estado'}]. Sin configurar: {'ok': False, 'motivo': …sin
        fingir dispositivos, 'dispositivos': []} y cero red.
        """
        if not self.configurada:
            return {'ok': False,
                    'motivo': (self._motivo_sin_configurar()
                               + ' Sin configurar no finjo '
                                 'dispositivos.'),
                    'dispositivos': []}
        ok, datos = self._pedir('GET', '/api/states')
        if not ok:
            return {'ok': False, 'motivo': datos, 'dispositivos': []}
        if not isinstance(datos, list):
            return {'ok': False,
                    'motivo': ('Home Assistant devolvió una lista de '
                               'estados con forma rara y no me '
                               'invento dispositivos.'),
                    'dispositivos': []}
        dispositivos = []
        for entrada in datos:
            if not isinstance(entrada, dict):
                continue
            entity_id = str(entrada.get('entity_id') or '')
            coincidencia = _ENTIDAD_RE.match(entity_id)
            if not coincidencia \
                    or coincidencia.group(1) not in DOMINIOS_UTILES:
                continue
            atributos = entrada.get('attributes')
            nombre = ''
            if isinstance(atributos, dict):
                nombre = ' '.join(
                    str(atributos.get('friendly_name') or '').split())
            if not nombre:
                nombre = coincidencia.group(2).replace('_', ' ')
            dispositivos.append({
                'entity_id': entity_id,
                'dominio': coincidencia.group(1),
                'nombre': nombre,
                'estado': str(entrada.get('state') or 'unknown'),
            })
        dispositivos.sort(key=lambda d: (d['dominio'],
                                         normalizar_casa(d['nombre'])))
        return {'ok': True, 'motivo': '', 'dispositivos': dispositivos}

    def controlar(self, entity_id, accion):
        """POST /api/services/<dominio>/<servicio> para una entidad.

        `accion` acepta 'encender'/'apagar'/'alternar' y también
        'turn_on'/'turn_off'/'toggle'. Servicios reales de HA: scene
        solo turn_on; cover abre/cierra (open_cover/close_cover/
        toggle); el resto turn_on/turn_off/toggle. Dominios fuera de
        DOMINIOS_UTILES (cerraduras, alarma…) se rechazan aquí: por
        voz además piden confirmación y ni llegan. Sin configurar no
        se llama a la red. Devuelve {'ok', 'motivo', 'entity_id',
        'servicio'}.
        """
        entity_id = str(entity_id or '').strip()
        resultado = {'ok': False, 'motivo': '', 'entity_id': entity_id,
                     'servicio': ''}
        coincidencia = _ENTIDAD_RE.match(entity_id)
        if not coincidencia:
            resultado['motivo'] = (
                f'«{entity_id}» no es una entidad válida de Home '
                'Assistant (forma dominio.nombre). No he tocado nada.')
            return resultado
        dominio = coincidencia.group(1)
        if dominio not in DOMINIOS_UTILES:
            resultado['motivo'] = (
                f'No controlo entidades «{dominio}» desde MATEO: solo '
                'luces, interruptores, escenas, clima, ventiladores y '
                'persianas. No he tocado nada.')
            return resultado
        equivalencias = {'encender': 'turn_on', 'prender': 'turn_on',
                         'activar': 'turn_on', 'apagar': 'turn_off',
                         'desactivar': 'turn_off',
                         'alternar': 'toggle', 'turn on': 'turn_on',
                         'turn off': 'turn_off', 'toggle': 'toggle'}
        servicio = equivalencias.get(normalizar_casa(accion))
        if servicio is None:
            resultado['motivo'] = (
                f'No sé qué es «{accion}»: puedo encender, apagar o '
                'alternar. No he tocado nada.')
            return resultado
        if dominio == 'scene' and servicio != 'turn_on':
            resultado['motivo'] = ('Una escena solo se puede activar, '
                                   'no apagar ni alternar. No he '
                                   'tocado nada.')
            return resultado
        if dominio == 'cover':
            servicio = {'turn_on': 'open_cover',
                        'turn_off': 'close_cover',
                        'toggle': 'toggle'}[servicio]
        resultado['servicio'] = servicio
        if not self.configurada:
            resultado['motivo'] = (
                self._motivo_sin_configurar()
                + ' Sin configurar no finjo haberlo hecho.')
            return resultado
        ok, datos = self._pedir(
            'POST', f'/api/services/{dominio}/{servicio}',
            {'entity_id': entity_id})
        if not ok:
            resultado['motivo'] = datos
            return resultado
        resultado['ok'] = True
        return resultado


# ------------------------------------------------- órdenes en español
# Verbos que delatan una orden de casa. «pon» solo con escena/luz para
# no robarle frases a la música («pon una canción» no es de casa).
_VERBOS = (
    ('encender', ('enciende', 'prende', 'activa', 'enciendeme',
                  'prendeme', 'activame', 'abre')),
    ('apagar', ('apaga', 'desactiva', 'apagame', 'desactivame',
                'cierra')),
    ('alternar', ('alterna', 'altername')),
)
# Palabra genérica en la frase → dominio que se busca. Sirve de
# filtro («la escena cine» no casa con una luz llamada Cine) y esas
# palabras no cuentan como distintivas al emparejar.
_PISTAS_DOMINIO = {
    'luz': 'light', 'luces': 'light', 'foco': 'light',
    'focos': 'light', 'lampara': 'light', 'lamparas': 'light',
    'escena': 'scene', 'escenas': 'scene',
    'ventilador': 'fan', 'ventiladores': 'fan',
    'persiana': 'cover', 'persianas': 'cover',
    'cortina': 'cover', 'cortinas': 'cover',
    'clima': 'climate', 'aire': 'climate', 'calefaccion': 'climate',
    'interruptor': 'switch', 'enchufe': 'switch',
    'cerradura': 'lock', 'alarma': 'alarm_panel',
}
_VACIAS = frozenset({'la', 'el', 'los', 'las', 'de', 'del', 'un',
                     'una', 'unos', 'unas', 'por', 'favor', 'mateo',
                     'oye', 'hey', 'hola'})


def _tokens_dispositivo(dispositivo):
    nombre = normalizar_casa(dispositivo.get('nombre'))
    objeto = normalizar_casa(
        str(dispositivo.get('entity_id') or '').split('.', 1)[-1]
        .replace('_', ' '))
    return nombre, objeto


def detectar_orden_casa(texto, dispositivos):
    """Orden de casa en español emparejada con `dispositivos`, o None.

    Diseño (documentado y testeado):
      · Sin verbo de casa («enciende», «apaga», «activa», «abre»…) no
        es una orden de casa: None, que responda quien toque.
      · Con verbo pero sin coincidencia, con empate entre varios o
        con una acción imposible (apagar una escena): {'accion':
        'aclarar', 'motivo': …, 'candidatos': [dispositivos]} y NO se
        ejecuta nada. Preferimos preguntar a encender lo que no era.
      · Coincidencia única: {'accion': 'encender'|'apagar'|
        'alternar', 'entity_id', 'nombre', 'dominio'}.

    El emparejado normaliza acentos/mayúsculas y exige que todas las
    palabras distintivas («cocina» en «la luz de la cocina») estén en
    el nombre o en la entidad; la palabra genérica (luz, escena…)
    filtra por dominio. «Enciende la luz» sin distintivas solo casa
    si hay exactamente una luz.
    """
    norm = normalizar_casa(texto)
    if not norm:
        return None
    palabras = norm.split()
    accion = None
    resto = []
    for i, palabra in enumerate(palabras):
        for nombre_accion, verbos in _VERBOS:
            if palabra in verbos:
                accion = nombre_accion
                resto = palabras[i + 1:]
                break
        if accion:
            break
    if accion is None:
        return None

    dispositivos = [d for d in (dispositivos or [])
                    if isinstance(d, dict) and d.get('entity_id')]
    objetivo = [p for p in resto if p not in _VACIAS]
    pista = next((_PISTAS_DOMINIO[p] for p in objetivo
                  if p in _PISTAS_DOMINIO), None)
    distintivas = [p for p in objetivo if p not in _PISTAS_DOMINIO]

    def aclarar(motivo, candidatos=()):
        return {'accion': 'aclarar', 'motivo': motivo,
                'candidatos': list(candidatos)}

    if not dispositivos:
        return aclarar('No conozco ningún dispositivo de la casa '
                       'todavía, así que no puedo ejecutar eso sin '
                       'inventarlo. Configura Home Assistant y '
                       'descubro lo que haya de verdad.')
    candidatos = dispositivos
    if pista:
        candidatos = [d for d in candidatos
                      if str(d.get('entity_id')).split('.', 1)[0]
                      == pista or d.get('dominio') == pista]
    if distintivas:
        frase = ' '.join(objetivo)
        puntuados = []
        for dispositivo in candidatos:
            nombre, objeto = _tokens_dispositivo(dispositivo)
            tokens = set(nombre.split()) | set(objeto.split())
            if not all(p in tokens for p in distintivas):
                continue
            # Exacto manda; a igualdad, nombre visible más corto.
            # El desempate mira el NOMBRE, no la entidad: dos
            # dispositivos llamados igual («Luz cocina» ×2) empatan
            # y se pide aclaración, aunque sus entity_id difieran.
            exacto = frase in (nombre, objeto) \
                or ' '.join(distintivas) in (nombre, objeto)
            puntos = (100 if exacto else 50) \
                - len(set(nombre.split()) or tokens)
            puntuados.append((puntos, dispositivo))
        if not puntuados:
            buscado = ' '.join(distintivas)
            return aclarar(f'No encuentro ningún dispositivo que se '
                           f'llame o contenga «{buscado}» en tu casa. '
                           'No he tocado nada; dime el nombre tal '
                           'cual aparece en Home Assistant.')
        puntuados.sort(key=lambda par: par[0], reverse=True)
        mejor = puntuados[0][0]
        empatados = [d for puntos, d in puntuados if puntos == mejor]
        if len(empatados) > 1:
            nombres = ', '.join(
                f'«{d.get("nombre") or d["entity_id"]}» '
                f'({d["entity_id"]})' for d in empatados)
            return aclarar(f'Eso puede ser varios dispositivos: '
                           f'{nombres}. ¿Cuál quieres? No he tocado '
                           'nada.', empatados)
        elegido = empatados[0]
    else:
        if len(candidatos) != 1:
            nombres = ', '.join(
                f'«{d.get("nombre") or d["entity_id"]}»'
                for d in candidatos[:6])
            return aclarar('¿Cuál exactamente? '
                           + (f'Hay estos: {nombres}. ' if nombres
                              else 'No hay ninguno de ese tipo. ')
                           + 'No he tocado nada.', candidatos)
        elegido = candidatos[0]

    dominio = str(elegido['entity_id']).split('.', 1)[0]
    if dominio == 'scene' and accion != 'encender':
        return aclarar('Una escena solo se puede activar, no apagar '
                       'ni alternar. No he tocado nada.', [elegido])
    if dominio == 'cover' and accion == 'alternar':
        pass  # toggle de persiana sí existe en HA
    return {'accion': accion, 'entity_id': elegido['entity_id'],
            'nombre': elegido.get('nombre') or elegido['entity_id'],
            'dominio': dominio}


def ejecutar_orden_casa(texto, casa, dispositivos=None):
    """Ejecuta (o no) una orden de casa y devuelve qué decir.

    Siempre dict: {'ok': bool, 'respuesta': frase hablada, 'accion':
    …, 'entity_id': …|None, 'pendiente': None|dict}. `pendiente`
    aparece cuando la orden exige confirmación —escenas, cerraduras
    y alarma— y entonces NO se ha ejecutado nada: quien llama
    pregunta «¿confirmas?» y, si Mateo dice que sí, llama a
    `casa.controlar(entity_id, accion)` (las cerraduras/alarma ni
    así: `controlar` las rechaza, son solo de aviso).

    Sin casa configurada no se toca la red ni se finge. Con
    `dispositivos=None` se descubren en el momento.
    """
    def salida(ok, respuesta, accion=None, entity_id=None,
               pendiente=None):
        return {'ok': ok, 'respuesta': respuesta, 'accion': accion,
                'entity_id': entity_id, 'pendiente': pendiente}

    if casa is None or not casa.configurada:
        motivo = (casa.estado()['motivo'] if casa is not None else
                  'La casa inteligente no está configurada.')
        return salida(False, motivo + ' Sin configurar no finjo '
                                     'haber encendido ni apagado '
                                     'nada.')
    if dispositivos is None:
        descubrimiento = casa.descubrir()
        if not descubrimiento['ok']:
            return salida(False, descubrimiento['motivo'])
        dispositivos = descubrimiento['dispositivos']
    orden = detectar_orden_casa(texto, dispositivos)
    if orden is None:
        return salida(False, 'Eso no suena a una orden de casa '
                             '(«enciende la luz de la cocina», '
                             '«activa la escena cine»…). No he '
                             'tocado nada.')
    if orden['accion'] == 'aclarar':
        return salida(False, orden['motivo'], accion='aclarar')
    nombre = orden['nombre']
    if orden['dominio'] in DOMINIOS_CONFIRMACION:
        pendiente = {'entity_id': orden['entity_id'],
                     'nombre': nombre, 'dominio': orden['dominio'],
                     'accion': orden['accion'],
                     'confirmacion_requerida': True}
        return salida(
            False,
            f'¿Confirmas que quieres {orden["accion"]} «{nombre}»? '
            'Las escenas, cerraduras y la alarma piden confirmación '
            'y todavía no he ejecutado nada.',
            accion=orden['accion'], entity_id=orden['entity_id'],
            pendiente=pendiente)
    resultado = casa.controlar(orden['entity_id'], orden['accion'])
    if not resultado['ok']:
        return salida(False, resultado['motivo'],
                      accion=orden['accion'],
                      entity_id=orden['entity_id'])
    hecho = {'encender': 'Encendí', 'apagar': 'Apagué',
             'alternar': 'Alterné'}[orden['accion']]
    if orden['dominio'] == 'cover':
        hecho = {'encender': 'Abrí', 'apagar': 'Cerré',
                 'alternar': 'Moví'}[orden['accion']]
    return salida(True, f'Listo: {hecho.lower()} «{nombre}».',
                  accion=orden['accion'],
                  entity_id=orden['entity_id'])
