"""Hallazgo H-03 (1.6.8, MEDIA) — Piper: rollback verificado del directorio.

`services/piper_tts.py::_atomic_replace_dir` sustituía el directorio del
motor y, si el renombrado fallaba, lo restauraba con un `os.replace`
sin comprobar que el contenido restaurado fuera idéntico al respaldo y
sin ningún error explícito si la restauración no se podía confirmar. El
arreglo:
  · antes de mover la versión anterior se captura su manifiesto de
    contenido (`_snapshot_dir`: tipo, tamaño y SHA-256 de cada archivo);
  · la restauración COPIA el respaldo a un temporal único (el respaldo
    sobrevive intacto) y se verifica contra el manifiesto antes de
    ponerla en su sitio y otra vez después;
  · si la restauración no se puede confirmar, se lanza
    `RollbackParcialError` (reutilizado de `services/voice.py`)
    encadenado al error original y el respaldo SE CONSERVA con su ruta
    en el mensaje; si se verifica, se relanza el error original.
  · la instalación de la voz no se toca: sigue usando
    `_atomic_replace_files()` con verificación (A-07).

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
    _atomic_replace_dir,
    _snapshot_dir,
    install_piper_binary,
)
from services.voice import RollbackParcialError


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


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _arbol(base, archivos):
    """Crea `base` con los archivos dados ({relativa: bytes})."""
    base = Path(base)
    for rel, contenido in archivos.items():
        destino = base / rel
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(contenido)
    return base


class _FallaReplacePorNombre:
    """Envuelve `os.replace` y falla cuando el ORIGEN cumple la condición
    dada. Mismo patrón que `tests/test_piper_167_a07.py`: simula un disco
    lleno / error a mitad de la operación."""

    def __init__(self, monkeypatch, condicion):
        self._real = os.replace
        self.condicion = condicion
        monkeypatch.setattr(os, 'replace', self)

    def __call__(self, src, dst):
        if self.condicion(Path(src).name):
            raise OSError('disco lleno (simulado)')
        return self._real(src, dst)


class _FakeInstaller:
    """Instalador falso: `_download` escribe bytes y `_safe_extract`
    escribe el árbol dado, nunca toca la red."""

    def __init__(self, download_size=None, extract_tree=None):
        self.download_size = download_size
        self.extract_tree = extract_tree or {}

    def _download(self, url, target, label, expected_sha256=None):
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b'x' * (self.download_size or 1024))
        return target

    def _safe_extract(self, archive, stage):
        for rel, contenido in self.extract_tree.items():
            destino = Path(stage) / rel
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(contenido)


def _github_resp(monkeypatch):
    """GitHub falso con el asset del zip de Piper (con context manager,
    como exige el código real desde H-04)."""

    class _Resp:
        headers = {}

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size=65536):
            yield json.dumps(self.json()).encode('utf-8')

        def json(self):
            return [{'tag_name': '2023.11.14-2', 'assets': [
                {'name': 'piper_windows_amd64.zip',
                 'browser_download_url': 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip',
                 'size': piper.PIPER_ZIP_SIZE_BYTES},
            ]}]

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(piper.requests, 'get', lambda *a, **k: _Resp())


# ----------------------------------------------------------------- manifiesto
def test_snapshot_dir_manifiesto_con_archivos_anidados(tmp_path):
    root = _arbol(tmp_path / 'root', {
        'piper.exe': b'MZ-viejo',
        'espeak-ng-data/en_dict': b'datos',
        'lib.dll': b'dll',
    })
    manifiesto = _snapshot_dir(root)
    assert manifiesto['piper.exe'] == ('file', 8, _sha256(root / 'piper.exe'))
    assert manifiesto['espeak-ng-data'] == ('dir',)
    assert manifiesto['espeak-ng-data/en_dict'][0] == 'file'
    assert manifiesto['lib.dll'][0] == 'file'
    # Dos instantáneas del mismo contenido coinciden; si un byte cambia, no.
    assert _snapshot_dir(root) == manifiesto
    (root / 'lib.dll').write_bytes(b'OTRA-DLL')
    assert _snapshot_dir(root) != manifiesto


def test_snapshot_dir_un_archivo_suelto_no_es_un_directorio_vacio(tmp_path):
    archivo = tmp_path / 'solo.txt'
    archivo.write_bytes(b'contenido')
    assert _snapshot_dir(archivo) == {'.': ('file', 9, _sha256(archivo))}
    assert _snapshot_dir(tmp_path / 'no-existe') == {}


# ------------------------------------------------------------ reemplazo feliz
def test_atomic_replace_dir_exito_sustituye_y_borra_respaldo(tmp_path):
    viejo = _arbol(tmp_path / 'piper', {
        'piper.exe': b'MZ-viejo', 'espeak-ng-data/en_dict': b'datos'})
    nuevo = _arbol(tmp_path / 'stage-nuevo', {
        'piper.exe': b'MZ-nuevo', 'espeak-ng-data/en_dict': b'datos2'})
    # Un .bak preexistente del usuario en el padre no se toca.
    (tmp_path / 'piper.bak').write_bytes(b'RESPALDO DEL USUARIO: NO TOCAR')
    assert _atomic_replace_dir(nuevo, viejo) is True
    assert (tmp_path / 'piper' / 'piper.exe').read_bytes() == b'MZ-nuevo'
    assert (tmp_path / 'piper' / 'espeak-ng-data' / 'en_dict').read_bytes() == b'datos2'
    assert list(tmp_path.glob('piper.bak-*')) == []
    assert list(tmp_path.glob('piper.restore-*')) == []
    assert (tmp_path / 'piper.bak').read_bytes() == b'RESPALDO DEL USUARIO: NO TOCAR'


def test_atomic_replace_dir_sin_version_anterior_devuelve_false(tmp_path):
    nuevo = _arbol(tmp_path / 'stage-nuevo', {'piper.exe': b'MZ-nuevo'})
    assert _atomic_replace_dir(nuevo, tmp_path / 'piper') is False
    assert (tmp_path / 'piper' / 'piper.exe').read_bytes() == b'MZ-nuevo'


# ---------------------------------------------- fallo: rollback verificado
def test_atomic_replace_dir_fallo_restaura_verificado(tmp_path, monkeypatch):
    viejo = _arbol(tmp_path / 'piper', {
        'piper.exe': b'MZ-viejo', 'espeak-ng-data/en_dict': b'datos'})
    nuevo = _arbol(tmp_path / 'stage-nuevo', {'piper.exe': b'MZ-nuevo'})
    _FallaReplacePorNombre(monkeypatch, lambda nombre: nombre == 'stage-nuevo')
    with pytest.raises(OSError, match='simulado'):
        _atomic_replace_dir(nuevo, viejo)
    # Restaurado y VERIFICADO (contenido exacto, no solo "existe").
    assert (tmp_path / 'piper' / 'piper.exe').read_bytes() == b'MZ-viejo'
    assert (tmp_path / 'piper' / 'espeak-ng-data' / 'en_dict').read_bytes() == b'datos'
    # La restauración verificada no deja respaldo ni temporal.
    assert list(tmp_path.glob('piper.bak-*')) == []
    assert list(tmp_path.glob('piper.restore-*')) == []


def test_atomic_replace_dir_sin_version_anterior_no_hay_rollback(tmp_path, monkeypatch):
    nuevo = _arbol(tmp_path / 'stage-nuevo', {'piper.exe': b'MZ-nuevo'})
    _FallaReplacePorNombre(monkeypatch, lambda nombre: nombre == 'stage-nuevo')
    with pytest.raises(OSError, match='simulado'):
        _atomic_replace_dir(nuevo, tmp_path / 'piper')
    assert not (tmp_path / 'piper').exists()
    assert list(tmp_path.glob('piper.bak-*')) == []


# ------------------------------------------- restauración fallida: H-03 real
def test_atomic_replace_dir_restauracion_fallida_lanza_rollback_parcial(tmp_path, monkeypatch):
    # Falla el reemplazo del stage Y falla la restauración (el
    # `os.replace` del temporal de restauración). Antes la restauración
    # era un `os.replace` sin verificar y el error se perdía; ahora se
    # lanza RollbackParcialError y el respaldo se conserva.
    viejo = _arbol(tmp_path / 'piper', {
        'piper.exe': b'MZ-viejo', 'espeak-ng-data/en_dict': b'datos'})
    nuevo = _arbol(tmp_path / 'stage-nuevo', {'piper.exe': b'MZ-nuevo'})
    _FallaReplacePorNombre(
        monkeypatch,
        lambda nombre: nombre == 'stage-nuevo' or '.restore-' in nombre)
    with pytest.raises(RollbackParcialError,
                       match='rollback parcial') as excinfo:
        _atomic_replace_dir(nuevo, viejo)
    # Encadenado al error original del reemplazo.
    assert isinstance(excinfo.value.__cause__, OSError)
    # El respaldo SE CONSERVA con el contenido original y el mensaje dice
    # dónde está para restaurarlo a mano.
    respaldos = list(tmp_path.glob('piper.bak-*'))
    assert len(respaldos) == 1
    assert (respaldos[0] / 'piper.exe').read_bytes() == b'MZ-viejo'
    assert (respaldos[0] / 'espeak-ng-data' / 'en_dict').read_bytes() == b'datos'
    assert str(respaldos[0]) in str(excinfo.value)
    # La versión nueva no quedó a medias y no quedó temporal de restauración.
    assert not (tmp_path / 'piper').exists()
    assert list(tmp_path.glob('piper.restore-*')) == []


def test_atomic_replace_dir_contenido_no_coincide_lanza_rollback_parcial(tmp_path, monkeypatch):
    # La copia restaurada "parece" distinta del respaldo: la verificación
    # por manifiesto tiene que detectarlo aunque el renombrado fuera bien.
    viejo = _arbol(tmp_path / 'piper', {'piper.exe': b'MZ-viejo'})
    nuevo = _arbol(tmp_path / 'stage-nuevo', {'piper.exe': b'MZ-nuevo'})
    _FallaReplacePorNombre(monkeypatch, lambda nombre: nombre == 'stage-nuevo')
    real_snapshot = piper._snapshot_dir
    llamadas = {'n': 0}

    def _snapshot_con_manipulacion(root):
        llamadas['n'] += 1
        if llamadas['n'] == 1:
            return real_snapshot(root)
        return {'inventado.txt': ('file', 1, '0' * 64)}

    monkeypatch.setattr(piper, '_snapshot_dir', _snapshot_con_manipulacion)
    with pytest.raises(RollbackParcialError, match='rollback parcial'):
        _atomic_replace_dir(nuevo, viejo)
    respaldos = list(tmp_path.glob('piper.bak-*'))
    assert len(respaldos) == 1
    assert (respaldos[0] / 'piper.exe').read_bytes() == b'MZ-viejo'
    assert list(tmp_path.glob('piper.restore-*')) == []
    assert not (tmp_path / 'piper').exists()


# --------------------------------------- el llamador real: install_piper_binary
def test_install_piper_binary_fallo_en_reemplazo_restaura_version_anterior(monkeypatch):
    _github_resp(monkeypatch)
    bueno = _FakeInstaller(
        download_size=piper.PIPER_ZIP_SIZE_BYTES,
        extract_tree={'piper.exe': b'MZ-viejo',
                      'espeak-ng-data/en_dict': b'datos'})
    install_piper_binary(bueno)
    assert (piper.PIPER_DIR / 'piper.exe').read_bytes() == b'MZ-viejo'
    _FallaReplacePorNombre(monkeypatch,
                           lambda nombre: nombre.startswith('piper-stage-'))
    malo = _FakeInstaller(
        download_size=piper.PIPER_ZIP_SIZE_BYTES,
        extract_tree={'piper.exe': b'MZ-nuevo',
                      'espeak-ng-data/en_dict': b'datos'})
    with pytest.raises(OSError, match='simulado'):
        install_piper_binary(malo)
    assert (piper.PIPER_DIR / 'piper.exe').read_bytes() == b'MZ-viejo'
    assert (piper.PIPER_DIR / 'espeak-ng-data' / 'en_dict').is_file()
    assert list(piper.PIPER_DIR.parent.glob('piper.bak-*')) == []
    assert list(piper.PIPER_DIR.parent.glob('piper.restore-*')) == []
