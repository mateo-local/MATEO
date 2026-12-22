"""H-10 + H-12 (1.6.17) — limpieza del temporal fallido por identificador.

H-10 (ALTO): `_write_temp_win32_con_identidad` limpiaba un temporal
fallido con `os.unlink(temp)` POR RUTA tras cerrar el descriptor: un
sustituto en ese nombre entre el cierre y el unlink se borraba. El
arreglo (1.6.17), mismo modelo que `_cleanup_failed_copy_win32`
(1.6.16, H-08A residual): si la identidad no se capturó, se reintenta
por descriptor mientras sigue abierto; con identidad conocida se
cierra el descriptor, se reabre con `open_delete`, se verifica EL
OBJETO ABIERTO (ni reparse point ni directorio, un solo enlace, MISMA
identidad que la creada) y solo si coincide se borra con
`delete_by_handle`; sin identidad verificable se borra por el
descriptor (`delete_by_fd`, que marca el objeto del descriptor sin
resolver ninguna ruta); si nada de eso se puede, no se borra nada
(fail-closed) y el error original es el que se propaga. Sin backend
Win32 (`win32 is None`, camino de `_write_temp_win32`) no hay
primitiva por identificador: se cierra el descriptor y el temporal
queda como residuo. Ya no existe ningún `os.unlink(temp)` en la
función.

H-12 (ALTO): `_preparar_temp_restauracion_win32` borraba el temporal
por identificador si `set_security_info` fallaba, pero si ese borrado
fallaba hacía fallback a `temp.unlink(missing_ok=True)` POR RUTA,
incondicionalmente y sin re-verificación de identidad: un sustituto
en esa ruta se borraba. El arreglo (1.6.17): si el borrado por
identificador falla, NO se intenta por ruta; el temporal queda como
residuo y la restauración falla en cerrado con el error original. El
fallback por ruta se eliminó por completo de la función.

Regla de observación (H-07): marcas FRESCAS (recientes, atime >
mtime), tiempos aseverados por stat antes de leer contenido.
"""
import os
import stat
import time
from pathlib import Path

import pytest

from core import project_tools as pt
from core.project_tools import _FakeWin32

_AHORA_NS = time.time_ns()
ATIME_SUSTITUTO = _AHORA_NS - 20_000_000_000
MTIME_SUSTITUTO = _AHORA_NS - 30_000_000_000

DACL_RESPALDO = b'DACL:RESPALDO:usuario-solo-lectura'
DATOS = b'datos del temporal\n'


def _times(path):
    """(atime_ns, mtime_ns) por stat, SIN leer el archivo."""
    st = os.stat(path)
    return st.st_atime_ns, st.st_mtime_ns


def _temporales(root):
    """Temporales `.mateo_tmp_*.tmp` que quedan en `root`."""
    return sorted(root.glob('.mateo_tmp_*.tmp'))


def _intercambiar_temporal(root, escondido):
    """Atacante: renombra el temporal fuera de su ruta y pone un
    sustituto (otro archivo regular de un solo enlace) en su lugar.
    Devuelve el sustituto."""
    temps = _temporales(root)
    assert len(temps) == 1
    os.rename(temps[0], escondido)
    sustituto = temps[0]
    sustituto.write_bytes(b'sustituto\n')
    os.utime(sustituto, ns=(ATIME_SUSTITUTO, MTIME_SUSTITUTO))
    return sustituto


def _leer_dacl(fake, path):
    """Lee la DACL modelada de `path` por identificador."""
    handle = fake.open(str(path), open_reparse_point=True)
    try:
        return fake.get_security_info(handle)
    finally:
        fake.close(handle)


def _escenario(tmp_path):
    """Directorio de proyecto vacío."""
    root = tmp_path / 'proyecto'
    root.mkdir()
    return root


# ------------------------------------------------- H-10: limpieza por
# identificador del temporal de creación.
def test_h10_fallo_fsync_intercambio_en_limpieza_no_borra_sustituto(tmp_path, monkeypatch):
    # El fallo ocurre DESPUÉS de escribir (fsync simulado): la
    # limpieza reintenta la captura por descriptor (la recupera),
    # cierra el descriptor y reabre para borrar por identificador —
    # pero el atacante intercambia el temporal en la reapertura
    # (gancho `on_open_delete`). La identidad del objeto abierto no
    # coincide con la creada y NO se borra nada: el sustituto queda
    # intacto, el temporal original sobrevive donde lo dejó el
    # atacante y el error original (el del fsync) es el que se
    # propaga. En 1.6.16 el `os.unlink(temp)` por ruta de este camino
    # borraba el sustituto.
    root = _escenario(tmp_path)
    escondido = tmp_path / 'temporal_original_escondido.tmp'

    def atacante():
        _intercambiar_temporal(root, escondido)

    def fsync_fallido(fd):
        raise OSError('fsync simulado: error de E/S')

    monkeypatch.setattr(os, 'fsync', fsync_fallido)
    fake = _FakeWin32(on_open_delete=atacante)
    with pytest.raises(OSError, match='fsync simulado'):
        pt._write_temp_win32_con_identidad(root, DATOS, 0o640, fake)
    sustituto = _temporales(root)[0]
    assert _times(sustituto) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert sustituto.read_bytes() == b'sustituto\n'
    assert escondido.read_bytes() == DATOS
    assert fake._handles == {}


def test_h10_fallo_fsync_sin_intercambio_limpia_por_identificador(tmp_path, monkeypatch):
    # Control positivo del camino con identidad recuperada: el fallo
    # es el mismo (fsync), pero nadie sustituye el temporal — la
    # limpieza por identificador lo borra y no queda ni rastro.
    root = _escenario(tmp_path)

    def fsync_fallido(fd):
        raise OSError('fsync simulado: error de E/S')

    monkeypatch.setattr(os, 'fsync', fsync_fallido)
    fake = _FakeWin32()
    with pytest.raises(OSError, match='fsync simulado'):
        pt._write_temp_win32_con_identidad(root, DATOS, 0o640, fake)
    assert _temporales(root) == []
    assert fake._handles == {}


def test_h10_fallo_identidad_intercambio_en_limpieza_no_borra_sustituto(tmp_path):
    # La captura de identidad falla SIEMPRE (ni la inicial ni el
    # reintento en la limpieza la obtienen) y el temporal se sustituye
    # durante el borrado por descriptor (gancho `on_delete`). La
    # limpieza NO puede verificar por identidad, así que borra POR EL
    # DESCRIPTOR (`delete_by_fd`): el simulador re-verifica que el
    # nombre siga apuntando al mismo objeto y, como ya es el
    # sustituto, falla en cerrado sin borrar nada. El sustituto
    # sobrevive, el original sobrevive escondido y el error original
    # (el de la captura) es el que se propaga. Un `unlink` por ruta a
    # ciegas habría borrado el sustituto.
    root = _escenario(tmp_path)
    escondido = tmp_path / 'temporal_original_escondido.tmp'

    def atacante():
        _intercambiar_temporal(root, escondido)

    fake = _FakeWin32(fail={'file_info_by_fd'}, on_delete=atacante)
    with pytest.raises(OSError, match='identificador inválido'):
        pt._write_temp_win32_con_identidad(root, DATOS, 0o640, fake)
    sustituto = _temporales(root)[0]
    assert _times(sustituto) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert sustituto.read_bytes() == b'sustituto\n'
    assert escondido.read_bytes() == DATOS
    assert fake._handles == {}


def test_h10_fallo_identidad_sin_intercambio_limpia_por_descriptor(tmp_path):
    # Control positivo del camino sin identidad: la captura falla
    # siempre pero nadie sustituye el temporal — el borrado por
    # descriptor lo elimina y no queda temporal parcial.
    root = _escenario(tmp_path)
    fake = _FakeWin32(fail={'file_info_by_fd'})
    with pytest.raises(OSError, match='identificador inválido'):
        pt._write_temp_win32_con_identidad(root, DATOS, 0o640, fake)
    assert _temporales(root) == []
    assert fake._handles == {}


def test_h10_fallo_identidad_y_delete_by_fd_deja_residuo(tmp_path):
    # Si ni la captura por descriptor ni el borrado por descriptor se
    # pueden, NO se borra nada por ruta: el temporal queda como
    # residuo inerte (con el contenido ya escrito) y el error original
    # es el que se propaga (fail-closed).
    root = _escenario(tmp_path)
    fake = _FakeWin32(fail={'file_info_by_fd', 'delete_by_fd'})
    with pytest.raises(OSError, match='identificador inválido'):
        pt._write_temp_win32_con_identidad(root, DATOS, 0o640, fake)
    residuos = _temporales(root)
    assert len(residuos) == 1
    assert residuos[0].read_bytes() == DATOS
    assert fake._handles == {}


def test_h10_sin_backend_win32_fallo_deja_residuo_sin_borrar_por_ruta(tmp_path, monkeypatch):
    # Camino de `_write_temp_win32` (`win32 is None`): sin backend no
    # hay primitiva por identificador, así que un fallo (fsync) deja
    # el temporal como residuo en vez de borrarlo por ruta a ciegas.
    # Es el mismo fail-closed que con backend: nunca más
    # `os.unlink(temp)` en esta función. El residuo es inerte (nombre
    # aleatorio, dentro del proyecto, con el contenido nuevo).
    root = _escenario(tmp_path)

    def fsync_fallido(fd):
        raise OSError('fsync simulado: error de E/S')

    monkeypatch.setattr(os, 'fsync', fsync_fallido)
    with pytest.raises(OSError, match='fsync simulado'):
        pt._write_temp_win32(root, DATOS, 0o640)
    residuos = _temporales(root)
    assert len(residuos) == 1
    assert residuos[0].read_bytes() == DATOS


# ------------------------------------------------- H-12: sin fallback
# por ruta si el borrado por identificador falla.
def test_h12_fallo_set_security_info_intercambio_en_borrado_no_borra_sustituto(tmp_path):
    # Aplicar la DACL falla y el borrado por identificador TAMBIÉN
    # falla porque el atacante intercambia el temporal en el borrado
    # (gancho `on_delete`): el simulador re-verifica la identidad y
    # aborta sin borrar. Antes, el fallback `temp.unlink()` por ruta
    # borraba el sustituto. Ahora no hay fallback: el sustituto queda
    # intacto, el temporal original sobrevive donde lo dejó el
    # atacante y el error original (el de aplicar la DACL) es el que
    # se propaga.
    root = _escenario(tmp_path)
    escondido = tmp_path / 'temporal_original_escondido.tmp'

    def atacante():
        _intercambiar_temporal(root, escondido)

    fake = _FakeWin32(fail={'set_security_info'}, on_delete=atacante)
    with pytest.raises(OSError, match='SetSecurityInfo simulado'):
        pt._preparar_temp_restauracion_win32(
            root, DATOS, 0o640, DACL_RESPALDO, fake)
    sustituto = _temporales(root)[0]
    assert _times(sustituto) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert sustituto.read_bytes() == b'sustituto\n'
    assert escondido.read_bytes() == DATOS
    assert fake._handles == {}


def test_h12_fallo_set_security_info_y_delete_by_handle_deja_residuo(tmp_path):
    # Si aplicar la DACL falla Y el borrado por identificador falla,
    # NO se intenta por ruta: el temporal queda como residuo inerte
    # (con el contenido del respaldo y sin la DACL) y el error
    # original es el que se propaga.
    root = _escenario(tmp_path)
    fake = _FakeWin32(fail={'set_security_info', 'delete'})
    with pytest.raises(OSError, match='SetSecurityInfo simulado'):
        pt._preparar_temp_restauracion_win32(
            root, DATOS, 0o640, DACL_RESPALDO, fake)
    residuos = _temporales(root)
    assert len(residuos) == 1
    assert residuos[0].read_bytes() == DATOS
    assert fake._handles == {}


# ------------------------------------------------- Controles positivos
def test_h10_h12_creacion_normal_con_identidad_y_dacl(tmp_path):
    # Controles positivos: la creación normal con identidad devuelve
    # el temporal con su contenido, su modo y la identidad del objeto
    # creado, y la preparación de restauración le aplica la DACL del
    # respaldo (no la heredada de su padre).
    root = _escenario(tmp_path)
    fake = _FakeWin32()
    temp, identidad = pt._write_temp_win32_con_identidad(
        root, DATOS, 0o640, fake)
    assert temp.read_bytes() == DATOS
    assert stat.S_IMODE(temp.stat().st_mode) == 0o640
    st = temp.stat()
    assert identidad == (st.st_dev,
                         (st.st_ino >> 32) & 0xFFFFFFFF,
                         st.st_ino & 0xFFFFFFFF)
    assert fake._handles == {}

    temp2, identidad2 = pt._preparar_temp_restauracion_win32(
        root, DATOS, 0o640, DACL_RESPALDO, fake)
    assert temp2.read_bytes() == DATOS
    assert stat.S_IMODE(temp2.stat().st_mode) == 0o640
    assert _leer_dacl(fake, temp2) == DACL_RESPALDO
    st2 = temp2.stat()
    assert identidad2 == (st2.st_dev,
                          (st2.st_ino >> 32) & 0xFFFFFFFF,
                          st2.st_ino & 0xFFFFFFFF)
    assert fake._handles == {}
    assert _temporales(root) == sorted([temp, temp2])
