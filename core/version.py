"""Versión de MATEO: una sola fuente de verdad.

Antes la versión estaba escrita a mano en cuatro sitios que se habían
desincronizado: `VERSION` decía `1.0.0-rc11`, el título de la ventana decía
"MATEO Studio RC9" y `installer/MATEO.iss` decía `1.0.0-rc9`. El usuario veía
un número distinto según dónde mirara.

Ahora todo se lee de aquí. La constante `__version__` es el respaldo (para
que la app funcione empaquetada con PyInstaller, donde `VERSION` puede no
estar presente) y el archivo `VERSION` manda cuando existe y es legible.
`tests/test_version.py` comprueba que ambos coinciden, así que una release
no puede publicarse con los números desalineados.
"""
from __future__ import annotations

import sys
from pathlib import Path

__version__ = '1.7.66'

APP_NAME = 'MATEO'
EDITION_NAME = 'Studio'


def _candidate_files():
    """Posibles ubicaciones del archivo VERSION. Se prueban todas porque la
    ruta cambia según cómo se ejecute: código fuente, PyInstaller en un solo
    archivo (_MEIPASS) o PyInstaller en carpeta (junto al ejecutable)."""
    yield Path(__file__).resolve().parents[1] / 'VERSION'
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        yield Path(meipass) / 'VERSION'
    if getattr(sys, 'frozen', False):
        yield Path(sys.executable).resolve().parent / 'VERSION'


def get_version():
    """Devuelve la versión declarada en `VERSION` si es legible y tiene
    pinta de versión; si no, la constante de respaldo."""
    for candidate in _candidate_files():
        try:
            raw = candidate.read_text(encoding='utf-8').strip()
        except OSError:
            continue
        if raw and len(raw) <= 32 and not any(ch.isspace() for ch in raw):
            return raw
    return __version__


def window_title():
    return f'{APP_NAME} {EDITION_NAME} {get_version()}'
