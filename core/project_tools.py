from __future__ import annotations
import difflib, errno, json, os, re, secrets, shutil, stat
from datetime import datetime
from pathlib import Path
from .config import DATA

IGNORED = {'.git', '.venv', 'venv', 'node_modules', 'dist', 'build', '__pycache__',
           '.idea', '.vscode', 'coverage', '.mypy_cache', '.pytest_cache', '.next', 'target'}
EXT = {'.py', '.js', '.jsx', '.ts', '.tsx', '.html', '.css', '.json', '.md', '.toml',
       '.yaml', '.yml', '.java', '.c', '.cpp', '.h', '.hpp', '.go', '.rs', '.cs',
       '.php', '.sql', '.sh', '.bat', '.ps1'}

MAX_FILES = 2500
MAX_FILE_BYTES = 2_000_000
MAX_NEW_FILE_BYTES = 2_000_000


class ProjectIndex:
    """Índice de archivos de un proyecto.

    `scan()` recorre el árbol completo del proyecto. La UI lo llamaba desde
    `state()` en cada emisión de estado (crear chat, renombrar, enviar un
    mensaje, terminar de responder…), así que un proyecto grande se reescanaba
    decenas de veces por minuto. Ahora el resultado se cachea por ruta + mtime
    de la carpeta raíz y solo se recorre de nuevo cuando algo cambió."""

    _cache = {}

    def __init__(self, root, use_cache=True):
        self.root = Path(root).resolve()
        self.files = []
        self._use_cache = use_cache
        self.scan()

    @classmethod
    def invalidate(cls, root=None):
        if root is None:
            cls._cache.clear()
        else:
            cls._cache.pop(str(Path(root).resolve()), None)

    def _signature(self):
        try:
            return self.root.stat().st_mtime_ns
        except OSError:
            return None

    def scan(self):
        key = str(self.root)
        signature = self._signature()
        if self._use_cache and signature is not None:
            cached = self._cache.get(key)
            if cached and cached[0] == signature:
                self.files = list(cached[1])
                return len(self.files)
        self.files = []
        if not self.root.is_dir():
            return 0
        seen = set()
        for p in self.root.rglob('*'):
            if len(self.files) >= MAX_FILES:
                break
            try:
                if not p.is_file() or p.suffix.lower() not in EXT:
                    continue
                if any(x in IGNORED for x in p.parts):
                    continue
                if p.stat().st_size > MAX_FILE_BYTES:
                    continue
                # Un enlace simbólico dentro del proyecto puede apuntar fuera
                # de él (p. ej. a /etc o a otro disco): `is_file()` lo sigue
                # y `relevant()` leería ese contenido externo como si fuera
                # del proyecto. Se resuelve la ruta y solo se acepta si el
                # destino sigue dentro de la raíz; un enlace a un archivo
                # interno se acepta como ese archivo (y se deduplica).
                resolved = p.resolve()
                try:
                    resolved.relative_to(self.root)
                except ValueError:
                    continue
                if any(x in IGNORED for x in resolved.parts):
                    continue
                if resolved in seen:
                    continue
                seen.add(resolved)
            except OSError:
                continue
            self.files.append(resolved)
        if self._use_cache and signature is not None:
            self._cache[key] = (signature, list(self.files))
        return len(self.files)

    def summary(self):
        counts = {}
        for p in self.files:
            counts[p.suffix.lower()] = counts.get(p.suffix.lower(), 0) + 1
        top = '\n'.join(str(p.relative_to(self.root)) for p in self.files[:300])
        truncated = '' if len(self.files) <= 300 else f'\n… y {len(self.files) - 300} archivos más.'
        return (f'Proyecto: {self.root.name}\n'
                f'Ruta: {self.root}\n'
                f'Archivos indexados: {len(self.files)}\n'
                f'Tipos: {counts}\n\nÁrbol:\n{top}{truncated}')

    def relevant(self, query, limit=8, max_chars=28000):
        terms = set(re.findall(r'[\wáéíóúñ]{3,}', str(query).lower()))
        if not terms:
            return []
        ranked = []
        for p in self.files:
            try:
                rel = str(p.relative_to(self.root))
            except ValueError:
                continue
            low_rel = rel.lower()
            score = sum(5 for t in terms if t in low_rel)
            # Un archivo cuyo nombre coincide pesa más que uno que solo
            # menciona el término en el cuerpo.
            score += sum(3 for t in terms if Path(rel).stem.lower() == t)
            try:
                # Comprobación justo antes de leer: el índice se hizo en el
                # escaneo, pero el enlace o el archivo pueden haber cambiado
                # desde entonces. Solo se lee si la ruta resuelta sigue
                # dentro de la raíz del proyecto.
                resolved = p.resolve()
                resolved.relative_to(self.root)
                text = resolved.read_text(encoding='utf-8', errors='replace')
            except (OSError, ValueError):
                continue
            low = text.lower()
            score += sum(min(5, low.count(t)) for t in terms)
            if score:
                ranked.append((score, p, text))
        ranked.sort(key=lambda x: (-x[0], str(x[1])))
        out = []
        used = 0
        for _, p, text in ranked[:limit]:
            chunk = text[:8000]
            if used + len(chunk) > max_chars:
                chunk = chunk[:max(0, max_chars - used)]
            if not chunk:
                break
            out.append({'path': str(p.relative_to(self.root)), 'content': chunk})
            used += len(chunk)
        return out


# --------------------------------------------------------------------- JSON
def _escape_control_chars(text):
    """Escapa saltos de línea y tabulaciones que quedaron crudos DENTRO de una
    cadena JSON. Es el fallo más habitual de los modelos pequeños al generar
    `{"content": "...código con saltos de línea..."}`: el JSON es inválido y
    `json.loads` falla, así que el usuario veía "La respuesta no contiene
    cambios JSON válidos" aunque el modelo hubiera hecho bien el trabajo."""
    out = []
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                out.append(ch)
                escaped = False
                continue
            if ch == '\\':
                out.append(ch)
                escaped = True
                continue
            if ch == '"':
                out.append(ch)
                in_string = False
                continue
            if ch == '\n':
                out.append('\\n')
                continue
            if ch == '\r':
                out.append('\\r')
                continue
            if ch == '\t':
                out.append('\\t')
                continue
            if ord(ch) < 0x20:
                out.append('\\u%04x' % ord(ch))
                continue
            out.append(ch)
        else:
            if ch == '"':
                in_string = True
            out.append(ch)
    return ''.join(out)


def _balanced_object(text, start):
    """Devuelve el fragmento desde `start` hasta cerrar la llave que lo abre,
    respetando las cadenas. Sirve para recortar el JSON cuando el modelo añade
    texto explicativo antes o después."""
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in '{[':
            depth += 1
        elif ch in '}]':
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return text[start:]


def _candidate_payloads(text):
    """Genera posibles fragmentos JSON, de más limpio a más reparado. El orden
    importa: se prueban primero las versiones sin tocar y solo al final las
    reparaciones agresivas, que podrían alterar el contenido de una cadena."""
    fenced = re.search(r'```(?:json|JSON)?\s*([\s\S]*?)```', text)
    bodies = []
    if fenced:
        bodies.append(fenced.group(1))
    stripped = text.strip()
    if stripped and stripped != (fenced.group(1).strip() if fenced else None):
        bodies.append(stripped)
    start = text.find('{')
    if start >= 0:
        bodies.append(_balanced_object(text, start))
    start = text.find('[')
    if start >= 0:
        bodies.append(_balanced_object(text, start))
    seen = set()
    for body in bodies:
        body = body.strip()
        if not body or body in seen:
            continue
        seen.add(body)
        yield body
        repaired = _escape_control_chars(body)
        if repaired != body:
            yield repaired
        # Comas finales antes de cerrar, solo cuando van seguidas de un salto
        # de línea: es la forma habitual en que aparecen y no toca una coma
        # legítima dentro de una cadena.
        safe_comma = re.sub(r',(\s*\n\s*)([}\]])', r'\1\2', repaired)
        if safe_comma != repaired:
            yield safe_comma
        # Último recurso: cualquier coma justo antes de } o ].
        aggressive = re.sub(r',(\s*)([}\]])', r'\1\2', safe_comma)
        if aggressive != safe_comma:
            yield aggressive


def _extract_changes(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ('changes', 'cambios', 'files', 'archivos'):
            value = data.get(key)
            if isinstance(value, list):
                return value
        # Algunos modelos devuelven un único cambio suelto, sin envolverlo.
        if 'path' in data and 'content' in data:
            return [data]
    return None


def parse_changes(text):
    """Extrae la lista de cambios de la respuesta del modelo, tolerando las
    imprecisiones habituales de un modelo de 3B: texto alrededor del JSON,
    saltos de línea crudos dentro de las cadenas, comas finales o una lista
    en lugar del objeto con la clave `changes`."""
    if not text or not str(text).strip():
        raise ValueError('La respuesta está vacía: no hay cambios que aplicar.')
    last_error = None
    for body in _candidate_payloads(str(text)):
        try:
            data = json.loads(body)
        except (json.JSONDecodeError, ValueError) as exc:
            last_error = exc
            continue
        changes = _extract_changes(data)
        if changes:
            return _normalize(changes)
    detail = f' ({last_error})' if last_error else ''
    raise ValueError('La respuesta no contiene cambios JSON válidos' + detail +
                     '. Pide los cambios de nuevo con "Generar cambios".')


def _normalize(changes):
    normalized = []
    for item in changes:
        if not isinstance(item, dict):
            continue
        path = item.get('path') or item.get('ruta') or item.get('file')
        if not path:
            continue
        content = item.get('content')
        if content is None:
            content = item.get('contenido', item.get('text', ''))
        normalized.append({'path': str(path), 'content': str(content)})
    if not normalized:
        raise ValueError('Ningún cambio incluía una ruta de archivo válida.')
    return normalized


def _safe_target(root, rel):
    """Resuelve una ruta relativa dentro del proyecto y lanza si se sale."""
    rel = Path(str(rel))
    if rel.is_absolute() or '..' in rel.parts:
        raise ValueError(f'Ruta fuera del proyecto bloqueada: {rel}')
    root = Path(root).resolve()
    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise ValueError(f'Ruta fuera del proyecto bloqueada: {rel}')
    return target


def preview_changes(root, changes):
    parts = []
    created = modified = unchanged = 0
    for item in changes:
        target = _safe_target(root, item.get('path', ''))
        new = str(item.get('content', ''))
        # Lectura segura: sin seguir enlaces y verificando el descriptor.
        old = _read_text_secure(target, Path(root).resolve()) if target.exists() else ''
        if old == new:
            unchanged += 1
            continue
        if target.exists():
            modified += 1
        else:
            created += 1
        rel = target.relative_to(Path(root).resolve())
        parts.append(''.join(difflib.unified_diff(
            old.splitlines(True), new.splitlines(True),
            fromfile='a/' + str(rel), tofile='b/' + str(rel))))
    if not parts:
        return ''
    header = f'Resumen: {created} archivo(s) nuevo(s), {modified} modificado(s), {unchanged} sin cambios.\n\n'
    return header + '\n'.join(parts)


# ------------------------------------------------- lectura/escritura segura
# TOCTOU de enlaces (1.6.5): entre resolver una ruta y abrir el archivo, un
# enlace simbólico puede cambiar y la apertura seguirlo fuera del proyecto.
# El arreglo de 1.6.4 resolvía y re-comprobaba ANTES de leer; eso deja una
# ventana pequeña. Estas ayudas cierran lo que se puede cerrar:
#   * Linux/POSIX: apertura con O_NOFOLLOW (si el destino es un enlace,
#     open() falla con ELOOP en vez de seguirlo) y tras abrir se verifica
#     el destino REAL del descriptor (vía /proc/self/fd, o comparando
#     (st_dev, st_ino) del descriptor con un stat nuevo de la ruta) y que
#     sea un archivo regular. ChatGPT dio este mecanismo por adecuado.
#   * Windows (1.6.6): no existe O_NOFOLLOW (vale 0), así que la rama POSIX
#     no protege nada ahí: `os.open` sigue el enlace, los dos `stat` de la
#     comprobación de identidad siguen el mismo enlace y pasan, y sin
#     /proc la comprobación de raíz se saltaba. Por eso en Windows la
#     lectura va por CreateFileW con FILE_FLAG_OPEN_REPARSE_POINT (el
#     identificador se abre sobre el reparse point mismo, sin seguirlo),
#     se rechaza cualquier reparse point (atributo
#     FILE_ATTRIBUTE_REPARSE_POINT), se obtiene la ruta final del
#     identificador abierto (GetFinalPathNameByHandleW) y se comprueba que
#     sigue dentro del proyecto, y se verifica la identidad del archivo
#     (dwVolumeSerialNumber + nFileIndexHigh/Low de
#     GetFileInformationByHandle) antes y después de leer. Cualquier error
#     de la API Win32 rechaza la lectura (fail-closed).
#     La rama Windows solo puede verificarse por código + simulación en
#     esta VM Linux: `_FakeWin32` reproduce el contrato real de
#     CreateFileW/GetFinalPathNameByHandleW/GetFileInformationByHandle y
#     los tests la usan. En Windows real no se ha probado.
# Riesgo residual, con honestidad: un atacante local con escritura en el
# proyecto que intercambie el archivo en la ventana exacta entre la
# apertura y la lectura seguiría pudiendo colar contenido distinto, pero
# la re-verificación de identidad, tamaño y marca de tiempo tras leer lo
# detecta y la lectura se rechaza en vez de devolver el contenido
# sustituido. (1.6.7) Además la apertura Windows ya no comparte escritura
# ni borrado (solo FILE_SHARE_READ): un escritor normal no puede abrir el
# archivo mientras se lee, y un escritor que ya lo tuviera abierto hace
# fallar la apertura en vez de colar contenido a medias. Queda el caso
# de un escritor por memoria mapeada (un mapeo creado antes de nuestra
# apertura puede seguir escribiendo) y el de una reescritura del mismo
# tamaño con la marca de tiempo restaurada a mano en la misma ventana:
# ambos los detecta la comprobación de tamaño/marca solo si cambian, así
# que un cambio silencioso de ese tipo seguiría siendo posible en
# teoría, aunque requiera un atacante local activo en el instante exacto
# de la lectura. La sustitución final (os.replace / Path.replace) NO
# sigue enlaces: si el destino fuera un enlace, renombrar lo sustituye
# a él, no escribe a través de él. Por eso el punto crítico es la LECTURA
# (respaldo, contenido anterior) y la restauración, que son las que usan
# estas ayudas; y la CADENA DE PADRES en la escritura (ver
# `_verify_parent_chain`, 1.6.7 A-04, y las operaciones ancladas de
# 1.6.8: `_open_parent_chain_fd` / `_rename_anchored` en POSIX y
# `_pin_parent_chain_win32` en Windows): un padre convertido en enlace
# tras validar desviaría el temporal y el `replace()` fuera del proyecto.
_O_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)
_O_DIRECTORY = getattr(os, 'O_DIRECTORY', 0)
# Apertura de un directorio sin seguir enlaces (openat): O_RDONLY +
# O_DIRECTORY (+ O_NOFOLLOW). `os.open` con `dir_fd` es el `openat` de
# Python y `os.rename(..., src_dir_fd=, dst_dir_fd=)` el `renameat`.
_OPEN_DIR_FLAGS = os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW

# --- Constantes Win32 para la rama Windows de la lectura segura --------
_WIN32_GENERIC_READ = 0x80000000
_WIN32_GENERIC_WRITE = 0x40000000
# FILE_WRITE_ATTRIBUTES (0x00000100): derecho específico que exige
# SetFileTime. Está incluido en el mapeo genérico de GENERIC_WRITE,
# pero NO en el de GENERIC_READ: un identificador abierto solo para
# leer no puede fijar tiempos (1.6.17, REG-01).
_WIN32_FILE_WRITE_ATTRIBUTES = 0x00000100
# WRITE_DAC (0x00040000): derecho específico que exige SetSecurityInfo
# para escribir la DACL. NO está incluido en el mapeo genérico de
# GENERIC_WRITE (FILE_GENERIC_WRITE = STANDARD_RIGHTS_WRITE + FILE_WRITE_
# DATA + FILE_WRITE_ATTRIBUTES + FILE_WRITE_EA + FILE_APPEND_DATA +
# SYNCHRONIZE; STANDARD_RIGHTS_WRITE es solo READ_CONTROL): un
# identificador abierto solo con GENERIC_WRITE no puede aplicar una
# DACL salvo por la excepción de propietario (el propietario del objeto
# puede escribir su DACL sin WRITE_DAC). Los llamadores que usan
# `set_security_info` piden WRITE_DAC explícito (1.6.18).
_WIN32_WRITE_DAC = 0x00040000
_WIN32_FILE_SHARE_READ = 0x00000001
_WIN32_FILE_SHARE_WRITE = 0x00000002
_WIN32_FILE_SHARE_DELETE = 0x00000004
_WIN32_OPEN_EXISTING = 3
_WIN32_CREATE_NEW = 4
_WIN32_FILE_BEGIN = 0
# FILETIME: intervalos de 100 ns desde 1601-01-01. Diferencia con la
# época Unix (1970-01-01) en unidades de 100 ns.
_WIN32_FILETIME_EPOCH_OFFSET = 116444736000000000
# Granularidad de FILETIME: 100 ns. Un mtime en ns convertido a FILETIME
# y leído de vuelta puede diferir hasta 99 ns del original.
_WIN32_FILETIME_GRANULARITY_NS = 100
# Errores Win32 que se traducen a errno de Python para que el llamador
# distinga "no existe" (crear) de "ya existe" (reintentar la apertura).
_WIN32_ERROR_TO_ERRNO = {
    2: errno.ENOENT,    # ERROR_FILE_NOT_FOUND
    3: errno.ENOENT,    # ERROR_PATH_NOT_FOUND
    5: errno.EACCES,    # ERROR_ACCESS_DENIED
    32: errno.EACCES,   # ERROR_SHARING_VIOLATION
    183: errno.EEXIST,  # ERROR_ALREADY_EXISTS
}
_WIN32_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_WIN32_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_WIN32_FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
_WIN32_FILE_ATTRIBUTE_DIRECTORY = 0x00000010
_WIN32_INVALID_HANDLE_VALUE = 0xFFFFFFFFFFFFFFFF
# Acceso DELETE para abrir un archivo con el fin de borrarlo POR
# IDENTIFICADOR (1.6.14, residual): `SetFileInformationByHandle` con
# `FileDispositionInfo` borra el objeto abierto, sin resolver ninguna
# ruta, así que un intercambio del componente final entre la
# comprobación y el borrado ya no puede borrar otro archivo.
_WIN32_DELETE = 0x00010000
_WIN32_FILE_DISPOSITION_INFO = 4  # FILE_INFO_BY_HANDLE_CLASS: FileDispositionInfo


def _strip_extended_path_prefix(path):
    r"""Quita el prefijo `\\?\` (o `\\?\UNC\`) que GetFinalPathNameByHandleW
    antepone a la ruta final, para poder compararla con la raíz."""
    if path.startswith('\\\\?\\UNC\\'):
        return '\\\\' + path[8:]
    if path.startswith('\\\\?\\'):
        return path[4:]
    return path


def _check_final_path_within_root_resolved(final_path, root_resolved):
    """Comprueba que la ruta final (ya canónica) siga dentro de
    `root_resolved`, una raíz YA resuelta/fijada. A diferencia de
    `_check_final_path_within_root`, NO vuelve a resolver la raíz: si la
    raíz se resolviera en cada llamada, una raíz sustituida por un enlace
    después de fijarla pasaría la comprobación (1.6.12, H-03A raíz).
    La comparación es insensible a mayúsculas/minúsculas en Windows
    (os.path.normcase) y sensible en POSIX. Lanza OSError si se sale."""
    final_norm = os.path.normcase(_strip_extended_path_prefix(str(final_path)))
    root_norm = os.path.normcase(str(root_resolved))
    try:
        Path(final_norm).relative_to(Path(root_norm))
    except ValueError:
        raise OSError(f'Archivo fuera del proyecto: {final_path}')


def _check_final_path_within_root(final_path, root):
    """Comprueba que la ruta final (ya canónica) siga dentro de `root`.
    La comparación es insensible a mayúsculas/minúsculas en Windows
    (os.path.normcase) y sensible en POSIX. Lanza OSError si se sale."""
    _check_final_path_within_root_resolved(final_path, Path(root).resolve())


def _check_pinned_root_matches_resolved(root_final, root_resolved):
    """(1.6.13, H-03A resto) La raíz FIJADA tiene que ser la MISMA que la
    raíz resuelta ANTES del pin. Si un directorio ANCESTRO de la raíz se
    sustituyó por un enlace/junction entre la resolución y el pin, el
    pin fija un directorio fuera del proyecto y su ruta final no
    coincide con la resuelta: comprobar la pertenencia del destino
    contra esa ruta final pasaría para archivos exteriores, así que se
    rechaza sin escribir nada. La comparación es insensible a
    mayúsculas/minúsculas en Windows (normcase) y sensible en POSIX.
    Lanza OSError si no coinciden."""
    if os.path.normcase(str(root_final)) != os.path.normcase(str(root_resolved)):
        raise OSError(
            f'La raíz fijada {root_final} no coincide con la raíz resuelta '
            f'{root_resolved}: un directorio ancestro pudo sustituirse '
            'antes del pin; se cancela sin escribir fuera del proyecto.')


def _win32_filetime_from_ns(ns):
    """Convierte nanosegundos desde la época Unix a unidades FILETIME
    (intervalos de 100 ns desde 1601-01-01). Devuelve None para None, 0
    o negativos: SetFileTime con NULL deja esa marca sin tocar, y un
    mtime 0 (1970-01-01 exacto) no es una marca real de respaldo. Lanza
    OSError si el valor no cabe en un FILETIME de 64 bits."""
    if ns is None or ns <= 0:
        return None
    value = ns // _WIN32_FILETIME_GRANULARITY_NS + _WIN32_FILETIME_EPOCH_OFFSET
    if value >= (1 << 64):
        raise OSError('Marca de tiempo fuera del rango de FILETIME.')
    return value


def _win32_filetime_to_ns(filetime):
    """Convierte unidades FILETIME (intervalos de 100 ns desde
    1601-01-01) a nanosegundos desde la época Unix. Es la inversa de
    `_win32_filetime_from_ns` (1.6.14, H-07): `get_file_info` devuelve
    las marcas en ns en AMBOS backends, así que la lectura segura puede
    devolver la meta pre-lectura sin depender del backend."""
    return (filetime - _WIN32_FILETIME_EPOCH_OFFSET) * _WIN32_FILETIME_GRANULARITY_NS


class _RealWin32:
    """Backend Win32 real (ctypes) para la lectura segura en Windows y,
    desde 1.6.11 (H-03), para la restauración anclada
    (`_restore_file_secure_win32`).

    Desde 1.6.12 (H-03A/H-03B) la restauración ya NO abre con
    CREATE_ALWAYS antes de validar: abre el destino existente con
    OPEN_EXISTING (sin truncar), verifica el objeto abierto y las marcas
    de tiempo se fijan por identificador con SetFileTime
    (`set_file_time`), nunca con `os.utime` por ruta. `open_for_write`
    (CREATE_ALWAYS) se eliminó: era el primitivo que truncaba antes de
    validar. Desde 1.6.13 (H-04) la restauración ya NO trunca el destino
    existente ni siquiera tras validarlo: el contenido va a un temporal
    que se sustituye atómicamente (`_write_temp_win32` +
    `Path.replace`); `set_end_of_file` queda en el backend como
    primitiva válida, pero ya no está en el camino de restauración.

    Solo se instancia en Windows (`os.name == 'nt'`); en cualquier otro
    sistema el acceso a `ctypes.windll` falla y se lanza OSError
    (fail-closed). Cada método lanza OSError ante cualquier error de la
    API, nunca devuelve un valor a medias."""

    def __init__(self):
        try:
            import ctypes
            from ctypes import wintypes
            kernel32 = ctypes.windll.kernel32
            # (1.6.15, H-08B) advapi32 para GetSecurityInfo /
            # SetSecurityInfo (transferencia de la DACL por
            # identificador) y msvcrt para _get_osfhandle (identidad
            # del descriptor CRT, H-08A). Como el resto del backend,
            # cualquier fallo al resolverlos es fail-closed.
            advapi32 = ctypes.windll.advapi32
            msvcrt = ctypes.windll.msvcrt
        except Exception as exc:
            raise OSError('La rama Windows de la lectura segura solo funciona en Windows') from exc
        self._ctypes = ctypes
        self._wintypes = wintypes
        self._kernel32 = kernel32
        self._advapi32 = advapi32
        self._msvcrt = msvcrt

        class _ByHandleFileInformation(ctypes.Structure):
            _fields_ = [
                ('dwFileAttributes', wintypes.DWORD),
                ('ftCreationTimeLow', wintypes.DWORD),
                ('ftCreationTimeHigh', wintypes.DWORD),
                ('ftLastAccessTimeLow', wintypes.DWORD),
                ('ftLastAccessTimeHigh', wintypes.DWORD),
                ('ftLastWriteTimeLow', wintypes.DWORD),
                ('ftLastWriteTimeHigh', wintypes.DWORD),
                ('dwVolumeSerialNumber', wintypes.DWORD),
                ('nFileSizeHigh', wintypes.DWORD),
                ('nFileSizeLow', wintypes.DWORD),
                ('nNumberOfLinks', wintypes.DWORD),
                ('nFileIndexHigh', wintypes.DWORD),
                ('nFileIndexLow', wintypes.DWORD),
            ]

        self._FileInfo = _ByHandleFileInformation

        class _FileTime(ctypes.Structure):
            _fields_ = [('dwLowDateTime', wintypes.DWORD),
                        ('dwHighDateTime', wintypes.DWORD)]

        self._FileTime = _FileTime

        class _FileDispositionInfo(ctypes.Structure):
            # FILE_DISPOSITION_INFO (1.6.14, residual): DeleteFile en
            # TRUE marca el objeto abierto para borrarlo cuando se
            # cierre el último identificador (borrado por identificador,
            # sin resolver ninguna ruta).
            _fields_ = [('DeleteFile', wintypes.BOOL)]

        self._FileDispositionInfo = _FileDispositionInfo
        kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                         wintypes.DWORD, wintypes.LPVOID,
                                         wintypes.DWORD, wintypes.DWORD,
                                         wintypes.HANDLE]
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.SetFilePointer.argtypes = [wintypes.HANDLE, wintypes.LONG,
                                            ctypes.POINTER(wintypes.LONG),
                                            wintypes.DWORD]
        kernel32.SetFilePointer.restype = wintypes.DWORD
        kernel32.SetEndOfFile.argtypes = [wintypes.HANDLE]
        kernel32.SetEndOfFile.restype = wintypes.BOOL
        kernel32.SetFileTime.argtypes = [wintypes.HANDLE,
                                         ctypes.POINTER(_FileTime),
                                         ctypes.POINTER(_FileTime),
                                         ctypes.POINTER(_FileTime)]
        kernel32.SetFileTime.restype = wintypes.BOOL
        kernel32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE,
                                                       wintypes.LPWSTR,
                                                       wintypes.DWORD,
                                                       wintypes.DWORD]
        kernel32.GetFinalPathNameByHandleW.restype = wintypes.DWORD
        kernel32.GetFileInformationByHandle.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_ByHandleFileInformation)]
        kernel32.GetFileInformationByHandle.restype = wintypes.BOOL
        kernel32.ReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID,
                                      wintypes.DWORD,
                                      ctypes.POINTER(wintypes.DWORD),
                                      wintypes.LPVOID]
        kernel32.ReadFile.restype = wintypes.BOOL
        kernel32.WriteFile.argtypes = [wintypes.HANDLE, wintypes.LPCVOID,
                                       wintypes.DWORD,
                                       ctypes.POINTER(wintypes.DWORD),
                                       wintypes.LPVOID]
        kernel32.WriteFile.restype = wintypes.BOOL
        kernel32.FlushFileBuffers.argtypes = [wintypes.HANDLE]
        kernel32.FlushFileBuffers.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.GetLastError.argtypes = []
        kernel32.GetLastError.restype = wintypes.DWORD
        kernel32.SetFileInformationByHandle.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
        kernel32.SetFileInformationByHandle.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        # (1.6.15, H-08B) GetSecurityInfo / SetSecurityInfo devuelven el
        # código de error Win32 (0 = éxito), no BOOL. SE_FILE_OBJECT =
        # 1; DACL_SECURITY_INFORMATION = 0x00000004. Solo se transfiere
        # la DACL (ver `get_security_info`): el propietario y la SACL
        # quedan fuera a propósito — transferir el propietario exige
        # privilegios de restauración / toma de posesión que un proceso
        # normal no tiene, y la SACL exige SeSecurityPrivilege.
        advapi32.GetSecurityInfo.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p)]
        advapi32.GetSecurityInfo.restype = wintypes.DWORD
        advapi32.SetSecurityInfo.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p]
        advapi32.SetSecurityInfo.restype = wintypes.DWORD
        # (1.6.15, H-08A) _get_osfhandle traduce un descriptor CRT
        # (el de `os.open`) a su HANDLE Win32 subyacente. Ese HANDLE
        # pertenece al descriptor: NO se cierra nunca (lo cierra
        # `os.close(fd)`); solo se consulta con
        # GetFileInformationByHandle.
        msvcrt._get_osfhandle.argtypes = [ctypes.c_int]
        msvcrt._get_osfhandle.restype = ctypes.c_void_p

    def _last_error(self):
        return self._kernel32.GetLastError()

    def _raise_last_error(self, msg):
        """Lanza OSError con el último error Win32. Los errores que el
        llamador distingue (no existe / ya existe / acceso denegado)
        llevan su errno de Python; el resto, solo el código Win32."""
        code = self._last_error()
        err = _WIN32_ERROR_TO_ERRNO.get(code)
        if err is not None:
            raise OSError(err, f'{msg}: error Win32 {code}')
        raise OSError(f'{msg}: error Win32 {code}')

    def open(self, path, open_reparse_point, is_dir=False,
             share=_WIN32_FILE_SHARE_READ, access=_WIN32_GENERIC_READ):
        """CreateFileW con el modo de compartición restringido (1.6.7):
        solo FILE_SHARE_READ. Antes se abría con READ | WRITE | DELETE,
        así que otro proceso podía modificar o borrar el archivo mientras
        se leía y la identidad (volumen + índice) seguir igual: la
        re-verificación tras leer no lo detectaba. Con compartición de
        solo lectura, ningún proceso puede abrir el archivo para escribir
        ni borrarlo mientras este identificador esté abierto; un escritor
        que YA lo tuviera abierto antes que nosotros hace fallar ESTA
        apertura (fail-closed) en vez de devolvernos contenido a medias.
        `is_dir` añade FILE_FLAG_BACKUP_SEMANTICS (obligatorio en Windows
        para abrir un directorio) y se usa para verificar cadenas de
        directorios padre (`_verify_parent_chain_win32`).
        `access` es el acceso pedido a CreateFileW (por defecto
        GENERIC_READ); la lectura segura (1.6.17, REG-01) pide
        GENERIC_READ | FILE_WRITE_ATTRIBUTES para poder restaurar el
        atime con `set_file_time` sobre el mismo identificador — con
        solo GENERIC_READ, SetFileTime falla con acceso denegado en
        Windows real. Los demás llamadores usan el valor por defecto."""
        flags = _WIN32_FILE_FLAG_OPEN_REPARSE_POINT if open_reparse_point else 0
        if is_dir:
            flags |= _WIN32_FILE_FLAG_BACKUP_SEMANTICS
        handle = self._kernel32.CreateFileW(
            str(path), access, share,
            None, _WIN32_OPEN_EXISTING, flags, None)
        if not handle or handle == _WIN32_INVALID_HANDLE_VALUE:
            raise OSError(f'No se pudo abrir {path}: error Win32 {self._last_error()}')
        return handle

    def get_final_path(self, handle):
        needed = self._kernel32.GetFinalPathNameByHandleW(handle, None, 0, 0)
        if not needed:
            raise OSError(f'No se pudo obtener la ruta final: error Win32 {self._last_error()}')
        buf = self._ctypes.create_unicode_buffer(needed)
        got = self._kernel32.GetFinalPathNameByHandleW(handle, buf, needed, 0)
        if not got:
            raise OSError(f'No se pudo obtener la ruta final: error Win32 {self._last_error()}')
        return buf.value

    def _info_to_dict(self, info):
        # (1.6.7) Tamaño y última escritura, para la comprobación de
        # estabilidad de la lectura: la identidad (volumen + índice) no
        # cambia si otro proceso modifica el contenido in situ.
        # (1.6.13, H-04) Número de enlaces: un destino con más de un
        # enlace (hardlink a un archivo de fuera) se rechaza antes de
        # sustituirlo, en la puerta de verificación y tras el reemplazo.
        # (1.6.14, H-07) Las marcas se devuelven en NANOSEGUNDOS desde
        # la época Unix en AMBOS backends (antes `last_write_time` era
        # FILETIME aquí y ns en el simulador): la lectura segura
        # devuelve la meta pre-lectura y `last_access_time` (nuevo, de
        # ftLastAccessTime, ya en la struct) es lo que permite preservar
        # el atime sin leerlo después de medirlo. La clave de
        # estabilidad solo compara dentro del mismo backend, así que el
        # cambio de unidades no la afecta.
        return {'attributes': info.dwFileAttributes,
                'volume_serial': info.dwVolumeSerialNumber,
                'file_index_high': info.nFileIndexHigh,
                'file_index_low': info.nFileIndexLow,
                'size': (info.nFileSizeHigh << 32) | info.nFileSizeLow,
                'last_write_time': _win32_filetime_to_ns(
                    (info.ftLastWriteTimeHigh << 32) | info.ftLastWriteTimeLow),
                'last_access_time': _win32_filetime_to_ns(
                    (info.ftLastAccessTimeHigh << 32) | info.ftLastAccessTimeLow),
                'number_of_links': info.nNumberOfLinks}

    def get_file_info(self, handle):
        info = self._FileInfo()
        if not self._kernel32.GetFileInformationByHandle(handle, self._ctypes.byref(info)):
            raise OSError(f'No se pudo obtener la información del archivo: error Win32 {self._last_error()}')
        return self._info_to_dict(info)

    def get_file_info_by_fd(self, fd):
        """GetFileInformationByHandle sobre el HANDLE Win32 que subyace
        a un descriptor CRT (1.6.15, H-08A): `msvcrt._get_osfhandle(fd)`
        traduce el fd al HANDLE sin abrir nada por ruta, así que la
        identidad (volumen + índice) que devuelve es la del objeto que
        ese descriptor tiene abierto, no la de lo que la ruta apunte
        ahora. `_copy_file_secure_win32` la captura ANTES de cerrar el
        descriptor y la compara con la del identificador reabierto: un
        sustituto en la misma ruta tiene otra identidad y se detecta
        sin tocarlo. El HANDLE devuelto pertenece al descriptor y NO
        se cierra aquí (lo cierra `os.close(fd)`). Lanza OSError ante
        cualquier error, igual que `get_file_info`. Devuelve el mismo
        diccionario que `get_file_info`."""
        handle = self._msvcrt._get_osfhandle(fd)
        if not handle or handle == _WIN32_INVALID_HANDLE_VALUE:
            raise OSError(f'No se pudo obtener el identificador Win32 del descriptor {fd}')
        info = self._FileInfo()
        if not self._kernel32.GetFileInformationByHandle(handle, self._ctypes.byref(info)):
            raise OSError(f'No se pudo obtener la información del archivo: error Win32 {self._last_error()}')
        return self._info_to_dict(info)

    def get_security_info(self, handle):
        """GetSecurityInfo sobre un identificador ya abierto (1.6.15,
        H-08B): lee SOLO la DACL del objeto (DACL_SECURITY_INFORMATION
        sobre SE_FILE_OBJECT). Devuelve un descriptor de seguridad
        opaco — una tupla `(descriptor, dacl)` de direcciones — que el
        llamador pasa tal cual a `set_security_info` y luego libera
        con `free_security_descriptor`; no es un valor para inspeccionar
        ni para guardar. El descriptor lo asigna GetSecurityInfo con
        LocalAlloc y sigue siendo válido aunque se cierre el
        identificador del que se leyó. Solo se transfiere la DACL, a
        propósito: transferir el PROPIETARIO exige privilegios de
        restauración / toma de posesión (SeRestorePrivilege /
        SeTakeOwnershipPrivilege) que un proceso normal no tiene, así
        que intentarlo haría fallar en cerrado cualquier copia hecha
        por un usuario sin esos privilegios; el propietario del
        respaldo queda como el usuario que ejecuta la herramienta, que
        es quien lo creó. La SACL tampoco se transfiere (exige
        SeSecurityPrivilege). El identificador de ORIGEN necesita
        READ_CONTROL (incluido en GENERIC_READ, con el que se abren
        los identificadores de lectura) y el de DESTINO necesita
        WRITE_DAC, que NO está incluido en GENERIC_WRITE (1.6.18):
        los llamadores que aplican la DACL con `set_security_info`
        piden WRITE_DAC explícito al abrir el destino (en la práctica
        el propietario del objeto puede escribir su DACL sin WRITE_DAC
        y ambos destinos los crea el propio proceso, pero no se depende
        de esa excepción). Lanza OSError si la API falla."""
        p_owner = self._ctypes.c_void_p()
        p_group = self._ctypes.c_void_p()
        p_dacl = self._ctypes.c_void_p()
        p_sacl = self._ctypes.c_void_p()
        p_sd = self._ctypes.c_void_p()
        rc = self._advapi32.GetSecurityInfo(
            handle, 1, 0x00000004,  # SE_FILE_OBJECT, DACL_SECURITY_INFORMATION
            self._ctypes.byref(p_owner), self._ctypes.byref(p_group),
            self._ctypes.byref(p_dacl), self._ctypes.byref(p_sacl),
            self._ctypes.byref(p_sd))
        if rc != 0:
            raise OSError(f'No se pudo leer la DACL del archivo: error Win32 {rc}')
        if not p_sd.value or not p_dacl.value:
            if p_sd.value:
                self._kernel32.LocalFree(p_sd)
            raise OSError('GetSecurityInfo no devolvió descriptor de seguridad ni DACL.')
        return (p_sd.value, p_dacl.value)

    def set_security_info(self, handle, descriptor):
        """SetSecurityInfo sobre un identificador ya abierto (1.6.15,
        H-08B): aplica la DACL que `get_security_info` leyó del
        origen. `descriptor` tiene que ser el valor opaco que devolvió
        `get_security_info` (una tupla `(descriptor, dacl)`); cualquier
        otro valor lanza OSError sin tocar nada. Solo se escribe la
        DACL (DACL_SECURITY_INFORMATION): propietario, grupo y SACL se
        pasan como NULL, así que no cambian. El identificador tiene que
        haberse abierto con WRITE_DAC (1.6.18; no está en GENERIC_WRITE):
        sin él, SetSecurityInfo falla con ERROR_ACCESS_DENIED salvo por
        la excepción de propietario. Lanza OSError si la API
        falla: el llamador debe fallar en cerrado (el respaldo no queda
        parcialmente aceptado)."""
        if (not isinstance(descriptor, tuple) or len(descriptor) != 2
                or not descriptor[0] or not descriptor[1]):
            raise OSError('Descriptor de seguridad inválido para SetSecurityInfo.')
        rc = self._advapi32.SetSecurityInfo(
            handle, 1, 0x00000004,  # SE_FILE_OBJECT, DACL_SECURITY_INFORMATION
            None, None, descriptor[1], None)
        if rc != 0:
            raise OSError(f'No se pudo aplicar la DACL al archivo: error Win32 {rc}')

    def free_security_descriptor(self, descriptor):
        """Libera el descriptor que devolvió `get_security_info`
        (1.6.15, H-08B): LocalFree sobre la asignación de
        GetSecurityInfo. Best-effort y silencioso: se llama desde un
        `finally` y un fallo al liberar no debe tapar el error real ni
        convertir un éxito en un fallo."""
        try:
            if isinstance(descriptor, tuple) and len(descriptor) == 2 and descriptor[0]:
                self._kernel32.LocalFree(descriptor[0])
        except Exception:
            pass

    def read(self, handle, size):
        buf = self._ctypes.create_string_buffer(size)
        read = self._wintypes.DWORD(0)
        if not self._kernel32.ReadFile(handle, buf, size,
                                       self._ctypes.byref(read), None):
            raise OSError(f'Error al leer el archivo: error Win32 {self._last_error()}')
        return buf.raw[:read.value]

    def open_existing(self, path, share=_WIN32_FILE_SHARE_READ,
                      access=_WIN32_GENERIC_WRITE):
        """CreateFileW para escribir sobre un archivo EXISTENTE
        (restauración anclada, 1.6.12 H-03A): GENERIC_WRITE +
        OPEN_EXISTING (sin crear ni truncar) + FILE_FLAG_OPEN_REPARSE_
        POINT, con compartición de SOLO lectura (sin WRITE ni DELETE,
        como la lectura segura de 1.6.7). Sobre un enlace devuelve un
        identificador SOBRE EL PROPIO ENLACE (nunca su destino); el
        llamador lo detecta por `get_file_info` antes de escribir o
        truncar. Si no existe, lanza OSError con errno ENOENT y el
        llamador crea con `open_create_new`. Si es un directorio, la
        apertura falla (ERROR_ACCESS_DENIED en Windows real). `access`
        es el acceso pedido a CreateFileW (por defecto GENERIC_WRITE):
        los llamadores que además borran el objeto por identificador
        (`delete_by_handle`, que exige acceso DELETE) o aplican su DACL
        (`set_security_info`, que exige WRITE_DAC) piden
        GENERIC_WRITE | DELETE | WRITE_DAC y compartición READ | DELETE
        (1.6.18)."""
        handle = self._kernel32.CreateFileW(
            str(path), access, share,
            None, _WIN32_OPEN_EXISTING,
            _WIN32_FILE_FLAG_OPEN_REPARSE_POINT, None)
        if not handle or handle == _WIN32_INVALID_HANDLE_VALUE:
            self._raise_last_error(f'No se pudo abrir {path} para escribir')
        return handle

    def open_create_new(self, path, share=_WIN32_FILE_SHARE_READ):
        """CreateFileW para crear el destino cuando no existe
        (restauración anclada, 1.6.12 H-03A): GENERIC_WRITE + CREATE_NEW
        (falla con ERROR_ALREADY_EXISTS si otro proceso lo creó entre
        tanto; el llamador reintenta la apertura) + FILE_FLAG_OPEN_
        REPARSE_POINT, con compartición de SOLO lectura. El archivo
        creado es regular y vacío; el llamador verifica el objeto
        abierto (ruta final dentro de la raíz fijada) antes de escribir.
        Si el destino ya existe como enlace, CREATE_NEW falla y el
        llamador lo detecta reintentando `open_existing`."""
        handle = self._kernel32.CreateFileW(
            str(path), _WIN32_GENERIC_WRITE, share,
            None, _WIN32_CREATE_NEW,
            _WIN32_FILE_FLAG_OPEN_REPARSE_POINT, None)
        if not handle or handle == _WIN32_INVALID_HANDLE_VALUE:
            self._raise_last_error(f'No se pudo crear {path} para escribir')
        return handle

    def open_delete(self, path,
                    share=_WIN32_FILE_SHARE_READ | _WIN32_FILE_SHARE_DELETE):
        """CreateFileW para borrar POR IDENTIFICADOR un archivo EXISTENTE
        (1.6.14, residual): acceso DELETE + OPEN_EXISTING (sin crear ni
        truncar) + FILE_FLAG_OPEN_REPARSE_POINT, con compartición de
        lectura Y borrado (1.6.18: marcar delete-pending exige que TODOS
        los identificadores abiertos sobre el objeto — incluido el
        propio — se abrieran con FILE_SHARE_DELETE; con solo
        FILE_SHARE_READ el borrado fallaría con ERROR_ACCESS_DENIED en
        Windows real). Sobre un enlace
        devuelve un identificador SOBRE EL PROPIO ENLACE (nunca su
        destino); el llamador lo borra con `delete_by_handle`, que
        quita el enlace, no su destino. Si no existe, lanza OSError con
        errno ENOENT. El identificador abierto fija el objeto: mientras
        siga abierto con compartición de solo lectura, ningún proceso
        puede abrirlo para escribir ni borrarlo ni renombrarlo, así que
        el borrado posterior no puede alcanzar otro archivo."""
        handle = self._kernel32.CreateFileW(
            str(path), _WIN32_DELETE, share,
            None, _WIN32_OPEN_EXISTING,
            _WIN32_FILE_FLAG_OPEN_REPARSE_POINT, None)
        if not handle or handle == _WIN32_INVALID_HANDLE_VALUE:
            self._raise_last_error(f'No se pudo abrir {path} para borrar')
        return handle

    def delete_by_handle(self, handle):
        """SetFileInformationByHandle(FileDispositionInfo) sobre el
        identificador ya abierto y verificado (1.6.14, residual):
        marca EL OBJETO ABIERTO para borrarlo cuando se cierre el
        último identificador, sin resolver ninguna ruta. Un intercambio
        del componente final entre la comprobación y el borrado ya no
        puede borrar otro archivo: el borrado cae sobre el objeto
        fijado, y el archivo intercambiado sobrevive. Requisitos de
        acceso (1.6.18): el identificador tiene que haberse abierto con
        acceso DELETE (no está en GENERIC_WRITE) y TODOS los
        identificadores abiertos sobre el objeto — incluido el propio —
        tienen que haberse abierto con FILE_SHARE_DELETE; si no,
        SetFileInformationByHandle falla con ERROR_ACCESS_DENIED.
        Lanza OSError ante cualquier error. El llamador debe CERRAR el
        identificador después: el borrado solo se materializa al
        cerrarse."""
        info = self._FileDispositionInfo(True)
        if not self._kernel32.SetFileInformationByHandle(
                handle, _WIN32_FILE_DISPOSITION_INFO,
                self._ctypes.byref(info),
                self._ctypes.sizeof(info)):
            raise OSError(f'Error al marcar el archivo para borrar: error Win32 {self._last_error()}')

    def delete_by_fd(self, fd, path=None):
        """SetFileInformationByHandle(FileDispositionInfo) sobre el
        HANDLE Win32 que subyace a un descriptor CRT ya abierto
        (1.6.16, H-08A residual): marca EL OBJETO DEL DESCRIPTOR para
        borrarlo cuando se cierre el último identificador, sin resolver
        ninguna ruta y SIN necesitar su identidad (que es justo lo que
        falta cuando `get_file_info_by_fd` falla). `path` se ignora: en
        Windows real el borrado es por identificador y la ruta solo la
        usa el simulador para su modelo POSIX. Lanza OSError ante
        cualquier error — entre otros, si el identificador subyacente
        no se abrió con acceso DELETE (el descriptor CRT de `os.open`
        puede no tenerlo: en ese caso el borrado por descriptor falla
        y el llamador deja el archivo huérfano antes que borrar por
        ruta a ciegas). El llamador debe CERRAR el descriptor después:
        el borrado solo se materializa al cerrarse."""
        del path  # en Windows real el borrado es por identificador
        handle = self._msvcrt._get_osfhandle(fd)
        if not handle or handle == _WIN32_INVALID_HANDLE_VALUE:
            raise OSError(f'No se pudo obtener el identificador Win32 del descriptor {fd}')
        info = self._FileDispositionInfo(True)
        if not self._kernel32.SetFileInformationByHandle(
                handle, _WIN32_FILE_DISPOSITION_INFO,
                self._ctypes.byref(info),
                self._ctypes.sizeof(info)):
            raise OSError(f'Error al marcar el archivo para borrar: error Win32 {self._last_error()}')

    def set_end_of_file(self, handle):
        """Trunca el archivo abierto a su posición actual (0 tras
        abrirlo) con SetFilePointer(FILE_BEGIN) + SetEndOfFile. Es el
        truncado que en 1.6.11 hacía CREATE_ALWAYS ANTES de validar;
        desde 1.6.12 solo se llama sobre un identificador YA verificado
        (ni reparse point ni directorio, ruta final dentro de la raíz
        fijada). Lanza OSError ante cualquier error."""
        if self._kernel32.SetFilePointer(handle, 0, None,
                                         _WIN32_FILE_BEGIN) == 0xFFFFFFFF:
            raise OSError(f'Error al posicionar el archivo: error Win32 {self._last_error()}')
        if not self._kernel32.SetEndOfFile(handle):
            raise OSError(f'Error al truncar el archivo: error Win32 {self._last_error()}')

    def set_file_time(self, handle, atime_ns, mtime_ns):
        """SetFileTime por identificador (1.6.12, H-03B): fija atime y
        mtime SIN tocar la ruta, así que un intercambio del archivo por
        un enlace entre el cierre y el ajuste de tiempos ya no puede
        cambiar los metadatos de un archivo exterior. Los valores None
        o 0 dejan esa marca sin tocar (ver `_win32_filetime_from_ns`).
        Requiere FILE_WRITE_ATTRIBUTES, incluido en GENERIC_WRITE, con
        el que se abren los identificadores de restauración. Lanza
        OSError ante cualquier error. Debe llamarse DESPUÉS de escribir
        (una escritura posterior actualizaría el mtime) y ANTES de
        cerrar el identificador."""
        atime = _win32_filetime_from_ns(atime_ns)
        mtime = _win32_filetime_from_ns(mtime_ns)
        atime_ft = None
        mtime_ft = None
        if atime is not None:
            atime_ft = self._FileTime(atime & 0xFFFFFFFF, atime >> 32)
        if mtime is not None:
            mtime_ft = self._FileTime(mtime & 0xFFFFFFFF, mtime >> 32)
        if not self._kernel32.SetFileTime(
                handle, None,
                self._ctypes.byref(atime_ft) if atime_ft is not None else None,
                self._ctypes.byref(mtime_ft) if mtime_ft is not None else None):
            raise OSError(f'Error al fijar las marcas de tiempo: error Win32 {self._last_error()}')

    def write(self, handle, data):
        """WriteFile hasta escribir `data` completa (puede escribir por
        partes). Lanza OSError ante cualquier error. Devuelve los bytes
        escritos."""
        view = memoryview(data)
        written = 0
        while written < len(data):
            chunk = bytes(view[written:])
            buf = self._ctypes.create_string_buffer(chunk)
            count = self._wintypes.DWORD(0)
            if not self._kernel32.WriteFile(handle, buf, len(chunk),
                                            self._ctypes.byref(count), None):
                raise OSError(f'Error al escribir el archivo: error Win32 {self._last_error()}')
            if count.value == 0:
                raise OSError('WriteFile no escribió ningún byte.')
            written += count.value
        return written

    def flush(self, handle):
        """FlushFileBuffers: vuelca lo escrito a disco. Lanza OSError."""
        if not self._kernel32.FlushFileBuffers(handle):
            raise OSError(f'Error al volcar el archivo a disco: error Win32 {self._last_error()}')

    def close(self, handle):
        try:
            self._kernel32.CloseHandle(handle)
        except Exception:
            pass


class _FakeWin32:
    """Simulador fiel del contrato Win32 real. SOLO PARA PRUEBAS.

    Reproduce, sobre el sistema de archivos POSIX de esta VM:
    * CreateFileW con FILE_FLAG_OPEN_REPARSE_POINT: el identificador se
      abre SOBRE el reparse point (aquí, un enlace simbólico) sin
      seguirlo; sus atributos llevan FILE_ATTRIBUTE_REPARSE_POINT y
      GetFinalPathNameByHandleW devuelve la ruta del enlace mismo, no la
      de su destino (igual que en Windows real).
    * CreateFileW sin ese flag (no lo usa la lectura segura): sigue el
      enlace hasta el destino, como en Windows real.
    * GetFinalPathNameByHandleW de un archivo normal: ruta canónica
      (realpath), que resuelve enlaces en los directorios padre.
    * GetFileInformationByHandle: (st_dev, st_ino) como sustituto de
      (dwVolumeSerialNumber, nFileIndexHigh/Low) — misma semántica de
      identidad estable por archivo — más `size` (st_size),
      `last_write_time` (st_mtime_ns) para la comprobación de estabilidad
      de la lectura (1.6.7) y `number_of_links` (st_nlink) para la
      comprobación de hardlinks de la restauración (1.6.13, H-04).
    * `fail` es un conjunto de nombres de API a forzar a error:
      {'create', 'create_existing', 'create_new', 'final_path',
      'file_info', 'file_info_by_fd', 'read', 'write', 'flush',
      'truncate', 'set_file_time', 'open_delete', 'delete',
      'get_security_info', 'set_security_info'}; además
      `fail_second_info=True` hace fallar solo la segunda llamada a
      GetFileInformationByHandle (la re-verificación tras leer).
    * `open(..., is_dir=True)` abre un directorio (O_DIRECTORY): la
      verificación de la cadena de directorios padre (1.6.7) lo usa.
      `last_share` guarda el modo de compartición de la última apertura,
      para comprobar que la lectura pide solo FILE_SHARE_READ. `on_read`
      es un gancho opcional que se ejecuta antes de cada `read()`: los
      tests lo usan para simular que otro proceso modifica el archivo
      durante la lectura. El simulador NO modela el rechazo por
      compartición de Windows (que un escritor previo haga fallar la
      apertura): eso solo se verifica por código en `_RealWin32`.
    * (1.6.14, H-07) `get_file_info` devuelve además `last_access_time`
      (st_atime_ns, como `last_write_time` ya era st_mtime_ns): la
      lectura segura devuelve la meta pre-lectura y el atime se
      preserva sin medirlo después de leer. Cada entrada de
      `_handles` guarda además `identity` (st_dev, st_ino) del objeto
      abierto, para el borrado por identificador.
    * Borrado por identificador (1.6.14, residual): `open_delete()`
      modela CreateFileW con acceso DELETE + OPEN_EXISTING +
      FILE_FLAG_OPEN_REPARSE_POINT (sobre un enlace, el identificador
      es SOBRE EL ENLACE: fd None + identidad del propio enlace por
      lstat) y `delete_by_handle()` modela
      SetFileInformationByHandle(FileDispositionInfo). En POSIX no se
      puede borrar por descriptor, así que el simulador re-verifica
      que el nombre siga apuntando al MISMO objeto (st_dev, st_ino)
      y solo entonces hace unlink por ruta; si el nombre cambió de
      objeto entre la apertura y el borrado, falla en cerrado sin
      borrar nada. En Windows real el borrado cae sobre el objeto
      fijado aunque la ruta ya apunte a otro archivo, y la
      compartición de solo lectura impide además renombrar o borrar
      el archivo mientras el identificador siga abierto —esa parte
      solo está verificada por código, como el resto del bloqueo por
      compartición. `on_delete` es un gancho opcional que se ejecuta
      al empezar `delete_by_handle()`: los tests lo usan para
      intercambiar el componente final entre la comprobación y el
      borrado. `on_open_delete` es un gancho opcional que se ejecuta
      antes de `open_delete()`: los tests lo usan para intercambiar el
      componente final entre el `lstat` previo y la apertura
      (1.6.15, H-08 resto). `delete_by_handle()` no cierra el
      identificador: el llamador lo cierra después, como en
      `_RealWin32`.
    * Escritura anclada (1.6.11, H-03; 1.6.12, H-03A/H-03B; 1.6.13,
      H-03A resto + H-04):
      `open_existing()` modela CreateFileW con GENERIC_WRITE +
      OPEN_EXISTING + FILE_FLAG_OPEN_REPARSE_POINT (sin crear ni
      truncar; sobre un enlace, O_NOFOLLOW hace fallar la apertura con
      ELOOP, que es como el llamador detecta el enlace en el simulador
      —en Windows real la apertura lo abre y se detecta por
      atributos—) y `open_create_new()` modela CREATE_NEW (O_CREAT |
      O_EXCL | O_NOFOLLOW: falla con EEXIST si ya existe). `on_open_
      existing` y `on_open_create_new` son ganchos opcionales que se
      ejecutan antes de cada apertura: los tests los usan para simular
      que otro proceso sustituye el destino o la raíz justo en la
      apertura. `on_open` es un gancho opcional que se ejecuta antes de
      cada `open()` (con la ruta pedida): los tests lo usan para
      simular que otro proceso sustituye un directorio ANCESTRO de la
      raíz justo en el pin (1.6.13, H-03A resto). Desde 1.6.13 la
      restauración ya NO trunca el destino con `set_end_of_file()` (la
      primitiva sigue en el backend, pero fuera del camino de
      restauración): el contenido va a un temporal y se sustituye
      atómicamente, así que `write()`/`flush()` tampoco se usan ya en
      la restauración. `set_file_time()` fija atime/mtime por descriptor
      (os.utime sobre el fd, nunca por ruta). La primitiva anterior,
      `open_for_write()` (CREATE_ALWAYS, que truncaba/creaba ANTES de
      validar), se eliminó en 1.6.12 junto con su gancho `on_open_write`
      y su fallo 'create_write'.
    * (1.6.15, H-08A) `get_file_info_by_fd(fd)` modela
      GetFileInformationByHandle sobre el HANDLE de un descriptor CRT:
      `os.fstat(fd)` da la misma identidad (st_dev, st_ino) y los
      mismos campos que `get_file_info`, del objeto que el descriptor
      tiene abierto — nunca de lo que la ruta apunte ahora.
    * (1.6.15, H-08B) Seguridad por identificador: `get_security_info
      (handle)` / `set_security_info(handle, descriptor)` /
      `free_security_descriptor(descriptor)` modelan GetSecurityInfo /
      SetSecurityInfo con DACL_SECURITY_INFORMATION. La DACL se modela
      como BYTES OPACOS por objeto (`_acls`, clave (st_dev, st_ino)):
      un archivo sin DACL registrada devuelve la DACL HEREDADA de su
      directorio padre (`b'DACL:INHERITED:<padre>'`), distinta de
      cualquier DACL explícita que un test plante con
      `set_security_info`, así que los tests pueden comprobar que el
      destino recibió la DACL del origen y no la heredada. Los bytes
      no son una DACL real: no hay SIDs, ni ACE, ni herencia, ni
      comprobación de permisos — eso solo existe en Windows real y
      aquí solo se verifica el cableado (leer del origen, aplicar al
      destino, fallar en cerrado si la API falla). `free_security_
      descriptor` es no-op (los bytes no se liberan). Como en el
      backend real, solo se transfiere la DACL: ni propietario ni
      SACL.
    * (1.6.17, REG-01) `open()` acepta `access` (por defecto
      GENERIC_READ, como en Windows real) y guarda `last_access` y el
      acceso por identificador; `set_file_time()` falla con acceso
      denegado si el identificador no se abrió con
      FILE_WRITE_ATTRIBUTES (GENERIC_WRITE cuenta como incluirlo, como
      en el mapeo genérico real). Así el simulador reproduce el fallo
      de Windows real con la apertura antigua (solo GENERIC_READ) y
      el éxito con la nueva (GENERIC_READ | FILE_WRITE_ATTRIBUTES).
    * (1.6.18) `open_existing()` acepta `access` (por defecto
      GENERIC_WRITE) y cada apertura guarda `access` y `share` por
      identificador. `delete_by_handle()` modela los dos requisitos de
      Windows real: deniega si el identificador no se abrió con acceso
      DELETE (que NO está en GENERIC_WRITE) y deniega si ALGÚN
      identificador abierto sobre el mismo objeto — incluido el propio —
      se abrió sin FILE_SHARE_DELETE. `set_security_info()` deniega si
      el identificador no se abrió con WRITE_DAC (que TAMPOCO está en
      GENERIC_WRITE); el simulador no tiene concepto de propietario, así
      que exige WRITE_DAC siempre, aunque en Windows real el propietario
      del objeto podría escribir su DACL sin él. `open_delete()` abre
      por defecto con compartición READ | DELETE, como el backend real.
      `delete_by_fd()` NO modela la denegación real (el HANDLE CRT de
      `os.open` no lleva acceso DELETE, así que en Windows real ese
      borrado fallaría y el archivo quedaría huérfano): el simulador
      sigue borrando por re-verificación de ruta, porque modelarlo
      rompería las rutas de limpieza sin identidad que dependen de él
      y el código real no puede pedir DELETE sobre un descriptor CRT;
      la divergencia queda documentada en su docstring.
    No se usa en producción: la lectura segura real usa `_RealWin32`."""

    def __init__(self, fail=None, fail_second_info=False, on_read=None,
                 on_open=None, on_open_existing=None, on_open_create_new=None,
                 on_delete=None, on_open_delete=None):
        self.fail = set(fail or [])
        self.fail_second_info = fail_second_info
        self.on_read = on_read
        self.on_open = on_open
        self.on_open_existing = on_open_existing
        self.on_open_create_new = on_open_create_new
        self.on_delete = on_delete
        self.on_open_delete = on_open_delete
        self.last_share = None
        self.last_access = None
        self._handles = {}
        self._next = 1
        self._info_calls = 0
        # (1.6.15, H-08B) DACL modelada por objeto: identidad
        # (st_dev, st_ino) -> bytes opacos. Sin entrada, el archivo
        # lleva la DACL heredada de su padre (ver `get_security_info`).
        self._acls = {}

    def open(self, path, open_reparse_point, is_dir=False,
             share=_WIN32_FILE_SHARE_READ, access=_WIN32_GENERIC_READ):
        if 'create' in self.fail:
            raise OSError('CreateFileW simulado: error Win32 5 (acceso denegado)')
        self.last_share = share
        self.last_access = access
        if self.on_open is not None:
            # (1.6.13, H-03A resto) Gancho antes de abrir: los tests lo
            # usan para sustituir un directorio ancestro justo en el pin
            # de la raíz; la apertura continúa sobre la ruta ya
            # sustituida, como en Windows real.
            self.on_open(path)
        path = os.fspath(path)
        is_link = os.path.islink(path)
        if is_link and open_reparse_point:
            # Identificador sobre el enlace mismo: sin descriptor de
            # lectura (la lectura segura lo rechaza antes de leer).
            fd = None
        elif is_link:
            fd = os.open(path, os.O_RDONLY)
        else:
            flags = os.O_RDONLY | os.O_NOFOLLOW
            if is_dir:
                flags |= getattr(os, 'O_DIRECTORY', 0)
            fd = os.open(path, flags)
        handle = self._next
        self._next += 1
        st = os.lstat(path) if fd is None else os.fstat(fd)
        self._handles[handle] = {'fd': fd, 'path': path, 'is_link': is_link,
                                 'identity': (st.st_dev, st.st_ino),
                                 'access': access, 'share': share}
        return handle

    def get_final_path(self, handle):
        if 'final_path' in self.fail:
            raise OSError('GetFinalPathNameByHandleW simulado: error Win32 6 (identificador inválido)')
        entry = self._handles[handle]
        if entry['is_link']:
            # Con OPEN_REPARSE_POINT la ruta final es la del enlace mismo.
            return os.path.abspath(entry['path'])
        return os.path.realpath(entry['path'])

    def get_file_info(self, handle):
        self._info_calls += 1
        if 'file_info' in self.fail or (self.fail_second_info and self._info_calls >= 2):
            raise OSError('GetFileInformationByHandle simulado: error Win32 6 (identificador inválido)')
        entry = self._handles[handle]
        st = os.lstat(entry['path']) if entry['fd'] is None else os.fstat(entry['fd'])
        attributes = 0
        if entry['is_link']:
            attributes |= _WIN32_FILE_ATTRIBUTE_REPARSE_POINT
        if stat.S_ISDIR(st.st_mode):
            attributes |= _WIN32_FILE_ATTRIBUTE_DIRECTORY
        return {'attributes': attributes,
                'volume_serial': st.st_dev,
                'file_index_high': (st.st_ino >> 32) & 0xFFFFFFFF,
                'file_index_low': st.st_ino & 0xFFFFFFFF,
                'size': st.st_size,
                'last_write_time': st.st_mtime_ns,
                # (1.6.14, H-07) Último acceso, en ns como `last_write_
                # time`: la lectura segura devuelve la meta pre-lectura
                # y el atime se preserva sin medirlo después de leer.
                'last_access_time': st.st_atime_ns,
                # (1.6.13, H-04) Número de enlaces (st_nlink): la puerta
                # de verificación de la restauración rechaza un destino
                # con más de un enlace (hardlink a un archivo de fuera).
                'number_of_links': st.st_nlink}

    def get_file_info_by_fd(self, fd):
        """GetFileInformationByHandle sobre el descriptor CRT, simulado
        (1.6.15, H-08A): `os.fstat(fd)` da la identidad (st_dev,
        st_ino) y los campos del objeto que el descriptor tiene
        abierto, con el mismo formato que `get_file_info`. Falla con
        'file_info_by_fd' en `fail`."""
        if 'file_info_by_fd' in self.fail:
            raise OSError('GetFileInformationByHandle simulado: error Win32 6 (identificador inválido)')
        st = os.fstat(fd)
        attributes = 0
        if stat.S_ISDIR(st.st_mode):
            attributes |= _WIN32_FILE_ATTRIBUTE_DIRECTORY
        return {'attributes': attributes,
                'volume_serial': st.st_dev,
                'file_index_high': (st.st_ino >> 32) & 0xFFFFFFFF,
                'file_index_low': st.st_ino & 0xFFFFFFFF,
                'size': st.st_size,
                'last_write_time': st.st_mtime_ns,
                'last_access_time': st.st_atime_ns,
                'number_of_links': st.st_nlink}

    def get_security_info(self, handle):
        """GetSecurityInfo simulado (1.6.15, H-08B): devuelve la DACL
        modelada del objeto abierto (bytes opacos). Sin DACL registrada
        para esa identidad, devuelve la DACL heredada de su directorio
        padre — lo que un archivo recién creado llevaría en Windows
        real —, distinta de cualquier DACL explícita. Falla con
        'get_security_info' en `fail`."""
        if 'get_security_info' in self.fail:
            raise OSError('GetSecurityInfo simulado: error Win32 5 (acceso denegado)')
        entry = self._handles[handle]
        dacl = self._acls.get(entry['identity'])
        if dacl is not None:
            return dacl
        parent = os.path.abspath(os.path.dirname(entry['path']))
        return ('DACL:INHERITED:' + parent).encode('utf-8', 'surrogateescape')

    def set_security_info(self, handle, descriptor):
        """SetSecurityInfo simulado (1.6.15, H-08B): registra la DACL
        (bytes opacos) como DACL del objeto abierto. Solo acepta bytes:
        cualquier otro valor es un error de programación y lanza
        OSError sin tocar nada. Falla con 'set_security_info' en
        `fail`."""
        if 'set_security_info' in self.fail:
            raise OSError('SetSecurityInfo simulado: error Win32 5 (acceso denegado)')
        if not isinstance(descriptor, (bytes, bytearray)):
            raise OSError('SetSecurityInfo simulado: descriptor de seguridad inválido')
        entry = self._handles[handle]
        # (1.6.18) SetSecurityInfo exige WRITE_DAC, que NO está en
        # GENERIC_WRITE: sin él, deniega. El simulador no tiene
        # concepto de propietario, así que exige WRITE_DAC siempre
        # (en Windows real el propietario podría escribir su DACL sin
        # él, pero el código real no depende de esa excepción).
        access = entry.get('access', _WIN32_GENERIC_WRITE)
        if not (access & _WIN32_WRITE_DAC):
            raise OSError(
                'SetSecurityInfo simulado: error Win32 5 (acceso denegado: '
                'el identificador no se abrió con WRITE_DAC)')
        self._acls[entry['identity']] = bytes(descriptor)

    def free_security_descriptor(self, descriptor):
        """Libera el descriptor de `get_security_info`: no-op en el
        simulador (los bytes opacos no se liberan). Existe para que el
        llamador use la misma secuencia en ambos backends."""
        return None

    def read(self, handle, size):
        if 'read' in self.fail:
            raise OSError('ReadFile simulado: error Win32 1117 (error de E/S)')
        if self.on_read is not None:
            # Simula que otro proceso modifica el archivo durante la
            # lectura (1.6.7): el gancho se ejecuta antes de leer.
            self.on_read()
        entry = self._handles[handle]
        if entry['fd'] is None:
            raise OSError('ReadFile simulado: no se puede leer un reparse point')
        return os.read(entry['fd'], size)

    def open_existing(self, path, share=_WIN32_FILE_SHARE_READ,
                      access=_WIN32_GENERIC_WRITE):
        """CreateFileW para escribir sobre un archivo EXISTENTE
        (restauración anclada, 1.6.12 H-03A): GENERIC_WRITE +
        OPEN_EXISTING + FILE_FLAG_OPEN_REPARSE_POINT, compartición de
        solo lectura. Sin crear ni truncar: sobre un enlace, O_NOFOLLOW
        hace fallar la apertura con ELOOP (en Windows real la apertura
        con OPEN_REPARSE_POINT devolvería un identificador sobre el
        propio enlace y el llamador lo detectaría por atributos; el
        llamador cubre ambos casos). Si no existe, FileNotFoundError
        (ENOENT); si es un directorio, IsADirectoryError. `on_open_
        existing` se ejecuta antes de abrir (los tests lo usan para
        simular la sustitución del destino o de la raíz justo en la
        apertura). Falla con 'create_existing' en `fail`. (1.6.18)
        `access` es el acceso pedido (por defecto GENERIC_WRITE, como
        en Windows real): los llamadores que borran por identificador
        o aplican la DACL con este identificador piden
        GENERIC_WRITE | DELETE | WRITE_DAC, y `delete_by_handle` /
        `set_security_info` lo comprueban."""
        if 'create_existing' in self.fail:
            raise OSError('CreateFileW simulado: error Win32 5 (acceso denegado)')
        self.last_share = share
        if self.on_open_existing is not None:
            self.on_open_existing()
        path = os.fspath(path)
        # O_NOFOLLOW: en Windows ese flag vale 0 y no existe; aquí el
        # enlace se rechaza en la apertura (ELOOP) en vez de seguirse.
        fd = os.open(path, os.O_WRONLY | os.O_NOFOLLOW)
        handle = self._next
        self._next += 1
        st = os.fstat(fd)
        self._handles[handle] = {'fd': fd, 'path': path, 'is_link': False,
                                 'identity': (st.st_dev, st.st_ino),
                                 'access': access, 'share': share}
        return handle

    def open_create_new(self, path, share=_WIN32_FILE_SHARE_READ):
        """CreateFileW para crear el destino cuando no existe
        (restauración anclada, 1.6.12 H-03A): GENERIC_WRITE + CREATE_NEW
        (O_CREAT | O_EXCL | O_NOFOLLOW) + FILE_FLAG_OPEN_REPARSE_POINT,
        compartición de solo lectura. Falla con EEXIST si el destino ya
        existe (otro proceso lo creó entre tanto) y con ELOOP si es un
        enlace. `on_open_create_new` se ejecuta antes de abrir. Falla
        con 'create_new' en `fail`."""
        if 'create_new' in self.fail:
            raise OSError('CreateFileW simulado: error Win32 5 (acceso denegado)')
        self.last_share = share
        if self.on_open_create_new is not None:
            self.on_open_create_new()
        path = os.fspath(path)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW)
        handle = self._next
        self._next += 1
        st = os.fstat(fd)
        self._handles[handle] = {'fd': fd, 'path': path, 'is_link': False,
                                 'identity': (st.st_dev, st.st_ino),
                                 'access': _WIN32_GENERIC_WRITE,
                                 'share': share}
        return handle

    def open_delete(self, path,
                    share=_WIN32_FILE_SHARE_READ | _WIN32_FILE_SHARE_DELETE):
        """CreateFileW para borrar POR IDENTIFICADOR un archivo EXISTENTE
        (1.6.14, residual): acceso DELETE + OPEN_EXISTING +
        FILE_FLAG_OPEN_REPARSE_POINT, compartición de lectura Y borrado
        (1.6.18: con solo FILE_SHARE_READ el borrado fallaría en Windows
        real). Sobre un enlace, el identificador es SOBRE EL ENLACE (sin
        descriptor: la identidad es la del propio enlace por lstat) y
        `delete_by_handle` quita el enlace, no su destino. Si no
        existe, FileNotFoundError (ENOENT). Falla con 'open_delete' en
        `fail`. El simulador NO modela el bloqueo por compartición de
        Windows (que impide renombrar o borrar el archivo mientras el
        identificador siga abierto): eso solo está verificado por código
        en `_RealWin32`. Sí modela, en cambio, el requisito de
        compartición del borrado: `delete_by_handle` deniega si algún
        identificador abierto sobre el objeto se abrió sin
        FILE_SHARE_DELETE."""
        if 'open_delete' in self.fail:
            raise OSError('CreateFileW simulado: error Win32 5 (acceso denegado)')
        self.last_share = share
        if self.on_open_delete is not None:
            # (1.6.15, H-08 resto) Gancho antes de abrir: los tests lo
            # usan para intercambiar el componente final entre el lstat
            # previo y la apertura (en Windows real esa ventana existe
            # porque el lstat es por ruta y la apertura también).
            self.on_open_delete()
        path = os.fspath(path)
        is_link = os.path.islink(path)
        if is_link:
            fd = None
            st = os.lstat(path)
        else:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            st = os.fstat(fd)
        handle = self._next
        self._next += 1
        self._handles[handle] = {'fd': fd, 'path': path, 'is_link': is_link,
                                 'identity': (st.st_dev, st.st_ino),
                                 'access': _WIN32_DELETE, 'share': share}
        return handle

    def delete_by_handle(self, handle):
        """SetFileInformationByHandle(FileDispositionInfo) simulado
        (1.6.14, residual): borra EL OBJETO ABIERTO, no la ruta. En
        POSIX no se puede borrar por descriptor, así que el simulador
        re-verifica que el nombre siga apuntando al MISMO objeto
        (st_dev, st_ino) y solo entonces hace unlink por ruta; si el
        nombre cambió de objeto entre la apertura y el borrado, falla
        en cerrado sin borrar nada (en Windows real el borrado caería
        sobre el objeto fijado y el archivo intercambiado
        sobreviviría). `on_delete` se ejecuta antes de comprobar nada:
        los tests lo usan para intercambiar el componente final entre
        la comprobación y el borrado. No cierra el identificador: el
        llamador lo cierra después. Falla con 'delete' en `fail`.
        (1.6.18) Modela los requisitos de acceso de Windows real:
        deniega si el identificador no se abrió con acceso DELETE
        (GENERIC_WRITE no lo incluye) y deniega si ALGÚN identificador
        abierto sobre el mismo objeto — incluido el propio — se abrió
        sin FILE_SHARE_DELETE."""
        if 'delete' in self.fail:
            raise OSError('SetFileInformationByHandle simulado: error Win32 1117 (error de E/S)')
        if self.on_delete is not None:
            self.on_delete()
        entry = self._handles[handle]
        access = entry.get('access', _WIN32_GENERIC_WRITE)
        if not (access & _WIN32_DELETE):
            raise OSError(
                'SetFileInformationByHandle simulado: error Win32 5 '
                '(acceso denegado: el identificador no se abrió con '
                'acceso DELETE)')
        for other in self._handles.values():
            if other['identity'] != entry['identity']:
                continue
            if not (other.get('share', _WIN32_FILE_SHARE_READ)
                    & _WIN32_FILE_SHARE_DELETE):
                raise OSError(
                    'SetFileInformationByHandle simulado: error Win32 5 '
                    '(acceso denegado: un identificador abierto sobre el '
                    'objeto no se abrió con FILE_SHARE_DELETE)')
        try:
            current = os.lstat(entry['path'])
        except FileNotFoundError:
            raise OSError(
                f'El archivo ya no existe en su ruta: {entry["path"]}')
        if (current.st_dev, current.st_ino) != entry['identity']:
            raise OSError(
                'El archivo cambió entre la apertura y el borrado: '
                'se cancela sin borrar fuera del proyecto.')
        os.unlink(entry['path'])
        # (1.6.15, H-08B) La DACL modelada muere con el objeto: si el
        # inodo se reutiliza, el archivo nuevo no debe heredar la DACL
        # registrada del borrado.
        self._acls.pop(entry['identity'], None)

    def delete_by_fd(self, fd, path=None):
        """SetFileInformationByHandle(FileDispositionInfo) sobre el
        descriptor, simulado (1.6.16, H-08A residual): borra EL OBJETO
        DEL DESCRIPTOR, sin necesitar su identidad. En POSIX no se
        puede borrar por descriptor, así que el simulador toma la
        identidad del descriptor (`os.fstat(fd)`), re-verifica que
        `path` siga apuntando al MISMO objeto (st_dev, st_ino) y solo
        entonces hace unlink por ruta; si el nombre cambió de objeto
        entre la captura y el borrado, falla en cerrado sin borrar nada
        (en Windows real el borrado caería sobre el objeto fijado y el
        archivo intercambiado sobreviviría). `on_delete` se ejecuta
        antes de comprobar nada, como en `delete_by_handle`. No cierra
        el descriptor: el llamador lo cierra después. Falla con
        'delete_by_fd' en `fail`; `path` es obligatorio en el
        simulador (sin él no hay nombre que re-verificar).
        DIVERGENCIA DOCUMENTADA (1.6.18, no modelada a propósito): en
        Windows real este borrado FALLARÍA, porque el HANDLE CRT que
        subyace a un descriptor de `os.open` no lleva acceso DELETE
        (SetFileInformationByHandle exige DELETE) y el código no puede
        pedirlo — `os.open` no expone el acceso Win32 —; el llamador
        deja entonces el archivo huérfano antes que borrar por ruta.
        El simulador, en cambio, SÍ borra: los tests de limpieza sin
        identidad (H-10/H-08A) aseveran ese comportamiento del
        simulador, no el de Windows real, y modelar la denegación los
        rompería sin que el código real pueda corregirse. No se
        modela: queda aquí, con honestidad."""
        if 'delete_by_fd' in self.fail:
            raise OSError('SetFileInformationByHandle simulado: error Win32 1117 (error de E/S)')
        if self.on_delete is not None:
            self.on_delete()
        if path is None:
            raise OSError('delete_by_fd simulado: falta la ruta a re-verificar')
        identity = (os.fstat(fd).st_dev, os.fstat(fd).st_ino)
        try:
            current = os.lstat(os.fspath(path))
        except FileNotFoundError:
            raise OSError(
                f'El archivo ya no existe en su ruta: {path}')
        if (current.st_dev, current.st_ino) != identity:
            raise OSError(
                'El archivo cambió entre la apertura y el borrado: '
                'se cancela sin borrar fuera del proyecto.')
        os.unlink(os.fspath(path))
        self._acls.pop(identity, None)

    def set_end_of_file(self, handle):
        """SetEndOfFile por identificador (1.6.12, H-03A): trunca el
        archivo abierto a 0. Solo se llama sobre un identificador YA
        verificado. Falla con 'truncate' en `fail`."""
        if 'truncate' in self.fail:
            raise OSError('SetEndOfFile simulado: error Win32 1117 (error de E/S)')
        entry = self._handles[handle]
        if entry['fd'] is None:
            raise OSError('SetEndOfFile simulado: no se puede truncar un reparse point')
        os.ftruncate(entry['fd'], 0)

    def set_file_time(self, handle, atime_ns, mtime_ns):
        """SetFileTime por identificador (1.6.12, H-03B): fija atime y
        mtime con os.utime sobre el descriptor, nunca por ruta —así un
        intercambio del archivo por un enlace tras el cierre ya no
        puede cambiar los metadatos de un archivo exterior. Los valores
        None o 0 dejan esa marca sin tocar, como en `_RealWin32`.
        (1.6.17, REG-01) Modela el requisito de acceso de Windows
        real: si el identificador no se abrió con
        FILE_WRITE_ATTRIBUTES (o con GENERIC_WRITE, cuyo mapeo
        genérico lo incluye), falla con acceso denegado, como
        SetFileTime en Windows real sobre un identificador de solo
        GENERIC_READ. Falla con 'set_file_time' en `fail`."""
        if 'set_file_time' in self.fail:
            raise OSError('SetFileTime simulado: error Win32 1117 (error de E/S)')
        entry = self._handles[handle]
        if entry['fd'] is None:
            raise OSError('SetFileTime simulado: no se puede fijar tiempos de un reparse point')
        access = entry.get('access', _WIN32_GENERIC_WRITE)
        if not (access & _WIN32_FILE_WRITE_ATTRIBUTES
                or access & _WIN32_GENERIC_WRITE):
            raise OSError(
                'SetFileTime simulado: error Win32 5 (acceso denegado: '
                'el identificador no se abrió con FILE_WRITE_ATTRIBUTES)')
        current = os.fstat(entry['fd'])
        atime = atime_ns if atime_ns else current.st_atime_ns
        mtime = mtime_ns if mtime_ns else current.st_mtime_ns
        os.utime(entry['fd'], ns=(atime, mtime))

    def write(self, handle, data):
        if 'write' in self.fail:
            raise OSError('WriteFile simulado: error Win32 1117 (error de E/S)')
        entry = self._handles[handle]
        if entry['fd'] is None:
            raise OSError('WriteFile simulado: no se puede escribir un reparse point')
        view = memoryview(data)
        written = 0
        while written < len(data):
            written += os.write(entry['fd'], view[written:])
        return written

    def flush(self, handle):
        if 'flush' in self.fail:
            raise OSError('FlushFileBuffers simulado: error Win32 1117 (error de E/S)')
        entry = self._handles[handle]
        if entry['fd'] is None:
            raise OSError('FlushFileBuffers simulado: no se puede volcar un reparse point')
        os.fsync(entry['fd'])

    def close(self, handle):
        entry = self._handles.pop(handle, None)
        if entry is not None and entry['fd'] is not None:
            try:
                os.close(entry['fd'])
            except OSError:
                pass


def _win32_stability_key(info):
    """Identidad + versión de un archivo Win32: (volumen, índice alto,
    índice bajo, tamaño, última escritura). La identidad sola no basta:
    un escritor in situ no cambia el índice del archivo, pero sí su
    tamaño y su marca de tiempo."""
    return (info['volume_serial'], info['file_index_high'],
            info['file_index_low'], info['size'],
            info['last_write_time'])


def _win32_identity_key(info):
    """Identidad estable de un objeto Win32: (volumen, índice alto,
    índice bajo). Es lo que distingue un directorio borrado y recreado
    en la misma ruta de el mismo directorio (1.6.14, H-03A identidad):
    la ruta final coincide en ambos casos, la identidad no."""
    return (info['volume_serial'], info['file_index_high'],
            info['file_index_low'])


def _check_pinned_root_identity_matches(pinned_identity, expected_identity):
    """(1.6.14, H-03A identidad) La raíz FIJADA tiene que ser el MISMO
    objeto que la raíz capturada ANTES del pin. Si el directorio se
    borró y recreó en la misma ruta entre la captura y el pin, la ruta
    final coincide pero la identidad (volumen + índice) no: se rechaza
    sin escribir nada. Se MANTIENE la comparación de cadenas
    (`_check_pinned_root_matches_resolved`, que hace el llamador): cada
    una caza un ataque distinto — la de cadenas, el intercambio de
    ruta; la de identidad, el borrado y recreación en la misma ruta.
    Limitación documentada: reutilización teórica del índice tras
    borrar y recrear; combinada con la comparación de cadenas es
    despreciable. Lanza OSError si no coinciden."""
    if pinned_identity != expected_identity:
        raise OSError(
            'La identidad de la raíz fijada no coincide con la raíz '
            'capturada antes del pin: el directorio pudo borrarse y '
            'recrearse en la misma ruta entre medias; se cancela sin '
            'escribir fuera del proyecto.')


def _read_bytes_secure_win32_con_meta(path, root, win32):
    """Como `_read_bytes_secure_win32`, pero devuelve ADEMÁS la meta
    pre-lectura: `(datos, atime_ns, mtime_ns)`.

    (1.6.14, H-07) Las marcas se capturan del `get_file_info` ANTES de
    leer (la propia lectura puede actualizar el atime: bajo strictatime
    cualquier lectura lo hace, y bajo relatime lo hace si el atime es
    viejo). Un `os.stat` DESPUÉS de leer devolvería el atime de la
    lectura interna, no el del archivo; por eso los llamadores que
    preservan marcas (`_copy_file_secure`, `_restore_file_secure`,
    `_restore_snapshot_file`) usan esta variante. La comprobación de
    estabilidad tras leer garantiza que la meta es del objeto leído:
    si el archivo cambió durante la lectura, se rechaza.
    (1.6.17, REG-01) El identificador de lectura se abre con
    GENERIC_READ | FILE_WRITE_ATTRIBUTES, así que `set_file_time`
    sobre él tiene el acceso que exige SetFileTime en Windows real."""
    handle = win32.open(str(path), open_reparse_point=True,
                        share=_WIN32_FILE_SHARE_READ,
                        access=_WIN32_GENERIC_READ | _WIN32_FILE_WRITE_ATTRIBUTES)
    try:
        info = win32.get_file_info(handle)
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError(f'El archivo es un enlace (reparse point) y no se sigue: {path}')
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
            raise OSError(f'No es un archivo regular: {path}')
        final_path = _strip_extended_path_prefix(win32.get_final_path(handle))
        if root is not None:
            _check_final_path_within_root(final_path, root)
        stability = _win32_stability_key(info)
        chunks = []
        while True:
            chunk = win32.read(handle, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        # Re-verificación tras leer: si el archivo fue sustituido durante
        # la lectura, la identidad o la ruta final cambian y se rechaza;
        # si fue modificado in situ (mismo archivo, contenido distinto),
        # cambian el tamaño o la última escritura y también se rechaza.
        # La compartición de solo lectura impide que un escritor normal
        # abra el archivo mientras se lee; esta comprobación cubre el
        # caso que queda (un escritor que ya lo tenía abierto o mapeado
        # en memoria antes de nuestra apertura).
        info_after = win32.get_file_info(handle)
        if _win32_stability_key(info_after) != stability:
            raise OSError(f'El archivo cambió durante la lectura: {path}')
        final_after = _strip_extended_path_prefix(win32.get_final_path(handle))
        if os.path.normcase(final_after) != os.path.normcase(final_path):
            raise OSError(f'El archivo cambió durante la lectura: {path}')
        # (1.6.17, REG-01) Restaurar el atime del origen al valor
        # pre-lectura, POR IDENTIFICADOR (misma razón que en la rama
        # POSIX). El identificador se abrió con GENERIC_READ |
        # FILE_WRITE_ATTRIBUTES (ver arriba), que es el acceso que
        # exige SetFileTime, así que en Windows real la restauración
        # ahora debe funcionar; antes se abría con solo GENERIC_READ
        # y fallaba previsiblemente. Sigue siendo best-effort, y es el
        # contrato que exigen los llamadores (`_copy_file_secure`,
        # `_restore_file_secure`, `_restore_snapshot_file`,
        # `apply_changes` vía `_read_text_secure`): todos tratan la
        # lectura como autoritativa y no deben fallar una copia o una
        # restauración porque el sistema de archivos no permita
        # restaurar el atime (medio de solo lectura, sistema de
        # archivos sin atime). Si falla, la lectura sigue valiendo y
        # solo el atime del origen en disco avanza, como antes; el
        # VALOR pre-lectura (H-07) se devuelve igual. El fallo no tapa
        # ningún error de lectura: la restauración corre DESPUÉS de
        # las comprobaciones de estabilidad, así que un error de
        # lectura o de estabilidad ya se propagó antes de llegar aquí.
        try:
            win32.set_file_time(handle, info['last_access_time'],
                                info['last_write_time'])
        except OSError:
            pass
        return b''.join(chunks), info['last_access_time'], info['last_write_time']
    finally:
        win32.close(handle)


def _read_bytes_secure_win32(path, root, win32):
    """Lectura segura por la rama Windows (ver cabecera del módulo).

    Abre con FILE_FLAG_OPEN_REPARSE_POINT y compartición de SOLO
    lectura (1.6.7: sin FILE_SHARE_WRITE ni FILE_SHARE_DELETE), rechaza
    reparse points y directorios, comprueba que la ruta final del
    identificador abierto siga dentro del proyecto y re-verifica
    identidad (volumen + índice de archivo), ruta final, tamaño y
    última escritura tras leer. Cualquier error rechaza la lectura:
    nunca se devuelve contenido sin verificar."""
    return _read_bytes_secure_win32_con_meta(path, root, win32)[0]



def _posix_stability_key(info):
    """Identidad + versión de un archivo POSIX: (dispositivo, inodo,
    tamaño, última escritura en ns). La identidad sola no basta: un
    escritor in situ no cambia el inodo, pero sí el tamaño y la marca
    de tiempo."""
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _verify_fd_identity(fd, path, fstat):
    """Comprueba que el descriptor abierto sea el archivo de `path`.

    En Linux se resuelve /proc/self/fd/<fd> (el destino real del descriptor,
    no la ruta que se pidió abrir). Si no hay /proc (Windows, macOS sin
    /proc), se compara (st_dev, st_ino) del descriptor con un stat nuevo
    de la ruta: si alguien cambió el archivo entre medias, no coinciden.
    Lanza OSError si no se puede verificar la identidad."""
    try:
        link = os.readlink(f'/proc/self/fd/{fd}')
    except OSError:
        link = None
    if link is not None:
        real = link.removesuffix(' (deleted)')
        if Path(real).resolve() != Path(path).resolve():
            raise OSError(f'El archivo cambió durante la lectura: {path}')
        return
    try:
        current = os.stat(path)
    except OSError:
        return  # el archivo desapareció tras abrirlo; el descriptor sigue
        # siendo válido y ya se verificó que es regular; la lectura procede
    if fstat.st_ino and current.st_ino and (current.st_dev, current.st_ino) != (fstat.st_dev, fstat.st_ino):
        raise OSError(f'El archivo cambió durante la lectura: {path}')


def _read_bytes_secure_con_meta(path, root=None, _win32=None):
    """Como `_read_bytes_secure`, pero devuelve ADEMÁS la meta
    pre-lectura: `(datos, atime_ns, mtime_ns)`.

    (1.6.14, H-07) Las marcas se capturan del descriptor abierto ANTES
    de leer (en POSIX, del `os.fstat` previo a la lectura; en Windows,
    del `get_file_info` previo). Un `os.stat` DESPUÉS de leer
    devolvería el atime de la lectura interna, no el del archivo: bajo
    strictatime cualquier lectura actualiza el atime, así que medirlo
    después de leer es medir la propia lectura. La comprobación de
    estabilidad tras leer garantiza que la meta es del objeto leído.
    Aclaración: esto preserva el VALOR del atime; no puede evitar que
    el atime del archivo ORIGEN avance al leerlo bajo strictatime
    (física del kernel: leer actualiza el atime del origen). Lo que se
    preserva es el valor capturado antes de leer, que es el que llevan
    la copia y la restauración.
    (1.6.16, REG-01) La lectura misma SÍ se compensa: tras verificar
    la estabilidad, el atime del origen se RESTAURA al valor
    pre-lectura por descriptor (`os.utime(fd)` en POSIX;
    `win32.set_file_time` por identificador en Windows, best-effort),
    así que el archivo leído queda con su atime original en disco y
    no solo su copia. Sin esto, `apply_changes` leía el original para
    construir el plan y esa lectura avanzaba su atime bajo strictatime
    antes incluso del respaldo. La restauración es best-effort y no
    tapa el error real: si no se puede (permisos, sistema de archivos
    que no lo permita), la lectura sigue valiendo y solo el atime del
    origen avanza, como antes; es el contrato que exigen los
    llamadores, que tratan la lectura como autoritativa. (1.6.17,
    REG-01) En Windows real el identificador de lectura ya NO se abre
    con solo GENERIC_READ: `_read_bytes_secure_win32_con_meta` pide
    GENERIC_READ | FILE_WRITE_ATTRIBUTES (`_WIN32_FILE_WRITE_
    ATTRIBUTES` = 0x100, el acceso que exige SetFileTime), así que la
    restauración debe funcionar allí y no solo en el simulador. El
    simulador (`_FakeWin32`) lo modela: `set_file_time` falla con
    acceso denegado si el identificador no se abrió con ese acceso.
    Lo que SOLO se puede verificar en Windows real es que CreateFileW
    acepte esa combinación y que SetFileTime la honre sobre ese
    identificador; en esta VM solo se verifica el cableado (la
    apertura pide el acceso y `set_file_time` se ejerce sobre el
    identificador de lectura)."""
    if _win32 is not None:
        return _read_bytes_secure_win32_con_meta(path, root, _win32)
    if os.name == 'nt':
        return _read_bytes_secure_win32_con_meta(path, root, _RealWin32())
    path = Path(path)
    fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError(f'No es un archivo regular: {path}')
        _verify_fd_identity(fd, path, info)
        if root is not None:
            try:
                link = os.readlink(f'/proc/self/fd/{fd}')
            except OSError:
                link = None
            if link is not None:
                # Sin /proc no hay forma de saber el destino real del
                # descriptor; la comprobación de identidad de arriba +
                # la resolución previa de _safe_target es lo que hay.
                try:
                    Path(link.removesuffix(' (deleted)')).resolve().relative_to(Path(root).resolve())
                except ValueError:
                    raise OSError(f'Archivo fuera del proyecto: {path}')
        # (1.6.7) Estabilidad de la lectura: la identidad del descriptor
        # no cambia si otro proceso modifica el contenido in situ, así
        # que se guarda también tamaño y última escritura y se comparan
        # tras leer. Sin esto, un escritor que añadiera bytes durante la
        # lectura colaría contenido a medias sin que nadie lo notara.
        stability = _posix_stability_key(info)
        chunks = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        info_after = os.fstat(fd)
        if _posix_stability_key(info_after) != stability:
            raise OSError(f'El archivo cambió durante la lectura: {path}')
        _verify_fd_identity(fd, path, info_after)
        # (1.6.16, REG-01) Restaurar el atime del origen al valor
        # pre-lectura, POR DESCRIPTOR: la lectura lo avanzó bajo
        # strictatime y sin esto `apply_changes` (que lee el original
        # para construir el plan) dejaba el atime movido antes del
        # respaldo. El mtime se pasa con su mismo valor (la lectura no
        # lo toca). Best-effort: si el sistema no lo permite, la
        # lectura sigue valiendo.
        try:
            os.utime(fd, ns=(info.st_atime_ns, info.st_mtime_ns))
        except OSError:
            pass
        return b''.join(chunks), info.st_atime_ns, info.st_mtime_ns
    finally:
        os.close(fd)


def _read_bytes_secure(path, root=None, _win32=None):
    """Lee un archivo sin seguir enlaces simbólicos y verificando el
    descriptor abierto. `root`, si se da, es la raíz del proyecto: el
    destino real del descriptor debe estar dentro de ella. En Windows la
    lectura va por la rama CreateFileW (`_read_bytes_secure_win32`); en
    POSIX por O_NOFOLLOW + verificación del descriptor. `_win32` es un
    backend Win32 inyectable (solo para pruebas: `_FakeWin32`); si se
    pasa, se usa la rama Windows aunque la plataforma sea otra."""
    return _read_bytes_secure_con_meta(path, root, _win32=_win32)[0]


def _read_text_secure(path, root=None, _win32=None):
    return _read_bytes_secure(path, root, _win32=_win32).decode('utf-8', errors='replace')


def _copy_file_secure(src, dst, root=None, _win32=None):
    """Copia `src` a `dst` sin seguir enlaces en el origen y sin crear el
    destino si ya existe (O_EXCL). Conserva modo y marcas de tiempo
    (1.6.13, H-05: por descriptor, antes de cerrar — nunca por ruta).

    (1.6.14, H-07) Las marcas se capturan ANTES de leer: el modo con
    `os.stat` antes de la lectura (un stat no lee ni toca el atime) y
    atime/mtime con `_read_bytes_secure_con_meta` (meta del descriptor
    abierto, previa a la lectura). El contenido se verifica releyendo
    POR EL PROPIO DESCRIPTOR antes de fijar modo y tiempos: una
    relectura posterior pisaría el atime bajo strictatime.
    (1.6.14, H-08) En Windows (o con `_win32` inyectado) la copia va
    por `_copy_file_secure_win32`: la rama POSIX llamaba sin guarda a
    `os.fchmod` y `os.utime(fd)`, que en Windows real no existen
    (`os.fchmod` da AttributeError) y habrían roto el respaldo de
    `apply_changes` para cualquier archivo modificado. `_win32` es un
    backend Win32 inyectable (solo para pruebas: `_FakeWin32`); si no
    se pasa y la plataforma es Windows, se resuelve aquí mismo
    (`_RealWin32`), con el mismo patrón que `_restore_file_secure` —
    así `apply_changes` no tiene que instanciar el backend antes del
    paso de respaldo para pasarlo.
    (1.6.16, H-08A/H-08B) La rama Windows captura la identidad del
    destino creado antes de cerrarlo y la compara tras reabrirlo (un
    sustituto en la misma ruta se detecta y no se toca), y transfiere
    la DACL del origen al destino por identificador; ver
    `_copy_file_secure_win32`.
    (1.6.16, H-08 POSIX residual) La limpieza del `except` de la rama
    POSIX hacía `os.unlink(dst)` POR RUTA tras cerrar el descriptor:
    un sustituto en ese nombre entre el cierre y el unlink se borraba.
    Ahora la identidad del objeto creado se captura JUSTO DESPUÉS de
    `os.open` (por descriptor, antes de que pueda fallar nada) y la
    limpieza solo borra si el objeto que hay en `dst` —observado con
    `os.stat` sin seguir enlaces— tiene LA MISMA identidad, es regular
    y de un solo enlace; si difiere, no se toca nada (fail-closed: el
    parcial queda huérfano y el respaldo no se acepta). Ventana
    residual honesta, igual que en `_delete_snapshot_created`: entre
    ese `stat` y el `unlink` un atacante con escritura en el
    directorio que gane esa carrera podría sustituir el destino y
    conseguir que se borre otro archivo del mismo directorio; no se
    puede cerrar del todo en POSIX (no existe unlink por descriptor y
    no se usa `/proc/self/fd`). Si la captura de identidad falla, no
    se borra nada antes que borrar por ruta a ciegas."""
    src = Path(src)
    dst = Path(dst)
    win32 = _win32
    if win32 is None and os.name == 'nt':
        win32 = _RealWin32()
    # Modo ANTES de leer (os.stat no lee ni toca el atime); atime/mtime
    # con la meta pre-lectura del lector seguro (H-07).
    mode = stat.S_IMODE(os.stat(src).st_mode)
    data, atime_ns, mtime_ns = _read_bytes_secure_con_meta(src, root, _win32=win32)
    if win32 is not None:
        return _copy_file_secure_win32(src, dst, root, win32, data, mode,
                                       atime_ns, mtime_ns)
    # O_RDWR (no O_WRONLY): el contenido se verifica leyendo de vuelta
    # por este mismo descriptor, antes de fijar modo y tiempos.
    fd = os.open(dst, os.O_RDWR | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW, 0o666)
    # (1.6.16, H-08 POSIX residual) Identidad del objeto creado,
    # capturada JUSTO DESPUÉS de crearlo, ANTES de que pueda fallar
    # nada: `os.fstat(fd)` consulta el objeto que el descriptor tiene
    # abierto, sin resolver ninguna ruta. Si la captura falla, la
    # limpieza de abajo no borra nada antes que borrar por ruta.
    try:
        _created = os.fstat(fd)
        created_identity = (_created.st_dev, _created.st_ino)
    except OSError:
        created_identity = None
    try:
        with os.fdopen(fd, 'w+b') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            # (1.6.14, H-07) Verificar el contenido releyendo POR EL
            # PROPIO DESCRIPTOR antes de fchmod/utime(fd): la relectura
            # puede actualizar el atime bajo strictatime, y los tiempos
            # del origen se fijan DESPUÉS de ella, así que quedan
            # intactos en la copia.
            handle.seek(0)
            if handle.read() != data:
                raise OSError('La copia no coincide con el origen; se cancela.')
            # (1.6.13, H-05) Modo y marcas de tiempo POR DESCRIPTOR,
            # ANTES de cerrar: el `os.chmod(dst)` / `os.utime(dst)` por
            # ruta de antes seguía un enlace si el destino se sustituía
            # entre el cierre y el ajuste, cambiando modo y metadatos de
            # un archivo exterior. `os.fchmod` y `os.utime(fd)` actúan
            # sobre el archivo ya abierto y verificado, nunca sobre la
            # ruta.
            os.fchmod(handle.fileno(), mode)
            os.utime(handle.fileno(), ns=(atime_ns, mtime_ns))
    except BaseException:
        # (1.6.16, H-08 POSIX residual) Limpieza POR IDENTIDAD, nunca
        # por ruta a ciegas: el `os.unlink(dst)` de antes borraba el
        # sustituto si el nombre se intercambiaba entre el cierre y el
        # unlink. Solo se borra si el objeto que hay en `dst` es EL
        # MISMO que se creó (misma identidad, regular, un solo enlace);
        # un enlace, un sustituto o una identidad desconocida dejan el
        # archivo en su sitio y el error original es el que se propaga.
        # Ventana residual stat->unlink documentada en el docstring.
        if created_identity is not None:
            try:
                current = os.stat(dst, follow_symlinks=False)
                if ((current.st_dev, current.st_ino) == created_identity
                        and current.st_nlink == 1
                        and stat.S_ISREG(current.st_mode)):
                    os.unlink(dst)
            except OSError:
                pass
        raise
    return data


def _cleanup_failed_copy_win32(win32, dst, fd, created_identity):
    """Limpieza del destino fallido de `_copy_file_secure_win32`
    (1.6.16, H-08A residual): borra el objeto creado POR IDENTIFICADOR,
    nunca con `unlink` por ruta.

    Antes (1.6.15) el `except` cerraba el descriptor y hacía
    `os.unlink(dst)`: si el nombre se sustituía entre el cierre y el
    unlink, se borraba el SUSTITUTO. Ahora:

    * Si `created_identity` es None (la captura falló), se reintenta
      capturarla por descriptor mientras `fd` sigue abierto; si el
      reintento también falla, se borra POR EL DESCRIPTOR
      (`win32.delete_by_fd`, que marca el objeto del descriptor sin
      resolver ninguna ruta) y si ESO falla, no se borra nada: el
      archivo creado queda huérfano, el sustituto sobrevive y el
      respaldo no se acepta (fail-closed).
    * Si la identidad se conoce, se cierra `fd`, se reabre el destino
      con `win32.open_delete` y se verifica EL OBJETO ABIERTO (ni
      reparse point ni directorio, un solo enlace, MISMA identidad que
      la creada); solo si coincide se borra con `delete_by_handle`.
      Si la reapertura falla porque el archivo ya no está (ENOENT),
      no hay nada que borrar; si la identidad difiere, el objeto de
      esa ruta es otro y NO se toca.

    Best-effort y silenciosa: nunca tapa el error original que el
    llamador está propagando; cualquier fallo de limpieza deja el
    archivo en su sitio antes que borrar por ruta a ciegas. No cierra
    `fd` en el camino sin identidad (el borrado por descriptor se
    materializa al cerrarlo); en el camino con identidad `fd` ya está
    cerrado cuando se reabre, como en el camino normal de la copia."""
    if created_identity is None:
        try:
            info = win32.get_file_info_by_fd(fd)
            created_identity = _win32_identity_key(info)
        except OSError:
            created_identity = None
    if created_identity is None:
        try:
            win32.delete_by_fd(fd, str(dst))
        except OSError:
            pass
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        return
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        handle = win32.open_delete(
            str(dst),
            share=_WIN32_FILE_SHARE_READ | _WIN32_FILE_SHARE_DELETE)
    except OSError:
        # Ya no está (ENOENT) o no se puede abrir: no hay nada seguro
        # que borrar por ruta; se deja como está y el error original
        # es el que se propaga.
        return
    try:
        info = win32.get_file_info(handle)
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
            return
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
            return
        if info['number_of_links'] != 1:
            return
        if _win32_identity_key(info) != created_identity:
            # El objeto de esa ruta es OTRO (sustituido entre el cierre
            # y la reapertura): no se toca.
            return
        try:
            win32.delete_by_handle(handle)
        except OSError:
            pass
    except OSError:
        pass
    finally:
        win32.close(handle)


def _copy_file_secure_win32(src, dst, root, win32, data, mode, atime_ns, mtime_ns):
    """Copia por la rama Windows de `_copy_file_secure` (1.6.14, H-08;
    1.6.15, H-08A/H-08B).

    El destino se crea con `os.open(O_CREAT | O_EXCL | O_NOFOLLOW,
    mode=modo_origen)` — el modo en la creación es la vía segura en
    Windows, como hace `_write_temp_win32` (en Windows no hay
    `os.fchmod`: el modo de creación es lo que vale) —, se escribe +
    fsync por descriptor, se verifica el contenido releyendo por el
    mismo descriptor ANTES de fijar los tiempos, se cierra y se reabre
    con `win32.open_existing` para verificar el objeto y fijar los
    tiempos con `win32.set_file_time`.

    (1.6.15, H-08A) La ventana cierre→reapertura queda CERRADA POR
    COMPARACIÓN DE IDENTIDAD: antes de cerrar el descriptor se captura
    la identidad del objeto creado con `win32.get_file_info_by_fd`
    (GetFileInformationByHandle sobre el HANDLE del descriptor CRT,
    sin resolver ninguna ruta) y tras reabrir se compara con
    `_win32_identity_key(win32.get_file_info(handle))`. Un sustituto
    en la misma ruta — aunque sea un archivo regular de un solo enlace
    que pasaría las comprobaciones de tipo y enlaces — tiene otra
    identidad (volumen + índice) y se detecta: la copia falla en
    cerrado SIN fijar tiempos, SIN aplicar la DACL y SIN borrar nada
    sobre el sustituto. El archivo creado originalmente ya no está en
    esa ruta en ese caso (el atacante lo renombró o lo borró) y NO se
    puede recuperar ni borrar por ruta sin arriesgar el sustituto, y
    ya no se tiene su descriptor: se deja como está y el respaldo
    falla en cerrado; el llamador (`apply_changes`) propaga el fallo
    antes de aplicar nada, así que nunca se acepta un respaldo con
    contenido equivocado. Opción (b) re-evaluada y descartada OTRA VEZ:
    abrir el destino directamente con el backend (`open_create_new` +
    `write` + `set_file_time` sobre el mismo identificador, sin
    reapertura) exigiría una primitiva nueva de modo en el backend
    (SetFileAttributes) y reescribir el camino de creación probado
    (`os.open` con O_EXCL|O_NOFOLLOW y modo en la creación, el mismo
    que usa `_write_temp_win32`); la opción (a) es aditiva, mantiene
    ese camino y cierra la ventana con la misma técnica de comparación
    de identidad que ya se usa para la raíz fijada (1.6.14, H-03A).
    La ventana sigue existiendo físicamente (cierre→reapertura), pero
    ya no se puede atravesar sin detectarlo.

    (1.6.16, H-08A residual) La limpieza del `except` de escritura /
    verificación hacía `os.unlink(dst)` POR RUTA tras cerrar el
    descriptor: un sustituto en ese nombre entre el cierre y el unlink
    se borraba. Ahora la identidad se captura JUSTO DESPUÉS de crear
    el destino (antes de que pueda fallar nada) y la limpieza va por
    `_cleanup_failed_copy_win32`: con identidad conocida se cierra,
    se reabre con `open_delete`, se verifica la identidad del objeto
    abierto y solo si coincide se borra con `delete_by_handle`; si la
    captura falló, se reintenta por descriptor mientras sigue abierto
    y, en última instancia, se borra por el descriptor
    (`delete_by_fd`) sin resolver la ruta — y si eso tampoco se puede,
    no se borra nada (fail-closed: el archivo creado queda huérfano,
    el sustituto sobrevive y el respaldo no se acepta).

    (1.6.15, H-08B) La DACL del ORIGEN se lee por identificador
    (`win32.get_security_info`, solo DACL_SECURITY_INFORMATION) ANTES
    de crear el destino — si leerla falla, no se crea nada — y se
    aplica al destino reabierto y ya verificado (`win32.set_security_
    info`) ANTES de fijar los tiempos. Si aplicarla falla, el destino
    (ya verificado como nuestro por identidad) se borra POR
    IDENTIFICADOR (`delete_by_handle`) antes de cerrar, para no dejar
    un respaldo parcialmente aceptado. Solo se transfiere la DACL: el
    propietario no se transfiere porque exige privilegios de
    restauración / toma de posesión que un proceso normal no tiene
    (ver `get_security_info` del backend) y la SACL exige
    SeSecurityPrivilege; el propietario del respaldo queda como el
    usuario que ejecuta la herramienta, que es quien lo creó.

    `root` no se usa para comprobar el destino: el destino es a menudo
    el respaldo del snapshot (fuera de la raíz por diseño) y el origen
    ya se verificó dentro de la raíz al leerlo. Si `set_file_time`
    falla, el destino (ya verificado como nuestro) se borra POR
    IDENTIFICADOR (`delete_by_handle`) antes de cerrar, para no dejar
    un destino parcial; si la verificación del objeto falla, el destino
    NO se toca (podría ser otro archivo intercambiado entre medias).
    NOTA (1.6.14, H-08): aquí NO se comprueba la ruta final contra la
    raíz: el destino de esta copia es a menudo el RESPALDO del
    snapshot, que vive en DATA/snapshots, fuera del proyecto por
    diseño. El ORIGEN ya se verificó dentro de la raíz al leerlo
    (`_read_bytes_secure_con_meta`); la reapertura verifica EL OBJETO
    (ni reparse point ni directorio, un solo enlace, MISMA identidad
    que el creado), que es lo que impide fijar tiempos o DACL sobre un
    archivo intercambiado."""
    del root  # el origen ya se verificó dentro de la raíz al leerlo;
    # el destino (a menudo el respaldo, fuera de la raíz) no se
    # comprueba contra ella: se verifica EL OBJETO al reabrirlo.
    src_sd = None
    try:
        # (1.6.15, H-08B) DACL del origen por identificador, ANTES de
        # crear el destino: si leerla falla, no se crea nada. El
        # origen ya se verificó dentro de la raíz al leerlo (contenido
        # + meta); aquí se vuelve a comprobar que el objeto abierto
        # sea regular, por defensa en profundidad, antes de leer su
        # DACL. El descriptor de seguridad se libera en el `finally`
        # exterior, después de aplicarlo (o de fallar).
        src_handle = win32.open(str(src), open_reparse_point=True,
                                share=_WIN32_FILE_SHARE_READ)
        try:
            src_info = win32.get_file_info(src_handle)
            if src_info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError(
                    f'El origen es un enlace (reparse point) y no se sigue: {src}')
            if src_info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
                raise OSError(f'No es un archivo regular: {src}')
            src_sd = win32.get_security_info(src_handle)
        finally:
            win32.close(src_handle)
        fd = os.open(dst, os.O_RDWR | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW, mode)
        created_identity = None
        try:
            # (1.6.16, H-08A residual) Identidad del objeto creado,
            # capturada JUSTO DESPUÉS de crearlo, ANTES de que pueda
            # fallar la escritura o la verificación: `get_file_info_by_
            # fd` consulta el objeto que el descriptor tiene abierto,
            # sin resolver la ruta. Antes se capturaba DESPUÉS de
            # escribir y verificar, así que un fallo en esos pasos
            # dejaba la limpieza sin identidad conocida y el `except`
            # borraba por ruta a ciegas. El objeto creado es regular y
            # de un solo enlace por construcción (O_CREAT|O_EXCL|
            # O_NOFOLLOW sobre una ruta que no existía); se comprueba
            # de todos modos, por defensa en profundidad. Si la captura
            # misma falla, `created_identity` queda en None y la
            # limpieza (`_cleanup_failed_copy_win32`) la reintenta por
            # descriptor o borra por el descriptor, sin tocar la ruta.
            created_info = win32.get_file_info_by_fd(fd)
            if created_info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError(
                    f'El destino es un enlace (reparse point) y no se sigue: {dst}')
            if created_info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
                raise OSError(f'No es un archivo regular: {dst}')
            if created_info['number_of_links'] != 1:
                raise OSError(
                    f'El destino tiene {created_info["number_of_links"]} enlaces '
                    f'(hardlink): se cancela sin escribir fuera del proyecto.')
            created_identity = _win32_identity_key(created_info)
            view = memoryview(data)
            written = 0
            while written < len(data):
                written += os.write(fd, view[written:])
            os.fsync(fd)
            # Verificar el contenido releyendo POR EL PROPIO DESCRIPTOR
            # antes de fijar los tiempos (H-07: la relectura puede
            # actualizar el atime; los tiempos se fijan después, por
            # identificador, así que quedan intactos en la copia).
            os.lseek(fd, 0, os.SEEK_SET)
            chunks = []
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                chunks.append(chunk)
            if b''.join(chunks) != data:
                raise OSError('La copia no coincide con el origen; se cancela.')
        except BaseException:
            # (1.6.16, H-08A residual) Limpieza POR IDENTIFICADOR, nunca
            # por ruta: ver `_cleanup_failed_copy_win32`. El `os.unlink
            # (dst)` de antes borraba el sustituto si el nombre se
            # intercambiaba entre el cierre y el unlink.
            _cleanup_failed_copy_win32(win32, dst, fd, created_identity)
            raise
        os.close(fd)
        # Marcas de tiempo POR IDENTIFICADOR sobre el archivo ya creado
        # (1.6.12, H-03B): abrirlo con OPEN_EXISTING + OPEN_REPARSE_POINT,
        # verificar el objeto abierto y fijar los tiempos con SetFileTime
        # antes de cerrar. Un intercambio del destino entre el cierre y
        # esta apertura se detecta aquí y la copia falla en cerrado.
        try:
            # (1.6.18) El identificador se abre con GENERIC_WRITE |
            # DELETE | WRITE_DAC y compartición READ | DELETE: si
            # aplicar la DACL o fijar los tiempos falla, el destino se
            # borra POR IDENTIFICADOR con este mismo identificador
            # (`delete_by_handle` exige acceso DELETE y que todos los
            # identificadores abiertos sobre el objeto lleven
            # FILE_SHARE_DELETE) y `set_security_info` exige WRITE_DAC
            # (ninguno de los dos está en GENERIC_WRITE).
            handle = win32.open_existing(
                str(dst),
                share=_WIN32_FILE_SHARE_READ | _WIN32_FILE_SHARE_DELETE,
                access=(_WIN32_GENERIC_WRITE | _WIN32_DELETE
                        | _WIN32_WRITE_DAC))
        except OSError as exc:
            if getattr(exc, 'errno', None) == errno.ELOOP or os.path.islink(dst):
                raise OSError(
                    f'El destino es un enlace (reparse point) y no se sigue: {dst}')
            raise
        try:
            info = win32.get_file_info(handle)
            if info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError(
                    f'El destino es un enlace (reparse point) y no se sigue: {dst}')
            if info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
                raise OSError(f'No es un archivo regular: {dst}')
            if info['number_of_links'] != 1:
                raise OSError(
                    f'El destino tiene {info["number_of_links"]} enlaces '
                    f'(hardlink): se cancela sin escribir fuera del proyecto.')
            # (1.6.15, H-08A) La identidad del objeto reabierto tiene
            # que ser LA MISMA que la del objeto creado: un sustituto
            # regular de un solo enlace pasa las comprobaciones de
            # arriba, pero no esta. Si difiere, NO se toca el objeto
            # reabierto: ni DACL, ni tiempos, ni borrado por
            # identificador — podría ser el archivo de otro. El
            # archivo creado originalmente ya no está en esa ruta (ver
            # docstring) y el respaldo falla en cerrado.
            if _win32_identity_key(info) != created_identity:
                raise OSError(
                    'El destino cambió entre la creación y la reapertura: '
                    'la identidad del archivo reabierto no coincide con la '
                    'del archivo creado; se cancela sin tocar el archivo '
                    'que hay ahora en esa ruta.')
            # (1.6.15, H-08B) DACL del origen, por identificador, sobre
            # el destino ya verificado (misma identidad que el creado):
            # si aplicarla falla, el destino se borra por identificador
            # para no dejar un respaldo parcialmente aceptado (sin la
            # DACL del origen, llevaría la heredada del padre).
            try:
                win32.set_security_info(handle, src_sd)
            except OSError:
                try:
                    win32.delete_by_handle(handle)
                except OSError:
                    pass
                raise
            try:
                win32.set_file_time(handle, atime_ns, mtime_ns)
            except OSError:
                # El objeto YA está verificado como nuestro: borrarlo por
                # identificador para no dejar un destino parcial (sin
                # tiempos del origen). Si el borrado por identificador
                # falla, se ignora y se propaga el error original.
                try:
                    win32.delete_by_handle(handle)
                except OSError:
                    pass
                raise
        finally:
            win32.close(handle)
        return data
    finally:
        # El descriptor de seguridad se libera siempre, se haya aplicado
        # o no (también si la copia falló antes de reabrir).
        if src_sd is not None:
            win32.free_security_descriptor(src_sd)


def _restore_file_secure_win32(backup, target, root, win32):
    """Restauración anclada en Windows (1.6.11, H-03; 1.6.12, H-03A/H-03B;
    1.6.13, H-03A resto + H-04).

    La rama POSIX de `_restore_file_secure` es segura con O_NOFOLLOW +
    reintento ELOOP, pero en Windows `_O_NOFOLLOW` vale 0: `os.open`
    seguía cualquier enlace y el reintento ELOOP nunca se disparaba, así
    que comprobar-y-luego-abrir dejaba una ventana TOCTOU entre la
    comprobación y la apertura. Esta rama NO comprueba la ruta antes de
    abrirla, y desde 1.6.12 TAMPOCO abre con CREATE_ALWAYS antes de
    validar (eso truncaba/creaba el destino antes de saber si
    pertenecía al proyecto):

    * Puerta de verificación (sin escribir nada): el destino existente
      se abre con CreateFileW + GENERIC_WRITE + OPEN_EXISTING +
      FILE_FLAG_OPEN_REPARSE_POINT (`open_existing`) y se verifica EL
      OBJETO ABIERTO antes de tocar nada: `GetFileInformationByHandle`
      (ni reparse point ni directorio, UN SOLO enlace —1.6.13, H-04—)
      y, si hay raíz, `GetFinalPathNameByHandleW` dentro de la raíz
      FIJADA (ver abajo). Si el destino no existe, se crea con
      CREATE_NEW (`open_create_new`): falla si otro proceso lo creó
      entre tanto, y el reintento acotado (3 intentos en total, no un
      bucle infinito) vuelve a abrirlo con OPEN_EXISTING. Si la
      validación falla sobre un archivo recién creado por nosotros, se
      borra (best-effort) para no dejar un archivo vacío fuera del
      proyecto.
    * Si el objeto abierto es un enlace, se cierra, se quita el enlace
      (unlink quita el enlace, no su destino) y se reintenta. Si el
      reintento también abre un enlace, se rechaza sin escribir. Si la
      apertura falla y el destino es un enlace, mismo reintento (una
      apertura fallida no escribió nada).
    * Si `root` se da, la RAÍZ misma se FIJA con
      `_pin_project_root_win32` (1.6.12, H-03A raíz: en 1.6.11 solo se
      fijaban los padres y un destino directamente en la raíz no tenía
      nada fijado) y la cadena de padres con `_pin_parent_chain_win32`
      durante toda la restauración; la ruta final del identificador
      abierto tiene que seguir dentro de la ruta final de la raíz
      fijada EN EL MOMENTO DEL PIN (no una re-resolución de la raíz en
      cada llamada: una raíz sustituida por un enlace pasaría esa
      comprobación). Desde 1.6.13 (H-03A resto) la ruta final del pin
      tiene que COINCIDIR ADEMÁS con la raíz resuelta ANTES del pin
      (`_check_pinned_root_matches_resolved`): un directorio ANCESTRO
      sustituido por un enlace/junction entre la resolución y el pin
      fijaría un directorio fuera del proyecto y la comprobación de
      pertenencia contra esa ruta final pasaría para archivos
      exteriores. Un padre sustituido antes de la apertura se detecta
      por la ruta final, y uno sustituido después no puede redirigir
      un identificador ya abierto (en Windows real la compartición de
      solo lectura impide renombrar o borrar los directorios fijados).
    * (1.6.13, H-04) Sin truncado in situ: verificado el destino, el
      contenido va a un temporal (`_write_temp_win32`, creado con la
      cadena fijada por el pin) y se sustituye atómicamente con
      `Path.replace`. Un hardlink o un enlace en el destino se
      sustituye A ÉL, nunca se escribe a través de él; la comprobación
      de enlaces de la puerta es defensa en profundidad. `set_end_of_
      file` ya no está en este camino (la primitiva sigue en el
      backend, pero la restauración no trunca nada).
    * Las marcas de tiempo se fijan POR IDENTIFICADOR con SetFileTime
      (`set_file_time`) DESPUÉS de sustituir y ANTES de cerrar (1.6.12,
      H-03B): se abre el destino ya sustituido con OPEN_EXISTING +
      OPEN_REPARSE_POINT, se verifica el objeto abierto (ni reparse
      point ni directorio, un solo enlace, ruta final dentro de la raíz
      fijada) y se fijan los tiempos. El `os.utime(target)` por ruta de
      1.6.11 se eliminó, así que un intercambio del archivo por un
      enlace entre el cierre y el ajuste ya no puede cambiar los
      metadatos de un archivo exterior.
    * La escritura se verifica leyendo de vuelta con la lectura segura
      y comprobando ADEMÁS el mtime (tolerancia 100 ns, la granularidad
      de FILETIME; el atime no se verifica porque la propia relectura
      puede actualizarlo). (1.6.14, H-07) La verificación de contenido
      corre ANTES de fijar los tiempos: antes corría después de
      SetFileTime y la relectura pisaba el atime que se acababa de
      fijar. La lectura de verificación corre además ANTES de abrir el
      identificador de SetFileTime, así que no hay conflicto de
      compartición (ese identificador se abre con compartición de solo
      lectura, sin WRITE ni DELETE, como la lectura segura de 1.6.7).
    * (1.6.16, H-09A) La ventana cierre→reapertura queda CERRADA POR
      COMPARACIÓN DE IDENTIDAD: la identidad del temporal se captura
      por descriptor ANTES de cerrarlo (`win32.get_file_info_by_fd`,
      mismo patrón que `_copy_file_secure_win32`, 1.6.15 H-08A) y tras
      reabrir el destino se compara con `_win32_identity_key`: un
      sustituto regular de un solo enlace pasa las comprobaciones de
      tipo y enlaces pero no esta, y la restauración falla en cerrado
      SIN fijar tiempos sobre él. El temporal sustituido ya no está en
      esa ruta en ese caso y no se puede recuperar ni borrar por ruta
      sin arriesgar el sustituto: se deja como está y el respaldo se
      conserva para restaurar a mano.
    * (1.6.16, H-09B) La DACL del respaldo se lee por identificador
      (`win32.get_security_info`) ANTES de crear nada — si leerla
      falla, no se crea nada — y se aplica al temporal por
      identificador (`win32.set_security_info`) ANTES del reemplazo:
      el restaurado lleva la DACL del respaldo, no la heredada de su
      padre. Si aplicarla falla, el temporal (ya verificado como
      nuestro por identidad) se borra por identificador, sin dejar
      una restauración parcialmente aceptada. Solo se transfiere la
      DACL: propietario y SACL quedan fuera, como en
      `_copy_file_secure_win32` (1.6.15, H-08B).

    Nota de diseño: no hay una utilidad compartida de apertura segura
    que reutilizar —`services/voice.py` tiene su propio backend Win32,
    pero es específico del registro de integridad (solo lectura + DACL
    vía GetSecurityInfo, sin escritura), y este módulo ya tenía el suyo
    para la lectura segura y las cadenas de padres. Extraer un módulo
    común tocaría voice.py y sus tests en el mismo árbol; la escritura
    anclada extiende el backend de ESTE módulo, con el mismo patrón
    inyectable `_RealWin32` / `_FakeWin32`.

    `root` puede ser None (entonces no se fija la cadena ni se comprueba
    la ruta final, pero el enlace del componente final se sigue
    rechazando). Un enlace persistente tras el reintento, un directorio,
    un hardlink o cualquier error de la API lanzan OSError sin escribir
    fuera del proyecto; el llamador (`_rollback_applied`) conserva el
    snapshot para restaurar a mano."""
    # (1.6.14, H-07) Modo con `os.stat` ANTES de leer (un stat no lee ni
    # toca el atime) y atime/mtime con la meta pre-lectura del lector
    # seguro: medirlos después de leer devolvería el atime de la
    # lectura interna.
    mode = stat.S_IMODE(os.stat(backup).st_mode)
    data, atime_ns, mtime_ns = _read_bytes_secure_con_meta(backup, _win32=win32)
    # (1.6.16, H-09B) DACL del respaldo por identificador, ANTES de
    # crear nada: si leerla falla, la restauración falla en cerrado sin
    # tocar el destino. Se libera en el `finally` exterior.
    backup_sd = _leer_dacl_respaldo_win32(backup, win32)
    pin_handles = []
    root_final = None
    try:
        if root is not None:
            root_resolved = Path(root).resolve()
            try:
                parent_parts = Path(target).parent.relative_to(root_resolved).parts
            except ValueError:
                raise OSError(f'El destino está fuera del proyecto: {target}')
            root_handle, root_final = _pin_project_root_win32(root, win32)
            pin_handles.append(root_handle)
            # (1.6.13, H-03A resto) La ruta final del pin tiene que
            # coincidir con la raíz resuelta ANTES del pin (ver
            # `_check_pinned_root_matches_resolved`).
            _check_pinned_root_matches_resolved(root_final, root_resolved)
            pin_handles.extend(
                _pin_parent_chain_win32(root_resolved, parent_parts, win32,
                                        root_final=root_final))
        # Puerta de verificación (sin escribir nada): abrir el destino
        # existente sin truncar (o crearlo con CREATE_NEW si no existe)
        # y verificar EL OBJETO ABIERTO. El reintento acotado (3
        # intentos) cubre el enlace sustituido y la carrera de creación.
        validated = False
        for attempt in range(3):
            handle = None
            created = False
            opened = None
            try:
                try:
                    handle = win32.open_existing(
                        str(target), share=_WIN32_FILE_SHARE_READ)
                except OSError as exc:
                    if getattr(exc, 'errno', None) == errno.ENOENT:
                        # No existe: crearlo con CREATE_NEW. Si otro
                        # proceso lo creó entre tanto, EEXIST y el
                        # reintento acotado vuelve a abrirlo.
                        try:
                            handle = win32.open_create_new(
                                str(target), share=_WIN32_FILE_SHARE_READ)
                        except OSError as exc_new:
                            if getattr(exc_new, 'errno', None) == errno.EEXIST:
                                continue
                            if (getattr(exc_new, 'errno', None) == errno.ELOOP
                                    and os.path.islink(target)):
                                # En el simulador, CREATE_NEW sobre un
                                # enlace falla con ELOOP (O_NOFOLLOW);
                                # en Windows real fallaría con EEXIST y
                                # el reintento abriría el enlace. En
                                # ambos casos, reintentar la apertura
                                # lleva a la rama del enlace.
                                if attempt < 2:
                                    continue
                                raise OSError(
                                    f'El destino sigue siendo un enlace tras reintentar: {target}')
                            raise
                        created = True
                    elif os.path.islink(target):
                        # En el simulador O_NOFOLLOW rechaza el enlace
                        # en la apertura (ELOOP); en Windows real la
                        # apertura con OPEN_REPARSE_POINT lo abre y se
                        # detecta por atributos (rama de abajo).
                        if attempt < 2:
                            # (1.6.17, H-11) No borrar el enlace por
                            # ruta a ciegas: entre la apertura fallida
                            # y el borrado el enlace pudo cambiar por
                            # un archivo regular, y `unlink` lo
                            # borraría a él. Se verifica el objeto por
                            # `lstat` (tiene que seguir siendo un
                            # enlace) y se borra POR IDENTIFICADOR
                            # (`open_delete` + `delete_by_handle`) solo
                            # si sigue siendo EL MISMO enlace (mismo
                            # índice de archivo y sigue siendo reparse
                            # point); si cambió o no se puede verificar,
                            # se falla en cerrado sin borrar nada.
                            try:
                                _enlace_st = os.lstat(target)
                            except OSError as exc_lstat:
                                raise OSError(
                                    'No se pudo verificar el enlace del '
                                    f'destino antes de quitarlo: {target}'
                                ) from exc_lstat
                            if not stat.S_ISLNK(_enlace_st.st_mode):
                                raise OSError(
                                    'El destino dejó de ser un enlace '
                                    f'antes de quitarlo: {target}')
                            if not _delete_win32_link_if_file_index(
                                    win32, target,
                                    _win32_file_index_from_stat(_enlace_st)):
                                raise OSError(
                                    'El destino cambió entre la apertura '
                                    'y el borrado: no se quita el enlace '
                                    f'sin verificar su identidad: {target}')
                            continue
                        raise OSError(
                            f'El destino sigue siendo un enlace tras reintentar: {target}')
                    elif os.path.isdir(target):
                        # Solo diagnóstico (no decide nada de seguridad):
                        # la apertura de un directorio falla en ambos
                        # backends; se explica el motivo.
                        raise OSError(f'No es un archivo regular: {target}')
                    else:
                        raise
                try:
                    opened = win32.get_file_info(handle)
                    if opened['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
                        if attempt < 2:
                            # (1.6.17, H-11) El identificador abierto
                            # ERA el enlace, pero ya NO se cierra y se
                            # borra por ruta: entre el cierre y el
                            # `unlink` el enlace pudo cambiar por un
                            # archivo regular y se borraría ese archivo.
                            # La identidad del enlace ya está capturada
                            # en `opened`: se cierra el identificador
                            # (con compartición de solo lectura, un
                            # segundo `open_delete` mientras siga
                            # abierto fallaría por compartición en
                            # Windows real) y se borra POR IDENTIFICADOR
                            # solo si el nombre sigue ocupado por EL
                            # MISMO enlace (misma identidad y sigue
                            # siendo reparse point); si cambió o no se
                            # puede verificar, se falla en cerrado sin
                            # borrar nada.
                            _identidad_enlace = _win32_identity_key(opened)
                            win32.close(handle)
                            handle = None
                            if not _delete_win32_path_if_identity(
                                    win32, target, _identidad_enlace,
                                    require_reparse=True):
                                raise OSError(
                                    'El destino cambió entre la apertura '
                                    'y el borrado: no se quita el enlace '
                                    f'sin verificar su identidad: {target}')
                            continue
                        raise OSError(
                            f'El destino sigue siendo un enlace tras reintentar: {target}')
                    if opened['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
                        raise OSError(f'No es un archivo regular: {target}')
                    if opened['number_of_links'] != 1:
                        # (1.6.13, H-04) Un hardlink a un archivo de
                        # fuera se rechaza ANTES de sustituirlo: el
                        # reemplazo atómico de abajo no escribiría a
                        # través de él, pero no se restaura sobre un
                        # nombre compartido con otro archivo.
                        raise OSError(
                            f'El destino tiene {opened["number_of_links"]} enlaces '
                            f'(hardlink): se cancela sin escribir fuera del proyecto.')
                    if root is not None:
                        final_path = _strip_extended_path_prefix(win32.get_final_path(handle))
                        _check_final_path_within_root_resolved(final_path, root_final)
                except OSError:
                    if created:
                        # (1.6.17, H-11) La validación falló sobre un
                        # archivo que acabamos de crear nosotros (p.
                        # ej. la raíz se sustituyó entre el pin y la
                        # apertura y CREATE_NEW lo creó fuera): borrarlo
                        # para no dejar ni un archivo vacío fuera del
                        # proyecto, pero SOLO si sigue siendo el archivo
                        # creado (misma identidad que el objeto abierto
                        # y verificado en `opened`). Si fue sustituido
                        # entre la creación y el fallo, el sustituto NO
                        # se borra; si la identidad no se puede
                        # verificar, tampoco se borra nada y queda el
                        # residuo. Best-effort: no enmascara el error
                        # original de la validación.
                        _identidad_creado = None
                        if opened is not None:
                            _identidad_creado = _win32_identity_key(opened)
                        else:
                            try:
                                _identidad_creado = _win32_identity_key(
                                    win32.get_file_info(handle))
                            except OSError:
                                _identidad_creado = None
                        if _identidad_creado is not None:
                            # Cerrar ANTES de abrir para borrar (misma
                            # razón de compartición que en la rama del
                            # reparse point de arriba): la identidad ya
                            # está capturada, así que un intercambio
                            # entre el cierre y la apertura se detecta.
                            win32.close(handle)
                            handle = None
                            try:
                                _delete_win32_path_if_identity(
                                    win32, target, _identidad_creado,
                                    require_reparse=False)
                            except OSError:
                                pass
                    raise
                validated = True
                break
            finally:
                if handle is not None:
                    win32.close(handle)
        if not validated:
            raise OSError(
                f'No se pudo restaurar {target}: el destino se crea en cada intento.')
        # (1.6.13, H-04) Sin truncado in situ: el contenido va a un
        # temporal y se sustituye atómicamente. El temporal se crea con
        # la cadena fijada por el pin; el `replace()` no sigue enlaces
        # en el componente final (sustituye el nombre a él).
        temp, temp_identity = _preparar_temp_restauracion_win32(
            Path(target).parent, data, mode, backup_sd, win32)
        try:
            temp.replace(target)
        finally:
            # (1.6.17, H-11) Limpieza condicionada a la identidad del
            # temporal original: tras un `replace()` exitoso el nombre
            # temp ya no existe y no hay nada que limpiar; si el
            # reemplazo falló, el temporal sigue ahí y se borra SOLO
            # si sigue siendo el temporal original (misma identidad
            # capturada por descriptor al crearlo). Si otro archivo
            # ocupa ya ese nombre, NO se borra: podría ser el archivo
            # de otro. Si la identidad no se puede verificar, no se
            # borra nada y queda el residuo. Best-effort: nunca
            # enmascara el error original del reemplazo o de la
            # verificación.
            try:
                _delete_win32_path_if_identity(
                    win32, temp, temp_identity, require_reparse=False)
            except OSError:
                pass
        # (1.6.14, H-07) Verificar el contenido PRIMERO: la relectura
        # actualiza el atime bajo strictatime, y los tiempos del
        # respaldo se fijan DESPUÉS de ella, así que quedan intactos.
        # Antes la relectura corría después de SetFileTime y pisaba el
        # atime que se acababa de fijar.
        if _read_bytes_secure(target, root, _win32=win32) != data:
            raise OSError(f'La restauración de {target} no coincide con el respaldo.')
        # Marcas de tiempo POR IDENTIFICADOR sobre el archivo ya
        # sustituido (1.6.12, H-03B): abrirlo con OPEN_EXISTING +
        # OPEN_REPARSE_POINT, verificar el objeto abierto y fijar los
        # tiempos con SetFileTime antes de cerrar. Un intercambio del
        # destino entre el `replace()` y esta apertura se detecta aquí
        # y la restauración falla en cerrado (el respaldo se conserva
        # para restaurar a mano).
        try:
            handle = win32.open_existing(str(target),
                                         share=_WIN32_FILE_SHARE_READ)
        except OSError as exc:
            if getattr(exc, 'errno', None) == errno.ELOOP or os.path.islink(target):
                raise OSError(
                    f'El destino es un enlace (reparse point) y no se sigue: {target}')
            raise
        try:
            restored_info = win32.get_file_info(handle)
            if restored_info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError(
                    f'El destino es un enlace (reparse point) y no se sigue: {target}')
            if restored_info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
                raise OSError(f'No es un archivo regular: {target}')
            if restored_info['number_of_links'] != 1:
                raise OSError(
                    f'El destino tiene {restored_info["number_of_links"]} enlaces '
                    f'(hardlink): se cancela sin escribir fuera del proyecto.')
            if root is not None:
                final_path = _strip_extended_path_prefix(win32.get_final_path(handle))
                _check_final_path_within_root_resolved(final_path, root_final)
            # (1.6.16, H-09A) La identidad del objeto reabierto tiene
            # que ser LA MISMA que la del temporal sustituido: un
            # sustituto regular de un solo enlace pasa las
            # comprobaciones de arriba, pero no esta. Si difiere, NO se
            # toca el objeto reabierto: ni tiempos, ni DACL, ni
            # borrado — podría ser el archivo de otro. El temporal
            # sustituido ya no está en esa ruta (ver docstring) y la
            # restauración falla en cerrado.
            if _win32_identity_key(restored_info) != temp_identity:
                raise OSError(
                    'El destino cambió entre la sustitución y la reapertura: '
                    'la identidad del archivo reabierto no coincide con la '
                    'del temporal sustituido; se cancela sin tocar el archivo '
                    'que hay ahora en esa ruta.')
            win32.set_file_time(handle, atime_ns, mtime_ns)
        finally:
            win32.close(handle)
        if mtime_ns:
            # Verificar también el mtime, no solo los bytes: la
            # relectura no comprueba que SetFileTime dejara la marca
            # del respaldo. Tolerancia 100 ns (granularidad FILETIME).
            # Es un `os.stat` (no lee): no toca el atime que se acaba
            # de fijar.
            restored_mtime = os.stat(target).st_mtime_ns
            if abs(restored_mtime - mtime_ns) > _WIN32_FILETIME_GRANULARITY_NS:
                raise OSError(
                    f'La restauración de {target} no conservó las marcas de tiempo del respaldo.')
    finally:
        # El descriptor de seguridad se libera siempre, se haya aplicado
        # o no (también si la restauración falló antes de preparar el
        # temporal).
        win32.free_security_descriptor(backup_sd)
        _close_win32_handles(win32, pin_handles)


def _restore_file_secure(backup, target, root=None, _win32=None):
    """Restaura `target` desde `backup` sin escribir a través de un enlace.

    (1.6.13, H-04) En ambas ramas el contenido va a un temporal y se
    sustituye atómicamente, en vez de truncar el archivo existente
    directamente: un hardlink o un enlace en el destino se sustituye A
    ÉL, nunca se escribe a través de él. Como defensa adicional, un
    destino existente con más de un enlace (hardlink) se rechaza antes
    de sustituirlo. La escritura se verifica leyendo de vuelta y se
    conservan modo y marcas de tiempo del respaldo.

    (1.6.11, H-03) En Windows `_O_NOFOLLOW` vale 0 y el reintento ELOOP
    nunca se dispara, así que la rama POSIX de abajo NO es segura ahí:
    con `_win32` inyectado o en Windows real (`os.name == 'nt'`) la
    restauración va por `_restore_file_secure_win32` (puerta de
    verificación sobre el objeto abierto + temporal y reemplazo
    atómico; desde 1.6.12 sin CREATE_ALWAYS y con la raíz fijada, y
    desde 1.6.13 con la ruta final del pin comparada con la raíz
    resuelta antes del pin y con comprobación de enlaces). La rama
    POSIX es temporal + reemplazo atómico dentro del padre anclado
    (desde 1.6.12 con modo y tiempos por descriptor: `os.fchmod` +
    `os.utime(fd)` sobre el temporal, antes del renombrado). `root`,
    si se da, es la raíz del proyecto: en la rama Windows la cadena de
    padres se fija y la ruta final del identificador abierto tiene que
    seguir dentro de ella; en POSIX la cadena se abre con `openat` sin
    seguir enlaces. `_win32` es un backend Win32 inyectable (solo para
    pruebas: `_FakeWin32`); si se pasa, se usa la rama Windows aunque
    la plataforma sea otra."""
    if _win32 is not None:
        _restore_file_secure_win32(backup, target, root, _win32)
        return
    if os.name == 'nt':
        _restore_file_secure_win32(backup, target, root, _RealWin32())
        return
    backup = Path(backup)
    target = Path(target)
    # (1.6.14, H-07) Modo con `os.stat` ANTES de leer (un stat no lee ni
    # toca el atime) y atime/mtime con la meta pre-lectura del lector
    # seguro: medirlos después de leer devolvería el atime de la
    # lectura interna.
    mode = stat.S_IMODE(os.stat(backup).st_mode)
    data, atime_ns, mtime_ns = _read_bytes_secure_con_meta(backup)
    times_ns = (atime_ns, mtime_ns)
    if root is not None:
        root_resolved = Path(root).resolve()
        try:
            rel = Path(os.path.abspath(target)).relative_to(root_resolved)
        except ValueError:
            raise OSError(f'El destino está fuera del proyecto: {target}')
        parent_fd = _open_parent_chain_fd(root, rel)
    else:
        # Sin raíz no hay cadena que anclar: el padre del destino se
        # abre directamente (el llamador, `_rollback_applied`, siempre
        # pasa la raíz; este camino es el de las llamadas directas).
        parent_fd = os.open(target.parent, _OPEN_DIR_FLAGS)
    try:
        # (1.6.13, H-04) Defensa adicional: el destino existente no
        # puede ser un hardlink (más de un enlace) ni un archivo no
        # regular. Un enlace simbólico se sustituye A ÉL con el
        # renombrado de abajo, nunca se escribe a través de él, así
        # que no se rechaza; un hardlink sí se rechaza, porque el
        # nombre comparte inodo con otro archivo (posiblemente fuera
        # del proyecto) y no se restaura sobre un nombre compartido.
        try:
            existing = os.lstat(target.name, dir_fd=parent_fd)
        except FileNotFoundError:
            existing = None
        if existing is not None:
            if stat.S_ISLNK(existing.st_mode):
                pass
            elif not stat.S_ISREG(existing.st_mode):
                raise OSError(f'No es un archivo regular: {target}')
            elif existing.st_nlink != 1:
                raise OSError(
                    f'El destino tiene {existing.st_nlink} enlaces '
                    f'(hardlink): se cancela sin escribir fuera del proyecto.')
        # (1.6.13, H-04) Temporal + reemplazo atómico dentro del padre
        # anclado, en vez de truncar el destino in situ. El modo y los
        # tiempos del respaldo se fijan POR DESCRIPTOR sobre el
        # temporal, antes del renombrado (`_create_temp_anchored` con
        # `times_ns`); el renombrado no sigue enlaces en el componente
        # final y conserva modo y marcas del temporal.
        # (1.6.14, H-07) Ya NO se relee el destino tras el renombrado:
        # esa relectura actualizaba el atime del archivo restaurado
        # bajo strictatime y deshacía la preservación. El contenido ya
        # se verificó releyendo el temporal POR SU PROPIO DESCRIPTOR
        # dentro de `_create_temp_anchored` (antes de fijar los
        # tiempos); el renombrado dentro del padre anclado es atómico y
        # no puede cambiar el contenido, y el nombre del temporal es
        # aleatorio (no adivinable), así que la relectura posterior no
        # aportaba nada — el mismo criterio aprobado para quitar la
        # relectura del respaldo en el paso 1 de `apply_changes`.
        temp_name = _create_temp_anchored(parent_fd, data, mode, times_ns=times_ns)
        _rename_anchored(parent_fd, temp_name, target.name)
    finally:
        os.close(parent_fd)


# ------------------------------------------------- manifiesto y directorios
def _validate_manifest(snapshot, root, stamp, expected_files):
    """Verifica el manifiesto COMPLETO, no solo la lista de rutas.

    Comprueba: que sea un dict con exactamente las claves esperadas, que
    `root` y `when` sean cadenas iguales a las esperadas, que `files` sea
    una lista con la misma longitud y el mismo orden, y que cada entrada
    sea un dict con exactamente `path` (str no vacío) y `action` (str,
    'modified' o 'created') iguales a lo esperado, sin duplicados. Además,
    cada entrada 'modified' debe tener su respaldo presente como archivo
    regular (no enlace) dentro del snapshot. Lanza OSError ante cualquier
    discrepancia: un manifiesto incompleto o alterado cancela la operación
    antes de tocar el proyecto. La copia válida del snapshot solo se
    conserva (y se usa) si pasa esta validación."""
    manifest_path = Path(snapshot) / 'manifest.json'
    try:
        saved = json.loads(manifest_path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise OSError(f'El manifiesto del respaldo no se puede leer o no es JSON válido: {exc}')
    if not isinstance(saved, dict) or set(saved) != {'root', 'when', 'files'}:
        raise OSError('El manifiesto del respaldo está incompleto o alterado: claves inesperadas.')
    if not isinstance(saved.get('root'), str) or saved['root'] != str(root):
        raise OSError('El manifiesto del respaldo está alterado: la raíz no coincide.')
    if not isinstance(saved.get('when'), str) or saved['when'] != stamp:
        raise OSError('El manifiesto del respaldo está alterado: la fecha no coincide.')
    files = saved.get('files')
    if not isinstance(files, list) or len(files) != len(expected_files):
        raise OSError('El manifiesto del respaldo está incompleto: número de archivos distinto.')
    seen = set()
    for saved_entry, expected in zip(files, expected_files):
        if not isinstance(saved_entry, dict) or set(saved_entry) != {'path', 'action'}:
            raise OSError('El manifiesto del respaldo está incompleto o alterado: entrada con campos inesperados.')
        if not isinstance(saved_entry.get('path'), str) or not saved_entry['path']:
            raise OSError('El manifiesto del respaldo está alterado: ruta con tipo o valor inválido.')
        if saved_entry.get('action') not in ('modified', 'created'):
            raise OSError('El manifiesto del respaldo está alterado: acción inválida.')
        if saved_entry != expected:
            raise OSError(f"El manifiesto del respaldo está alterado: la entrada {expected.get('path')} no coincide.")
        if saved_entry['path'] in seen:
            raise OSError(f"El manifiesto del respaldo está alterado: ruta duplicada {saved_entry['path']}.")
        seen.add(saved_entry['path'])
        if saved_entry['action'] == 'modified':
            backup = Path(snapshot) / saved_entry['path']
            try:
                info = os.lstat(backup)
            except OSError:
                raise OSError(f"El manifiesto del respaldo está incompleto: falta el respaldo de {saved_entry['path']}.")
            if not stat.S_ISREG(info.st_mode):
                raise OSError(f"El respaldo de {saved_entry['path']} no es un archivo regular.")
    return saved


def _ensure_parent_dirs(target, root):
    """Crea los directorios padre que falten y devuelve los que creó.

    Solo se registran los que NO existían antes: en el rollback solo se
    eliminan esos, nunca directorios que ya estaban en el proyecto."""
    root = Path(root).resolve()
    parent = Path(target).parent
    missing = []
    probe = parent
    while probe != root:
        if probe.exists():
            break
        missing.append(probe)
        if probe.parent == probe:
            break
        probe = probe.parent
    if missing:
        parent.mkdir(parents=True, exist_ok=True)
    # De menos a más profundo (orden de creación).
    return list(reversed(missing))


def _cleanup_created_dirs(root, created_dirs):
    """Elimina los directorios creados por la operación, de más profundo a
    menos, solo si siguen vacíos y dentro de la raíz. `rmdir()` falla si el
    directorio no está vacío, así que un directorio con contenido del
    usuario (o con un archivo que el rollback no pudo borrar) se conserva."""
    root = Path(root).resolve()
    for directory in reversed(list(created_dirs or [])):
        try:
            directory = Path(directory).resolve()
            if directory == root:
                continue
            directory.relative_to(root)
            if directory.is_dir() and not directory.is_symlink():
                directory.rmdir()
        except (OSError, ValueError):
            continue


# --------------------------------------- verificación de directorios padre
# TOCTOU de escritura (1.6.7, A-04): `_safe_target()` resuelve la ruta y
# comprueba que esté dentro del proyecto UNA VEZ, al validar los cambios;
# después `apply_changes()` crea temporales en `target.parent` y hace
# `replace()` sin volver a mirar. Entre medias, un directorio padre puede
# convertirse en un enlace simbólico (POSIX) o en un junction / reparse
# point (Windows) que apunte fuera del proyecto, y la sustitución —o el
# temporal— terminaría escribiendo fuera. `os.replace` no sigue el enlace
# del ARCHIVO final (lo sustituye a él), así que el punto crítico es la
# cadena de PADRES, no el destino. Estas ayudas la re-verifican JUSTO
# ANTES de crear cada temporal y JUSTO ANTES de cada `replace()`: cada
# componente tiene que seguir siendo un directorio REAL dentro del
# proyecto. Si alguno cambió, se aborta con rollback y no se escribe nada.
# (1.6.8, hallazgo 9) La re-verificación por ruta se MANTIENE como defensa
# en profundidad, pero la escritura ya no depende solo de ella:
#   * POSIX: el padre se abre con `openat` componente a componente
#     (`_open_parent_chain_fd`, O_NOFOLLOW | O_DIRECTORY, sin seguir
#     enlaces) y el temporal se crea y se renombra RELATIVO a ese
#     descriptor ya abierto (`_create_temp_anchored` /
#     `_rename_anchored`, renameat). Aunque la ruta del padre se
#     sustituya después de abrirlo, el descriptor sigue apuntando al
#     directorio real y la escritura cae dentro del proyecto. La
#     ventana entre la última verificación por ruta y el `replace()`
#     queda cerrada en POSIX.
#   * Windows: no hay `openat`/`renameat`, así que la cadena se FIJA
#     manteniendo abiertos los identificadores de cada componente
#     (`_pin_parent_chain_win32`): se abren con CreateFileW +
#     FILE_FLAG_OPEN_REPARSE_POINT + FILE_FLAG_BACKUP_SEMANTICS y
#     compartición de SOLO lectura, y mientras están abiertos Windows no
#     permite renombrar ni borrar esos directorios (haría falta acceso
#     DELETE, que la compartición no concede). El temporal y el
#     `replace()` ocurren con la cadena fijada. El simulador
#     `_FakeWin32` no modela el bloqueo por compartición de Windows (lo
#     dice su docstring), así que el pin en sí solo está verificado por
#     código en Windows real; lo que sí prueban los tests es el cableado
#     (apertura, verificación, que los identificadores se mantienen
#     abiertos durante el `replace()` y que se cierran después) y que un
#     padre ya sustituido se rechaza al abrirlo.
# Riesgo residual, con honestidad: en POSIX la ventana de la cadena de
# padres está cerrada para `apply_changes()` y `restore_snapshot()`; en
# Windows descansa en la semántica de compartición documentada de
# CreateFileW, verificada por código + simulación, no en un Windows
# real. El rollback (`_rollback_applied`) conserva el comportamiento
# 1.6.7 —verifica la cadena por ruta y se niega a escribir a través de
# un padre cambiado, conservando el snapshot—; su restauración del
# componente final ya no tiene la ventana de Windows documentada hasta
# 1.6.10 (1.6.11, H-03; 1.6.12, H-03A/H-03B; 1.6.13, H-03A resto +
# H-04): `_restore_file_secure`
# abre anclado con CreateFileW + FILE_FLAG_OPEN_REPARSE_POINT, fija la
# cadena de padres Y la raíz con el pin de 1.6.8/1.6.12, verifica el
# objeto abierto (atributos + ruta final dentro de la raíz fijada)
# antes de escribir, ya NO trunca (1.6.13, H-04: temporal + reemplazo
# atómico) y fija los tiempos por
# identificador con SetFileTime (nada de `os.utime` por ruta), así que
# un padre sustituido antes de la apertura se detecta por la ruta
# final y uno sustituido después no puede redirigir el identificador
# ya abierto. En POSIX la restauración del componente final ya no
# trunca in situ desde 1.6.13 (H-04): temporal + reemplazo atómico
# dentro del padre anclado, con comprobación de enlaces (st_nlink ==
# 1) y modo y tiempos por descriptor sobre el temporal
# (`os.fchmod` + `os.utime(fd)`, desde 1.6.12). En Windows, desde
# 1.6.13 (H-03A resto + H-04): la ruta final del pin se compara con la
# raíz resuelta ANTES del pin, el destino se verifica (ni reparse point
# ni directorio, un solo enlace) y el contenido va a un temporal que se
# sustituye atómicamente —ya no hay truncado—, con los tiempos por
# identificador con SetFileTime sobre el archivo ya sustituido.
# Lo que queda sin cerrar en el rollback es la cadena de padres en
# POSIX (se verifica por ruta justo antes de restaurar, no se fija con
# descriptores como en `apply_changes()`), y en ambas plataformas el
# `unlink` del enlace tras comprobarlo: si el enlace se cambiara por un
# archivo regular en ese instante, se borraría ese archivo dentro del
# proyecto y el reintento lo recrearía con el contenido del respaldo.
# (1.6.15, H-08 resto) El borrado de los archivos CREADOS en el rollback
# ya no es `unlink()` por ruta: `_rollback_applied` reutiliza
# `_delete_snapshot_created`, que en Windows compara la identidad del
# objeto abierto con la del lstat previo y borra POR IDENTIFICADOR
# (`open_delete` + `delete_by_handle`: el objeto se fija antes de
# borrarlo, así que un intercambio del componente final entre el lstat
# y la apertura ya no puede borrar otro archivo) y en POSIX renombra el
# objeto a un nombre único aleatorio bajo el mismo `dir_fd`, verifica
# su identidad (st_dev, st_ino) y solo entonces lo borra por ese nombre
# único, con una segunda verificación justo antes del unlink (si la
# verificación falla, el objeto se devuelve a su sitio y se aborta en
# cerrado). Ventana residual POSIX: microsegundos entre la última
# verificación y el unlink del nombre único; en Windows, en volúmenes
# sin índices estables (FAT/exFAT, índice 0) la comparación de
# identidad es vacua y la ventana lstat→apertura persiste, acotada al
# proyecto por el pin de raíz y padres y la comprobación de ruta final.
# Otros sitios con el mismo patrón por ruta que 1.6.13 SÍ cierra (H-05):
# `_copy_file_secure` (modo y tiempos por descriptor, antes de cerrar)
# y `_write_temp_win32` (modo en la creación + `os.fchmod` por
# descriptor y relectura por descriptor; ya no hay `os.chmod` ni
# `read_bytes()` por ruta). Queda, verificado en 1.6.13 y dejado a
# conciencia: `_read_bytes_secure_win32` (re-resuelve la raíz en su
# comprobación, pero es solo lectura: no escribe fuera del proyecto).
def _verify_parent_chain_posix(root, parent_parts):
    """Cada componente de la cadena tiene que ser un directorio real
    (lstat: ni enlace simbólico ni archivo) dentro de `root`."""
    current = Path(root)
    for part in parent_parts:
        current = current / part
        try:
            info = os.lstat(current)
        except OSError as exc:
            raise OSError(
                f'No se puede verificar el directorio padre {current}: {exc}')
        if stat.S_ISLNK(info.st_mode):
            raise OSError(
                f'El directorio padre {current} es un enlace simbólico: '
                'se cancela sin escribir fuera del proyecto.')
        if not stat.S_ISDIR(info.st_mode):
            raise OSError(
                f'El directorio padre {current} ya no es un directorio: '
                'se cancela sin escribir fuera del proyecto.')


def _pin_project_root_win32(root, win32):
    """Fija el directorio RAÍZ del proyecto con un identificador abierto
    (1.6.12, H-03A raíz).

    `_pin_parent_chain_win32` (1.6.8) solo abría los componentes de
    `parent_parts`: si el destino estaba directamente en la raíz,
    `parent_parts` era () y no se fijaba NADA, así que la raíz podía
    sustituirse por un junction entre la resolución y la apertura y la
    restauración caía fuera del proyecto. Esta función abre la raíz
    misma con CreateFileW + FILE_FLAG_OPEN_REPARSE_POINT +
    FILE_FLAG_BACKUP_SEMANTICS (obligatorio para directorios) y
    compartición de SOLO lectura: mientras el identificador siga
    abierto, Windows no permite renombrar ni borrar ese directorio. Se
    rechaza si es un reparse point (junction o enlace) o si ya no es un
    directorio. Devuelve `(handle, final_path)`: el identificador (el
    llamador lo cierra con `_close_win32_handles`) y su ruta final,
    resuelta EN EL MOMENTO DEL PIN — esa ruta congelada es la que debe
    usarse para comprobar la pertenencia del destino, nunca una
    re-resolución de la raíz en cada llamada (ver
    `_check_final_path_within_root_resolved`).

    (1.6.14, H-03A identidad) Antes del pin se captura ADEMÁS la
    identidad de la raíz (volumen + índice, con una apertura propia que
    se cierra enseguida) y tras el pin se compara con la identidad del
    identificador fijado (`_check_pinned_root_identity_matches`): si el
    directorio se borró y recreó en la misma ruta entre la captura y el
    pin, la ruta final coincide pero la identidad no, y se rechaza. La
    comparación de cadenas del llamador se mantiene: cada una caza un
    ataque distinto."""
    # (1.6.14, H-03A identidad) Captura de la identidad ANTES del pin.
    # La apertura de captura NO comprueba reparse point ni directorio:
    # solo lee la identidad del objeto que hay en esa ruta en este
    # momento; el pin de abajo hace las comprobaciones y rechaza si es
    # un reparse point o ya no es un directorio.
    capture_handle = win32.open(str(root), open_reparse_point=True,
                                is_dir=True, share=_WIN32_FILE_SHARE_READ)
    try:
        expected_identity = _win32_identity_key(win32.get_file_info(capture_handle))
    finally:
        win32.close(capture_handle)
    handle = win32.open(str(root), open_reparse_point=True,
                        is_dir=True, share=_WIN32_FILE_SHARE_READ)
    try:
        info = win32.get_file_info(handle)
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError(
                f'La raíz del proyecto {root} es un reparse point '
                '(junction o enlace): se cancela sin escribir fuera del '
                'proyecto.')
        if not info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
            raise OSError(
                f'La raíz del proyecto {root} ya no es un directorio: '
                'se cancela sin escribir fuera del proyecto.')
        # (1.6.14, H-03A identidad) La identidad del identificador
        # fijado tiene que ser la capturada antes del pin.
        _check_pinned_root_identity_matches(_win32_identity_key(info),
                                            expected_identity)
        final_path = _strip_extended_path_prefix(win32.get_final_path(handle))
    except BaseException:
        win32.close(handle)
        raise
    return handle, final_path


def _pin_parent_chain_win32(root, parent_parts, win32, root_final=None):
    """Abre cada componente de la cadena de padres y lo mantiene ABIERTO.

    Es la misma verificación que `_verify_parent_chain_win32` (CreateFileW
    con FILE_FLAG_OPEN_REPARSE_POINT + FILE_FLAG_BACKUP_SEMANTICS, rechazo
    de reparse points, ruta final dentro del proyecto), pero los
    identificadores se devuelven abiertos en vez de cerrarse: mientras
    estén abiertos con compartición de solo lectura, Windows no permite
    renombrar ni borrar esos directorios (haría falta acceso DELETE, que
    la compartición no concede), así que la cadena queda FIJADA durante
    la escritura y el `replace()` posterior resuelve por directorios que
    ya no se pueden sustituir. El llamador cierra los identificadores
    (ver `_close_win32_handles`). Si algún componente falla, se cierran
    los ya abiertos y se lanza OSError sin escribir nada.
    (1.6.8, hallazgo 9: operaciones ancladas en Windows.)
    `root_final`, si se da, es la ruta final de la raíz YA fijada por
    `_pin_project_root_win32`: las comprobaciones de pertenencia usan
    esa ruta congelada (sin re-resolver la raíz en cada llamada), que
    es lo que hace útil la fijación (1.6.12, H-03A raíz). Sin él se
    mantiene el comportamiento anterior (resolver la raíz en cada
    comprobación). La raíz misma NO se abre aquí: la fija el llamador
    con `_pin_project_root_win32` y su identificador va aparte."""
    current = Path(root)
    handles = []
    try:
        for part in parent_parts:
            current = current / part
            handle = win32.open(str(current), open_reparse_point=True,
                                is_dir=True, share=_WIN32_FILE_SHARE_READ)
            handles.append(handle)
            info = win32.get_file_info(handle)
            if info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError(
                    f'El directorio padre {current} es un reparse point '
                    '(junction o enlace): se cancela sin escribir fuera '
                    'del proyecto.')
            if not info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
                raise OSError(
                    f'El directorio padre {current} ya no es un directorio: '
                    'se cancela sin escribir fuera del proyecto.')
            final_path = _strip_extended_path_prefix(win32.get_final_path(handle))
            if root_final is not None:
                _check_final_path_within_root_resolved(final_path, root_final)
            else:
                _check_final_path_within_root(final_path, root)
    except BaseException:
        for handle in handles:
            win32.close(handle)
        raise
    return handles


def _close_win32_handles(win32, handles):
    """Cierra los identificadores de `_pin_parent_chain_win32`, sin lanzar."""
    for handle in handles or []:
        try:
            win32.close(handle)
        except Exception:
            pass


def _verify_parent_chain_win32(root, parent_parts, win32):
    """Cada componente se abre con CreateFileW + FILE_FLAG_OPEN_REPARSE_
    POINT + FILE_FLAG_BACKUP_SEMANTICS (la misma técnica de la lectura
    segura de 1.6.6): si es un reparse point / junction se rechaza por
    sus atributos, y si es un directorio real su ruta final tiene que
    seguir dentro del proyecto. La apertura usa compartición de solo
    lectura, así que mientras se verifica nadie puede borrar ni
    sustituir ese directorio. (1.6.8) La apertura y la verificación las
    hace `_pin_parent_chain_win32`; aquí solo se cierran los
    identificadores al terminar, como antes."""
    _close_win32_handles(win32, _pin_parent_chain_win32(root, parent_parts, win32))


def _verify_parent_chain(root, rel, _win32=None):
    """Re-verifica la cadena completa de directorios padre de `rel`
    (ruta RELATIVA al proyecto, no la resuelta en la validación: si un
    padre cambió, la ruta resuelta de entonces ya no describe el estado
    actual). Un archivo en la raíz no tiene padres que verificar.
    `_win32` es un backend Win32 inyectable (solo para pruebas:
    `_FakeWin32`); si se pasa, se usa la rama Windows aunque la
    plataforma sea otra; en Windows real se usa `_RealWin32`."""
    parent_parts = Path(rel).parent.parts
    if not parent_parts:
        return
    root = Path(root).resolve()
    if _win32 is not None:
        _verify_parent_chain_win32(root, parent_parts, _win32)
    elif os.name == 'nt':
        _verify_parent_chain_win32(root, parent_parts, _RealWin32())
    else:
        _verify_parent_chain_posix(root, parent_parts)


# --------------------------- operaciones ancladas (1.6.8, hallazgo 9)
def _open_parent_chain_fd(root, rel, create_missing=False):
    """Abre el directorio padre de `rel` con `openat`, sin seguir enlaces.

    Camina componente a componente desde la raíz ya resuelta: cada
    componente se abre relativo al descriptor del anterior con
    O_NOFOLLOW | O_DIRECTORY, así que un enlace simbólico en cualquier
    punto de la cadena hace fallar la apertura (ELOOP) en vez de
    seguirlo. El descriptor devuelto apunta al directorio REAL aunque
    su ruta se sustituya después (renombrar el directorio no cambia a
    qué apunta un descriptor ya abierto). El llamador es dueño del
    descriptor y debe cerrarlo. Con `create_missing=True` los
    componentes que falten se crean con `mkdir` relativo al descriptor
    del padre (también anclado) y luego se abren.
    Lanza OSError si la cadena no se puede abrir o verificar."""
    root = Path(root).resolve()
    parent_parts = Path(rel).parent.parts
    current_path = root
    # (1.6.14, H-03A identidad, POSIX) La identidad de la raíz ANTES de
    # abrirla: si el directorio se borra y recrea en la misma ruta
    # entre este stat y la apertura, el fd apunta a otro directorio y
    # se rechaza. Es el análogo POSIX de la comparación de identidad
    # del pin Win32 (`_pin_project_root_win32`); un enlace en la raíz
    # ya lo rechaza la apertura con O_NOFOLLOW.
    expected_root_stat = os.stat(root)
    current_fd = os.open(root, _OPEN_DIR_FLAGS)
    try:
        info = os.fstat(current_fd)
        if not stat.S_ISDIR(info.st_mode):
            raise OSError(f'La raíz del proyecto {root} ya no es un directorio.')
        if (info.st_dev, info.st_ino) != (expected_root_stat.st_dev,
                                          expected_root_stat.st_ino):
            raise OSError(
                f'La raíz del proyecto {root} cambió entre la comprobación '
                'y la apertura: se cancela sin escribir fuera del proyecto.')
        for part in parent_parts:
            if part in ('', '.', '..'):
                raise OSError(f'Componente de ruta inválido en la cadena de padres: {part!r}')
            current_path = current_path / part
            try:
                info = os.lstat(part, dir_fd=current_fd)
            except FileNotFoundError:
                if not create_missing:
                    raise
                try:
                    os.mkdir(part, 0o777, dir_fd=current_fd)
                except FileExistsError:
                    pass
                info = os.lstat(part, dir_fd=current_fd)
            if stat.S_ISLNK(info.st_mode):
                raise OSError(
                    f'El directorio padre {current_path} es un enlace '
                    'simbólico: se cancela sin escribir fuera del proyecto.')
            if not stat.S_ISDIR(info.st_mode):
                raise OSError(
                    f'El directorio padre {current_path} ya no es un '
                    'directorio: se cancela sin escribir fuera del proyecto.')
            # La apertura con O_NOFOLLOW | O_DIRECTORY es la garantía:
            # si el componente se convirtió en enlace entre el lstat y
            # el open, la apertura falla (ELOOP o ENOTDIR) y se aborta.
            try:
                next_fd = os.open(part, _OPEN_DIR_FLAGS, dir_fd=current_fd)
            except OSError as exc:
                raise OSError(
                    f'No se puede verificar el directorio padre '
                    f'{current_path}: {exc}') from exc
            os.close(current_fd)
            current_fd = next_fd
            info = os.fstat(current_fd)
            if not stat.S_ISDIR(info.st_mode):
                raise OSError(
                    f'El directorio padre {current_path} ya no es un '
                    'directorio: se cancela sin escribir fuera del proyecto.')
        return current_fd
    except BaseException:
        try:
            os.close(current_fd)
        except OSError:
            pass
        raise


def _win32_file_index_from_stat(st):
    """Índice de archivo Win32 (alto, bajo) a partir de un `os.stat`.

    (1.6.17, H-11) `os.stat` en Windows real da `st_ino` como índice de
    archivo de GetFileInformationByHandle, pero `st_dev` es el número de
    unidad, NO el número de serie del volumen que `_win32_identity_key`
    devuelve como `volume_serial`: una clave completa construida desde
    `lstat` NO coincidiría con la del identificador en Windows real (en
    el simulador POSIX sí, porque ahí `st_dev` es el dispositivo). Por
    eso las comprobaciones que parten de un `lstat` previo comparan SOLO
    el índice de archivo (alto, bajo), que sí es el mismo en ambos
    backends, combinadas con la comprobación de tipo (reparse point).
    Las comprobaciones que parten de un identificador ya abierto usan la
    clave completa (`_win32_identity_key`), sin pasar por `lstat`."""
    return ((st.st_ino >> 32) & 0xFFFFFFFF, st.st_ino & 0xFFFFFFFF)


def _delete_win32_path_if_identity(win32, path, expected_identity, *,
                                   require_reparse=None):
    """Borra `path` POR IDENTIFICADOR y solo si sigue siendo el objeto
    esperado (1.6.17, H-11).

    Abre el nombre con `open_delete` (DELETE + OPEN_REPARSE_POINT, sin
    seguir enlaces), comprueba que la identidad del objeto abierto
    (`_win32_identity_key`) sea `expected_identity` y que su tipo
    coincida con `require_reparse` (True: tiene que ser reparse point;
    False: tiene que ser regular; None: no se comprueba el tipo) y solo
    entonces lo borra con `delete_by_handle` (el borrado cae sobre el
    objeto abierto, aunque la ruta cambie después). Devuelve True si lo
    borró y False en cualquier otro caso (no existe, identidad distinta,
    tipo distinto, o la API falló): el llamador NUNCA borra por ruta a
    ciegas como alternativa. No lanza nunca: la limpieza es best-effort
    y no debe enmascarar el error original; si no se pudo verificar, el
    residuo queda en disco y el llamador falla en cerrado sin borrar
    nada. En Windows real el identificador abierto con compartición de
    solo lectura impide además renombrar o borrar el objeto mientras
    siga abierto; en el simulador `delete_by_handle` re-verifica la
    ruta antes de borrar, así que un intercambio entre la apertura y el
    borrado también se detecta ahí."""
    if win32 is None or expected_identity is None:
        return False
    try:
        handle = win32.open_delete(str(path))
    except OSError:
        return False
    try:
        try:
            info = win32.get_file_info(handle)
        except OSError:
            return False
        if _win32_identity_key(info) != expected_identity:
            return False
        is_reparse = bool(info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT)
        if require_reparse is True and not is_reparse:
            return False
        if require_reparse is False and is_reparse:
            return False
        try:
            win32.delete_by_handle(handle)
        except OSError:
            return False
        return True
    finally:
        win32.close(handle)


def _delete_win32_link_if_file_index(win32, path, expected_index):
    """Como `_delete_win32_path_if_identity`, pero la identidad esperada
    viene de un `lstat` previo (1.6.17, H-11, puerta 2353).

    El llamador solo tiene el índice de archivo del `lstat`
    (`_win32_file_index_from_stat`): compara SOLO (alto, bajo) del
    objeto abierto con `open_delete` y exige ADEMÁS que siga siendo un
    reparse point. Un enlace sustituido por un archivo regular entre el
    `lstat` y la apertura se detecta por ambas comprobaciones y NO se
    borra; un enlace sustituido por OTRO enlace se borra (borrar un
    enlace nunca sigue su destino y el reintento recrea el destino en
    esa ruta). Devuelve True si lo borró y False en cualquier otro
    caso; no lanza nunca."""
    if win32 is None or expected_index is None:
        return False
    try:
        handle = win32.open_delete(str(path))
    except OSError:
        return False
    try:
        try:
            info = win32.get_file_info(handle)
        except OSError:
            return False
        if (info['file_index_high'], info['file_index_low']) != expected_index:
            return False
        if not (info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT):
            return False
        try:
            win32.delete_by_handle(handle)
        except OSError:
            return False
        return True
    finally:
        win32.close(handle)


def _unlink_anchored_if_identity(parent_fd, name, expected_identity):
    """Borra `name` dentro del directorio ya abierto `parent_fd` SOLO si
    sigue apuntando al objeto esperado (1.6.17, H-11).

    `expected_identity` es `(st_dev, st_ino)`, la identidad capturada
    del descriptor/nombre en el momento de crear el temporal. Se
    comprueba con `stat` anclado y SIN seguir enlaces que el nombre
    siga apuntando a ese objeto y que sea un archivo regular, y solo
    entonces se hace `unlink` anclado. Devuelve True si lo borró y
    False en cualquier otro caso; no lanza nunca. Ventana residual
    (honesta, igual que la documentada en 1.6.16 H-08 POSIX): entre
    este `stat` y el `unlink`, un atacante con escritura en el
    directorio que ADEMÁS adivine el nombre aleatorio (128 bits) y
    gane la carrera en esas dos llamadas adyacentes podría sustituir
    el temporal; el `unlink` nunca sigue enlaces, así que el daño no
    sale del directorio. Sin esta comprobación, cualquier sustituto en
    ese nombre se borraría siempre."""
    try:
        current = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except OSError:
        return False
    if (current.st_dev, current.st_ino) != expected_identity:
        return False
    if not stat.S_ISREG(current.st_mode):
        return False
    try:
        os.unlink(name, dir_fd=parent_fd)
    except OSError:
        return False
    return True


def _create_temp_anchored(parent_fd, data, mode, times_ns=None):
    """Crea un temporal único DENTRO del directorio ya abierto `parent_fd`
    (openat + O_CREAT | O_EXCL | O_NOFOLLOW), escribe `data` en él con
    fsync, le pone `mode` y verifica el contenido leyendo de vuelta por
    el propio descriptor. `times_ns`, si se da, fija (atime_ns,
    mtime_ns) POR DESCRIPTOR después de la verificación de contenido y
    antes de cerrar (1.6.13, H-05): así las marcas quedan puestas en el
    temporal antes del renombrado y ningún `os.utime` por ruta o por
    nombre toca el destino. Devuelve el NOMBRE del temporal (relativo al
    directorio anclado). Si algo falla, el temporal se borra por
    descriptor y se lanza la excepción."""
    for _ in range(10):
        name = '.mateo_tmp_' + secrets.token_hex(8) + '.tmp'
        try:
            # O_RDWR (no O_WRONLY): el contenido se verifica leyendo de
            # vuelta por este mismo descriptor.
            fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW,
                         0o666, dir_fd=parent_fd)
            break
        except FileExistsError:
            continue
    else:
        raise OSError('No se pudo crear un archivo temporal único.')
    try:
        written = 0
        view = memoryview(data)
        while written < len(data):
            written += os.write(fd, view[written:])
        os.fsync(fd)
        os.fchmod(fd, mode)
        os.lseek(fd, 0, os.SEEK_SET)
        chunks = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        if b''.join(chunks) != data:
            raise OSError('El archivo temporal no coincide con el contenido; se cancela.')
        if times_ns is not None:
            # Después de la relectura de verificación (que por relatime
            # podría actualizar el atime si atime <= mtime) y antes de
            # cerrar: las marcas del respaldo quedan intactas en el
            # archivo sustituido.
            os.utime(fd, ns=times_ns)
    except BaseException:
        # (1.6.17, H-11) El descriptor sigue abierto: su identidad
        # (`fstat`) es la del temporal creado por nosotros. Borrar el
        # nombre SOLO si sigue apuntando a ese mismo objeto (y es un
        # archivo regular): si otro archivo ocupa ya ese nombre
        # aleatorio, NO se borra. Si la identidad no se puede
        # verificar, no se borra nada y queda el residuo.
        try:
            _identidad_fd = os.fstat(fd)
            _identidad_temp = (_identidad_fd.st_dev, _identidad_fd.st_ino)
        except OSError:
            _identidad_temp = None
        if _identidad_temp is not None:
            try:
                _unlink_anchored_if_identity(
                    parent_fd, name, _identidad_temp)
            except OSError:
                pass
        raise
    finally:
        os.close(fd)
    return name


def _rename_anchored(parent_fd, temp_name, target_name):
    """Sustitución atómica anclada (renameat): renombra `temp_name` a
    `target_name` DENTRO del directorio ya abierto `parent_fd`. La
    sustitución no sigue enlaces en el componente final (lo sustituye
    a él) y no resuelve ninguna ruta, así que un padre sustituido tras
    abrir el descriptor no desvía la escritura fuera del proyecto."""
    os.rename(temp_name, target_name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)


def _read_via_dir_fd(parent_fd, name):
    """Lee un archivo por descriptor, relativo al directorio ya abierto
    `parent_fd`, sin seguir enlaces en el componente final. Devuelve los
    bytes. Se usa para verificar de vuelta una restauración anclada.

    (1.6.14, H-07) Sin uso actual: las restauraciones POSIX ya no
    releen el destino tras el renombrado (esa relectura pisaba el atime
    preservado bajo strictatime y el contenido ya se verificó por
    descriptor en el temporal). Se conserva como primitiva anclada de
    lectura, igual que `set_end_of_file` se conserva aunque la
    restauración ya no trunque."""
    fd = os.open(name, os.O_RDONLY | _O_NOFOLLOW, dir_fd=parent_fd)
    try:
        chunks = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        return b''.join(chunks)
    finally:
        os.close(fd)


def _write_temp_win32(parent, data, mode):
    """Crea un temporal único en `parent` (rama Windows) con el contenido
    `data`, le pone `mode` y verifica el contenido leyendo de vuelta.
    Devuelve el `Path` del temporal. Si algo falla, el temporal se borra
    y se lanza la excepción. En Windows no hay creación por descriptor,
    así que el temporal se crea por ruta DESPUÉS de verificar la cadena
    de padres (y, en `apply_changes`, con la cadena fijada por
    `_pin_parent_chain_win32`); el renombrado posterior es el que está
    anclado por el pin.

    (1.6.13, H-05) El modo ya NO se pone con `os.chmod` por ruta tras
    cerrar, ni el contenido se relee con `Path.read_bytes()` por ruta:
    el modo se fija EN LA CREACIÓN (`os.open` con `mode`, O_CREAT |
    O_EXCL | O_NOFOLLOW: sin seguir enlaces y sin pisar nada existente)
    y, donde existe `os.fchmod`, también por descriptor antes de
    cerrar (en Windows no hay `os.fchmod`: el modo de creación es lo
    que vale, y en Windows el modo solo distingue lectura/escritura);
    el contenido se verifica leyendo de vuelta POR EL PROPIO
    DESCRIPTOR antes de cerrarlo. Así, un intercambio del temporal por
    un enlace entre el cierre y el ajuste ya no puede cambiar modo ni
    metadatos de un archivo exterior. El temporal no lleva marcas de
    tiempo propias: las pone el llamador por identificador tras el
    reemplazo (SetFileTime)."""
    temp, _identidad = _write_temp_win32_con_identidad(parent, data, mode, None)
    return temp


def _write_temp_win32_con_identidad(parent, data, mode, win32):
    """Como `_write_temp_win32`, pero captura ADEMÁS la identidad del
    temporal por descriptor ANTES de cerrarlo y la devuelve junto con
    la ruta: `(temp, identidad)`.

    (1.6.16, H-09A) `win32.get_file_info_by_fd(fd)` consulta el objeto
    que el descriptor tiene abierto, sin resolver ninguna ruta (el
    mismo patrón que `_copy_file_secure_win32`, 1.6.15 H-08A): el
    llamador compara esa identidad con la del identificador reabierto
    tras el reemplazo y detecta un sustituto aunque sea un archivo
    regular de un solo enlace. Si `win32` es None no se captura nada y
    la identidad devuelta es None (es el camino que usa
    `_write_temp_win32`, envoltorio heredado sin llamadores de
    producción — `apply_changes` paso 3 usa esta variante directamente
    desde 1.6.17, H-11 —, que sigue devolviendo solo el `Path`). Si la
    captura falla, el temporal se borra y se lanza la excepción, como
    cualquier otro fallo de creación.

    (1.6.17, H-10) La limpieza de un temporal fallido es POR
    IDENTIFICADOR, nunca por ruta: antes, el `except` cerraba el
    descriptor y hacía `os.unlink(temp)` a ciegas — un sustituto en
    ese nombre entre el cierre y el unlink se borraba. Ahora, mismo
    modelo que `_cleanup_failed_copy_win32` (1.6.16, H-08A residual):
    si la identidad no se capturó, se reintenta por descriptor
    mientras sigue abierto; con identidad conocida se cierra el
    descriptor, se reabre con `open_delete` y se verifica EL OBJETO
    ABIERTO antes de borrar con `delete_by_handle`; sin identidad
    verificable se borra por el descriptor (`delete_by_fd`). Si nada
    de eso se puede, no se borra nada: el temporal queda como residuo
    inerte y el error original es el que se propaga (fail-closed).
    Sin backend Win32 (`win32 is None`) no hay primitiva por
    identificador: se cierra el descriptor y el temporal queda como
    residuo."""
    parent = Path(parent)
    for _ in range(10):
        name = '.mateo_tmp_' + secrets.token_hex(8) + '.tmp'
        temp = parent / name
        try:
            # O_RDWR (no O_WRONLY): el contenido se verifica leyendo de
            # vuelta por este mismo descriptor.
            fd = os.open(temp, os.O_RDWR | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW,
                         mode)
            break
        except FileExistsError:
            continue
    else:
        raise OSError('No se pudo crear un archivo temporal único.')
    # (1.6.17, H-10) Inicializada ANTES del `try`: si el fallo ocurre
    # antes de capturarla, el `except` sabe que no la tiene y sigue el
    # camino sin identidad (reintento por descriptor y, en última
    # instancia, `delete_by_fd`).
    created_identity = None
    try:
        view = memoryview(data)
        written = 0
        while written < len(data):
            written += os.write(fd, view[written:])
        os.fsync(fd)
        if hasattr(os, 'fchmod'):
            os.fchmod(fd, mode)
        os.lseek(fd, 0, os.SEEK_SET)
        chunks = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        if b''.join(chunks) != data:
            raise OSError('El archivo temporal no coincide con el contenido; se cancela.')
        # (1.6.16, H-09A) Identidad del objeto creado, capturada ANTES
        # de cerrar el descriptor. El temporal es regular y de un solo
        # enlace por construcción (O_CREAT|O_EXCL|O_NOFOLLOW sobre una
        # ruta que no existía); se comprueba de todos modos, por
        # defensa en profundidad.
        if win32 is None:
            created_identity = None
        else:
            created_info = win32.get_file_info_by_fd(fd)
            if created_info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError(
                    f'El temporal es un enlace (reparse point) y no se sigue: {temp}')
            if created_info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
                raise OSError(f'No es un archivo regular: {temp}')
            if created_info['number_of_links'] != 1:
                raise OSError(
                    f'El temporal tiene {created_info["number_of_links"]} enlaces '
                    f'(hardlink): se cancela sin escribir fuera del proyecto.')
            created_identity = _win32_identity_key(created_info)
    except BaseException:
        # (1.6.17, H-10) Limpieza POR IDENTIFICADOR, nunca por ruta
        # (ver docstring): con identidad conocida se reabre con
        # `open_delete`, se verifica el objeto abierto y solo si
        # coincide se borra con `delete_by_handle`; sin identidad se
        # reintenta capturarla por descriptor mientras `fd` sigue
        # abierto y, en última instancia, se borra por el descriptor
        # (`delete_by_fd`). Si nada de eso se puede, no se borra
        # nada: el temporal queda como residuo y el error original
        # es el que se propaga. Sin backend Win32 no hay primitiva
        # por identificador: se cierra el descriptor y el temporal
        # queda como residuo.
        if win32 is not None:
            if created_identity is None:
                try:
                    info = win32.get_file_info_by_fd(fd)
                    created_identity = _win32_identity_key(info)
                except OSError:
                    created_identity = None
            if created_identity is None:
                try:
                    win32.delete_by_fd(fd, str(temp))
                except OSError:
                    pass
                finally:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            else:
                try:
                    os.close(fd)
                except OSError:
                    pass
                try:
                    handle = win32.open_delete(
                        str(temp),
                        share=(_WIN32_FILE_SHARE_READ
                               | _WIN32_FILE_SHARE_DELETE))
                except OSError:
                    handle = None
                if handle is not None:
                    try:
                        info = win32.get_file_info(handle)
                        if (not (info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT)
                                and not (info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY)
                                and info['number_of_links'] == 1
                                and _win32_identity_key(info) == created_identity):
                            try:
                                win32.delete_by_handle(handle)
                            except OSError:
                                pass
                    except OSError:
                        pass
                    finally:
                        win32.close(handle)
        else:
            try:
                os.close(fd)
            except OSError:
                pass
        raise
    os.close(fd)
    return temp, created_identity


def _leer_dacl_respaldo_win32(backup, win32):
    """Lee la DACL del RESPALDO por identificador (1.6.16, H-09B).

    Abre el respaldo con `win32.open` (sin seguir enlaces) y lee SOLO
    su DACL (`get_security_info`, DACL_SECURITY_INFORMATION). El
    llamador libera el descriptor con `free_security_descriptor`
    cuando ya no lo necesita (después de aplicarlo al temporal o de
    fallar). Solo se transfiere la DACL: el propietario no se
    transfiere porque exige privilegios de restauración / toma de
    posesión que un proceso normal no tiene, y la SACL exige
    SeSecurityPrivilege (misma limitación documentada que en
    `_copy_file_secure_win32`, 1.6.15 H-08B). Si leerla falla, lanza
    OSError SIN crear nada: el llamador falla en cerrado antes de
    tocar el destino. El respaldo ya se verificó al leerlo
    (`_read_bytes_secure_con_meta`); aquí se vuelve a comprobar que el
    objeto abierto sea regular, por defensa en profundidad."""
    handle = win32.open(str(backup), open_reparse_point=True,
                        share=_WIN32_FILE_SHARE_READ)
    try:
        info = win32.get_file_info(handle)
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError(
                f'El respaldo es un enlace (reparse point) y no se sigue: {backup}')
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
            raise OSError(f'No es un archivo regular: {backup}')
        return win32.get_security_info(handle)
    finally:
        win32.close(handle)


def _preparar_temp_restauracion_win32(parent, data, mode, backup_sd, win32):
    """Crea el temporal de restauración con la DACL del respaldo
    (1.6.16, H-09A/H-09B) y devuelve `(temp, temp_identity)`.

    * El temporal se crea con `_write_temp_win32_con_identidad`, que
      captura su identidad por descriptor antes de cerrarlo.
    * La DACL del respaldo se aplica AL TEMPORAL por identificador
      (`set_security_info`) ANTES del reemplazo: el archivo restaurado
      lleva la DACL del respaldo, no la heredada de su padre. El
      temporal se reabre por ruta y se verifica que sea EL MISMO
      objeto (ni reparse point ni directorio, un solo enlace, MISMA
      identidad que el creado): si se intercambió entre la creación y
      esta apertura, se aborta SIN tocarlo (ni DACL, ni tiempos, ni
      borrado) — el temporal original ya no está en esa ruta y no se
      puede recuperar ni borrar por ruta sin arriesgar el sustituto,
      igual que en H-08A.
    * Si aplicar la DACL falla, el temporal (ya verificado como nuestro
      por identidad) se borra POR IDENTIFICADOR para no dejar una
      restauración parcialmente aceptada (con la DACL heredada en vez
      de la del respaldo). Si el borrado por identificador falla, NO
      se intenta por ruta (1.6.17, H-12): el temporal queda como
      residuo y la restauración falla en cerrado con el error original.
    * Si la reapertura del temporal falla, no se sabe qué hay en esa
      ruta y NO se borra nada por ruta: el temporal (nombre aleatorio,
      con el contenido del respaldo) queda como resto inerte y la
      restauración falla en cerrado.
    Solo se transfiere la DACL (propietario y SACL no, por privilegios)."""
    temp, temp_identity = _write_temp_win32_con_identidad(parent, data, mode, win32)
    try:
        # (1.6.18) Como en `_copy_file_secure_win32`: el identificador
        # se abre con GENERIC_WRITE | DELETE | WRITE_DAC y compartición
        # READ | DELETE, porque si `set_security_info` falla el temporal
        # se borra POR IDENTIFICADOR con este mismo identificador.
        handle = win32.open_existing(
            str(temp),
            share=_WIN32_FILE_SHARE_READ | _WIN32_FILE_SHARE_DELETE,
            access=(_WIN32_GENERIC_WRITE | _WIN32_DELETE
                    | _WIN32_WRITE_DAC))
    except OSError:
        # No se pudo abrir el temporal que acabamos de crear: no se
        # sabe qué hay en esa ruta; no se borra nada por ruta.
        raise
    try:
        info = win32.get_file_info(handle)
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError(
                f'El temporal es un enlace (reparse point) y no se sigue: {temp}')
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
            raise OSError(f'No es un archivo regular: {temp}')
        if info['number_of_links'] != 1:
            raise OSError(
                f'El temporal tiene {info["number_of_links"]} enlaces '
                f'(hardlink): se cancela sin escribir fuera del proyecto.')
        if _win32_identity_key(info) != temp_identity:
            raise OSError(
                'El temporal cambió entre la creación y la aplicación de la DACL: '
                'la identidad del archivo reabierto no coincide con la del '
                'temporal creado; se cancela sin tocar el archivo que hay '
                'ahora en esa ruta.')
        try:
            win32.set_security_info(handle, backup_sd)
        except OSError:
            # (1.6.17, H-12) El temporal YA está verificado como
            # nuestro: se borra POR IDENTIFICADOR para no dejar un
            # temporal parcial (sin la DACL del respaldo). Si el
            # borrado por identificador falla, NO se intenta por ruta:
            # la premisa de que "la ruta sigue siendo nuestro
            # temporal" depende de la compartición de solo lectura
            # del identificador en Windows real, pero el intercambio
            # sigue siendo posible en el modelo del simulador (y no
            # se puede verificar desde aquí), así que un `unlink`
            # por ruta podría borrar un sustituto. El temporal queda
            # como residuo inerte y la restauración falla en cerrado
            # con el error original.
            try:
                win32.delete_by_handle(handle)
            except OSError:
                pass
            raise
    finally:
        win32.close(handle)
    return temp, temp_identity


def _rollback_applied(snapshot, applied, created_dirs=None, root=None,
                      _win32=None):
    """Restaura los archivos ya aplicados y verifica el resultado.

    Los modificados se devuelven desde su respaldo y los creados se eliminan.
    Si algún archivo no queda como estaba, lanza RuntimeError y la carpeta
    de respaldo se conserva para restaurar a mano. Los directorios creados
    por la operación se eliminan al final si siguen vacíos.

    (1.6.7, A-04) Antes de restaurar o borrar cada archivo se re-verifica
    su cadena de directorios padre: si un padre se convirtió en enlace
    tras validar, restaurar escribiría FUERA del proyecto a través de él
    y borrar un creado borraría un archivo de fuera. En ese caso el
    archivo se deja como está, se registra el problema y el snapshot se
    conserva para restaurar a mano — el aborto no sirve de nada si el
    propio rollback escribe fuera.
    (1.6.11, H-03) La restauración en Windows ya no comprueba-y-abre por
    ruta: `_restore_file_secure` abre anclado con CreateFileW y verifica
    el objeto abierto (y fija la cadena de padres); el `_win32`
    inyectable se propaga hasta ahí.
    (1.6.15, H-08 resto) Los archivos CREADOS ya no se borran con
    `target.unlink()` por ruta: se reutiliza `_delete_snapshot_created`
    (padre anclado por descriptor en POSIX; borrado por identificador
    en Windows), así que un padre convertido en enlace entre la
    verificación y el borrado ya no puede borrar fuera del proyecto.
    La ventana lstat→unlink sobre el nombre final quedó CERRADA en
    1.6.15: en POSIX el objeto se renombra a un nombre único aleatorio
    (128 bits) bajo el mismo dir_fd, se verifica su identidad (st_dev,
    st_ino) y solo entonces se borra por ese nombre único, con una
    segunda verificación justo antes del unlink; si la verificación
    falla, el objeto se devuelve a su sitio y se aborta en cerrado.
    (1.6.16) El nombre temporal se reserva además atómicamente
    (O_CREAT|O_EXCL) y la última verificación es por descriptor
    (openat + fstat, justo antes del unlink). Ventana residual POSIX:
    microsegundos entre ese fstat por descriptor y el unlink del
    nombre único (un atacante con escritura en el directorio que
    además enumere el directorio a tiempo para descubrir el nombre
    aleatorio podría sustituir el temporal y conseguir que se borre
    OTRO archivo del mismo directorio; el unlink nunca sigue enlaces
    y el daño no sale del directorio) — en POSIX no se puede cerrar
    del todo sin borrar por descriptor y no se usa /proc/self/fd. En Windows la identidad del objeto abierto se
    compara con la del lstat previo (índice de archivo) y un
    intercambio entre ambos se aborta en cerrado; en volúmenes sin
    índices estables (FAT/exFAT, índice 0) la comparación es vacua y
    ahí la ventana lstat→apertura persiste, acotada al proyecto por el
    pin de raíz y padres y la comprobación de ruta final."""
    check_root = root if root is not None else _rollback_root(snapshot, applied)
    use_win32 = _win32 is not None or os.name == 'nt'
    win32 = _win32 if _win32 is not None else (_RealWin32() if os.name == 'nt' else None)
    problems = []
    for rel, target, existed in reversed(applied):
        try:
            _verify_parent_chain(check_root, rel, _win32=_win32)
            if existed:
                backup = snapshot / rel
                _restore_file_secure(backup, target, root=check_root,
                                     _win32=_win32)
            else:
                # Borrado anclado del creado (ver arriba): si el archivo
                # sigue existiendo después, se registra el problema y el
                # snapshot se conserva para restaurar a mano.
                _delete_snapshot_created(check_root, rel, target,
                                         use_win32, win32)
                if os.path.lexists(target):
                    problems.append(str(rel))
        except OSError as exc:
            problems.append(f'{rel}: {exc}')
    _cleanup_created_dirs(check_root, created_dirs)
    if problems:
        raise RuntimeError(
            'La reversión automática falló en: ' + ', '.join(problems) +
            f'. Restaura a mano desde la copia de seguridad en {snapshot}.')


def _rollback_root(snapshot, applied):
    """Raíz del proyecto para limpiar directorios en rollback.

    Se deduce del primer archivo aplicado: su ruta resuelta menos su ruta
    relativa. Si no hay archivos aplicados, se devuelve la carpeta padre
    del snapshot (nunca se usa: sin aplicados no hay directorios que
    limpiar de todos modos)."""
    if applied:
        rel, target, _existed = applied[0]
        target = Path(target)
        parts = Path(rel).parts
        root = target
        for _ in parts:
            root = root.parent
        return root
    return Path(snapshot).parent


def apply_changes(root, changes, _win32=None):
    """Aplica cambios al proyecto de forma transaccional. `_win32` es un
    backend Win32 inyectable (solo para pruebas: `_FakeWin32`); en
    Windows real se usa `_RealWin32` para verificar las cadenas de
    directorios padre antes de escribir (1.6.7, A-04)."""
    root = Path(root).resolve()
    # Validamos TODAS las rutas y contenidos antes de crear el snapshot o de
    # tocar el disco. Si el último cambio de la lista fuera inválido, antes se
    # habrían escrito ya los anteriores y quedaría una carpeta de respaldo
    # vacía como basura.
    #
    # Duplicados (1.6.5, problema B): dos entradas que resuelven al mismo
    # archivo — 'main.py' y './main.py', o 'main.py' y un alias que es un
    # enlace a él — se rechazan ANTES de construir el plan. La clave es el
    # destino resuelto (con normcase, para que en Windows 'Main.py' y
    # 'main.py' también cuenten como el mismo archivo). Sin esto, el
    # segundo cambio pisaría silenciosamente al primero y el manifiesto
    # guardaría dos entradas para un solo archivo.
    seen_targets = {}
    for item in changes:
        rel = Path(str(item.get('path', '')))
        target = _safe_target(root, rel)
        key = os.path.normcase(str(target))
        if key in seen_targets:
            raise ValueError(
                f'Ruta duplicada en los cambios: {rel} y {seen_targets[key]} '
                'apuntan al mismo archivo; se cancela sin tocar el proyecto.')
        seen_targets[key] = rel
    plan = []
    for item in changes:
        rel = Path(str(item.get('path', '')))
        target = _safe_target(root, rel)
        new = str(item.get('content', ''))
        if not new.strip():
            raise ValueError(f'El cambio para {rel} está vacío; se cancela para no dejar el archivo en blanco.')
        if len(new) > MAX_NEW_FILE_BYTES:
            raise ValueError(f'El contenido de {rel} es demasiado grande ({len(new)} caracteres).')
        existed = target.exists()
        # Lectura segura (TOCTOU): no seguir enlaces y verificar el
        # descriptor abierto, en vez de `read_text()` sobre la ruta.
        # (1.6.16, REG-01) Esta lectura restaura el atime del origen
        # al valor pre-lectura por descriptor (ver `_read_bytes_secure
        # _con_meta`): sin eso, leer para construir el plan movía el
        # atime bajo strictatime antes del respaldo. La doble lectura
        # (plan + respaldo) se mantiene a propósito: el respaldo
        # re-lee el contenido vigente justo antes de copiarlo, así que
        # el plan nunca respalda contenido obsoleto.
        old = _read_text_secure(target, root) if existed else ''
        if existed and old == new:
            continue  # nada que hacer: no tocamos el disco ni el respaldo
        plan.append((rel, target, new, existed))
    if not plan:
        return None, []

    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    snapshot = DATA / 'snapshots' / stamp
    # El nombre lleva segundos, así que dos aplicaciones dentro del mismo
    # segundo compartirían carpeta y la segunda pisaría el respaldo de la
    # primera. Buscamos un sufijo libre.
    suffix = 1
    while snapshot.exists():
        suffix += 1
        snapshot = DATA / 'snapshots' / f'{stamp}_{suffix}'
    snapshot.mkdir(parents=True, exist_ok=True)
    # Transacción: nada se aplica hasta que todo está preparado y respaldado.
    # Si algo falla a mitad, los archivos ya aplicados se revierten desde el
    # respaldo y la carpeta de respaldo se elimina (no se llegó a aplicar
    # nada que deshacer).
    temps = {}
    applied = []
    created_dirs = []
    # (1.6.8, hallazgo 9) Anclas de los directorios padre, abiertas en el
    # paso 3 y mantenidas hasta terminar el paso 4 (o hasta limpiar en el
    # `except`): en POSIX, un descriptor por directorio padre distinto
    # (`parent_fds`); en Windows, los identificadores fijados
    # (`win32_pins`). Sin ellas, la escritura dependería solo de volver a
    # comprobar rutas. `temps[target]` es `(parent_fd, nombre_temporal,
    # identidad)` en POSIX y `(None, Path_temporal, identidad)` en
    # Windows: la identidad es `(st_dev, st_ino)` del temporal creado en
    # POSIX y la clave Win32 (`_win32_identity_key`) en Windows, y la
    # limpieza del `except` solo borra el temporal si sigue siendo ese
    # objeto (1.6.17, H-11).
    parent_fds = {}
    win32_pins = {}
    win32_backend = _win32
    use_win32 = _win32 is not None or os.name == 'nt'

    def _close_anchors():
        for fd in parent_fds.values():
            try:
                os.close(fd)
            except OSError:
                pass
        parent_fds.clear()
        if win32_backend is not None:
            for handles in win32_pins.values():
                _close_win32_handles(win32_backend, handles)
            win32_pins.clear()

    try:
        # 1. Respaldar TODOS los archivos existentes y verificar cada copia
        # (copia segura: el origen se abre sin seguir enlaces).
        # (1.6.14, H-07) Ya NO se re-lee el respaldo para verificarlo:
        # esa lectura mutaba el atime del respaldo en disco (bajo
        # strictatime cualquier lectura lo actualiza) y el respaldo
        # perdería el atime original que el rollback debe restaurar.
        # `_copy_file_secure` ya verifica el contenido releyendo POR EL
        # PROPIO DESCRIPTOR antes de fijar modo y tiempos, así que la
        # relectura por ruta era redundante ADEMÁS de automutante.
        # (1.6.14, H-08) Se pasa el backend Win32 cuando lo hay: antes
        # el paso de respaldo llamaba a `_copy_file_secure` sin él y en
        # Windows real la copia rompía (`os.fchmod` no existe) para
        # cualquier archivo modificado. Si no hay backend inyectado y
        # la plataforma es Windows, `_copy_file_secure` resuelve
        # `_RealWin32` por su cuenta.
        for rel, target, new, existed in plan:
            if not existed:
                continue
            backup = snapshot / rel
            backup.parent.mkdir(parents=True, exist_ok=True)
            _copy_file_secure(target, backup, root, _win32=_win32)
        # 2. Guardar el manifiesto ANTES de aplicar ningún cambio y
        # verificarlo COMPLETO (todos los campos y sus tipos, no solo la
        # lista de rutas). Solo una copia válida del manifiesto + respaldos
        # verificados permite empezar a modificar archivos.
        manifest = [{'path': str(rel), 'action': 'modified' if existed else 'created'}
                    for rel, target, new, existed in plan]
        (snapshot / 'manifest.json').write_text(
            json.dumps({'root': str(root), 'when': stamp, 'files': manifest},
                       ensure_ascii=False, indent=2), encoding='utf-8')
        _validate_manifest(snapshot, root, stamp, manifest)
        if use_win32 and win32_backend is None:
            win32_backend = _RealWin32()
        # 3. Preparar todos los archivos temporales antes de aplicar nada:
        # si una escritura temporal falla, el proyecto sigue intacto.
        # Temporales ÚNICOS (1.6.5, problema A): antes el temporal era
        # predecible (`main.py.mateo_tmp`) y `write_text()` lo sobrescribía
        # si el usuario ya tenía un archivo con ese nombre. Ahora se crea
        # con nombre aleatorio + O_CREAT|O_EXCL, así que nunca pisa un
        # archivo existente, ni del usuario ni de otra operación. Se
        # conserva el modo del archivo original y se verifica el contenido
        # escrito.
        # (1.6.8, hallazgo 9) El temporal se crea ANCLADO al padre: en
        # POSIX relativo al descriptor ya abierto (`_create_temp_anchored`);
        # en Windows por ruta pero con la cadena fijada por el pin
        # (`_pin_parent_chain_win32`), que se mantiene abierto hasta el
        # paso 4. Un padre sustituido tras validar ya no desvía el
        # temporal fuera del proyecto.
        for rel, target, new, existed in plan:
            created_dirs.extend(_ensure_parent_dirs(target, root))
            # (1.6.7, A-04) La cadena de padres se re-verifica ANTES de
            # crear el temporal: si un padre se convirtió en enlace
            # tras validar, el temporal se crearía fuera del proyecto.
            _verify_parent_chain(root, rel, _win32=_win32)
            data = new.encode('utf-8')
            if use_win32:
                parent_key = str(target.parent)
                if parent_key not in win32_pins:
                    win32_pins[parent_key] = _pin_parent_chain_win32(
                        root, Path(rel).parent.parts, win32_backend)
                if existed:
                    try:
                        mode = stat.S_IMODE(os.stat(target).st_mode)
                    except OSError:
                        mode = 0o644
                else:
                    mode = 0o644
                # (1.6.17, H-11) La identidad del temporal se captura
                # por descriptor al crearlo (misma variante con
                # identidad que usa la restauración): la limpieza del
                # `except` solo lo borra si sigue siendo ese objeto.
                temp, temp_identity = _write_temp_win32_con_identidad(
                    target.parent, data, mode, win32_backend)
                temps[target] = (None, temp, temp_identity)
            else:
                parent_key = str(target.parent)
                parent_fd = parent_fds.get(parent_key)
                if parent_fd is None:
                    parent_fd = _open_parent_chain_fd(root, rel)
                    parent_fds[parent_key] = parent_fd
                if existed:
                    try:
                        mode = stat.S_IMODE(os.stat(target.name, dir_fd=parent_fd).st_mode)
                    except OSError:
                        mode = 0o644
                else:
                    mode = 0o644
                temp_name = _create_temp_anchored(parent_fd, data, mode)
                # (1.6.17, H-11) Identidad del temporal recién creado
                # (por nombre anclado, justo tras crearlo con O_EXCL):
                # la limpieza del `except` solo lo borra si el nombre
                # sigue apuntando a este objeto.
                try:
                    _temp_st = os.stat(temp_name, dir_fd=parent_fd,
                                       follow_symlinks=False)
                    temp_identity = (_temp_st.st_dev, _temp_st.st_ino)
                except OSError:
                    temp_identity = None
                temps[target] = (parent_fd, temp_name, temp_identity)
        # 4. Aplicar las sustituciones (escritura atómica por archivo: si
        # algo falla a mitad, el archivo original sigue intacto en lugar de
        # quedar truncado, y lo ya aplicado se revierte). El renombrado no
        # sigue enlaces: si el destino se hubiera convertido en un enlace,
        # lo sustituye a él en vez de escribir a través de él.
        # (1.6.7, A-04) JUSTO ANTES de cada sustitución se re-verifica la
        # cadena completa de directorios padre: si alguno se convirtió en
        # enlace o junction tras validar, se aborta con rollback y no se
        # escribe nada fuera del proyecto.
        # (1.6.8, hallazgo 9) La sustitución es ANCLADA: en POSIX es un
        # renameat relativo al descriptor del padre ya abierto
        # (`_rename_anchored`); en Windows es `Path.replace` con la
        # cadena fijada por el pin, que sigue abierto. La verificación
        # por ruta se mantiene como defensa en profundidad, pero la
        # escritura ya no depende solo de ella.
        for rel, target, new, existed in plan:
            _verify_parent_chain(root, rel, _win32=_win32)
            parent_fd, temp_name, _temp_identity = temps[target]
            if parent_fd is not None:
                _rename_anchored(parent_fd, temp_name, target.name)
            else:
                Path(temp_name).replace(target)
            applied.append((rel, target, existed))
    except Exception as exc:
        rollback_error = None
        if applied:
            try:
                _rollback_applied(snapshot, applied, created_dirs, root=root,
                                  _win32=_win32)
            except RuntimeError as rollback_exc:
                rollback_error = rollback_exc
        else:
            # Falló antes de aplicar nada (respaldo, manifiesto o
            # temporales): aun así pueden haberse creado directorios.
            _cleanup_created_dirs(root, created_dirs)
        for parent_fd, temp_name, temp_identity in temps.values():
            try:
                if parent_fd is not None:
                    # (1.6.17, H-11) Por descriptor y SOLO si el nombre
                    # sigue apuntando al temporal creado (misma
                    # identidad): un sustituto en ese nombre aleatorio
                    # sobrevive. Si la identidad no se pudo capturar,
                    # no se borra nada y queda el residuo.
                    if temp_identity is not None:
                        _unlink_anchored_if_identity(
                            parent_fd, temp_name, temp_identity)
                elif temp_identity is not None:
                    # Windows: misma limpieza condicionada a la
                    # identidad capturada al crear el temporal.
                    _delete_win32_path_if_identity(
                        win32_backend, temp_name, temp_identity,
                        require_reparse=False)
                # Sin identidad conocida no se puede verificar: no se
                # borra nada por ruta.
            except OSError:
                pass
        _close_anchors()
        if rollback_error is not None:
            # El rollback falló: se conserva el snapshot para restaurar a
            # mano (no se borra), como hacía la versión anterior.
            raise rollback_error from exc
        shutil.rmtree(snapshot, ignore_errors=True)
        raise
    _close_anchors()
    ProjectIndex.invalidate(root)
    return snapshot, [str(rel) for rel, target, new, existed in plan]


# ------------------------------------------------------------- deshacer
def list_snapshots(limit=15):
    """Lista las copias de seguridad creadas al aplicar cambios, de la más
    reciente a la más antigua. Antes se creaban respaldos pero no había forma
    de volver a ellos desde la aplicación."""
    root = DATA / 'snapshots'
    if not root.is_dir():
        return []
    out = []
    for folder in sorted([p for p in root.iterdir() if p.is_dir()], reverse=True)[:limit]:
        manifest = folder / 'manifest.json'
        info = {'id': folder.name, 'root': '', 'files': []}
        try:
            data = json.loads(manifest.read_text(encoding='utf-8'))
            info['root'] = data.get('root', '')
            info['files'] = [f.get('path', '') for f in data.get('files', [])]
        except Exception:
            info['files'] = [str(p.relative_to(folder)) for p in folder.rglob('*') if p.is_file() and p.name != 'manifest.json']
        out.append(info)
    return out


def _restore_snapshot_file(backup, root, rel, target, use_win32, win32):
    """Restaura `target` desde `backup` con operaciones ancladas.

    (1.6.8, hallazgo 9) La restauración pendiente de 1.6.7: antes
    `restore_snapshot()` escribía por ruta (`target.parent.mkdir` +
    `_restore_file_secure`), así que un directorio padre convertido en
    enlace entre la validación y la escritura desviaba la restauración
    fuera del proyecto. Ahora la escritura es temporal + sustitución
    atómica dentro del padre anclado: en POSIX el temporal se crea y se
    renombra relativo al descriptor ya abierto; en Windows el temporal
    se crea con la cadena fijada por el pin y se sustituye con
    `Path.replace` (que no sigue enlaces en el componente final). Se
    conservan modo y marcas de tiempo del respaldo y se verifica el
    contenido leyendo de vuelta.
    (1.6.14, H-06) El destino existente se comprueba contra hardlinks
    ANTES del reemplazo (y, en Windows, también DESPUÉS): un destino
    con más de un enlace se rechaza sin sustituirlo. En POSIX el
    renombrado no escribe a través de un hardlink y no hay operación
    de metadatos tras el reemplazo, así que esa comprobación es
    coherencia/defensa, no un agujero de escritura demostrable.
    (1.6.14, H-07) Las marcas del respaldo se capturan ANTES de leer y
    la verificación de contenido corre ANTES de fijar los tiempos.
    (1.6.16, H-09A/H-09B) Como `_restore_file_secure_win32`: la
    identidad del temporal se captura por descriptor antes de cerrarlo
    y se compara con la del identificador reabierto tras el reemplazo
    (un sustituto regular de un solo enlace ya no recibe tiempos), y
    la DACL del respaldo se lee por identificador antes de crear nada
    y se aplica al temporal antes del reemplazo (el restaurado lleva
    la DACL del respaldo, no la heredada). Solo se transfiere la DACL."""
    # (1.6.14, H-07) Modo con `os.stat` ANTES de leer (un stat no lee ni
    # toca el atime) y atime/mtime con la meta pre-lectura del lector
    # seguro: medirlos después de leer devolvería el atime de la
    # lectura interna.
    mode = stat.S_IMODE(os.stat(backup).st_mode)
    data, atime_ns, mtime_ns = _read_bytes_secure_con_meta(backup)
    if use_win32:
        root_resolved = Path(root).resolve()
        _verify_parent_chain(root, rel, _win32=win32)
        # (1.6.12, H-03A raíz) Fijar TAMBIÉN la raíz misma: con
        # `parent_parts` vacío (archivo directamente en la raíz) el pin
        # de padres no fijaba nada y la raíz podía sustituirse. La ruta
        # final congelada en el pin es la que se usa para comprobar la
        # pertenencia del destino restaurado.
        root_handle, root_final = _pin_project_root_win32(root, win32)
        handles = [root_handle]
        backup_sd = None
        try:
            # (1.6.13, H-03A resto) La ruta final del pin tiene que
            # coincidir con la raíz resuelta ANTES del pin (ver
            # `_check_pinned_root_matches_resolved`): un ancestro
            # sustituido entre la resolución y el pin fijaría un
            # directorio fuera del proyecto.
            _check_pinned_root_matches_resolved(root_final, root_resolved)
            handles.extend(_pin_parent_chain_win32(root, Path(rel).parent.parts, win32,
                                                   root_final=root_final))
            # (1.6.14, H-06) Comprobación PREVIA al reemplazo, si el
            # destino existe: un archivo regular con más de un
            # enlace (hardlink a un archivo de fuera) se rechaza
            # sin sustituirlo. Un enlace se sustituye A ÉL con el
            # reemplazo, así que no se rechaza; un directorio hace
            # fallar el `replace()` por sí solo. Es defensa en
            # profundidad (el `replace()` no escribe a través de
            # un hardlink); la comprobación que cierra el agujero
            # demostrado es la posterior al reemplazo, antes de
            # SetFileTime.
            _check_snapshot_target_links_win32(target, win32)
            # (1.6.16, H-09B) DACL del respaldo por identificador,
            # ANTES de crear el temporal: si leerla falla, no se crea
            # nada y no se sustituye nada. Se libera en el `finally`
            # exterior.
            backup_sd = _leer_dacl_respaldo_win32(backup, win32)
            temp, temp_identity = _preparar_temp_restauracion_win32(
                target.parent, data, mode, backup_sd, win32)
            try:
                temp.replace(target)
                # (1.6.14, H-07) Verificar el contenido PRIMERO: la
                # relectura actualiza el atime bajo strictatime, y los
                # tiempos del respaldo se fijan DESPUÉS de ella.
                if _read_bytes_secure(target, root, _win32=win32) != data:
                    raise OSError(f'La restauración de {target} no coincide con el respaldo.')
                # (1.6.12, H-03B) Marcas de tiempo POR IDENTIFICADOR, no
                # con `os.utime(target)` por ruta: entre el `replace()`
                # y el ajuste, el destino podía intercambiarse por un
                # enlace y el utime cambiaría los metadatos del archivo
                # exterior. Se abre el destino ya sustituido con
                # OPEN_EXISTING + OPEN_REPARSE_POINT, se verifica el
                # objeto abierto (ni reparse point ni directorio, UN
                # SOLO ENLACE —1.6.14, H-06—, ruta final dentro de la
                # raíz fijada) y se fijan los tiempos con SetFileTime
                # antes de cerrar.
                handle = win32.open_existing(str(target),
                                             share=_WIN32_FILE_SHARE_READ)
                try:
                    restored_info = win32.get_file_info(handle)
                    if restored_info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
                        raise OSError(
                            f'El destino es un enlace (reparse point) y no se sigue: {target}')
                    if restored_info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
                        raise OSError(f'No es un archivo regular: {target}')
                    if restored_info['number_of_links'] != 1:
                        # (1.6.14, H-06) Un hardlink intercambiado
                        # entre el `replace()` y esta apertura se
                        # detecta aquí, ANTES de SetFileTime: sin esta
                        # comprobación las marcas del respaldo se
                        # habrían fijado sobre el archivo exterior
                        # compartido (demostrado en vivo en la
                        # re-auditoría de 1.6.13).
                        raise OSError(
                            f'El destino tiene {restored_info["number_of_links"]} enlaces '
                            f'(hardlink): se cancela sin escribir fuera del proyecto.')
                    final_path = _strip_extended_path_prefix(win32.get_final_path(handle))
                    _check_final_path_within_root_resolved(final_path, root_final)
                    # (1.6.16, H-09A) La identidad del objeto reabierto
                    # tiene que ser LA MISMA que la del temporal
                    # sustituido: un sustituto regular de un solo enlace
                    # pasa las comprobaciones de arriba, pero no esta.
                    # Si difiere, NO se toca el objeto reabierto: ni
                    # tiempos, ni DACL, ni borrado.
                    if _win32_identity_key(restored_info) != temp_identity:
                        raise OSError(
                            'El destino cambió entre la sustitución y la reapertura: '
                            'la identidad del archivo reabierto no coincide con la '
                            'del temporal sustituido; se cancela sin tocar el archivo '
                            'que hay ahora en esa ruta.')
                    win32.set_file_time(handle, atime_ns, mtime_ns)
                finally:
                    win32.close(handle)
            finally:
                # (1.6.17, H-11) Igual que en `_restore_file_secure_
                # win32`: la limpieza del temporal es condicionada a
                # su identidad (ver comentario allí). Tras un
                # `replace()` exitoso el nombre ya no existe; si el
                # reemplazo falló, solo se borra si sigue siendo el
                # temporal original; un sustituto en ese nombre
                # sobrevive y un fallo de verificación deja el residuo.
                try:
                    _delete_win32_path_if_identity(
                        win32, temp, temp_identity, require_reparse=False)
                except OSError:
                    pass
        finally:
            # El descriptor de seguridad se libera siempre, se haya
            # aplicado o no (también si la restauración falló antes de
            # preparar el temporal).
            if backup_sd is not None:
                win32.free_security_descriptor(backup_sd)
            _close_win32_handles(win32, handles)
        return
    parent_fd = _open_parent_chain_fd(root, rel, create_missing=True)
    try:
        # (1.6.14, H-06) Defensa adicional: el destino existente no
        # puede ser un hardlink (más de un enlace) ni un archivo no
        # regular. Un enlace simbólico se sustituye A ÉL con el
        # renombrado de abajo, nunca se escribe a través de él, así
        # que no se rechaza. Matiz documentado: en POSIX el renombrado
        # no escribe a través de un hardlink y no hay operación de
        # metadatos tras el reemplazo, así que esto es coherencia con
        # `_restore_file_secure` y defensa en profundidad, no un
        # agujero de escritura demostrable.
        try:
            existing = os.lstat(target.name, dir_fd=parent_fd)
        except FileNotFoundError:
            existing = None
        if existing is not None:
            if stat.S_ISLNK(existing.st_mode):
                pass
            elif not stat.S_ISREG(existing.st_mode):
                raise OSError(f'No es un archivo regular: {target}')
            elif existing.st_nlink != 1:
                raise OSError(
                    f'El destino tiene {existing.st_nlink} enlaces '
                    f'(hardlink): se cancela sin escribir fuera del proyecto.')
        # (1.6.13, H-05) Los tiempos del respaldo se fijan POR
        # DESCRIPTOR sobre el temporal, antes del renombrado: ya no hay
        # `os.utime` por nombre tras el reemplazo.
        # (1.6.14, H-07) Ya NO se relee el destino tras el renombrado:
        # esa relectura actualizaba el atime del archivo restaurado
        # bajo strictatime y deshacía la preservación. El contenido ya
        # se verificó releyendo el temporal POR SU PROPIO DESCRIPTOR
        # dentro de `_create_temp_anchored` (antes de fijar los
        # tiempos); el renombrado dentro del padre anclado es atómico y
        # no puede cambiar el contenido (mismo criterio que en
        # `_restore_file_secure`, rama POSIX).
        temp_name = _create_temp_anchored(
            parent_fd, data, mode,
            times_ns=(atime_ns, mtime_ns))
        _rename_anchored(parent_fd, temp_name, target.name)
    finally:
        os.close(parent_fd)


def _check_snapshot_target_links_win32(target, win32):
    """Comprobación PREVIA al reemplazo en `_restore_snapshot_file`
    (rama Win32, 1.6.14 H-06): si el destino existe y es un archivo
    regular con más de un enlace (hardlink a un archivo de fuera), se
    rechaza sin sustituirlo. Si no existe, es un enlace (el `replace()`
    lo sustituye a él) o es un directorio (el `replace()` falla solo),
    no hay nada que comprobar y se vuelve sin hacer nada. Es defensa
    en profundidad — el `replace()` no escribe a través de un hardlink
    —; la comprobación que cierra el agujero demostrado es la posterior
    al reemplazo, antes de SetFileTime."""
    try:
        handle = win32.open_existing(str(target), share=_WIN32_FILE_SHARE_READ)
    except OSError as exc:
        if getattr(exc, 'errno', None) == errno.ENOENT:
            return
        if getattr(exc, 'errno', None) == errno.ELOOP or os.path.islink(target):
            return
        raise
    try:
        info = win32.get_file_info(handle)
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_REPARSE_POINT:
            return
        if info['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
            return
        if info['number_of_links'] != 1:
            raise OSError(
                f'El destino tiene {info["number_of_links"]} enlaces '
                f'(hardlink): se cancela sin escribir fuera del proyecto.')
    finally:
        win32.close(handle)


def _delete_snapshot_created(root, rel, target, use_win32, win32):
    """Borra un archivo que el cambio había creado, con operaciones
    ancladas. Devuelve True si lo borró y False si ya no estaba (o si su
    directorio padre ya no existe). Un padre convertido en enlace hace
    fallar la operación sin borrar nada fuera del proyecto.

    (1.6.15, H-08 resto) Windows: el lstat previo ya no es solo una
    comprobación de tipo — su identidad (st_ino, que en Windows es el
    índice de archivo Win32) se compara con la del identificador
    abierto; si no coinciden, se aborta en cerrado (OSError) sin
    borrar nada. Un intercambio del componente final entre el lstat y
    la apertura ya no borra el sustituto. POSIX: el borrado ya no es
    unlink por nombre tras el lstat — el objeto se renombra a un nombre
    único aleatorio bajo el mismo dir_fd, se verifica su identidad
    (st_dev, st_ino) y solo entonces se borra por ese nombre único;
    si la verificación falla, el objeto se devuelve a su sitio y se
    aborta en cerrado.

    (1.6.16, H-08 POSIX residual) La reserva del nombre temporal ya
    no es solo comprobar con `lstat` que esté libre (entre esa
    comprobación y el renombrado un atacante podía ocupar el nombre y
    el renombrado sustituía —y borraba— su archivo): el nombre se
    RESERVA atómicamente creando un marcador con `O_CREAT | O_EXCL`
    bajo el mismo `dir_fd` (si ya existe, se prueba otro candidato;
    si el marcador deja de ser el nuestro al limpiar, no se toca), y
    la segunda verificación ya no es un `lstat` por ruta sino por
    DESCRIPTOR (`openat` + `fstat` con `O_NOFOLLOW`, justo antes del
    unlink). Ventana residual POSIX (honesta, no cerrable del todo sin
    borrar por descriptor — en POSIX no existe `unlink` por fd y NO se
    usa `/proc/self/fd`): entre ese `fstat` por descriptor y el
    `unlink` del nombre único, un atacante con escritura en el
    directorio que ADEMÁS enumere el directorio a tiempo para
    descubrir el nombre aleatorio (128 bits) y gane la carrera en
    esas dos llamadas adyacentes podría sustituir el temporal y
    conseguir que se borre OTRO archivo del mismo directorio; queda
    también la ventana mínima entre la creación del marcador y el
    renombrado (el renombrado sustituye lo que haya en el nombre).
    El unlink nunca sigue enlaces y el daño no sale del directorio.
    Ventana residual Windows: en volúmenes sin índices estables (FAT/exFAT) el
    índice es 0 y la comparación es vacua — ahí la ventana
    lstat→apertura persiste, acotada al proyecto por el pin de raíz y
    padres y la comprobación de ruta final del identificador. En NTFS
    (el caso real del proyecto) la ventana está cerrada."""
    if not os.path.lexists(target.parent):
        return False
    if use_win32:
        root_resolved = Path(root).resolve()
        _verify_parent_chain(root, rel, _win32=win32)
        # (1.6.14, residual) Fijar TAMBIÉN la raíz misma, como en la
        # restauración: con `parent_parts` vacío el pin de padres no
        # fijaba nada y la raíz podía sustituirse antes del borrado.
        root_handle, root_final = _pin_project_root_win32(root, win32)
        handles = [root_handle]
        try:
            _check_pinned_root_matches_resolved(root_final, root_resolved)
            handles.extend(_pin_parent_chain_win32(root, Path(rel).parent.parts, win32,
                                                   root_final=root_final))
            try:
                info = os.lstat(target)
            except FileNotFoundError:
                return False
            if not (stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)):
                return False
            try:
                handle = win32.open_delete(
                    str(target),
                    share=(_WIN32_FILE_SHARE_READ
                           | _WIN32_FILE_SHARE_DELETE))
            except OSError as exc:
                if getattr(exc, 'errno', None) == errno.ENOENT:
                    return False
                raise
            try:
                opened = win32.get_file_info(handle)
                if opened['attributes'] & _WIN32_FILE_ATTRIBUTE_DIRECTORY:
                    return False
                # (1.6.15, H-08 resto) La identidad del objeto ABIERTO
                # tiene que ser la del objeto comprobado por el lstat
                # previo: un intercambio del componente final entre el
                # lstat y la apertura abría el SUSTITUTO y `delete_by_
                # handle` lo borraba (el original, renombrado por el
                # atacante, sobrevivía). En Windows `os.lstat().st_ino`
                # es el índice de archivo Win32 ((nFileIndexHigh << 32)
                # | nFileIndexLow, el mismo que devuelve
                # GetFileInformationByHandle), y el índice es único
                # dentro del volumen mientras el archivo existe, así
                # que basta compararlo: el sustituto tiene que estar
                # en la misma ruta y por tanto en el mismo volumen
                # (st_dev no es comparable: en Windows es el número de
                # unidad, no el número de serie del volumen). Si alguno
                # de los dos índices es 0 (volumen sin índices
                # estables, FAT/exFAT) la comparación es vacua y NO se
                # aborta: en ese caso queda la ventana documentada en
                # la docstring. La reutilización del índice solo ocurre
                # tras borrar el archivo, y el original sigue
                # existiendo (renombrado), así que su índice no se puede
                # reutilizar para el sustituto.
                opened_index = ((opened['file_index_high'] << 32)
                                | opened['file_index_low'])
                if (info.st_ino and opened_index
                        and opened_index != info.st_ino):
                    raise OSError(
                        'El archivo cambió entre la comprobación y la '
                        'apertura: se cancela sin borrar fuera del '
                        'proyecto.')
                final_path = _strip_extended_path_prefix(win32.get_final_path(handle))
                _check_final_path_within_root_resolved(final_path, root_final)
                win32.delete_by_handle(handle)
            finally:
                win32.close(handle)
            return True
        finally:
            _close_win32_handles(win32, handles)
    try:
        parent_fd = _open_parent_chain_fd(root, rel)
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            return False
        raise
    try:
        try:
            info = os.lstat(target.name, dir_fd=parent_fd)
        except FileNotFoundError:
            return False
        if not (stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)):
            return False
        # (1.6.15, H-08 resto) Cerrar la ventana lstat→unlink: el
        # objeto se renombra a un nombre único aleatorio (128 bits, el
        # mismo patrón de `secrets.token_hex` que `_write_temp_win32`)
        # bajo el mismo `dir_fd`, se verifica que el objeto renombrado
        # sigue siendo el comprobado (st_dev, st_ino) y solo entonces
        # se borra POR ESE NOMBRE ÚNICO. Un intercambio del componente
        # final entre el lstat y el renombrado mueve el SUSTITUTO al
        # nombre único: la verificación lo caza, el sustituto se
        # devuelve a su sitio y se aborta en cerrado sin borrar nada.
        # Tras el renombrado el objeto solo es alcanzable por un nombre
        # que el atacante no puede adivinar (tendría que enumerar el
        # directorio a tiempo); la segunda verificación justo antes del
        # unlink es defensa en profundidad contra ese caso.
        # (1.6.16, H-08 POSIX residual) Dos endurecimientos: el nombre
        # temporal se RESERVA atómicamente con `O_CREAT | O_EXCL`
        # (crear un marcador vacío bajo el mismo `dir_fd`) en vez de
        # solo comprobar con `lstat` que esté libre — con `lstat` un
        # atacante podía ocupar el nombre entre la comprobación y el
        # renombrado, y el renombrado sustituía (y borraba) su archivo
        # antes de que ninguna verificación lo viera; con `O_EXCL` el
        # nombre ocupado hace fallar la reserva y se prueba otro
        # candidato —, y la segunda verificación es POR DESCRIPTOR
        # (`os.open` con `O_NOFOLLOW` bajo `dir_fd` + `os.fstat`,
        # inmediatamente antes del unlink) en vez de un segundo `lstat`
        # por ruta: el descriptor fija el objeto verificado y el
        # `fstat` no puede observar otro objeto por un cambio de nombre.
        tmp_name = None
        placeholder_fd = None
        placeholder_identity = None
        for _ in range(5):
            candidate = '.mateo-rollback-' + secrets.token_hex(16)
            try:
                placeholder_fd = os.open(
                    candidate,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW,
                    0o600, dir_fd=parent_fd)
            except FileExistsError:
                continue
            tmp_name = candidate
            placeholder_identity = (os.fstat(placeholder_fd).st_dev,
                                    os.fstat(placeholder_fd).st_ino)
            break
        if tmp_name is None:
            raise OSError(
                'No se pudo reservar un nombre temporal único para el borrado.')

        def _cerrar_reserva():
            """Cierra el descriptor del marcador de reserva sin borrar
            nada (el renombrado ya lo sustituyó y desvinculó)."""
            nonlocal placeholder_fd
            if placeholder_fd is not None:
                try:
                    os.close(placeholder_fd)
                except OSError:
                    pass
                placeholder_fd = None

        def _limpiar_reserva():
            """El renombrado no llegó a hacerse: quita el marcador de
            reserva si sigue siendo el nuestro (misma identidad que al
            crearlo); si otro objeto ocupa ya ese nombre, se deja en su
            sitio antes que borrarlo."""
            nonlocal placeholder_fd
            if placeholder_fd is None:
                return
            fd, placeholder_fd = placeholder_fd, None
            try:
                current = os.lstat(tmp_name, dir_fd=parent_fd)
                if ((current.st_dev, current.st_ino)
                        != placeholder_identity):
                    return
                os.unlink(tmp_name, dir_fd=parent_fd)
            except OSError:
                pass
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass

        def _abort_sin_borrar():
            """El objeto renombrado no es el comprobado: devolverlo a su
            sitio si el nombre sigue libre y abortar en cerrado sin
            borrar nada. Si el nombre ya está ocupado (el atacante lo
            recreó), el temporal se deja en su sitio antes que
            sobrescribir lo que haya ahí."""
            try:
                os.lstat(target.name, dir_fd=parent_fd)
            except FileNotFoundError:
                try:
                    os.rename(tmp_name, target.name,
                              src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
                except OSError:
                    pass
            raise OSError(
                'El archivo cambió entre la comprobación y el borrado: '
                'se cancela sin borrar fuera del proyecto.')

        try:
            os.rename(target.name, tmp_name,
                      src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        except FileNotFoundError:
            _limpiar_reserva()
            return False
        except OSError:
            _limpiar_reserva()
            raise
        _cerrar_reserva()
        try:
            moved = os.lstat(tmp_name, dir_fd=parent_fd)
        except FileNotFoundError:
            return False
        if (moved.st_dev, moved.st_ino) != (info.st_dev, info.st_ino):
            _abort_sin_borrar()
        try:
            moved_again = os.lstat(tmp_name, dir_fd=parent_fd)
        except FileNotFoundError:
            return False
        if (moved_again.st_dev, moved_again.st_ino) != (info.st_dev, info.st_ino):
            _abort_sin_borrar()
        # (1.6.16) Segunda verificación POR DESCRIPTOR, justo antes del
        # unlink: el descriptor fija el objeto y `fstat` da SU
        # identidad, no la de lo que la ruta apunte ahora. Un enlace en
        # el nombre hace fallar la apertura (O_NOFOLLOW → ELOOP) y se
        # reintenta con O_PATH, que abre EL PROPIO ENLACE para `fstat`
        # sin seguirlo (los enlaces son objetivos legítimos de borrado
        # aquí: se borran como enlaces y su destino queda intacto); sin
        # O_PATH (macOS) se aborta en cerrado antes que borrar por
        # ruta. Si el objeto ya no está, False.
        try:
            verify_fd = os.open(tmp_name,
                                os.O_RDONLY | _O_NOFOLLOW,
                                dir_fd=parent_fd)
        except FileNotFoundError:
            return False
        except OSError as exc:
            if exc.errno != errno.ELOOP or not hasattr(os, 'O_PATH'):
                _abort_sin_borrar()
            try:
                verify_fd = os.open(tmp_name,
                                    os.O_PATH | _O_NOFOLLOW,
                                    dir_fd=parent_fd)
            except OSError:
                _abort_sin_borrar()
        try:
            verify_info = os.fstat(verify_fd)
            if not (stat.S_ISREG(verify_info.st_mode)
                    or stat.S_ISLNK(verify_info.st_mode)):
                _abort_sin_borrar()
            if ((verify_info.st_dev, verify_info.st_ino)
                    != (info.st_dev, info.st_ino)):
                _abort_sin_borrar()
            os.unlink(tmp_name, dir_fd=parent_fd)
        finally:
            try:
                os.close(verify_fd)
            except OSError:
                pass
        return True
    finally:
        os.close(parent_fd)


def restore_snapshot(snapshot_id, _win32=None):
    """Devuelve los archivos de un snapshot a su contenido anterior.

    Los archivos que el cambio había MODIFICADO se restauran desde el respaldo,
    y los que había CREADO se eliminan: sin esto, deshacer la creación de una
    aplicación dejaría todos sus archivos en su sitio. El manifiesto distingue
    ambos casos (`action: 'modified' | 'created'`); los snapshots antiguos sin
    manifiesto legible siguen el camino de antes (solo restaurar).
    `_win32` es un backend Win32 inyectable (solo para pruebas:
    `_FakeWin32`); en Windows real se usa `_RealWin32`.
    (1.6.8, hallazgo 9) La restauración usa operaciones ancladas
    (`_restore_snapshot_file` / `_delete_snapshot_created`): la ventana
    TOCTOU que quedó documentada como pendiente en 1.6.7 está cerrada
    en POSIX (openat/renameat) y fijada por pin en Windows; el riesgo
    residual que queda es el documentado en la cabecera de la cadena de
    padres."""
    folder = DATA / 'snapshots' / Path(str(snapshot_id)).name
    if not folder.is_dir():
        raise ValueError('Esa copia de seguridad no existe.')
    manifest = folder / 'manifest.json'
    try:
        data = json.loads(manifest.read_text(encoding='utf-8'))
        root = Path(data.get('root', '')).resolve()
    except Exception:
        raise ValueError('La copia no tiene un manifiesto legible; restáurala a mano desde la carpeta de respaldos.')
    if not root.is_dir():
        raise ValueError(f'La carpeta del proyecto ya no existe: {root}')
    if not isinstance(data.get('files', []), list):
        raise ValueError('La copia no tiene un manifiesto legible; restáurala a mano desde la carpeta de respaldos.')
    use_win32 = _win32 is not None or os.name == 'nt'
    win32 = _win32 if _win32 is not None else (_RealWin32() if os.name == 'nt' else None)
    restored = []
    for source in folder.rglob('*'):
        # El respaldo es de confianza, pero un enlace dentro del snapshot
        # no debe seguirse al restaurar: solo archivos regulares.
        if source.name == 'manifest.json':
            continue
        try:
            if not stat.S_ISREG(os.lstat(source).st_mode):
                continue
        except OSError:
            continue
        rel = source.relative_to(folder)
        target = _safe_target(root, rel)
        _restore_snapshot_file(source, root, rel, target, use_win32, win32)
        restored.append(str(rel))
    # Archivos que no existían antes del cambio: deshacer es borrarlos.
    for entry in data.get('files', []):
        if not isinstance(entry, dict) or entry.get('action') != 'created':
            continue
        target = _safe_target(root, entry.get('path', ''))
        if _delete_snapshot_created(root, entry.get('path', ''), target,
                                    use_win32, win32):
            restored.append(str(entry.get('path')))
    if not restored:
        raise ValueError('La copia no contiene archivos que restaurar.')
    ProjectIndex.invalidate(root)
    return root, restored
