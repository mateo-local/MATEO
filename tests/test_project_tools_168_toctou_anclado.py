"""Hallazgo 9 (1.6.8, MEDIA) — Ventanas TOCTOU restantes de Developer.

La re-verificación de la cadena de padres (1.6.7, A-04) dejaba una
ventana de microsegundos entre la última comprobación por ruta y el
`replace()`, reconocida en el propio código, y `restore_snapshot()`
tenía la misma clase de ventana (documentada como pendiente en 1.6.7).
El arreglo usa operaciones ancladas a descriptores ya abiertos:

* POSIX: el padre se abre con `openat` componente a componente
  (`_open_parent_chain_fd`, O_NOFOLLOW | O_DIRECTORY) y el temporal se
  crea y se renombra relativo a ese descriptor (`_create_temp_anchored` /
  `_rename_anchored`, renameat). Sustituir la ruta del padre después de
  abrirlo ya no desvía la escritura.
* Windows: la cadena se fija manteniendo abiertos los identificadores
  de cada componente (`_pin_parent_chain_win32`, compartición de solo
  lectura) durante el temporal y el `replace()`. `_FakeWin32` no modela
  el bloqueo por compartición, así que lo que se prueba aquí es el
  cableado (pin abierto durante el `replace()`, cerrado al terminar) y
  que un padre ya sustituido se rechaza al abrirlo; el pin en sí solo
  está verificado por código en Windows real.

Estos tests prueban la sustitución de directorios padre, no solo de
enlaces en el archivo final.
"""
import os
import stat
from pathlib import Path

import pytest

from core import project_tools as pt
from core.project_tools import (
    _FakeWin32,
    apply_changes,
    list_snapshots,
    restore_snapshot,
)


# --------------------------------------------- ayudas ancladas (POSIX)
def test_open_parent_chain_fd_devuelve_descriptor_util(tmp_path):
    root = tmp_path / 'proyecto'
    (root / 'sub' / 'deep').mkdir(parents=True)
    fd = pt._open_parent_chain_fd(root, 'sub/deep/a.py')
    try:
        temp = pt._create_temp_anchored(fd, b'contenido\n', 0o644)
        assert (root / 'sub' / 'deep' / temp).read_bytes() == b'contenido\n'
        pt._rename_anchored(fd, temp, 'a.py')
        assert (root / 'sub' / 'deep' / 'a.py').read_bytes() == b'contenido\n'
    finally:
        os.close(fd)


def test_open_parent_chain_fd_en_raiz(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    fd = pt._open_parent_chain_fd(root, 'a.py')
    try:
        temp = pt._create_temp_anchored(fd, b'raiz\n', 0o644)
        assert (root / temp).read_bytes() == b'raiz\n'
    finally:
        os.close(fd)


def test_open_parent_chain_fd_crea_los_que_faltan(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    fd = pt._open_parent_chain_fd(root, 'nuevo/deep/a.py', create_missing=True)
    try:
        assert (root / 'nuevo' / 'deep').is_dir()
        temp = pt._create_temp_anchored(fd, b'x\n', 0o644)
        assert (root / 'nuevo' / 'deep' / temp).read_bytes() == b'x\n'
    finally:
        os.close(fd)


def test_open_parent_chain_fd_rechaza_padre_enlazado(tmp_path):
    root = tmp_path / 'proyecto'
    (root / 'sub').mkdir(parents=True)
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (root / 'sub').rmdir()
    (root / 'sub').symlink_to(fuera, target_is_directory=True)
    with pytest.raises(OSError, match='enlace'):
        pt._open_parent_chain_fd(root, 'sub/a.py')
    assert list(fuera.iterdir()) == []


def test_open_parent_chain_fd_rechaza_padre_convertido_en_archivo(tmp_path):
    root = tmp_path / 'proyecto'
    (root / 'sub').mkdir(parents=True)
    (root / 'sub').rmdir()
    (root / 'sub').write_text('ya no es un directorio\n', encoding='utf-8')
    with pytest.raises(OSError, match='ya no es un directorio'):
        pt._open_parent_chain_fd(root, 'sub/a.py')


def test_rename_anchored_ignora_la_sustitucion_de_la_ruta(tmp_path):
    # La prueba central del arreglo: el descriptor del padre se abre
    # ANTES de que el atacante sustituya la ruta, y el renombrado cae
    # igualmente en el directorio real.
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    fd = pt._open_parent_chain_fd(root, 'sub/a.py')
    try:
        temp = pt._create_temp_anchored(fd, b'nuevo\n', 0o644)
        os.rename(sub, root / 'sub_real')
        os.symlink(fuera, sub, target_is_directory=True)
        pt._rename_anchored(fd, temp, 'a.py')
    finally:
        os.close(fd)
    assert (root / 'sub_real' / 'a.py').read_bytes() == b'nuevo\n'
    assert list(fuera.iterdir()) == []


def test_create_temp_anchored_no_pisa_archivos_existentes(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    fd = pt._open_parent_chain_fd(root, 'a.py')
    try:
        primero = pt._create_temp_anchored(fd, b'uno\n', 0o644)
        segundo = pt._create_temp_anchored(fd, b'dos\n', 0o644)
        assert primero != segundo
        assert (root / primero).read_bytes() == b'uno\n'
        assert (root / segundo).read_bytes() == b'dos\n'
    finally:
        os.close(fd)


# --------------------------------------------- apply_changes anclado
def _intercambia_padre_en_rename(monkeypatch, sub, fuera):
    """Parchea `os.rename` para que, en la primera llamada con `dir_fd`
    (el renameat de la sustitución anclada), el directorio padre se
    sustituya por un enlace a `fuera` JUSTO ANTES de renombrar. Simula
    al atacante local que cambia el padre entre la verificación y la
    sustitución."""
    original_rename = os.rename
    llamadas = {'n': 0}

    def con_intercambio(src, dst, *, src_dir_fd=None, dst_dir_fd=None):
        if src_dir_fd is not None:
            llamadas['n'] += 1
            if llamadas['n'] == 1:
                original_rename(sub, sub.with_name(sub.name + '_real'))
                os.symlink(fuera, sub, target_is_directory=True)
        return original_rename(src, dst, src_dir_fd=src_dir_fd,
                               dst_dir_fd=dst_dir_fd)

    monkeypatch.setattr(os, 'rename', con_intercambio)
    return llamadas


def test_apply_sustitucion_anclada_si_padre_cambia_durante_el_rename(tmp_path, monkeypatch):
    # Con la verificación por ruta sola, este intercambio desviaría la
    # escritura a `fuera`; con el renameat anclado, cae en el real.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    (sub / 'a.py').write_text('original a\n', encoding='utf-8')
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    _intercambia_padre_en_rename(monkeypatch, sub, fuera)
    snapshot, written = apply_changes(root, [{'path': 'sub/a.py', 'content': 'nuevo a\n'}])
    assert written == ['sub/a.py']
    assert (root / 'sub_real' / 'a.py').read_text(encoding='utf-8') == 'nuevo a\n'
    assert list(fuera.iterdir()) == []
    assert len(list_snapshots()) == 1
    assert (snapshot / 'sub' / 'a.py').read_text(encoding='utf-8') == 'original a\n'


def test_apply_rolls_back_when_anchored_rename_fails_midway(tmp_path, monkeypatch):
    # Equivalente al test clásico de rollback, pero inyectando el fallo
    # en el nuevo primitivo (`_rename_anchored`, renameat) en vez de en
    # `Path.replace`, que la sustitución anclada ya no usa en POSIX.
    # Fallar al modificar el tercer archivo de cinco revierte los dos
    # anteriores y deja intacto el proyecto.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    names = [f'mod{i}.py' for i in range(5)]
    for name in names:
        (root / name).write_text(f'original {name}\n', encoding='utf-8')
    changes = [{'path': name, 'content': f'modificado {name}\n'} for name in names]

    original_rename = pt._rename_anchored
    calls = {'n': 0}

    def failing_rename(parent_fd, temp_name, target_name):
        calls['n'] += 1
        if calls['n'] == 3:
            raise OSError('fallo simulado al escribir')
        return original_rename(parent_fd, temp_name, target_name)

    monkeypatch.setattr(pt, '_rename_anchored', failing_rename)
    try:
        apply_changes(root, changes)
    except OSError as exc:
        assert 'fallo simulado' in str(exc)
    else:
        raise AssertionError('Debería haber fallado al escribir el tercer archivo')

    for name in names:
        assert (root / name).read_text(encoding='utf-8') == f'original {name}\n'
    assert not list(root.rglob('.mateo_tmp_*'))
    assert list_snapshots() == []


def test_apply_aborta_si_padre_es_enlace_antes_de_aplicar(tmp_path, monkeypatch):
    # Padre ya sustituido antes de empezar: `_safe_target` lo detecta al
    # validar y no se toca nada.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    (sub / 'a.py').write_text('original a\n', encoding='utf-8')
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'a.py').write_text('SECRETO\n', encoding='utf-8')
    os.rename(sub, root / 'sub_real')
    os.symlink(fuera, sub, target_is_directory=True)
    with pytest.raises(ValueError, match='fuera del proyecto'):
        apply_changes(root, [{'path': 'sub/a.py', 'content': 'nuevo a\n'}])
    assert (fuera / 'a.py').read_text(encoding='utf-8') == 'SECRETO\n'
    assert (root / 'sub_real' / 'a.py').read_text(encoding='utf-8') == 'original a\n'
    assert list_snapshots() == []


# --------------------------------------------- restore_snapshot anclado
def test_restore_snapshot_anclado_si_padre_cambia_durante_el_rename(tmp_path, monkeypatch):
    # La ventana pendiente de 1.6.7, cerrada: el padre se sustituye
    # durante la restauración y el contenido vuelve al directorio real.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    (sub / 'a.py').write_text('original a\n', encoding='utf-8')
    apply_changes(root, [{'path': 'sub/a.py', 'content': 'nuevo a\n'}])
    assert (sub / 'a.py').read_text(encoding='utf-8') == 'nuevo a\n'
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    _intercambia_padre_en_rename(monkeypatch, sub, fuera)
    _, restaurados = restore_snapshot(list_snapshots()[0]['id'])
    assert restaurados == ['sub/a.py']
    assert (root / 'sub_real' / 'a.py').read_text(encoding='utf-8') == 'original a\n'
    assert list(fuera.iterdir()) == []


def test_restore_snapshot_aborta_si_padre_es_enlace_antes(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    (sub / 'a.py').write_text('original a\n', encoding='utf-8')
    apply_changes(root, [{'path': 'sub/a.py', 'content': 'nuevo a\n'}])
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'a.py').write_text('SECRETO\n', encoding='utf-8')
    os.rename(sub, root / 'sub_real')
    os.symlink(fuera, sub, target_is_directory=True)
    with pytest.raises(ValueError, match='fuera del proyecto'):
        restore_snapshot(list_snapshots()[0]['id'])
    assert (fuera / 'a.py').read_text(encoding='utf-8') == 'SECRETO\n'
    assert (root / 'sub_real' / 'a.py').read_text(encoding='utf-8') == 'nuevo a\n'


def test_restore_snapshot_restaura_y_borra_creados(tmp_path, monkeypatch):
    # Regresión de la reescritura: la restauración anclada sigue
    # devolviendo los modificados y borrando los creados.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    (root / 'sub').mkdir(parents=True)
    (root / 'a.py').write_text('original a\n', encoding='utf-8')
    (root / 'sub' / 'b.py').write_text('original b\n', encoding='utf-8')
    apply_changes(root, [{'path': 'a.py', 'content': 'nuevo a\n'},
                       {'path': 'sub/b.py', 'content': 'nuevo b\n'},
                       {'path': 'sub/nuevo.py', 'content': 'print(9)\n'}])
    assert (root / 'a.py').read_text(encoding='utf-8') == 'nuevo a\n'
    assert (root / 'sub' / 'nuevo.py').exists()
    _, restaurados = restore_snapshot(list_snapshots()[0]['id'])
    assert sorted(restaurados) == ['a.py', 'sub/b.py', 'sub/nuevo.py']
    assert (root / 'a.py').read_text(encoding='utf-8') == 'original a\n'
    assert (root / 'sub' / 'b.py').read_text(encoding='utf-8') == 'original b\n'
    assert not (root / 'sub' / 'nuevo.py').exists()


def test_restore_snapshot_recrea_padres_que_faltan(tmp_path, monkeypatch):
    # Si el directorio padre se borró tras aplicar, la restauración lo
    # recrea (create_missing anclado) en vez de fallar.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    (root / 'sub' / 'deep').mkdir(parents=True)
    (root / 'sub' / 'deep' / 'a.py').write_text('original a\n', encoding='utf-8')
    apply_changes(root, [{'path': 'sub/deep/a.py', 'content': 'nuevo a\n'}])
    import shutil
    shutil.rmtree(root / 'sub')
    _, restaurados = restore_snapshot(list_snapshots()[0]['id'])
    assert restaurados == ['sub/deep/a.py']
    assert (root / 'sub' / 'deep' / 'a.py').read_text(encoding='utf-8') == 'original a\n'


def test_delete_snapshot_created_no_borra_fuera_si_padre_es_enlace(tmp_path):
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'nuevo.py').write_text('NO TOCAR\n', encoding='utf-8')
    os.rename(sub, root / 'sub_real')
    os.symlink(fuera, sub, target_is_directory=True)
    # El borrado se llama con el destino sin resolver (lo que haría el
    # llamador tras `_safe_target` es otra historia: aquí se prueba que
    # la apertura anclada rechaza el enlace antes de borrar nada).
    with pytest.raises(OSError, match='enlace'):
        pt._delete_snapshot_created(root, 'sub/nuevo.py', root / 'sub' / 'nuevo.py',
                                    False, None)
    assert (fuera / 'nuevo.py').read_text(encoding='utf-8') == 'NO TOCAR\n'


def test_delete_snapshot_created_devuelve_false_si_no_hay_padre(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    assert pt._delete_snapshot_created(root, 'sub/nuevo.py', root / 'sub' / 'nuevo.py',
                                       False, None) is False


# --------------------------------------------- rama Windows (simulada)
def test_win32_pin_rechaza_padre_enlazado_y_no_deja_identificadores(tmp_path):
    root = tmp_path / 'proyecto'
    root.mkdir()
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (root / 'sub').symlink_to(fuera, target_is_directory=True)
    fake = _FakeWin32()
    with pytest.raises(OSError, match='reparse point'):
        pt._pin_parent_chain_win32(root, ('sub',), fake)
    assert fake._handles == {}  # no deja identificadores abiertos


def test_win32_pin_acepta_directorios_reales(tmp_path):
    root = tmp_path / 'proyecto'
    (root / 'sub' / 'deep').mkdir(parents=True)
    fake = _FakeWin32()
    handles = pt._pin_parent_chain_win32(root, ('sub', 'deep'), fake)
    assert len(handles) == 2
    assert len(fake._handles) == 2
    pt._close_win32_handles(fake, handles)
    assert fake._handles == {}


def test_win32_apply_mantiene_el_pin_durante_el_replace(tmp_path, monkeypatch):
    # El simulador no modela el bloqueo por compartición de Windows, así
    # que lo que se prueba es el cableado: el pin se abre antes del
    # `replace()`, sigue abierto DURANTE el `replace()` y se cierra al
    # terminar. El pin en sí solo está verificado por código.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    (sub / 'a.py').write_text('original a\n', encoding='utf-8')
    fake = _FakeWin32()
    original_replace = Path.replace
    abiertos_en_replace = []

    def replace_con_registro(self, target):
        abiertos_en_replace.append(len(fake._handles))
        return original_replace(self, target)

    monkeypatch.setattr(Path, 'replace', replace_con_registro)
    snapshot, written = apply_changes(root, [{'path': 'sub/a.py', 'content': 'nuevo a\n'}],
                                      _win32=fake)
    assert written == ['sub/a.py']
    assert (sub / 'a.py').read_text(encoding='utf-8') == 'nuevo a\n'
    assert abiertos_en_replace == [1]  # el pin de `sub`, abierto
    assert fake._handles == {}  # todos cerrados al terminar


def test_win32_restore_restaura_y_borra_creados(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    (root / 'sub').mkdir(parents=True)
    (root / 'a.py').write_text('original a\n', encoding='utf-8')
    fake = _FakeWin32()
    apply_changes(root, [{'path': 'a.py', 'content': 'nuevo a\n'},
                       {'path': 'sub/nuevo.py', 'content': 'print(9)\n'}],
                  _win32=fake)
    assert (root / 'sub' / 'nuevo.py').exists()
    _, restaurados = restore_snapshot(list_snapshots()[0]['id'], _win32=fake)
    assert sorted(restaurados) == ['a.py', 'sub/nuevo.py']
    assert (root / 'a.py').read_text(encoding='utf-8') == 'original a\n'
    assert not (root / 'sub' / 'nuevo.py').exists()
    assert fake._handles == {}


def test_win32_restore_no_escribe_fuera_si_padre_es_enlace(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    sub = root / 'sub'
    sub.mkdir(parents=True)
    (sub / 'a.py').write_text('original a\n', encoding='utf-8')
    fake = _FakeWin32()
    apply_changes(root, [{'path': 'sub/a.py', 'content': 'nuevo a\n'}], _win32=fake)
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'a.py').write_text('SECRETO\n', encoding='utf-8')
    os.rename(sub, root / 'sub_real')
    os.symlink(fuera, sub, target_is_directory=True)
    with pytest.raises(ValueError, match='fuera del proyecto'):
        restore_snapshot(list_snapshots()[0]['id'], _win32=fake)
    assert (fuera / 'a.py').read_text(encoding='utf-8') == 'SECRETO\n'
    assert (root / 'sub_real' / 'a.py').read_text(encoding='utf-8') == 'nuevo a\n'
