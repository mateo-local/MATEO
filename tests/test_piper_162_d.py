"""Piper transaccional + integridad por componente — [1.6.2 agente D].

N-04: `_atomic_replace_files` solo restauraba las versiones anteriores y
no borraba los destinos nuevos si un reemplazo fallaba a mitad; además
los `.sha256` de la voz se escribían en el destino DESPUÉS de la
operación transaccional. N-05: `piper_status()['integrity']` era
'verified' si CUALQUIERA de los dos diccionarios de hashes fijados tenía
algo, así que una verificación parcial se mostraba como completa.

Todo con mocks: no se descarga el binario (~21 MB) ni la voz (~60 MB)
ni se ejecuta piper.exe. No se toca `tests/test_piper_tts.py`.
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
    PIPER_VOICE_JSON_URL,
    PIPER_VOICE_URL,
    _atomic_replace_files,
    install_piper_voice,
    piper_status,
)


@pytest.fixture(autouse=True)
def _limpiar_piper():
    """Cada test empieza sin Piper instalado: las pruebas comparten el
    `MATEO_HOME` temporal de `conftest.py`. [1.6.5 agente D] También se
    borra el registro de instalación, que las instalaciones registran."""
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
        self.downloads = []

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
        self.downloads.append((url, str(target)))
        return target


def _tamanos_voz():
    return {PIPER_VOICE['file']: PIPER_VOICE['size_bytes'],
            PIPER_VOICE['json_file']: PIPER_VOICE['json_size_bytes']}


class _FallaReplacePorNombre:
    """Envuelve `os.replace` y falla solo cuando el ORIGEN tiene el
    nombre dado. Simula un disco lleno / error a mitad de la operación."""

    def __init__(self, monkeypatch, nombre):
        self._real = os.replace
        self.nombre = nombre
        monkeypatch.setattr(os, 'replace', self)

    def __call__(self, src, dst):
        if Path(src).name == self.nombre:
            raise OSError('disco lleno (simulado)')
        return self._real(src, dst)


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _fake_voice():
    """Voz falsa con los tamaños declarados (solo tamaño: `piper_status`
    no valida el contenido del .json, solo su tamaño exacto)."""
    target = piper.PIPER_VOICE_DIR / PIPER_VOICE['file']
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'x' * PIPER_VOICE['size_bytes'])
    json_target = piper.PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    json_target.write_bytes(b'x' * PIPER_VOICE['json_size_bytes'])
    return target


def _fake_binary():
    target = piper.PIPER_DIR / 'piper.exe'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'MZ')
    return target


# ------------------------------------------------------------------ N-04
def test_atomic_replace_fallo_en_segundo_no_deja_archivos_nuevos(tmp_path, monkeypatch):
    stage = tmp_path / 'stage'
    stage.mkdir()
    src1 = stage / 'a.txt'
    src2 = stage / 'b.txt'
    src1.write_bytes(b'nuevo-a')
    src2.write_bytes(b'nuevo-b')
    dest = tmp_path / 'dest'
    dest.mkdir()
    _FallaReplacePorNombre(monkeypatch, 'b.txt')
    with pytest.raises(OSError, match='simulado'):
        _atomic_replace_files({src1: dest / 'a.txt', src2: dest / 'b.txt'})
    # El primer archivo nuevo se instaló y luego falló el segundo: no debe
    # quedar NADA nuevo en el destino (antes quedaba `a.txt` instalado).
    assert not (dest / 'a.txt').exists()
    assert not (dest / 'b.txt').exists()
    assert list(dest.glob('*.bak')) == []


def test_atomic_replace_fallo_restaura_viejo_y_borra_nuevo(tmp_path, monkeypatch):
    stage = tmp_path / 'stage'
    stage.mkdir()
    src1 = stage / 'a.txt'
    src2 = stage / 'b.txt'
    src1.write_bytes(b'nuevo-a')
    src2.write_bytes(b'nuevo-b')
    dest = tmp_path / 'dest'
    dest.mkdir()
    (dest / 'a.txt').write_bytes(b'VIEJO-A')
    _FallaReplacePorNombre(monkeypatch, 'b.txt')
    with pytest.raises(OSError, match='simulado'):
        _atomic_replace_files({src1: dest / 'a.txt', src2: dest / 'b.txt'})
    assert (dest / 'a.txt').read_bytes() == b'VIEJO-A'
    assert not (dest / 'b.txt').exists()
    assert list(dest.glob('*.bak')) == []


def test_install_voz_fallo_en_json_no_deja_nada_nuevo(monkeypatch):
    # Primer uso (sin voz anterior): falla el reemplazo del `.json` y el
    # `.onnx` ya instalado debe desaparecer junto con todo lo demás.
    _FallaReplacePorNombre(monkeypatch, PIPER_VOICE['json_file'])
    with pytest.raises(OSError, match='simulado'):
        install_piper_voice(_FakeInstaller(download_size=_tamanos_voz()))
    for name in (PIPER_VOICE['file'], PIPER_VOICE['json_file'],
                 PIPER_VOICE['file'] + '.sha256',
                 PIPER_VOICE['json_file'] + '.sha256'):
        assert not (piper.PIPER_VOICE_DIR / name).exists(), name


def test_install_voz_fallo_en_sidecar_no_deja_nada_nuevo(monkeypatch):
    # Falla el reemplazo del `.sha256` del `.onnx`: los dos archivos de voz
    # ya estaban instalados y deben desaparecer. Esto demuestra que los
    # sidecars están DENTRO de la operación transaccional, no después.
    _FallaReplacePorNombre(monkeypatch, PIPER_VOICE['file'] + '.sha256')
    with pytest.raises(OSError, match='simulado'):
        install_piper_voice(_FakeInstaller(download_size=_tamanos_voz()))
    for name in (PIPER_VOICE['file'], PIPER_VOICE['json_file'],
                 PIPER_VOICE['file'] + '.sha256',
                 PIPER_VOICE['json_file'] + '.sha256'):
        assert not (piper.PIPER_VOICE_DIR / name).exists(), name


def test_install_voz_ok_instala_cuatro_archivos_con_sidecars(monkeypatch):
    install_piper_voice(_FakeInstaller(download_size=_tamanos_voz()))
    for name in (PIPER_VOICE['file'], PIPER_VOICE['json_file']):
        final = piper.PIPER_VOICE_DIR / name
        assert final.is_file()
        sidecar = piper.PIPER_VOICE_DIR / (name + '.sha256')
        assert sidecar.is_file()
        assert sidecar.read_text(encoding='utf-8').strip() == \
            f'{_sha256(final)}  {name}'
    assert list(piper.PIPER_VOICE_DIR.glob('*.bak')) == []


# ------------------------------------------------------------------ N-05
# [1.6.4 P5] Estos tests se reescribieron: antes, fijar un hash en el
# diccionario bastaba para que el componente dijera 'verified' aunque no
# estuviera instalado (ni existiera el archivo). Ahora el estado se calcula
# contra el SHA-256 real del archivo instalado: sin archivo es 'missing'
# y un hash fijado solo verifica el archivo que de verdad está ahí.
def test_status_sin_hashes_todo_sin_verificar():
    # Sin nada instalado no hay nada que verificar: cada componente es
    # 'missing', no 'unverified' (eso es para lo instalado sin hash).
    estado = piper_status()
    assert estado['integrity'] == 'missing'
    assert estado['integrity_engine'] == 'missing'
    assert estado['integrity_voices'] == 'missing'
    assert estado['sha256_verified'] is False
    assert 'Falta un componente' in estado['integrity_note']


def test_status_solo_motor_fijado_es_parcial_no_verificado(monkeypatch):
    # El motor sí está instalado y su hash fijado coincide con su SHA-256
    # real: 'verified'. La voz no está instalada: 'missing', no hereda
    # nada del motor. El general es 'partial', no 'verified'.
    binary = _fake_binary()
    monkeypatch.setitem(piper.PIPER_PINNED_SHA256,
                        piper.PIPER_ASSET_NAME, _sha256(binary))
    estado = piper_status()
    assert estado['integrity_engine'] == 'verified'
    assert estado['integrity_voices'] == 'missing'
    assert estado['integrity'] == 'partial'
    assert estado['sha256_verified'] is False


def test_status_solo_un_archivo_de_voz_fijado_es_parcial(monkeypatch):
    # Solo el .onnx tiene hash fijado y coincide: la voz es 'partial'
    # (el .json instalado no tiene hash que comparar). El motor, ausente,
    # es 'missing' y no afecta a la voz.
    voice = _fake_voice()
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_URL, _sha256(voice))
    estado = piper_status()
    assert estado['integrity_engine'] == 'missing'
    assert estado['integrity_voices'] == 'partial'
    assert estado['integrity'] == 'partial'
    assert estado['sha256_verified'] is False


def test_status_voz_completa_sin_motor_no_es_verificado_general(monkeypatch):
    # El escenario exacto de la auditoría: se fija el hash de la voz pero
    # no el del ejecutable; el estado general NO debe decir 'verified'.
    # La voz está instalada y sus dos hashes reales coinciden.
    voice = _fake_voice()
    json_file = piper.PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_URL, _sha256(voice))
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_JSON_URL, _sha256(json_file))
    estado = piper_status()
    assert estado['integrity_voices'] == 'verified'
    assert estado['integrity_engine'] == 'missing'
    assert estado['integrity'] == 'partial'
    assert estado['sha256_verified'] is False


def test_status_todo_fijado_es_verificado(monkeypatch):
    # Todo instalado y todo con su SHA-256 real fijado: verificado.
    binary = _fake_binary()
    voice = _fake_voice()
    json_file = piper.PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    monkeypatch.setitem(piper.PIPER_PINNED_SHA256,
                        piper.PIPER_ASSET_NAME, _sha256(binary))
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_URL, _sha256(voice))
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_JSON_URL, _sha256(json_file))
    estado = piper_status()
    assert estado['integrity_engine'] == 'verified'
    assert estado['integrity_voices'] == 'verified'
    assert estado['integrity'] == 'verified'
    assert estado['sha256_verified'] is True
    assert 'motor y voz' in estado['integrity_note']


def test_status_hash_fijado_sin_archivo_es_missing_no_verificado(monkeypatch):
    # El caso exacto del hallazgo P5: el hash está fijado pero el archivo
    # no existe. Antes decía 'verified'; ahora 'missing'.
    monkeypatch.setitem(piper.PIPER_PINNED_SHA256,
                        piper.PIPER_ASSET_NAME, 'a' * 64)
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_URL, 'a' * 64)
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_JSON_URL, 'b' * 64)
    estado = piper_status()
    assert estado['integrity_engine'] == 'missing'
    assert estado['integrity_voices'] == 'missing'
    assert estado['integrity'] == 'missing'
    assert estado['sha256_verified'] is False
