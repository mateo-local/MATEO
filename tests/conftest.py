"""Utilidades compartidas por las pruebas."""
import os
import struct
import tempfile

import pytest

# Las pruebas abren la misma base de datos, el mismo registro de auditoría y la
# misma carpeta de copias que la aplicación. Sin aislar, ejecutar `pytest`
# escribe en los datos reales del usuario (y puede coincidir con una ventana de
# MATEO abierta). `MATEO_HOME` manda a la suite a un temporal propio.
os.environ.setdefault('MATEO_HOME', tempfile.mkdtemp(prefix='mateo-pruebas-'))


def _gguf_string(value):
    raw = value.encode('utf-8')
    return struct.pack('<Q', len(raw)) + raw


def write_gguf(path, architecture='qwen2', name='Test Model', pad_to=0, version=3):
    """Escribe un archivo GGUF mínimo pero estructuralmente válido.

    Se usa en las pruebas que comprueban la validación de descargas: antes
    bastaba con que el archivo terminara en `.gguf` para darlo por bueno, así
    que una página de error HTML de 2 KB guardada con esa extensión llegaba
    hasta el motor.
    """
    parts = [b'GGUF', struct.pack('<I', version), struct.pack('<Q', 0)]
    entries = []
    if architecture:
        entries.append(('general.architecture', architecture))
    if name:
        entries.append(('general.name', name))
    parts.append(struct.pack('<Q', len(entries)))
    for key, value in entries:
        parts.append(_gguf_string(key))
        parts.append(struct.pack('<I', 8))  # tipo STRING
        parts.append(_gguf_string(value))
    data = b''.join(parts)
    if pad_to and pad_to > len(data):
        data += b'\x00' * (pad_to - len(data))
    from pathlib import Path
    Path(path).write_bytes(data)
    return Path(path)


@pytest.fixture
def make_gguf():
    return write_gguf
