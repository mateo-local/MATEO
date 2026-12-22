"""H-06 + H-07 + H-08 + H-03A identidad + residual (1.6.14) — hardlinks en
el snapshot, preservación del atime, copia compatible con Windows,
identidad de la raíz y borrado por identificador.

H-06 (ALTO): `_restore_snapshot_file` no comprobaba hardlinks: la rama
Win32 hacía `temp.replace(target)` y luego `open_existing` +
`get_file_info` (reparse point, directorio y ruta final, pero NUNCA
`number_of_links`) y `set_file_time`; la rama POSIX hacía
`_create_temp_anchored` + `_rename_anchored` sin ningún lstat previo
del destino. Demostrado en vivo en la re-auditoría de 1.6.13:
intercambiando el destino por un hardlink al exterior entre
`replace()` y la apertura, SetFileTime ya había corrido sobre el
hardlink (el mtime del secreto exterior cambió). El arreglo (1.6.14):
Win32 — comprobación de enlaces tras `open_existing` + `get_file_info`
(espejo de `_restore_file_secure_win32`) y comprobación previa al
`replace()` si el destino existe; POSIX — `os.lstat` del destino antes
de crear el temporal (regular con st_nlink != 1 → OSError; symlink se
permite sustituir; no regular → OSError). Matiz: en POSIX el rename no
escribe a través de un hardlink y no hay operación de metadatos tras el
reemplazo, así que el arreglo POSIX es coherencia/defensa, no un agujero
de escritura demostrable.

H-07 (MEDIO): preservación incorrecta del atime — orden leer-primero,
stat-después en 4 sitios (`_copy_file_secure`, `_restore_file_secure`
Win32 y POSIX, `_restore_snapshot_file`). Demostrado en vivo:
`_copy_file_secure` dejaba atime = hora de la lectura interna. El
arreglo (1.6.14): los lectores seguros devuelven la meta pre-lectura
(`_read_bytes_secure_con_meta`: en POSIX el `os.fstat` previo a leer;
en Win32 el `get_file_info` previo, que ahora expone
`last_access_time` — Real: ftLastAccessTime; Fake: st_atime_ns — y
devuelve las marcas en ns en AMBOS backends); el contenido se verifica
releyendo por el propio descriptor ANTES de fijar modo y tiempos; en
las ramas Win32 la relectura final de verificación corre ANTES de
SetFileTime (antes corría después y pisaba el atime); en las ramas
POSIX ya no se relee el destino tras el renombrado (el contenido ya se
verificó por descriptor en el temporal); y el paso 1 de
`apply_changes` ya no re-lee el respaldo para verificarlo (esa lectura
mutaba el atime del respaldo en disco). Aclaración: H-07 preserva el
VALOR del atime; no puede evitar que el atime del archivo ORIGEN
avance al leerlo bajo strictatime (física del kernel). Por eso el test
de snapshot end-to-end observa el atime DEL RESPALDO (stat, sin
leerlo): la fase de plan de `apply_changes` lee el original para
comparar y su atime avanza antes del respaldo.

H-08 (ALTO, funcional): `_copy_file_secure` no tenía parámetro `_win32`
ni rama por sistema, y llamaba sin guarda a `os.fchmod` y
`os.utime(fd)`: en Windows real daría AttributeError tras crear el
destino y `apply_changes()` fallaría en el paso de respaldo para
cualquier archivo modificado. El arreglo (1.6.14): `_win32=None`
(resuelve `_RealWin32` si `os.name == 'nt'`, mismo patrón que
`_restore_file_secure`; `apply_changes` pasa su backend cuando lo
tiene) y rama Windows con solo primitivas existentes (modo en la
creación, escritura + fsync + verificación por descriptor, reapertura
con verificación del objeto + `set_file_time`; si `set_file_time`
falla, el destino verificado se borra por identificador).

H-03A identidad (reserva): `_pin_project_root_win32` ya llamaba a
`get_file_info` sobre el identificador fijado pero descartaba la
identidad. El arreglo (1.6.14): captura de la identidad de la raíz
ANTES del pin (apertura propia + `get_file_info` → volumen + índice,
se cierra enseguida) y comparación con la del identificador fijado
(`_check_pinned_root_identity_matches`). Se MANTIENE la comparación de
cadenas: cada una caza un ataque distinto — la de cadenas, el
intercambio de ruta; la de identidad, el directorio borrado y recreado
en la misma ruta entre la resolución y el pin. Limitación documentada:
reutilización teórica del índice tras borrar+recrear; combinada con la
comparación de cadenas es despreciable. POSIX: `(st_dev, st_ino)` del
fd raíz de `_open_parent_chain_fd` contra `os.stat(root)` previo.

Residual — borrado del archivo final durante el rollback: REAL pero
acotado. `_rollback_applied` borraba los creados con `unlink()` por
ruta y `_delete_snapshot_created` (Win32) igual. El arreglo (1.6.14):
POSIX — `_rollback_applied` reutiliza `_delete_snapshot_created`
(padre anclado por `dir_fd`); Windows — nueva primitiva de backend
`delete_by_handle` (abrir con acceso DELETE +
SetFileInformationByHandle(FileDispositionInfo)) en `_RealWin32` y
modelada en `_FakeWin32`, usada en la rama Win32 de
`_delete_snapshot_created` (que además fija la raíz con el pin).
Queda la ventana lstat→unlink sobre el nombre final en POSIX: `unlink`
nunca sigue enlaces — el peor caso exige un atacante con escritura en
el directorio durante esa ventana y solo consigue borrar OTRO archivo
dentro del mismo directorio.

Honestidad sobre el simulador: `_FakeWin32` corre sobre el filesystem
POSIX de esta VM y NO modela el bloqueo por compartición de Windows
(que un directorio o archivo fijado no se pueda renombrar ni borrar
mientras su identificador siga abierto). Lo que prueban estos tests es
el cableado y la lógica de rechazo; el bloqueo real solo está
verificado por código, no en un Windows real. Igual que en
1.6.11/1.6.12/1.6.13. Además, en POSIX el simulador no puede borrar
por descriptor: `delete_by_handle` re-verifica que el nombre siga
apuntando al MISMO objeto (st_dev, st_ino) y solo entonces hace unlink
por ruta; si cambió, falla en cerrado. En Windows real el borrado
caería sobre el objeto fijado aunque la ruta ya apunte a otro archivo.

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
    apply_changes,
    list_snapshots,
    restore_snapshot,
)

# Marcas FRESCAS: recientes y con atime > mtime (ver docstring).
_AHORA_NS = time.time_ns()
ATIME_RESPALDO = _AHORA_NS
MTIME_RESPALDO = _AHORA_NS - 10_000_000_000
ATIME_SECRETO = _AHORA_NS - 20_000_000_000
MTIME_SECRETO = _AHORA_NS - 30_000_000_000
ATIME_DESTINO = _AHORA_NS - 40_000_000_000
MTIME_DESTINO = _AHORA_NS - 50_000_000_000


def _times(path):
    """(atime_ns, mtime_ns) por stat, SIN leer el archivo: lo que un
    ataque no debe cambiar, observado sin perturbarlo (ver docstring)."""
    st = os.stat(path)
    return st.st_atime_ns, st.st_mtime_ns


def _escenario(tmp_path):
    """Proyecto con un archivo, su respaldo y un archivo fuera de él,
    con marcas de tiempo frescas para detectar cambios de metadatos."""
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


# ------------------------------------------------- H-07: get_file_info
def test_h07_get_file_info_devuelve_last_access_time(tmp_path):
    # `get_file_info` expone `last_access_time` (1.6.14, H-07): en ns
    # en ambos backends, como `last_write_time` ya era. Es lo que
    # permite al lector seguro devolver la meta pre-lectura.
    root, _fuera, _secreto, _backup, target = _escenario(tmp_path)
    fake = _FakeWin32()
    handle = fake.open(str(target), open_reparse_point=True)
    try:
        info = fake.get_file_info(handle)
        assert info['last_access_time'] == target.stat().st_atime_ns
        assert info['last_write_time'] == target.stat().st_mtime_ns
    finally:
        fake.close(handle)


# ------------------------------------------------- H-06: snapshot Win32
def test_h06_snapshot_win32_hardlink_entre_replace_y_apertura_no_toca_exterior(tmp_path):
    # La demostración del hallazgo H-06: el gancho intercambia el
    # destino por un hardlink al exterior ENTRE el `replace()` y la
    # apertura de SetFileTime (el gancho solo actúa cuando el contenido
    # ya es el restaurado, es decir, después del reemplazo). Sin la
    # comprobación de enlaces tras la apertura, SetFileTime habría
    # corrido sobre el hardlink y cambiado el mtime del secreto
    # exterior. Con ella, la restauración falla en cerrado y el
    # exterior no cambia ni en contenido ni en metadatos.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    antes = _times(secreto)

    def atacante():
        # Solo después del reemplazo: el contenido ya es el restaurado.
        if target.read_bytes() != b'restaurado\n':
            return
        target.unlink()
        os.link(secreto, target)

    fake = _FakeWin32(on_open_existing=atacante)
    with pytest.raises(OSError, match='hardlink'):
        pt._restore_snapshot_file(backup, root, Path('main.py'), target, True, fake)
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'
    assert os.stat(target).st_ino == os.stat(secreto).st_ino
    assert os.stat(target).st_nlink == 2
    assert fake._handles == {}


def test_h06_snapshot_win32_hardlink_previo_al_replace_se_rechaza(tmp_path):
    # La comprobación PREVIA al reemplazo: si el destino YA es un
    # hardlink al exterior cuando empieza la restauración, se rechaza
    # sin sustituirlo (defensa en profundidad: el `replace()` no
    # escribiría a través de él, pero no se restaura sobre un nombre
    # compartido). El exterior no cambia ni en contenido ni en
    # metadatos.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    antes = _times(secreto)
    target.unlink()
    os.link(secreto, target)
    with pytest.raises(OSError, match='hardlink'):
        pt._restore_snapshot_file(backup, root, Path('main.py'), target, True,
                                  _FakeWin32())
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'
    assert os.stat(target).st_ino == os.stat(secreto).st_ino
    assert os.stat(target).st_nlink == 2


# ------------------------------------------------- H-06: snapshot POSIX
def test_h06_snapshot_posix_hardlink_previo_se_rechaza(tmp_path):
    # Lo mismo en la rama POSIX: el destino preexistente es un hardlink
    # al exterior y el lstat previo lo rechaza antes de crear el
    # temporal. El exterior no cambia ni en contenido ni en metadatos.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    antes = _times(secreto)
    target.unlink()
    os.link(secreto, target)
    with pytest.raises(OSError, match='hardlink'):
        pt._restore_snapshot_file(backup, root, Path('main.py'), target, False, None)
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'
    assert os.stat(target).st_ino == os.stat(secreto).st_ino
    assert os.stat(target).st_nlink == 2


def test_h06_snapshot_posix_enlace_se_sustituye_sin_tocar_exterior(tmp_path):
    # Un enlace simbólico en el destino NO se rechaza: el renombrado lo
    # sustituye A ÉL y el exterior queda intacto (misma política que
    # `_restore_file_secure`, 1.6.13 H-04).
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    antes = _times(secreto)
    target.unlink()
    target.symlink_to(secreto)
    pt._restore_snapshot_file(backup, root, Path('main.py'), target, False, None)
    assert not target.is_symlink()
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'


# --------------------------------------- H-06: controles positivos
def test_h06_snapshot_win32_sin_ataque_restaura_bien(tmp_path):
    # Control positivo: sin ataque, la restauración del snapshot en la
    # rama Windows funciona y conserva contenido, modo y marcas.
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    os.chmod(backup, 0o640)
    fake = _FakeWin32()
    pt._restore_snapshot_file(backup, root, Path('main.py'), target, True, fake)
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'
    assert fake._handles == {}


def test_h06_snapshot_posix_sin_ataque_restaura_bien(tmp_path):
    # Control positivo: sin ataque, la restauración del snapshot en la
    # rama POSIX funciona y conserva contenido, modo y marcas.
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    os.chmod(backup, 0o640)
    pt._restore_snapshot_file(backup, root, Path('main.py'), target, False, None)
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'


# ------------------------------------------------- H-07: copia
def test_h07_copia_posix_conserva_atime(tmp_path):
    # La copia conserva el atime del origen: la meta se captura ANTES
    # de leer y el contenido se verifica por descriptor ANTES de fijar
    # modo y tiempos. Sin el arreglo, el atime de la copia era la hora
    # de la lectura interna.
    root, _fuera, _secreto, backup, _target = _escenario(tmp_path)
    origen = root / 'origen.txt'
    origen.write_bytes(b'restaurado\n')
    os.utime(origen, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    os.chmod(origen, 0o640)
    dst = root / 'copia.txt'
    pt._copy_file_secure(origen, dst, root)
    assert stat.S_IMODE(dst.stat().st_mode) == 0o640
    assert dst.stat().st_mtime_ns == MTIME_RESPALDO
    assert dst.stat().st_atime_ns == ATIME_RESPALDO
    assert dst.read_bytes() == b'restaurado\n'


def test_h07_copia_win32_conserva_atime(tmp_path):
    # Lo mismo en la rama Windows (simulada): la copia conserva modo y
    # marcas del origen, con los tiempos fijados por identificador
    # DESPUÉS de verificar el contenido.
    root, _fuera, _secreto, backup, _target = _escenario(tmp_path)
    origen = root / 'origen.txt'
    origen.write_bytes(b'restaurado\n')
    os.utime(origen, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    os.chmod(origen, 0o640)
    dst = root / 'copia.txt'
    pt._copy_file_secure(origen, dst, root, _win32=_FakeWin32())
    assert stat.S_IMODE(dst.stat().st_mode) == 0o640
    assert dst.stat().st_mtime_ns == MTIME_RESPALDO
    assert dst.stat().st_atime_ns == ATIME_RESPALDO
    assert dst.read_bytes() == b'restaurado\n'


# ------------------------------------------------- H-07: rollback
def test_h07_rollback_posix_conserva_atime(tmp_path):
    # El rollback POSIX (`_restore_file_secure`, rama POSIX) devuelve
    # el contenido y las marcas del respaldo, incluido el atime.
    _root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    pt._restore_file_secure(backup, target)
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'


def test_h07_rollback_win32_conserva_atime(tmp_path):
    # El rollback Windows (`_restore_file_secure`, rama Win32) devuelve
    # el contenido y las marcas del respaldo, incluido el atime: la
    # verificación de contenido corre ANTES de SetFileTime, así que la
    # relectura ya no pisa el atime que se acaba de fijar.
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'


# ------------------------------------------------- H-07: snapshot
def test_h07_snapshot_posix_conserva_atime(tmp_path):
    # La restauración del snapshot en POSIX conserva el atime del
    # respaldo: la meta se captura antes de leer y ya no se relee el
    # destino tras el renombrado.
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    pt._restore_snapshot_file(backup, root, Path('main.py'), target, False, None)
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'


def test_h07_snapshot_win32_conserva_atime(tmp_path):
    # La restauración del snapshot en Windows conserva el atime del
    # respaldo: la meta se captura antes de leer y la verificación de
    # contenido corre ANTES de SetFileTime.
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    fake = _FakeWin32()
    pt._restore_snapshot_file(backup, root, Path('main.py'), target, True, fake)
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'
    assert fake._handles == {}


# ------------------------------------------------- H-08: copia Windows
def test_h08_copia_win32_no_usa_fchmod_ni_utime_por_ruta(tmp_path, monkeypatch):
    # La rama Windows de `_copy_file_secure` no toca `os.fchmod` (no
    # existe en Windows) ni `os.utime` por ruta: el modo va en la
    # creación y los tiempos van por identificador (SetFileTime).
    # MATIZ DEL TEST: `os.utime` se parchea para prohibir solo las
    # llamadas POR RUTA (str/PathLike) y delegar las llamadas por
    # descriptor (int). El simulador modela SetFileTime con
    # `os.utime(fd)` internamente, así que prohibir `os.utime` a secas
    # rompería el simulador, no la producción: lo que este test prueba
    # es que la rama nueva no llama a `os.fchmod` en absoluto ni a
    # `os.utime` con ninguna ruta — solo el `set_file_time` del
    # backend, por descriptor, fija los tiempos.
    root, _fuera, _secreto, backup, _target = _escenario(tmp_path)
    origen = root / 'origen.txt'
    origen.write_bytes(b'restaurado\n')
    os.utime(origen, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    os.chmod(origen, 0o640)
    dst = root / 'copia.txt'
    utime_real = os.utime

    def fchmod_prohibido(fd, mode):
        raise AssertionError(
            'os.fchmod no existe en Windows: la rama Win32 no debe llamarlo')

    def utime_solo_fd(path_o_fd, *args, **kwargs):
        if isinstance(path_o_fd, (str, os.PathLike)):
            raise AssertionError(
                f'os.utime por ruta no debe usarse en la rama Win32: {path_o_fd!r}')
        return utime_real(path_o_fd, *args, **kwargs)

    monkeypatch.setattr(os, 'fchmod', fchmod_prohibido)
    monkeypatch.setattr(os, 'utime', utime_solo_fd)
    datos = pt._copy_file_secure(origen, dst, root, _win32=_FakeWin32())
    assert datos == b'restaurado\n'
    assert stat.S_IMODE(dst.stat().st_mode) == 0o640
    assert dst.stat().st_mtime_ns == MTIME_RESPALDO
    assert dst.stat().st_atime_ns == ATIME_RESPALDO
    assert dst.read_bytes() == b'restaurado\n'


def test_h08_copia_win32_normal_conserva_modo_y_fechas(tmp_path):
    # Caso normal por la rama Windows: la copia conserva modo, mtime y
    # atime del origen.
    root, _fuera, _secreto, backup, _target = _escenario(tmp_path)
    origen = root / 'origen.txt'
    origen.write_bytes(b'restaurado\n')
    os.utime(origen, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    os.chmod(origen, 0o640)
    dst = root / 'copia.txt'
    pt._copy_file_secure(origen, dst, root, _win32=_FakeWin32())
    assert stat.S_IMODE(dst.stat().st_mode) == 0o640
    assert dst.stat().st_mtime_ns == MTIME_RESPALDO
    assert dst.stat().st_atime_ns == ATIME_RESPALDO
    assert dst.read_bytes() == b'restaurado\n'


class _FakeWin32Registrador(_FakeWin32):
    """Simulador que registra sobre qué rutas se fijaron tiempos con
    `set_file_time`: prueba el cableado del paso de respaldo."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.set_file_time_paths = []

    def set_file_time(self, handle, atime_ns, mtime_ns):
        self.set_file_time_paths.append(self._handles[handle]['path'])
        return super().set_file_time(handle, atime_ns, mtime_ns)


def test_h08_apply_changes_con_win32_ya_no_falla_en_el_respaldo(tmp_path, monkeypatch):
    # End-to-end: `apply_changes` con `_win32=fake` sobre un archivo
    # modificado ya no falla en el paso de respaldo (antes la copia
    # POSIX llamaba a `os.fchmod` sin guarda). El respaldo se hace por
    # la rama Windows — lo prueba que `set_file_time` se llamara sobre
    # la ruta del respaldo — y conserva contenido y mtime del original;
    # el round-trip con `restore_snapshot` devuelve el contenido.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    original = root / 'a.py'
    original.write_text('original a\n', encoding='utf-8')
    os.utime(original, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    fake = _FakeWin32Registrador()
    snapshot, written = apply_changes(root, [{'path': 'a.py', 'content': 'nuevo a\n'}],
                                      _win32=fake)
    assert written == ['a.py']
    assert any(str(p).startswith(str(snapshot))
               for p in fake.set_file_time_paths), (
        'el respaldo no pasó por set_file_time: el paso 1 no usó la rama Windows')
    backup = snapshot / 'a.py'
    assert backup.stat().st_mtime_ns == MTIME_RESPALDO
    assert backup.read_bytes() == b'original a\n'
    _, restaurados = restore_snapshot(list_snapshots()[0]['id'], _win32=fake)
    assert restaurados == ['a.py']
    assert (root / 'a.py').read_text(encoding='utf-8') == 'original a\n'
    assert fake._handles == {}


def test_h08_copia_win32_fallo_de_set_file_time_sin_destino_parcial(tmp_path):
    # Si `set_file_time` falla, la copia lanza OSError y NO deja un
    # destino parcial: el destino ya verificado se borra por
    # identificador antes de cerrar.
    root, _fuera, _secreto, backup, _target = _escenario(tmp_path)
    origen = root / 'origen.txt'
    origen.write_bytes(b'restaurado\n')
    os.utime(origen, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    dst = root / 'copia.txt'
    with pytest.raises(OSError):
        pt._copy_file_secure(origen, dst, root,
                             _win32=_FakeWin32(fail={'set_file_time'}))
    assert not os.path.lexists(dst)


# ------------------------------------------------- H-03A: identidad
def test_h03a_identidad_raiz_recreada_entre_captura_y_pin_rechaza(tmp_path):
    # El caso que la comparación de cadenas NO caza: la raíz se borra y
    # recrea EN LA MISMA RUTA entre la captura de identidad y el pin
    # (gancho `on_open`, que cuenta las aperturas de la raíz: la 1ª es
    # la captura, la 2ª es el pin). La ruta final coincide, pero la
    # identidad (volumen + índice) no, y la restauración se rechaza sin
    # escribir nada. El archivo original queda intacto en su sitio
    # (renombrado por el atacante) y la raíz nueva queda vacía.
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'restaurado\n')
    os.utime(backup, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    target = root / 'main.py'
    target.write_bytes(b'viejo\n')
    os.utime(target, ns=(ATIME_DESTINO, MTIME_DESTINO))
    antes_target = _times(target)
    root_real = tmp_path / 'proyecto_real'
    aperturas = []

    def atacante(path):
        if os.path.abspath(path) != os.path.abspath(str(root)):
            return
        aperturas.append(path)
        if len(aperturas) == 2:
            # Borrar + recrear en la misma ruta: mismo nombre, otro inodo.
            os.rename(root, root_real)
            root.mkdir()

    fake = _FakeWin32(on_open=atacante)
    with pytest.raises(OSError, match='identidad'):
        pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert aperturas and len(aperturas) == 2
    assert _times(root_real / 'main.py') == antes_target
    assert (root_real / 'main.py').read_bytes() == b'viejo\n'
    assert list(root.iterdir()) == []
    assert fake._handles == {}


def test_h03a_identidad_sin_intercambio_restaura_bien(tmp_path):
    # Control positivo: sin intercambio entre la captura y el pin, la
    # identidad coincide y la restauración funciona (la comprobación no
    # da falsos positivos cuando nada se sustituyó).
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'


def test_h03a_identidad_posix_raiz_recreada_se_rechaza(tmp_path, monkeypatch):
    # Análogo POSIX: la raíz se borra y recrea en la misma ruta entre
    # el stat previo y la apertura en `_open_parent_chain_fd`, y la
    # apertura se rechaza por identidad. El gancho parchea `os.stat`
    # para devolver la identidad de la raíz ORIGINAL aunque la ruta ya
    # apunte a la nueva (simula el stat previo al intercambio).
    root = tmp_path / 'proyecto'
    root.mkdir()
    sub = root / 'sub'
    sub.mkdir()
    (sub / 'a.py').write_text('x\n', encoding='utf-8')
    stat_original = os.stat(root)
    os.rename(root, tmp_path / 'proyecto_real')
    root.mkdir()
    stat_real = os.stat

    def stat_con_original(path, *args, **kwargs):
        if os.path.abspath(os.fspath(path)) == os.path.abspath(str(root)):
            return stat_original
        return stat_real(path, *args, **kwargs)

    monkeypatch.setattr(os, 'stat', stat_con_original)
    with pytest.raises(OSError, match='cambió entre la comprobación'):
        pt._open_parent_chain_fd(root, 'sub/a.py')
    assert (tmp_path / 'proyecto_real' / 'sub' / 'a.py').read_text(
        encoding='utf-8') == 'x\n'
    assert list(root.iterdir()) == []


# ------------------------------------------------- residual: rollback
def test_residual_posix_padre_enlazado_en_rollback_no_borra_fuera(tmp_path, monkeypatch):
    # El padre se convierte en enlace EN EL MOMENTO del rollback
    # (después de la verificación de la cadena, antes del borrado): el
    # borrado anclado del creado y la restauración del modificado se
    # niegan, el problema queda registrado (RuntimeError) y NADA fuera
    # del proyecto se borra ni se toca.
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    (sub / 'mod.py').write_text('modificado\n', encoding='utf-8')
    (sub / 'creado.py').write_text('creado\n', encoding='utf-8')
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    victima = fuera / 'victima.txt'
    victima.write_text('NO TOCAR\n', encoding='utf-8')
    os.utime(victima, ns=(ATIME_SECRETO, MTIME_SECRETO))
    antes_victima = _times(victima)
    snapshot = tmp_path / 'snapshot'
    snapshot.mkdir()
    (snapshot / 'sub').mkdir()
    (snapshot / 'sub' / 'mod.py').write_text('original\n', encoding='utf-8')
    applied = [('sub/mod.py', sub / 'mod.py', True),
               ('sub/creado.py', sub / 'creado.py', False)]
    original_verify = pt._verify_parent_chain
    ya = []

    def verificar_y_atacar(check_root, rel, _win32=None):
        original_verify(check_root, rel, _win32=_win32)
        if not ya:
            ya.append(True)
            os.rename(sub, root / 'sub_real')
            os.symlink(fuera, sub, target_is_directory=True)

    monkeypatch.setattr(pt, '_verify_parent_chain', verificar_y_atacar)
    with pytest.raises(RuntimeError, match='reversión'):
        pt._rollback_applied(snapshot, applied, root=root)
    assert _times(victima) == antes_victima
    assert victima.read_text(encoding='utf-8') == 'NO TOCAR\n'
    assert (root / 'sub_real' / 'mod.py').read_text(encoding='utf-8') == 'modificado\n'
    assert (root / 'sub_real' / 'creado.py').read_text(encoding='utf-8') == 'creado\n'


def test_residual_win32_intercambio_en_borrado_no_borra_otro_archivo(tmp_path):
    # El componente final se intercambia por OTRO archivo del proyecto
    # entre la comprobación y el borrado (gancho `on_delete`): con el
    # borrado por identificador, el archivo intercambiado SOBREVIVE —
    # en el simulador la operación falla en cerrado (OSError) porque el
    # nombre ya no apunta al objeto fijado; en Windows real el borrado
    # caería sobre el objeto fijado y tampoco tocaría el intercambiado.
    # El original también sobrevive (renombrado por el atacante).
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'nuevo.py'
    target.write_bytes(b'NUEVO\n')
    otro = root / 'otro.py'
    otro.write_bytes(b'OTRO\n')
    movido = root / 'movido.py'
    ya = []

    def atacante():
        if ya:
            return
        ya.append(True)
        os.rename(target, movido)
        os.rename(otro, target)

    fake = _FakeWin32(on_delete=atacante)
    with pytest.raises(OSError, match='cambió'):
        pt._delete_snapshot_created(root, 'nuevo.py', target, True, fake)
    assert target.read_bytes() == b'OTRO\n'
    assert movido.read_bytes() == b'NUEVO\n'
    assert fake._handles == {}


def test_residual_posix_enlace_final_se_borra_como_enlace(tmp_path):
    # Un enlace simbólico como componente final se borra COMO ENLACE
    # (rama POSIX): el destino exterior queda intacto.
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    secreto = fuera / 'secreto.txt'
    secreto.write_text('SECRETO\n', encoding='utf-8')
    os.utime(secreto, ns=(ATIME_SECRETO, MTIME_SECRETO))
    antes = _times(secreto)
    target = root / 'link.py'
    target.symlink_to(secreto)
    assert pt._delete_snapshot_created(root, 'link.py', target, False, None) is True
    assert not os.path.lexists(target)
    assert _times(secreto) == antes
    assert secreto.read_text(encoding='utf-8') == 'SECRETO\n'


def test_residual_win32_enlace_final_se_borra_como_enlace(tmp_path):
    # Lo mismo en la rama Windows (simulada): el enlace se borra como
    # enlace (borrado por identificador sobre el propio enlace) y el
    # destino exterior queda intacto.
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    secreto = fuera / 'secreto.txt'
    secreto.write_text('SECRETO\n', encoding='utf-8')
    os.utime(secreto, ns=(ATIME_SECRETO, MTIME_SECRETO))
    antes = _times(secreto)
    target = root / 'link.py'
    target.symlink_to(secreto)
    fake = _FakeWin32()
    assert pt._delete_snapshot_created(root, 'link.py', target, True, fake) is True
    assert not os.path.lexists(target)
    assert _times(secreto) == antes
    assert secreto.read_text(encoding='utf-8') == 'SECRETO\n'
    assert fake._handles == {}
