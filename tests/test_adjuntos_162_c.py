"""Adjuntos 1.6.2 — agente C: límites de extracción de PDF (N-02) y
remuestreo de audio por bloques con arrays compactos (N-03).

N-02: antes `KnowledgeIndex.extract` hacía `'\n'.join(...)` sobre TODAS
las páginas del PDF y `leer_documento` solo recortaba después, así que un
PDF fabricado a mano agotaba memoria/CPU antes de que ningún tope actuara.
Ahora el tope de caracteres corta DURANTE la lectura, hay tope de páginas
y tope de tiempo. Los tests usan PDFs sintéticos reales (fpdf2) y un
`PdfReader` falso que cuenta las llamadas a `extract_text`, para demostrar
el corte temprano sin depender de tiempos.

N-03: antes `_leer_muestras_wav` leía el WAV entero con `readframes()` y
lo convertía en listas de enteros y luego de flotantes de Python (12 MB
de audio podían volverse cientos de MB de objetos). Ahora se lee por
bloques y todo son `array('f')` compactos (4 bytes por muestra), con
límite de duración y de muestras comprobado en la cabecera, antes de leer
ni un frame.

Sin modelos, sin binarios, sin descargas y sin micrófono.
"""
import math
import struct
import sys
import tracemalloc
import wave
from array import array
from pathlib import Path

import pytest

from core.knowledge_index import DocumentoDemasiadoGrandeError, KnowledgeIndex
from core.limites import (MAX_AUDIO_DURACION_SEGUNDOS, MAX_AUDIO_MUESTRAS,
                          MAX_PAGINAS_PDF)
from services.adjuntos import (
    AdjuntoError,
    _escribir_wav_16k,
    _leer_muestras_wav,
    _remuestrear_a_16k,
    leer_documento,
    preparar_audio_para_transcribir,
)


# ------------------------------------------------------------------ helpers
def _pdf(tmp_path, nombre, paginas):
    """PDF real con `paginas` páginas; cada elemento es el texto de una
    página (o None para una página casi vacía)."""
    from fpdf import FPDF

    ruta = tmp_path / nombre
    pdf = FPDF()
    pdf.set_font('Helvetica', size=10)
    for texto in paginas:
        pdf.add_page()
        if texto:
            pdf.multi_cell(0, 5, texto)
    pdf.output(ruta)
    return ruta


def _tono_bytes(rate, freq, segundos=1, canales=1, bits=16):
    """Un segundo (o más) de tono como bytes PCM, construyendo un solo
    segundo y repitiéndolo: generar muestra a muestra 30 s de estéreo
    tardaría demasiado en el propio test."""
    n = rate * segundos
    valores = [int(12000 * math.sin(2 * math.pi * freq * i / rate))
               for i in range(n)]
    if bits == 8:
        mono = bytes(int(127 + 127 * math.sin(2 * math.pi * freq * i / rate))
                     for i in range(n))
    elif bits == 16:
        mono = array('h', valores).tobytes()
    elif bits == 24:
        mono = b''.join(v.to_bytes(3, 'little', signed=True) for v in valores)
    else:
        mono = array('i', [v * 1000 for v in valores]).tobytes()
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
         freq=440):
    ruta = tmp_path / nombre
    frames = _tono_bytes(rate, freq, segundos=1, canales=canales, bits=bits)
    with wave.open(str(ruta), 'wb') as handle:
        handle.setnchannels(canales)
        handle.setsampwidth(bits // 8)
        handle.setframerate(rate)
        for _ in range(segundos):
            handle.writeframes(frames)
    return ruta


def _wav_cabecera_forjada(tmp_path, nombre, rate, frames_declarados,
                          canales=1, bits=16):
    """WAV diminuto cuya cabecera declara `frames_declarados` frames: es
    como se ve un WAV con la cabecera forjada (muchos frames declarados,
    pocos bytes reales). `wave` calcula `getnframes()` desde el tamaño
    declarado del chunk de datos, así que el tope de muestras tiene que
    saltar antes de intentar leer nada."""
    ruta = _wav(tmp_path, nombre, rate=rate, canales=canales, segundos=1,
                bits=bits)
    datos = bytearray(ruta.read_bytes())
    pos = datos.find(b'data')
    assert pos >= 0, 'el WAV no trae chunk de datos'
    struct.pack_into('<I', datos, pos + 4,
                     frames_declarados * canales * (bits // 8))
    ruta.write_bytes(bytes(datos))
    with wave.open(str(ruta), 'rb') as handle:
        assert handle.getnframes() == frames_declarados
    return ruta


def _rms(muestras):
    return math.sqrt(sum(v * v for v in muestras) / len(muestras))


# --------------------------------------------------------------------- N-02
def test_extract_pdf_corta_temprano_sin_leer_las_paginas_que_sobran(monkeypatch):
    """La prueba clave de N-02: con un lector falso que cuenta las llamadas
    a `extract_text`, extraer 5.000 caracteres de un PDF de 50 páginas
    tiene que leer UNA sola página, no las 50. Antes se leían todas y el
    recorte era posterior.

    H9 (1.6.3): el bucle vive ahora en `_extraer_pdf_trabajador`, que
    `extract` corre en un proceso hijo; el contador del lector falso
    solo se ve desde el mismo proceso (lo que el hijo cuenta no vuelve
    al padre), así que esta prueba llama al trabajador directamente en
    este proceso, con el mismo lector falso. El camino completo por el
    hijo se prueba en `tests/test_pdf_aislado_163.py`."""
    from core.knowledge_index import _extraer_pdf_trabajador

    class PaginaFalsa:
        llamadas = 0

        def __init__(self, texto):
            self._texto = texto

        def extract_text(self):
            PaginaFalsa.llamadas += 1
            return self._texto

    class LectorFalso:
        def __init__(self, ruta):
            self.pages = [PaginaFalsa('palabra ' * 2000) for _ in range(50)]

    class ConexionFalsa:
        """Pipe mínimo: solo guarda lo que el trabajador envía."""

        def __init__(self):
            self.enviado = None

        def send(self, mensaje):
            self.enviado = mensaje

        def close(self):
            pass

    PaginaFalsa.llamadas = 0
    monkeypatch.setattr('pypdf.PdfReader', LectorFalso)
    conexion = ConexionFalsa()
    _extraer_pdf_trabajador(Path('falso.pdf'), 5000, MAX_PAGINAS_PDF,
                            conexion)
    estado, texto = conexion.enviado
    assert estado == 'ok'
    assert len(texto) == 5000
    assert PaginaFalsa.llamadas == 1, (
        f'se leyeron {PaginaFalsa.llamadas} páginas para 5.000 caracteres')


def test_extract_pdf_real_corta_en_max_chars_y_no_llega_al_final(tmp_path):
    """Con un PDF real: 40 páginas de ~4.000 caracteres, tope de 5.000.
    El texto de la primera página está, el centinela de la última no, y
    la longitud es exactamente el tope."""
    paginas = [f'Pagina {i} ' + 'palabra ' * 500 for i in range(39)]
    paginas.append('SENTINELAFINAL ' + 'palabra ' * 500)
    ruta = _pdf(tmp_path, 'largo.pdf', paginas)
    idx = KnowledgeIndex(path=':memory:')
    texto = idx.extract(ruta, max_chars=5000)
    assert len(texto) == 5000
    assert 'Pagina 0' in texto
    assert 'SENTINELAFINAL' not in texto
    idx.close()


def test_extract_pdf_sin_tope_lee_el_documento_completo(tmp_path):
    ruta = _pdf(tmp_path, 'tres.pdf',
                ['Primera pagina de prueba.', 'Segunda pagina de prueba.',
                 'Tercera pagina de prueba.'])
    idx = KnowledgeIndex(path=':memory:')
    texto = idx.extract(ruta)
    assert 'Primera pagina' in texto
    assert 'Segunda pagina' in texto
    assert 'Tercera pagina' in texto
    idx.close()


def test_extract_pdf_rechaza_demasiadas_paginas(tmp_path):
    """201 páginas de poco texto: el tope de páginas (200) salta aunque el
    texto total sea pequeño, porque el coste está en extraer página a
    página. El error es claro, no un «corrupto» genérico."""
    ruta = _pdf(tmp_path, 'muchas.pdf',
                [f'Pagina {i} con poco texto.' for i in range(MAX_PAGINAS_PDF + 1)])
    idx = KnowledgeIndex(path=':memory:')
    with pytest.raises(DocumentoDemasiadoGrandeError, match='páginas'):
        idx.extract(ruta)
    with pytest.raises(AdjuntoError, match='páginas'):
        leer_documento(ruta)
    idx.close()


def test_extract_pdf_acepta_justo_el_maximo_de_paginas(tmp_path):
    ruta = _pdf(tmp_path, 'justo.pdf',
                [f'Pagina {i} con poco texto.' for i in range(MAX_PAGINAS_PDF)])
    idx = KnowledgeIndex(path=':memory:')
    texto = idx.extract(ruta)
    assert 'Pagina 0' in texto
    assert f'Pagina {MAX_PAGINAS_PDF - 1}' in texto
    idx.close()


def test_extract_pdf_con_tope_de_paginas_personalizado(tmp_path):
    ruta = _pdf(tmp_path, 'cinco.pdf',
                [f'Pagina {i}.' for i in range(5)])
    idx = KnowledgeIndex(path=':memory:')
    with pytest.raises(DocumentoDemasiadoGrandeError, match='páginas'):
        idx.extract(ruta, max_pages=2)
    assert 'Pagina 0' in idx.extract(ruta, max_pages=5)
    idx.close()


def test_extract_pdf_tiempo_maximo_cancela_la_lectura(tmp_path):
    """Con presupuesto de tiempo 0, la lectura se cancela antes de extraer
    ni una página: el freno de tiempo existe y es comprobable sin
    depender de tiempos reales."""
    ruta = _pdf(tmp_path, 'pequeno.pdf', ['Texto corto de prueba.'])
    idx = KnowledgeIndex(path=':memory:')
    with pytest.raises(DocumentoDemasiadoGrandeError, match='segundos'):
        idx.extract(ruta, tiempo_max_s=0)
    idx.close()


def test_leer_documento_pdf_trunca_con_aviso_sin_inventar_el_total(tmp_path):
    """60 páginas de ~4.000 caracteres (>200.000 en total): `leer_documento`
    devuelve los primeros 200.000 con aviso. El aviso dice «límite
    alcanzado» y NO inventa el total, porque las páginas que sobran ni se
    leyeron."""
    ruta = _pdf(tmp_path, 'libro.pdf',
                [f'Pagina {i} ' + 'palabra ' * 500 for i in range(60)])
    texto = leer_documento(ruta)
    assert 'truncado' in texto
    assert 'límite alcanzado' in texto
    assert 'Pagina 0' in texto
    # El cuerpo es el tope (200.000) más el aviso, no el documento entero.
    assert len(texto) < 200_000 + 500


# --------------------------------------------------------------------- N-03
def test_leer_muestras_wav_devuelve_array_compacto(tmp_path):
    """Un WAV estéreo de 5 s a 44,1 kHz: el resultado es un `array('f')`
    mono (4 bytes por muestra), no una lista de flotantes de Python
    (~28 bytes por muestra más puntero). Con 220.500 muestras mono, una
    lista ocuparía más de 7 MB solo en objetos; el array, menos de 1 MB."""
    ruta = _wav(tmp_path, 'estereo.wav', rate=44100, canales=2, segundos=5)
    muestras, rate = _leer_muestras_wav(ruta)
    assert isinstance(muestras, array)
    assert muestras.typecode == 'f'
    assert muestras.itemsize == 4
    assert rate == 44100
    assert len(muestras) == 5 * 44100
    # Compacto de verdad: menos que los punteros de una lista con los
    # mismos elementos (8 bytes por elemento, sin contar los flotantes
    # mismos) y cerca de 4 bytes por muestra (el array sobre-reserva algo
    # al crecer por bloques).
    assert sys.getsizeof(muestras) < len(muestras) * 8
    assert sys.getsizeof(muestras) <= len(muestras) * 4 + 128 * 1024
    assert 0 < max(abs(v) for v in muestras) <= 1.0


def test_leer_muestras_wav_24_bits_tambien_es_array_compacto(tmp_path):
    ruta = _wav(tmp_path, 'voz24.wav', rate=22050, canales=1, segundos=1,
                bits=24)
    muestras, rate = _leer_muestras_wav(ruta)
    assert isinstance(muestras, array) and muestras.typecode == 'f'
    assert rate == 22050 and len(muestras) == 22050


def test_leer_muestras_wav_rechaza_duracion_excesiva(tmp_path):
    """601 s a 8 kHz 8 bits mono (4,8 MB de archivo: cabe en el tope de
    12 MB, así que solo el tope de duración lo frena). El rechazo llega
    desde la cabecera, sin leer los casi 5 MB."""
    ruta = tmp_path / 'largo.wav'
    with wave.open(str(ruta), 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(1)
        handle.setframerate(8000)
        handle.writeframes(b'\x80' * (8000 * (MAX_AUDIO_DURACION_SEGUNDOS + 1)))
    assert ruta.stat().st_size < 12 * 1024 * 1024
    with pytest.raises(AdjuntoError, match='minutos|demasiado largo'):
        _leer_muestras_wav(ruta)


def test_leer_muestras_wav_rechaza_demasiadas_muestras(tmp_path):
    """Cabecera forjada: 31 millones de frames declarados a 192 kHz
    (161 s: por debajo del tope de duración, por encima del tope de
    30 millones de muestras) en un archivo de pocos KB. El tope de
    muestras salta antes de leer nada."""
    ruta = _wav_cabecera_forjada(tmp_path, 'forjado.wav', rate=192000,
                                 frames_declarados=MAX_AUDIO_MUESTRAS + 1_000_000)
    assert ruta.stat().st_size < 1024 * 1024
    with pytest.raises(AdjuntoError, match='muestras'):
        _leer_muestras_wav(ruta)


def test_remuestreo_con_array_devuelve_array_y_con_lista_devuelve_lista():
    """La ruta de producción usa arrays compactos; quien pasa una lista
    (como las pruebas anteriores) sigue recibiendo una lista con los
    mismos valores. El remuestreo a 16 kHz no cambia de contenedor."""
    tono_lista = [math.sin(2 * math.pi * 440 * i / 44100)
                  for i in range(44100)]
    salida_lista = _remuestrear_a_16k(tono_lista, 44100)
    assert isinstance(salida_lista, list)
    assert len(salida_lista) == 16000
    assert abs(_rms(salida_lista) - 0.707) < 0.02

    tono_array = array('f', tono_lista)
    salida_array = _remuestrear_a_16k(tono_array, 44100)
    assert isinstance(salida_array, array)
    assert salida_array.typecode == 'f'
    assert len(salida_array) == 16000
    assert abs(_rms(salida_array) - 0.707) < 0.02

    # A 16 kHz se devuelve una copia con los mismos valores, sea lista o array.
    assert _remuestrear_a_16k(tono_lista, 16000) == tono_lista
    assert _remuestrear_a_16k(tono_array, 16000) == tono_array


def test_remuestreo_con_array_mantiene_el_antialiasing():
    """El cambio a arrays no rompe el filtro: un tono de 12 kHz a
    44,1 kHz sigue quedando casi en silencio al bajar a 16 kHz."""
    tono = array('f', (math.sin(2 * math.pi * 12000 * i / 44100)
                       for i in range(44100)))
    salida = _remuestrear_a_16k(tono, 44100)
    assert isinstance(salida, array)
    assert _rms(salida) < 0.05


def test_escribir_wav_16k_acepta_array_y_recorta(tmp_path):
    destino = tmp_path / 'salida.wav'
    _escribir_wav_16k(destino, array('f', [0.0, 0.5, -0.5, 2.0, -2.0]))
    with wave.open(str(destino), 'rb') as handle:
        assert handle.getframerate() == 16000
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2
        assert handle.getnframes() == 5
        frames = handle.readframes(5)
    valores = struct.unpack('<5h', frames)
    assert valores[0] == 0
    assert 16000 <= valores[1] <= 16400
    assert -16400 <= valores[2] <= -16000
    assert valores[3] == 32767, 'por encima de 1.0 se recorta, no se desborda'
    assert valores[4] == -32768


def test_preparar_audio_grande_no_explota_en_memoria(tmp_path):
    """Extremo a extremo con el peor caso documentado (estéreo 44,1 kHz):
    30 s son 2,6 millones de frames y 5,3 millones de muestras. Con las
    listas de antes eso eran cientos de MB de objetos; con arrays, el
    pico trazado queda muy por debajo de 200 MB y el WAV de salida es
    correcto."""
    ruta = _wav(tmp_path, 'grande.wav', rate=44100, canales=2, segundos=30)
    tracemalloc.start()
    try:
        lista, temporal = preparar_audio_para_transcribir(ruta)
        _actual, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert temporal is True
    assert pico < 200 * 1024 * 1024, f'pico de memoria: {pico / 1024 / 1024:.0f} MB'
    try:
        with wave.open(str(lista), 'rb') as handle:
            assert handle.getframerate() == 16000
            assert handle.getnchannels() == 1
            assert handle.getsampwidth() == 2
            assert 470000 <= handle.getnframes() <= 490000
    finally:
        lista.unlink(missing_ok=True)
        lista.parent.rmdir()
