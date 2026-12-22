"""Detección de cambios en Piper vía registro de instalación — [1.6.5 agente D].

Hallazgo (REAL, verificado contra `services/piper_tts.py`): con los
diccionarios de hashes fijados vacíos, `piper_status()` nunca calculaba el
SHA-256 de los archivos instalados y tampoco leía los `.sha256` que la
instalación escribe junto a cada archivo: un `piper.exe` modificado tras
instalarse seguía diciendo 'unverified', igual que uno intacto.

Arreglo: al instalar, el instalador registra el SHA-256 real y el tamaño
de cada archivo en `DATA/integrity/install-records.json` (carpeta de datos,
separada del runtime; checksum propio; permisos restringidos). El estado
ahora distingue dos cosas con campos distintos:
  · `integrity_*` / `sha256_verified`: verificación contra el FABRICANTE
    (hash publicado). Con los diccionarios vacíos sigue en 'unverified' /
    False aunque nada haya cambiado: un hash calculado localmente nunca se
    presenta como verificación contra el fabricante.
  · `tamper_*`: detección de CAMBIOS contra el registro de instalación
    ('verified' = sin cambios desde la instalación, 'mismatch' = cambió,
    'unverified' = sin registro, 'missing' = el archivo ya no está).

Todo con mocks: no se descarga el binario ni la voz ni se ejecuta
piper.exe. Los hashes del registro son los SHA-256 reales de los archivos
falsos creados aquí.
"""
import json
import os
import shutil
import stat
from pathlib import Path

import pytest

import services.piper_tts as piper
import services.voice as voice
from services.piper_tts import (
    PIPER_VOICE,
    PIPER_VOICE_JSON_URL,
    PIPER_VOICE_URL,
    _sha256_file,
    install_piper_binary,
    install_piper_voice,
    piper_status,
)


@pytest.fixture(autouse=True)
def _limpiar_piper_y_registro():
    """Cada test empieza sin Piper instalado y sin registro: las pruebas
    comparten el `MATEO_HOME` temporal de `conftest.py` y un registro de
    un test anterior mentiría en el siguiente (sus entradas apuntarían a
    archivos de otro test)."""
    for folder in (piper.PIPER_DIR, piper.PIPER_VOICE_DIR):
        shutil.rmtree(folder, ignore_errors=True)
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)
    yield
    for folder in (piper.PIPER_DIR, piper.PIPER_VOICE_DIR):
        shutil.rmtree(folder, ignore_errors=True)
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)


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


def _registrar_todo():
    binary = _fake_binary()
    voice_file = _fake_voice()
    json_file = piper.PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    assert voice.registrar_instalacion('piper-engine', binary)
    assert voice.registrar_instalacion('piper-voice-onnx', voice_file)
    assert voice.registrar_instalacion('piper-voice-json', json_file)
    return binary, voice_file, json_file


# ------------------------------------------- sin registro: nada cambia (hoy)
def test_instalados_sin_registro_tamper_unverified_no_mismatch():
    # El comportamiento visible hoy: instalados antes de la 1.6.5 (sin
    # registro) siguen diciendo 'unverified' en los dos ejes, no 'mismatch'
    # ni 'verified': no hay nada con lo que comparar.
    _fake_binary()
    _fake_voice()
    estado = piper_status()
    assert estado['integrity_engine'] == 'unverified'
    assert estado['integrity_voices'] == 'unverified'
    assert estado['integrity'] == 'unverified'
    assert estado['sha256_verified'] is False
    assert estado['tamper_engine'] == 'unverified'
    assert estado['tamper_voices'] == 'unverified'
    assert estado['registry_trusted'] is True
    assert 'Sin SHA-256 publicado' in estado['integrity_note']


def test_sin_instalar_tamper_missing():
    estado = piper_status()
    assert estado['tamper_engine'] == 'missing'
    assert estado['tamper_voices'] == 'missing'


# --------------------------------- con registro: sin cambios tras instalar
def test_registrados_sin_cambios_tamper_verified_pero_no_fabricante():
    # La distinción expresa: nada cambió desde la instalación (tamper
    # 'verified'), pero la verificación contra el FABRICANTE sigue en
    # 'unverified' / False —el hash local no se presenta como verificación
    # del origen— y la nota lo dice.
    _registrar_todo()
    estado = piper_status()
    assert estado['tamper_engine'] == 'verified'
    assert estado['tamper_voices'] == 'verified'
    assert estado['integrity_engine'] == 'unverified'
    assert estado['integrity_voices'] == 'unverified'
    assert estado['integrity'] == 'unverified'
    assert estado['sha256_verified'] is False
    assert 'no es una verificación contra el fabricante' in estado['integrity_note']


def test_registro_guarda_hash_y_tamano_reales():
    binary, voice_file, _json = _registrar_todo()
    data = json.loads(voice.INTEGRITY_REGISTRY_PATH.read_text(encoding='utf-8'))
    assert data['version'] == 1
    assert 'checksum' in data
    entrada = data['entries']['piper-engine']
    assert entrada['sha256'] == _sha256_file(binary)
    assert entrada['size'] == binary.stat().st_size
    assert entrada['path'] == str(binary.resolve())
    assert data['entries']['piper-voice-onnx']['sha256'] == _sha256_file(voice_file)
    # El registro vive en la carpeta de datos, no junto a los archivos.
    assert voice.INTEGRITY_REGISTRY_PATH.parent != piper.PIPER_DIR
    assert voice.INTEGRITY_REGISTRY_PATH.parent != piper.PIPER_VOICE_DIR


@pytest.mark.skipif(os.name == 'nt', reason='Los permisos POSIX no aplican en Windows')
def test_registro_con_permisos_restringidos():
    _registrar_todo()
    assert stat.S_IMODE(voice.INTEGRITY_REGISTRY_PATH.stat().st_mode) == 0o600
    assert stat.S_IMODE(voice.INTEGRITY_REGISTRY_DIR.stat().st_mode) == 0o700


# --------------------------------------- con registro: archivo modificado
def test_motor_modificado_tras_instalar_es_mismatch_solo_en_tamper():
    binary, _voice_file, _json = _registrar_todo()
    assert piper_status()['tamper_engine'] == 'verified'
    binary.write_bytes(b'MZ-modificado')
    estado = piper_status()
    assert estado['tamper_engine'] == 'mismatch'
    assert estado['tamper_voices'] == 'verified'
    # El eje del fabricante no cambia: sigue sin haber hash publicado.
    assert estado['integrity_engine'] == 'unverified'
    assert estado['integrity'] == 'unverified'
    assert estado['sha256_verified'] is False
    assert 'cambió desde su instalación' in estado['integrity_note']
    assert 'no coincide' in estado['integrity_note']


def test_voz_modificada_mismo_tamano_es_mismatch():
    _binary, voice_file, _json = _registrar_todo()
    voice_file.write_bytes(b'y' * PIPER_VOICE['size_bytes'])
    estado = piper_status()
    assert estado['tamper_engine'] == 'verified'
    assert estado['tamper_voices'] == 'mismatch'
    assert estado['sha256_verified'] is False


def test_json_modificado_es_mismatch_en_voz():
    _binary, _voice_file, json_file = _registrar_todo()
    json_file.write_bytes(b'y' * PIPER_VOICE['json_size_bytes'])
    estado = piper_status()
    assert estado['tamper_engine'] == 'verified'
    assert estado['tamper_voices'] == 'mismatch'


def test_archivo_borrado_tras_instalar_es_missing():
    binary, _voice_file, _json = _registrar_todo()
    binary.unlink()
    estado = piper_status()
    assert estado['tamper_engine'] == 'missing'
    assert estado['integrity_engine'] == 'missing'
    assert estado['tamper_voices'] == 'verified'


# --------------------------------------- registro alterado: no confiable
def test_registro_alterado_sin_recalcular_checksum_no_es_confiable():
    _registrar_todo()
    assert piper_status()['tamper_engine'] == 'verified'
    # Se altera una entrada SIN recalcular el checksum: el registro entero
    # deja de ser confiable y ningún tamper puede decir 'verified'.
    data = json.loads(voice.INTEGRITY_REGISTRY_PATH.read_text(encoding='utf-8'))
    data['entries']['piper-engine']['sha256'] = '0' * 64
    voice.INTEGRITY_REGISTRY_PATH.write_text(json.dumps(data), encoding='utf-8')
    estado = piper_status()
    assert estado['registry_trusted'] is False
    assert estado['tamper_engine'] == 'unverified'
    assert estado['tamper_voices'] == 'unverified'
    assert 'no es confiable' in estado['integrity_note']


def test_registro_con_json_corrupto_no_es_confiable():
    _registrar_todo()
    voice.INTEGRITY_REGISTRY_PATH.write_text('{esto no es json', encoding='utf-8')
    estado = piper_status()
    assert estado['registry_trusted'] is False
    assert estado['tamper_engine'] == 'unverified'
    assert estado['tamper_voices'] == 'unverified'


def test_registro_reescrito_por_atacante_conoce_el_esquema_limite():
    # LÍMITE HONESTO documentado: un atacante que conoce el esquema puede
    # modificar el exe Y reescribir el registro con el hash nuevo (con su
    # checksum recalculado, incluido el flag `acl_protected` de la 1.6.6)
    # y el registro lo aceptaría como 'verified'.
    # El registro NO es una firma del fabricante: solo caza a quien toca
    # el archivo sin tocar el registro (ver los tests de mismatch).
    binary, _voice_file, _json = _registrar_todo()
    binary.write_bytes(b'MZ-modificado-por-atacante')
    data = json.loads(voice.INTEGRITY_REGISTRY_PATH.read_text(encoding='utf-8'))
    data['entries']['piper-engine']['sha256'] = _sha256_file(binary)
    data['entries']['piper-engine']['size'] = binary.stat().st_size
    data['checksum'] = voice._checksum_registro(
        {'version': 1, 'entries': data['entries'],
         'acl_protected': data.get('acl_protected', True)})
    voice.INTEGRITY_REGISTRY_PATH.write_text(json.dumps(data), encoding='utf-8')
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True  # el checksum cuadra: el registro no lo caza
    assert piper_status()['tamper_engine'] == 'verified'


# --------------------------- hash fijado + registro: el fijado manda
def test_hash_fijado_verificado_y_registro_de_acuerdo(monkeypatch):
    binary, voice_file, json_file = _registrar_todo()
    monkeypatch.setitem(piper.PIPER_PINNED_SHA256, piper.PIPER_ASSET_NAME,
                        _sha256_file(binary))
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256, PIPER_VOICE_URL,
                        _sha256_file(voice_file))
    monkeypatch.setitem(piper.PIPER_VOICE_PINNED_SHA256, PIPER_VOICE_JSON_URL,
                        _sha256_file(json_file))
    estado = piper_status()
    assert estado['integrity'] == 'verified'
    assert estado['sha256_verified'] is True
    assert estado['tamper_engine'] == 'verified'
    assert estado['tamper_voices'] == 'verified'


# --------------------------------------- la instalación registra de verdad
class _FakeInstaller:
    """Instalador falso (igual que en test_piper_tts.py): `_download`
    escribe bytes y `_safe_extract` copia un árbol ya preparado."""

    def __init__(self, download_size=None, extract_tree=None):
        self.download_size = download_size
        self.extract_tree = extract_tree or {}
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

    def _safe_extract(self, archive, destination):
        for name, content in self.extract_tree.items():
            target = Path(destination) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)


def test_install_piper_voice_registra_onnx_y_json(monkeypatch):
    sizes = {PIPER_VOICE['file']: PIPER_VOICE['size_bytes'],
             PIPER_VOICE['json_file']: PIPER_VOICE['json_size_bytes']}
    install_piper_voice(_FakeInstaller(download_size=sizes))
    estado = piper_status()
    assert estado['tamper_voices'] == 'verified'
    assert estado['tamper_engine'] == 'missing'  # sin binario, no hay registro
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert 'piper-voice-onnx' in entries
    assert 'piper-voice-json' in entries
    assert 'piper-engine' not in entries


def test_install_piper_binary_registra_el_exe(monkeypatch):
    class _Resp:
        def raise_for_status(self):
            pass

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        headers = {}

        def iter_content(self, chunk_size=65536):
            import json as _json
            yield _json.dumps(self.json()).encode('utf-8')

        def json(self):
            return [{'tag_name': '2023.11.14-2', 'assets': [
                {'name': 'piper_windows_amd64.zip',
                 'browser_download_url': 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip',
                 'size': piper.PIPER_ZIP_SIZE_BYTES},
            ]}]

    monkeypatch.setattr(piper.requests, 'get', lambda *a, **k: _Resp())
    installer = _FakeInstaller(
        download_size=piper.PIPER_ZIP_SIZE_BYTES,
        extract_tree={'piper.exe': b'MZ',
                      'espeak-ng-data/en_dict': b'datos'})
    target = install_piper_binary(installer)
    assert target.is_file()
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert entries['piper-engine']['sha256'] == _sha256_file(target)
    # Y el estado lo refleja: el exe instalado no ha cambiado.
    assert piper_status()['tamper_engine'] == 'verified'


def test_install_fallida_no_registra_nada(monkeypatch):
    # Un .json con tamaño distinto aborta la instalación: no debe quedar
    # ningún registro de una voz que no se instaló.
    with pytest.raises(RuntimeError, match='incompleta o manipulada'):
        install_piper_voice(_FakeInstaller(download_size=1000))
    entries, _confiable = voice._cargar_registro_instalacion()
    assert entries == {}
    assert piper_status()['tamper_voices'] == 'missing'
