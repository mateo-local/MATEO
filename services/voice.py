"""Síntesis de voz local (TTS): pyttsx3 con respaldo SAPI directo.

En Windows, pyttsx3 usa SAPI5 (las voces de Microsoft), que viene
preinstalado y no requiere internet ni GPU. En macOS usa
NSSpeechSynthesizer y en Linux eSpeak.

Por qué cada frase crea un motor NUEVO en el hilo que habla [arreglo
1.7.55+]: antes `Voice` guardaba un único motor pyttsx3 creado por el
primer hilo que llamaba a `_ensure()`/`is_available()` —que podía ser el
hilo de la interfaz— y después `say()`/`runAndWait()` se ejecutaban desde
otro hilo. En Windows el objeto SAPI vive en el apartamento COM del hilo
que lo creó: usarlo desde otro hilo falla (o se queda mudo) y, sumado al
fallo clásico de pyttsx3 al reutilizar el mismo motor para varias
frases, Jarvis respondía solo por texto sin decir nada. Además todo
error se tragaba con `except: pass`: silencio total y sin aviso.

Ahora:
· `is_available()` solo comprueba que pyttsx3 (o el respaldo SAPI) es
  importable; NUNCA crea el motor, así que llamarla desde la interfaz es
  inocuo.
· Cada `speak()` inicializa COM en su propio hilo (Windows), crea un
  motor pyttsx3 nuevo ahí mismo, elige voz en español si existe, habla
  y lo descarta. Nada se comparte entre hilos salvo el registro del
  motor que está sonando, para poder pararlo con `stop()`.
· Si pyttsx3 falla en Windows, se reintenta con SAPI directo
  (`win32com.client.Dispatch('SAPI.SpVoice')` si pywin32 está, o
  `comtypes.client.CreateObject('SAPI.SpVoice')`, que siempre acompaña
  a pyttsx3 porque es su dependencia en Windows): sin el driver de
  pyttsx3 de por medio.
· Nada de silencio mudo: `speak()` devuelve True solo si la frase sonó;
  si todo falla, el motivo queda en `last_error`, se registra en el log
  y quien llama (Jarvis) puede avisar por pantalla.
"""
from __future__ import annotations
import contextlib
import gc
import hashlib
import importlib.util
import json
import logging
import os
import re
import shutil
import stat
import subprocess
from core import proceso
import tempfile
import threading
import time
import traceback
import wave
import weakref
from pathlib import Path

import requests

from core.config import DATA, MODELS, USER_RUNTIME
from core.respuestas_externas import RespuestaExternaError, leer_json
from services.downloader import (
    BACKOFF_BASE,
    HEADERS,
    HUGGINGFACE_RESOLVE,
    MAX_RETRIES,
    Installer,
    _clean_repo_id,
    _http_message,
)

_log = logging.getLogger(__name__)

_CLEAN_RE = re.compile(r'```[\s\S]*?```|<[^>]+>|\[[^\]]*\]\([^)]*\)')


def _strip_markdown(text: str, limit: int = 1200) -> str:
    """Limpia markdown para que el TTS lea texto plano y no símbolos."""
    # Quitar bloques de código, etiquetas HTML y enlaces
    text = _CLEAN_RE.sub('', text)
    # Quitar marcadores de markdown restantes
    for ch in ('**', '*', '`', '#', '|', '>'):
        text = text.replace(ch, ' ')
    # Colapsar espacios y limitar longitud: el TTS de Windows no lee
    # textos muy largos sin pausar, y 1200 caracteres (~200 palabras) es
    # un tope razonable para una respuesta hablada.
    text = ' '.join(text.split())
    return text[:limit]


# ============================================================================
# Salida de voz (TTS) — motor nuevo por frase, en el hilo que habla
# ============================================================================

# Velocidad de lectura: un poco más lenta que el defecto (~200 ppm) para
# que se entienda bien en español.
_RITMO_PPM = 170
# SAPI directo usa una escala de -10 a 10 (0 = defecto): -1 aproxima los
# 170 ppm de arriba.
_RITMO_SAPI = -1

# Nombres de voces en español conocidas (Windows y otros motores), para
# reconocerlas cuando el motor no declara el idioma de forma usable.
_NOMBRES_VOZ_ESPANOL = (
    'sabina', 'helena', 'laura', 'pablo', 'raul', 'raúl', 'elvira',
    'alvaro', 'álvaro', 'spanish', 'español', 'espanol',
)


def _es_windows() -> bool:
    return os.name == 'nt'


def _ole32():
    """`ole32.dll` vía ctypes, o None si no se puede (no es Windows).
    Sin dependencia nueva: ctypes viene con Python."""
    try:
        import ctypes
        return ctypes.windll.ole32
    except Exception:
        return None


@contextlib.contextmanager
def _apartamento_com():
    """Inicializa COM (apartamento STA) en el hilo actual y lo cierra al
    salir, solo en Windows.

    El objeto SAPI tiene que nacer en un hilo con COM inicializado y
    usarse desde ese mismo hilo: por eso esto envuelve la creación del
    motor y la frase entera, y el llamador suelta el motor antes de
    salir del contexto.

    Si el hilo ya tenía COM en otro modo (RPC_E_CHANGED_MODE), se sigue
    sin tocar nada: COM ya está inicializado y desinicializarlo aquí
    rompería al dueño original. Si la inicialización falla de otra
    forma, también se sigue: la creación del motor fallará con su
    propio error, que es el que queda registrado en `last_error`."""
    if not _es_windows():
        yield
        return
    ole32 = _ole32()
    inicializado = False
    if ole32 is not None:
        try:
            import ctypes
            ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            ole32.CoInitializeEx.restype = ctypes.c_long
            ole32.CoUninitialize.argtypes = []
            ole32.CoUninitialize.restype = None
            # COINIT_APARTMENTTHREADED = 0x2 (STA, lo que pide SAPI).
            hr = ole32.CoInitializeEx(None, 0x2)
            # S_OK (0) y S_FALSE (1, ya estaba inicializado en este modo)
            # obligan por igual a un CoUninitialize que los compense.
            inicializado = hr >= 0
            if hr < 0 and hr != -2147417850:  # RPC_E_CHANGED_MODE
                _log.warning('CoInitializeEx devolvió 0x%08X; se intenta '
                             'hablar igualmente.', hr & 0xFFFFFFFF)
        except Exception as exc:  # noqa: BLE001 - se sigue y manda el motor
            _log.warning('No se pudo inicializar COM en el hilo de voz: %r',
                         exc)
    try:
        yield
    finally:
        if inicializado and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception as exc:  # noqa: BLE001
                _log.warning('CoUninitialize falló: %r', exc)


def _crear_motor_pyttsx3():
    """Motor pyttsx3 NUEVO. Se llama siempre desde el hilo que va a
    hablar, con COM ya inicializado en Windows."""
    import pyttsx3
    return pyttsx3.init()


def _crear_voz_sapi_directa():
    """Objeto `SAPI.SpVoice` directo, sin el driver de pyttsx3.

    Primero `win32com.client.Dispatch` (pywin32) si está instalado; si
    no, `comtypes.client.CreateObject` (comtypes es dependencia de
    pyttsx3 en Windows, así que en el portable siempre está). Si las
    dos vías fallan, lanza con ambos motivos para que `last_error`
    diga qué pasó de verdad."""
    errores = []
    try:
        import win32com.client
        return win32com.client.Dispatch('SAPI.SpVoice')
    except Exception as exc:  # noqa: BLE001 - se prueba la otra vía
        errores.append(f'win32com: {exc!r}')
    try:
        import comtypes.client
        return comtypes.client.CreateObject('SAPI.SpVoice')
    except Exception as exc:  # noqa: BLE001
        errores.append(f'comtypes: {exc!r}')
    raise RuntimeError('No se pudo crear la voz SAPI directa ('
                       + '; '.join(errores) + ')')


def _parece_voz_espanola(nombre, identificador) -> bool:
    texto = f'{nombre or ""} {identificador or ""}'.lower()
    if any(pista in texto for pista in _NOMBRES_VOZ_ESPANOL):
        return True
    # Identificadores tipo «...\\Tokens\\TTS_MS_ES-MX_SABINA_11.0» o
    # nombres con el código de idioma suelto.
    return bool(re.search(r'(?<![a-z])es[-_](mx|es|us|ar|co|cl|pe|ve|419)'
                          r'(?![a-z])', texto))


def _elegir_voz_espanola(voces):
    """Id de la primera voz en español de la lista de pyttsx3, o None.

    Manda el idioma declarado (`languages`, p. ej. ['es-MX']); si el
    motor no lo declara de forma usable, se reconoce por el nombre o
    el identificador. Sin voz en español se devuelve None y el motor
    habla con su voz por defecto: mejor eso que quedarse mudo."""
    candidatas = list(voces or [])
    for voz in candidatas:
        idiomas = getattr(voz, 'languages', None) or []
        for idioma in idiomas:
            codigo = str(idioma).replace('_', '-').lower()
            if codigo == 'es' or codigo.startswith('es-'):
                return getattr(voz, 'id', None)
    for voz in candidatas:
        if _parece_voz_espanola(getattr(voz, 'name', None),
                                getattr(voz, 'id', None)):
            return getattr(voz, 'id', None)
    return None


def _configurar_motor_pyttsx3(engine) -> None:
    """Ritmo y voz en español, cada uno best-effort: si el motor no
    acepta una propiedad, se habla igual con lo que tenga."""
    try:
        engine.setProperty('rate', _RITMO_PPM)
    except Exception as exc:  # noqa: BLE001
        _log.debug('El motor de voz no aceptó el ritmo: %r', exc)
    try:
        id_voz = _elegir_voz_espanola(engine.getProperty('voices'))
    except Exception as exc:  # noqa: BLE001
        _log.debug('No se pudo listar las voces del motor: %r', exc)
        id_voz = None
    if id_voz:
        try:
            engine.setProperty('voice', id_voz)
        except Exception as exc:  # noqa: BLE001
            _log.debug('El motor de voz no aceptó la voz %r: %r', id_voz, exc)


def _elegir_token_sapi_espanol(tokens):
    """Token SAPI en español de `GetVoices()`, o None.

    El atributo `Language` del token es el LCID en hexadecimal (p. ej.
    '80A' para es-MX): el idioma primario son los 10 bits bajos y el
    español es 0x0A. Si el atributo no se puede leer, se reconoce por
    la descripción («Microsoft Sabina Desktop - Spanish (Mexico)»)."""
    candidatas = list(tokens or [])
    for token in candidatas:
        try:
            lenguaje = token.GetAttribute('Language')
            if int(str(lenguaje), 16) & 0x3FF == 0x0A:
                return token
        except Exception:  # noqa: BLE001 - se prueba por el nombre
            pass
    for token in candidatas:
        try:
            descripcion = token.GetDescription()
        except Exception:  # noqa: BLE001
            descripcion = ''
        if _parece_voz_espanola(descripcion, getattr(token, 'Id', None)):
            return token
    return None


def _hablar_sapi_directo(voz_sapi, texto: str) -> None:
    """Habla con el objeto SAPI directo, en el hilo que lo creó.
    `Speak(texto, 0)` es síncrono: vuelve cuando la frase terminó (o
    cuando `stop()` la purga desde otro hilo)."""
    try:
        token = _elegir_token_sapi_espanol(voz_sapi.GetVoices())
    except Exception as exc:  # noqa: BLE001
        _log.debug('No se pudo listar las voces SAPI: %r', exc)
        token = None
    if token is not None:
        try:
            voz_sapi.Voice = token
        except Exception as exc:  # noqa: BLE001
            _log.debug('SAPI no aceptó la voz en español: %r', exc)
    try:
        voz_sapi.Rate = _RITMO_SAPI
    except Exception as exc:  # noqa: BLE001
        _log.debug('SAPI no aceptó el ritmo: %r', exc)
    voz_sapi.Speak(texto, 0)


def _modulo_localizable(nombre: str) -> bool:
    """True si el módulo existe, SIN importarlo (importar comtypes o
    pyttsx3 tiene efectos sobre COM del hilo que lo hace)."""
    try:
        return importlib.util.find_spec(nombre) is not None
    except Exception:  # noqa: BLE001 - padre ausente, etc.
        return False


class Voice:
    """Salida de voz local. Singleton de coordinación, NO de motor:
    cada `speak()` crea su motor en el hilo que habla y lo descarta al
    terminar (ver el docstring del módulo). Lo único compartido es el
    turno de palabra (una frase cada vez), el registro de lo que está
    sonando para poder pararlo y `last_error`."""

    _instance = None
    _lock = threading.Lock()

    def __init__(self):
        self._importable = None  # None = no comprobado todavía
        # Último fallo real al hablar (texto para enseñar/loguear) o
        # None si la última frase sonó. Nada de silencio mudo.
        self.last_error = None
        self._turno = threading.Lock()
        self._actual_lock = threading.Lock()
        self._actual = None  # (tipo, objeto) que está sonando: 'pyttsx3'|'sapi'
        # Cada `stop()` suma una: una frase que esperaba turno cuando
        # se paró la voz ya no suena después.
        self._generacion_parada = 0

    @classmethod
    def get(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def is_available(self):
        """True si hay con qué intentar hablar (pyttsx3 importable o,
        en Windows, el respaldo SAPI directo).

        Solo comprueba importabilidad SIN importar ni crear ningún
        motor: es seguro llamarla desde el hilo de la interfaz, que es
        justo lo que antes envenenaba el motor compartido. Que devuelva
        True no promete que la frase suene (eso lo dice el retorno de
        `speak()` y `last_error`); promete que hay motor que intentar."""
        if self._importable is not None:
            return self._importable
        disponible = _modulo_localizable('pyttsx3')
        if not disponible and _es_windows():
            disponible = (_modulo_localizable('win32com')
                          or _modulo_localizable('comtypes'))
        self._importable = bool(disponible)
        if not self._importable:
            self.last_error = ('No hay motor de voz en este equipo: '
                               'pyttsx3 no está instalado'
                               + (' y tampoco el respaldo SAPI.'
                                  if _es_windows() else '.'))
            _log.warning('%s', self.last_error)
        return self._importable

    def _registrar_actual(self, tipo, objeto) -> None:
        with self._actual_lock:
            self._actual = (tipo, objeto)

    def _limpiar_actual(self, objeto) -> None:
        with self._actual_lock:
            if self._actual is not None and self._actual[1] is objeto:
                self._actual = None

    def speak(self, text: str) -> bool:
        """Habla `text` en el hilo que llama (bloquea hasta terminar).

        Devuelve True si la frase sonó. Devuelve False si no había nada
        que decir, si `stop()` la canceló mientras esperaba turno o si
        ningún motor pudo hablar; en este último caso el motivo queda
        en `last_error` y en el log, para que Jarvis avise en vez de
        quedarse mudo sin explicación."""
        limpio = _strip_markdown(text) if text else ''
        if not limpio:
            # Nada que decir no es un fallo: sin motivo que avisar.
            self.last_error = None
            return False
        generacion = self._generacion_parada
        with self._turno:
            if generacion != self._generacion_parada:
                # Parada pedida por el usuario: no es un fallo y no
                # debe disparar el aviso de voz (1.7.58).
                self.last_error = None
                return False  # pararon la voz mientras esperaba turno
            with _apartamento_com():
                error_pyttsx3 = None
                try:
                    engine = _crear_motor_pyttsx3()
                    self._registrar_actual('pyttsx3', engine)
                    try:
                        _configurar_motor_pyttsx3(engine)
                        engine.say(limpio)
                        engine.runAndWait()
                    finally:
                        self._limpiar_actual(engine)
                        # El motor se descarta aquí, dentro del
                        # apartamento COM que lo creó: reutilizarlo en
                        # otra frase u otro hilo es el fallo original.
                        del engine
                    self.last_error = None
                    return True
                except Exception as exc:  # noqa: BLE001 - va el respaldo
                    error_pyttsx3 = exc
                    _log.warning('pyttsx3 no pudo hablar (%r); %s', exc,
                                 'se prueba SAPI directo.'
                                 if _es_windows() else 'sin respaldo '
                                 'fuera de Windows.')
                error_sapi = None
                if _es_windows():
                    try:
                        voz_sapi = _crear_voz_sapi_directa()
                        self._registrar_actual('sapi', voz_sapi)
                        try:
                            _hablar_sapi_directo(voz_sapi, limpio)
                        finally:
                            self._limpiar_actual(voz_sapi)
                            del voz_sapi
                        self.last_error = None
                        return True
                    except Exception as exc:  # noqa: BLE001
                        error_sapi = exc
                self.last_error = (
                    'No se pudo reproducir la voz: pyttsx3 falló '
                    f'({error_pyttsx3!r})'
                    + (f' y el respaldo SAPI también ({error_sapi!r}).'
                       if error_sapi is not None else '.'))
                _log.error('%s', self.last_error)
                return False

    def stop(self):
        """Para la frase que está sonando, si hay alguna, y cancela las
        que esperaban turno. Best-effort entre hilos: el objeto SAPI
        vive en el hilo que habla y la orden de parada viaja por COM;
        si el motor no la acepta, queda en el log y la frase termina
        sola (el turno se libera igual al acabar)."""
        self._generacion_parada += 1
        with self._actual_lock:
            actual = self._actual
        if actual is None:
            return
        tipo, objeto = actual
        try:
            if tipo == 'sapi':
                # SVSFlagsAsync (1) | SVSFPurgeBeforeSpeak (2): corta
                # lo que suena y vacía la cola de SAPI.
                objeto.Speak('', 3)
            else:
                objeto.stop()
        except Exception as exc:  # noqa: BLE001
            _log.warning('No se pudo parar la voz en curso: %r', exc)


# ============================================================================
# Entrada de voz (STT local con whisper.cpp) — [1.5.0 voz]
# ============================================================================
# Por qué whisper.cpp y no faster-whisper: faster-whisper trae torch
# (varios GB, con su propio CUDA) solo para transcribir; el binario de
# whisper.cpp pesa ~9 MB, no pide nada más, corre en CPU y viene del mismo
# origen oficial en GitHub que llama.cpp (ggml-org), así que la descarga del
# motor sigue el mismo patrón que `services/downloader.py`. La grabación usa
# QAudioSource de QtMultimedia (ya incluido en PySide6): sin dependencias
# nuevas en `requirements.txt`.
#
# El modelo es multilingüe (NO el `.en`, que solo entiende inglés): Mateo
# habla español y el modelo tiene que entenderlo. Por defecto `tiny`
# (~74 MB): suficiente para dictar mensajes cortos; `base` (~141 MB)
# entiende mejor con ruido de fondo, a cambio del doble de descarga.
#
# SHA-256: VERIFICADO contra la API de HuggingFace (tree/main del repo,
# campo `lfs.oid`, 2026-12-02). Los `ggml-*.bin` de ggerganov/whisper.cpp SÍ
# son archivos LFS (la nota anterior decía que no: estaba desactualizada) y
# la API publica su hash; los tamaños coinciden con `size_bytes` al byte.
# `Installer._download` lo comprueba en cada descarga y descarta el archivo
# si no coincide. Hashes: ggml-tiny.bin be07e048e1e599ad46341c8d2a135645097a53
# 8221678b7acdd1b1919c6e1b21, ggml-base.bin 60ed5bc3dd14eea856493d334349b40578
# 2ddcaf0028d4b5df4088345fba2efe. Tamaños verificados contra la misma API el
# 2026-12-02: ggml-tiny.bin 77.691.713 B, ggml-base.bin 147.951.465 B.

WHISPER_GITHUB_RELEASES = (
    'https://api.github.com/repos/ggml-org/whisper.cpp/releases?per_page=10'
)
WHISPER_REPO = 'ggerganov/whisper.cpp'
WHISPER_LICENSE = 'MIT'
VOICE_DIR = MODELS / 'voice'
SAMPLE_RATE = 16000  # whisper.cpp solo acepta audio a 16 kHz
# Nombres del ejecutable según la versión del paquete: las builds recientes
# traen `whisper-cli.exe`; las antiguas, `whisper.exe` o `main.exe`.
WHISPER_BIN_NAMES = ('whisper-cli.exe', 'whisper.exe', 'main.exe')
# El zip de CPU de la release (`whisper-bin-x64.zip`, ~9 MB). NO se usa el
# de CUDA (~700 MB): para tiny/base la CPU sobra y el paquete no lo pide.
WHISPER_ASSET_NAME = 'whisper-bin-x64.zip'
# Verificación del paquete whisper.cpp (el zip NO es un modelo del catálogo
# y su contenido cambia con cada build, así que NO se puede declarar un hash
# fijo en el código: el hash de hoy no valdría para la build de mañana).
# Lo que sí se verifica en cada instalación, antes de extraer nada:
#   · Origen exacto: la URL tiene que ser la de GitHub del repo oficial
#     ggml-org/whisper.cpp y el asset `whisper-bin-x64.zip`. Una URL de
#     otro sitio no se descarga, ni siquiera por error de la API.
#   · Tamaño: el `size` que publica la API para ese asset (exacto) o, si
#     la API no lo trae, un rango plausible (5–20 MB; la build b5907 pesa
#     8,74 MB). Un HTML de error pesa KB y un zip manipulado rara vez cae
#     en ese rango.
#   · SHA-256 publicado: la API de GitHub devuelve en cada asset el campo
#     `digest` con el `sha256:` del archivo subido (también visible en la
#     página de la release, botón "copiar checksum"). Si viene, se comprueba
#     con `Installer._download` igual que los modelos; si no viene, se
#     guarda igualmente el SHA-256 real en un `.sha256` junto al binario
#     para contrastarlo a mano.
# Riesgo residual (documentado, no oculto): GitHub no firma estos zips
# (no hay .sig/.asc) y el `digest` lo publica el propio GitHub, así que la
# verificación protege contra corrupción en tránsito y contra un espejo
# falso, pero no contra una cuenta de GitHub comprometida que suba un
# binario malicioso con su propio digest. Ojo: este modelo de confianza es
# MÁS DÉBIL que el del runtime llama.cpp desde la 1.6.1 (S-02):
# `Installer.install_runtime` EXIGE un `digest` válido antes de descargar
# nada y rechaza el paquete sin él, mientras que aquí el `digest` solo se
# comprueba si viene y, si no viene, basta origen exacto + tamaño (con el
# SHA-256 real guardado en un `.sha256` para contrastarlo a mano).
WHISPER_ZIP_URL_RE = re.compile(
    r'^https://github\.com/ggml-org/whisper\.cpp/releases/download/[^/]+/whisper-bin-x64\.zip$')
WHISPER_ZIP_MIN_BYTES = 5_000_000
WHISPER_ZIP_MAX_BYTES = 20_000_000
# Tamaño mínimo que demuestra que el modelo no llegó truncado (un HTML de
# error pesa KB). Por debajo, la descarga se considera incompleta.
VOICE_MODELS = {
    'tiny': {
        'id': 'tiny',
        'label': 'Whisper tiny (voz)',
        'kind': 'voice',
        'repo': WHISPER_REPO,
        'license': WHISPER_LICENSE,
        'file': 'ggml-tiny.bin',
        'size_bytes': 77_691_713,
        'size_gb': 0.07,
        'min_bytes': 50_000_000,
        'sha256': 'be07e048e1e599ad46341c8d2a135645097a538221678b7acdd1b1919c6e1b21',
        'note': 'Dictado en español, local y sin internet. El más ligero.',
    },
    'base': {
        'id': 'base',
        'label': 'Whisper base (voz)',
        'kind': 'voice',
        'repo': WHISPER_REPO,
        'license': WHISPER_LICENSE,
        'file': 'ggml-base.bin',
        'size_bytes': 147_951_465,
        'size_gb': 0.14,
        'min_bytes': 100_000_000,
        'sha256': '60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe',
        'note': 'Entiende mejor con ruido de fondo. El doble de descarga.',
    },
}
DEFAULT_VOICE_MODEL = 'tiny'
INSTALL_HELP_VOICE = (
    'La entrada de voz no está instalada.\n\n'
    'Para dictar hace falta (una sola vez):\n'
    '1. El motor whisper.cpp (~9 MB) y el modelo de voz "tiny" (~74 MB).\n'
    '   Se descargan desde el chat con el botón del micrófono o desde Modelos.\n'
    '2. Un micrófono conectado al equipo.\n\n'
    'Después la transcripción es 100 % local y sin internet.'
)


class VoiceModelNotInstalled(RuntimeError):
    """Falta el binario de whisper.cpp o el modelo de voz.

    Excepción propia (y no un RuntimeError genérico) para que la interfaz
    pueda distinguir "no instalado" de "falló transcribiendo" y enseñar el
    botón de instalar en vez de un error genérico.
    """


class VoiceInputError(RuntimeError):
    """No hay micrófono o la grabación falló antes de transcribir."""


# ============================================================================
# Registro de instalación (detección de cambios, NO verificación del origen)
# — [1.6.5 agente D]
# ============================================================================
# Problema que resuelve: ni Piper ni whisper.cpp publican un SHA-256 fijo
# para sus binarios (el de Piper: GitHub devuelve `digest: null`; el de
# whisper.cpp cambia con cada build), así que `piper_status()` /
# `voice_status()` no podían decir si un archivo instalado cambió después
# de instalarse: con los diccionarios de hashes fijados vacíos, un
# `piper.exe` modificado seguía diciendo 'unverified', igual que uno
# intacto, y los `.sha256` que la instalación escribe junto a cada archivo
# nunca se volvían a leer. Este registro guarda, EN EL MOMENTO DE LA
# INSTALACIÓN (cuando el archivo ya pasó origen + tamaño + hash publicado
# si lo había), el SHA-256 real y el tamaño de cada archivo instalado, y el
# estado posterior lo compara contra ese registro.
#
# Qué distingue expresamente:
#   · Hash AUTENTICADO (contra el fabricante): el SHA-256 real del archivo
#     comparado con un hash PUBLICADO por el origen (`PIPER_PINNED_SHA256`,
#     `VOICE_MODELS[...]['sha256']`). Solo eso pone `sha256_verified` en
#     True. Un hash calculado localmente NUNCA se presenta como tal.
#   · Detección de CAMBIOS (contra el registro de instalación): el SHA-256
#     real comparado con el que se guardó al instalar (`tamper_*`:
#     'verified' = sin cambios desde la instalación, 'mismatch' = cambió,
#     'unverified' = no hay registro con el que comparar, 'missing' = el
#     archivo ya no está). Detecta que algo tocó el archivo después, pero
#     NO prueba que el archivo original fuera auténtico: si la instalación
#     misma ya traía un archivo manipulado, el registro lo bendice.
#
# Protección del registro (best-effort, documentada con honestidad):
#   · Vive en la carpeta de datos de la app (`DATA/integrity/`), SEPARADA
#     de las carpetas del runtime y de los modelos donde están los archivos
#     que verifica: quien solo modifica `piper.exe` no modifica el registro
#     sin saber que existe ni dónde está.
#   · Permisos restringidos en la escritura y VERIFICADOS, no supuestos:
#     en POSIX 0600 el archivo y 0700 la carpeta, comprobados por `stat`
#     tras escribir (y en cada lectura); en Windows ACL restrictiva vía
#     `ctypes` (solo el usuario actual, SYSTEM y Administradores; DACL
#     protegida, sin herencia), verificada releyendo la DACL al guardar
#     Y EN CADA LECTURA [1.6.7 agente 2, A-03]: el flag guardado
#     (`acl_protected`) ya no basta solo, porque alguien podía aflojar
#     la ACL después del guardado y el registro seguiría pareciendo
#     confiable. El resultado queda guardado en el propio registro
#     (`acl_protected`, cubierto por el checksum): en Windows un
#     registro cuyo guardado no pudo aplicar o verificar la ACL se lee
#     como NO CONFIABLE (`registry_trusted` False), nunca como
#     protegido (fail-closed).
#     `os.chmod` NO se usa como prueba en Windows: allí no restringe.
#   · Escritura atómica con temporal ÚNICO (`tempfile.mkstemp`: nombre
#     aleatorio, O_EXCL, mismo directorio) + `os.replace`: un corte a
#     mitad no deja un registro a medias y dos guardados simultáneos no
#     comparten temporal ni se pisan el archivo.
#   · Sincronización [1.6.7 agente 2, A-01]: `threading.RLock` global
#     (`_REGISTRY_LOCK`) para hilos del mismo proceso —la
#     lectura-modificación-escritura de `registrar_instalacion` es
#     atómica dentro del proceso— y candado de archivo
#     (`fcntl.flock` en POSIX, `msvcrt.locking` en Windows) para
#     procesos distintos, CON ESPERA LIMITADA (5 s, reintentos con
#     backoff). Si el candado no se consigue antes del límite, la
#     operación se cancela SIN ESCRIBIR (`RegistroBloqueoError`):
#     nunca se hace una lectura-modificación-escritura sin el candado,
#     así que dos procesos ya no pueden pisarse las entradas. Antes
#     (1.6.6) el candado se tomaba sin bloquear y, si no se conseguía,
#     la escritura seguía igualmente: dos procesos simultáneos podían
#     sobrescribir sus entradas.
#   · Autointegridad: el archivo guarda un SHA-256 de su propio contenido
#     (`checksum` sobre el JSON canónico de `version` + `entries` +
#     `acl_protected` cuando está; los registros de la 1.6.5 no traen
#     `acl_protected` y su checksum se calculó sin él: se aceptan los
#     dos esquemas). Si el registro se altera sin recalcular ese
#     checksum —o su JSON se corrompe—, se trata como NO CONFIABLE
#     (`registry_trusted` False y todo `tamper_*` en 'unverified'):
#     nunca se dice 'verified' con un registro dudoso.
#   · Solo lo escribe el instalador, en el momento de instalar, después de
#     que las verificaciones pasaron. Nada en uso normal lo reescribe: un
#     archivo ya instalado NO se registra a posteriori como "base sana",
#     porque eso bendeciría un archivo que quizá ya estaba modificado.
# LÍMITE HONESTO: un registro local no es una firma del fabricante. Un
# atacante con acceso de escritura a la carpeta de datos Y al runtime puede
# modificar el archivo y reescribir el registro con el hash nuevo (conoce el
# esquema: está en este mismo archivo). La ACL de Windows tampoco protege
# frente a un atacante con LOS MISMOS privilegios que el usuario: ese
# atacante puede leer y reescribir el registro igual que el usuario,
# porque la ACL le concede acceso a él. Lo que la ACL sí impide es que
# OTRO usuario del equipo (o un proceso con menos privilegios) toque el
# registro, y lo que el registro sí detecta es la modificación posterior
# por cualquier cosa que solo toque el archivo instalado (parche
# malicioso, sobreescritura accidental, corrupción de disco, otro
# programa que pise el exe). Contra un atacante dirigido con acceso total
# al equipo, la única defensa real sería una firma del fabricante, que
# estos proyectos no publican.
INTEGRITY_REGISTRY_DIR = DATA / 'integrity'
INTEGRITY_REGISTRY_PATH = INTEGRITY_REGISTRY_DIR / 'install-records.json'

# [1.6.8] Tope de lectura del registro: un registro real tiene unas pocas
# entradas (decenas de KB como mucho); 1 MB deja margen de sobra y frena
# a un archivo hinchado que intentara agotar la memoria al leerlo.
_REGISTRO_MAX_BYTES = 1024 * 1024

# `O_NOFOLLOW` no existe en Windows: allí vale 0 y `os.open` sigue los
# enlaces simbólicos y reparse points igual que sin él; además `os.stat`
# sigue el enlace, así que la comprobación de identidad de
# `_leer_registro_seguro` (mismo dispositivo e inodo de `fstat` y `stat`)
# TAMPOCO detecta el cambio en Windows: los dos `stat` ven el destino.
# Por eso en Windows la lectura NO va por esta rama POSIX: va por
# CreateFileW con FILE_FLAG_OPEN_REPARSE_POINT
# (`_leer_registro_seguro_windows`, 1.6.9). En POSIX el camino
# O_NOFOLLOW se deja tal cual.
_O_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)


def _checksum_registro(payload):
    """SHA-256 del JSON canónico de `payload` (sin el propio `checksum`).

    Canónico = claves ordenadas, sin espacios: el mismo contenido siempre
    da el mismo hash, se escriba como se escriba el archivo."""
    canonico = json.dumps(payload, sort_keys=True, separators=(',', ':'),
                          ensure_ascii=False)
    return hashlib.sha256(canonico.encode('utf-8')).hexdigest()


# [1.6.6 agente A] Sincronización del registro: el `RLock` serializa
# los hilos del mismo proceso (la lectura-modificación-escritura de
# `registrar_instalacion` es atómica dentro del proceso); el candado de
# archivo de `_bloqueo_archivo_registro` cubre además procesos
# distintos, donde el lock en proceso no llega. Es `RLock` (y no `Lock`)
# porque `_guardar_registro_instalacion` y `registrar_instalacion` lo
# toman y la segunda llama a la primera en el mismo hilo.
_REGISTRY_LOCK = threading.RLock()


class RegistroBloqueoError(RuntimeError):
    """No se pudo tomar el candado entre procesos del registro de
    instalación antes del tiempo límite (o no se pudo ni abrir el
    archivo del candado): la operación se cancela SIN ESCRIBIR, para
    que dos procesos no se pisen las entradas del registro. Lo lanzan
    `_bloqueo_archivo_registro` y lo recogen
    `_guardar_registro_instalacion` / `registrar_instalacion`, que
    mantienen su contrato de no lanzar y devuelven False."""


# [1.6.7 agente 2, A-01] Espera máxima por el candado entre procesos
# (5 s) y backoff entre reintentos (de 20 ms, doblando, hasta 200 ms):
# suficiente para que una lectura-modificación-escritura ajena termine
# (milisegundos), corta para que una instalación atascada no bloquee la
# interfaz más de lo razonable.
_REGISTRY_LOCK_TIMEOUT_S = 5.0
_REGISTRY_LOCK_RETRY_BASE_S = 0.02
_REGISTRY_LOCK_RETRY_MAX_S = 0.2


@contextlib.contextmanager
def _bloqueo_archivo_registro(timeout=None):
    """Candado de archivo para escrituras del registro entre procesos
    distintos, CON ESPERA LIMITADA. [1.6.7 agente 2, A-01]

    Se intenta tomar el candado sin bloquear, reintentando con backoff
    hasta `timeout` segundos (`_REGISTRY_LOCK_TIMEOUT_S` si no se
    pasa). Si no se consigue antes del límite, lanza
    `RegistroBloqueoError` y el llamador cancela la operación SIN
    ESCRIBIR: nunca se hace una lectura-modificación-escritura sin el
    candado, así que dos procesos simultáneos ya no pueden sobrescribir
    sus entradas. Tampoco se sigue si ni siquiera se puede abrir el
    archivo del candado (antes se seguía sin candado en ese caso).

    POSIX: `fcntl.flock` (LOCK_EX | LOCK_NB) sobre
    `install-records.lock`; Windows: `msvcrt.locking` (LK_NBLCK) sobre
    el mismo archivo. El candado se toma DESPUÉS del `_REGISTRY_LOCK`:
    así dos hilos del mismo proceso nunca compiten por él (en POSIX un
    segundo `flock` del mismo proceso sobre otro descriptor fallaría
    aunque fuera el mismo proceso quien lo tiene)."""
    if timeout is None:
        timeout = _REGISTRY_LOCK_TIMEOUT_S
    candado = INTEGRITY_REGISTRY_DIR / 'install-records.lock'
    try:
        fd = os.open(candado, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        raise RegistroBloqueoError(
            'No se pudo abrir el candado del registro de instalación '
            f'({candado}): {exc}. La operación se cancela sin escribir '
            'para no perder entradas del registro.') from exc
    bloqueado = False
    espera = _REGISTRY_LOCK_RETRY_BASE_S
    limite = time.monotonic() + timeout
    try:
        while True:
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                bloqueado = True
                break
            except (OSError, ImportError):
                if time.monotonic() >= limite:
                    raise RegistroBloqueoError(
                        'Otro proceso está usando el registro de '
                        'instalación y no liberó el candado en '
                        f'{timeout:g} s: la operación se cancela sin '
                        'escribir para no perder entradas del registro.')
                time.sleep(espera)
                espera = min(espera * 2, _REGISTRY_LOCK_RETRY_MAX_S)
        yield
    finally:
        if bloqueado:
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_UN)
            except (OSError, ImportError):
                pass
        os.close(fd)


def _restringir_permisos(ruta, modo):
    """Pone `modo` (0600 / 0700) si el sistema lo permite y COMPRUEBA
    que quedó aplicado. Devuelve True solo si no queda ningún permiso
    de grupo u otros. En Windows `os.chmod` no restringe igual y nunca
    se da por bueno: allí manda la ACL de `_proteger_ruta_registro`."""
    if os.name == 'nt':
        return False
    try:
        os.chmod(ruta, modo)
    except OSError:
        return False
    try:
        return stat.S_IMODE(os.stat(ruta).st_mode) & 0o077 == 0
    except OSError:
        return False


def _sids_permitidos_windows():
    """SIDs con derecho a modificar el registro en Windows: SYSTEM,
    Administradores y el usuario actual. Devuelve una lista de
    `(buffer_ctypes, tipo_trustee)` —los buffers hay que mantenerlos
    vivos mientras se usa la ACL— o None si no se pudo resolver alguno.
    Solo se llama en Windows; cualquier fallo es None (fail-closed)."""
    import ctypes
    from ctypes import wintypes

    advapi32 = ctypes.windll.advapi32
    kernel32 = ctypes.windll.kernel32
    advapi32.CreateWellKnownSid.argtypes = [
        ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD)]
    advapi32.CreateWellKnownSid.restype = wintypes.BOOL
    advapi32.GetLengthSid.argtypes = [ctypes.c_void_p]
    advapi32.GetLengthSid.restype = wintypes.DWORD
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD)]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    class SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [('Sid', ctypes.c_void_p),
                    ('Attributes', wintypes.DWORD)]

    buffers = []

    def _bien_conocido(tipo):
        tamano = wintypes.DWORD(0)
        advapi32.CreateWellKnownSid(tipo, None, None, ctypes.byref(tamano))
        if not tamano.value:
            return None
        buf = ctypes.create_string_buffer(tamano.value)
        if not advapi32.CreateWellKnownSid(tipo, None, buf,
                                           ctypes.byref(tamano)):
            return None
        buffers.append(buf)
        return buf

    # SYSTEM (S-1-5-18) y Administradores (S-1-5-32-544).
    sistema = _bien_conocido(22)   # WinLocalSystemSid
    admins = _bien_conocido(26)    # WinBuiltinAdministratorsSid
    if sistema is None or admins is None:
        return None

    # Usuario actual, desde el token del proceso (no hay SID bien
    # conocido para "el usuario que ejecuta esto").
    token = ctypes.c_void_p()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008,
                                     ctypes.byref(token)):  # TOKEN_QUERY
        return None
    try:
        tamano = wintypes.DWORD(0)
        advapi32.GetTokenInformation(token, 1, None, 0,  # TokenUser
                                     ctypes.byref(tamano))
        if not tamano.value:
            return None
        info = ctypes.create_string_buffer(tamano.value)
        if not advapi32.GetTokenInformation(token, 1, info, tamano,
                                            ctypes.byref(tamano)):
            return None
        sid_ptr = ctypes.cast(
            info, ctypes.POINTER(SID_AND_ATTRIBUTES)).contents.Sid
        longitud = advapi32.GetLengthSid(sid_ptr)
        if not longitud:
            return None
        # Copia del SID: `info` puede liberarse sin que el SID se pierda.
        usuario = ctypes.create_string_buffer(
            ctypes.string_at(sid_ptr, longitud), longitud)
        buffers.append(usuario)
    finally:
        kernel32.CloseHandle(token)
    # TRUSTEE_IS_WELL_KNOWN_GROUP = 5, TRUSTEE_IS_USER = 1.
    return [(sistema, 5), (admins, 5), (usuario, 1)]


def _aplicar_acl_restrictiva_windows(ruta):
    """Aplica a `ruta` (archivo o directorio) una DACL que solo permite
    modificar al usuario actual, SYSTEM y Administradores, protegida
    contra la herencia (sin ACE heredados del padre). Devuelve True solo
    si la llamada al sistema devolvió éxito. Solo se llama en Windows;
    cualquier excepción es False (fail-closed)."""
    if os.name != 'nt':
        return False
    try:
        import ctypes
        from ctypes import wintypes

        advapi32 = ctypes.windll.advapi32
        kernel32 = ctypes.windll.kernel32

        class TRUSTEE(ctypes.Structure):
            _fields_ = [('pMultipleTrustee', ctypes.c_void_p),
                        ('MultipleTrusteeOperation', ctypes.c_int),
                        ('TrusteeForm', ctypes.c_int),
                        ('TrusteeType', ctypes.c_int),
                        ('ptstrName', ctypes.c_void_p)]

        class EXPLICIT_ACCESS(ctypes.Structure):
            _fields_ = [('grfAccessPermissions', wintypes.DWORD),
                        ('grfAccessMode', ctypes.c_int),
                        ('grfInheritance', wintypes.DWORD),
                        ('Trustee', TRUSTEE)]

        advapi32.SetEntriesInAclW.argtypes = [
            wintypes.ULONG, ctypes.POINTER(EXPLICIT_ACCESS),
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        advapi32.SetEntriesInAclW.restype = wintypes.DWORD
        advapi32.SetNamedSecurityInfoW.argtypes = [
            wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p]
        advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p

        sids = _sids_permitidos_windows()
        if not sids:
            return False
        entradas = (EXPLICIT_ACCESS * len(sids))()
        for i, (buf, tipo) in enumerate(sids):
            entradas[i].grfAccessPermissions = 0x1F01FF  # FILE_ALL_ACCESS
            entradas[i].grfAccessMode = 1  # GRANT_ACCESS
            entradas[i].grfInheritance = 0  # NO_INHERITANCE
            entradas[i].Trustee.pMultipleTrustee = None
            entradas[i].Trustee.MultipleTrusteeOperation = 0  # NO_MULTIPLE_TRUSTEE
            entradas[i].Trustee.TrusteeForm = 0  # TRUSTEE_IS_SID
            entradas[i].Trustee.TrusteeType = tipo
            entradas[i].Trustee.ptstrName = ctypes.addressof(buf)
        nueva_acl = ctypes.c_void_p()
        if advapi32.SetEntriesInAclW(len(sids), entradas, None,
                                     ctypes.byref(nueva_acl)) != 0:
            return False
        try:
            resultado = advapi32.SetNamedSecurityInfoW(
                str(ruta), 1,  # SE_FILE_OBJECT
                0x00000004 | 0x80000000,  # DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION
                None, None, nueva_acl, None)
            return resultado == 0
        finally:
            kernel32.LocalFree(nueva_acl)
    except Exception:
        return False


def _dacl_restrictiva(p_dacl, p_sd, advapi32, direcciones):
    """Comprueba una DACL ya obtenida (por ruta o por identificador):
    protegida contra herencia (SE_DACL_PROTECTED), con al menos un ACE,
    todos de tipo ACCESS_ALLOWED_ACE concedidos a un SID permitido, y
    con los tres SIDs permitidos presentes. `direcciones` son las
    direcciones de los buffers de `_sids_permitidos_windows()` (hay que
    mantenerlos vivos mientras se usa la ACL). Devuelve True solo si
    todo cuadra; cualquier duda es False (fail-closed). La usa tanto
    `_verificar_acl_restrictiva_windows` (DACL por ruta, vía
    GetNamedSecurityInfoW) como la rama Windows de la lectura segura
    (DACL sobre el identificador abierto, vía GetSecurityInfo, 1.6.9):
    la comprobación es la misma, solo cambia de dónde sale la DACL."""
    import ctypes
    from ctypes import wintypes

    class ACL_SIZE_INFORMATION(ctypes.Structure):
        _fields_ = [('AceCount', wintypes.DWORD),
                    ('AclBytesInUse', wintypes.DWORD),
                    ('AclBytesFree', wintypes.DWORD)]

    advapi32.GetSecurityDescriptorControl.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD)]
    advapi32.GetSecurityDescriptorControl.restype = wintypes.BOOL
    advapi32.GetAclInformation.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    advapi32.GetAclInformation.restype = wintypes.BOOL
    advapi32.GetAce.argtypes = [
        ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p)]
    advapi32.GetAce.restype = wintypes.BOOL
    advapi32.EqualSid.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    advapi32.EqualSid.restype = wintypes.BOOL

    control = wintypes.DWORD(0)
    revision = wintypes.DWORD(0)
    if not advapi32.GetSecurityDescriptorControl(
            p_sd, ctypes.byref(control), ctypes.byref(revision)):
        return False
    if not control.value & 0x1000:  # SE_DACL_PROTECTED
        return False
    info = ACL_SIZE_INFORMATION()
    if not advapi32.GetAclInformation(
            p_dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
        return False
    if info.AceCount == 0:
        return False
    vistos = set()
    for i in range(info.AceCount):
        p_ace = ctypes.c_void_p()
        if not advapi32.GetAce(p_dacl, i, ctypes.byref(p_ace)):
            return False
        # ACCESS_ALLOWED_ACE: cabecera (4 B: tipo, flags, tamaño)
        # + Mask (4 B) + SidStart en el byte 8.
        tipo_ace = ctypes.cast(
            p_ace, ctypes.POINTER(ctypes.c_ubyte)).contents.value
        if tipo_ace != 0:  # ACCESS_ALLOWED_ACE_TYPE
            return False
        sid_ace = p_ace.value + 8
        for j, direccion in enumerate(direcciones):
            if advapi32.EqualSid(sid_ace, direccion):
                vistos.add(j)
                break
        else:
            return False  # un ACE para alguien fuera de la lista
    return len(vistos) == len(direcciones)


def _verificar_acl_restrictiva_windows(ruta):
    """Lee la DACL efectiva de `ruta` y comprueba que es protegida (sin
    herencia) y que todos sus ACE son permisos concedidos al usuario
    actual, SYSTEM o Administradores, con los tres presentes. Devuelve
    True solo si todo cuadra; cualquier duda es False (fail-closed).
    Solo se llama en Windows."""
    if os.name != 'nt':
        return False
    try:
        import ctypes
        from ctypes import wintypes

        advapi32 = ctypes.windll.advapi32
        kernel32 = ctypes.windll.kernel32

        advapi32.GetNamedSecurityInfoW.argtypes = [
            wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p)]
        advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p

        permitidos = _sids_permitidos_windows()
        if not permitidos:
            return False
        direcciones = [ctypes.addressof(buf) for buf, _ in permitidos]
        p_dacl = ctypes.c_void_p()
        p_sd = ctypes.c_void_p()
        if advapi32.GetNamedSecurityInfoW(
                str(ruta), 1, 0x00000004, None, None,  # SE_FILE_OBJECT, DACL_SECURITY_INFORMATION
                ctypes.byref(p_dacl), None, ctypes.byref(p_sd)) != 0:
            return False
        try:
            return _dacl_restrictiva(p_dacl, p_sd, advapi32, direcciones)
        finally:
            kernel32.LocalFree(p_sd)
    except Exception:
        return False


def _proteger_ruta_registro(ruta, modo_posix):
    """Restringe `ruta` (archivo o directorio) y verifica que la
    restricción quedó efectiva. Devuelve True solo si quedó verificada;
    cualquier duda es False (fail-closed).

    POSIX: chmod + stat (sin permisos de grupo/otros). Windows: ACL
    restrictiva vía ctypes (solo el usuario actual, SYSTEM y
    Administradores; DACL protegida, sin herencia) y verificación
    releyendo la DACL. `os.chmod` no se usa como prueba en Windows."""
    if os.name == 'nt':
        return (_aplicar_acl_restrictiva_windows(ruta)
                and _verificar_acl_restrictiva_windows(ruta))
    return _restringir_permisos(ruta, modo_posix)


def _ruta_registro_protegida(archivo, directorio):
    """Comprueba la protección efectiva del archivo del registro y su
    directorio DESPUÉS del reemplazo atómico: POSIX por stat, Windows
    releyendo la DACL de ambos. Es la comprobación que cierra el
    guardado: si el reemplazo no conservó la protección, el registro se
    marca como no confiable (ver `_marcar_registro_no_protegido`)."""
    if os.name == 'nt':
        return (_verificar_acl_restrictiva_windows(archivo)
                and _verificar_acl_restrictiva_windows(directorio))
    try:
        modo_archivo = stat.S_IMODE(os.stat(archivo).st_mode)
        modo_dir = stat.S_IMODE(os.stat(directorio).st_mode)
    except OSError:
        return False
    return modo_archivo & 0o077 == 0 and modo_dir & 0o077 == 0


def _proteccion_efectiva_registro():
    """Comprueba la protección efectiva del archivo del registro y su
    directorio EN CADA LECTURA, contra el estado real, no contra un
    dato guardado. [1.6.7 agente 2, A-03]

    Windows: relee la DACL real de ambos con
    `_verificar_acl_restrictiva_windows` (DACL protegida contra
    herencia, solo el usuario actual, SYSTEM y Administradores, los
    tres presentes, sin concesiones a SID no permitidos). Antes solo se
    miraba el flag `acl_protected` guardado en el JSON: si alguien
    aflojaba la ACL después del guardado, el registro seguía
    pareciendo confiable. POSIX: permisos por `stat` (0600 el archivo,
    0700 el directorio, sin nada para grupo u otros). Devuelve True
    solo si la protección efectiva es restrictiva; cualquier duda es
    False (fail-closed)."""
    if os.name == 'nt':
        return (_verificar_acl_restrictiva_windows(INTEGRITY_REGISTRY_PATH)
                and _verificar_acl_restrictiva_windows(INTEGRITY_REGISTRY_DIR))
    try:
        modo_archivo = stat.S_IMODE(INTEGRITY_REGISTRY_PATH.stat().st_mode)
        modo_dir = stat.S_IMODE(INTEGRITY_REGISTRY_DIR.stat().st_mode)
    except OSError:
        return False
    return modo_archivo & 0o077 == 0 and modo_dir & 0o077 == 0


def _marcar_registro_no_protegido(entries):
    """Reescribe el registro que ya está en su sitio con
    `acl_protected` False (best-effort, nunca lanza): si la protección
    no se pudo verificar tras el reemplazo, ningún lector debe fiarse
    de él. Si ni esto se puede escribir, el archivo queda como estaba y
    la lectura lo tratará como no confiable por el flag o por el
    checksum."""
    try:
        payload = {'version': 1, 'entries': entries, 'acl_protected': False}
        data = dict(payload)
        data['checksum'] = _checksum_registro(payload)
        INTEGRITY_REGISTRY_PATH.write_text(
            json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
            encoding='utf-8')
    except OSError:
        pass


# --- Rama Windows de la lectura segura del registro [1.6.9] -----------
# En Windows `O_NOFOLLOW` vale 0: la rama POSIX de `_leer_registro_seguro`
# seguiría un enlace simbólico o reparse point y la comprobación
# fstat-vs-stat tampoco lo detectaría (stat sigue el enlace). Por eso la
# lectura en Windows va por la API nativa, con el mismo patrón que la
# lectura segura de `core/project_tools.py` (`_RealWin32` / `_FakeWin32`
# de allí): CreateFileW con FILE_FLAG_OPEN_REPARSE_POINT (el
# identificador se abre SOBRE el reparse point, sin seguirlo), rechazo
# de cualquier reparse point (atributo FILE_ATTRIBUTE_REPARSE_POINT),
# ruta final del identificador abierto (GetFinalPathNameByHandleW)
# dentro del directorio del registro, identidad del archivo abierto
# (volumen + índice de GetFileInformationByHandle) y DACL efectiva
# leída SOBRE EL IDENTIFICADOR ABIERTO (GetSecurityInfo + la misma
# comprobación de `_dacl_restrictiva` que la verificación por ruta), no
# sobre la ruta —así la DACL comprobada es la del archivo que se está
# leyendo, no la de lo que la ruta nombre en ese momento—. La apertura
# es solo FILE_SHARE_READ: ningún proceso puede abrir el archivo para
# escribir ni borrarlo mientras se lee (igual que en 1.6.7 en
# project_tools). Cualquier error de la API rechaza la lectura
# (fail-closed). La rama Windows solo se puede verificar por código +
# simulación en esta VM Linux: `_FakeWin32` reproduce el contrato real
# de la API y los tests la usan. EN WINDOWS REAL NO SE HA PROBADO.
_WIN32_GENERIC_READ = 0x80000000
_WIN32_FILE_SHARE_READ = 0x00000001
_WIN32_OPEN_EXISTING = 3
_WIN32_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_WIN32_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_WIN32_FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
_WIN32_FILE_ATTRIBUTE_DIRECTORY = 0x00000010
_WIN32_INVALID_HANDLE_VALUE = 0xFFFFFFFFFFFFFFFF
_WIN32_SE_FILE_OBJECT = 1
_WIN32_DACL_SECURITY_INFORMATION = 0x00000004
_WIN32_ERROR_FILE_NOT_FOUND = 2
_WIN32_ERROR_PATH_NOT_FOUND = 3


def _quitar_prefijo_ruta_extendida(path):
    r"""Quita el prefijo `\\?\` (o `\\?\UNC\`) que
    GetFinalPathNameByHandleW antepone a la ruta final, para poder
    compararla con el directorio del registro."""
    if path.startswith('\\\\?\\UNC\\'):
        return '\\\\' + path[8:]
    if path.startswith('\\\\?\\'):
        return path[4:]
    return path


def _ruta_final_dentro_de(directorio, final):
    """True si la ruta final canónica sigue dentro de `directorio`. El
    directorio NO se resuelve: si un padre es un enlace o junction, la
    ruta final resuelta ya no cae dentro del directorio configurado y
    hay que rechazarla (resolver el directorio lo escondería). La
    comparación es insensible a mayúsculas/minúsculas en Windows
    (`os.path.normcase`) y sensible en POSIX. Se compara por prefijo de
    texto con separador (no con `Path.relative_to`): `Path` elige su
    clase según `os.name` y eso rompería la comparación en pruebas con
    `os.name` simulado."""
    final_norm = os.path.normcase(os.path.normpath(
        _quitar_prefijo_ruta_extendida(str(final))))
    dir_norm = os.path.normcase(os.path.normpath(str(directorio)))
    if final_norm == dir_norm:
        return True
    prefijo = dir_norm if dir_norm.endswith(os.path.sep) else (
        dir_norm + os.path.sep)
    return final_norm.startswith(prefijo)


def _win32_stability_key(info):
    """Identidad + estabilidad de un archivo abierto en Windows:
    (volumen, índice alto/bajo, tamaño, última escritura). Es lo que se
    re-verifica tras leer: la identidad sola no cambia si otro proceso
    modifica el contenido in situ."""
    return (info['volume_serial'], info['file_index_high'],
            info['file_index_low'], info['size'],
            info['last_write_time'])


class _RealWin32:
    """Backend Win32 real (ctypes) para la lectura segura del registro
    en Windows.

    Solo se instancia en Windows (`os.name == 'nt'`); en cualquier otro
    sistema el acceso a `ctypes.windll` falla y se lanza OSError
    (fail-closed). Cada método lanza OSError ante cualquier error de la
    API, nunca devuelve un valor a medias. La apertura de un archivo
    que no existe lanza FileNotFoundError (igual que `os.open`), para
    que `_cargar_registro_instalacion` lo trate como "sin registro"."""

    def __init__(self):
        try:
            import ctypes
            from ctypes import wintypes
            kernel32 = ctypes.windll.kernel32
            advapi32 = ctypes.windll.advapi32
        except Exception as exc:
            raise OSError('La rama Windows de la lectura segura solo '
                          'funciona en Windows') from exc
        self._ctypes = ctypes
        self._wintypes = wintypes
        self._kernel32 = kernel32
        self._advapi32 = advapi32

        class _ByHandleFileInformation(ctypes.Structure):
            _fields_ = [
                ('dwFileAttributes', wintypes.DWORD),
                ('ftCreationTimeLow', wintypes.DWORD),
                ('ftCreationTimeHigh', wintypes.DWORD),
                ('ftLastAccessTimeLow', wintypes.DWORD),
                ('ftLastAccessTimeHigh', wintypes.DWORD),
                ('ftLastWriteTimeLow', wintypes.DWORD),
                ('ftLastWriteTimeHigh', wintypes.DWORD),
                ('dwVolumeSerialNumber', wintypes.DWORD),
                ('nFileSizeHigh', wintypes.DWORD),
                ('nFileSizeLow', wintypes.DWORD),
                ('nNumberOfLinks', wintypes.DWORD),
                ('nFileIndexHigh', wintypes.DWORD),
                ('nFileIndexLow', wintypes.DWORD),
            ]

        self._FileInfo = _ByHandleFileInformation
        kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                         wintypes.DWORD, wintypes.LPVOID,
                                         wintypes.DWORD, wintypes.DWORD,
                                         wintypes.HANDLE]
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE,
                                                       wintypes.LPWSTR,
                                                       wintypes.DWORD,
                                                       wintypes.DWORD]
        kernel32.GetFinalPathNameByHandleW.restype = wintypes.DWORD
        kernel32.GetFileInformationByHandle.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_ByHandleFileInformation)]
        kernel32.GetFileInformationByHandle.restype = wintypes.BOOL
        kernel32.ReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID,
                                      wintypes.DWORD,
                                      ctypes.POINTER(wintypes.DWORD),
                                      wintypes.LPVOID]
        kernel32.ReadFile.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.GetLastError.argtypes = []
        kernel32.GetLastError.restype = wintypes.DWORD
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        advapi32.GetSecurityInfo.argtypes = [
            wintypes.HANDLE, ctypes.c_int, wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p)]
        advapi32.GetSecurityInfo.restype = wintypes.DWORD

    def _last_error(self):
        return self._kernel32.GetLastError()

    def open(self, path, open_reparse_point=True, is_dir=False,
             share=_WIN32_FILE_SHARE_READ):
        """CreateFileW. `open_reparse_point` añade
        FILE_FLAG_OPEN_REPARSE_POINT (el identificador se abre sobre el
        reparse point mismo, sin seguirlo); `is_dir` añade
        FILE_FLAG_BACKUP_SEMANTICS (obligatorio en Windows para abrir un
        directorio) y se usa para la DACL del directorio del registro.
        La compartición por defecto es solo FILE_SHARE_READ."""
        flags = _WIN32_FILE_FLAG_OPEN_REPARSE_POINT if open_reparse_point else 0
        if is_dir:
            flags |= _WIN32_FILE_FLAG_BACKUP_SEMANTICS
        handle = self._kernel32.CreateFileW(
            str(path), _WIN32_GENERIC_READ, share,
            None, _WIN32_OPEN_EXISTING, flags, None)
        if not handle or handle == _WIN32_INVALID_HANDLE_VALUE:
            error = self._last_error()
            if error in (_WIN32_ERROR_FILE_NOT_FOUND,
                         _WIN32_ERROR_PATH_NOT_FOUND):
                raise FileNotFoundError(
                    f'No existe {path}: error Win32 {error}')
            raise OSError(f'No se pudo abrir {path}: error Win32 {error}')
        return handle

    def get_final_path(self, handle):
        needed = self._kernel32.GetFinalPathNameByHandleW(handle, None, 0, 0)
        if not needed:
            raise OSError('No se pudo obtener la ruta final: error Win32 '
                          f'{self._last_error()}')
        buf = self._ctypes.create_unicode_buffer(needed)
        got = self._kernel32.GetFinalPathNameByHandleW(handle, buf, needed, 0)
        if not got:
            raise OSError('No se pudo obtener la ruta final: error Win32 '
                          f'{self._last_error()}')
        return buf.value

    def get_file_info(self, handle):
        info = self._FileInfo()
        if not self._kernel32.GetFileInformationByHandle(
                handle, self._ctypes.byref(info)):
            raise OSError('No se pudo obtener la información del archivo: '
                          f'error Win32 {self._last_error()}')
        return {'attributes': info.dwFileAttributes,
                'volume_serial': info.dwVolumeSerialNumber,
                'file_index_high': info.nFileIndexHigh,
                'file_index_low': info.nFileIndexLow,
                'size': (info.nFileSizeHigh << 32) | info.nFileSizeLow,
                'last_write_time': (info.ftLastWriteTimeHigh << 32) | info.ftLastWriteTimeLow}

    def read(self, handle, size):
        buf = self._ctypes.create_string_buffer(size)
        read = self._wintypes.DWORD(0)
        if not self._kernel32.ReadFile(handle, buf, size,
                                       self._ctypes.byref(read), None):
            raise OSError(f'Error al leer el archivo: error Win32 {self._last_error()}')
        return buf.raw[:read.value]

    def check_dacl_restrictive(self, handle):
        """DACL efectiva SOBRE EL IDENTIFICADOR ABIERTO (GetSecurityInfo
        + `_dacl_restrictiva`): la misma comprobación que por ruta, pero
        sobre el archivo que se está leyendo. Lanza OSError si la API
        falla; devuelve False si la DACL no es restrictiva."""
        permitidos = _sids_permitidos_windows()
        if not permitidos:
            raise OSError('No se pudo resolver los SIDs permitidos para '
                          'la DACL del registro.')
        direcciones = [self._ctypes.addressof(buf) for buf, _ in permitidos]
        p_owner = self._ctypes.c_void_p()
        p_group = self._ctypes.c_void_p()
        p_dacl = self._ctypes.c_void_p()
        p_sacl = self._ctypes.c_void_p()
        p_sd = self._ctypes.c_void_p()
        rc = self._advapi32.GetSecurityInfo(
            handle, _WIN32_SE_FILE_OBJECT,
            _WIN32_DACL_SECURITY_INFORMATION,
            self._ctypes.byref(p_owner), self._ctypes.byref(p_group),
            self._ctypes.byref(p_dacl), self._ctypes.byref(p_sacl),
            self._ctypes.byref(p_sd))
        if rc != 0:
            raise OSError('No se pudo leer la DACL del registro: error '
                          f'Win32 {rc}')
        try:
            return _dacl_restrictiva(p_dacl, p_sd, self._advapi32,
                                     direcciones)
        finally:
            self._kernel32.LocalFree(p_sd)

    def close(self, handle):
        try:
            self._kernel32.CloseHandle(handle)
        except Exception:
            pass


class _FakeWin32:
    """Simulador fiel del contrato Win32 real. SOLO PARA PRUEBAS.

    Reproduce, sobre el sistema de archivos POSIX de esta VM:
    * CreateFileW con FILE_FLAG_OPEN_REPARSE_POINT: el identificador se
      abre SOBRE el reparse point (aquí, un enlace simbólico) sin
      seguirlo; sus atributos llevan FILE_ATTRIBUTE_REPARSE_POINT y
      GetFinalPathNameByHandleW devuelve la ruta del enlace mismo, no
      la de su destino (igual que en Windows real).
    * CreateFileW sin ese flag (lo usa el test de sensibilidad de la
      lógica vieja): sigue el enlace hasta el destino, como en Windows
      real.
    * GetFinalPathNameByHandleW de un archivo normal: ruta canónica
      (realpath), que resuelve enlaces en los directorios padre.
    * GetFileInformationByHandle: (st_dev, st_ino) como sustituto de
      (dwVolumeSerialNumber, nFileIndexHigh/Low) — misma semántica de
      identidad estable por archivo — más `size` (st_size) y
      `last_write_time` (st_mtime_ns) para la comprobación de
      estabilidad de la lectura.
    * `check_dacl_restrictive`: la DACL simulada es restrictiva salvo
      para las rutas de `no_restrictivo` (absolutas); así los tests
      cubren el rechazo por ACL rota sobre el identificador abierto.
    * `fail` es un conjunto de nombres de API a forzar a error:
      {'create', 'final_path', 'file_info', 'read', 'security_info'};
      además `fail_second_info=True` hace fallar solo la segunda
      llamada a GetFileInformationByHandle (la re-verificación tras
      leer). `on_read` es un gancho opcional que se ejecuta antes de
      cada `read()`: los tests lo usan para simular que otro proceso
      modifica el archivo durante la lectura. `last_share` guarda el
      modo de compartición de la última apertura, para comprobar que la
      lectura pide solo FILE_SHARE_READ.
    El simulador NO modela el rechazo por compartición de Windows (que
    un escritor previo haga fallar la apertura): eso solo se verifica
    por código en `_RealWin32`. No se usa en producción: la lectura
    segura real usa `_RealWin32`."""

    def __init__(self, fail=None, fail_second_info=False, on_read=None,
                 no_restrictivo=None):
        self.fail = set(fail or [])
        self.fail_second_info = fail_second_info
        self.on_read = on_read
        self.no_restrictivo = {os.path.abspath(p)
                               for p in (no_restrictivo or [])}
        self.last_share = None
        self._handles = {}
        self._next = 1
        self._info_calls = 0

    def open(self, path, open_reparse_point=True, is_dir=False,
             share=_WIN32_FILE_SHARE_READ):
        if 'create' in self.fail:
            raise OSError('CreateFileW simulado: error Win32 5 (acceso denegado)')
        self.last_share = share
        path = os.fspath(path)
        is_link = os.path.islink(path)
        if is_link and open_reparse_point:
            # Identificador sobre el enlace mismo: sin descriptor de
            # lectura (la lectura segura lo rechaza antes de leer).
            fd = None
        elif is_link:
            fd = os.open(path, os.O_RDONLY)
        else:
            flags = os.O_RDONLY | _O_NOFOLLOW
            if is_dir:
                flags |= getattr(os, 'O_DIRECTORY', 0)
            fd = os.open(path, flags)
        handle = self._next
        self._next += 1
        self._handles[handle] = {'fd': fd, 'path': path, 'is_link': is_link}
        return handle

    def get_final_path(self, handle):
        if 'final_path' in self.fail:
            raise OSError('GetFinalPathNameByHandleW simulado: error Win32 6 (identificador inválido)')
        entry = self._handles[handle]
        if entry['is_link']:
            # Con OPEN_REPARSE_POINT la ruta final es la del enlace mismo.
            return os.path.abspath(entry['path'])
        return os.path.realpath(entry['path'])

    def get_file_info(self, handle):
        self._info_calls += 1
        if 'file_info' in self.fail or (self.fail_second_info and self._info_calls >= 2):
            raise OSError('GetFileInformationByHandle simulado: error Win32 6 (identificador inválido)')
        entry = self._handles[handle]
        st = os.lstat(entry['path']) if entry['fd'] is None else os.fstat(entry['fd'])
        attributes = 0
        if entry['is_link']:
            attributes |= _WIN32_FILE_ATTRIBUTE_REPARSE_POINT
        if stat.S_ISDIR(st.st_mode):
            attributes |= _WIN32_FILE_ATTRIBUTE_DIRECTORY
        return {'attributes': attributes,
                'volume_serial': st.st_dev,
                'file_index_high': (st.st_ino >> 32) & 0xFFFFFFFF,
                'file_index_low': st.st_ino & 0xFFFFFFFF,
                'size': st.st_size,
                'last_write_time': st.st_mtime_ns}

    def read(self, handle, size):
        if 'read' in self.fail:
            raise OSError('ReadFile simulado: error Win32 6 (identificador inválido)')
        if self.on_read is not None:
            self.on_read()
        entry = self._handles[handle]
        if entry['fd'] is None:
            return b''
        return os.read(entry['fd'], size)

    def check_dacl_restrictive(self, handle):
        if 'security_info' in self.fail:
            raise OSError('GetSecurityInfo simulado: error Win32 6 (identificador inválido)')
        entry = self._handles[handle]
        return os.path.abspath(entry['path']) not in self.no_restrictivo

    def close(self, handle):
        entry = self._handles.pop(handle, None)
        if entry is not None and entry['fd'] is not None:
            try:
                os.close(entry['fd'])
            except OSError:
                pass


def _dacl_directorio_registro_windows(win32):
    """DACL efectiva del directorio del registro, leída sobre su propio
    identificador (CreateFileW + FILE_FLAG_BACKUP_SEMANTICS). Devuelve
    False ante cualquier duda (fail-closed)."""
    try:
        handle = win32.open(str(INTEGRITY_REGISTRY_DIR),
                            open_reparse_point=True, is_dir=True,
                            share=_WIN32_FILE_SHARE_READ)
    except OSError:
        return False
    try:
        try:
            return bool(win32.check_dacl_restrictive(handle))
        except OSError:
            return False
    finally:
        win32.close(handle)


def _leer_registro_seguro_windows(win32):
    """Lee los bytes del registro por la rama Windows [1.6.9].

    Orden (el contenido no se toca hasta el último paso):

    1. Se abre el archivo con CreateFileW + FILE_FLAG_OPEN_REPARSE_POINT
       y solo FILE_SHARE_READ: el identificador es sobre el reparse
       point mismo, sin seguirlo, y nadie puede escribirlo ni borrarlo
       mientras se lee.
    2. Se rechaza si el identificador es un reparse point o un
       directorio: un enlace en el sitio del registro se rechaza sin
       leer nada.
    3. Se obtiene la ruta final del identificador abierto
       (GetFinalPathNameByHandleW) y se comprueba que sigue dentro del
       directorio del registro: un padre convertido en junction que
       sacara el archivo fuera se rechaza.
    4. Se comprueba la DACL efectiva SOBRE EL IDENTIFICADOR ABIERTO
       (GetSecurityInfo + `_dacl_restrictiva`) y la del directorio:
       un registro con la ACL aflojada no llega a leerse.
    5. Se verifica el tamaño contra el tope duro `_REGISTRO_MAX_BYTES`
       y se lee por bloques.
    6. Se re-verifica la identidad y estabilidad del archivo abierto
       (volumen + índice + tamaño + última escritura): si cambió
       mientras se leía, se rechaza el contenido.

    Devuelve los bytes leídos. Lanza `FileNotFoundError` si no hay
    registro y `OSError` en cualquier otro caso (enlace, ruta final
    fuera, protección rota, identidad distinta, no regular, demasiado
    grande o error de lectura o de la API): en todos ellos el registro
    no es confiable.

    PENDIENTE DE PRUEBA EN WINDOWS REAL: esta rama solo está verificada
    por código y por simulación (`_FakeWin32`) en esta VM Linux. En
    Windows real no se ha probado: ni la apertura con
    FILE_FLAG_OPEN_REPARSE_POINT, ni GetSecurityInfo sobre el
    identificador, ni GetFinalPathNameByHandleW con junctions."""
    try:
        handle = win32.open(str(INTEGRITY_REGISTRY_PATH),
                            open_reparse_point=True,
                            share=_WIN32_FILE_SHARE_READ)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise OSError('El registro de instalación no se puede abrir de '
                      'forma segura.') from exc
    try:
        try:
            info = win32.get_file_info(handle)
        except OSError as exc:
            raise OSError('No se pudo verificar el registro de '
                          'instalación.') from exc
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError('El registro de instalación es un enlace o '
                          'reparse point.')
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
            raise OSError('El registro de instalación no es un archivo '
                          'regular.')
        try:
            final = win32.get_final_path(handle)
        except OSError as exc:
            raise OSError('No se pudo verificar el registro de '
                          'instalación.') from exc
        if not _ruta_final_dentro_de(INTEGRITY_REGISTRY_DIR, final):
            raise OSError('El registro de instalación está fuera de su '
                          'directorio.')
        try:
            dacl_ok = win32.check_dacl_restrictive(handle)
        except OSError as exc:
            raise OSError('No se pudo verificar el registro de '
                          'instalación.') from exc
        if not dacl_ok:
            raise OSError('El registro de instalación no está protegido '
                          '(ACL).')
        if not _dacl_directorio_registro_windows(win32):
            raise OSError('El directorio del registro no está protegido '
                          '(ACL).')
        if info['size'] > _REGISTRO_MAX_BYTES:
            raise OSError('El registro de instalación es demasiado grande.')
        datos = bytearray()
        while True:
            try:
                bloque = win32.read(handle, 65536)
            except OSError as exc:
                raise OSError('No se pudo leer el registro de '
                              'instalación.') from exc
            if not bloque:
                break
            datos += bloque
            if len(datos) > _REGISTRO_MAX_BYTES:
                raise OSError('El registro de instalación es demasiado '
                              'grande.')
        try:
            info_despues = win32.get_file_info(handle)
        except OSError as exc:
            raise OSError('No se pudo verificar el registro de '
                          'instalación.') from exc
        if _win32_stability_key(info_despues) != _win32_stability_key(info):
            raise OSError('El registro de instalación cambió mientras se '
                          'leía.')
        return bytes(datos)
    finally:
        win32.close(handle)


def _leer_registro_seguro():
    """Lee los bytes del registro sin fiarse de su contenido antes de
    comprobar su protección [1.6.8, 1.6.9].

    En Windows la lectura va por `_leer_registro_seguro_windows`
    (CreateFileW con FILE_FLAG_OPEN_REPARSE_POINT): la rama POSIX de
    abajo no protege ahí, porque `O_NOFOLLOW` vale 0 y `stat` sigue el
    enlace. En POSIX sigue el orden siguiente (el contenido no se toca
    hasta el último paso):

    1. Se abre el archivo sin seguir enlaces simbólicos ni reparse
       points (`O_NOFOLLOW`): un enlace en el sitio del registro se
       rechaza sin leer nada.
    2. Se comprueba la protección efectiva del archivo y su directorio
       (`_proteccion_efectiva_registro()`: DACL real en Windows,
       permisos por `stat` en POSIX). Un registro con la ACL aflojada
       no llega a leerse: su JSON, aunque sea válido, no se parsea ni
       se usa.
    3. Se verifica que el archivo abierto es el mismo que nombra la
       ruta (mismo dispositivo e inodo de `fstat` y `stat`) y que es un
       archivo regular: si la ruta se cambió entre la comprobación y
       la lectura, no se lee el sustituto.
    4. Se lee por bloques con el tope duro `_REGISTRO_MAX_BYTES`: un
       registro mayor se rechaza sin terminar de leerlo.

    Devuelve los bytes leídos. Lanza `FileNotFoundError` si no hay
    registro (nunca se instaló nada, o se borró) y `OSError` en
    cualquier otro caso (enlace, protección rota, identidad distinta,
    no regular, demasiado grande o error de lectura): en todos ellos
    el registro no es confiable."""
    if os.name == 'nt':
        return _leer_registro_seguro_windows(_RealWin32())
    try:
        fd = os.open(INTEGRITY_REGISTRY_PATH,
                     os.O_RDONLY | _O_NOFOLLOW)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise OSError('El registro de instalación no se puede abrir de '
                      'forma segura.') from exc
    try:
        if not _proteccion_efectiva_registro():
            raise OSError('El registro de instalación no está protegido '
                          '(ACL o permisos).')
        try:
            info_fd = os.fstat(fd)
            info_ruta = os.stat(INTEGRITY_REGISTRY_PATH)
        except OSError as exc:
            raise OSError('No se pudo verificar el registro de '
                          'instalación.') from exc
        if (info_fd.st_dev, info_fd.st_ino) != (info_ruta.st_dev,
                                                info_ruta.st_ino):
            raise OSError('El registro de instalación cambió mientras se '
                          'leía.')
        if not stat.S_ISREG(info_fd.st_mode):
            raise OSError('El registro de instalación no es un archivo '
                          'regular.')
        if info_fd.st_size > _REGISTRO_MAX_BYTES:
            raise OSError('El registro de instalación es demasiado grande.')
        datos = bytearray()
        while True:
            try:
                bloque = os.read(fd, 65536)
            except OSError as exc:
                raise OSError('No se pudo leer el registro de '
                              'instalación.') from exc
            if not bloque:
                break
            datos += bloque
            if len(datos) > _REGISTRO_MAX_BYTES:
                raise OSError('El registro de instalación es demasiado '
                              'grande.')
        return bytes(datos)
    finally:
        os.close(fd)


def _cargar_registro_instalacion():
    """Lee el registro de instalación. Devuelve `(entradas, confiable)`.

    Sin registro (nunca se instaló nada con 1.6.5+, o se borró): `({}, True)`
    —no hay nada que desconfiar, solo nada con lo que comparar. Con el
    archivo corrupto, con forma inesperada o con `checksum` que no coincide:
    `({}, False)` —el registro NO es confiable y ningún `tamper_*` puede
    decir 'verified' (fail-closed). Una sola entrada inválida invalida el
    registro entero: si alguien tocó una entrada, no se puede fiar de
    ninguna.

    [1.6.6 agente A] El `checksum` cubre también `acl_protected` cuando
    el registro lo trae (1.6.6+); los registros de la 1.6.5 no lo traen
    y su checksum se calculó sin él, así que se aceptan los dos
    esquemas. Y la confianza exige además protección efectiva: en
    Windows solo es confiable si el guardado aplicó y verificó la ACL
    (`acl_protected` True; un registro 1.6.5 sin ese campo NO es
    confiable en Windows, porque se escribió solo con `os.chmod`) y
    [1.6.7 agente 2, A-03] la DACL real del archivo y del directorio
    sigue siendo restrictiva EN ESTE MOMENTO (releída en cada lectura,
    no solo el flag guardado); en POSIX se comprueban los permisos
    efectivos del archivo y su directorio en cada lectura.

    [1.6.8] La protección se comprueba ANTES de leer ni un byte del
    contenido (`_leer_registro_seguro`): antes se hacía `read_text()` +
    `json.loads()` y la comprobación ACL llegaba después, así que el
    programa consumía el contenido antes de saber si el archivo estaba
    protegido. La lectura además no sigue enlaces, verifica la
    identidad del archivo abierto y tiene un tope duro de 1 MB."""
    try:
        raw = _leer_registro_seguro()
    except FileNotFoundError:
        return {}, True
    except OSError:
        return {}, False
    try:
        data = json.loads(raw)
    except ValueError:
        return {}, False
    if not isinstance(data, dict) or data.get('version') != 1:
        return {}, False
    entries = data.get('entries')
    checksum = data.get('checksum')
    if not isinstance(entries, dict) or not isinstance(checksum, str):
        return {}, False
    if 'acl_protected' in data:
        if not isinstance(data['acl_protected'], bool):
            return {}, False
        canon = {'version': 1, 'entries': entries,
                 'acl_protected': data['acl_protected']}
    else:
        canon = {'version': 1, 'entries': entries}
    if _checksum_registro(canon) != checksum.lower():
        return {}, False
    for key, entry in entries.items():
        if not isinstance(key, str) or not key:
            return {}, False
        if not isinstance(entry, dict):
            return {}, False
        if not isinstance(entry.get('path'), str) or not entry['path']:
            return {}, False
        if not re.fullmatch(r'[0-9a-f]{64}', str(entry.get('sha256') or '')):
            return {}, False
        size = entry.get('size')
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            return {}, False
    if os.name == 'nt' and data.get('acl_protected') is not True:
        return {}, False
    return entries, True


def _escribir_registro(entries):
    """Escribe `entries` en el registro con su checksum, de forma atómica
    y con permisos restringidos. Asume tomados el candado en proceso y
    el de archivo (la llaman `_guardar_registro_instalacion` y
    `registrar_instalacion`). Devuelve True si quedó guardado Y
    protegido; False si no se pudo guardar o si la protección no se pudo
    aplicar o verificar tras el reemplazo (fail-closed: en ese caso el
    archivo queda marcado con `acl_protected` False para que ningún
    lector se fíe de él). Nunca lanza."""
    try:
        INTEGRITY_REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
        dir_protegido = _proteger_ruta_registro(INTEGRITY_REGISTRY_DIR, 0o700)
        fd, tmp_nombre = tempfile.mkstemp(
            prefix=INTEGRITY_REGISTRY_PATH.name + '.',
            suffix='.tmp', dir=str(INTEGRITY_REGISTRY_DIR))
        tmp = Path(tmp_nombre)
        try:
            # La protección se aplica al temporal ANTES de escribir el
            # contenido y de reemplazar: `os.replace` conserva los
            # permisos/ACL del temporal en el destino. El resultado
            # queda registrado en el propio payload (`acl_protected`,
            # cubierto por el checksum) para que en Windows un guardado
            # sin ACL verificada no se presente jamás como protegido.
            archivo_protegido = _proteger_ruta_registro(tmp, 0o600)
            protegido = bool(dir_protegido and archivo_protegido)
            payload = {'version': 1, 'entries': entries,
                       'acl_protected': protegido}
            data = dict(payload)
            data['checksum'] = _checksum_registro(payload)
            texto = json.dumps(data, ensure_ascii=False, indent=2,
                               sort_keys=True)
            try:
                handle = os.fdopen(fd, 'w', encoding='utf-8')
            except OSError:
                os.close(fd)
                raise
            try:
                handle.write(texto)
            finally:
                handle.close()
            os.replace(tmp, INTEGRITY_REGISTRY_PATH)
            tmp = None  # el temporal ya es el registro
            if not _ruta_registro_protegida(INTEGRITY_REGISTRY_PATH,
                                            INTEGRITY_REGISTRY_DIR):
                _marcar_registro_no_protegido(entries)
                return False
            return True
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    except OSError:
        return False


def _guardar_registro_instalacion(entries):
    """Guarda `entries` con su checksum, de forma atómica y con permisos
    restringidos. Devuelve True si quedó guardado y protegido, False si
    no se pudo (nunca lanza: que no se pueda guardar el registro no debe
    romper una instalación que por lo demás pasó todas las
    verificaciones; el estado queda en 'unverified', no en 'verified').

    [1.6.6 agente A] El temporal es único (`tempfile.mkstemp`: nombre
    aleatorio, O_EXCL, mismo directorio) y el reemplazo es atómico con
    `os.replace`: dos guardados simultáneos ya no comparten temporal ni
    dejan un registro a medias. La escritura está sincronizada con el
    `threading.RLock` global y con el candado de archivo para procesos
    distintos (ver `_bloqueo_archivo_registro`).

    [1.6.7 agente 2, A-01] Si el candado entre procesos no se consigue
    antes del límite, la operación se cancela sin escribir y se
    devuelve False (`RegistroBloqueoError` recogido aquí): nunca se
    escribe sin candado."""
    # La carpeta tiene que existir antes del candado de archivo: si no,
    # `os.open` del candado fallaría y dos primeras instalaciones
    # simultáneas correrían sin sincronización entre procesos.
    try:
        INTEGRITY_REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    with _REGISTRY_LOCK:
        try:
            with _bloqueo_archivo_registro():
                return _escribir_registro(entries)
        except RegistroBloqueoError:
            return False


def registrar_instalacion(clave, ruta):
    """Registra el archivo ya instalado en `ruta` bajo `clave`.

    Calcula su SHA-256 real y su tamaño AHORA (después de que la
    instalación lo validó) y lo guarda en el registro. Solo la llama el
    instalador, en el momento de instalar. Devuelve True si quedó
    registrado; False si el archivo no existe, no se puede leer o el
    registro no se pudo guardar (nunca lanza).

    [1.6.6 agente A] La lectura-modificación-escritura es atómica dentro
    del proceso (RLock) y entre procesos (candado de archivo): dos
    instalaciones simultáneas ya no se pisan las entradas.

    [1.6.7 agente 2, A-01] Si el candado entre procesos no se consigue
    antes del límite, se devuelve False sin escribir nada
    (`RegistroBloqueoError` recogido aquí): la instalación que lo llamó
    sigue adelante sin registrarse (su estado queda en 'unverified',
    no en 'verified'), pero nunca se pierde la entrada de otro
    proceso."""
    try:
        ruta = Path(ruta)
        if not ruta.is_file():
            return False
        digest = _sha256_file(ruta)
        size = ruta.stat().st_size
        resolved = str(ruta.resolve())
    except OSError:
        return False
    try:
        INTEGRITY_REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    with _REGISTRY_LOCK:
        try:
            with _bloqueo_archivo_registro():
                entries, _confiable = _cargar_registro_instalacion()
                # Si el registro estaba corrupto, la instalación (acto de confianza
                # explícito, con el archivo recién verificado) lo restablece: las
                # entradas viejas se pierden, pero un registro corrupto ya no era
                # confiable para ninguna de ellas.
                entries = dict(entries)
                entries[clave] = {
                    'path': resolved,
                    'sha256': digest,
                    'size': size,
                    'recorded_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                }
                return _escribir_registro(entries)
        except RegistroBloqueoError:
            return False


def _estado_contra_registro(ruta, clave, entries, confiable=True):
    """Estado de UN archivo instalado contra el registro de instalación.

    'missing' si el archivo no está; 'unverified' si no hay registro
    confiable, no hay entrada para esta clave, la entrada apunta a otra
    ruta o el archivo no se puede leer; 'verified' si tamaño y SHA-256
    coinciden con lo registrado al instalar; 'mismatch' si no coinciden
    (el archivo cambió tras instalarse). Nótese: 'verified' aquí significa
    «sin cambios desde la instalación», NO «verificado contra el
    fabricante» (ver el encabezado de esta sección)."""
    if ruta is None:
        return 'missing'
    ruta = Path(ruta)
    if not ruta.is_file():
        return 'missing'
    if not confiable:
        return 'unverified'
    entry = entries.get(clave) if isinstance(entries, dict) else None
    if not isinstance(entry, dict):
        return 'unverified'
    try:
        if str(ruta.resolve()) != str(Path(entry['path']).resolve()):
            return 'unverified'
    except OSError:
        return 'unverified'
    try:
        if ruta.stat().st_size != entry['size']:
            return 'mismatch'
        actual = _sha256_file(ruta)
    except OSError:
        return 'unverified'
    return ('verified' if actual.lower() == str(entry['sha256']).lower()
            else 'mismatch')


def _integrity_of_file(path, expected_sha256=None):
    """Estado de integridad de UN archivo instalado contra su hash fijado
    (publicado por el origen). 'missing' si no existe, 'unverified' si
    existe pero no hay hash fijado para él, 'verified' si su SHA-256 real
    coincide con el fijado y 'mismatch' si no coincide. Si el archivo no
    se puede leer, 'unverified'. Mismo contrato que `_integrity_of_file`
    en `services/piper_tts.py` (allí no se puede importar desde aquí sin
    un ciclo: Piper importa de este módulo)."""
    if path is None:
        return 'missing'
    path = Path(path)
    if not path.is_file():
        return 'missing'
    if not expected_sha256:
        return 'unverified'
    try:
        actual = _sha256_file(path)
    except OSError:
        return 'unverified'
    return ('verified' if actual.lower() == str(expected_sha256).lower()
            else 'mismatch')


def voice_catalog_entries():
    """Catálogo de voz listo para enviar a la interfaz.

    `sha256_verified` aquí es una declaración DEL CATÁLOGO («el origen
    publicó un hash para este modelo»), no una verificación del archivo
    instalado: la verificación real del archivo instalado vive en
    `voice_status()` ([1.6.5 agente D])."""
    items = []
    for model_id, entry in VOICE_MODELS.items():
        item = dict(entry)
        item['id'] = model_id
        item['sha256_verified'] = entry['sha256'] is not None
        items.append(item)
    return items


def voice_model_path(model_id=DEFAULT_VOICE_MODEL):
    """Ruta local del modelo de voz."""
    entry = VOICE_MODELS.get(model_id)
    if not entry:
        raise ValueError('Modelo de voz no válido.')
    return VOICE_DIR / entry['file']


def voice_binary_path():
    """Ruta del ejecutable whisper.cpp si ya está instalado, o None.

    [1.6.7 agente 2, A-05] La instalación conserva las rutas relativas
    del ZIP, así que el exe puede no estar en la raíz del runtime: se
    busca primero en la raíz (el caso habitual) y después en
    subcarpetas, en el orden de `WHISPER_BIN_NAMES`."""
    for name in WHISPER_BIN_NAMES:
        candidate = USER_RUNTIME / name
        if candidate.is_file():
            return candidate
    for name in WHISPER_BIN_NAMES:
        for candidate in USER_RUNTIME.rglob(name):
            if candidate.is_file():
                return candidate
    return None


def installed_voice_model_id():
    """[1.7.40] Primer modelo de voz válido instalado (tiny antes que
    base: para Jarvis manda la velocidad), o None si no hay ninguno.
    Antes todo miraba solo tiny: quien instalaba base quedaba como si
    no hubiera instalado nada."""
    for model_id, entry in VOICE_MODELS.items():
        path = VOICE_DIR / entry['file']
        try:
            if path.is_file() and path.stat().st_size >= entry['min_bytes']:
                return model_id
        except OSError:
            continue
    return None


def voice_status(model_id=None):
    """Estado de la capacidad de voz, para que la interfaz sepa qué enseñar:
    si falta el binario, si falta el modelo, o si todo está listo.

    [1.6.5 agente D] Antes `sha256_verified` era `entry['sha256'] is not
    None`: solo decía que el catálogo CONTIENE un hash, sin calcular
    jamás el SHA-256 del modelo instalado —un modelo modificado tras
    instalarse seguía diciendo que estaba verificado. Ahora se calcula el
    SHA-256 real del modelo instalado y se compara con el hash publicado
    por HuggingFace (`integrity_model`: 'missing' / 'unverified' /
    'verified' / 'mismatch'); `sha256_verified` solo es True si ese hash
    coincide Y el binario no ha cambiado según el registro de instalación
    (un binario modificado invalida la verificación del conjunto, aunque
    el modelo esté intacto). El binario no tiene hash publicado por el
    origen (cambia con cada build), así que `integrity_binary` solo puede
    ser 'missing' o 'unverified'; su comprobación es la detección de
    cambios contra el registro (`tamper_binary`, igual que `tamper_model`:
    'verified' = sin cambios desde la instalación, 'mismatch' = cambió,
    'unverified' = sin registro con el que comparar). Ver el encabezado
    del registro de instalación arriba: 'verified' en `tamper_*` NO es una
    verificación contra el fabricante."""
    # [1.7.40] Sin modelo explícito se reconoce CUALQUIER modelo válido
    # instalado (tiny o base); si no hay ninguno se informa sobre tiny,
    # que es el que se ofrece instalar.
    if model_id is None:
        model_id = installed_voice_model_id() or DEFAULT_VOICE_MODEL
    entry = VOICE_MODELS.get(model_id)
    if not entry:
        raise ValueError('Modelo de voz no válido.')
    model_file = voice_model_path(model_id)
    installed = model_file.is_file() and model_file.stat().st_size >= entry['min_bytes']
    binary = voice_binary_path()
    size_gb = round(model_file.stat().st_size / 1024 ** 3, 3) if model_file.is_file() else 0
    integrity_model = _integrity_of_file(model_file, entry['sha256'])
    integrity_binary = _integrity_of_file(binary, None)
    entries, registry_trusted = _cargar_registro_instalacion()
    tamper_model = _estado_contra_registro(
        model_file, f'whisper-model-{model_id}', entries, registry_trusted)
    tamper_binary = _estado_contra_registro(
        binary, 'whisper-engine', entries, registry_trusted)
    # [1.6.7 agente 2, A-05] Las DLL (y otros ejecutables) que venían
    # en el ZIP se registran en la instalación y se comprueban igual
    # que el exe: `{ruta relativa: estado}`. Sin entradas de DLL, el
    # dict queda vacío y el estado no cambia (instalaciones anteriores
    # a la 1.6.7 no las registraban).
    tamper_dlls = {}
    for clave, entrada in entries.items():
        if clave.startswith(('whisper-dll:', 'whisper-exe:')):
            rel = clave.split(':', 1)[1]
            ruta_dll = Path(entrada['path']) if isinstance(entrada, dict) else None
            tamper_dlls[rel] = _estado_contra_registro(
                ruta_dll, clave, entries, registry_trusted)
    sha256_verified = (integrity_model == 'verified'
                       and tamper_binary != 'mismatch'
                       and all(estado != 'mismatch'
                               for estado in tamper_dlls.values()))
    if integrity_model == 'mismatch':
        integrity_note = ('El modelo de voz instalado no coincide con el '
                          'SHA-256 publicado por HuggingFace: reinstala el '
                          'modelo de voz.')
    elif tamper_model == 'mismatch' or tamper_binary == 'mismatch':
        cambiado = ('el modelo' if tamper_model == 'mismatch'
                    else 'el motor de voz')
        integrity_note = (f'El {cambiado} cambió desde su instalación '
                          '(su SHA-256 ya no coincide con el registro de '
                          'instalación): reinstálalo.')
    elif any(estado == 'mismatch' for estado in tamper_dlls.values()):
        integrity_note = ('Una librería del motor de voz (DLL) cambió '
                          'desde su instalación (su SHA-256 ya no coincide '
                          'con el registro de instalación): reinstala el '
                          'motor de voz.')
    elif any(estado == 'missing' for estado in tamper_dlls.values()):
        integrity_note = ('Falta una librería del motor de voz (DLL): '
                          'reinstala el motor de voz para recuperar la '
                          'entrada de voz.')
    elif not registry_trusted:
        integrity_note = ('El registro de instalación no es confiable '
                          '(alterado o corrupto): reinstala el modelo y el '
                          'motor de voz para restablecer la comprobación '
                          'de cambios.')
    elif integrity_model == 'verified':
        integrity_note = ('Modelo verificado contra el SHA-256 publicado '
                          'por HuggingFace. El motor no tiene hash '
                          'publicado: solo se comprueba que no haya '
                          'cambiado desde su instalación.')
    elif not installed or binary is None:
        integrity_note = ('Falta un componente de la entrada de voz: '
                          'instálalo para poder verificar su integridad.')
    else:
        integrity_note = ('Modelo instalado sin verificar contra el origen: '
                          'su hash se compara al instalarlo y los cambios '
                          'posteriores se detectan con el registro de '
                          'instalación.')
    return {
        'id': model_id,
        # [1.7.40] Estado por modelo para la página Modelos: cada fila
        # sabe si ESTE modelo está instalado, no solo tiny.
        'models': {
            mid: {'installed': bool(
                (VOICE_DIR / e['file']).is_file()
                and (VOICE_DIR / e['file']).stat().st_size >= e['min_bytes'])}
            for mid, e in VOICE_MODELS.items()},
        'installed_model': installed_voice_model_id(),
        'label': entry['label'],
        'installed': installed,
        'binary_installed': binary is not None,
        'ready': bool(installed and binary is not None
                      and all(estado != 'missing'
                              for estado in tamper_dlls.values())),
        'binary_path': str(binary) if binary else '',
        'path': str(model_file),
        'size_gb': size_gb,
        'expected_gb': entry['size_gb'],
        'sha256_verified': sha256_verified,
        'integrity_model': integrity_model,
        'integrity_binary': integrity_binary,
        'tamper_model': tamper_model,
        'tamper_binary': tamper_binary,
        'tamper_dlls': tamper_dlls,
        'registry_trusted': registry_trusted,
        'integrity_note': integrity_note,
    }


def _find_whisper_assets():
    """Busca el paquete CPU de whisper.cpp para Windows en los releases de
    GitHub. Mismo patrón que `Installer._find_assets` en downloader: se
    recorren las releases y se toma el primer `whisper-bin-x64.zip`.

    Ojo: las releases estables con tag `v1.9.x` no publican binarios (0
    assets); los binarios van en las builds `bNNNN`. Por eso no se filtra
    por tag estable: se toma el primer asset con ese nombre en cualquier
    release visible. El zip CUDA (~700 MB) no se toca: para tiny/base la
    CPU sobra."""
    last_error = None
    releases = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            # [1.6.8] `stream=True` con cierre garantizado (`with`): sin
            # él, `requests` descargaba el cuerpo entero al hacer el
            # `get` y `leer_json` ya no podía frenar una respuesta
            # gigante por trozos. Mismo patrón que `Installer._download`
            # en `services/downloader.py`.
            with requests.get(WHISPER_GITHUB_RELEASES, timeout=25,
                              headers=HEADERS, stream=True) as response:
                response.raise_for_status()
                # [1.6.7 fusión, A-11] Antes `response.json()` leía el cuerpo
                # entero sin tope: ahora `leer_json` (tope duro por bloques +
                # forma de lista), mismo patrón que `Installer._find_assets`.
                releases = leer_json(response, 'GitHub', esperado=list)
            break
        except (requests.RequestException, RespuestaExternaError) as exc:
            last_error = exc
            if attempt < MAX_RETRIES:
                time.sleep(BACKOFF_BASE * (2 ** (attempt - 1)))
                continue
    if releases is None:
        raise RuntimeError(_http_message(last_error) if last_error else
                           'No se pudo consultar la API de GitHub.')
    for release in releases:
        for asset in release.get('assets', []):
            if asset.get('name') == WHISPER_ASSET_NAME:
                return [asset]
    raise RuntimeError('GitHub no publicó un paquete de whisper.cpp compatible.')


def _sha256_file(path):
    """SHA-256 de un archivo, leyendo por bloques (el zip pesa ~9 MB)."""
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _verify_whisper_zip(archive, asset):
    """Comprueba origen, tamaño y (si la API lo publicó) SHA-256 del zip de
    whisper.cpp antes de extraer nada de él. Devuelve (sha256, verificado):
    `verificado` es False solo cuando GitHub no publicó `digest` y la
    comprobación quedó en origen + tamaño."""
    url = asset.get('browser_download_url', '')
    if not WHISPER_ZIP_URL_RE.match(url):
        raise RuntimeError('El enlace del motor de voz no es el oficial de '
                           'ggml-org/whisper.cpp. No se descarga nada de otro origen.')
    archive = Path(archive)
    size = archive.stat().st_size
    expected_size = asset.get('size')
    if isinstance(expected_size, int) and expected_size > 0:
        if size != expected_size:
            raise RuntimeError(f'El paquete de whisper.cpp ocupa {size} bytes '
                               f'y GitHub publicó {expected_size}: la descarga llegó '
                               'incompleta o manipulada. Inténtalo de nuevo.')
    elif not WHISPER_ZIP_MIN_BYTES <= size <= WHISPER_ZIP_MAX_BYTES:
        raise RuntimeError(f'El paquete de whisper.cpp ocupa {size} bytes (se esperaban '
                           f'entre {WHISPER_ZIP_MIN_BYTES // 1_000_000} y '
                           f'{WHISPER_ZIP_MAX_BYTES // 1_000_000} MB): la descarga llegó '
                           'incompleta o el enlace devolvió otra cosa.')
    checksum = _sha256_file(archive)
    digest = asset.get('digest') or ''
    if digest.startswith('sha256:'):
        expected = digest.split(':', 1)[1]
        if checksum.lower() != expected.lower():
            raise RuntimeError('La verificación de integridad falló: el paquete de '
                               'whisper.cpp no coincide con el SHA-256 publicado por '
                               'GitHub. Se ha descartado por seguridad.')
        return checksum, True
    return checksum, False


class RollbackParcialError(RuntimeError):
    """El reemplazo falló Y el rollback no pudo restaurar el estado
    anterior de forma verificada (instalación parcialmente revertida):
    al menos un archivo no volvió a su versión anterior (o no se pudo
    comprobar que volvió). Los respaldos que sigan existiendo se
    conservan en el destino con su nombre único (`*.bak-*`) para
    recuperarlos a mano; nunca se borran cuando el rollback no se pudo
    confirmar."""


def _atomic_replace_files(staged):
    """Sustituye varios archivos a la vez (`{origen_temporal: destino}`),
    todos ya validados. Si un renombrado falla a mitad, se restauran las
    versiones anteriores y no queda una mezcla de viejos y nuevos. Los
    respaldos se borran solo cuando todo el conjunto quedó instalado.

    Mismo patrón que `_atomic_replace_files` en `services/piper_tts.py`
    (no se importa desde allí: Piper importa de este módulo y el ciclo
    lo impediría), con una diferencia: los respaldos usan nombres únicos
    (`mkstemp`) en vez de un `.bak` fijo, para que dos instalaciones
    simultáneas no se pisen el respaldo. [1.6.6 agente A]

    [1.6.7 agente 2, A-06] El rollback es VERIFICADO, no supuesto: de
    cada respaldo se capturan tamaño y SHA-256 ANTES de restaurarlo y
    después se comprueba que el archivo restaurado existe y coincide
    con ambos; los archivos nuevos sin versión anterior se comprueba
    que ya no existen. Si alguna restauración no se puede verificar,
    se lanza `RollbackParcialError` (encadenado al error original) con
    los archivos afectados, y los respaldos que sigan existiendo se
    conservan: nunca se borra un respaldo cuando el rollback no se
    pudo confirmar. Si el rollback sí se verifica, se relanza el error
    original, como antes."""
    staged = {Path(src): Path(dst) for src, dst in staged.items()}
    backups = {}
    created = []
    try:
        for final in staged.values():
            if final.is_file():
                fd, bak_nombre = tempfile.mkstemp(
                    prefix=final.name + '.bak-', dir=str(final.parent))
                os.close(fd)
                backup = Path(bak_nombre)
                try:
                    os.replace(final, backup)
                except Exception:
                    # El respaldo quedó vacío (nada se movió a él): no
                    # debe quedar basura en el destino.
                    backup.unlink(missing_ok=True)
                    raise
                backups[final] = backup
            else:
                created.append(final)
        for src, final in staged.items():
            final.parent.mkdir(parents=True, exist_ok=True)
            os.replace(src, final)
    except Exception as exc:
        fallos = []
        for final, backup in backups.items():
            # El hash y el tamaño del respaldo se capturan ANTES de
            # moverlo: después del `os.replace` el respaldo ya no
            # existe y no habría contra qué comparar el restaurado.
            esperado_sha = None
            esperado_size = None
            try:
                if backup.is_file():
                    esperado_sha = _sha256_file(backup)
                    esperado_size = backup.stat().st_size
            except OSError:
                esperado_sha = None
                esperado_size = None
            restaurado = False
            try:
                if final.is_file():
                    final.unlink()
                if backup.is_file():
                    os.replace(backup, final)
                    restaurado = True
            except OSError:
                pass
            # Verificar la restauración: el archivo tiene que existir y
            # coincidir con el respaldo en tamaño y SHA-256. Si el
            # respaldo ya no existe (el reemplazo lo movió) pero el
            # restaurado no coincide, no hay nada que conservar: el
            # error lo dice explícitamente.
            verificado = False
            if restaurado and final.is_file() and esperado_sha is not None:
                try:
                    verificado = (
                        final.stat().st_size == esperado_size
                        and _sha256_file(final) == esperado_sha)
                except OSError:
                    verificado = False
            if not verificado:
                fallos.append(str(final))
                # El respaldo se conserva si sigue existiendo: en este
                # camino no se borra ningún `.bak-*`.
        for final in created:
            try:
                if final.is_file():
                    final.unlink()
            except OSError:
                pass
            if final.exists():
                fallos.append(str(final))
        if fallos:
            raise RollbackParcialError(
                'La instalación falló y no se pudo revertir por completo '
                '(instalación parcialmente revertida): no se pudo '
                'restaurar o verificar el estado anterior de: '
                + ', '.join(fallos) + '. Los respaldos que sigan '
                'existiendo se conservaron con su nombre único '
                '(`*.bak-*`) para recuperarlos a mano; reinstala el '
                'motor de voz para dejarlo en un estado conocido.') from exc
        raise
    for backup in backups.values():
        try:
            backup.unlink()
        except OSError:
            pass


def install_voice_binary(installer=None, progress=None):
    """Descarga el binario whisper.cpp (~9 MB) y lo deja en la carpeta del
    runtime, junto a llama-server.exe. Reutiliza `Installer` (reanudación,
    reintentos y extracción segura) igual que el motor principal. Antes de
    extraer, verifica el origen exacto, el tamaño publicado por GitHub y,
    si la API trae el `digest` del asset, su SHA-256 (ver la nota sobre
    `WHISPER_ZIP_*` arriba).

    [1.6.6 agente A] Instalación transaccional (igual que Piper): el exe
    y su sidecar `.sha256` se preparan en un staging hermano del destino
    (mismo volumen) y solo se mueven cuando todo está listo; si el
    reemplazo falla a mitad, la versión anterior se restaura y no queda
    una mezcla de viejo y nuevo. El registro de integridad solo se toca
    tras un reemplazo exitoso: un instalador fallido no registra un exe
    que no quedó instalado.

    [1.6.7 agente 2, A-05] Se instala TODO el contenido del ZIP
    (exe + DLL + resto de archivos, con sus rutas relativas), no solo
    el exe: las builds actuales de whisper.cpp para Windows cargan DLL
    dinámicas desde el directorio del ejecutable. Las DLL y los demás
    ejecutables del paquete se registran también en el registro de
    integridad (`whisper-dll:<ruta>` / `whisper-exe:<ruta>`)."""
    installer = installer or Installer(progress=progress or (lambda *_: None))
    selected = _find_whisper_assets()
    asset = selected[0]
    digest = asset.get('digest') or ''
    expected_sha256 = digest.split(':', 1)[1] if digest.startswith('sha256:') else None
    with tempfile.TemporaryDirectory() as td:
        stage = Path(td) / 'stage'
        stage.mkdir()
        archive = installer._download(asset['browser_download_url'],
                                      Path(td) / 'whisper.zip', 'Motor de voz',
                                      expected_sha256=expected_sha256)
        checksum, verified = _verify_whisper_zip(archive, asset)
        installer._safe_extract(archive, stage)
        # [1.6.7 agente 2, A-05] El ZIP trae más que el exe: las builds
        # actuales de whisper.cpp para Windows usan DLL dinámicas (y
        # otros ejecutables) que tienen que estar junto a él. Antes
        # solo se copiaba el exe y el resto se descartaba con el
        # temporal. Ahora se instala TODO lo extraído, conservando las
        # rutas relativas del ZIP (el exe carga sus DLL desde su propio
        # directorio, así que la disposición del paquete manda).
        archivos = sorted(p for p in stage.rglob('*') if p.is_file())
        exe = None
        for name in WHISPER_BIN_NAMES:
            exe = next((p for p in archivos if p.name == name), None)
            if exe is not None:
                break
        if exe is None:
            raise RuntimeError(
                'El paquete descargado no contiene whisper-cli.exe.')
        USER_RUNTIME.mkdir(parents=True, exist_ok=True)
        stage_dir = Path(tempfile.mkdtemp(prefix='whisper-stage-',
                                          dir=str(USER_RUNTIME)))
        try:
            staged = {}
            for archivo in archivos:
                rel = archivo.relative_to(stage)
                destino_stage = stage_dir / rel
                destino_stage.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(archivo, destino_stage)
                staged[destino_stage] = USER_RUNTIME / rel
            # Trazabilidad: el SHA-256 real del zip queda junto al
            # binario, con si se verificó contra lo publicado por GitHub.
            # Se escribe en staging —no después en el destino— para
            # que entre en la misma operación transaccional que el exe.
            exe_rel = exe.relative_to(stage)
            staged_exe = stage_dir / exe_rel
            staged_sha = staged_exe.with_name(exe_rel.name + '.sha256')
            staged_sha.write_text(
                f'{checksum}  whisper-bin-x64.zip '
                f'({"verificado contra GitHub" if verified else "sin digest publicado: solo origen y tamaño"})\n',
                encoding='utf-8')
            staged[staged_sha] = (
                (USER_RUNTIME / exe_rel).with_name(exe_rel.name + '.sha256'))
            _atomic_replace_files(staged)
            target = USER_RUNTIME / exe_rel
            # [1.6.5 agente D] El sidecar guarda el hash del ZIP, no el
            # del exe instalado: el registro guarda el hash del exe
            # mismo, para detectar si cambia tras instalarse.
            registrar_instalacion('whisper-engine', target)
            # [1.6.7 agente 2, A-05] Las DLL (y otros ejecutables del
            # paquete) también se registran, para detectar si cambian
            # tras instalarse: sin registro, un `whisper.dll`
            # modificado seguiría diciendo 'unverified' igual que uno
            # intacto. La clave lleva la ruta relativa dentro del
            # paquete, para distinguir dos DLL con el mismo nombre en
            # carpetas distintas.
            for archivo in archivos:
                if archivo == exe:
                    continue
                sufijo = archivo.suffix.lower()
                if sufijo == '.dll':
                    clave = f'whisper-dll:{archivo.relative_to(stage).as_posix()}'
                elif sufijo == '.exe':
                    clave = f'whisper-exe:{archivo.relative_to(stage).as_posix()}'
                else:
                    continue
                registrar_instalacion(
                    clave, USER_RUNTIME / archivo.relative_to(stage))
            return target
        finally:
            shutil.rmtree(stage_dir, ignore_errors=True)
    raise RuntimeError('El paquete descargado no contiene whisper-cli.exe.')


def install_voice_model(model_id=DEFAULT_VOICE_MODEL, installer=None, progress=None):
    """Descarga el modelo de voz desde HuggingFace con `Installer._download`
    (reanudación, reintentos y verificación SHA-256 cuando el catálogo
    declare el hash). Al final se comprueba el tamaño mínimo."""
    entry = VOICE_MODELS.get(model_id)
    if not entry:
        raise ValueError('Modelo de voz no válido.')
    installer = installer or Installer(progress=progress or (lambda *_: None))
    repo = _clean_repo_id(entry['repo'])
    url = HUGGINGFACE_RESOLVE.format(repo=repo, name=entry['file'])
    target = installer._download(url, VOICE_DIR / entry['file'], entry['label'],
                                 expected_sha256=entry['sha256'])
    # El tamaño se guarda ANTES de borrar: `stat()` sobre un archivo ya
    # borrado lanza FileNotFoundError y enmascararía el error real (antes
    # el mensaje intentaba leer el tamaño después del `unlink`).
    size = target.stat().st_size
    if size < entry['min_bytes']:
        target.unlink(missing_ok=True)
        raise RuntimeError(f'{entry["file"]} ocupa solo {size} bytes: '
                           'la descarga llegó incompleta. Inténtalo de nuevo.')
    # [1.6.5 agente D] La descarga ya verificó el hash publicado; el
    # registro guarda el hash del archivo instalado para detectar cambios
    # posteriores (ver el encabezado del registro arriba).
    registrar_instalacion(f'whisper-model-{model_id}', target)
    return target


# ------------------------------------------------------------------ transcripción
_TIMESTAMP_RE = re.compile(r'^\s*\[[0-9:.]+\s*-->\s*[0-9:.]+\]\s*')


def _parse_transcript(stdout):
    """Limpia la salida de whisper-cli: con `-nt` no debería haber marcas de
    tiempo, pero si aparecen se quitan para que al compositor llegue solo el
    texto dictado."""
    lines = []
    for raw in str(stdout or '').splitlines():
        line = _TIMESTAMP_RE.sub('', raw).strip()
        if line:
            lines.append(line)
    return ' '.join(lines).strip()


def transcribe(wav_path, model_id=None, language='es',
               timeout=300, _runner=None):
    """Transcribe un WAV (16 kHz, mono) con whisper.cpp en local.

    Devuelve el texto reconocido, sin marcas de tiempo. `_runner` solo
    existe para las pruebas (inyecta un `subprocess.run` mockeado): en uso
    real siempre es `subprocess.run`."""
    wav_path = Path(wav_path)
    if not wav_path.is_file():
        raise VoiceInputError('No hay audio que transcribir.')
    if model_id is None:
        model_id = installed_voice_model_id() or DEFAULT_VOICE_MODEL
    entry = VOICE_MODELS.get(model_id)
    if not entry:
        raise ValueError('Modelo de voz no válido.')
    model_file = voice_model_path(model_id)
    if not model_file.is_file() or model_file.stat().st_size < entry['min_bytes']:
        raise VoiceModelNotInstalled(
            'El modelo de voz no está instalado o está incompleto.\n\n' + INSTALL_HELP_VOICE)
    binary = voice_binary_path()
    if binary is None:
        raise VoiceModelNotInstalled(
            'Falta el motor de voz (whisper.cpp).\n\n' + INSTALL_HELP_VOICE)
    runner = _runner or proceso.run
    try:
        result = runner(
            [str(binary), '-m', str(model_file), '-l', language,
             '-f', str(wav_path), '-nt'],
            shell=False, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError('La transcripción tardó demasiado y se canceló.')
    except OSError as exc:
        raise RuntimeError('No se pudo ejecutar whisper.cpp: ' + str(exc))
    if result.returncode:
        detail = (getattr(result, 'stderr', '') or '')[-300:].strip()
        raise RuntimeError('whisper.cpp falló al transcribir.' +
                           (f' {detail}' if detail else ''))
    text = _parse_transcript(getattr(result, 'stdout', ''))
    if not text:
        raise RuntimeError('No se reconoció ninguna palabra en la grabación. '
                           'Prueba a hablar más cerca del micrófono.')
    return text


# --------------------------------------------------------------------- grabación
def _qt_multimedia():
    """Importa QtMultimedia de forma perezosa: las imágenes y el chat no lo
    necesitan, y sin esta pereza importar `services.voice` en un equipo sin
    QtMultimedia rompería toda la app. La voz es opcional."""
    try:
        from PySide6 import QtMultimedia as qt
        return qt
    except ImportError as exc:
        raise VoiceInputError(
            'QtMultimedia no está disponible en esta instalación. '
            'Reinstala MATEO para recuperar la entrada de voz.') from exc


def _write_wav(path, chunks, sample_rate=SAMPLE_RATE):
    """Escribe los trozos PCM (16 bits, mono) como WAV. El nombre no lleva
    nada del usuario: es siempre el mismo archivo temporal."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        for chunk in chunks:
            handle.writeframes(chunk)
    return path


# [1.6.9] Espera máxima por la confirmación de destrucción de la fuente
# en `VoiceRecorder.close()`: la destrucción por soltar la referencia es
# síncrona, así que el evento `destroyed` ya está marcado al esperar; el
# plazo solo cubre una entrega asíncrona. Si no se confirma en ese
# tiempo, el cierre se da por NO confirmado (fail-closed).
_CIERRE_MIC_CONFIRMACION_TIMEOUT_S = 0.5


def _preparar_cierre_fuente(source, io, on_ready_read, destruido):
    """Prepara la confirmación del cierre de una fuente y desconecta
    `readyRead`. Devuelve (hay_senal, hilo_distinto).

    `hay_senal` es True si la fuente expone la señal `destroyed` y se
    pudo conectar a ella (el evento `destruido` se marca cuando el
    objeto C++ muere). `hilo_distinto` es True si el cierre corre en
    un hilo distinto al propietario de la fuente (por
    `QObject.thread()`): desde otro hilo la destrucción por soltar la
    referencia no funciona (verificado con Qt real). [1.6.10]
    `close()` ya corre en el hilo propietario gracias al marshalling,
    así que esto queda como red de seguridad para el fallback sin hilo
    propietario (sin aplicación Qt viva).

    Todo lo ligado a la fuente (`destroyed`, su `connect`, `thread()`,
    `readyRead`, su `disconnect`) se toca SOLO aquí: esos objetos son
    métodos ligados o SignalInstances que RETIENEN la fuente, y si
    quedaran vivos como locales en `close()` la destrucción por soltar
    la referencia no ocurriría nunca —la fuente seguiría referenciada
    por el propio cierre—. Al volver de esta función esas referencias
    mueren con sus locales y `close()` puede soltar la última
    referencia de verdad. (Es un fallo real que los tests de Qt
    cazaron: la primera versión conectaba la señal en `close()` y la
    fuente no se destruía jamás.)"""
    hay_senal = False
    try:
        senal = getattr(source, 'destroyed', None)
        conectar = getattr(senal, 'connect', None)
        if callable(conectar):
            conectar(lambda *args: destruido.set())
            hay_senal = True
    except Exception:
        hay_senal = False
    try:
        if io is not None:
            ready = getattr(io, 'readyRead', None)
            disconnect = getattr(ready, 'disconnect', None)
            if callable(disconnect):
                disconnect(on_ready_read)
    except Exception:
        pass  # la desconexión es best-effort: la fuente se suelta igual
    hilo_distinto = False
    try:
        hilo = getattr(source, 'thread', None)
        if callable(hilo):
            hilo_fuente = hilo()
            if hilo_fuente is not None:
                from PySide6.QtCore import QThread
                hilo_distinto = (
                    hilo_fuente is not QThread.currentThread())
    except Exception:
        hilo_distinto = False
    return hay_senal, hilo_distinto


# [1.6.10 H-01] Hilo propietario del QAudioSource.
#
# El hallazgo: la fuente se creaba en un hilo `work` de
# `_run_with_timeout` (que ya terminó cuando se cierra) y `close()`
# corría en el hilo del ciclo, así que la destrucción por soltar la
# referencia no se podía confirmar jamás (`hilo_distinto` en
# `_preparar_cierre_fuente`). El arreglo es darle al grabador su
# propio hilo Qt con bucle de eventos y ordenar TODA la vida de la
# fuente a ese hilo (crear, parar, destruir) con un ejecutor por
# señal/slot. Verificado con Qt real en esta VM
# (`/tmp/exp_qt_1610.py`): la señal llega al hilo propietario y la
# función corre en él; soltar la última referencia AHÍ destruye el
# C++ y la señal `destroyed` lo confirma; soltarla desde otro hilo
# NO lo destruye (E3); `deleteLater()` entregado por el bucle también
# destruye (E4), pero no hace falta: el borrado por referencia dentro
# del hilo propietario es síncrono. Sin `QCoreApplication` no hay
# bucle de eventos que entregar (`QEventLoop: Cannot be used without
# QCoreApplication`) y `QMetaObject.invokeMethod` con un callable
# Python no funciona (`Q_ARG(object, ...)` no tiene QMetaType, E6):
# por eso el marshalling es una señal `Signal(object, object)` y el
# fallback sin aplicación Qt es la ejecución directa de antes.
try:
    from PySide6.QtCore import (
        QCoreApplication, QObject, QThread, Signal, Slot)
except ImportError:  # sin Qt no hay hilo propietario: ejecución directa
    QCoreApplication = QObject = QThread = Signal = Slot = None

# Tope del ejecutor para `start()`/`stop()`: por encima de los
# timeouts del controlador (`mic_timeout` 10 s, `stop_timeout` 5 s),
# para que el mensaje que manda sea el del controlador y este tope
# solo salte si el bucle propietario se atasca de verdad. El
# controlador ya abandona el hilo `work` a su plazo; el hilo
# abandonado es daemon y termina solo cuando el ejecutor responde o
# vence este tope.
_EJECUTOR_TIMEOUT_S = 15.0
# Tope del ejecutor para `close()`: cubre parar la fuente + la espera
# de confirmación (`_CIERRE_MIC_CONFIRMACION_TIMEOUT_S`) + parar el
# hilo, con margen. Es el tope que acota el peor caso del cierre
# defensivo cuando el bucle está atascado en un `start()`/`stop()`
# colgado: antes de 1.6.10 ese camino no tenía tope.
_CIERRE_EJECUTOR_TIMEOUT_S = 3.0
_HILO_PROPIETARIO_ESPERA_PARADA_S = 2.0

if QObject is not None:
    class _EjecutorHiloPropietario(QObject):
        """Ejecuta callables en el hilo propietario del micrófono.

        Una señal `solicitar` con conexión automática: emitida desde
        otro hilo llega en cola al bucle del propietario; emitida
        desde el propio hilo corre directa (sin bloqueo). El llamador
        espera con un `threading.Event` y recibe el resultado o la
        excepción. No se usa `QMetaObject.invokeMethod` con el
        callable: PySide6 no acepta `Q_ARG(object, callable)`."""

        solicitar = Signal(object, object)

        def __init__(self):
            super().__init__()
            self.solicitar.connect(self._ejecutar)

        @Slot(object, object)
        def _ejecutar(self, funcion, caja):
            try:
                caja['resultado'] = funcion()
            except Exception as exc:  # noqa: BLE001 - se devuelve al llamador
                caja['error'] = exc
            finally:
                caja['listo'].set()

        def ejecutar(self, funcion, timeout):
            caja = {'listo': threading.Event()}
            self.solicitar.emit(funcion, caja)
            if not caja['listo'].wait(timeout=timeout):
                raise TimeoutError(
                    'El hilo propietario del micrófono no respondió en '
                    f'{timeout:g} s.')
            if 'error' in caja:
                raise caja['error']
            return caja.get('resultado')

    class _HiloPropietario(QThread):
        """Hilo Qt con bucle de eventos: el propietario del QAudioSource."""

        def __init__(self):
            super().__init__()
            self._ident_python = None

        def run(self):
            self._ident_python = threading.get_ident()
            self.exec()
else:
    _EjecutorHiloPropietario = None
    _HiloPropietario = None


class _HiloPropietarioAudio:
    """Un hilo Qt con bucle + su ejecutor. Vive lo que vive un
    grabador: se crea en el primer `start()` y se para cuando el
    grabador se suelta (`__del__`), NO en `close()`: parar el hilo en
    `close()` dejaba varado el `stop()` que el `finally` del hilo
    `work` aún tenía en camino (el bucle moría con la llamada en la
    cola y el ejecutor esperaba su tope entero). Mientras haya una
    operación en vuelo, el grabador sigue vivo por el propio método
    ligado que lleva la llamada, así que en `__del__` ya no puede
    quedar ninguna en camino.

    LÍMITE HONESTO: el bucle confirma que el `QAudioSource` quedó
    destruido (señal `destroyed`), que es lo que libera el
    dispositivo en Qt; la liberación del dispositivo físico por el
    driver en Windows real no se ha comprobado sin micrófono real."""

    def __init__(self):
        self._hilo = _HiloPropietario()
        self._ejecutor = _EjecutorHiloPropietario()
        self._ejecutor.moveToThread(self._hilo)
        # Un QThread en marcha no debe borrarse nunca: borrarlo desde
        # otro hilo mientras corre cuelga la app (verificado: un
        # `close()` que soltaba la referencia con el bucle atascado
        # tumbaba el proceso con SIGABRT). El registro retiene el
        # soporte hasta que el hilo termina, aunque el grabador se
        # suelte antes; la conexión solo retiene una referencia débil,
        # así que no hay ciclo que lo retenga para siempre.
        ref = weakref.ref(self)
        self._hilo.finished.connect(
            lambda *a: _HILOS_PROPIETARIOS_VIVOS.discard(ref()))
        _HILOS_PROPIETARIOS_VIVOS.add(self)
        self._hilo.start()

    def ejecutar(self, funcion, timeout):
        return self._ejecutor.ejecutar(funcion, timeout)

    def parar(self):
        """Pide al bucle que termine y espera, con tope. Devuelve True
        solo si el hilo terminó de verdad: quien llama solo olvida la
        referencia si terminó (ver `_HILOS_PROPIETARIOS_VIVOS`). Desde
        el propio hilo propietario solo se pide el fin (esperar se
        bloquearía a sí mismo) y se devuelve False. Nunca lanza."""
        hilo = self._hilo
        try:
            if threading.get_ident() == hilo._ident_python:
                hilo.quit()
                return False
            hilo.quit()
            return bool(hilo.wait(
                int(_HILO_PROPIETARIO_ESPERA_PARADA_S * 1000)))
        except Exception:
            return False


# Hilos propietarios en curso (ver `_HiloPropietarioAudio.__init__`).
_HILOS_PROPIETARIOS_VIVOS = set()


class VoiceRecorder:
    """Graba del micrófono con QAudioSource y guarda un WAV a 16 kHz mono,
    que es lo que pide whisper.cpp.

    Ciclo de vida: `start()` abre el dispositivo, `stop(path)` para la
    grabación y escribe el WAV, `close()` libera el dispositivo de
    forma explícita y verificable (devuelve True solo si quedó
    cerrado de verdad). Antes no había `close()`: el dispositivo se
    soltaba solo cuando el recolector destruía el grabador, sin que
    nadie pudiera confirmar que el micrófono se había cerrado.

    Afinidad de hilos [1.6.10, H-01]: el `QAudioSource` vive en su
    propio hilo Qt con bucle de eventos (`_HiloPropietarioAudio`,
    creado en el primer `start()`), y `start()`/`stop()`/`close()`
    se ordenan a ese hilo con un ejecutor por señal/slot: da igual
    desde qué hilo los llame el ciclo de voz (o el dictado), la
    fuente se crea y se destruye siempre en su hilo propietario, y
    `close()` CONFIRMA la destrucción con la señal `destroyed` del
    objeto (ver `close()`). El timeout que protege contra un
    micrófono colgado sigue donde estaba: en el controlador
    (`_run_with_timeout`), que abandona el hilo `work`; el ejecutor
    tiene su propio tope como red de seguridad. Sin aplicación Qt
    viva no hay bucle que entregar y no se crea el hilo: se ejecuta
    directo en el hilo que llama, como antes de 1.6.10, con el
    límite ya conocido (el cierre entre hilos no se confirma)."""

    def __init__(self, qt=None, on_chunk=None):
        self._qt = qt or _qt_multimedia()
        inputs = self._qt.QMediaDevices.audioInputs()
        if not inputs:
            raise VoiceInputError(
                'No se encontró ningún micrófono en este equipo. Conecta uno '
                'y vuelve a intentarlo.')
        self._source = None
        self._io = None
        self._chunks = []
        self._recording = False
        # Hilo propietario del QAudioSource [1.6.10]: None hasta el
        # primer `start()` (o siempre, si no hay Qt que lo sostenga).
        self._hilo_propietario = None
        # Un cierre que no se confirmó no se blanquea: si un `close()`
        # devuelve False, los siguientes también (ver
        # `_close_en_propietario`).
        self._cierre_sin_confirmar = False
        # Dos `close()` concurrentes (el doble `cancel()` defensivo)
        # no pueden pisarse: el segundo espera a que el primero
        # termine y lee el estado ya resuelto (fuente soltada y marca
        # puesta), o devolvería True en la ventana entre soltar la
        # fuente y marcar que no se confirmó.
        self._cierre_lock = threading.Lock()
        # [1.6.0 voz] Opcional: a quién avisar con cada trozo de audio que
        # llega. La conversación por voz lo usa para detectar cuándo el
        # usuario deja de hablar y cerrar el turno sin esperar el máximo;
        # el dictado no lo pasa y sigue igual que siempre.
        self._on_chunk = on_chunk

    def __del__(self):
        """Best-effort: al soltarse el grabador se para su hilo
        propietario. Es el ÚNICO sitio que lo para (ver
        `_HiloPropietarioAudio`): mientras haya una operación en vuelo
        el grabador sigue vivo por el método ligado que lleva la
        llamada, así que aquí ya no queda ninguna en camino. Si el
        bucle está atascado, el registro
        `_HILOS_PROPIETARIOS_VIVOS` retiene el soporte hasta que
        termine. Nunca lanza."""
        try:
            self._parar_hilo_propietario()
        except Exception:
            pass

    def _asegurar_hilo_propietario(self):
        """Crea el hilo propietario (perezoso, en el primer `start()`).
        Devuelve True si quedó disponible. False si no hay Qt o no hay
        aplicación Qt viva: entonces `start()`/`stop()`/`close()` se
        ejecutan directos en el hilo que llama, como antes de 1.6.10."""
        if self._hilo_propietario is not None:
            return True
        if _HiloPropietario is None:
            return False
        try:
            if QCoreApplication.instance() is None:
                return False
            self._hilo_propietario = _HiloPropietarioAudio()
        except Exception:
            _log.warning('No se pudo crear el hilo propietario del '
                         'micrófono; el cierre entre hilos no se podrá '
                         'confirmar.', exc_info=True)
            self._hilo_propietario = None
            return False
        return True

    def _ejecutar_en_propietario(self, funcion, timeout):
        """Ejecuta `funcion()` en el hilo propietario si existe; si no,
        la ejecuta aquí mismo (fallback sin Qt)."""
        hilo = self._hilo_propietario
        if hilo is None:
            return funcion()
        return hilo.ejecutar(funcion, timeout)

    def _parar_hilo_propietario(self):
        """Para el hilo propietario y lo olvida SOLO si terminó de
        verdad: si sigue en marcha (bucle atascado en un `start()`/
        `stop()` colgado), la referencia se conserva y el registro
        `_HILOS_PROPIETARIOS_VIVOS` retiene el soporte hasta que
        termine —soltarla sería borrar un QThread corriendo—. Se llama
        desde `__del__` (ver `_HiloPropietarioAudio`): en `close()` NO
        se para el hilo, porque el `finally` del hilo `work` aún puede
        tener un `stop()` en camino. Best-effort."""
        hilo = getattr(self, '_hilo_propietario', None)
        if hilo is None:
            return
        try:
            terminado = hilo.parar()
        except Exception:
            terminado = False
        if terminado:
            self._hilo_propietario = None
        else:
            _log.warning('El hilo propietario del micrófono no terminó '
                         'en %s s; se conserva hasta que termine.',
                         _HILO_PROPIETARIO_ESPERA_PARADA_S)

    def start(self):
        """Empieza a grabar. Lanza VoiceInputError si no hay micrófono
        utilizable o si el formato no se puede abrir."""
        if self._recording:
            return
        self._asegurar_hilo_propietario()
        self._ejecutar_en_propietario(self._start_en_propietario,
                                      _EJECUTOR_TIMEOUT_S)

    def _start_en_propietario(self):
        """Cuerpo de `start()`: corre en el hilo propietario, que es
        donde vive (y morirá) el `QAudioSource`."""
        fmt = self._qt.QAudioFormat()
        fmt.setSampleRate(SAMPLE_RATE)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(self._qt.QAudioFormat.Int16)
        device = self._qt.QMediaDevices.defaultAudioInput()
        # whisper.cpp solo acepta 16 kHz mono Int16. Sin esta comprobación,
        # un micrófono que no admita ese formato grababa en silencio y el
        # fallo salía después como "grabación vacía" o "no se reconoció
        # nada", sin decir por qué. Se pregunta ANTES de abrir el micrófono.
        if device is not None and not device.isFormatSupported(fmt):
            raise VoiceInputError(
                'El micrófono no admite audio a 16 kHz mono (16 bits), que es '
                'lo que pide la entrada de voz. Prueba con otro micrófono o '
                'revisa su configuración en Windows.')
        self._source = self._qt.QAudioSource(device, fmt)
        fallo = None
        try:
            self._io = self._source.start()
            if self._io is None:
                raise VoiceInputError('No se pudo abrir el micrófono.')
            self._io.readyRead.connect(self._on_ready_read)
        except Exception as exc:
            # Se guarda el error y se sale del `except` ANTES de
            # destruir: mientras se maneja la excepción, su traceback
            # retiene la fuente (el marco de `start()` la tiene en
            # `self`) y soltar la referencia no la destruiría nunca.
            fallo = exc
        if fallo is not None:
            # [1.6.11 H-01] La fuente ya está creada y `start()` falló
            # o devolvió None (sin IO válido): se destruye por el
            # camino explícito con confirmación
            # (`_close_en_propietario`, que ya corre en el hilo
            # propietario), no se deja colgada esperando a que alguien
            # llame a `close()`. Antes de destruir hay que romper el
            # vínculo del traceback con la fuente (`clear_frames`
            # vacía los locales de sus marcos pero conserva
            # archivo/línea/nombre para depurar): sin esto, un
            # `start()` en Python retiene la fuente en su marco y
            # `destroyed` no se emite jamás (verificado en
            # `/tmp/exp_1611_traceback2.py`, E3; sin `clear_frames`
            # la fuente sigue viva tras soltarla, E2). Si la
            # destrucción no se confirma, queda la marca
            # `_cierre_sin_confirmar` y el `close()` posterior
            # devuelve False, así que el gate del controlador se
            # activa igual. La excepción original se re-lanza intacta.
            if fallo.__traceback__ is not None:
                traceback.clear_frames(fallo.__traceback__)
            self._close_en_propietario()
            raise fallo
        self._chunks = []
        self._recording = True

    def _on_ready_read(self):
        if self._io is None:
            return
        data = bytes(self._io.readAll())
        if data:
            self._chunks.append(data)
            if self._on_chunk is not None:
                try:
                    self._on_chunk(data)
                except Exception:
                    pass  # el aviso no puede romper la grabación

    def stop(self, path):
        """Para la grabación y escribe el WAV. Devuelve la ruta. Si no llegó
        ningún audio, lanza VoiceInputError en vez de guardar un WAV vacío
        que whisper.cpp transcribiría como nada."""
        if not self._recording:
            raise VoiceInputError('No hay ninguna grabación en curso.')
        return self._ejecutar_en_propietario(
            lambda: self._stop_en_propietario(path), _EJECUTOR_TIMEOUT_S)

    def _stop_en_propietario(self, path):
        """Cuerpo de `stop()`: corre en el hilo propietario."""
        try:
            self._source.stop()
        finally:
            self._recording = False
        self._on_ready_read()  # vaciar lo que quedara en el buffer
        if not self._chunks or not any(self._chunks):
            raise VoiceInputError('La grabación está vacía: no llegó ningún '
                                  'audio del micrófono.')
        return _write_wav(path, self._chunks)

    def close(self):
        """Libera el dispositivo de audio de forma explícita y
        verificable [1.6.8, 1.6.9, 1.6.10].

        Para el flujo si seguía grabando, desconecta `readyRead` y
        destruye la fuente. Devuelve True solo si el micrófono quedó
        cerrado de verdad: si parar la fuente levanta una excepción, o
        si la destrucción de la fuente no se pudo confirmar, devuelve
        False (no se afirma que esté cerrado) aunque se suelten las
        referencias igualmente. Nunca lanza: si el hilo propietario no
        responde, devuelve False. Es idempotente: cerrar un grabador
        ya cerrado (o que nunca llegó a abrirse) devuelve True, pero
        un cierre que no se confirmó deja la marca y los siguientes
        `close()` también devuelven False (la idempotencia no blanquea
        un no-confirmado: el doble `cancel()` defensivo no puede
        abrir la sesión siguiente con un segundo `close()` trivial).
        Después de `close()`, `start()` puede volver a abrir el
        micrófono: cada `start()` crea una fuente nueva (el hilo
        propietario se reutiliza; se para al soltar el grabador).

        Cómo se confirma la destrucción [1.6.9]: la fuente se destruye
        soltando la última referencia —el envoltorio de shiboken borra
        el objeto C++ al quedarse sin referencias— y se comprueba con
        la señal `destroyed` del objeto, conectada a un evento antes de
        soltar. Si la señal se emite, el objeto C++ murió de verdad;
        si no se emite en `_CIERRE_MIC_CONFIRMACION_TIMEOUT_S`, algo
        retiene la fuente (por ejemplo, un padre C++ que la posee) y el
        cierre NO se confirma. Se fuerza un ciclo del recolector tras
        soltar las referencias, porque la conexión `readyRead` puede
        dejar un ciclo (grabador → fuente → io → método ligado →
        grabador) que el conteo de referencias no rompe solo. La
        conexión de la señal, la desconexión y la comprobación del hilo
        se hacen en `_preparar_cierre_fuente`, no aquí: esos objetos
        son métodos ligados y SignalInstances que retienen la fuente, y
        si quedaran vivos como locales de `close()` la destrucción por
        soltar la referencia no ocurriría nunca.

        Dónde corre el cierre [1.6.10, H-01]: TODO el cierre corre en
        el hilo propietario de la fuente (`_close_en_propietario`,
        ordenado por el ejecutor), así que la comprobación de
        `QObject.thread()` ya no salta en el flujo normal: la fuente
        se crea en el hilo propietario (en `start()`) y se destruye
        en ese mismo hilo, la confirme quien la confirme. Antes de
        1.6.10 la fuente se creaba en un hilo `work` de
        `_run_with_timeout` (ya terminado al cerrar) y `close()`
        corría en el hilo del ciclo, así que ese cierre no se
        confirmaba jamás y `_liberar_grabador()` solo lo registraba
        como advertencia. La comprobación `hilo_distinto` queda como
        red de seguridad para el fallback sin hilo propietario (sin
        aplicación Qt viva): ahí `close()` devuelve False sin esperar
        el plazo, como antes.

        Por qué NO se usa `deleteLater()` [1.6.9, verificado con Qt
        real en esta VM]: con un borrado diferido pendiente, soltar la
        referencia YA NO destruye el objeto (queda retenido por el
        borrado pendiente), así que el diseño anterior —`deleteLater()`
        + soltar la referencia— dejaba la fuente viva y el micrófono
        potencialmente abierto, aunque `close()` devolviera True.
        Con el bucle del hilo propietario, `deleteLater()` sí se
        entregaría (verificado en 1.6.10), pero no hace falta: el
        borrado por referencia dentro del hilo propietario es
        síncrono y la misma señal `destroyed` lo confirma.
        `QCoreApplication.processEvents()` tampoco entrega el borrado
        diferido; solo lo entrega un `QEventLoop` en ejecución en el
        hilo propietario. `shiboken6.isValid()` no sirve aquí como
        comprobación principal: para llamarlo hay que retener el
        envoltorio, y retenerlo impide justo la destrucción por soltar
        la referencia que se quiere comprobar.

        LÍMITE HONESTO: la señal confirma que el objeto `QAudioSource`
        quedó destruido, que es lo que libera el dispositivo en Qt; la
        liberación del dispositivo físico por el driver en Windows real
        no se ha comprobado sin micrófono real. Y con objetos que no
        exponen la señal `destroyed` (mocks en pruebas), no hay nada
        que observar y se mantiene la semántica anterior: True si parar
        no falló."""
        try:
            with self._cierre_lock:
                if self._source is None:
                    # Nada que destruir: no hace falta el hilo propietario
                    # (y si un cierre anterior no confirmó, la marca manda).
                    return not self._cierre_sin_confirmar
                if self._hilo_propietario is not None:
                    try:
                        return self._ejecutar_en_propietario(
                            self._close_en_propietario,
                            _CIERRE_EJECUTOR_TIMEOUT_S)
                    except Exception:
                        # El bucle no respondió: puede estar parándose por
                        # otro `close()` concurrente (el doble `cancel()`
                        # defensivo) que ya destruyó la fuente. Si mientras
                        # tanto la fuente ya se soltó y ningún cierre
                        # falló, el cierre quedó hecho; si no, no se
                        # confirma y se puede reintentar.
                        if (self._source is None
                                and not self._cierre_sin_confirmar):
                            return True
                        return False
                return self._close_en_propietario()
        except Exception:
            return False

    def _close_en_propietario(self):
        """Cuerpo de `close()`: corre en el hilo propietario (o en el
        hilo que llama, en el fallback sin hilo propietario)."""
        if self._source is None:
            self._recording = False
            # Un cierre anterior que no se confirmó no se blanquea con
            # un segundo `close()`: la idempotencia no puede afirmar
            # lo que el primer intento no confirmó. Sin este freno, el
            # doble `cancel()` de `_run_with_timeout` (al vencer el
            # plazo y en el `finally` del hilo) marcaría `closed` con
            # un segundo `close()` trivialmente True y la sesión
            # siguiente arrancaría con el micrófono quizá abierto.
            return not self._cierre_sin_confirmar
        ok = True
        try:
            # Se intenta parar aunque `_recording` ya sea False: `stop()`
            # puede haber fallado a medias (p. ej. grabación vacía, que
            # para el flujo antes de levantar el error) y la fuente
            # seguiría activa. Parar una fuente ya parada es inocuo.
            self._source.stop()
        except Exception:
            ok = False
        self._recording = False
        source = self._source
        destruido = threading.Event()
        hay_senal, hilo_distinto = _preparar_cierre_fuente(
            source, self._io, self._on_ready_read, destruido)
        # Soltar las referencias es lo que destruye el objeto C++ (ver
        # docstring: `deleteLater()` NO se llama: con un borrado
        # diferido pendiente la referencia ya no destruye nada). En
        # este punto ningún local retiene la fuente: `_preparar_cierre_fuente`
        # ya soltó los métodos ligados que la retenían.
        self._source = None
        self._io = None
        self._chunks = []
        del source
        gc.collect()
        if hilo_distinto:
            ok = False
        elif hay_senal and not destruido.wait(
                timeout=_CIERRE_MIC_CONFIRMACION_TIMEOUT_S):
            ok = False
        if not ok:
            self._cierre_sin_confirmar = True
        return ok
