"""Voz natural en español con Piper TTS local — [1.6.0 voz].

Por qué Piper y no seguir con SAPI5: la voz de Windows (pyttsx3/SAPI5,
`services/voice.py`) es robótica y en inglés neutro; Piper es un motor
neural VITS que corre en CPU, 100 % local y sin internet en uso, y suena
mucho más natural. Mateo habla español de México, así que la voz elegida
es mexicana, no peninsular.

Voz elegida: **es_MX-claude-high** (español de México, voz masculina,
calidad «high», la más natural del catálogo para es_MX).
  · Origen: https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/es/es_MX/claude/high/es_MX-claude-high.onnx
    (repo `rhasspy/piper-voices`, tag `v1.0.0`; el repo de voces vive solo
    en HuggingFace, no en GitHub).
  · Tamaño verificado por HEAD el 2026-12-03: `.onnx` 63.122.309 B
    (~60,2 MB) y su `.onnx.json` 4.963 B. Piper necesita AMBOS archivos:
    el `.onnx` es la red neuronal y el `.json` su configuración (fonemas,
    frecuencia de muestreo, idioma espeak).
  · Licencia de la voz: Apache-2.0. Piper (el motor) es MIT.
  · Alternativa mexicana descartada: es_MX-ald-medium (63.201.294 B,
    licencia CC0, calidad «medium»): misma descarga, menor calidad que
    «high». En es_ES la más conocida es es_ES-sharvard-medium / davefx,
    pero Mateo es de México y la voz mexicana es la que le suena natural.

SHA-256: NO se puede declarar un hash fijo verificado para la voz ni
para el binario, y el motivo está documentado, no oculto:
  · HuggingFace guarda estos archivos con almacenamiento xet y su API de
    árbol devuelve 401 sin autenticación (comprobado 2026-12-03); no hay
    ningún `.sha256` publicado en el repo `rhasspy/piper-voices` ni en su
    página. El hash real solo se conoce descargando el archivo, y esta
    tarea prohíbe descargar modelos.
  · El binario de Piper (`rhasspy/piper`, release 2023.11.14-2) tampoco
    publica digest: la API de GitHub devuelve `digest: null` en sus
    assets (comprobado 2026-12-03).
Por eso la instalación se presenta como **integridad no verificada**
(`piper_status()['integrity'] == 'unverified'`, `sha256_verified` False,
`integrity_engine` / `integrity_voices` por componente, [1.6.2 N-05]):
no se inventa ningún hash. El código SÍ soporta hashes fijados
(`PIPER_PINNED_SHA256` / `PIPER_VOICE_PINNED_SHA256`, vacíos hoy): si un
día el origen publica un digest, se fija ahí con su valor real y
`_verify_piper_zip` / `_check_piper_voice_file` lo comparan y descartan
el archivo si no coincide; hasta entonces la verificación es origen
exacto + tamaño exacto + estructura (el `.onnx.json` tiene que ser JSON
válido con `audio.sample_rate`), y el SHA-256 real descargado queda en
un `.sha256` junto al archivo para contrastarlo a mano.
[1.6.4 P5] `piper_status()` además compara el SHA-256 REAL de cada
archivo ya instalado con su hash fijado (`_integrity_of_file`): 'missing'
si el componente no está instalado, 'unverified' si está pero no hay hash
fijado, 'verified' si su hash real coincide y 'mismatch' si cambió tras
instalarse. Con los diccionarios vacíos hoy, un componente instalado sigue
diciendo 'unverified' y uno ausente 'missing'; el estado de un componente
nunca determina el del otro.
[1.6.5 agente D] Lo anterior solo cubre la verificación contra el
FABRICANTE (hash publicado). Con los diccionarios vacíos, un `piper.exe`
modificado tras instalarse seguía diciendo 'unverified', igual que uno
intacto, y los `.sha256` escritos al instalar nunca se volvían a leer. Por
eso `piper_status()` ahora ADEMÁS compara cada archivo con el registro de
instalación (`services/voice.py`: hash y tamaño guardados al instalar, en
`DATA/integrity/install-records.json`, con checksum propio y permisos
restringidos): `tamper_engine` / `tamper_voices` dicen 'verified' (sin
cambios desde la instalación), 'mismatch' (cambió), 'unverified' (sin
registro con el que comparar) o 'missing'. Los campos `integrity_*` y
`sha256_verified` SIGUEN siendo solo verificación contra el fabricante:
con los diccionarios vacíos siguen en 'unverified' / False aunque el
registro diga que nada cambió —un hash calculado localmente nunca se
presenta como verificación contra el fabricante— y el registro local no
es una firma: ver los límites honestos en `services/voice.py`.
Lo que SÍ se verifica en cada instalación, antes de usar nada (mismo
patrón que el zip de whisper.cpp en `services/voice.py`, que tampoco
tiene hash fijo):
  · Origen exacto: la URL tiene que coincidir con el patrón oficial
    (GitHub `rhasspy/piper` para el binario, HuggingFace
    `rhasspy/piper-voices` tag `v1.0.0` para la voz). Otra URL no se
    descarga, ni siquiera por error de la API.
  · Tamaño exacto publicado: voz `.onnx` 63.122.309 B y `.onnx.json`
    4.963 B; binario `piper_windows_amd64.zip` 22.477.236 B (tamaño del
    asset en la release 2023.11.14-2). Un HTML de error pesa KB y un
    archivo truncado no coincide al byte.
  · El SHA-256 real descargado queda en un `.sha256` junto al archivo
    (lo escribe `Installer._download`) para contrastarlo a mano.
Instalación transaccional: tanto el binario como la voz se descargan y
validan en una carpeta temporal y solo se mueven al destino cuando TODO
pasa las verificaciones; si algo falla, la versión anterior sigue
intacta (sustitución atómica con restauración de la copia de seguridad).
Riesgo residual (documentado, no oculto): la verificación protege
contra corrupción en tránsito y contra un espejo falso, pero no contra
una cuenta oficial comprometida que suba otro binario con el mismo
nombre. Es el mismo modelo de confianza que la descarga del runtime
llama.cpp y del motor whisper.cpp.

Uso: `piper.exe --model <voz.onnx> --output_file <salida.wav>` leyendo
el texto por stdin. El zip de Windows trae `espeak-ng-data` junto al
exe (sin esos datos de fonemas Piper no arranca): se extrae el zip
completo en la carpeta del runtime y se pasa `--data-dir` solo si esa
carpeta existe. La reproducción en Windows usa `winsound` (stdlib, sin
hilos de Qt de por medio) en modo síncrono (`SND_SYNC`: la llamada
vuelve cuando el sonido termina de verdad, porque `winsound` no ofrece
ningún evento de fin); en Linux se intenta QtMultimedia y si no,
`aplay`. Todo es best-effort con respaldo a SAPI5: si Piper no está
instalado o falla, `speak_piper` lanza y quien llama (`Backend.speak`)
cae a `Voice`.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
from core import proceso
import tempfile
import threading
import time
import wave
from pathlib import Path

import requests

from core.config import DATA, USER_RUNTIME
from core.respuestas_externas import RespuestaExternaError, leer_json
from services.downloader import (
    BACKOFF_BASE,
    HEADERS,
    MAX_RETRIES,
    Installer,
    _http_message,
)
from services.voice import (
    RollbackParcialError,
    _cargar_registro_instalacion,
    _estado_contra_registro,
    _strip_markdown,
    registrar_instalacion,
)

# ------------------------------------------------------------------ constantes
PIPER_DIR = USER_RUNTIME / 'piper'
PIPER_VOICE_DIR = USER_RUNTIME / 'models' / 'piper'
PIPER_GITHUB_RELEASES = (
    'https://api.github.com/repos/rhasspy/piper/releases?per_page=10'
)
PIPER_LICENSE = 'MIT'
# Release verificada contra la API de GitHub el 2026-12-03: tag
# `2023.11.14-2`, asset `piper_windows_amd64.zip` de 22.477.236 B.
PIPER_ASSET_NAME = 'piper_windows_amd64.zip'
PIPER_ZIP_SIZE_BYTES = 22_477_236
PIPER_ZIP_MIN_BYTES = 15_000_000
PIPER_ZIP_MAX_BYTES = 30_000_000
PIPER_BIN_NAMES = ('piper.exe',)
PIPER_ZIP_URL_RE = re.compile(
    r'^https://github\.com/rhasspy/piper/releases/download/[^/]+/piper_windows_amd64\.zip$')
# Hashes SHA-256 fijados por el origen, cuando existan. HOY ESTÁN VACÍOS
# a propósito: ni GitHub (digest: null en el asset, comprobado
# 2026-12-03) ni HuggingFace publican uno para estos archivos, y un hash
# inventado sería peor que ninguno (fingiría una verificación que no
# existe). Si el origen publica un digest, se fija aquí con su valor real
# y la instalación pasa a `integrity == 'verified'` SOLO cuando TODO esté
# verificado —motor y los dos archivos de voz—; con un solo componente
# fijado, `integrity` es 'partial' y cada componente se informa por
# separado (`integrity_engine` / `integrity_voices`, [1.6.2 N-05]); hasta
# entonces la instalación se presenta como integridad no verificada (ver
# el encabezado del módulo). Claves: nombre de archivo para el zip, URL
# para cada archivo de voz.
# [1.6.4 P5] `piper_status()` NO se fía de que el diccionario tenga algo:
# calcula el SHA-256 real de cada archivo instalado y lo compara con el
# valor fijado (`_integrity_of_file`). El valor fijado para el motor es el
# SHA-256 del `piper.exe` instalado, NO el del zip (son archivos distintos
# y sus hashes no coinciden): la clave histórica es el nombre del asset
# (`PIPER_ASSET_NAME`) y también vale `'piper.exe'`, que manda si están
# las dos. Un componente ausente es 'missing' y uno modificado tras
# instalarse es 'mismatch', aunque su hash esté fijado.
PIPER_PINNED_SHA256 = {}
PIPER_VOICE_PINNED_SHA256 = {}
PIPER_VOICE = {
    'id': 'es_MX-claude-high',
    'label': 'Piper · español de México (Claude, alta calidad)',
    'kind': 'piper-voice',
    'repo': 'rhasspy/piper-voices',
    'tag': 'v1.0.0',
    'license': 'Apache-2.0',
    'file': 'es_MX-claude-high.onnx',
    'json_file': 'es_MX-claude-high.onnx.json',
    # Tamaños verificados por HEAD a HuggingFace el 2026-12-03
    # (cabecera X-Linked-Size / Content-Length del destino final).
    'size_bytes': 63_122_309,
    'json_size_bytes': 4_963,
    'size_gb': 0.06,
    'min_bytes': 50_000_000,
    'note': 'Voz natural en español de México, 100 % local. Requiere el motor Piper (~21 MB).',
}
PIPER_VOICE_URL = (
    'https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/'
    'es/es_MX/claude/high/es_MX-claude-high.onnx'
)
PIPER_VOICE_JSON_URL = PIPER_VOICE_URL + '.json'
PIPER_VOICE_URL_RE = re.compile(
    r'^https://huggingface\.co/rhasspy/piper-voices/resolve/v1\.0\.0/'
    r'es/es_MX/claude/high/es_MX-claude-high\.onnx(\.json)?$')
INSTALL_HELP_PIPER = (
    'La voz natural (Piper) no está instalada.\n\n'
    'Para usarla hace falta (una sola vez):\n'
    '1. El motor Piper (~21 MB) y la voz es_MX-claude-high (~60 MB).\n'
    '   Se descargan desde Ajustes · Voz de respuesta.\n'
    '2. Nada más: después la síntesis es 100 % local y sin internet.\n\n'
    'Mientras tanto, «Escuchar» sigue usando la voz de Windows (SAPI5).'
)


class PiperNotInstalled(RuntimeError):
    """Falta el binario de Piper o la voz. Excepción propia para que la
    interfaz distinga «no instalado» de «falló sintetizando» y pueda
    enseñar el botón de instalar o caer a SAPI5 sin un error genérico."""


# ---------------------------------------------------------------------- estado
def _integrity_of_file(path, expected_sha256=None):
    """Estado de integridad de UN archivo instalado contra su hash fijado.

    [1.6.4 P5] Devuelve 'missing' si el archivo no existe, 'unverified' si
    existe pero no hay hash fijado para él (nada que comparar: no se inventa
    ningún hash), 'verified' si su SHA-256 real coincide con el fijado y
    'mismatch' si no coincide (el archivo cambió tras instalarse). Si el
    archivo no se puede leer, 'unverified': no se puede afirmar ni que
    coincida ni que no. `path` puede ser None (componente sin ruta)."""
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


def piper_binary_path():
    """Ruta de piper.exe si ya está instalado, o None."""
    for name in PIPER_BIN_NAMES:
        candidate = PIPER_DIR / name
        if candidate.is_file():
            return candidate
    return None


def piper_voice_path():
    """Ruta del .onnx de la voz si ya está instalado, o None."""
    target = PIPER_VOICE_DIR / PIPER_VOICE['file']
    return target if target.is_file() else None


def piper_status():
    """Estado de la voz natural, para que la interfaz sepa qué enseñar:
    si falta el binario, si falta la voz, o si todo está listo. Igual que
    `voice_status` en `services/voice.py`: nunca miente ni rompe."""
    voice_file = PIPER_VOICE_DIR / PIPER_VOICE['file']
    voice_json = PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    voice_ok = (
        voice_file.is_file()
        and voice_file.stat().st_size >= PIPER_VOICE['min_bytes']
        and voice_json.is_file()
        and voice_json.stat().st_size == PIPER_VOICE['json_size_bytes']
    )
    binary = piper_binary_path()
    size_gb = round(voice_file.stat().st_size / 1024 ** 3, 3) if voice_file.is_file() else 0
    # Sin hash publicado por el origen (ver el encabezado del módulo):
    # la verificación es origen exacto + tamaño exacto (+ estructura
    # del .json), y el SHA-256 real queda en un `.sha256` junto al
    # archivo descargado.
    # [1.6.4 P5] La integridad se comprueba POR ARCHIVO INSTALADO, no por
    # diccionario: `_integrity_of_file` calcula el SHA-256 real de cada
    # archivo y lo compara con su hash fijado, y antes comprueba que el
    # archivo exista. Antes, `integrity_engine` era 'verified' si el
    # diccionario `PIPER_PINNED_SHA256` tenía algo —aunque el binario no
    # estuviera instalado o hubiera cambiado tras instalarse— y lo mismo
    # pasaba con la voz (se contaban las claves fijadas, no los archivos).
    # El motor es UN archivo (`piper.exe`); la voz son DOS (`.onnx` y
    # `.onnx.json`) y 'verified' exige los dos: si falta uno, la voz es
    # 'missing'; si uno no coincide, 'mismatch'; si solo uno de los dos
    # tiene hash fijado y coincide, 'partial'. El campo general `integrity`
    # solo es 'verified' cuando TODO está verificado; 'mismatch' si
    # cualquier componente no coincide (eso manda sobre 'partial' y
    # 'missing': un archivo modificado es peor que uno ausente), 'partial'
    # si algo está verificado pero no todo, 'missing' si falta algún
    # componente y nada está verificado ni modificado, y 'unverified' en
    # el resto. `sha256_verified` sigue la misma regla (True solo si todo
    # está verificado). Los campos viejos se mantienen con la misma forma:
    # `ui/webstudio.py` pasa este dictado tal cual y el frontend
    # (`ui/react/src/pages/Settings.jsx`) lee `integrity_engine` /
    # `integrity_voices` por separado, cada uno con su propio componente.
    # Límite honesto: el hash fijado del motor es el del `piper.exe`
    # instalado, no el del zip de GitHub (ver el comentario de
    # `PIPER_PINNED_SHA256`): un hash del zip fijado ahí no verificaría
    # el exe extraído.
    engine_expected = (PIPER_PINNED_SHA256.get('piper.exe')
                       or PIPER_PINNED_SHA256.get(PIPER_ASSET_NAME))
    engine_integrity = _integrity_of_file(binary, engine_expected)
    voice_states = [
        _integrity_of_file(
            voice_file,
            PIPER_VOICE_PINNED_SHA256.get(PIPER_VOICE_URL)),
        _integrity_of_file(
            voice_json,
            PIPER_VOICE_PINNED_SHA256.get(PIPER_VOICE_JSON_URL)),
    ]
    if 'missing' in voice_states:
        voices_integrity = 'missing'
    elif 'mismatch' in voice_states:
        voices_integrity = 'mismatch'
    elif all(state == 'verified' for state in voice_states):
        voices_integrity = 'verified'
    elif 'verified' in voice_states:
        voices_integrity = 'partial'
    else:
        voices_integrity = 'unverified'
    # [1.6.5 agente D] Detección de cambios contra el registro de
    # instalación (ver el encabezado): misma agregación que la voz, pero
    # contra lo registrado al instalar, no contra un hash publicado. Un
    # componente sin registro es 'unverified', no 'mismatch': no hay nada
    # con lo que comparar (por ejemplo, instalado antes de la 1.6.5).
    entries, registry_trusted = _cargar_registro_instalacion()
    tamper_engine = _estado_contra_registro(
        binary, 'piper-engine', entries, registry_trusted)
    tamper_voice_states = [
        _estado_contra_registro(
            voice_file, 'piper-voice-onnx', entries, registry_trusted),
        _estado_contra_registro(
            voice_json, 'piper-voice-json', entries, registry_trusted),
    ]
    if 'missing' in tamper_voice_states:
        tamper_voices = 'missing'
    elif 'mismatch' in tamper_voice_states:
        tamper_voices = 'mismatch'
    elif all(state == 'verified' for state in tamper_voice_states):
        tamper_voices = 'verified'
    elif 'verified' in tamper_voice_states:
        tamper_voices = 'partial'
    else:
        tamper_voices = 'unverified'
    if engine_integrity == 'verified' and voices_integrity == 'verified':
        integrity = 'verified'
    elif 'mismatch' in (engine_integrity, voices_integrity):
        integrity = 'mismatch'
    elif engine_integrity in ('verified', 'partial') or \
            voices_integrity in ('verified', 'partial'):
        integrity = 'partial'
    elif 'missing' in (engine_integrity, voices_integrity):
        integrity = 'missing'
    else:
        integrity = 'unverified'
    # [1.6.4 P5-fusión] La nota es texto para el usuario, no un código: los
    # estados crudos ('missing', 'mismatch'…) se traducen aquí, porque
    # antes la frase salía en la GUI como «motor missing, voz missing».
    # Los campos de máquina (`integrity_engine`, `integrity_voices`…)
    # siguen devolviendo los códigos en inglés sin tocar. El motor es
    # masculino y la voz femenina, así que cada uno lleva su género.
    _texto_motor = {'verified': 'verificado', 'mismatch': 'no coincide',
                    'missing': 'no instalado', 'partial': 'parcial',
                    'unverified': 'sin verificar'}
    _texto_voz = {'verified': 'verificada', 'mismatch': 'no coincide',
                  'missing': 'no instalada', 'partial': 'parcial',
                  'unverified': 'sin verificar'}
    motor_txt = _texto_motor.get(engine_integrity, engine_integrity)
    voz_txt = _texto_voz.get(voices_integrity, voices_integrity)
    motor_tamper_txt = _texto_motor.get(tamper_engine, tamper_engine)
    voz_tamper_txt = _texto_voz.get(tamper_voices, tamper_voices)
    if integrity == 'verified':
        integrity_note = ('SHA-256 verificado contra el hash publicado por el origen '
                          '(motor y voz).')
    elif integrity == 'mismatch':
        integrity_note = ('La integridad SHA-256 no coincide: motor '
                          f'{motor_txt}, voz {voz_txt}. Un '
                          'archivo instalado cambió tras instalarse: reinstala Piper.')
    elif tamper_engine == 'mismatch' or tamper_voices == 'mismatch':
        # Sin hash publicado no hay verificación contra el fabricante, pero
        # el registro de instalación SÍ detectó el cambio: eso manda sobre
        # el 'Sin SHA-256 publicado' genérico, que mentiría por omisión.
        integrity_note = ('Un archivo instalado cambió desde su instalación '
                          '(su SHA-256 ya no coincide con el registro de '
                          f'instalación): motor {motor_tamper_txt}, voz '
                          f'{voz_tamper_txt}. Reinstala Piper.')
    elif not registry_trusted:
        integrity_note = ('El registro de instalación no es confiable '
                          '(alterado o corrupto): reinstala Piper para '
                          'restablecer la comprobación de cambios.')
    elif integrity == 'missing':
        integrity_note = ('Falta un componente de Piper: motor '
                          f'{motor_txt}, voz {voz_txt}. Instala '
                          'Piper para poder verificar su integridad.')
    elif integrity == 'partial':
        integrity_note = ('Verificación SHA-256 parcial: motor '
                          f'{motor_txt}, voz {voz_txt}. Solo se '
                          'verifica por completo lo que tiene hash publicado.')
    else:
        integrity_note = ('Sin SHA-256 publicado por el origen: solo se verifica '
                          'origen exacto, tamaño exacto y estructura del .json.')
        if tamper_engine == 'verified' and tamper_voices == 'verified':
            # Distinción expresa: nada cambió desde la instalación, pero
            # eso NO es una verificación contra el fabricante.
            integrity_note += (' Los archivos coinciden con el registro de '
                               'su instalación (no es una verificación '
                               'contra el fabricante).')
    return {
        'id': PIPER_VOICE['id'],
        'label': PIPER_VOICE['label'],
        'installed': voice_ok,
        'binary_installed': binary is not None,
        'ready': bool(voice_ok and binary is not None),
        'binary_path': str(binary) if binary else '',
        'path': str(voice_file),
        'size_gb': size_gb,
        'expected_gb': PIPER_VOICE['size_gb'],
        'sha256_verified': integrity == 'verified',
        'integrity': integrity,
        'integrity_engine': engine_integrity,
        'integrity_voices': voices_integrity,
        'tamper_engine': tamper_engine,
        'tamper_voices': tamper_voices,
        'registry_trusted': registry_trusted,
        'integrity_note': integrity_note,
        'license': PIPER_VOICE['license'],
    }


# ------------------------------------------------------------------ instalación
def _sha256_file(path):
    """SHA-256 de un archivo, leyendo por bloques."""
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _find_piper_assets():
    """Busca el paquete de Piper para Windows en los releases de GitHub.
    Mismo patrón que `_find_whisper_assets` en `services/voice.py`: se
    recorren las releases y se toma el primer `piper_windows_amd64.zip`."""
    last_error = None
    releases = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            # [1.6.8 H-04] `stream=True`: sin él, `requests` descarga el
            # cuerpo entero en memoria antes de que `leer_json` aplique su
            # tope; con streaming, `leer_json` lee por trozos y aborta al
            # superar `MAX_JSON_BYTES`. El `with` cierra la respuesta
            # siempre, también al reintentar.
            with requests.get(PIPER_GITHUB_RELEASES, timeout=25,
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
            if asset.get('name') == PIPER_ASSET_NAME:
                return [asset]
    raise RuntimeError('GitHub no publicó un paquete de Piper compatible.')


def _verify_piper_zip(archive, asset):
    """Comprueba origen y tamaño del zip de Piper antes de extraer nada.
    Devuelve (sha256, verificado): `verificado` es True solo si el SHA-256
    coincide con un hash publicado — el `digest` del asset de GitHub o un
    hash fijado en `PIPER_PINNED_SHA256` —; hoy ambos están ausentes
    (GitHub devuelve `digest: null`), así que es False y la instalación
    se presenta como integridad no verificada (ver el encabezado)."""
    url = asset.get('browser_download_url', '')
    if not PIPER_ZIP_URL_RE.match(url):
        raise RuntimeError('El enlace del motor Piper no es el oficial de '
                           'rhasspy/piper. No se descarga nada de otro origen.')
    archive = Path(archive)
    size = archive.stat().st_size
    expected_size = asset.get('size')
    if isinstance(expected_size, int) and expected_size > 0:
        if size != expected_size:
            raise RuntimeError(f'El paquete de Piper ocupa {size} bytes y '
                               f'GitHub publicó {expected_size}: la descarga llegó '
                               'incompleta o manipulada. Inténtalo de nuevo.')
    elif not PIPER_ZIP_MIN_BYTES <= size <= PIPER_ZIP_MAX_BYTES:
        raise RuntimeError(f'El paquete de Piper ocupa {size} bytes (se esperaban '
                           f'entre {PIPER_ZIP_MIN_BYTES // 1_000_000} y '
                           f'{PIPER_ZIP_MAX_BYTES // 1_000_000} MB): la descarga llegó '
                           'incompleta o el enlace devolvió otra cosa.')
    checksum = _sha256_file(archive)
    digest = asset.get('digest') or ''
    expected = ''
    if digest.startswith('sha256:'):
        expected = digest.split(':', 1)[1]
    elif PIPER_PINNED_SHA256.get(PIPER_ASSET_NAME):
        expected = PIPER_PINNED_SHA256[PIPER_ASSET_NAME]
    if expected:
        if checksum.lower() != expected.lower():
            raise RuntimeError('La verificación de integridad falló: el paquete de '
                               'Piper no coincide con el SHA-256 publicado por '
                               'GitHub. Se ha descartado por seguridad.')
        return checksum, True
    return checksum, False


def _snapshot_dir(root):
    """Manifiesto de contenido de un directorio, para verificar una
    restauración: por cada entrada, su tipo y —para archivos regulares—
    tamaño y SHA-256; para enlaces simbólicos, su destino. Dos
    manifiestos iguales significan el mismo contenido (nombres, tipos y
    bytes). Un archivo que no se puede leer queda marcado como
    'file-unreadable': no se puede afirmar ni que coincida ni que no, y
    si en la restauración cambia de legible a ilegible el manifiesto ya
    no coincide. Un `root` que sea un archivo (no un directorio) se
    representa con una sola entrada. No sigue enlaces: un enlace a
    directorio se registra como enlace, no se recorre."""
    root = Path(root)
    if root.is_symlink():
        return {'.': ('link', os.readlink(root))}
    if root.is_file():
        try:
            return {'.': ('file', root.stat().st_size, _sha256_file(root))}
        except OSError:
            return {'.': ('file-unreadable',)}
    manifest = {}
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        for name in dirnames:
            entry = base / name
            rel = str(entry.relative_to(root))
            if entry.is_symlink():
                manifest[rel] = ('link', os.readlink(entry))
            else:
                manifest[rel] = ('dir',)
        for name in filenames:
            entry = base / name
            rel = str(entry.relative_to(root))
            if entry.is_symlink():
                manifest[rel] = ('link', os.readlink(entry))
            else:
                try:
                    manifest[rel] = ('file', entry.stat().st_size,
                                     _sha256_file(entry))
                except OSError:
                    manifest[rel] = ('file-unreadable',)
    return manifest


def _atomic_replace_dir(stage, target):
    """Sustituye `target` por el directorio `stage` ya validado, de forma
    atómica dentro del mismo sistema de archivos (`os.replace`): si el
    renombrado falla, la versión anterior se restaura. `stage` debe vivir
    en el mismo padre que `target` (por eso se crea con `mkdtemp` ahí).
    Devuelve True si había una versión anterior que se sustituyó.

    [1.6.8 H-03] El rollback es VERIFICADO, no supuesto —mismo patrón que
    `_atomic_replace_files` para archivos (`_restore_verified`)—: antes
    de mover la versión anterior se captura su manifiesto de contenido
    (`_snapshot_dir`: tipo, tamaño y SHA-256 de cada archivo) y la
    restauración se hace COPIANDO el respaldo a un temporal único (el
    respaldo sobrevive intacto pase lo que pase) y comprobando que la
    copia coincide con el manifiesto ANTES de ponerla en su sitio y otra
    vez DESPUÉS. Si la restauración no se puede confirmar, se lanza
    `RollbackParcialError` (de `services/voice.py`) encadenado al error
    original y el respaldo SE CONSERVA con su ruta en el mensaje para
    restaurarlo a mano; si la restauración sí se verifica, se relanza el
    error original, como antes. El respaldo solo se borra cuando el
    reemplazo terminó bien (sin rollback de por medio).

    [1.6.9 hallazgo 3] El movimiento del original y el cálculo del
    manifiesto están DENTRO de la transacción protegida: antes se hacían
    antes del `try`, así que si `_snapshot_dir` fallaba después de mover
    el original, no se ejecutaba ninguna restauración y Piper quedaba
    fuera de su ubicación original. Ahora cualquier fallo posterior al
    movimiento (incluido el del manifiesto) entra en el rollback
    verificado; si el manifiesto no se pudo calcular ni siquiera
    recalculándolo desde el respaldo, no hay restauración verificable
    posible y se lanza `RollbackParcialError` con el respaldo conservado.
    Si falla el propio movimiento (`os.replace(target, backup)`), el
    original sigue en su sitio y no hay nada que restaurar: se relanza
    el error tal cual."""
    stage = Path(stage)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    backup_manifest = None
    movido = False
    try:
        if target.exists():
            backup = Path(tempfile.mkdtemp(prefix=target.name + '.bak-',
                                           dir=str(target.parent)))
            backup.rmdir()
            os.replace(target, backup)
            movido = True
            backup_manifest = _snapshot_dir(backup)
        os.replace(stage, target)
    except Exception as exc:
        if backup is None or not movido:
            # Nada se movió: la versión anterior sigue en su sitio.
            raise
        if backup_manifest is None:
            # El manifiesto falló DESPUÉS de mover el original. Sin él no
            # se puede verificar la restauración contra nada: se intenta
            # recalcularlo desde el respaldo, y si tampoco se puede, no
            # hay restauración verificable — el respaldo se conserva.
            try:
                backup_manifest = _snapshot_dir(backup)
            except Exception as manifest_exc:
                raise RollbackParcialError(
                    'La instalación falló después de mover el directorio '
                    'anterior y no se pudo comprobar el contenido de su '
                    'respaldo (rollback parcial): '
                    f'{manifest_exc}. El respaldo se conserva en {backup} '
                    'para restaurarlo a mano; reinstala Piper para dejarlo '
                    'en un estado conocido.') from exc
        if backup is None:
            raise
        # La versión anterior existe en `backup`: restaurarla copiando
        # (no moviendo) para que el respaldo sobreviva intacto si algo
        # falla en el camino.
        tmp = None
        try:
            if target.exists():
                raise OSError(
                    f'el destino {target} sigue existiendo tras el fallo '
                    'del reemplazo')
            tmp = Path(tempfile.mkdtemp(prefix=target.name + '.restore-',
                                        dir=str(target.parent)))
            tmp.rmdir()
            shutil.copytree(backup, tmp, symlinks=True)
            if _snapshot_dir(tmp) != backup_manifest:
                raise OSError(
                    'la copia del respaldo no coincide con el respaldo')
            os.replace(tmp, target)
            tmp = None  # ya está en su sitio
            if _snapshot_dir(target) != backup_manifest:
                raise OSError(
                    'el directorio restaurado no coincide con su respaldo')
        except Exception as restore_exc:
            if tmp is not None:
                shutil.rmtree(tmp, ignore_errors=True)
            raise RollbackParcialError(
                'La instalación falló y el directorio anterior no se pudo '
                'restaurar de forma verificada (rollback parcial): '
                f'{restore_exc}. El respaldo se conserva en {backup} para '
                'restaurarlo a mano; reinstala Piper para dejarlo en un '
                'estado conocido.') from exc
        # Restauración verificada: el respaldo ya no hace falta (mismo
        # patrón que `_atomic_replace_files`: solo se conserva cuando la
        # restauración NO se pudo confirmar).
        shutil.rmtree(backup, ignore_errors=True)
        raise
    if backup is not None:
        shutil.rmtree(backup, ignore_errors=True)
    return backup is not None


def _restore_verified(final, backup, expected_sha256):
    """Restaura `final` desde `backup` y VERIFICA el resultado.

    La restauración copia el respaldo a un temporal único y lo sustituye
    de forma atómica (`os.replace`): el respaldo sobrevive intacto pase
    lo que pase en esta función, y es quien llama quien lo borra solo
    cuando la restauración quedó verificada. Se comprueba que el archivo
    restaurado exista y que su SHA-256 coincida con el del respaldo
    (`expected_sha256`, calculado al crear el respaldo). Si algo falla o
    no coincide, lanza OSError y el respaldo SIGUE EN SU SITIO para
    restaurar a mano. Conserva modo y marcas de tiempo del respaldo."""
    final = Path(final)
    backup = Path(backup)
    if not backup.is_file():
        raise OSError(f'No se puede restaurar {final}: falta su respaldo {backup}.')
    if final.is_file() or final.is_symlink():
        try:
            final.unlink()
        except OSError as exc:
            raise OSError(
                f'No se puede restaurar {final}: no se pudo quitar la '
                f'versión nueva: {exc} El respaldo se conserva en {backup}.')
    fd, tmp_nombre = tempfile.mkstemp(prefix=final.name + '.restore-',
                                      dir=str(final.parent))
    tmp = Path(tmp_nombre)
    try:
        digest = hashlib.sha256()
        with os.fdopen(fd, 'wb') as out:
            with backup.open('rb') as src:
                for block in iter(lambda: src.read(1024 * 1024), b''):
                    digest.update(block)
                    out.write(block)
            out.flush()
            os.fsync(out.fileno())
        if digest.hexdigest() != expected_sha256:
            raise OSError(
                f'El respaldo de {final} cambió durante la restauración; '
                f'el respaldo se conserva en {backup}.')
        try:
            info = os.stat(backup)
            os.chmod(tmp, stat.S_IMODE(info.st_mode))
            os.utime(tmp, ns=(info.st_atime_ns, info.st_mtime_ns))
        except OSError:
            pass
        os.replace(tmp, final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    if not final.is_file():
        raise OSError(
            f'La restauración de {final} falló: el archivo no quedó en su '
            f'sitio; el respaldo se conserva en {backup}.')
    if _sha256_file(final) != expected_sha256:
        raise OSError(
            f'La restauración de {final} no coincide con su respaldo; '
            f'el respaldo se conserva en {backup}.')


def _atomic_replace_files(staged):
    """Sustituye varios archivos a la vez (`{origen_temporal: destino}`),
    todos ya validados. Si un renombrado falla a mitad, se restauran las
    versiones anteriores y no queda una mezcla de viejos y nuevos. Los
    respaldos se borran solo cuando todo el conjunto quedó instalado.

    [1.6.2 N-04] Los destinos que NO existían antes también se registran
    (`created`): si falla un reemplazo posterior, se borran. Antes solo se
    guardaban las versiones anteriores, así que en el primer uso —sin
    versión anterior que restaurar— el primer archivo nuevo quedaba en el
    destino y la instalación no era completamente transaccional. Es el
    mismo patrón que `_install_runtime_files` en
    `services/downloader.py` (`added`).

    [1.6.7 A-07] Los respaldos usan nombres ÚNICOS (`tempfile.mkstemp`,
    mismo patrón que `_atomic_replace_files` en `services/voice.py` y
    que `_atomic_replace_dir` aquí): antes el respaldo era
    `final.name + '.bak'` (nombre fijo) y si ya existía uno se BORRABA
    antes de crear el nuevo — un respaldo anterior del usuario o de otra
    instalación simultánea se perdía sin avisar. Ahora nunca se toca un
    respaldo preexistente. La restauración además se VERIFICA
    (`_restore_verified`: el archivo restaurado tiene que existir y su
    SHA-256 tiene que coincidir con el del respaldo); si alguna
    restauración falla o no se verifica, los respaldos se CONSERVAN y se
    lanza RuntimeError con sus rutas para restaurar a mano, en vez de
    silenciar el error con `except OSError: pass` como antes.

    Por qué no se reutiliza el helper de `services/voice.py` (1.6.7):
    `voice._atomic_replace_files` YA usa respaldos únicos con `mkstemp`,
    pero su rollback sigue silenciando los errores (`except OSError:
    pass`) y no verifica el contenido restaurado, así que no cumple lo
    que pide este hallazgo; y `services/voice.py` está fuera del ámbito
    de este agente (solo se puede importar, no tocar). Por eso el
    equivalente mejorado vive aquí, sin duplicar la lógica de descarga
    ni de registro, que sí se reutilizan de `voice`."""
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
                backups[final] = (backup, _sha256_file(backup))
            else:
                created.append(final)
        for src, final in staged.items():
            final.parent.mkdir(parents=True, exist_ok=True)
            os.replace(src, final)
    except Exception as exc:
        problems = []
        kept_backups = []
        for final, (backup, expected_sha256) in backups.items():
            try:
                _restore_verified(final, backup, expected_sha256)
            except OSError as restore_exc:
                problems.append(str(restore_exc))
                kept_backups.append(backup)
                continue
            # Restauración verificada: el respaldo ya no hace falta.
            try:
                backup.unlink()
            except OSError:
                kept_backups.append(backup)
        for final in created:
            try:
                if final.is_file() or final.is_symlink():
                    final.unlink()
                if os.path.lexists(final):
                    problems.append(
                        f'No se pudo borrar el archivo nuevo {final} tras el fallo.')
            except OSError as exc:
                problems.append(
                    f'No se pudo borrar el archivo nuevo {final}: {exc}')
        if problems:
            detail = '; '.join(problems)
            kept = ', '.join(str(b) for b in kept_backups)
            raise RuntimeError(
                'La instalación falló y la restauración NO quedó completa: '
                + detail +
                (f' Respaldos conservados para restaurar a mano: {kept}.'
                 if kept else '')) from exc
        raise
    for backup, _expected in backups.values():
        try:
            backup.unlink()
        except OSError:
            pass


def install_piper_binary(installer=None, progress=None):
    """Descarga el binario de Piper (~21 MB) y lo deja en la carpeta del
    runtime, junto a whisper.cpp y llama-server.exe. Se extrae el zip
    COMPLETO (piper.exe + espeak-ng-data + DLLs): sin los datos de
    espeak-ng Piper no arranca. Reutiliza `Installer` igual que el motor
    principal. Antes de extraer, verifica el origen exacto y el tamaño
    publicado por GitHub (ver la nota sobre SHA-256 en el encabezado).

    Instalación transaccional: se descarga y extrae en una carpeta
    temporal hermana del destino, se comprueba que estén piper.exe y
    espeak-ng-data, y solo entonces se sustituye la carpeta completa de
    una vez; si algo falla antes, la versión anterior sigue intacta, y si
    falla el renombrado, se restaura."""
    installer = installer or Installer(progress=progress or (lambda *_: None))
    selected = _find_piper_assets()
    asset = selected[0]
    PIPER_DIR.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='piper-stage-', dir=str(PIPER_DIR.parent)))
    try:
        with tempfile.TemporaryDirectory() as td:
            archive = installer._download(asset['browser_download_url'],
                                          Path(td) / 'piper.zip', 'Motor Piper')
            checksum, verified = _verify_piper_zip(archive, asset)
            installer._safe_extract(archive, stage)
        found = next(stage.rglob('piper.exe'), None)
        if found is None:
            raise RuntimeError('El paquete descargado no contiene piper.exe.')
        if next(stage.rglob('espeak-ng-data'), None) is None:
            raise RuntimeError('El paquete descargado no trae espeak-ng-data: '
                               'sin esos datos de fonemas Piper no arranca.')
        # El .sha256 va dentro del conjunto que se instala, junto al exe,
        # no después: si la sustitución falla, no queda un sidecar huérfano.
        found.with_name('piper.exe.sha256').write_text(
            f'{checksum}  piper_windows_amd64.zip '
            f'({"verificado contra GitHub" if verified else "sin digest publicado: solo origen y tamaño"})\n',
            encoding='utf-8')
        _atomic_replace_dir(stage, PIPER_DIR)
        # [1.6.5 agente D] El sidecar guarda el hash del ZIP, no el del exe
        # instalado: el registro guarda el hash del exe mismo, para
        # detectar si cambia tras instalarse.
        registrar_instalacion('piper-engine', PIPER_DIR / 'piper.exe')
        return PIPER_DIR / 'piper.exe'
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def _validate_piper_voice_json(path):
    """El `.onnx.json` tiene que ser JSON válido con la estructura que
    Piper espera (`audio.sample_rate` entero positivo). Un HTML de error
    o un JSON truncado con el tamaño justo no pasarían de aquí."""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f'{Path(path).name} no es un JSON válido: {exc}')
    audio = data.get('audio') if isinstance(data, dict) else None
    rate = audio.get('sample_rate') if isinstance(audio, dict) else None
    if not isinstance(rate, int) or rate <= 0:
        raise RuntimeError(f'{Path(path).name} no trae audio.sample_rate válido: '
                           'la configuración de la voz llegó incompleta o manipulada.')


def _check_piper_voice_file(url, target, expected_size, expected_sha256=None):
    """Origen exacto + tamaño exacto de un archivo de voz ya descargado.
    Un HTML de error pesa KB y un archivo truncado no coincide al byte.
    Si hay un SHA-256 fijado (`expected_sha256`), también se compara y el
    archivo se descarta si no coincide. El `.onnx.json` además se valida
    como JSON con `audio.sample_rate`."""
    if not PIPER_VOICE_URL_RE.match(url):
        raise RuntimeError('El enlace de la voz Piper no es el oficial de '
                           'rhasspy/piper-voices (v1.0.0). No se descarga nada '
                           'de otro origen.')
    size = target.stat().st_size
    if size != expected_size:
        target.unlink(missing_ok=True)
        raise RuntimeError(f'{target.name} ocupa {size} bytes y el origen '
                           f'publicó {expected_size}: la descarga llegó '
                           'incompleta o manipulada. Inténtalo de nuevo.')
    if expected_sha256:
        checksum = _sha256_file(target)
        if checksum.lower() != str(expected_sha256).lower():
            target.unlink(missing_ok=True)
            raise RuntimeError('La verificación de integridad falló: '
                               f'{target.name} no coincide con el SHA-256 publicado. '
                               'Se ha descartado por seguridad.')
    if target.name.endswith('.json'):
        _validate_piper_voice_json(target)


def install_piper_voice(installer=None, progress=None):
    """Descarga la voz es_MX-claude-high (.onnx + .onnx.json) desde
    HuggingFace con `Installer._download` (reanudación y reintentos).
    No hay SHA-256 publicado por el origen (ver el encabezado), así que
    la verificación es origen exacto + tamaño exacto + estructura del
    `.json`; el SHA-256 real queda en un `.sha256` junto a cada archivo
    (lo escribe `_download`).

    Instalación transaccional: ambos archivos se descargan y validan en
    una carpeta temporal y solo se mueven juntos al destino cuando los
    dos pasan; antes, un fallo en el `.json` dejaba el `.onnx` nuevo con
    el `.json` viejo (o al revés). Si algo falla, la voz anterior sigue
    intacta. Los `.sha256` entran en la misma operación: si el reemplazo
    falla a mitad, tampoco queda ningún sidecar nuevo en el destino
    ([1.6.2 N-04])."""
    installer = installer or Installer(progress=progress or (lambda *_: None))
    PIPER_VOICE_DIR.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='piper-voz-stage-',
                                  dir=str(PIPER_VOICE_DIR.parent)))
    try:
        onnx_stage = stage / PIPER_VOICE['file']
        json_stage = stage / PIPER_VOICE['json_file']
        installer._download(PIPER_VOICE_URL, onnx_stage,
                            PIPER_VOICE['label'],
                            expected_sha256=PIPER_VOICE_PINNED_SHA256.get(PIPER_VOICE_URL))
        _check_piper_voice_file(PIPER_VOICE_URL, onnx_stage,
                                PIPER_VOICE['size_bytes'],
                                PIPER_VOICE_PINNED_SHA256.get(PIPER_VOICE_URL))
        installer._download(PIPER_VOICE_JSON_URL, json_stage,
                            PIPER_VOICE['label'] + ' (configuración)',
                            expected_sha256=PIPER_VOICE_PINNED_SHA256.get(PIPER_VOICE_JSON_URL))
        _check_piper_voice_file(PIPER_VOICE_JSON_URL, json_stage,
                                PIPER_VOICE['json_size_bytes'],
                                PIPER_VOICE_PINNED_SHA256.get(PIPER_VOICE_JSON_URL))
        # Los `.sha256` se generan en staging —no se escriben después en
        # el destino— y se mueven junto a su archivo en la misma operación
        # transaccional. El sidecar que `_download` escribe en staging se
        # pierde con el temporal; este lo sustituye con el mismo contenido.
        onnx_sha_stage = onnx_stage.with_name(onnx_stage.name + '.sha256')
        json_sha_stage = json_stage.with_name(json_stage.name + '.sha256')
        onnx_sha_stage.write_text(
            f'{_sha256_file(onnx_stage)}  {onnx_stage.name}\n', encoding='utf-8')
        json_sha_stage.write_text(
            f'{_sha256_file(json_stage)}  {json_stage.name}\n', encoding='utf-8')
        _atomic_replace_files({
            onnx_stage: PIPER_VOICE_DIR / PIPER_VOICE['file'],
            json_stage: PIPER_VOICE_DIR / PIPER_VOICE['json_file'],
            onnx_sha_stage: PIPER_VOICE_DIR / (PIPER_VOICE['file'] + '.sha256'),
            json_sha_stage: PIPER_VOICE_DIR / (PIPER_VOICE['json_file'] + '.sha256'),
        })
        # [1.6.5 agente D] Los sidecars guardan el hash de cada archivo al
        # instalarlo; el registro guarda lo mismo en la carpeta de datos,
        # separada de los archivos, para detectar cambios posteriores.
        registrar_instalacion('piper-voice-onnx',
                              PIPER_VOICE_DIR / PIPER_VOICE['file'])
        registrar_instalacion('piper-voice-json',
                              PIPER_VOICE_DIR / PIPER_VOICE['json_file'])
        return PIPER_VOICE_DIR / PIPER_VOICE['file']
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# --------------------------------------------------------------------- síntesis
def _piper_command(out_wav):
    """Comando para sintetizar con Piper. `--data-dir` solo se pasa si
    los datos de espeak-ng están junto al exe (vienen en el zip); sin
    ellos Piper no arranca, y con una ruta que no existe tampoco."""
    binary = piper_binary_path()
    voice = piper_voice_path()
    if binary is None or voice is None:
        raise PiperNotInstalled(
            'La voz natural (Piper) no está instalada.\n\n' + INSTALL_HELP_PIPER)
    command = [str(binary), '--model', str(voice),
               '--output_file', str(out_wav)]
    data_dir = PIPER_DIR / 'espeak-ng-data'
    if data_dir.is_dir():
        command += ['--data-dir', str(data_dir)]
    return command


def synthesize(text, out_wav=None, _runner=None):
    """Sintetiza texto a WAV con Piper en local. Devuelve la ruta del WAV.

    `out_wav` es opcional: sin él se usa un temporal que quien llama debe
    borrar. `_runner` solo existe para las pruebas (inyecta un
    `subprocess.run` mockeado): en uso real siempre es `subprocess.run`."""
    clean = _strip_markdown(text or '')
    if not clean:
        raise ValueError('No hay texto que sintetizar.')
    if out_wav is None:
        handle = tempfile.NamedTemporaryFile(suffix='.wav', prefix='piper-',
                                            dir=DATA, delete=False)
        handle.close()
        out_wav = Path(handle.name)
    out_wav = Path(out_wav)
    runner = _runner or proceso.run
    try:
        result = runner(
            _piper_command(out_wav),
            input=clean, shell=False, capture_output=True, text=True,
            timeout=180
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError('Piper tardó demasiado sintetizando y se canceló.')
    except OSError as exc:
        raise RuntimeError('No se pudo ejecutar Piper: ' + str(exc))
    if result.returncode:
        detail = (getattr(result, 'stderr', '') or '')[-300:].strip()
        raise RuntimeError('Piper falló al sintetizar.' +
                           (f' {detail}' if detail else ''))
    if not out_wav.is_file() or out_wav.stat().st_size < 44:
        raise RuntimeError('Piper no generó ningún audio.')
    return out_wav


# ----------------------------------------------------------------- reproducción
# Parar a mitad: `stop()` pone el evento y detiene el reproductor en
# curso. `speak_piper` lo limpia al empezar, para que un «Escuchar»
# nuevo no se cancele por el stop del anterior.
_stop = threading.Event()
_player = None  # reproductor en curso (winsound no deja objeto: es None)
_player_lock = threading.Lock()
# [1.7.31] Salida de audio elegida (bocina/Bluetooth): '' = la
# predeterminada de Windows (winsound). Con salida elegida se
# reproduce por QtMultimedia fijando el dispositivo; si no se
# encuentra o Qt falla, se cae a la predeterminada sin fingir.
_salida_audio = ''


def set_salida_audio(nombre):
    global _salida_audio
    _salida_audio = str(nombre or '').strip()[:200]
    return _salida_audio


def salida_audio_actual():
    return _salida_audio


def salidas_audio_disponibles():
    """Salidas reales que ve QtMultimedia, o [] si no se puede
    comprobar en este equipo (sin inventar bocinas)."""
    try:
        from PySide6.QtMultimedia import QMediaDevices
        predeterminada = QMediaDevices.defaultAudioOutput()
        salida = []
        for dispositivo in QMediaDevices.audioOutputs():
            descripcion = dispositivo.description()
            salida.append({
                'id': bytes(dispositivo.id()).decode('utf-8', 'replace'),
                'nombre': descripcion,
                'predeterminada': dispositivo == predeterminada,
            })
        return salida
    except Exception:
        return []


def _dispositivo_salida_elegido():
    if not _salida_audio:
        return None
    try:
        from PySide6.QtMultimedia import QMediaDevices
        for dispositivo in QMediaDevices.audioOutputs():
            if _salida_audio in (dispositivo.description(),
                                 bytes(dispositivo.id()).decode(
                                     'utf-8', 'replace')):
                return dispositivo
    except Exception:
        pass
    return None


def _wav_duration_seconds(path):
    """Duración de un WAV, para saber cuánto esperar mientras suena."""
    try:
        with wave.open(str(path), 'rb') as handle:
            frames = handle.getnframes()
            rate = handle.getframerate() or 1
            return frames / rate
    except (wave.Error, OSError):
        return 0


def _wait_while_playing(duration):
    """Espera mientras suena el audio, saliendo antes si `stop()` lo pide.
    Se sondea cada 0,1 s. SOLO es el respaldo para los reproductores que
    no avisan de su fin (QtMultimedia sin bucle de eventos en este hilo);
    en Windows se usa `_play_windows_sync`, que sí espera al fin real.
    El margen de +2 s cubre el arranque del reproductor; si la duración
    no se pudo leer (0), se espera 0,5 s como mínimo y `stop()` sigue
    pudiendo cortar la espera."""
    deadline = time.monotonic() + max(duration, 0.5) + 2.0
    while time.monotonic() < deadline:
        if _stop.is_set():
            break
        time.sleep(0.1)


def _play_windows_sync(path, winsound_mod):
    """Reproduce un WAV en Windows con finalización REAL.

    `winsound` no tiene ningún evento ni callback de fin de reproducción:
    `PlaySound` asíncrono devuelve al instante y la única señal de fin
    que ofrece la API es la llamada síncrona. Por eso aquí se usa
    `SND_SYNC`: la llamada bloquea hasta que el sonido termina de verdad
    (o hasta que otro hilo lo corta con `PlaySound(None, SND_PURGE)`,
    que es justo lo que hace `stop()`), en vez de estimar la duración del
    WAV y dormir ese tiempo. Si el WAV dura más de lo calculado (o la
    duración no se pudo leer), la espera síncrona sigue siendo correcta;
    con la espera estimada anterior, el audio se cortaba o `speak_piper`
    volvía antes de tiempo. Devuelve True si sonó hasta el final y False
    si `stop()` lo cortó a mitad."""
    flags = (winsound_mod.SND_FILENAME | winsound_mod.SND_SYNC
             | winsound_mod.SND_NODEFAULT)
    try:
        winsound_mod.PlaySound(str(path), flags)
    except Exception as exc:
        raise RuntimeError('No se pudo reproducir el audio: ' + str(exc))
    return not _stop.is_set()


def _play_wav_qt(path, duration):
    """Reproduce por QtMultimedia en la salida elegida (1.7.31) o
    en la predeterminada si no hay elección."""
    global _player
    from PySide6.QtCore import QUrl
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    player = QMediaPlayer()
    dispositivo = _dispositivo_salida_elegido()
    audio = (QAudioOutput(dispositivo) if dispositivo is not None
             else QAudioOutput())
    player.setAudioOutput(audio)
    player.setSource(QUrl.fromLocalFile(str(path)))
    with _player_lock:
        _player = player
    try:
        player.play()
        _wait_while_playing(duration)
    finally:
        with _player_lock:
            _player = None
        try:
            player.stop()
        except Exception:
            pass


def _play_wav(path, _player_override=None):
    """Reproduce un WAV y bloquea hasta que termina o hasta `stop()`.

    En Windows usa `winsound` (stdlib) en modo síncrono: la llamada
    vuelve cuando el sonido termina de verdad (ver `_play_windows_sync`).
    Si el modo síncrono falla, se cae a `PlaySound` asíncrono + espera por
    duración, que es solo un respaldo. En Linux intenta QtMultimedia
    (ya incluido en PySide6) y si no está, `aplay`. `_player_override`
    solo existe para las pruebas: un objeto con `play(path)` y `stop()`."""
    global _player
    if _player_override is not None:
        with _player_lock:
            _player = _player_override
        try:
            _player_override.play(path)
        finally:
            with _player_lock:
                _player = None
        return
    duration = _wav_duration_seconds(path)
    if _salida_audio:
        try:
            _play_wav_qt(path, duration)
            return
        except Exception:
            pass  # cae a la salida predeterminada de siempre
    if os_name_is_windows():
        import winsound
        try:
            _play_windows_sync(path, winsound)
        except RuntimeError:
            # Respaldo: asíncrono + espera estimada (antes era el único
            # camino). Solo se llega aquí si el modo síncrono no está
            # disponible en este equipo.
            try:
                winsound.PlaySound(str(path),
                                   winsound.SND_FILENAME | winsound.SND_ASYNC
                                   | winsound.SND_NODEFAULT)
            except Exception as exc:
                raise RuntimeError('No se pudo reproducir el audio: ' + str(exc))
            _wait_while_playing(duration)
        return
    # Linux / macOS: QtMultimedia si está, si no el reproductor del sistema.
    try:
        _play_wav_qt(path, duration)
    except ImportError:
        _play_with_system_player(path, duration)


def _play_with_system_player(path, duration):
    """Último recurso sin Qt: `aplay` en Linux, `afplay` en macOS."""
    import shutil

    command = shutil.which('aplay') or shutil.which('afplay')
    if command is None:
        raise RuntimeError('No hay reproductor de audio disponible en este '
                           'equipo para escuchar la voz Piper.')
    try:
        proceso.run([command, str(path)], shell=False,
                       capture_output=True, timeout=max(duration, 1) + 30)
    except subprocess.TimeoutExpired:
        raise RuntimeError('La reproducción del audio tardó demasiado.')
    except OSError as exc:
        raise RuntimeError('No se pudo reproducir el audio: ' + str(exc))


def os_name_is_windows():
    """`os.name` aislado en una función para poder mockearlo en pruebas."""
    import os
    return os.name == 'nt'


def speak_piper(text, _runner=None, _player=None):
    """Sintetiza el texto con Piper y lo reproduce. Bloquea hasta que
    termina o hasta `stop()`. Si Piper no está instalado o falla, lanza
    para que quien llama caiga a SAPI5 (`services/voice.py:Voice`)."""
    _stop.clear()
    clean = _strip_markdown(text or '')
    if not clean:
        return
    with tempfile.TemporaryDirectory(prefix='piper-voz-') as td:
        out_wav = Path(td) / 'respuesta.wav'
        synthesize(clean, out_wav, _runner=_runner)
        if _stop.is_set():
            return
        _play_wav(out_wav, _player_override=_player)


def stop():
    """Detiene la reproducción en curso si la hay (y la espera de
    `speak_piper`). No hace nada si no suena nada."""
    _stop.set()
    with _player_lock:
        player = _player
    if player is not None:
        try:
            player.stop()
        except Exception:
            pass
    if os_name_is_windows():
        try:
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass
