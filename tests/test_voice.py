from services.voice import Voice, _strip_markdown


def test_strip_removes_code_blocks():
    # Los bloques de código no deben leerse en voz alta
    text = 'Hola ```python\nprint("test")\n``` mundo'
    result = _strip_markdown(text)
    assert 'print' not in result
    assert 'Hola' in result
    assert 'mundo' in result


def test_strip_removes_html_tags():
    text = 'Esto es <b>importante</b> y <script>alert()</script>'
    result = _strip_markdown(text)
    assert '<b>' not in result
    assert '<script>' not in result
    assert 'importante' in result


def test_strip_removes_markdown_markers():
    text = '**Negrita** *cursiva* `codigo` ## Encabezado'
    result = _strip_markdown(text)
    assert '**' not in result
    assert '*' not in result
    assert '`' not in result
    assert '#' not in result


def test_strip_limits_length():
    text = 'a ' * 2000
    result = _strip_markdown(text, limit=500)
    assert len(result) <= 500


def test_strip_empty_input():
    assert _strip_markdown('') == ''
    assert _strip_markdown('   ') == ''


def test_strip_removes_links():
    text = 'Visita [Google](https://google.com) para buscar'
    result = _strip_markdown(text)
    assert 'https://' not in result
    assert 'Visita' in result
    assert 'buscar' in result


def test_voice_singleton():
    v1 = Voice.get()
    v2 = Voice.get()
    assert v1 is v2


def test_voice_speak_empty_does_nothing():
    # speak con texto vacío no debe lanzar excepción
    Voice.get().speak('')
    Voice.get().speak(None)


# ============================================================================
# Entrada de voz (STT con whisper.cpp) — [1.5.0 voz]
# ============================================================================
# Todo con mocks: no se descarga el binario (~9 MB) ni el modelo (~74 MB),
# ni se abre un micrófono real. Lo que se comprueba es el contrato: catálogo
# honesto, errores claros sin modelo/binario/micrófono, transcripción con el
# ejecutable mockeado y grabación WAV con QtMultimedia mockeado.
import subprocess
import wave
from pathlib import Path

import pytest

import services.voice as voice
from services.downloader import Installer
from services.voice import (
    DEFAULT_VOICE_MODEL,
    VOICE_MODELS,
    VoiceInputError,
    VoiceModelNotInstalled,
    VoiceRecorder,
    _find_whisper_assets,
    _parse_transcript,
    install_voice_binary,
    install_voice_model,
    transcribe,
    voice_binary_path,
    voice_catalog_entries,
    voice_model_path,
    voice_status,
)


def _fake_model(monkeypatch, model_id='tiny', size=8):
    """Crea un modelo de voz falso pero con tamaño suficiente."""
    monkeypatch.setitem(VOICE_MODELS[model_id], 'min_bytes', 4)
    target = voice_model_path(model_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'x' * size)
    return target


def _fake_binary(monkeypatch, name='whisper-cli.exe'):
    target = voice.USER_RUNTIME / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'MZ')
    return target


# ------------------------------------------------------------------ catálogo
def test_catalog_voz_tiene_tiny_y_base_reales():
    assert {'tiny', 'base'} <= set(VOICE_MODELS)
    tiny, base = VOICE_MODELS['tiny'], VOICE_MODELS['base']
    assert tiny['repo'] == 'ggerganov/whisper.cpp'
    assert tiny['file'] == 'ggml-tiny.bin'
    assert base['file'] == 'ggml-base.bin'
    # Tamaños verificados contra la API de HuggingFace (2026-12-02).
    assert tiny['size_bytes'] == 77_691_713
    assert base['size_bytes'] == 147_951_465
    # Multilingüe: el `.en` solo entiende inglés y Mateo habla español.
    assert '.en' not in tiny['file'] and '.en' not in base['file']
    assert tiny['size_gb'] < base['size_gb'] <= 0.2


def test_catalog_voz_declara_los_sha256_publicados():
    # Los ggml de whisper.cpp SÍ son LFS y HuggingFace publica su `lfs.oid`
    # (API tree/main del repo, 2026-12-02); la nota anterior decía que no.
    # Los tamaños coinciden al byte con `size_bytes`, así que el hash es del
    # mismo archivo que se descarga.
    import re
    assert VOICE_MODELS['tiny']['sha256'] == 'be07e048e1e599ad46341c8d2a135645097a538221678b7acdd1b1919c6e1b21'
    assert VOICE_MODELS['base']['sha256'] == '60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe'
    assert all(re.fullmatch(r'[0-9a-f]{64}', entry['sha256'])
               for entry in VOICE_MODELS.values())
    assert all(item['sha256_verified'] is True for item in voice_catalog_entries())


def test_voice_status_sin_instalar_no_miente():
    estado = voice_status()
    assert estado['installed'] is False
    assert estado['binary_installed'] is False
    assert estado['ready'] is False
    assert estado['id'] == DEFAULT_VOICE_MODEL


def test_voice_status_con_modelo_y_binario_listo(monkeypatch):
    _fake_model(monkeypatch)
    _fake_binary(monkeypatch)
    estado = voice_status()
    assert estado['installed'] is True
    assert estado['binary_installed'] is True
    assert estado['ready'] is True


def test_voice_status_con_id_invalido():
    with pytest.raises(ValueError):
        voice_status('no-existe')


# --------------------------------------------------------------- transcripción
def _ok_run(stdout='Hola MATEO, ¿qué tal?\n'):
    def run(*args, **kwargs):
        return subprocess.CompletedProcess(args=args[0], returncode=0,
                                           stdout=stdout, stderr='')
    return run


def test_transcribe_ok_con_binario_mockeado(monkeypatch, tmp_path):
    _fake_model(monkeypatch)
    _fake_binary(monkeypatch)
    wav = tmp_path / 'prueba.wav'
    wav.write_bytes(b'RIFF')
    assert transcribe(wav, _runner=_ok_run()) == 'Hola MATEO, ¿qué tal?'


def test_transcribe_quita_marcas_de_tiempo():
    salida = '[00:00:00.000 --> 00:00:02.000]  Hola mundo\n[00:00:02.000 --> 00:00:03.000]  segunda línea\n'
    assert _parse_transcript(salida) == 'Hola mundo segunda línea'


def test_transcribe_sin_modelo_da_error_claro(monkeypatch, tmp_path):
    _fake_binary(monkeypatch)
    wav = tmp_path / 'prueba.wav'
    wav.write_bytes(b'RIFF')
    with pytest.raises(VoiceModelNotInstalled, match='modelo de voz'):
        transcribe(wav, _runner=_ok_run())


def test_transcribe_sin_binario_da_error_claro(monkeypatch, tmp_path):
    _fake_model(monkeypatch)
    for name in voice.WHISPER_BIN_NAMES:
        (voice.USER_RUNTIME / name).unlink(missing_ok=True)
    assert voice_binary_path() is None
    wav = tmp_path / 'prueba.wav'
    wav.write_bytes(b'RIFF')
    with pytest.raises(VoiceModelNotInstalled, match='whisper.cpp'):
        transcribe(wav, _runner=_ok_run())


def test_transcribe_sin_wav_da_error_claro():
    with pytest.raises(VoiceInputError, match='audio'):
        transcribe('/no/existe.wav', _runner=_ok_run())


def test_transcribe_fallo_del_binario(monkeypatch, tmp_path):
    _fake_model(monkeypatch)
    _fake_binary(monkeypatch)
    wav = tmp_path / 'prueba.wav'
    wav.write_bytes(b'RIFF')

    def run_falla(*args, **kwargs):
        return subprocess.CompletedProcess(args=[], returncode=1,
                                           stdout='', stderr='error de prueba')
    with pytest.raises(RuntimeError, match='whisper.cpp falló'):
        transcribe(wav, _runner=run_falla)


def test_transcribe_sin_palabras_reconocidas(monkeypatch, tmp_path):
    _fake_model(monkeypatch)
    _fake_binary(monkeypatch)
    wav = tmp_path / 'prueba.wav'
    wav.write_bytes(b'RIFF')
    with pytest.raises(RuntimeError, match='No se reconoció'):
        transcribe(wav, _runner=_ok_run(stdout='\n'))


def test_transcribe_pide_espanol_por_defecto(monkeypatch, tmp_path):
    _fake_model(monkeypatch)
    _fake_binary(monkeypatch)
    wav = tmp_path / 'prueba.wav'
    wav.write_bytes(b'RIFF')
    visto = {}

    def run(*args, **kwargs):
        visto['args'] = args[0]
        return subprocess.CompletedProcess(args=args[0], returncode=0,
                                           stdout='hola\n', stderr='')
    transcribe(wav, _runner=run)
    assert '-l' in visto['args'] and 'es' in visto['args']
    assert '-nt' in visto['args']


# ------------------------------------------------------------------ instalación
def test_find_whisper_assets_elige_el_zip_cpu_y_no_el_cuda(monkeypatch):
    class Respuesta:
        # `requests.Response` es gestor de contexto: `_find_whisper_assets`
        # la abre con `with` (stream + cierre garantizado).
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        headers = {}

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size=65536):
            import json as _json
            datos = _json.dumps([{'assets': [
                {'name': 'whisper-bin-win-cuda-12.4.0-x64.zip',
                 'browser_download_url': 'https://example.invalid/cuda.zip'},
                {'name': 'whisper-bin-x64.zip',
                 'browser_download_url': 'https://example.invalid/cpu.zip'},
            ]}]).encode('utf-8')
            yield datos

    monkeypatch.setattr(voice.requests, 'get', lambda *a, **k: Respuesta())
    assets = _find_whisper_assets()
    assert len(assets) == 1
    assert assets[0]['name'] == 'whisper-bin-x64.zip'


def test_install_voice_model_descarga_el_ggml_de_huggingface(monkeypatch):
    visto = {}

    def descarga_falsa(self, url, target, label, expected_sha256=None):
        visto.update(url=url, target=str(target), expected_sha256=expected_sha256)
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(b'x' * 60_000_000)
        return Path(target)

    monkeypatch.setattr(Installer, '_download', descarga_falsa)
    monkeypatch.setitem(VOICE_MODELS['tiny'], 'min_bytes', 4)
    target = install_voice_model('tiny')
    assert 'huggingface.co/ggerganov/whisper.cpp' in visto['url']
    assert visto['url'].endswith('ggml-tiny.bin?download=true')
    # El hash publicado se pasa al helper para que lo verifique en descarga.
    assert visto['expected_sha256'] == VOICE_MODELS['tiny']['sha256']
    assert target == voice_model_path('tiny')
    assert target.is_file()


def test_install_voice_model_truncado_borra_y_reporta_el_tamano_real(monkeypatch):
    # Regresión: el mensaje leía `target.stat()` DESPUÉS de borrar el
    # archivo y el FileNotFoundError tapaba el error real (descarga
    # incompleta). El tamaño tiene que guardarse antes del `unlink`.
    def descarga_falsa(self, url, target, label, expected_sha256=None):
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(b'x' * 10)
        return Path(target)

    monkeypatch.setattr(Installer, '_download', descarga_falsa)
    with pytest.raises(RuntimeError) as excinfo:
        install_voice_model('tiny')
    assert 'ocupa solo 10 bytes' in str(excinfo.value)
    assert 'incompleta' in str(excinfo.value)
    assert not voice_model_path('tiny').exists()


def test_install_voice_binary_extrae_el_cli_en_runtime(monkeypatch, tmp_path):
    import zipfile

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
                                 'browser_download_url': 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip'}]}]

    def descarga_falsa(self, url, target, label, expected_sha256=None):
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, 'w') as z:
            z.writestr('whisper-cli.exe', b'MZ-falso')
        return Path(target)

    monkeypatch.setattr(voice.requests, 'get', lambda *a, **k: Respuesta())
    monkeypatch.setattr(Installer, '_download', descarga_falsa)
    # El zip falso es diminuto: el rango de tamaño real (5–20 MB) no aplica.
    monkeypatch.setattr(voice, 'WHISPER_ZIP_MIN_BYTES', 0)
    monkeypatch.setattr(voice, 'WHISPER_ZIP_MAX_BYTES', 10 ** 9)
    target = install_voice_binary()
    assert target == voice.USER_RUNTIME / 'whisper-cli.exe'
    assert target.is_file()


# ------------------------------------------------- verificación del zip de voz
URL_ZIP_OFICIAL = ('https://github.com/ggml-org/whisper.cpp/releases/download/'
                   'b5907/whisper-bin-x64.zip')


def _zip_falso(tmp_path, contenido=b'MZ-falso'):
    import zipfile
    ruta = tmp_path / 'whisper.zip'
    with zipfile.ZipFile(ruta, 'w') as z:
        z.writestr('whisper-cli.exe', contenido)
    return ruta


def _asset_voz(url=URL_ZIP_OFICIAL, **extras):
    asset = {'name': 'whisper-bin-x64.zip', 'browser_download_url': url}
    asset.update(extras)
    return asset


def test_verify_whisper_zip_rechaza_origen_no_oficial(tmp_path):
    ruta = _zip_falso(tmp_path)
    with pytest.raises(RuntimeError, match='no es el oficial'):
        voice._verify_whisper_zip(ruta, _asset_voz('https://example.invalid/whisper-bin-x64.zip'))


def test_verify_whisper_zip_rechaza_tamano_distinto_al_publicado(tmp_path):
    import hashlib
    ruta = _zip_falso(tmp_path)
    asset = _asset_voz(size=ruta.stat().st_size + 1234)
    with pytest.raises(RuntimeError, match='GitHub publicó'):
        voice._verify_whisper_zip(ruta, asset)


def test_verify_whisper_zip_acepta_digest_publicado_correcto(tmp_path):
    import hashlib
    ruta = _zip_falso(tmp_path)
    digest = hashlib.sha256(ruta.read_bytes()).hexdigest()
    asset = _asset_voz(size=ruta.stat().st_size, digest='sha256:' + digest)
    checksum, verificado = voice._verify_whisper_zip(ruta, asset)
    assert verificado is True
    assert checksum == digest


def test_verify_whisper_zip_rechaza_digest_publicado_incorrecto(tmp_path):
    ruta = _zip_falso(tmp_path)
    asset = _asset_voz(size=ruta.stat().st_size, digest='sha256:' + '0' * 64)
    with pytest.raises(RuntimeError, match='integridad falló'):
        voice._verify_whisper_zip(ruta, asset)


def test_verify_whisper_zip_sin_digest_usa_el_rango_de_tamano(tmp_path, monkeypatch):
    # Sin `size` ni `digest` en la respuesta de la API, la comprobación
    # queda en origen + rango plausible (5–20 MB).
    import hashlib
    ruta = _zip_falso(tmp_path)
    with pytest.raises(RuntimeError, match='se esperaban entre'):
        voice._verify_whisper_zip(ruta, _asset_voz())
    monkeypatch.setattr(voice, 'WHISPER_ZIP_MIN_BYTES', 0)
    checksum, verificado = voice._verify_whisper_zip(ruta, _asset_voz())
    assert verificado is False
    assert checksum == hashlib.sha256(ruta.read_bytes()).hexdigest()


def test_install_voice_binary_verifica_digest_y_guarda_sidecar(monkeypatch, tmp_path):
    import hashlib
    import io
    import zipfile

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
            return [{'assets': [_asset_voz(size=len(datos), digest='sha256:' + digest)]}]

    visto = {}

    def descarga_falsa(self, url, target, label, expected_sha256=None):
        visto['expected_sha256'] = expected_sha256
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(datos)
        return Path(target)

    monkeypatch.setattr(voice.requests, 'get', lambda *a, **k: Respuesta())
    monkeypatch.setattr(Installer, '_download', descarga_falsa)
    target = install_voice_binary()
    assert visto['expected_sha256'] == digest
    assert target.is_file()
    sidecar = target.with_name(target.name + '.sha256')
    assert sidecar.is_file()
    assert digest in sidecar.read_text(encoding='utf-8')
    assert 'verificado contra GitHub' in sidecar.read_text(encoding='utf-8')


def test_install_voice_binary_rechaza_digest_incorrecto(monkeypatch, tmp_path):
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('whisper-cli.exe', b'MZ-falso')
    datos = buffer.getvalue()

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
            return [{'assets': [_asset_voz(size=len(datos), digest='sha256:' + '0' * 64)]}]

    def descarga_falsa(self, url, target, label, expected_sha256=None):
        # El mock no verifica: la segunda capa (`_verify_whisper_zip`) es
        # la que tiene que rechazarlo. En uso real `_download` ya lo habría
        # rechazado antes con el mismo hash.
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(datos)
        return Path(target)

    monkeypatch.setattr(voice.requests, 'get', lambda *a, **k: Respuesta())
    monkeypatch.setattr(Installer, '_download', descarga_falsa)
    # El test anterior ya instaló el binario en el MATEO_HOME compartido.
    (voice.USER_RUNTIME / 'whisper-cli.exe').unlink(missing_ok=True)
    with pytest.raises(RuntimeError, match='integridad falló'):
        install_voice_binary()
    assert not (voice.USER_RUNTIME / 'whisper-cli.exe').exists()


# ------------------------------------------------------------------- grabación
class _Senal:
    def __init__(self):
        self.handlers = []

    def connect(self, fn):
        self.handlers.append(fn)

    def emit(self):
        for fn in self.handlers:
            fn()


class _IoFalso:
    def __init__(self, trozos):
        self._trozos = list(trozos)
        self.readyRead = _Senal()

    def readAll(self):
        return self._trozos.pop(0) if self._trozos else b''


class _FuenteFalsa:
    def __init__(self, device, fmt):
        self._io = _IoFalso([b'\x01\x00\x02\x00\x03\x00\x04\x00'])
        self.parada = False

    def start(self):
        return self._io

    def stop(self):
        self.parada = True
        self._io.readyRead.emit()


class _FormatoFalso:
    Int16 = 0

    def setSampleRate(self, value):
        pass

    def setChannelCount(self, value):
        pass

    def setSampleFormat(self, value):
        pass


class _DispositivoFalso:
    soporta_formato = True

    def isFormatSupported(self, fmt):
        return self.soporta_formato


class _DispositivosFalsos:
    entradas = [object()]

    @staticmethod
    def audioInputs():
        return list(_DispositivosFalsos.entradas)

    @staticmethod
    def defaultAudioInput():
        return _DispositivoFalso()


class _QtFalso:
    QAudioFormat = _FormatoFalso
    QAudioSource = _FuenteFalsa
    QMediaDevices = _DispositivosFalsos


def test_recorder_sin_microfono_da_error_claro(monkeypatch):
    monkeypatch.setattr(_DispositivosFalsos, 'entradas', [])
    with pytest.raises(VoiceInputError, match='micrófono'):
        VoiceRecorder(qt=_QtFalso)


def test_recorder_graba_un_wav_valido_a_16khz(monkeypatch, tmp_path):
    monkeypatch.setattr(_DispositivosFalsos, 'entradas', [object()])
    grabador = VoiceRecorder(qt=_QtFalso)
    grabador.start()
    wav = grabador.stop(tmp_path / 'dictado.wav')
    assert wav.is_file()
    with wave.open(str(wav), 'rb') as handle:
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2
        assert handle.getframerate() == 16000
        assert handle.getnframes() == 4


def test_recorder_formato_no_soportado_da_error_claro(monkeypatch):
    # Un micrófono que no admite 16 kHz mono Int16 grababa en silencio y
    # el fallo salía después como "grabación vacía"; ahora se dice antes
    # de abrir el micrófono, con el formato que pide whisper.cpp.
    monkeypatch.setattr(_DispositivosFalsos, 'entradas', [object()])
    monkeypatch.setattr(_DispositivoFalso, 'soporta_formato', False)
    grabador = VoiceRecorder(qt=_QtFalso)
    with pytest.raises(VoiceInputError, match='16 kHz'):
        grabador.start()


def test_recorder_stop_sin_start_da_error_claro():
    grabador = VoiceRecorder(qt=_QtFalso)
    with pytest.raises(VoiceInputError, match='ninguna grabación'):
        grabador.stop('/tmp/no-importa.wav')
