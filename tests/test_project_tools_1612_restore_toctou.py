"""H-03A + H-03B (1.6.12, P2) — TOCTOU en la restauración en Windows.

Lo que quedaba de 1.6.11 (confirmado por la re-auditoría de ChatGPT de
1.6.11): `_restore_file_secure_win32` abría el destino con
CREATE_ALWAYS ANTES de validar (truncaba/creaba el destino antes de
saber si pertenecía al proyecto), `_pin_parent_chain_win32` nunca
fijaba la raíz misma (con el destino directamente en la raíz no se
fijaba nada) y `_check_final_path_within_root` re-resolvía la raíz en
cada llamada (una raíz sustituida por un enlace pasaba la
comprobación), y las marcas de tiempo se ponían con `os.utime(target)`
POR RUTA después de cerrar el identificador (un intercambio del
archivo por un enlace entre el cierre y el utime cambiaba los
metadatos de un archivo exterior).

El arreglo (1.6.12): la apertura es OPEN_EXISTING sin truncar, la
verificación es sobre el objeto abierto (ni reparse point ni
directorio, ruta final dentro de la raíz FIJADA), el truncado es
SetEndOfFile sobre el identificador ya validado, la creación es
CREATE_NEW con reintento acotado (3 intentos), la raíz misma se fija
con su propio identificador (`_pin_project_root_win32`) y su ruta
final congelada en el pin es la que se usa para comprobar la
pertenencia (sin re-resolver), y los tiempos se fijan POR IDENTIFICADOR
con SetFileTime antes de cerrar (nada de `os.utime` por ruta). La rama
POSIX de `_restore_file_secure` fija modo y tiempos por descriptor
(`os.fchmod` + `os.utime(fd)`), y `_restore_snapshot_file` en Windows
también fija la raíz y pone los tiempos por identificador.

Estos tests demuestran las tres cosas con `_FakeWin32` (mismo enfoque
que 1.6.9/1.6.10/1.6.11): (a) la lógica vieja, con la réplica del
código anterior, escribe fuera y toca metadatos exteriores cuando el
destino se sustituye por un enlace, y la lógica nueva no; (b) la raíz
sustituida por un junction —antes o durante la restauración— no desvía
nada fuera del proyecto (ni truncado ni escritura ni metadatos); (c)
el `os.utime` por ruta ya no existe en el camino de restauración: un
intercambio del archivo entre el cierre y el ajuste de tiempos ya no
puede tocar los metadatos de un archivo exterior. Los ganchos nuevos
del simulador son `on_open_existing` y `on_open_create_new`; la
primitiva anterior (`open_for_write` / CREATE_ALWAYS, su gancho
`on_open_write` y su fallo 'create_write') se eliminó en 1.6.12.

Retoque de observación (1.6.14, H-07): las marcas de los fixtures son
FRESCAS (recientes, atime > mtime) y se observan solo por stat, antes
de cualquier lectura de ese archivo; el contenido se lee DESPUÉS de
aseverar las marcas. El ayudante `_meta()` (leer y luego comparar)
era automutante bajo strictatime —su propia lectura movía el atime
antes de comparar— y 14 tests fallaban en esta VM (/tmp se comporta
como strictatime); `_times()` lo sustituye. La producción tenía el
mismo defecto (leer y luego medir) y se corrigió en 1.6.14 (meta
pre-lectura, tiempos al final, verificación de contenido antes de
fijar tiempos). Cada test tocado lo documenta en su comentario.
"""
import errno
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


def _times(path):
    """(atime_ns, mtime_ns) por stat, SIN leer el archivo: lo que un
    ataque no debe cambiar, observado sin perturbarlo.

    (1.6.14, H-07) Sustituye a `_meta()`, que leía el contenido y
    luego comparaba las marcas: bajo strictatime esa lectura ya había
    movido el atime antes de comparar, así que la observación era
    automutante. Las marcas se observan solo por stat, antes de
    cualquier lectura de ese archivo; el contenido se lee DESPUÉS de
    aseverar las marcas (contra el literal que escribió el fixture)."""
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
    return root, fuera, secreto, backup, target


# --------------------------------------- lógica vieja (pre-1.6.12, H-03)
def _restore_legacy_check_then_open_con_utime(backup, target, on_check=None,
                                              on_before_utime=None):
    """Copia fiel de la lógica de `_restore_file_secure` anterior a
    1.6.12 (rama POSIX con `_O_NOFOLLOW` forzado a 0, su valor en
    Windows, + `os.utime` por ruta tras cerrar), con un gancho
    `on_check` entre la comprobación y la apertura y un gancho
    `on_before_utime` entre el cierre y el `os.utime`.
    SOLO PARA DEMOSTRAR LA VULNERABILIDAD: no usar en producción."""
    backup = Path(backup)
    target = Path(target)
    # (1.6.14, H-07) Stat ANTES de leer: la réplica vieja medía el
    # atime después de leer y se ponía a sí misma el atime de su
    # lectura, no el del respaldo.
    info = os.stat(backup)
    data = backup.read_bytes()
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
    if on_before_utime is not None:
        on_before_utime()
    os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))


# ------------------------------------------- (a) enlace en el componente
def test_logica_vieja_escribe_fuera_y_toca_metadatos_si_destino_se_sustituye(tmp_path):
    # La demostración del hallazgo H-03A: con _O_NOFOLLOW == 0
    # (Windows), el os.open() tras la comprobación SIGUE el enlace y
    # la restauración escribe el contenido del respaldo FUERA del
    # proyecto; y el `os.utime` por ruta cambia ADEMÁS los metadatos
    # del archivo exterior (H-03B). Contenido y mtime del secreto
    # quedan como los del respaldo.
    _root, _fuera, secreto, backup, target = _escenario(tmp_path)

    def atacante():
        target.unlink()
        target.symlink_to(secreto)

    _restore_legacy_check_then_open_con_utime(backup, target, on_check=atacante)
    # (1.6.14, H-07) Marcas por stat ANTES de leer el contenido.
    assert secreto.stat().st_mtime_ns == MTIME_RESPALDO
    assert secreto.stat().st_atime_ns == ATIME_RESPALDO
    assert secreto.read_bytes() == b'restaurado\n'


def test_logica_nueva_no_sigue_enlace_sustituido_en_la_apertura(tmp_path):
    # El mismo ataque contra la lógica nueva: el gancho sustituye el
    # destino por un enlace justo cuando `open_existing()` va a abrirlo.
    # La apertura rechaza el enlace (ELOOP en el simulador), se quita
    # el enlace y el reintento restaura DENTRO del proyecto. El archivo
    # exterior no cambia ni en contenido ni en metadatos, y el
    # truncado por identificador deja el contenido exacto del respaldo
    # (el viejo era más largo: sin truncado sobrarían bytes).
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    ya = []

    def atacante():
        if ya:
            return
        ya.append(True)
        target.unlink()
        target.symlink_to(secreto)

    fake = _FakeWin32(on_open_existing=atacante)
    pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'
    assert not target.is_symlink()
    # Marcas por stat ANTES de leer el contenido.
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'
    assert fake.last_share == pt._WIN32_FILE_SHARE_READ


def test_logica_nueva_no_sigue_enlace_sustituido_en_la_creacion(tmp_path):
    # Variante: el destino NO existe y el atacante lo sustituye por un
    # enlace justo cuando `open_create_new()` va a crearlo. CREATE_NEW
    # falla (ELOOP en el simulador, EEXIST en Windows real), el
    # reintento abre el enlace, lo quita y restaura dentro. El exterior
    # no cambia ni en contenido ni en metadatos.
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
    target = root / 'nuevo.py'
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    ya = []

    def atacante():
        if ya:
            return
        ya.append(True)
        target.symlink_to(secreto)

    fake = _FakeWin32(on_open_create_new=atacante)
    pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'
    assert not target.is_symlink()
    assert target.read_bytes() == b'restaurado\n'


def test_logica_nueva_rechaza_enlace_persistente_en_la_apertura(tmp_path):
    # Atacante persistente: sustituye el destino por un enlace en CADA
    # apertura. Los 3 intentos acotados abren un enlace y la
    # restauración se rechaza sin escribir nada fuera (ni dentro: el
    # archivo queda como estaba para restaurar a mano desde el
    # snapshot). El exterior no cambia ni en contenido ni en metadatos.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)

    def atacante():
        if target.is_symlink():
            return
        target.unlink(missing_ok=True)
        target.symlink_to(secreto)

    fake = _FakeWin32(on_open_existing=atacante)
    with pytest.raises(OSError, match='enlace'):
        pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'
    # El atacante re-enlazó el destino en el último intento y la
    # restauración se negó a tocarlo: queda como enlace a fuera, sin
    # que nadie escribiera a través de él (el contenido 'viejo' lo
    # borró el propio atacante al sustituirlo, no la restauración).
    assert target.is_symlink()
    assert os.readlink(target) == str(secreto)
    assert fake._handles == {}


# ------------------------------------------------- (b) la raíz sustituida
def test_pin_raiz_fija_la_raiz_y_rechaza_junction(tmp_path):
    # Prueba directa del pin nuevo: `_pin_project_root_win32` devuelve
    # el identificador abierto y la ruta final resuelta en el momento
    # del pin; sobre una raíz ya sustituida por un junction rechaza por
    # reparse point y no deja identificadores abiertos.
    root = tmp_path / 'proyecto'
    root.mkdir()
    fake = _FakeWin32()
    handle, final = pt._pin_project_root_win32(root, fake)
    assert final == os.path.realpath(root)
    assert len(fake._handles) == 1
    pt._close_win32_handles(fake, [handle])
    assert fake._handles == {}

    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'x.txt').write_text('x\n', encoding='utf-8')
    os.rename(root, tmp_path / 'proyecto_real')
    os.symlink(fuera, root, target_is_directory=True)
    fake2 = _FakeWin32()
    with pytest.raises(OSError, match='reparse point'):
        pt._pin_project_root_win32(root, fake2)
    assert fake2._handles == {}
    assert list(fuera.iterdir()) == [fuera / 'x.txt']


def test_raiz_ya_sustituida_por_junction_antes_de_restaurar(tmp_path):
    # La raíz YA es un junction a fuera cuando empieza la restauración.
    # Se rechaza antes de abrir nada y fuera no cambia en absoluto.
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
    os.rename(root, tmp_path / 'proyecto_real')
    os.symlink(fuera, root, target_is_directory=True)
    target = root / 'main.py'
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    with pytest.raises(OSError):
        pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'
    assert list(fuera.iterdir()) == [secreto]


def test_raiz_sustituida_por_junction_durante_la_restauracion(tmp_path):
    # El caso que 1.6.11 dejaba abierto: el destino está directamente
    # en la raíz (`parent_parts` vacío, nada fijado) y el atacante
    # sustituye la raíz por un junction DESPUÉS del pin y ANTES de la
    # apertura. La comprobación de pertenencia usa la ruta final de la
    # raíz FIJADA en el pin (no una re-resolución, que seguiría el
    # junction y pasaría), así que se rechaza: no se trunca nada, no se
    # escribe nada y no se dejan ni metadatos ni un archivo vacío fuera
    # (el CREATE_NEW que cayó fuera se borra al fallar la validación).
    # El archivo real, renombrado por el atacante, queda intacto.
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
    target.write_bytes(b'viejo\n')
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes_secreto = _times(secreto)
    antes_target = _times(target)
    root_real = tmp_path / 'proyecto_real'
    ya = []

    def atacante():
        if ya:
            return
        ya.append(True)
        os.rename(root, root_real)
        os.symlink(fuera, root, target_is_directory=True)

    fake = _FakeWin32(on_open_existing=atacante)
    with pytest.raises(OSError, match='fuera del proyecto'):
        pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert _times(secreto) == antes_secreto
    assert list(fuera.iterdir()) == [secreto]
    assert _times(root_real / 'main.py') == antes_target
    assert secreto.read_bytes() == b'SECRETO\n'
    assert (root_real / 'main.py').read_bytes() == b'viejo\n'
    assert fake._handles == {}


def test_raiz_sustituida_durante_la_restauracion_en_subdirectorio(tmp_path):
    # Misma sustitución de la raíz con el destino en un subdirectorio:
    # el pin de la raíz + el del padre ya no resuelven dentro, la
    # apertura falla (el padre ya no existe fuera) y no se escribe nada
    # fuera. El archivo real queda intacto.
    root = tmp_path / 'proyecto'
    (root / 'sub').mkdir(parents=True)
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    secreto = fuera / 'secreto.txt'
    secreto.write_bytes(b'SECRETO\n')
    os.utime(secreto, ns=(ATIME_SECRETO, MTIME_SECRETO))
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'restaurado\n')
    target = root / 'sub' / 'main.py'
    target.write_bytes(b'viejo\n')
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes_secreto = _times(secreto)
    antes_target = _times(target)
    root_real = tmp_path / 'proyecto_real'
    ya = []

    def atacante():
        if ya:
            return
        ya.append(True)
        os.rename(root, root_real)
        os.symlink(fuera, root, target_is_directory=True)

    fake = _FakeWin32(on_open_existing=atacante)
    with pytest.raises(OSError):
        pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert _times(secreto) == antes_secreto
    assert list(fuera.iterdir()) == [secreto]
    assert _times(root_real / 'sub' / 'main.py') == antes_target
    assert secreto.read_bytes() == b'SECRETO\n'
    assert (root_real / 'sub' / 'main.py').read_bytes() == b'viejo\n'
    assert fake._handles == {}


# ------------------------------------------- (c) la ventana del utime
def test_logica_vieja_utime_por_ruta_toca_metadatos_exteriores(tmp_path):
    # La demostración del hallazgo H-03B: la lógica vieja escribía bien
    # dentro, pero el `os.utime(target)` por ruta TRAS cerrar seguía
    # el enlace que el atacante puso entre medias y cambiaba el mtime
    # (y el atime) del archivo exterior, sin tocar su contenido. Daño
    # solo de metadatos, pero daño fuera del proyecto.
    _root, _fuera, secreto, backup, target = _escenario(tmp_path)

    def atacante():
        target.unlink()
        target.symlink_to(secreto)

    _restore_legacy_check_then_open_con_utime(backup, target,
                                              on_before_utime=atacante)
    # (1.6.14, H-07) Marcas por stat ANTES de leer el contenido.
    assert secreto.stat().st_mtime_ns == MTIME_RESPALDO
    assert secreto.stat().st_atime_ns == ATIME_RESPALDO
    assert secreto.read_bytes() == b'SECRETO\n'
    assert target.is_symlink()


def test_logica_nueva_nunca_hace_utime_por_ruta(tmp_path, monkeypatch):
    # Prueba directa de H-03B: durante una restauración normal, ningún
    # `os.utime` recibe la ruta del destino (ni ninguna ruta: el único
    # es el SetFileTime simulado, por descriptor). Las marcas del
    # respaldo quedan igualmente puestas por identificador.
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    llamadas = []
    utime_real = os.utime

    def registra(path_o_fd, *args, **kwargs):
        llamadas.append(path_o_fd)
        return utime_real(path_o_fd, *args, **kwargs)

    monkeypatch.setattr(os, 'utime', registra)
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert target.read_bytes() == b'restaurado\n'
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert llamadas, 'se esperaba al menos el SetFileTime por descriptor'
    assert all(isinstance(p, int) for p in llamadas), (
        f'os.utime recibió una ruta: {llamadas!r}')


def test_logica_nueva_intercambio_tras_el_cierre_no_toca_metadatos(tmp_path, monkeypatch):
    # El mismo intercambio que en el test de la lógica vieja, pero en el
    # punto equivalente del código nuevo: en la relectura de verificación
    # (simulado parcheando `_read_bytes_secure`). La lógica nueva no
    # tiene ningún `os.utime` por ruta que seguir el enlace: la
    # relectura rechaza el enlace y la restauración falla en cerrado,
    # sin tocar el exterior ni en contenido ni en metadatos.
    # (1.6.14, H-07) Desde 1.6.14 la verificación de contenido corre
    # ANTES de fijar los tiempos (antes corría después de SetFileTime y
    # la relectura pisaba el atime): el intercambio se detecta en la
    # verificación y SetFileTime ni se intenta. Observación por stat,
    # sin leer (ver `_times`).
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    antes = _times(secreto)
    original = pt._read_bytes_secure

    def envoltorio(path, root=None, _win32=None):
        if Path(path) == target:
            target.unlink()
            target.symlink_to(secreto)
        return original(path, root, _win32=_win32)

    monkeypatch.setattr(pt, '_read_bytes_secure', envoltorio)
    with pytest.raises(OSError, match='enlace'):
        pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'
    assert target.is_symlink()


# -------------------------------------------- (d) regresión de lo que ya
def test_restauracion_win32_normal_conserva_contenido_y_fechas(tmp_path):
    # Caso normal: el viejo era más largo que el respaldo (prueba que
    # el truncado por identificador funciona) y las marcas del respaldo
    # quedan puestas por identificador (atime > mtime para que la
    # relectura de verificación no lo actualice por relatime).
    # (1.6.14, H-07) Marcas por stat ANTES de leer el contenido: desde
    # 1.6.14 la verificación corre antes de fijar los tiempos, así que
    # la relectura ya no pisa el atime.
    root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert target.read_bytes() == b'restaurado\n'


def test_restauracion_win32_crea_si_no_existe_y_reintenta_si_otro_lo_crea(tmp_path):
    # Crear si no existe (CREATE_NEW) y la carrera de creación: otro
    # proceso crea el destino entre la apertura fallida y el CREATE_NEW
    # (EEXIST); el reintento acotado lo abre y lo restaura igualmente.
    root = tmp_path / 'proyecto'
    root.mkdir()
    backup = tmp_path / 'respaldo.txt'
    backup.write_bytes(b'restaurado\n')
    os.utime(backup, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    target = root / 'nuevo.py'
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert target.read_bytes() == b'restaurado\n'
    assert target.stat().st_mtime_ns == MTIME_RESPALDO

    target.unlink()
    ya = []

    def creador():
        if ya:
            return
        ya.append(True)
        target.write_bytes(b'de otro proceso\n')

    fake = _FakeWin32(on_open_create_new=creador)
    pt._restore_file_secure(backup, target, root=root, _win32=fake)
    assert target.read_bytes() == b'restaurado\n'
    assert target.stat().st_mtime_ns == MTIME_RESPALDO


def test_restauracion_win32_quita_enlace_existente_y_restaura_dentro(tmp_path):
    # Sin carrera: el destino YA es un enlace cuando empieza la
    # restauración. Se quita el enlace y se restaura dentro; el
    # exterior no cambia ni en contenido ni en metadatos.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    target.unlink()
    target.symlink_to(secreto)
    pt._restore_file_secure(backup, target, root=root, _win32=_FakeWin32())
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'
    assert not target.is_symlink()
    assert target.read_bytes() == b'restaurado\n'


def test_restauracion_win32_fallo_de_verificacion_o_de_tiempos_no_escribe_fuera(tmp_path):
    # Inyección de fallos en los primitivos del camino nuevo: si la
    # verificación del objeto abierto (GetFileInformationByHandle) o
    # SetFileTime fallan, la restauración lanza OSError sin escribir
    # fuera del proyecto (el exterior ni se toca). (1.6.13, H-04) Antes
    # este test inyectaba un fallo en SetEndOfFile ('truncate'); desde
    # 1.6.13 la restauración ya no trunca el destino in situ (temporal
    # + reemplazo atómico), así que ese primitivo ya no está en el
    # camino y el fallo se inyecta en la verificación del objeto.
    root, _fuera, secreto, backup, target = _escenario(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    with pytest.raises(OSError):
        pt._restore_file_secure(backup, target, root=root,
                                _win32=_FakeWin32(fail={'file_info'}))
    assert _times(secreto) == antes
    with pytest.raises(OSError):
        pt._restore_file_secure(backup, target, root=root,
                                _win32=_FakeWin32(fail={'set_file_time'}))
    assert _times(secreto) == antes
    # Contenido UNA sola vez al final: leerlo entre los dos casos
    # movería el atime y falsearía la segunda comparación.
    assert secreto.read_bytes() == b'SECRETO\n'


# ------------------------------------------------- conversión FILETIME
def test_win32_filetime_desde_ns():
    # Conversión ns (época Unix) -> FILETIME (100 ns desde 1601): el
    # desplazamiento es 11644473600 s y la granularidad 100 ns.
    assert pt._win32_filetime_from_ns(None) is None
    assert pt._win32_filetime_from_ns(0) is None
    assert pt._win32_filetime_from_ns(-5) is None
    ns = 1_700_000_000_000_000_000
    ft = pt._win32_filetime_from_ns(ns)
    assert ft == ns // 100 + 116444736000000000
    assert (ft - 116444736000000000) * 100 == ns
    with pytest.raises(OSError):
        pt._win32_filetime_from_ns(1 << 71)


# --------------------------------------- snapshot Win32 y rama POSIX
def test_restore_snapshot_win32_conserva_fechas_sin_utime_por_ruta(tmp_path, monkeypatch):
    # `_restore_snapshot_file` en Windows (1.6.12): fija también la
    # raíz y pone los tiempos por identificador. El snapshot devuelve
    # el contenido y el mtime originales, y ningún `os.utime` recibe
    # una ruta durante la restauración.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    (root / 'sub').mkdir(parents=True)
    original = root / 'sub' / 'a.py'
    original.write_text('original a\n', encoding='utf-8')
    os.utime(original, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    fake = _FakeWin32()
    apply_changes(root, [{'path': 'sub/a.py', 'content': 'nuevo a\n'}],
                  _win32=fake)
    assert (root / 'sub' / 'a.py').read_text(encoding='utf-8') == 'nuevo a\n'
    llamadas = []
    utime_real = os.utime

    def registra(path_o_fd, *args, **kwargs):
        llamadas.append(path_o_fd)
        return utime_real(path_o_fd, *args, **kwargs)

    monkeypatch.setattr(os, 'utime', registra)
    _, restaurados = restore_snapshot(list_snapshots()[0]['id'], _win32=fake)
    assert restaurados == ['sub/a.py']
    assert (root / 'sub' / 'a.py').read_text(encoding='utf-8') == 'original a\n'
    assert (root / 'sub' / 'a.py').stat().st_mtime_ns == MTIME_RESPALDO
    assert all(isinstance(p, int) for p in llamadas), (
        f'os.utime recibió una ruta: {llamadas!r}')
    assert fake._handles == {}


def test_restauracion_posix_conserva_modo_y_fechas_por_descriptor(tmp_path, monkeypatch):
    # Rama POSIX de `_restore_file_secure` (1.6.12): modo y tiempos por
    # descriptor (`os.fchmod` + `os.utime(fd)`), sin `os.chmod` ni
    # `os.utime` por ruta. Ningún `os.utime` recibe una ruta.
    _root, _fuera, _secreto, backup, target = _escenario(tmp_path)
    os.chmod(backup, 0o640)
    llamadas = []
    utime_real = os.utime

    def registra(path_o_fd, *args, **kwargs):
        llamadas.append(path_o_fd)
        return utime_real(path_o_fd, *args, **kwargs)

    monkeypatch.setattr(os, 'utime', registra)
    pt._restore_file_secure(backup, target)
    # (1.6.14, H-07) Marcas por stat ANTES de leer el contenido.
    assert target.stat().st_mtime_ns == MTIME_RESPALDO
    assert target.stat().st_atime_ns == ATIME_RESPALDO
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert target.read_bytes() == b'restaurado\n'
    assert llamadas, 'se esperaba al menos el utime por descriptor'
    assert all(isinstance(p, int) for p in llamadas), (
        f'os.utime recibió una ruta: {llamadas!r}')


def test_restauracion_posix_quita_enlace_y_restaura_dentro(tmp_path):
    # Regresión POSIX: el enlace se quita y se restaura dentro, con
    # O_NOFOLLOW + ELOOP, como antes.
    _root, _fuera, secreto, backup, target = _escenario(tmp_path)
    # (1.6.14, H-07) Observación por stat, sin leer (ver `_times`).
    antes = _times(secreto)
    target.unlink()
    target.symlink_to(secreto)
    pt._restore_file_secure(backup, target)
    assert _times(secreto) == antes
    assert secreto.read_bytes() == b'SECRETO\n'
    assert not target.is_symlink()
    assert target.read_bytes() == b'restaurado\n'
