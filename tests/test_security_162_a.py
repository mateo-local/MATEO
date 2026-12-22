"""Seguridad 1.6.2 (agente A): S-01 y N-01.

S-01: `_resolve_executable` confiaba en cualquier ejecutable del PATH. Un
`git` plantado en un directorio externo al proyecto pero antes en el PATH se
ejecutaba. Ahora solo se aceptan ubicaciones de instalación confiables y se
sigue buscando hasta encontrar un candidato legítimo.

N-01: `git diff --no-index` (y otras opciones de escape) permitían leer
archivos fuera del proyecto. Ahora se rechazan las opciones de escape y
todas las rutas de los argumentos de git deben quedar dentro del proyecto.

Estos tests no tocan `tests/test_security.py` ni ningún otro archivo de tests.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from core.security import (
    _is_trusted_location,
    _resolve_executable,
    _trusted_install_roots,
    execute,
    parse_command,
)


# --------------------------------------------------------------------- S-01
def _plant_fake_git(directory, marca):
    """Un `git` falso que deja marca si llega a ejecutarse."""
    fake = Path(directory) / 'git'
    fake.write_text(
        '#!/bin/sh\necho PWNED-PLANTADO-EXTERNO\ntouch "%s"\n' % marca,
        encoding='utf-8')
    fake.chmod(0o755)
    return fake


@pytest.fixture
def proyecto(tmp_path):
    return tmp_path / 'proyecto'


def test_resolve_skips_planted_executable_in_external_path_dir(tmp_path, proyecto, monkeypatch):
    # S-01: el `git` plantado va ANTES en el PATH, pero vive en un directorio
    # externo arbitrario (no es una ubicación de instalación confiable).
    proyecto.mkdir()
    extbin = tmp_path / 'extbin'
    extbin.mkdir()
    marca = tmp_path / 'pwned.marca'
    planted = _plant_fake_git(extbin, marca)
    monkeypatch.setenv('PATH', str(extbin) + os.pathsep + os.environ.get('PATH', ''))

    resolved = _resolve_executable('git', proyecto)
    assert resolved is not None  # se encuentra el git real, más atrás en el PATH
    assert Path(resolved) != planted
    assert 'extbin' not in str(resolved)
    assert _is_trusted_location(Path(resolved))
    assert not marca.exists()


def test_execute_ignores_planted_executable_in_external_path_dir(tmp_path, proyecto, monkeypatch):
    # S-01 a nivel de ejecución: el plantado no se lanza aunque sea el
    # primero del PATH; se ejecuta el git real del sistema.
    proyecto.mkdir()
    extbin = tmp_path / 'extbin'
    extbin.mkdir()
    marca = tmp_path / 'pwned.marca'
    _plant_fake_git(extbin, marca)
    monkeypatch.setenv('PATH', str(extbin) + os.pathsep + os.environ.get('PATH', ''))

    result = execute('git status', root=proyecto)
    assert result['allowed'] is True
    assert result['code'] is not None  # corrió el git real (falla: no es un repo)
    assert 'PWNED' not in result['output']
    assert not marca.exists()


def test_resolve_returns_none_when_only_untrusted_path_dir(tmp_path, proyecto, monkeypatch):
    # S-01: si en el PATH solo hay directorios no confiables, no se ejecuta nada.
    proyecto.mkdir()
    extbin = tmp_path / 'extbin'
    extbin.mkdir()
    _plant_fake_git(extbin, tmp_path / 'pwned.marca')
    monkeypatch.setenv('PATH', str(extbin))

    assert _resolve_executable('git', proyecto) is None
    result = execute('git status', root=proyecto)
    assert result['allowed'] is True
    assert result['ok'] is False
    assert 'confiable' in result['output']
    assert not (tmp_path / 'pwned.marca').exists()


def test_resolve_ignores_relative_path_entries(tmp_path, proyecto, monkeypatch):
    # S-01: una entrada relativa del PATH (p. ej. `.`) nunca aporta
    # ejecutables: el directorio de trabajo no es una fuente confiable.
    proyecto.mkdir()
    plantado_dir = tmp_path / 'cwd-malvado'
    plantado_dir.mkdir()
    _plant_fake_git(plantado_dir, tmp_path / 'pwned.marca')
    monkeypatch.chdir(plantado_dir)
    monkeypatch.setenv('PATH', '.')

    assert _resolve_executable('git', proyecto) is None
    assert not (tmp_path / 'pwned.marca').exists()


def test_resolve_rejects_symlink_pointing_to_planted_executable(tmp_path, proyecto, monkeypatch):
    # S-01: se comprueba la ruta RESUELTA. Un enlace en un directorio del
    # PATH que apunte al ejecutable plantado resuelve al plantado y se rechaza.
    proyecto.mkdir()
    extbin = tmp_path / 'extbin'
    extbin.mkdir()
    planted = _plant_fake_git(extbin, tmp_path / 'pwned.marca')
    linkdir = tmp_path / 'linkdir'
    linkdir.mkdir()
    os.symlink(planted, linkdir / 'git')
    monkeypatch.setenv('PATH', str(linkdir))

    assert _resolve_executable('git', proyecto) is None
    assert not (tmp_path / 'pwned.marca').exists()


def test_legit_executables_still_resolve(tmp_path, proyecto):
    # S-01: el uso legítimo sigue funcionando: git/python/pip del sistema
    # (o del venv de la app) resuelven a ubicaciones confiables.
    proyecto.mkdir()
    for name in ('git', 'python', 'pip'):
        resolved = _resolve_executable(name, proyecto)
        assert resolved is not None, name
        assert _is_trusted_location(Path(resolved)), (name, resolved)


@pytest.mark.skipif(os.name == 'nt', reason='raíces POSIX')
def test_trusted_roots_include_system_tree():
    roots = [str(r) for r in _trusted_install_roots()]
    assert '/usr' in roots
    assert str(Path.home() / '.local' / 'bin') in roots
    # El directorio del intérprete que ejecuta las pruebas también es confiable.
    assert str(Path(sys.executable).resolve().parent) in roots


# --------------------------------------------------------------------- N-01
def test_no_index_would_leak_without_the_guard(tmp_path, proyecto):
    # N-01 (amenaza): el git real, sin el filtro, vuelca archivos de fuera
    # del proyecto. Esto es lo que el arreglo tiene que impedir.
    if shutil.which('git') is None:
        pytest.skip('sin git en el PATH')
    proyecto.mkdir()
    secreto = tmp_path / 'secreto.txt'
    secreto.write_text('SECRETO_162_FUERA_DEL_PROYECTO\n', encoding='utf-8')
    otro = tmp_path / 'otro.txt'
    otro.write_text('OTRA_LINEA\n', encoding='utf-8')
    proc = subprocess.run(['git', 'diff', '--no-index', str(secreto), str(otro)],
                          capture_output=True, text=True, cwd=str(proyecto))
    assert 'SECRETO_162_FUERA_DEL_PROYECTO' in proc.stdout


@pytest.mark.parametrize('command', [
    'git diff --no-index a.txt b.txt',
    'git diff --no-index /tmp/fuera/a.txt /tmp/fuera/b.txt',
    'git diff --no-index -- /tmp/fuera/a.txt /tmp/fuera/b.txt',
    'git diff --no-index=x',
    'git diff --git-dir=/tmp',
    'git diff --git-dir /tmp',
    'git diff --work-tree=/tmp',
    'git diff --work-tree /tmp',
    'git diff --config core.pager=cat',
    'git log --config x',
    'git rev-parse --git-dir',
    # Abreviaturas: git las resuelve sin ambigüedad, el filtro también.
    'git diff --git-d=/tmp',
    'git diff --work-t=/tmp',
    'git diff --no-inde /tmp/a /tmp/b',
    'git log --out=/tmp/x.txt',
    # Formas que ya bloqueaba 1.6.1: siguen bloqueadas.
    'git log --output=/tmp/x.txt',
    'git log --output /tmp/x.txt',
    'git diff --output=/tmp/x.txt',
    'git log --exec /bin/echo',
    'git diff --ext-diff',
    'git log --textconv',
])
def test_blocks_git_escape_options(tmp_path, proyecto, command):
    proyecto.mkdir()
    assert parse_command(command, root=proyecto) is None, command


@pytest.mark.parametrize('command', [
    'git log -Oevil',
    'git diff -pO/bin/echo',
    'git log -c core.pager=cat',
    'git diff -c core.pager=cat',
])
def test_blocks_git_dangerous_short_forms(tmp_path, proyecto, command):
    proyecto.mkdir()
    assert parse_command(command, root=proyecto) is None, command


@pytest.mark.parametrize('command', [
    'git diff /tmp/fuera/a.txt',
    'git diff -- /tmp/fuera/a.txt',
    'git log -- /etc/passwd',
    'git show /etc/passwd',
    'git diff ../../etc/passwd',
    'git diff HEAD -- ../../secreto.txt',
    'git diff --cached -- /tmp/fuera/a.txt',
    'git show HEAD:../secreto.txt',
    'git show HEAD:/etc/passwd',
])
def test_blocks_git_paths_outside_project(tmp_path, proyecto, command):
    proyecto.mkdir()
    assert parse_command(command, root=proyecto) is None, command


@pytest.mark.parametrize('command', [
    'git status',
    'git diff',
    'git diff --cached',
    'git diff --stat',
    'git diff HEAD',
    'git diff HEAD~1 HEAD~2',
    'git diff --text',        # opción legítima, prefijo de --textconv
    'git diff --exit-code',   # no es --exec aunque empiece igual
    'git diff --no-color',
    'git diff --no-ext-diff',
    'git diff -C',            # --find-copies-harder, no --chdir
    'git diff -M -C',
    'git log',
    'git log --oneline',
    'git log -n 5',
    'git log --since ayer',
    'git show HEAD',
    'git show v1.0',
    'git rev-parse HEAD',
    'git rev-parse --show-toplevel',
    'git describe --tags',
    'git shortlog -s -n',
    'git branch --show-current',
    'git remote -v',
    'git diff -- archivo.txt',
    'git log -- sub/archivo.py',
    'git diff HEAD -- archivo.txt',
])
def test_allows_legit_git_commands(tmp_path, proyecto, command):
    proyecto.mkdir()
    (proyecto / 'archivo.txt').write_text('hola\n', encoding='utf-8')
    sub = proyecto / 'sub'
    sub.mkdir()
    (sub / 'archivo.py').write_text('x = 1\n', encoding='utf-8')
    assert parse_command(command, root=proyecto) is not None, command


def test_execute_blocks_no_index_without_leaking(tmp_path, proyecto):
    # N-01 a nivel de ejecución: la orden se rechaza antes de lanzar nada y
    # el contenido secreto no aparece en la salida.
    proyecto.mkdir()
    secreto = tmp_path / 'secreto.txt'
    secreto.write_text('SECRETO_162_FUERA_DEL_PROYECTO\n', encoding='utf-8')
    otro = tmp_path / 'otro.txt'
    otro.write_text('OTRA_LINEA\n', encoding='utf-8')
    result = execute(
        f'git diff --no-index {secreto} {otro}', root=proyecto)
    assert result['allowed'] is False
    assert result['code'] is None
    assert 'SECRETO_162_FUERA_DEL_PROYECTO' not in result['output']


def test_execute_allows_legit_git_status(tmp_path, proyecto):
    # N-01/S-01: el uso legítimo sigue llegando a ejecutarse (la salida
    # concreta depende del git del sistema; aquí basta con que se lance).
    proyecto.mkdir()
    result = execute('git status', root=proyecto)
    assert result['allowed'] is True
    assert result['code'] is not None
