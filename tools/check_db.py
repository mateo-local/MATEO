"""Comprobación manual de los errores de base de datos (no es una prueba)."""
import os
import sqlite3
import sys
import tempfile

if len(sys.argv) > 1:
    os.environ['MATEO_HOME'] = sys.argv[1]
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.storage import Store, StorageError  # noqa: E402

try:
    store = Store()
    print('OK', store.stats())
    store.close()
except StorageError as exc:
    print('StorageError controlado:')
    print(exc)
except Exception as exc:  # noqa: BLE001
    print('ERROR NO CONTROLADO', type(exc).__name__, exc)
