"""H-03 (1.6.11, P2) — TOCTOU en la restauración de archivos en Windows.

`_restore_file_secure()` comprobaba que el destino no fuera un enlace y
luego lo abría con `os.open(..., _O_NOFOLLOW)`. En Windows `_O_NOFOLLOW`
vale 0, así que `os.open` seguía el enlace y el reintento ELOOP nunca se
disparaba: un proceso local que sustituyera el destino por un enlace
entre la comprobación y la apertura desviaba la restauración fuera del
proyecto. El propio código lo reconocía en la cabecera de la cadena de
padres. Es especialmente grave porque esta función participa en el
rollback automático de Developer (`_rollback_applied`).

El arreglo (rama Windows de `_restore_file_secure`, vía
`_restore_file_secure_win32`) no vuelve a comprobar la ruta antes de
abrirla: en 1.6.11 abría con CreateFileW + GENERIC_WRITE +
CREATE_ALWAYS + FILE_FLAG_OPEN_REPARSE_POINT, fijaba la cadena de
padres con el pin de 1.6.8, verificaba EL OBJETO ABIERTO
(GetFileInformationByHandle: ni reparse point ni directorio;
GetFinalPathNameByHandleW: ruta final dentro de la raíz) y escribía
anclado a ese identificador (WriteFile + FlushFileBuffers). Si el
objeto abierto era un enlace, se quitaba el enlace y se reintentaba
una sola vez; si persistía, se rechazaba sin escribir. En 1.6.12
(H-03A/H-03B) el CREATE_ALWAYS se eliminó: la apertura es OPEN_EXISTING
sin truncar, la verificación es la misma, el truncado es SetEndOfFile
sobre el identificador ya validado, la creación es CREATE_NEW, la raíz
misma se fija con su propio identificador y los tiempos se ponen con
SetFileTime por identificador (nada de `os.utime` por ruta). En 1.6.13
(H-04) el truncado también se eliminó: verificado el destino, el
contenido va a un temporal y se sustituye atómicamente (nada de
SetEndOfFile ni de WriteFile en el camino de restauración), y un
destino con más de un enlace (hardlink) se rechaza antes de
sustituirlo. Los
ganchos de carrera pasaron de `on_open_write` a `on_open_existing` /
`on_open_create_new`; la lógica vieja de abajo sigue demostrando la
vulnerabilidad original. La rama POSIX queda intacta y se prueba aparte.

Estos tests demuestran las dos cosas con `_FakeWin32` (mismo enfoque
que 1.6.9/1.6.10): (a) la lógica vieja, con `_O_NOFOLLOW == 0` (su
valor en Windows), escribe fuera del proyecto cuando el destino se
sustituye por un enlace entre la comprobación y la apertura; (b) la
lógica nueva, ante la misma sustitución, no sigue el enlace y no
escribe fuera. La rama POSIX queda intacta y se prueba aparte.
"""
import errno
import os
import stat
from pathlib import Path

import pytest

from core import project_tools as pt
from core.project_tools import _FakeWin32


# --------------------------------------- lógica vieja (pre-1.6.11, H-03)
def _restore_legacy_check_then_open(backup, target, on_check=None):
    """Copia fiel de la lógica de `_restore_file_secure` anterior a 1.6.11,
    con `_O_NOFOLLOW` forzado a 0 (su valor en Windows) y un gancho
    `on_check` en el punto exacto entre la comprobación y la apertura.
    SOLO PARA DEMOSTRAR LA VULNERABILIDAD: no usar en producción."""
    backup = Path(backup)
    target = Path(target)
    data = backup.read_bytes()
    info = os.stat(backup)
    if os.path.islink(target):
        os.unlink(target)
    if on_check is not None:
        on_check()
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | 0, 0o666)
    except OSError as exc:
        if exc.errno == errno.ELOOP and os.path.islink(target):
            os.unlink(target)
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | 0, 0o666)
        else:
            raise
    with os.fdopen(fd, 'wb') as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(target, stat.S_IMODE(info.st_mode))
    os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))


def _escenario(tmp_path):
    """Proyecto con un archivo, su respaldo y un archivo fuera de él."""
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    secreto = fuera / 'secreto.txt'
    secreto.write_bytes(b'SECRETO\n')
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'restaurado\n')
    target = root / 'main.py'
    target.write_bytes(b'viejo\n')
    return root, fuera, secreto, backup, target


# ------------------------------------------------- (a) la lógica vieja
def test_logica_vieja_escribe_fuera_si_el_destino_se_sustituye_por_enlace(tmp_path):
    # La demostración del hallazgo: con _O_NOFOLLOW == 0 (Windows), el
    # os.open() tras la comprobación SIGUE el enlace y la restauración
    # escribe el contenido del respaldo FUERA del proyecto.
    _root, _fuera, secreto, backup, target = _escenario(tmp_path)

    def atacante():
        target.unlink()
        target.symlink_to(secreto)

    _restore_legacy_check_then_open(backup, target, on_check=atacante)
    assert secreto.read_bytes() == b'restaurado\n'
    assert target.is_symlink()


# ------------------------------------------------- (b) la lógica nueva
def test_logica_nueva_no_sigue_enlace_sustituido_en_la_apertura(tmp_path):
    # El mismo ataque contra la lógica nueva: el gancho sustituye el
    # destino por un enlace justo cuando `open_existing()` va a abrirlo.
    # La apertura con OPEN_REPARSE_POINT rechaza el enlace (ELOOP en el
    # simulador; en Windows real lo abriría y se detectaría por
    # atributos), se quita el enlace y el reintento crea un archivo
    # regular DENTRO del proyecto.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    ya = []

    def atacante():
        if ya:
            return
        ya.append(True)
        target.unlink()
        target.symlink_to(secreto)

    fake = _FakeWin32(on_open_existing=atacante)
    pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert secreto.read_bytes() == b'SECRETO\n'
    assert not target.is_symlink()
    assert target.read_bytes() == b'restaurado\n'
    assert fake.last_share == pt._WIN32_FILE_SHARE_READ


def test_logica_nueva_quita_enlace_existente_y_restaura_dentro(tmp_path):
    # Sin carrera: el destino YA es un enlace cuando empieza la
    # restauración. Se quita el enlace y se restaura dentro.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    target.unlink()
    target.symlink_to(secreto)
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert secreto.read_bytes() == b'SECRETO\n'
    assert not target.is_symlink()
    assert target.read_bytes() == b'restaurado\n'


def test_logica_nueva_rechaza_enlace_persistente_sin_escribir_fuera(tmp_path):
    # Atacante persistente: sustituye el destino por un enlace en CADA
    # apertura. El reintento también abre un enlace y la restauración se
    # rechaza sin escribir nada fuera (ni dentro: el archivo queda como
    # estaba para restaurar a mano desde el snapshot).
    root, _fuera, secreto, backup, target = _escenario(tmp_path)

    def atacante():
        if target.is_symlink():
            return
        target.unlink(missing_ok=True)
        target.symlink_to(secreto)

    fake = _FakeWin32(on_open_existing=atacante)
    with pytest.raises(OSError, match='enlace'):
        pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert secreto.read_bytes() == b'SECRETO\n'
    assert target.is_symlink()


def test_logica_nueva_rechaza_padre_sustituido_por_enlace(tmp_path):
    # El padre se sustituye por un enlace a fuera ANTES de la
    # restauración: el pin de la cadena lo detecta al abrirlo y no se
    # escribe nada en ningún sitio.
    root = tmp_path / 'proyecto'
    (root / 'sub').mkdir(parents=True)
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    secreto = fuera / 'secreto.txt'
    secreto.write_bytes(b'SECRETO\n')
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'restaurado\n')
    target = root / 'sub' / 'main.py'
    target.write_bytes(b'viejo\n')
    (root / 'sub' / 'main.py').unlink()
    (root / 'sub').rmdir()
    (root / 'sub').symlink_to(fuera, target_is_directory=True)
    with pytest.raises(OSError, match='reparse point'):
        pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert secreto.read_bytes() == b'SECRETO\n'
    assert list(fuera.iterdir()) == [secreto]


def test_restauracion_win32_normal_conserva_contenido_y_fechas(tmp_path):
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    os.utime(backup, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert target.read_bytes() == b'restaurado\n'
    assert target.stat().st_mtime_ns == backup.stat().st_mtime_ns


def test_restauracion_win32_crea_el_archivo_si_no_existe(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'restaurado\n')
    target = root / 'nuevo.py'
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert target.read_bytes() == b'restaurado\n'
    assert not target.is_symlink()


def test_restauracion_win32_sin_raiz_sigue_rechazando_el_enlace(tmp_path):
    # Sin `root` no hay pin ni comprobación de ruta final, pero el
    # enlace del componente final se sigue rechazando por el objeto
    # abierto.
    _root, _fuera, secreto, backup, target = _escenario(tmp_path)
    target.unlink()
    target.symlink_to(secreto)
    pt._restore_file_secure(backup, target, _win32=_FakeWin32())
    assert secreto.read_bytes() == b'SECRETO\n'
    assert target.read_bytes() == b'restaurado\n'


def test_restauracion_win32_fallo_de_apertura_no_escribe(tmp_path):
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    fake = _FakeWin32(fail={'create_existing'})
    with pytest.raises(OSError):
        pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert target.read_bytes() == b'viejo\n'


def test_restauracion_win32_fallo_de_verificacion_lanza(tmp_path):
    # (1.6.13, H-04) Antes este test inyectaba un fallo en WriteFile
    # ('write'); desde 1.6.13 la restauración ya no escribe con
    # WriteFile sobre el destino (el contenido va a un temporal y se
    # sustituye atómicamente), así que el fallo se inyecta en la
    # verificación del objeto abierto (GetFinalPathNameByHandleW): la
    # restauración lanza OSError sin escribir fuera del proyecto.
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    fake = _FakeWin32(fail={'final_path'})
    with pytest.raises(OSError):
        pt._restore_file_secure(backup, target, root=root, _win32=fake)


# --------------------------------------- el rollback propaga el backend
def test_rollback_applied_propaga_win32_a_la_restauracion(tmp_path):
    # El camino real del hallazgo: `_rollback_applied` (rollback
    # automático de Developer) restaura con el backend Win32 inyectado,
    # así que el mismo ataque en mitad del rollback no escribe fuera.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    snapshot = tmp_path / 'snapshot'
    snapshot.mkdir()
    (snapshot / 'main.py').write_bytes(b'restaurado\n')
    ya = []

    def atacante():
        if ya:
            return
        ya.append(True)
        target.unlink()
        target.symlink_to(secreto)

    fake = _FakeWin32(on_open_existing=atacante)
    pt._rollback_applied(snapshot, [('main.py', target, True)],
                         root=root, _win32=fake)
    assert secreto.read_bytes() == b'SECRETO\n'
    assert not target.is_symlink()
    assert target.read_bytes() == b'restaurado\n'


# --------------------------------------------- la rama POSIX queda intacta
def test_restauracion_posix_sigue_quitando_el_enlace_y_restaurando(tmp_path):
    # Sin `_win32` (POSIX): el comportamiento anterior no cambia —el
    # enlace se quita y se restaura dentro, con O_NOFOLLOW + ELOOP.
    _root, _fuera, secreto, backup, target = _escenario(tmp_path)
    target.unlink()
    target.symlink_to(secreto)
    pt._restore_file_secure(backup, target)
    assert secreto.read_bytes() == b'SECRETO\n'
    assert not target.is_symlink()
    assert target.read_bytes() == b'restaurado\n'


def test_restauracion_posix_crea_el_archivo_si_no_existe(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'restaurado\n')
    target = root / 'nuevo.py'
    pt._restore_file_secure(backup, target)
    assert target.read_bytes() == b'restaurado\n'
