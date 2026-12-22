"""Visión (1.5.0): modelo multimodal, proyector mmproj y envío con imagen.

Todo con mocks y archivos locales: nada descarga modelos ni llama a
llama-server. Los hashes son el `lfs.oid` publicado por HuggingFace
(API tree/main del repo, 2026-12-02); si el repo cambia de archivo, estos
tests lo recuerdan antes de publicar.
"""
import base64
import re
from pathlib import Path

import pytest

import services.downloader as dl
from services.downloader import (
    MODELS_CATALOG, Installer, catalog_entries, mmproj_path_for, vision_status,
)
from core.engine import LocalEngine
from core.router import decide

VISION_ID = 'vision-qwen2-vl-7b'
VISION_TARGET = 'mateo-vision-qwen2-vl-7b-q4_k_m.gguf'
VISION_FILE = 'Qwen2-VL-7B-Instruct-Q4_K_M.gguf'
VISION_SHA256 = '30f199c2192fce1db0fbbbd484c7b2aa69ccce883890853f9807e1c837405a80'
MMPROJ_FILE = 'mmproj-Qwen2-VL-7B-Instruct-f16.gguf'
MMPROJ_TARGET = 'mmproj-qwen2-vl-7b-f16.gguf'
MMPROJ_SHA256 = 'a8f920894800b821a31a76540f14fde9dc1671003721509fc256e285e055c25d'

# PNG mínimo (1x1) para probar la miniatura y el mensaje con imagen.
PNG_1X1 = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')


# ============================================================ catálogo
def test_vision_entry_exists_with_the_right_data():
    entry = MODELS_CATALOG[VISION_ID]
    assert entry['kind'] == 'vision'
    assert entry['label'] == 'MATEO Visión Qwen2-VL 7B'
    assert entry['family'] == 'Qwen2-VL'
    assert entry['target'] == VISION_TARGET
    assert entry['repo'] == 'bartowski/Qwen2-VL-7B-Instruct-GGUF'
    assert entry['license'] == 'Apache-2.0'
    # Descarga total: modelo 4,36 GB + proyector 1,26 GB.
    assert entry['size_gb'] == 5.62
    assert entry['min_ram_gb'] == 12
    assert entry['vision'] is True


def test_vision_files_and_hashes_are_the_published_ones():
    entry = MODELS_CATALOG[VISION_ID]
    url = entry['files'][0]
    assert url.endswith('/' + VISION_FILE), url
    assert entry['repo'] in url
    digest = entry['sha256'][url]
    assert re.fullmatch(r'[0-9a-f]{64}', digest)
    assert digest == VISION_SHA256, 'el hash del modelo no es el lfs.oid publicado'
    mmproj = entry['mmproj']
    assert mmproj['url'].endswith('/' + MMPROJ_FILE), mmproj['url']
    assert entry['repo'] in mmproj['url']
    assert mmproj['target'] == MMPROJ_TARGET
    assert re.fullmatch(r'[0-9a-f]{64}', mmproj['sha256'])
    assert mmproj['sha256'] == MMPROJ_SHA256, 'el hash del mmproj no es el lfs.oid publicado'


def test_only_the_vision_entry_is_flagged():
    flagged = [mid for mid, e in MODELS_CATALOG.items() if e.get('vision')]
    assert flagged == [VISION_ID]
    for mid, entry in MODELS_CATALOG.items():
        if mid != VISION_ID:
            assert entry.get('vision') is False, f'{mid} marcado como visión sin serlo'
            assert entry.get('mmproj') is None, f'{mid} declara un mmproj sin ser visión'


def test_vision_entry_targets_are_unique_and_safe():
    targets = [VISION_TARGET, MMPROJ_TARGET]
    assert len(targets) == len(set(targets))
    for target in targets:
        assert target.endswith('.gguf')
        assert '/' not in target and '..' not in target
    others = [e['target'] for e in MODELS_CATALOG.values() if e['target'] != VISION_TARGET]
    assert MMPROJ_TARGET not in others


def test_catalog_entries_exposes_the_vision_kind():
    entries = catalog_entries()
    vision = [e for e in entries if e['kind'] == 'vision']
    assert [e['id'] for e in vision] == [VISION_ID]


# ============================================================ estado en disco
@pytest.fixture()
def models_dir(tmp_path, monkeypatch):
    """Carpeta de modelos vacía, apuntando MODELS a ella."""
    monkeypatch.setattr(dl, 'MODELS', tmp_path)
    return tmp_path


def test_mmproj_path_for_accepts_stem_or_filename(models_dir):
    assert mmproj_path_for(VISION_TARGET[:-5]) == models_dir / MMPROJ_TARGET
    assert mmproj_path_for(VISION_TARGET) == models_dir / MMPROJ_TARGET
    assert mmproj_path_for('mateo-general-7b-q5_k_m') is None
    assert mmproj_path_for('') is None


def test_vision_status_needs_both_files(models_dir, make_gguf, monkeypatch):
    # Los mínimos reales son GB: para probar con archivos falsos se bajan.
    monkeypatch.setattr(dl, 'VISION_MODEL_MIN_BYTES', 10)
    monkeypatch.setattr(dl, 'VISION_MMPROJ_MIN_BYTES', 10)
    assert vision_status() == {
        'ready': False, 'model': '', 'label': 'MATEO Visión Qwen2-VL 7B',
        'model_installed': False, 'mmproj_installed': False}
    make_gguf(models_dir / VISION_TARGET)
    status = vision_status()
    assert status['model'] == VISION_TARGET[:-5]
    assert status['model_installed'] is True
    assert status['mmproj_installed'] is False
    assert status['ready'] is False, 'sin mmproj no está listo aunque el modelo esté'
    make_gguf(models_dir / MMPROJ_TARGET)
    status = vision_status()
    assert status['ready'] is True
    assert status['mmproj_installed'] is True


def test_vision_status_rejects_truncated_model(models_dir, monkeypatch):
    # Un archivo casi vacío (descarga cortada o página de error) no es un
    # modelo instalado: antes bastaba con que existiera.
    monkeypatch.setattr(dl, 'VISION_MODEL_MIN_BYTES', 1000)
    monkeypatch.setattr(dl, 'VISION_MMPROJ_MIN_BYTES', 1000)
    (models_dir / VISION_TARGET).write_bytes(b'x' * 100)
    (models_dir / MMPROJ_TARGET).write_bytes(b'x' * 2000)
    status = vision_status()
    assert status['model_installed'] is False
    assert status['mmproj_installed'] is True
    assert status['ready'] is False


def test_vision_status_rejects_truncated_mmproj(models_dir, monkeypatch):
    monkeypatch.setattr(dl, 'VISION_MODEL_MIN_BYTES', 1000)
    monkeypatch.setattr(dl, 'VISION_MMPROJ_MIN_BYTES', 1000)
    (models_dir / VISION_TARGET).write_bytes(b'x' * 2000)
    (models_dir / MMPROJ_TARGET).write_bytes(b'x' * 100)
    status = vision_status()
    assert status['model_installed'] is True
    assert status['mmproj_installed'] is False
    assert status['ready'] is False


# ============================================================ instalación
def test_install_catalog_downloads_model_and_mmproj_with_hashes(models_dir, make_gguf, monkeypatch):
    calls = []

    def fake_download(self, url, target, label, expected_sha256=None):
        calls.append((url, Path(target).name, expected_sha256))
        # verify_gguf exige un GGUF de al menos 1 MB: se rellena sin cambiar
        # la cabecera válida que escribe make_gguf.
        make_gguf(Path(target), pad_to=1_000_000)
        return Path(target)

    monkeypatch.setattr(Installer, '_download', fake_download)
    target = Installer().install_catalog(VISION_ID)
    assert target == models_dir / VISION_TARGET
    assert (models_dir / VISION_TARGET).exists()
    assert (models_dir / MMPROJ_TARGET).exists()
    by_name = {url.split('?')[0].rsplit('/', 1)[-1]: (url, sha) for url, name, sha in calls}
    assert by_name[VISION_FILE][0].endswith('/' + VISION_FILE)
    assert by_name[VISION_FILE][1] == VISION_SHA256
    assert by_name[MMPROJ_FILE][0].endswith('/' + MMPROJ_FILE)
    assert by_name[MMPROJ_FILE][1] == MMPROJ_SHA256


# ============================================================ motor
class _StubManager:
    def runtime_path(self):
        return Path('C:/runtime/llama-server.exe')


def _engine(port=8123):
    engine = LocalEngine.__new__(LocalEngine)
    engine.manager = _StubManager()
    engine.port = port
    engine.api_key = ''
    return engine


PROFILE = {'ctx': 4096, 'gpu_layers': 999, 'threads': 8}
ITEM = {'path': 'C:/modelos/' + VISION_TARGET}


def test_launch_args_adds_mmproj_only_when_given():
    args = _engine()._launch_args(ITEM, PROFILE, mmproj=Path('C:/modelos/' + MMPROJ_TARGET))
    assert '--mmproj' in args
    assert args[args.index('--mmproj') + 1] == 'C:/modelos/' + MMPROJ_TARGET
    assert _engine()._launch_args(ITEM, PROFILE)
    assert '--mmproj' not in _engine()._launch_args(ITEM, PROFILE)


def test_mmproj_for_returns_path_only_when_installed(models_dir, make_gguf):
    engine = _engine()
    assert engine._mmproj_for(VISION_TARGET[:-5]) is None
    make_gguf(models_dir / VISION_TARGET)
    assert engine._mmproj_for(VISION_TARGET[:-5]) is None, 'sin mmproj no hay proyector'
    make_gguf(models_dir / MMPROJ_TARGET)
    assert engine._mmproj_for(VISION_TARGET[:-5]) == models_dir / MMPROJ_TARGET
    assert engine._mmproj_for(VISION_TARGET) == models_dir / MMPROJ_TARGET
    assert engine._mmproj_for('mateo-general-7b-q5_k_m') is None


# ============================================================ router y envío
def test_router_routes_images_to_the_vision_model():
    models = ['mateo-general-7b-q5_k_m', VISION_TARGET[:-5]]
    model, reason = decide('¿qué hay en la foto?', models, 'mateo-general-7b-q5_k_m',
                           has_images=True)
    assert model == VISION_TARGET[:-5]
    assert 'imágenes' in reason


def test_router_without_a_vision_model_keeps_the_text_model():
    # El router no rechaza: el rechazo claro vive en `Backend.send`, que es
    # quien ve los adjuntos y el estado de visión antes de guardar nada.
    model, _ = decide('¿qué hay en la foto?', ['mateo-general-7b-q5_k_m'],
                      'mateo-general-7b-q5_k_m', has_images=True)
    assert model == 'mateo-general-7b-q5_k_m'


def test_image_message_builds_openai_parts(tmp_path):
    # `_image_message` ya existía: aquí se comprueba el contrato que la
    # visión necesita (texto + image_url base64, hasta 4 imágenes).
    from ui.webstudio import Backend
    backend = Backend.__new__(Backend)
    image = tmp_path / 'foto.png'
    image.write_bytes(PNG_1X1)
    backend.attachments = [image]
    message = backend._image_message('describe esta imagen')
    assert message['role'] == 'user'
    parts = message['content']
    assert parts[0] == {'type': 'text', 'text': 'describe esta imagen'}
    assert parts[1]['type'] == 'image_url'
    url = parts[1]['image_url']['url']
    assert url.startswith('data:image/png;base64,')
    assert base64.b64decode(url.split(',', 1)[1]) == PNG_1X1


def test_image_message_without_images_is_none(tmp_path):
    from ui.webstudio import Backend
    backend = Backend.__new__(Backend)
    backend.attachments = []
    assert backend._image_message('hola') is None
    missing = tmp_path / 'no-existe.png'
    backend.attachments = [missing]
    assert backend._image_message('hola') is None


def _qt_stubbed():
    """True si Qt está simulado en esta sesión.

    `test_dialogo_confirmacion.py` y `test_nuevo_chat.py` sustituyen
    `sys.modules['PySide6.QtCore']` por un stub (la VM no tiene libEGL y
    QtWidgets no carga) y a partir de ahí ningún submódulo real de Qt se
    puede importar. La miniatura es best-effort y en ese entorno devuelve
    '' por diseño; forzar el camino positivo sería probar el stub, no QImage.
    """
    import sys
    core = sys.modules.get('PySide6.QtCore')
    return core is not None and not hasattr(core, 'QBuffer')


def test_preview_for_returns_a_jpeg_data_url(tmp_path):
    # La miniatura es best-effort: si QImage no puede leer la imagen, es ''
    # y la interfaz enseña el nombre en vez de romperse.
    if _qt_stubbed():
        pytest.skip('Qt está simulado en esta sesión; QImage no disponible')
    from ui.webstudio import Backend
    backend = Backend.__new__(Backend)
    image = tmp_path / 'foto.png'
    image.write_bytes(PNG_1X1)
    preview = backend._preview_for(image)
    assert preview.startswith('data:image/jpeg;base64,')
    assert len(base64.b64decode(preview.split(',', 1)[1])) > 0
    assert backend._preview_for(tmp_path / 'no-existe.png') == ''


def test_send_guard_rejects_images_without_a_vision_model(models_dir, tmp_path):
    # La guarda vive en `Backend.send`: sin modelo de visión, el envío con
    # imagen se rechaza con el nombre del modelo que falta, antes de guardar
    # el mensaje y sin consumir los adjuntos (para reenviar tras instalar).
    import threading
    from types import SimpleNamespace
    from ui.webstudio import Backend
    backend = Backend.__new__(Backend)
    image = tmp_path / 'foto.png'
    image.write_bytes(PNG_1X1)
    backend.attachments = [image]
    backend.ai = SimpleNamespace(models=lambda: ['mateo-general-7b-q5_k_m'])
    backend.lock = threading.Lock()
    emitted = []
    backend.failed = SimpleNamespace(emit=emitted.append)
    backend.send('describe esta imagen', 'mateo-general-7b-q5_k_m')
    assert len(emitted) == 1
    assert 'No se puede enviar la imagen' in emitted[0]
    assert 'MATEO Visión Qwen2-VL 7B' in emitted[0]
    assert backend.attachments == [image], 'los adjuntos se conservan para reenviar'


def test_send_guard_passes_with_a_vision_model(models_dir, tmp_path, make_gguf, monkeypatch):
    # Con modelo + mmproj instalados, la guarda no emite nada: el envío
    # sigue y choca con el lock tomado (no con la guarda), sin guardar.
    monkeypatch.setattr(dl, 'VISION_MODEL_MIN_BYTES', 10)
    monkeypatch.setattr(dl, 'VISION_MMPROJ_MIN_BYTES', 10)
    import threading
    from types import SimpleNamespace
    from ui.webstudio import Backend
    make_gguf(models_dir / VISION_TARGET)
    make_gguf(models_dir / MMPROJ_TARGET)
    assert vision_status()['ready'] is True
    backend = Backend.__new__(Backend)
    image = tmp_path / 'foto.png'
    image.write_bytes(PNG_1X1)
    backend.attachments = [image]
    backend.ai = SimpleNamespace(models=lambda: [VISION_TARGET[:-5]])
    backend.lock = threading.Lock()
    backend.lock.acquire()  # simula otra tarea en curso
    emitted = []
    backend.failed = SimpleNamespace(emit=emitted.append)
    try:
        backend.send('describe esta imagen', VISION_TARGET[:-5])
    finally:
        backend.lock.release()
    assert emitted == ['MATEO ya está procesando otra tarea. Espera a que termine o pulsa detener.']
