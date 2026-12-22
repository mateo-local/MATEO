"""Integridad Piper ligada a los archivos instalados — [1.6.4 agente D, P5].

Hallazgo: `piper_status()` decía 'verified' si el diccionario de hashes
fijados tenía algo, sin comprobar que el archivo existiera ni que su
SHA-256 real coincidiera; y `Settings.jsx` usaba una sola variable
conjunta (`installed || binary_installed`) para las dos insignias, así
que un componente no instalado podía mostrar el estado del otro.

Todo con mocks: no se descarga el binario ni la voz ni se ejecuta
piper.exe. Los hashes «fijados» en estos tests son los SHA-256 reales de
los archivos falsos creados aquí (simulan que el origen publicó un
digest): nunca se inventa un hash para un archivo real.
"""
import hashlib
import shutil
from pathlib import Path

import pytest

import services.piper_tts as piper
import services.voice as voice
from services.piper_tts import (
    PIPER_VOICE,
    PIPER_VOICE_JSON_URL,
    PIPER_VOICE_URL,
    _integrity_of_file,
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


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _fake_voice():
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


def _pin_todo(monkeypatch, binary, voice):
    """Fija los SHA-256 reales de los archivos instalados, como si el
    origen los hubiera publicado."""
    json_file = piper.PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    monkeypatch.setitem(piper.PIPER_PINNED_SHA256,
                        piper.PIPER_ASSET_NAME, _sha256(binary))
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_URL, _sha256(voice))
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_JSON_URL, _sha256(json_file))


# ------------------------------------------------- (1) sin Piper instalada
def test_sin_piper_ambos_missing():
    estado = piper_status()
    assert estado['integrity_engine'] == 'missing'
    assert estado['integrity_voices'] == 'missing'
    assert estado['integrity'] == 'missing'
    assert estado['sha256_verified'] is False
    assert estado['installed'] is False
    assert estado['binary_installed'] is False
    assert estado['ready'] is False


def test_sin_piper_hashes_fijados_siguen_siendo_missing():
    # Aunque hubiera hashes fijados (otro agente los fijó y luego se
    # desinstaló Piper), sin archivos no hay nada verificado.
    piper.PIPER_PINNED_SHA256[piper.PIPER_ASSET_NAME] = 'a' * 64
    piper.PIPER_VOICE_PINNED_SHA256[PIPER_VOICE_URL] = 'a' * 64
    piper.PIPER_VOICE_PINNED_SHA256[PIPER_VOICE_JSON_URL] = 'b' * 64
    try:
        estado = piper_status()
        assert estado['integrity_engine'] == 'missing'
        assert estado['integrity_voices'] == 'missing'
        assert estado['sha256_verified'] is False
    finally:
        piper.PIPER_PINNED_SHA256.clear()
        piper.PIPER_VOICE_PINNED_SHA256.clear()


# --------------------------- (2) instalados, sin hashes fijados (hoy)
def test_instalados_sin_hashes_siguen_sin_verificar():
    # El comportamiento visible hoy: los diccionarios están vacíos, así
    # que motor y voz instalados dicen 'unverified', no 'verified'.
    _fake_binary()
    _fake_voice()
    assert piper.PIPER_PINNED_SHA256 == {}
    assert piper.PIPER_VOICE_PINNED_SHA256 == {}
    estado = piper_status()
    assert estado['integrity_engine'] == 'unverified'
    assert estado['integrity_voices'] == 'unverified'
    assert estado['integrity'] == 'unverified'
    assert estado['sha256_verified'] is False
    assert 'Sin SHA-256 publicado' in estado['integrity_note']
    assert estado['ready'] is True


# --------------------------- (3) hash fijado y archivo intacto
def test_hash_fijado_archivo_intacto_es_verified(monkeypatch):
    binary = _fake_binary()
    voice = _fake_voice()
    _pin_todo(monkeypatch, binary, voice)
    estado = piper_status()
    assert estado['integrity_engine'] == 'verified'
    assert estado['integrity_voices'] == 'verified'
    assert estado['integrity'] == 'verified'
    assert estado['sha256_verified'] is True
    assert 'motor y voz' in estado['integrity_note']


def test_hash_fijado_del_motor_tambien_vale_con_clave_piper_exe(monkeypatch):
    # La clave 'piper.exe' (el archivo instalado) también vale y manda
    # sobre la histórica del asset: el valor comparado es el hash del
    # exe, no el del zip.
    binary = _fake_binary()
    monkeypatch.setitem(piper.PIPER_PINNED_SHA256, 'piper.exe',
                        _sha256(binary))
    monkeypatch.setitem(piper.PIPER_PINNED_SHA256,
                        piper.PIPER_ASSET_NAME, '0' * 64)
    assert piper_status()['integrity_engine'] == 'verified'


# -------------------------- (4) hash fijado y archivo modificado
def test_hash_fijado_motor_modificado_es_mismatch(monkeypatch):
    binary = _fake_binary()
    voice = _fake_voice()
    _pin_todo(monkeypatch, binary, voice)
    assert piper_status()['integrity'] == 'verified'
    # Se modifica el binario tras instalarse: solo el motor cambia.
    binary.write_bytes(b'MZ-modificado')
    estado = piper_status()
    assert estado['integrity_engine'] == 'mismatch'
    assert estado['integrity_voices'] == 'verified'
    assert estado['integrity'] == 'mismatch'
    assert estado['sha256_verified'] is False
    assert 'no coincide' in estado['integrity_note']


def test_hash_fijado_voz_modificada_es_mismatch(monkeypatch):
    binary = _fake_binary()
    voice = _fake_voice()
    _pin_todo(monkeypatch, binary, voice)
    # Se modifica solo el .onnx (mismo tamaño, otro contenido): la voz
    # es 'mismatch' y el motor sigue 'verified'.
    voice.write_bytes(b'y' * PIPER_VOICE['size_bytes'])
    estado = piper_status()
    assert estado['integrity_engine'] == 'verified'
    assert estado['integrity_voices'] == 'mismatch'
    assert estado['integrity'] == 'mismatch'
    assert estado['sha256_verified'] is False


def test_hash_fijado_json_modificado_es_mismatch(monkeypatch):
    # El .json también cuenta: modificarlo invalida la voz aunque el
    # .onnx siga intacto.
    binary = _fake_binary()
    voice = _fake_voice()
    _pin_todo(monkeypatch, binary, voice)
    json_file = piper.PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    json_file.write_bytes(b'y' * PIPER_VOICE['json_size_bytes'])
    estado = piper_status()
    assert estado['integrity_engine'] == 'verified'
    assert estado['integrity_voices'] == 'mismatch'
    assert estado['integrity'] == 'mismatch'


# ----------------- (5) un componente instalado y el otro no
def test_solo_motor_instalado_estados_independientes(monkeypatch):
    binary = _fake_binary()
    monkeypatch.setitem(piper.PIPER_PINNED_SHA256,
                        piper.PIPER_ASSET_NAME, _sha256(binary))
    estado = piper_status()
    assert estado['binary_installed'] is True
    assert estado['installed'] is False
    assert estado['integrity_engine'] == 'verified'
    assert estado['integrity_voices'] == 'missing'
    assert estado['integrity'] == 'partial'
    assert estado['sha256_verified'] is False


def test_solo_voz_instalada_estados_independientes(monkeypatch):
    voice = _fake_voice()
    json_file = piper.PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_URL, _sha256(voice))
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_JSON_URL, _sha256(json_file))
    estado = piper_status()
    assert estado['installed'] is True
    assert estado['binary_installed'] is False
    assert estado['integrity_voices'] == 'verified'
    assert estado['integrity_engine'] == 'missing'
    assert estado['integrity'] == 'partial'
    assert estado['sha256_verified'] is False


def test_solo_motor_instalado_sin_hashes_no_hereda_nada(monkeypatch):
    # Sin hashes fijados: el motor instalado es 'unverified' y la voz
    # ausente 'missing' (antes ambas decían 'unverified' por la variable
    # conjunta del frontend y por el estado general).
    _fake_binary()
    estado = piper_status()
    assert estado['integrity_engine'] == 'unverified'
    assert estado['integrity_voices'] == 'missing'


def test_voz_sin_json_es_missing_aunque_el_onnx_este(monkeypatch):
    # La voz son dos archivos: sin el .json, la voz está incompleta y es
    # 'missing', aunque el .onnx esté instalado (y verificado).
    voice = _fake_voice()
    json_file = piper.PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    json_file.unlink()
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256,
                        PIPER_VOICE_URL, _sha256(voice))
    estado = piper_status()
    assert estado['installed'] is False
    assert estado['integrity_voices'] == 'missing'


# ------------------------------------------------------- helper por archivo
def test_integrity_of_file_cubre_los_cuatro_estados(tmp_path):
    assert _integrity_of_file(None) == 'missing'
    assert _integrity_of_file(tmp_path / 'no-existe.exe') == 'missing'
    target = tmp_path / 'archivo.bin'
    target.write_bytes(b'contenido')
    assert _integrity_of_file(target) == 'unverified'
    assert _integrity_of_file(target, _sha256(target)) == 'verified'
    assert _integrity_of_file(target, '0' * 64) == 'mismatch'


# ------------------------------------------------------------- Settings.jsx
def test_settings_sin_variable_conjunta_cada_insignia_su_componente():
    # Comprobación estática del arreglo del frontend: ya no existe la
    # variable conjunta y cada insignia depende solo de su componente.
    settings = Path(piper.__file__).parent.parent / 'ui' / 'react' / 'src' \
        / 'pages' / 'Settings.jsx'
    texto = settings.read_text(encoding='utf-8')
    assert 'piperInstalada' not in texto
    assert 'motorInstalado' in texto
    assert 'vozInstalada' in texto
    assert 'motorInstalado ? data?.tts?.integrity_engine' in texto
    assert 'vozInstalada ? data?.tts?.integrity_voices' in texto
    assert "valor={motorInstalado ? data?.tts?.integrity_engine : 'missing'}" in texto
    assert "valor={vozInstalada ? data?.tts?.integrity_voices : 'missing'}" in texto
    # La insignia distingue los cuatro estados por componente.
    assert "'missing'" in texto and "'mismatch'" in texto
    assert 'No instalado' in texto
    assert 'No coincide' in texto
    # El puente sigue pasando los campos por componente (test_ui.py los
    # exige por nombre en este mismo archivo).
    assert 'integrity_engine' in texto
    assert 'integrity_voices' in texto
    assert 'integrity_note' in texto
