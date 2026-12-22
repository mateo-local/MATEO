"""H-03A resto + H-04 + H-05 (1.6.13) — fijación de la raíz, hardlinks y
metadatos por ruta tras cerrar el descriptor.

H-03A resto: `_restore_file_secure_win32` calculaba
`root_resolved = Path(root).resolve()` ANTES de fijar la raíz y luego
comprobaba el destino contra `root_final` (la ruta final del pin),
pero NUNCA comparaba `root_final` con `root_resolved`. Un directorio
ANCESTRO sustituido por un enlace/junction entre la resolución y el pin
hacía que el pin fijara un directorio fuera del proyecto y la
comprobación pasara para archivos exteriores. El arreglo (1.6.13):
`_check_pinned_root_matches_resolved` rechaza si la ruta final del pin
no coincide con la raíz resuelta antes del pin, en
`_restore_file_secure_win32` y en `_restore_snapshot_file` (rama
Win32). Los tests sustituyen el ancestro ANTES del pin (gancho
`on_open` de `_FakeWin32`, que se ejecuta antes de cada `open()`) y
ANTES de la restauración, y verifican que ningún archivo exterior
cambia, ni en contenido ni en metadatos.

H-04: la rama POSIX de `_restore_file_secure` abría el destino con
O_TRUNC in situ —O_NOFOLLOW no protege contra hardlinks— y en Windows
`get_file_info` no devolvía `nNumberOfLinks`. El arreglo (1.6.13):
temporal + reemplazo atómico en ambas ramas (en POSIX, dentro del
padre anclado; en Windows, con la puerta de verificación sobre el
objeto abierto) y, como defensa adicional, rechazo de un destino con
más de un enlace (st_nlink == 1 en POSIX; nNumberOfLinks en Windows,
campo nuevo de `get_file_info` en `_RealWin32` y `_FakeWin32`).

H-05: `_copy_file_secure` hacía `os.chmod`/`os.utime` POR RUTA tras
cerrar el descriptor, y `_write_temp_win32` hacía `os.chmod` por ruta
y releía con `Path.read_bytes()` por ruta. El arreglo (1.6.13): modo y
tiempos por descriptor antes de cerrar (`os.fchmod` + `os.utime(fd)`
en `_copy_file_secure`; modo en la creación + `os.fchmod` y relectura
por descriptor en `_write_temp_win32`), y tiempos por descriptor sobre
el temporal en `_restore_snapshot_file` (rama POSIX).

Honestidad sobre el simulador: `_FakeWin32` corre sobre el filesystem
POSIX de esta VM y NO modela el bloqueo por compartición de Windows
(que un directorio fijado no se pueda renombrar ni borrar mientras su
identificador siga abierto). Lo que prueban estos tests es el cableado
y la lógica de rechazo (la comparación pin/resuelto, la comprobación de
enlaces, que ningún `os.chmod`/`os.utime` reciba una ruta); el bloqueo
real de renombrado en Windows solo está verificado por código, no en
un Windows real. Igual que en 1.6.11/1.6.12.

Nota sobre atime (corregida en 1.6.14, H-07): la nota anterior afirmaba
que en esta VM las lecturas no actualizaban el atime y que los tests
"pasan de forma fiable" — eso es FALSO aquí: /tmp se comporta como
strictatime (cualquier lectura actualiza el atime) y 15/19 tests
fallaban por eso (la observación era automutante: `_meta()` leía el
contenido y luego comparaba las marcas, pero la propia lectura ya
había movido el atime). La producción también tenía el mismo defecto
(leer y luego medir) y se corrigió en 1.6.14 (meta pre-lectura en los
lectores seguros, tiempos al final). El retoque de ESTOS tests es solo
de observación, no un debilitamiento: marcas frescas (recientes, atime
> mtime, para que las lecturas tampoco las muevan bajo relatime) y
orden stat-antes-de-leer — las marcas se observan solo por stat, antes
de cualquier lectura de ese archivo, y el contenido se lee DESPUÉS de
aseverar las marcas. Cada test tocado lo documenta en su comentario.
"""
import os
import stat
import time
from pathlib import Path

import pytest

from core import project_tools as pt
from core.project_tools import (
    _FakeWin32,
    apply_changes,
    list_snapshots,
    restore_snapshot,
)

# Marcas FRESCAS (1.6.14, H-07): recientes y con atime > mtime, para que
# una lectura no las mueva bajo relatime. Antes eran de 2023 (viejas):
# bajo relatime un atime de más de 24 h se actualiza al leer, y bajo
# strictatime cualquier lectura lo actualiza — por eso la observación
# tiene que ser además stat-antes-de-leer (ver `_times`).
_AHORA_NS = time.time_ns()
ATIME_RESPALDO = _AHORA_NS
MTIME_RESPALDO = _AHORA_NS - 10_000_000_000
ATIME_SECRETO = _AHORA_NS - 20_000_000_000
MTIME_SECRETO = _AHORA_NS - 30_000_000_000
ATIME_DESTINO = _AHORA_NS - 40_000_000_000
MTIME_DESTINO = _AHORA_NS - 50_000_000_000


def _times(path):
    """(atime_ns, mtime_ns) por stat, SIN leer el archivo: lo que un
    ataque no debe cambiar, observado sin perturbarlo.

    (1.6.14, H-07) Sustituye a `_meta()`, que leía el contenido y
    luego comparaba las marcas: bajo strictatime esa lectura ya había
    movido el atime antes de comparar, así que la observación era
    automutante y 15/19 tests fallaban en esta VM. Las marcas se
    observan solo por stat, antes de cualquier lectura de ese archivo;
    el contenido se lee DESPUÉS de aseverar las marcas (contra el
    literal que escribió el fixture)."""
    st = os.stat(path)
    return st.st_atime_ns, st.st_mtime_ns


def _escenario(tmp_path):
    """Proyecto con un archivo, su respaldo y un archivo fuera de él,
    con marcas de tiempo fijas para detectar cambios de metadatos."""
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    secreto = fuera / 'secreto.txt'
    secreto.write_bytes(b'SECRETO\n')
    os.utime(secreto, ns=(ATIME_SECRETO, MTIME_SECRETO))
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'restaurado\n')
    os.utime(backup, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    target = root / 'main.py'
    target.write_bytes(b'viejo contenido mucho mas largo que el respaldo\n')
    os.utime(target, ns=(ATIME_DESTINO, MTIME_DESTINO))
    return root, fuera, secreto, backup, target


def _escenario_anidado(tmp_path):
    """Proyecto bajo un directorio ANCESTRO (`base/proyecto`) + un
    directorio exterior con la misma estructura (`fuera/proyecto`): el
    atacante sustituye el ancestro `base` por un enlace a `fuera` y la
    raíz pasa a resolver fuera del proyecto."""
    base = tmp_path / 'base'
    root = base / 'proyecto'
    root.mkdir(parents=True)
    fuera = tmp_path / 'fuera'
    (fuera / 'proyecto').mkdir(parents=True)
    secreto = fuera / 'proyecto' / 'main.py'
    secreto.write_bytes(b'SECRETO\n')
    os.utime(secreto, ns=(ATIME_SECRETO, MTIME_SECRETO))
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'restaurado\n')
    os.utime(backup, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    target = root / 'main.py'
    target.write_bytes(b'viejo\n')
    os.utime(target, ns=(ATIME_DESTINO, MTIME_DESTINO))
    return base, root, fuera, secreto, backup, target


def _sustituir_ancestro(base, fuera):
    """El ataque: renombra el ancestro real y pone un enlace en su lugar."""
    os.rename(base, base.parent / (base.name + '_real'))
    os.symlink(fuera, base, target_is_directory=True)


# ------------------------------------------------- H-03A resto: el pin
def test_h03a_ancestro_sustituido_entre_resolucion_y_pin_rechaza(tmp_path):
    # El caso que 1.6.12 dejaba abierto: el ancestro `base` se sustituye
    # por un enlace a `fuera` DESPUÉS de resolver la raíz y ANTES del
    # pin (gancho `on_open`, que se ejecuta antes de abrir la raíz en
    # el pin). El pin fija `fuera/proyecto`, pero su ruta final no
    # coincide con la raíz resuelta antes del pin y la restauración se
    # rechaza sin escribir nada: ni el archivo exterior ni el real
    # cambian, ni en contenido ni en metadatos.
    base, root, fuera, secreto, backup, target = _escenario_anidado(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer: `_meta()` leía el
    # contenido y su propia lectura movía el atime antes de comparar.
    antes_secreto = _times(secreto)
    antes_target = _times(target)
    ya = []

    def atacante(path):
        if ya or os.path.abspath(path) != os.path.abspath(str(root)):
            return
        ya.append(True)
        _sustituir_ancestro(base, fuera)

    fake = _FakeWin32(on_open=atacante)
    with pytest.raises(OSError, match='no coincide'):
        pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert _times(secreto) == antes_secreto
    assert list((fuera / 'proyecto').iterdir()) == [secreto]
    assert _times(tmp_path / 'base_real' / 'proyecto' / 'main.py') == antes_target
    # Contenido DESPUÉS de aseverar las marcas (leer lo mueve bajo strictatime).
    assert secreto.read_bytes() == b'SECRETO\n'
    assert (tmp_path / 'base_real' / 'proyecto' / 'main.py').read_bytes() == b'viejo\n'
    assert fake._handles == {}


def test_h03a_ancestro_sustituido_antes_de_restaurar_rechaza(tmp_path):
    # El ancestro YA está sustituido cuando empieza la restauración: la
    # raíz resuelta apunta fuera, pero el destino (dado por su ruta
    # lógica dentro del proyecto) ya no es relativo a esa raíz y se
    # rechaza antes de fijar nada. El exterior no cambia en absoluto.
    base, root, fuera, secreto, backup, target = _escenario_anidado(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes_secreto = _times(secreto)
    antes_target = _times(target)
    _sustituir_ancestro(base, fuera)
    with pytest.raises(OSError, match='fuera del proyecto'):
        pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert _times(secreto) == antes_secreto
    assert _times(tmp_path / 'base_real' / 'proyecto' / 'main.py') == antes_target
    assert secreto.read_bytes() == b'SECRETO\n'
    assert (tmp_path / 'base_real' / 'proyecto' / 'main.py').read_bytes() == b'viejo\n'
    assert list((fuera / 'proyecto').iterdir()) == [secreto]


def test_h03a_snapshot_ancestro_sustituido_entre_resolucion_y_pin_rechaza(tmp_path):
    # Lo mismo en `_restore_snapshot_file` (rama Win32): el ancestro se
    # sustituye entre la resolución y el pin de la raíz y la
    # restauración del snapshot se rechaza sin escribir nada fuera.
    base, root, fuera, secreto, backup, target = _escenario_anidado(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes_secreto = _times(secreto)
    antes_target = _times(target)
    ya = []

    def atacante(path):
        if ya or os.path.abspath(path) != os.path.abspath(str(root)):
            return
        ya.append(True)
        _sustituir_ancestro(base, fuera)

    fake = _FakeWin32(on_open=atacante)
    with pytest.raises(OSError, match='no coincide'):
        pt._restore_snapshot_file(backup, root, Path('main.py'), target, True, fake)
    assert _times(secreto) == antes_secreto
    assert list((fuera / 'proyecto').iterdir()) == [secreto]
    assert _times(tmp_path / 'base_real' / 'proyecto' / 'main.py') == antes_target
    assert secreto.read_bytes() == b'SECRETO\n'
    assert (tmp_path / 'base_real' / 'proyecto' / 'main.py').read_bytes() == b'viejo\n'
    assert fake._handles == {}


def test_h03a_raiz_anidada_sin_ataque_restaura_bien(tmp_path):
    # Control positivo: con la raíz anidada y sin ataque, la ruta final
    # del pin coincide con la resuelta y la restauración funciona (la
    # comparación no da falsos positivos cuando nada se sustituyó).
    _base, root, fuera, secreto, backup, target = _escenario_anidado(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes_secreto = _times(secreto)
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    # Marcas por stat ANTES de leer el contenido.
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'
    assert _times(secreto) == antes_secreto
    assert secreto.read_bytes() == b'SECRETO\n'


# ------------------------------------------------- H-04: hardlinks
def _restore_legacy_posix_con_truncado(backup, target):
    """Copia fiel de la rama POSIX de `_restore_file_secure` anterior a
    1.6.13 (O_TRUNC in situ, sin comprobación de enlaces). SOLO PARA
    DEMOSTRAR LA VULNERABILIDAD: no usar en producción."""
    # (1.6.14, H-07) Stat ANTES de leer: la réplica vieja medía el
    # atime después de leer y se ponía a sí misma el atime de su
    # lectura, no el del respaldo.
    info = os.stat(backup)
    data = Path(backup).read_bytes()
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o666)
    with os.fdopen(fd, 'wb') as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
        os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode))
        os.utime(handle.fileno(), ns=(info.st_atime_ns, info.st_mtime_ns))


def test_h04_posix_logica_vieja_sobrescribe_por_hardlink(tmp_path):
    # La demostración del hallazgo H-04: O_NOFOLLOW no protege contra
    # hardlinks; la lógica vieja truncaba el inodo compartido y el
    # archivo exterior quedaba con el contenido y las marcas del
    # respaldo (ambos nombres seguían apuntando al mismo inodo).
    _root, _fuera, secreto, backup, target = _escenario(tmp_path)
    target.unlink()
    os.link(secreto, target)
    assert os.stat(target).st_ino == os.stat(secreto).st_ino
    _restore_legacy_posix_con_truncado(backup, target)
    # (1.6.14, H-07) Marcas por stat ANTES de leer el contenido.
    assert secreto.stat().st_mtime_ns == MTIME_RESPALDO
    assert secreto.stat().st_atime_ns == ATIME_RESPALDO
    assert secreto.read_bytes() == b'restaurado\n'
    assert os.stat(target).st_ino == os.stat(secreto).st_ino


def test_h04_posix_hardlink_a_exterior_se_rechaza(tmp_path):
    # La lógica nueva: el destino con más de un enlace se rechaza antes
    # de sustituirlo. El exterior no cambia ni en contenido ni en
    # metadatos, y el destino sigue siendo el mismo hardlink (mismo
    # inodo, mismo contenido) para restaurar a mano.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    target.unlink()
    os.link(secreto, target)
    assert os.stat(target).st_nlink == 2
    with pytest.raises(OSError, match='hardlink'):
        pt._restore_file_secure(backup, target, root=root)
    assert _times(secreto) == antes
    assert os.stat(target).st_ino == os.stat(secreto).st_ino
    assert os.stat(target).st_nlink == 2
    assert target.read_bytes() == b'SECRETO\n'
    assert secreto.read_bytes() == b'SECRETO\n'


def test_h04_posix_hardlink_sin_raiz_tambien_se_rechaza(tmp_path):
    # Sin raíz (llamada directa): la comprobación de enlaces se hace
    # igual, por descriptor del padre del destino.
    _root, _fuera, secreto, backup, target = _escenario(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    target.unlink()
    os.link(secreto, target)
    with pytest.raises(OSError, match='hardlink'):
        pt._restore_file_secure(backup, target)
    assert _times(secreto) == antes
    assert os.stat(target).st_ino == os.stat(secreto).st_ino
    assert secreto.read_bytes() == b'SECRETO\n'


def test_h04_win32_hardlink_a_exterior_se_rechaza(tmp_path):
    # Lo mismo en la rama Windows (simulada): la puerta de verificación
    # lee `number_of_links` del objeto abierto y rechaza el hardlink
    # antes de crear el temporal. El exterior no cambia y no quedan
    # identificadores abiertos.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    target.unlink()
    os.link(secreto, target)
    fake = _FakeWin32()
    with pytest.raises(OSError, match='hardlink'):
        pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert _times(secreto) == antes
    assert os.stat(target).st_ino == os.stat(secreto).st_ino
    assert os.stat(target).st_nlink == 2
    assert secreto.read_bytes() == b'SECRETO\n'
    assert fake._handles == {}


def test_h04_win32_numero_de_enlaces_en_get_file_info(tmp_path):
    # `get_file_info` devuelve `number_of_links` (1.6.13): 1 para un
    # archivo normal y 2 para uno con otro nombre (hardlink).
    root, _fuera, _secreto, _backup, target = _escenario(tmp_path)
    fake = _FakeWin32()
    handle = fake.open(str(target), open_reparse_point=True)
    try:
        assert fake.get_file_info(handle)['number_of_links'] == 1
    finally:
        fake.close(handle)
    os.link(target, root / 'otro.py')
    handle = fake.open(str(target), open_reparse_point=True)
    try:
        assert fake.get_file_info(handle)['number_of_links'] == 2
    finally:
        fake.close(handle)


def test_h04_win32_restauracion_conserva_modo_del_respaldo(tmp_path):
    # Con el reemplazo atómico, el archivo restaurado lleva el modo del
    # respaldo (antes el truncado in situ conservaba el modo del
    # destino). El contenido y las marcas son las del respaldo.
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    os.chmod(backup, 0o640)
    os.chmod(target, 0o600)
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    # (1.6.14, H-07) Marcas por stat ANTES de leer el contenido.
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'


def test_h04_rollback_no_escribe_por_hardlink(tmp_path):
    # El rollback automático (`_rollback_applied`) usa la restauración:
    # si el destino es un hardlink a fuera, el rollback falla en
    # cerrado (RuntimeError), el exterior no cambia y el respaldo se
    # conserva para restaurar a mano.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    snapshot = tmp_path / 'snapshot'
    snapshot.mkdir()
    (snapshot / 'main.py').write_bytes(b'restaurado\n')
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    target.unlink()
    os.link(secreto, target)
    with pytest.raises(RuntimeError, match='reversión'):
        pt._rollback_applied(snapshot, [('main.py', target, True)], root=root)
    assert _times(secreto) == antes
    assert os.stat(target).st_ino == os.stat(secreto).st_ino
    assert os.stat(target).st_nlink == 2
    assert secreto.read_bytes() == b'SECRETO\n'
    assert (snapshot / 'main.py').read_bytes() == b'restaurado\n'


# ------------------------------------------------- H-05: metadatos
def _copia_legacy_con_chmod_y_utime_por_ruta(src, dst, on_before_metadata=None):
    """Copia fiel de `_copy_file_secure` anterior a 1.6.13 (chmod/utime
    por ruta tras cerrar), con un gancho entre el cierre y el ajuste.
    SOLO PARA DEMOSTRAR LA VULNERABILIDAD: no usar en producción."""
    # (1.6.14, H-07) Stat ANTES de leer: la réplica vieja medía el
    # atime después de leer y se ponía a sí misma el atime de su
    # lectura, no el del respaldo.
    info = os.stat(src)
    data = Path(src).read_bytes()
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o666)
    with os.fdopen(fd, 'wb') as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    if on_before_metadata is not None:
        on_before_metadata()
    os.chmod(dst, stat.S_IMODE(info.st_mode))
    os.utime(dst, ns=(info.st_atime_ns, info.st_mtime_ns))


def test_h05_copy_logica_vieja_utime_por_ruta_toca_metadatos_exteriores(tmp_path):
    # La demostración del hallazgo H-05A: la lógica vieja copiaba bien
    # dentro, pero el `os.utime(dst)` por ruta TRAS cerrar seguía el
    # enlace que el atacante puso entre medias y cambiaba el modo y las
    # marcas del archivo exterior, sin tocar su contenido.
    root, _fuera, secreto, backup, _target = _escenario(tmp_path)
    os.chmod(backup, 0o640)
    dst = root / 'copia.txt'

    def atacante():
        dst.unlink()
        dst.symlink_to(secreto)

    _copia_legacy_con_chmod_y_utime_por_ruta(backup, dst, on_before_metadata=atacante)
    # (1.6.14, H-07) Marcas por stat ANTES de leer el contenido.
    assert stat.S_IMODE(secreto.stat().st_mode) == 0o640
    assert secreto.stat().st_mtime_ns == MTIME_RESPALDO
    assert secreto.stat().st_atime_ns == ATIME_RESPALDO
    assert secreto.read_bytes() == b'SECRETO\n'
    assert dst.is_symlink()


def test_h05_copy_nueva_no_toca_exterior_si_destino_se_sustituye(tmp_path, monkeypatch):
    # La lógica nueva: el modo y los tiempos se fijan POR DESCRIPTOR
    # antes de cerrar. El gancho sustituye el destino por un enlace
    # justo al fijar el modo: el `os.fchmod` actúa sobre el descriptor
    # del archivo original (ya sin nombre) y el exterior no cambia ni
    # en contenido ni en metadatos; ningún `os.chmod` recibe una ruta
    # y ningún `os.utime` recibe una ruta.
    root, _fuera, secreto, backup, _target = _escenario(tmp_path)
    origen = root / 'origen.txt'
    origen.write_bytes(b'restaurado\n')
    os.utime(origen, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    os.chmod(origen, 0o640)
    dst = root / 'copia.txt'
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    llamadas_chmod = []
    llamadas_utime = []
    chmod_real = os.chmod
    utime_real = os.utime
    fchmod_real = os.fchmod

    def atacante():
        dst.unlink()
        dst.symlink_to(secreto)

    def fchmod_con_ataque(fd, mode):
        atacante()
        return fchmod_real(fd, mode)

    def registra_chmod(path, *args, **kwargs):
        llamadas_chmod.append(path)
        return chmod_real(path, *args, **kwargs)

    def registra_utime(path_o_fd, *args, **kwargs):
        llamadas_utime.append(path_o_fd)
        return utime_real(path_o_fd, *args, **kwargs)

    monkeypatch.setattr(os, 'fchmod', fchmod_con_ataque)
    monkeypatch.setattr(os, 'chmod', registra_chmod)
    monkeypatch.setattr(os, 'utime', registra_utime)
    datos = pt._copy_file_secure(origen, dst, root)
    assert datos == b'restaurado\n'
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'
    assert dst.is_symlink()
    assert not llamadas_chmod, f'os.chmod recibió una ruta: {llamadas_chmod!r}'
    assert llamadas_utime, 'se esperaba al menos el utime por descriptor'
    assert all(isinstance(p, int) for p in llamadas_utime), (
        f'os.utime recibió una ruta: {llamadas_utime!r}')


def test_h05_copy_nueva_conserva_modo_y_fechas(tmp_path):
    # Caso normal: la copia conserva el modo y las marcas del origen.
    root, _fuera, _secreto, backup, _target = _escenario(tmp_path)
    origen = root / 'origen.txt'
    origen.write_bytes(b'restaurado\n')
    os.utime(origen, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    os.chmod(origen, 0o640)
    dst = root / 'copia.txt'
    pt._copy_file_secure(origen, dst, root)
    # (1.6.14, H-07) Marcas por stat ANTES de leer el contenido.
    assert stat.S_IMODE(dst.stat().st_mode) == 0o640
    assert dst.stat().st_mtime_ns == MTIME_RESPALDO
    assert dst.stat().st_atime_ns == ATIME_RESPALDO
    assert dst.read_bytes() == b'restaurado\n'


def _write_temp_legacy(parent, data, mode, on_before_metadata=None):
    """Copia fiel de `_write_temp_win32` anterior a 1.6.13 (mkstemp +
    chmod por ruta tras cerrar + relectura por ruta). SOLO PARA
    DEMOSTRAR LA VULNERABILIDAD: no usar en producción."""
    import tempfile
    fd, temp_name = tempfile.mkstemp(prefix='.mateo_tmp_', suffix='.tmp',
                                     dir=str(parent))
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if on_before_metadata is not None:
            on_before_metadata(temp)
        os.chmod(temp, mode)
        if temp.read_bytes() != data:
            raise OSError('El archivo temporal no coincide con el contenido; se cancela.')
    except BaseException:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return temp


def test_h05_write_temp_logica_vieja_chmod_por_ruta_toca_exterior(tmp_path):
    # La demostración del hallazgo H-05B: el `os.chmod(temp, mode)` por
    # ruta TRAS cerrar seguía el enlace que el atacante puso entre
    # medias y cambiaba el modo del archivo exterior (la relectura por
    # ruta leía el contenido del exterior, no coincidía y la réplica
    # fallaba, pero el daño —el modo— ya estaba hecho).
    root, _fuera, secreto, _backup, _target = _escenario(tmp_path)

    def atacante(temp):
        temp.unlink()
        temp.symlink_to(secreto)

    with pytest.raises(OSError):
        _write_temp_legacy(root, b'restaurado\n', 0o640, on_before_metadata=atacante)
    assert secreto.read_bytes() == b'SECRETO\n'
    assert stat.S_IMODE(secreto.stat().st_mode) == 0o640


def test_h05_write_temp_nueva_no_toca_exterior_si_temporal_se_sustituye(tmp_path, monkeypatch):
    # La lógica nueva: el modo se fija por descriptor antes de cerrar y
    # el contenido se relee por descriptor. El gancho sustituye el
    # temporal por un enlace justo al fijar el modo: el `os.fchmod`
    # actúa sobre el descriptor del temporal original y el exterior no
    # cambia ni en contenido ni en metadatos; ningún `os.chmod` recibe
    # una ruta.
    root, _fuera, secreto, _backup, _target = _escenario(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    llamadas_chmod = []
    chmod_real = os.chmod
    fchmod_real = os.fchmod

    def atacante():
        for temp in root.glob('.mateo_tmp_*.tmp'):
            temp.unlink()
            temp.symlink_to(secreto)

    def fchmod_con_ataque(fd, mode):
        atacante()
        return fchmod_real(fd, mode)

    def registra_chmod(path, *args, **kwargs):
        llamadas_chmod.append(path)
        return chmod_real(path, *args, **kwargs)

    monkeypatch.setattr(os, 'fchmod', fchmod_con_ataque)
    monkeypatch.setattr(os, 'chmod', registra_chmod)
    temp = pt._write_temp_win32(root, b'restaurado\n', 0o640)
    try:
        assert _times(secreto) == antes
        assert secreto.read_bytes() == b'SECRETO\n'
        assert not llamadas_chmod, f'os.chmod recibió una ruta: {llamadas_chmod!r}'
        assert temp.is_symlink()
    finally:
        temp.unlink()


def test_h05_write_temp_nueva_modo_y_contenido(tmp_path, monkeypatch):
    # Caso normal: el temporal lleva el modo pedido y el contenido
    # exacto, sin ningún `os.chmod` por ruta.
    root, _fuera, _secreto, _backup, _target = _escenario(tmp_path)
    llamadas_chmod = []
    chmod_real = os.chmod

    def registra_chmod(path, *args, **kwargs):
        llamadas_chmod.append(path)
        return chmod_real(path, *args, **kwargs)

    monkeypatch.setattr(os, 'chmod', registra_chmod)
    temp = pt._write_temp_win32(root, b'restaurado\n', 0o640)
    try:
        assert temp.read_bytes() == b'restaurado\n'
        assert stat.S_IMODE(temp.stat().st_mode) == 0o640
    finally:
        temp.unlink()
    assert not llamadas_chmod


def test_h05_restauracion_win32_sin_chmod_ni_utime_por_ruta(tmp_path, monkeypatch):
    # El camino completo de restauración en Windows no hace ningún
    # `os.chmod` ni ningún `os.utime` por ruta: el modo va en la
    # creación del temporal (+ `os.fchmod`) y los tiempos van por
    # identificador (SetFileTime simulado, por descriptor).
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    os.chmod(backup, 0o640)
    llamadas_chmod = []
    llamadas_utime = []
    chmod_real = os.chmod
    utime_real = os.utime

    def registra_chmod(path, *args, **kwargs):
        llamadas_chmod.append(path)
        return chmod_real(path, *args, **kwargs)

    def registra_utime(path_o_fd, *args, **kwargs):
        llamadas_utime.append(path_o_fd)
        return utime_real(path_o_fd, *args, **kwargs)

    monkeypatch.setattr(os, 'chmod', registra_chmod)
    monkeypatch.setattr(os, 'utime', registra_utime)
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert target.read_bytes() == b'restaurado\n'
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert not llamadas_chmod, f'os.chmod recibió una ruta: {llamadas_chmod!r}'
    assert llamadas_utime, 'se esperaba al menos el SetFileTime por descriptor'
    assert all(isinstance(p, int) for p in llamadas_utime), (
        f'os.utime recibió una ruta: {llamadas_utime!r}')


def test_h05_snapshot_posix_conserva_fechas(tmp_path, monkeypatch):
    # La rama POSIX de `_restore_snapshot_file` fija los tiempos POR
    # DESCRIPTOR sobre el temporal, antes del renombrado (1.6.13,
    # H-05): el snapshot devuelve el contenido y las marcas originales.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    (root / 'sub').mkdir(parents=True)
    original = root / 'sub' / 'a.py'
    original.write_text('original a\n', encoding='utf-8')
    os.utime(original, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    apply_changes(root, [{'path': 'sub/a.py', 'content': 'nuevo a\n'}])
    assert (root / 'sub' / 'a.py').read_text(encoding='utf-8') == 'nuevo a\n'
    # (1.6.14, H-07) El atime que debe devolver el snapshot es el del
    # RESPALDO al momento de hacerlo, no el del fixture: la fase de plan
    # de `apply_changes` LEE el original para comparar (eso avanza su
    # atime bajo strictatime — física del kernel, no un defecto de la
    # producción: H-07 preserva el VALOR del atime, no puede evitar que
    # el atime del origen avance al leerlo) y el respaldo preserva ese
    # valor. Se observa el respaldo solo por stat, sin leerlo.
    backup = tmp_path / 'data' / 'snapshots' / list_snapshots()[0]['id'] / 'sub' / 'a.py'
    atime_respaldo, mtime_respaldo = backup.stat().st_atime_ns, backup.stat().st_mtime_ns
    assert mtime_respaldo == MTIME_RESPALDO
    _, restaurados = restore_snapshot(list_snapshots()[0]['id'])
    assert restaurados == ['sub/a.py']
    # Marcas por stat ANTES de leer el contenido.
    assert (root / 'sub' / 'a.py').stat().st_mtime_ns == MTIME_RESPALDO
    assert (root / 'sub' / 'a.py').stat().st_atime_ns == atime_respaldo
    assert (root / 'sub' / 'a.py').read_text(encoding='utf-8') == 'original a\n'
