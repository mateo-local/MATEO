"""MATEO como bot de Discord y Telegram.

El propio MATEO (no un bot generado) contesta en un servidor de Discord o
en un chat de Telegram usando su motor local (llama.cpp, `core/engine.py`).
No hay un segundo motor: el núcleo (`MateoBot`) llama a `LocalEngine.chat`
exactamente como lo hace la app de escritorio, sin herramientas y sin
búsqueda web — el bot solo conversa, no ejecuta acciones en el equipo.

Librerías elegidas:

· Telegram: ninguna nueva. La Bot API es REST simple (`getUpdates` /
  `sendMessage`) y se cubre con `requests`, que ya es dependencia del
  proyecto. Añadir `python-telegram-bot` solo sumaría peso (asyncio,
  httpx…) para hacer lo mismo.
· Discord: `discord.py` (>= 2.3), dependencia OPCIONAL y comentada en
  `requirements.txt`. Discord exige mantener una conexión de gateway
  (websocket) con latidos y reconexiones; reimplementarla a mano con
  `requests` + `websockets` sería frágil y es justo lo que discord.py ya
  resuelve y mantiene. Sin ella instalada, el bot avisa y no se rompe.

Token: SOLO por variable de entorno (`DISCORD_TOKEN` / `TELEGRAM_TOKEN`),
nunca en el código, en `settings.json` ni en ningún archivo. Sin token el
bot lo dice claro y sale con código 2, sin conectarse a nada. El token
tampoco sale nunca en los registros: va dentro de la URL de la Bot API
de Telegram, y las excepciones de `requests` incluyen esa URL, así que
los errores de red solo se registran como tipo + estado HTTP, nunca con
el mensaje completo de la excepción ni con URLs.

Lista blanca (opcional, modo privado): por defecto el bot contesta a
cualquiera, como siempre. Si se activa el modo privado, solo contestan
los IDs de usuario autorizados y cualquier otro se deniega. Se configura
con variables de entorno, con la CLI (ver `main`) o desde la app en
Ajustes → Bot (las mismas claves en `settings.json`):
`BOT_PRIVATE=1`, `DISCORD_ALLOWED_USER_IDS=123,456`,
`TELEGRAM_ALLOWED_USER_IDS=789`. Los IDs son los numéricos de Discord /
Telegram (en Telegram se ven con `@userinfobot`, en Discord con
«Copiar ID de usuario» en modo desarrollador). También se pueden pasar
como `allowed_discord_ids` / `allowed_telegram_ids` al construir
`MateoBot`, o en `settings` con las claves `bot_allowed_discord_ids`,
`bot_allowed_telegram_ids` y `bot_private`.

ADVERTENCIA (N-06, 1.6.2): el modo privado viene DESACTIVADO por defecto
por decisión del proyecto — no se cambió el comportamiento por defecto a
escondidas. En modo público, cualquiera que encuentre tu bot puede usar
tu modelo local (consume CPU/GPU y RAM de tu PC). Por eso, cada vez que
el bot arranca en público deja el aviso `PUBLIC_MODE_WARNING` en el
registro (y `--check` lo enseña): actívalo con `BOT_PRIVATE=1`, con
`--private` o en Ajustes → Bot, y autoriza solo tus IDs.

Arranque y parada::

    python -m services.bot --discord    # Ctrl+C para parar
    python -m services.bot --telegram   # Ctrl+C para parar
    python -m services.bot --discord --model "Qwen2.5-7B"
    python -m services.bot --telegram --check   # valida token y modelo, sin conectar

Comandos (en ambas plataformas): ``!mateo <texto>`` o ``/mateo <texto>``
para chatear, mencionar al bot en un grupo, escribirle directamente en
privado (Telegram), y ``/start``, ``/help`` o ``/ayuda`` para la ayuda.

Límite por usuario (1.6.8): aunque el bot sea público, cada usuario solo
puede pedir 30 respuestas cada 10 minutos (configurable con
`BOT_RATE_LIMIT_MAX` / `BOT_RATE_LIMIT_WINDOW_SECONDS`); al pasarse, el
bot le pide esperar, y cada vez que insiste la espera se duplica (de 60 s
a 600 s como mucho, `BOT_RATE_LIMIT_BACKOFF_SECONDS` /
`BOT_RATE_LIMIT_BACKOFF_MAX_SECONDS`). `BOT_RATE_LIMIT_MAX=0` lo
desactiva. El modo privado sigue desactivado por defecto por decisión
del proyecto: el límite no lo cambia. Tope de registros (1.6.9): el
limitador no guarda más de 500 usuarios distintos con registro activo
(`BOT_RATE_LIMIT_MAX_USERS`, configurable; nunca se puede desactivar:
un 0 o negativo vuelve al valor seguro por defecto, 500); al llenarse
expulsa primero al menos activo con cuota restante, nunca a uno
bloqueado ni a uno que agotó su cuota, y si todos están bloqueados o
en cuota el recién llegado espera sin crear registro.
"""
from __future__ import annotations

import argparse
import asyncio
import math
import os
import re
import sys
import threading
import time
from collections import deque

import requests

from core.respuestas_externas import (
    RespuestaExternaError,
    leer_json,
    resumen_error_seguro,
)
# ------------------------------------------------------------------ constantes
HELP_TEXT = (
    'Hola, soy MATEO, un asistente de IA que corre en local en el equipo '
    'de mi dueño. Para hablar conmigo:\n'
    '- Escribe `!mateo <tu mensaje>` o `/mateo <tu mensaje>`.\n'
    '- En un grupo, también puedes mencionarme (@MATEO) con tu mensaje.\n'
    '- En Telegram, en privado basta con escribirme directamente.\n'
    'Respondo con el modelo local instalado; no navego por internet ni '
    'ejecuto acciones en el equipo, solo converso.'
)

BUSY_TEXT = 'Estoy respondiendo a otro mensaje, espera un momento y vuelve a intentarlo.'
NO_MODEL_TEXT = (
    'No hay ningún modelo instalado. Instala uno desde la pestaña Modelos '
    'de MATEO y vuelve a intentarlo.'
)
ERROR_TEXT = (
    'No pude responder ahora mismo (el motor local falló o no está '
    'disponible). Inténtalo de nuevo en un momento.'
)
UNAUTHORIZED_TEXT = (
    'Este bot es privado y solo responde a usuarios autorizados.'
)

# (N-06, 1.6.2) Aviso de modo público: el texto es el mismo en el registro
# de arranque, en `--check` y en Ajustes → Bot, para que el riesgo no se
# lea de tres formas distintas. No lleva el token ni ningún ID.
PUBLIC_MODE_WARNING = (
    'ADVERTENCIA: el bot está en modo público. Cualquiera que encuentre '
    'tu bot puede usar tu modelo local (consume CPU/GPU y RAM de tu PC). '
    'Activa el modo privado con BOT_PRIVATE=1, con --private o en '
    'Ajustes → Bot, y autoriza solo tus IDs de usuario.'
)


def public_mode_warning(bot):
    """Aviso de modo público para `bot` (o None si es privado).

    Función pura para que la UI y las pruebas la usen sin arrancar nada:
    devuelve `PUBLIC_MODE_WARNING` cuando el bot contestaría a cualquiera.
    """
    if getattr(bot, 'private', False):
        return None
    return PUBLIC_MODE_WARNING


def _warn_if_public(bot):
    """Deja el aviso de modo público en el registro (stderr) si el bot no
    es privado. Devuelve True cuando avisó, False cuando es privado."""
    warning = public_mode_warning(bot)
    if warning is None:
        return False
    print(warning, file=sys.stderr)
    return True

# El usuario puede pegar textos largos; el prompt que llega al modelo se
# recorta para no comerse la ventana de contexto con un solo mensaje.
MAX_PROMPT_CHARS = 4000
# Historial por chat que se le pasa al modelo (10 intercambios). Es memoria
# de conversación, no se guarda en disco: al parar el bot se pierde.
MAX_HISTORY_MESSAGES = 20
# Límites de mensaje de cada plataforma: la respuesta se parte en trozos.
DISCORD_LIMIT = 2000
TELEGRAM_LIMIT = 4096

TELEGRAM_API = 'https://api.telegram.org/bot'
# Long polling: Telegram retiene la petición hasta 30 s si no hay novedades.
TELEGRAM_POLL_TIMEOUT = 30
# Espera entre reintentos cuando la red falla: sin pausa, un corte de
# internet convertiría el bot en un bucle que martillea la API.
TELEGRAM_RETRY_DELAY = 5

# Límites de uso por usuario (H-08, 1.6.8): el candado global ya impide
# generaciones simultáneas, pero no frena a un solo usuario que acapare
# el modelo. Cada usuario (por plataforma + ID) puede pedir como mucho
# `BOT_RATE_LIMIT_MAX` respuestas por ventana de
# `BOT_RATE_LIMIT_WINDOW_SECONDS` segundos; al pasarse, el bot le pide
# esperar, y cada vez que insiste la espera se DUPLICA
# (`BOT_RATE_LIMIT_BACKOFF_SECONDS`, hasta
# `BOT_RATE_LIMIT_BACKOFF_MAX_SECONDS`). Los valores por defecto son
# generosos a propósito (30 respuestas cada 10 min): un humano que habla
# normal no los nota, y un abuso sostenido se queda esperando cada vez
# más sin gastar CPU/GPU. `BOT_RATE_LIMIT_MAX=0` desactiva el límite.
# El modo privado NO cambia: sigue desactivado por defecto por decisión
# del proyecto (1.6.2, N-06) y solo Mateo lo cambia.
# Tope de usuarios distintos con registro activo (1.6.9, hallazgo P1):
# `_limpiar()` borra registros viejos, pero dentro de una misma ventana
# cada usuario nuevo creaba un registro sin límite y un bot público
# podía crecer en memoria sin freno. Medido en esta máquina (CPython,
# `sys.getsizeof`): un registro con 1 marca son ~1.040 B (dict 184 B +
# deque 760 B + float 24 B + clave ~70 B) y con la ventana llena de 30
# marcas ~1.660 B; 500 registros quedan por debajo de 1 MiB en el peor
# caso, mientras que 10.000 usuarios distintos sin tope ya son ~10 MiB.
# Un bot personal no ve 500 usuarios distintos en 600 s (el de Mateo
# tiene 2 seguidores), así que 500 deja margen de sobra sin tocar a
# nadie legítimo. (1.6.10, H-02) `BOT_RATE_LIMIT_MAX_USERS=0` o
# negativo NO quita el tope: vuelve al valor seguro por defecto (500).
# El tope de registros no se puede desactivar por ninguna vía
# (constructor, variable de entorno ni settings.json), así la
# protección de memoria del limitador existe siempre. (1.6.11, H-02
# máximo / H-04) Tampoco se puede subir por encima de
# `BOT_RATE_LIMIT_MAX_USERS_MAX` (10000, el mismo máximo que
# `core/config.py::LIMITS` aplica a settings.json): cualquier valor
# mayor queda en 10000 en las tres capas, así la memoria del
# limitador no puede crecer sin freno por ninguna vía.
BOT_RATE_LIMIT_MAX = 30
BOT_RATE_LIMIT_WINDOW_SECONDS = 600
BOT_RATE_LIMIT_BACKOFF_BASE_SECONDS = 60
BOT_RATE_LIMIT_BACKOFF_MAX_SECONDS = 600
BOT_RATE_LIMIT_MAX_USERS = 500
BOT_RATE_LIMIT_MAX_USERS_MAX = 10000

RATE_LIMIT_TEXT = (
    'Has enviado demasiados mensajes seguidos. Espera {segundos} s y '
    'vuelve a intentarlo.')

HELP_WORDS = {'', 'ayuda', 'help', '?'}

_COMMAND_RE = re.compile(r'^[!/]mateo(?:@[\w.-]+)?(?:\s+(.*))?$',
                         re.DOTALL | re.IGNORECASE)
_SIMPLE_COMMAND_RE = re.compile(r'^[!/](start|help|ayuda)(?:@[\w.-]+)?(?:\s|$)',
                                re.IGNORECASE)
_MENTION_RE = re.compile(r'<@!?\d+>')


def _strip_mentions(text, bot_username=None):
    """Quita menciones (`<@123…>` de Discord, `@nombre` de Telegram) y el
    espacio que dejan, para que el prompt que llega al modelo sea limpio."""
    cleaned = _MENTION_RE.sub('', text)
    if bot_username:
        cleaned = re.sub(r'@' + re.escape(bot_username) + r'\b', '',
                         cleaned, flags=re.IGNORECASE)
    return ' '.join(cleaned.split())


# ---------------------------------------------------------------------- tokens
def get_discord_token(env=None):
    """Token de Discord, solo de variable de entorno. Vacío = None."""
    value = (env if env is not None else os.environ).get('DISCORD_TOKEN', '')
    return value.strip() or None


def get_telegram_token(env=None):
    """Token de Telegram, solo de variable de entorno. Vacío = None."""
    value = (env if env is not None else os.environ).get('TELEGRAM_TOKEN', '')
    return value.strip() or None


def _parse_id_list(value):
    """IDs de usuario autorizados desde una cadena '123,456', una lista o
    una tupla. Solo valen enteros (los IDs de Discord y Telegram son
    numéricos); cualquier otro valor se ignora sin romper nada."""
    if value is None:
        return set()
    if isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raw = str(value).replace(';', ',').split(',')
    allowed = set()
    for item in raw:
        item = str(item).strip()
        if not item:
            continue
        try:
            allowed.add(str(int(item)))
        except ValueError:
            continue
    return allowed


def _get_allowed_ids(env=None, settings=None, env_name='', settings_key=''):
    """Lista blanca de una plataforma: primero el argumento de `settings`
    si lo trae, si no la variable de entorno. Vacía = sin restricción
    (salvo que el modo privado esté activo, que deniega por defecto)."""
    env = env if env is not None else os.environ
    if isinstance(settings, dict) and settings.get(settings_key):
        return _parse_id_list(settings.get(settings_key))
    return _parse_id_list(env.get(env_name, ''))


def _private_mode_on(env=None, settings=None):
    """Modo privado activo por `BOT_PRIVATE=1` (o 'true'/'yes'), por
    `settings['bot_private']` o por la CLI (`--private`). Por defecto
    apagado: el bot sigue contestando a cualquiera, como antes.

    Precedencia (1.6.2, N-06): la variable de entorno manda cuando está
    definida — también `BOT_PRIVATE=0` apaga el modo — porque es el
    interruptor sin tocar archivos. Si no está definida, manda `settings`
    (el interruptor de Ajustes → Bot, que se guarda en `settings.json`).
    Sin la precedencia de entorno, la clave guardada (`False` por
    defecto) taparía siempre a `BOT_PRIVATE=1` y la ruta por variable de
    entorno quedaría muerta."""
    env = env if env is not None else os.environ
    raw = env.get('BOT_PRIVATE', None)
    if raw is not None and str(raw).strip() != '':
        return str(raw).strip().lower() in {'1', 'true', 'yes', 'si', 'sí'}
    if isinstance(settings, dict) and settings.get('bot_private') is not None:
        return bool(settings.get('bot_private'))
    return False


def _redact(text, token=None):
    """Quita un secreto de un texto antes de registrarlo: el token nunca
    debe aparecer en consola, ni siquiera dentro de una URL o de un
    mensaje de excepción de `requests` (que incluye la URL completa)."""
    if not text:
        return ''
    text = str(text)
    if token:
        text = text.replace(token, '[TOKEN]')
    return text


def _http_error_summary(exc):
    """Resumen seguro de un error de red/HTTP para registrarlo: solo el
    tipo de error y el estado HTTP, NUNCA el mensaje completo de la
    excepción (las de `requests` incluyen la URL, y en Telegram la URL
    lleva el token del bot).

    (D-02) La lógica vive en `core/respuestas_externas.py`; aquí queda el
    nombre que ya usan los tests y el resto del módulo."""
    return resumen_error_seguro(exc)


# ------------------------------------------------------------------- troceado
def split_message(text, limit):
    """Parte una respuesta larga en trozos de como mucho `limit` caracteres.

    Corta por párrafos y luego por líneas cuando cabe, para no partir una
    frase por la mitad si hay un salto cerca; si ni una línea cabe, corta
    en duro. Nunca devuelve trozos vacíos ni trozos por encima del límite.
    """
    text = text or ''
    if len(text) <= limit:
        return [text] if text else []
    chunks, current = [], ''
    for paragraph in text.split('\n'):
        piece = paragraph + '\n'
        if len(current) + len(piece) <= limit:
            current += piece
            continue
        if current:
            chunks.append(current.rstrip('\n'))
            current = ''
        while len(piece) > limit:
            chunks.append(piece[:limit])
            piece = piece[limit:]
        current = piece
    if current.strip():
        chunks.append(current.rstrip('\n'))
    return [c for c in chunks if c]


# ------------------------------------------------------------------ parseo
def parse_incoming(text, *, is_private=False, bot_username=None, mentioned=False):
    """Decide qué hacer con un mensaje entrante.

    Devuelve ``(kind, prompt)`` con ``kind`` en ``'chat'``, ``'help'`` o
    ``'ignore'``. Es la misma regla en Discord y Telegram: comando
    ``!mateo``/``/mateo``, mención al bot, mensaje directo en privado
    (Telegram) o comando de ayuda; cualquier otro mensaje de grupo se
    ignora para no responder a conversaciones que no van con el bot.
    """
    if not text:
        return ('ignore', '')
    raw = text.strip()
    if not raw:
        return ('ignore', '')
    if _SIMPLE_COMMAND_RE.match(raw):
        return ('help', '')
    match = _COMMAND_RE.match(raw)
    if match:
        prompt = (match.group(1) or '').strip()
        if prompt.lower() in HELP_WORDS:
            return ('help', '')
        return ('chat', prompt)
    if raw.startswith('/'):
        # Otro comando (/start ya se trató arriba, /foo es de otro bot).
        return ('ignore', '')
    is_mentioned = bool(mentioned)
    if bot_username and ('@' + bot_username).lower() in raw.lower():
        is_mentioned = True
    if is_mentioned:
        prompt = _strip_mentions(raw, bot_username)
        if prompt.lower() in HELP_WORDS:
            return ('help', '')
        return ('chat', prompt)
    if is_private:
        return ('chat', raw)
    return ('ignore', '')


def _entero_config(valor, defecto, minimo, bajo_minimo='minimo',
                 maximo=None):
    """Entero de configuración (entorno / settings / constructor): lo que
    no sea un entero válido se ignora y manda el valor por defecto; por
    debajo del mínimo se usa el mínimo (`max` 0 = sin límite), salvo
    `bajo_minimo='defecto'`, que manda el valor por defecto (1.6.10,
    H-02: el tope de usuarios no se puede desactivar, así que un 0 o
    negativo no se deja en 0 ni se baja al mínimo 1 — que expulsaría a
    casi todo el mundo — sino que vuelve al seguro por defecto, 500).
    (1.6.11, H-02 máximo / H-04) Si se pasa `maximo`, un valor por
    encima queda en `maximo` (clamp silencioso al valor seguro, el
    mismo patrón que el proyecto ya usa para la configuración
    inválida): el tope de usuarios no puede pasar de 10000 por
    ninguna vía."""
    if valor is None:
        return defecto
    try:
        numero = int(str(valor).strip())
    except (TypeError, ValueError):
        return defecto
    if numero < minimo:
        return defecto if bajo_minimo == 'defecto' else minimo
    if maximo is not None and numero > maximo:
        return maximo
    return numero


def _config_limites(env=None, settings=None, overrides=None):
    """(máximo, ventana, base, tope, max_usuarios) del limitador por
    usuario.

    Precedencia: argumento del constructor, si no variable de entorno, si
    no `settings`, si no el valor generoso por defecto. Las claves de
    `settings` son `bot_rate_limit_max`, `bot_rate_limit_window_seconds`,
    `bot_rate_limit_backoff_seconds`, `bot_rate_limit_backoff_max_seconds`
    y `bot_rate_limit_max_users` (desde 1.6.8 las cuatro primeras están
    en `core/config.py::DEFAULT`, y desde 1.6.9 también la quinta, así
    que `settings.json` las conserva y esta vía funciona; antes solo
    servía la variable de entorno). `max_usuarios` 0 o negativo NO
    quita el tope: vuelve al valor seguro por defecto (500) — 1.6.10,
    H-02, el tope de registros no se puede desactivar por ninguna vía.
    (1.6.11, H-02 máximo / H-04) Tampoco se puede subir por encima
    de 10000 por ninguna vía: un valor mayor queda en 10000 (clamp),
    el mismo máximo que `core/config.py::LIMITS` aplica a
    settings.json."""
    env = env if env is not None else os.environ
    settings = settings if isinstance(settings, dict) else {}
    overrides = overrides or {}

    def _elige(nombre, env_nombre, clave, defecto, minimo,
               bajo_minimo='minimo', maximo=None):
        if overrides.get(nombre) is not None:
            return _entero_config(overrides[nombre], defecto, minimo,
                                  bajo_minimo, maximo)
        if env.get(env_nombre) not in (None, ''):
            return _entero_config(env.get(env_nombre), defecto, minimo,
                                  bajo_minimo, maximo)
        if settings.get(clave) is not None:
            return _entero_config(settings.get(clave), defecto, minimo,
                                  bajo_minimo, maximo)
        return defecto

    return (
        _elige('max', 'BOT_RATE_LIMIT_MAX', 'bot_rate_limit_max',
               BOT_RATE_LIMIT_MAX, 0),
        _elige('window', 'BOT_RATE_LIMIT_WINDOW_SECONDS',
               'bot_rate_limit_window_seconds',
               BOT_RATE_LIMIT_WINDOW_SECONDS, 1),
        _elige('backoff_base', 'BOT_RATE_LIMIT_BACKOFF_SECONDS',
               'bot_rate_limit_backoff_seconds',
               BOT_RATE_LIMIT_BACKOFF_BASE_SECONDS, 1),
        _elige('backoff_max', 'BOT_RATE_LIMIT_BACKOFF_MAX_SECONDS',
               'bot_rate_limit_backoff_max_seconds',
               BOT_RATE_LIMIT_BACKOFF_MAX_SECONDS, 1),
        _elige('max_users', 'BOT_RATE_LIMIT_MAX_USERS',
               'bot_rate_limit_max_users',
               BOT_RATE_LIMIT_MAX_USERS, 1, 'defecto',
               BOT_RATE_LIMIT_MAX_USERS_MAX),
    )


class _RateLimiter:
    """Límite de generaciones por usuario con pausa progresiva (H-08).

    Cada clave (normalmente `(plataforma, id_de_usuario)`) puede pedir
    como mucho `max_per_window` generaciones por ventana de
    `window_seconds` segundos. Al pasarse, `check()` devuelve los
    segundos de espera (la primera vez `backoff_base_seconds`) y el
    usuario queda bloqueado hasta entonces; cada intento mientras está
    bloqueado DUPLICA la espera (hasta `backoff_max_seconds`). Una
    generación aceptada resetea la racha de excesos. `max_per_window` 0
    = sin límite. Seguro para hilos (Discord contesta desde
    `asyncio.to_thread` y Telegram desde el polling). El reloj es
    inyectable (`now`) para las pruebas.

    Tope de registros (1.6.9, hallazgo P1): `_registros` no puede pasar
    de `max_users` entradas (`BOT_RATE_LIMIT_MAX_USERS`, 500 por
    defecto). El tope NUNCA se puede desactivar (1.6.10, H-02): un 0 o
    negativo en constructor, variable de entorno o settings.json vuelve
    al valor seguro por defecto, 500. Tampoco se puede subir por
    encima de 10000 (1.6.11, H-02 máximo / H-04): un valor mayor
    queda en 10000 por constructor, variable de entorno y settings.json
    (las tres capas acotan). Cuando llega un usuario nuevo con
    llena, primero se limpia lo viejo (`_limpiar`) y si sigue llena se
    expulsa al registro menos activo que se puede soltar sin romper
    ningún límite: nunca uno bloqueado activamente (su castigo se
    mantiene) ni uno que ya agotó su cuota en la ventana (su límite se
    mantiene); solo un usuario con cuota restante y actividad más
    antigua, cuyo contador parcial se pierde sin más consecuencia que
    recuperar la ventana antes de tiempo. Si TODOS están bloqueados o
    en cuota no se expulsa a nadie: el recién llegado recibe una espera
    (`backoff_base_seconds`) SIN crear registro, así la memoria no crece
    ni un byte y los bloqueos se conservan.
    """

    def __init__(self, max_per_window=BOT_RATE_LIMIT_MAX,
                 window_seconds=BOT_RATE_LIMIT_WINDOW_SECONDS,
                 backoff_base_seconds=BOT_RATE_LIMIT_BACKOFF_BASE_SECONDS,
                 backoff_max_seconds=BOT_RATE_LIMIT_BACKOFF_MAX_SECONDS,
                 max_users=BOT_RATE_LIMIT_MAX_USERS,
                 now=None):
        self.max_per_window = max(0, int(max_per_window))
        self.window_seconds = max(1, int(window_seconds))
        self.backoff_base_seconds = max(1, int(backoff_base_seconds))
        self.backoff_max_seconds = max(1, int(backoff_max_seconds))
        # (1.6.10, H-02) El tope de registros no se puede desactivar:
        # un 0 o negativo vuelve al valor seguro por defecto (500) en
        # vez de quedarse en 0 (sin tope, memoria sin freno).
        # (1.6.11, H-02 máximo / H-04) Tampoco se puede subir por
        # encima de 10000: el limitador es la última defensa y acota
        # aquí mismo, así que un valor mayor queda en 10000 venga de
        # donde venga (antes solo lo acotaba `core/config.py` cuando
        # venía de settings.json; por constructor o variable de
        # entorno pasaba tal cual). Un valor válido entre 1 y 10000
        # se respeta.
        _usuarios = int(max_users)
        self.max_users = (min(BOT_RATE_LIMIT_MAX_USERS_MAX, _usuarios)
                          if _usuarios >= 1
                          else BOT_RATE_LIMIT_MAX_USERS)
        self._now = now or time.monotonic
        self._lock = threading.Lock()
        self._registros = {}

    def check(self, key):
        """None si la petición pasa; si no, los segundos que faltan."""
        if self.max_per_window <= 0:
            return None
        now = self._now()
        with self._lock:
            registro = self._registros.get(key)
            if registro is None:
                if (self.max_users > 0
                        and len(self._registros) >= self.max_users):
                    self._limpiar(now)
                    if len(self._registros) >= self.max_users:
                        if not self._expulsar_inactivo(now):
                            # Tabla llena de bloqueados o en cuota: el
                            # recién llegado espera sin crear registro.
                            return self.backoff_base_seconds
                registro = {'times': deque(), 'blocked_until': 0.0,
                            'excess': 0}
                self._registros[key] = registro
            if now < registro['blocked_until']:
                registro['excess'] += 1
                wait = min(self.backoff_base_seconds
                           * (2 ** registro['excess']),
                           self.backoff_max_seconds)
                registro['blocked_until'] = now + wait
                return wait
            while (registro['times']
                   and registro['times'][0] <= now - self.window_seconds):
                registro['times'].popleft()
            if len(registro['times']) >= self.max_per_window:
                registro['excess'] = 0
                registro['blocked_until'] = now + self.backoff_base_seconds
                return self.backoff_base_seconds
            registro['times'].append(now)
            registro['excess'] = 0
            self._limpiar(now)
            return None

    def _expulsar_inactivo(self, now):
        """Expulsa el registro menos activo que se puede soltar sin romper
        ningún límite en vigor: ni bloqueado activamente ni con la cuota
        de la ventana agotada (las marcas viejas ya las quitó `_limpiar`,
        así que `len(times)` es la cuota real en la ventana). Entre los
        expulsables, el de actividad más antigua (`times[-1]`; sin
        marcas, el más viejo de todos). True si expulsó a alguien.
        Se llama con el candado tomado (desde `check`)."""
        candidato = None
        candidato_actividad = None
        for key, registro in self._registros.items():
            if registro['blocked_until'] > now:
                continue
            if len(registro['times']) >= self.max_per_window:
                continue
            actividad = (registro['times'][-1] if registro['times']
                         else float('-inf'))
            if (candidato is None
                    or actividad < candidato_actividad):
                candidato = key
                candidato_actividad = actividad
        if candidato is None:
            return False
        del self._registros[candidato]
        return True

    def _limpiar(self, now):
        """Borra registros sin actividad reciente ni bloqueo activo, para
        que el diccionario no crezca con cada usuario que pasa por el
        bot. Se llama con el candado tomado (desde `check`)."""
        for key in list(self._registros):
            registro = self._registros[key]
            while (registro['times']
                   and registro['times'][0] <= now - self.window_seconds):
                registro['times'].popleft()
            if not registro['times'] and registro['blocked_until'] <= now:
                del self._registros[key]


# ---------------------------------------------------------------------- núcleo
class MateoBot:
    """El bot en sí: parsea, llama al motor local y guarda el historial.

    `engine` es inyectable (las pruebas pasan un doble); si no se pasa, se
    crea un `LocalEngine` real la primera vez que hace falta, nunca antes,
    para que `--check` y los errores de token no arranquen llama-server.
    Sin herramientas (`tools=None`): el bot solo conversa, no lee archivos
    ni ejecuta nada en el equipo, y la búsqueda web queda fuera aunque esté
    activada en Ajustes — un chat de grupo no debe poder dispararla.
    """

    def __init__(self, engine=None, settings=None, model=None,
                 allowed_discord_ids=None, allowed_telegram_ids=None,
                 private=None, env=None, rate_limit_max=None,
                 rate_limit_window=None, rate_limit_backoff_base=None,
                 rate_limit_backoff_max=None, rate_limit_max_users=None):
        self._engine = engine
        self.settings = dict(settings) if settings is not None else None
        if self.settings is None:
            from core.config import load_settings
            self.settings = load_settings()
        self.model = model or self.settings.get('model') or ''
        self._history = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        # Lista blanca (S-06): por defecto vacía y modo privado apagado,
        # así el bot contesta a cualquiera como siempre. Con el modo
        # privado activo, solo los IDs de estas listas usan el bot y
        # cualquier otro (o un autor sin identificar) se deniega.
        env = env if env is not None else os.environ
        self.allowed_discord_ids = (
            _parse_id_list(allowed_discord_ids)
            if allowed_discord_ids is not None else
            _get_allowed_ids(env, self.settings, 'DISCORD_ALLOWED_USER_IDS',
                             'bot_allowed_discord_ids'))
        self.allowed_telegram_ids = (
            _parse_id_list(allowed_telegram_ids)
            if allowed_telegram_ids is not None else
            _get_allowed_ids(env, self.settings, 'TELEGRAM_ALLOWED_USER_IDS',
                             'bot_allowed_telegram_ids'))
        self.private = (bool(private) if private is not None else
                        _private_mode_on(env, self.settings))
        # (H-08, 1.6.8) Límite por usuario: generoso por defecto y
        # desactivable con 0; no cambia el modo privado. (1.6.9) El
        # limitador además no guarda más de `max_usuarios` registros
        # activos (`BOT_RATE_LIMIT_MAX_USERS`, 500 por defecto).
        # (1.6.10, H-02) Ese tope NO se puede desactivar: un 0 o
        # negativo vuelve a 500 por cualquier vía de configuración.
        # (1.6.11, H-02 máximo / H-04) Ni subir por encima de 10000:
        # un valor mayor queda en 10000 por cualquier vía.
        maximo, ventana, base, tope, max_usuarios = _config_limites(
            env, self.settings,
            {'max': rate_limit_max, 'window': rate_limit_window,
             'backoff_base': rate_limit_backoff_base,
             'backoff_max': rate_limit_backoff_max,
             'max_users': rate_limit_max_users})
        self.rate_limiter = (_RateLimiter(maximo, ventana, base, tope,
                                          max_usuarios)
                             if maximo > 0 else None)

    def is_authorized(self, author_id, platform=None):
        """¿Puede este usuario usar el bot? Sin modo privado, siempre sí.
        Con modo privado, solo si su ID está en la lista de su plataforma
        (sin plataforma, en cualquiera de las dos); un autor sin ID se
        deniega por defecto."""
        if not self.private:
            return True
        if author_id is None:
            return False
        author = str(author_id).strip()
        if platform == 'discord':
            return author in self.allowed_discord_ids
        if platform == 'telegram':
            return author in self.allowed_telegram_ids
        return (author in self.allowed_discord_ids
                or author in self.allowed_telegram_ids)

    @property
    def engine(self):
        if self._engine is None:
            from core.engine import LocalEngine
            self._engine = LocalEngine()
        return self._engine

    def shutdown(self):
        """Para el motor local si llegó a arrancar. Best-effort: parar el
        bot nunca debe fallar por no poder parar el motor."""
        engine = self._engine
        if engine is None:
            return
        try:
            engine.shutdown()
        except Exception:
            pass

    # ------------------------------------------------------------- respuesta
    def _build_messages(self, prompt, chat_id):
        history = list(self._history.get(chat_id, []))
        try:
            from core.context import build
            return build(self.settings, history, [], prompt)
        except Exception:
            # Sin contexto (ajustes raros, conocimiento roto): el chat sigue
            # funcionando con system + historia + mensaje, sin inventar nada.
            system = ('Eres MATEO, un asistente de IA local. Responde en el '
                      'mismo idioma en que te escribe el usuario.')
            return ([{'role': 'system', 'content': system}] + history
                    + [{'role': 'user', 'content': prompt}])

    def respond(self, prompt, chat_id='default'):
        """Pide una respuesta al modelo local para `prompt`.

        Devuelve el texto (puede ser un mensaje de error claro, nunca una
        excepción: un fallo del motor no debe tumbar el bot ni dejar el
        mensaje sin contestar). Una sola generación a la vez: llama-server
        es un único proceso y dos generaciones a la vez se pelearían por él;
        quien llega segundo recibe el aviso de ocupado.
        """
        prompt = (prompt or '').strip()
        if not prompt:
            return HELP_TEXT
        prompt = prompt[:MAX_PROMPT_CHARS]
        if not self.model:
            return NO_MODEL_TEXT
        if not self._lock.acquire(blocking=False):
            return BUSY_TEXT
        try:
            messages = self._build_messages(prompt, chat_id)
            options = {
                'temperature': float(self.settings.get('temperature', 0.7)),
                'top_p': float(self.settings.get('top_p', 0.95)),
                'repeat_penalty': float(self.settings.get('repeat_penalty', 1.1)),
                'max_tokens': int(self.settings.get('max_tokens', 2048)),
            }
            self._stop.clear()
            pieces = []
            try:
                result = self.engine.chat(
                    self.model, messages, options, self._stop,
                    pieces.append)
            except Exception:
                return ERROR_TEXT
            text = (result or '').strip() or ''.join(pieces).strip()
            if not text:
                return ERROR_TEXT
            history = self._history.setdefault(chat_id, [])
            history.append({'role': 'user', 'content': prompt})
            history.append({'role': 'assistant', 'content': text})
            del history[:-MAX_HISTORY_MESSAGES]
            return text
        finally:
            self._lock.release()

    def handle_text(self, text, chat_id='default', *, is_private=False,
                    bot_username=None, mentioned=False, author_id=None,
                    platform=None):
        """Punto de entrada común de Discord y Telegram.

        Devuelve la respuesta que hay que enviar, o None si el mensaje no
        iba dirigido al bot (entonces no se contesta nada). Con el modo
        privado activo, un usuario no autorizado recibe el aviso de
        denegación en vez de usar el modelo."""
        if not self.is_authorized(author_id, platform):
            kind, _prompt = parse_incoming(
                text, is_private=is_private, bot_username=bot_username,
                mentioned=mentioned)
            if kind == 'ignore':
                return None
            return UNAUTHORIZED_TEXT
        kind, prompt = parse_incoming(
            text, is_private=is_private, bot_username=bot_username,
            mentioned=mentioned)
        if kind == 'ignore':
            return None
        if kind == 'help':
            return HELP_TEXT
        if self.rate_limiter is not None:
            # Solo el chat consume el modelo: la ayuda no se limita y los
            # mensajes ignorados ni llegan aquí. Sin ID de autor (no
            # debería pasar en Discord/Telegram), todos los anónimos
            # comparten un mismo cubo por plataforma.
            author_key = (str(author_id) if author_id is not None
                          else 'anon')
            wait = self.rate_limiter.check((platform, author_key))
            if wait is not None:
                return RATE_LIMIT_TEXT.format(segundos=math.ceil(wait))
        return self.respond(prompt, chat_id)


def _discord_error_kind(exc, discord_module):
    """Clasifica un error de Discord sin registrar secretos: 'permissions'
    (403, el bot no puede enviar en ese canal), 'rate_limit' (429),
    'connection' (desconexión del gateway) o 'other'. Las clases se
    buscan con `getattr` porque `discord.py` es opcional y en las pruebas
    se sustituye por un módulo falso que no las tiene todas."""
    def _is(name):
        cls = getattr(discord_module, name, None)
        return isinstance(cls, type) and isinstance(exc, cls)
    if _is('Forbidden'):
        return 'permissions'
    if _is('HTTPException'):
        status = getattr(exc, 'status', None)
        if status == 429:
            return 'rate_limit'
        if status == 403:
            return 'permissions'
    if _is('ConnectionClosed') or _is('GatewayNotFound') or _is('ClientException'):
        return 'connection'
    if 'rate limit' in str(exc).lower() or '429' in str(exc):
        return 'rate_limit'
    return 'other'


def _discord_error_summary(exc):
    """Resumen registrable de un error de Discord: tipo + mensaje corto.
    Los errores de discord.py no llevan el token, pero nunca se registra
    la excepción entera por si una librería futura incluyera datos
    sensibles."""
    return f'{type(exc).__name__}: {str(exc)[:200]}'


# -------------------------------------------------------------------- Discord
def run_discord(token=None, bot=None):
    """Conecta a Discord y se queda contestando hasta Ctrl+C.

    Devuelve 0 al parar limpio, 2 si falta el token, el modelo o
    `discord.py`. El import es perezoso y dentro de la función: sin
    discord.py instalado, importar `services.bot` sigue funcionando (lo
    necesita Telegram y lo necesitan las pruebas).
    """
    token = token or get_discord_token()
    if not token:
        print('Error: falta el token. Define la variable de entorno '
              'DISCORD_TOKEN con el token de tu bot y vuelve a intentarlo.',
              file=sys.stderr)
        return 2
    try:
        import discord
    except ImportError:
        print('Error: discord.py no está instalado. Instálalo con:\n'
              '  pip install "discord.py>=2.3,<3"',
              file=sys.stderr)
        return 2
    bot = bot or MateoBot()
    if not bot.model:
        print('Error: ' + NO_MODEL_TEXT, file=sys.stderr)
        return 2
    # (N-06) El aviso sale ANTES de conectar, para que se vea aunque la
    # conexión falle después.
    _warn_if_public(bot)
    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents)

    @client.event
    async def on_ready():
        print(f'MATEO conectado a Discord como {client.user}. '
              'Ctrl+C para parar.')

    @client.event
    async def on_message(message):
        if message.author.bot or message.author == client.user:
            return
        try:
            mentioned = client.user in (getattr(message, 'mentions', []) or [])
            is_private = isinstance(message.channel, discord.DMChannel)
            reply = await asyncio.to_thread(
                bot.handle_text, message.content,
                chat_id=str(getattr(message.channel, 'id', 'discord')),
                is_private=is_private,
                bot_username=getattr(client.user, 'name', None),
                mentioned=mentioned,
                author_id=getattr(message.author, 'id', None),
                platform='discord')
            if reply is None:
                return
            for chunk in split_message(reply, DISCORD_LIMIT):
                try:
                    await message.channel.send(chunk)
                except Exception as exc:  # noqa: BLE001 - reintento controlado
                    kind = _discord_error_kind(exc, discord)
                    if kind == 'rate_limit':
                        # Un solo reintento tras la espera que pide Discord
                        # (`retry_after`, con tope de 60 s); si vuelve a
                        # fallar, se abandona ese trozo sin tumbar el bot.
                        wait = getattr(exc, 'retry_after', None)
                        try:
                            wait = float(wait) if wait is not None else 5.0
                        except (TypeError, ValueError):
                            wait = 5.0
                        await asyncio.sleep(min(max(wait, 0), 60))
                        try:
                            await message.channel.send(chunk)
                        except Exception as exc2:  # noqa: BLE001
                            print(f'Discord: rate limit al reintentar enviar: '
                                  f'{_discord_error_summary(exc2)}',
                                  file=sys.stderr)
                    elif kind == 'permissions':
                        print('Discord: sin permiso para enviar en ese canal '
                              '(403). Revisa los permisos del bot.',
                              file=sys.stderr)
                        return
                    elif kind == 'connection':
                        print(f'Discord: desconexión al enviar: '
                              f'{_discord_error_summary(exc)}',
                              file=sys.stderr)
                        return
                    else:
                        print(f'Discord: no se pudo enviar la respuesta: '
                              f'{_discord_error_summary(exc)}',
                              file=sys.stderr)
                        return
        except Exception as exc:  # noqa: BLE001 - un mensaje roto no tumba el bot
            kind = _discord_error_kind(exc, discord)
            if kind == 'permissions':
                print('Discord: sin permiso para responder en ese canal (403).',
                      file=sys.stderr)
            elif kind == 'rate_limit':
                print('Discord: límite de peticiones (429); se descarta el mensaje.',
                      file=sys.stderr)
            elif kind == 'connection':
                print(f'Discord: desconexión al responder: '
                      f'{_discord_error_summary(exc)}', file=sys.stderr)
            else:
                print(f'Error al responder en Discord: '
                      f'{_discord_error_summary(exc)}', file=sys.stderr)

    try:
        client.run(token)
    except KeyboardInterrupt:
        print('\nParando el bot de Discord…')
        return 0
    except discord.LoginFailure:
        print('Error: el token de Discord no es válido. Revisa DISCORD_TOKEN.',
              file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - el fallo se reporta, no se traga
        kind = _discord_error_kind(exc, discord)
        if kind == 'permissions':
            print('Error: Discord rechazó la conexión por permisos (403).',
                  file=sys.stderr)
        elif kind == 'rate_limit':
            print('Error: Discord limitó las peticiones (429). Espera unos '
                  'minutos y vuelve a intentarlo.', file=sys.stderr)
        elif kind == 'connection':
            print(f'Error: se perdió la conexión con Discord: '
                  f'{_discord_error_summary(exc)}', file=sys.stderr)
        else:
            print(f'Error al conectar con Discord: '
                  f'{_discord_error_summary(exc)}', file=sys.stderr)
        return 1
    return 0


# ------------------------------------------------------------------- Telegram
def _telegram_url(token, method):
    return f'{TELEGRAM_API}{token}/{method}'


def send_telegram_message(token, chat_id, text):
    """Envía `text` a un chat, partido en trozos de 4096 caracteres.

    Devuelve True si todos los trozos se aceptaron. Un fallo de red no
    levanta excepción: quien llama decide si reintentar o seguir.
    """
    for chunk in split_message(text, TELEGRAM_LIMIT):
        try:
            # [1.6.8 H-04] `stream=True` + `with`: la respuesta se cierra
            # siempre, también si la red falla a mitad; aquí no se lee
            # JSON (solo `resp.ok`), pero sin streaming el cuerpo se
            # descargaba entero en memoria antes de mirar nada.
            with requests.post(
                    _telegram_url(token, 'sendMessage'),
                    json={'chat_id': chat_id, 'text': chunk}, timeout=15,
                    stream=True) as resp:
                if not resp.ok:
                    return False
        except requests.exceptions.RequestException:
            return False
    return True


def _is_int(value):
    """Entero de verdad (los IDs de Telegram lo son); `bool` no vale,
    aunque en Python sea subclase de `int`."""
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_telegram_update(update):
    """¿Es este `update` un diccionario con la forma que usamos? Un
    `result` que no sea lista, un update que no sea diccionario o un
    `message`/`chat` con otro tipo se descarta sin romper el polling."""
    if not isinstance(update, dict):
        return False
    message = update.get('message')
    if message is not None and not isinstance(message, dict):
        return False
    return True


def _telegram_updates_from(payload):
    """Extrae la lista de updates de una respuesta JSON de getUpdates,
    validando su estructura: `payload` tiene que ser un diccionario,
    `result` una lista y cada update un diccionario. Cualquier otra forma
    se descarta (lista vacía) en vez de iterar claves o caracteres."""
    if not isinstance(payload, dict):
        return []
    result = payload.get('result')
    if not isinstance(result, list):
        return []
    return [u for u in result if _validate_telegram_update(u)]


def handle_telegram_update(bot, update, bot_username=None):
    """Procesa un `update` de getUpdates sin tocar la red.

    Devuelve ``(chat_id, respuesta)`` o ``(None, None)`` si el update no
    es un mensaje de texto dirigido al bot. Separado del polling para que
    se pueda probar sin conectarse a Telegram. Valida los tipos antes de
    usarlos: `message` y `chat` tienen que ser diccionarios, `text` una
    cadena y `chat.id` un entero o una cadena no vacía; si no, se ignora.
    """
    if not isinstance(update, dict):
        return (None, None)
    message = update.get('message')
    if not isinstance(message, dict):
        return (None, None)
    text = message.get('text')
    if not isinstance(text, str) or not text:
        return (None, None)
    chat = message.get('chat')
    if not isinstance(chat, dict) or 'id' not in chat:
        return (None, None)
    chat_id = chat['id']
    if not (_is_int(chat_id) or (isinstance(chat_id, str) and chat_id)):
        return (None, None)
    chat_type = chat.get('type')
    if chat_type is not None and not isinstance(chat_type, str):
        return (None, None)
    is_private = chat_type == 'private'
    sender = message.get('from')
    author_id = None
    if isinstance(sender, dict):
        sender_id = sender.get('id')
        if _is_int(sender_id):
            author_id = sender_id
    reply = bot.handle_text(text, chat_id=str(chat_id),
                            is_private=is_private,
                            bot_username=bot_username,
                            author_id=author_id, platform='telegram')
    if reply is None:
        return (None, None)
    return (chat_id, reply)


def run_telegram(token=None, bot=None, max_updates=None):
    """Hace polling a la Bot API y contesta hasta Ctrl+C.

    `max_updates` es solo un tope para las pruebas (None = infinito).
    Devuelve 0 al parar limpio y 2 si falta el token, el modelo o el token
    es inválido (401). Un corte de red no tumba el bot: espera y reintenta.
    """
    token = token or get_telegram_token()
    if not token:
        print('Error: falta el token. Define la variable de entorno '
              'TELEGRAM_TOKEN con el token de tu bot y vuelve a intentarlo.',
              file=sys.stderr)
        return 2
    bot = bot or MateoBot()
    if not bot.model:
        print('Error: ' + NO_MODEL_TEXT, file=sys.stderr)
        return 2
    # (N-06) El aviso sale ANTES de validar el token con Telegram, para
    # que se vea aunque la conexión falle después.
    _warn_if_public(bot)
    try:
        # [1.6.8 H-04] `stream=True`: sin él, `requests` descarga el
        # cuerpo entero en memoria antes de que `leer_json` aplique su
        # tope; con streaming, `leer_json` lee por trozos y aborta al
        # superar `MAX_JSON_BYTES`. El `with` cierra la respuesta
        # siempre, también en los `return` de error.
        with requests.get(_telegram_url(token, 'getMe'), timeout=10,
                          stream=True) as me:
            if me.status_code == 401:
                print('Error: el token de Telegram no es válido. Revisa TELEGRAM_TOKEN.',
                      file=sys.stderr)
                return 2
            if not me.ok:
                print(f'Error: Telegram devolvió HTTP {me.status_code} al validar el token.',
                      file=sys.stderr)
                return 1
            try:
                # (D-02) JSON validado en el módulo compartido (tamaño declarado,
                # JSON válido, forma de diccionario); si no vale, se sigue sin
                # nombre de usuario en vez de romper el arranque.
                me_payload = leer_json(me, 'Telegram', esperado=dict)
            except RespuestaExternaError:
                me_payload = None
    except requests.exceptions.RequestException as exc:
        # Solo tipo + estado: el mensaje de la excepción incluye la URL,
        # y la URL de la Bot API lleva el token.
        print(f'Error: no se pudo contactar con Telegram: '
              f'{_http_error_summary(exc)}', file=sys.stderr)
        return 1
    bot_username = None
    if isinstance(me_payload, dict):
        result = me_payload.get('result')
        if isinstance(result, dict):
            username = result.get('username')
            if isinstance(username, str):
                bot_username = username
    print(f'MATEO conectado a Telegram como @{bot_username or "?"}. '
          'Ctrl+C para parar.')
    offset = None
    polls = 0
    try:
        while max_updates is None or polls < max_updates:
            polls += 1
            try:
                # [1.6.8 H-04] `stream=True` + `with`, igual que en
                # `getMe`: el cuerpo se lee por trozos con el tope de
                # `leer_json` y la respuesta se cierra en cada poll,
                # también al `continue` por 401/HTTP/JSON inválido.
                with requests.get(
                        _telegram_url(token, 'getUpdates'),
                        params={'timeout': TELEGRAM_POLL_TIMEOUT,
                                'offset': offset},
                        timeout=TELEGRAM_POLL_TIMEOUT + 5,
                        stream=True) as resp:
                    if resp.status_code == 401:
                        print('Error: el token de Telegram dejó de ser válido.',
                              file=sys.stderr)
                        return 2
                    if not resp.ok:
                        print(f'Telegram devolvió HTTP {resp.status_code}; reintentando…',
                              file=sys.stderr)
                        time.sleep(TELEGRAM_RETRY_DELAY)
                        continue
                    try:
                        # (D-02) JSON validado en el módulo compartido; una
                        # respuesta que no es JSON válido se salta como un poll
                        # vacío, sin romper el bucle.
                        updates = _telegram_updates_from(leer_json(resp, 'Telegram', esperado=dict))
                    except RespuestaExternaError:
                        continue
            except requests.exceptions.RequestException as exc:
                print(f'Sin conexión con Telegram '
                      f'({_http_error_summary(exc)}); reintentando…',
                      file=sys.stderr)
                time.sleep(TELEGRAM_RETRY_DELAY)
                continue
            for update in updates:
                update_id = update.get('update_id')
                if _is_int(update_id):
                    offset = update_id + 1
                chat_id, reply = handle_telegram_update(bot, update, bot_username)
                if reply is not None:
                    send_telegram_message(token, chat_id, reply)
    except KeyboardInterrupt:
        print('\nParando el bot de Telegram…')
        return 0
    return 0


# ------------------------------------------------------------------------ CLI
def _check(platform, token, bot):
    """Valida token + modelo (+ discord.py si toca) sin conectarse a nada."""
    ok = True
    if token:
        print(f'✓ Token de {platform} definido (no se muestra).')
    else:
        print(f'✗ Falta el token: define la variable de entorno '
              f'{"DISCORD_TOKEN" if platform == "Discord" else "TELEGRAM_TOKEN"}.')
        ok = False
    if bot.model:
        print(f'✓ Modelo: {bot.model}')
    else:
        print('✗ ' + NO_MODEL_TEXT)
        ok = False
    if getattr(bot, 'private', False):
        print('✓ Modo privado activo: solo responden los IDs autorizados.')
    else:
        print('✓ Modo abierto (por defecto): responde a cualquiera.')
        # (N-06) `--check` también avisa: la línea de arriba es neutra y
        # el riesgo no se veía en ningún sitio.
        print(public_mode_warning(bot))
    # (H-08, 1.6.8) El límite por usuario también se ve en `--check`:
    # es lo que frena a un usuario que acapare el modelo en público.
    limiter = getattr(bot, 'rate_limiter', None)
    if limiter is not None:
        ventana = (f'{limiter.window_seconds // 60} min'
                   if limiter.window_seconds % 60 == 0
                   else f'{limiter.window_seconds} s')
        # (1.6.10, H-02) `max_users` siempre es >= 1: el tope de
        # registros no se puede desactivar, así que se muestra siempre.
        tope = (f', tope de {limiter.max_users} usuarios con registro '
                f'activo')
        print(f'✓ Límite por usuario: {limiter.max_per_window} respuestas '
              f'cada {ventana} por usuario (pausa progresiva de '
              f'{limiter.backoff_base_seconds} s a '
              f'{limiter.backoff_max_seconds} s){tope}.')
    else:
        print('✓ Límite por usuario desactivado (BOT_RATE_LIMIT_MAX=0).')
    if platform == 'Discord':
        try:
            import discord  # noqa: F401
            print('✓ discord.py instalado.')
        except ImportError:
            print('✗ discord.py no está instalado: '
                  'pip install "discord.py>=2.3,<3"')
            ok = False
    else:
        print('✓ Telegram no necesita librería extra (usa requests).')
    return 0 if ok else 2


def main(argv=None):
    """CLI: `python -m services.bot --discord | --telegram [--model …]`.

    Devuelve el código de salida (0 ok, 1 error de conexión, 2 falta
    configuración). `--help` lo explica todo.
    """
    parser = argparse.ArgumentParser(
        prog='python -m services.bot',
        description='MATEO como bot de Discord o Telegram, con el motor local. '
                    'El token va solo por variable de entorno '
                    '(DISCORD_TOKEN / TELEGRAM_TOKEN). Ctrl+C para parar.')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--discord', action='store_true',
                       help='conectar a Discord (necesita DISCORD_TOKEN y discord.py)')
    group.add_argument('--telegram', action='store_true',
                       help='conectar a Telegram (necesita TELEGRAM_TOKEN, sin librería extra)')
    parser.add_argument('--model', default=None,
                        help='modelo local a usar (por defecto, el de Ajustes)')
    parser.add_argument('--check', action='store_true',
                        help='validar token y modelo sin conectarse a nada')
    parser.add_argument('--private', action='store_true',
                        help='modo privado: solo responden los IDs autorizados '
                             '(ver --allow-discord / --allow-telegram; también '
                             'con BOT_PRIVATE=1)')
    parser.add_argument('--allow-discord', default=None, metavar='IDS',
                        help='IDs de Discord autorizados, separados por comas '
                             '(también con DISCORD_ALLOWED_USER_IDS)')
    parser.add_argument('--allow-telegram', default=None, metavar='IDS',
                        help='IDs de Telegram autorizados, separados por comas '
                             '(también con TELEGRAM_ALLOWED_USER_IDS)')
    args = parser.parse_args(argv)
    if not args.discord and not args.telegram:
        parser.print_usage(sys.stderr)
        print('Error: elige una plataforma: --discord o --telegram.',
              file=sys.stderr)
        return 2
    platform = 'Discord' if args.discord else 'Telegram'
    token = get_discord_token() if args.discord else get_telegram_token()
    bot = MateoBot(model=args.model,
                   allowed_discord_ids=args.allow_discord,
                   allowed_telegram_ids=args.allow_telegram,
                   private=args.private if args.private else None)
    try:
        if args.check:
            return _check(platform, token, bot)
        if args.discord:
            return run_discord(token, bot)
        return run_telegram(token, bot)
    finally:
        bot.shutdown()


if __name__ == '__main__':
    raise SystemExit(main())
