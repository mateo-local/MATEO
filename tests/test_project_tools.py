"""Pruebas del flujo de cambios del modo Developer.

El punto clave es la tolerancia al JSON: un modelo de 3B rara vez devuelve
JSON perfecto, y antes cualquier imperfección hacía que el usuario viera
"La respuesta no contiene cambios JSON válidos" aunque el trabajo estuviera
bien hecho.
"""
import json
from pathlib import Path

import pytest

import core.project_tools as pt
from core.project_tools import (ProjectIndex, apply_changes, list_snapshots,
                                parse_changes, preview_changes, restore_snapshot)


# ------------------------------------------------------------------ parseo
def test_parse_plain_fenced_json():
    changes = parse_changes('```json\n{"changes":[{"path":"a.py","content":"x"}]}\n```')
    assert changes == [{'path': 'a.py', 'content': 'x'}]


def test_parse_tolerates_raw_newlines_inside_strings():
    # El fallo más habitual: saltos de línea reales dentro de `content`.
    text = '```json\n{"changes":[{"path":"a.py","content":"linea1\nlinea2"}]}\n```'
    changes = parse_changes(text)
    assert changes[0]['path'] == 'a.py'
    assert 'linea1' in changes[0]['content'] and 'linea2' in changes[0]['content']


def test_parse_tolerates_surrounding_prose():
    text = 'Claro, aquí tienes los cambios:\n```json\n{"changes":[{"path":"b.py","content":"y"}]}\n```\nEspero que sirva.'
    assert parse_changes(text)[0]['path'] == 'b.py'


def test_parse_tolerates_trailing_comma():
    assert parse_changes('{"changes":[{"path":"a.py","content":"x"},]}')[0]['path'] == 'a.py'
    assert parse_changes('{"changes":[{"path":"a.py","content":"x"}],}')[0]['path'] == 'a.py'


def test_parse_accepts_bare_list():
    assert parse_changes('[{"path":"a.py","content":"x"}]')[0]['path'] == 'a.py'


def test_parse_accepts_single_change_without_wrapper():
    assert parse_changes('{"path":"a.py","content":"x"}')[0]['path'] == 'a.py'


def test_parse_accepts_spanish_keys():
    changes = parse_changes('{"cambios":[{"ruta":"a.py","contenido":"x"}]}')
    assert changes == [{'path': 'a.py', 'content': 'x'}]


def test_parse_ignores_entries_without_path():
    changes = parse_changes('{"changes":[{"content":"sin ruta"},{"path":"ok.py","content":"x"}]}')
    assert len(changes) == 1


def test_parse_rejects_empty_response():
    for value in ('', '   ', None):
        try:
            parse_changes(value)
        except ValueError:
            pass
        else:
            raise AssertionError('Se aceptó una respuesta vacía')


def test_parse_rejects_response_without_changes():
    for value in ('no hay json aquí', '{"changes":[]}', '{"summary":"nada"}'):
        try:
            parse_changes(value)
        except ValueError:
            pass
        else:
            raise AssertionError(f'Se aceptó una respuesta sin cambios: {value!r}')


def test_parse_error_mentions_how_to_retry():
    try:
        parse_changes('texto sin json')
    except ValueError as exc:
        assert 'Generar cambios' in str(exc)
    else:
        raise AssertionError('Debería haber lanzado')


# ------------------------------------------------------------------ diff
def test_preview_reports_summary(tmp_path):
    (tmp_path / 'main.py').write_text('print(1)\n', encoding='utf-8')
    changes = [{'path': 'main.py', 'content': 'print(2)\n'},
               {'path': 'nuevo.py', 'content': 'print(3)\n'}]
    diff = preview_changes(tmp_path, changes)
    assert '1 archivo(s) nuevo(s)' in diff
    assert '1 modificado(s)' in diff
    assert '-print(1)' in diff


def test_preview_returns_empty_when_nothing_changes(tmp_path):
    (tmp_path / 'main.py').write_text('print(1)\n', encoding='utf-8')
    assert preview_changes(tmp_path, [{'path': 'main.py', 'content': 'print(1)\n'}]) == ''


def test_preview_blocks_path_escape(tmp_path):
    for bad in ('../fuera.py', '/etc/passwd', 'a/../../fuera.py'):
        try:
            preview_changes(tmp_path, [{'path': bad, 'content': 'x'}])
        except ValueError:
            pass
        else:
            raise AssertionError(f'Se aceptó una ruta fuera del proyecto: {bad}')


# ------------------------------------------------------------------ aplicar
def test_apply_writes_files_and_creates_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'main.py').write_text('print(1)\n', encoding='utf-8')

    snapshot, written = apply_changes(root, [{'path': 'main.py', 'content': 'print(2)\n'}])

    assert written == ['main.py']
    assert (root / 'main.py').read_text(encoding='utf-8') == 'print(2)\n'
    assert (snapshot / 'main.py').read_text(encoding='utf-8') == 'print(1)\n'
    manifest = json.loads((snapshot / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['files'][0]['action'] == 'modified'


def test_apply_skips_identical_content(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'main.py').write_text('print(1)\n', encoding='utf-8')

    snapshot, written = apply_changes(root, [{'path': 'main.py', 'content': 'print(1)\n'}])
    assert snapshot is None
    assert written == []
    # No se deja una carpeta de respaldo vacía por el camino.
    assert not (tmp_path / 'data' / 'snapshots').exists() or not list((tmp_path / 'data' / 'snapshots').iterdir())


def test_apply_rejects_empty_content(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'main.py').write_text('print(1)\n', encoding='utf-8')

    try:
        apply_changes(root, [{'path': 'main.py', 'content': '   '}])
    except ValueError as exc:
        assert 'vacío' in str(exc)
    else:
        raise AssertionError('Se aceptó vaciar un archivo')
    # El archivo original queda intacto.
    assert (root / 'main.py').read_text(encoding='utf-8') == 'print(1)\n'


def test_apply_is_all_or_nothing_when_a_path_is_invalid(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'bueno.py').write_text('original\n', encoding='utf-8')

    changes = [{'path': 'bueno.py', 'content': 'modificado\n'},
               {'path': '../malo.py', 'content': 'x'}]
    try:
        apply_changes(root, changes)
    except ValueError:
        pass
    else:
        raise AssertionError('Debería haber rechazado la ruta peligrosa')

    # El primer archivo NO debe haberse tocado: la validación va antes de escribir.
    assert (root / 'bueno.py').read_text(encoding='utf-8') == 'original\n'


def test_apply_creates_new_files(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    _, written = apply_changes(root, [{'path': 'sub/nuevo.py', 'content': 'print(3)\n'}])
    # str(Path) usa el separador de la plataforma, así que comparamos rutas.
    assert [Path(w) for w in written] == [Path('sub/nuevo.py')]
    assert (root / 'sub' / 'nuevo.py').read_text(encoding='utf-8') == 'print(3)\n'


# ------------------------------------------------------------------ deshacer
def test_undo_restores_previous_content(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'main.py').write_text('version original\n', encoding='utf-8')

    apply_changes(root, [{'path': 'main.py', 'content': 'version modificada\n'}])
    assert (root / 'main.py').read_text(encoding='utf-8') == 'version modificada\n'

    snapshots = list_snapshots()
    assert len(snapshots) == 1
    restored_root, restored = restore_snapshot(snapshots[0]['id'])

    assert restored_root == root.resolve()
    assert restored == ['main.py']
    assert (root / 'main.py').read_text(encoding='utf-8') == 'version original\n'


def test_undo_rejects_unknown_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    try:
        restore_snapshot('no-existe')
    except ValueError:
        pass
    else:
        raise AssertionError('Se aceptó un snapshot inexistente')


def test_two_applies_in_the_same_second_do_not_overwrite_each_other(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'main.py').write_text('v0\n', encoding='utf-8')
    apply_changes(root, [{'path': 'main.py', 'content': 'v1\n'}])
    apply_changes(root, [{'path': 'main.py', 'content': 'v2\n'}])
    snapshots = list_snapshots()
    assert len(snapshots) == 2
    contents = sorted((tmp_path / 'data' / 'snapshots' / s['id'] / 'main.py').read_text(encoding='utf-8')
                      for s in snapshots)
    assert contents == ['v0\n', 'v1\n']


# ------------------------------------------------------------------ índice
def test_index_ignores_ignored_and_unknown_files(tmp_path):
    (tmp_path / 'main.py').write_text('print(1)\n', encoding='utf-8')
    (tmp_path / 'notas.bin').write_bytes(b'\x00\x01')
    (tmp_path / 'node_modules').mkdir()
    (tmp_path / 'node_modules' / 'dependencia.js').write_text('x', encoding='utf-8')
    (tmp_path / '.git').mkdir()
    (tmp_path / '.git' / 'config').write_text('x', encoding='utf-8')

    index = ProjectIndex(tmp_path, use_cache=False)
    names = [p.name for p in index.files]
    assert names == ['main.py']


def test_index_summary_lists_project(tmp_path):
    (tmp_path / 'main.py').write_text('print(1)\n', encoding='utf-8')
    summary = ProjectIndex(tmp_path, use_cache=False).summary()
    assert 'Archivos indexados: 1' in summary
    assert 'main.py' in summary


def test_index_relevant_ranks_by_name_and_content(tmp_path):
    (tmp_path / 'pagos.py').write_text('def cobrar():\n    return 1\n', encoding='utf-8')
    (tmp_path / 'otros.py').write_text('nada que ver\n', encoding='utf-8')

    results = ProjectIndex(tmp_path, use_cache=False).relevant('pagos cobrar')
    assert results[0]['path'] == 'pagos.py'


def test_index_relevant_without_terms_returns_nothing(tmp_path):
    (tmp_path / 'main.py').write_text('print(1)\n', encoding='utf-8')
    assert ProjectIndex(tmp_path, use_cache=False).relevant('a b') == []


# ------------------------------------------------- enlaces simbólicos
def test_index_rejects_symlink_pointing_outside(tmp_path):
    # Un .py que sea un enlace a un archivo externo no debe colarse en el
    # contexto del modelo: ni indexado ni legible por relevant().
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'secreto.py').write_text('CLAVE_SECRETA_EXTERNA = 1\n', encoding='utf-8')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'real.py').write_text('print(1)\n', encoding='utf-8')
    (root / 'enlace.py').symlink_to(fuera / 'secreto.py')

    index = ProjectIndex(root, use_cache=False)
    assert [p.name for p in index.files] == ['real.py']
    assert not any('CLAVE_SECRETA_EXTERNA' in r['content']
                   for r in index.relevant('CLAVE_SECRETA_EXTERNA'))


def test_index_accepts_symlink_pointing_inside(tmp_path):
    # Un enlace a un archivo DENTRO del proyecto se resuelve y se acepta
    # como ese archivo (sin duplicarlo en el índice).
    (tmp_path / 'real.py').write_text('def interno():\n    return 7\n', encoding='utf-8')
    (tmp_path / 'alias.py').symlink_to(tmp_path / 'real.py')

    index = ProjectIndex(tmp_path, use_cache=False)
    assert [p.name for p in index.files] == ['real.py']
    results = index.relevant('interno')
    assert results and results[0]['path'] == 'real.py'


def test_relevant_rechecks_path_before_reading(tmp_path):
    # La comprobación no es solo del escaneo: si el archivo indexado se
    # cambia por un enlace hacia fuera DESPUÉS de indexar, relevant() no
    # debe leer el contenido externo.
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'secreto.py').write_text('CLAVE_SECRETA_EXTERNA = 1\n', encoding='utf-8')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'main.py').write_text('print(1)\n', encoding='utf-8')

    index = ProjectIndex(root, use_cache=False)
    assert [p.name for p in index.files] == ['main.py']
    (root / 'main.py').unlink()
    (root / 'main.py').symlink_to(fuera / 'secreto.py')

    assert not any('CLAVE_SECRETA_EXTERNA' in r['content']
                   for r in index.relevant('CLAVE_SECRETA_EXTERNA'))


# ------------------------------------------------- transacción
def test_apply_rolls_back_when_a_write_fails_midway(tmp_path, monkeypatch):
    # Prueba clave: fallar al modificar el tercer archivo de cinco revierte
    # los dos anteriores y deja intacto el proyecto.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    names = [f'mod{i}.py' for i in range(5)]
    for name in names:
        (root / name).write_text(f'original {name}\n', encoding='utf-8')
    changes = [{'path': name, 'content': f'modificado {name}\n'} for name in names]

    # (1.6.8) La ruta POSIX anclada ya no llama a `Path.replace` (usa
    # `os.rename` con `dir_fd` en `_rename_anchored`): el fallo se inyecta
    # en el nuevo primitivo, en la 3.a llamada, como en
    # `test_project_tools_168_toctou_anclado.py`.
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

    # Los dos primeros se revierten y los demás ni se tocan.
    for name in names:
        assert (root / name).read_text(encoding='utf-8') == f'original {name}\n'
    # No quedan temporales ni una carpeta de respaldo de una operación que
    # no se aplicó.
    assert not list(root.rglob('*.mateo_tmp'))
    assert list_snapshots() == []


def test_apply_rolls_back_created_files_too(tmp_path, monkeypatch):
    # Si la operación falla, un archivo CREADO por ella debe desaparecer,
    # no quedarse a medias en el proyecto.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'a.py').write_text('original a\n', encoding='utf-8')
    (root / 'b.py').write_text('original b\n', encoding='utf-8')
    changes = [{'path': 'a.py', 'content': 'modificado a\n'},
               {'path': 'nuevo.py', 'content': 'print(9)\n'},
               {'path': 'b.py', 'content': 'modificado b\n'}]

    # (1.6.8) La ruta POSIX anclada ya no llama a `Path.replace` (usa
    # `os.rename` con `dir_fd` en `_rename_anchored`): el fallo se inyecta
    # en el nuevo primitivo, en la 3.a llamada, como en
    # `test_project_tools_168_toctou_anclado.py`.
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
    except OSError:
        pass
    else:
        raise AssertionError('Debería haber fallado al escribir el tercer archivo')

    assert (root / 'a.py').read_text(encoding='utf-8') == 'original a\n'
    assert (root / 'b.py').read_text(encoding='utf-8') == 'original b\n'
    assert not (root / 'nuevo.py').exists()
    assert list_snapshots() == []


def test_index_cache_can_be_invalidated(tmp_path):
    (tmp_path / 'main.py').write_text('print(1)\n', encoding='utf-8')
    first = ProjectIndex(tmp_path)
    assert len(first.files) == 1
    ProjectIndex.invalidate(tmp_path)
    (tmp_path / 'otro.py').write_text('print(2)\n', encoding='utf-8')
    second = ProjectIndex(tmp_path)
    assert len(second.files) == 2


# ------------------------------------------- regresiones 1.6.5 (agente B)
def test_apply_does_not_touch_existing_predictable_temp_file(tmp_path, monkeypatch):
    # Regresión 1A: antes el temporal era `main.py.mateo_tmp` y se
    # sobrescribía con write_text() si el usuario ya tenía ese archivo.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'main.py').write_text('print(1)\n', encoding='utf-8')
    sentinel = root / 'main.py.mateo_tmp'
    sentinel.write_text('ARCHIVO DEL USUARIO: NO TOCAR\n', encoding='utf-8')

    snapshot, written = apply_changes(root, [{'path': 'main.py', 'content': 'print(2)\n'}])

    assert written == ['main.py']
    assert (root / 'main.py').read_text(encoding='utf-8') == 'print(2)\n'
    assert sentinel.read_text(encoding='utf-8') == 'ARCHIVO DEL USUARIO: NO TOCAR\n'
    assert (snapshot / 'main.py').read_text(encoding='utf-8') == 'print(1)\n'
    assert not list(root.glob('.mateo_tmp_*'))


def test_apply_rejects_duplicate_paths(tmp_path, monkeypatch):
    # Regresión 1B: rutas duplicadas (exactas, con './' o vía alias) se
    # rechazan antes de modificar nada.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'main.py').write_text('original\n', encoding='utf-8')
    cases = [
        [{'path': 'main.py', 'content': 'v1\n'},
         {'path': 'main.py', 'content': 'v2\n'}],
        [{'path': 'main.py', 'content': 'v1\n'},
         {'path': './main.py', 'content': 'v2\n'}],
    ]
    for changes in cases:
        with pytest.raises(ValueError, match='duplicad'):
            apply_changes(root, changes)
        assert (root / 'main.py').read_text(encoding='utf-8') == 'original\n'
        assert list_snapshots() == []
    # Alias: un enlace a main.py resuelve al mismo archivo.
    (root / 'alias.py').symlink_to(root / 'main.py')
    with pytest.raises(ValueError, match='duplicad'):
        apply_changes(root, [{'path': 'main.py', 'content': 'v1\n'},
                            {'path': 'alias.py', 'content': 'v2\n'}])
    assert (root / 'main.py').read_text(encoding='utf-8') == 'original\n'
    assert list_snapshots() == []


def test_apply_detects_tampered_manifest(tmp_path, monkeypatch):
    # Regresión 1C: un manifiesto incompleto o alterado (aquí, escrito
    # truncado: sin 'when' y sin entradas) cancela antes de tocar nada.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'main.py').write_text('original\n', encoding='utf-8')

    original_write_text = Path.write_text

    def corrupting_write_text(self, data, encoding=None, errors=None, newline=None):
        if self.name == 'manifest.json':
            return original_write_text(self, '{"root": "x", "files": []}',
                                       encoding=encoding, errors=errors, newline=newline)
        return original_write_text(self, data, encoding=encoding, errors=errors, newline=newline)

    monkeypatch.setattr(Path, 'write_text', corrupting_write_text)
    with pytest.raises(OSError, match='manifiesto'):
        apply_changes(root, [{'path': 'main.py', 'content': 'modificado\n'}])
    assert (root / 'main.py').read_text(encoding='utf-8') == 'original\n'
    assert list_snapshots() == []


def test_validate_manifest_rejects_incomplete_or_tampered(tmp_path):
    # Regresión 1C (validación directa): solo la lista de rutas ya no basta.
    snapshot = tmp_path / 'snap'
    snapshot.mkdir()
    (snapshot / 'main.py').write_text('v0\n', encoding='utf-8')
    good = {'root': str(tmp_path / 'proyecto'), 'when': '20260101_000000',
            'files': [{'path': 'main.py', 'action': 'modified'}]}
    manifest_path = snapshot / 'manifest.json'

    def write_manifest(data):
        manifest_path.write_text(json.dumps(data), encoding='utf-8')

    write_manifest(good)
    assert pt._validate_manifest(snapshot, tmp_path / 'proyecto',
                                 '20260101_000000', good['files']) == good
    bad_cases = []
    missing_when = dict(good)
    del missing_when['when']
    bad_cases.append(missing_when)
    wrong_action_type = {'root': good['root'], 'when': good['when'],
                         'files': [{'path': 'main.py', 'action': 123}]}
    bad_cases.append(wrong_action_type)
    wrong_root = dict(good, root='/otro/proyecto')
    bad_cases.append(wrong_root)
    missing_backup_entry = {'root': good['root'], 'when': good['when'],
                            'files': [{'path': 'main.py', 'action': 'modified'},
                                      {'path': 'otro.py', 'action': 'created'}]}
    bad_cases.append(missing_backup_entry)
    extra_key = dict(good, extra='x')
    bad_cases.append(extra_key)
    for bad in bad_cases:
        write_manifest(bad)
        with pytest.raises(OSError, match='manifiesto'):
            pt._validate_manifest(snapshot, tmp_path / 'proyecto',
                                  '20260101_000000', good['files'])
    # El respaldo de un 'modified' debe existir como archivo regular.
    write_manifest(good)
    (snapshot / 'main.py').unlink()
    with pytest.raises(OSError, match='manifiesto'):
        pt._validate_manifest(snapshot, tmp_path / 'proyecto',
                              '20260101_000000', good['files'])


def test_apply_rollback_removes_created_directories(tmp_path, monkeypatch):
    # Regresión 1 (directorios): fallar al tercer archivo revierte los dos
    # anteriores y borra los directorios que la operación creó, pero no los
    # que ya existían.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'existente').mkdir()
    (root / 'existente' / 'viejo.py').write_text('original viejo\n', encoding='utf-8')
    (root / 'mod0.py').write_text('original mod0\n', encoding='utf-8')
    (root / 'mod1.py').write_text('original mod1\n', encoding='utf-8')
    changes = [{'path': 'nuevo/sub/a.py', 'content': 'nuevo a\n'},
               {'path': 'existente/viejo.py', 'content': 'modificado viejo\n'},
               {'path': 'mod0.py', 'content': 'modificado mod0\n'},
               {'path': 'mod1.py', 'content': 'modificado mod1\n'}]

    # (1.6.8) La ruta POSIX anclada ya no llama a `Path.replace` (usa
    # `os.rename` con `dir_fd` en `_rename_anchored`): el fallo se inyecta
    # en el nuevo primitivo, en la 3.a llamada, como en
    # `test_project_tools_168_toctou_anclado.py`.
    original_rename = pt._rename_anchored
    calls = {'n': 0}

    def failing_rename(parent_fd, temp_name, target_name):
        calls['n'] += 1
        if calls['n'] == 3:
            raise OSError('fallo simulado al escribir')
        return original_rename(parent_fd, temp_name, target_name)

    monkeypatch.setattr(pt, '_rename_anchored', failing_rename)
    with pytest.raises(OSError, match='fallo simulado'):
        apply_changes(root, changes)

    assert not (root / 'nuevo').exists()
    assert (root / 'existente').is_dir()
    assert (root / 'existente' / 'viejo.py').read_text(encoding='utf-8') == 'original viejo\n'
    assert (root / 'mod0.py').read_text(encoding='utf-8') == 'original mod0\n'
    assert (root / 'mod1.py').read_text(encoding='utf-8') == 'original mod1\n'
    assert list_snapshots() == []


def test_read_bytes_secure_rejects_symlink(tmp_path):
    # Regresión 2 (TOCTOU): la lectura segura no sigue enlaces, ni siquiera
    # hacia dentro del proyecto, y verifica el descriptor abierto.
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'secreto.py').write_text('SECRETO\n', encoding='utf-8')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'real.py').write_text('real\n', encoding='utf-8')
    (root / 'enlace.py').symlink_to(fuera / 'secreto.py')

    assert pt._read_bytes_secure(root / 'real.py', root) == b'real\n'
    with pytest.raises(OSError):
        pt._read_bytes_secure(root / 'enlace.py', root)


def test_apply_rejects_symlink_pointing_outside(tmp_path, monkeypatch):
    # Regresión 2: aplicar un cambio sobre un enlace que apunta fuera no
    # toca el archivo externo.
    monkeypatch.setattr(pt, 'DATA', tmp_path / 'data')
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'secreto.py').write_text('SECRETO\n', encoding='utf-8')
    root = tmp_path / 'proyecto'
    root.mkdir()
    (root / 'enlace.py').symlink_to(fuera / 'secreto.py')

    with pytest.raises(ValueError):
        apply_changes(root, [{'path': 'enlace.py', 'content': 'atacado\n'}])
    assert (fuera / 'secreto.py').read_text(encoding='utf-8') == 'SECRETO\n'
    assert list_snapshots() == []
