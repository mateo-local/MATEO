"""MATEO 1.6.9 — rama Windows de la lectura segura del registro.

HALLAZGO 1 (ALTA, P0 — verificado contra el código real): en Windows
`_O_NOFOLLOW` vale 0, así que `os.open()` seguía un enlace simbólico o
reparse point en el sitio del registro, y la comprobación posterior
fstat-vs-stat tampoco lo detectaba porque `stat()` sigue el enlace y
devuelve la información del destino. Arreglo
(`services/voice.py`, `_leer_registro_seguro_windows`): apertura con
CreateFileW + FILE_FLAG_OPEN_REPARSE_POINT, rechazo si el identificador
es un reparse point, ruta final (GetFinalPathNameByHandleW) dentro del
directorio del registro, identidad del archivo abierto (volumen +
índice) y DACL efectiva leída SOBRE EL IDENTIFICADOR ABIERTO
(GetSecurityInfo + la misma comprobación de `_dacl_restrictiva` que la
verificación por ruta), con compartición de solo lectura y
re-verificación de identidad tras leer. En POSIX el camino O_NOFOLLOW
se deja tal cual.

Todo con `_FakeWin32` (el simulador del contrato real de la API, mismo
patrón que `core/project_tools.py`): la rama Windows real queda
PENDIENTE DE PRUEBA EN WINDOWS REAL —aquí solo se verifica por código
+ simulación— y así queda documentado en el docstring de la función.
"""
import json
import os

import pytest

import services.voice as voice
from services.voice import _FakeWin32, _sha256_file


@pytest.fixture
def registro(tmp_path, monkeypatch):
    """Registro válido en un temporal, con los globales del módulo
    apuntando allí (el escritor real `registrar_instalacion`)."""
    datos = tmp_path / 'datos'
    reg_dir = datos / 'integrity'
    reg_path = reg_dir / 'install-records.json'
    monkeypatch.setattr(voice, 'INTEGRITY_REGISTRY_DIR', reg_dir)
    monkeypatch.setattr(voice, 'INTEGRITY_REGISTRY_PATH', reg_path)
    objetivo = tmp_path / 'whisper-cli.exe'
    objetivo.write_bytes(b'MZ')
    assert voice.registrar_instalacion('whisper-engine', objetivo)
    return reg_dir, reg_path, objetivo


# ------------------------------------------------- control positivo
def test_win32_registro_valido_se_lee(registro):
    """Un registro válido y protegido se lee por la rama Windows."""
    reg_dir, reg_path, objetivo = registro
    datos = voice._leer_registro_seguro_windows(_FakeWin32())
    data = json.loads(datos)
    assert data['entries']['whisper-engine']['sha256'] == _sha256_file(objetivo)
    assert data['entries']['whisper-engine']['path'] == str(objetivo.resolve())


def test_win32_apertura_solo_lectura_compartida(registro):
    """La apertura pide solo FILE_SHARE_READ: nadie puede escribir ni
    borrar el registro mientras se lee (igual que en 1.6.7 en
    project_tools)."""
    fake = _FakeWin32()
    voice._leer_registro_seguro_windows(fake)
    assert fake.last_share == voice._WIN32_FILE_SHARE_READ


def test_win32_sin_registro_lanza_file_not_found(registro):
    reg_dir, reg_path, _ = registro
    reg_path.unlink()
    with pytest.raises(FileNotFoundError):
        voice._leer_registro_seguro_windows(_FakeWin32())


# ------------------------------------------------- enlace / reparse point
def test_win32_enlace_simbolico_rechazado_sin_leer(registro, tmp_path):
    """El registro es un enlace simbólico a un archivo válido con
    contenido bueno: no se sigue el enlace y no se devuelve nada."""
    reg_dir, reg_path, _ = registro
    contenido = reg_path.read_bytes()
    destino = tmp_path / 'registro-ajeno.json'
    destino.write_bytes(contenido)
    os.chmod(destino, 0o600)
    reg_path.unlink()
    os.symlink(destino, reg_path)
    with pytest.raises(OSError, match='enlace o reparse point'):
        voice._leer_registro_seguro_windows(_FakeWin32())


def test_logica_vieja_windows_aceptaba_el_enlace(registro, tmp_path):
    """SENSIBILIDAD: la lógica vieja de Windows —abrir sin
    FILE_FLAG_OPEN_REPARSE_POINT y comparar fstat con stat— LEE el
    destino del enlace sin rechazarlo. Es la prueba de que el hallazgo
    era real (los dos `stat` ven el destino y la identidad coincide) y
    de que es el rechazo de reparse point lo que lo frena ahora: si se
    quitara esa comprobación de la rama nueva, el test de arriba
    fallaría."""
    reg_dir, reg_path, _ = registro
    contenido = reg_path.read_bytes()
    destino = tmp_path / 'registro-ajeno.json'
    destino.write_bytes(contenido)
    reg_path.unlink()
    os.symlink(destino, reg_path)
    fake = _FakeWin32()
    # Lógica vieja: abrir sin OPEN_REPARSE_POINT (sigue el enlace).
    handle = fake.open(str(reg_path), open_reparse_point=False)
    try:
        info_fd = fake.get_file_info(handle)
        info_ruta = os.stat(reg_path)  # stat sigue el enlace, como en Windows
        assert (info_fd['volume_serial'], info_fd['file_index_high'],
                info_fd['file_index_low']) == (
            info_ruta.st_dev, (info_ruta.st_ino >> 32) & 0xFFFFFFFF,
            info_ruta.st_ino & 0xFFFFFFFF)
        assert fake.read(handle, 65536) == contenido  # lee el destino
    finally:
        fake.close(handle)
    # Y la lógica nueva lo rechaza.
    with pytest.raises(OSError, match='enlace o reparse point'):
        voice._leer_registro_seguro_windows(_FakeWin32())


# ------------------------------------------------- ruta final fuera
def test_win32_ruta_final_fuera_del_directorio_rechazada(tmp_path, monkeypatch):
    """El archivo es regular y no es un enlace, pero su directorio
    padre es un enlace (junction) que lo saca fuera del directorio del
    registro: la ruta final resuelta cae fuera y se rechaza."""
    real = tmp_path / 'real'
    real.mkdir()
    enlace_dir = tmp_path / 'integrity'
    os.symlink(real, enlace_dir)
    reg_path = enlace_dir / 'install-records.json'
    monkeypatch.setattr(voice, 'INTEGRITY_REGISTRY_DIR', enlace_dir)
    monkeypatch.setattr(voice, 'INTEGRITY_REGISTRY_PATH', reg_path)
    objetivo = tmp_path / 'whisper-cli.exe'
    objetivo.write_bytes(b'MZ')
    assert voice.registrar_instalacion('whisper-engine', objetivo)
    assert reg_path.is_file()  # el registro se escribió a través del enlace
    with pytest.raises(OSError, match='fuera de su directorio'):
        voice._leer_registro_seguro_windows(_FakeWin32())


def test_win32_directorio_como_registro_rechazado(registro):
    """El sitio del registro es un directorio, no un archivo regular."""
    reg_dir, reg_path, _ = registro
    reg_path.unlink()
    reg_path.mkdir()
    with pytest.raises(OSError, match='no es un archivo regular'):
        voice._leer_registro_seguro_windows(_FakeWin32())


# ------------------------------------------------- DACL sobre el identificador
def test_win32_dacl_no_restrictiva_del_archivo_rechazada(registro):
    """La DACL del archivo abierto no es restrictiva: se rechaza sin
    leer nada. Es la DACL del identificador, no la de la ruta."""
    reg_dir, reg_path, _ = registro
    fake = _FakeWin32(no_restrictivo={str(reg_path)})
    with pytest.raises(OSError, match='no está protegido'):
        voice._leer_registro_seguro_windows(fake)


def test_win32_dacl_no_restrictiva_del_directorio_rechazada(registro):
    """La DACL del directorio del registro no es restrictiva."""
    reg_dir, reg_path, _ = registro
    fake = _FakeWin32(no_restrictivo={str(reg_dir)})
    with pytest.raises(OSError, match='no está protegido'):
        voice._leer_registro_seguro_windows(fake)


# ------------------------------------------------- errores de API (fail-closed)
@pytest.mark.parametrize('fallo', ['create', 'final_path', 'file_info',
                                   'read', 'security_info'])
def test_win32_error_de_api_rechaza_fail_closed(registro, fallo):
    """Cualquier error de la API Win32 rechaza la lectura: nunca se
    devuelve contenido a medias ni se supone nada."""
    with pytest.raises(OSError):
        voice._leer_registro_seguro_windows(_FakeWin32(fail={fallo}))


def test_win32_segunda_info_falla_rechaza(registro):
    """La re-verificación de identidad tras leer falla: el contenido
    leído se descarta en vez de devolverse."""
    with pytest.raises(OSError):
        voice._leer_registro_seguro_windows(
            _FakeWin32(fail_second_info=True))


def test_win32_cambio_durante_lectura_rechazado(registro):
    """Un escritor modifica el registro mientras se lee (contenido
    añadido in situ): la re-verificación de identidad y tamaño lo
    detecta y se rechaza el contenido."""
    reg_dir, reg_path, _ = registro
    tocado = []

    def _tocar():
        if not tocado:
            tocado.append(True)
            with open(reg_path, 'ab') as handle:
                handle.write(b'{"modificado": true}')

    with pytest.raises(OSError, match='cambió mientras se leía'):
        voice._leer_registro_seguro_windows(_FakeWin32(on_read=_tocar))
    assert tocado, 'el gancho de modificación no llegó a ejecutarse'


# ------------------------------------------------- cableado del despacho
def test_leer_registro_seguro_despacha_a_la_rama_windows(registro, monkeypatch):
    """Con os.name == 'nt', `_leer_registro_seguro` usa la rama Windows
    (aquí con `_FakeWin32` inyectado en lugar del `_RealWin32`, que en
    Linux no se puede instanciar). Y sin registro, el despacho mantiene
    el contrato ({}, True)."""
    reg_dir, reg_path, objetivo = registro
    esperado = _sha256_file(objetivo)  # antes de parchear os.name: Path
    # pasaría a ser WindowsPath y no podría abrir el archivo en Linux.
    fake = _FakeWin32()
    monkeypatch.setattr(voice, '_RealWin32', lambda: fake)
    monkeypatch.setattr(os, 'name', 'nt')
    datos = voice._leer_registro_seguro()
    data = json.loads(datos)
    assert data['entries']['whisper-engine']['sha256'] == esperado
    reg_path.unlink()
    assert voice._cargar_registro_instalacion() == ({}, True)
