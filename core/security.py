import ctypes, json, os, shlex, stat, subprocess, sys, tempfile
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from .config import AUDIT, WORK
from . import proceso

# Caracteres de encadenamiento de shell. Con shell=False no serían peligrosos
# por sí solos, pero rechazarlos deja claro qué es una orden simple y evita
# sorpresas si algún día se ejecuta a través de un shell. `$` cubre tanto
# `$(comando)` como la expansión de variables.
SHELL_METACHARS = (';', '|', '&', '>', '<', '`', '$', '\n', '\r')

MAX_OUTPUT_CHARS = 20000

# Allowlist explícita. Cada entrada es (ejecutable, subcomandos permitidos).
#
# `branch` y `remote` se sacaron de aquí: `git branch -D` borra una rama,
# `git branch -m` la renombra y `git remote add/remove` escribe en
# .git/config. Nada de eso es de solo lectura, y la herramienta le promete al
# modelo lo contrario. Siguen disponibles sus formas de consulta, más abajo.
SAFE_GIT = {'status', 'diff', 'log', 'show', 'rev-parse', 'describe', 'shortlog'}
SAFE_PIP = {'list', 'show', 'freeze'}

# Subcomandos de git que sí son de consulta, con los únicos argumentos que se
# aceptan. Se enumera lo permitido en vez de lo prohibido: una opción nueva
# de git no puede colarse por olvido.
GIT_READ_SUB = {
    'branch': {'--list', '-l', '--show-current', '-a', '-r', '-v', '-vv', '--all',
               '--remotes', '--verbose'},
    'remote': {'-v', '--verbose', 'show', 'get-url'},
}

# Opciones que convierten una orden de consulta en escritura o en ejecución
# de otro programa. `git log --output=<ruta>` escribe donde le digas, y
# `git log -O<programa>` ejecuta ese programa: las dos rompen la garantía de
# que nada sale de la carpeta del proyecto.
#
# Los flags cortos se comparan con mayúsculas: `-O` (git, abre el paginador
# con el programa indicado) no es lo mismo que `-o` (pip, «solo obsoletos»).
DANGEROUS_LONG = ('--output', '--open-files-in-pager', '--exec',
                  '--upload-pack', '--receive-pack', '--ext-diff', '--textconv')
DANGEROUS_SHORT = ('-O',)


def _dangerous(token):
    text = str(token)
    low = text.lower()
    for flag in DANGEROUS_LONG:
        if low == flag or low.startswith(flag + '='):
            return True
    for flag in DANGEROUS_SHORT:
        # `-Oprograma` lleva el valor pegado al flag.
        if text.startswith(flag):
            return True
    return False


# Opciones largas de git que sacan la orden del repositorio o escriben fuera
# de él (N-01, 1.6.2). `--no-index` es la grave: `git diff --no-index A B`
# compara dos archivos cualesquiera y vuelca su contenido en la salida,
# sin necesidad de repo. `--git-dir`/`--work-tree` reubican el repo,
# `--config`/`-c` reescriben la configuración (p. ej. el paginador) y
# `--output` escribe donde le digas. Se suman a DANGEROUS_LONG, que ya
# cubría `--output`, `--exec`, etc. `--stdin` (1.6.3) lee las revisiones de
# la entrada estándar en vez de los argumentos: es un canal de entrada fuera
# del modelo de la allowlist (y con una terminal se queda esperando
# entrada); `log`/`show`/`diff` lo aceptan, comprobado contra git 2.43.0.
GIT_FORBIDDEN_LONG = ('--no-index', '--git-dir', '--work-tree', '--config', '--stdin') + DANGEROUS_LONG

# Opciones largas que solo se bloquean en forma exacta o con `=valor`, SIN
# la expansión por abreviatura de `_git_forbidden_option` (1.6.3). La
# expansión bloquearía opciones legítimas que comparten prefijo: `--skip-to`
# bloquearía `--skip` (saltar N commits), `--glob-pathspecs` bloquearía
# `--glob` (patrón de refs) y `--no-pager` bloquearía `--no-patch`.
# Son opciones globales (solo válidas ANTES del subcomando; tras él git las
# rechaza con «unrecognized argument», comprobado contra git 2.43.0) o que
# reciben una ruta como valor (`--skip-to`, `--mailmap-file`): tras el
# subcomando no tienen uso legítimo en la terminal. Verificado contra el git
# instalado (2.43.0): `--attr-source` y `--mailmap-file` ni siquiera existen
# en esta versión (`--attr-source` llegó en git 2.46 como opción global) y
# `--pager` no existe en ninguna posición (solo `-p`/`--paginate`/`--no-pager`);
# se bloquean igual por compatibilidad futura. `--config-env` no está aquí
# porque ya lo caza el prefijo `--config` de GIT_FORBIDDEN_LONG.
GIT_FORBIDDEN_LONG_EXACT = ('--skip-to', '--namespace', '--pager', '--attr-source',
                            '--paginate', '--no-pager', '--no-replace-objects', '--bare',
                            '--super-prefix', '--list-cmds', '--shallow-file', '--mailmap-file',
                            '--literal-pathspecs', '--glob-pathspecs', '--noglob-pathspecs',
                            '--icase-pathspecs')

# Opciones largas legítimas que son prefijo de una prohibida y que git
# resuelve por coincidencia exacta, no por abreviatura: `git diff --text`
# (tratar todo como texto) es una opción real y distinta de --textconv.
_GIT_ABBREV_EXCEPTIONS = {'--text'}


def _git_forbidden_option(token):
    """True si el token es una opción prohibida de git, en cualquiera de sus
    formas: exacta (`--no-index`), con `=valor` (`--git-dir=/tmp`) o
    abreviada (`--git-d` abrevia --git-dir). Git permite abreviar opciones
    largas sin ambigüedad, así que comprobar solo la forma exacta dejaría
    pasar la abreviatura. Comprobado contra el git real: `--git-dir` y
    `--work-tree` tras el subcomando hoy dan «invalid option», y `--no-inde`
    es ambigua entre --no-index y --no-indent-heuristic, pero se rechazan
    igual: que hoy no funcionen no es una garantía, y una versión distinta
    de git podría resolverlas."""
    text = str(token)
    if not text.startswith('--') or text == '--':
        return False
    name = text.split('=', 1)[0]
    for flag in GIT_FORBIDDEN_LONG:
        if name == flag:
            return True
        # Abreviatura en cualquiera de los dos sentidos: el token es prefijo
        # de la prohibida (`--git-d` de --git-dir) o la prohibida es prefijo
        # del token (`--no-index2`, que git no aceptaría pero tampoco se deja pasar).
        if (flag.startswith(name) or name.startswith(flag)) and name not in _GIT_ABBREV_EXCEPTIONS:
            return True
    return False


def _git_forbidden_short(token):
    """True si un flag corto de git es peligroso, también en forma agrupada.

    `-O` abre el paginador con el programa indicado (`git log -O<programa>`
    lo ejecuta; comprobado: `git log -O` se queda esperando en el paginador),
    así que cualquier grupo que contenga `O` (`-pO/bin/echo`) se rechaza:
    ningún flag corto legítimo de estos subcomandos usa la `O` mayúscula.
    `-P` se rechaza igual: git 2.43.0 la acepta tras `log`/`diff`/`show` sin
    cambiar la salida en ninguna prueba (no es `--no-pager`: el paginador
    sigue corriendo con `-P`; no es `--parents` ni `--no-replace-objects`),
    pero no está documentada ni tiene uso legítimo en la terminal, así que
    no se deja pasar una opción sin identificar.
    `-c` es la inyección de configuración (`-c core.pager=...`); tras el
    subcomando git hoy lo trata como revisión y falla, pero se rechaza igual.
    `-c` NO se amplía a los grupos (`-pc` sigue permitido): tras el
    subcomando `-c` es `--cc` (diff combinado, solo lectura; comprobado en
    la documentación de git y contra git 2.43.0: `git log -c x` trata `x`
    como revisión, no como configuración, y `git log -pc HEAD` muestra el
    diff combinado), y su forma larga `--cc` ya está permitida, así que
    bloquear `-pc` sería bloquear `--cc` por la puerta de atrás.
    `-C` NO se rechaza: tras el subcomando es --find-copies-harder de diff
    (comprobado: `git diff -C` funciona), no el --chdir global — ese solo
    vale antes del subcomando, y ahí `parse_command` ya lo rechaza porque
    `rest[0]` tiene que ser el subcomando. El directorio que pudiera seguir
    a `-C` lo caza la validación de rutas de abajo."""
    text = str(token)
    if len(text) < 2 or not text.startswith('-') or text.startswith('--'):
        return False
    body = text[1:]
    if 'O' in body or 'P' in body:
        return True
    if body == 'c' or (body.startswith('c') and '=' in body):
        return True
    return False


def _git_forbidden_long_exact(token):
    """True si el token es una opción de GIT_FORBIDDEN_LONG_EXACT, exacta o
    con `=valor`. Sin expansión por abreviatura: ver el comentario de la
    lista (la expansión bloquearía `--skip`, `--glob` o `--no-patch`)."""
    text = str(token)
    low = text.lower()
    for flag in GIT_FORBIDDEN_LONG_EXACT:
        if low == flag or low.startswith(flag + '='):
            return True
    return False


def _git_path_ok(token, root):
    """True si un argumento que git puede interpretar como ruta queda dentro
    del proyecto. Las revisiones (`HEAD`, `v1.0`, `HEAD~2`) pasan porque como
    ruta relativa quedan dentro; una ruta absoluta o con `..` que salga del
    proyecto no. `Path.resolve()` sigue enlaces: un enlace dentro del
    proyecto que apunte fuera se detecta. Para `rev:ruta` se revisa solo la
    parte de la ruta (`git show HEAD:../secreto` no cuela)."""
    text = str(token)
    if ':' in text:
        _, _, path_part = text.partition(':')
        if not path_part:
            return True
        if path_part.startswith('/') or path_part.startswith('\\'):
            return False
        parts = path_part.replace('\\', '/').split('/')
        return '..' not in parts
    path = Path(text)
    if path.is_absolute():
        return inside(path, root)
    return inside(root / text, root)


# Shorts que toman un valor OBLIGATORIO (pegado o como siguiente argumento):
# si aparecen en un grupo, el resto del grupo es su valor, no más opciones.
# `M`/`C`/`w` no están aquí porque su valor es opcional (numérico): tras
# ellas sí puede venir otra opción del grupo.
_GIT_SHORT_VALUE_OPTS = frozenset({'S', 'G', 'n', 'U', 'O', 'c'})


def _git_line_range_file(spec):
    """Archivo de un `-L` (`<inicio>,<fin>:<archivo>` o `:<func>:<archivo>`),
    o None si la especificación no tiene forma válida. El archivo es lo que
    va tras el ÚLTIMO `:`: con la primera (`git show HEAD:../x`) vale, pero
    en `-L :func:/etc/passwd` partir por el primer `:` daría
    `func:/etc/passwd` y colaría la ruta. Un `-L` sin `:` o con archivo vacío
    no es válido (git lo rechaza)."""
    text = str(spec)
    if ':' not in text:
        return None
    _, _, path_part = text.rpartition(':')
    if not path_part:
        return None
    return path_part


def _git_line_range_args_ok(args, root):
    """True si todos los `-L` de los argumentos apuntan a archivos dentro del
    proyecto. `-L` lleva la ruta en su valor: suelta (`-L 1,2:/etc/passwd`),
    pegada (`-L1,2:/etc/passwd`) o dentro de un grupo (`-pL1,2:/etc/passwd`).
    La forma suelta con rango simple ya la cazaba `_git_paths_ok`, pero la
    pegada no se revisaba nunca (el token empieza por `-` y se saltaba) y la
    forma con función (`-L :func:/etc/passwd`) colaba por el particionado en
    el primer `:`. Git mismo rechaza archivos fuera del repo («outside
    repository», comprobado contra git 2.43.0), así que esto es defensa en
    profundidad del validador, no un bypass vivo. `-L` sobre un archivo del
    proyecto sigue permitido (trazado de líneas, solo lectura). Todo lo que
    va tras `--` son pathspecs y no se revisa aquí (git los confina al repo)."""
    skip_next = False
    i = 0
    while i < len(args):
        token = str(args[i])
        if skip_next:
            skip_next = False
            i += 1
            continue
        if token == '--':
            break
        if token.startswith('--') or not token.startswith('-') or len(token) < 2:
            i += 1
            continue
        body = token[1:]
        j = 0
        while j < len(body):
            ch = body[j]
            if ch in _GIT_SHORT_VALUE_OPTS:
                if j == len(body) - 1:
                    skip_next = True  # el valor viene como siguiente argumento
                break
            if ch == 'L':
                rest = body[j + 1:]
                if rest:
                    spec = rest
                elif i + 1 < len(args):
                    spec = str(args[i + 1])
                    skip_next = True
                else:
                    return False  # `-L` sin valor: git lo rechaza
                path_part = _git_line_range_file(spec)
                if path_part is None or not _git_path_ok(path_part, root):
                    return False
                break
            j += 1
        i += 1
    return True


def _git_paths_ok(args, root):
    """Todos los argumentos posicionales (los que no empiezan por `-`) deben
    ser rutas dentro del proyecto. Cubre tanto las rutas tras `--` como las
    que van sueltas (`git diff archivo.txt`, `git log -- archivo.txt`) y el
    directorio que seguiría a un `-C` global colado. Los valores de opciones
    (`-n 5`, `--since ayer`) pasan como relativos inocuos; las opciones que
    sí escriben fuera (`--output`, `--git-dir`, …) ya están rechazadas arriba."""
    for token in args:
        if token == '--':
            continue
        if str(token).startswith('-'):
            continue
        if not _git_path_ok(token, root):
            return False
    return True


def _git_allowed(rest, root=None):
    """Valida un comando de git completo: subcomando y argumentos."""
    if not rest:
        return False
    sub = rest[0]
    args = rest[1:]
    if any(_dangerous(a) for a in args):
        return False
    if any(_git_forbidden_option(a) for a in args):
        return False
    if any(_git_forbidden_long_exact(a) for a in args):
        return False
    if any(_git_forbidden_short(a) for a in args):
        return False
    if not _git_line_range_args_ok(args, root if root is not None else WORK):
        return False
    if sub in SAFE_GIT:
        return _git_paths_ok(args, root if root is not None else WORK)
    allowed = GIT_READ_SUB.get(sub)
    if allowed is None:
        return False
    # Sin argumentos, `git branch` y `git remote` ya son de consulta; con
    # argumentos, todos tienen que estar en la lista.
    return all(a in allowed for a in args)

# Catálogo que la UI muestra al usuario. Se construye a partir de la misma
# allowlist para que no puedan divergir: antes `parse_command` era código
# muerto al que no llegaba ninguna interfaz.
EXAMPLES = [
    ('git status', 'Estado del repositorio abierto'),
    ('git diff', 'Cambios sin confirmar'),
    ('git log', 'Historial de confirmaciones'),
    ('git branch', 'Ramas del repositorio'),
    ('pip list', 'Paquetes instalados en el entorno'),
    ('python --version', 'Versión de Python en uso'),
]


# (1.7.17, C-B6) Tope de auditoria: sin rotacion, audit.jsonl crecia
# sin limite. Al superarlo se aparta a audit.jsonl.1 (se sobrescribe el
# anterior) y se sigue en un archivo nuevo.
AUDIT_MAX_BYTES = 1_000_000


def _rotar_audit_si_toca():
    try:
        if AUDIT.stat().st_size > AUDIT_MAX_BYTES:
            os.replace(AUDIT, AUDIT.with_name(AUDIT.name + '.1'))
    except OSError:
        pass


def audit(action, detail=''):
    try:
        # Rotar ANTES de escribir: la entrada nueva queda en el archivo
        # nuevo, no en el rotado que se aparta.
        _rotar_audit_si_toca()
        with AUDIT.open('a', encoding='utf-8') as f:
            f.write(json.dumps({'time': datetime.now().isoformat(timespec='seconds'),
                                'action': action, 'detail': str(detail)[:500]},
                               ensure_ascii=False) + '\n')
    except OSError:
        pass


def inside(p, root):
    try:
        Path(p).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def _tokens(text):
    """Parte la orden y limpia comillas. `shlex.split(posix=False)` conserva
    las comillas en el token, así que `python -m py_compile "main.py"` llegaba
    al proceso con las comillas incluidas."""
    raw = shlex.split(text, posix=False)
    return [t[1:-1] if len(t) > 1 and t[0] == t[-1] and t[0] in ('"', "'") else t for t in raw]


def _bare_executable_name(raw):
    """Nombre desnudo de un ejecutable permitido, o None.

    Solo se acepta el nombre pelado (``git``, ``python``), opcionalmente con
    el sufijo ``.exe`` de Windows. Cualquier ruta —absoluta (``C:\\mal\\git``,
    ``/tmp/mal/git``), relativa (``.\\git``, ``../git``) o con unidad
    (``C:git``)— se rechaza: antes se validaba solo ``Path(args[0]).name``,
    así que una ruta terminada en ``git``/``pip``/``python`` pasaba el
    filtro y ``subprocess.run`` ejecutaba ese archivo en vez del
    ejecutable legítimo. Un modelo que escribe archivos en el proyecto
    podía así plantar su propio ``git`` y pedir que la terminal lo
    ejecutara. También se rechazan los sufijos de script (``.cmd``,
    ``.bat``, ``.com``, ``.ps1``): solo un ``.exe`` real, resuelto con
    ``_resolve_executable``, llega a ejecutarse (ver esa función)."""
    text = str(raw or '').strip()
    if not text or '/' in text or '\\' in text or ':' in text:
        return None
    low = text.lower()
    if low.endswith('.exe'):
        low = low[:-4]
    elif '.' in low:
        return None
    if low in {'git', 'pip', 'pip3', 'python', 'python3', 'py', 'node', 'npm'}:
        return low
    return None


def _trusted_install_roots():
    """Raíces de directorios donde un instalador legítimo deja git/python/node.

    Solo directorios administrados por el sistema o por instaladores conocidos
    — nunca un directorio arbitrario del PATH (Descargas, Temp, Escritorio,
    el proyecto, el cwd): cualquiera con escritura ahí podría plantar un
    ejecutable con el nombre buscado y, si va antes en el PATH, sería el
    elegido. En Windows se aceptan %SystemRoot% (y System32), %ProgramFiles%
    y %ProgramFiles(x86)% (Git, Node y Python oficiales), %ProgramData%
    (instaladores por máquina como Chocolatey) y, para instalaciones por
    usuario, %LOCALAPPDATA%\\Programs (Python/Git/Node por usuario) y
    %LOCALAPPDATA%\\Microsoft\\WindowsApps (Python de la Tienda). En
    POSIX, el árbol del sistema (/usr, /bin, /sbin, /opt — incluye
    /usr/lib/git-core y Homebrew en /opt) y ~/.local/bin (instalaciones por
    usuario con `pip --user`). Además se acepta el directorio del
    intérprete que ya ejecuta MATEO (sys.executable): es el entorno propio
    de la app (su venv), no un directorio que el modelo pueda escribir.
    No se aceptan Scoop (~\\scoop) ni directorios de usuario arbitrarios:
    quien use esos instaladores debe usar el instalador oficial o el PATH
    del sistema. Estar en esta lista NO basta para confiar en una ubicación:
    `_resolve_executable` exige además `_location_permissions_secure` (H8,
    1.6.3) — que el directorio y el archivo no sean escribibles por usuarios
    no confiables. El directorio del intérprete que ejecuta MATEO se lista
    aquí para poder encontrar el `pip`/`python` de su venv, pero ya no se
    considera confiable solo por contener el intérprete: tiene que pasar la
    misma comprobación de permisos que cualquier otra raíz. La garantía ya no
    descansa en que «solo el administrador/root o un instalador conocido
    puede escribir en estas raíces» (eso no lo garantiza la ruta por sí
    sola: una raíz puede tener subdirectorios con escritura amplia), sino en
    la comprobación efectiva de permisos. No se verifica firma
    Authenticode: no hay API de plataforma disponible sin dependencias
    nuevas, y la comprobación de identidad aquí es tipo + ubicación de la
    ruta resuelta + permisos (ver `_resolve_executable`)."""
    roots = []
    if os.name == 'nt':
        for var in ('SystemRoot', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramData'):
            value = os.environ.get(var)
            if value:
                roots.append(Path(value))
        system_root = os.environ.get('SystemRoot')
        if system_root:
            roots.append(Path(system_root) / 'System32')
        local = os.environ.get('LOCALAPPDATA')
        if local:
            roots.append(Path(local) / 'Programs')
            roots.append(Path(local) / 'Microsoft' / 'WindowsApps')
    else:
        for plain in ('/usr', '/bin', '/sbin', '/opt'):
            roots.append(Path(plain))
        try:
            roots.append(Path.home() / '.local' / 'bin')
        except (OSError, RuntimeError):
            pass
    try:
        exe = Path(sys.executable)
        if exe.is_file():
            roots.append(exe.resolve().parent)
    except (OSError, RuntimeError):
        pass
    resolved = []
    for root in roots:
        try:
            resolved.append(root.resolve())
        except OSError:
            continue
    return resolved


def _is_trusted_location(real):
    """True si la ruta ya resuelta vive bajo una raíz de instalación confiable."""
    for root in _trusted_install_roots():
        try:
            real.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def _path_candidates(name):
    """Todos los archivos llamados `name` en el PATH, en orden.

    Se recorren los directorios del PATH uno a uno en vez de quedarse con el
    primero que devuelve `shutil.which`: un ejecutable plantado antes en el
    PATH no debe tapar al legítimo que viene después; se descarta y se sigue
    buscando. En Windows solo se acepta el sufijo `.exe` (nunca `.bat`/`.cmd`
    por PATHEXT). Los directorios relativos o vacíos del PATH se ignoran: el
    directorio de trabajo nunca es una fuente de ejecutables."""
    found = []
    for directory in os.environ.get('PATH', '').split(os.pathsep):
        if not directory:
            continue
        folder = Path(directory)
        if not folder.is_absolute():
            continue
        names = [name] if os.name != 'nt' else [name + '.exe']
        for candidate_name in names:
            candidate = folder / candidate_name
            try:
                if candidate.is_file():
                    found.append(candidate)
            except OSError:
                continue
    return found


def _own_environment_candidates(bare):
    """El intérprete que ya ejecuta MATEO y el pip de su mismo directorio.

    Si se pide `python`/`python3`, el propio `sys.executable` es el
    ejecutable de mayor confianza que existe: la app ya corre bajo él. Lo
    mismo vale para el `pip` del venv de la app. No se aplica a `py` (el
    lanzador de Windows es otro ejecutable) ni a git/node/npm. Estos
    candidatos pasan después por los mismos filtros que los del PATH
    (archivo real, ejecutable, fuera del proyecto, ubicación confiable,
    permisos seguros). El directorio del intérprete NO se da por seguro solo
    por contenerlo: tiene que pasar `_location_permissions_secure` como
    cualquier raíz (H8, 1.6.3)."""
    try:
        exe = Path(sys.executable)
    except (OSError, RuntimeError):
        return []
    if not exe.is_file():
        return []
    stem = exe.name.lower()
    candidates = []
    if bare in {'python', 'python3'} and (stem == 'python' or stem.startswith('python3') or stem.startswith('python.')):
        candidates.append(exe)
    if bare in {'pip', 'pip3'}:
        for pip_name in ('pip', 'pip3'):
            candidates.append(exe.parent / pip_name)
    return candidates


# Permisos efectivos de las ubicaciones aceptadas (H8, 1.6.3; P1, 1.6.4).
# Pertenecer a una raíz confiable no garantiza permisos seguros: una raíz
# puede tener subdirectorios con escritura amplia para usuarios no
# privilegiados, y un ejecutable plantado ahí se ejecutaría con los
# privilegios de MATEO. Se comprueban el archivo resuelto, su directorio y
# el directorio del candidato sin resolver (ver `_resolve_executable`).
#
# POSIX: propietario root o el usuario actual, sin escritura para «otros»
# (bit 0o002) y sin escritura de GRUPO salvo que el grupo solo lo formen
# cuentas de confianza (1.6.4, ver `_posix_group_write_trusted`): en una
# máquina multiusuario, un grupo con un usuario humano no confiable y
# escritura de grupo en una raíz confiable permitiría plantar. Tampoco se
# revisan los directorios antecesores por encima del directorio que
# contiene el ejecutable: en la práctica las rutas del sistema los tienen
# seguros, y revisar toda la cadena rechazaría instalaciones legítimas por
# permisos heredados del entorno.
# Primer UID de usuario humano por plataforma (los de debajo son cuentas de
# sistema, sin login): 1000 en Linux, 500 en macOS. La cuenta `nobody`
# (sin login) usa 65534 en Linux y 4294967294 en macOS.
_FIRST_USER_UID = 500 if sys.platform == 'darwin' else 1000
_NOBODY_UIDS = frozenset({65534, 4294967294})


def _posix_group_write_trusted(gid):
    """True si la escritura del grupo `gid` solo la pueden ejercer cuentas
    de confianza: el usuario actual, root o cuentas de sistema.

    Se enumeran los miembros explícitos del grupo (grp) y los usuarios cuyo
    grupo primario es este (pwd). Un grupo con un usuario humano distinto
    del actual (uid >= 1000 en Linux, >= 500 en macOS) no es de confianza:
    ese usuario podría plantar un ejecutable. Las cuentas de sistema no son
    usuarios que inicien sesión: el propio venv de la app llega con
    escritura de grupo de `nogroup`, cuyos únicos miembros son cuentas de
    sistema (sync, _apt, nobody, dhcpcd en esta VM), y rechazarlo rompería
    el `pip` legítimo del venv. Riesgo residual: una cuenta de servicio
    comprometida que pertenezca al grupo podría escribir; el chequeo
    protege contra usuarios humanos, no contra servicios del sistema. Si
    no se puede enumerar quién pertenece al grupo (NSS/LDAP roto, gid sin
    entrada, miembro sin entrada en passwd), no es de confianza
    (fail-closed)."""
    import grp
    import pwd
    try:
        names = set(grp.getgrgid(gid).gr_mem)
        for entry in pwd.getpwall():
            if entry.pw_gid == gid:
                names.add(entry.pw_name)
    except (KeyError, OSError):
        return False
    try:
        current_uid = os.geteuid()
        for name in names:
            uid = pwd.getpwnam(name).pw_uid
            if uid in (0, current_uid):
                continue
            if uid < _FIRST_USER_UID or uid in _NOBODY_UIDS:
                continue
            return False
    except (KeyError, OSError):
        return False
    return True


def _posix_path_secure(path):
    """True si `path` (archivo o directorio, ya resuelto) no puede ser
    escrito por usuarios no confiables en POSIX."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    if st.st_uid not in (0, os.geteuid()):
        return False  # de otro usuario: no es una ubicación de instalación propia
    if stat.S_IMODE(st.st_mode) & 0o002:
        return False  # escribible por todo el mundo: cualquiera podría plantar
    if stat.S_IMODE(st.st_mode) & 0o020 and not _posix_group_write_trusted(st.st_gid):
        return False  # escribible por el grupo y el grupo tiene otros miembros
    return True


# SIDs de sujetos que nunca son de confianza para escribir en una ubicación
# de instalación en Windows: todo usuario no administrador. Se conserva
# como documentación; el rechazo del propietario ya no usa esta lista
# (ver `_WINDOWS_TRUSTED_OWNER_SIDS`): una lista de rechazo nunca puede
# enumerar a "cualquier otra cuenta de usuario", así que el propietario
# se comprueba con una allowlist.
_WINDOWS_UNTRUSTED_SIDS = frozenset({
    'S-1-1-0',      # Everyone
    'S-1-5-11',     # Authenticated Users
    'S-1-5-32-545',  # Users
    'S-1-5-4',      # Interactive
    'S-1-5-2',      # Network
    'S-1-5-7',      # Anonymous
    'S-1-5-32-546',  # Guests
})
# Propietarios expresamente confiables de una ubicación de instalación en
# Windows (1.6.5): solo identidades del sistema que instalan software y
# que ningún usuario no administrador puede suplantar. El usuario actual
# se añade en `_windows_path_secure` (su SID solo se conoce en tiempo de
# ejecución): instalación por usuario (propietario = usuario actual) o por
# máquina (SYSTEM, Administradores o TrustedInstaller, que es quien posee
# los archivos de %SystemRoot% y %ProgramFiles%). Cualquier otro
# propietario —Everyone, Users, un grupo personalizado, OTRA cuenta de
# usuario concreta (S-1-5-21-...-1002) o un SID de servicio cualquiera—
# rechaza la ubicación: el propietario puede cambiar la DACL a su antojo,
# así que un propietario no confiable equivale a escritura de otros.
# (Paralelo POSIX en `_posix_path_secure`: solo uid 0 o el usuario actual.)
_WINDOWS_TRUSTED_OWNER_SIDS = frozenset({
    'S-1-5-18',  # SYSTEM (NT AUTHORITY\SYSTEM)
    'S-1-5-32-544',  # Administrators (BUILTIN\Administradores)
    # NT SERVICE\TrustedInstaller (SID de servicio fijo, verificado contra
    # la documentación de Microsoft: SDDL de %windir%\WinSxS).
    'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464',
})
# SIDs que siempre se añaden a la lista de SIDs restringidos del token
# (ver `_windows_path_secure`): los grupos a los que pertenece cualquier
# usuario no administrador con sesión iniciada. Un AccessCheck con el token
# restringido a estos SIDs (más los grupos del propio token) solo concede
# un derecho si la DACL se lo concede a uno de ellos.
_WINDOWS_RESTRICTED_SIDS = (
    'S-1-1-0',      # Everyone
    'S-1-5-11',     # Authenticated Users
    'S-1-5-32-545',  # Users
    'S-1-5-4',      # Interactive
)

# Derechos de escritura que permiten plantar o sustituir un ejecutable en
# Windows. Son derechos específicos (no genéricos): AccessCheck los evalúa
# uno a uno, y los derechos genéricos de las ACE se traducen a estos con el
# generic mapping de archivo. FILE_DELETE_CHILD solo tiene sentido en
# directorios (borrar o sustituir hijos); pedirlo sobre un archivo
# simplemente no se concede.
_WINDOWS_WRITE_RIGHTS = (
    0x00000002,  # FILE_WRITE_DATA / FILE_ADD_FILE
    0x00000004,  # FILE_APPEND_DATA / FILE_ADD_SUBDIRECTORY
    0x00000010,  # FILE_WRITE_EA
    0x00000040,  # FILE_DELETE_CHILD
    0x00000100,  # FILE_WRITE_ATTRIBUTES
    0x00010000,  # DELETE
    0x00040000,  # WRITE_DAC (ver `_windows_path_secure`: se evalúa
                 # SIEMPRE desde 1.6.5, no solo si el propietario es otro)
    0x00080000,  # WRITE_OWNER
)
# WRITE_DAC como nombre propio, por legibilidad en `_windows_path_secure`.
_WINDOWS_WRITE_DAC = 0x00040000

# Generic mapping de archivo (winnt.h): traduce los derechos genéricos de
# las ACE (GENERIC_WRITE, GENERIC_ALL, ...) a derechos específicos al
# evaluar AccessCheck.
_WINDOWS_FILE_GENERIC_MAPPING = (
    0x120089,  # FILE_GENERIC_READ
    0x120116,  # FILE_GENERIC_WRITE
    0x1200A0,  # FILE_GENERIC_EXECUTE
    0x1F01FF,  # FILE_ALL_ACCESS
)

# Clase de información para GetAclInformation: AclSizeInformation (2)
# devuelve ACL_SIZE_INFORMATION (AceCount, AclBytesInUse, AclBytesFree).
_ACL_SIZE_INFORMATION = 2

# Tipos de ACE (winnt.h) que conceden o deniegan acceso en una DACL. Se
# incluyen las variantes de objeto (0x5/0x6) y de callback (0x9/0xA,
# 0xB/0xC): Windows las evalúa igual que las normales al conceder acceso,
# así que la auditoría también. Cualquier otro tipo de ACE en la DACL no
# se puede clasificar como concesión o denegación y rechaza la ubicación
# (fail-closed, ver `_windows_path_secure` paso 3b).
_WINDOWS_ALLOW_ACE_TYPES = frozenset({0x00, 0x05, 0x09, 0x0B})
_WINDOWS_DENY_ACE_TYPES = frozenset({0x01, 0x06, 0x0A, 0x0C})


def _windows_expand_generic_mask(mask):
    """Expande los derechos genéricos de una máscara de ACE a derechos
    específicos con el generic mapping de archivo, igual que hace Windows
    al evaluar la ACE. Es la misma traducción que usa el simulador de los
    tests (`_FakeWin32._expand`): GENERIC_WRITE/GENERIC_ALL se convierten
    en los derechos de escritura específicos de `_WINDOWS_WRITE_RIGHTS`."""
    expanded = mask & ~(0x80000000 | 0x40000000 | 0x20000000 | 0x10000000)
    generic_read, generic_write, generic_execute, generic_all = _WINDOWS_FILE_GENERIC_MAPPING
    if mask & 0x80000000:
        expanded |= generic_read
    if mask & 0x40000000:
        expanded |= generic_write
    if mask & 0x20000000:
        expanded |= generic_execute
    if mask & 0x10000000:
        expanded |= generic_all
    return expanded


def _windows_sid_is_trusted(sid, user_sid):
    """True si `sid` es un principal confiable para escribir en una
    ubicación de instalación: el usuario actual, SYSTEM, Administradores
    o TrustedInstaller (la misma allowlist que la de propietarios de
    1.6.5, `_WINDOWS_TRUSTED_OWNER_SIDS`). El SID de la sesión
    (S-1-5-5-*) equivale al propio usuario —nadie más puede ejercerlo—
    y se trata igual que él (misma razón por la que no entra en los SIDs
    restringidos del token). Cualquier otro SID —otro usuario concreto,
    grupo personalizado, Everyone, Users...— no es confiable: no se puede
    verificar quién lo ejerce, así que la auditoría de ACE lo rechaza."""
    if sid == user_sid or sid in _WINDOWS_TRUSTED_OWNER_SIDS:
        return True
    return sid.startswith('S-1-5-5-')

# Valor que toma GetLastError cuando AccessCheck tiene éxito pero
# AccessStatus es FALSE (acceso denegado). Ya no se usa para decidir:
# desde 1.6.5 la denegación se lee de AccessStatus, no de un BOOL False
# con este error (eso sería un error real de la API). Se conserva como
# constante documentada del contrato Win32.
_ERROR_ACCESS_DENIED = 5
_ERROR_INSUFFICIENT_BUFFER = 122


class _SidAndAttributes(ctypes.Structure):
    """SID_AND_ATTRIBUTES (winnt.h): un SID y sus atributos en un token."""
    _fields_ = [('Sid', wintypes.LPVOID),
                ('Attributes', wintypes.DWORD)]


class _GenericMapping(ctypes.Structure):
    """GENERIC_MAPPING (winnt.h): traducción de derechos genéricos."""
    _fields_ = [('GenericRead', wintypes.DWORD),
                ('GenericWrite', wintypes.DWORD),
                ('GenericExecute', wintypes.DWORD),
                ('GenericAll', wintypes.DWORD)]


class _TokenUser(ctypes.Structure):
    """TOKEN_USER (winnt.h): el SID del usuario de un token."""
    _fields_ = [('User', _SidAndAttributes)]


class _TokenGroups(ctypes.Structure):
    """TOKEN_GROUPS (winnt.h): número de grupos y su lista, de longitud
    variable: solo se declara un elemento; los demás se leen por offset
    (ver `_windows_path_secure`)."""
    _fields_ = [('GroupCount', wintypes.DWORD),
                ('Groups', _SidAndAttributes * 1)]


class _AclSizeInformation(ctypes.Structure):
    """ACL_SIZE_INFORMATION (winnt.h): número de ACE de una ACL."""
    _fields_ = [('AceCount', wintypes.DWORD),
                ('AclBytesInUse', wintypes.DWORD),
                ('AclBytesFree', wintypes.DWORD)]


# Disposición de una ACE (winnt.h): los campos se leen por offset explícito,
# no con una Structure anidada: ctypes alinea la estructura anidada y
# desplaza la máscara (en una prueba el `Mask` de `_AccessAce` quedaba en
# offset 8 en vez de 4). El ABI real es: byte 0 tipo de ACE, byte 1 flags,
# bytes 2-3 tamaño, bytes 4-7 máscara de acceso, y el SID (o los flags de
# objeto en las ACE de objeto) a partir del byte 8.
_ACE_TYPE_OFFSET = 0
_ACE_MASK_OFFSET = 4
_ACE_SID_OFFSET = 8
_ACE_OBJECT_FLAGS_OFFSET = 8
_ACE_OBJECT_SID_BASE_OFFSET = 12


def _windows_security_api():
    """Devuelve (advapi32, kernel32) desde ctypes.windll.

    Es una función aparte para poder sustituirla en los tests: en Linux
    ctypes.windll no existe y esto lanza AttributeError (fail-closed)."""
    windll = ctypes.windll
    return windll.advapi32, windll.kernel32


def _windows_path_secure(path):
    """True si `path` no es escribible por usuarios no administradores (Windows).

    P1 (1.6.4): la comprobación anterior recorría la DACL sumando las
    máscaras permitidas por SID y restando las denegadas (1.6.3, líneas
    631-653). Eso no evalúa una DACL de Windows: no respeta el orden de
    las ACE ni las denegaciones entre SIDs distintos, no resuelve la
    pertenencia efectiva del usuario a grupos (una concesión a un grupo del
    que el usuario es miembro pasaba desapercibida), ignora las ACE de
    objeto (0x5/0x6/0xB/0xC, que pueden conceder escritura) y no evalúa la
    combinación de permisos heredados. La evaluación ahora la hace el
    propio Windows con AccessCheck, sobre un token restringido que
    representa a un usuario no administrador:

    - Se abre el token del proceso y se crea un token restringido con
      CreateRestrictedToken: se desactiva el grupo Administradores, se
      eliminan los privilegios (DISABLE_MAX_PRIVILEGE, para que ningún
      privilegio conceda acceso por encima de la DACL) y se restringen los
      SIDs a los grupos del propio token (salvo Administradores y el SID de
      la sesión, S-1-5-5-*, que equivale al usuario actual) más Everyone,
      Authenticated Users, Users e Interactive. Un AccessCheck con ese
      token solo concede un derecho si la DACL se lo concede al usuario o
      a uno de sus grupos (y no lo deniega), con la semántica real de
      orden de ACE, denegaciones, ACE de objeto y herencia. Así, una
      instalación por usuario (el propietario tiene control total pero
      nadie más escribe) pasa, y un directorio con escritura para
      Users/Everyone —o para un grupo del que el usuario es miembro— no
      pasa. Esto supone que el segundo chequeo del token restringido usa
      los SIDs restringidos en lugar del SID del usuario (lectura
      documentada de CreateRestrictedToken y del comportamiento de los
      tokens restringidos: el acceso tiene que concederse en los dos
      chequeos); si Windows incluyera el SID del usuario ahí, las
      instalaciones por usuario se rechazarían y WRITE_DAC se concedería
      siempre por el derecho implícito del propietario: es lo primero que
      hay que comprobar en el Windows de Mateo.
    - Cada derecho de escritura se evalúa por separado: basta con que se
      conceda UNO para que la ubicación sea insegura. Pedirlos todos
      juntos no sirve: un solo derecho ya permite plantar o sustituir.
    - Contrato real de AccessCheck (1.6.5; antes se interpretaba al
      revés): el BOOL que devuelve solo dice si la llamada se ejecutó
      bien; el parámetro de salida AccessStatus es el que dice si el
      acceso está permitido (TRUE = concedido, FALSE = denegado, y en ese
      caso GetLastError es ERROR_ACCESS_DENIED). El código anterior hacía
      `if AccessCheck(...): return False`, así que en Windows real
      rechazaba TODAS las ubicaciones cuando la llamada tenía éxito
      (concedido o denegado) y solo aceptaba cuando la llamada fallaba
      con ERROR_ACCESS_DENIED: las ubicaciones correctas se clasificaban
      como inseguras y la terminal podía quedarse sin ejecutables. Ahora:
      si la llamada falla (BOOL False) es un error real de la API y se
      rechaza; si tiene éxito, se mira AccessStatus: TRUE = el usuario no
      administrador puede escribir -> inseguro; FALSE = denegado -> se
      sigue con el siguiente derecho. Verificado contra la documentación
      de Microsoft (AccessCheck) y la implementación de ReactOS, que
      devuelve TRUE con AccessStatus FALSE cuando el acceso se deniega.
    - WRITE_DAC se evalúa SIEMPRE (1.6.5; antes solo si el propietario no
      era el usuario actual). El propietario tiene WRITE_DAC implícito,
      pero eso no produce un falso positivo con el token restringido: el
      segundo chequeo que Windows hace con ese token usa solo los SIDs
      restringidos (Everyone, Users, ...) en lugar del SID del usuario,
      y el SID del propietario (el usuario actual) no está entre ellos,
      así que una instalación por usuario pasa y una DACL que conceda
      WRITE_DAC explícitamente a Users sobre un archivo del propio
      usuario sí se detecta. Esto distingue el derecho implícito del
      propietario del concedido explícitamente por la DACL a otros. Si
      Windows incluyera el SID del usuario en ese segundo chequeo, las
      instalaciones por usuario se rechazarían: es lo primero que hay que
      comprobar en el Windows de Mateo (ver el primer punto de arriba).
    - El propietario se comprueba aparte con una allowlist (1.6.5; antes
      solo se rechazaban algunos SIDs conocidos): solo el usuario actual,
      SYSTEM, Administradores o TrustedInstaller son aceptables. Cualquier
      otro propietario (Everyone, Users, un grupo personalizado, otra
      cuenta de usuario concreta) rechaza la ubicación, porque el
      propietario puede cambiar la DACL. AccessCheck no lo cubre: el
      token del usuario actual no representa a otro propietario.
    - Auditoría conservadora de las ACE (1.6.6): AccessCheck solo
      representa al usuario actual y a sus grupos, así que una concesión
      de escritura a OTRO usuario concreto o a un grupo personalizado del
      que el usuario no es miembro era invisible (residual documentado
      hasta 1.6.5). Ahora se enumera la DACL con GetAclInformation /
      GetAce y se rechaza cualquier ACE de permiso que conceda un
      derecho de escritura (los de `_WINDOWS_WRITE_RIGHTS`, con los
      genéricos expandidos con el generic mapping) a un principal fuera
      de la allowlist —usuario actual, SYSTEM, Administradores,
      TrustedInstaller y el SID de la sesión (S-1-5-5-*, que equivale al
      usuario actual)—. Una denegación al mismo principal (o a Everyone)
      que cubra TODOS los derechos concedidos Y aparezca ANTES que la
      concesión en la DACL neutraliza la concesión (1.6.7, A-02: en
      Windows el orden decide; una denegación posterior a la concesión
      no la bloquea porque la concesión ya concedió el acceso); una
      denegación parcial o a otro principal (p. ej. a Users cuando
      la concesión es a otro usuario concreto) no: no se puede verificar
      a qué grupos pertenece ese otro principal. Las ACE de objeto
      (0x5/0x6/0xB/0xC) se evalúan igual que las normales; su SID no
      está a offset fijo (hay GUIDs opcionales según sus flags) y se
      calcula a partir de ellos. Un tipo de ACE desconocido, o cualquier
      error al enumerar, rechaza (fail-closed). AccessCheck se sigue
      ejecutando después: la auditoría no sustituye la comprobación de
      orden y denegaciones para el usuario actual, la complementa para
      los demás.
    - Fail-closed: cualquier error de la API (no se puede abrir el token,
      no se puede crear el token restringido, no se puede leer el
      descriptor, AccessCheck devuelve False por el motivo que sea)
      rechaza la ubicación. Que AccessCheck devuelva True con
      AccessStatus FALSE no es un error: es la respuesta definitiva de
      que ese derecho no se concede.

    Riesgo residual (1.6.6): la auditoría de ACE del paso 3b cierra la
    concesión a otro usuario concreto o a un grupo personalizado del que
    el usuario actual no es miembro, pero no resuelve la pertenencia a
    grupos arbitrarios: una denegación a un grupo al que pertenece el
    principal no confiable no se cuenta como neutralización (solo
    neutralizan la denegación al mismo SID o a Everyone), así que una
    DACL así se rechaza por exceso de cautela, no se acepta por error.
    Tampoco se resuelven SIDs de dominio ni SIDs con nombre (p. ej.
    CREATOR OWNER, S-1-3-0): cualquier SID fuera de la allowlist se
    rechaza aunque en algún contexto equivalga al usuario actual.
    Desde 1.6.7 (A-02) la auditoría evalúa el orden real de las ACE: una
    denegación solo neutraliza las concesiones posteriores a ella, así
    que una DACL no canónica con la concesión antes de la denegación se
    rechaza en vez de darse por segura. Queda pendiente de verificar en
    Windows real.

    NO probado en Windows real: esta rama solo se puede verificar por
    código y con tests que simulan la API Win32 (ver
    tests/test_security_164_a.py y tests/test_security_166_ace.py). En
    esta VM (Linux) la rama real queda pendiente de probar en el Windows
    de Mateo — en particular, tras el arreglo de 1.6.5: que una
    instalación por usuario siga pasando con WRITE_DAC evaluado siempre,
    y que una ubicación correcta ya no se rechace por el mero éxito de la
    llamada AccessCheck; y tras el arreglo de 1.6.6: que las firmas
    ctypes de GetAclInformation/GetAce coincidan con la API real, que el
    desplazamiento del SID en las ACE de objeto (GUIDs opcionales según
    sus flags) se lea bien, y que una concesión real a otro usuario o a
    un grupo no miembro se rechace en un directorio real; y tras el
    arreglo de 1.6.7 (A-02): que una DACL no canónica con la concesión
    antes de la denegación se rechace en un directorio real y que una
    denegación antes de la concesión siga aceptándose."""
    advapi32 = kernel32 = None
    token = restricted_token = descriptor = None
    allocated_sids = []
    try:
        advapi32, kernel32 = _windows_security_api()
        advapi32.GetCurrentProcess.argtypes = []
        advapi32.GetCurrentProcess.restype = wintypes.HANDLE
        advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                              ctypes.POINTER(wintypes.HANDLE)]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                 wintypes.LPVOID, wintypes.DWORD,
                                                 ctypes.POINTER(wintypes.DWORD)]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.ConvertSidToStringSidW.argtypes = [wintypes.LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
        advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
        advapi32.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.LPVOID)]
        advapi32.ConvertStringSidToSidW.restype = wintypes.BOOL
        advapi32.CreateRestrictedToken.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
            ctypes.POINTER(_SidAndAttributes), wintypes.DWORD, wintypes.LPVOID,
            wintypes.DWORD, ctypes.POINTER(_SidAndAttributes),
            ctypes.POINTER(wintypes.HANDLE)]
        advapi32.CreateRestrictedToken.restype = wintypes.BOOL
        advapi32.GetNamedSecurityInfoW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
            ctypes.POINTER(wintypes.LPVOID), ctypes.POINTER(wintypes.LPVOID),
            ctypes.POINTER(wintypes.LPVOID), ctypes.POINTER(wintypes.LPVOID),
            ctypes.POINTER(wintypes.LPVOID)]
        advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
        advapi32.GetAclInformation.argtypes = [
            wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD]
        advapi32.GetAclInformation.restype = wintypes.BOOL
        advapi32.GetAce.argtypes = [
            wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.LPVOID)]
        advapi32.GetAce.restype = wintypes.BOOL
        advapi32.AccessCheck.argtypes = [
            wintypes.LPVOID, wintypes.HANDLE, wintypes.DWORD,
            ctypes.POINTER(_GenericMapping), wintypes.LPVOID,
            ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.BOOL)]
        advapi32.AccessCheck.restype = wintypes.BOOL
        kernel32.GetLastError.argtypes = []
        kernel32.GetLastError.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [wintypes.LPVOID]
        kernel32.LocalFree.restype = wintypes.LPVOID

        def _sid_string(sid_address):
            # `sid_address` puede ser un entero (p. ej. `owner.value`) o un
            # c_void_p (p. ej. `TOKEN_USER.User.Sid`): c_void_p(c_void_p)
            # lanza TypeError, así que solo se envuelve si hace falta.
            address = sid_address if isinstance(sid_address, ctypes.c_void_p) else ctypes.c_void_p(sid_address)
            text = wintypes.LPWSTR()
            if not advapi32.ConvertSidToStringSidW(address, ctypes.byref(text)):
                return None
            try:
                return text.value
            finally:
                if text.value is not None:
                    kernel32.LocalFree(ctypes.cast(text, ctypes.c_void_p))

        def _string_sid(text):
            sid = wintypes.LPVOID()
            if not advapi32.ConvertStringSidToSidW(text, ctypes.byref(sid)):
                return None
            allocated_sids.append(sid.value)
            return sid.value

        # 1. Token del proceso y SID del usuario actual.
        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(),
                                         0x00000008 | 0x00000002,  # TOKEN_QUERY | TOKEN_DUPLICATE
                                         ctypes.byref(token)):
            return False
        token_handle = token.value
        needed = wintypes.DWORD()
        advapi32.GetTokenInformation(token_handle, 1, None, 0, ctypes.byref(needed))
        if kernel32.GetLastError() != _ERROR_INSUFFICIENT_BUFFER or not needed.value:
            return False
        user_buffer = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(token_handle, 1, user_buffer, needed, ctypes.byref(needed)):
            return False
        user_sid = _sid_string(ctypes.cast(user_buffer, ctypes.POINTER(_TokenUser)).contents.User.Sid)
        if user_sid is None:
            return False

        # Grupos del token: los SIDs restringidos son los grupos del usuario
        # (salvo Administradores y el SID de la sesión, que equivale al
        # propio usuario) más los grupos conocidos de no administrador.
        # Sin enumerar los grupos, una concesión a un grupo personalizado
        # del que el usuario es miembro sería invisible (P1).
        needed = wintypes.DWORD()
        advapi32.GetTokenInformation(token_handle, 2, None, 0, ctypes.byref(needed))
        if kernel32.GetLastError() != _ERROR_INSUFFICIENT_BUFFER or not needed.value:
            return False
        groups_buffer = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(token_handle, 2, groups_buffer, needed, ctypes.byref(needed)):
            return False
        groups_ptr = ctypes.cast(groups_buffer, ctypes.POINTER(_TokenGroups)).contents
        groups_offset = ctypes.sizeof(_TokenGroups) - ctypes.sizeof(_SidAndAttributes)
        groups_base = ctypes.addressof(groups_buffer)
        restricted_sids = []
        seen = set()
        for index in range(groups_ptr.GroupCount):
            entry = ctypes.cast(groups_base + groups_offset + index * ctypes.sizeof(_SidAndAttributes),
                                ctypes.POINTER(_SidAndAttributes)).contents
            sid_string = _sid_string(entry.Sid)
            if sid_string is None:
                return False
            if sid_string == 'S-1-5-32-544' or sid_string.startswith('S-1-5-5-'):
                continue  # Administradores; SID de la sesión (equivale al usuario)
            if sid_string not in seen:
                seen.add(sid_string)
                restricted_sids.append(sid_string)
        for text in _WINDOWS_RESTRICTED_SIDS:
            if text not in seen:
                seen.add(text)
                restricted_sids.append(text)

        # 2. Token restringido: sin Administradores, sin privilegios y
        # restringido a los grupos de usuario no administrador.
        admin_sid = _string_sid('S-1-5-32-544')  # Administrators
        if admin_sid is None:
            return False
        disable = (_SidAndAttributes * 1)()
        disable[0].Sid = admin_sid
        disable[0].Attributes = 0
        restrict = (_SidAndAttributes * len(restricted_sids))()
        for index, sid in enumerate(restricted_sids):
            address = _string_sid(sid)
            if address is None:
                return False
            restrict[index].Sid = address
            restrict[index].Attributes = 0x00000004  # SE_GROUP_ENABLED
        restricted_token = wintypes.HANDLE()
        if not advapi32.CreateRestrictedToken(
                token_handle, 0x00000001,  # DISABLE_MAX_PRIVILEGE
                1, disable, 0, None,
                len(restrict), restrict,
                ctypes.byref(restricted_token)):
            return False
        restricted_handle = restricted_token.value

        # 3. Descriptor de seguridad del objeto (propietario + DACL).
        owner = wintypes.LPVOID()
        group = wintypes.LPVOID()
        dacl = wintypes.LPVOID()
        sacl = wintypes.LPVOID()
        descriptor = wintypes.LPVOID()
        rc = advapi32.GetNamedSecurityInfoW(
            str(path), 1, 0x00000001 | 0x00000004,  # SE_FILE_OBJECT, OWNER | DACL
            ctypes.byref(owner), ctypes.byref(group), ctypes.byref(dacl),
            ctypes.byref(sacl), ctypes.byref(descriptor))
        if rc != 0:
            return False
        if not dacl.value:
            return False  # sin DACL: acceso total para todo el mundo
        if not owner.value:
            return False  # sin propietario: no se puede evaluar
        owner_sid = _sid_string(owner.value)
        # Allowlist de propietarios (1.6.5): solo el usuario actual y las
        # identidades de sistema de `_WINDOWS_TRUSTED_OWNER_SIDS`. Un
        # propietario distinto puede cambiar la DACL, así que cualquier
        # otro SID —incluida otra cuenta de usuario concreta— rechaza.
        if owner_sid is None or owner_sid not in (_WINDOWS_TRUSTED_OWNER_SIDS | {user_sid}):
            return False

        # 3b. Auditoría conservadora de las ACE (1.6.6): AccessCheck solo
        # ve al usuario actual y a sus grupos; una concesión a otro
        # usuario concreto o a un grupo del que no es miembro era
        # invisible. Se enumera la DACL y se rechaza cualquier permiso
        # de escritura a un principal no confiable (ver docstring).
        acl_info = _AclSizeInformation()
        if not advapi32.GetAclInformation(dacl, ctypes.byref(acl_info),
                                          ctypes.sizeof(acl_info),
                                          _ACL_SIZE_INFORMATION):
            return False  # no se puede enumerar la DACL: fail-closed
        allows = []  # [(posición en la DACL, sid, máscara de escritura concedida)]
        denies = []  # [(posición en la DACL, sid, máscara de escritura denegada)]
        for index in range(acl_info.AceCount):
            ace_ptr = wintypes.LPVOID()
            if not advapi32.GetAce(dacl, index, ctypes.byref(ace_ptr)):
                return False
            if not ace_ptr.value:
                return False
            # Campos por offset explícito (ver las constantes `_ACE_*`):
            # una Structure anidada de ctypes desplaza la máscara.
            ace_type = ctypes.cast(ace_ptr, ctypes.POINTER(wintypes.BYTE)).contents.value
            ace_mask = ctypes.cast(ace_ptr.value + _ACE_MASK_OFFSET,
                                   ctypes.POINTER(wintypes.DWORD)).contents.value
            if ace_type in _WINDOWS_ALLOW_ACE_TYPES:
                kind = 'allow'
            elif ace_type in _WINDOWS_DENY_ACE_TYPES:
                kind = 'deny'
            else:
                return False  # tipo de ACE desconocido: no se puede evaluar
            # El SID no está a offset fijo en las ACE de objeto: tras la
            # máscara van los flags (DWORD) y, según ellos, el GUID del
            # tipo de objeto (0x01) y el del tipo heredado (0x02), de 16
            # bytes cada uno. En el resto de ACE el SID va justo tras la
            # máscara (offset 8).
            if ace_type in (0x05, 0x06, 0x0B, 0x0C):
                ace_flags = ctypes.cast(ace_ptr.value + _ACE_OBJECT_FLAGS_OFFSET,
                                        ctypes.POINTER(wintypes.DWORD)).contents.value
                sid_offset = _ACE_OBJECT_SID_BASE_OFFSET
                if ace_flags & 0x01:  # ACE_OBJECT_TYPE_PRESENT
                    sid_offset += 16
                if ace_flags & 0x02:  # ACE_INHERITED_OBJECT_TYPE_PRESENT
                    sid_offset += 16
            else:
                sid_offset = _ACE_SID_OFFSET
            ace_sid = _sid_string(ace_ptr.value + sid_offset)
            if ace_sid is None:
                return False
            write_mask = 0
            expanded = _windows_expand_generic_mask(ace_mask)
            for right in _WINDOWS_WRITE_RIGHTS:
                if expanded & right:
                    write_mask |= right
            if not write_mask:
                continue  # esta ACE no concede escritura: no afecta
            if kind == 'allow':
                allows.append((index, ace_sid, write_mask))
            else:
                denies.append((index, ace_sid, write_mask))
        for allow_index, ace_sid, write_mask in allows:
            if _windows_sid_is_trusted(ace_sid, user_sid):
                continue
            # A-02 (1.6.7): en Windows el ORDEN de las ACE decide. La
            # primera ACE aplicable a un principal concede o deniega el
            # derecho y la evaluación para ese derecho se detiene ahí:
            # una denegación solo neutraliza las concesiones POSTERIORES
            # a ella en la DACL. Una concesión ANTERIOR a la denegación
            # ya concedió el acceso antes de que se examine la
            # denegación, así que no la neutraliza nada y la ubicación
            # se rechaza. Antes se juntaban todas las denegaciones sin
            # mirar el orden, así que una DACL no canónica
            # (concesión-antes-de-denegación) se daba por segura aunque
            # otro usuario sí pudiera escribir. Solo neutraliza una
            # denegación al MISMO principal, o a Everyone (que incluye
            # a todos), que cubra TODOS los derechos concedidos. Una
            # denegación a otro principal no sirve: no se puede
            # verificar si el principal pertenece a ese grupo.
            remaining = write_mask
            for deny_index, deny_sid, deny_mask in denies:
                if deny_index > allow_index:
                    continue  # denegación posterior: no neutraliza
                if deny_sid == ace_sid or deny_sid == 'S-1-1-0':  # Everyone
                    remaining &= ~deny_mask
            if remaining:
                return False

        # 4. AccessCheck por cada derecho de escritura con el token
        # restringido. WRITE_DAC se evalúa siempre (1.6.5): el derecho
        # implícito del propietario no da falso positivo aquí porque el
        # segundo chequeo del token restringido usa solo los SIDs
        # restringidos, sin el SID del usuario (ver docstring).
        mapping = _GenericMapping(*_WINDOWS_FILE_GENERIC_MAPPING)
        privilege_set = ctypes.create_string_buffer(512)
        for right in _WINDOWS_WRITE_RIGHTS:
            granted = wintypes.DWORD()
            status = wintypes.BOOL()
            priv_len = wintypes.DWORD(ctypes.sizeof(privilege_set))
            # Contrato real de AccessCheck (1.6.5): el BOOL solo dice si
            # la llamada se ejecutó bien; AccessStatus dice si el acceso
            # está permitido. BOOL False = error real de la API
            # (fail-closed); BOOL True + AccessStatus False = denegado
            # (este derecho no se concede: se sigue con el siguiente);
            # BOOL True + AccessStatus True = concedido -> inseguro.
            if not advapi32.AccessCheck(descriptor, restricted_handle, right,
                                        ctypes.byref(mapping),
                                        privilege_set, ctypes.byref(priv_len),
                                        ctypes.byref(granted), ctypes.byref(status)):
                return False  # error de la API, no una denegación
            if status.value:
                return False  # el usuario no administrador puede escribir
        return True
    except Exception:
        return False
    finally:
        if kernel32 is not None:
            try:
                for address in allocated_sids:
                    if address:
                        kernel32.LocalFree(ctypes.c_void_p(address))
            except Exception:
                pass
            try:
                if descriptor is not None and descriptor.value:
                    kernel32.LocalFree(descriptor)
            except Exception:
                pass
            try:
                if restricted_token is not None and restricted_token.value:
                    kernel32.CloseHandle(restricted_token)
            except Exception:
                pass
            try:
                if token is not None and token.value:
                    kernel32.CloseHandle(token)
            except Exception:
                pass


def _location_permissions_secure(path):
    """True si `path` (archivo o directorio ya resuelto) no es escribible por
    usuarios no confiables en la plataforma actual. En plataformas
    desconocidas, False (fail-closed)."""
    if os.name == 'nt':
        return _windows_path_secure(path)
    if os.name == 'posix':
        return _posix_path_secure(path)
    return False


def _resolve_executable(name, root=None):
    """Resuelve un nombre desnudo al ejecutable real que se va a lanzar.

    Busca primero en el entorno propio de la app y luego en todos los
    directorios del PATH, en orden, y se queda con el primer candidato que
    supera TODOS los filtros: tiene que existir, ser un archivo no vacío y
    ejecutable, en Windows ser un ``.exe`` (``which`` puede devolver un
    ``.bat``/``.cmd`` plantado antes en el PATH, y eso es un script, no el
    ejecutable), no vivir dentro del proyecto abierto (``root``: el modelo
    puede escribir archivos allí, así que nada de lo que haya dentro es una
    ubicación confiable), vivir bajo una raíz de instalación confiable (ver
    ``_trusted_install_roots``) y tener permisos seguros (ver
    ``_location_permissions_secure``: el archivo resuelto, su directorio y
    el directorio del candidato sin resolver no pueden ser escribibles por
    usuarios no confiables). Esto último cierra H8 (1.6.3): una raíz
    confiable no garantiza permisos seguros, y un enlace en un directorio
    escribible por otros podría ser sustituido tras la resolución. La ruta
    que se comprueba es la RESUELTA: un enlace simbólico en un directorio
    confiable que apunte a un archivo plantado fuera resuelve fuera y se
    rechaza. Si ningún candidato es confiable, no se ejecuta nada (None)."""
    bare = _bare_executable_name(name)
    if bare is None:
        return None
    project = None
    if root is not None:
        try:
            project = Path(root).resolve()
        except OSError:
            project = None
    for candidate in _own_environment_candidates(bare) + _path_candidates(bare):
        try:
            real = candidate.resolve()
        except OSError:
            continue
        try:
            if not real.is_file() or real.stat().st_size == 0:
                continue
        except OSError:
            continue
        if os.name == 'nt':
            if real.suffix.lower() != '.exe':
                continue
        elif not os.access(real, os.X_OK):
            continue
        if project is not None:
            try:
                real.relative_to(project)
                continue  # dentro del proyecto: no confiable
            except ValueError:
                pass
        if not _is_trusted_location(real):
            continue
        # H8: la raíz confiable no basta; la ubicación tiene que tener
        # permisos seguros. Se comprueban el archivo resuelto, su
        # directorio y el directorio del candidato sin resolver (un enlace
        # en un directorio escribible por otros podría ser sustituido).
        if not _location_permissions_secure(Path(os.path.abspath(candidate)).parent):
            continue
        if not _location_permissions_secure(real):
            continue
        if not _location_permissions_secure(real.parent):
            continue
        return real
    return None


def parse_command(text, root=None):
    """Devuelve (args, cwd) si la orden está en la allowlist, o None.
    Nunca lanza: una orden no permitida simplemente se rechaza."""
    root = Path(root or WORK)
    text = str(text or '').strip()
    if not text or any(ch in text for ch in SHELL_METACHARS):
        return None
    try:
        args = _tokens(text)
    except ValueError:
        return None
    if not args:
        return None
    # Solo el nombre desnudo: una ruta (absoluta o relativa) se rechaza aquí
    # mismo, y la resolución al ejecutable real se hace en run(), justo
    # antes de lanzar el proceso (ver _resolve_executable).
    executable = _bare_executable_name(args[0])
    if executable is None:
        return None
    rest = args[1:]
    args = [executable] + rest

    if executable == 'git' and _git_allowed(rest, root):
        return args, root
    if executable in {'pip', 'pip3'} and rest and rest[0] in SAFE_PIP and not any(_dangerous(a) for a in rest[1:]):
        return args, root
    if executable in {'python', 'python3', 'py'}:
        if rest in (['--version'], ['-V']):
            return args, root
        # py_compile solo sobre archivos que estén dentro del proyecto abierto.
        # Ojo: `python -m py_compile` escribe el .pyc en __pycache__ junto
        # al fuente, así que NO es de solo lectura por sí mismo: `run()`
        # redirige la caché a un directorio temporal fuera del proyecto
        # (PYTHONPYCACHEPREFIX) y lo borra al terminar. Ver `run()`.
        if len(rest) == 3 and rest[:2] == ['-m', 'py_compile'] and inside(root / rest[2], root):
            return args, root
    if executable in {'node', 'npm'} and rest in (['--version'], ['-v']):
        return args, root
    return None


def describe(text, root=None):
    """Explica qué hará (o por qué se rechaza) una orden, para mostrarlo en la
    interfaz antes de ejecutarla."""
    parsed = parse_command(text, root)
    if parsed:
        return {'allowed': True, 'command': subprocess.list2cmdline(parsed[0]),
                'cwd': str(parsed[1]), 'reason': 'Orden permitida por la lista segura.'}
    reason = 'Orden no permitida.'
    if text and any(ch in text for ch in SHELL_METACHARS):
        reason = 'Se rechaza porque encadena varias órdenes o redirige salida.'
    return {'allowed': False, 'command': str(text or '').strip(), 'cwd': str(root or WORK), 'reason': reason}


def run(args, cwd):
    """Ejecuta una orden ya validada. Devuelve un dict con el resultado en vez
    de un objeto CompletedProcess, para poder enviarlo tal cual a la UI.

    Antes de lanzar nada, el primer argumento se resuelve al ejecutable real
    con ``_resolve_executable`` y es esa ruta absoluta la que se pasa a
    ``subprocess.run`` (con ``shell=False``): así ni una ruta plantada ni
    un cambio del PATH entre la validación y la ejecución pueden colar otro
    programa. Si no hay un ejecutable confiable, no se ejecuta nada.

    py_compile (1.6.5): ``python -m py_compile archivo.py`` escribe el
    .pyc en ``__pycache__`` junto al fuente, aunque la terminal promete
    órdenes de solo lectura. Se eligió redirigir la caché a un directorio
    temporal fuera del proyecto (PYTHONPYCACHEPREFIX, que py_compile
    respeta vía sys.pycache_prefix — comprobado en CPython 3.12: el .pyc
    cae bajo el prefijo y no aparece nada en el proyecto) y borrarlo al
    terminar, en vez de una compilación en memoria con compile(): esa
    opción exigiría reescribir la orden a ``python -c ...`` y rompería la
    trazabilidad entre lo que la UI muestra, lo que se audita y lo que se
    ejecuta, además de reintroducir quoting. El .pyc temporal se genera
    a partir de un archivo que el modelo ya puede escribir, pero solo se
    compila (no se ejecuta) y se borra con el directorio temporal."""
    audit('terminal', subprocess.list2cmdline(args))
    if not args:
        return {'ok': False, 'code': None, 'output': 'No se indicó ninguna orden.'}
    resolved = _resolve_executable(args[0], cwd)
    if resolved is None:
        return {'ok': False, 'code': None,
                'output': (f'No se encontró un ejecutable confiable para «{args[0]}»: '
                           'solo se ejecutan git, pip, python, node y npm instalados '
                           'en el sistema, nunca rutas ni archivos del proyecto.')}
    # Solo py_compile escribe (el .pyc): el resto de la allowlist es de
    # solo lectura y no necesita redirección. `parse_command` ya limita
    # py_compile a un único archivo dentro del proyecto abierto.
    cache_tmp = None
    env = None
    if (len(args) >= 4 and str(args[0]).lower() in {'python', 'python3', 'py'}
            and list(args[1:3]) == ['-m', 'py_compile']):
        cache_tmp = tempfile.TemporaryDirectory(prefix='mateo-pycompile-')
        env = dict(os.environ)
        env['PYTHONPYCACHEPREFIX'] = cache_tmp.name
    try:
        result = proceso.run([str(resolved)] + list(args[1:]), shell=False, cwd=str(cwd), capture_output=True,
                                text=True, timeout=30, errors='replace', env=env)
    except subprocess.TimeoutExpired:
        return {'ok': False, 'code': None, 'output': 'La orden tardó más de 30 segundos y se canceló.'}
    except FileNotFoundError:
        return {'ok': False, 'code': None, 'output': f'No se encontró el ejecutable: {args[0]}'}
    except OSError as exc:
        return {'ok': False, 'code': None, 'output': f'No se pudo ejecutar: {exc}'}
    finally:
        if cache_tmp is not None:
            cache_tmp.cleanup()
    output = (result.stdout or '') + (result.stderr or '')
    if not output.strip():
        output = 'La orden terminó sin salida.'
    if len(output) > MAX_OUTPUT_CHARS:
        output = output[:MAX_OUTPUT_CHARS] + f'\n… salida recortada ({len(output)} caracteres en total).'
    return {'ok': result.returncode == 0, 'code': result.returncode, 'output': output}


def execute(text, root=None):
    """Atajo: valida y ejecuta. Devuelve siempre un dict con `allowed`."""
    parsed = parse_command(text, root)
    if not parsed:
        info = describe(text, root)
        audit('terminal_blocked', str(text)[:200])
        return {'allowed': False, 'output': f'⛔ {info["reason"]}', 'code': None}
    result = run(*parsed)
    result['allowed'] = True
    return result
