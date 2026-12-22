"""Hallazgos 1.6.7 (agente 3) — TOCTOU en la escritura y en la lectura.

A-04 (ALTA): `_safe_target()` valida la ruta una vez, al validar los
cambios; después `apply_changes()` crea temporales en `target.parent` y
hace `replace()` sin volver a mirar. Si un directorio padre se convierte
en enlace (POSIX) o en junction / reparse point (Windows) entre medias,
la sustitución escribiría fuera del proyecto. El arreglo re-verifica la
cadena completa de padres JUSTO ANTES de crear cada temporal y JUSTO
ANTES de cada `replace()` (`_verify_parent_chain`); si alguno cambió, se
aborta con rollback y no se escribe nada fuera. Estos tests prueban la
sustitución de directorios padre, no solo de enlaces en el archivo final.

Limitación de TOCTOU de lectura (apdo. 1.4): la rama Windows abría con
FILE_SHARE_WRITE | FILE_SHARE_DELETE y la re-verificación tras leer solo
miraba la identidad (volumen + índice), que no cambia si otro proceso
modifica el contenido in situ. Ahora la apertura comparte solo lectura
y se comprueban tamaño y última escritura antes y después de leer (en
ambas ramas); si cambian, la lectura se rechaza.

La rama Windows real no se puede probar en esta VM Linux: los tests de
`_FakeWin32` ejercen la lógica (qué acepta, qué rechaza, qué modo de
compartición pide); el comportamiento del Win32 real en Windows solo
está verificado por código. La rama POSIX sí se prueba de verdad, con
escritores reales durante la lectura.
"""
import os
import stat
import threading
from pathlib import Path

import pytest

from core import project_tools as pt
from core.project_tools import _FakeWin32, apply_changes, list_snapshots


# ------------------------------------------------------- _verify_parent_chain
def test_verify_parent_chain_acepta_directorios_reales(tmp_path):
    root = tmp_path / 'proyecto'
    (root / 'sub' / 'deep').mkdir(parents=True)
    pt._verify_parent_chain(root, 'sub/deep/archivo.py')
    pt._verify_parent_chain(root, 'archivo.py')  # en la raíz: sin padres


def test_verify_parent_chain_rechaza_padre_enlazado(tmp_path):
    root = tmp_path / 'proyecto'
    (root / 'sub').mkdir(parents=True)
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'secreto.py').write_bytes(b'SECRETO\n')
    # El padre existe, pero es un enlace que apunta fuera.
    (root / 'sub').rmdir()
    (root / 'sub').symlink_to(fuera, target_is_directory=True)
    with pytest.raises(OSError, match='enlace'):
        pt._verify_parent_chain(root, 'sub/archivo.py')
    assert (fuera / 'secreto.py').read_bytes() == b'SECRETO\n'


def test_verify_parent_chain_rechaza_padre_convertido_en_archivo(tmp_path):
    root = tmp_path / 'proyecto'
    (root / 'sub').mkdir(parents=True)
    (root / 'sub').rmdir()
    (root / 'sub').write_text('ya no es un directorio\n', encoding='utf-8')
    with pytest.raises(OSError, match='ya no es un directorio'):
        pt._verify_parent_chain(root, 'sub/archivo.py')


def test_verify_parent_chain_rechaza_padre_inexistente(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    with pytest.raises(OSError, match='No se puede verificar'):
        pt._verify_parent_chain(root, 'sub/archivo.py')


def test_verify_parent_chain_win32_acepta_directorios_reales(tmp_path):
    root = tmp_path / 'proyecto'
    (root / 'sub' / 'deep').mkdir(parents=True)
    fake = _FakeWin32()
    pt._verify_parent_chain(root, 'sub/deep/archivo.py', _win32=fake)
    assert fake._handles == {}  # no deja identificadores abiertos


def test_verify_parent_chain_win32_rechaza_padre_enlazado(tmp_path):
    # En Windows el padre sería un junction (reparse point); aquí un
    # enlace simbólico, que el simulador trata igual.
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (root / 'sub').symlink_to(fuera, target_is_directory=True)
    with pytest.raises(OSError, match='reparse point'):
        pt._verify_parent_chain(root, 'sub/archivo.py', _win32=_FakeWin32())


def test_verify_parent_chain_win32_rechaza_padre_fuera_via_enlace(tmp_path):
    # Archivo normal cuya ruta pasa por un directorio enlazado fuera: la
    # ruta final del padre queda fuera del proyecto y se rechaza.
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'deep').mkdir()
    (root / 'sub').symlink_to(fuera, target_is_directory=True)
    with pytest.raises(OSError):
        pt._verify_parent_chain(root, 'sub/deep/archivo.py', _win32=_FakeWin32())


# ------------------------------------------------- apply_changes: A-04 real
def _intercambia_padre_a_mitad(monkeypatch, sub, fuera, en_llamada):
    """Parchea `pt._verify_parent_chain` para que, en la llamada N, el
    directorio `sub` se sustituya por un enlace a `fuera` JUSTO ANTES de
    verificar. Simula al atacante local que cambia el padre entre la
    validación y la sustitución. Devuelve el contador de llamadas."""
    original = pt._verify_parent_chain
    llamadas = {'n': 0}

    def con_intercambio(root, rel, _win32=None):
        llamadas['n'] += 1
        if llamadas['n'] == en_llamada:
            os.rename(sub, sub.with_name(sub.name + '_real'))
            os.symlink(fuera, sub, target_is_directory=True)
        return original(root, rel, _win32=_win32)

    monkeypatch.setattr(pt, '_verify_parent_chain', con_intercambio)
    return llamadas


def test_apply_aborta_si_padre_cambia_antes_del_primer_replace(tmp_path, monkeypatch):
    # El intercambio ocurre en la verificación del paso 4 del primer
    # archivo: no se ha aplicado nada todavía.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    (sub / 'a.py').write_text('original a\n', encoding='utf-8')
    (sub / 'b.py').write_text('original b\n', encoding='utf-8')
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    # Llamadas: paso 3 verifica a (1) y b (2); paso 4 verifica a (3).
    _intercambia_padre_a_mitad(monkeypatch, sub, fuera, en_llamada=3)
    with pytest.raises(OSError, match='enlace'):
        apply_changes(root, [{'path': 'sub/a.py', 'content': 'nuevo a\n'},
                           {'path': 'sub/b.py', 'content': 'nuevo b\n'}])
    # Nada se escribió fuera y los archivos siguen como estaban.
    assert list(fuera.iterdir()) == []
    real = root / 'sub_real'
    assert (real / 'a.py').read_text(encoding='utf-8') == 'original a\n'
    assert (real / 'b.py').read_text(encoding='utf-8') == 'original b\n'
    assert list_snapshots() == []


def test_apply_aborta_a_mitad_y_el_rollback_no_escribe_fuera(tmp_path, monkeypatch):
    # El intercambio ocurre en la verificación del paso 4 del SEGUNDO
    # archivo: el primero ya se aplicó y hay que revertirlo. El rollback
    # NO debe escribir a través del padre enlazado: se registra el
    # problema, se conserva el snapshot para restaurar a mano y fuera no
    # aparece nada.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    (sub / 'a.py').write_text('original a\n', encoding='utf-8')
    (sub / 'b.py').write_text('original b\n', encoding='utf-8')
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    # Llamadas: paso 3 verifica a (1) y b (2); paso 4 verifica a (3),
    # sustituye a, verifica b (4) -> intercambio.
    _intercambia_padre_a_mitad(monkeypatch, sub, fuera, en_llamada=4)
    with pytest.raises(RuntimeError, match='reversión'):
        apply_changes(root, [{'path': 'sub/a.py', 'content': 'nuevo a\n'},
                           {'path': 'sub/b.py', 'content': 'nuevo b\n'}])
    # Fuera no se escribió NADA (ni el contenido nuevo ni el original).
    assert list(fuera.iterdir()) == []
    # El snapshot se conserva: el rollback no pudo restaurar a.py porque
    # su padre sigue siendo un enlace.
    snapshots = list_snapshots()
    assert len(snapshots) == 1
    snapshot_dir = pt.DATA / 'snapshots' / snapshots[0]['id']
    assert (snapshot_dir / 'sub' / 'a.py').read_text(encoding='utf-8') == 'original a\n'
    # El archivo aplicado quedó con el contenido nuevo en el directorio
    # real (no se pudo revertir por el enlace); b.py ni se tocó.
    real = root / 'sub_real'
    assert (real / 'a.py').read_text(encoding='utf-8') == 'nuevo a\n'
    assert (real / 'b.py').read_text(encoding='utf-8') == 'original b\n'


def test_apply_aborta_si_padre_cambia_antes_del_primer_replace_win32(tmp_path, monkeypatch):
    # Misma escena que el primer test, por la rama Windows (simulada):
    # el padre se convierte en reparse point antes del primer replace.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    (sub / 'a.py').write_text('original a\n', encoding='utf-8')
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    # Con UN solo archivo: paso 3 verifica a (1); paso 4 verifica a (2).
    _intercambia_padre_a_mitad(monkeypatch, sub, fuera, en_llamada=2)
    fake = _FakeWin32()
    with pytest.raises(OSError, match='reparse point'):
        apply_changes(root, [{'path': 'sub/a.py', 'content': 'nuevo a\n'}],
                      _win32=fake)
    assert list(fuera.iterdir()) == []
    real = root / 'sub_real'
    assert (real / 'a.py').read_text(encoding='utf-8') == 'original a\n'
    assert list_snapshots() == []


# --------------------------------------------------- estabilidad de la lectura
def test_posix_stability_key_cambia_con_tamano_y_mtime(tmp_path):
    target = tmp_path / 'a.py'
    target.write_bytes(b'12345')
    antes = pt._posix_stability_key(os.stat(target))
    target.write_bytes(b'123456789')
    despues = pt._posix_stability_key(os.stat(target))
    assert antes != despues
    assert antes[:2] == despues[:2]  # misma identidad, distinta versión


def test_read_bytes_secure_rechaza_si_el_archivo_cambia_mientras_se_lee(tmp_path):
    # Un escritor real añade bytes en bucle mientras se lee un archivo
    # grande: la lectura debe rechazar el contenido a medias, no
    # devolverlo. El escritor está ACOTADO (1 KB cada 2 ms, máximo 1 MB):
    # sin cota, en tmpfs llenaría el disco antes de que la lectura
    # terminara. El escritor no para hasta que la lectura termina.
    target = tmp_path / 'grande.bin'
    target.write_bytes(b'x' * (8 * 1024 * 1024))
    stop = threading.Event()

    def escritor():
        total = 0
        with target.open('ab') as handle:
            while not stop.is_set() and total < 1024 * 1024:
                handle.write(b'y' * 1024)
                handle.flush()
                total += 1024
                stop.wait(0.002)

    hilo = threading.Thread(target=escritor)
    hilo.start()
    try:
        with pytest.raises(OSError, match='cambió durante la lectura'):
            pt._read_bytes_secure(target, tmp_path)
    finally:
        stop.set()
        hilo.join()


def test_read_bytes_secure_acepta_si_el_archivo_no_cambia(tmp_path):
    target = tmp_path / 'grande.bin'
    target.write_bytes(b'x' * (1024 * 1024))
    assert pt._read_bytes_secure(target, tmp_path) == b'x' * (1024 * 1024)


def test_win32_rechaza_si_el_archivo_crece_mientras_se_lee(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'main.py'
    target.write_bytes(b'print(1)\n')
    llamadas = {'n': 0}

    def crece():
        # Simula que otro proceso añade bytes durante la lectura.
        llamadas['n'] += 1
        if llamadas['n'] == 1:
            with target.open('ab') as handle:
                handle.write(b'# anadido durante la lectura\n')

    fake = _FakeWin32(on_read=crece)
    with pytest.raises(OSError, match='cambió durante la lectura'):
        pt._read_bytes_secure(target, root, _win32=fake)
    assert llamadas['n'] >= 1


def test_win32_rechaza_si_el_archivo_cambia_sin_crecer(tmp_path):
    # Misma longitud, contenido distinto y marca de tiempo forzada a otro
    # valor: la identidad no cambia, pero el tamaño/marca sí lo detectan.
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'main.py'
    target.write_bytes(b'print(1)\n')
    llamadas = {'n': 0}

    def reescribe():
        llamadas['n'] += 1
        if llamadas['n'] == 1:
            target.write_bytes(b'print(2)\n')  # mismo tamaño: 9 bytes
            info = os.stat(target)
            os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000))

    fake = _FakeWin32(on_read=reescribe)
    with pytest.raises(OSError, match='cambió durante la lectura'):
        pt._read_bytes_secure(target, root, _win32=fake)
    assert llamadas['n'] >= 1


def test_win32_lectura_pide_solo_comparticion_de_lectura(tmp_path):
    # La apertura ya no comparte escritura ni borrado: un escritor no
    # puede abrir el archivo mientras se lee (1.6.7, apdo. 1.4).
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'main.py'
    target.write_bytes(b'print(1)\n')
    fake = _FakeWin32()
    assert pt._read_bytes_secure(target, root, _win32=fake) == b'print(1)\n'
    assert fake.last_share == pt._WIN32_FILE_SHARE_READ
    assert not fake.last_share & pt._WIN32_FILE_SHARE_WRITE
    assert not fake.last_share & pt._WIN32_FILE_SHARE_DELETE


def test_win32_clave_de_estabilidad_cubre_identidad_y_version(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    target = root / 'main.py'
    target.write_bytes(b'print(1)\n')
    fake = _FakeWin32()
    handle = fake.open(str(target), open_reparse_point=True)
    try:
        info = fake.get_file_info(handle)
    finally:
        fake.close(handle)
    clave = pt._win32_stability_key(info)
    assert clave[3] == len(b'print(1)\n')  # tamaño
    assert clave[4] > 0  # última escritura
