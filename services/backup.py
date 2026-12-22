"""Copias de seguridad de los datos locales.

Antes esta función copiaba los archivos de `DATA` con `shutil.copy2`, incluido
`mateo.db`. Con el modo WAL activo eso es incorrecto: parte de las escrituras
recientes viven en `mateo.db-wal` y no están en el archivo principal, así que
la copia podía no contener los últimos mensajes (y el `-shm` copiado junto a un
`-wal` desincronizado puede dejar la base ilegible al restaurarla).

Ahora las bases SQLite se copian con la API de backup del propio motor, que
garantiza un archivo consistente sin depender de los ficheros WAL.
"""
from __future__ import annotations
import json, shutil, sqlite3
from contextlib import closing
from datetime import datetime

from core.config import BACKUPS, DATA
from core.security import audit

MAX_BACKUPS = 10
DB_NAMES = ('mateo.db', 'knowledge.db')


def _copy_database(source, target):
    """Copia consistente de una base SQLite en uso (incluye lo que aún está
    en el WAL). Si el archivo no es una base válida, se copia tal cual."""
    try:
        # `closing` es obligatorio: el `with` de una conexión sqlite3 solo
        # hace commit/rollback, NO la cierra. Sin cerrar, en Windows el
        # archivo queda bloqueado hasta que el recolector de basura pase, y
        # `_prune()` puede fallar en silencio al borrar copias viejas.
        with closing(sqlite3.connect(str(source), timeout=5)) as src, \
                closing(sqlite3.connect(str(target))) as dst:
            src.backup(dst)
        return True
    except sqlite3.OperationalError:
        # Base válida pero ocupada/bloqueada (p. ej. "database is locked"):
        # NO copiar el .db crudo, porque sin su -wal sería justo la copia
        # incompleta que la API de backup existe para evitar, y quedaría
        # marcada como copiada. Se devuelve False para que salga en
        # `skipped`. OperationalError es subclase de DatabaseError, así que
        # este except debe ir ANTES que el de abajo.
        return False
    except sqlite3.DatabaseError:
        # No es una base válida (archivo corrupto o que no es SQLite): no
        # hay WAL que perder, así que se copia tal cual, como antes.
        try:
            shutil.copy2(source, target)
            return True
        except OSError:
            return False
    except (sqlite3.Error, OSError):
        return False


def create_backup():
    """Crea una copia con fecha y devuelve un resumen para la interfaz."""
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    folder = BACKUPS / f'backup_{stamp}'
    # El nombre lleva segundos: dos copias dentro del mismo segundo escribirían
    # en la misma carpeta y la segunda mezclaría archivos con la primera.
    suffix = 1
    while folder.exists():
        suffix += 1
        folder = BACKUPS / f'backup_{stamp}_{suffix}'
    folder.mkdir(parents=True, exist_ok=True)
    copied, skipped = [], []
    for path in sorted(DATA.iterdir()):
        if not path.is_file():
            continue
        # Los archivos auxiliares de WAL no se copian: la API de backup ya
        # integró su contenido en el .db resultante.
        if path.name.endswith(('-wal', '-shm', '.tmp')):
            continue
        target = folder / path.name
        if path.name in DB_NAMES:
            ok = _copy_database(path, target)
        else:
            try:
                shutil.copy2(path, target)
                ok = True
            except OSError:
                ok = False
        (copied if ok else skipped).append(path.name)
    total = sum(p.stat().st_size for p in folder.rglob('*') if p.is_file())
    (folder / 'manifest.json').write_text(json.dumps(
        {'when': stamp, 'files': copied, 'skipped': skipped, 'bytes': total},
        ensure_ascii=False, indent=2), encoding='utf-8')
    # Una copia incompleta no debe desplazar a las buenas: si no se copió
    # nada o alguna base quedó en `skipped` (disco lleno, base bloqueada),
    # podar borraría la copia buena más antigua a cambio de una mala, y con
    # diez fallos seguidos se perderían todas las buenas. Sin podar, la
    # carpeta crece hasta que un backup salga completo, pero no se pierde
    # ninguna copia válida.
    if not copied or any(name in skipped for name in DB_NAMES):
        audit('backup_incomplete', f'{folder.name}: omitidos {skipped}')
    else:
        _prune()
    audit('backup_create', f'{folder.name}:{len(copied)} archivos')
    return {'id': folder.name, 'path': str(folder), 'files': len(copied),
            'skipped': skipped, 'size_mb': round(total / 1024 ** 2, 2),
            'completo': bool(copied and not skipped)}


def copia_previa_completa(resumen):
    """[1.7.33 P2-04] ¿El resumen de `create_backup()` es una copia
    COMPLETA en la que apoyarse antes de sustituir datos?

    `create_backup()` no siempre lanza: un archivo bloqueado o un
    disco lleno pueden dejarlo en `skipped` y devolver el resumen sin
    excepción. Quien restaura encima (importRespaldoCifrado) tiene
    que mirar ese resumen: solo vale si se copió algo (`files` > 0),
    no se omitió nada (`skipped` vacío, no solo las bases) y, si el
    resumen declara `completo`, es True. Fail-closed: cualquier
    forma rara (no es dict, falta una clave, tipos inesperados)
    cuenta como incompleta."""
    if not isinstance(resumen, dict):
        return False
    if resumen.get('completo') is not None \
            and resumen.get('completo') is not True:
        return False
    skipped = resumen.get('skipped')
    if not isinstance(skipped, (list, tuple)) or skipped:
        return False
    files = resumen.get('files')
    return isinstance(files, int) and not isinstance(files, bool) \
        and files > 0


def _prune():
    """Conserva las MAX_BACKUPS copias más recientes."""
    folders = sorted([p for p in BACKUPS.glob('backup_*') if p.is_dir()], reverse=True)
    for old in folders[MAX_BACKUPS:]:
        shutil.rmtree(old, ignore_errors=True)


def list_backups(limit=MAX_BACKUPS):
    out = []
    for folder in sorted([p for p in BACKUPS.glob('backup_*') if p.is_dir()], reverse=True)[:limit]:
        info = {'id': folder.name, 'path': str(folder), 'files': 0, 'size_mb': 0.0, 'when': ''}
        manifest = folder / 'manifest.json'
        try:
            data = json.loads(manifest.read_text(encoding='utf-8'))
            info['files'] = len(data.get('files', []))
            info['size_mb'] = round(data.get('bytes', 0) / 1024 ** 2, 2)
            info['when'] = data.get('when', '')
        except Exception:
            files = [p for p in folder.rglob('*') if p.is_file()]
            info['files'] = len(files)
            info['size_mb'] = round(sum(p.stat().st_size for p in files) / 1024 ** 2, 2)
        out.append(info)
    return out
