"""Búsqueda web para el modelo (DuckDuckGo, sin clave).

La app es local por diseño: el modelo solo sabe lo que trae. Esta es la
única pieza que sale a internet, y por eso vive detrás de su propio
interruptor en Ajustes (`websearch`, apagado por defecto).

Vía elegida: el endpoint HTML de DuckDuckGo (`html.duckduckgo.com/html/`)
con `requests` (ya es dependencia del proyecto) y `html.parser` de la
biblioteca estándar. Se descartó la librería `ddgs`: hace lo mismo por
debajo (peticiones HTTP + parseo HTML), pero añadiría una dependencia
externa y su instalación en el PC de Mateo solo para esto.

Notas del endpoint:

· Acepta GET con `q=`; no necesita clave ni cabeceras especiales, aunque
  se envía un User-Agent de navegador normal porque sin él DuckDuckGo
  devuelve a veces una página vacía.
· Los enlaces de resultado son redirecciones `//duckduckgo.com/l/?uddg=<url>`
  con la URL real codificada en el parámetro `uddg`; aquí se decodifica para
  devolver la URL de destino.
· Si DuckDuckGo bloquea o pide verificación, la página no trae resultados y
  el HTTP puede ser 403/429: eso se traduce en un error claro, nunca en un
  crash ni en resultados inventados.
"""
from __future__ import annotations

import html as html_lib
import ipaddress
import socket
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse

import requests
from requests.adapters import HTTPAdapter
from requests.utils import select_proxy

from core.respuestas_externas import (
    RespuestaExternaError,
    comprobar_content_length,
    exigir_ok,
    leer_bytes_limitados,
    mensaje_error_http,
)
# Endpoint HTML de DuckDuckGo (sin JavaScript, sin clave).
URL_BASE = 'https://html.duckduckgo.com/html/'

# Tiempo máximo de espera: una búsqueda no puede dejar colgado el chat.
TIMEOUT = 10

# Cuántos resultados se devuelven como máximo al modelo. Más desplazarían
# la conversación del contexto sin aportar nada.
MAX_RESULTADOS = 5

# Tamaño máximo de la página HTML de DuckDuckGo que se lee (1 MB). La
# página de resultados es HTML ligero (decenas o pocos cientos de KB): 1 MB
# deja margen de sobra y frena a un servidor que devolviera GB para agotar
# la memoria. [1.6.5 agente D] Antes la respuesta se cargaba completa en
# memoria con `respuesta.text` sin ningún tope; ahora se pide con
# `stream=True`, se rechaza antes de leer nada si el `Content-Length`
# declarado ya supera el tope y se lee por trozos con tope duro (mismo
# patrón compartido que `leer_pagina_detalle` en `services/research.py`:
# `comprobar_content_length` + `leer_bytes_limitados`).
MAX_RESPUESTA_BYTES = 1_048_576

# Redirecciones máximas que sigue `requests` al buscar o al leer una página.
# El valor por defecto de `requests` (30) es demasiado: una cadena de
# redirecciones larga es un síntoma de abuso o de un bucle, no de una página
# normal.
MAX_REDIRECCIONES = 5

_USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
               'AppleWebKit/537.36 (KHTML, like Gecko) '
               'Chrome/126.0 Safari/537.36')


class WebSearchError(RuntimeError):
    """La búsqueda no se pudo completar (sin internet, bloqueo, etc.)."""


class URLNoPublicaError(ValueError):
    """Una URL no se puede visitar porque su destino no es público.

    Es `ValueError` a propósito: la interfaz y los llamadores la convierten
    en su propio error (`WebSearchError`, `ResearchError`) con mensaje claro,
    sin traceback. La lanza `_resolver_ip_publica` y `_AdaptadorSeguro`."""


# ------------------------------------------- SSRF: solo destinos públicos
# `services/research.py` lee páginas de internet con URLs que vienen de los
# resultados de búsqueda: un resultado malicioso (o un enlace acortado) podía
# apuntar a `http://localhost:8000/`, a una IP privada (`192.168.x.x`) o a
# la metadata de la nube (`169.254.169.254`), y `requests.get()` lo seguía
# sin preguntar, con redirecciones automáticas. Aquí van las tres defensas:
#
# 1. `_validar_url`: solo HTTP/HTTPS y host que resuelva a IPs públicas.
# 2. `_resolver_ip_publica`: resuelve el host y exige que TODAS sus IPs sean
#    globales (una sola IP privada entre las respuestas basta para rechazar:
#    es la firma de un DNS pensado para rebinding). Devuelve la IP elegida.
# 3. `_AdaptadorSeguro`: el adaptador de `requests` que usa cada petición.
#    En vez de dejar que urllib3 resuelva el host otra vez (ventana de
#    DNS-rebinding entre validar y conectar), conecta directamente a la IP
#    validada y conserva el nombre original para SNI, verificación del
#    certificado y cabecera `Host` (sin eso, el hosting virtual serviría la
#    página equivocada). Cada redirección pasa por el adaptador de nuevo,
#    así que cada salto se revalida con las mismas reglas. Cubre las DOS
#    rutas de `requests`: `get_connection_with_tls_context` (>= 2.32, la
#    que usa `send()`) y `get_connection` (2.31, donde el método TLS no
#    existe y `send()` llamaba a este; véase el comentario del adaptador).
# Con proxy NO se puede anclar la IP (es el proxy quien resuelve el host
# y conecta): la sesión segura no usa proxies en absoluto
# (`trust_env=False` en `sesion_segura`, sin proxies explícitos) y el
# adaptador RECHAZA cualquier petición que llegue con proxy, en vez de
# validarla y dejarla pasar como hacía antes. La app no configura proxies
# por defecto, así que nadie pierde nada legítimo con esto.

def _ip_es_publica(ip):
    """True si la IP es alcanzable en internet.

    `is_global` ya cubre privadas, loopback, link-local, reservadas,
    multicast y no especificadas. Las IPv6 mapeadas a IPv4 (`::ffff:127.0.0.1`)
    se juzgan por la IPv4 que llevan dentro, porque `is_global` de la
    envolvente no las caza."""
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global


def _resolver_ip_publica(host, puerto=None):
    """IP pública a la que conectar para `host`.

    Acepta un nombre (se resuelve por DNS) o una IP literal. Rechaza si el
    host no resuelve, si alguna de sus IPs no es pública o si es una IP
    literal no pública. Devuelve la primera IPv4 pública (o la primera IPv6
    si no hay IPv4): la que usará el adaptador para conectar."""
    if not host:
        raise URLNoPublicaError('La URL no tiene host al que conectar.')
    host_limpio = host.rstrip('.')
    try:
        ip = ipaddress.ip_address(host_limpio)
    except ValueError:
        ip = None
    if ip is not None:
        if not _ip_es_publica(ip):
            raise URLNoPublicaError(
                f'{host} no es una dirección pública y no se puede visitar.')
        return ip
    try:
        infos = socket.getaddrinfo(host_limpio, puerto, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise URLNoPublicaError(
            f'No se pudo resolver el host {host}.') from exc
    ips = []
    for _familia, _tipo, _proto, _canon, sockaddr in infos:
        try:
            ips.append(ipaddress.ip_address(sockaddr[0]))
        except ValueError:
            continue
    if not ips:
        raise URLNoPublicaError(f'{host} no resolvió a ninguna dirección.')
    malas = sorted({str(ip) for ip in ips if not _ip_es_publica(ip)})
    if malas:
        raise URLNoPublicaError(
            f'{host} resuelve a direcciones no públicas ({", ".join(malas)}) '
            'y no se puede visitar.')
    for ip in ips:
        if ip.version == 4:
            return ip
    return ips[0]


def _validar_url(url):
    """Comprueba esquema y destino público de una URL antes de pedirla.

    Devuelve la IP validada a la que conectar. Lanza `URLNoPublicaError`
    si el esquema no es HTTP/HTTPS o el host no es público."""
    try:
        partes = urlparse(str(url or ''))
    except ValueError as exc:
        raise URLNoPublicaError(f'La URL no es válida: {url!r}.') from exc
    if partes.scheme.lower() not in ('http', 'https'):
        raise URLNoPublicaError(
            f'Solo se pueden visitar páginas HTTP o HTTPS, no {partes.scheme or "sin esquema"}.')
    if not partes.hostname:
        raise URLNoPublicaError('La URL no tiene host al que conectar.')
    puerto = partes.port or (443 if partes.scheme.lower() == 'https' else 80)
    return _resolver_ip_publica(partes.hostname, puerto)


def _ip_validada_sin_proxy(url, proxies):
    """IP pública validada para `url`, rechazando cualquier proxy.

    Con un proxy en juego es él quien resuelve el host y conecta, así que
    validar la IP aquí no garantizaría que la conexión vaya a esa IP: por
    eso el proxy no se "tolera validando", se rechaza. Lanza
    `URLNoPublicaError` si hay proxy o si el destino no es público."""
    if select_proxy(url, proxies):
        raise URLNoPublicaError(
            'No se puede visitar esta página a través de un proxy: con '
            'proxy no se puede garantizar que la conexión vaya a la '
            'dirección pública validada.')
    return _validar_url(url)


class _AdaptadorSeguro(HTTPAdapter):
    """Adaptador de `requests` que solo conecta a destinos públicos.

    `requests` sigue redirecciones llamando a este adaptador en cada salto,
    así que validar aquí cubre la URL inicial y cada redirección sin código
    extra en el llamador. La IP se ancla: la conexión va a la IP que ya se
    validó, no a lo que el DNS devuelva un segundo después (eso cerraría la
    ventana de DNS-rebinding).

    DOS rutas, misma validación (V-05 problema A): `requests` 2.32
    introdujo `get_connection_with_tls_context` y `send()` lo usa desde
    entonces; en 2.31 ese método no existe y `send()` llamaba a
    `get_connection`. Antes solo se sobrescribía el método TLS, así que
    con 2.31 (permitido por `requirements.txt`) la protección quedaba
    inactiva: la comprobación en la 2.34.2 instalada lo confirma, porque
    su `get_connection` es una implementación aparte y obsoleta que NO
    delega en el método TLS, y `send()` solo llama al método TLS. Por
    eso se sobrescriben los dos y se comparte la validación en
    `_ip_validada_sin_proxy`; el mínimo de `requirements.txt` además se
    subió a 2.32 para que la ruta moderna sea la normal y la de 2.31
    quede solo como red de seguridad si alguien instala una 2.31 a mano.
    En la ruta 2.31 no hay objeto `PreparedRequest` al que ponerle la
    cabecera `Host` (esa cabecera la pone urllib3 desde el host del pool,
    la IP): el anclaje y la verificación TLS (SNI y `assert_hostname`
    con el nombre original) sí se conservan; el hosting virtual puede
    servir la página por defecto en esa ruta antigua, otra razón para
    preferir >= 2.32."""

    def get_connection_with_tls_context(self, request, verify, proxies=None, cert=None):
        # Ruta de Requests >= 2.32 (la que usa `send()` en esas versiones).
        url = urlparse(request.url)
        ip = _ip_validada_sin_proxy(request.url, proxies)
        host_params, pool_kwargs = self.build_connection_pool_key_attributes(
            request, verify, cert)
        host_params['host'] = str(ip)
        if url.scheme == 'https':
            # SNI y verificación del certificado siguen usando el nombre
            # original: el certificado es del host, no de su IP.
            pool_kwargs['server_hostname'] = url.hostname
            pool_kwargs['assert_hostname'] = url.hostname
        # Cabecera Host con el nombre original (con puerto si no es el de
        # por defecto): si no, el servidor vería la IP literal y el hosting
        # virtual serviría otra página (o ninguna).
        host_header = url.hostname
        if ':' in host_header:
            host_header = f'[{host_header}]'
        defecto = 443 if url.scheme == 'https' else 80
        if url.port and url.port != defecto:
            host_header += f':{url.port}'
        request.headers['Host'] = host_header
        return self.poolmanager.connection_from_host(
            **host_params, pool_kwargs=pool_kwargs)

    def get_connection(self, url, proxies=None):
        # Ruta de Requests 2.31: `send()` llamaba a este método y el método
        # TLS no existía. Misma validación y mismo anclaje a la IP, sin
        # pasar por `build_connection_pool_key_attributes` (que en 2.31 no
        # existe): el pool se construye directo con la IP, y SNI /
        # verificación del certificado usan el nombre original. La
        # verificación del certificado en sí (`cert_verify`) la hace
        # `send()` después, como en la implementación original de 2.31.
        ip = _ip_validada_sin_proxy(url, proxies)
        partes = urlparse(url)
        pool_kwargs = {}
        if partes.scheme == 'https':
            pool_kwargs['server_hostname'] = partes.hostname
            pool_kwargs['assert_hostname'] = partes.hostname
        return self.poolmanager.connection_from_host(
            host=str(ip), port=partes.port, scheme=partes.scheme,
            pool_kwargs=pool_kwargs)


def sesion_segura():
    """Sesión de `requests` con el adaptador anti-SSRF y pocas redirecciones.

    La usa todo lo que sale a internet en la app (`buscar` aquí y
    `leer_pagina` en `services/research.py`): misma protección en los dos
    sitios, sin duplicar el código.

    Sin proxies (V-05 problema B): una `Session` de `requests` hereda por
    defecto los proxies del entorno (`trust_env=True`), y con proxy es él
    quien resuelve y conecta, rompiendo el anclaje a la IP validada. Por
    eso esta sesión lleva `trust_env=False` (no lee `HTTP_PROXY` /
    `HTTPS_PROXY` ni el resto de ajustes del entorno) y `proxies` vacío.
    Como red de seguridad, el adaptador además rechaza cualquier petición
    que llegue con proxy aunque sea explícito."""
    sesion = requests.Session()
    sesion.trust_env = False
    sesion.proxies = {}
    adaptador = _AdaptadorSeguro(max_retries=0)
    sesion.mount('http://', adaptador)
    sesion.mount('https://', adaptador)
    sesion.max_redirects = MAX_REDIRECCIONES
    return sesion


def _destino(href):
    """URL real de un enlace de resultado de DuckDuckGo.

    Los resultados llegan como `//duckduckgo.com/l/?uddg=<url-codificada>`.
    Si el enlace ya es directo, se devuelve tal cual."""
    if not href:
        return ''
    if href.startswith('//'):
        href = 'https:' + href
    try:
        query = parse_qs(urlparse(href).query)
    except ValueError:
        return href
    uddg = query.get('uddg')
    if uddg:
        return unquote(uddg[0])
    return href


class _ParserResultados(HTMLParser):
    """Extrae (título, url, resumen) de la página HTML de DuckDuckGo.

    Cada resultado es un `a.result__a` (título + enlace) seguido, dentro del
    mismo resultado, de un `a.result__snippet` (resumen). Se emparejan por
    resultado y no por orden global: un resultado SIN snippet se conserva
    con el resumen vacío en vez de descartarse en silencio, y un snippet
    huérfano (sin título antes) se ignora porque no se sabe a qué resultado
    pertenece.

    `estructura_vista` dice si la página tenía la forma esperada de
    DuckDuckGo (algún resultado, algún contenedor de resultados o su mensaje
    de "sin resultados"). Si no se vio nada de eso, la página cambió de
    formato o no es DuckDuckGo, y `buscar()` lo convierte en error en vez
    de devolver [] como si no hubiera resultados."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.resultados = []
        self.estructura_vista = False
        self._en_titulo = False
        self._en_resumen = False
        self._titulo = []
        self._url = ''
        self._resumen = []
        self._pendiente = None  # último resultado creado, a la espera de su snippet

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        clases = attrs.get('class', '').split()
        if tag == 'div' and ('result' in clases or 'results' in clases):
            self.estructura_vista = True
        if tag != 'a':
            return
        if 'result__a' in clases:
            self.estructura_vista = True
            self._en_titulo = True
            self._titulo = []
            self._url = _destino(attrs.get('href', ''))
        elif 'result__snippet' in clases:
            self.estructura_vista = True
            self._en_resumen = True
            self._resumen = []

    def handle_data(self, data):
        if self._en_titulo:
            self._titulo.append(data)
        elif self._en_resumen:
            self._resumen.append(data)
        elif 'No more results' in data:
            # Mensaje de DuckDuckGo cuando la búsqueda no tiene resultados:
            # la página SÍ es DuckDuckGo y el [] es real, no un cambio de formato.
            self.estructura_vista = True

    def handle_endtag(self, tag):
        if tag != 'a':
            return
        if self._en_titulo:
            self._en_titulo = False
            titulo = html_lib.unescape(''.join(self._titulo)).strip()
            if titulo and self._url:
                # Se crea el resultado ya: si no llega snippet, queda con
                # el resumen vacío en vez de perderse.
                self._pendiente = {'titulo': titulo, 'url': self._url, 'resumen': ''}
                self.resultados.append(self._pendiente)
            else:
                self._pendiente = None
            self._titulo, self._url = [], ''
        elif self._en_resumen:
            self._en_resumen = False
            if self._pendiente is not None:
                self._pendiente['resumen'] = html_lib.unescape(''.join(self._resumen)).strip()
            self._resumen = []


def buscar(consulta, max_resultados=MAX_RESULTADOS):
    """Busca en la web y devuelve una lista de dicts (titulo, url, resumen).

    Devuelve [] solo si DuckDuckGo respondió con su página normal y no hay
    resultados. Lanza WebSearchError si no hay internet, si DuckDuckGo
    bloquea la petición, si la respuesta no se puede leer o si la página no
    tiene la forma esperada (DuckDuckGo cambió el HTML): en ese último caso
    devolver [] mentiría, porque el modelo lo presentaría como "sin
    resultados" cuando en realidad la búsqueda no se pudo interpretar. El
    llamador (la herramienta del modelo) convierte el error en texto para
    que el modelo pueda explicarlo al usuario. Un resultado sin resumen se
    devuelve con 'resumen' vacío, no se descarta."""
    consulta = str(consulta or '').strip()
    if not consulta:
        raise WebSearchError('Falta la consulta de búsqueda.')
    try:
        respuesta = sesion_segura().get(
            URL_BASE, params={'q': consulta},
            headers={'User-Agent': _USER_AGENT}, timeout=TIMEOUT,
            stream=True)
    except URLNoPublicaError as exc:
        # No debería pasar (el host de DuckDuckGo es público), pero si el
        # DNS del equipo lo resolviera a algo raro, que sea un error claro.
        raise WebSearchError(f'No se pudo buscar en internet: {exc}') from exc
    except requests.exceptions.TooManyRedirects as exc:
        raise WebSearchError(
            'DuckDuckGo redirigió demasiadas veces y la búsqueda se canceló.') from exc
    except requests.exceptions.RequestException as exc:
        # (D-02) El mensaje en español lo traduce el módulo compartido.
        raise WebSearchError(
            'No se pudo buscar en internet: ' + mensaje_error_http(exc, servicio='DuckDuckGo')) from exc
    # (D-02) El estado HTTP se valida en el módulo compartido: un 403/429
    # es un bloqueo o un límite de DuckDuckGo, no un error genérico.
    try:
        exigir_ok(respuesta, 'DuckDuckGo')
    except RespuestaExternaError as exc:
        raise WebSearchError(str(exc)) from exc
    # [1.6.5 agente D] La respuesta se lee por trozos con tope duro, no con
    # `respuesta.text`: un `Content-Length` declarado enorme se rechaza
    # antes de leer nada y un cuerpo sin `Content-Length` que no terminara
    # nunca se corta al superar el tope (ver `MAX_RESPUESTA_BYTES`).
    try:
        comprobar_content_length(respuesta, MAX_RESPUESTA_BYTES, 'DuckDuckGo')
        datos = leer_bytes_limitados(respuesta, MAX_RESPUESTA_BYTES, 'DuckDuckGo')
    except RespuestaExternaError as exc:
        raise WebSearchError(str(exc)) from exc
    texto = bytes(datos).decode(getattr(respuesta, 'encoding', None) or 'utf-8',
                                errors='replace')
    parser = _ParserResultados()
    try:
        parser.feed(texto)
    except Exception as exc:  # HTML roto: sin resultados, no un crash
        raise WebSearchError(
            'No se pudo leer la respuesta de DuckDuckGo.') from exc
    if not parser.resultados and not parser.estructura_vista:
        raise WebSearchError(
            'DuckDuckGo cambió el formato de su página de resultados y la '
            'búsqueda no se pudo interpretar. Inténtalo de nuevo más tarde.')
    return parser.resultados[:max(1, int(max_resultados))]
