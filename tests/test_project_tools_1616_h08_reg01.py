"""H-08A residual + H-08 POSIX residual + REG-01 (1.6.16).

H-08A residual: `_copy_file_secure_win32` limpiaba un destino fallido
con `os.unlink(dst)` POR RUTA tras cerrar el descriptor: un sustituto
en ese nombre entre el cierre y el unlink se borraba. El arreglo
(1.6.16): la identidad del objeto creado se captura JUSTO DESPUÉS de
crearlo (antes de que pueda fallar la escritura o la verificación) y
la limpieza va por `_cleanup_failed_copy_win32` — con identidad
conocida se reabre con `open_delete`, se verifica la identidad del
objeto abierto y solo si coincide se borra con `delete_by_handle`;
si la captura falló, se reintenta por descriptor mientras sigue
abierto y, en última instancia, se borra por el descriptor
(`delete_by_fd`, nueva primitiva del backend) sin resolver la ruta;
si eso tampoco se puede, no se borra nada (fail-closed). Estos tests
disparan el fallo con el chequeo de enlaces (el `get_file_info_by_fd`
simulado devuelve 2 enlaces en la primera llamada): es el mismo camino
de `except` que un fallo de escritura o de verificación, pero sin
tener que parchear `os.write`/`os.read` globales.

H-08 POSIX residual: `_delete_snapshot_created` (rama POSIX)
comprobaba con `lstat` que el nombre temporal estuviera libre (entre
esa comprobación y el renombrado un atacante podía ocupar el nombre y
el renombrado sustituía —y borraba— su archivo) y la segunda
verificación era otro `lstat` por ruta. El arreglo (1.6.16): el nombre
se RESERVA atómicamente con `O_CREAT | O_EXCL` bajo el mismo `dir_fd`
y la última verificación es POR DESCRIPTOR (`openat` + `fstat` con
`O_NOFOLLOW`, justo antes del unlink). La ventana entre ese `fstat` y
el unlink NO se puede cerrar del todo en POSIX (no existe unlink por
descriptor y no se usa `/proc/self/fd`): queda documentada en el
docstring de la función y NO hay un test que la atraviese — un test
que intercambiara el temporal exactamente ahí fallaría por diseño, así
que lo que se prueba es todo lo que sí se cerró (reserva atómica y
verificación por descriptor).

REG-01: `apply_changes` leía el original para construir el plan
(línea del `old = _read_text_secure(...)`) y esa lectura avanzaba su
atime bajo strictatime antes del respaldo, así que el test de 1.6.15
que asevera el atime del original fallaba en /tmp (tmpfs). El arreglo
(1.6.16): la lectura segura RESTAURA el atime del origen al valor
pre-lectura por descriptor (`os.utime(fd)` en POSIX;
`win32.set_file_time` por identificador en Windows, best-effort) tras
verificar la estabilidad. La doble lectura (plan + respaldo) se
mantiene a propósito: el respaldo re-lee el contenido vigente justo
antes de copiarlo. Estos tests observan los tiempos SOLO por stat,
antes de cualquier lectura de contenido (lección de H-07).

Regla de observación (H-07): marcas FRESCAS (recientes, atime >
mtime), tiempos aseverados por stat antes de leer contenido.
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

_AHORA_NS = time.time_ns()
ATIME_ORIGEN = _AHORA_NS
MTIME_ORIGEN = _AHORA_NS - 10_000_000_000
ATIME_SUSTITUTO = _AHORA_NS - 20_000_000_000
MTIME_SUSTITUTO = _AHORA_NS - 30_000_000_000


def _times(path):
    """(atime_ns, mtime_ns) por stat, SIN leer el archivo."""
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


def _sin_restros(root):
    """Nada con pinta de temporal de borrado quedó en `root`."""
    return [p.name for p in root.iterdir()
            if p.name.startswith('.mateo-rollback-')]


class _FakeEnlacesPrimero(_FakeWin32):
    """`get_file_info_by_fd` devuelve 2 enlaces SOLO en la primera
    llamada: la captura de identidad del destino recién creado falla
    por el chequeo de enlaces y dispara el camino de `except` de la
    copia. Las llamadas siguientes son normales (la limpieza puede
    reintentar la captura por descriptor)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.veces_info_fd = 0

    def get_file_info_by_fd(self, fd):
        self.veces_info_fd += 1
        info = super().get_file_info_by_fd(fd)
        if self.veces_info_fd == 1:
            info = dict(info)
            info['number_of_links'] = 2
        return info


class _FakeSinIdentidad(_FakeWin32):
    """`get_file_info_by_fd` falla SIEMPRE: la identidad del objeto
    creado no se puede capturar ni reintentando. `intercambio` (si se
    asigna) se ejecuta en la primera llamada, antes de fallar, para
    sustituir el destino mientras la limpieza aún no sabe su
    identidad."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.intercambio = None
        self.veces_info_fd = 0

    def get_file_info_by_fd(self, fd):
        self.veces_info_fd += 1
        if self.veces_info_fd == 1 and self.intercambio is not None:
            self.intercambio()
        raise OSError('GetFileInformationByHandle simulado: error Win32 6 (identificador inválido)')


# ------------------------------------------------- H-08A residual: limpieza
def test_h08a_residual_fallo_en_limpieza_intercambio_no_borra_sustituto(tmp_path):
    # La copia falla (2 enlaces en la captura) y, entre el cierre del
    # descriptor y la limpieza, el destino se sustituye por OTRO
    # archivo regular (gancho `on_open_delete`, que corre justo antes
    # de reabrir para borrar). La limpieza reabre el SUSTITUTO, su
    # identidad no coincide con la del objeto creado y NO lo borra: el
    # sustituto queda intacto (marcas y contenido), el original
    # sobrevive donde lo dejó el atacante y el error original (el de
    # los enlaces) es el que se propaga. En 1.6.15 el `os.unlink(dst)`
    # por ruta de este camino borraba el sustituto.
    root, origen = _escenario(tmp_path)
    dst = root / 'copia.txt'
    escondido = tmp_path / 'copia_original_escondida.txt'

    def atacante():
        os.rename(dst, escondido)
        sustituto = dst
        sustituto.write_bytes(b'sustituto\n')
        os.utime(sustituto, ns=(ATIME_SUSTITUTO, MTIME_SUSTITUTO))

    fake = _FakeEnlacesPrimero(on_open_delete=atacante)
    with pytest.raises(OSError, match='enlaces'):
        pt._copy_file_secure(origen, dst, root, _win32=fake)
    assert fake.veces_info_fd == 2  # captura + reintento en la limpieza
    assert _times(dst) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert dst.read_bytes() == b'sustituto\n'
    # El archivo creado sobrevivió (vacío: la captura falló ANTES de
    # escribir nada en él) y nadie lo borró por ruta.
    assert escondido.read_bytes() == b''
    assert fake._handles == {}


def test_h08a_residual_fallo_escritura_intercambio_no_borra_sustituto(tmp_path, monkeypatch):
    # Variante con el contenido YA escrito: la copia falla en el
    # `fsync` (simulado) después de escribir y verificar la identidad
    # capturada al crear, y el destino se sustituye durante la
    # limpieza (gancho `on_open_delete`). La limpieza por identidad
    # detecta el sustituto y no lo borra; el archivo creado (con el
    # contenido original) sobrevive donde lo dejó el atacante.
    root, origen = _escenario(tmp_path)
    dst = root / 'copia.txt'
    escondido = tmp_path / 'copia_original_escondida.txt'

    def atacante():
        os.rename(dst, escondido)
        sustituto = dst
        sustituto.write_bytes(b'sustituto\n')
        os.utime(sustituto, ns=(ATIME_SUSTITUTO, MTIME_SUSTITUTO))

    veces = []

    def fsync_fallido(fd):
        veces.append(fd)
        raise OSError('fsync simulado: error de E/S')

    monkeypatch.setattr(os, 'fsync', fsync_fallido)
    fake = _FakeWin32(on_open_delete=atacante)
    with pytest.raises(OSError, match='fsync simulado'):
        pt._copy_file_secure(origen, dst, root, _win32=fake)
    assert len(veces) == 1  # solo el fsync de la copia falló
    assert _times(dst) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert dst.read_bytes() == b'sustituto\n'
    assert escondido.read_bytes() == b'original\n'
    assert fake._handles == {}


def test_h08a_residual_captura_identidad_falla_no_borra_por_ruta(tmp_path):
    # La captura de identidad falla SIEMPRE (ni la inicial ni el
    # reintento en la limpieza la obtienen) y el destino se sustituye
    # durante la primera llamada. La limpieza NO puede verificar por
    # identidad, así que borra POR EL DESCRIPTOR (`delete_by_fd`): el
    # simulador re-verifica que el nombre siga apuntando al mismo
    # objeto y, como ya es el sustituto, falla en cerrado sin borrar
    # nada. El sustituto sobrevive, el original sobrevive escondido y
    # el error original (el de la captura) es el que se propaga. Un
    # `unlink` por ruta a ciegas habría borrado el sustituto.
    root, origen = _escenario(tmp_path)
    dst = root / 'copia.txt'
    escondido = tmp_path / 'copia_original_escondida.txt'

    def atacante():
        os.rename(dst, escondido)
        sustituto = dst
        sustituto.write_bytes(b'sustituto\n')
        os.utime(sustituto, ns=(ATIME_SUSTITUTO, MTIME_SUSTITUTO))

    fake = _FakeSinIdentidad()
    fake.intercambio = atacante
    with pytest.raises(OSError, match='identificador inválido'):
        pt._copy_file_secure(origen, dst, root, _win32=fake)
    assert fake.veces_info_fd == 2  # captura + reintento en la limpieza
    assert _times(dst) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert dst.read_bytes() == b'sustituto\n'
    # El archivo creado sobrevivió (vacío: la captura falló ANTES de
    # escribir nada en él) y nadie lo borró por ruta.
    assert escondido.read_bytes() == b''
    assert fake._handles == {}


def test_h08a_residual_fallo_sin_intercambio_limpia_el_destino(tmp_path):
    # Control positivo de la limpieza: la copia falla (2 enlaces) pero
    # nadie sustituye el destino — la limpieza por identificador lo
    # borra y no queda ni rastro del respaldo fallido.
    root, origen = _escenario(tmp_path)
    dst = root / 'copia.txt'
    fake = _FakeEnlacesPrimero()
    with pytest.raises(OSError, match='enlaces'):
        pt._copy_file_secure(origen, dst, root, _win32=fake)
    assert not os.path.lexists(dst)
    assert fake._handles == {}


def test_h08a_residual_captura_identidad_falla_sin_intercambio_limpia(tmp_path):
    # Control positivo del camino sin identidad: la captura falla
    # siempre pero nadie sustituye el destino — el borrado por
    # descriptor lo elimina y no queda destino parcial.
    root, origen = _escenario(tmp_path)
    dst = root / 'copia.txt'
    fake = _FakeSinIdentidad()
    with pytest.raises(OSError, match='identificador inválido'):
        pt._copy_file_secure(origen, dst, root, _win32=fake)
    assert not os.path.lexists(dst)
    assert fake._handles == {}


def test_h08a_residual_copia_win32_normal_sigue_funcionando(tmp_path):
    # Control positivo: la copia normal por la rama Windows conserva
    # contenido, modo, mtime y atime del origen (la captura de
    # identidad se movió al principio, antes de escribir).
    root, origen = _escenario(tmp_path)
    dst = root / 'copia.txt'
    datos = pt._copy_file_secure(origen, dst, root, _win32=_FakeWin32())
    assert datos == b'original\n'
    assert stat.S_IMODE(dst.stat().st_mode) == 0o640
    assert dst.stat().st_mtime_ns == MTIME_ORIGEN
    assert dst.stat().st_atime_ns == ATIME_ORIGEN
    assert dst.read_bytes() == b'original\n'


# ------------------------------------------------- H-08 POSIX residual: reserva
def test_posix_reserva_nombre_temporal_ocupado_no_borra_ocupante(tmp_path, monkeypatch):
    # El primer nombre temporal candidato ya está ocupado por otro
    # archivo del proyecto: la reserva atómica (O_CREAT|O_EXCL) lo
    # detecta, prueba otro candidato y el ocupante sobrevive intacto
    # mientras el objetivo se borra con normalidad.
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'nuevo.py'
    target.write_bytes(b'NUEVO\n')
    ocupante = root / ('.mateo-rollback-' + 'aa' * 16)
    ocupante.write_bytes(b'OCUPANTE\n')
    valores = iter(['aa' * 16, 'bb' * 16])
    monkeypatch.setattr(pt.secrets, 'token_hex', lambda n: next(valores))
    assert pt._delete_snapshot_created(root, 'nuevo.py', target, False, None) is True
    assert not os.path.lexists(target)
    assert ocupante.read_bytes() == b'OCUPANTE\n'
    assert _sin_restros(root) == ['.mateo-rollback-' + 'aa' * 16]


def test_posix_reserva_nombre_temporal_carrera_no_borra_ocupante(tmp_path, monkeypatch):
    # El atacante ocupa el nombre temporal EN CARRERA: justo cuando la
    # reserva intenta crearlo, el nombre aparece ocupado (el `os.open`
    # envuelto planta el archivo antes de llamar al real, que falla
    # con EEXIST). Con la comprobación por `lstat` de 1.6.15, el
    # renombrado posterior habría sustituido —y borrado— ese archivo;
    # con O_CREAT|O_EXCL la reserva falla, se prueba otro candidato y
    # el ocupante sobrevive.
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'nuevo.py'
    target.write_bytes(b'NUEVO\n')
    real_open = os.open
    ya = []

    def abrir_y_ocupar(path, flags, mode=0o777, *, dir_fd=None):
        if (isinstance(path, str) and path.startswith('.mateo-rollback-')
                and (flags & os.O_EXCL) and not ya):
            ya.append(True)
            fd_v = real_open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                             0o600, dir_fd=dir_fd)
            try:
                os.write(fd_v, b'OCUPANTE\n')
            finally:
                os.close(fd_v)
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, 'open', abrir_y_ocupar)
    assert pt._delete_snapshot_created(root, 'nuevo.py', target, False, None) is True
    assert ya == [True]
    assert not os.path.lexists(target)
    ocupantes = [p for p in root.iterdir()
                 if p.name.startswith('.mateo-rollback-')]
    assert len(ocupantes) == 1
    assert ocupantes[0].read_bytes() == b'OCUPANTE\n'


def test_posix_intercambio_entre_verificaciones_y_descriptor_no_borra_nada(tmp_path, monkeypatch):
    # El atacante descubre el nombre único y sustituye el temporal
    # DESPUÉS de la segunda verificación por `lstat` y ANTES de la
    # verificación por descriptor (el `os.open` envuelto ataca al abrir
    # el temporal para verificarlo). La verificación por descriptor
    # (`fstat` del objeto abierto, no de la ruta) lo caza: la víctima
    # NO se borra (acaba devuelta al nombre atacado) y el original
    # sobrevive donde lo dejó el atacante.
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'nuevo.py'
    target.write_bytes(b'NUEVO\n')
    victima = root / 'victima.py'
    victima.write_bytes(b'VICTIMA\n')
    real_open = os.open
    real_rename = os.rename
    ya = []

    def abrir_y_atacar(path, flags, mode=0o777, *, dir_fd=None):
        if (isinstance(path, str) and path.startswith('.mateo-rollback-')
                and not (flags & os.O_CREAT) and not ya):
            ya.append(True)
            real_rename(path, '.mateo-alejado',
                        src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            real_rename('victima.py', path,
                        src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, 'open', abrir_y_atacar)
    with pytest.raises(OSError, match='cambió'):
        pt._delete_snapshot_created(root, 'nuevo.py', target, False, None)
    assert ya == [True]
    assert target.read_bytes() == b'VICTIMA\n'
    assert (root / '.mateo-alejado').read_bytes() == b'NUEVO\n'
    assert _sin_restros(root) == []


def test_posix_borrado_normal_sigue_funcionando(tmp_path):
    # Controles positivos de la rama POSIX con reserva atómica y
    # verificación por descriptor: archivo en la raíz, archivo en
    # subdirectorio y enlace simbólico. El enlace se borra como enlace
    # (el renombrado no sigue enlaces) y su destino exterior queda
    # intacto.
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


# ------------------------------------------------- REG-01: atime en apply_changes
def test_reg01_lectura_segura_no_mueve_atime_del_origen(tmp_path):
    # La causa raíz: cualquier lectura segura avanzaba el atime del
    # origen bajo strictatime. Ahora la lectura restaura el atime
    # pre-lectura por descriptor, en la rama POSIX y en la rama
    # Windows simulada. Se observa solo por stat, antes y después.
    f = tmp_path / 'a.txt'
    f.write_bytes(b'hola\n')
    os.utime(f, ns=(ATIME_ORIGEN, MTIME_ORIGEN))
    datos, at, mt = pt._read_bytes_secure_con_meta(f, None)
    assert datos == b'hola\n'
    assert (at, mt) == (ATIME_ORIGEN, MTIME_ORIGEN)
    assert _times(f) == (ATIME_ORIGEN, MTIME_ORIGEN)
    g = tmp_path / 'b.txt'
    g.write_bytes(b'hola\n')
    os.utime(g, ns=(ATIME_ORIGEN, MTIME_ORIGEN))
    datos, at, mt = pt._read_bytes_secure_con_meta(g, None, _win32=_FakeWin32())
    assert datos == b'hola\n'
    assert (at, mt) == (ATIME_ORIGEN, MTIME_ORIGEN)
    assert _times(g) == (ATIME_ORIGEN, MTIME_ORIGEN)


def test_reg01_apply_changes_fallido_win32_no_mueve_atime(tmp_path, monkeypatch):
    # La regresión de 1.6.15 (test de 1615, línea 319): `apply_changes`
    # con intercambio del respaldo entre el cierre y la reapertura
    # fallaba bien, pero el atime del original ya venía movido por la
    # lectura del plan. Ahora el original queda intacto: ni el cambio
    # nuevo ni sus marcas. Corre en /tmp (tmpfs, strictatime) y en
    # overlay (relatime): la restauración del atime en la lectura lo
    # cubre en ambos.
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
    assert _times(original) == (ATIME_ORIGEN, MTIME_ORIGEN)
    assert original.read_text(encoding='utf-8') == 'original a\n'
    snapshots = pt.DATA / 'snapshots'
    assert not snapshots.exists() or list(snapshots.iterdir()) == []
    assert escondido.read_bytes() == b'original a\n'
    assert fake._handles == {}


def test_reg01_apply_changes_fallido_posix_no_mueve_atime(tmp_path, monkeypatch):
    # Misma regresión por la rama POSIX: la operación falla DESPUÉS
    # del respaldo (el renombrado anclado simulado falla) y el
    # original queda intacto, con su atime original. La lectura del
    # plan y la del respaldo ya no mueven el atime.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    original = root / 'a.py'
    original.write_text('original a\n', encoding='utf-8')
    os.utime(original, ns=(ATIME_ORIGEN, MTIME_ORIGEN))
    monkeypatch.setattr(
        pt, '_rename_anchored',
        lambda *args, **kwargs: (_ for _ in ()).throw(
            OSError('rename anclado simulado: error de E/S')))
    with pytest.raises(OSError, match='rename anclado simulado'):
        apply_changes(root, [{'path': 'a.py', 'content': 'nuevo a\n'}])
    assert _times(original) == (ATIME_ORIGEN, MTIME_ORIGEN)
    assert original.read_text(encoding='utf-8') == 'original a\n'
    snapshots = pt.DATA / 'snapshots'
    assert not snapshots.exists() or list(snapshots.iterdir()) == []


def test_reg01_apply_changes_normal_respaldo_preserva_tiempos(tmp_path, monkeypatch):
    # Control positivo: en una aplicación normal el RESPALDO lleva el
    # contenido y las marcas originales (atime y mtime pre-lectura), y
    # el objetivo queda con el contenido nuevo.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    original = root / 'a.py'
    original.write_text('original a\n', encoding='utf-8')
    os.utime(original, ns=(ATIME_ORIGEN, MTIME_ORIGEN))
    snapshot, cambiados = apply_changes(
        root, [{'path': 'a.py', 'content': 'nuevo a\n'}])
    assert cambiados == ['a.py']
    assert original.read_text(encoding='utf-8') == 'nuevo a\n'
    respaldo = snapshot / 'a.py'
    assert _times(respaldo) == (ATIME_ORIGEN, MTIME_ORIGEN)
    assert respaldo.read_bytes() == b'original a\n'
