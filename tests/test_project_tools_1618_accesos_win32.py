"""Accesos Win32 (1.6.18) — DELETE, FILE_SHARE_DELETE y WRITE_DAC.

Hallazgos verificados contra el código real antes de arreglarlos:

* `open_existing` abría con GENERIC_WRITE, que NO incluye DELETE
  (FILE_GENERIC_WRITE = STANDARD_RIGHTS_WRITE + FILE_WRITE_DATA +
  FILE_WRITE_ATTRIBUTES + FILE_WRITE_EA + FILE_APPEND_DATA +
  SYNCHRONIZE; STANDARD_RIGHTS_WRITE es solo READ_CONTROL). Sin
  embargo `_copy_file_secure_win32` y
  `_preparar_temp_restauracion_win32` borraban el destino/temporal POR
  IDENTIFICADOR con ese mismo identificador si `set_security_info` o
  `set_file_time` fallaban: en Windows real ese borrado fallaría con
  ERROR_ACCESS_DENIED y el `except OSError: pass` lo tragaba dejando
  el parcial en disco.
* `open_delete` abría con compartición de solo FILE_SHARE_READ, y
  todos sus llamadores pasaban ese mismo share. Marcar delete-pending
  exige que TODOS los identificadores abiertos sobre el objeto —
  incluido el propio — se abrieran con FILE_SHARE_DELETE: en Windows
  real TODOS los borrados por identificador fallarían hoy, no solo
  los tres de `open_existing`.
* `set_security_info` exige WRITE_DAC, que TAMPOCO está en
  GENERIC_WRITE (el docstring de `get_security_info` afirmaba lo
  contrario). En la práctica funcionaba por la excepción de
  propietario, pero el código ya no depende de ella: los dos sitios
  que aplican la DACL piden WRITE_DAC explícito.

El arreglo (1.6.18): los dos `open_existing` que borran por
identificador y aplican la DACL abren con GENERIC_WRITE | DELETE |
WRITE_DAC y compartición READ | DELETE; `open_delete` abre por
defecto con READ | DELETE y sus 5 llamadores pasan ese share; y
`_FakeWin32` modela las tres restricciones (el simulador no tiene
concepto de propietario: `set_security_info` exige WRITE_DAC
siempre).

Estos tests son los controles del modelado: cada restricción tiene
su negativo (el fallo original, reproducido) y su positivo (con el
acceso pedido, permitido). `delete_by_fd` NO se modela: en Windows
real denegaría porque el HANDLE CRT de `os.open` no lleva DELETE,
pero el simulador sigue borrando (divergencia documentada en su
docstring: modelarla rompería las limpiezas sin identidad y el
código real no puede pedir DELETE sobre un descriptor CRT).
"""
import os
from pathlib import Path

import pytest

from core import project_tools as pt
from core.project_tools import _FakeWin32

DACL = b'DACL:ORIGEN:usuario-solo-lectura'


def _archivo(tmp_path):
    """Un archivo regular con contenido, dentro de un proyecto."""
    root = tmp_path / 'proyecto'
    root.mkdir()
    f = root / 'a.txt'
    f.write_bytes(b'contenido\n')
    return root, f


# ------------------------------------------------- delete_by_handle:
# acceso DELETE.
def test_1618_delete_by_handle_sin_acceso_delete_denegado(tmp_path):
    # Control NEGATIVO: reproduce el fallo original. Un identificador
    # abierto con solo GENERIC_WRITE (como lo abría `open_existing`
    # antes de 1.6.18) no puede marcar delete-pending: en Windows real
    # SetFileInformationByHandle falla con ERROR_ACCESS_DENIED.
    _, f = _archivo(tmp_path)
    fake = _FakeWin32()
    handle = fake.open_existing(
        str(f), share=pt._WIN32_FILE_SHARE_READ | pt._WIN32_FILE_SHARE_DELETE,
        access=pt._WIN32_GENERIC_WRITE)
    try:
        with pytest.raises(OSError, match='acceso DELETE'):
            fake.delete_by_handle(handle)
    finally:
        fake.close(handle)
    assert f.exists()


def test_1618_delete_by_handle_con_acceso_delete_permitido(tmp_path):
    # Control POSITIVO: con acceso DELETE el borrado se permite.
    _, f = _archivo(tmp_path)
    fake = _FakeWin32()
    handle = fake.open_existing(
        str(f), share=pt._WIN32_FILE_SHARE_READ | pt._WIN32_FILE_SHARE_DELETE,
        access=pt._WIN32_GENERIC_WRITE | pt._WIN32_DELETE)
    try:
        fake.delete_by_handle(handle)
    finally:
        fake.close(handle)
    assert not f.exists()


# ------------------------------------------------- delete_by_handle:
# FILE_SHARE_DELETE.
def test_1618_delete_by_handle_sin_share_delete_propio_denegado(tmp_path):
    # Control NEGATIVO: reproduce el fallo original de `open_delete`.
    # El identificador tiene acceso DELETE, pero se abrió con solo
    # FILE_SHARE_READ: el propio identificador bloquea el
    # delete-pending en Windows real.
    _, f = _archivo(tmp_path)
    fake = _FakeWin32()
    handle = fake.open_delete(str(f), share=pt._WIN32_FILE_SHARE_READ)
    try:
        with pytest.raises(OSError, match='FILE_SHARE_DELETE'):
            fake.delete_by_handle(handle)
    finally:
        fake.close(handle)
    assert f.exists()


def test_1618_delete_by_handle_otro_handle_sin_share_delete_denegado(tmp_path):
    # Control NEGATIVO: otro identificador abierto sobre el MISMO
    # objeto sin FILE_SHARE_DELETE también bloquea el borrado, aunque
    # el identificador que borra sí lo lleve.
    _, f = _archivo(tmp_path)
    fake = _FakeWin32()
    lector = fake.open(str(f), open_reparse_point=True,
                       share=pt._WIN32_FILE_SHARE_READ)
    handle = fake.open_delete(
        str(f),
        share=pt._WIN32_FILE_SHARE_READ | pt._WIN32_FILE_SHARE_DELETE)
    try:
        with pytest.raises(OSError, match='FILE_SHARE_DELETE'):
            fake.delete_by_handle(handle)
    finally:
        fake.close(handle)
        fake.close(lector)
    assert f.exists()


def test_1618_delete_by_handle_con_share_delete_permitido(tmp_path):
    # Control POSITIVO: `open_delete` por defecto ya abre con READ |
    # DELETE y el borrado se permite (este es el camino que usan hoy
    # los 5 llamadores de `open_delete`).
    _, f = _archivo(tmp_path)
    fake = _FakeWin32()
    handle = fake.open_delete(str(f))
    try:
        fake.delete_by_handle(handle)
    finally:
        fake.close(handle)
    assert not f.exists()


def test_1618_open_delete_por_defecto_pide_share_delete(tmp_path):
    # La compartición por defecto de `open_delete` incluye
    # FILE_SHARE_DELETE (1.6.18): los llamadores que no pasan `share`
    # ya no abren solo con READ.
    _, f = _archivo(tmp_path)
    fake = _FakeWin32()
    handle = fake.open_delete(str(f))
    try:
        assert fake._handles[handle]['share'] & pt._WIN32_FILE_SHARE_DELETE
        assert fake._handles[handle]['access'] & pt._WIN32_DELETE
    finally:
        fake.close(handle)


# ------------------------------------------------- set_security_info:
# WRITE_DAC.
def test_1618_set_security_info_sin_write_dac_denegado(tmp_path):
    # Control NEGATIVO: un identificador abierto con solo
    # GENERIC_WRITE (como lo abría `open_existing` antes de 1.6.18)
    # no puede aplicar una DACL: WRITE_DAC no está en GENERIC_WRITE.
    _, f = _archivo(tmp_path)
    fake = _FakeWin32()
    handle = fake.open_existing(str(f), share=pt._WIN32_FILE_SHARE_READ)
    try:
        with pytest.raises(OSError, match='WRITE_DAC'):
            fake.set_security_info(handle, DACL)
    finally:
        fake.close(handle)
    lector = fake.open(str(f), open_reparse_point=True)
    try:
        assert fake.get_security_info(lector) != DACL
    finally:
        fake.close(lector)


def test_1618_set_security_info_con_write_dac_permitido(tmp_path):
    # Control POSITIVO: con WRITE_DAC explícito la DACL se aplica.
    _, f = _archivo(tmp_path)
    fake = _FakeWin32()
    handle = fake.open_existing(
        str(f), share=pt._WIN32_FILE_SHARE_READ,
        access=pt._WIN32_GENERIC_WRITE | pt._WIN32_WRITE_DAC)
    try:
        fake.set_security_info(handle, DACL)
    finally:
        fake.close(handle)
    lector = fake.open(str(f), open_reparse_point=True)
    try:
        assert fake.get_security_info(lector) == DACL
    finally:
        fake.close(lector)


# ------------------------------------------------- Extremo a extremo:
# el código real ya pide los accesos correctos.
def test_1618_copia_win32_fallo_set_file_time_borra_destino(tmp_path):
    # Regresión del fallo original (:2215): con `set_file_time`
    # forzado a error, `_copy_file_secure_win32` borra el destino
    # parcial POR IDENTIFICADOR con el mismo identificador — eso solo
    # funciona si se abrió con DELETE y FILE_SHARE_DELETE, como hace
    # el código desde 1.6.18. Antes el borrado se denegaba y el
    # parcial quedaba en disco.
    root = tmp_path / 'proyecto'
    root.mkdir()
    origen = root / 'origen.txt'
    origen.write_bytes(b'original\n')
    dst = root / 'destino.txt'
    fake = _FakeWin32(fail={'set_file_time'})
    with pytest.raises(OSError):
        pt._copy_file_secure_win32(
            origen, dst, root, fake, b'original\n', 0o640, 0, 0)
    assert not dst.exists()


def test_1618_copia_win32_fallo_set_security_info_borra_destino(tmp_path):
    # Igual que el anterior, para el borrado tras fallar
    # `set_security_info` (:2203): el identificador lleva además
    # WRITE_DAC, así que el fallo es de la API (forzado) y no de
    # acceso, y el borrado por identificador sí se ejecuta.
    root = tmp_path / 'proyecto'
    root.mkdir()
    origen = root / 'origen.txt'
    origen.write_bytes(b'original\n')
    dst = root / 'destino.txt'
    fake = _FakeWin32(fail={'set_security_info'})
    with pytest.raises(OSError):
        pt._copy_file_secure_win32(
            origen, dst, root, fake, b'original\n', 0o640, 0, 0)
    assert not dst.exists()


def test_1618_restauracion_win32_fallo_set_security_info_borra_temporal(tmp_path):
    # Igual, para `_preparar_temp_restauracion_win32` (:3703): si
    # aplicar la DACL falla, el temporal se borra por identificador.
    root = tmp_path / 'proyecto'
    root.mkdir()
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'respaldo\n')
    target = root / 'a.txt'
    target.write_bytes(b'viejo\n')
    fake = _FakeWin32(fail={'set_security_info'})
    with pytest.raises(OSError):
        pt._restore_file_secure_win32(backup, target, root, fake)
    assert not list(root.glob('.mateo_tmp_*.tmp'))
    assert target.read_bytes() == b'viejo\n'
