"""Hallazgo 6 (1.6.9, MEDIA) — Presupuesto compartido de extracción ZIP.

`Installer._safe_extract` aplicaba 2 GiB / 5000 entradas POR PAQUETE, pero
`install_runtime` extrae dos ZIP (motor + cudart) en el mismo staging, así
que dos paquetes podían sumar 4 GiB aunque cada uno cumpliera su máximo
individual. El arreglo: `ExtractionBudget`, un contador compartido que
`install_runtime` crea una vez y pasa a cada `_safe_extract`; los bytes
REALES extraídos se acumulan y si el total supera el tope compartido
(3 GiB — dimensionado en `services/downloader.py` para la instalación
CUDA real, ~1,1-1,5 GB descomprimidos, con ~2x de margen) la instalación
se aborta y el staging temporal se borra entero.

Los topes se bajan con `monkeypatch` en las pruebas para no fabricar
bombas de gigabytes: el código lee los topes como globales del módulo.
Las pruebas de `install_runtime` no descargan nada: se sustituyen
`_find_assets` y `_download` por dobles que entregan ZIP locales.
"""
import shutil
import struct
import zipfile
from pathlib import Path

import pytest

import services.downloader as dl
from core.config import USER_RUNTIME

URL_MOTOR = ('https://github.com/ggml-org/llama.cpp/releases/download/b1/'
             'llama-b1-bin-win-cuda-12.4-x64.zip')
URL_CUDART = ('https://github.com/ggml-org/llama.cpp/releases/download/b1/'
              'cudart-llama-b1-bin-win-cuda-12.4-x64.zip')
DIGEST = 'sha256:' + 'a' * 64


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


@pytest.fixture(autouse=True)
def _limpiar_runtime():
    """`install_runtime` escribe de verdad en USER_RUNTIME (temporal de
    pruebas por `conftest.py`, pero compartido por toda la suite): se
    borra lo que cada test instale para no contaminar a los demás."""
    antes = {p.name for p in USER_RUNTIME.iterdir()} if USER_RUNTIME.exists() else set()
    yield
    if USER_RUNTIME.exists():
        for p in USER_RUNTIME.iterdir():
            if p.name not in antes:
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink(missing_ok=True)
    bak = USER_RUNTIME.parent / (USER_RUNTIME.name + '.bak')
    shutil.rmtree(bak, ignore_errors=True)


def _instalar_con_dobles(monkeypatch, zips_por_url):
    """Sustituye la búsqueda y la descarga por dobles locales y devuelve
    el instalador listo para `install_runtime`."""
    assets = [{'browser_download_url': url, 'digest': DIGEST, 'name': url.rsplit('/', 1)[-1]}
              for url in zips_por_url]
    monkeypatch.setattr(dl.Installer, '_find_assets',
                        lambda self, cuda=True, compute_cap=0: assets)

    def _falso_download(self, url, target, label, expected_sha256=None):
        shutil.copy2(zips_por_url[url], target)
        return target

    monkeypatch.setattr(dl.Installer, '_download', _falso_download)
    monkeypatch.setattr(dl, '_verify_runtime_archive', lambda archive, asset: True)
    return dl.Installer()


def test_dos_zip_juntos_superan_presupuesto_segundo_rechazado_sin_parcial(tmp_path, monkeypatch):
    """H-06: dos ZIP de 600 bytes cada uno superan juntos un presupuesto de
    1000 bytes aunque cada uno cumpla su tope por paquete: el segundo se
    rechaza ANTES de escribir nada y no deja parcial; el primero queda
    intacto."""
    monkeypatch.setattr(dl, 'MAX_RUNTIME_ZIP_DESCOMPRIMIDO_TOTAL_BYTES', 1000)
    presupuesto = dl.ExtractionBudget()
    zip1 = _zip_con(tmp_path / 'uno.zip', [('a.bin', b'x' * 600)])
    zip2 = _zip_con(tmp_path / 'dos.zip', [('b.bin', b'y' * 600)])
    destino = tmp_path / 'destino'
    destino.mkdir()

    instalador = dl.Installer()
    instalador._safe_extract(zip1, destino, presupuesto)
    assert presupuesto.total == 600  # los bytes reales cargan al presupuesto
    with pytest.raises(RuntimeError, match='más de'):
        instalador._safe_extract(zip2, destino, presupuesto)
    assert _contenido(destino) == ['a.bin']  # nada del segundo ZIP
    assert presupuesto.total == 600  # el rechazo no suma bytes


def test_dos_zip_dentro_del_presupuesto_pasan(tmp_path, monkeypatch):
    """H-06: dos ZIP que juntos caben en el presupuesto se extraen los dos
    y el contador acumula ambos."""
    monkeypatch.setattr(dl, 'MAX_RUNTIME_ZIP_DESCOMPRIMIDO_TOTAL_BYTES', 1000)
    presupuesto = dl.ExtractionBudget()
    zip1 = _zip_con(tmp_path / 'uno.zip', [('a.bin', b'x' * 400)])
    zip2 = _zip_con(tmp_path / 'dos.zip', [('b.bin', b'y' * 400)])
    destino = tmp_path / 'destino'
    destino.mkdir()

    instalador = dl.Installer()
    instalador._safe_extract(zip1, destino, presupuesto)
    instalador._safe_extract(zip2, destino, presupuesto)
    assert _contenido(destino) == ['a.bin', 'b.bin']
    assert presupuesto.total == 800


def test_budget_consumir_aborta_al_pasar_el_tope():
    """H-06 (sensibilidad): el contador mismo frena en cuanto el total
    supera el tope, y el rechazo no suma los bytes que no cupieron."""
    presupuesto = dl.ExtractionBudget(limite=1000)
    presupuesto.consumir(600)
    assert presupuesto.total == 600
    with pytest.raises(RuntimeError, match='más de'):
        presupuesto.consumir(500)
    assert presupuesto.total == 600
    presupuesto.consumir(400)  # justo en el tope sí cabe
    assert presupuesto.total == 1000


def test_presupuesto_tambien_frena_cabecera_que_miente(tmp_path, monkeypatch):
    """H-06 (sensibilidad): un ZIP cuya cabecera central declara 100 bytes
    pero expande 2000 reales no cuela por el presupuesto: da igual que
    salte el tope de bytes reales o que `zipfile` delate la mentira por
    CRC — lo que se comprueba es el rechazo y que el staging quede vacío."""
    monkeypatch.setattr(dl, 'MAX_RUNTIME_ZIP_DESCOMPRIMIDO_TOTAL_BYTES', 1000)
    paquete = tmp_path / 'mentiroso.zip'
    _zip_con(paquete, [('grande.bin', b'\0' * 2_000)])
    raw = bytearray(paquete.read_bytes())
    idx = raw.find(b'PK\x01\x02')
    assert idx >= 0
    raw[idx + 24:idx + 28] = struct.pack('<I', 100)
    paquete.write_bytes(bytes(raw))
    destino = tmp_path / 'destino'
    destino.mkdir()
    with pytest.raises((RuntimeError, zipfile.BadZipFile)):
        dl.Installer()._safe_extract(paquete, destino, dl.ExtractionBudget())
    assert _contenido(destino) == []


def test_install_runtime_dos_zip_dentro_del_presupuesto_instala(tmp_path, monkeypatch):
    """H-06: una instalación con dos ZIP (motor + cudart) dentro del
    presupuesto compartido instala los dos: exe + DLL en USER_RUNTIME y
    sin staging residual."""
    monkeypatch.setattr(dl, 'MAX_RUNTIME_ZIP_DESCOMPRIMIDO_TOTAL_BYTES', 5000)
    zip_motor = _zip_con(tmp_path / 'motor.zip',
                         [('llama-server.exe', b'EXE' * 200),
                          ('libggml.dll', b'DLL' * 25)])
    zip_cudart = _zip_con(tmp_path / 'cudart.zip',
                          [('cudart64_12.dll', b'CU' * 50)])
    instalador = _instalar_con_dobles(monkeypatch, {URL_MOTOR: zip_motor,
                                                    URL_CUDART: zip_cudart})

    resultado = instalador.install_runtime(cuda=True)

    assert resultado == USER_RUNTIME / 'llama-server.exe'
    assert (USER_RUNTIME / 'llama-server.exe').read_bytes() == b'EXE' * 200
    assert (USER_RUNTIME / 'libggml.dll').exists()
    assert (USER_RUNTIME / 'cudart64_12.dll').exists()
    assert (USER_RUNTIME / 'runtime.sha256').exists()
    assert not list(USER_RUNTIME.parent.glob('.runtime-staging-*'))


def test_install_runtime_dos_zip_superan_presupuesto_aborta_y_limpia(tmp_path, monkeypatch):
    """H-06: dos ZIP que juntos superan el presupuesto compartido abortan
    la instalación: no queda nada instalado a medias y el staging
    temporal se borra entero."""
    monkeypatch.setattr(dl, 'MAX_RUNTIME_ZIP_DESCOMPRIMIDO_TOTAL_BYTES', 1000)
    zip_motor = _zip_con(tmp_path / 'motor.zip',
                         [('llama-server.exe', b'EXE' * 200),  # 600 bytes
                          ('libggml.dll', b'DLL' * 25)])
    zip_cudart = _zip_con(tmp_path / 'cudart.zip',
                          [('cudart64_12.dll', b'CU' * 300)])  # 600 bytes
    instalador = _instalar_con_dobles(monkeypatch, {URL_MOTOR: zip_motor,
                                                    URL_CUDART: zip_cudart})

    with pytest.raises(RuntimeError, match='más de'):
        instalador.install_runtime(cuda=True)

    assert not (USER_RUNTIME / 'llama-server.exe').exists()
    assert not (USER_RUNTIME / 'libggml.dll').exists()
    assert not (USER_RUNTIME / 'cudart64_12.dll').exists()
    assert not (USER_RUNTIME / 'runtime.sha256').exists()
    assert not list(USER_RUNTIME.parent.glob('.runtime-staging-*'))
