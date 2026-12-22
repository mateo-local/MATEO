"""Validación compartida de respuestas de servicios externos (D-02).

Antes cada módulo validaba a su manera lo que devolvía internet: `downloader`
tenía su `_http_message`, `bot` su `_http_error_summary`, `research` sus
comprobaciones de `Content-Type` y tamaño, y `websearch` sus ramas de
403/429. El mismo fallo (un 429, un JSON roto, una respuesta gigante) se
traducía a cuatro mensajes distintos, y un módulo nuevo tenía que reinventar
las mismas comprobaciones. Ahora viven aquí, en un solo sitio.

Sin dependencias de la app: este módulo no importa nada de `core` ni de
`services` (solo `requests`, que ya es dependencia del proyecto), así que lo
puede importar cualquiera sin ciclos. Los llamadores conservan sus propios
tipos de error (`WebSearchError`, `ResearchError`, `RuntimeError`...): este
módulo solo valida y describe; quien llama decide cómo se presenta el fallo.

Límites: los topes por defecto son generosos para respuestas de API (JSON de
HuggingFace, GitHub o Telegram: KB, rara vez MB). Para cuerpos grandes
(páginas HTML, descargas) cada llamador pasa su propio `max_bytes`.
"""
from __future__ import annotations

import json

import requests
from requests.exceptions import ConnectionError as ReqConnError
from requests.exceptions import RequestException, Timeout

# Tiempo máximo por defecto para una llamada a una API externa (segundos).
# Es el mismo que ya usaban `downloader`, `voice` y `piper_tts` (25 s):
# una API que no responde en ese tiempo no va a responder.
TIMEOUT_API_SEGUNDOS = 25

# Tamaño máximo por defecto de un cuerpo JSON de API. Las respuestas de
# HuggingFace, GitHub y Telegram son KB; 10 MB deja margen de sobra y frena
# a un servidor que devolviera GB de JSON para agotar la memoria.
MAX_JSON_BYTES = 10 * 1024 * 1024


class RespuestaExternaError(ValueError):
    """Una respuesta externa no pasó la validación (estado, tipo o tamaño).

    Es `ValueError` a propósito, como `URLNoPublicaError` en
    `services/websearch.py`: los llamadores la convierten en su propio error
    con un mensaje claro, sin traceback.
    """


def _codigo(exc):
    """Código HTTP de una excepción de `requests`, o None si no lo trae."""
    respuesta = getattr(exc, 'response', None)
    return getattr(respuesta, 'status_code', None) if respuesta is not None else None


def mensaje_error_http(exc, servicio=None):
    """Convierte un error de red/HTTP en un mensaje en español legible.

    `servicio` es el nombre del servicio al que se llamaba
    ('HuggingFace/GitHub', 'DuckDuckGo', 'Telegram'...): solo se usa para
    afinar el consejo (qué puede estar bloqueando). Sin él, el mensaje es
    genérico. Nunca incluye la URL ni el cuerpo de la respuesta: las
    excepciones de `requests` llevan la URL completa y en Telegram esa URL
    lleva el token del bot.
    """
    if isinstance(exc, Timeout):
        return 'La conexión tardó demasiado. Revisa tu internet e inténtalo de nuevo.'
    if isinstance(exc, ReqConnError):
        if servicio:
            return ('No se pudo conectar. Verifica tu conexión a internet o '
                    f'un firewall que bloquee {servicio}.')
        return ('No se pudo conectar. Verifica tu conexión a internet e '
                'inténtalo de nuevo.')
    code = _codigo(exc)
    if code == 401:
        if servicio == 'HuggingFace/GitHub':
            return ('El servidor pidió autenticación (401). Este modelo requiere iniciar sesión '
                    'en HuggingFace y aceptar su licencia; elige otro.')
        return ('El servidor pidió autenticación (401). El recurso requiere '
                'iniciar sesión; elige otro.')
    if code == 403:
        if servicio:
            return (f'El servidor rechazó la petición (403). {servicio} puede estar '
                    'limitando peticiones; espera unos minutos e inténtalo de nuevo.')
        return 'El servidor rechazó la petición (403). Espera unos minutos e inténtalo de nuevo.'
    if code == 404:
        return ('El recurso solicitado no existe (404). Puede que haya cambiado de '
                'nombre o de versión; revisa el enlace e inténtalo de nuevo.')
    if code == 429:
        return 'Demasiadas peticiones (429). Espera 1–2 minutos e inténtalo de nuevo.'
    if code and 500 <= code < 600:
        return f'El servidor devolvió un error interno ({code}). Reintenta en unos momentos.'
    if code:
        return f'Error de respuesta ({code}). Revisa el enlace e inténtalo de nuevo.'
    return 'No se pudo completar la petición. Revisa tu conexión e inténtalo de nuevo.'


def resumen_error_seguro(exc):
    """Resumen seguro de un error de red/HTTP para registrarlo: solo el tipo
    de error y el estado HTTP, NUNCA el mensaje completo de la excepción
    (las de `requests` incluyen la URL, y en Telegram la URL lleva el token
    del bot). Es la versión compartida de lo que antes vivía solo en
    `services/bot.py` como `_http_error_summary`."""
    status = _codigo(exc)
    kind = type(exc).__name__
    if isinstance(exc, Timeout):
        kind = 'Timeout'
    elif isinstance(exc, ReqConnError):
        kind = 'ConnectionError'
    elif isinstance(exc, requests.exceptions.HTTPError):
        kind = 'HTTPError'
    if status:
        return f'{kind} (HTTP {status})'
    return kind


def exigir_ok(respuesta, servicio):
    """Exige una respuesta HTTP correcta o lanza `RespuestaExternaError`.

    Traduce los estados más comunes a mensajes en español con el nombre del
    servicio: un 403/429 es un bloqueo o un límite, no un «error» genérico.
    """
    if respuesta.ok:
        return respuesta
    code = getattr(respuesta, 'status_code', None)
    if code == 403:
        raise RespuestaExternaError(
            f'{servicio} bloqueó la petición en este momento (HTTP 403). '
            'Inténtalo de nuevo más tarde.')
    if code == 429:
        raise RespuestaExternaError(
            f'{servicio} devolvió demasiadas peticiones (HTTP 429). '
            'Inténtalo de nuevo más tarde.')
    if code == 401:
        raise RespuestaExternaError(
            f'{servicio} pidió autenticación (HTTP 401).')
    if code == 404:
        raise RespuestaExternaError(
            f'{servicio} devolvió que el recurso no existe (HTTP 404).')
    if code:
        raise RespuestaExternaError(
            f'{servicio} devolvió un error (HTTP {code}). Inténtalo de nuevo más tarde.')
    raise RespuestaExternaError(
        f'{servicio} devolvió una respuesta no válida.')


def comprobar_content_length(respuesta, max_bytes, servicio):
    """Rechaza una respuesta cuyo `Content-Length` declarado supera el tope.

    El `Content-Length` lo declara el servidor y puede mentir, así que esto
    no sustituye a leer por trozos con tope (`leer_bytes_limitados`): solo
    evita descargar nada cuando el servidor ya avisa de que es demasiado.
    Devuelve el tamaño declarado (0 si no viene).
    """
    largo = (getattr(respuesta, 'headers', None) or {}).get('Content-Length')
    if largo and str(largo).isdigit() and int(largo) > max_bytes:
        raise RespuestaExternaError(
            f'{servicio} es demasiado grande ({int(largo) // 1024} KB).')
    return int(largo) if largo and str(largo).isdigit() else 0


def comprobar_tipo_contenido(respuesta, permitidos, servicio):
    """Exige que el `Content-Type` de la respuesta esté entre los permitidos.

    `permitidos` son subcadenas en minúscula (por ejemplo `'text/html'`):
    el valor real suele llevar `; charset=...` detrás. Sin `Content-Type`
    no se rechaza: algunos servidores no lo mandan y el cuerpo se valida
    después por su contenido.
    """
    tipo = ((getattr(respuesta, 'headers', None) or {}).get('Content-Type') or '').lower()
    if tipo and not any(p in tipo for p in permitidos):
        raise RespuestaExternaError(
            f'{servicio} no es del tipo esperado ({tipo}).')
    return tipo


def leer_json(respuesta, servicio, max_bytes=MAX_JSON_BYTES, esperado=None):
    """Lee y valida el JSON de una respuesta de API.

    Comprueba el tamaño declarado antes de leer y lee el cuerpo por
    trozos con tope duro (`leer_bytes_limitados`): un servidor que no
    declara `Content-Length` o miente en él no puede colar un cuerpo
    gigante —en cuanto se supera `max_bytes` se aborta sin seguir
    leyendo—. Después se decodifica el JSON y —si se pasa `esperado`
    (`dict` o `list`)— se comprueba su forma: una API que devuelve una
    lista cuando se esperaba un diccionario (o un número, o texto) es un
    cambio de formato, no datos. Lanza `RespuestaExternaError` con el
    nombre del servicio en el mensaje.
    """
    comprobar_content_length(respuesta, max_bytes, servicio)
    crudo = leer_bytes_limitados(respuesta, max_bytes, servicio)
    try:
        datos = json.loads(crudo)
    except ValueError as exc:
        raise RespuestaExternaError(
            f'{servicio} devolvió una respuesta que no es JSON válido.') from exc
    if esperado is not None and not isinstance(datos, esperado):
        raise RespuestaExternaError(
            f'{servicio} devolvió un JSON con una forma inesperada '
            f'(se esperaba {esperado.__name__}).')
    return datos


def leer_bytes_limitados(respuesta, max_bytes, servicio):
    """Lee el cuerpo de una respuesta por trozos, con tope duro.

    Una respuesta sin `Content-Length` que no terminara nunca también se
    corta: en cuanto se supera `max_bytes` se lanza `RespuestaExternaError`
    sin seguir leyendo. Devuelve los bytes leídos.
    """
    datos = bytearray()
    try:
        for trozo in respuesta.iter_content(chunk_size=65536):
            if not trozo:
                continue
            datos += trozo
            if len(datos) > max_bytes:
                raise RespuestaExternaError(
                    f'{servicio} es demasiado grande para leerlo '
                    f'(más de {max_bytes // 1024} KB).')
    except RequestException as exc:
        raise RespuestaExternaError(
            f'Se cortó la descarga de {servicio} ({type(exc).__name__}).') from exc
    return bytes(datos)
