"""Voz natural con Piper TTS local — [1.6.0 voz].

Todo con mocks: no se descarga el binario (~21 MB) ni la voz (~60 MB),
ni se ejecuta piper.exe ni suena ningún audio real. Lo que se comprueba
es el contrato: catálogo honesto (voz, tamaños y licencia verificados),
errores claros sin binario/voz, síntesis con el ejecutable mockeado,
reproducción con reproductor mockeado, instalación con instalador falso
y verificación de origen + tamaño exacto.
"""
import re
import subprocess
import wave
from pathlib import Path

import pytest

import services.piper_tts as piper
import services.voice as voice
from services.piper_tts import (
    PIPER_VOICE,
    PIPER_VOICE_URL,
    PIPER_ZIP_SIZE_BYTES,
    PiperNotInstalled,
    _check_piper_voice_file,
    _find_piper_assets,
    _verify_piper_zip,
    install_piper_binary,
    install_piper_voice,
    piper_binary_path,
    piper_status,
    piper_voice_path,
    speak_piper,
    synthesize,
)


import shutil


@pytest.fixture(autouse=True)
def _limpiar_piper():
    """Cada test empieza sin Piper instalado: las pruebas comparten el
    `MATEO_HOME` temporal de `conftest.py` y un binario/voz falsos de un
    test anterior mentirían en el siguiente. [1.6.5 agente D] También se
    borra el registro de instalación: las instalaciones de estos tests
    registran sus archivos falsos y un registro viejo mentiría sobre los
    archivos falsos del test siguiente."""
    for folder in (piper.PIPER_DIR, piper.PIPER_VOICE_DIR):
        shutil.rmtree(folder, ignore_errors=True)
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)
    yield
    for folder in (piper.PIPER_DIR, piper.PIPER_VOICE_DIR):
        shutil.rmtree(folder, ignore_errors=True)
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)


def _fake_voice(monkeypatch, onnx_size=None, json_size=None):
    """Crea una voz falsa con los tamaños declarados (o los que se pidan)."""
    target = piper.PIPER_VOICE_DIR / PIPER_VOICE['file']
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'x' * (onnx_size if onnx_size is not None
                               else PIPER_VOICE['size_bytes']))
    json_target = piper.PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    # El .json se comprueba al byte: escribir con el tamaño exacto.
    size = json_size if json_size is not None else PIPER_VOICE['json_size_bytes']
    json_target.write_bytes(b'x' * size)
    return target


def _fake_binary(monkeypatch):
    target = piper.PIPER_DIR / 'piper.exe'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'MZ')
    return target


def _write_wav(path):
    """WAV mínimo válido (0,5 s de silencio a 22.050 Hz)."""
    with wave.open(str(path), 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(22050)
        handle.writeframes(b'\x00\x00' * 11025)


def _ok_run(calls=None):
    """Runner mockeado que escribe un WAV válido en --output_file."""
    def run(cmd, **kwargs):
        if calls is not None:
            calls.append((cmd, kwargs.get('input')))
        out = Path(cmd[cmd.index('--output_file') + 1])
        _write_wav(out)
        return subprocess.CompletedProcess(args=cmd, returncode=0,
                                           stdout='', stderr='')
    return run


class _FakePlayer:
    """Reproductor mockeado: registra qué se reprodujo y si se paró."""

    def __init__(self):
        self.played = []
        self.stopped = 0

    def play(self, path):
        self.played.append(str(path))

    def stop(self):
        self.stopped += 1


class _FakeInstaller:
    """Instalador falso: `_download` escribe bytes y `_safe_extract`
    copia un árbol ya preparado. Nunca toca la red."""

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
            # El .json real es JSON válido con audio.sample_rate: se escribe
            # uno mínimo y se rellena con espacios hasta el tamaño exacto
            # (el espacio en blanco al final sigue siendo JSON válido).
            import json as _json
            content = _json.dumps({'audio': {'sample_rate': 22050},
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


# ------------------------------------------------------------------ catálogo
def test_catalogo_piper_declara_la_voz_mexicana():
    assert PIPER_VOICE['id'] == 'es_MX-claude-high'
    assert PIPER_VOICE['repo'] == 'rhasspy/piper-voices'
    assert PIPER_VOICE['tag'] == 'v1.0.0'
    assert PIPER_VOICE['file'] == 'es_MX-claude-high.onnx'
    assert PIPER_VOICE['json_file'] == 'es_MX-claude-high.onnx.json'
    # Española de México, no peninsular: Mateo es de México.
    assert PIPER_VOICE['file'].startswith('es_MX-')
    assert 'es_ES' not in PIPER_VOICE['file']
    # Licencias: la voz es Apache-2.0 y Piper (el motor) es MIT.
    assert PIPER_VOICE['license'] == 'Apache-2.0'
    assert piper.PIPER_LICENSE == 'MIT'


def test_catalogo_piper_tamanos_verificados_por_head():
    # Tamaños verificados por HEAD a HuggingFace el 2026-12-03
    # (X-Linked-Size / Content-Length del destino final).
    assert PIPER_VOICE['size_bytes'] == 63_122_309
    assert PIPER_VOICE['json_size_bytes'] == 4_963
    assert PIPER_VOICE['size_gb'] == 0.06
    assert PIPER_VOICE['min_bytes'] < PIPER_VOICE['size_bytes']
    # El binario: tamaño del asset en la release 2023.11.14-2 de GitHub.
    assert PIPER_ZIP_SIZE_BYTES == 22_477_236
    assert PIPER_ZIP_SIZE_BYTES == piper.PIPER_ZIP_SIZE_BYTES


def test_catalogo_piper_sin_sha256_publicado_documentado():
    # No hay hash publicado por el origen (ver el encabezado de
    # `services/piper_tts.py`): el estado lo dice claro en vez de
    # inventar un hash o fingir que está verificado.
    assert piper_status()['sha256_verified'] is False
    assert PIPER_VOICE_URL.startswith(
        'https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/'
        'es/es_MX/claude/high/')


# -------------------------------------------------------------------- estado
def test_piper_status_sin_instalar_no_miente():
    estado = piper_status()
    assert estado['installed'] is False
    assert estado['binary_installed'] is False
    assert estado['ready'] is False
    assert estado['id'] == 'es_MX-claude-high'
    assert estado['sha256_verified'] is False


def test_piper_status_con_voz_y_binario_listo(monkeypatch):
    _fake_voice(monkeypatch)
    _fake_binary(monkeypatch)
    estado = piper_status()
    assert estado['installed'] is True
    assert estado['binary_installed'] is True
    assert estado['ready'] is True
    assert estado['binary_path'].endswith('piper.exe')


def test_piper_status_voz_incompleta_no_es_lista(monkeypatch):
    # Un .onnx truncado (por debajo de min_bytes) no cuenta como instalado.
    _fake_voice(monkeypatch, onnx_size=1024)
    _fake_binary(monkeypatch)
    assert piper_status()['ready'] is False
    assert piper_status()['installed'] is False


def test_piper_status_sin_json_no_es_lista(monkeypatch):
    # Piper necesita el .onnx.json además del .onnx: sin él no arranca.
    target = piper.PIPER_VOICE_DIR / PIPER_VOICE['file']
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'x' * PIPER_VOICE['size_bytes'])
    _fake_binary(monkeypatch)
    assert piper_status()['installed'] is False


# ------------------------------------------------------------------ síntesis
def test_synthesize_ok_con_binario_mockeado(monkeypatch, tmp_path):
    _fake_voice(monkeypatch)
    _fake_binary(monkeypatch)
    calls = []
    out = tmp_path / 'salida.wav'
    result = synthesize('Hola MATEO, ¿qué tal?', out, _runner=_ok_run(calls))
    assert result == out
    assert out.is_file() and out.stat().st_size > 44
    cmd, stdin_text = calls[0]
    assert cmd[0].endswith('piper.exe')
    assert '--model' in cmd
    assert cmd[cmd.index('--model') + 1].endswith('es_MX-claude-high.onnx')
    assert cmd[cmd.index('--output_file') + 1] == str(out)
    assert 'Hola MATEO' in stdin_text


def test_synthesize_limpia_markdown_antes_de_leer(monkeypatch, tmp_path):
    _fake_voice(monkeypatch)
    _fake_binary(monkeypatch)
    calls = []
    out = tmp_path / 'salida.wav'
    synthesize('Mira **esto** ```print(1)``` fin', out, _runner=_ok_run(calls))
    _, stdin_text = calls[0]
    assert '**' not in stdin_text
    assert 'print' not in stdin_text
    assert 'fin' in stdin_text


def test_synthesize_sin_binario_da_error_claro(monkeypatch, tmp_path):
    _fake_voice(monkeypatch)
    out = tmp_path / 'salida.wav'
    with pytest.raises(PiperNotInstalled, match='Piper'):
        synthesize('Hola', out, _runner=_ok_run())


def test_synthesize_sin_voz_da_error_claro(monkeypatch, tmp_path):
    _fake_binary(monkeypatch)
    out = tmp_path / 'salida.wav'
    with pytest.raises(PiperNotInstalled, match='Piper'):
        synthesize('Hola', out, _runner=_ok_run())


def test_synthesize_texto_vacio_no_ejecuta_nada(monkeypatch):
    def _no_run(*args, **kwargs):
        raise AssertionError('no se debe ejecutar Piper sin texto')
    with pytest.raises(ValueError):
        synthesize('   ', _runner=_no_run)


def test_synthesize_fallo_del_binario_da_error_claro(monkeypatch, tmp_path):
    _fake_voice(monkeypatch)
    _fake_binary(monkeypatch)

    def _fail_run(cmd, **kwargs):
        return subprocess.CompletedProcess(args=cmd, returncode=1,
                                           stdout='', stderr='boom')
    out = tmp_path / 'salida.wav'
    with pytest.raises(RuntimeError, match='Piper falló'):
        synthesize('Hola', out, _runner=_fail_run)


def test_synthesize_sin_wav_generado_da_error(monkeypatch, tmp_path):
    _fake_voice(monkeypatch)
    _fake_binary(monkeypatch)

    def _empty_run(cmd, **kwargs):
        return subprocess.CompletedProcess(args=cmd, returncode=0,
                                           stdout='', stderr='')
    out = tmp_path / 'salida.wav'
    with pytest.raises(RuntimeError, match='no generó ningún audio'):
        synthesize('Hola', out, _runner=_empty_run)


# --------------------------------------------------------------- hablar/parar
def test_speak_piper_sintetiza_y_reproduce_con_mocks(monkeypatch):
    _fake_voice(monkeypatch)
    _fake_binary(monkeypatch)
    calls = []
    player = _FakePlayer()
    speak_piper('Hola MATEO', _runner=_ok_run(calls), _player=player)
    assert len(calls) == 1
    assert len(player.played) == 1
    assert player.played[0].endswith('respuesta.wav')
    # El WAV temporal se borra al terminar (vive en un TemporaryDirectory).
    assert not Path(player.played[0]).exists()


def test_speak_piper_texto_vacio_no_hace_nada(monkeypatch):
    def _no_run(*args, **kwargs):
        raise AssertionError('no se debe ejecutar Piper sin texto')
    speak_piper('   ', _runner=_no_run, _player=_FakePlayer())


def test_speak_piper_sin_instalar_lanza_para_caer_a_sapi5(monkeypatch):
    with pytest.raises(PiperNotInstalled):
        speak_piper('Hola', _runner=_ok_run(), _player=_FakePlayer())


def test_stop_detiene_el_reproductor_en_curso(monkeypatch):
    player = _FakePlayer()
    piper._player = player
    try:
        piper.stop()
        assert player.stopped == 1
    finally:
        piper._player = None
        piper._stop.clear()


def test_stop_sin_nada_sonando_no_falla():
    piper._player = None
    piper._stop.clear()
    piper.stop()  # no debe lanzar excepción


# -------------------------------------------------------------- verificación
def test_verificar_zip_piper_rechaza_otro_origen(tmp_path):
    archive = tmp_path / 'piper.zip'
    archive.write_bytes(b'x' * PIPER_ZIP_SIZE_BYTES)
    asset = {'browser_download_url': 'https://ejemplo.com/piper.zip',
             'size': PIPER_ZIP_SIZE_BYTES}
    with pytest.raises(RuntimeError, match='oficial de rhasspy/piper'):
        _verify_piper_zip(archive, asset)


def test_verificar_zip_piper_rechaza_tamano_distinto(tmp_path):
    archive = tmp_path / 'piper.zip'
    archive.write_bytes(b'x' * 1000)
    asset = {'browser_download_url': 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip',
             'size': PIPER_ZIP_SIZE_BYTES}
    with pytest.raises(RuntimeError, match='incompleta o manipulada'):
        _verify_piper_zip(archive, asset)


def test_verificar_zip_piper_acepta_origen_y_tamano_exactos(tmp_path):
    archive = tmp_path / 'piper.zip'
    archive.write_bytes(b'x' * PIPER_ZIP_SIZE_BYTES)
    asset = {'browser_download_url': 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip',
             'size': PIPER_ZIP_SIZE_BYTES}
    checksum, verified = _verify_piper_zip(archive, asset)
    assert re.fullmatch(r'[0-9a-f]{64}', checksum)
    # Sin digest publicado por GitHub: solo origen y tamaño.
    assert verified is False


def test_check_voz_rechaza_otro_origen(tmp_path):
    target = tmp_path / 'es_MX-claude-high.onnx'
    target.write_bytes(b'x' * PIPER_VOICE['size_bytes'])
    with pytest.raises(RuntimeError, match='oficial de rhasspy/piper-voices'):
        _check_piper_voice_file('https://ejemplo.com/voz.onnx', target,
                                PIPER_VOICE['size_bytes'])


def test_check_voz_rechaza_tamano_distinto_y_borra(tmp_path):
    target = tmp_path / 'es_MX-claude-high.onnx'
    target.write_bytes(b'x' * 1000)
    with pytest.raises(RuntimeError, match='incompleta o manipulada'):
        _check_piper_voice_file(PIPER_VOICE_URL, target,
                                PIPER_VOICE['size_bytes'])
    assert not target.exists()


# --------------------------------------------------------------- instalación
def test_find_piper_assets_busca_el_zip_de_windows(monkeypatch):
    class _Resp:
        headers = {}

        def raise_for_status(self):
            pass

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def iter_content(self, chunk_size=65536):
            import json as _json
            datos = _json.dumps([{'tag_name': '2023.11.14-2', 'assets': [
                {'name': 'piper_linux_x86_64.tar.gz',
                 'browser_download_url': 'https://github.com/x/linux'},
                {'name': 'piper_windows_amd64.zip',
                 'browser_download_url': 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip',
                 'size': PIPER_ZIP_SIZE_BYTES},
            ]}]).encode('utf-8')
            yield datos

    monkeypatch.setattr(piper.requests, 'get', lambda *a, **k: _Resp())
    assets = _find_piper_assets()
    assert len(assets) == 1
    assert assets[0]['name'] == 'piper_windows_amd64.zip'


def test_install_piper_voice_descarga_onnx_y_json(monkeypatch):
    sizes = {PIPER_VOICE['file']: PIPER_VOICE['size_bytes'],
             PIPER_VOICE['json_file']: PIPER_VOICE['json_size_bytes']}
    installer = _FakeInstaller(download_size=sizes)
    target = install_piper_voice(installer)
    assert target.is_file()
    assert target.stat().st_size == PIPER_VOICE['size_bytes']
    json_target = piper.PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    assert json_target.stat().st_size == PIPER_VOICE['json_size_bytes']
    urls = [url for url, _ in installer.downloads]
    assert urls[0] == PIPER_VOICE_URL
    assert urls[1] == PIPER_VOICE_URL + '.json'


def test_install_piper_voice_tamano_distinto_aborta(monkeypatch):
    installer = _FakeInstaller(download_size=1000)
    with pytest.raises(RuntimeError, match='incompleta o manipulada'):
        install_piper_voice(installer)


def test_install_piper_binary_extrae_zip_completo(monkeypatch):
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
                 'size': PIPER_ZIP_SIZE_BYTES},
            ]}]

    monkeypatch.setattr(piper.requests, 'get', lambda *a, **k: _Resp())
    installer = _FakeInstaller(
        download_size=PIPER_ZIP_SIZE_BYTES,
        extract_tree={'piper.exe': b'MZ',
                      'espeak-ng-data/en_dict': b'datos',
                      'libonnxruntime.dll': b'dll'})
    target = install_piper_binary(installer)
    assert target == piper.PIPER_DIR / 'piper.exe'
    assert target.is_file()
    # El zip se extrae COMPLETO: sin espeak-ng-data Piper no arranca.
    assert (piper.PIPER_DIR / 'espeak-ng-data' / 'en_dict').is_file()
    assert (piper.PIPER_DIR / 'libonnxruntime.dll').is_file()
    # El SHA-256 real queda en un .sha256 junto al binario.
    sidecar = (piper.PIPER_DIR / 'piper.exe.sha256')
    assert sidecar.is_file()
    assert re.fullmatch(r'[0-9a-f]{64}  piper_windows_amd64.zip .*',
                        sidecar.read_text(encoding='utf-8').strip())


def test_install_piper_binary_sin_exe_aborta(monkeypatch):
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
                 'size': PIPER_ZIP_SIZE_BYTES},
            ]}]

    monkeypatch.setattr(piper.requests, 'get', lambda *a, **k: _Resp())
    installer = _FakeInstaller(download_size=PIPER_ZIP_SIZE_BYTES,
                               extract_tree={'nada.txt': b'x'})
    with pytest.raises(RuntimeError, match='no contiene piper.exe'):
        install_piper_binary(installer)


# ------------------------------------------------- S-04 / V-01 / D-01 (1.6.0)
def test_piper_status_dice_integridad_no_verificada_sin_inventar_hash():
    # No hay hash publicado por el origen: no se inventa ninguno y el
    # estado lo dice claro en vez de fingir que está verificado.
    # [1.6.4 P5] Sin nada instalado, cada componente es 'missing' (antes
    # 'unverified' aunque no hubiera nada que verificar) y el estado
    # general es 'missing': un componente ausente ya no puede heredar un
    # estado del diccionario de hashes fijados.
    assert piper.PIPER_PINNED_SHA256 == {}
    assert piper.PIPER_VOICE_PINNED_SHA256 == {}
    estado = piper_status()
    assert estado['sha256_verified'] is False
    assert estado['integrity'] == 'missing'
    assert estado['integrity_engine'] == 'missing'
    assert estado['integrity_voices'] == 'missing'
    assert 'Falta un componente' in estado['integrity_note']


def test_verificar_zip_compara_digest_publicado_por_github(tmp_path):
    archive = tmp_path / 'piper.zip'
    archive.write_bytes(b'x' * PIPER_ZIP_SIZE_BYTES)
    real = piper._sha256_file(archive)
    url = 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip'
    checksum, verified = _verify_piper_zip(
        archive, {'browser_download_url': url, 'size': PIPER_ZIP_SIZE_BYTES,
                  'digest': 'sha256:' + real})
    assert checksum == real
    assert verified is True
    # Un digest publicado que no coincide descarta el paquete.
    with pytest.raises(RuntimeError, match='integridad falló'):
        _verify_piper_zip(
            archive, {'browser_download_url': url, 'size': PIPER_ZIP_SIZE_BYTES,
                      'digest': 'sha256:' + '0' * 64})


def test_verificar_zip_compara_hash_fijado(monkeypatch, tmp_path):
    archive = tmp_path / 'piper.zip'
    archive.write_bytes(b'x' * PIPER_ZIP_SIZE_BYTES)
    real = piper._sha256_file(archive)
    url = 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip'
    asset = {'browser_download_url': url, 'size': PIPER_ZIP_SIZE_BYTES}
    monkeypatch.setitem(piper.PIPER_PINNED_SHA256, piper.PIPER_ASSET_NAME, real)
    _, verified = _verify_piper_zip(archive, asset)
    assert verified is True
    monkeypatch.setitem(piper.PIPER_PINNED_SHA256, piper.PIPER_ASSET_NAME, '0' * 64)
    with pytest.raises(RuntimeError, match='integridad falló'):
        _verify_piper_zip(archive, asset)


def test_check_voz_compara_sha256_fijado_si_lo_hay(tmp_path):
    target = tmp_path / 'es_MX-claude-high.onnx'
    target.write_bytes(b'x' * PIPER_VOICE['size_bytes'])
    real = piper._sha256_file(target)
    _check_piper_voice_file(PIPER_VOICE_URL, target, PIPER_VOICE['size_bytes'],
                            expected_sha256=real)
    assert target.is_file()
    with pytest.raises(RuntimeError, match='integridad falló'):
        _check_piper_voice_file(PIPER_VOICE_URL, target,
                                PIPER_VOICE['size_bytes'],
                                expected_sha256='0' * 64)
    assert not target.exists()


def test_check_voz_json_con_tamano_exactos_pero_invalido_se_rechaza(tmp_path):
    target = tmp_path / 'es_MX-claude-high.onnx.json'
    target.write_bytes(b'x' * PIPER_VOICE['json_size_bytes'])
    with pytest.raises(RuntimeError, match='no es un JSON válido'):
        _check_piper_voice_file(PIPER_VOICE_URL + '.json', target,
                                PIPER_VOICE['json_size_bytes'])


def test_check_voz_json_sin_sample_rate_se_rechaza(tmp_path):
    import json as _json
    target = tmp_path / 'es_MX-claude-high.onnx.json'
    content = _json.dumps({'audio': {}}).encode()
    target.write_bytes(content + b' ' * (PIPER_VOICE['json_size_bytes'] - len(content)))
    with pytest.raises(RuntimeError, match='sample_rate'):
        _check_piper_voice_file(PIPER_VOICE_URL + '.json', target,
                                PIPER_VOICE['json_size_bytes'])


def test_install_piper_voice_fallo_en_json_deja_la_voz_anterior_intacta(monkeypatch):
    sizes = {PIPER_VOICE['file']: PIPER_VOICE['size_bytes'],
             PIPER_VOICE['json_file']: PIPER_VOICE['json_size_bytes']}
    install_piper_voice(_FakeInstaller(download_size=sizes))
    onnx = piper.PIPER_VOICE_DIR / PIPER_VOICE['file']
    json_file = piper.PIPER_VOICE_DIR / PIPER_VOICE['json_file']
    antes_onnx = onnx.read_bytes()
    antes_json = json_file.read_bytes()
    # El segundo intento descarga un .json con tamaño distinto: antes el
    # .onnx nuevo ya estaba en su sitio y la voz quedaba mezclada.
    with pytest.raises(RuntimeError, match='incompleta o manipulada'):
        install_piper_voice(_FakeInstaller(download_size=1000))
    assert onnx.read_bytes() == antes_onnx
    assert json_file.read_bytes() == antes_json
    assert piper_status()['ready'] is False  # sin binario, pero la voz intacta
    assert piper_status()['installed'] is True


def test_install_piper_voice_guarda_sha256_junto_a_cada_archivo(monkeypatch):
    sizes = {PIPER_VOICE['file']: PIPER_VOICE['size_bytes'],
             PIPER_VOICE['json_file']: PIPER_VOICE['json_size_bytes']}
    install_piper_voice(_FakeInstaller(download_size=sizes))
    for name in (PIPER_VOICE['file'], PIPER_VOICE['json_file']):
        sidecar = piper.PIPER_VOICE_DIR / (name + '.sha256')
        assert sidecar.is_file()
        assert re.fullmatch(r'[0-9a-f]{64}  ' + re.escape(name),
                            sidecar.read_text(encoding='utf-8').strip())


def _github_resp(monkeypatch):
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
                 'size': PIPER_ZIP_SIZE_BYTES},
            ]}]

    monkeypatch.setattr(piper.requests, 'get', lambda *a, **k: _Resp())


def test_install_piper_binary_sin_espeak_aborta_y_no_toca_nada(monkeypatch):
    _github_resp(monkeypatch)
    installer = _FakeInstaller(download_size=PIPER_ZIP_SIZE_BYTES,
                               extract_tree={'piper.exe': b'MZ'})
    with pytest.raises(RuntimeError, match='espeak-ng-data'):
        install_piper_binary(installer)
    assert piper.piper_binary_path() is None


def test_install_piper_binary_fallo_deja_la_version_anterior_intacta(monkeypatch):
    _github_resp(monkeypatch)
    bueno = _FakeInstaller(
        download_size=PIPER_ZIP_SIZE_BYTES,
        extract_tree={'piper.exe': b'MZ-viejo',
                      'espeak-ng-data/en_dict': b'datos'})
    install_piper_binary(bueno)
    assert (piper.PIPER_DIR / 'piper.exe').read_bytes() == b'MZ-viejo'
    # Un paquete nuevo sin piper.exe: la versión anterior sigue ahí.
    malo = _FakeInstaller(download_size=PIPER_ZIP_SIZE_BYTES,
                          extract_tree={'nada.txt': b'x'})
    with pytest.raises(RuntimeError, match='no contiene piper.exe'):
        install_piper_binary(malo)
    assert (piper.PIPER_DIR / 'piper.exe').read_bytes() == b'MZ-viejo'
    assert (piper.PIPER_DIR / 'espeak-ng-data' / 'en_dict').is_file()


# ------------------------------------------------------------------ V-02
class _FakeWinsound:
    """winsound falso: registra con qué flags se llamó a PlaySound."""

    SND_FILENAME = 0x00020000
    SND_ASYNC = 0x0001
    SND_SYNC = 0x0000
    SND_NODEFAULT = 0x0002
    SND_PURGE = 0x0040

    def __init__(self, fail_sync=False):
        self.calls = []
        self.fail_sync = fail_sync

    def PlaySound(self, sound, flags):
        self.calls.append((sound, flags))
        if self.fail_sync and not (flags & self.SND_ASYNC):
            raise RuntimeError('sin modo síncrono en este equipo')


def test_play_windows_sync_espera_al_fin_real_no_a_la_duracion(monkeypatch, tmp_path):
    import sys as _sys
    fake = _FakeWinsound()
    monkeypatch.setitem(_sys.modules, 'winsound', fake)
    monkeypatch.setattr(piper, 'os_name_is_windows', lambda: True)
    wav = tmp_path / 'corto.wav'
    _write_wav(wav)  # 0,5 s: con la espera estimada tardaría 2,5 s
    piper._stop.clear()
    import time as _time
    start = _time.monotonic()
    piper._play_wav(wav)
    assert _time.monotonic() - start < 2.0, 'no debe esperar la duración estimada'
    assert len(fake.calls) == 1
    _, flags = fake.calls[0]
    # SND_SYNC vale 0x0000 en winsound: lo que distingue el modo síncrono
    # es que NO lleva SND_ASYNC.
    assert not (flags & fake.SND_ASYNC), 'debe ser síncrono, no asíncrono'


def test_play_windows_sync_stop_corta_y_lo_indica(monkeypatch):
    fake = _FakeWinsound()
    piper._stop.set()
    assert piper._play_windows_sync('x.wav', fake) is False
    piper._stop.clear()
    assert piper._play_windows_sync('x.wav', fake) is True


def test_play_windows_sin_sincrono_cae_a_asincrono_mas_espera(monkeypatch, tmp_path):
    import sys as _sys
    fake = _FakeWinsound(fail_sync=True)
    monkeypatch.setitem(_sys.modules, 'winsound', fake)
    monkeypatch.setattr(piper, 'os_name_is_windows', lambda: True)
    waited = []
    monkeypatch.setattr(piper, '_wait_while_playing',
                        lambda duration: waited.append(duration))
    wav = tmp_path / 'corto.wav'
    _write_wav(wav)
    piper._stop.clear()
    piper._play_wav(wav)
    assert len(fake.calls) == 2  # intento síncrono + respaldo asíncrono
    assert fake.calls[1][1] & fake.SND_ASYNC
    assert waited and waited[0] == pytest.approx(0.5)
