"""Jarvis «Iron Man» (1.7.41): OBS, clic por descripción, piloto de
navegador, presencia local y preparar la PC.

Backend puro y testeable sin Windows ni hardware: todo lo que toca
el mundo real entra inyectado (cliente OBS, ejecutor de clic,
ejecutor de navegador, inactividad/señales de presencia, ejecutor
de acciones de preparación). Sin dependencias nuevas: el cliente
OBS WebSocket v5 habla RFC 6455 con `socket` de la stdlib y SOLO
contra 127.0.0.1 (el puerto sí es configurable, 4455 por defecto).

Reglas de la casa, impuestas en código como en el resto de MATEO:

· Confirmación por canal en el backend, la de siempre
  (`core.control_pc.registrar_solicitud_confirmacion` /
  `consumir_autorizacion`): el «sí» tiene que ser real, del canal
  de origen de la orden (voz admite gesto), de un solo uso y con
  caducidad. Aquí no hay ningún parámetro `confirmado` que el
  modelo pueda poner en True para saltársela. Exigen confirmación:
  iniciar/detener el stream de OBS (siempre), el clic por
  descripción (siempre, antes de clicar), CADA paso del piloto de
  navegador (aprobación paso a paso) y ejecutar un plan de
  preparar la PC. Cambiar de escena y empezar/parar la grabación
  en OBS no la exigen: son locales y reversibles al momento.
· Detección determinista y conservadora, frase completa anclada
  como en `jarvis_ojos`: ante la duda devuelve None y responde el
  modelo como siempre. Nada de esto se dispara por una palabra
  suelta en mitad de una conversación.
· Sin Fortnite: ningún plan de preparación lo abre ni lo menciona
  como acción, y pedir «prepárame la PC para Fortnite» se rechaza
  en código. Optimizador PC cubre Fortnite; Jarvis no.
· Sin nube y opt-in: OBS solo en loopback y su contraseña nunca
  sale en `estado()`, en `repr()` ni en los motivos de error; la
  presencia no clasifica nada si no está activada expresamente y
  nunca actúa sola (no recibe ningún ejecutor); las rutinas de
  preparación solo SUGIEREN con patrón real (>= 3 días distintos,
  como `jarvis_rutinas_aprendidas`) y nunca ejecutan solas.
· Honestidad: si OBS no está abierto, si falta el ejecutor de clic
  o de navegador, o si una señal de presencia no existe, se dice
  tal cual. No se finge ningún éxito.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import ipaddress
import json
import math
import os
import re
import socket
import struct
import time
import unicodedata
import uuid
from datetime import datetime
from urllib.parse import urlparse

from core.control_pc import (
    canales_para_origen,
    canal_origen_actual,
    consumir_autorizacion,
    cancelar_solicitud,
    registrar_solicitud_confirmacion,
)
from services.jarvis import detectar_activacion, normalizar

MAX_TEXTO_ORDEN = 500
MAX_ESCENA = 100
MAX_DESCRIPCION_CLIC = 120
MAX_DESTINO = 300
MAX_CONSULTA = 200

# ------------------------------------------------------------------ texto
_PUNTUACION_BORDE = '¿?¡!.,;:"\'«»()[]{}<>'
_PREFIJOS = (
    ('por', 'favor'), ('quiero', 'que'), ('necesito', 'que'),
    ('a', 'ver'), ('oye',), ('hey',), ('hola',), ('puedes',),
    ('podrias',), ('dime',), ('porfa',), ('jarvis',),
)
_COLAS = (('por', 'favor'), ('ahora', 'mismo'), ('ahora',), ('porfa',))


def _suave_token(token):
    """Token para casar patrones: minúsculas, sin acentos (ñ→n) y
    sin puntuación de borde, pero conservando la interna para que
    «youtube.com» o una URL sigan siendo un solo token."""
    limpio = unicodedata.normalize('NFKD', str(token or ''))
    limpio = ''.join(c for c in limpio if not unicodedata.combining(c))
    return limpio.lower().strip(_PUNTUACION_BORDE)


def _preparar_texto(texto):
    """(suave, tokens_originales, tokens_suaves) sin palabra de
    activación, muletillas de arranque ni colas de cortesía. Los
    tokens originales conservan mayúsculas y acentos: el nombre de
    una escena de OBS o una URL no se pueden reconstruir desde la
    forma normalizada."""
    original = str(texto or '').strip()
    if not original or len(original) > MAX_TEXTO_ORDEN:
        return '', [], []
    _activado, resto = detectar_activacion(original)
    originales, suaves = [], []
    for token in resto.split():
        suave = _suave_token(token)
        if suave:
            originales.append(token.strip(_PUNTUACION_BORDE))
            suaves.append(suave)
    cambio = True
    while cambio and suaves:
        cambio = False
        for prefijo in _PREFIJOS:
            n = len(prefijo)
            if tuple(suaves[:n]) == prefijo and len(suaves) > n:
                originales, suaves = originales[n:], suaves[n:]
                cambio = True
                break
    cambio = True
    while cambio and suaves:
        cambio = False
        for cola in _COLAS:
            n = len(cola)
            if tuple(suaves[-n:]) == cola and len(suaves) > n:
                originales, suaves = originales[:-n], suaves[:-n]
                cambio = True
                break
    return ' '.join(suaves), originales, suaves


def _argumento(suave, originales, coincidencia, grupo=1):
    """Argumento capturado en la forma suave, reconstruido desde
    los tokens originales (mismo número de palabras)."""
    capturado = coincidencia.group(grupo) or ''
    indice = suave[:coincidencia.start(grupo)].count(' ')
    palabras = len(capturado.split())
    if 0 <= indice < len(originales) and palabras:
        trozo = originales[indice:indice + palabras]
        if len(trozo) == palabras:
            return ' '.join(trozo).strip(_PUNTUACION_BORDE + ' ')
    return capturado.strip()


_INICIAR = (r'(?:inicia|iniciar|inicies|empieza|empezar|empieces|'
            r'comienza|comenzar|comiences|arranca|arrancar|arranques)')
_DETENER = (r'(?:deten|detener|detengas|para|parar|pares|termina|'
            r'terminar|termines|finaliza|finalizar|finalices)')
_CAMBIAR = r'(?:cambia|cambiar|cambies|pon|poner|pongas|pasa|pasar|pases)'

_PATRONES_PRESENCIA = (
    (re.compile(r'^(?:sabes si |detecta si |dime si )?estoy en casa$'),
     'presencia_consultar'),
    (re.compile(r'^(?:activa|activar|actives|enciende|encender) '
                r'(?:la )?(?:deteccion de )?presencia$'),
     'presencia_activar'),
    (re.compile(r'^(?:desactiva|desactivar|desactives|apaga|apagar) '
                r'(?:la )?(?:deteccion de )?presencia$'),
     'presencia_desactivar'),
)

_PATRON_PREPARAR_PARA = re.compile(
    r'^prepara(?:me)? (?:la|mi) pc para (.+)$')
_PATRON_PREPARAR = re.compile(r'^prepara(?:me)? (?:la|mi) pc$')
_PATRON_MODO = re.compile(
    r'^(?:(?:pon|ponme|activa|activar|quiero) (?:el )?)?'
    r'modo (stream|estudio|fortnite)$')
_PATRON_PREPARAR_STREAM = re.compile(
    r'^prepara(?:me)? (?:el |para el )?(?:stream|directo)$')
_PATRON_PREPARAR_ESTUDIO = re.compile(
    r'^prepara(?:me)? (?:para estudiar|el estudio)$')

_PATRONES_OBS_ESCENA = (
    re.compile(r'^(?:en obs )?' + _CAMBIAR +
               r' (?:a )?(?:la )?escena (?:a |de |del )?(.+)$'),
    re.compile(r'^(?:en obs )?' + _CAMBIAR +
               r' de escena a (.+)$'),
)
_PATRON_OBS_STREAM_INICIAR = re.compile(
    r'^(?:en obs )?(?:' + _INICIAR +
    r'|prende|prender|enciende|encender) (?:el |la )?'
    r'(?:stream|directo|transmision|live)(?: en obs)?$')
_PATRON_OBS_STREAM_SALIR = re.compile(
    r'^(?:sal|salir|salgas) en vivo(?: en obs)?$')
_PATRON_OBS_STREAM_DETENER = re.compile(
    r'^(?:en obs )?(?:' + _DETENER +
    r'|corta|cortar|cortes|apaga|apagar) (?:el |la )?'
    r'(?:stream|directo|transmision|live)(?: en obs)?$')
_PATRON_OBS_GRABACION_INICIAR = re.compile(
    r'^(?:en obs )?(?:' + _INICIAR +
    r') (?:a grabar|la grabacion|a la grabacion)(?: en obs)?$')
_PATRON_OBS_GRABACION_DETENER = re.compile(
    r'^(?:en obs )?(?:' + _DETENER +
    r'|deja de grabar|para de grabar) (?:la )?grabacion'
    r'(?: en obs)?$')
_PATRON_OBS_GRABACION_DETENER2 = re.compile(
    r'^(?:en obs )?(?:deja|para) de grabar(?: en obs)?$')

_PATRON_CLIC = re.compile(
    r'^(?:pica|picar|piques|haz clic|hacer clic|hagas clic|'
    r'da clic|dar clic|cliquea|cliquear) '
    r'(?:en |sobre )?(?:donde dice |el boton |la opcion |'
    r'el enlace |el link )?(.+)$')
_PATRON_CLIC_BOTON = re.compile(
    r'^(?:presiona|presionar|pulsa|pulsar|aprieta|apretar|toca|'
    r'tocar) (?:en |sobre )?(?:donde dice|el boton|la opcion|'
    r'el enlace) (.+)$')
_DESCRIPCIONES_VAGAS = frozenset({
    'ahi', 'alli', 'eso', 'esto', 'este', 'ese', 'aqui', 'alla',
    'el boton', 'la opcion', 'eso de ahi',
})

_PATRON_NAV_ABRIR_PAGINA = re.compile(
    r'^(?:abre|abrir|abras|entra|entrar|entres|ve|ir|vayas) '
    r'(?:a )?(?:la )?(?:pagina|web|sitio)(?: de| del)? (.+)$')
_PATRON_NAV_ABRIR_EN = re.compile(
    r'^(?:abre|abrir|abras) (.+) en el navegador$')
_PATRON_NAV_BUSCAR_EN = re.compile(
    r'^(?:busca|buscar|busques|googlea|googlear) en '
    r'(?:el navegador|internet|la web) (.+)$')
_PATRON_NAV_BUSCAR = re.compile(
    r'^(?:busca|buscar|busques|googlea|googlear) (.+) en '
    r'(?:el navegador|internet|la web)$')


def detectar_orden_ironman(texto):
    """Orden Iron Man determinista de la frase, o None.

    Devuelve un dict con `tipo` y los datos de la orden (ver la
    cabecera del módulo para la lista), `confirmacion_requerida`
    según la regla de cada tipo y `texto` con la frase original.
    `{'tipo': 'aclarar', 'motivo': ...}` cuando la intención es
    clara pero falta el dato (p. ej. «pica ahí»);
    `{'tipo': 'rechazado', 'motivo': ...}` para lo que Jarvis no
    hace (preparar la PC para Fortnite). Frase que no es una de
    estas órdenes: None, y responde el modelo como siempre.
    Acepta la palabra de activación delante («MATEO, modo
    stream») aunque lo normal es que ya venga quitada."""
    original = str(texto or '').strip()
    suave, originales, _suaves = _preparar_texto(original)
    if not suave:
        return None

    def orden(tipo, confirmacion=False, **datos):
        salida = {'tipo': tipo,
                  'confirmacion_requerida': confirmacion,
                  'texto': original}
        salida.update(datos)
        return salida

    for patron, tipo in _PATRONES_PRESENCIA:
        if patron.match(suave):
            return orden(tipo)

    coincidencia = _PATRON_PREPARAR_PARA.match(suave)
    if coincidencia:
        destino = normalizar(
            _argumento(suave, originales, coincidencia))
        if 'fortnite' in destino:
            return orden(
                'rechazado',
                motivo='Jarvis no prepara la PC para Fortnite, '
                       'Mateo: de Fortnite se encarga Optimizador '
                       'PC. Puedo preparar el modo stream o el '
                       'modo estudio.')
        if destino in ('stream', 'el stream', 'directo',
                       'el directo', 'transmitir'):
            return orden('preparar_pc', True, modo='stream')
        if destino in ('estudio', 'estudiar', 'el estudio',
                       'la escuela', 'la tarea'):
            return orden('preparar_pc', True, modo='estudio')
        return orden(
            'aclarar',
            motivo='No sé preparar la PC para eso, Mateo. Los '
                   'modos que tengo son stream, estudio o la '
                   'preparación general («prepárame la PC»).')
    if _PATRON_PREPARAR.match(suave):
        return orden('preparar_pc', True, modo='general')
    coincidencia = _PATRON_MODO.match(suave)
    if coincidencia:
        modo = coincidencia.group(1)
        if modo == 'fortnite':
            return orden(
                'rechazado',
                motivo='No hay modo Fortnite en Jarvis, Mateo: de '
                       'Fortnite se encarga Optimizador PC. Tengo '
                       'modo stream y modo estudio.')
        return orden('preparar_pc', True, modo=modo)
    if _PATRON_PREPARAR_STREAM.match(suave):
        return orden('preparar_pc', True, modo='stream')
    if _PATRON_PREPARAR_ESTUDIO.match(suave):
        return orden('preparar_pc', True, modo='estudio')

    for patron in _PATRONES_OBS_ESCENA:
        coincidencia = patron.match(suave)
        if coincidencia:
            escena = _argumento(suave, originales, coincidencia)
            if normalizar(escena).endswith(' en obs'):
                escena = escena[:len(escena) - len(' en obs')] \
                    .strip()
            if not escena or len(escena) > MAX_ESCENA:
                return orden(
                    'aclarar',
                    motivo='¿A qué escena de OBS cambio, Mateo? '
                           'Dime el nombre tal cual lo tienes en '
                           'OBS.')
            return orden('obs_escena', escena=escena)
    if _PATRON_OBS_STREAM_INICIAR.match(suave) or \
            _PATRON_OBS_STREAM_SALIR.match(suave):
        return orden('obs_stream_iniciar', True)
    if _PATRON_OBS_STREAM_DETENER.match(suave):
        return orden('obs_stream_detener', True)
    if _PATRON_OBS_GRABACION_INICIAR.match(suave):
        return orden('obs_grabacion_iniciar')
    if _PATRON_OBS_GRABACION_DETENER.match(suave) or \
            _PATRON_OBS_GRABACION_DETENER2.match(suave):
        return orden('obs_grabacion_detener')

    for patron in (_PATRON_CLIC, _PATRON_CLIC_BOTON):
        coincidencia = patron.match(suave)
        if coincidencia:
            descripcion = _argumento(
                suave, originales, coincidencia).strip(' "\'«»')
            if normalizar(descripcion) in _DESCRIPCIONES_VAGAS \
                    or not descripcion:
                return orden(
                    'aclarar',
                    motivo='¿Dónde pico exactamente, Mateo? Dime '
                           'qué dice el botón o el enlace, por '
                           'ejemplo «pica donde dice Guardar».')
            if len(descripcion) > MAX_DESCRIPCION_CLIC:
                return orden(
                    'aclarar',
                    motivo='Esa descripción es demasiado larga '
                           'para buscarla en pantalla, Mateo. '
                           'Dime solo el texto del botón o del '
                           'enlace.')
            return orden('clic', True, descripcion=descripcion)

    for patron, tipo, campo, tope in (
            (_PATRON_NAV_ABRIR_PAGINA, 'navegador_abrir',
             'destino', MAX_DESTINO),
            (_PATRON_NAV_ABRIR_EN, 'navegador_abrir',
             'destino', MAX_DESTINO),
            (_PATRON_NAV_BUSCAR_EN, 'navegador_buscar',
             'consulta', MAX_CONSULTA),
            (_PATRON_NAV_BUSCAR, 'navegador_buscar',
             'consulta', MAX_CONSULTA)):
        coincidencia = patron.match(suave)
        if coincidencia:
            valor = _argumento(suave, originales, coincidencia)
            if not valor or len(valor) > tope:
                return orden(
                    'aclarar',
                    motivo='¿Qué página o qué búsqueda es, Mateo? '
                           'Dímelo corto, por ejemplo «abre la '
                           'página youtube.com» o «busca en el '
                           'navegador recetas de tacos».')
            return orden(tipo, True, **{campo: valor})
    return None


# ------------------------------------------------------- confirmación
def _hash_corto(datos):
    crudo = json.dumps(datos, sort_keys=True, ensure_ascii=False,
                       default=str).encode('utf-8')
    return hashlib.sha256(crudo).hexdigest()[:16]


def _pedir_o_consumir(clave, pregunta, canal):
    """('autorizado'|'pendiente'|'sin_canal', texto).

    Consume la autorización backend de `clave` si el «sí» real ya
    llegó por un canal válido; si no, registra la solicitud ligada
    al canal de origen y devuelve la pregunta. Sin canal
    verificable no registra nada (fail-closed, como control_pc)."""
    if consumir_autorizacion(clave):
        return 'autorizado', ''
    origen = canal if canal is not None else canal_origen_actual()
    if not canales_para_origen(origen):
        return 'sin_canal', (
            'No puedo pedir esa confirmación sin saber de qué '
            'canal viene la orden (voz, chat o teléfono), así que '
            'no la registro ni ejecuto nada. Pídemelo directamente '
            'por voz, por el chat o desde tu teléfono emparejado.')
    registrar_solicitud_confirmacion(clave, pregunta, canal=origen)
    return 'pendiente', pregunta


def _interpretar_resultado(resultado, respuesta_ok):
    """Normaliza lo que devuelve un ejecutor inyectado: dict con
    `ok`/`respuesta`|`motivo`, bool, str (estilo control_pc: un
    texto que empieza por «error»/«no pude» es fallo) o None
    (éxito mudo). Devuelve (ok, respuesta)."""
    if isinstance(resultado, dict):
        ok = bool(resultado.get('ok', True))
        respuesta = str(resultado.get('respuesta')
                        or resultado.get('motivo') or '').strip()
        return ok, respuesta or (respuesta_ok if ok else
                                 'No se pudo hacer.')
    if isinstance(resultado, bool):
        return resultado, (respuesta_ok if resultado
                           else 'No se pudo hacer.')
    if resultado is None:
        return True, respuesta_ok
    texto = str(resultado).strip()
    if not texto:
        return True, respuesta_ok
    if texto.lower().startswith(('error', 'no pude', 'no se pudo',
                                  'no encontré', 'no encontre')):
        return False, texto
    return True, texto


# ------------------------------------------------------------ cliente OBS
OBS_HOST = '127.0.0.1'          # fijo: OBS solo en esta PC
OBS_PUERTO_DEFECTO = 4455
OBS_TIMEOUT_DEFECTO = 2.0
OBS_TIMEOUT_MAX = 10.0
_WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
_WS_MAX_PAYLOAD = 1024 * 1024  # una respuesta de OBS no pasa de aquí
_WS_MAX_MENSAJES = 50           # eventos/respuestas ajenas tolerados
_WS_MAX_CABECERA = 16 * 1024


class ErrorOBS(Exception):
    """Fallo honesto del cliente OBS. El mensaje es hablable y
    nunca contiene la contraseña."""


def _codificar_frame(payload, opcode=0x1, mascara=None):
    """Frame cliente RFC 6455: siempre enmascarado, como manda el
    protocolo para clientes."""
    datos = payload if isinstance(payload, bytes) \
        else str(payload).encode('utf-8')
    mascara = mascara if mascara is not None else os.urandom(4)
    cabecera = bytearray([0x80 | opcode])
    if len(datos) < 126:
        cabecera.append(0x80 | len(datos))
    elif len(datos) <= 0xFFFF:
        cabecera.append(0x80 | 126)
        cabecera += struct.pack('>H', len(datos))
    else:
        cabecera.append(0x80 | 127)
        cabecera += struct.pack('>Q', len(datos))
    cabecera += mascara
    enmascarado = bytes(b ^ mascara[i % 4]
                        for i, b in enumerate(datos))
    return bytes(cabecera) + enmascarado


class _ConexionWS:
    """WebSocket cliente mínimo sobre un socket ya conectado:
    handshake, frames de texto con fragmentación, ping/pong y
    cierre, con tope de tamaño y fecha límite global."""

    def __init__(self, sock, limite):
        self._sock = sock
        self._limite = limite          # time.monotonic() límite
        self._buffer = bytearray()
        self.codigo_cierre = None

    def _restante(self):
        restante = self._limite - time.monotonic()
        if restante <= 0:
            raise ErrorOBS(
                'OBS tardó demasiado en responder y corté la '
                'espera. ¿Está OBS abierto y sin colgar?')
        return restante

    def _leer(self, n):
        while len(self._buffer) < n:
            self._sock.settimeout(self._restante())
            try:
                trozo = self._sock.recv(max(4096, n - len(self._buffer)))
            except (socket.timeout, TimeoutError):
                raise ErrorOBS(
                    'OBS tardó demasiado en responder y corté la '
                    'espera. ¿Está OBS abierto y sin colgar?')
            except OSError:
                raise ErrorOBS(
                    'Se cortó la conexión con OBS a mitad de la '
                    'conversación. No doy la acción por hecha.')
            if not trozo:
                raise ErrorOBS(
                    'OBS cerró la conexión sin responder. No doy '
                    'la acción por hecha.')
            self._buffer += trozo
        salida = bytes(self._buffer[:n])
        del self._buffer[:n]
        return salida

    def handshake(self, puerto):
        clave = base64.b64encode(os.urandom(16)).decode('ascii')
        peticion = (
            'GET / HTTP/1.1\r\n'
            f'Host: {OBS_HOST}:{puerto}\r\n'
            'Upgrade: websocket\r\n'
            'Connection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {clave}\r\n'
            'Sec-WebSocket-Version: 13\r\n'
            'Sec-WebSocket-Protocol: obswebsocket.json\r\n'
            '\r\n').encode('ascii')
        try:
            self._sock.settimeout(self._restante())
            self._sock.sendall(peticion)
        except OSError:
            raise ErrorOBS(
                'No pude hablar con OBS en esta PC. ¿Está OBS '
                'abierto con el servidor WebSocket activado '
                '(Herramientas → Ajustes del servidor WebSocket)?')
        cabecera = bytearray()
        while b'\r\n\r\n' not in cabecera:
            if len(cabecera) > _WS_MAX_CABECERA:
                raise ErrorOBS(
                    'Lo que responde en el puerto de OBS no parece '
                    'OBS WebSocket. No sigo.')
            cabecera += self._leer(1)
        resto = cabecera.split(b'\r\n\r\n', 1)[1]
        if resto:
            self._buffer = bytearray(resto) + self._buffer
        lineas = cabecera.decode('iso-8859-1').split('\r\n')
        if not lineas or ' 101 ' not in (lineas[0] + ' '):
            raise ErrorOBS(
                'OBS no aceptó la conexión WebSocket. Revisa que '
                'el servidor WebSocket de OBS esté activado y que '
                'el puerto sea el correcto.')
        cabeceras = {}
        for linea in lineas[1:]:
            if ':' in linea:
                nombre, valor = linea.split(':', 1)
                cabeceras[nombre.strip().lower()] = valor.strip()
        esperado = base64.b64encode(hashlib.sha1(
            (clave + _WS_GUID).encode('ascii')).digest()
        ).decode('ascii')
        if cabeceras.get('sec-websocket-accept') != esperado:
            raise ErrorOBS(
                'La respuesta del puerto de OBS no es un handshake '
                'WebSocket válido. No sigo, por si no es OBS.')
        protocolo = cabeceras.get('sec-websocket-protocol')
        if protocolo and protocolo != 'obswebsocket.json':
            raise ErrorOBS(
                'OBS respondió con un subprotocolo que no entiendo '
                f'({protocolo[:40]}). No sigo.')

    def enviar_texto(self, texto):
        try:
            self._sock.settimeout(self._restante())
            self._sock.sendall(_codificar_frame(texto))
        except ErrorOBS:
            raise
        except OSError:
            raise ErrorOBS(
                'Se cortó la conexión con OBS al enviar. No doy '
                'la acción por hecha.')

    def _enviar_control(self, opcode, payload=b''):
        try:
            self._sock.settimeout(self._restante())
            self._sock.sendall(_codificar_frame(payload, opcode))
        except (OSError, ErrorOBS):
            pass  # pong/cierre de cortesía: si falla, ya da igual

    def recibir_texto(self):
        """Siguiente mensaje de texto completo. Responde a los
        ping, junta fragmentos y convierte el cierre en ErrorOBS
        con su código (la autenticación fallida de OBS es 4009)."""
        fragmentos = []
        tamano = 0
        while True:
            b0, b1 = self._leer(2)
            fin = bool(b0 & 0x80)
            if b0 & 0x70:
                raise ErrorOBS(
                    'OBS mandó un frame WebSocket con extensiones '
                    'que no entiendo. Corto la conexión.')
            opcode = b0 & 0x0F
            if b1 & 0x80:
                raise ErrorOBS(
                    'El servidor mandó un frame enmascarado, que '
                    'en WebSocket solo hacen los clientes. Corto '
                    'por si no es OBS.')
            largo = b1 & 0x7F
            if largo == 126:
                largo = struct.unpack('>H', self._leer(2))[0]
            elif largo == 127:
                largo = struct.unpack('>Q', self._leer(8))[0]
            if largo > _WS_MAX_PAYLOAD:
                raise ErrorOBS(
                    'OBS mandó un mensaje demasiado grande y lo '
                    'descarté. No doy la acción por hecha.')
            payload = self._leer(largo) if largo else b''
            if opcode == 0x9:            # ping -> pong
                self._enviar_control(0xA, payload)
                continue
            if opcode == 0xA:            # pong: ignorar
                continue
            if opcode == 0x8:            # cierre
                codigo = struct.unpack('>H', payload[:2])[0] \
                    if len(payload) >= 2 else None
                self.codigo_cierre = codigo
                if codigo == 4009:
                    raise ErrorOBS(
                        'OBS rechazó la contraseña del servidor '
                        'WebSocket. Revisa la que tienes en OBS '
                        '(Herramientas → Ajustes del servidor '
                        'WebSocket) y la guardada en MATEO; no he '
                        'ejecutado nada.')
                raise ErrorOBS(
                    'OBS cerró la conexión'
                    + (f' (código {codigo})' if codigo else '')
                    + '. No doy la acción por hecha.')
            if opcode not in (0x0, 0x1):
                raise ErrorOBS(
                    'OBS mandó un tipo de mensaje WebSocket que '
                    'no entiendo. Corto la conexión.')
            if opcode == 0x1 and fragmentos:
                raise ErrorOBS(
                    'OBS mezcló mensajes WebSocket a medias. '
                    'Corto la conexión.')
            if opcode == 0x0 and not fragmentos:
                raise ErrorOBS(
                    'OBS mandó la continuación de un mensaje que '
                    'no empezó. Corto la conexión.')
            fragmentos.append(payload)
            tamano += len(payload)
            if tamano > _WS_MAX_PAYLOAD:
                raise ErrorOBS(
                    'OBS mandó un mensaje demasiado grande y lo '
                    'descarté. No doy la acción por hecha.')
            if fin:
                try:
                    return b''.join(fragmentos).decode('utf-8')
                except UnicodeDecodeError:
                    raise ErrorOBS(
                        'OBS mandó texto que no es UTF-8 válido. '
                        'No doy la acción por hecha.')

    def cerrar(self):
        self._enviar_control(0x8, struct.pack('>H', 1000))
        try:
            self._sock.close()
        except OSError:
            pass


def _autenticacion_obs(password, salt, challenge):
    """Respuesta de autenticación de OBS WebSocket v5:
    base64(sha256(base64(sha256(password+salt)) + challenge))."""
    secreto = base64.b64encode(hashlib.sha256(
        (password + salt).encode('utf-8')).digest()).decode('ascii')
    return base64.b64encode(hashlib.sha256(
        (secreto + challenge).encode('utf-8')).digest()
    ).decode('ascii')


class ClienteOBS:
    """Cliente OBS WebSocket v5, solo 127.0.0.1, sin dependencias.

    `puerto` configurable (4455 por defecto); el host NO: OBS de
    otra máquina no se controla desde aquí. `password` es la del
    servidor WebSocket de OBS (puede ir vacía si OBS no pide
    autenticación) y nunca aparece en `estado_configuracion()`,
    en `repr()` ni en errores. `timeout` corto (2 s por defecto,
    tope 10 s) para toda la conversación, no por mensaje.
    `socket_factory(host, puerto, timeout)` es inyectable para
    tests; por defecto `socket.create_connection`.

    Cada método abre una conexión, se identifica, pide y cierra:
    sin estado persistente que se quede colgado si OBS se cierra.
    Todos devuelven dict con `ok` y, si falla, `motivo` hablable;
    ninguno finge éxito si OBS no está abierto."""

    def __init__(self, puerto=OBS_PUERTO_DEFECTO, password='',
                 timeout=OBS_TIMEOUT_DEFECTO, socket_factory=None):
        if isinstance(puerto, bool) or not isinstance(puerto, int) \
                or not 1 <= puerto <= 65535:
            raise ValueError(
                f'puerto OBS no válido: {puerto!r} (1-65535)')
        if isinstance(timeout, bool) \
                or not isinstance(timeout, (int, float)) \
                or not math.isfinite(timeout) \
                or not 0 < timeout <= OBS_TIMEOUT_MAX:
            raise ValueError(
                f'timeout OBS no válido: {timeout!r} '
                f'(>0 y <={OBS_TIMEOUT_MAX:g} s)')
        self._puerto = puerto
        self._password = str(password or '')
        self._timeout = float(timeout)
        self._socket_factory = socket_factory

    def __repr__(self):
        return (f'ClienteOBS(host={OBS_HOST!r}, '
                f'puerto={self._puerto}, '
                f'con_password={bool(self._password)})')

    def estado_configuracion(self):
        """Configuración sin secretos: la contraseña solo como
        sí/no, jamás su valor."""
        return {'host': OBS_HOST, 'puerto': self._puerto,
                'tiene_password': bool(self._password),
                'timeout': self._timeout}

    # ------------------------------------------------------ sesión
    def _conectar(self):
        limite = time.monotonic() + self._timeout
        factory = self._socket_factory or (
            lambda host, puerto, timeout: socket.create_connection(
                (host, puerto), timeout=timeout))
        try:
            sock = factory(OBS_HOST, self._puerto, self._timeout)
        except (ConnectionRefusedError, TimeoutError,
                socket.timeout):
            raise ErrorOBS(
                'OBS no parece abierto en esta PC (nadie responde '
                f'en {OBS_HOST}:{self._puerto}). Abre OBS y activa '
                'su servidor WebSocket en Herramientas → Ajustes '
                'del servidor WebSocket; no he ejecutado nada.')
        except OSError:
            raise ErrorOBS(
                'No pude conectar con OBS en esta PC '
                f'({OBS_HOST}:{self._puerto}). ¿Está OBS abierto '
                'con el servidor WebSocket activado?')
        conexion = _ConexionWS(sock, limite)
        try:
            conexion.handshake(self._puerto)
            self._identificarse(conexion)
        except Exception:
            conexion.cerrar()
            raise
        return conexion

    def _recibir_json(self, conexion):
        for _ in range(_WS_MAX_MENSAJES):
            texto = conexion.recibir_texto()
            try:
                mensaje = json.loads(texto)
            except ValueError:
                raise ErrorOBS(
                    'OBS mandó un mensaje que no es JSON válido. '
                    'No doy la acción por hecha.')
            if isinstance(mensaje, dict) \
                    and isinstance(mensaje.get('op'), int):
                return mensaje
            raise ErrorOBS(
                'OBS mandó un mensaje sin el formato esperado. '
                'No doy la acción por hecha.')
        raise ErrorOBS(
            'OBS mandó demasiados mensajes seguidos sin responder '
            'a lo pedido. Corto la conexión.')

    def _identificarse(self, conexion):
        hello = self._recibir_json(conexion)
        if hello.get('op') != 0:
            raise ErrorOBS(
                'Lo que responde en el puerto de OBS no saluda '
                'como OBS WebSocket v5. No sigo.')
        datos = hello.get('d') if isinstance(hello.get('d'), dict) \
            else {}
        identificacion = {'rpcVersion': 1, 'eventSubscriptions': 0}
        autenticacion = datos.get('authentication')
        if isinstance(autenticacion, dict):
            if not self._password:
                raise ErrorOBS(
                    'OBS pide contraseña para su servidor '
                    'WebSocket y en MATEO no hay ninguna guardada. '
                    'Guárdala en los ajustes de Jarvis o quita la '
                    'autenticación en OBS; no he ejecutado nada.')
            salt = str(autenticacion.get('salt') or '')
            challenge = str(autenticacion.get('challenge') or '')
            if not salt or not challenge:
                raise ErrorOBS(
                    'OBS pidió autenticación con datos incompletos. '
                    'No sigo.')
            identificacion['authentication'] = _autenticacion_obs(
                self._password, salt, challenge)
        conexion.enviar_texto(json.dumps(
            {'op': 1, 'd': identificacion}))
        respuesta = self._recibir_json(conexion)
        if respuesta.get('op') != 2:
            raise ErrorOBS(
                'OBS no confirmó la identificación WebSocket. '
                'No he ejecutado nada.')

    def _pedir_en(self, conexion, tipo, datos=None):
        """Una petición op 6 en una sesión ya identificada.
        Devuelve (datos_respuesta, codigo, comentario): con
        codigo None la petición salió bien según OBS."""
        identificador = uuid.uuid4().hex
        cuerpo = {'requestType': tipo, 'requestId': identificador}
        if datos is not None:
            cuerpo['requestData'] = datos
        conexion.enviar_texto(json.dumps({'op': 6, 'd': cuerpo}))
        for _ in range(_WS_MAX_MENSAJES):
            mensaje = self._recibir_json(conexion)
            if mensaje.get('op') == 5:
                continue               # evento: no es la respuesta
            if mensaje.get('op') != 7:
                continue
            respuesta = mensaje.get('d') \
                if isinstance(mensaje.get('d'), dict) else {}
            if respuesta.get('requestId') != identificador:
                continue               # respuesta de otra petición
            estado = respuesta.get('requestStatus') \
                if isinstance(respuesta.get('requestStatus'), dict) \
                else {}
            if estado.get('result') is True:
                datos_respuesta = respuesta.get('responseData')
                return (datos_respuesta
                        if isinstance(datos_respuesta, dict) else {},
                        None, '')
            codigo = estado.get('code')
            comentario = str(estado.get('comment') or '').strip()
            comentario = ''.join(
                c for c in comentario if c.isprintable())[:200]
            return {}, codigo if isinstance(codigo, int) else -1, \
                comentario
        raise ErrorOBS(
            'OBS no respondió a la petición y corté la espera. '
            'No doy la acción por hecha.')

    # Peticiones de solo lectura que `pedir` deja pasar. Las que
    # actúan (StartStream, SetStreamServiceSettings…) NO están:
    # el stream va por `ejecutar_stream_obs` con confirmación y
    # la configuración de OBS no se toca desde Jarvis.
    _PETICIONES_LECTURA = frozenset({
        'GetVersion', 'GetStats', 'GetSceneList',
        'GetCurrentProgramScene', 'GetStreamStatus',
        'GetRecordStatus', 'GetSceneItemList', 'GetInputList',
        'GetProfileList', 'GetSceneCollectionList',
    })

    def pedir(self, tipo, datos=None):
        """Petición de SOLO LECTURA a OBS: {'ok', 'datos',
        'codigo', 'motivo'}. Allowlist cerrada de tipos Get*:
        pedir('StartStream') o pedir('SetStreamServiceSettings')
        se rechaza sin enviar nada, para que esta puerta no sea
        un atajo que salte la confirmación del stream ni toque
        la configuración/clave de OBS."""
        if str(tipo or '') not in self._PETICIONES_LECTURA:
            return {'ok': False, 'datos': {}, 'codigo': None,
                    'motivo': 'Esa petición OBS no es de solo '
                              'lectura y no la envío por aquí. '
                              'El stream se inicia/detiene con '
                              'confirmación y la configuración '
                              'de OBS no se toca desde Jarvis.'}
        return self._pedir_suelto(tipo, datos)

    def _pedir_suelto(self, tipo, datos=None):
        if datos is not None and not isinstance(datos, dict):
            return {'ok': False, 'datos': {}, 'codigo': None,
                    'motivo': 'Datos de petición OBS no válidos; '
                              'no he enviado nada.'}
        try:
            conexion = self._conectar()
            try:
                respuesta, codigo, comentario = self._pedir_en(
                    conexion, tipo, datos)
            finally:
                conexion.cerrar()
        except ErrorOBS as error:
            return {'ok': False, 'datos': {}, 'codigo': None,
                    'motivo': str(error)}
        if codigo is not None:
            return {'ok': False, 'datos': {}, 'codigo': codigo,
                    'motivo': comentario or
                    f'OBS rechazó la petición {tipo} '
                    f'(código {codigo}).'}
        return {'ok': True, 'datos': respuesta, 'codigo': None,
                'motivo': ''}

    def _sesion(self, trabajo):
        """Ejecuta `trabajo(conexion)` en una sesión y traduce
        ErrorOBS a dict {'ok': False, 'motivo': ...}."""
        try:
            conexion = self._conectar()
            try:
                return trabajo(conexion)
            finally:
                conexion.cerrar()
        except ErrorOBS as error:
            return {'ok': False, 'motivo': str(error)}

    @staticmethod
    def _fallo_peticion(tipo, codigo, comentario):
        return {'ok': False, 'codigo': codigo,
                'motivo': comentario or
                f'OBS rechazó la petición {tipo} '
                f'(código {codigo}). No doy la acción por hecha.'}

    # ------------------------------------------------------ métodos
    def estado(self):
        """{'ok', 'conectado', 'host', 'puerto', 'version_obs',
        'version_websocket', 'motivo'}: conectado solo si OBS
        respondió de verdad a GetVersion."""
        resultado = self.pedir('GetVersion')
        if not resultado['ok']:
            return {'ok': False, 'conectado': False,
                    'host': OBS_HOST, 'puerto': self._puerto,
                    'version_obs': None, 'version_websocket': None,
                    'motivo': resultado['motivo']}
        datos = resultado['datos']
        return {'ok': True, 'conectado': True, 'host': OBS_HOST,
                'puerto': self._puerto,
                'version_obs': datos.get('obsVersion'),
                'version_websocket':
                    datos.get('obsWebSocketVersion'),
                'motivo': ''}

    def escenas(self):
        """{'ok', 'escena_actual', 'escenas': [nombres exactos],
        'motivo'} según GetSceneList."""
        resultado = self.pedir('GetSceneList')
        if not resultado['ok']:
            return {'ok': False, 'escena_actual': None,
                    'escenas': [], 'motivo': resultado['motivo']}
        datos = resultado['datos']
        nombres = []
        for escena in datos.get('scenes') or []:
            if isinstance(escena, dict) \
                    and isinstance(escena.get('sceneName'), str):
                nombres.append(escena['sceneName'])
        return {'ok': True,
                'escena_actual':
                    datos.get('currentProgramSceneName'),
                'escenas': nombres, 'motivo': ''}

    def cambiar_escena(self, nombre):
        """Cambia a la escena `nombre` resolviéndola contra la
        lista real de OBS: exacta si existe; si no, coincidencia
        única sin distinguir mayúsculas/acentos; si no hay o hay
        varias, error honesto con las escenas que sí hay y no se
        cambia nada. Así «gameplay» encuentra «Gameplay» sin
        inventar nombres."""
        pedido = ' '.join(str(nombre or '').split()).strip()
        if not pedido or len(pedido) > MAX_ESCENA:
            return {'ok': False, 'escena': None,
                    'motivo': 'Dime el nombre de la escena de OBS '
                              'tal cual lo tienes puesto.'}

        def trabajo(conexion):
            datos, codigo, comentario = self._pedir_en(
                conexion, 'GetSceneList')
            if codigo is not None:
                return self._fallo_peticion(
                    'GetSceneList', codigo, comentario)
            nombres = [e['sceneName'] for e in datos.get('scenes')
                       or [] if isinstance(e, dict)
                       and isinstance(e.get('sceneName'), str)]
            if pedido in nombres:
                exacta = pedido
            else:
                candidatas = [n for n in nombres
                              if normalizar(n) == normalizar(pedido)]
                if len(candidatas) != 1:
                    lista = ', '.join(nombres[:12]) or 'ninguna'
                    return {
                        'ok': False, 'escena': None,
                        'motivo': (
                            f'En OBS no hay una escena que se '
                            f'llame «{pedido}». Las que hay son: '
                            f'{lista}. No he cambiado nada.')
                        if not candidatas else (
                            f'En OBS hay varias escenas parecidas '
                            f'a «{pedido}» y no adivino cuál: '
                            f'{", ".join(candidatas)}. No he '
                            'cambiado nada.')}
                exacta = candidatas[0]
            _datos, codigo, comentario = self._pedir_en(
                conexion, 'SetCurrentProgramScene',
                {'sceneName': exacta})
            if codigo is not None:
                return self._fallo_peticion(
                    'SetCurrentProgramScene', codigo, comentario)
            return {'ok': True, 'escena': exacta, 'motivo': ''}

        return self._sesion(trabajo)

    def estado_salidas(self):
        """{'ok', 'stream': {...}|None, 'grabacion': {...}|None,
        'motivo'} con lo que OBS diga (activo/pausada/duración);
        campo que OBS no mande queda None, no se inventa."""
        def trabajo(conexion):
            salida = {'ok': True, 'stream': None,
                      'grabacion': None, 'motivo': ''}
            datos, codigo, comentario = self._pedir_en(
                conexion, 'GetStreamStatus')
            if codigo is not None:
                return self._fallo_peticion(
                    'GetStreamStatus', codigo, comentario)
            salida['stream'] = {
                'activo': datos.get('outputActive'),
                'duracion_ms': datos.get('outputDuration'),
                'bytes': datos.get('outputBytes')}
            datos, codigo, comentario = self._pedir_en(
                conexion, 'GetRecordStatus')
            if codigo is not None:
                return self._fallo_peticion(
                    'GetRecordStatus', codigo, comentario)
            salida['grabacion'] = {
                'activa': datos.get('outputActive'),
                'pausada': datos.get('outputPaused'),
                'duracion_ms': datos.get('outputDuration'),
                'bytes': datos.get('outputBytes')}
            return salida

        return self._sesion(trabajo)

    def iniciar_grabacion(self):
        resultado = self._pedir_suelto('StartRecord')
        return {'ok': resultado['ok'],
                'motivo': resultado['motivo']}

    def detener_grabacion(self):
        resultado = self._pedir_suelto('StopRecord')
        ruta = resultado['datos'].get('outputPath') \
            if resultado['ok'] else None
        return {'ok': resultado['ok'], 'ruta': ruta,
                'motivo': resultado['motivo']}

    def iniciar_stream(self):
        """Ojo: esto NO pide confirmación; quien llama debe pasar
        por `ejecutar_stream_obs` (o su equivalente) para que el
        «sí» real por canal mande. Directo aquí es solo para la
        integración ya confirmada y para tests."""
        resultado = self._pedir_suelto('StartStream')
        return {'ok': resultado['ok'],
                'motivo': resultado['motivo']}

    def detener_stream(self):
        """Como `iniciar_stream`: sin confirmación propia; la
        puerta con confirmación es `ejecutar_stream_obs`."""
        resultado = self._pedir_suelto('StopStream')
        return {'ok': resultado['ok'],
                'motivo': resultado['motivo']}


def ejecutar_stream_obs(obs, iniciar, canal=None):
    """Inicia/detiene el stream SOLO con autorización backend:
    sin el «sí» real por el canal de origen registra la solicitud
    y devuelve {'ok': False, 'confirmacion_requerida': True,
    'respuesta': pregunta, 'pendiente': {...}} sin tocar OBS.
    Con autorización consume y ejecuta una sola vez. Sin cliente
    OBS configurado no pide confirmación para algo imposible."""
    accion = 'obs_stream_iniciar' if iniciar else 'obs_stream_detener'
    verbo = 'iniciar el stream' if iniciar else 'detener el stream'
    if obs is None:
        return {'ok': False, 'accion': accion,
                'confirmacion_requerida': False, 'pendiente': None,
                'respuesta': 'OBS no está configurado en Jarvis '
                             'todavía, Mateo, así que no puedo '
                             f'{verbo}. No he hecho nada.'}
    clave = ('ironman', accion)
    pregunta = (f'¿Confirmas que quieres {verbo} en OBS, Mateo? '
                'El stream siempre pide confirmación y todavía no '
                'he hecho nada. Respóndeme «sí» y lo hago.')
    estado, texto = _pedir_o_consumir(clave, pregunta, canal)
    if estado != 'autorizado':
        return {'ok': False, 'accion': accion,
                'confirmacion_requerida': estado == 'pendiente',
                'pendiente': {'tipo': accion,
                              'confirmacion_requerida': True}
                if estado == 'pendiente' else None,
                'respuesta': texto}
    resultado = obs.iniciar_stream() if iniciar \
        else obs.detener_stream()
    if resultado.get('ok'):
        respuesta = ('Listo: stream iniciado en OBS.' if iniciar
                     else 'Listo: stream detenido en OBS.')
        return {'ok': True, 'accion': accion,
                'confirmacion_requerida': False,
                'pendiente': None, 'respuesta': respuesta}
    return {'ok': False, 'accion': accion,
            'confirmacion_requerida': False, 'pendiente': None,
            'respuesta': resultado.get('motivo') or
            f'OBS no pudo {verbo}. No doy la acción por hecha.'}


# ------------------------------------------------------ clic por descripción
_CLAVES_COORDENADAS = frozenset(
    {'x', 'y', 'confianza', 'encontrado', 'etiqueta'})
_CONFIANZA_MINIMA_CLIC = 0.5


def prompt_clic(descripcion):
    """{'system', 'user'} para el modelo de visión local: que
    devuelva SOLO el JSON de coordenadas normalizadas 0-1000 del
    elemento descrito, o encontrado=false. La imagen la adjunta
    quien llama, igual que en `jarvis_ojos`."""
    descripcion = ' '.join(str(descripcion or '').split())[:200]
    return {
        'system': (
            'Eres los ojos de Jarvis. Te paso una captura de la '
            'pantalla de Mateo. Localiza el elemento que te pido y '
            'responde SOLO con un objeto JSON, sin texto antes ni '
            'después, sin Markdown: {"encontrado": true, "x": '
            '<0-1000>, "y": <0-1000>, "confianza": <0-1>}. Las '
            'coordenadas son el centro del elemento, normalizadas '
            'a 0-1000 (0,0 arriba a la izquierda; 1000,1000 abajo '
            'a la derecha). Si el elemento no se ve o no estás '
            'seguro, responde {"encontrado": false}. No inventes '
            'coordenadas.'),
        'user': f'Localiza donde dice o el elemento: {descripcion}',
    }


def parsear_coordenadas_vision(respuesta):
    """Valida ESTRICTO lo que devolvió el modelo de visión.

    Acepta un dict ya parseado o un str que sea EXACTAMENTE un
    objeto JSON (sin texto extra, sin fences de Markdown, sin
    claves desconocidas: un {"x":..,"y":..,"accion":"borrar"} se
    rechaza entero). x/y numéricos (no bool, no NaN/infinito) en
    0-1000; confianza opcional en 0-1; encontrado=false es una
    respuesta válida de «no se ve».

    Devuelve {'ok', 'x', 'y', 'confianza', 'motivo'}: con ok,
    x/y son enteros 0-1000; sin ok, x/y son None y motivo dice
    por qué se rechazó. Nada de esto clica: solo valida."""
    def rechazo(motivo):
        return {'ok': False, 'x': None, 'y': None,
                'confianza': None, 'motivo': motivo}

    datos = respuesta
    if isinstance(respuesta, str):
        texto = respuesta.strip()
        if not texto.startswith('{') or not texto.endswith('}'):
            return rechazo(
                'El modelo de visión no respondió solo el JSON '
                'de coordenadas, así que descarto su respuesta y '
                'no pico nada.')
        try:
            datos = json.loads(texto)
        except ValueError:
            return rechazo(
                'El modelo de visión respondió un JSON roto, así '
                'que descarto su respuesta y no pico nada.')
    if not isinstance(datos, dict):
        return rechazo(
            'El modelo de visión no devolvió un objeto de '
            'coordenadas. No pico nada.')
    desconocidas = set(datos) - _CLAVES_COORDENADAS
    if desconocidas:
        return rechazo(
            'El modelo de visión devolvió claves que no le pedí '
            f'({", ".join(sorted(map(str, desconocidas))[:80])}), '
            'así que descarto la respuesta entera y no pico nada.')
    encontrado = datos.get('encontrado', True)
    if not isinstance(encontrado, bool):
        return rechazo(
            'El modelo de visión devolvió «encontrado» con un '
            'valor que no es sí/no. No pico nada.')
    if not encontrado:
        if 'x' in datos or 'y' in datos:
            return rechazo(
                'El modelo de visión dijo que no lo ve pero mandó '
                'coordenadas a la vez. No pico nada.')
        return rechazo(
            'No veo eso en la pantalla, Mateo, así que no pico '
            'nada. ¿Está visible o se llama de otra forma?')
    etiqueta = datos.get('etiqueta')
    if etiqueta is not None and (not isinstance(etiqueta, str)
                                 or len(etiqueta) > 120):
        return rechazo(
            'El modelo de visión devolvió una etiqueta no válida. '
            'No pico nada.')
    coordenadas = {}
    for eje in ('x', 'y'):
        valor = datos.get(eje)
        if isinstance(valor, bool) \
                or not isinstance(valor, (int, float)) \
                or not math.isfinite(valor) \
                or not 0 <= valor <= 1000:
            return rechazo(
                f'El modelo de visión devolvió una coordenada '
                f'{eje} fuera de 0-1000 o no numérica. No pico '
                'nada.')
        coordenadas[eje] = int(round(valor))
    confianza = datos.get('confianza')
    if confianza is not None:
        if isinstance(confianza, bool) \
                or not isinstance(confianza, (int, float)) \
                or not math.isfinite(confianza) \
                or not 0 <= confianza <= 1:
            return rechazo(
                'El modelo de visión devolvió una confianza '
                'fuera de 0-1. No pico nada.')
        confianza = float(confianza)
        if confianza < _CONFIANZA_MINIMA_CLIC:
            return rechazo(
                'El modelo de visión no está seguro de dónde '
                'está eso (confianza baja), así que no pico '
                'nada. Acércalo o dime el texto exacto.')
    return {'ok': True, 'x': coordenadas['x'], 'y': coordenadas['y'],
            'confianza': confianza, 'motivo': ''}


def plan_clic(descripcion, coordenadas):
    """Plan de clic listo para confirmar, o dict de rechazo.

    `coordenadas` es lo que devolvió el modelo de visión (dict o
    str JSON): se valida con `parsear_coordenadas_vision`. Con
    coordenadas válidas devuelve {'ok': True, 'tipo': 'clic',
    'descripcion', 'x', 'y', 'confianza',
    'confirmacion_requerida': True, 'pregunta', 'estado':
    'esperando_confirmacion'}. El plan NO clica: eso es
    `ejecutar_clic` tras el «sí» real."""
    descripcion = ' '.join(str(descripcion or '').split()).strip()
    if not descripcion or len(descripcion) > MAX_DESCRIPCION_CLIC:
        return {'ok': False, 'tipo': 'clic',
                'motivo': 'Dime qué dice el botón o el enlace '
                          'donde quieres que pique, Mateo.'}
    validadas = parsear_coordenadas_vision(coordenadas)
    if not validadas['ok']:
        return {'ok': False, 'tipo': 'clic',
                'descripcion': descripcion,
                'motivo': validadas['motivo']}
    pregunta = (
        f'Creo que «{descripcion}» está en la posición '
        f'({validadas["x"]}, {validadas["y"]}) de la pantalla. '
        '¿Confirmas que pique ahí, Mateo? El clic siempre pide '
        'confirmación y todavía no he picado nada. Respóndeme '
        '«sí» y pico.')
    return {'ok': True, 'tipo': 'clic', 'descripcion': descripcion,
            'x': validadas['x'], 'y': validadas['y'],
            'confianza': validadas['confianza'],
            'confirmacion_requerida': True, 'pregunta': pregunta,
            'estado': 'esperando_confirmacion'}


def _clave_clic(descripcion, x, y):
    return ('ironman', 'clic',
            _hash_corto({'descripcion': normalizar(descripcion),
                         'x': x, 'y': y}))


def ejecutar_clic(plan, ejecutor=None, canal=None):
    """Ejecuta el clic del plan SOLO con autorización backend.

    Sin el «sí» real por el canal de origen registra la solicitud
    y devuelve {'ok': False, 'confirmacion_requerida': True,
    'respuesta': pregunta, 'pendiente': plan} sin clicar. La
    clave de autorización se deriva del contenido del plan
    (descripción + coordenadas): un plan alterado después del
    «sí» no consume la autorización de otro punto.

    `ejecutor(x, y, descripcion)` es inyectable (la integración
    pone el clic real de Windows; aquí no hay clic por defecto y
    sin ejecutor se dice tal cual, sin pedir confirmación para
    algo imposible)."""
    if not isinstance(plan, dict) or plan.get('tipo') != 'clic' \
            or not plan.get('ok'):
        return {'ok': False, 'accion': 'clic',
                'confirmacion_requerida': False, 'pendiente': None,
                'respuesta': 'Ese plan de clic no es válido, así '
                             'que no pico nada.'}
    descripcion = ' '.join(
        str(plan.get('descripcion') or '').split()).strip()
    validadas = parsear_coordenadas_vision(
        {'x': plan.get('x'), 'y': plan.get('y'),
         'confianza': plan.get('confianza')}
        if plan.get('confianza') is not None
        else {'x': plan.get('x'), 'y': plan.get('y')})
    if not descripcion or not validadas['ok']:
        return {'ok': False, 'accion': 'clic',
                'confirmacion_requerida': False, 'pendiente': None,
                'respuesta': 'Ese plan de clic no es válido, así '
                             'que no pico nada.'}
    if ejecutor is None:
        return {'ok': False, 'accion': 'clic',
                'confirmacion_requerida': False, 'pendiente': None,
                'respuesta': 'Todavía no tengo ejecutor de clic '
                             'conectado en esta instalación, '
                             'Mateo, así que no puedo picar en '
                             'pantalla. No he picado nada.'}
    x, y = validadas['x'], validadas['y']
    pregunta = plan.get('pregunta') or (
        f'¿Confirmas que pique en «{descripcion}» ({x}, {y}), '
        'Mateo? Todavía no he picado nada.')
    estado, texto = _pedir_o_consumir(
        _clave_clic(descripcion, x, y), pregunta, canal)
    if estado != 'autorizado':
        return {'ok': False, 'accion': 'clic',
                'confirmacion_requerida': estado == 'pendiente',
                'pendiente': plan if estado == 'pendiente' else None,
                'respuesta': texto}
    try:
        resultado = ejecutor(x, y, descripcion)
    except Exception as error:
        return {'ok': False, 'accion': 'clic',
                'confirmacion_requerida': False, 'pendiente': None,
                'respuesta': f'El clic en «{descripcion}» falló '
                             f'({type(error).__name__}). No doy '
                             'el clic por hecho.'}
    ok, respuesta = _interpretar_resultado(
        resultado, f'Listo: piqué en «{descripcion}».')
    return {'ok': ok, 'accion': 'clic',
            'confirmacion_requerida': False, 'pendiente': None,
            'respuesta': respuesta}


# ------------------------------------------------------ piloto de navegador
_ESQUEMAS_NAVEGADOR = frozenset({'http', 'https'})
_HOST_RE = re.compile(
    r'^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
    r'(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$')
_DOMINIO_RE = re.compile(
    r'^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}'
    r'(?::[0-9]{1,5})?(?:/[^\s]*)?$', re.IGNORECASE)
# Acciones que el piloto NUNCA hace, ni con confirmación: las hace
# Mateo con sus manos. Abrir una página de login/pago no es
# iniciar sesión ni pagar: eso es paso sensible, no rechazado.
_ACCIONES_NAV_RECHAZADAS = frozenset({
    'pagar', 'comprar', 'iniciar_sesion', 'login', 'enviar',
    'enviar_formulario', 'escribir_contrasena', 'descargar',
    'instalar',
})
_ACCIONES_NAV_PERMITIDAS = frozenset({
    'abrir_url', 'buscar', 'clic_enlace', 'desplazar',
})
_SENSIBLE_RE = re.compile(
    r'(pagar|pago|checkout|comprar|carrito|iniciar sesion|login|'
    r'sign in|contrasena|password|enviar|submit|confirmar compra|'
    r'tarjeta|banco|transferencia)', re.IGNORECASE)


def validar_url(url):
    """{'ok', 'url', 'motivo'}: solo http/https con host válido.

    Rechaza file/javascript/data/blob/about/chrome y cualquier
    esquema que no sea http/https, credenciales en la URL
    (usuario:clave@host, la contraseña no viaja en una orden),
    espacios/controles, host vacío o con forma imposible y
    puertos fuera de rango. La URL devuelta normaliza esquema y
    host a minúsculas y conserva ruta/consulta tal cual."""
    def rechazo(motivo):
        return {'ok': False, 'url': '', 'motivo': motivo}

    texto = str(url or '').strip()
    if not texto or len(texto) > 2048:
        return rechazo('Esa dirección está vacía o es demasiado '
                       'larga. No abro nada.')
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127
           for c in texto):
        return rechazo('Esa dirección lleva espacios o caracteres '
                       'de control. No abro nada.')
    try:
        partes = urlparse(texto)
        puerto = partes.port
    except ValueError:
        return rechazo('Esa dirección no se puede interpretar '
                       'como URL. No abro nada.')
    esquema = partes.scheme.lower()
    if esquema not in _ESQUEMAS_NAVEGADOR:
        return rechazo(
            f'Solo abro páginas http o https, Mateo; '
            f'«{esquema or "sin esquema"}» no lo abro.')
    if partes.username or partes.password:
        return rechazo(
            'Esa dirección lleva credenciales dentro '
            '(usuario:clave@…) y no abro URLs con contraseñas '
            'en la orden.')
    host = (partes.hostname or '').lower()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if not host or (ip is None and not _HOST_RE.match(host)):
        return rechazo('Esa dirección no tiene un host válido. '
                       'No abro nada.')
    if puerto is not None and not 1 <= puerto <= 65535:
        return rechazo('Esa dirección lleva un puerto fuera de '
                       'rango. No abro nada.')
    netloc = (f'[{host}]' if ip is not None and ip.version == 6
              else host) + (f':{puerto}' if puerto else '')
    url_ok = f'{esquema}://{netloc}{partes.path or "/"}'
    if partes.query:
        url_ok += '?' + partes.query
    if partes.fragment:
        url_ok += '#' + partes.fragment
    return {'ok': True, 'url': url_ok, 'motivo': ''}


def _es_dominio(destino):
    return bool(_DOMINIO_RE.match(str(destino or '').strip()))


def _clasificar_paso(paso):
    """(nivel, motivo): 'normal', 'sensible' (se puede tras la
    aprobación del paso, avisando) o 'rechazado' (el piloto no
    lo hace nunca)."""
    tipo = paso.get('tipo')
    if tipo in _ACCIONES_NAV_RECHAZADAS:
        return 'rechazado', (
            'Ese paso lo haces tú con tus manos, Mateo: el piloto '
            'de navegador no paga, no inicia sesión, no envía '
            'formularios ni escribe contraseñas, ni con '
            'confirmación.')
    if tipo not in _ACCIONES_NAV_PERMITIDAS:
        return 'rechazado', (
            f'No conozco el paso de navegador «{tipo}» y no lo '
            'ejecuto.')
    texto = ' '.join(str(paso.get(campo) or '') for campo in
                     ('url', 'consulta', 'descripcion', 'texto'))
    if _SENSIBLE_RE.search(unicodedata.normalize(
            'NFKD', texto).encode('ascii', 'ignore')
            .decode('ascii')):
        if tipo == 'clic_enlace':
            return 'rechazado', (
                'Ese clic es sobre algo de pago, inicio de '
                'sesión o envío, y picarlo ya sería hacerlo: '
                'lo haces tú con tus manos, Mateo. El piloto '
                'no lo pica ni con confirmación.')
        return 'sensible', (
            'Ojo: este paso toca una página de pago, inicio de '
            'sesión o envío. Yo solo la abro o la señalo; pagar, '
            'entrar con tu cuenta o enviar lo haces tú.')
    return 'normal', ''


def _normalizar_paso(paso, indice):
    """Paso de plan validado: tipo conocido, URL comprobada,
    nivel clasificado y estado inicial. Lo inválido nace
    'rechazado' con motivo, nunca ejecutable."""
    base = {'indice': indice, 'tipo': None, 'url': None,
            'consulta': None, 'descripcion': '',
            'nivel': 'rechazado', 'motivo': '',
            'estado': 'rechazado'}
    if not isinstance(paso, dict):
        base['motivo'] = 'Ese paso del plan no tiene forma de ' \
                         'paso. No lo ejecuto.'
        return base
    tipo = str(paso.get('tipo') or '').strip().lower()
    base['tipo'] = tipo or None
    descripcion = ' '.join(
        str(paso.get('descripcion') or paso.get('texto')
            or '').split())[:200]
    if tipo == 'abrir_url':
        validada = validar_url(paso.get('url'))
        if not validada['ok']:
            base['motivo'] = validada['motivo']
            return base
        base['url'] = validada['url']
        descripcion = descripcion or f'Abrir {validada["url"]}'
    elif tipo == 'buscar':
        consulta = ' '.join(
            str(paso.get('consulta') or '').split()).strip()
        if not consulta or len(consulta) > MAX_CONSULTA:
            base['motivo'] = 'Esa búsqueda está vacía o es ' \
                             'demasiado larga. No la ejecuto.'
            return base
        base['consulta'] = consulta
        descripcion = descripcion or f'Buscar «{consulta}»'
    elif tipo in ('clic_enlace', 'desplazar'):
        if not descripcion:
            base['motivo'] = 'Ese paso no dice sobre qué actúa. ' \
                             'No lo ejecuto.'
            return base
    base['descripcion'] = descripcion
    nivel, motivo = _clasificar_paso({**paso, 'tipo': tipo,
                                      'url': base['url'],
                                      'consulta': base['consulta'],
                                      'descripcion': descripcion})
    base['nivel'] = nivel
    base['motivo'] = motivo
    base['estado'] = 'rechazado' if nivel == 'rechazado' \
        else 'pendiente'
    return base


def crear_plan_navegador(orden=None, pasos=None):
    """Plan paso a paso del piloto, sin ejecutar nada.

    Desde una orden detectada (`navegador_abrir` /
    `navegador_buscar`): un paso. «Abre la página youtube.com»
    abre https://youtube.com; un destino que no es dirección
    («la página de recetas») se convierte en búsqueda, dicho en
    la descripción, sin inventar la URL. Una URL con esquema
    prohibido nace como paso rechazado con su motivo.

    Desde `pasos` (lista de dicts {tipo, url|consulta|
    descripcion} propuestos por la integración/modelo): cada
    paso se valida y clasifica; pagar/iniciar sesión/enviar/
    escribir contraseña/descargar nacen rechazados siempre.

    Devuelve {'tipo': 'plan_navegador', 'id', 'pasos': [...],
    'estado': 'en_curso'|'sin_pasos'|'completado'|
    'completado_con_rechazos'|'con_error',
    'confirmacion_por_paso': True}. Cada paso:
    {'indice', 'tipo', 'url', 'consulta', 'descripcion',
    'nivel': normal|sensible|rechazado, 'motivo',
    'estado': pendiente|hecho|fallido|rechazado|cancelado}."""
    if pasos is None:
        pasos = []
        if isinstance(orden, dict) \
                and orden.get('tipo') == 'navegador_buscar':
            pasos = [{'tipo': 'buscar',
                      'consulta': orden.get('consulta')}]
        elif isinstance(orden, dict) \
                and orden.get('tipo') == 'navegador_abrir':
            destino = str(orden.get('destino') or '').strip()
            if '://' in destino:
                pasos = [{'tipo': 'abrir_url', 'url': destino}]
            elif _es_dominio(destino):
                pasos = [{'tipo': 'abrir_url',
                          'url': 'https://' + destino}]
            elif destino:
                pasos = [{'tipo': 'buscar', 'consulta': destino,
                          'descripcion': f'Buscar «{destino}» '
                                         '(no es una dirección '
                                         'directa)'}]
    if not isinstance(pasos, (list, tuple)):
        pasos = []
    normalizados = [_normalizar_paso(paso, indice)
                    for indice, paso in enumerate(pasos[:20])]
    plan = {'tipo': 'plan_navegador', 'id': uuid.uuid4().hex,
            'pasos': normalizados, 'estado': 'en_curso',
            'confirmacion_por_paso': True}
    _actualizar_estado_plan(plan)
    return plan


def _actualizar_estado_plan(plan):
    estados = [paso['estado'] for paso in plan['pasos']]
    if not estados:
        plan['estado'] = 'sin_pasos'
    elif 'pendiente' in estados:
        plan['estado'] = 'en_curso'
    elif 'fallido' in estados:
        plan['estado'] = 'con_error'
    elif 'rechazado' in estados or 'cancelado' in estados:
        plan['estado'] = 'completado_con_rechazos'
    else:
        plan['estado'] = 'completado'


def siguiente_paso_navegador(plan):
    """Primer paso pendiente del plan (copia), o None."""
    if not isinstance(plan, dict):
        return None
    for paso in plan.get('pasos') or []:
        if isinstance(paso, dict) \
                and paso.get('estado') == 'pendiente':
            return copy.deepcopy(paso)
    return None


def _clave_paso_navegador(plan, paso):
    return ('ironman', 'navegador', str(plan.get('id') or ''),
            paso.get('indice'),
            _hash_corto({campo: paso.get(campo) for campo in
                         ('tipo', 'url', 'consulta',
                          'descripcion', 'nivel')}))


def ejecutar_paso_navegador(plan, ejecutor=None, canal=None):
    """Avanza UN paso del plan, solo con aprobación de ese paso.

    Sin el «sí» real por el canal de origen registra la solicitud
    de ESE paso y devuelve {'ok': False,
    'confirmacion_requerida': True, 'respuesta': pregunta,
    'plan': plan_sin_cambios, 'paso': paso}. Con autorización
    consume (un solo uso: el siguiente paso pide su propio sí) y
    llama `ejecutor(paso)`. Un paso rechazado (pagar, iniciar
    sesión, enviar…) no se ejecuta ni con «sí»: se marca y se
    explica. Sin ejecutor inyectado se dice tal cual y no se
    pide confirmación para algo imposible.

    El plan devuelto es una copia actualizada; el de entrada no
    se muta. La clave de autorización se deriva del contenido
    del paso: alterar el paso tras el «sí» invalida el permiso."""
    if not isinstance(plan, dict) \
            or plan.get('tipo') != 'plan_navegador' \
            or not isinstance(plan.get('pasos'), list):
        return {'ok': False, 'accion': 'navegador',
                'confirmacion_requerida': False, 'plan': plan,
                'paso': None,
                'respuesta': 'Ese plan de navegador no es '
                             'válido. No ejecuto nada.'}
    nuevo = copy.deepcopy(plan)
    paso = next((p for p in nuevo['pasos']
                 if isinstance(p, dict)
                 and p.get('estado') == 'pendiente'), None)
    if paso is None:
        _actualizar_estado_plan(nuevo)
        return {'ok': nuevo['estado'] == 'completado',
                'accion': 'navegador',
                'confirmacion_requerida': False, 'plan': nuevo,
                'paso': None,
                'respuesta': 'No quedan pasos pendientes en el '
                             'plan del navegador, Mateo.'}
    # Revalidar el paso tal como viene: un plan alterado a mano
    # no cuela una URL prohibida ni un paso rechazado.
    revalidado = _normalizar_paso(
        {'tipo': paso.get('tipo'), 'url': paso.get('url'),
         'consulta': paso.get('consulta'),
         'descripcion': paso.get('descripcion')},
        paso.get('indice'))
    if revalidado['estado'] == 'rechazado':
        paso.update(revalidado)
        _actualizar_estado_plan(nuevo)
        return {'ok': False, 'accion': 'navegador',
                'confirmacion_requerida': False, 'plan': nuevo,
                'paso': copy.deepcopy(paso),
                'respuesta': paso['motivo']}
    paso.update({campo: revalidado[campo] for campo in
                 ('tipo', 'url', 'consulta', 'descripcion',
                  'nivel', 'motivo')})
    if ejecutor is None:
        return {'ok': False, 'accion': 'navegador',
                'confirmacion_requerida': False, 'plan': nuevo,
                'paso': copy.deepcopy(paso),
                'respuesta': 'Todavía no tengo piloto de '
                             'navegador conectado en esta '
                             'instalación, Mateo, así que no '
                             'puedo ejecutar ese paso. No he '
                             'hecho nada.'}
    total = len(nuevo['pasos'])
    pregunta = (
        f'Paso {paso["indice"] + 1} de {total} del navegador: '
        f'{paso["descripcion"]}.'
        + (f' {paso["motivo"]}' if paso['nivel'] == 'sensible'
           else '')
        + ' ¿Confirmas este paso, Mateo? Cada paso pide su '
          'propio «sí» y todavía no lo he hecho.')
    estado, texto = _pedir_o_consumir(
        _clave_paso_navegador(nuevo, paso), pregunta, canal)
    if estado != 'autorizado':
        return {'ok': False, 'accion': 'navegador',
                'confirmacion_requerida': estado == 'pendiente',
                'plan': nuevo, 'paso': copy.deepcopy(paso),
                'respuesta': texto}
    try:
        resultado = ejecutor(copy.deepcopy(paso))
    except Exception as error:
        paso['estado'] = 'fallido'
        _actualizar_estado_plan(nuevo)
        return {'ok': False, 'accion': 'navegador',
                'confirmacion_requerida': False, 'plan': nuevo,
                'paso': copy.deepcopy(paso),
                'respuesta': f'El paso «{paso["descripcion"]}» '
                             f'falló ({type(error).__name__}). '
                             'No lo doy por hecho.'}
    ok, respuesta = _interpretar_resultado(
        resultado, f'Listo: {paso["descripcion"]}.')
    paso['estado'] = 'hecho' if ok else 'fallido'
    _actualizar_estado_plan(nuevo)
    quedan = sum(1 for p in nuevo['pasos']
                 if p.get('estado') == 'pendiente')
    if ok and quedan:
        respuesta += (f' Quedan {quedan} paso(s); el siguiente '
                      'pedirá su propio «sí».')
    return {'ok': ok, 'accion': 'navegador',
            'confirmacion_requerida': False, 'plan': nuevo,
            'paso': copy.deepcopy(paso), 'respuesta': respuesta}


def cancelar_plan_navegador(plan):
    """Cancela los pasos pendientes y sus solicitudes de
    confirmación. Devuelve copia del plan actualizado."""
    if not isinstance(plan, dict) \
            or not isinstance(plan.get('pasos'), list):
        return plan
    nuevo = copy.deepcopy(plan)
    for paso in nuevo['pasos']:
        if isinstance(paso, dict) \
                and paso.get('estado') == 'pendiente':
            cancelar_solicitud(_clave_paso_navegador(nuevo, paso))
            paso['estado'] = 'cancelado'
    _actualizar_estado_plan(nuevo)
    return nuevo


# ------------------------------------------------------------ presencia local
SENALES_PRESENCIA = frozenset({
    'telefono_en_red_local', 'movimiento_reciente',
    'sesion_bloqueada',
})
PRESENCIA_UMBRAL_PRESENTE_SEG = 300     # 5 min de inactividad
PRESENCIA_UMBRAL_AUSENTE_SEG = 1800     # 30 min de inactividad


def clasificar_presencia(activo, inactividad_seg=None, senales=None,
                         umbral_presente_seg=
                         PRESENCIA_UMBRAL_PRESENTE_SEG,
                         umbral_ausente_seg=
                         PRESENCIA_UMBRAL_AUSENTE_SEG):
    """¿Está Mateo en casa? Solo con lo que se sabe, sin inventar.

    Opt-in de verdad: con `activo` False no se clasifica nada
    (estado 'desactivada'). `inactividad_seg` es el tiempo sin
    teclado/ratón que inyecta la integración (segundos); `senales`
    puede traer booleanos locales conocidos —`telefono_en_red_local`,
    `movimiento_reciente`, `sesion_bloqueada`— y cualquier otra
    clave o valor no booleano se ignora (no se adivina).

    Reglas honestas: inactividad corta = presente (alguien usa la
    PC); inactividad larga a secas NO es ausencia (puede estar en
    el sillón), así que sin señales que lo confirmen es
    'desconocido'; 'ausente' exige inactividad larga Y teléfono
    fuera de la red local Y sesión bloqueada. Señales que se
    contradicen = 'desconocido'. Nunca actúa: no recibe ejecutor
    y `actua_sola` es siempre False.

    Devuelve {'estado': presente|ausente|desconocido|desactivada,
    'confianza': alta|media|baja|None, 'motivo', 'respuesta',
    'actua_sola': False}."""
    def salida(estado, confianza, motivo, respuesta):
        return {'estado': estado, 'confianza': confianza,
                'motivo': motivo, 'respuesta': respuesta,
                'actua_sola': False}

    if not activo:
        return salida(
            'desactivada', None,
            'La detección de presencia está desactivada '
            '(opt-in).',
            'La detección de presencia está desactivada, Mateo, '
            'así que no sé si estás en casa y no miro ninguna '
            'señal. Si quieres, dime «activa la presencia».')
    limpias = {}
    if isinstance(senales, dict):
        for clave in SENALES_PRESENCIA:
            if isinstance(senales.get(clave), bool):
                limpias[clave] = senales[clave]
    inactividad = None
    if isinstance(inactividad_seg, (int, float)) \
            and not isinstance(inactividad_seg, bool) \
            and math.isfinite(inactividad_seg) \
            and inactividad_seg >= 0:
        inactividad = float(inactividad_seg)
    try:
        umbral_presente = float(umbral_presente_seg)
        umbral_ausente = float(umbral_ausente_seg)
    except (TypeError, ValueError):
        umbral_presente = PRESENCIA_UMBRAL_PRESENTE_SEG
        umbral_ausente = PRESENCIA_UMBRAL_AUSENTE_SEG
    if not 0 <= umbral_presente < umbral_ausente:
        umbral_presente = PRESENCIA_UMBRAL_PRESENTE_SEG
        umbral_ausente = PRESENCIA_UMBRAL_AUSENTE_SEG

    movimiento = limpias.get('movimiento_reciente')
    telefono = limpias.get('telefono_en_red_local')
    bloqueada = limpias.get('sesion_bloqueada')

    if movimiento is True and bloqueada is True \
            and telefono is False:
        return salida(
            'desconocido', 'baja',
            'Hay movimiento reciente pero la sesión está '
            'bloqueada y el teléfono no está en la red local: '
            'las señales se contradicen.',
            'No lo tengo claro, Mateo: hay movimiento reciente '
            'pero tu sesión está bloqueada y tu teléfono no '
            'aparece en la red de casa. No afirmo nada.')
    if inactividad is not None and inactividad <= umbral_presente:
        if bloqueada is True:
            return salida(
                'desconocido', 'baja',
                'Hubo actividad hace poco pero la sesión figura '
                'bloqueada: señales contradictorias.',
                'No lo tengo claro, Mateo: hubo actividad hace '
                'poco pero tu sesión figura bloqueada. No afirmo '
                'nada.')
        return salida(
            'presente', 'alta',
            f'Actividad en la PC hace {int(inactividad)} s.',
            'Estás en casa, Mateo: hubo actividad en tu PC '
            'hace nada.')
    if movimiento is True:
        return salida(
            'presente', 'media',
            'Movimiento reciente en casa, aunque la PC lleve '
            'rato sin uso.',
            'Parece que sí estás en casa, Mateo: hubo '
            'movimiento reciente, aunque la PC lleve rato sin '
            'uso.')
    if inactividad is not None and inactividad >= umbral_ausente:
        if telefono is False and bloqueada is True:
            return salida(
                'ausente', 'media',
                f'PC sin uso desde hace {int(inactividad)} s, '
                'sesión bloqueada y teléfono fuera de la red '
                'local.',
                'Parece que no estás en casa, Mateo: la PC '
                'lleva mucho sin uso, tu sesión está bloqueada '
                'y tu teléfono no aparece en la red de casa. '
                'Es una deducción, no una certeza.')
        return salida(
            'desconocido', 'baja',
            f'PC sin uso desde hace {int(inactividad)} s, sin '
            'señales suficientes para afirmar ausencia.',
            'No lo sé, Mateo: tu PC lleva mucho sin uso, pero '
            'eso no significa que no estés en casa. Sin más '
            'señales no afirmo nada.')
    if telefono is True and inactividad is not None:
        return salida(
            'presente', 'media',
            'Teléfono en la red local e inactividad intermedia '
            'de la PC.',
            'Probablemente estás en casa, Mateo: tu teléfono '
            'está en la red de casa, aunque la PC lleve un rato '
            'sin uso.')
    return salida(
        'desconocido', 'baja',
        'Sin señal de inactividad válida ni señales locales '
        'suficientes.',
        'No lo sé, Mateo: no tengo una señal válida de '
        'actividad para decir si estás en casa. No invento la '
        'respuesta.')


# ------------------------------------------------------------ preparar la PC
MODOS_PREPARAR = frozenset({'stream', 'estudio', 'general'})
# Solo programas de la allowlist de control_pc que tienen sentido
# en una preparación. Fuera Fortnite/Epic/Steam y consolas
# (cmd/powershell/terminal): un plan alterado no los cuela.
PROGRAMAS_PREPARAR = frozenset({
    'obs', 'discord', 'spotify', 'chrome', 'firefox', 'edge',
    'bloc de notas', 'explorador', 'explorador de archivos',
    'word', 'excel', 'powerpoint', 'vs code', 'calculadora',
})
AJUSTES_PREPARAR = frozenset({'volumen', 'brillo', 'modo_oscuro'})

_PLANES_PREPARAR = {
    'stream': (
        {'tipo': 'abrir_programa', 'programa': 'obs',
         'descripcion': 'Abrir OBS'},
        {'tipo': 'abrir_programa', 'programa': 'discord',
         'descripcion': 'Abrir Discord'},
        {'tipo': 'ajustar', 'ajuste': 'volumen', 'valor': 70,
         'descripcion': 'Volumen al 70 %'},
        {'tipo': 'ajustar', 'ajuste': 'brillo', 'valor': 80,
         'descripcion': 'Brillo al 80 %'},
    ),
    'estudio': (
        {'tipo': 'abrir_programa', 'programa': 'bloc de notas',
         'descripcion': 'Abrir el bloc de notas'},
        {'tipo': 'ajustar', 'ajuste': 'volumen', 'valor': 20,
         'descripcion': 'Volumen al 20 %'},
        {'tipo': 'ajustar', 'ajuste': 'brillo', 'valor': 60,
         'descripcion': 'Brillo al 60 %'},
        {'tipo': 'ajustar', 'ajuste': 'modo_oscuro',
         'valor': 'oscuro', 'descripcion': 'Modo oscuro'},
    ),
    'general': (
        {'tipo': 'ajustar', 'ajuste': 'brillo', 'valor': 70,
         'descripcion': 'Brillo al 70 %'},
        {'tipo': 'ajustar', 'ajuste': 'volumen', 'valor': 50,
         'descripcion': 'Volumen al 50 %'},
        {'tipo': 'abrir_programa',
         'programa': 'explorador de archivos',
         'descripcion': 'Abrir el explorador de archivos'},
    ),
}
_NOMBRE_MODO = {'stream': 'modo stream', 'estudio': 'modo estudio',
                'general': 'preparación general'}


def crear_plan_preparar(modo):
    """Plan de acciones seguras para preparar la PC, sin ejecutar.

    Modo desconocido: ValueError (contrato interno; la detección
    ya solo produce stream/estudio/general). El plan declara lo
    que NO incluye: en modo stream no se inicia el stream (eso
    pide su propia confirmación en OBS) y en ningún modo se abre
    Fortnite. Devuelve {'tipo': 'plan_preparar', 'modo',
    'acciones': [...], 'no_incluye': [...],
    'confirmacion_requerida': True, 'pregunta',
    'estado': 'esperando_confirmacion'}."""
    modo_ok = str(modo or '').strip().lower()
    if modo_ok not in MODOS_PREPARAR:
        raise ValueError(f'modo de preparación desconocido: {modo!r}')
    acciones = [dict(accion)
                for accion in _PLANES_PREPARAR[modo_ok]]
    no_incluye = ['abrir Fortnite']
    if modo_ok == 'stream':
        no_incluye.insert(0, 'iniciar el stream (eso pide su '
                             'propia confirmación)')
    lista = '; '.join(accion['descripcion'].lower()
                      for accion in acciones)
    pregunta = (
        f'Para el {_NOMBRE_MODO[modo_ok]} haría esto: {lista}. '
        f'No incluye {"; ".join(no_incluye)}. ¿Confirmas, Mateo? '
        'Todavía no he hecho nada. Respóndeme «sí» y lo preparo.')
    return {'tipo': 'plan_preparar', 'modo': modo_ok,
            'acciones': acciones, 'no_incluye': no_incluye,
            'confirmacion_requerida': True, 'pregunta': pregunta,
            'estado': 'esperando_confirmacion'}


def _validar_acciones_preparar(acciones):
    """Lista de acciones validadas contra la allowlist, o None si
    alguna no cuela (programa fuera de lista —Fortnite incluido—,
    ajuste no permitido o valor fuera de rango). Un plan alterado
    se rechaza entero, no a medias."""
    if not isinstance(acciones, list) or not acciones \
            or len(acciones) > 12:
        return None
    validadas = []
    for accion in acciones:
        if not isinstance(accion, dict):
            return None
        tipo = accion.get('tipo')
        descripcion = ' '.join(
            str(accion.get('descripcion') or '').split())[:120]
        if tipo == 'abrir_programa':
            programa = ' '.join(
                str(accion.get('programa') or '').split()).lower()
            if programa not in PROGRAMAS_PREPARAR:
                return None
            validadas.append({
                'tipo': tipo, 'programa': programa,
                'descripcion': descripcion
                or f'Abrir {programa}'})
        elif tipo == 'ajustar':
            ajuste = str(accion.get('ajuste') or '').strip().lower()
            valor = accion.get('valor')
            if ajuste not in AJUSTES_PREPARAR:
                return None
            if ajuste in ('volumen', 'brillo'):
                if isinstance(valor, bool) \
                        or not isinstance(valor, int) \
                        or not 0 <= valor <= 100:
                    return None
            elif valor not in ('oscuro', 'claro'):
                return None
            validadas.append({
                'tipo': tipo, 'ajuste': ajuste, 'valor': valor,
                'descripcion': descripcion
                or f'Ajustar {ajuste}'})
        else:
            return None
    return validadas


def _ejecutar_accion_preparar_defecto(accion):
    """Ejecutor por defecto: las herramientas que ya existen en
    control_pc (allowlist de programas y ajustes con plantillas
    fijas), sin admin y sin texto libre."""
    from core import control_pc
    if accion['tipo'] == 'abrir_programa':
        return control_pc.abrir_programa(accion['programa'])
    return control_pc.ajustar_windows(accion['ajuste'],
                                      accion['valor'])


def ejecutar_plan_preparar(plan, ejecutor_accion=None, canal=None):
    """Ejecuta el plan de preparación SOLO con autorización
    backend para el plan entero.

    Sin el «sí» real registra la solicitud y devuelve {'ok':
    False, 'confirmacion_requerida': True, 'respuesta': pregunta,
    'pendiente': plan, 'resultados': []}. La clave se deriva del
    modo y las acciones validadas: alterar el plan tras el «sí»
    invalida el permiso, y un plan con acciones fuera de la
    allowlist se rechaza entero antes de pedir nada.

    `ejecutor_accion(accion)` inyectable; por defecto usa
    control_pc. Se ejecutan todas las acciones y se reporta cada
    resultado: `ok` solo si todas salieron."""
    if not isinstance(plan, dict) \
            or plan.get('tipo') != 'plan_preparar' \
            or plan.get('modo') not in MODOS_PREPARAR:
        return {'ok': False, 'accion': 'preparar_pc',
                'confirmacion_requerida': False, 'pendiente': None,
                'resultados': [],
                'respuesta': 'Ese plan de preparación no es '
                             'válido. No hago nada.'}
    acciones = _validar_acciones_preparar(plan.get('acciones'))
    if acciones is None:
        return {'ok': False, 'accion': 'preparar_pc',
                'confirmacion_requerida': False, 'pendiente': None,
                'resultados': [],
                'respuesta': 'Ese plan trae acciones que Jarvis '
                             'no hace al preparar la PC (fuera de '
                             'la lista segura). No ejecuto nada, '
                             'ni una parte.'}
    modo = plan['modo']
    pregunta = plan.get('pregunta') or crear_plan_preparar(
        modo)['pregunta']
    clave = ('ironman', 'preparar', modo,
             _hash_corto(acciones))
    estado, texto = _pedir_o_consumir(clave, pregunta, canal)
    if estado != 'autorizado':
        return {'ok': False, 'accion': 'preparar_pc',
                'confirmacion_requerida': estado == 'pendiente',
                'pendiente': plan if estado == 'pendiente'
                else None,
                'resultados': [], 'respuesta': texto}
    ejecutor = ejecutor_accion or _ejecutar_accion_preparar_defecto
    resultados = []
    for accion in acciones:
        try:
            resultado = ejecutor(dict(accion))
        except Exception as error:
            resultados.append({
                'accion': accion, 'ok': False,
                'respuesta': f'«{accion["descripcion"]}» falló '
                             f'({type(error).__name__}).'})
            continue
        ok, respuesta = _interpretar_resultado(
            resultado, f'{accion["descripcion"]}: hecho.')
        resultados.append({'accion': accion, 'ok': ok,
                           'respuesta': respuesta})
    todo_ok = all(r['ok'] for r in resultados)
    hechas = sum(1 for r in resultados if r['ok'])
    if todo_ok:
        respuesta = (f'Listo, Mateo: PC preparada en '
                     f'{_NOMBRE_MODO[modo]} '
                     f'({hechas} de {len(resultados)} acciones).')
        if modo == 'stream':
            respuesta += (' El stream NO está iniciado: dime '
                          '«inicia el stream» y te pido la '
                          'confirmación de OBS.')
    else:
        fallos = '; '.join(r['respuesta'] for r in resultados
                           if not r['ok'])
        respuesta = (f'Preparé {hechas} de {len(resultados)} '
                     f'acciones del {_NOMBRE_MODO[modo]}, Mateo. '
                     f'Lo que no salió: {fallos}')
    return {'ok': todo_ok, 'accion': 'preparar_pc',
            'confirmacion_requerida': False, 'pendiente': None,
            'resultados': resultados, 'respuesta': respuesta}


# ------------------------------------------- sugerencia por patrón aprendido
MIN_DIAS_SUGERENCIA = 3
VENTANA_SUGERENCIA_MIN = 45


def _modo_de_evento(evento):
    if not isinstance(evento, dict):
        return None
    modo = str(evento.get('modo') or '').strip().lower()
    if modo in MODOS_PREPARAR:
        return modo
    accion = normalizar(evento.get('accion'))
    if 'fortnite' in accion:
        return None
    if 'stream' in accion or 'directo' in accion:
        return 'stream'
    if 'estudio' in accion or 'estudiar' in accion:
        return 'estudio'
    if 'preparar' in accion or 'prepara' in accion:
        return 'general'
    return None


def _momento_de_evento(evento):
    """(fecha_iso, minutos_del_dia) desde 'momento' datetime/ISO o
    desde 'fecha'+'minutos' (formato de rutinas aprendidas), o
    None si no se puede saber: no se inventa la hora."""
    momento = evento.get('momento') or evento.get('registrado_en')
    if isinstance(momento, datetime):
        return (momento.date().isoformat(),
                momento.hour * 60 + momento.minute)
    if isinstance(momento, str) and momento.strip():
        try:
            parsed = datetime.fromisoformat(momento.strip())
        except ValueError:
            parsed = None
        if parsed is not None:
            return (parsed.date().isoformat(),
                    parsed.hour * 60 + parsed.minute)
    fecha = str(evento.get('fecha') or '').strip()
    minutos = evento.get('minutos')
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', fecha) \
            and isinstance(minutos, int) \
            and not isinstance(minutos, bool) \
            and 0 <= minutos <= 1439:
        return fecha, minutos
    return None


def sugerir_preparacion(eventos, ahora=None,
                        ventana_min=VENTANA_SUGERENCIA_MIN):
    """Sugiere preparar la PC solo con patrón real, nunca ejecuta.

    `eventos` es el historial que inyecta la integración: dicts
    {'modo': stream|estudio|general, 'momento': datetime|ISO} o
    el formato de `jarvis_rutinas_aprendidas`
    ({'accion': 'modo stream', 'fecha': 'AAAA-MM-DD',
    'minutos': int}). Mismas reglas que las rutinas aprendidas:
    mismo modo en >= 3 días DISTINTOS pasados, dentro de
    ±`ventana_min` minutos de la hora actual (contando el cruce
    de medianoche), y que hoy no se haya preparado ya ese modo.

    Devuelve {'modo', 'veces', 'dias', 'mensaje', 'plan',
    'confirmacion_requerida': True, 'ejecuta_sola': False} o
    None sin patrón. El plan viaja listo para
    `ejecutar_plan_preparar`, que pedirá el «sí» de siempre:
    sugerir no registra confirmación ni ejecuta nada."""
    ahora = ahora or datetime.now()
    ventana = max(0, int(ventana_min))
    hoy = ahora.date().isoformat()
    minutos_ahora = ahora.hour * 60 + ahora.minute
    por_modo = {}
    hechos_hoy = set()
    for evento in eventos or []:
        modo = _modo_de_evento(evento)
        momento = _momento_de_evento(evento) if modo else None
        if not modo or momento is None:
            continue
        fecha, minutos = momento
        if fecha > hoy:
            continue          # el futuro no es un hábito
        if fecha == hoy:
            hechos_hoy.add(modo)
            continue
        diferencia = abs(minutos - minutos_ahora) % 1440
        if min(diferencia, 1440 - diferencia) > ventana:
            continue
        grupo = por_modo.setdefault(
            modo, {'veces': 0, 'dias': set()})
        grupo['veces'] += 1
        grupo['dias'].add(fecha)
    candidatos = [
        (len(grupo['dias']), grupo['veces'], modo, grupo)
        for modo, grupo in por_modo.items()
        if len(grupo['dias']) >= MIN_DIAS_SUGERENCIA
        and modo not in hechos_hoy]
    if not candidatos:
        return None
    candidatos.sort(reverse=True)
    dias, veces, modo, _grupo = candidatos[0]
    mensaje = (
        f'Son las {ahora.hour}:{ahora.minute:02d} y a esta hora '
        f'sueles preparar el {_NOMBRE_MODO[modo]} (lo has hecho '
        f'{veces} veces en {dias} días distintos). ¿Quieres que '
        'lo prepare?')
    return {'modo': modo, 'veces': veces, 'dias': dias,
            'mensaje': mensaje,
            'plan': crear_plan_preparar(modo),
            'confirmacion_requerida': True,
            'ejecuta_sola': False}


# ------------------------------------------------------------ coordinador
def ejecutar_orden_ironman(texto, canal=None, obs=None,
                           coordenadas=None, ejecutor_clic=None,
                           ejecutor_navegador=None,
                           presencia_activa=False,
                           inactividad_seg=None,
                           senales_presencia=None,
                           ejecutor_preparar=None):
    """Punto de entrada para la integración (webstudio/Jarvis).

    Detecta la orden y la resuelve con las puertas de cada tipo.
    Siempre dict: {'ok', 'respuesta' (hablable), 'accion',
    'confirmacion_requerida', 'pendiente', 'plan'}. `pendiente`
    trae lo que espera el «sí» real (plan de clic/navegador/
    preparación, o el opt-in de presencia para que la integración
    lo persista: aquí no se guarda configuración y no se finge
    activada). `plan` trae el plan de navegador/preparación
    vigente para seguir paso a paso con
    `ejecutar_paso_navegador` / `ejecutar_plan_preparar`.

    Para el clic, `coordenadas` es la respuesta del modelo de
    visión sobre la captura; sin coordenadas devuelve
    pendiente={'tipo': 'necesita_vision', 'descripcion',
    'prompt': prompt_clic(...)} para que la integración capture,
    pregunte al modelo y vuelva a llamar con las coordenadas.
    Sin orden Iron Man: ok=False y respuesta que lo dice, sin
    tocar nada."""
    def salida(ok, respuesta, accion=None, confirmacion=False,
               pendiente=None, plan=None):
        return {'ok': ok, 'respuesta': respuesta,
                'accion': accion,
                'confirmacion_requerida': confirmacion,
                'pendiente': pendiente, 'plan': plan}

    orden = detectar_orden_ironman(texto)
    if orden is None:
        return salida(
            False,
            'Eso no suena a una orden de Jarvis Iron Man '
            '(«cambia a la escena…», «pica donde dice…», «abre '
            'la página…», «modo stream»…). No he tocado nada.')
    tipo = orden['tipo']
    if tipo in ('aclarar', 'rechazado'):
        return salida(False, orden['motivo'], accion=tipo)

    if tipo == 'obs_escena':
        if obs is None:
            return salida(
                False,
                'OBS no está configurado en Jarvis todavía, '
                'Mateo, así que no puedo cambiar de escena. '
                'No he hecho nada.', accion=tipo)
        resultado = obs.cambiar_escena(orden['escena'])
        if resultado.get('ok'):
            return salida(
                True,
                f'Listo: escena «{resultado.get("escena")}» en '
                'OBS.', accion=tipo)
        return salida(False, resultado.get('motivo') or
                      'OBS no pudo cambiar de escena.',
                      accion=tipo)
    if tipo in ('obs_grabacion_iniciar', 'obs_grabacion_detener'):
        if obs is None:
            return salida(
                False,
                'OBS no está configurado en Jarvis todavía, '
                'Mateo, así que no puedo tocar la grabación. '
                'No he hecho nada.', accion=tipo)
        if tipo == 'obs_grabacion_iniciar':
            resultado = obs.iniciar_grabacion()
            respuesta_ok = 'Listo: grabando en OBS.'
        else:
            resultado = obs.detener_grabacion()
            respuesta_ok = 'Listo: grabación detenida en OBS.'
            if resultado.get('ruta'):
                respuesta_ok += (f' Quedó en '
                                 f'{resultado["ruta"]}.')
        if resultado.get('ok'):
            return salida(True, respuesta_ok, accion=tipo)
        return salida(False, resultado.get('motivo') or
                      'OBS no pudo con la grabación.',
                      accion=tipo)
    if tipo in ('obs_stream_iniciar', 'obs_stream_detener'):
        resultado = ejecutar_stream_obs(
            obs, tipo == 'obs_stream_iniciar', canal=canal)
        return salida(resultado['ok'], resultado['respuesta'],
                      accion=tipo,
                      confirmacion=resultado[
                          'confirmacion_requerida'],
                      pendiente=resultado['pendiente'])

    if tipo == 'clic':
        if coordenadas is None:
            return salida(
                False,
                f'Voy a mirar la pantalla para buscar '
                f'«{orden["descripcion"]}», Mateo.',
                accion='clic_necesita_vision',
                pendiente={
                    'tipo': 'necesita_vision',
                    'descripcion': orden['descripcion'],
                    'prompt': prompt_clic(orden['descripcion'])})
        plan = plan_clic(orden['descripcion'], coordenadas)
        if not plan['ok']:
            return salida(False, plan['motivo'], accion='clic')
        resultado = ejecutar_clic(plan, ejecutor=ejecutor_clic,
                                  canal=canal)
        return salida(resultado['ok'], resultado['respuesta'],
                      accion='clic',
                      confirmacion=resultado[
                          'confirmacion_requerida'],
                      pendiente=resultado['pendiente'], plan=plan)

    if tipo in ('navegador_abrir', 'navegador_buscar'):
        plan = crear_plan_navegador(orden=orden)
        resultado = ejecutar_paso_navegador(
            plan, ejecutor=ejecutor_navegador, canal=canal)
        return salida(resultado['ok'], resultado['respuesta'],
                      accion=tipo,
                      confirmacion=resultado[
                          'confirmacion_requerida'],
                      pendiente=resultado['plan']
                      if resultado['confirmacion_requerida']
                      else None,
                      plan=resultado['plan'])

    if tipo == 'presencia_consultar':
        resultado = clasificar_presencia(
            presencia_activa, inactividad_seg=inactividad_seg,
            senales=senales_presencia)
        return salida(resultado['estado'] != 'desactivada',
                      resultado['respuesta'], accion=tipo,
                      pendiente={'tipo': 'presencia',
                                 **resultado})
    if tipo in ('presencia_activar', 'presencia_desactivar'):
        activar = tipo == 'presencia_activar'
        return salida(
            False,
            ('Vale, Mateo: dejo la detección de presencia '
             'pendiente de activar en tus ajustes (es opt-in y '
             'solo usa señales locales de esta PC). Todavía no '
             'está activada.' if activar else
             'Vale, Mateo: dejo la detección de presencia '
             'pendiente de desactivar en tus ajustes. Todavía '
             'no está desactivada.'),
            accion=tipo,
            pendiente={'tipo': 'opt_in_presencia',
                       'valor': activar})

    if tipo == 'preparar_pc':
        plan = crear_plan_preparar(orden['modo'])
        resultado = ejecutar_plan_preparar(
            plan, ejecutor_accion=ejecutor_preparar, canal=canal)
        return salida(resultado['ok'], resultado['respuesta'],
                      accion=tipo,
                      confirmacion=resultado[
                          'confirmacion_requerida'],
                      pendiente=resultado['pendiente'], plan=plan)
    return salida(False, 'Esa orden no la sé resolver todavía. '
                         'No he tocado nada.', accion=tipo)
