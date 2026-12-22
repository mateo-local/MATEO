"""Voz Kokoro-82M en español — estado, descarga y síntesis (1.7.27).

Verificado en la web el 2026-12-17 antes de escribir una línea:

  · Kokoro-82M (hexgrad) SÍ tiene voces en español, tres: `ef_dora`
    (femenina), `em_alex` y `em_santa` (masculinas), con
    `lang_code='e'` y fonemización espeak-ng `es`. Fuente: el
    VOICES.md oficial del repo del modelo
    (https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md),
    que las lista con sus SHA-256 cortos.
  · Licencia Apache-2.0, pesos incluidos: se puede usar y redistribuir
    en la app sin pagar ni pedir permiso (conservando el aviso).
    Fuente: la ficha del modelo y el paquete `kokoro` en PyPI
    (https://pypi.org/project/kokoro/).
  · Honestidad sobre el acento: es español peninsular (`es`), NO
    mexicano. Piper sigue siendo la voz es_MX de la casa
    (`services/piper_tts.py`); Kokoro es una alternativa más natural
    en timbre pero con acento de España, y así hay que presentarlo.
  · El paquete Python es `kokoro` (`pip install kokoro`, KPipeline) y
    arrastra PyTorch: es una dependencia pesada comparada con el
    binario de Piper. Por eso aquí NO se importa nada al cargar el
    módulo ni se descarga nada solo: estado honesto, descarga bajo
    demanda explícita y síntesis perezosa solo si el paquete está.

Si `kokoro` no está instalado, `kokoro_disponible()` dice False y
`sintetizar()` lanza `KokoroNoInstalado` con las instrucciones —el
mismo patrón que `PiperNotInstalled`— para que quien llama caiga a
Piper/SAPI5 sin romper nada.
"""
from __future__ import annotations

import importlib.util
import struct
import wave
from pathlib import Path

KOKORO_REPO = 'hexgrad/Kokoro-82M'
KOKORO_LICENCIA = 'Apache-2.0'
KOKORO_LANG_CODE = 'e'  # español en KPipeline; la voz debe casar
KOKORO_SAMPLE_RATE = 24000
# Voces en español del VOICES.md oficial (ver cabecera). Peninsulares.
VOCES_ESPANOL = ('ef_dora', 'em_alex', 'em_santa')
VOZ_DEFECTO = 'em_alex'  # masculina, como la voz de Jarvis
# Archivos del repo oficial que hacen falta para sintetizar en español:
# configuración, pesos y el vector de cada voz española. Nada más se
# descarga (el repo trae 54 voces de 8 idiomas).
ARCHIVOS_MODELO = ('config.json', 'kokoro-v1_0.pth') + tuple(
    f'voices/{voz}.pt' for voz in VOCES_ESPANOL)

INSTALL_HELP_KOKORO = (
    'La voz Kokoro no está instalada.\n\n'
    'Para usarla hace falta (una sola vez):\n'
    '1. El paquete Python «kokoro» (arrastra PyTorch, es pesado) y '
    'espeak-ng en el sistema para la fonemización en español.\n'
    '2. Los pesos de Kokoro-82M (~330 MB, Apache-2.0) y las voces '
    'ef_dora / em_alex / em_santa, que se descargan bajo demanda.\n\n'
    'Ojo: es español peninsular, no mexicano. Mientras tanto, '
    '«Escuchar» sigue usando Piper (es_MX) o la voz de Windows (SAPI5).'
)


class KokoroNoInstalado(RuntimeError):
    """Falta el paquete `kokoro` (o huggingface_hub para descargar).
    Excepción propia, como `PiperNotInstalled`, para caer a Piper/
    SAPI5 distinguiendo «no instalado» de «falló sintetizando»."""


def kokoro_disponible():
    """True si el paquete `kokoro` se puede importar. Solo mira, no
    importa: importar PyTorch tarda y no se paga hasta sintetizar."""
    try:
        return importlib.util.find_spec('kokoro') is not None
    except (ImportError, ValueError):
        return False


def ruta_modelo(data_dir):
    """Carpeta donde viven los pesos descargados bajo demanda."""
    return Path(data_dir) / 'kokoro' / 'Kokoro-82M'


def modelo_descargado(data_dir):
    """True si están todos los archivos que la síntesis necesita."""
    destino = ruta_modelo(data_dir)
    return all((destino / archivo).is_file()
               for archivo in ARCHIVOS_MODELO)


def estado_kokoro(data_dir=None):
    """Estado para Ajustes, sin mentir: paquete, pesos, voces y la
    nota del acento peninsular siempre visible."""
    instalado = kokoro_disponible()
    descargado = modelo_descargado(data_dir) if data_dir else False
    return {
        'id': 'kokoro-82m-es',
        'label': 'Kokoro · español peninsular (Alex)',
        'installed': instalado,
        'model_downloaded': descargado,
        'ready': bool(instalado and descargado),
        'voices': list(VOCES_ESPANOL),
        'default_voice': VOZ_DEFECTO,
        'lang_code': KOKORO_LANG_CODE,
        'license': KOKORO_LICENCIA,
        'repo': KOKORO_REPO,
        'path': str(ruta_modelo(data_dir)) if data_dir else '',
        'note': ('Voces en español peninsular (ef_dora, em_alex, '
                 'em_santa), Apache-2.0. No es acento mexicano: para '
                 'es_MX está Piper.'),
    }


def descargar_modelo(data_dir, descargador=None):
    """Descarga bajo demanda los pesos y las voces en español a
    `ruta_modelo(data_dir)`. Solo se llama cuando Mateo lo pide en
    Ajustes: nada se descarga solo ni al importar.

    `descargador(repo_id, destino, archivos)` inyectable para tests;
    el de por defecto usa `huggingface_hub.snapshot_download` con
    `allow_patterns` para bajar solo lo necesario. Sin ese paquete,
    `KokoroNoInstalado` con instrucciones, sin tocar la red.
    """
    destino = ruta_modelo(data_dir)
    destino.mkdir(parents=True, exist_ok=True)
    if descargador is not None:
        descargador(KOKORO_REPO, destino, list(ARCHIVOS_MODELO))
    else:
        try:
            from huggingface_hub import snapshot_download
        except ImportError as exc:
            raise KokoroNoInstalado(
                'Falta huggingface_hub para descargar Kokoro.\n\n'
                + INSTALL_HELP_KOKORO) from exc
        snapshot_download(repo_id=KOKORO_REPO,
                          local_dir=str(destino),
                          allow_patterns=list(ARCHIVOS_MODELO))
    if not modelo_descargado(data_dir):
        raise RuntimeError(
            'La descarga de Kokoro quedó incompleta: faltan archivos '
            f'en {destino}. Inténtalo de nuevo.')
    return destino


def _escribir_wav(muestras, salida):
    """WAV mono 16 bits a 24 kHz desde muestras float en [-1, 1],
    con la stdlib: sin numpy ni soundfile de por medio."""
    salida = Path(salida)
    salida.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(salida), 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(KOKORO_SAMPLE_RATE)
        marcos = bytearray()
        for muestra in muestras:
            valor = max(-1.0, min(1.0, float(muestra)))
            marcos += struct.pack('<h', int(round(valor * 32767)))
        wav.writeframes(bytes(marcos))
    return salida


def _muestras_de(audio):
    """Lista de floats desde lo que devuelve KPipeline: tensor de
    PyTorch, array de numpy o lista. Sin importar ninguno de los dos:
    se usa la interfaz común (`tolist`) si está."""
    if audio is None:
        return []
    if hasattr(audio, 'detach'):  # tensor de PyTorch
        audio = audio.detach().cpu()
    if hasattr(audio, 'tolist'):
        audio = audio.tolist()
    return [float(m) for m in audio]


def sintetizar(texto, salida_wav, voz=VOZ_DEFECTO, data_dir=None,
               pipeline_factory=None):
    """Sintetiza `texto` a WAV con una voz española de Kokoro.

    Importación perezosa: `kokoro` solo se importa aquí dentro, y si
    no está, `KokoroNoInstalado` sin romper nada. `pipeline_factory`
    inyectable para tests: recibe (lang_code, repo_id) y devuelve un
    callable (texto, voice=voz) que itera trozos con `.audio` (la
    forma real de KPipeline) o tuplas (grafemas, fonemas, audio).
    """
    limpio = ' '.join(str(texto or '').split()).strip()
    if not limpio:
        raise ValueError('No hay texto que sintetizar.')
    if voz not in VOCES_ESPANOL:
        raise ValueError(
            f'Voz no española o desconocida: {voz}. '
            f'Voces disponibles: {", ".join(VOCES_ESPANOL)}.')
    if pipeline_factory is not None:
        pipeline = pipeline_factory(KOKORO_LANG_CODE, KOKORO_REPO)
    else:
        if not kokoro_disponible():
            raise KokoroNoInstalado(INSTALL_HELP_KOKORO)
        from kokoro import KPipeline
        pipeline = KPipeline(lang_code=KOKORO_LANG_CODE,
                             repo_id=KOKORO_REPO)
    muestras = []
    for trozo in pipeline(limpio, voice=voz):
        audio = getattr(trozo, 'audio', None)
        if audio is None and isinstance(trozo, (tuple, list)) \
                and len(trozo) >= 3:
            audio = trozo[2]
        muestras.extend(_muestras_de(audio))
    if not muestras:
        raise RuntimeError('Kokoro no devolvió audio para ese texto.')
    return _escribir_wav(muestras, salida_wav)


# ------------------------------------------------------------- reproducción
def speak_kokoro(texto, data_dir=None, voz=VOZ_DEFECTO):
    """Sintetiza y reproduce en Windows (winsound). Fuera de Windows o
    sin paquete/pesos lanza, y quien llama cae a Piper/SAPI5."""
    import os
    import tempfile
    if not estado_kokoro(data_dir)['ready']:
        raise KokoroNoInstalado(INSTALL_HELP_KOKORO)
    if os.name != 'nt':
        raise RuntimeError('Kokoro solo reproduce en Windows en MATEO.')
    destino = Path(tempfile.gettempdir()) / 'mateo-kokoro.wav'
    sintetizar(texto, destino, voz=voz, data_dir=data_dir)
    # [1.7.31] Respeta la salida de audio elegida (bocina/Bluetooth)
    # reutilizando el reproductor de Piper; sin elección, winsound.
    try:
        from services.piper_tts import _play_wav, salida_audio_actual
        if salida_audio_actual():
            _play_wav(destino)
            return
    except Exception:
        pass
    import winsound
    winsound.PlaySound(str(destino), winsound.SND_FILENAME)


def stop_kokoro():
    try:
        import winsound
        winsound.PlaySound(None, winsound.SND_PURGE)
    except Exception:
        pass
