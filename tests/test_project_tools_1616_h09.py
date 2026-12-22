"""H-09A + H-09B (1.6.16) — identidad del temporal en la restauración
Win32 y transferencia de la DACL del respaldo.

H-09A (ALTO): `_restore_file_secure_win32` y `_restore_snapshot_file`
(rama Win32) cerraban el temporal y reabrían el destino con
`win32.open_existing` para verificarlo (ni reparse point ni
directorio, un solo enlace) y fijar los tiempos. Un sustituto que
fuera un archivo REGULAR de un solo enlace pasaba todas esas
comprobaciones: `set_file_time` corría sobre él. El arreglo (1.6.16):
la identidad del temporal se captura ANTES de cerrarlo
(`win32.get_file_info_by_fd`, GetFileInformationByHandle sobre el
HANDLE del descriptor CRT vía `_get_osfhandle`, sin resolver ninguna
ruta — mismo patrón que `_copy_file_secure_win32`, 1.6.15 H-08A) y se
compara con la del identificador reabierto (`_win32_identity_key`);
si difiere, la restauración falla en cerrado sin tocar el sustituto
(ni tiempos, ni DACL, ni borrado). El temporal sustituido ya no está
en esa ruta en ese caso (el atacante lo renombró o lo borró) y no se
puede recuperar ni borrar por ruta sin arriesgar el sustituto: se deja
como está y la restauración falla en cerrado; el llamador conserva el
respaldo para restaurar a mano. La misma comparación protege la
aplicación de la DACL al temporal: si el temporal se intercambió entre
su creación y su reapertura para aplicarle la DACL, se aborta sin
tocar el sustituto.

H-09B (ALTO): la restauración solo "preservaba" el modo POSIX en
`os.open` (modo en la creación), que en Windows solo distingue
lectura / escritura: la DACL real del respaldo se perdía y el
restaurado quedaba con la DACL heredada de su directorio padre. El
arreglo (1.6.16): `_restore_file_secure_win32` y
`_restore_snapshot_file` (rama Win32) leen la DACL del respaldo por
identificador (`get_security_info`, solo DACL_SECURITY_INFORMATION)
ANTES de crear nada — si leerla falla, no se crea nada — y la aplican
al temporal por identificador (`set_security_info`) ANTES del
reemplazo. Si aplicarla falla, el temporal (ya verificado como nuestro
por identidad) se borra por identificador, sin dejar una restauración
parcialmente aceptada. Solo se transfiere la DACL: el propietario no
se transfiere porque exige privilegios de restauración / toma de
posesión que un proceso normal no tiene, y la SACL exige
SeSecurityPrivilege. `_write_temp_win32` sigue intacta para sus demás
llamadores (`apply_changes` paso 3): la variante nueva es
`_write_temp_win32_con_identidad` y la preparación completa del
temporal de restauración vive en `_preparar_temp_restauracion_win32`.

Honestidad sobre el simulador: `_FakeWin32` corre sobre el filesystem
POSIX de esta VM y NO modela el bloqueo por compartición de Windows ni
las DACL reales (sin SIDs, ni ACE, ni herencia, ni comprobación de
permisos). La DACL se modela como BYTES OPACOS por objeto: un archivo
sin DACL registrada devuelve la DACL heredada de su padre
(`b'DACL:INHERITED:<padre>'`), distinta de cualquier DACL explícita
que un test plante. Lo que prueban estos tests es el cableado y la
lógica de rechazo (leer la DACL del respaldo, aplicarla al temporal,
detectar el sustituto por identidad, fallar en cerrado si la API
falla); que la DACL transferida en Windows real sea la del respaldo
con sus ACE y sus SIDs solo se puede verificar en un Windows real,
igual que el resto del bloqueo por compartición (ver 1.6.11/1.6.12/
1.6.13/1.6.14/1.6.15).

Regla de observación (lección de H-07): en esta VM cualquier lectura
actualiza el atime (/tmp se comporta como strictatime). Estos tests
usan marcas FRESCAS (recientes, atime > mtime), aseveran tiempos SOLO
por stat antes de cualquier lectura de contenido de ese archivo, leen
el contenido DESPUÉS de aseverar los tiempos, y no usan un ayudante
tipo `_meta()` que lea y luego compare (es automutante).

Fuera del alcance de H-09 (documentado, no hecho aquí):
`apply_changes` paso 3 crea el temporal del cambio NUEVO con
`_write_temp_win32` sin DACL: un archivo modificado pierde su DACL
explícita y queda con la heredada de su padre. No se aplica el mismo
tratamiento ahí porque el contenido nuevo no tiene una DACL de
respaldo que reproducir (no es una restauración): preservar la DACL
del destino exigiría leerla del archivo que se va a modificar y
aplicarla al temporal, lo que convertiría sus ACE heredadas en
explícitas (cambio de semántica de herencia) y haría fallar en cerrado
aplicaciones hoy legítimas (p. ej. un destino cuya DACL niega
WRITE_DAC al usuario, que hoy sí se puede modificar vía
temporal+reemplazo porque solo hace falta escribir en el padre). Es
una decisión de producto sobre contenido nuevo, no un agujero de
restauración. Lo que H-09 sí garantiza en el camino transaccional es
que el ROLLBACK restaura el original con su DACL (ver el test
end-to-end de `restore_snapshot`): si la aplicación falla, el archivo
vuelve con contenido, modo, marcas Y DACL del respaldo.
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
    restore_snapshot,
)

# Marcas FRESCAS: recientes y con atime > mtime (ver docstring).
_AHORA_NS = time.time_ns()
ATIME_RESPALDO = _AHORA_NS
MTIME_RESPALDO = _AHORA_NS - 10_000_000_000
ATIME_SUSTITUTO = _AHORA_NS - 20_000_000_000
MTIME_SUSTITUTO = _AHORA_NS - 30_000_000_000
ATIME_VIEJO = _AHORA_NS - 40_000_000_000
MTIME_VIEJO = _AHORA_NS - 50_000_000_000

DACL_RESPALDO = b'DACL:RESPALDO:usuario-solo-lectura'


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


def _plantar_dacl(fake, path, dacl):
    """Registra una DACL explícita (bytes opacos) sobre `path` en el
    simulador: es la DACL "del respaldo" que la restauración debe
    transferir. (1.6.18) El identificador se abre con WRITE_DAC
    explícito, como exige `set_security_info` en el simulador (y en
    Windows real fuera de la excepción de propietario)."""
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


def _sin_temporales(root):
    """No quedó ningún temporal de restauración en `root`."""
    return list(root.glob('.mateo_tmp_*.tmp'))


# ------------------------------------------------- H-09A: intercambio
# en la reapertura (temp.replace -> open_existing), ambas restauraciones.
# La 3ª llamada a open_existing es la reapertura final: la 1ª es la
# puerta / comprobación previa y la 2ª es la reapertura del temporal
# para aplicarle la DACL.
def test_h09a_restore_file_win32_intercambio_en_reapertura_no_toca_sustituto(tmp_path):
    # El caso que las comprobaciones de tipo y enlaces NO cazan: entre
    # el `replace()` y la reapertura (gancho `on_open_existing`), el
    # destino se sustituye por OTRO archivo regular de un solo enlace,
    # con otro contenido y otras marcas. La restauración debe fallar
    # por identidad, y el sustituto NO recibe cambios de tiempo (ni
    # DACL, ni borrado): su contenido y sus marcas quedan intactos. El
    # temporal sustituido sobrevive (renombrado por el atacante fuera
    # de la ruta): nadie lo borró por ruta. El respaldo se conserva.
    root, backup, target = _escenario_restore(tmp_path)
    escondido = tmp_path / 'restaurado_original_escondido.txt'
    estado = {'llamadas': 0}

    def atacante():
        estado['llamadas'] += 1
        if estado['llamadas'] != 3:
            return
        os.rename(target, escondido)
        sustituto = target
        sustituto.write_bytes(b'sustituto\n')
        os.utime(sustituto, ns=(ATIME_SUSTITUTO, MTIME_SUSTITUTO))

    fake = _FakeWin32(on_open_existing=atacante)
    with pytest.raises(OSError, match='cambió entre la sustitución y la reapertura'):
        pt._restore_file_secure(backup, target, root, _win32=fake)
    assert estado['llamadas'] == 3
    # Sustituto intacto: primero las marcas (stat no lee), luego el
    # contenido (leerlo actualizaría su atime, pero ya se aseveró).
    assert _times(target) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert target.read_bytes() == b'sustituto\n'
    assert escondido.read_bytes() == b'respaldo\n'
    assert backup.read_bytes() == b'respaldo\n'
    assert _sin_temporales(root) == []
    assert fake._handles == {}


def test_h09a_restore_snapshot_win32_intercambio_en_reapertura_no_toca_sustituto(tmp_path):
    # Lo mismo en `_restore_snapshot_file` (rama Win32): el intercambio
    # entre el `replace()` y la reapertura final no recibe tiempos y la
    # restauración falla en cerrado con el respaldo intacto.
    root, backup, target = _escenario_restore(tmp_path)
    escondido = tmp_path / 'restaurado_original_escondido.txt'
    estado = {'llamadas': 0}

    def atacante():
        estado['llamadas'] += 1
        if estado['llamadas'] != 3:
            return
        os.rename(target, escondido)
        sustituto = target
        sustituto.write_bytes(b'sustituto\n')
        os.utime(sustituto, ns=(ATIME_SUSTITUTO, MTIME_SUSTITUTO))

    fake = _FakeWin32(on_open_existing=atacante)
    with pytest.raises(OSError, match='cambió entre la sustitución y la reapertura'):
        pt._restore_snapshot_file(backup, root, 'archivo.txt', target, True, fake)
    assert estado['llamadas'] == 3
    assert _times(target) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert target.read_bytes() == b'sustituto\n'
    assert escondido.read_bytes() == b'respaldo\n'
    assert backup.read_bytes() == b'respaldo\n'
    assert _sin_temporales(root) == []
    assert fake._handles == {}


def test_h09a_restore_file_win32_intercambio_del_temporal_no_toca_sustituto(tmp_path):
    # La otra ventana que cierra H-09A: entre la creación del temporal
    # y su reapertura para aplicarle la DACL (2ª llamada a
    # `open_existing`), el temporal se sustituye por OTRO archivo
    # regular de un solo enlace. La preparación debe fallar por
    # identidad SIN aplicar la DACL al sustituto, SIN borrarlo y SIN
    # sustituir el destino: el archivo viejo sigue intacto. El temporal
    # original sobrevive (renombrado por el atacante).
    root, backup, target = _escenario_restore(tmp_path)
    escondido = tmp_path / 'temporal_original_escondido.tmp'
    estado = {'llamadas': 0, 'sustituto': None}

    def atacante():
        estado['llamadas'] += 1
        if estado['llamadas'] != 2:
            return
        temps = list(root.glob('.mateo_tmp_*.tmp'))
        assert len(temps) == 1
        os.rename(temps[0], escondido)
        sustituto = temps[0]
        sustituto.write_bytes(b'sustituto\n')
        os.utime(sustituto, ns=(ATIME_SUSTITUTO, MTIME_SUSTITUTO))
        estado['sustituto'] = sustituto

    fake = _FakeWin32(on_open_existing=atacante)
    with pytest.raises(OSError, match='cambió entre la creación y la aplicación de la DACL'):
        pt._restore_file_secure(backup, target, root, _win32=fake)
    assert estado['llamadas'] == 2
    assert estado['sustituto'] is not None
    # El destino nunca se sustituyó.
    assert _times(target) == (ATIME_VIEJO, MTIME_VIEJO)
    assert target.read_bytes() == b'viejo\n'
    # El sustituto del temporal no se tocó ni se borró: sigue en la
    # ruta del temporal, con su contenido y sus marcas.
    assert _times(estado['sustituto']) == (ATIME_SUSTITUTO, MTIME_SUSTITUTO)
    assert estado['sustituto'].read_bytes() == b'sustituto\n'
    assert _sin_temporales(root) == [estado['sustituto']]
    assert escondido.read_bytes() == b'respaldo\n'
    assert backup.read_bytes() == b'respaldo\n'
    assert fake._handles == {}


def test_h09a_restore_file_win32_fallo_get_file_info_by_fd(tmp_path):
    # Si no se puede capturar la identidad del temporal (falla la
    # primitiva nueva), la restauración falla en cerrado y no deja
    # temporal ni toca el destino.
    root, backup, target = _escenario_restore(tmp_path)
    with pytest.raises(OSError):
        pt._restore_file_secure(backup, target, root,
                                _win32=_FakeWin32(fail={'file_info_by_fd'}))
    assert _times(target) == (ATIME_VIEJO, MTIME_VIEJO)
    assert target.read_bytes() == b'viejo\n'
    assert _sin_temporales(root) == []


# ------------------------------------------------- H-09B: DACL
def test_h09b_restore_file_win32_dacl_restaurada_es_la_del_respaldo(tmp_path):
    # La DACL del restaurado es la del respaldo (plantada
    # explícitamente), no la heredada de su directorio padre.
    root, backup, target = _escenario_restore(tmp_path)
    fake = _FakeWin32()
    _plantar_dacl(fake, backup, DACL_RESPALDO)
    assert _leer_dacl(fake, backup) == DACL_RESPALDO
    pt._restore_file_secure(backup, target, root, _win32=fake)
    assert _leer_dacl(fake, target) == DACL_RESPALDO
    assert _leer_dacl(fake, target) != _dacl_heredada(target)
    assert target.read_bytes() == b'respaldo\n'
    assert fake._handles == {}


def test_h09b_restore_snapshot_win32_dacl_restaurada_es_la_del_respaldo(tmp_path):
    # Lo mismo en `_restore_snapshot_file` (rama Win32).
    root, backup, target = _escenario_restore(tmp_path)
    fake = _FakeWin32()
    _plantar_dacl(fake, backup, DACL_RESPALDO)
    assert _leer_dacl(fake, backup) == DACL_RESPALDO
    pt._restore_snapshot_file(backup, root, 'archivo.txt', target, True, fake)
    assert _leer_dacl(fake, target) == DACL_RESPALDO
    assert _leer_dacl(fake, target) != _dacl_heredada(target)
    assert target.read_bytes() == b'respaldo\n'
    assert fake._handles == {}


def test_h09b_restore_file_win32_sin_dacl_explicita_restaura_la_del_respaldo(tmp_path):
    # Sin DACL explícita en el respaldo, el restaurado lleva la DACL
    # del respaldo (la heredada de SU padre, no la del padre del
    # destino): el cableado no inventa una DACL.
    root, backup, target = _escenario_restore(tmp_path)
    fake = _FakeWin32()
    dacl_respaldo = _leer_dacl(fake, backup)
    assert dacl_respaldo == _dacl_heredada(backup)
    pt._restore_file_secure(backup, target, root, _win32=fake)
    assert _leer_dacl(fake, target) == dacl_respaldo
    assert fake._handles == {}


def test_h09b_restore_file_win32_fallo_get_security_info_sin_crear_nada(tmp_path):
    # Si leer la DACL del respaldo falla, la restauración falla en
    # cerrado ANTES de crear el temporal: el destino queda intacto y
    # no queda ni un archivo parcial.
    root, backup, target = _escenario_restore(tmp_path)
    fake = _FakeWin32(fail={'get_security_info'})
    with pytest.raises(OSError):
        pt._restore_file_secure(backup, target, root, _win32=fake)
    assert _times(target) == (ATIME_VIEJO, MTIME_VIEJO)
    assert target.read_bytes() == b'viejo\n'
    assert backup.read_bytes() == b'respaldo\n'
    assert _sin_temporales(root) == []
    assert fake._handles == {}


def test_h09b_restore_snapshot_win32_fallo_get_security_info_sin_crear_nada(tmp_path):
    # Lo mismo en `_restore_snapshot_file` (rama Win32).
    root, backup, target = _escenario_restore(tmp_path)
    fake = _FakeWin32(fail={'get_security_info'})
    with pytest.raises(OSError):
        pt._restore_snapshot_file(backup, root, 'archivo.txt', target, True, fake)
    assert _times(target) == (ATIME_VIEJO, MTIME_VIEJO)
    assert target.read_bytes() == b'viejo\n'
    assert backup.read_bytes() == b'respaldo\n'
    assert _sin_temporales(root) == []
    assert fake._handles == {}


def test_h09b_restore_file_win32_fallo_set_security_info_sin_restauracion_parcial(tmp_path):
    # Si aplicar la DACL al temporal falla, la restauración falla en
    # cerrado y NO deja una restauración parcialmente aceptada (con la
    # DACL heredada del padre en vez de la del respaldo): el temporal
    # se borra por identificador y el destino NUNCA se sustituye.
    root, backup, target = _escenario_restore(tmp_path)
    fake = _FakeWin32()
    _plantar_dacl(fake, backup, DACL_RESPALDO)
    fake.fail.add('set_security_info')
    with pytest.raises(OSError):
        pt._restore_file_secure(backup, target, root, _win32=fake)
    assert _times(target) == (ATIME_VIEJO, MTIME_VIEJO)
    assert target.read_bytes() == b'viejo\n'
    fake.fail.discard('set_security_info')
    assert _leer_dacl(fake, target) == _dacl_heredada(target)
    assert _leer_dacl(fake, target) != DACL_RESPALDO
    assert backup.read_bytes() == b'respaldo\n'
    assert _sin_temporales(root) == []
    assert fake._handles == {}


def test_h09b_restore_snapshot_win32_fallo_set_security_info_sin_restauracion_parcial(tmp_path):
    # Lo mismo en `_restore_snapshot_file` (rama Win32).
    root, backup, target = _escenario_restore(tmp_path)
    fake = _FakeWin32()
    _plantar_dacl(fake, backup, DACL_RESPALDO)
    fake.fail.add('set_security_info')
    with pytest.raises(OSError):
        pt._restore_snapshot_file(backup, root, 'archivo.txt', target, True, fake)
    assert _times(target) == (ATIME_VIEJO, MTIME_VIEJO)
    assert target.read_bytes() == b'viejo\n'
    fake.fail.discard('set_security_info')
    assert _leer_dacl(fake, target) == _dacl_heredada(target)
    assert _leer_dacl(fake, target) != DACL_RESPALDO
    assert backup.read_bytes() == b'respaldo\n'
    assert _sin_temporales(root) == []
    assert fake._handles == {}


# ------------------------------------------------- Controles positivos
def test_h09_restore_file_win32_normal_conserva_contenido_modo_fechas_y_dacl(tmp_path):
    # Caso normal por la rama Windows: la restauración conserva
    # contenido, modo, mtime, atime y DACL del respaldo.
    root, backup, target = _escenario_restore(tmp_path)
    fake = _FakeWin32()
    _plantar_dacl(fake, backup, DACL_RESPALDO)
    pt._restore_file_secure(backup, target, root, _win32=fake)
    st = target.stat()
    assert st.st_mtime_ns == MTIME_RESPALDO
    assert st.st_atime_ns == ATIME_RESPALDO
    assert stat.S_IMODE(st.st_mode) == 0o640
    assert target.read_bytes() == b'respaldo\n'
    assert _leer_dacl(fake, target) == DACL_RESPALDO
    assert fake._handles == {}


def test_h09_restore_file_win32_destino_inexistente_lo_crea(tmp_path):
    # Si el destino no existe, la restauración lo crea con el contenido,
    # modo, marcas y DACL del respaldo.
    root, backup, target = _escenario_restore(tmp_path)
    target.unlink()
    fake = _FakeWin32()
    _plantar_dacl(fake, backup, DACL_RESPALDO)
    pt._restore_file_secure(backup, target, root, _win32=fake)
    st = target.stat()
    assert st.st_mtime_ns == MTIME_RESPALDO
    assert st.st_atime_ns == ATIME_RESPALDO
    assert stat.S_IMODE(st.st_mode) == 0o640
    assert target.read_bytes() == b'respaldo\n'
    assert _leer_dacl(fake, target) == DACL_RESPALDO
    assert fake._handles == {}


def test_h09_restore_file_posix_normal_conserva_contenido_modo_y_fechas(tmp_path):
    # Caso normal por la rama POSIX (sin backend Win32): la
    # restauración conserva contenido, modo, mtime y atime del
    # respaldo. En POSIX no hay DACL Win32 que transferir.
    root, backup, target = _escenario_restore(tmp_path)
    pt._restore_file_secure(backup, target, root)
    st = target.stat()
    assert st.st_mtime_ns == MTIME_RESPALDO
    assert st.st_atime_ns == ATIME_RESPALDO
    assert stat.S_IMODE(st.st_mode) == 0o640
    assert target.read_bytes() == b'respaldo\n'


def test_h09_restore_snapshot_win32_normal_conserva_contenido_modo_fechas_y_dacl(tmp_path):
    # Caso normal de `_restore_snapshot_file` por la rama Windows.
    root, backup, target = _escenario_restore(tmp_path)
    fake = _FakeWin32()
    _plantar_dacl(fake, backup, DACL_RESPALDO)
    pt._restore_snapshot_file(backup, root, 'archivo.txt', target, True, fake)
    st = target.stat()
    assert st.st_mtime_ns == MTIME_RESPALDO
    assert st.st_atime_ns == ATIME_RESPALDO
    assert stat.S_IMODE(st.st_mode) == 0o640
    assert target.read_bytes() == b'respaldo\n'
    assert _leer_dacl(fake, target) == DACL_RESPALDO
    assert fake._handles == {}


def test_h09_restore_snapshot_posix_normal_conserva_contenido_modo_y_fechas(tmp_path):
    # Caso normal de `_restore_snapshot_file` por la rama POSIX.
    root, backup, target = _escenario_restore(tmp_path)
    pt._restore_snapshot_file(backup, root, 'archivo.txt', target, False, None)
    st = target.stat()
    assert st.st_mtime_ns == MTIME_RESPALDO
    assert st.st_atime_ns == ATIME_RESPALDO
    assert stat.S_IMODE(st.st_mode) == 0o640
    assert target.read_bytes() == b'respaldo\n'


def test_h09_restore_snapshot_end_to_end_win32_restaura_contenido_y_dacl(tmp_path, monkeypatch):
    # End-to-end: `apply_changes` con backend Win32 respalda el archivo
    # (con su DACL, H-08B) y `restore_snapshot` lo devuelve con
    # contenido, modo, marcas Y DACL del respaldo. El cambio aplicado
    # pierde la DACL explícita (paso 3 de `apply_changes`, fuera del
    # alcance de H-09: ver docstring); lo que H-09 garantiza es que la
    # RESTAURACIÓN la devuelve.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    original = root / 'a.py'
    original.write_text('original a\n', encoding='utf-8')
    os.utime(original, ns=(ATIME_RESPALDO, MTIME_RESPALDO))
    os.chmod(original, 0o640)
    fake = _FakeWin32()
    _plantar_dacl(fake, original, DACL_RESPALDO)
    snapshot, _aplicados = apply_changes(
        root, [{'path': 'a.py', 'content': 'nuevo a\n'}], _win32=fake)
    assert original.read_text(encoding='utf-8') == 'nuevo a\n'
    assert _leer_dacl(fake, original) == _dacl_heredada(original)
    _raiz, restaurados = restore_snapshot(Path(snapshot).name, _win32=fake)
    assert 'a.py' in restaurados
    st = original.stat()
    assert st.st_mtime_ns == MTIME_RESPALDO
    assert st.st_atime_ns == ATIME_RESPALDO
    assert stat.S_IMODE(st.st_mode) == 0o640
    assert original.read_text(encoding='utf-8') == 'original a\n'
    assert _leer_dacl(fake, original) == DACL_RESPALDO
    assert fake._handles == {}
