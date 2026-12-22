"""Adjuntos 1.6.3 — agente C: remuestreo de audio por bloques (H10).

Hallazgo H10 (MEDIA): `_remuestrear_a_16k` (services/adjuntos.py:412-458
en 1.6.2) era monolítico aunque la lectura WAV ya fuera por bloques:
construía una copia acolchada COMPLETA de la entrada (`extendidas`, un
`array('f')` del tamaño del audio entero) y recorría todas las salidas en
un solo bucle `for i in range(n_out)` con `salida.append(...)`. Verificado
contra el código real antes de tocar nada: la lectura por bloques con
`readframes(_BLOQUE_FRAMES_WAV)` y `array('f')` sí existía (líneas
355-360 de 1.6.2) y la copia acolchada completa y el bucle único sí
estaban (líneas 444-456 de 1.6.2). El hallazgo era cierto.

Arreglo: la salida se produce en bloques de `_BLOQUE_SALIDA_REMUESTREO`
(4.096 muestras de salida, 0,256 s a 16 kHz) y por bloque solo se
materializa la ventana de entrada que ese bloque necesita —el tramo de
entrada cubierto por el bloque más los 32 taps de solapamiento del filtro
FIR, con los bordes acolchados repitiendo la primera/última muestra igual
que antes—. La memoria de trabajo es proporcional al bloque, no al audio:
a 44,1 kHz la ventana es de ~11.300 muestras (~45 KB); en el peor caso
admitido (192 kHz → ratio 12) ~49.200 muestras (~197 KB).

Verificación clave: `_remuestreo_referencia_monolitico` es una
reimplementación fiel del algoritmo viejo (copia acolchada completa +
bucle único, mismas tablas polifásicas) y cada test compara la salida
nueva con la vieja muestra por muestra. Tolerancia documentada: diferencia
absoluta máxima <= 1e-6 por muestra (un `array('f')` guarda float32, cuyo
último bit ronda 6e-8 en valores ~1.0; 1e-6 es un orden de magnitud de
margen). En esta máquina la diferencia observada es 0.0 exacta en todos
los casos —mismas tablas, mismo orden de suma por muestra—, pero el test
exige la tolerancia, no la igualdad bit a bit, para no atarse a ella.

Topes sin tocar: 600 s, 30.000.000 de muestras, formatos PCM y canales
siguen comprobándose en `_leer_muestras_wav` (cabecera del WAV); este
módulo no los cambia. Sin scipy, sin numpy, sin dependencias nuevas:
solo stdlib + `array`.

Límite honesto (ver docstring de `_remuestrear_a_16k`): la entrada
completa y la salida completa siguen existiendo como `array('f')` porque
así lo exige la firma —la entrada la acumula `_leer_muestras_wav` y la
salida es el valor de retorno—. Lo que desaparece es la tercera copia
completa (la acolchada) y el bucle monolítico; el test de memoria lo
demuestra con `tracemalloc`. El streaming de extremo a extremo (leer WAV
→ remuestrear → escribir sin acumular la entrada) queda pendiente.

Sin modelos, sin binarios, sin descargas y sin micrófono.
"""
import math
import tracemalloc
from array import array
from operator import mul

from services.adjuntos import (
    _BLOQUE_SALIDA_REMUESTREO,
    _REMUESTREO_FASES,
    _REMUESTREO_TAPS,
    _remuestrear_a_16k,
    _tablas_polifase,
)

# Tolerancia de equivalencia con el algoritmo monolítico viejo: diferencia
# absoluta máxima por muestra. Ver la docstring del módulo para el porqué
# de 1e-6 (float32) y el 0.0 observado.
TOLERANCIA_EQUIVALENCIA = 1e-6


def _remuestreo_referencia_monolitico(muestras, rate_origen):
    """El algoritmo viejo de 1.6.2, reimplementado tal cual como referencia:
    copia acolchada completa de la entrada + un solo bucle de salida.

    Copia literal de la lógica que había en `_remuestrear_a_16k` antes del
    arreglo por bloques (mismas tablas de `_tablas_polifase`, mismo orden
    de suma por muestra). Solo existe para que los tests comparen la salida
    nueva con la vieja muestra por muestra; no se usa en producción."""
    ratio = rate_origen / 16000
    tablas = _tablas_polifase(ratio)
    n_out = max(1, int(round(len(muestras) * 16000 / rate_origen)))
    taps = _REMUESTREO_TAPS
    fases = _REMUESTREO_FASES
    medio = taps // 2
    if isinstance(muestras, array):
        extendidas = (array('f', [muestras[0]] * medio) + muestras
                      + array('f', [muestras[-1]] * medio))
        salida = array('f')
    else:
        extendidas = [muestras[0]] * medio + list(muestras) + [muestras[-1]] * medio
        salida = []
    for i in range(n_out):
        pos = i * ratio
        base = int(pos)
        tabla = tablas[min(fases - 1, int((pos - base) * fases))]
        salida.append(sum(map(mul, tabla, extendidas[base:base + taps])))
    return salida


def _senyal(rate, freqs, n, como_array=True):
    """Mezcla de tonos determinista (sin azar): cubre banda de voz y
    frecuencias altas, con amplitud normalizada para no recortar."""
    valores = [sum(math.sin(2 * math.pi * f * i / rate) for f in freqs) / len(freqs)
               for i in range(n)]
    return array('f', valores) if como_array else valores


def _dif_max(a, b):
    assert len(a) == len(b), f'longitudes distintas: {len(a)} != {len(b)}'
    return max((abs(x - y) for x, y in zip(a, b)), default=0.0)


def _assert_equivalente(muestras, rate):
    """La salida nueva es idéntica (dentro de la tolerancia) a la vieja,
    muestra por muestra, con el mismo contenedor y la misma longitud."""
    nueva = _remuestrear_a_16k(muestras, rate)
    vieja = _remuestreo_referencia_monolitico(muestras, rate)
    assert type(nueva) is type(vieja)
    assert len(nueva) == len(vieja)
    dif = _dif_max(nueva, vieja)
    assert dif <= TOLERANCIA_EQUIVALENCIA, (
        f'rate={rate} n={len(muestras)}: diferencia máxima {dif} > '
        f'tolerancia {TOLERANCIA_EQUIVALENCIA}')
    return nueva


# ------------------------------------------------------- equivalencia H10
def test_remuestreo_bloques_identico_a_monolitico_44100_array_y_lista():
    """3 s a 44,1 kHz (48.000 salidas, ~12 bloques): la señal mezcla 440 Hz
    y 12 kHz, así que el test cubre a la vez la banda de voz y el
    antialiasing, cruzando muchas fronteras de bloque."""
    for como_array in (True, False):
        muestras = _senyal(44100, [440, 12000], 44100 * 3, como_array)
        _assert_equivalente(muestras, 44100)


def test_remuestreo_bloques_identico_con_longitud_no_multiplo_de_bloque():
    """44.100 + 12.345 muestras a 44,1 kHz: la salida (20.479) no es
    múltiplo del bloque (4.096), así que el último bloque es parcial y
    las fronteras caen en mitad de la señal, no en un punto cómodo."""
    for como_array in (True, False):
        muestras = _senyal(44100, [440, 3000], 44100 + 12345, como_array)
        _assert_equivalente(muestras, 44100)


def test_remuestreo_bloques_identico_al_subir_de_frecuencia():
    """Subir de 8 kHz a 16 kHz (ratio 0,5): cada bloque de salida cubre
    menos entrada que a 44,1 kHz y el solapamiento del filtro se ejerce
    en el otro sentido; la equivalencia tiene que mantenerse."""
    for como_array in (True, False):
        muestras = _senyal(8000, [440], 8000 * 2, como_array)
        _assert_equivalente(muestras, 8000)


def test_remuestreo_bloques_identico_en_otros_rates():
    """48 kHz, 96 kHz (ratio 6, el bloque cubre ~24.600 muestras de
    entrada) y 22,05 kHz, en array y en lista."""
    for rate, freqs in ((48000, [440, 7000]), (96000, [440]), (22050, [440])):
        for como_array in (True, False):
            muestras = _senyal(rate, freqs, rate, como_array)
            _assert_equivalente(muestras, rate)


def test_remuestreo_bloques_identico_con_senyal_mas_corta_que_el_filtro():
    """100, 10 y 1 muestra(s) a 44,1 kHz: señales más cortas que los 32
    taps del filtro y que un bloque entero. El acolchado de bordes (repetir
    primera/última muestra) tiene que coincidir con el viejo en los
    extremos, donde el filtro no tiene de dónde tomar."""
    for n in (100, 10, 1):
        for como_array in (True, False):
            muestras = _senyal(44100, [440], n, como_array)
            _assert_equivalente(muestras, 44100)


def test_remuestreo_bloques_sigue_con_antialiasing():
    """El cambio a bloques no rompe el filtro: un tono de 12 kHz a 44,1 kHz
    durante 2 s (8 bloques) sigue quedando casi en silencio al bajar a
    16 kHz, y un tono de voz de 440 Hz pasa intacto."""
    def rms(v):
        return math.sqrt(sum(x * x for x in v) / len(v))

    salida = _remuestrear_a_16k(_senyal(44100, [12000], 44100 * 2), 44100)
    assert len(salida) == 32000
    assert rms(salida) < 0.05
    salida = _remuestrear_a_16k(_senyal(44100, [440], 44100 * 2), 44100)
    assert abs(rms(salida) - 0.707) < 0.02


# ------------------------------------------------------------ memoria H10
def test_remuestreo_bloques_no_reserva_una_copia_acolchada_completa():
    """La prueba clave de memoria de H10: remuestrear 10 s a 44,1 kHz mono
    (441.000 muestras de entrada, 160.000 de salida) con `tracemalloc`.

    El algoritmo viejo reservaba, además de la entrada y la salida, la
    copia acolchada completa (~1.723 KiB aquí): su pico medido es de
    ~3.712 KiB. El nuevo solo materializa la ventana del bloque actual
    (~45 KB a 44,1 kHz) más la salida que va creciendo: su pico medido es
    de ~755 KiB, es decir, la salida (625 KiB) más ~130 KiB de trabajo.
    El umbral (salida + 512 KiB) deja margen de sobra al nuevo y lo
    incumpliría el viejo."""
    muestras = _senyal(44100, [440], 44100 * 10)
    # Calentar la caché de tablas fuera de la medición: las tablas son un
    # coste fijo por ratio, no memoria proporcional al audio.
    _remuestrear_a_16k(array('f', [0.0] * 100), 44100)
    tracemalloc.start()
    try:
        salida = _remuestrear_a_16k(muestras, 44100)
        _actual, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(salida) == 160000
    assert pico < len(salida) * 4 + 512 * 1024, (
        f'pico de memoria durante el remuestreo: {pico / 1024:.0f} KiB; '
        f'la salida ocupa {len(salida) * 4 / 1024:.0f} KiB y el algoritmo '
        f'viejo llegaba a ~3.712 KiB en este mismo caso')


def test_bloque_de_remuestreo_documentado_y_acotado():
    """El tamaño de bloque existe, es positivo y está en el rango
    documentado: ni tan pequeño que el coste por bloque domine (por
    debajo de 1.024 salidas), ni tan grande que la ventana deje de ser
    pequeña (por encima de 16.384 salidas, la ventana a 192 kHz pasaría
    de ~800 KB)."""
    assert isinstance(_BLOQUE_SALIDA_REMUESTREO, int)
    assert 1024 <= _BLOQUE_SALIDA_REMUESTREO <= 16384
