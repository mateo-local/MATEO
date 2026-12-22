"""Hallazgo A-07 (1.6.7, MEDIA) — Piper: sustitución transaccional.

`services/piper_tts.py::_atomic_replace_files` seguía usando respaldos
con nombre FIJO (`final.name + '.bak'`), borraba un respaldo anterior si
ya existía, y silenciaba los errores durante la restauración
(`except OSError: pass`). El arreglo:
  · respaldos con nombre ÚNICO (`tempfile.mkstemp`, mismo patrón que
    `services/voice.py::_atomic_replace_files` y que
    `_atomic_replace_dir`): un `.bak` preexistente nunca se toca;
  · la restauración se VERIFICA (`_restore_verified`: el archivo
    restaurado tiene que existir y su SHA-256 tiene que coincidir con el
    del respaldo);
  · si una restauración falla o no se verifica, los respaldos se
    CONSERVAN y se lanza RuntimeError con sus rutas, en vez de
    silenciar el error.

Por qué no se reutiliza el helper de `services/voice.py`: ese helper YA
usa respaldos únicos, pero su rollback sigue silenciando los errores y
no verifica el contenido restaurado, así que no cumple este hallazgo; y
`services/voice.py` está fuera del ámbito (solo se puede importar, no
tocar). El equivalente mejorado vive en `services/piper_tts.py`.

Todo con archivos locales: no se descarga el binario ni la voz.
"""
import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

import services.piper_tts as piper
import services.voice as voice
from services.piper_tts import (
    PIPER_VOICE,
    _atomic_replace_files,
    _restore_verified,
    _sha256_file,
    install_piper_voice,
)


@pytest.fixture(autouse=True)
def _limpiar_piper():
    """Cada test empieza sin Piper instalado: las pruebas comparten el
    `MATEO_HOME` temporal de `conftest.py`. También se borra el registro
    de instalación, que las instalaciones registran."""
    for folder in (piper.PIPER_DIR, piper.PIPER_VOICE_DIR):
        shutil.rmtree(folder, ignore_errors=True)
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)
    yield
    for folder in (piper.PIPER_DIR, piper.PIPER_VOICE_DIR):
        shutil.rmtree(folder, ignore_errors=True)
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)


class _FakeInstaller:
    """Instalador falso: `_download` escribe bytes, nunca toca la red."""

    def __init__(self, download_size=None):
        self.download_size = download_size

    def _download(self, url, target, label, expected_sha256=None):
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        size = self.download_size
        if isinstance(size, dict):
            size = size.get(target.name, 1024)
        size = size if size is not None else 1024
        if target.name.endswith('.json'):
            content = json.dumps({'audio': {'sample_rate': 22050},
                                  'language': {'code': 'es_MX'}}).encode()
            content = content + b' ' * max(0, size - len(content))
            target.write_bytes(content[:size])
        else:
            target.write_bytes(b'x' * size)
        return target


def _tamanos_voz():
    return {PIPER_VOICE['file']: PIPER_VOICE['size_bytes'],
            PIPER_VOICE['json_file']: PIPER_VOICE['json_size_bytes']}


class _FallaReplacePorNombre:
    """Envuelve `os.replace` y falla cuando el ORIGEN cumple la condición
    dada. Simula un disco lleno / error a mitad de la operación."""

    def __init__(self, monkeypatch, condicion):
        self._real = os.replace
        self.condicion = condicion
        monkeypatch.setattr(os, 'replace', self)

    def __call__(self, src, dst):
        if self.condicion(Path(src).name):
            raise OSError('disco lleno (simulado)')
        return self._real(src, dst)


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ------------------------------------------------- respaldos con nombre único
def test_atomic_replace_no_borra_respaldo_preexistente(tmp_path):
    # Antes: el respaldo era `a.txt.bak` (nombre fijo) y si ya existía se
    # BORRABA antes de crear el nuevo. Ahora el respaldo es único y el
    # `.bak` del usuario queda intacto.
    stage = tmp_path / 'stage'
    stage.mkdir()
    src = stage / 'a.txt'
    src.write_bytes(b'nuevo-a')
    dest = tmp_path / 'dest'
    dest.mkdir()
    (dest / 'a.txt').write_bytes(b'VIEJO-A')
    (dest / 'a.txt.bak').write_bytes(b'RESPALDO DEL USUARIO: NO TOCAR')
    _atomic_replace_files({src: dest / 'a.txt'})
    assert (dest / 'a.txt').read_bytes() == b'nuevo-a'
    assert (dest / 'a.txt.bak').read_bytes() == b'RESPALDO DEL USUARIO: NO TOCAR'
    assert list(dest.glob('*.bak-*')) == []


def test_atomic_replace_exito_no_deja_respaldos_unicos(tmp_path):
    stage = tmp_path / 'stage'
    stage.mkdir()
    src1 = stage / 'a.txt'
    src2 = stage / 'b.txt'
    src1.write_bytes(b'nuevo-a')
    src2.write_bytes(b'nuevo-b')
    dest = tmp_path / 'dest'
    dest.mkdir()
    (dest / 'a.txt').write_bytes(b'VIEJO-A')
    _atomic_replace_files({src1: dest / 'a.txt', src2: dest / 'b.txt'})
    assert (dest / 'a.txt').read_bytes() == b'nuevo-a'
    assert (dest / 'b.txt').read_bytes() == b'nuevo-b'
    assert list(dest.glob('*.bak-*')) == []
    assert list(dest.glob('*.bak')) == []


def test_atomic_replace_fallo_restaura_verificado_y_no_deja_bak(tmp_path, monkeypatch):
    stage = tmp_path / 'stage'
    stage.mkdir()
    src1 = stage / 'a.txt'
    src2 = stage / 'b.txt'
    src1.write_bytes(b'nuevo-a')
    src2.write_bytes(b'nuevo-b')
    dest = tmp_path / 'dest'
    dest.mkdir()
    (dest / 'a.txt').write_bytes(b'VIEJO-A')
    _FallaReplacePorNombre(monkeypatch, lambda nombre: nombre == 'b.txt')
    with pytest.raises(OSError, match='simulado'):
        _atomic_replace_files({src1: dest / 'a.txt', src2: dest / 'b.txt'})
    # Restaurado y VERIFICADO (contenido exacto, no solo "existe").
    assert (dest / 'a.txt').read_bytes() == b'VIEJO-A'
    assert not (dest / 'b.txt').exists()
    assert list(dest.glob('*.bak-*')) == []


# ------------------------------------------- restauración fallida: A-07 real
def test_atomic_replace_restauracion_fallida_conserva_respaldo_y_avisa(tmp_path, monkeypatch):
    # Falla el reemplazo de b.txt Y falla la restauración de a.txt (el
    # `os.replace` del temporal de restauración). Antes el error se
    # silenciaba (`except OSError: pass`) y nadie sabía que la versión
    # anterior se había perdido. Ahora se conserva el respaldo y se
    # lanza RuntimeError con su ruta.
    stage = tmp_path / 'stage'
    stage.mkdir()
    src1 = stage / 'a.txt'
    src2 = stage / 'b.txt'
    src1.write_bytes(b'nuevo-a')
    src2.write_bytes(b'nuevo-b')
    dest = tmp_path / 'dest'
    dest.mkdir()
    (dest / 'a.txt').write_bytes(b'VIEJO-A')
    _FallaReplacePorNombre(
        monkeypatch,
        lambda nombre: nombre == 'b.txt' or '.restore-' in nombre)
    with pytest.raises(RuntimeError, match='Respaldos conservados'):
        _atomic_replace_files({src1: dest / 'a.txt', src2: dest / 'b.txt'})
    # El respaldo se CONSERVA con el contenido original, y el error dice
    # dónde está para restaurar a mano.
    respaldos = list(dest.glob('*.bak-*'))
    assert len(respaldos) == 1
    assert respaldos[0].read_bytes() == b'VIEJO-A'
    # La versión nueva se quitó al intentar restaurar y no se pudo
    # devolver: el archivo no está (el original solo vive en el respaldo).
    assert not (dest / 'a.txt').exists()
    assert not (dest / 'b.txt').exists()


def test_restore_verified_restaura_y_comprueba_contenido(tmp_path):
    dest = tmp_path / 'dest'
    dest.mkdir()
    backup = dest / 'a.txt.bak-xyz'
    backup.write_bytes(b'ORIGINAL')
    final = dest / 'a.txt'
    _restore_verified(final, backup, _sha256(backup))
    assert final.read_bytes() == b'ORIGINAL'
    # El respaldo sigue ahí: lo borra quien llama, solo tras verificar.
    assert backup.is_file()


def test_restore_verified_rechaza_respaldo_manipulado(tmp_path):
    # El respaldo dice ser una cosa y su SHA-256 otra: la copia no
    # coincide con el hash registrado al crear el respaldo, así que la
    # restauración se rechaza ANTES de sustituir nada y el respaldo se
    # conserva para investigar.
    dest = tmp_path / 'dest'
    dest.mkdir()
    backup = dest / 'a.txt.bak-xyz'
    backup.write_bytes(b'CONTENIDO MANIPULADO')
    final = dest / 'a.txt'
    with pytest.raises(OSError, match='cambió durante la restauración'):
        _restore_verified(final, backup, '0' * 64)
    assert backup.read_bytes() == b'CONTENIDO MANIPULADO'
    assert not final.exists()


def test_restore_verified_rechaza_si_el_final_no_coincide_tras_sustituir(tmp_path, monkeypatch):
    # La copia coincide con el respaldo, pero el archivo ya sustituido no
    # coincide con él (p. ej. otro proceso lo tocó en ese instante): la
    # verificación posterior lo detecta y el respaldo se conserva.
    dest = tmp_path / 'dest'
    dest.mkdir()
    backup = dest / 'a.txt.bak-xyz'
    backup.write_bytes(b'ORIGINAL')
    final = dest / 'a.txt'
    monkeypatch.setattr(piper, '_sha256_file', lambda path: 'f' * 64)
    with pytest.raises(OSError, match='no coincide con su respaldo'):
        _restore_verified(final, backup, _sha256(backup))
    assert backup.read_bytes() == b'ORIGINAL'
    # El archivo quedó sustituido con la copia, pero sin verificar: el
    # respaldo sigue ahí para restaurar a mano.
    assert final.read_bytes() == b'ORIGINAL'


def test_restore_verified_sin_respaldo_falla_sin_inventar_nada(tmp_path):
    dest = tmp_path / 'dest'
    dest.mkdir()
    with pytest.raises(OSError, match='falta su respaldo'):
        _restore_verified(dest / 'a.txt', dest / 'a.txt.bak-xyz', '0' * 64)
    assert not (dest / 'a.txt').exists()


# ------------------------------------------------- instalación de la voz (A-07)
def test_install_voz_fallo_restaura_viejo_sin_bak_fijo(monkeypatch):
    # Voz anterior instalada; falla el reemplazo del `.json`: la voz
    # vieja vuelve verificada y no queda ningún `.bak` (ni fijo ni único).
    _FakeInstaller_instalado = _FakeInstaller(download_size=_tamanos_voz())
    install_piper_voice(_FakeInstaller_instalado)
    viejo_onnx = (piper.PIPER_VOICE_DIR / PIPER_VOICE['file']).read_bytes()
    _FallaReplacePorNombre(
        monkeypatch, lambda nombre: nombre == PIPER_VOICE['json_file'])
    with pytest.raises(OSError, match='simulado'):
        install_piper_voice(_FakeInstaller(download_size=_tamanos_voz()))
    assert (piper.PIPER_VOICE_DIR / PIPER_VOICE['file']).read_bytes() == viejo_onnx
    assert list(piper.PIPER_VOICE_DIR.glob('*.bak')) == []
    assert list(piper.PIPER_VOICE_DIR.glob('*.bak-*')) == []
