"""Hallazgo 3 (1.6.6, MEDIA) — ventana TOCTOU en Windows.

En Windows no existe O_NOFOLLOW (vale 0), así que la rama POSIX de
`_read_bytes_secure` no protegía nada ahí: `os.open` seguía el enlace,
la comprobación de identidad comparaba dos `stat` que seguían el mismo
enlace y pasaba, y sin /proc la comprobación de raíz se saltaba. La rama
Windows (`_read_bytes_secure_win32`, CreateFileW con
FILE_FLAG_OPEN_REPARSE_POINT + GetFinalPathNameByHandleW +
GetFileInformationByHandle) cierra esa ventana.

La rama Windows real no puede probarse en esta VM Linux: estos tests
ejercen el camino Windows contra `_FakeWin32`, el simulador fiel del
contrato real de CreateFileW/GetFinalPathNameByHandleW/
GetFileInformationByHandle que vive en `core.project_tools`. Lo que aquí
se prueba de verdad es la lógica de la rama Windows (qué acepta, qué
rechaza y que cualquier error de API rechaza); el comportamiento del
Win32 real en Windows solo está verificado por código.
"""
import os

import pytest

from core import project_tools as pt
from core.project_tools import _FakeWin32


def test_win32_acepta_archivo_normal_dentro_del_proyecto(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'main.py'
    target.write_bytes(b'print(1)\n')
    assert pt._read_bytes_secure(target, root, _win32=_FakeWin32()) == b'print(1)\n'
    assert pt._read_text_secure(target, root, _win32=_FakeWin32()) == 'print(1)\n'


def test_win32_rechaza_reparse_point_que_apunta_fuera(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    secreto = fuera / 'secreto.py'
    secreto.write_bytes(b'SECRETO\n')
    enlace = root / 'enlace.py'
    enlace.symlink_to(secreto)
    with pytest.raises(OSError):
        pt._read_bytes_secure(enlace, root, _win32=_FakeWin32())
    # El secreto sigue intacto: no se leyó ni se tocó.
    assert secreto.read_bytes() == b'SECRETO\n'


def test_win32_rechaza_reparse_point_aunque_apunte_dentro(tmp_path):
    # La rama Windows rechaza TODOS los reparse points (igual que la rama
    # POSIX rechaza todos los enlaces con O_NOFOLLOW): el identificador se
    # abre sobre el enlace mismo, no sobre su destino, así que leerlo
    # devolvería los datos del reparse point, no el contenido del archivo.
    root = tmp_path / 'proyecto'
    root.mkdir()
    real = root / 'real.py'
    real.write_bytes(b'real\n')
    alias = root / 'alias.py'
    alias.symlink_to(real)
    with pytest.raises(OSError):
        pt._read_bytes_secure(alias, root, _win32=_FakeWin32())
    assert pt._read_bytes_secure(real, root, _win32=_FakeWin32()) == b'real\n'


def test_win32_rechaza_archivo_fuera_via_directorio_enlazado(tmp_path):
    # El valor de GetFinalPathNameByHandleW: un archivo normal cuya ruta
    # pasa por un directorio enlazado fuera del proyecto tiene ruta final
    # fuera y se rechaza, aunque la ruta pedida empiece dentro.
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'secreto.py').write_bytes(b'SECRETO\n')
    (root / 'sub').symlink_to(fuera, target_is_directory=True)
    with pytest.raises(OSError):
        pt._read_bytes_secure(root / 'sub' / 'secreto.py', root, _win32=_FakeWin32())


def test_win32_rechaza_archivo_fuera_sin_root_no_hace_falta(tmp_path):
    # Sin root no hay comprobación de contención, pero un reparse point
    # se sigue rechazando: la protección no depende de `root`.
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    secreto = fuera / 'secreto.py'
    secreto.write_bytes(b'SECRETO\n')
    enlace = tmp_path / 'enlace.py'
    enlace.symlink_to(secreto)
    with pytest.raises(OSError):
        pt._read_bytes_secure(enlace, None, _win32=_FakeWin32())


@pytest.mark.parametrize('falla', ['create', 'final_path', 'file_info', 'read'])
def test_win32_error_de_api_rechaza_la_lectura(tmp_path, falla):
    # Fail-closed: cualquier error de la API Win32 rechaza la lectura en
    # vez de devolver contenido sin verificar (o parcial).
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'main.py'
    target.write_bytes(b'print(1)\n')
    with pytest.raises(OSError):
        pt._read_bytes_secure(target, root, _win32=_FakeWin32(fail={falla}))


def test_win32_error_en_la_reverificacion_tras_leer_rechaza(tmp_path):
    # Si GetFileInformationByHandle falla en la re-verificación de
    # identidad tras leer, el contenido ya leído NO se devuelve.
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'main.py'
    target.write_bytes(b'print(1)\n')
    with pytest.raises(OSError):
        pt._read_bytes_secure(target, root, _win32=_FakeWin32(fail_second_info=True))


def test_win32_no_deja_identificadores_abiertos_tras_rechazo(tmp_path):
    # Tras un rechazo, el simulador no debe conservar identificadores
    # abiertos (el `finally: close()` de la rama Windows).
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'secreto.py').write_bytes(b'SECRETO\n')
    enlace = root / 'enlace.py'
    enlace.symlink_to(fuera / 'secreto.py')
    fake = _FakeWin32()
    with pytest.raises(OSError):
        pt._read_bytes_secure(enlace, root, _win32=fake)
    assert fake._handles == {}


def test_strip_extended_path_prefix():
    assert pt._strip_extended_path_prefix('\\\\?\\C:\\proyecto\\main.py') == 'C:\\proyecto\\main.py'
    assert pt._strip_extended_path_prefix('\\\\?\\UNC\\servidor\\recurso\\a.py') == '\\\\servidor\\recurso\\a.py'
    assert pt._strip_extended_path_prefix('C:\\proyecto\\main.py') == 'C:\\proyecto\\main.py'


def test_win32_rechaza_directorio(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    sub = root / 'sub'
    sub.mkdir()
    with pytest.raises(OSError):
        pt._read_bytes_secure(sub, root, _win32=_FakeWin32())


def test_fake_reproduce_el_contrato_sin_flag_sigue_el_enlace(tmp_path):
    # Control del simulador: sin FILE_FLAG_OPEN_REPARSE_POINT, CreateFileW
    # sigue el enlace (contrato real). La lectura segura siempre pasa el
    # flag, así que este caso solo documenta que el simulador distingue.
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'secreto.py').write_bytes(b'SECRETO\n')
    enlace = tmp_path / 'enlace.py'
    enlace.symlink_to(fuera / 'secreto.py')
    fake = _FakeWin32()
    handle = fake.open(str(enlace), open_reparse_point=False)
    try:
        assert fake.read(handle, 100) == b'SECRETO\n'
        # Y con el flag, el mismo enlace es un reparse point cuya ruta
        # final es la del enlace mismo, no la del destino.
        handle2 = fake.open(str(enlace), open_reparse_point=True)
        try:
            assert fake.get_final_path(handle2) == os.path.abspath(str(enlace))
            assert fake.get_file_info(handle2)['attributes'] & pt._WIN32_FILE_ATTRIBUTE_REPARSE_POINT
        finally:
            fake.close(handle2)
    finally:
        fake.close(handle)
