"""Integridad Whisper: hash real del modelo + registro de instalación — [1.6.5 agente D].

Hallazgo (REAL, verificado contra `services/voice.py:266-287`): el campo
`sha256_verified` de `voice_status()` era `entry['sha256'] is not None`:
solo comprobaba que el CATÁLOGO contiene un hash, sin calcular jamás el
SHA-256 del modelo instalado. Un modelo modificado tras instalarse seguía
diciendo que estaba verificado. Lo mismo valía para el ejecutable
whisper.cpp, que ni siquiera tiene hash fijado (su zip cambia con cada
build) y cuyo `.sha256` junto al binario nunca se volvía a leer.

Arreglo: `voice_status()` ahora calcula el SHA-256 real del modelo
instalado y lo compara con el hash publicado por HuggingFace
(`integrity_model`); `sha256_verified` solo es True si coincide y el
binario no ha cambiado según el registro de instalación. El binario y el
modelo se comparan además contra el registro de instalación
(`tamper_model` / `tamper_binary`: 'verified' = sin cambios desde la
instalación, 'mismatch' = cambió, 'unverified' = sin registro,
'missing' = ausente), el mismo registro que usa Piper
(`services/voice.py`, encabezado del registro). El campo
`sha256_verified` de `voice_catalog_entries()` NO se toca: ahí es una
declaración del catálogo («el origen publicó un hash»), no una
verificación del archivo instalado.

Todo con mocks: no se descarga el binario ni el modelo ni se ejecuta
whisper.cpp. Cuando un test necesita un hash «publicado» que coincida, se
fija el SHA-256 real del archivo falso creado aquí (simula que el origen
lo publicó): nunca se inventa un hash para un archivo real.
"""
import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest

import services.voice as voice
from services.downloader import Installer
from services.voice import (
    VOICE_MODELS,
    _sha256_file,
    install_voice_binary,
    install_voice_model,
    voice_status,
)


@pytest.fixture(autouse=True)
def _limpiar_voz_y_registro():
    """Cada test empieza sin modelo ni binario ni registro: las pruebas
    comparten el `MATEO_HOME` temporal de `conftest.py`."""
    shutil.rmtree(voice.VOICE_DIR, ignore_errors=True)
    for name in voice.WHISPER_BIN_NAMES:
        (voice.USER_RUNTIME / name).unlink(missing_ok=True)
        (voice.USER_RUNTIME / (name + '.sha256')).unlink(missing_ok=True)
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)
    yield
    shutil.rmtree(voice.VOICE_DIR, ignore_errors=True)
    for name in voice.WHISPER_BIN_NAMES:
        (voice.USER_RUNTIME / name).unlink(missing_ok=True)
        (voice.USER_RUNTIME / (name + '.sha256')).unlink(missing_ok=True)
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)


def _fake_model(monkeypatch, content=b'x' * 8):
    monkeypatch.setitem(VOICE_MODELS['tiny'], 'min_bytes', 4)
    target = voice.voice_model_path('tiny')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def _fake_binary(name='whisper-cli.exe'):
    target = voice.USER_RUNTIME / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'MZ')
    return target


def _pin_modelo_falso(monkeypatch, target):
    """Simula que el origen publicó el hash del archivo falso instalado."""
    monkeypatch.setitem(VOICE_MODELS['tiny'], 'sha256', _sha256_file(target))


# ------------------------------------------- el hallazgo: antes mentía
def test_sin_instalar_sha256_verified_es_falso():
    # Regresión del hallazgo: antes `sha256_verified` era True siempre
    # (el catálogo contiene un hash) aunque no hubiera nada instalado.
    estado = voice_status()
    assert estado['sha256_verified'] is False
    assert estado['integrity_model'] == 'missing'
    assert estado['integrity_binary'] == 'missing'
    assert estado['tamper_model'] == 'missing'
    assert estado['tamper_binary'] == 'missing'
    assert estado['installed'] is False
    assert estado['ready'] is False


def test_modelo_con_contenido_distinto_al_hash_publicado_es_mismatch(monkeypatch):
    # El catálogo trae el hash real publicado (be07e0...), pero el archivo
    # falso no es el modelo real: su hash no coincide y eso se detecta.
    _fake_model(monkeypatch)
    _fake_binary()
    estado = voice_status()
    assert estado['integrity_model'] == 'mismatch'
    assert estado['sha256_verified'] is False
    assert 'no coincide' in estado['integrity_note']


def test_modelo_con_hash_publicado_simulado_intacto_es_verified(monkeypatch):
    target = _fake_model(monkeypatch)
    _pin_modelo_falso(monkeypatch, target)
    estado = voice_status()
    assert estado['integrity_model'] == 'verified'
    assert estado['sha256_verified'] is True
    assert 'verificado contra el SHA-256 publicado' in estado['integrity_note']


def test_modelo_verificado_pero_modificado_despues_es_mismatch(monkeypatch):
    target = _fake_model(monkeypatch)
    _pin_modelo_falso(monkeypatch, target)
    assert voice_status()['sha256_verified'] is True
    target.write_bytes(b'y' * 8)
    estado = voice_status()
    assert estado['integrity_model'] == 'mismatch'
    assert estado['sha256_verified'] is False


# --------------------------------------- binario: registro de instalación
def test_binario_sin_hash_publicado_solo_tamper(monkeypatch):
    # El binario no tiene hash publicado: su integridad es 'unverified'
    # (o 'missing'), nunca 'verified' por el fabricante.
    _fake_model(monkeypatch)
    _fake_binary()
    estado = voice_status()
    assert estado['integrity_binary'] == 'unverified'
    assert estado['tamper_binary'] == 'unverified'


def test_binario_modificado_tras_instalar_es_mismatch_e_invalida_verificacion(monkeypatch):
    target = _fake_model(monkeypatch)
    _pin_modelo_falso(monkeypatch, target)
    binary = _fake_binary()
    assert voice.registrar_instalacion('whisper-model-tiny', target)
    assert voice.registrar_instalacion('whisper-engine', binary)
    assert voice_status()['sha256_verified'] is True
    assert voice_status()['tamper_binary'] == 'verified'
    binary.write_bytes(b'MZ-modificado')
    estado = voice_status()
    assert estado['tamper_binary'] == 'mismatch'
    assert estado['tamper_model'] == 'verified'
    # El modelo sigue intacto, pero el conjunto ya no se da por verificado.
    assert estado['sha256_verified'] is False
    assert 'cambió desde su instalación' in estado['integrity_note']


def test_modelo_registrado_sin_cambios_tamper_verified(monkeypatch):
    target = _fake_model(monkeypatch)
    _fake_binary()
    assert voice.registrar_instalacion('whisper-model-tiny', target)
    estado = voice_status()
    assert estado['tamper_model'] == 'verified'
    # Sin hash publicado que coincida (contenido falso), el modelo sigue
    # en 'mismatch' contra el catálogo: el registro no lo blanquea.
    assert estado['integrity_model'] == 'mismatch'
    assert estado['sha256_verified'] is False


def test_modelo_borrado_tras_instalar_es_missing(monkeypatch):
    target = _fake_model(monkeypatch)
    assert voice.registrar_instalacion('whisper-model-tiny', target)
    target.unlink()
    estado = voice_status()
    assert estado['tamper_model'] == 'missing'
    assert estado['integrity_model'] == 'missing'


def test_registro_alterado_no_es_confiable(monkeypatch):
    target = _fake_model(monkeypatch)
    _pin_modelo_falso(monkeypatch, target)
    binary = _fake_binary()
    assert voice.registrar_instalacion('whisper-model-tiny', target)
    assert voice.registrar_instalacion('whisper-engine', binary)
    assert voice_status()['tamper_model'] == 'verified'
    data = json.loads(voice.INTEGRITY_REGISTRY_PATH.read_text(encoding='utf-8'))
    data['entries']['whisper-engine']['sha256'] = '0' * 64
    voice.INTEGRITY_REGISTRY_PATH.write_text(json.dumps(data), encoding='utf-8')
    estado = voice_status()
    assert estado['registry_trusted'] is False
    assert estado['tamper_model'] == 'unverified'
    assert estado['tamper_binary'] == 'unverified'
    assert 'no es confiable' in estado['integrity_note']


# --------------------------------------- la instalación registra de verdad
def test_install_voice_model_registra_el_modelo(monkeypatch):
    def descarga_falsa(self, url, target, label, expected_sha256=None):
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(b'x' * 8)
        return Path(target)

    monkeypatch.setattr(Installer, '_download', descarga_falsa)
    monkeypatch.setitem(VOICE_MODELS['tiny'], 'min_bytes', 4)
    target = install_voice_model('tiny')
    assert target.is_file()
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert entries['whisper-model-tiny']['sha256'] == _sha256_file(target)
    assert voice_status()['tamper_model'] == 'verified'


def test_install_voice_binary_registra_el_exe(monkeypatch):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('whisper-cli.exe', b'MZ-falso')
    datos = buffer.getvalue()
    digest = hashlib.sha256(datos).hexdigest()

    class Respuesta:
        # `requests.Response` es gestor de contexto: `_find_whisper_assets`
        # la abre con `with` (stream + cierre garantizado).
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def raise_for_status(self):
            return None

        headers = {}

        def iter_content(self, chunk_size=65536):
            import json as _json
            yield _json.dumps(self.json()).encode('utf-8')

        def json(self):
            return [{'assets': [{'name': 'whisper-bin-x64.zip',
                                 'browser_download_url': 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip',
                                 'size': len(datos),
                                 'digest': 'sha256:' + digest}]}]

    def descarga_falsa(self, url, target, label, expected_sha256=None):
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(datos)
        return Path(target)

    monkeypatch.setattr(voice.requests, 'get', lambda *a, **k: Respuesta())
    monkeypatch.setattr(Installer, '_download', descarga_falsa)
    target = install_voice_binary()
    assert target.is_file()
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert entries['whisper-engine']['sha256'] == _sha256_file(target)
    assert entries['whisper-engine']['sha256'] != digest  # el del exe, no el del zip
    assert voice_status()['tamper_binary'] == 'verified'
