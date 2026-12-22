"""Hallazgo 5 (1.6.8): topes de descompresión en `_safe_extract`.

`Installer._safe_extract` validaba rutas que escapan, separadores de
Windows y enlaces simbólicos, pero no limitaba el tamaño total
descomprimido, el número de entradas ni el tamaño individual antes de
`extractall()`: un ZIP bomba (pocos KB comprimidos, gigabytes
descomprimidos) se extraía entero. Ahora se reutiliza la estructura de
`core/knowledge_index.py::_validar_zip_seguro` (total, entradas,
individual, validar todo ANTES de extraer) con valores dimensionados
para runtimes (`MAX_RUNTIME_ZIP_*` en `services/downloader.py`) y la
extracción es entrada por entrada con los topes re-comprobados sobre los
bytes reales escritos.

Los topes se bajan con `monkeypatch` en las pruebas para no fabricar
bombas de gigabytes: el código lee los topes como globales del módulo,
así que parchearlos aquí equivale a probarlos con sus valores reales.
"""
import struct
import zipfile

import pytest

import services.downloader as dl


def _zip_con(path, archivos, compresion=zipfile.ZIP_DEFLATED):
    """Escribe un ZIP con `archivos` = [(nombre, bytes), ...]."""
    with zipfile.ZipFile(path, 'w', compresion) as z:
        for nombre, datos in archivos:
            z.writestr(nombre, datos)
    return path


def _contenido(destino):
    """Archivos extraídos bajo `destino`, como rutas relativas."""
    return sorted(p.relative_to(destino).as_posix()
                  for p in destino.rglob('*') if p.is_file())


def test_safe_extract_rechaza_zip_bomba_sin_extraer_nada(tmp_path, monkeypatch):
    """H-05: un ZIP de pocos KB que declara 5 MB descomprimidos se rechaza
    entero y no se escribe ni un archivo (la validación es ANTES de extraer)."""
    monkeypatch.setattr(dl, 'MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES', 1_000_000)
    paquete = _zip_con(tmp_path / 'bomba.zip',
                       [('grande.bin', b'\0' * 5_000_000)])
    assert paquete.stat().st_size < 50_000  # la bomba es pequeña comprimida
    destino = tmp_path / 'destino'
    destino.mkdir()
    with pytest.raises(RuntimeError, match='descomprimidos'):
        dl.Installer()._safe_extract(paquete, destino)
    assert _contenido(destino) == []


def test_safe_extract_rechaza_demasiadas_entradas_sin_extraer_nada(tmp_path, monkeypatch):
    """H-05: un ZIP con más entradas que el tope se rechaza entero."""
    monkeypatch.setattr(dl, 'MAX_RUNTIME_ZIP_ENTRADAS', 10)
    paquete = _zip_con(tmp_path / 'muchos.zip',
                       [(f'f{i:02}.txt', b'x') for i in range(12)])
    destino = tmp_path / 'destino'
    destino.mkdir()
    with pytest.raises(RuntimeError, match='entradas'):
        dl.Installer()._safe_extract(paquete, destino)
    assert _contenido(destino) == []


def test_safe_extract_no_extrae_nada_si_una_entrada_tardia_supera_el_tope(tmp_path, monkeypatch):
    """H-05: la validación cubre TODOS los miembros antes de extraer: aunque
    la primera entrada sea legítima, si una posterior supera el tope no se
    extrae ni la primera."""
    monkeypatch.setattr(dl, 'MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES', 1_000_000)
    paquete = _zip_con(tmp_path / 'mixto.zip',
                       [('bueno.txt', b'ok'),
                        ('bomba.bin', b'\0' * 5_000_000)])
    destino = tmp_path / 'destino'
    destino.mkdir()
    with pytest.raises(RuntimeError, match='descomprimidos'):
        dl.Installer()._safe_extract(paquete, destino)
    assert _contenido(destino) == []


def test_safe_extract_acepta_zip_legitimo_con_subcarpetas(tmp_path):
    """Un ZIP normal (ejecutables, DLL y subcarpetas) se extrae igual que
    antes, con los topes por defecto."""
    paquete = _zip_con(tmp_path / 'bueno.zip',
                       [('llama-server.exe', b'EXE'),
                        ('libggml.dll', b'DLL'),
                        ('datos/nota.txt', b'hola\n')],
                       compresion=zipfile.ZIP_STORED)
    destino = tmp_path / 'destino'
    destino.mkdir()
    dl.Installer()._safe_extract(paquete, destino)
    assert (destino / 'llama-server.exe').read_bytes() == b'EXE'
    assert (destino / 'libggml.dll').read_bytes() == b'DLL'
    assert (destino / 'datos' / 'nota.txt').read_text(encoding='utf-8') == 'hola\n'


def test_safe_extract_acepta_zip_justo_en_el_limite(tmp_path, monkeypatch):
    """Con los topes bajados por encima del tamaño real, el ZIP se extrae:
    los topes rechazan, no estorban a los paquetes legítimos."""
    monkeypatch.setattr(dl, 'MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES', 100)
    monkeypatch.setattr(dl, 'MAX_RUNTIME_ZIP_ENTRADAS', 5)
    paquete = _zip_con(tmp_path / 'justo.zip', [('a.bin', b'x' * 50)])
    destino = tmp_path / 'destino'
    destino.mkdir()
    dl.Installer()._safe_extract(paquete, destino)
    assert (destino / 'a.bin').read_bytes() == b'x' * 50


def test_safe_extract_sigue_rechazando_rutas_que_escapan(tmp_path):
    """Las protecciones que ya había (rutas que escapan, separadores de
    Windows) siguen funcionando en el nuevo camino de extracción."""
    for nombre in ('../evil.txt', 'sub\\..\\..\\evil.txt'):
        paquete = _zip_con(tmp_path / 'malo.zip', [(nombre, b'x')])
        destino = tmp_path / 'destino'
        destino.mkdir(exist_ok=True)
        with pytest.raises(RuntimeError, match='ruta insegura'):
            dl.Installer()._safe_extract(paquete, destino)
        assert not (tmp_path / 'evil.txt').exists()
        assert _contenido(destino) == []


def test_safe_extract_sigue_rechazando_enlaces_simbolicos(tmp_path):
    """Un enlace simbólico dentro del ZIP se rechaza sin extraer nada."""
    paquete = tmp_path / 'link.zip'
    info = zipfile.ZipInfo('enlace')
    info.external_attr = (0o120000 | 0o777) << 16
    with zipfile.ZipFile(paquete, 'w') as z:
        z.writestr(info, 'destino')
    destino = tmp_path / 'destino'
    destino.mkdir()
    with pytest.raises(RuntimeError, match='simbólico'):
        dl.Installer()._safe_extract(paquete, destino)
    assert _contenido(destino) == []


def test_safe_extract_aborta_si_la_cabecera_central_miente(tmp_path, monkeypatch):
    """Defensa en profundidad: si el directorio central declara 100 bytes
    pero la entrada expande 2 MB reales, el paquete se rechaza y no queda
    archivo parcial. En la práctica es el propio `zipfile` quien delata
    la mentira (trunca la salida al tamaño declarado y el CRC ya no
    cuadra); el tope sobre bytes escritos de `_safe_extract` es la segunda
    red por si una cabecera miente de una forma que `zipfile` no detecte.
    Da igual cuál de las dos salte: lo que se comprueba es el rechazo y
    que el staging quede vacío."""
    monkeypatch.setattr(dl, 'MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES', 1_000_000)
    paquete = tmp_path / 'mentiroso.zip'
    _zip_con(paquete, [('grande.bin', b'\0' * 2_000_000)])
    raw = bytearray(paquete.read_bytes())
    idx = raw.find(b'PK\x01\x02')
    assert idx >= 0
    # En la cabecera del directorio central el tamaño descomprimido va en
    # el offset 24 (4 bytes, little-endian): se miente a 100 bytes.
    raw[idx + 24:idx + 28] = struct.pack('<I', 100)
    paquete.write_bytes(bytes(raw))
    destino = tmp_path / 'destino'
    destino.mkdir()
    with pytest.raises((RuntimeError, zipfile.BadZipFile)):
        dl.Installer()._safe_extract(paquete, destino)
    assert _contenido(destino) == []
