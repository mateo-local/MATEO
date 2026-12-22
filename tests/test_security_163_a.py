"""Seguridad 1.6.3 (agente A): H8 y reserva git.

H8: `_resolve_executable` confiaba en cualquier ejecutable bajo una raíz
confiable, pero pertenecer a una raíz no garantiza permisos seguros: una raíz
puede tener subdirectorios con escritura amplia para usuarios no
privilegiados, y la carpeta de `sys.executable` se aceptaba automáticamente
solo por contener el intérprete. Ahora se comprueban los permisos efectivos
(`_location_permissions_secure`): propietario root o el usuario actual y sin
escritura para «otros», del archivo resuelto, de su directorio y del
directorio del candidato sin resolver.

Reserva git: la validación clasificaba por apariencia de opción o posicional.
Verificado contra el git instalado (2.43.0): `-c` tras el subcomando NO es
inyección de configuración (es `--cc`, diff combinado; `git log -c x` trata
`x` como revisión) y `-L` fuera del repo lo rechaza el propio git
(«outside repository»), así que no hay bypass vivo; aun así el validador
ahora bloquea `--stdin`, `-L` pegado o con función fuera del proyecto,
`--namespace`, `--skip-to` y las demás opciones globales tras el subcomando,
que antes dejaba pasar (git las rechaza, pero el validador no debe
depender de eso).
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import core.security as sec
from core.security import (
    _location_permissions_secure,
    _resolve_executable,
    execute,
    parse_command,
)


@pytest.fixture
def proyecto(tmp_path):
    carpeta = tmp_path / 'proyecto'
    carpeta.mkdir()
    return carpeta


def _plant(directory, name, marca):
    """Un ejecutable falso que deja marca si llega a ejecutarse."""
    fake = Path(directory) / name
    fake.write_text(
        '#!/bin/sh\necho PWNED-PLANTADO\ntouch "%s"\n' % marca,
        encoding='utf-8')
    fake.chmod(0o755)
    return fake


def _only_root(monkeypatch, directory):
    """Solo `directory` es raíz confiable y solo él está en el PATH."""
    monkeypatch.setattr(sec, '_trusted_install_roots', lambda: [Path(directory)])
    monkeypatch.setenv('PATH', str(directory))


def _nobody_uid():
    try:
        import pwd
        return pwd.getpwnam('nobody').pw_uid
    except (ImportError, KeyError, OSError):
        return None


# --------------------------------------------------------------------- H8
def test_location_permissions_secure_unit(tmp_path):
    seguro = tmp_path / 'seguro'
    seguro.mkdir()
    os.chmod(seguro, 0o755)
    assert _location_permissions_secure(seguro) is True
    abierto = tmp_path / 'abierto'
    abierto.mkdir()
    os.chmod(abierto, 0o777)
    assert _location_permissions_secure(abierto) is False
    archivo = tmp_path / 'archivo'
    archivo.write_text('x', encoding='utf-8')
    os.chmod(archivo, 0o755)
    assert _location_permissions_secure(archivo) is True
    os.chmod(archivo, 0o777)
    assert _location_permissions_secure(archivo) is False
    assert _location_permissions_secure(tmp_path / 'no-existe') is False


def test_world_writable_trusted_root_rejects_planted(tmp_path, proyecto, monkeypatch):
    # H8: la raíz es confiable por lista, pero es escribible por todo el
    # mundo: el plantado no se ejecuta aunque sea el único candidato.
    raiz = tmp_path / 'raiz'
    raiz.mkdir()
    marca = tmp_path / 'pwned.marca'
    _plant(raiz, 'git', marca)
    os.chmod(raiz, 0o777)
    _only_root(monkeypatch, raiz)

    assert _location_permissions_secure(raiz) is False
    assert _resolve_executable('git', proyecto) is None
    result = execute('git status', root=proyecto)
    assert result['allowed'] is True
    assert result['ok'] is False
    assert 'confiable' in result['output']
    assert not marca.exists()


def test_world_writable_dir_is_skipped_not_fatal(tmp_path, proyecto, monkeypatch):
    # H8: el directorio escribible por otros se salta y se sigue buscando
    # hasta el git legítimo que viene después en el PATH.
    raiz = tmp_path / 'raiz'
    raiz.mkdir()
    marca = tmp_path / 'pwned.marca'
    _plant(raiz, 'git', marca)
    os.chmod(raiz, 0o777)
    monkeypatch.setenv('PATH', str(raiz) + os.pathsep + os.environ.get('PATH', ''))

    resolved = _resolve_executable('git', proyecto)
    assert resolved is not None
    assert Path(resolved) != raiz / 'git'
    assert 'raiz' not in str(resolved)
    assert not marca.exists()


def test_secure_trusted_root_resolves_owner_placed_binary(tmp_path, proyecto, monkeypatch):
    # H8 (modelo): la comprobación es sobre la escritura de OTROS usuarios,
    # no sobre la autenticidad del binario (no hay verificación de firma).
    # Un binario puesto por el propio propietario en un directorio 0755 de su
    # propiedad pasa: solo el propietario pudo ponerlo ahí.
    raiz = tmp_path / 'raiz'
    raiz.mkdir()
    os.chmod(raiz, 0o755)
    fake = _plant(raiz, 'git', tmp_path / 'pwned.marca')
    _only_root(monkeypatch, raiz)

    assert _resolve_executable('git', proyecto) == fake


def test_dir_owned_by_other_user_rejects(tmp_path, proyecto, monkeypatch):
    # H8: el directorio es 0755, pero su propietario es otro usuario: no es
    # una ubicación de instalación propia.
    nobody = _nobody_uid()
    if nobody is None:
        pytest.skip('sin usuario nobody')
    raiz = tmp_path / 'raiz'
    raiz.mkdir()
    _plant(raiz, 'git', tmp_path / 'pwned.marca')
    os.chmod(raiz, 0o755)
    try:
        os.chown(raiz, nobody, -1)
    except OSError:
        pytest.skip('no se puede cambiar el propietario (hace falta root)')
    _only_root(monkeypatch, raiz)

    assert _location_permissions_secure(raiz) is False
    assert _resolve_executable('git', proyecto) is None
    assert not (tmp_path / 'pwned.marca').exists()


def test_file_owned_by_other_user_rejects(tmp_path, proyecto, monkeypatch):
    # H8: el directorio es seguro, pero el archivo es de otro usuario.
    nobody = _nobody_uid()
    if nobody is None:
        pytest.skip('sin usuario nobody')
    raiz = tmp_path / 'raiz'
    raiz.mkdir()
    os.chmod(raiz, 0o755)
    fake = _plant(raiz, 'git', tmp_path / 'pwned.marca')
    try:
        os.chown(fake, nobody, -1)
    except OSError:
        pytest.skip('no se puede cambiar el propietario (hace falta root)')
    _only_root(monkeypatch, raiz)

    assert _location_permissions_secure(fake) is False
    assert _resolve_executable('git', proyecto) is None
    assert not (tmp_path / 'pwned.marca').exists()


def test_symlink_in_world_writable_path_dir_is_skipped(tmp_path, proyecto, monkeypatch):
    # H8: un enlace en un directorio escribible por otros podría ser
    # sustituido tras la resolución, así que el candidato se salta aunque
    # apunte al git real; se sigue buscando y se encuentra el legítimo.
    if shutil.which('git') is None:
        pytest.skip('sin git en el PATH')
    linkdir = tmp_path / 'linkdir'
    linkdir.mkdir()
    os.symlink(shutil.which('git'), linkdir / 'git')
    os.chmod(linkdir, 0o777)
    monkeypatch.setenv('PATH', str(linkdir) + os.pathsep + os.environ.get('PATH', ''))

    resolved = _resolve_executable('git', proyecto)
    assert resolved is not None
    assert Path(resolved) != linkdir / 'git'
    assert Path(resolved).resolve() == Path(shutil.which('git')).resolve()


def test_sys_executable_dir_not_auto_trusted_when_world_writable(tmp_path, proyecto, monkeypatch):
    # H8: la carpeta del intérprete no es confiable solo por contenerlo. Un
    # `python3` falso en un directorio 0777 que finge ser sys.executable no
    # se resuelve, aunque sea el propio entorno de la app.
    fakedir = tmp_path / 'fakevenv' / 'bin'
    fakedir.mkdir(parents=True)
    fake = _plant(fakedir, 'python3', tmp_path / 'pwned.marca')
    os.chmod(fakedir, 0o777)
    monkeypatch.setattr(sys, 'executable', str(fake))
    monkeypatch.setenv('PATH', str(fakedir))

    assert _resolve_executable('python3', proyecto) is None
    assert _resolve_executable('python', proyecto) is None
    assert not (tmp_path / 'pwned.marca').exists()


def test_sys_executable_dir_resolves_when_permissions_are_secure(tmp_path, proyecto, monkeypatch):
    # H8 (control positivo del anterior): con permisos seguros (0755, del
    # propio usuario) el intérprete del entorno sí se resuelve; lo que se
    # rechaza son los permisos, no el hecho de ser el intérprete.
    fakedir = tmp_path / 'fakevenv' / 'bin'
    fakedir.mkdir(parents=True)
    fake = _plant(fakedir, 'python3', tmp_path / 'pwned.marca')
    os.chmod(fakedir, 0o755)
    monkeypatch.setattr(sys, 'executable', str(fake))
    monkeypatch.setenv('PATH', str(fakedir))

    assert _resolve_executable('python3', proyecto) == fake
    assert _resolve_executable('python', proyecto) == fake


def test_legit_executables_still_resolve_with_perm_check(tmp_path, proyecto):
    # H8: el uso legítimo sigue funcionando con la comprobación de permisos
    # activa: git/python/pip del sistema (o del venv de la app) resuelven.
    proyecto.mkdir(exist_ok=True)
    for name in ('git', 'python', 'pip'):
        resolved = _resolve_executable(name, proyecto)
        assert resolved is not None, name
        assert _location_permissions_secure(Path(resolved)) is True, (name, resolved)
        assert _location_permissions_secure(Path(resolved).parent) is True, (name, resolved)


# ------------------------------------------------------- Reserva git (2.43.0)
@pytest.mark.parametrize('command', [
    # Opciones que reciben rutas mediante `=valor` (antes no bloqueadas o
    # solo en forma separada). `--upload-pack`/`--receive-pack`/`--exec` ya
    # estaban bloqueadas; se re-afirman en forma `=`.
    'git log --upload-pack=/tmp/x',
    'git log --receive-pack=/tmp/x',
    'git log --exec=/bin/echo',
    'git log --exec /bin/echo',
    'git log --pager=cat',
    'git log --pager cat',
    'git log --git-dir=/tmp',
    'git log --work-tree=/tmp',
    'git log --namespace=x',
    'git log --namespace x',
    'git log --attr-source=HEAD',
    'git diff --attr-source=HEAD',
    'git log --skip-to=/etc/passwd',
    'git diff --skip-to=/etc/passwd',
    'git diff --skip-to /etc/passwd',
    'git log --shallow-file=/etc/passwd',
    'git log --mailmap-file=/etc/passwd',
    'git log --config-env=x',
    'git log --config-env core.pager=x',
])
def test_blocks_git_path_valued_equals_options(tmp_path, proyecto, command):
    proyecto.mkdir(exist_ok=True)
    assert parse_command(command, root=proyecto) is None, command


@pytest.mark.parametrize('command', [
    # Opciones globales: solo válidas ANTES del subcomando. Tras él, git
    # 2.43.0 las rechaza («unrecognized argument»); el validador también.
    'git log --paginate',
    'git log --no-pager',
    'git log --no-replace-objects',
    'git log --bare',
    'git log --super-prefix=x',
    'git log --list-cmds=main',
    'git log --literal-pathspecs',
    'git log --glob-pathspecs',
    'git log --noglob-pathspecs',
    'git log --icase-pathspecs',
    # `--stdin` lee las revisiones de la entrada estándar: canal de entrada
    # fuera del modelo de la allowlist (y con terminal se queda esperando).
    'git log --stdin',
    'git show --stdin',
    'git diff --stdin',
    # `-P` no está documentada ni tiene uso legítimo en la terminal
    # (comprobado: no es --no-pager, --parents ni --no-replace-objects).
    'git log -P',
    'git diff -P',
    'git log -pP HEAD',
])
def test_blocks_git_global_only_options_after_subcommand(tmp_path, proyecto, command):
    proyecto.mkdir(exist_ok=True)
    assert parse_command(command, root=proyecto) is None, command


@pytest.mark.parametrize('command', [
    # `-L` con archivo fuera del proyecto: la forma pegada no se revisaba
    # nunca y la forma con función colaba por el primer `:`.
    'git log -L1,2:/etc/passwd',
    'git log -L 1,2:/etc/passwd',
    'git log -L :root:/etc/passwd',
    'git log -L 1,2:../fuera.txt',
    'git diff -pL1,2:/etc/passwd',
    'git show -L :main:/etc/passwd',
    'git log -L 1,2:/tmp/fuera.txt',
])
def test_blocks_git_line_range_outside_project(tmp_path, proyecto, command):
    proyecto.mkdir(exist_ok=True)
    assert parse_command(command, root=proyecto) is None, command


@pytest.mark.parametrize('command', [
    # `-L` sobre archivos del proyecto sigue permitido (trazado de líneas).
    'git log -L 1,2:a.txt',
    'git log -L1,2:a.txt',
    'git log -L :main:a.txt',
    'git diff -pL 1,2:a.txt',
])
def test_allows_git_line_range_inside_project(tmp_path, proyecto, command):
    proyecto.mkdir(exist_ok=True)
    (proyecto / 'a.txt').write_text('linea1\nlinea2\n', encoding='utf-8')
    assert parse_command(command, root=proyecto) is not None, command


@pytest.mark.parametrize('command', [
    # `-c` tras el subcomando es `--cc` (diff combinado, solo lectura),
    # no inyección de configuración: la forma larga y la agrupada se permiten.
    'git log -pc HEAD',
    'git log --cc HEAD',
    'git show --cc HEAD',
])
def test_allows_git_cc_forms(tmp_path, proyecto, command):
    proyecto.mkdir(exist_ok=True)
    assert parse_command(command, root=proyecto) is not None, command


@pytest.mark.parametrize('command', [
    # El `-c` suelto sigue bloqueado (defensa en profundidad, como en 1.6.2).
    'git log -c core.pager=cat',
    'git show -c HEAD',
])
def test_still_blocks_bare_git_dash_c(tmp_path, proyecto, command):
    proyecto.mkdir(exist_ok=True)
    assert parse_command(command, root=proyecto) is None, command


@pytest.mark.parametrize('command', [
    # Opciones legítimas que comparten prefijo con bloqueadas: la lista
    # exacta no debe tocarlas (`--skip-to` no bloquea `--skip`,
    # `--glob-pathspecs` no bloquea `--glob`, `--no-pager` no bloquea
    # `--no-patch`).
    'git log --skip 5',
    'git log --skip=5',
    'git log --glob=head',
    'git log --oneline',
    'git log --no-patch',
    'git diff -C',
    'git diff -M -C',
    # `--find-object` recibe un id de objeto del repo, no una ruta.
    'git log --find-object=HEAD',
    # `-S` con valor que parece opción: el valor es la cadena buscada.
    'git log -S -L',
    'git log -Sfoo',
    'git log -n 5',
])
def test_allows_legit_options_sharing_prefix_with_blocked(tmp_path, proyecto, command):
    proyecto.mkdir(exist_ok=True)
    (proyecto / 'a.txt').write_text('hola\n', encoding='utf-8')
    assert parse_command(command, root=proyecto) is not None, command


def test_execute_blocks_line_range_without_leaking(tmp_path, proyecto):
    # Reserva git a nivel de ejecución: la orden se rechaza antes de lanzar
    # nada y el contenido secreto no aparece en la salida.
    proyecto.mkdir(exist_ok=True)
    secreto = tmp_path / 'secreto.txt'
    secreto.write_text('SECRETO_163_FUERA_DEL_PROYECTO\n', encoding='utf-8')
    result = execute(f'git log -L1,2:{secreto}', root=proyecto)
    assert result['allowed'] is False
    assert result['code'] is None
    assert 'SECRETO_163_FUERA_DEL_PROYECTO' not in result['output']


def test_execute_blocks_stdin_option_without_hanging(tmp_path, proyecto):
    # `--stdin` se rechaza en validación: no se lanza nada, así que no hay
    # espera de entrada estándar.
    proyecto.mkdir(exist_ok=True)
    result = execute('git log --stdin', root=proyecto)
    assert result['allowed'] is False
    assert result['code'] is None


def test_real_git_treats_dash_c_as_cc_not_config(tmp_path, proyecto):
    # Verificación ejecutable del hallazgo: tras el subcomando, `-c` NO es
    # configuración. `git log -c log.date=raw` trata el valor como revisión
    # y falla, en vez de aplicar la configuración.
    if shutil.which('git') is None:
        pytest.skip('sin git en el PATH')
    proyecto.mkdir(exist_ok=True)
    (proyecto / 'a.txt').write_text('x\n', encoding='utf-8')
    subprocess.run(['git', 'init', '-q', '.'], cwd=str(proyecto), check=True)
    subprocess.run(['git', 'config', 'user.email', 't@t.t'], cwd=str(proyecto), check=True)
    subprocess.run(['git', 'config', 'user.name', 't'], cwd=str(proyecto), check=True)
    subprocess.run(['git', 'add', 'a.txt'], cwd=str(proyecto), check=True)
    subprocess.run(['git', 'commit', '-qm', 'c1'], cwd=str(proyecto), check=True)
    proc = subprocess.run(['git', 'log', '-c', 'log.date=raw', '--format=%ad', '-1'],
                          cwd=str(proyecto), capture_output=True, text=True)
    assert proc.returncode != 0
    assert 'ambiguous argument' in proc.stderr


def test_real_git_confines_dash_L_to_repo(tmp_path, proyecto):
    # Verificación ejecutable del respaldo de git: aunque el validador dejara
    # pasar un `-L` fuera del repo, git mismo lo rechaza.
    if shutil.which('git') is None:
        pytest.skip('sin git en el PATH')
    proyecto.mkdir(exist_ok=True)
    (proyecto / 'a.txt').write_text('x\n', encoding='utf-8')
    subprocess.run(['git', 'init', '-q', '.'], cwd=str(proyecto), check=True)
    subprocess.run(['git', 'config', 'user.email', 't@t.t'], cwd=str(proyecto), check=True)
    subprocess.run(['git', 'config', 'user.name', 't'], cwd=str(proyecto), check=True)
    subprocess.run(['git', 'add', 'a.txt'], cwd=str(proyecto), check=True)
    subprocess.run(['git', 'commit', '-qm', 'c1'], cwd=str(proyecto), check=True)
    proc = subprocess.run(['git', 'log', '-L1,2:/etc/passwd'],
                          cwd=str(proyecto), capture_output=True, text=True)
    assert proc.returncode != 0
    assert 'outside repository' in proc.stderr
