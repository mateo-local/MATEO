"""Detector ligero de la palabra «Mateo» — entrenable en Windows
sin openWakeWord (1.7.29).

El problema, dicho claro (ver `services/wake_entrenamiento.py`):
entrenar un modelo openWakeWord de verdad exige Linux/WSL, PyTorch
y datasets de decenas de GB, y sus modelos preentrenados son
CC BY-NC-SA y no se usan. Mientras tanto Mateo está en Windows y
quiere que Jarvis despierte al decir «Mateo» sin esperar a la
transcripción.

Esto es la vía honesta y pequeña: un clasificador clásico entrenado
SOLO con la voz de Mateo en su equipo.

· Características MFCC-lite propias, solo con la stdlib (`math`,
  `array`): pre-énfasis, ventanas de 25 ms cada 10 ms, FFT radix-2
  escrita aquí, banco de 26 filtros mel, log y DCT. Sin numpy
  obligatorio: funciona igual con él o sin él, porque ni lo importa.
· La palabra se resume en 8 tramos temporales de MFCC (la
  trayectoria de formantes de «ma-te-o» en orden) más la dispersión
  global y la duración. Recorte por energía antes de medir: el
  silencio de antes y después no cuenta como parte de la palabra.
· Clasificador de centroides estandarizados: distancia a la media
  de las positivas contra distancia a la media de las negativas,
  con puerta de distancia —si el audio está lejos de todo lo
  entrenado como «Mateo» (ruido, tele, otra voz), la puntuación se
  capa por debajo del umbral aunque se parezca «más» a positivo que
  a negativo—. Umbral conservador (0.65) por defecto.
· El modelo es un JSON local (`DATA/jarvis-mateo-ligero.json`) con
  centroides y conteos. Sin entrenar no hay modelo, `disponible`
  es False y `feed()` nunca dispara: ningún modelo falso, nada
  CC BY-NC-SA, ningún audio sale del equipo.

Límites honestos frente a openWakeWord: esto NO es una red
neuronal entrenada con miles de voces y ruido. Es un clasificador
de la voz de una persona en una habitación: con la tele alta, otra
persona diciendo «Mateo» o Mateo lejos del micrófono puede fallar
en los dos sentidos. Por eso el umbral es conservador, la sesión
guiada pide negativas de ambiente/tele/otras palabras, y la
detección sobre transcripción sigue existiendo como respaldo. Si
algún día se entrena el modelo openWakeWord propio, este detector
se retira y ya.
"""
from __future__ import annotations

import array
import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from core.config import DATA
from services.wake_entrenamiento import (RMS_MINIMO, _leer_wav,
                                         _remuestrear, validar_wav)

NOMBRE_MODELO = 'jarvis-mateo-ligero.json'
SAMPLE_RATE = 16000
UMBRAL_DEFECTO = 0.65       # conservador: mejor no despertar que
                            # despertar con la tele
MIN_POSITIVAS = 3           # mínimo para entrenar algo
MIN_NEGATIVAS = 3
RECOMENDADAS = 10           # lo que pide la sesión guiada
_DURACION_MIN_S = 0.3       # mismos límites que wake_entrenamiento
_DURACION_MAX_S = 2.0
_VENTANA_S = 1.5            # búfer deslizante de feed()
_MIN_VENTANA_MUESTRAS = int(0.35 * SAMPLE_RATE)
_EVALUAR_CADA = 2000        # muestras nuevas entre evaluaciones
_REFRACTARIO = SAMPLE_RATE  # 1 s sin re-disparar tras despertar
_TRAMOS = 8                 # tramos temporales de la palabra
_COEFICIENTES = 12          # MFCC sin el c0 (energía)
_DIMENSIONES = _TRAMOS * _COEFICIENTES + _COEFICIENTES + 1


def ruta_modelo(data_dir=None):
    return Path(data_dir or DATA) / NOMBRE_MODELO


def sesion_guiada_pasos():
    """Pasos de la sesión guiada de entrenamiento, para que la UI
    los pinte tal cual: grabar positivas, grabar negativas,
    entrenar y probar. Cantidades recomendadas, no mágicas: con
    menos de `MIN_POSITIVAS`/`MIN_NEGATIVAS` no se entrena."""
    return [
        {'numero': 1, 'titulo': 'Prepara el ambiente',
         'descripcion': 'Quédate donde sueles hablarle a Jarvis, '
                        'con el micrófono de siempre y el ruido '
                        'normal de la habitación.',
         'cantidad': None},
        {'numero': 2, 'titulo': 'Graba «Mateo»',
         'descripcion': 'Di «Mateo» como lo dirías para despertar '
                        'a Jarvis, variando un poco el tono y la '
                        'distancia. Cada muestra, de 0,3 a 2 '
                        'segundos.',
         'cantidad': RECOMENDADAS},
        {'numero': 3, 'titulo': 'Graba lo que NO es «Mateo»',
         'descripcion': 'Otras palabras parecidas («mate», '
                        '«teatro», tu nombre en una frase), '
                        'silencio de la habitación y, si suele '
                        'haberla, la tele o música de fondo.',
         'cantidad': RECOMENDADAS},
        {'numero': 4, 'titulo': 'Entrena',
         'descripcion': 'El detector aprende solo de tus '
                        'grabaciones, en tu equipo. Nada se sube '
                        'a ningún sitio.',
         'cantidad': None},
        {'numero': 5, 'titulo': 'Prueba',
         'descripcion': 'Di «Mateo» y comprueba que despierta; '
                        'luego habla normal un rato y comprueba '
                        'que no despierta solo. Si falla, graba '
                        'más muestras de lo que falló y reentrena.',
         'cantidad': None},
    ]


# ------------------------------------------------- MFCC-lite (stdlib)
def _fft(valores):
    """FFT radix-2 iterativa sobre complejos. `len(valores)` debe
    ser potencia de 2 (aquí, 512)."""
    n = len(valores)
    salida = list(valores)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            salida[i], salida[j] = salida[j], salida[i]
    longitud = 2
    while longitud <= n:
        angulo = -2.0 * math.pi / longitud
        paso = complex(math.cos(angulo), math.sin(angulo))
        mitad = longitud // 2
        for inicio in range(0, n, longitud):
            factor = 1.0 + 0.0j
            for k in range(mitad):
                par = salida[inicio + k]
                impar = salida[inicio + k + mitad] * factor
                salida[inicio + k] = par + impar
                salida[inicio + k + mitad] = par - impar
                factor *= paso
        longitud *= 2
    return salida


_FILTROS_MEL = None


def _filtros_mel(n_fft=512, n_filtros=26, f_min=80.0, f_max=7600.0):
    """Banco mel disperso: lista de filtros, cada uno lista de
    (bin, peso). Se construye una vez."""
    global _FILTROS_MEL
    if _FILTROS_MEL is not None:
        return _FILTROS_MEL

    def a_mel(f):
        return 2595.0 * math.log10(1.0 + f / 700.0)

    def a_hz(m):
        return 700.0 * (10.0 ** (m / 2595.0) - 1.0)

    mel_min, mel_max = a_mel(f_min), a_mel(f_max)
    puntos = [a_hz(mel_min + (mel_max - mel_min) * i / (n_filtros + 1))
              for i in range(n_filtros + 2)]
    bins = [int(math.floor((n_fft + 1) * f / SAMPLE_RATE))
            for f in puntos]
    filtros = []
    for m in range(1, n_filtros + 1):
        izquierda, centro, derecha = bins[m - 1], bins[m], bins[m + 1]
        filtro = []
        for b in range(izquierda, derecha):
            if b < 0 or b > n_fft // 2:
                continue
            if b <= centro:
                peso = ((b - izquierda) / (centro - izquierda)
                        if centro > izquierda else 0.0)
            else:
                peso = ((derecha - b) / (derecha - centro)
                        if derecha > centro else 0.0)
            if peso > 0:
                filtro.append((b, peso))
        filtros.append(filtro)
    _FILTROS_MEL = filtros
    return filtros


def _segmento_con_voz(muestras):
    """(segmento, duracion_voz_s) recortando el silencio de los
    extremos por energía, o (None, 0.0) si todo es silencio."""
    paso = SAMPLE_RATE // 100  # tramas de 10 ms
    n_tramas = len(muestras) // paso
    if n_tramas < 1:
        return None, 0.0
    rms = []
    for i in range(n_tramas):
        trama = muestras[i * paso:(i + 1) * paso]
        rms.append(math.sqrt(sum(v * v for v in trama) / paso))
    maximo = max(rms)
    if maximo < RMS_MINIMO:
        return None, 0.0
    umbral = max(0.008, maximo * 0.18)
    activas = [i for i, valor in enumerate(rms) if valor >= umbral]
    primera, ultima = activas[0], activas[-1]
    duracion = (ultima - primera + 1) * paso / SAMPLE_RATE
    desde = max(0, (primera - 2) * paso)
    hasta = min(len(muestras), (ultima + 3) * paso)
    return muestras[desde:hasta], duracion


def _mfcc_por_trama(segmento):
    """Lista de vectores MFCC (12, sin c0), uno por trama de 25 ms
    cada 10 ms."""
    ventana = int(0.025 * SAMPLE_RATE)   # 400
    salto = int(0.010 * SAMPLE_RATE)     # 160
    n_fft = 512
    # Pre-énfasis: realza los formantes frente al fundamental.
    enfasis = [segmento[0]] + [segmento[i] - 0.97 * segmento[i - 1]
                               for i in range(1, len(segmento))]
    if len(enfasis) < ventana:
        enfasis = enfasis + [0.0] * (ventana - len(enfasis))
    hann = [0.5 - 0.5 * math.cos(2.0 * math.pi * i / (ventana - 1))
            for i in range(ventana)]
    filtros = _filtros_mel(n_fft)
    vectores = []
    inicio = 0
    while inicio + ventana <= len(enfasis):
        trama = [enfasis[inicio + i] * hann[i] for i in range(ventana)]
        espectro = _fft([complex(v, 0.0) for v in trama]
                        + [0.0j] * (n_fft - ventana))
        potencia = [(c.real * c.real + c.imag * c.imag) / n_fft
                    for c in espectro[:n_fft // 2 + 1]]
        log_energias = []
        for filtro in filtros:
            energia = sum(potencia[b] * peso for b, peso in filtro)
            log_energias.append(math.log(max(energia, 1e-10)))
        coeficientes = []
        for k in range(1, _COEFICIENTES + 1):
            suma = sum(log_energias[n]
                       * math.cos(math.pi * k * (n + 0.5)
                                  / len(log_energias))
                       for n in range(len(log_energias)))
            coeficientes.append(suma)
        vectores.append(coeficientes)
        inicio += salto
    return vectores


def extraer_features(muestras, sample_rate=SAMPLE_RATE):
    """Vector de características de una muestra (float -1..1, o
    enteros int16 si algún valor pasa de 1), o None si es silencio
    o demasiado corta para ser una palabra. Dimensión fija:
    8 tramos × 12 MFCC + dispersión global (12) + log duración."""
    valores = [float(v) for v in (muestras or [])]
    if not valores:
        return None
    if max(abs(v) for v in valores) > 1.5:
        valores = [v / 32768.0 for v in valores]
    if sample_rate != SAMPLE_RATE:
        valores = _remuestrear(valores, int(sample_rate), SAMPLE_RATE)
    segmento, duracion = _segmento_con_voz(valores)
    if segmento is None or duracion < 0.12:
        return None
    tramas = _mfcc_por_trama(segmento)
    if not tramas:
        return None
    features = []
    for tramo in range(_TRAMOS):
        desde = tramo * len(tramas) // _TRAMOS
        hasta = max(desde + 1, (tramo + 1) * len(tramas) // _TRAMOS)
        trozo = tramas[desde:hasta]
        for k in range(_COEFICIENTES):
            features.append(sum(v[k] for v in trozo) / len(trozo))
    for k in range(_COEFICIENTES):
        media = sum(v[k] for v in tramas) / len(tramas)
        varianza = sum((v[k] - media) ** 2 for v in tramas) \
            / len(tramas)
        features.append(math.sqrt(varianza))
    features.append(math.log(max(duracion, 0.01)))
    return features


# ------------------------------------------------------------ detector
def _a_muestras(entrada):
    """Audio de entrada a lista float -1..1 a 16 kHz, o None.
    Acepta bytes int16 (el formato de `feed`), bytes WAV (cabecera
    RIFF), lista/array de enteros int16 o de floats."""
    if entrada is None:
        return None
    if isinstance(entrada, (bytes, bytearray)):
        datos = bytes(entrada)
        if datos[:4] == b'RIFF':
            try:
                muestras, rate, _canales = _leer_wav(datos)
            except (ValueError, OSError):
                return None
            return _remuestrear(muestras, rate, SAMPLE_RATE) \
                if rate != SAMPLE_RATE else muestras
        enteros = array.array('h')
        enteros.frombytes(datos[:len(datos) // 2 * 2])
        if sys.byteorder == 'big':
            enteros.byteswap()
        return [v / 32768.0 for v in enteros]
    try:
        valores = list(entrada)
    except TypeError:
        return None
    if not valores:
        return []
    try:
        numeros = [float(v) for v in valores]
    except (TypeError, ValueError):
        return None
    if max(abs(v) for v in numeros) > 1.5:
        numeros = [v / 32768.0 for v in numeros]
    return numeros


def _distancia(a, b):
    """Distancia RMS por dimensión entre vectores estandarizados."""
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b))
                     / len(a))


class DetectorWakeLigero:
    """Detector «Mateo» entrenable con la voz de Mateo.

    `data_dir` es donde vive el JSON del modelo (por defecto
    `DATA`); `ruta` permite apuntar a un archivo concreto. Si el
    modelo existe y es válido se carga al crear; si no, el detector
    queda inerte (`disponible` False) hasta `entrenar()` —nunca
    finge estar entrenado—.
    """

    def __init__(self, data_dir=None, umbral=None, ruta=None):
        self._ruta = Path(ruta) if ruta else ruta_modelo(data_dir)
        self._umbral_pedido = umbral
        self._modelo = None
        self._motivo_carga = None
        self.ultima_puntuacion = 0.0
        self._bufer = []
        self._desde_evaluacion = 0
        self._refractario = 0
        if self._ruta.exists():
            resultado = self.cargar()
            if not resultado['ok']:
                self._motivo_carga = resultado['motivo']

    # ------------------------------------------------------------- estado
    @property
    def disponible(self):
        return self._modelo is not None

    @property
    def umbral(self):
        if self._umbral_pedido is not None:
            return float(self._umbral_pedido)
        if self._modelo is not None:
            return float(self._modelo.get('umbral', UMBRAL_DEFECTO))
        return UMBRAL_DEFECTO

    def estado(self):
        """``{disponible, motivo, umbral, positivas, negativas,
        ruta}`` sin cargar nada pesado."""
        if self._modelo is None:
            motivo = self._motivo_carga or (
                'Sin modelo ligero entrenado: graba tus muestras '
                'en la sesión guiada y entrena. Mientras tanto se '
                'detecta «Mateo» sobre la transcripción local.')
            return {'disponible': False, 'motivo': motivo,
                    'umbral': self.umbral, 'positivas': 0,
                    'negativas': 0, 'ruta': str(self._ruta)}
        return {'disponible': True,
                'motivo': 'Detector ligero «Mateo» entrenado con '
                          f"{self._modelo['positivas']} positivas y "
                          f"{self._modelo['negativas']} negativas.",
                'umbral': self.umbral,
                'positivas': self._modelo['positivas'],
                'negativas': self._modelo['negativas'],
                'ruta': str(self._ruta)}

    # -------------------------------------------------------- puntuación
    def _puntuar_features(self, features, modelo=None):
        modelo = modelo or self._modelo
        if modelo is None or features is None:
            return 0.0
        z = [(x - m) / s for x, m, s in zip(features,
                                            modelo['media'],
                                            modelo['escala'])]
        d_pos = _distancia(z, modelo['centroide_positivo'])
        d_neg = _distancia(z, modelo['centroide_negativo'])
        # Logística sobre la diferencia de distancias: empatar con
        # las negativas da 0,5, por debajo del umbral conservador.
        diferencia = max(-30.0, min(30.0, 3.0 * (d_neg - d_pos)))
        puntuacion = 1.0 / (1.0 + math.exp(-diferencia))
        # Puerta de distancia: lejos de todo lo entrenado como
        # «Mateo» (ruido, tele) no despierta aunque se parezca más
        # a positivo que a negativo.
        radio = float(modelo.get('radio_positivo', 0.0))
        if d_pos > max(radio * 1.6, radio + 0.35):
            puntuacion = min(puntuacion, 0.35)
        return puntuacion

    def puntuacion(self, entrada=None):
        """Puntuación 0..1 de un audio (bytes int16/WAV o muestras),
        o la última de `feed()` si no se pasa nada. Sin modelo
        entrenado o con silencio: 0.0, nunca un número inventado."""
        if entrada is None:
            return self.ultima_puntuacion
        if self._modelo is None:
            self.ultima_puntuacion = 0.0
            return 0.0
        muestras = _a_muestras(entrada)
        features = extraer_features(muestras) if muestras else None
        self.ultima_puntuacion = self._puntuar_features(features)
        return self.ultima_puntuacion

    def feed(self, chunk):
        """True si «Mateo» acaba de sonar. `chunk` es audio int16
        mono a 16 kHz (bytes o lista de enteros/floats), en trozos
        del tamaño que dé el grabador: se acumula en una ventana
        deslizante de 1,5 s y se evalúa cada ~125 ms de audio
        nuevo. Tras despertar hay 1 s de refractario para que la
        misma palabra no dispare dos veces. Nunca lanza."""
        if self._modelo is None:
            return False
        try:
            muestras = _a_muestras(chunk)
            if not muestras:
                return False
            if self._refractario > 0:
                if self._refractario >= len(muestras):
                    self._refractario -= len(muestras)
                    return False
                muestras = muestras[self._refractario:]
                self._refractario = 0
            self._bufer.extend(muestras)
            maximo = int(_VENTANA_S * SAMPLE_RATE)
            if len(self._bufer) > maximo:
                self._bufer = self._bufer[-maximo:]
            self._desde_evaluacion += len(muestras)
            if len(self._bufer) < _MIN_VENTANA_MUESTRAS \
                    or self._desde_evaluacion < _EVALUAR_CADA:
                return False
            self._desde_evaluacion = 0
            # Puerta de energía barata antes del MFCC: silencio no
            # se puntúa, se descarta.
            if max(abs(v) for v in self._bufer) < 0.01:
                self.ultima_puntuacion = 0.0
                return False
            puntuacion = self.puntuacion(list(self._bufer))
            if puntuacion >= self.umbral:
                self._bufer = []
                self._refractario = _REFRACTARIO
                return True
            return False
        except Exception:
            return False

    def reset(self):
        """Limpia ventana, refractario y última puntuación."""
        self._bufer = []
        self._desde_evaluacion = 0
        self._refractario = 0
        self.ultima_puntuacion = 0.0

    # ------------------------------------------------------ entrenamiento
    def _features_de_muestra(self, muestra):
        """(features, error): valida la muestra como
        `wake_entrenamiento` (WAV legible, 0,3-2 s, nivel
        suficiente, sin saturación grave) antes de medirla."""
        if isinstance(muestra, (str, Path, bytes, bytearray)):
            validacion = validar_wav(muestra)
            if not validacion['valido']:
                return None, '; '.join(validacion['errores'])
            try:
                muestras, rate, _canales = _leer_wav(muestra)
            except (ValueError, OSError) as exc:
                return None, str(exc)
            if rate != SAMPLE_RATE:
                muestras = _remuestrear(muestras, rate, SAMPLE_RATE)
        elif isinstance(muestra, tuple) and len(muestra) == 2:
            muestras, rate = muestra
            muestras = _a_muestras(muestras) or []
            if int(rate) != SAMPLE_RATE:
                muestras = _remuestrear(muestras, int(rate),
                                        SAMPLE_RATE)
            error = self._validar_muestras(muestras)
            if error:
                return None, error
        else:
            muestras = _a_muestras(muestra) or []
            error = self._validar_muestras(muestras)
            if error:
                return None, error
        features = extraer_features(muestras)
        if features is None:
            return None, 'Silencio o muestra demasiado corta.'
        return features, None

    @staticmethod
    def _validar_muestras(muestras):
        if not muestras:
            return 'Muestra vacía.'
        duracion = len(muestras) / SAMPLE_RATE
        if not (_DURACION_MIN_S <= duracion <= _DURACION_MAX_S):
            return (f'Duración {duracion:.2f} s fuera del rango '
                    f'{_DURACION_MIN_S}–{_DURACION_MAX_S} s.')
        rms = math.sqrt(sum(v * v for v in muestras) / len(muestras))
        pico = max(abs(v) for v in muestras)
        if rms < RMS_MINIMO or pico < 0.01:
            return 'Silencio o nivel insuficiente.'
        saturadas = sum(1 for v in muestras if abs(v) >= 0.999)
        if saturadas / len(muestras) > 0.02:
            return 'Audio saturado (clipping).'
        return None

    def entrenar(self, positivas, negativas, guardar=True):
        """Entrena con muestras WAV (ruta o bytes) o de audio
        (lista de muestras float/int16 a 16 kHz, o tupla
        ``(muestras, rate)``).

        Devuelve ``{ok, motivo, positivas, negativas, rechazadas,
        exactitud_entrenamiento, ruta}``. Con menos de
        `MIN_POSITIVAS`/`MIN_NEGATIVAS` muestras VÁLIDAS no entrena
        y no toca el modelo anterior ni crea uno falso. La
        exactitud es sobre las propias muestras de entrenamiento
        —una comprobación de cordura, no una validación con voz
        nueva— y así se dice.
        """
        vectores = {'positiva': [], 'negativa': []}
        rechazadas = []
        for tipo, muestras in (('positiva', positivas),
                               ('negativa', negativas)):
            for muestra in muestras or []:
                features, error = self._features_de_muestra(muestra)
                if error:
                    rechazadas.append({'tipo': tipo, 'motivo': error})
                else:
                    vectores[tipo].append(features)
        n_pos, n_neg = len(vectores['positiva']), \
            len(vectores['negativa'])
        if n_pos < MIN_POSITIVAS or n_neg < MIN_NEGATIVAS:
            return {
                'ok': False,
                'motivo': (f'Muestras válidas insuficientes: '
                           f'{n_pos} positivas y {n_neg} negativas '
                           f'(mínimo {MIN_POSITIVAS} y '
                           f'{MIN_NEGATIVAS}; recomendadas '
                           f'{RECOMENDADAS} de cada). No se ha '
                           'creado ningún modelo.'),
                'positivas': n_pos, 'negativas': n_neg,
                'rechazadas': rechazadas,
                'exactitud_entrenamiento': None,
                'ruta': str(self._ruta),
            }
        todos = vectores['positiva'] + vectores['negativa']
        media, escala = [], []
        for k in range(_DIMENSIONES):
            valores = [v[k] for v in todos]
            m = sum(valores) / len(valores)
            varianza = sum((v - m) ** 2 for v in valores) \
                / len(valores)
            media.append(m)
            # Suelo de escala: una característica constante en el
            # entrenamiento no debe explotar con el primer ruido.
            escala.append(max(math.sqrt(varianza), 0.1))

        def estandarizar(vector):
            return [(x - m) / s
                    for x, m, s in zip(vector, media, escala)]

        def centroide(lista):
            zetas = [estandarizar(v) for v in lista]
            return [sum(z[k] for z in zetas) / len(zetas)
                    for k in range(_DIMENSIONES)]

        centroide_pos = centroide(vectores['positiva'])
        centroide_neg = centroide(vectores['negativa'])
        radio = max(_distancia(estandarizar(v), centroide_pos)
                    for v in vectores['positiva'])
        modelo = {
            'version': 1,
            'tipo': 'centroide-mfcc-lite',
            'palabra': 'Mateo',
            'sample_rate': SAMPLE_RATE,
            'dimensiones': _DIMENSIONES,
            'umbral': (float(self._umbral_pedido)
                       if self._umbral_pedido is not None
                       else UMBRAL_DEFECTO),
            'media': media,
            'escala': escala,
            'centroide_positivo': centroide_pos,
            'centroide_negativo': centroide_neg,
            'radio_positivo': radio,
            'positivas': n_pos,
            'negativas': n_neg,
            'creado_en': datetime.now(timezone.utc).isoformat(),
        }
        aciertos = sum(
            1 for v in vectores['positiva']
            if self._puntuar_features(v, modelo) >= modelo['umbral'])
        aciertos += sum(
            1 for v in vectores['negativa']
            if self._puntuar_features(v, modelo) < modelo['umbral'])
        exactitud = aciertos / (n_pos + n_neg)
        self._modelo = modelo
        self._motivo_carga = None
        self.reset()
        ruta = None
        if guardar:
            resultado = self.guardar()
            ruta = resultado.get('ruta')
            if not resultado['ok']:
                return {'ok': False,
                        'motivo': 'Entrenado en memoria pero no se '
                                  'pudo guardar: '
                                  + resultado['motivo'],
                        'positivas': n_pos, 'negativas': n_neg,
                        'rechazadas': rechazadas,
                        'exactitud_entrenamiento': exactitud,
                        'ruta': ruta}
        return {
            'ok': True,
            'motivo': (f'Entrenado con {n_pos} positivas y {n_neg} '
                       'negativas. La exactitud es sobre esas '
                       'mismas muestras, no una promesa con voz '
                       'nueva: pruébalo en la sesión guiada.'),
            'positivas': n_pos, 'negativas': n_neg,
            'rechazadas': rechazadas,
            'exactitud_entrenamiento': exactitud,
            'ruta': ruta or str(self._ruta),
        }

    def entrenar_desde_muestras(self, data_dir=None):
        """Entrena desde las muestras que ya guarda
        `wake_entrenamiento.GestorMuestrasWake`
        (``data_dir/wake-muestras/{positivas,negativas}/*.wav``).
        Sin carpeta o sin muestras: ok=False con el motivo."""
        raiz = Path(data_dir or DATA) / 'wake-muestras'
        positivas = sorted((raiz / 'positivas').glob('*.wav')) \
            if (raiz / 'positivas').is_dir() else []
        negativas = sorted((raiz / 'negativas').glob('*.wav')) \
            if (raiz / 'negativas').is_dir() else []
        if not positivas and not negativas:
            return {'ok': False,
                    'motivo': 'No hay muestras guardadas en '
                              f'{raiz}; graba primero la sesión '
                              'guiada.',
                    'positivas': 0, 'negativas': 0, 'rechazadas': [],
                    'exactitud_entrenamiento': None,
                    'ruta': str(self._ruta)}
        return self.entrenar(positivas, negativas)

    # ------------------------------------------------------------ disco
    def guardar(self, ruta=None):
        """Guarda el modelo entrenado como JSON local. Sin modelo:
        ok=False, no se escribe ningún archivo de mentira."""
        if self._modelo is None:
            return {'ok': False,
                    'motivo': 'No hay modelo entrenado que guardar.',
                    'ruta': str(ruta or self._ruta)}
        destino = Path(ruta) if ruta else self._ruta
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            temporal = destino.with_name(destino.name + '.tmp')
            temporal.write_text(
                json.dumps(self._modelo, ensure_ascii=False),
                encoding='utf-8')
            os.replace(temporal, destino)
        except OSError as exc:
            return {'ok': False,
                    'motivo': f'No se pudo guardar el modelo: {exc}',
                    'ruta': str(destino)}
        return {'ok': True, 'motivo': 'Modelo guardado.',
                'ruta': str(destino)}

    def cargar(self, ruta=None):
        """Carga el JSON del modelo. Archivo ausente, corrupto o de
        otra dimensión: ok=False con el motivo y sin fingir un
        modelo (se mantiene el que hubiera en memoria, si lo
        había)."""
        origen = Path(ruta) if ruta else self._ruta
        if not origen.exists():
            return {'ok': False,
                    'motivo': f'No existe el modelo {origen.name}; '
                              'sin entrenar no hay detector.',
                    'ruta': str(origen)}
        try:
            modelo = json.loads(origen.read_text(encoding='utf-8'))
            self._validar_modelo(modelo)
        except (OSError, ValueError) as exc:
            return {'ok': False,
                    'motivo': f'Modelo ligero ilegible ({exc}); se '
                              'sigue con la detección sobre '
                              'transcripción.',
                    'ruta': str(origen)}
        self._modelo = modelo
        self._motivo_carga = None
        self.reset()
        return {'ok': True, 'motivo': 'Modelo cargado.',
                'ruta': str(origen)}

    @staticmethod
    def _validar_modelo(modelo):
        if not isinstance(modelo, dict) \
                or modelo.get('tipo') != 'centroide-mfcc-lite':
            raise ValueError('no es un modelo centroide-mfcc-lite')
        for clave in ('media', 'escala', 'centroide_positivo',
                      'centroide_negativo'):
            valores = modelo.get(clave)
            if not isinstance(valores, list) \
                    or len(valores) != _DIMENSIONES \
                    or not all(isinstance(v, (int, float))
                               and math.isfinite(v) for v in valores):
                raise ValueError(f'{clave} inválido')
        if any(v <= 0 for v in modelo['escala']):
            raise ValueError('escala inválida')
        for clave in ('positivas', 'negativas'):
            if not isinstance(modelo.get(clave), int) \
                    or modelo[clave] < 1:
                raise ValueError(f'{clave} inválido')


# Alias por si quien integra lo busca por el nombre del archivo.
WakeDetectorLigero = DetectorWakeLigero


def estado_detector_ligero(data_dir=None):
    """Estado del detector ligero para la UI, como
    `wake_word.estado_wake_instantaneo`."""
    return DetectorWakeLigero(data_dir=data_dir).estado()
