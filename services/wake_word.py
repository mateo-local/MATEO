"""Palabra de activación instantánea «MATEO» — motor (1.7.26).

Hasta 1.7.25 la activación se detectaba sobre la transcripción de
Whisper: fiable y 100 % local, pero llega al final de la frase. El
estándar de la comunidad para despertar al instante es openWakeWord
(Apache 2.0): un modelo ONNX diminuto que escucha el audio crudo y
dispara en ~80 ms sin transcribir nada.

Lo que falta para activarlo, dicho claro: un modelo entrenado para la
palabra «MATEO». Los modelos preentrenados de openWakeWord («hey
jarvis»…) son CC BY-NC-SA (no comerciales) y además no son la palabra
de Mateo, así que NO se usan. Entrenar el propio exige la tubería de
entrenamiento oficial (muestras sintéticas con Piper, aumento con
ruido/respuestas de sala, embeddings y clasificador): es un trabajo
de una sesión dedicada con descargas de datasets, no algo que se
pueda empaquetar a ciegas sin probarlo con la voz real de Mateo —un
modelo mal entrenado despertaría con la tele o no despertaría nunca,
peor que la detección actual—.

Por eso esta versión deja el motor integrado y listo: si en
`DATA/jarvis-mateo.onnx` existe un modelo propio y el runtime
(openwakeword + onnxruntime) está disponible, el controlador lo usa
y despierta al instante; si no, se sigue con la detección sobre
transcripción de siempre y `estado_wake_instantaneo()` explica qué
falta. Nada se descarga solo y ningún audio sale del equipo.
"""
from __future__ import annotations

import array
from pathlib import Path

from core.config import DATA

# Modelo propio entrenado (cuando exista). Nunca un preentrenado NC.
NOMBRE_MODELO = 'jarvis-mateo.onnx'
UMBRAL_DEFECTO = 0.5


def ruta_modelo(data_dir=None):
    return Path(data_dir or DATA) / NOMBRE_MODELO


def estado_wake_instantaneo(data_dir=None, importador=None):
    """{'disponible': bool, 'motivo': str} sin cargar nada pesado.

    `importador` es inyectable para tests: recibe el nombre del módulo
    y devuelve el módulo o lanza ImportError."""
    if importador is None:
        import importlib
        importador = importlib.import_module
    modelo = ruta_modelo(data_dir)
    if not modelo.exists():
        return {
            'disponible': False,
            'motivo': ('Sin modelo de palabra propio entrenado '
                       f'({NOMBRE_MODELO}): se detecta «MATEO» sobre la '
                       'transcripción local, como hasta ahora.'),
        }
    for modulo in ('openwakeword', 'onnxruntime', 'numpy'):
        try:
            importador(modulo)
        except Exception:
            return {
                'disponible': False,
                'motivo': (f'Falta el runtime {modulo} para la '
                           'activación instantánea; se sigue con la '
                           'detección sobre transcripción.'),
            }
    return {'disponible': True,
            'motivo': 'Activación instantánea «MATEO» disponible.'}


class DetectorWakeWord:
    """Envuelve openWakeWord con la interfaz que usa el controlador:
    `feed(chunk_bytes)` -> True si la palabra acaba de sonar.

    El audio llega en trozos int16 mono a 16 kHz (el formato del
    grabador). El modelo se carga perezosamente en el primer `feed`;
    cualquier fallo de carga deja el detector inerte (`disponible`
    False) y el controlador sigue con la detección por transcripción:
    la activación instantánea es una mejora, nunca un punto de fallo.
    `modelo` es inyectable para tests (objeto con `predict(array)` que
    devuelve dict nombre->puntuación, como openWakeWord)."""

    def __init__(self, data_dir=None, umbral=UMBRAL_DEFECTO, modelo=None):
        self._ruta = ruta_modelo(data_dir)
        self._umbral = float(umbral)
        self._modelo = modelo
        self._fallo = False
        self.ultima_puntuacion = 0.0

    @property
    def disponible(self):
        if self._fallo:
            return False
        return self._modelo is not None or self._ruta.exists()

    def _cargar(self):
        if self._modelo is not None or self._fallo:
            return self._modelo
        try:
            from openwakeword.model import Model
            self._modelo = Model(
                wakeword_models=[str(self._ruta)],
                inference_framework='onnx')
        except Exception:
            self._fallo = True
            self._modelo = None
        return self._modelo

    def feed(self, chunk):
        """True si «MATEO» sonó en este trozo. Nunca lanza."""
        modelo = self._cargar()
        if modelo is None:
            return False
        try:
            muestras = array.array('h')
            datos = bytes(chunk or b'')
            muestras.frombytes(datos[:len(datos) // 2 * 2])
            if not muestras:
                return False
            try:
                import numpy
                entrada = numpy.frombuffer(muestras.tobytes(),
                                           dtype=numpy.int16)
            except Exception:
                entrada = list(muestras)
            puntuaciones = modelo.predict(entrada) or {}
            mejor = max((float(v) for v in puntuaciones.values()),
                        default=0.0)
            self.ultima_puntuacion = mejor
            return mejor >= self._umbral
        except Exception:
            return False

    def reset(self):
        """Limpia el búfer interno del modelo tras despertar, para que
        la misma palabra no dispare dos veces."""
        modelo = self._modelo
        if modelo is not None:
            try:
                modelo.reset()
            except Exception:
                pass
