"""Probes INDEPENDIENTES del integrador final (1.6.16).

No reutilizan los tests 1616: cada probe construye su propio escenario
y su propio mecanismo de inyección del intercambio (gancho
`on_open_existing` armado por un `Path.replace` observado, envoltura de
`os.write` que falla una sola vez, envoltura de `os.stat`/`os.open`,
`secrets.token_hex` fijado). Lo que demuestran:

(a) intercambio entre `replace` y reapertura en
    `_restore_file_secure_win32` y en `_restore_snapshot_file` (rama
    Win32) -> falla en cerrado, sustituto intacto en contenido Y
    marcas;
(b) DACL del restaurado == DACL del respaldo en ambas restauraciones;
(c) intercambio de `dst` durante la limpieza del respaldo fallido
    (`_cleanup_failed_copy_win32`) -> el sustituto sobrevive; y el
    camino sin identidad (captura imposible) limpia por descriptor;
(d) POSIX `_delete_snapshot_created`: ocupación del nombre temporal
    (reserva O_EXCL) y intercambio entre la 2ª verificación y la
    apertura por descriptor -> no se borra el archivo equivocado;
(e) POSIX `_copy_file_secure` (arreglo del integrador, 1.6.16):
    intercambio durante la limpieza del destino fallido -> el
    sustituto sobrevive; sin intercambio, el destino parcial se
    limpia.

La ventana residual fstat->unlink de (d) NO se prueba aquí: un probe
que intercambiara el temporal exactamente entre el `fstat` por
descriptor y el `unlink` fallaría por diseño (está documentada en el
docstring de `_delete_snapshot_created` y se confirma aparte con un
script standalone, no como test de la suite).

Regla de observación (H-07): marcas FRESCAS, tiempos solo por stat
antes de leer contenido.
"""
import os
import stat
import time
from pathlib import Path

import pytest

from core import project_tools as pt
from core.project_tools import (
    _FakeWin32,
    _delete_snapshot_created,
    _restore_file_secure,
    _restore_snapshot_file,
    _copy_file_secure,
)

_AHORA_NS = time.time_ns()
ATIME_RESPALDO = _AHORA_NS
MTIME_RESPALDO = _AHORA_NS - 10_000_000_000
ATIME_SUSTITUTO = _AHORA_NS - 20_000_000_000
MTIME_SUSTITUTO = _AHORA_NS - 30_000_000_000


def _times(path):
    """(atime_ns, mtime_ns) por stat, SIN leer el archivo."""
    st = os.stat(path)
    return st.st_atime_ns, st.st_mtime_ns


def _escenario_restauracion(tmp_path):
    """root + respaldo con marcas frescas + destino existente."""
    root = tmp_path / 'proyecto'
    root.mkdir()
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'contenido-del-respaldo\n')
    os.utime(backup, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    os.chmod(backup, 0o640)
    target = root / 'a.txt'
    target.write_bytes(b'contenido-viejo\n')
    return root, backup, target


def _dacl_de(win32, path):
    """DACL modelada del objeto en `path`, por identificador."""
    handle = win32.open(str(path), open_reparse_point=True,
                        share=pt._WIN32_FILE_SHARE_READ)
    try:
        return win32.get_security_info(handle)
    finally:
        win32.close(handle)


def _fijar_dacl(win32, path, dacl):
    """Planta una DACL explícita en `path` (solo simulador). (1.6.18)
    El identificador se abre con WRITE_DAC explícito, como exige
    `set_security_info` en el simulador (y en Windows real fuera de
    la excepción de propietario)."""
    handle = win32.open(str(path), open_reparse_point=True,
                        share=pt._WIN32_FILE_SHARE_READ,
                        access=(pt._WIN32_GENERIC_READ
                                | pt._WIN32_WRITE_DAC))
    try:
        win32.set_security_info(handle, dacl)
    finally:
        win32.close(handle)


def _sustituir(target, contenido=b'sustituto-ajeno\n'):
    """Renombra `target` fuera del camino y planta un sustituto con
    marcas propias y distinguibles. Devuelve la ruta del original."""
    aparte = target.with_name(target.name + '.original-rescatado')
    os.rename(target, aparte)
    target.write_bytes(contenido)
    os.utime(target, ns=(ATIME_SUSTITUTO, MTIME_SUSTITUTO))
    return aparte


class _GanchoReemplazo:
    """Observa `Path.replace` y arma el intercambio en la PRIMERA
    `open_existing` sobre `target` que ocurra DESPUÉS del reemplazo.

    Es independiente del conteo de llamadas: la puerta de verificación
    y la reapertura del temporal usan `open_existing` antes del
    `replace`, y solo la reapertura post-reemplazo ocurre después.
    """

    def __init__(self, target, monkeypatch):
        self.target = str(target)
        self.armado = False
        self.disparado = False
        self._orig_replace = Path.replace

        def _replace(slf, dst, *a, **kw):
            r = self._orig_replace(slf, dst, *a, **kw)
            if str(dst) == self.target:
                self.armado = True
            return r

        monkeypatch.setattr(Path, 'replace', _replace)

    def __call__(self):
        # Gancho `on_open_existing`: se ejecuta ANTES de abrir, sin
        # saber la ruta; el intercambio solo se hace si ya se reemplazó
        # y esta apertura es la del destino (la del temporal tiene otra
        # ruta, pero esa ocurre antes del reemplazo, sin armar).
        if self.armado and not self.disparado:
            self.disparado = True
            self.aparte = _sustituir(Path(self.target))


# ------------------------------------------------- (a) intercambio en reapertura

def test_integ_a_restore_win32_intercambio_reapertura_no_toca_sustituto(
        tmp_path, monkeypatch):
    root, backup, target = _escenario_restauracion(tmp_path)
    gancho = _GanchoReemplazo(target, monkeypatch)
    win32 = _FakeWin32(on_open_existing=gancho)
    with pytest.raises(OSError):
        _restore_file_secure(backup, target, root, _win32=win32)
    assert gancho.disparado, 'el intercambio nunca se disparó'
    # (1.6.17, REG-01) Las marcas se aseveran por stat ANTES de leer
    # el contenido: bajo strictatime la lectura mueve el atime y la
    # aserción sería automutante. Mismos valores esperados, mismo
    # orden de comprobación que en 1613 (H-07).
    assert _times(target) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert target.read_bytes() == b'sustituto-ajeno\n'
    assert gancho.aparte.read_bytes() == b'contenido-del-respaldo\n'
    assert backup.read_bytes() == b'contenido-del-respaldo\n'


def test_integ_a_restore_snapshot_win32_intercambio_reapertura_no_toca_sustituto(
        tmp_path, monkeypatch):
    root, backup, target = _escenario_restauracion(tmp_path)
    gancho = _GanchoReemplazo(target, monkeypatch)
    win32 = _FakeWin32(on_open_existing=gancho)
    with pytest.raises(OSError):
        _restore_snapshot_file(backup, root, 'a.txt', target, True, win32)
    assert gancho.disparado, 'el intercambio nunca se disparó'
    # (1.6.17, REG-01) Marcas por stat ANTES de leer el contenido
    # (ver test anterior): la lectura bajo strictatime mueve el atime.
    assert _times(target) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert target.read_bytes() == b'sustituto-ajeno\n'
    assert gancho.aparte.read_bytes() == b'contenido-del-respaldo\n'


# ------------------------------------------------- (b) DACL del respaldo

def test_integ_b_restore_win32_dacl_es_la_del_respaldo(tmp_path):
    root, backup, target = _escenario_restauracion(tmp_path)
    win32 = _FakeWin32()
    _fijar_dacl(win32, backup, b'DACL:RESPALDO-EXPLICITA')
    _restore_file_secure(backup, target, root, _win32=win32)
    assert target.read_bytes() == b'contenido-del-respaldo\n'
    assert _dacl_de(win32, target) == b'DACL:RESPALDO-EXPLICITA'


def test_integ_b_restore_snapshot_win32_dacl_es_la_del_respaldo(tmp_path):
    root, backup, target = _escenario_restauracion(tmp_path)
    win32 = _FakeWin32()
    _fijar_dacl(win32, backup, b'DACL:RESPALDO-EXPLICITA')
    _restore_snapshot_file(backup, root, 'a.txt', target, True, win32)
    assert target.read_bytes() == b'contenido-del-respaldo\n'
    assert _dacl_de(win32, target) == b'DACL:RESPALDO-EXPLICITA'


# ------------------------------------------------- (c) limpieza de copia fallida Win32

def _fallo_escritura_una_vez(marca):
    """Envoltura de `os.write` que escribe SOLO los 5 primeros bytes y
    luego falla: el camino de `except` de la copia, sin tocar el
    chequeo de enlaces que usan los tests 1616. El destino fallido
    queda con un contenido PARCIAL (`marca[:5]`), así el probe puede
    comprobar que el objeto rescatado es la copia y no el sustituto."""
    real_write = os.write
    estado = {'armado': True}

    def _write(fd, data):
        if estado['armado'] and bytes(data)[:len(marca)] == marca:
            estado['armado'] = False
            real_write(fd, bytes(data)[:5])
            raise OSError('fallo de escritura simulado (probe integrador)')
        return real_write(fd, data)

    return _write


def _fallo_fsync_una_vez():
    """Envoltura de `os.fsync` que falla SOLO la primera vez: dispara
    el `except` de la rama POSIX de `_copy_file_secure`, que escribe
    buferizada (`handle.write`, invisible para un parche de `os.write`
    a nivel Python) y luego hace `fsync`."""
    real_fsync = os.fsync
    estado = {'armado': True}

    def _fsync(fd):
        if estado['armado']:
            estado['armado'] = False
            raise OSError('fallo de fsync simulado (probe integrador)')
        return real_fsync(fd)

    return _fsync


def test_integ_c_copia_win32_fallo_escritura_intercambio_sustituto_sobrevive(
        tmp_path, monkeypatch):
    root, src = tmp_path / 'proyecto', None
    root.mkdir()
    src = root / 'origen.txt'
    src.write_bytes(b'COPIA-WIN32-DATOS\n')
    dst = tmp_path / 'copia.txt'
    monkeypatch.setattr(os, 'write',
                        _fallo_escritura_una_vez(b'COPIA-WIN32-DATOS'))
    aparte = []

    def _intercambio():
        aparte.append(_sustituir(dst, b'sustituto-ajeno\n'))

    win32 = _FakeWin32(on_open_delete=_intercambio)
    with pytest.raises(OSError, match='fallo de escritura simulado'):
        _copy_file_secure(src, dst, root, _win32=win32)
    assert aparte, 'el intercambio nunca se disparó'
    assert dst.read_bytes() == b'sustituto-ajeno\n'
    # El original rescatado es la copia PARCIAL (5 primeros bytes):
    # es el objeto creado por la copia, no el sustituto.
    assert aparte[0].read_bytes() == b'COPIA'


def test_integ_c_copia_win32_sin_identidad_limpia_por_descriptor(
        tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    src = root / 'origen.txt'
    src.write_bytes(b'COPIA-WIN32-DATOS\n')
    dst = tmp_path / 'copia.txt'
    # La captura de identidad falla siempre: la limpieza reintenta por
    # descriptor y borra POR EL DESCRIPTOR, sin tocar la ruta.
    win32 = _FakeWin32(fail={'file_info_by_fd'})
    with pytest.raises(OSError):
        _copy_file_secure(src, dst, root, _win32=win32)
    assert not dst.exists()


# ------------------------------------------------- (d) POSIX _delete_snapshot_created

def test_integ_d_posix_nombre_temporal_ocupado_no_borra_ocupante(
        tmp_path, monkeypatch):
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'creado.txt'
    target.write_bytes(b'creado-por-el-cambio\n')
    # El generador de nombres devuelve SIEMPRE el mismo candidato:
    # los 5 intentos chocan con el ocupante y se aborta en cerrado.
    fijo = 'aa' * 16
    monkeypatch.setattr('core.project_tools.secrets.token_hex',
                        lambda n: fijo)
    ocupante = root / ('.mateo-rollback-' + fijo)
    ocupante.write_bytes(b'archivo-de-otro\n')
    with pytest.raises(OSError, match='reservar un nombre temporal'):
        _delete_snapshot_created(root, 'creado.txt', target, False, None)
    assert ocupante.read_bytes() == b'archivo-de-otro\n'
    assert target.read_bytes() == b'creado-por-el-cambio\n'


def test_integ_d_posix_intercambio_antes_de_verificacion_por_descriptor(
        tmp_path, monkeypatch):
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'creado.txt'
    target.write_bytes(b'creado-por-el-cambio\n')
    real_open = os.open
    aparte = []

    def _open(path, flags, *args, **kwargs):
        # Solo la apertura de VERIFICACIÓN por descriptor: O_RDONLY sin
        # O_CREAT ni O_PATH, sobre el nombre temporal.
        if (isinstance(path, str) and path.startswith('.mateo-rollback-')
                and not (flags & os.O_CREAT)
                and not (flags & getattr(os, 'O_PATH', 0))
                and not (flags & os.O_WRONLY)
                and not (flags & os.O_RDWR)):
            parent_fd = kwargs.get('dir_fd')
            seguro = '.mateo-original-rescatado'
            os.rename(path, seguro, src_dir_fd=parent_fd,
                      dst_dir_fd=parent_fd)
            aparte.append(seguro)
            fd = real_open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                           0o600, dir_fd=parent_fd)
            try:
                os.write(fd, b'sustituto-ajeno\n')
            finally:
                os.close(fd)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, 'open', _open)
    with pytest.raises(OSError, match='cambió entre la comprobación'):
        _delete_snapshot_created(root, 'creado.txt', target, False, None)
    assert aparte, 'el intercambio nunca se disparó'
    # Nada borrado: el original intacto aparte, el sustituto devuelto
    # a su sitio (el nombre del objetivo).
    assert (root / '.mateo-original-rescatado').read_bytes() == \
        b'creado-por-el-cambio\n'
    assert target.read_bytes() == b'sustituto-ajeno\n'
    assert not [p for p in root.iterdir()
                if p.name.startswith('.mateo-rollback-')]


# ------------------------------------------------- (e) POSIX _copy_file_secure (arreglo integrador)

def test_integ_e_copia_posix_fallo_intercambio_sustituto_sobrevive(
        tmp_path, monkeypatch):
    root = tmp_path / 'proyecto'
    root.mkdir()
    src = root / 'origen.txt'
    src.write_bytes(b'COPIA-POSIX-DATOS\n')
    dst = tmp_path / 'copia.txt'
    monkeypatch.setattr(os, 'fsync', _fallo_fsync_una_vez())
    real_stat = os.stat
    aparte = []

    def _stat(path, *args, **kwargs):
        # La comprobación de identidad de la limpieza: intercambiar
        # ANTES de que observe el destino.
        if str(path) == str(dst) and kwargs.get('follow_symlinks') is False:
            aparte.append(_sustituir(dst, b'sustituto-ajeno\n'))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, 'stat', _stat)
    with pytest.raises(OSError, match='fallo de fsync simulado'):
        _copy_file_secure(src, dst, root)
    assert aparte, 'el intercambio nunca se disparó'
    assert dst.read_bytes() == b'sustituto-ajeno\n'
    # El fsync falló DESPUÉS de escribir: la copia rescatada está
    # completa, no parcial.
    assert aparte[0].read_bytes() == b'COPIA-POSIX-DATOS\n'


def test_integ_e_copia_posix_fallo_sin_intercambio_limpia_destino(
        tmp_path, monkeypatch):
    root = tmp_path / 'proyecto'
    root.mkdir()
    src = root / 'origen.txt'
    src.write_bytes(b'COPIA-POSIX-DATOS\n')
    dst = tmp_path / 'copia.txt'
    monkeypatch.setattr(os, 'fsync', _fallo_fsync_una_vez())
    with pytest.raises(OSError, match='fallo de fsync simulado'):
        _copy_file_secure(src, dst, root)
    assert not dst.exists()
