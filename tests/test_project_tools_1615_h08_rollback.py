"""H-08A + H-08B (1.6.15) — identidad del respaldo en la ventana
cierre→reapertura y transferencia de la DACL por identificador.

H-08A (ALTO): `_copy_file_secure_win32` cerraba el descriptor del
destino recién creado y lo reabría con `win32.open_existing` para
verificarlo (ni reparse point ni directorio, un solo enlace) y fijar
los tiempos. Un sustituto que fuera un archivo REGULAR de un solo
enlace pasaba todas esas comprobaciones: `set_file_time` corría sobre
él y, si fallaba, `delete_by_handle` lo BORRABA — el archivo
intercambiado recibía cambios de tiempo o se borraba. El arreglo
(1.6.15): la identidad del objeto creado se captura ANTES de cerrar
el descriptor (`win32.get_file_info_by_fd`, GetFileInformationByHandle
sobre el HANDLE del descriptor CRT vía `_get_osfhandle`, sin resolver
ninguna ruta) y se compara con la del identificador reabierto
(`_win32_identity_key`); si difiere, el respaldo falla en cerrado sin
tocar el sustituto (ni tiempos, ni DACL, ni borrado). El archivo creado
originalmente ya no está en esa ruta en ese caso (el atacante lo
renombró o lo borró) y no se puede recuperar ni borrar por ruta sin
arriesgar el sustituto: se deja como está y el respaldo falla en
cerrado; `apply_changes` propaga el fallo antes de aplicar nada, así
que nunca se acepta un respaldo con contenido equivocado.

H-08B (ALTO): la copia solo "preservaba" el modo POSIX en `os.open`
(modo en la creación), que en Windows solo distingue lectura /
escritura: la DACL real del origen se perdía y el respaldo quedaba con
la DACL heredada de su directorio padre (en el caso del snapshot, la
de DATA/snapshots). El arreglo (1.6.15): nuevas primitivas de backend
`get_security_info(handle)` / `set_security_info(handle, descriptor)`
/ `free_security_descriptor(descriptor)` (advapi32 GetSecurityInfo /
SetSecurityInfo con DACL_SECURITY_INFORMATION, por identificador) y
`get_file_info_by_fd(fd)`; `_copy_file_secure_win32` lee la DACL del
origen por identificador ANTES de crear el destino y la aplica al
destino reabierto y ya verificado, antes de fijar los tiempos. Solo se
transfiere la DACL: el propietario no se transfiere porque exige
privilegios de restauración / toma de posesión que un proceso normal
no tiene, y la SACL exige SeSecurityPrivilege. Si la transferencia
falla, el respaldo falla en cerrado y el destino verificado se borra
por identificador, sin dejar un respaldo parcialmente aceptado.

Honestidad sobre el simulador: `_FakeWin32` corre sobre el filesystem
POSIX de esta VM y NO modela el bloqueo por compartición de Windows ni
las DACL reales (sin SIDs, ni ACE, ni herencia, ni comprobación de
permisos). La DACL se modela como BYTES OPACOS por objeto: un archivo
sin DACL registrada devuelve la DACL heredada de su padre
(`b'DACL:INHERITED:<padre>'`), distinta de cualquier DACL explícita
que un test plante. Lo que prueban estos tests es el cableado y la
lógica de rechazo (leer la DACL del origen, aplicarla al destino,
detectar el sustituto por identidad, fallar en cerrado si la API
falla); que la DACL transferida en Windows real sea la del origen con
sus ACE y sus SIDs solo se puede verificar en un Windows real, igual
que el resto del bloqueo por compartición (ver 1.6.11/1.6.12/1.6.13/
1.6.14). El test existente
`test_h08_apply_changes_con_win32_ya_no_falla_en_el_respaldo` solo
cubre el funcionamiento normal; el test de `apply_changes` de aquí
cubre el intercambio en la ventana cierre→reapertura del respaldo.

Regla de observación (lección de H-07): en esta VM cualquier lectura
actualiza el atime (/tmp se comporta como strictatime). Estos tests
usan marcas FRESCAS (recientes, atime > mtime), aseveran tiempos SOLO
por stat antes de cualquier lectura de contenido de ese archivo, leen
el contenido DESPUÉS de aseverar los tiempos, y no usan un ayudante
tipo `_meta()` que lea y luego compare (es automutante).

Pendiente (documentado, no hecho aquí): `_write_temp_win32` y
`_restore_file_secure_win32` crean archivos nuevos con el mismo
problema de DACL (el temporal y el restaurado llevan la DACL heredada
del padre, no la del respaldo) y la reapertura final de
`_restore_file_secure_win32` para `set_file_time` tampoco compara la
identidad con el objeto sustituido; quedan para una revisión posterior
sin tocar `_delete_snapshot_created` (otro agente lo arregla en
paralelo) ni el resto de la restauración.

H-08 resto del rollback (1.6.15, otro agente, misma versión) — esta
sección: intercambio del componente final entre la comprobación y el
borrado en `_delete_snapshot_created`. En 1.6.14 el borrado por
identificador de Windows cerraba la ventana entre la comprobación y el
borrado, pero quedaba la ventana entre el `lstat` previo y la APERTURA:
el intercambio ahí abría el sustituto y `delete_by_handle` lo borraba
(el original, renombrado por el atacante, sobrevivía). El test
existente `test_residual_win32_intercambio_en_borrado_no_borra_otro_
archivo` usa el gancho `on_delete`, que corre DESPUÉS de la apertura,
así que no cubría esa ventana. El arreglo: la identidad del objeto
abierto (`file_index` de `get_file_info`) se compara con la del `lstat`
previo (`st_ino`, que en Windows es el índice de archivo Win32); si no
coinciden, se aborta en cerrado (OSError) sin borrar nada. El gancho
nuevo `on_open_delete` de `_FakeWin32` modela el intercambio justo
antes de abrir. En POSIX quedaba la ventana lstat→unlink sobre el
nombre final: el arreglo renombra el objeto a un nombre único aleatorio
(128 bits) bajo el mismo `dir_fd`, verifica su identidad (st_dev,
st_ino) y solo entonces lo borra por ese nombre único (con una segunda
verificación justo antes del unlink); si la verificación falla, el
objeto se devuelve a su sitio y se aborta en cerrado. Matiz honesto:
el atacante mueve el archivo original a otro nombre; el arreglo no
puede devolverlo a su sitio porque no sabe dónde lo puso — lo que se
restaura es el archivo que estaba en el nombre atacado (el sustituto)
y lo que se asevera es que NINGUNO de los dos se borra y que la
función falla en cerrado. El original sobrevive donde lo dejó el
atacante.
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
)

# Marcas FRESCAS: recientes y con atime > mtime (ver docstring).
_AHORA_NS = time.time_ns()
ATIME_ORIGEN = _AHORA_NS
MTIME_ORIGEN = _AHORA_NS - 10_000_000_000
ATIME_SUSTITUTO = _AHORA_NS - 20_000_000_000
MTIME_SUSTITUTO = _AHORA_NS - 30_000_000_000

DACL_ORIGEN = b'DACL:ORIGEN:usuario-solo-lectura'


def _times(path):
    """(atime_ns, mtime_ns) por stat, SIN leer el archivo: lo que un
    ataque no debe cambiar, observado sin perturbarlo (ver docstring)."""
    st = os.stat(path)
    return st.st_atime_ns, st.st_mtime_ns


def _escenario(tmp_path):
    """Proyecto con un archivo origen con marcas frescas."""
    root = tmp_path / 'proyecto'
    root.mkdir()
    origen = root / 'origen.txt'
    origen.write_bytes(b'original\n')
    os.utime(origen, ns=(ATIME_ORIGEN, MTIME_ORIGEN))
    os.chmod(origen, 0o640)
    return root, origen


def _plantar_dacl(fake, path, dacl):
    """Registra una DACL explícita (bytes opacos) sobre `path` en el
    simulador: es la DACL "del origen" que la copia debe transferir.
    (1.6.18) El identificador se abre con WRITE_DAC explícito, como
    exige `set_security_info` en el simulador (y en Windows real fuera
    de la excepción de propietario)."""
    handle = fake.open(str(path), open_reparse_point=True,
                       access=(pt._WIN32_GENERIC_READ
                               | pt._WIN32_WRITE_DAC))
    try:
        fake.set_security_info(handle, dacl)
    finally:
        fake.close(handle)


def _leer_dacl(fake, path):
    """Lee la DACL modelada de `path` por identificador."""
    handle = fake.open(str(path), open_reparse_point=True)
    try:
        return fake.get_security_info(handle)
    finally:
        fake.close(handle)


def _dacl_heredada(path):
    """La DACL heredada que el simulador devuelve para un archivo sin
    DACL registrada: la de su directorio padre."""
    parent = os.path.abspath(os.path.dirname(os.fspath(path)))
    return ('DACL:INHERITED:' + parent).encode('utf-8', 'surrogateescape')


# ------------------------------------------------- H-08A: intercambio
def test_h08a_copia_win32_intercambio_en_reapertura_no_toca_sustituto(tmp_path):
    # El caso que las comprobaciones de tipo y enlaces NO cazan: entre
    # el cierre del descriptor y la reapertura (gancho
    # `on_open_existing`), el destino se sustituye por OTRO archivo
    # regular de un solo enlace, con otro contenido y otras marcas. La
    # copia debe fallar por identidad, y el sustituto NO recibe cambios
    # de tiempo (ni DACL, ni borrado): su contenido y sus marcas quedan
    # intactos. El archivo creado originalmente sobrevive (renombrado
    # por el atacante fuera de la ruta): nadie lo borró por ruta.
    root, origen = _escenario(tmp_path)
    dst = root / 'copia.txt'
    escondido = tmp_path / 'copia_original_escondida.txt'

    def atacante():
        os.rename(dst, escondido)
        sustituto = dst
        sustituto.write_bytes(b'sustituto\n')
        os.utime(sustituto, ns=(ATIME_SUSTITUTO, MTIME_SUSTITUTO))

    fake = _FakeWin32(on_open_existing=atacante)
    with pytest.raises(OSError, match='cambió entre la creación y la reapertura'):
        pt._copy_file_secure(origen, dst, root, _win32=fake)
    # Sustituto intacto: primero las marcas (stat no lee), luego el
    # contenido (leerlo actualizaría su atime, pero ya se aseveró).
    assert _times(dst) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert dst.read_bytes() == b'sustituto\n'
    assert escondido.read_bytes() == b'original\n'
    assert fake._handles == {}


def test_h08a_copia_win32_fallo_get_file_info_by_fd(tmp_path):
    # Si no se puede capturar la identidad del objeto creado (falla la
    # primitiva nueva), la copia falla en cerrado y no deja destino.
    root, origen = _escenario(tmp_path)
    dst = root / 'copia.txt'
    with pytest.raises(OSError):
        pt._copy_file_secure(origen, dst, root,
                             _win32=_FakeWin32(fail={'file_info_by_fd'}))
    assert not os.path.lexists(dst)


# ------------------------------------------------- H-08A: control positivo
def test_h08a_copia_win32_normal_conserva_contenido_modo_y_fechas(tmp_path):
    # Caso normal por la rama Windows: la copia conserva contenido,
    # modo, mtime y atime del origen.
    root, origen = _escenario(tmp_path)
    dst = root / 'copia.txt'
    datos = pt._copy_file_secure(origen, dst, root, _win32=_FakeWin32())
    assert datos == b'original\n'
    assert stat.S_IMODE(dst.stat().st_mode) == 0o640
    assert dst.stat().st_mtime_ns == MTIME_ORIGEN
    assert dst.stat().st_atime_ns == ATIME_ORIGEN
    assert dst.read_bytes() == b'original\n'


# ------------------------------------------------- H-08B: DACL
def test_h08b_copia_win32_dacl_destino_es_la_del_origen(tmp_path):
    # La DACL del destino es la del origen (plantada explícitamente),
    # no la heredada de su directorio padre.
    root, origen = _escenario(tmp_path)
    fake = _FakeWin32()
    _plantar_dacl(fake, origen, DACL_ORIGEN)
    assert _leer_dacl(fake, origen) == DACL_ORIGEN
    dst = root / 'copia.txt'
    pt._copy_file_secure(origen, dst, root, _win32=fake)
    assert _leer_dacl(fake, dst) == DACL_ORIGEN
    assert _leer_dacl(fake, dst) != _dacl_heredada(dst)
    assert fake._handles == {}


def test_h08b_copia_win32_sin_dacl_explicita_destino_hereda_del_padre(tmp_path):
    # Sin DACL explícita en el origen, el destino lleva la DACL
    # heredada de su padre (el comportamiento que la transferencia
    # evita cuando el origen sí tiene DACL propia): el cableado no
    # inventa una DACL.
    root, origen = _escenario(tmp_path)
    fake = _FakeWin32()
    assert _leer_dacl(fake, origen) == _dacl_heredada(origen)
    dst = root / 'copia.txt'
    pt._copy_file_secure(origen, dst, root, _win32=fake)
    assert _leer_dacl(fake, dst) == _dacl_heredada(dst)
    assert fake._handles == {}


def test_h08b_copia_win32_fallo_get_security_info_sin_crear_nada(tmp_path):
    # Si leer la DACL del origen falla, la copia falla en cerrado ANTES
    # de crear el destino: no queda ni un archivo parcial.
    root, origen = _escenario(tmp_path)
    dst = root / 'copia.txt'
    fake = _FakeWin32(fail={'get_security_info'})
    with pytest.raises(OSError):
        pt._copy_file_secure(origen, dst, root, _win32=fake)
    assert not os.path.lexists(dst)
    assert fake._handles == {}


def test_h08b_copia_win32_fallo_set_security_info_sin_destino_parcial(tmp_path):
    # Si aplicar la DACL al destino falla, la copia falla en cerrado y
    # NO deja un respaldo parcialmente aceptado (con la DACL heredada
    # del padre en vez de la del origen): el destino, ya verificado
    # como nuestro por identidad, se borra por identificador.
    root, origen = _escenario(tmp_path)
    dst = root / 'copia.txt'
    fake = _FakeWin32(fail={'set_security_info'})
    with pytest.raises(OSError):
        pt._copy_file_secure(origen, dst, root, _win32=fake)
    assert not os.path.lexists(dst)
    assert fake._handles == {}


# ------------------------------------------------- H-08A: apply_changes
def test_h08a_apply_changes_intercambio_en_respaldo_falla_y_no_aplica(tmp_path, monkeypatch):
    # End-to-end: `apply_changes` con intercambio del respaldo entre el
    # cierre y la reapertura (gancho `on_open_existing`, que localiza
    # el respaldo en DATA/snapshots/*/a.py). El respaldo no se acepta
    # con contenido equivocado: la operación falla, el archivo objetivo
    # queda intacto (sin aplicar el cambio nuevo) y no queda ningún
    # snapshot aceptado (la carpeta se elimina al fallar antes de
    # aplicar nada). La integridad del sustituto (contenido y marcas
    # sin tocar) se prueba en el test directo de `_copy_file_secure`:
    # aquí `apply_changes` elimina la carpeta del snapshot con
    # `shutil.rmtree` al fallar, así que el sustituto dentro de ella
    # desaparece con la carpeta, no por haberlo tocado como respaldo.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    original = root / 'a.py'
    original.write_text('original a\n', encoding='utf-8')
    os.utime(original, ns=(ATIME_ORIGEN, MTIME_ORIGEN))
    escondido = tmp_path / 'respaldo_original_escondido.py'
    estado = {}

    def atacante():
        if estado.get('hecho'):
            return
        respaldos = list((pt.DATA / 'snapshots').glob('*/a.py'))
        if len(respaldos) != 1:
            return
        estado['hecho'] = True
        backup = respaldos[0]
        os.rename(backup, escondido)
        sustituto = backup
        sustituto.write_bytes(b'sustituto\n')
        os.utime(sustituto, ns=(ATIME_SUSTITUTO, MTIME_SUSTITUTO))

    fake = _FakeWin32(on_open_existing=atacante)
    with pytest.raises(OSError, match='cambió entre la creación y la reapertura'):
        apply_changes(root, [{'path': 'a.py', 'content': 'nuevo a\n'}],
                      _win32=fake)
    assert estado.get('hecho') is True
    # El objetivo no se tocó: ni el cambio nuevo ni sus marcas.
    assert _times(original) == (ATIME_ORIGEN, MTIME_ORIGEN)
    assert original.read_text(encoding='utf-8') == 'original a\n'
    # No quedó ningún snapshot aceptado con el respaldo equivocado.
    snapshots = pt.DATA / 'snapshots'
    assert not snapshots.exists() or list(snapshots.iterdir()) == []
    # El respaldo original sobrevivió al renombre del atacante.
    assert escondido.read_bytes() == b'original a\n'
    assert fake._handles == {}


def _sin_restros(root):
    """Nada con pinta de temporal de borrado quedó en `root`."""
    return [p.name for p in root.iterdir()
            if p.name.startswith('.mateo-rollback-')]


# ------------------------------------------------- H-08 resto: Windows, lstat → open
def test_win32_intercambio_entre_lstat_y_open_delete_no_borra_nada(tmp_path):
    # El componente final se intercambia por OTRO archivo del proyecto
    # entre el lstat previo y la apertura (gancho `on_open_delete`): la
    # comparación de identidad caza el cambio — el original SOBREVIVE
    # (renombrado por el atacante), el sustituto NO se borra y la
    # función falla en cerrado en vez de devolver True como si hubiera
    # borrado. En 1.6.14 este intercambio borraba el sustituto sin
    # excepción.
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

    fake = _FakeWin32(on_open_delete=atacante)
    with pytest.raises(OSError, match='cambió'):
        pt._delete_snapshot_created(root, 'nuevo.py', target, True, fake)
    assert target.read_bytes() == b'OTRO\n'
    assert movido.read_bytes() == b'NUEVO\n'
    assert fake._handles == {}


def test_win32_borrado_normal_sigue_funcionando(tmp_path):
    # Controles positivos de la rama Windows (simulada): archivo en la
    # raíz, archivo en subdirectorio y enlace simbólico. El enlace se
    # borra como enlace y su destino exterior queda intacto.
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    secreto = fuera / 'secreto.txt'
    secreto.write_text('SECRETO\n', encoding='utf-8')
    target = root / 'nuevo.py'
    target.write_bytes(b'NUEVO\n')
    en_sub = sub / 'otro.py'
    en_sub.write_bytes(b'OTRO\n')
    link = root / 'link.py'
    link.symlink_to(secreto)
    fake = _FakeWin32()
    assert pt._delete_snapshot_created(root, 'nuevo.py', target, True, fake) is True
    assert pt._delete_snapshot_created(root, 'sub/otro.py', en_sub, True, fake) is True
    assert pt._delete_snapshot_created(root, 'link.py', link, True, fake) is True
    assert not os.path.lexists(target)
    assert not os.path.lexists(en_sub)
    assert not os.path.lexists(link)
    assert secreto.read_text(encoding='utf-8') == 'SECRETO\n'
    assert fake._handles == {}
    # Ya no estaba: False, no excepción.
    assert pt._delete_snapshot_created(root, 'nuevo.py', target, True, fake) is False
    assert fake._handles == {}


# ------------------------------------------------- H-08 resto: POSIX, lstat → unlink
def test_posix_intercambio_entre_lstat_y_unlink_no_borra_nada(tmp_path, monkeypatch):
    # El componente final se intercambia por OTRO archivo del proyecto
    # entre el lstat previo y el borrado (el `os.rename` envuelto
    # ataca justo antes del renombrado anclado, el instante que en
    # 1.6.14 era entre lstat y unlink): el renombrado mueve el
    # SUSTITUTO al nombre único, la verificación lo caza, el sustituto
    # se devuelve a su sitio y la función falla en cerrado. El
    # original sobrevive donde lo dejó el atacante y NADA se borra.
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'nuevo.py'
    target.write_bytes(b'NUEVO\n')
    otro = root / 'otro.py'
    otro.write_bytes(b'OTRO\n')
    movido = root / 'movido.py'
    real_rename = os.rename

    def renombrar_y_atacar(src, dst, *, src_dir_fd=None, dst_dir_fd=None):
        if (src == 'nuevo.py' and isinstance(dst, str)
                and dst.startswith('.mateo-rollback-')):
            real_rename(target, movido)
            real_rename(otro, target)
        return real_rename(src, dst, src_dir_fd=src_dir_fd,
                           dst_dir_fd=dst_dir_fd)

    monkeypatch.setattr(os, 'rename', renombrar_y_atacar)
    with pytest.raises(OSError, match='cambió'):
        pt._delete_snapshot_created(root, 'nuevo.py', target, False, None)
    assert target.read_bytes() == b'OTRO\n'
    assert movido.read_bytes() == b'NUEVO\n'
    assert _sin_restros(root) == []


def test_posix_intercambio_del_temporal_entre_verificaciones_no_borra_nada(tmp_path, monkeypatch):
    # Defensa en profundidad: el atacante descubre el nombre único y
    # sustituye el temporal ENTRE la primera verificación y la segunda
    # (el `os.lstat` envuelto ataca en el segundo lstat del nombre
    # único). La segunda verificación lo caza: la víctima NO se borra
    # (acaba devuelta al nombre atacado) y el original sobrevive donde
    # lo dejó el atacante.
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'nuevo.py'
    target.write_bytes(b'NUEVO\n')
    victima = root / 'victima.py'
    victima.write_bytes(b'VICTIMA\n')
    real_lstat = os.lstat
    real_rename = os.rename
    vistos = []

    def lstat_y_atacar(path, *args, **kwargs):
        if isinstance(path, str) and path.startswith('.mateo-rollback-'):
            vistos.append(path)
            if len(vistos) == 2:
                parent_fd = kwargs.get('dir_fd')
                real_rename(path, '.mateo-alejado',
                            src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
                real_rename('victima.py', path,
                            src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, 'lstat', lstat_y_atacar)
    with pytest.raises(OSError, match='cambió'):
        pt._delete_snapshot_created(root, 'nuevo.py', target, False, None)
    assert len(vistos) == 2
    assert target.read_bytes() == b'VICTIMA\n'
    assert (root / '.mateo-alejado').read_bytes() == b'NUEVO\n'
    assert _sin_restros(root) == []


def test_posix_archivo_desaparece_entre_lstat_y_rename_devuelve_false(tmp_path, monkeypatch):
    # El archivo ya no está cuando llega el renombrado: False, no
    # excepción, y el resto del directorio intacto.
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'nuevo.py'
    target.write_bytes(b'NUEVO\n')
    otro = root / 'otro.py'
    otro.write_bytes(b'OTRO\n')
    real_rename = os.rename
    real_unlink = os.unlink

    def renombrar_y_borrar(src, dst, *, src_dir_fd=None, dst_dir_fd=None):
        if (src == 'nuevo.py' and isinstance(dst, str)
                and dst.startswith('.mateo-rollback-')):
            real_unlink(src, dir_fd=src_dir_fd)
        return real_rename(src, dst, src_dir_fd=src_dir_fd,
                           dst_dir_fd=dst_dir_fd)

    monkeypatch.setattr(os, 'rename', renombrar_y_borrar)
    assert pt._delete_snapshot_created(root, 'nuevo.py', target, False, None) is False
    assert otro.read_bytes() == b'OTRO\n'
    assert _sin_restros(root) == []


def test_posix_borrado_normal_sigue_funcionando(tmp_path):
    # Controles positivos de la rama POSIX: archivo en la raíz, archivo
    # en subdirectorio y enlace simbólico. El enlace se borra como
    # enlace (el renombrado no sigue enlaces) y su destino exterior
    # queda intacto.
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    secreto = fuera / 'secreto.txt'
    secreto.write_text('SECRETO\n', encoding='utf-8')
    target = root / 'nuevo.py'
    target.write_bytes(b'NUEVO\n')
    en_sub = sub / 'otro.py'
    en_sub.write_bytes(b'OTRO\n')
    link = root / 'link.py'
    link.symlink_to(secreto)
    assert pt._delete_snapshot_created(root, 'nuevo.py', target, False, None) is True
    assert pt._delete_snapshot_created(root, 'sub/otro.py', en_sub, False, None) is True
    assert pt._delete_snapshot_created(root, 'link.py', link, False, None) is True
    assert not os.path.lexists(target)
    assert not os.path.lexists(en_sub)
    assert not os.path.lexists(link)
    assert secreto.read_text(encoding='utf-8') == 'SECRETO\n'
    assert _sin_restros(root) == []
    assert _sin_restros(sub) == []
    # Ya no estaba: False, no excepción.
    assert pt._delete_snapshot_created(root, 'nuevo.py', target, False, None) is False
    # No regular: un directorio no se borra.
    assert pt._delete_snapshot_created(root, 'sub', sub, False, None) is False
    assert sub.is_dir()


# ------------------------------------------------- H-08 resto: end-to-end, rollback
def test_rollback_applied_borra_creados_en_ambas_ramas(tmp_path):
    # El flujo real que usa el borrado (`_rollback_applied` con un
    # archivo creado) sigue funcionando en POSIX y en Windows simulado:
    # el creado desaparece, el resto del proyecto queda intacto y no
    # quedan identificadores abiertos.
    root = tmp_path / 'proyecto'
    root.mkdir()
    snapshot = tmp_path / 'snapshot'
    snapshot.mkdir()
    otro = root / 'otro.py'
    otro.write_bytes(b'OTRO\n')
    creado = root / 'creado.py'
    creado.write_bytes(b'CREADO\n')
    pt._rollback_applied(snapshot, [('creado.py', creado, False)], root=root)
    assert not os.path.lexists(creado)
    assert otro.read_bytes() == b'OTRO\n'
    creado.write_bytes(b'CREADO\n')
    fake = _FakeWin32()
    pt._rollback_applied(snapshot, [('creado.py', creado, False)],
                         root=root, _win32=fake)
    assert not os.path.lexists(creado)
    assert otro.read_bytes() == b'OTRO\n'
    assert fake._handles == {}


def test_rollback_applied_falla_en_cerrado_si_intercambian_el_creado(tmp_path):
    # El mismo flujo con intercambio del creado entre el lstat y la
    # apertura (rama Windows simulada): el rollback registra el
    # problema (RuntimeError), conserva el snapshot para restaurar a
    # mano y NO borra el sustituto.
    root = tmp_path / 'proyecto'
    root.mkdir()
    snapshot = tmp_path / 'snapshot'
    snapshot.mkdir()
    target = root / 'creado.py'
    target.write_bytes(b'CREADO\n')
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

    fake = _FakeWin32(on_open_delete=atacante)
    with pytest.raises(RuntimeError, match='reversión'):
        pt._rollback_applied(snapshot, [('creado.py', target, False)],
                             root=root, _win32=fake)
    assert target.read_bytes() == b'OTRO\n'
    assert movido.read_bytes() == b'CREADO\n'
    assert fake._handles == {}
