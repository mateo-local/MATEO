"""H-11 + rutas de limpieza extra (1.6.17) — borrado solo si el objeto
que ocupa el nombre sigue siendo el temporal / enlace / archivo creado
original.

H-11 (MEDIO): `_restore_file_secure_win32` y `_restore_snapshot_file`
(rama Win32) limpiaban el temporal con `temp.unlink(missing_ok=True)`
en un `finally` tras el `replace()`. Tras un reemplazo exitoso el
nombre ya no existe (no-op), pero si el reemplazo FALLABA, el `unlink`
por ruta borraba lo que hubiera en ese nombre sin verificar nada: un
sustituto plantado ahí entre el fallo y la limpieza se borraba. El
arreglo (1.6.17): la limpieza es condicionada a la identidad capturada
por descriptor al crear el temporal (`_delete_win32_path_if_identity`:
`open_delete` + comparación con `_win32_identity_key` + borrado por
identificador); si el nombre ya no existe, no hay nada que limpiar; si
lo ocupa OTRO archivo, NO se borra; si la identidad no se puede
verificar, tampoco se borra nada y queda el residuo.

Las mismas rutas de limpieza por ruta sin verificar, cerradas aquí con
el mismo patrón (o documentadas cuando no se pudo):

* Puerta de `_restore_file_secure_win32`, rama ELOOP/islink (antes
  línea 2353): `os.unlink(target)` sobre el enlace sin re-verificar.
  Ahora: `lstat` (tiene que seguir siendo un enlace) + borrado por
  identificador solo si sigue siendo EL MISMO enlace (mismo índice de
  archivo — ver `_win32_file_index_from_stat`: `st_dev` en Windows real
  es el número de unidad, no el número de serie del volumen — y sigue
  siendo reparse point); si cambió o no se puede verificar, se falla en
  cerrado sin borrar nada.
* Puerta, rama reparse point con el identificador ya abierto (antes
  línea 2378): se cerraba el identificador y se hacía `unlink` por
  ruta. Ahora: se cierra el identificador (con compartición de solo
  lectura, un segundo `open_delete` mientras siga abierto fallaría por
  compartición en Windows real) y se borra por identificador solo si el
  nombre sigue ocupado por EL MISMO enlace (identidad completa de
  `opened` + reparse point); si cambió, se falla en cerrado.
* Puerta, validación fallida sobre archivo recién creado (antes línea
  2405): `os.unlink(target)` best-effort sin verificar. Ahora: solo se
  borra si la identidad coincide con la del objeto abierto y verificado
  (`opened`, o una relectura por el identificador si la validación
  falló antes de capturarla); si no coincide o no se puede verificar,
  no se borra nada y queda el residuo.
* `apply_changes`, limpieza de temporales del `except` (antes líneas
  3657 POSIX y 3659 Windows): `os.unlink` anclado / `Path.unlink` por
  ruta sin verificar. Ahora: la identidad del temporal se captura al
  crearlo (POSIX: `stat` anclado justo tras `O_EXCL`; Windows: variante
  con identidad de la creación) y la limpieza solo borra si el nombre
  sigue apuntando a ese objeto (`_unlink_anchored_if_identity` /
  `_delete_win32_path_if_identity`); sin identidad conocida no se borra
  nada.
* `_create_temp_anchored`, `except` (antes línea 3094): `os.unlink`
  anclado sin verificar, con el descriptor todavía abierto. Ahora: la
  identidad se toma por descriptor (`fstat(fd)`) y solo se borra si el
  nombre sigue apuntando a ese objeto.

Ventana residual honesta (igual que la documentada en 1.6.16 H-08
POSIX): entre el `stat` de verificación y el `unlink` anclado, un
atacante con escritura en el directorio que ADEMÁS adivine el nombre
aleatorio (128 bits) y gane la carrera en esas dos llamadas adyacentes
podría sustituir el temporal; el `unlink` nunca sigue enlaces, así que
el daño no sale del directorio. En Windows el borrado por identificador
no tiene esa ventana (el objeto borrado es el abierto).

Regla de observación (lección de H-07): en esta VM cualquier lectura
actualiza el atime (/tmp se comporta como strictatime). Estos tests
usan marcas FRESCAS (recientes, atime > mtime), aseveran tiempos SOLO
por stat antes de cualquier lectura de contenido de ese archivo, leen
el contenido DESPUÉS de aseverar los tiempos, y no usan un ayudante
tipo `_meta()` que lea y luego compare (es automutante).
"""
import os
import stat
import time
from pathlib import Path

import pytest

from core import project_tools as pt
from core.project_tools import (
    _FakeWin32,
    _WIN32_FILE_SHARE_READ,
    apply_changes,
)

# Marcas FRESCAS: recientes y con atime > mtime (ver docstring).
_AHORA_NS = time.time_ns()
ATIME_RESPALDO = _AHORA_NS
MTIME_RESPALDO = _AHORA_NS - 10_000_000_000
ATIME_VIEJO = _AHORA_NS - 40_000_000_000
MTIME_VIEJO = _AHORA_NS - 50_000_000_000


def _times(path):
    """(atime_ns, mtime_ns) por stat, SIN leer el archivo: lo que un
    ataque no debe cambiar, observado sin perturbarlo (ver docstring)."""
    st = os.stat(path)
    return st.st_atime_ns, st.st_mtime_ns


def _escenario_restore(tmp_path):
    """Proyecto con un destino viejo y un respaldo fuera de la raíz
    (como los respaldos reales, que viven en DATA/snapshots)."""
    root = tmp_path / 'proyecto'
    root.mkdir()
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'respaldo\n')
    os.utime(backup, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    os.chmod(backup, 0o640)
    target = root / 'archivo.txt'
    target.write_bytes(b'viejo\n')
    os.utime(target, ns=(ATIME_VIEJO, MTIME_VIEJO))
    os.chmod(target, 0o600)
    return root, backup, target


def _sin_temporales(root):
    """Temporales de restauración / cambio que quedan en `root`."""
    return list(root.glob('.mateo_tmp_*.tmp'))


def _identidad_por_open_delete(fake, path):
    """Identidad Win32 del objeto que ocupa `path`, por identificador."""
    handle = fake.open_delete(str(path))
    try:
        return pt._win32_identity_key(fake.get_file_info(handle))
    finally:
        fake.close(handle)


class _FakeWin32AbreEnlace(_FakeWin32):
    """Variante del simulador que modela el Windows real en la rama
    reparse point de la puerta (línea 2378): `open_existing` sobre un
    enlace NO falla con ELOOP, sino que devuelve un identificador SOBRE
    EL PROPIO ENLACE (CreateFileW con FILE_FLAG_OPEN_REPARSE_POINT),
    que el llamador detecta por atributos. Sin esta variante esa rama
    es inalcanzable en el simulador (el `_FakeWin32` base rechaza el
    enlace en la apertura con O_NOFOLLOW)."""

    def open_existing(self, path, share=_WIN32_FILE_SHARE_READ,
                      access=pt._WIN32_GENERIC_WRITE):
        if os.path.islink(path):
            if self.on_open_existing is not None:
                self.on_open_existing()
            st = os.lstat(path)
            handle = self._next
            self._next += 1
            self._handles[handle] = {'fd': None, 'path': os.fspath(path),
                                     'is_link': True,
                                     'identity': (st.st_dev, st.st_ino),
                                     'access': access, 'share': share}
            return handle
        return super().open_existing(path, share=share, access=access)


# ------------------------------------------------- H-11: sustituto en el
# nombre del temporal tras el replace (ambas restauraciones).
def test_h11_restore_file_win32_sustituto_en_nombre_temp_tras_replace_sobrevive(
        tmp_path, monkeypatch):
    # Tras el `replace()` exitoso, otro proceso crea un archivo con el
    # nombre del temporal antes de la limpieza del `finally`: la
    # limpieza condicionada a la identidad NO debe borrarlo, y la
    # restauración en sí sigue siendo correcta.
    root, backup, target = _escenario_restore(tmp_path)
    estado = {}
    _real_replace = Path.replace

    def _replace_con_sustituto(self, destino):
        resultado = _real_replace(self, destino)
        estado['temp'] = self
        self.write_bytes(b'sustituto\n')
        return resultado

    monkeypatch.setattr(Path, 'replace', _replace_con_sustituto)
    pt._restore_file_secure(backup, target, root, _win32=_FakeWin32())
    assert target.read_bytes() == b'respaldo\n'
    assert estado['temp'].read_bytes() == b'sustituto\n'
    assert _sin_temporales(root) == [estado['temp']]


def test_h11_restore_snapshot_win32_sustituto_en_nombre_temp_tras_replace_sobrevive(
        tmp_path, monkeypatch):
    # Lo mismo en `_restore_snapshot_file` (rama Win32).
    root, backup, target = _escenario_restore(tmp_path)
    estado = {}
    _real_replace = Path.replace

    def _replace_con_sustituto(self, destino):
        resultado = _real_replace(self, destino)
        estado['temp'] = self
        self.write_bytes(b'sustituto\n')
        return resultado

    monkeypatch.setattr(Path, 'replace', _replace_con_sustituto)
    pt._restore_snapshot_file(backup, root, 'archivo.txt', target, True,
                              _FakeWin32())
    assert target.read_bytes() == b'respaldo\n'
    assert estado['temp'].read_bytes() == b'sustituto\n'
    assert _sin_temporales(root) == [estado['temp']]


# ------------------------------------------------- H-11: replace que falla
# con sustituto en el nombre temp.
def test_h11_restore_file_win32_replace_falla_con_sustituto_sobrevive(
        tmp_path, monkeypatch):
    # El reemplazo falla (destino bloqueado) y el nombre del temporal ya
    # lo ocupa OTRO archivo (el temporal original fue renombrado fuera
    # por el atacante): la limpieza del `finally` NO debe borrar el
    # sustituto, y el temporal original sobrevive escondido. El destino
    # nunca se sustituyó.
    root, backup, target = _escenario_restore(tmp_path)
    escondido = tmp_path / 'temporal_original_escondido.tmp'

    def _replace_bloqueado(self, destino):
        os.rename(self, escondido)
        self.write_bytes(b'sustituto\n')
        raise OSError('destino bloqueado simulado')

    monkeypatch.setattr(Path, 'replace', _replace_bloqueado)
    fake = _FakeWin32()
    with pytest.raises(OSError, match='destino bloqueado simulado'):
        pt._restore_file_secure(backup, target, root, _win32=fake)
    assert _times(target) == (ATIME_VIEJO, MTIME_VIEJO)
    assert target.read_bytes() == b'viejo\n'
    temps = _sin_temporales(root)
    assert len(temps) == 1
    assert temps[0].read_bytes() == b'sustituto\n'
    assert escondido.read_bytes() == b'respaldo\n'
    assert backup.read_bytes() == b'respaldo\n'
    assert fake._handles == {}


def test_h11_restore_snapshot_win32_replace_falla_con_sustituto_sobrevive(
        tmp_path, monkeypatch):
    # Lo mismo en `_restore_snapshot_file` (rama Win32).
    root, backup, target = _escenario_restore(tmp_path)
    escondido = tmp_path / 'temporal_original_escondido.tmp'

    def _replace_bloqueado(self, destino):
        os.rename(self, escondido)
        self.write_bytes(b'sustituto\n')
        raise OSError('destino bloqueado simulado')

    monkeypatch.setattr(Path, 'replace', _replace_bloqueado)
    fake = _FakeWin32()
    with pytest.raises(OSError, match='destino bloqueado simulado'):
        pt._restore_snapshot_file(backup, root, 'archivo.txt', target, True,
                                  fake)
    assert _times(target) == (ATIME_VIEJO, MTIME_VIEJO)
    assert target.read_bytes() == b'viejo\n'
    temps = _sin_temporales(root)
    assert len(temps) == 1
    assert temps[0].read_bytes() == b'sustituto\n'
    assert escondido.read_bytes() == b'respaldo\n'
    assert backup.read_bytes() == b'respaldo\n'
    assert fake._handles == {}


# ------------------------------------------------- Puerta 2353 (ELOOP/islink)
def test_h11_puerta_2353_enlace_quitado_y_restauracion_ok(tmp_path):
    # Control positivo: el destino es un enlace a un archivo de fuera;
    # la puerta quita EL ENLACE (verificado por identidad) y la
    # restauración crea el archivo con el contenido del respaldo. El
    # archivo de fuera no se toca.
    root, backup, target = _escenario_restore(tmp_path)
    fuera = tmp_path / 'fuera.txt'
    fuera.write_bytes(b'fuera\n')
    target.unlink()
    os.symlink(fuera, target)
    fake = _FakeWin32()
    pt._restore_file_secure(backup, target, root, _win32=fake)
    assert not os.path.islink(target)
    assert target.read_bytes() == b'respaldo\n'
    assert fuera.read_bytes() == b'fuera\n'
    assert _sin_temporales(root) == []
    assert fake._handles == {}


def test_h11_puerta_2353_enlace_cambiado_por_regular_no_se_borra(tmp_path):
    # Entre el `lstat` previo y la apertura para borrar, el enlace se
    # cambia por un archivo REGULAR: el borrado verificado detecta el
    # cambio (identidad y tipo distintos) y falla en cerrado SIN borrar
    # el sustituto. El enlace original sobrevive escondido y el archivo
    # de fuera no se toca.
    root, backup, target = _escenario_restore(tmp_path)
    fuera = tmp_path / 'fuera.txt'
    fuera.write_bytes(b'fuera\n')
    target.unlink()
    os.symlink(fuera, target)
    escondido = tmp_path / 'enlace_original_escondido.txt'
    estado = {'llamadas': 0}

    def atacante():
        estado['llamadas'] += 1
        if estado['llamadas'] != 1:
            return
        os.rename(target, escondido)
        target.write_bytes(b'sustituto\n')

    fake = _FakeWin32(on_open_delete=atacante)
    with pytest.raises(OSError, match='cambió entre la apertura y el borrado'):
        pt._restore_file_secure(backup, target, root, _win32=fake)
    assert estado['llamadas'] == 1
    assert target.read_bytes() == b'sustituto\n'
    assert os.path.islink(escondido)
    assert fuera.read_bytes() == b'fuera\n'
    assert backup.read_bytes() == b'respaldo\n'
    assert fake._handles == {}


# ------------------------------------------------- Puerta 2378 (reparse point
# con el identificador ya abierto; solo alcanzable modelando el Windows
# real, ver `_FakeWin32AbreEnlace`).
def test_h11_puerta_2378_enlace_abierto_quitado_y_restauracion_ok(tmp_path):
    # Control positivo: la apertura devuelve el identificador SOBRE el
    # enlace; la puerta lo quita POR IDENTIFICADOR y la restauración
    # crea el archivo con el contenido del respaldo.
    root, backup, target = _escenario_restore(tmp_path)
    fuera = tmp_path / 'fuera.txt'
    fuera.write_bytes(b'fuera\n')
    target.unlink()
    os.symlink(fuera, target)
    fake = _FakeWin32AbreEnlace()
    pt._restore_file_secure(backup, target, root, _win32=fake)
    assert not os.path.islink(target)
    assert target.read_bytes() == b'respaldo\n'
    assert fuera.read_bytes() == b'fuera\n'
    assert _sin_temporales(root) == []
    assert fake._handles == {}


def test_h11_puerta_2378_enlace_cambiado_por_regular_no_se_borra(tmp_path):
    # Entre la apertura del enlace y su borrado, el enlace se cambia
    # por un archivo REGULAR: el borrado por identificador detecta que
    # el nombre ya no lo ocupa el mismo enlace y falla en cerrado SIN
    # borrar el sustituto.
    root, backup, target = _escenario_restore(tmp_path)
    fuera = tmp_path / 'fuera.txt'
    fuera.write_bytes(b'fuera\n')
    target.unlink()
    os.symlink(fuera, target)
    escondido = tmp_path / 'enlace_original_escondido.txt'
    estado = {'llamadas': 0}

    def atacante():
        estado['llamadas'] += 1
        if estado['llamadas'] != 1:
            return
        os.rename(target, escondido)
        target.write_bytes(b'sustituto\n')

    fake = _FakeWin32AbreEnlace(on_open_delete=atacante)
    with pytest.raises(OSError, match='cambió entre la apertura y el borrado'):
        pt._restore_file_secure(backup, target, root, _win32=fake)
    assert estado['llamadas'] == 1
    assert target.read_bytes() == b'sustituto\n'
    assert os.path.islink(escondido)
    assert fuera.read_bytes() == b'fuera\n'
    assert backup.read_bytes() == b'respaldo\n'
    assert fake._handles == {}


# ------------------------------------------------- Puerta 2405 (validación
# fallida sobre archivo recién creado).
def _forzar_fallo_pertenencia(monkeypatch):
    """Hace fallar la comprobación de pertenencia de la puerta, para
    que la validación falle SOBRE EL ARCHIVO RECIÉN CREADO (el destino
    no existía antes). Solo se parchea esa comprobación: el pin de la
    raíz usa otra función distinta."""
    def _siempre_falla(final_path, root_resolved):
        raise OSError('pertenencia simulada: fuera del proyecto')
    monkeypatch.setattr(pt, '_check_final_path_within_root_resolved',
                        _siempre_falla)


def test_h11_puerta_2405_validacion_falla_archivo_creado_se_borra_verificado(
        tmp_path, monkeypatch):
    # Control positivo: la validación falla sobre el archivo que la
    # puerta acaba de crear (destino inexistente) y la limpieza lo borra
    # PORQUE su identidad coincide con la del objeto creado y
    # verificado. No queda ni el archivo vacío ni temporales.
    root, backup, target = _escenario_restore(tmp_path)
    target.unlink()
    _forzar_fallo_pertenencia(monkeypatch)
    fake = _FakeWin32()
    with pytest.raises(OSError, match='pertenencia simulada'):
        pt._restore_file_secure(backup, target, root, _win32=fake)
    assert not target.exists()
    assert backup.read_bytes() == b'respaldo\n'
    assert _sin_temporales(root) == []
    assert fake._handles == {}


def test_h11_puerta_2405_validacion_falla_con_sustituto_sobrevive(
        tmp_path, monkeypatch):
    # Entre la creación y el fallo de validación, el archivo creado se
    # cambia por un SUSTITUTO: la limpieza verificada detecta el cambio
    # de identidad y NO borra el sustituto. El archivo creado original
    # sobrevive escondido (vacío, como se creó).
    root, backup, target = _escenario_restore(tmp_path)
    target.unlink()
    _forzar_fallo_pertenencia(monkeypatch)
    escondido = tmp_path / 'creado_original_escondido.txt'
    estado = {'llamadas': 0}

    def atacante():
        estado['llamadas'] += 1
        if estado['llamadas'] != 1:
            return
        os.rename(target, escondido)
        target.write_bytes(b'sustituto\n')

    fake = _FakeWin32(on_open_delete=atacante)
    with pytest.raises(OSError, match='pertenencia simulada'):
        pt._restore_file_secure(backup, target, root, _win32=fake)
    assert estado['llamadas'] == 1
    assert target.read_bytes() == b'sustituto\n'
    assert escondido.exists()
    assert escondido.read_bytes() == b''
    assert backup.read_bytes() == b'respaldo\n'
    assert fake._handles == {}


# ------------------------------------------------- `_create_temp_anchored`
# (línea 3094): el `except` con el descriptor todavía abierto.
def _abrir_dir_fd(path):
    return os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))


def test_h11_create_temp_anchored_fallo_sin_intercambio_limpia_temp(tmp_path, monkeypatch):
    # Control positivo: si la creación del temporal falla SIN
    # intercambio, la limpieza verificada sigue borrando el temporal
    # (su identidad coincide con la del descriptor).
    root = tmp_path / 'proyecto'
    root.mkdir()
    parent_fd = _abrir_dir_fd(root)
    try:
        def _utime_falla(fd, *args, ns=None, **kwargs):
            raise OSError('utime simulado')
        monkeypatch.setattr(os, 'utime', _utime_falla)
        with pytest.raises(OSError, match='utime simulado'):
            pt._create_temp_anchored(parent_fd, b'datos\n', 0o640,
                                    times_ns=(ATIME_RESPALDO, MTIME_RESPALDO))
        assert _sin_temporales(root) == []
    finally:
        os.close(parent_fd)


def test_h11_create_temp_anchored_fallo_con_sustituto_sobrevive(tmp_path, monkeypatch):
    # Entre la creación del temporal y el fallo, el temporal se cambia
    # por un SUSTITUTO: la limpieza compara la identidad del descriptor
    # (`fstat(fd)`, el temporal original) con la del nombre y NO borra
    # el sustituto. El temporal original sobrevive escondido.
    root = tmp_path / 'proyecto'
    root.mkdir()
    parent_fd = _abrir_dir_fd(root)
    estado = {}
    try:
        def _utime_atacante(fd, *args, ns=None, **kwargs):
            ruta = os.readlink(f'/proc/self/fd/{fd}')
            estado['ruta'] = ruta
            escondido = tmp_path / 'temporal_original.tmp'
            os.rename(ruta, escondido)
            Path(ruta).write_bytes(b'sustituto\n')
            raise OSError('utime simulado')
        monkeypatch.setattr(os, 'utime', _utime_atacante)
        with pytest.raises(OSError, match='utime simulado'):
            pt._create_temp_anchored(parent_fd, b'datos\n', 0o640,
                                    times_ns=(ATIME_RESPALDO, MTIME_RESPALDO))
        assert Path(estado['ruta']).read_bytes() == b'sustituto\n'
        assert (tmp_path / 'temporal_original.tmp').read_bytes() == b'datos\n'
        assert _sin_temporales(root) == [Path(estado['ruta'])]
    finally:
        os.close(parent_fd)


def test_h11_create_temp_anchored_normal_devuelve_nombre_y_contenido(tmp_path):
    # Control positivo: sin fallo, el temporal se crea con el contenido
    # y se puede leer por el descriptor del padre.
    root = tmp_path / 'proyecto'
    root.mkdir()
    parent_fd = _abrir_dir_fd(root)
    try:
        nombre = pt._create_temp_anchored(parent_fd, b'datos\n', 0o640)
        assert nombre.startswith('.mateo_tmp_')
        fd = os.open(nombre, os.O_RDONLY, dir_fd=parent_fd)
        try:
            assert os.read(fd, 100) == b'datos\n'
        finally:
            os.close(fd)
        os.unlink(nombre, dir_fd=parent_fd)
        assert _sin_temporales(root) == []
    finally:
        os.close(parent_fd)


# ------------------------------------------------- `apply_changes`: limpieza
# de temporales del `except` (3657 POSIX, 3659 Windows).
def _escenario_apply(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    a = root / 'a.py'
    a.write_text('viejo a\n', encoding='utf-8')
    b = root / 'b.py'
    b.write_text('viejo b\n', encoding='utf-8')
    return root, a, b


def test_h11_apply_posix_fallo_en_temporales_con_sustituto_sobrevive(
        tmp_path, monkeypatch):
    # La creación del temporal del 2º archivo falla DESPUÉS de que el
    # atacante plantara un sustituto en el nombre del temporal del 1º:
    # la limpieza del `except` compara identidades y NO borra el
    # sustituto. Ningún archivo se aplicó (el fallo es en el paso 3).
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root, a, b = _escenario_apply(tmp_path)
    _real = pt._create_temp_anchored
    estado = {'llamadas': 0, 'temp1': None, 'dir': None}

    def _crear_atacante(parent_fd, data, mode, times_ns=None):
        estado['llamadas'] += 1
        if estado['llamadas'] == 1:
            nombre = _real(parent_fd, data, mode, times_ns)
            estado['temp1'] = nombre
            estado['dir'] = os.readlink(f'/proc/self/fd/{parent_fd}')
            return nombre
        ruta_temp1 = os.path.join(estado['dir'], estado['temp1'])
        os.rename(ruta_temp1, tmp_path / 'temp1_original.tmp')
        Path(ruta_temp1).write_bytes(b'sustituto\n')
        raise OSError('creación de temporal simulada')

    monkeypatch.setattr(pt, '_create_temp_anchored', _crear_atacante)
    with pytest.raises(OSError, match='creación de temporal simulada'):
        apply_changes(root, [{'path': 'a.py', 'content': 'nuevo a\n'},
                            {'path': 'b.py', 'content': 'nuevo b\n'}])
    assert estado['llamadas'] == 2
    assert a.read_text(encoding='utf-8') == 'viejo a\n'
    assert b.read_text(encoding='utf-8') == 'viejo b\n'
    ruta_temp1 = Path(estado['dir']) / estado['temp1']
    assert ruta_temp1.read_bytes() == b'sustituto\n'
    assert (tmp_path / 'temp1_original.tmp').read_bytes() == b'nuevo a\n'
    assert _sin_temporales(root) == [ruta_temp1]


def test_h11_apply_win32_fallo_en_temporales_con_sustituto_sobrevive(
        tmp_path, monkeypatch):
    # Lo mismo por la rama Windows: el temporal del 1º se sustituye
    # antes de que falle la creación del 2º y la limpieza condicionada
    # a la identidad NO borra el sustituto.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root, a, b = _escenario_apply(tmp_path)
    _real = pt._write_temp_win32_con_identidad
    estado = {'llamadas': 0, 'temp1': None}

    def _crear_atacante(parent, data, mode, win32):
        estado['llamadas'] += 1
        if estado['llamadas'] == 1:
            temp, identidad = _real(parent, data, mode, win32)
            estado['temp1'] = temp
            return temp, identidad
        os.rename(estado['temp1'], tmp_path / 'temp1_original.tmp')
        estado['temp1'].write_bytes(b'sustituto\n')
        raise OSError('creación de temporal simulada')

    monkeypatch.setattr(pt, '_write_temp_win32_con_identidad', _crear_atacante)
    fake = _FakeWin32()
    with pytest.raises(OSError, match='creación de temporal simulada'):
        apply_changes(root, [{'path': 'a.py', 'content': 'nuevo a\n'},
                            {'path': 'b.py', 'content': 'nuevo b\n'}],
                      _win32=fake)
    assert estado['llamadas'] == 2
    assert a.read_text(encoding='utf-8') == 'viejo a\n'
    assert b.read_text(encoding='utf-8') == 'viejo b\n'
    assert estado['temp1'].read_bytes() == b'sustituto\n'
    assert (tmp_path / 'temp1_original.tmp').read_bytes() == b'nuevo a\n'
    assert _sin_temporales(root) == [estado['temp1']]
    assert fake._handles == {}


def test_h11_apply_posix_normal_sigue_funcionando(tmp_path, monkeypatch):
    # Control positivo: `apply_changes` normal por POSIX aplica los
    # cambios y no deja temporales.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root, a, b = _escenario_apply(tmp_path)
    snapshot, aplicados = apply_changes(
        root, [{'path': 'a.py', 'content': 'nuevo a\n'},
               {'path': 'b.py', 'content': 'nuevo b\n'}])
    assert aplicados == ['a.py', 'b.py']
    assert a.read_text(encoding='utf-8') == 'nuevo a\n'
    assert b.read_text(encoding='utf-8') == 'nuevo b\n'
    assert _sin_temporales(root) == []


def test_h11_apply_win32_normal_sigue_funcionando(tmp_path, monkeypatch):
    # Control positivo: `apply_changes` normal por Windows aplica los
    # cambios y no deja temporales ni identificadores abiertos.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root, a, b = _escenario_apply(tmp_path)
    fake = _FakeWin32()
    snapshot, aplicados = apply_changes(
        root, [{'path': 'a.py', 'content': 'nuevo a\n'},
               {'path': 'b.py', 'content': 'nuevo b\n'}],
        _win32=fake)
    assert aplicados == ['a.py', 'b.py']
    assert a.read_text(encoding='utf-8') == 'nuevo a\n'
    assert b.read_text(encoding='utf-8') == 'nuevo b\n'
    assert _sin_temporales(root) == []
    assert fake._handles == {}


# ------------------------------------------------- Controles positivos de
# restauración y ayudantes.
def test_h11_restore_file_win32_normal_sin_residuos(tmp_path):
    # Caso normal por la rama Windows: la restauración conserva el
    # contenido del respaldo y no deja temporales.
    root, backup, target = _escenario_restore(tmp_path)
    fake = _FakeWin32()
    pt._restore_file_secure(backup, target, root, _win32=fake)
    assert target.read_bytes() == b'respaldo\n'
    assert _sin_temporales(root) == []
    assert fake._handles == {}


def test_h11_helper_win32_identidad_coincide_borra_y_distinta_no(tmp_path):
    # El ayudante de borrado verificado: con la identidad del OTRO
    # archivo no borra nada; con la identidad del objetivo, lo borra; y
    # sobre un nombre ya inexistente devuelve False.
    root = tmp_path / 'proyecto'
    root.mkdir()
    objetivo = root / 'objetivo.txt'
    objetivo.write_bytes(b'objetivo\n')
    otro = root / 'otro.txt'
    otro.write_bytes(b'otro\n')
    fake = _FakeWin32()
    id_objetivo = _identidad_por_open_delete(fake, objetivo)
    id_otro = _identidad_por_open_delete(fake, otro)
    assert id_objetivo != id_otro
    assert pt._delete_win32_path_if_identity(fake, objetivo, id_otro) is False
    assert objetivo.read_bytes() == b'objetivo\n'
    assert pt._delete_win32_path_if_identity(fake, objetivo, id_objetivo) is True
    assert not objetivo.exists()
    assert otro.read_bytes() == b'otro\n'
    assert pt._delete_win32_path_if_identity(fake, objetivo, id_objetivo) is False
    assert fake._handles == {}


def test_h11_helper_win32_sin_verificacion_no_borra(tmp_path):
    # Si la identidad no se puede verificar (`get_file_info` falla), el
    # ayudante devuelve False y el archivo sobrevive: nunca se borra a
    # ciegas.
    root = tmp_path / 'proyecto'
    root.mkdir()
    objetivo = root / 'objetivo.txt'
    objetivo.write_bytes(b'objetivo\n')
    fake = _FakeWin32(fail={'file_info'})
    assert pt._delete_win32_path_if_identity(fake, objetivo, (0, 0, 0)) is False
    assert objetivo.read_bytes() == b'objetivo\n'


def test_h11_helper_anchored_identidad_coincide_borra_y_distinta_no(tmp_path):
    # El ayudante anclado: con la identidad de OTRO archivo no borra
    # nada; con la del objetivo, lo borra; sobre un nombre ya
    # inexistente devuelve False.
    root = tmp_path / 'proyecto'
    root.mkdir()
    a = root / 'a.txt'
    a.write_bytes(b'a\n')
    b = root / 'b.txt'
    b.write_bytes(b'b\n')
    parent_fd = _abrir_dir_fd(root)
    try:
        st_a = os.stat('a.txt', dir_fd=parent_fd, follow_symlinks=False)
        st_b = os.stat('b.txt', dir_fd=parent_fd, follow_symlinks=False)
        id_a = (st_a.st_dev, st_a.st_ino)
        id_b = (st_b.st_dev, st_b.st_ino)
        assert id_a != id_b
        assert pt._unlink_anchored_if_identity(parent_fd, 'a.txt', id_b) is False
        assert a.read_bytes() == b'a\n'
        assert pt._unlink_anchored_if_identity(parent_fd, 'a.txt', id_a) is True
        assert not a.exists()
        assert b.read_bytes() == b'b\n'
        assert pt._unlink_anchored_if_identity(parent_fd, 'a.txt', id_a) is False
    finally:
        os.close(parent_fd)
