"""REG-01 Windows (1.6.17): la lectura segura restaura el atime por
identificador TAMBIÉN en Windows real.

Hallazgo: `_read_bytes_secure_win32_con_meta` abría el identificador
de lectura con solo GENERIC_READ, que no incluye
FILE_WRITE_ATTRIBUTES, el acceso que exige SetFileTime; en Windows
real `set_file_time` sobre ese identificador fallaba previsiblemente
y se tragaba en silencio, así que el atime del origen en disco
avanzaba al leerlo (solo el VALOR capturado, H-07, se preservaba).
El arreglo (opción (a) del encargo): la apertura de lectura pide
GENERIC_READ | FILE_WRITE_ATTRIBUTES (`_WIN32_FILE_WRITE_ATTRIBUTES`
= 0x100, nueva constante del módulo); `_RealWin32.open` y
`_FakeWin32.open` aceptan un parámetro `access` (por defecto
GENERIC_READ, así que ningún otro llamador cambia de conducta) y el
simulador modela el requisito: `set_file_time` falla con acceso
denegado si el identificador no se abrió con ese acceso (GENERIC_WRITE
cuenta como incluirlo, como en el mapeo genérico real).

Contrato verificado antes de tocar la semántica de error: los
llamadores de `_read_bytes_secure_con_meta` (`_copy_file_secure`,
`_restore_file_secure`, `_restore_snapshot_file`, `apply_changes` vía
`_read_text_secure`) tratan la lectura como autoritativa y NO deben
fallar una copia o una restauración porque el sistema de archivos no
permita restaurar el atime (medio de solo lectura, sistema de
archivos sin atime). La restauración SIGUE siendo best-effort, pero
ahora con el acceso correcto para que funcione en Windows real; el
fallo no tapa ningún error de lectura porque corre DESPUÉS de las
comprobaciones de estabilidad. El módulo no tiene infraestructura de
registro (ningún `logging` en `core/`), así que el comportamiento
queda DOCUMENTADO en los docstrings de la lectura segura y de
`_RealWin32.open`, no registrado en un log.

Lo que SOLO se puede verificar en Windows real: que CreateFileW
acepte GENERIC_READ | FILE_WRITE_ATTRIBUTES y que SetFileTime la
honre sobre ese identificador. En esta VM se verifica el cableado:
la apertura pide el acceso, `set_file_time` se ejerce sobre el
identificador de lectura y el atime en disco vuelve al valor
pre-lectura; y el simulador reproduce el fallo real con la apertura
antigua (solo GENERIC_READ).

Regla de observación (H-07): marcas FRESCAS (atime > mtime), tiempos
solo por stat antes de leer contenido.
"""
import os
import time

import pytest

from core import project_tools as pt
from core.project_tools import (
    _FakeWin32,
    _read_bytes_secure_con_meta,
)

_AHORA_NS = time.time_ns()
ATIME_ORIGEN = _AHORA_NS
MTIME_ORIGEN = _AHORA_NS - 10_000_000_000


def _times(path):
    """(atime_ns, mtime_ns) por stat, SIN leer el archivo."""
    st = os.stat(path)
    return st.st_atime_ns, st.st_mtime_ns


class _FakeEspiaAcceso(_FakeWin32):
    """Registra el `access` de cada `open()`: espiar los argumentos
    de CreateFileW en el simulador."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.accesos_open = []

    def open(self, path, open_reparse_point, is_dir=False,
             share=pt._WIN32_FILE_SHARE_READ,
             access=pt._WIN32_GENERIC_READ):
        self.accesos_open.append(access)
        return super().open(path, open_reparse_point, is_dir=is_dir,
                            share=share, access=access)


class _FakeCuentaSetFileTime(_FakeWin32):
    """Cuenta las llamadas a `set_file_time`."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.veces_set_file_time = 0

    def set_file_time(self, handle, atime_ns, mtime_ns):
        self.veces_set_file_time += 1
        return super().set_file_time(handle, atime_ns, mtime_ns)


def test_reg01_win32_lectura_abre_con_file_write_attributes_y_restaura_atime(tmp_path):
    # La rama Windows abre el identificador de lectura con el acceso
    # que incluye FILE_WRITE_ATTRIBUTES, `set_file_time` se ejerce
    # sobre ESE identificador y el atime en disco vuelve al valor
    # pre-lectura (bajo strictatime la lectura lo habría avanzado).
    f = tmp_path / 'a.txt'
    f.write_bytes(b'hola\n')
    os.utime(f, ns=(ATIME_ORIGEN, MTIME_ORIGEN))
    fake = _FakeEspiaAcceso()
    datos, at, mt = _read_bytes_secure_con_meta(f, None, _win32=fake)
    assert datos == b'hola\n'
    assert (at, mt) == (ATIME_ORIGEN, MTIME_ORIGEN)
    assert len(fake.accesos_open) == 1
    acceso = fake.accesos_open[0]
    assert acceso & pt._WIN32_GENERIC_READ
    assert acceso & pt._WIN32_FILE_WRITE_ATTRIBUTES
    assert fake.last_access == acceso
    assert _times(f) == (ATIME_ORIGEN, MTIME_ORIGEN)


def test_reg01_win32_set_file_time_sin_acceso_falla_como_en_windows_real(tmp_path):
    # Control negativo que reproduce el fallo de Windows real con la
    # apertura antigua: un identificador abierto con solo GENERIC_READ
    # (el valor por defecto de `open()`) NO puede fijar tiempos; con
    # GENERIC_READ | FILE_WRITE_ATTRIBUTES sí puede. Sin este
    # modelado, el simulador enmascaraba el fallo real.
    f = tmp_path / 'a.txt'
    f.write_bytes(b'hola\n')
    os.utime(f, ns=(ATIME_ORIGEN, MTIME_ORIGEN))
    fake = _FakeWin32()
    handle = fake.open(str(f), open_reparse_point=True)
    try:
        with pytest.raises(OSError, match='acceso denegado'):
            fake.set_file_time(handle, ATIME_ORIGEN, MTIME_ORIGEN)
    finally:
        fake.close(handle)
    handle2 = fake.open(str(f), open_reparse_point=True,
                        access=pt._WIN32_GENERIC_READ
                        | pt._WIN32_FILE_WRITE_ATTRIBUTES)
    try:
        fake.set_file_time(handle2, ATIME_ORIGEN, MTIME_ORIGEN)
    finally:
        fake.close(handle2)
    assert _times(f) == (ATIME_ORIGEN, MTIME_ORIGEN)


def test_reg01_win32_fallo_de_set_file_time_no_tapa_la_lectura(tmp_path):
    # Best-effort documentado: si `set_file_time` falla, la lectura
    # sigue valiendo y devuelve datos + meta pre-lectura (H-07). El
    # atime en disco puede avanzar en ese caso, como antes; lo que no
    # cambia es el valor devuelto.
    f = tmp_path / 'a.txt'
    f.write_bytes(b'hola\n')
    os.utime(f, ns=(ATIME_ORIGEN, MTIME_ORIGEN))
    datos, at, mt = _read_bytes_secure_con_meta(
        f, None, _win32=_FakeWin32(fail={'set_file_time'}))
    assert datos == b'hola\n'
    assert (at, mt) == (ATIME_ORIGEN, MTIME_ORIGEN)


def test_reg01_win32_error_de_lectura_no_lo_tapa_set_file_time(tmp_path):
    # El error original de lectura (o de estabilidad) se propaga y
    # `set_file_time` ni siquiera se intenta: la restauración corre
    # DESPUÉS de las comprobaciones, así que un fallo previo no queda
    # enmascarado por el best-effort.
    f = tmp_path / 'a.txt'
    f.write_bytes(b'hola\n')
    os.utime(f, ns=(ATIME_ORIGEN, MTIME_ORIGEN))
    fake = _FakeCuentaSetFileTime(fail={'read'})
    with pytest.raises(OSError, match='ReadFile simulado'):
        _read_bytes_secure_con_meta(f, None, _win32=fake)
    assert fake.veces_set_file_time == 0

    # El gancho se dispara UNA sola vez: `on_read` corre antes de
    # CADA `read()` y si añadiera bytes en cada llamada el archivo
    # crecería sin fin y la lectura no terminaría nunca.
    ya_modificado = []

    def _modificar_durante_lectura():
        if ya_modificado:
            return
        ya_modificado.append(True)
        with open(f, 'ab') as fh:
            fh.write(b'modificado-durante-la-lectura\n')

    fake2 = _FakeCuentaSetFileTime(fail={'set_file_time'},
                                   on_read=_modificar_durante_lectura)
    with pytest.raises(OSError, match='cambió durante la lectura'):
        _read_bytes_secure_con_meta(f, None, _win32=fake2)
    assert fake2.veces_set_file_time == 0


def test_reg01_posix_lectura_sigue_restaurando_atime_por_descriptor(tmp_path):
    # Control: la rama POSIX no se tocó y sigue restaurando el atime
    # por descriptor (`os.utime(fd)`) tras leer.
    f = tmp_path / 'a.txt'
    f.write_bytes(b'hola\n')
    os.utime(f, ns=(ATIME_ORIGEN, MTIME_ORIGEN))
    datos, at, mt = _read_bytes_secure_con_meta(f, None)
    assert datos == b'hola\n'
    assert (at, mt) == (ATIME_ORIGEN, MTIME_ORIGEN)
    assert _times(f) == (ATIME_ORIGEN, MTIME_ORIGEN)
