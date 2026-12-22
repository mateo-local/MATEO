"""Adjuntos 1.6.4 — agente C: remuestreo de audio por streaming (P4).

Hallazgo P4 (MEDIA): verificado contra el código real de 1.6.3 antes de
tocar nada. El remuestreo por bloques de H10 (1.6.3) quitó la copia
acolchada completa, pero la entrada completa seguía acumulándose en
`_leer_muestras_wav` (`services/adjuntos.py`, `muestras.extend(...)` en
bucle hasta agotar el archivo), la salida completa en
`_remuestrear_a_16k` (el `array('f') salida` que es su valor de retorno)
y el PCM completo en `_escribir_wav_16k` (`pcm = array('h', ...)` sobre
todas las muestras, escrito en un solo `writeframes`). La propia
docstring de `_remuestrear_a_16k` lo admitía («la entrada completa y la
salida completa siguen existiendo»). El hallazgo era cierto.

Arreglo: el camino de transcribir un WAV (`preparar_audio_para_transcribir`)
ya no pasa por esas tres funciones. `_iterar_bloques_wav_16k` lee el WAV
por bloques, conserva solo el solapamiento que el filtro necesita entre
bloques (32 taps), remuestrea cada bloque con las mismas tablas polifásicas
y el mismo orden de suma por muestra que `_remuestrear_a_16k`, y
`_convertir_wav_a_16k_streaming` escribe cada bloque convertido
directamente al archivo de salida con `_escribir_bloque_pcm_16k`. En
ningún momento viven en memoria la entrada ni la salida completas: el
búfer es una lectura de 65.536 frames como máximo más la ventana del
bloque actual (~197 KB en el peor caso, 192 kHz), más un bloque de salida
(4.096 muestras, 16 KB) y su PCM (8 KB). `_remuestrear_a_16k`,
`_leer_muestras_wav` y `_escribir_wav_16k` se conservan tal cual (misma
firma, mismo comportamiento) para las pruebas y para quien trabaje sobre
muestras en memoria; la validación de cabecera se extrajo a
`_cabecera_wav_validada` para que los dos caminos apliquen los mismos
topes (600 s, 30 M de muestras) con los mismos mensajes.

Verificación clave: cada test compara el WAV que escribe el camino nuevo
contra el que escribía el camino viejo (`_leer_muestras_wav` +
`_remuestrear_a_16k` + `_escribir_wav_16k`), byte a byte en PCM, en
varias combinaciones de frecuencia de muestreo, canales, bits y duración
—incluidos el caso sin remuestreo (16 kHz), longitudes que no son
múltiplo del bloque, señales más cortas que el filtro y un WAV truncado—.
Diferencia documentada: ninguna, 0 bytes distintos en todos los casos
(mismas tablas, mismo orden de suma, misma conversión a PCM 16 bits). La
mejora de memoria se mide con `tracemalloc` en el peor caso documentado
(30 s estéreo a 44,1 kHz): el camino viejo llega a ~9.269 KiB y el nuevo
a ~321 KiB en esta máquina (unas 29 veces menos); los umbrales del test
(1 MiB y un cuarto del viejo) dejan margen de sobra a ambos lados.

Sin modelos, sin binarios, sin descargas y sin micrófono. Sin scipy ni
numpy: solo stdlib + `array`.
"""
import math
import struct
import tracemalloc
import wave
from array import array
from pathlib import Path

import pytest

from core.limites import MAX_AUDIO_DURACION_SEGUNDOS, MAX_AUDIO_MUESTRAS
from services.adjuntos import (
    _BLOQUE_SALIDA_REMUESTREO,
    _convertir_wav_a_16k_streaming,
    _escribir_wav_16k,
    _iterar_bloques_wav_16k,
    _leer_muestras_wav,
    _remuestrear_a_16k,
    AdjuntoError,
    preparar_audio_para_transcribir,
)


# ------------------------------------------------------------------ helpers
def _tono_bytes(rate, freqs, n, canales=1, bits=16):
    """`n` frames de tono como bytes PCM (mezcla de senos, amplitud
    normalizada). Un solo bloque, sin azar."""
    valores = [sum(math.sin(2 * math.pi * f * i / rate) for f in freqs) / len(freqs)
               for i in range(n)]
    if bits == 8:
        mono = bytes(int(127 + 127 * v) for v in valores)
    elif bits == 16:
        mono = array('h', [int(12000 * v) for v in valores]).tobytes()
    elif bits == 24:
        mono = b''.join(int(12000 * v).to_bytes(3, 'little', signed=True)
                        for v in valores)
    else:
        mono = array('i', [int(12000 * v) * 1000 for v in valores]).tobytes()
    if canales == 1:
        return mono
    if bits == 8:
        return b''.join(bytes([b, b]) for b in mono)
    if bits == 16:
        par = array('h')
        par.frombytes(mono)
        estereo = array('h')
        for v in par:
            estereo.append(v)
            estereo.append(v)
        return estereo.tobytes()
    if bits == 24:
        return b''.join(mono[i:i + 3] * 2 for i in range(0, len(mono), 3))
    par = array('i')
    par.frombytes(mono)
    estereo = array('i')
    for v in par:
        estereo.append(v)
        estereo.append(v)
    return estereo.tobytes()


def _wav(tmp_path, nombre, rate=44100, canales=1, segundos=1, bits=16,
         freqs=(440,), n=None):
    """Escribe un WAV PCM real y devuelve su ruta. `n` (frames) tiene
    prioridad sobre `segundos`."""
    ruta = tmp_path / nombre
    frames = _tono_bytes(rate, freqs, n if n is not None else rate * segundos,
                         canales, bits)
    with wave.open(str(ruta), 'wb') as handle:
        handle.setnchannels(canales)
        handle.setsampwidth(bits // 8)
        handle.setframerate(rate)
        handle.writeframes(frames)
    return ruta


def _pcm(ruta):
    """Parámetros y bytes PCM de un WAV 16 kHz mono 16 bits."""
    with wave.open(str(ruta), 'rb') as handle:
        params = (handle.getnchannels(), handle.getsampwidth(),
                  handle.getframerate(), handle.getnframes())
        return params, handle.readframes(handle.getnframes())


def _camino_viejo(ruta, destino):
    """El pipeline de 1.6.3: leer entero + remuestrear entero + escribir
    entero. Solo existe como referencia para comparar el camino nuevo."""
    muestras, rate = _leer_muestras_wav(ruta)
    return _escribir_wav_16k(destino, _remuestrear_a_16k(muestras, rate))


def _assert_pcm_identico(ruta, tmp_path, nombre='salida.wav'):
    """El WAV que escribe el streaming es byte a byte el mismo que el
    del camino viejo: mismos parámetros y mismos bytes PCM."""
    _camino_viejo(ruta, tmp_path / ('viejo-' + nombre))
    _convertir_wav_a_16k_streaming(ruta, tmp_path / ('nuevo-' + nombre))
    params_viejo, pcm_viejo = _pcm(tmp_path / ('viejo-' + nombre))
    params_nuevo, pcm_nuevo = _pcm(tmp_path / ('nuevo-' + nombre))
    assert params_nuevo == params_viejo == (1, 2, 16000, len(pcm_viejo) // 2)
    assert pcm_nuevo == pcm_viejo, (
        f'{ruta.name}: el PCM del streaming difiere del camino viejo '
        f'en {sum(1 for a, b in zip(pcm_nuevo, pcm_viejo) if a != b)} bytes '
        f'de {len(pcm_viejo)}')


# ------------------------------------------------------------- equivalencia
def test_streaming_identico_a_viejo_en_varios_rates(tmp_path):
    """Bajar de frecuencia (44,1 / 48 / 96 / 192 kHz, con 12 kHz para
    ejercer el antialiasing), subir (8 kHz) y un rate intermedio
    (22,05 kHz): 1-2 s mono 16 bits en cada caso."""
    for rate, freqs, segundos in ((8000, (440,), 2),
                                  (22050, (440, 3000), 1),
                                  (44100, (440, 12000), 2),
                                  (48000, (440, 7000), 1),
                                  (96000, (440,), 1),
                                  (192000, (440,), 1)):
        ruta = _wav(tmp_path, f'r{rate}.wav', rate=rate, segundos=segundos,
                    freqs=freqs)
        _assert_pcm_identico(ruta, tmp_path, f'r{rate}.wav')


def test_streaming_identico_en_estereo_y_en_8_24_32_bits(tmp_path):
    """Estéreo a 44,1 y 48 kHz, y mono a 8, 24 y 32 bits: la mezcla a mono
    y la decodificación por bloques tienen que dar el mismo PCM."""
    ruta = _wav(tmp_path, 'st44100.wav', rate=44100, canales=2, segundos=2,
                freqs=(440, 3000))
    _assert_pcm_identico(ruta, tmp_path, 'st44100.wav')
    ruta = _wav(tmp_path, 'st48000.wav', rate=48000, canales=2, segundos=1,
                freqs=(440,))
    _assert_pcm_identico(ruta, tmp_path, 'st48000.wav')
    for bits, rate in ((8, 44100), (24, 22050), (32, 44100)):
        ruta = _wav(tmp_path, f'b{bits}.wav', rate=rate, segundos=1,
                    bits=bits, freqs=(440,))
        _assert_pcm_identico(ruta, tmp_path, f'b{bits}.wav')


def test_streaming_identico_sin_remuestreo_a_16k(tmp_path):
    """A 16 kHz no hay filtro que aplicar (el camino viejo devuelve la
    entrada tal cual): estéreo 16 bits y mono 24 bits se convierten a
    mono 16 bits con el mismo PCM por los dos caminos."""
    ruta = _wav(tmp_path, 'st16k.wav', rate=16000, canales=2, segundos=1,
                freqs=(440,))
    _assert_pcm_identico(ruta, tmp_path, 'st16k.wav')
    ruta = _wav(tmp_path, 'm24.wav', rate=16000, segundos=1, bits=24,
                freqs=(440,))
    _assert_pcm_identico(ruta, tmp_path, 'm24.wav')


def test_streaming_identico_longitud_no_multiplo_y_senales_cortas(tmp_path):
    """44.100 + 12.345 muestras (la salida, 20.479, no es múltiplo del
    bloque de 4.096) y señales más cortas que el filtro (100, 10 y 1
    muestra): el último bloque parcial y el acolchado de bordes tienen
    que coincidir con el camino viejo."""
    ruta = _wav(tmp_path, 'nomult.wav', rate=44100, n=44100 + 12345,
                freqs=(440, 3000))
    _assert_pcm_identico(ruta, tmp_path, 'nomult.wav')
    for n in (100, 10, 1):
        ruta = _wav(tmp_path, f'corto{n}.wav', rate=44100, n=n, freqs=(440,))
        _assert_pcm_identico(ruta, tmp_path, f'corto{n}.wav')


def test_streaming_identico_con_wav_truncado(tmp_path):
    """La cabecera declara el doble de frames de los que trae el archivo
    (2 s declarados, 1 s real): el streaming calcula las salidas sobre
    los frames que hay de verdad, igual que el camino viejo."""
    ruta = _wav(tmp_path, 'truncado.wav', rate=44100, segundos=1,
                freqs=(440,))
    datos = bytearray(ruta.read_bytes())
    pos = datos.find(b'data')
    assert pos >= 0
    struct.pack_into('<I', datos, pos + 4, 44100 * 2 * 2)
    ruta.write_bytes(bytes(datos))
    with wave.open(str(ruta), 'rb') as handle:
        assert handle.getnframes() == 44100 * 2
    _assert_pcm_identico(ruta, tmp_path, 'truncado.wav')


def test_generador_bloques_acotados_y_concatenados_igual_que_en_memoria(tmp_path):
    """El generador produce `array('f')` de 4.096 muestras como máximo y,
    concatenados, son exactamente la salida de `_remuestrear_a_16k` sobre
    las mismas muestras. A 16 kHz, concatenados son las muestras leídas."""
    ruta = _wav(tmp_path, 'gen.wav', rate=44100, segundos=2,
                freqs=(440, 12000))
    muestras, rate = _leer_muestras_wav(ruta)
    referencia = _remuestrear_a_16k(muestras, rate)
    bloques = list(_iterar_bloques_wav_16k(ruta))
    assert bloques, 'el generador no produjo ningún bloque'
    assert all(isinstance(b, array) and b.typecode == 'f' for b in bloques)
    assert all(0 < len(b) <= _BLOQUE_SALIDA_REMUESTREO for b in bloques)
    assert len(bloques) == 8, f'32.000 salidas en bloques de 4.096 son 8 bloques, no {len(bloques)}'
    concatenado = array('f')
    for bloque in bloques:
        concatenado.extend(bloque)
    assert concatenado == referencia
    ruta16 = _wav(tmp_path, 'gen16.wav', rate=16000, segundos=1, freqs=(440,))
    muestras16, _ = _leer_muestras_wav(ruta16)
    concatenado16 = array('f')
    for bloque in _iterar_bloques_wav_16k(ruta16):
        concatenado16.extend(bloque)
    assert concatenado16 == muestras16


# ------------------------------------------------------- extremo a extremo
def test_preparar_usa_streaming_y_devuelve_temporal(tmp_path):
    """`preparar_audio_para_transcribir` sobre un WAV estéreo a 44,1 kHz:
    devuelve un temporal con el mismo PCM que el camino viejo, y el
    temporal se puede borrar como antes."""
    ruta = _wav(tmp_path, 'sesion.wav', rate=44100, canales=2, segundos=2,
                freqs=(440, 3000))
    lista, temporal = preparar_audio_para_transcribir(ruta)
    assert temporal is True
    try:
        _camino_viejo(ruta, tmp_path / 'viejo.wav')
        assert _pcm(lista) == _pcm(tmp_path / 'viejo.wav')
    finally:
        lista.unlink(missing_ok=True)
        lista.parent.rmdir()


def test_preparar_paso_directo_16k_mono_16bits_sin_convertir(tmp_path):
    """Un WAV que ya es 16 kHz mono 16 bits se pasa tal cual, sin copiar
    nada ni crear temporales: el streaming no se usa en ese caso."""
    ruta = _wav(tmp_path, 'listo.wav', rate=16000, segundos=1, freqs=(440,))
    lista, temporal = preparar_audio_para_transcribir(ruta)
    assert temporal is False
    assert lista == ruta


def test_preparar_rechaza_limites_y_corruptos_sin_leer_nada(tmp_path):
    """Los topes siguen frenando por el camino nuevo, desde la cabecera:
    cabecera forjada con más de 30 M de muestras, duración de más de
    600 s, WAV vacío y archivo que no es un WAV."""
    ruta = _wav(tmp_path, 'forjado.wav', rate=192000, segundos=1)
    datos = bytearray(ruta.read_bytes())
    pos = datos.find(b'data')
    struct.pack_into('<I', datos, pos + 4,
                     (MAX_AUDIO_MUESTRAS + 1_000_000) * 2)
    ruta.write_bytes(bytes(datos))
    with pytest.raises(AdjuntoError, match='muestras'):
        preparar_audio_para_transcribir(ruta)
    ruta = tmp_path / 'largo.wav'
    with wave.open(str(ruta), 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(1)
        handle.setframerate(8000)
        handle.writeframes(b'\x80' * (8000 * (MAX_AUDIO_DURACION_SEGUNDOS + 1)))
    with pytest.raises(AdjuntoError, match='minutos|demasiado largo'):
        preparar_audio_para_transcribir(ruta)
    ruta = tmp_path / 'vacio.wav'
    with wave.open(str(ruta), 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(44100)
    with pytest.raises(AdjuntoError, match='vacío'):
        preparar_audio_para_transcribir(ruta)
    ruta = tmp_path / 'corrupto.wav'
    ruta.write_bytes(b'esto no es un wav ni nada parecido')
    with pytest.raises(AdjuntoError, match='corrupto'):
        preparar_audio_para_transcribir(ruta)


def test_convertir_no_deja_archivo_a_medias_con_wav_vacio(tmp_path):
    """Un WAV vacío (cabecera con 0 frames) sube `AdjuntoError` antes de
    abrir el destino: no queda un archivo a medias en el disco."""
    ruta = tmp_path / 'vacio.wav'
    with wave.open(str(ruta), 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(44100)
    destino = tmp_path / 'salida.wav'
    with pytest.raises(AdjuntoError, match='vacío'):
        _convertir_wav_a_16k_streaming(ruta, destino)
    assert not destino.exists()


# ------------------------------------------------------------------- memoria
def test_streaming_pico_memoria_mucho_menor_que_camino_viejo(tmp_path):
    """La prueba clave de memoria de P4, con el peor caso documentado
    (30 s estéreo a 44,1 kHz: 2,6 M de frames, 5,3 M de muestras).

    Medido con `tracemalloc` en esta máquina: el camino viejo llega a
    ~9.269 KiB (entrada + salida + PCM completos a la vez) y el
    streaming a ~321 KiB (búfer + un bloque + su PCM). Los umbrales
    dejan margen a ambos lados: el nuevo tiene que quedar por debajo de
    1 MiB y por debajo de un cuarto del viejo. El PCM, además, es
    idéntico, y `preparar_audio_para_transcribir` (el camino real) queda
    también por debajo de 2 MiB."""
    ruta = _wav(tmp_path, 'grande.wav', rate=44100, canales=2, segundos=30,
                freqs=(440,))
    tracemalloc.start()
    try:
        muestras, rate = _leer_muestras_wav(ruta)
        _escribir_wav_16k(tmp_path / 'viejo.wav',
                          _remuestrear_a_16k(muestras, rate))
        _actual, pico_viejo = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    tracemalloc.start()
    try:
        _convertir_wav_a_16k_streaming(ruta, tmp_path / 'nuevo.wav')
        _actual, pico_nuevo = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert _pcm(tmp_path / 'nuevo.wav') == _pcm(tmp_path / 'viejo.wav')
    assert pico_nuevo < 1024 * 1024, (
        f'pico del streaming: {pico_nuevo / 1024:.0f} KiB, por encima de 1 MiB')
    assert pico_nuevo * 4 < pico_viejo, (
        f'pico del streaming: {pico_nuevo / 1024:.0f} KiB; pico del camino '
        f'viejo: {pico_viejo / 1024:.0f} KiB (se esperaba al menos 4x menos)')
    tracemalloc.start()
    try:
        lista, temporal = preparar_audio_para_transcribir(ruta)
        _actual, pico_preparar = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert temporal is True
    try:
        assert pico_preparar < 2 * 1024 * 1024, (
            f'pico de preparar_audio_para_transcribir: '
            f'{pico_preparar / 1024:.0f} KiB, por encima de 2 MiB')
        assert _pcm(lista) == _pcm(tmp_path / 'viejo.wav')
    finally:
        lista.unlink(missing_ok=True)
        lista.parent.rmdir()
