"""Entrenamiento y calibración honestos de la palabra «Mateo» (1.7.27).

Complementa a `services/wake_word.py`: aquel motor consume
`DATA/jarvis-mateo.onnx` si existe; este módulo gestiona las muestras
locales, genera sintéticas con un sintetizador inyectado, informa de
si el entrenamiento real es posible, lo ejecuta solo cuando de verdad
puede, y calibra el umbral. Nada aquí descarga datos, usa modelos
preentrenados ni crea un `.onnx` de mentira.

Lo que exige el entrenamiento real de openWakeWord (investigado el
2026-12-17; fuentes al final):

- El procedimiento automático oficial (`openwakeword/train.py` con un
  YAML de configuración) solo está soportado en Linux, porque la
  generación de muestras sintéticas usa Piper
  (`piper-sample-generator`, con su modelo de voces LibriTTS-R en
  inglés: ojo, puede pronunciar «Mateo» a la inglesa; las muestras
  reales y una voz Piper en español ayudan a corregir eso).
- Dependencias pesadas: PyTorch/torchaudio, speechbrain,
  audiomentations, torch-audiomentations, acoustics, datasets,
  pronouncing, piper-phonemize, webrtcvad, mutagen, torchinfo,
  torchmetrics, onnx/onnxruntime, numpy y yaml, además del propio
  openwakeword. El notebook oficial fija versiones antiguas
  (p. ej. speechbrain 0.5.14, tensorflow-cpu 2.8.1) que ya no encajan
  bien con Python moderno: montar el entorno es trabajo en sí mismo.
- Datos: miles de clips sintéticos positivos y negativos
  «adversariales», respuestas de sala (MIT RIR), ruido/música de fondo
  (AudioSet/FMA) para aumentar, y un corpus negativo grande (en la
  receta oficial, ~2.000 h de características precalculadas ACAV100M
  más un conjunto de validación de falsos positivos). Son decenas de
  GB y, según la máquina, de una hora con GPU a muchas sin ella.
- Licencias: el código de openWakeWord es Apache 2.0, pero sus
  modelos preentrenados («hey jarvis»…) son CC BY-NC-SA 4.0 y NO se
  usan aquí. Además hay que revisar la licencia de cada dataset de
  entrenamiento: las características negativas precalculadas de la
  receta oficial arrastran restricciones no comerciales según varias
  guías, así que un modelo «limpio» exige negativos con licencia
  compatible o propios (como los que guarda este módulo).

Por eso `entrenar()` devuelve `ok=False` con qué falta y los pasos
cuando no están las dependencias, la configuración y los datos
reales. Solo declara éxito si el entrenador oficial termina bien y
produce un `.onnx` nuevo, que entonces se copia a
`DATA/jarvis-mateo.onnx` con su umbral conservador en metadatos.

Fuentes:
- https://pypi.org/project/openwakeword/0.5.1/ (licencia Apache 2.0
  del código, CC BY-NC-SA 4.0 de los preentrenados, umbral 0.5).
- https://github.com/saintpete/openwakeword-colab-toolkit/blob/HEAD/FINDINGS.md
  (receta real: fork de piper-sample-generator, datasets, ~2.000 h de
  negativos, comandos de `train.py`).
- https://github.com/trailcurrentoss/trailcurrentperegrine/blob/HEAD/training/openwakeword-trainer/README.md
  (requisitos prácticos: Linux, GPU recomendada, ~15 GB, tiempos).
"""
from __future__ import annotations

import array
import io
import json
import math
import os
import random
import re
import subprocess
import sys
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path

from core.config import DATA
from services.wake_word import NOMBRE_MODELO, UMBRAL_DEFECTO, ruta_modelo
from core import proceso

# --- Constantes del contrato -------------------------------------------
SAMPLE_RATE = 16000            # lo que escucha openWakeWord: 16 kHz mono
DURACION_MIN_S = 0.3
DURACION_MAX_S = 2.0
RMS_MINIMO = 0.005             # ≈ -46 dBFS; por debajo es silencio/ruido
PICO_MINIMO = 0.01
CLIPPING_MAX_FRACCION = 0.02   # >2 % de muestras saturadas: rechazada
MIN_POSITIVAS = 10             # muestras locales para validar/calibrar
MIN_NEGATIVAS = 10
UMBRAL_CONSERVADOR = 0.65      # tras entrenar, sin calibración previa
NOMBRE_CALIBRACION = 'jarvis-mateo-calibracion.json'
NOMBRE_METADATOS_MODELO = 'jarvis-mateo.json'
DIR_MUESTRAS = 'wake-muestras'
DIR_ENTRENAMIENTO = 'wake-entrenamiento'
TIPOS = ('positiva', 'negativa')
# Módulos importables que exige la tubería oficial de entrenamiento.
DEPENDENCIAS_ENTRENAMIENTO = (
    'openwakeword', 'torch', 'torchaudio', 'speechbrain',
    'audiomentations', 'torch_audiomentations', 'acoustics', 'datasets',
    'pronouncing', 'piper_phonemize', 'webrtcvad', 'mutagen',
    'torchinfo', 'torchmetrics', 'onnx', 'onnxruntime', 'numpy', 'yaml',
)
_PASOS_ENTRENAMIENTO = [
    'Usar Linux (o WSL2/Colab): el entrenamiento automático oficial '
    'de openWakeWord no está soportado en Windows por Piper.',
    'Crear un entorno aparte e instalar openwakeword con sus '
    'dependencias de entrenamiento (torch, speechbrain, '
    'audiomentations, datasets, piper-phonemize, webrtcvad…).',
    'Clonar el fork dscripka/piper-sample-generator y su modelo de '
    'voces; revisar que la pronunciación de «Mateo» sea en español.',
    'Preparar los datos de aumento y negativos (respuestas de sala, '
    'ruido/música de fondo y corpus negativo) revisando la licencia '
    'de cada dataset; nada de modelos ni datos CC BY-NC-SA si se '
    'quiere un modelo sin restricciones no comerciales.',
    'Escribir la configuración YAML en '
    'DATA/wake-entrenamiento/custom_model.yml (target_phrase, '
    'piper_sample_generator_path, background_paths, '
    'false_positive_validation_data_path, feature_data_files, '
    'output_dir, model_name).',
    'Grabar al menos 10 muestras positivas («Mateo») y 10 negativas '
    '(ambiente/otras palabras) con GestorMuestrasWake para validar '
    'y calibrar el umbral con la voz y la habitación reales.',
    'Volver a llamar a entrenar(): ejecutará openwakeword.train y '
    'solo dejará DATA/jarvis-mateo.onnx si el entrenador produce un '
    'modelo nuevo de verdad.',
]


def _ahora_iso():
    return datetime.now(timezone.utc).isoformat()


def _directorio(data_dir):
    return Path(data_dir) if data_dir is not None else Path(DATA)


# --- Lectura y validación de WAV (solo stdlib) --------------------------
def _leer_wav(origen):
    """(muestras float mono -1..1, sample_rate, canales) o ValueError.

    Acepta PCM 8/16/24/32 bits, mono o estéreo (se mezcla a mono).
    `origen` puede ser ruta o bytes."""
    if isinstance(origen, (bytes, bytearray)):
        flujo = io.BytesIO(bytes(origen))
    else:
        flujo = open(origen, 'rb')
    try:
        with wave.open(flujo, 'rb') as w:
            canales = w.getnchannels()
            ancho = w.getsampwidth()
            rate = w.getframerate()
            n = w.getnframes()
            crudo = w.readframes(n)
    except (wave.Error, EOFError, OSError) as exc:
        raise ValueError(f'No es un WAV PCM legible: {exc}') from exc
    finally:
        if not isinstance(origen, (bytes, bytearray)):
            flujo.close()
    if canales < 1 or rate <= 0 or n == 0:
        raise ValueError('WAV vacío o con cabecera inválida.')
    valores = []
    if ancho == 1:
        valores = [(b - 128) / 128.0 for b in crudo]
    elif ancho == 2:
        enteros = array.array('h')
        enteros.frombytes(crudo[:len(crudo) // 2 * 2])
        if sys.byteorder == 'big':
            enteros.byteswap()
        valores = [v / 32768.0 for v in enteros]
    elif ancho == 3:
        for i in range(0, len(crudo) - 2, 3):
            v = int.from_bytes(crudo[i:i + 3], 'little', signed=True)
            valores.append(v / 8388608.0)
    elif ancho == 4:
        enteros = array.array('i')
        enteros.frombytes(crudo[:len(crudo) // 4 * 4])
        if sys.byteorder == 'big':
            enteros.byteswap()
        valores = [v / 2147483648.0 for v in enteros]
    else:
        raise ValueError(f'Ancho de muestra no soportado: {ancho} bytes.')
    if canales > 1:
        mono = []
        for i in range(0, len(valores) - canales + 1, canales):
            mono.append(sum(valores[i:i + canales]) / canales)
        valores = mono
    if not valores:
        raise ValueError('WAV sin muestras.')
    return valores, rate, canales


def _metricas_audio(muestras, rate):
    n = len(muestras)
    rms = math.sqrt(sum(v * v for v in muestras) / n) if n else 0.0
    pico = max((abs(v) for v in muestras), default=0.0)
    saturadas = sum(1 for v in muestras if abs(v) >= 0.999)
    return {
        'duracion_s': round(n / rate, 4) if rate else 0.0,
        'rms': round(rms, 6),
        'rms_dbfs': round(20 * math.log10(rms), 2) if rms > 0 else None,
        'pico': round(pico, 6),
        'clipping': saturadas > 0,
        'clipping_fraccion': round(saturadas / n, 6) if n else 0.0,
    }


def validar_wav(origen):
    """Valida una muestra candidata sin guardarla.

    Preferido 16 kHz mono: otro rate o estéreo se acepta pero se
    normalizará al guardar (queda en `advertencias`). Se rechaza lo
    que no sirve para entrenar: no-WAV, duración fuera de 0.3–2 s,
    silencio/nivel insuficiente y saturación grave."""
    try:
        muestras, rate, canales = _leer_wav(origen)
    except (ValueError, OSError) as exc:
        return {'valido': False, 'errores': [str(exc)],
                'advertencias': [], 'metricas': None}
    metricas = _metricas_audio(muestras, rate)
    errores, advertencias = [], []
    if not (DURACION_MIN_S <= metricas['duracion_s'] <= DURACION_MAX_S):
        errores.append(
            f"Duración {metricas['duracion_s']} s fuera del rango "
            f'{DURACION_MIN_S}–{DURACION_MAX_S} s.')
    if metricas['rms'] < RMS_MINIMO or metricas['pico'] < PICO_MINIMO:
        errores.append(
            'Silencio o nivel insuficiente '
            f"(RMS {metricas['rms']}, pico {metricas['pico']}); "
            'graba más cerca del micrófono.')
    if metricas['clipping_fraccion'] > CLIPPING_MAX_FRACCION:
        errores.append(
            'Audio saturado (clipping en el '
            f"{metricas['clipping_fraccion'] * 100:.1f} % de las "
            'muestras); baja el volumen de grabación.')
    if rate != SAMPLE_RATE:
        advertencias.append(
            f'Sample rate {rate} Hz; se normalizará a {SAMPLE_RATE} Hz.')
    if canales != 1:
        advertencias.append(
            f'{canales} canales; se mezclará a mono.')
    return {
        'valido': not errores,
        'errores': errores,
        'advertencias': advertencias,
        'metricas': metricas,
        'sample_rate': rate,
        'canales': canales,
        'necesita_normalizacion': rate != SAMPLE_RATE or canales != 1,
    }


def _remuestrear(muestras, rate_origen, rate_destino=SAMPLE_RATE):
    if rate_origen == rate_destino or not muestras:
        return list(muestras)
    n_destino = max(1, round(len(muestras) * rate_destino / rate_origen))
    salida = []
    for i in range(n_destino):
        pos = i * rate_origen / rate_destino
        base = int(pos)
        frac = pos - base
        a = muestras[min(base, len(muestras) - 1)]
        b = muestras[min(base + 1, len(muestras) - 1)]
        salida.append(a + (b - a) * frac)
    return salida


def _escribir_wav(ruta, muestras, rate=SAMPLE_RATE):
    enteros = array.array(
        'h', (max(-32768, min(32767, round(v * 32767))) for v in muestras))
    if sys.byteorder == 'big':
        enteros.byteswap()
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + '.tmp')
    with wave.open(str(temporal), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(enteros.tobytes())
    os.replace(temporal, ruta)


def _escribir_json(ruta, datos):
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + '.tmp')
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2),
                        encoding='utf-8')
    os.replace(temporal, ruta)


# --- Gestor de muestras --------------------------------------------------
class GestorMuestrasWake:
    """Muestras locales en `data_dir/wake-muestras/{positivas,negativas}`.

    Cada muestra es un WAV normalizado a 16 kHz mono int16 más un
    JSON hermano con fecha, duración, RMS, pico y clipping."""

    def __init__(self, data_dir=None):
        self.data_dir = _directorio(data_dir)
        self.raiz = self.data_dir / DIR_MUESTRAS
        self._dirs = {
            'positiva': self.raiz / 'positivas',
            'negativa': self.raiz / 'negativas',
        }

    # -- guardar --
    def guardar_muestra(self, origen, tipo='positiva', etiqueta=None,
                        fuente='real'):
        """Valida y guarda; devuelve {'ok': bool, ...} sin fingir.

        `origen`: ruta a un WAV o bytes WAV. Si no valida, no se
        escribe nada y `errores` explica por qué."""
        if tipo not in TIPOS:
            return {'ok': False,
                    'errores': [f'Tipo desconocido: {tipo!r} '
                                f'(usa {TIPOS}).']}
        validacion = validar_wav(origen)
        if not validacion['valido']:
            return {'ok': False, 'errores': validacion['errores'],
                    'validacion': validacion}
        muestras, rate, canales = _leer_wav(origen)
        normalizadas = _remuestrear(muestras, rate)
        metricas = _metricas_audio(normalizadas, SAMPLE_RATE)
        identificador = (datetime.now(timezone.utc)
                         .strftime('%Y%m%dT%H%M%S')
                         + '-' + uuid.uuid4().hex[:8])
        destino_dir = self._dirs[tipo]
        ruta_wav = destino_dir / f'{identificador}.wav'
        _escribir_wav(ruta_wav, normalizadas)
        metadatos = {
            'id': identificador,
            'tipo': tipo,
            'etiqueta': etiqueta or ('Mateo' if tipo == 'positiva'
                                     else 'negativa'),
            'fuente': fuente,
            'fecha': _ahora_iso(),
            'archivo': ruta_wav.name,
            'sample_rate': SAMPLE_RATE,
            'sample_rate_original': rate,
            'canales_original': canales,
            **metricas,
        }
        _escribir_json(ruta_wav.with_suffix('.json'), metadatos)
        return {'ok': True, 'muestra': metadatos,
                'ruta': str(ruta_wav),
                'advertencias': validacion['advertencias']}

    def guardar_positiva(self, origen, etiqueta='Mateo', fuente='real'):
        return self.guardar_muestra(origen, 'positiva', etiqueta, fuente)

    def guardar_negativa(self, origen, etiqueta='negativa', fuente='real'):
        return self.guardar_muestra(origen, 'negativa', etiqueta, fuente)

    # -- listar / contar --
    def listar(self, tipo=None):
        """Metadatos de las muestras guardadas (todas o de un tipo)."""
        tipos = [tipo] if tipo in TIPOS else list(TIPOS)
        salida = []
        for t in tipos:
            carpeta = self._dirs[t]
            if not carpeta.is_dir():
                continue
            for ruta_wav in sorted(carpeta.glob('*.wav')):
                meta = None
                ruta_json = ruta_wav.with_suffix('.json')
                if ruta_json.is_file():
                    try:
                        meta = json.loads(
                            ruta_json.read_text(encoding='utf-8'))
                    except (OSError, ValueError):
                        meta = None
                if not isinstance(meta, dict):
                    # WAV copiado a mano sin JSON: se describe tal cual.
                    v = validar_wav(ruta_wav)
                    meta = {'id': ruta_wav.stem, 'tipo': t,
                            'etiqueta': None, 'fuente': 'desconocida',
                            'fecha': None, 'archivo': ruta_wav.name,
                            **(v['metricas'] or {})}
                meta = dict(meta)
                meta['ruta'] = str(ruta_wav)
                salida.append(meta)
        return salida

    def conteos(self):
        conteo = {}
        for t, carpeta in self._dirs.items():
            conteo[t + 's'] = (len(list(carpeta.glob('*.wav')))
                               if carpeta.is_dir() else 0)
        conteo['total'] = conteo['positivas'] + conteo['negativas']
        return conteo

    # -- borrar --
    def borrar_muestra(self, identificador):
        """Borra una muestra por id, nombre o ruta dentro del gestor.

        Nunca borra fuera de `wake-muestras/`: una ruta externa se
        rechaza y el archivo queda intacto."""
        if not identificador:
            return {'ok': False, 'error': 'Identificador vacío.'}
        candidato = Path(str(identificador))
        rutas = []
        if candidato.suffix == '.wav' or candidato.parent != Path('.'):
            rutas.append(candidato)
        else:
            for carpeta in self._dirs.values():
                rutas.append(carpeta / f'{identificador}.wav')
        for ruta in rutas:
            try:
                resuelta = ruta.resolve()
            except OSError:
                continue
            dentro = any(resuelta.parent == carpeta.resolve()
                         for carpeta in self._dirs.values())
            if not dentro:
                return {'ok': False,
                        'error': 'La ruta está fuera de las muestras '
                                 'de wake word; no se borra nada.'}
            if resuelta.is_file():
                resuelta.unlink()
                resuelta.with_suffix('.json').unlink(missing_ok=True)
                return {'ok': True, 'borrada': str(resuelta)}
        return {'ok': False, 'error': 'Muestra no encontrada.'}

    def borrar_todas(self, tipo=None):
        tipos = [tipo] if tipo in TIPOS else list(TIPOS)
        borradas = 0
        for t in tipos:
            carpeta = self._dirs[t]
            if not carpeta.is_dir():
                continue
            for ruta_wav in carpeta.glob('*.wav'):
                ruta_wav.unlink(missing_ok=True)
                ruta_wav.with_suffix('.json').unlink(missing_ok=True)
                borradas += 1
        return {'ok': True, 'borradas': borradas}

    # -- sintéticas --
    def generar_sinteticas(self, texto='Mateo', cantidad=10,
                           sintetizador=None):
        """Genera positivas sintéticas con el sintetizador inyectado.

        Contrato del sintetizador (p. ej. Piper ya instalado): un
        callable `sintetizador(texto, ruta_destino)` que escribe un
        WAV en `ruta_destino` y devuelve la ruta o None; también vale
        que devuelva los bytes del WAV. Cada muestra se varía de
        verdad con stdlib: remuestreo leve (velocidad y tono a la
        vez), ganancia y ruido gaussiano suave determinista. Sin
        sintetizador devuelve error honesto y no crea nada."""
        if sintetizador is None:
            return {'ok': False, 'generadas': 0, 'rutas': [],
                    'error': 'Sin sintetizador (Piper) disponible: no '
                             'se genera ninguna muestra sintética.'}
        if not texto or not str(texto).strip():
            return {'ok': False, 'generadas': 0, 'rutas': [],
                    'error': 'Texto vacío.'}
        if not isinstance(cantidad, int) or not 1 <= cantidad <= 500:
            return {'ok': False, 'generadas': 0, 'rutas': [],
                    'error': 'cantidad debe ser un entero entre 1 y 500.'}
        variaciones = [(1.00, 1.00, 0.000), (0.92, 0.90, 0.002),
                       (1.08, 1.00, 0.004), (0.97, 0.85, 0.001),
                       (1.04, 0.95, 0.003), (0.89, 0.80, 0.005),
                       (1.11, 0.92, 0.002), (1.00, 0.75, 0.006)]
        rutas, errores = [], []
        carpeta_tmp = self.raiz / '.sinteticas-tmp'
        carpeta_tmp.mkdir(parents=True, exist_ok=True)
        for i in range(cantidad):
            temporal = carpeta_tmp / f'sintetica-{i}.wav'
            try:
                resultado = sintetizador(str(texto), temporal)
                if isinstance(resultado, (bytes, bytearray)):
                    origen = bytes(resultado)
                elif resultado is not None and Path(resultado).is_file():
                    origen = Path(resultado)
                elif temporal.is_file():
                    origen = temporal
                else:
                    raise ValueError(
                        'El sintetizador no produjo ningún WAV.')
                muestras, rate, _ = _leer_wav(origen)
                base = _remuestrear(muestras, rate)
                factor, ganancia, ruido = variaciones[i % len(variaciones)]
                # Que la variación no saque la duración del rango.
                duracion = len(base) / SAMPLE_RATE / factor
                if duracion > DURACION_MAX_S - 0.05:
                    factor = len(base) / SAMPLE_RATE / (DURACION_MAX_S - 0.05)
                elif duracion < DURACION_MIN_S + 0.02:
                    factor = len(base) / SAMPLE_RATE / (DURACION_MIN_S + 0.02)
                variadas = _remuestrear(base, round(SAMPLE_RATE * factor))
                azar = random.Random(1727 + i)
                variadas = [max(-0.98, min(0.98,
                                           v * ganancia
                                           + azar.gauss(0, ruido)))
                            for v in variadas]
                destino = carpeta_tmp / f'variada-{i}.wav'
                _escribir_wav(destino, variadas)
                guardada = self.guardar_muestra(
                    destino, 'positiva', etiqueta=str(texto),
                    fuente='sintetica')
                if guardada['ok']:
                    rutas.append(guardada['ruta'])
                else:
                    errores.append(
                        f"Muestra {i}: {'; '.join(guardada['errores'])}")
            except Exception as exc:  # el sintetizador es código ajeno
                errores.append(f'Muestra {i}: {exc}')
            finally:
                temporal.unlink(missing_ok=True)
                (carpeta_tmp / f'variada-{i}.wav').unlink(missing_ok=True)
        return {'ok': bool(rutas) and not errores,
                'generadas': len(rutas), 'rutas': rutas,
                'errores': errores,
                'error': ('; '.join(errores) if errores else None)}


def generar_sinteticas(data_dir=None, texto='Mateo', cantidad=10,
                       sintetizador=None):
    """Atajo de módulo sobre `GestorMuestrasWake.generar_sinteticas`."""
    return GestorMuestrasWake(data_dir).generar_sinteticas(
        texto=texto, cantidad=cantidad, sintetizador=sintetizador)


# --- Estado y entrenamiento ----------------------------------------------
def _dependencias(importador=None):
    """{módulo: bool} sin importar lo pesado si se puede evitar."""
    estado = {}
    for modulo in DEPENDENCIAS_ENTRENAMIENTO:
        try:
            if importador is not None:
                importador(modulo)
            else:
                import importlib.util
                if importlib.util.find_spec(modulo) is None:
                    raise ImportError(modulo)
            estado[modulo] = True
        except Exception:
            estado[modulo] = False
    return estado


def _ruta_config(data_dir):
    base = _directorio(data_dir)
    for candidata in (base / DIR_ENTRENAMIENTO / 'custom_model.yml',
                      base / DIR_ENTRENAMIENTO / 'custom_model.yaml',
                      base / 'custom_model.yml',
                      base / 'custom_model.yaml'):
        if candidata.is_file():
            return candidata
    return None


def estado_entrenamiento(data_dir=None, importador=None):
    """Qué hay y qué falta para entrenar de verdad, sin entrenar."""
    base = _directorio(data_dir)
    conteos = GestorMuestrasWake(base).conteos()
    dependencias = _dependencias(importador)
    faltantes = [m for m, ok in dependencias.items() if not ok]
    config = _ruta_config(base)
    modelo = ruta_modelo(base)
    razones = []
    if faltantes:
        razones.append('Faltan dependencias de entrenamiento: '
                       + ', '.join(faltantes) + '.')
    if conteos['positivas'] < MIN_POSITIVAS:
        razones.append(f"Solo hay {conteos['positivas']} muestras "
                       f'positivas locales (mínimo {MIN_POSITIVAS} '
                       'para validar y calibrar).')
    if conteos['negativas'] < MIN_NEGATIVAS:
        razones.append(f"Solo hay {conteos['negativas']} muestras "
                       f'negativas locales (mínimo {MIN_NEGATIVAS}).')
    if config is None:
        razones.append('Falta la configuración de entrenamiento '
                       f'{DIR_ENTRENAMIENTO}/custom_model.yml con '
                       'los datos reales (Piper, fondo, negativos).')
    advertencias = []
    if sys.platform.startswith('win'):
        advertencias.append(
            'El entrenamiento automático oficial solo está soportado '
            'en Linux por Piper; en Windows lo normal es entrenar en '
            'Linux/WSL2/Colab y traer el .onnx resultante.')
    return {
        'muestras': conteos,
        'modelo_existe': modelo.is_file(),
        'ruta_modelo': str(modelo),
        'dependencias': dependencias,
        'dependencias_faltantes': faltantes,
        'dependencias_ok': not faltantes,
        'muestras_ok': (conteos['positivas'] >= MIN_POSITIVAS
                        and conteos['negativas'] >= MIN_NEGATIVAS),
        'config_existe': config is not None,
        'ruta_config': str(config) if config else None,
        'listo_para_entrenar': not razones,
        'razones': razones,
        'advertencias': advertencias,
        'pasos': list(_PASOS_ENTRENAMIENTO),
    }


def _valor_yaml(texto, clave):
    coincidencia = re.search(
        rf'^\s*{re.escape(clave)}\s*:\s*["\']?([^"\'#\n]+?)["\']?\s*$',
        texto, re.MULTILINE)
    return coincidencia.group(1).strip() if coincidencia else None


def entrenar(data_dir=None, importador=None, ejecutor=None, umbral=None):
    """Entrena SOLO si puede de verdad; si no, ok=False y sin modelo.

    Con dependencias, muestras y configuración presentes ejecuta el
    entrenador oficial (`python -m openwakeword.train
    --training_config … --generate_clips --augment_clips
    --train_model`). Solo si ese proceso termina bien y aparece un
    `.onnx` nuevo en la salida declarada por la configuración se
    copia a `DATA/jarvis-mateo.onnx` y se escriben metadatos con
    umbral conservador. `ejecutor(comando) -> código` es inyectable
    para tests del orquestador."""
    base = _directorio(data_dir)
    estado = estado_entrenamiento(base, importador=importador)
    if not estado['listo_para_entrenar']:
        return {'ok': False, 'modelo_creado': False,
                'ruta_modelo': estado['ruta_modelo'],
                'modelo_existente': estado['modelo_existe'],
                'faltantes': estado['dependencias_faltantes'],
                'razones': estado['razones'],
                'advertencias': estado['advertencias'],
                'pasos': estado['pasos'],
                'error': 'No se puede entrenar todavía: '
                         + ' '.join(estado['razones'])}
    config = Path(estado['ruta_config'])
    texto_config = config.read_text(encoding='utf-8', errors='replace')
    nombre = _valor_yaml(texto_config, 'model_name') or 'jarvis-mateo'
    salida = _valor_yaml(texto_config, 'output_dir')
    carpeta_salida = (Path(salida) if salida else config.parent)
    if not carpeta_salida.is_absolute():
        carpeta_salida = (config.parent / carpeta_salida).resolve()
    esperados = [carpeta_salida / f'{nombre}.onnx',
                 config.parent / f'{nombre}.onnx',
                 base / f'{nombre}.onnx']
    antes = {str(p): (p.stat().st_mtime_ns, p.stat().st_size)
             if p.is_file() else None for p in esperados}
    comando = [sys.executable, '-m', 'openwakeword.train',
               '--training_config', str(config),
               '--generate_clips', '--augment_clips', '--train_model']
    try:
        if ejecutor is not None:
            codigo = ejecutor(comando)
            codigo = getattr(codigo, 'returncode', codigo)
        else:
            codigo = proceso.run(comando, check=False).returncode
    except Exception as exc:
        return {'ok': False, 'modelo_creado': False,
                'ruta_modelo': estado['ruta_modelo'],
                'error': f'El entrenador no pudo ejecutarse: {exc}',
                'pasos': estado['pasos']}
    if codigo != 0:
        return {'ok': False, 'modelo_creado': False,
                'ruta_modelo': estado['ruta_modelo'],
                'error': f'openwakeword.train terminó con código '
                         f'{codigo}; no se declara ningún modelo.',
                'pasos': estado['pasos']}
    producido = None
    for ruta in esperados:
        if not ruta.is_file() or ruta.stat().st_size < 1024:
            continue
        firma = (ruta.stat().st_mtime_ns, ruta.stat().st_size)
        if antes[str(ruta)] != firma:
            producido = ruta
            break
    if producido is None:
        return {'ok': False, 'modelo_creado': False,
                'ruta_modelo': estado['ruta_modelo'],
                'error': 'El entrenador terminó sin producir un .onnx '
                         'nuevo en la salida de la configuración; '
                         'no se finge ningún modelo.',
                'pasos': estado['pasos']}
    destino = ruta_modelo(base)
    destino.parent.mkdir(parents=True, exist_ok=True)
    if producido.resolve() != destino.resolve():
        temporal = destino.with_name(destino.name + '.tmp')
        temporal.write_bytes(producido.read_bytes())
        os.replace(temporal, destino)
    if umbral is None:
        calibracion = leer_calibracion(base)
        umbral = (calibracion['umbral'] if calibracion
                  else UMBRAL_CONSERVADOR)
    umbral = max(UMBRAL_DEFECTO, min(0.99, float(umbral)))
    metadatos = {
        'modelo': NOMBRE_MODELO,
        'palabra': 'Mateo',
        'umbral': umbral,
        'fecha_entrenamiento': _ahora_iso(),
        'muestras_locales': estado['muestras'],
        'config': str(config),
        'origen': str(producido),
    }
    _escribir_json(base / NOMBRE_METADATOS_MODELO, metadatos)
    return {'ok': True, 'modelo_creado': True,
            'ruta_modelo': str(destino), 'umbral': umbral,
            'metadatos': metadatos}


# --- Calibración del umbral ----------------------------------------------
def calibrar_umbral(puntuaciones_pos, puntuaciones_neg, data_dir=None,
                    guardar=False):
    """Umbral conservador: primero minimizar falsos positivos.

    Entre los candidatos (mínimo el 0.5 oficial, puntos medios entre
    puntuaciones y un margen sobre el negativo más alto) se elige el
    de menor tasa de falsos positivos; a igualdad, mayor recall y
    luego el umbral más bajo (más margen para voces futuras). Nunca
    se elige un umbral que deje el recall a cero si otro detecta
    algo. Devuelve umbral y métricas completas."""
    try:
        pos = [float(v) for v in puntuaciones_pos]
        neg = [float(v) for v in puntuaciones_neg]
    except (TypeError, ValueError):
        return {'ok': False, 'umbral': None,
                'error': 'Las puntuaciones deben ser números.'}
    if not pos or not neg:
        return {'ok': False, 'umbral': None,
                'error': 'Hacen falta puntuaciones positivas y '
                         'negativas para calibrar.'}
    if any(not math.isfinite(v) or not 0.0 <= v <= 1.0
           for v in pos + neg):
        return {'ok': False, 'umbral': None,
                'error': 'Las puntuaciones deben estar entre 0 y 1.'}
    unicas = sorted(set(pos + neg))
    candidatos = {UMBRAL_DEFECTO, 0.99,
                  min(0.99, max(neg) + 0.01)}
    for a, b in zip(unicas, unicas[1:]):
        candidatos.add((a + b) / 2)
    mejor = None
    for umbral in sorted(c for c in candidatos
                         if UMBRAL_DEFECTO <= c <= 0.99):
        tp = sum(1 for v in pos if v >= umbral)
        fp = sum(1 for v in neg if v >= umbral)
        clave = (tp == 0, fp / len(neg), -tp / len(pos), umbral)
        if mejor is None or clave < mejor[0]:
            mejor = (clave, umbral, tp, fp)
    _, umbral, tp, fp = mejor
    fn, tn = len(pos) - tp, len(neg) - fp
    metricas = {
        'verdaderos_positivos': tp, 'falsos_positivos': fp,
        'falsos_negativos': fn, 'verdaderos_negativos': tn,
        'n_positivas': len(pos), 'n_negativas': len(neg),
        'recall': round(tp / len(pos), 4),
        'tasa_falsos_positivos': round(fp / len(neg), 4),
        'precision': round(tp / (tp + fp), 4) if tp + fp else None,
        'exactitud': round((tp + tn) / (len(pos) + len(neg)), 4),
    }
    resultado = {'ok': True, 'umbral': round(umbral, 4),
                 'metricas': metricas, 'fecha': _ahora_iso()}
    if guardar:
        resultado['ruta_calibracion'] = guardar_calibracion(
            data_dir, resultado)
    return resultado


def guardar_calibracion(data_dir, calibracion):
    """Guarda la calibración donde `wake_word` puede consumirla."""
    if not calibracion or not calibracion.get('ok'):
        raise ValueError('No se guarda una calibración inválida.')
    ruta = _directorio(data_dir) / NOMBRE_CALIBRACION
    _escribir_json(ruta, {
        'umbral': float(calibracion['umbral']),
        'metricas': calibracion.get('metricas'),
        'fecha': calibracion.get('fecha') or _ahora_iso(),
        'modelo': NOMBRE_MODELO,
    })
    return str(ruta)


def leer_calibracion(data_dir=None):
    """Calibración guardada o None si no hay o está corrupta."""
    ruta = _directorio(data_dir) / NOMBRE_CALIBRACION
    try:
        datos = json.loads(ruta.read_text(encoding='utf-8'))
        umbral = float(datos['umbral'])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not 0.0 < umbral <= 1.0:
        return None
    datos['umbral'] = umbral
    return datos


def umbral_calibrado(data_dir=None, defecto=UMBRAL_DEFECTO):
    """Umbral para `DetectorWakeWord(umbral=...)`: calibrado o defecto."""
    calibracion = leer_calibracion(data_dir)
    return calibracion['umbral'] if calibracion else float(defecto)
