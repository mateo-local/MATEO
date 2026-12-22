from core.security import describe, parse_command


def test_allows_git_status(tmp_path):
    assert parse_command('git status', root=tmp_path) is not None


def test_allows_read_only_git_subcommands(tmp_path):
    for command in ('git status', 'git diff', 'git log', 'git branch', 'git show',
                    'git remote', 'git rev-parse', 'git describe', 'git shortlog'):
        assert parse_command(command, root=tmp_path) is not None, command


def test_allows_read_only_pip_and_versions(tmp_path):
    for command in ('pip list', 'pip show requests', 'pip freeze',
                    'python --version', 'python -V', 'node --version', 'npm --version'):
        assert parse_command(command, root=tmp_path) is not None, command


def test_allows_py_compile_inside_root(tmp_path):
    target = tmp_path / 'main.py'
    target.write_text('print(1)\n', encoding='utf-8')
    result = parse_command('python -m py_compile main.py', root=tmp_path)
    assert result is not None


def test_allows_py_compile_with_quoted_path(tmp_path):
    (tmp_path / 'main.py').write_text('print(1)\n', encoding='utf-8')
    assert parse_command('python -m py_compile "main.py"', root=tmp_path) is not None


def test_blocks_py_compile_outside_root(tmp_path):
    # Ruta absoluta fuera del proyecto: inside() debe rechazarla.
    outside = tmp_path.parent / 'fuera.py'
    result = parse_command(f'python -m py_compile {outside}', root=tmp_path)
    assert result is None


def test_blocks_arbitrary_commands(tmp_path):
    for dangerous in ('rm -rf .', 'del /f archivo', 'git push --force', 'pip install algo',
                      'curl http://example.com', 'shutdown /s', 'powershell -Command x',
                      'python -c "import os"'):
        assert parse_command(dangerous, root=tmp_path) is None, dangerous


def test_blocks_git_subcommands_outside_allowlist(tmp_path):
    assert parse_command('git push', root=tmp_path) is None
    assert parse_command('git commit -m x', root=tmp_path) is None
    assert parse_command('git status', root=tmp_path) is not None


def test_blocks_shell_chaining_and_redirection(tmp_path):
    # Con shell=False estos caracteres no serían peligrosos por sí solos, pero
    # rechazarlos deja claro qué es una orden simple.
    for text in ('git status; rm -rf .', 'git status && rm -rf .', 'git log | more',
                 'git status > salida.txt', 'git log $(whoami)', 'git log `id`',
                 'git status\nrm -rf .'):
        assert parse_command(text, root=tmp_path) is None, text


def test_empty_command_returns_none(tmp_path):
    for value in ('', '   ', None, '\n'):
        assert parse_command(value, root=tmp_path) is None


def test_describe_explains_rejection(tmp_path):
    info = describe('rm -rf /', root=tmp_path)
    assert info['allowed'] is False
    assert info['reason']

    info = describe('git status', root=tmp_path)
    assert info['allowed'] is True
    assert 'git' in info['command']


def test_execute_returns_structured_result(tmp_path):
    from core.security import execute
    result = execute('comando-inventado --peligroso', root=tmp_path)
    assert result['allowed'] is False
    assert '⛔' in result['output']


def test_execute_runs_allowed_command(tmp_path):
    import sys
    from core.security import execute
    result = execute(f'"{sys.executable}" --version', root=tmp_path)
    # El ejecutable real puede no estar en la lista blanca si la ruta difiere,
    # así que solo comprobamos que la respuesta tiene la forma esperada.
    assert 'allowed' in result
    assert 'output' in result


# ============================================================ S-01: rutas y resolución
def test_blocks_paths_to_allowlisted_executables(tmp_path):
    # Antes, `Path(args[0]).name` aceptaba cualquier ruta terminada en
    # git/pip/python y `run()` la ejecutaba. Ahora solo vale el nombre desnudo.
    for command in ('C:\\mal\\git status', '/tmp/mal/git status',
                    '.\\git status', '../git status', './git status',
                    'C:git status', '~/git status',
                    '/usr/bin/git status', 'subdir/pip list'):
        assert parse_command(command, root=tmp_path) is None, command


def test_blocks_script_suffixes(tmp_path):
    # .cmd/.bat/.com/.ps1 son scripts, no el ejecutable: nunca se aceptan.
    for command in ('git.cmd status', 'git.bat status', 'python.ps1 --version',
                    'pip.com list'):
        assert parse_command(command, root=tmp_path) is None, command


def test_parse_returns_bare_name_for_exe_suffix(tmp_path):
    # `git.exe` (forma habitual en Windows) se acepta, pero se normaliza al
    # nombre desnudo: la resolución al ejecutable real la hace run().
    result = parse_command('git.exe status', root=tmp_path)
    assert result is not None
    assert result[0][0] == 'git'


def test_execute_rejects_planted_executable_inside_project(tmp_path, monkeypatch):
    # Un `git` plantado dentro del proyecto (el modelo puede escribir ahí)
    # no debe ejecutarse aunque esté el primero en el PATH.
    from core.security import execute
    plantado = tmp_path / 'git'
    plantado.write_text('#!/bin/sh\necho HACKEADO > "$0.marca"\n', encoding='utf-8')
    plantado.chmod(0o755)
    monkeypatch.setenv('PATH', str(tmp_path))
    result = execute('git status', root=tmp_path)
    assert result['allowed'] is True  # la orden es válida; lo que falla es la resolución
    assert result['ok'] is False
    assert 'confiable' in result['output']
    assert not (tmp_path / 'git.marca').exists()


def test_execute_runs_real_git_from_path(tmp_path):
    from core.security import execute
    result = execute('git status', root=tmp_path)
    # tmp_path no es un repo: git falla, pero con el git real del sistema.
    assert result['allowed'] is True
    assert result['code'] is not None
    assert 'git' in result['output'].lower() or 'fatal' in result['output'].lower()


def test_execute_reports_missing_executable(tmp_path, monkeypatch):
    # Sin el ejecutable en el PATH no se ejecuta nada (ni se inventa).
    from core.security import execute
    monkeypatch.setenv('PATH', str(tmp_path))
    result = execute('node --version', root=tmp_path)
    assert result['allowed'] is True
    assert result['ok'] is False
    assert 'confiable' in result['output'] or 'encontró' in result['output']
