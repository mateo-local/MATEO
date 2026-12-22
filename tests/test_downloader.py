import hashlib
import re
from pathlib import Path

import pytest
import requests
from requests.exceptions import Timeout, ConnectionError as ReqConnError
from unittest.mock import MagicMock

import services.downloader as dl
from services.downloader import (CATALOG, MODELS_CATALOG, PROFILE_CHOICES,
                                 _clean_filename, _clean_repo_id, _http_message,
                                 catalog_entries, read_gguf_metadata,
                                 recommended_id, verify_gguf)

ALLOWED_LICENSES = {'Apache-2.0', 'MIT'}
ALLOWED_KINDS = {'light', 'general', 'coder', 'reasoning', 'vision', 'uncensored'}


# ============================================================ catálogo
def test_catalog_is_not_empty():
    assert len(MODELS_CATALOG) >= 15


def test_every_entry_declares_the_required_fields():
    for model_id, entry in MODELS_CATALOG.items():
        for field in ('label', 'family', 'kind', 'target', 'files', 'size_gb',
                      'min_ram_gb', 'license', 'repo', 'note'):
            assert field in entry, f'{model_id} no declara {field}'
        assert entry['files'], f'{model_id} no tiene archivos'
        assert entry['note'].strip()
        assert entry['label'].strip()


def test_every_entry_uses_an_open_license():
    # Solo Apache-2.0 y MIT: son las que no imponen obligaciones de atribución
    # adicionales ni límites de uso. Llama y Gemma quedan fuera a propósito.
    for model_id, entry in MODELS_CATALOG.items():
        assert entry['license'] in ALLOWED_LICENSES, \
            f'{model_id}: licencia {entry["license"]} no está en {ALLOWED_LICENSES}'


def test_every_entry_has_a_valid_kind():
    for model_id, entry in MODELS_CATALOG.items():
        assert entry['kind'] in ALLOWED_KINDS, f'{model_id}: kind={entry["kind"]}'


def test_catalog_urls_are_huggingface_gguf_files():
    for model_id, entry in MODELS_CATALOG.items():
        for url in entry['files']:
            assert url.startswith('https://huggingface.co/'), f'{model_id}: {url}'
            filename = url.split('?')[0].rsplit('/', 1)[-1]
            assert filename.endswith('.gguf'), f'{model_id}: {filename} no termina en .gguf'
            assert '..' not in filename


def test_catalog_url_matches_declared_repo():
    # Si el repo declarado y la URL se separan, la interfaz enseña una ficha
    # de HuggingFace que no corresponde al archivo que se descarga.
    for model_id, entry in MODELS_CATALOG.items():
        for url in entry['files']:
            assert entry['repo'] in url, \
                f'{model_id}: el repo declarado ({entry["repo"]}) no aparece en {url}'


def test_catalog_targets_are_unique_and_safe():
    targets = [e['target'] for e in MODELS_CATALOG.values()]
    assert len(targets) == len(set(targets))
    for target in targets:
        assert target.endswith('.gguf')
        assert '/' not in target and '..' not in target


def test_catalog_sizes_are_plausible():
    for model_id, entry in MODELS_CATALOG.items():
        assert 0.1 < entry['size_gb'] < 40, f'{model_id}: {entry["size_gb"]} GB'
        assert entry['min_ram_gb'] >= entry['size_gb'], \
            f'{model_id}: pide {entry["min_ram_gb"]} GB de RAM para {entry["size_gb"]} GB de modelo'


def test_no_entry_needs_the_splitter():
    # Antes 'coder-7b' se descargaba en dos partes y exigía llama-gguf-split.exe
    # para unirlas: si faltaba el separador, la instalación fallaba. Qwen
    # publica también el archivo completo, así que ya no hace falta.
    for model_id, entry in MODELS_CATALOG.items():
        if len(entry['files']) > 1:
            assert entry.get('merge'), f'{model_id} tiene varias partes pero no está marcado para merge'
        else:
            assert not entry.get('merge'), f'{model_id} declara merge sin tener varias partes'


def test_balanced_coder_filename_order_is_correct():
    # Regresión del bug original: el nombre estaba invertido ("3b-coder" en vez
    # de "coder-3b") y la descarga devolvía 404.
    entry = MODELS_CATALOG['balanced-coder']
    filename = entry['files'][0].split('?')[0].rsplit('/', 1)[-1]
    assert filename == 'qwen2.5-coder-3b-instruct-q5_k_m.gguf'


# ------------------------------------------------------------ sin filtro
# Estas entradas son las únicas que pueden declarar `uncensored`. El resto del
# catálogo debe seguir marcado en False para que la pestaña «Sin filtro» no
# arrastre modelos alineados por un descuido al copiar una entrada.
UNCENSORED_FILES = {
    'sin-filtro-3b': 'Qwen2.5-3B-Instruct-abliterated.Q4_K_M.gguf',
    'sin-filtro-7b': 'Qwen2.5-7B-Instruct-abliterated.Q4_K_M.gguf',
    'sin-filtro-coder-7b': 'Qwen2.5-Coder-7B-Instruct-abliterated-Q4_K_M.gguf',
    'sin-filtro-qwen3-8b': 'Huihui-Qwen3-8B-abliterated-v2.Q4_K_M.gguf',
    'sin-filtro-14b': 'Qwen2.5-14B-Instruct-abliterated-v2.Q4_K_M.gguf',
    'sin-filtro-24b': 'Mistral-Small-24B-Instruct-2501-abliterated.Q4_K_M.gguf',
    'sin-filtro-32b': 'Qwen2.5-32B-Instruct-abliterated.Q4_K_M.gguf',
    'sin-filtro-qwen3-32b': 'Qwen3-32B-abliterated.Q4_K_M.gguf',
    'sin-filtro-r1-32b': 'DeepSeek-R1-Distill-Qwen-32B-abliterated-Q4_K_M.gguf',
    # [1.7.3] Coders sin filtro, verificados contra la API de HuggingFace.
    'sin-filtro-coder-32b': 'Qwen2.5-Coder-32B-Instruct-abliterated-Q4_K_M.gguf',
    'sin-filtro-coder-14b': 'Qwen2.5-Coder-14B-Instruct-abliterated-Q4_K_M.gguf',
    'sin-filtro-qwen3-coder-30b': 'Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated.Q4_K_M.gguf',
    # [1.7.18] Cinco sin filtro nuevos, verificados contra la API de HuggingFace.
    'sin-filtro-qwen3-4b': 'Qwen3-4B-abliterated.Q4_K_M.gguf',
    'sin-filtro-coder-3b': 'Qwen2.5-Coder-3B-Instruct-abliterated-Q4_K_M.gguf',
    'sin-filtro-qwen3-14b': 'Qwen3-14B-abliterated.Q4_K_M.gguf',
    'sin-filtro-r1-14b': 'DeepSeek-R1-Distill-Qwen-14B-abliterated.Q4_K_M.gguf',
    'sin-filtro-qwen3-thinking-30b': 'Huihui-Qwen3-30B-A3B-Thinking-2507-abliterated.Q4_K_M.gguf',
}


def test_uncensored_entries_exist_and_are_flagged():
    ids = [model_id for model_id, entry in MODELS_CATALOG.items()
           if entry['kind'] == 'uncensored']
    assert len(ids) >= 4, 'el catálogo sin filtro se ha quedado vacío'
    for model_id in ids:
        entry = MODELS_CATALOG[model_id]
        assert entry['uncensored'] is True, f'{model_id} no está marcado como sin filtro'
        assert entry['license'] in ALLOWED_LICENSES, f'{model_id}: {entry["license"]}'
        assert entry['target'].startswith('mateo-sin-filtro-'), model_id


def test_only_the_uncensored_entries_are_marked():
    for model_id, entry in MODELS_CATALOG.items():
        if entry['kind'] == 'uncensored':
            assert entry['uncensored'] is True, model_id
        else:
            assert entry['uncensored'] is False, \
                f'{model_id} no es sin filtro pero está marcado como tal'


def test_uncensored_filenames_match_the_published_quants():
    # El nombre del archivo es lo que convierte una descarga en un 404. Estos
    # cinco se comprobaron contra la API de HuggingFace (tree/main).
    for model_id, filename in UNCENSORED_FILES.items():
        entry = MODELS_CATALOG[model_id]
        url = entry['files'][0].split('?')[0]
        assert url.endswith('/' + filename), f'{model_id}: {url}'
        assert entry['repo'] in url, f'{model_id}: el repo no coincide con la URL'


def test_uncensored_entries_have_a_warning_in_the_note():
    for model_id, entry in MODELS_CATALOG.items():
        if entry['kind'] == 'uncensored':
            assert 'sin filtro' in entry['note'].lower(), \
                f'{model_id} no avisa en la nota de que no tiene filtro'


def test_uncensored_entries_can_be_verified_by_sha256():
    # El hash es del `lfs.oid` publicado por HuggingFace. Si una entrada nueva
    # se añade sin hash, la descarga deja de poder verificarse y este test lo
    # recuerda antes de publicar.
    for model_id, entry in MODELS_CATALOG.items():
        if entry['kind'] != 'uncensored':
            continue
        url = entry['files'][0]
        digest = entry.get('sha256', {}).get(url, '')
        assert re.fullmatch(r'[0-9a-f]{64}', digest), \
            f'{model_id}: falta el sha256 o no tiene 64 hex'


def test_catalog_alias_points_to_the_same_dict():
    # Ya no hay dos listas (destacados + catálogo); el alias evita romper a
    # quien importe CATALOG.
    assert CATALOG is MODELS_CATALOG


def test_catalog_entries_hides_urls_from_the_ui():
    entries = catalog_entries()
    assert len(entries) == len(MODELS_CATALOG)
    for item in entries:
        assert 'files' not in item
        assert item['id']
        assert item['target']


def test_catalog_entries_are_sorted_by_family_and_size():
    entries = catalog_entries()
    families = [e['family'] for e in entries]
    assert families == sorted(families)


def test_catalog_has_models_for_every_kind():
    kinds = {e['kind'] for e in MODELS_CATALOG.values()}
    assert kinds == ALLOWED_KINDS


def test_nombres_sin_auto_seleccion_son_los_uncensored():
    """[1.7.4 H-02] La exclusión cubre exactamente los sin filtro del
    catálogo (17) con el nombre instalado (sin `.gguf`), y ningún otro:
    es lo que el router usa para no auto-elegirlos."""
    from services.downloader import nombres_sin_auto_seleccion
    nombres = nombres_sin_auto_seleccion()
    assert len(nombres) == 17
    assert 'mateo-sin-filtro-coder-14b-q4_k_m' in nombres
    assert 'mateo-sin-filtro-coder-32b-q4_k_m' in nombres
    assert 'mateo-sin-filtro-r1-32b-q4_k_m' in nombres
    assert 'mateo-coder-7b-q4_k_m' not in nombres
    assert 'mateo-general-7b-q5_k_m' not in nombres
    assert all(not n.endswith('.gguf') for n in nombres)


# ============================================================ recomendación
def test_recommendation_uses_the_hardware_profile():
    for profile_name, table in PROFILE_CHOICES.items():
        for kind, model_id in table.items():
            assert model_id in MODELS_CATALOG, f'{profile_name}/{kind}: {model_id} no existe'
        chosen = recommended_id({'profile': {'name': profile_name}}, 'general')
        assert chosen in MODELS_CATALOG


def test_recommendation_respects_the_requested_kind():
    for kind in ('general', 'coder', 'reasoning'):
        chosen = recommended_id({'profile': {'name': 'Equilibrado'}}, kind)
        assert MODELS_CATALOG[chosen]['kind'] == kind, kind


def test_unknown_profile_falls_back_to_size_heuristic():
    chosen = recommended_id({'ram_gb': 8, 'vram_gb': 0}, 'general')
    assert MODELS_CATALOG[chosen]['size_gb'] <= 8 * 0.7


def test_recommendation_grows_with_available_memory():
    small = MODELS_CATALOG[recommended_id({'ram_gb': 8, 'vram_gb': 0}, 'general')]['size_gb']
    large = MODELS_CATALOG[recommended_id({'ram_gb': 64, 'vram_gb': 0}, 'general')]['size_gb']
    assert large > small


def test_recommendation_without_data_returns_smallest():
    chosen = recommended_id({}, 'general')
    assert MODELS_CATALOG[chosen]['kind'] == 'general'
    assert MODELS_CATALOG[chosen]['size_gb'] == min(
        e['size_gb'] for e in MODELS_CATALOG.values() if e['kind'] == 'general')


def test_recommendation_never_exceeds_the_memory():
    # Un modelo que no cabe hace que llama-server falle al arrancar por falta
    # de memoria, que es justo el error que el usuario no sabe interpretar.
    for ram in (4, 8, 16, 24, 32, 48, 64, 128):
        chosen = recommended_id({'ram_gb': ram, 'vram_gb': 0}, 'general')
        assert MODELS_CATALOG[chosen]['size_gb'] <= ram, f'{ram} GB -> {chosen}'


# ============================================================ validación
def test_clean_repo_id_accepts_valid_ids():
    assert _clean_repo_id('Qwen/Qwen3-8B-GGUF') == 'Qwen/Qwen3-8B-GGUF'
    assert _clean_repo_id('  bartowski/Mistral-Nemo  ') == 'bartowski/Mistral-Nemo'
    assert _clean_repo_id('a/b') == 'a/b'


def test_clean_repo_id_rejects_dangerous_values():
    for bad in ('../../etc/passwd', 'http://evil.com/x', 'a', 'a/b/c', 'a/..',
                'a/b?x=1', '', None, 'a\\b', 'a/b c', '-x/y'):
        with pytest.raises(ValueError):
            _clean_repo_id(bad)


def test_clean_filename_accepts_valid_names():
    assert _clean_filename('Qwen3-8B-Q4_K_M.gguf') == 'Qwen3-8B-Q4_K_M.gguf'
    assert _clean_filename('Q4_K_M/model.gguf') == 'Q4_K_M/model.gguf'


def test_clean_filename_rejects_dangerous_values():
    for bad in ('../evil.gguf', '/etc/passwd', 'a/../../b.gguf', 'x.txt', '',
                'a b.gguf', None, '.hidden.gguf', 'a/b/../c.gguf'):
        with pytest.raises(ValueError):
            _clean_filename(bad)


# ============================================================ instalación
@pytest.fixture
def installer(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, 'MODELS', tmp_path)
    monkeypatch.setattr(dl, 'audit', lambda *a, **k: None)
    # La consulta del hash a HuggingFace no es lo que prueban estos tests;
    # sin el stub, cada install_from_repo saldría a la red.
    monkeypatch.setattr(dl, 'hf_file_sha256', lambda *a: None)
    return dl.Installer(), tmp_path


# ============================================================ S-02: digest de GitHub
def _asset_runtime(name='llama-b12969-bin-win-cuda-12.4-x64.zip', digest=None,
                   size=1234, url=None):
    return {
        'name': name,
        'browser_download_url': url or (
            'https://github.com/ggml-org/llama.cpp/releases/download/b12969/' + name),
        'size': size,
        'digest': digest,
    }


def _zip_runtime(path, files=(('llama-server.exe', b'EXE'), ('libggml.dll', b'DLL'))):
    import zipfile
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_STORED) as z:
        for name, data in files:
            z.writestr(name, data)
    return path


@pytest.fixture
def runtime_env(tmp_path, monkeypatch):
    """Installer con USER_RUNTIME aislado y _find_assets bajo control."""
    runtime = tmp_path / 'runtime'
    runtime.mkdir()
    monkeypatch.setattr(dl, 'USER_RUNTIME', runtime)
    monkeypatch.setattr(dl, 'audit', lambda *a, **k: None)
    return dl.Installer(), runtime


def _fake_runtime_download(installer, zip_bytes, seen):
    def fake(self, url, target, label, expected_sha256=None):
        seen['url'] = url
        seen['expected_sha256'] = expected_sha256
        Path(target).write_bytes(zip_bytes)
        return Path(target)
    installer._download = fake.__get__(installer)


def test_asset_sha256_parses_github_digest():
    digest = 'a' * 64
    assert dl._asset_sha256({'digest': 'sha256:' + digest}) == digest
    # El hex en mayúsculas se normaliza a minúsculas; el prefijo es el que
    # publica GitHub (`sha256:`), igual que en services/voice.py.
    assert dl._asset_sha256({'digest': 'sha256:' + 'B' * 64}) == 'b' * 64


def test_asset_sha256_rejects_missing_or_malformed_digest():
    for asset in ({}, {'digest': ''}, {'digest': 'md5:' + 'a' * 32},
                  {'digest': 'sha256:' + 'a' * 10},
                  {'digest': 'sha256:' + 'z' * 64}):
        assert dl._asset_sha256(asset) is None, asset


def test_verify_runtime_archive_rejects_corrupt_zip(tmp_path):
    import zipfile
    path = tmp_path / 'llama.zip'
    _zip_runtime(path)
    raw = bytearray(path.read_bytes())
    # Corromper un byte del contenido almacenado (ZIP_STORED): el CRC lo delata.
    idx = raw.find(b'EXE')
    raw[idx] = ord('Z')
    path.write_bytes(bytes(raw))
    with pytest.raises(RuntimeError) as excinfo:
        dl._verify_runtime_archive(path, _asset_runtime(size=path.stat().st_size))
    assert 'corrupto' in str(excinfo.value).lower() or 'CRC' in str(excinfo.value)


def test_verify_runtime_archive_rejects_wrong_size_and_missing_exe(tmp_path):
    path = tmp_path / 'llama.zip'
    _zip_runtime(path)
    with pytest.raises(RuntimeError, match='bytes'):
        dl._verify_runtime_archive(path, _asset_runtime(size=999999))
    sin_exe = tmp_path / 'sin.zip'
    _zip_runtime(sin_exe, files=(('otro.dll', b'DLL'),))
    with pytest.raises(RuntimeError, match='llama-server.exe'):
        dl._verify_runtime_archive(sin_exe, _asset_runtime(size=sin_exe.stat().st_size))


def test_install_runtime_passes_github_digest_to_download(runtime_env, tmp_path):
    obj, runtime = runtime_env
    zip_path = tmp_path / 'llama.zip'
    _zip_runtime(zip_path)
    payload = zip_path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    asset = _asset_runtime(digest='sha256:' + digest, size=len(payload))
    obj._find_assets = lambda *a, **k: [asset]
    seen = {}
    _fake_runtime_download(obj, payload, seen)
    result = obj.install_runtime(cuda=True)
    assert result == runtime / 'llama-server.exe'
    assert seen['expected_sha256'] == digest
    assert (runtime / 'llama-server.exe').read_bytes() == b'EXE'
    assert (runtime / 'libggml.dll').read_bytes() == b'DLL'
    manifest = (runtime / 'runtime.sha256').read_text(encoding='utf-8')
    assert hashlib.sha256(b'EXE').hexdigest() in manifest
    assert hashlib.sha256(b'DLL').hexdigest() in manifest


def test_install_runtime_refuses_asset_without_digest(runtime_env):
    obj, runtime = runtime_env
    obj._find_assets = lambda *a, **k: [_asset_runtime(digest=None)]
    seen = {}

    def fake(self, url, target, label, expected_sha256=None):
        seen['url'] = url
        return Path(target)
    obj._download = fake.__get__(obj)
    with pytest.raises(RuntimeError, match='SHA-256'):
        obj.install_runtime(cuda=True)
    assert 'url' not in seen  # no se descarga nada sin hash verificable
    assert not (runtime / 'llama-server.exe').exists()


def test_install_runtime_refuses_non_github_url(runtime_env):
    obj, runtime = runtime_env
    asset = _asset_runtime(digest='sha256:' + 'a' * 64,
                           url='https://evil.example.com/llama.zip')
    obj._find_assets = lambda *a, **k: [asset]
    with pytest.raises(RuntimeError, match='oficial'):
        obj.install_runtime(cuda=True)


def test_install_runtime_rollback_restores_previous(runtime_env, tmp_path, monkeypatch):
    obj, runtime = runtime_env
    (runtime / 'llama-server.exe').write_bytes(b'VIEJO-EXE')
    (runtime / 'vieja.dll').write_bytes(b'VIEJA-DLL')
    (runtime / 'piper').mkdir()
    (runtime / 'piper' / 'piper.exe').write_bytes(b'PIPER')
    (runtime / 'whisper-cli.exe').write_bytes(b'WHISPER')
    zip_path = tmp_path / 'llama.zip'
    _zip_runtime(zip_path, files=(('llama-server.exe', b'NUEVO-EXE'),
                                  ('libggml.dll', b'NUEVA-DLL')))
    payload = zip_path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    asset = _asset_runtime(digest='sha256:' + digest, size=len(payload))
    obj._find_assets = lambda *a, **k: [asset]
    seen = {}
    _fake_runtime_download(obj, payload, seen)
    calls = {'n': 0}
    real_replace = __import__('os').replace

    def flaky_replace(src, dst):
        calls['n'] += 1
        if calls['n'] == 2:
            raise OSError('disco lleno (simulado)')
        return real_replace(src, dst)

    monkeypatch.setattr(dl.os, 'replace', flaky_replace)
    with pytest.raises(OSError, match='disco lleno'):
        obj.install_runtime(cuda=True)
    # La versión anterior sigue intacta y no queda mezcla.
    assert (runtime / 'llama-server.exe').read_bytes() == b'VIEJO-EXE'
    assert (runtime / 'vieja.dll').read_bytes() == b'VIEJA-DLL'
    assert not (runtime / 'libggml.dll').exists()
    # Piper y whisper no se tocaron.
    assert (runtime / 'piper' / 'piper.exe').read_bytes() == b'PIPER'
    assert (runtime / 'whisper-cli.exe').read_bytes() == b'WHISPER'
    # Y la copia anterior quedó guardada para restaurar.
    assert (runtime.parent / 'runtime.bak' / 'llama-server.exe').exists()


def test_restore_previous_runtime(runtime_env, tmp_path):
    obj, runtime = runtime_env
    (runtime / 'llama-server.exe').write_bytes(b'VIEJO-EXE')
    (runtime / 'vieja.dll').write_bytes(b'VIEJA-DLL')
    zip_path = tmp_path / 'llama.zip'
    _zip_runtime(zip_path, files=(('llama-server.exe', b'NUEVO-EXE'),
                                  ('libggml.dll', b'NUEVA-DLL')))
    payload = zip_path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    asset = _asset_runtime(digest='sha256:' + digest, size=len(payload))
    obj._find_assets = lambda *a, **k: [asset]
    seen = {}
    _fake_runtime_download(obj, payload, seen)
    obj.install_runtime(cuda=True)
    assert (runtime / 'llama-server.exe').read_bytes() == b'NUEVO-EXE'
    obj.restore_previous_runtime()
    assert (runtime / 'llama-server.exe').read_bytes() == b'VIEJO-EXE'
    assert (runtime / 'vieja.dll').read_bytes() == b'VIEJA-DLL'
    assert not (runtime / 'libggml.dll').exists()
    # El intercambio es reversible: la versión nueva quedó como copia anterior.
    assert hashlib.sha256(b'VIEJO-EXE').hexdigest() in (
        runtime / 'runtime.sha256').read_text(encoding='utf-8')
    obj.restore_previous_runtime()
    assert (runtime / 'llama-server.exe').read_bytes() == b'NUEVO-EXE'
    assert (runtime / 'libggml.dll').read_bytes() == b'NUEVA-DLL'


def test_restore_previous_runtime_without_backup_raises(runtime_env):
    obj, _ = runtime_env
    with pytest.raises(RuntimeError, match='anterior'):
        obj.restore_previous_runtime()


# ============================================================ S-03: hash de HuggingFace
class _FakeHFResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    headers = {}

    # (1.6.8) `downloader.py` usa `with requests.get(...)`: el doble
    # debe soportar el protocolo de contexto como una Response real.
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_content(self, chunk_size=65536):
        import json as _json
        yield _json.dumps(self.json()).encode('utf-8')

    def json(self):
        return self._data


def test_hf_file_sha256_returns_lfs_oid(monkeypatch):
    oid = 'd' * 64
    monkeypatch.setattr(
        dl.requests, 'get',
        lambda *a, **k: _FakeHFResponse({'siblings': [
            {'rfilename': 'Qwen3-8B-Q4_K_M.gguf',
             'lfs': {'sha256': oid, 'size': 5027783488}},
            {'rfilename': 'README.md'},
        ]}))
    assert dl.hf_file_sha256('Qwen/Qwen3-8B-GGUF', 'Qwen3-8B-Q4_K_M.gguf') == oid
    assert dl.hf_file_sha256('Qwen/Qwen3-8B-GGUF', 'README.md') is None


def test_hf_file_sha256_returns_none_when_api_fails(monkeypatch):
    def boom(*a, **k):
        raise ReqConnError('sin red')
    monkeypatch.setattr(dl.requests, 'get', boom)
    assert dl.hf_file_sha256('Qwen/Qwen3-8B-GGUF', 'Qwen3-8B-Q4_K_M.gguf') is None


def test_install_from_repo_verifies_with_published_hash(installer, monkeypatch, make_gguf):
    obj, models_dir = installer
    events = []
    monkeypatch.setattr(dl, 'audit', lambda event, detail='': events.append(event))
    oid = 'e' * 64
    monkeypatch.setattr(dl, 'hf_file_sha256', lambda *a: oid)
    seen = {}

    def fake_download(self, url, target, label, expected_sha256=None):
        seen['expected_sha256'] = expected_sha256
        make_gguf(target, pad_to=1_100_000)
        return Path(target)

    obj._download = fake_download.__get__(obj)
    target = obj.install_from_repo('Qwen/Qwen3-8B-GGUF', 'Qwen3-8B-Q4_K_M.gguf')
    assert seen['expected_sha256'] == oid
    assert target.exists()
    assert 'model_install_hf' in events
    assert 'model_install_hf_unverified' not in events
    # (1.6.1) El registro de verificación queda junto al modelo.
    assert dl.estado_verificacion_modelo(target)['estado'] == 'verificado'


def test_install_from_repo_marks_unverified_without_hash(installer, monkeypatch, make_gguf):
    obj, models_dir = installer
    events = []
    monkeypatch.setattr(dl, 'audit', lambda event, detail='': events.append(event))
    monkeypatch.setattr(dl, 'hf_file_sha256', lambda *a: None)

    def fake_download(self, url, target, label, expected_sha256=None):
        assert expected_sha256 is None
        make_gguf(target, pad_to=1_100_000)
        return Path(target)

    obj._download = fake_download.__get__(obj)
    target = obj.install_from_repo('someone/repo', 'model.gguf')
    assert target.exists()
    assert 'model_install_hf_unverified' in events
    # (1.6.1) El registro dice «sin verificar» y la página Modelos lo enseña.
    estado = dl.estado_verificacion_modelo(target)
    assert estado['estado'] == 'sin_verificar'
    assert 'sin hash' in estado['origen'].lower()


def test_estado_verificacion_desconocido_sin_registro_ni_sha(installer, make_gguf):
    _obj, models_dir = installer
    ruta = models_dir / 'importado-a-mano.gguf'
    make_gguf(ruta, pad_to=1_100_000)
    assert dl.estado_verificacion_modelo(ruta)['estado'] == 'desconocido'


def test_estado_verificacion_catalogo_por_sha_guardado(installer, monkeypatch, make_gguf):
    # Instalación del catálogo anterior a la 1.6.1 (sin registro): si el
    # `.sha256` guardado coincide con el hash declarado, es verificado.
    _obj, models_dir = installer
    entrada = next(iter(MODELS_CATALOG.values()))
    declarado = next(iter((entrada.get('sha256') or {}).values()))
    ruta = models_dir / entrada['target']
    make_gguf(ruta, pad_to=1_100_000)
    ruta.with_name(ruta.name + '.sha256').write_text(f'{declarado}  {ruta.name}\n', encoding='utf-8')
    assert dl.estado_verificacion_modelo(ruta)['estado'] == 'verificado'
    # Con otro hash guardado, no se puede afirmar nada.
    ruta.with_name(ruta.name + '.sha256').write_text(f"{'0' * 64}  {ruta.name}\n", encoding='utf-8')
    assert dl.estado_verificacion_modelo(ruta)['estado'] == 'desconocido'


# ============================================================ D-01: instalación transaccional
def test_install_catalog_keeps_previous_model_when_verification_fails(
        installer, monkeypatch, make_gguf):
    obj, models_dir = installer
    entry = MODELS_CATALOG['qwen3-8b']
    viejo = models_dir / entry['target']
    make_gguf(viejo, pad_to=1_100_000)
    antes = viejo.read_bytes()

    def fake_download(self, url, target, label, expected_sha256=None):
        Path(target).write_bytes(b'<html>404</html>' + b' ' * 1_100_000)
        return Path(target)

    obj._download = fake_download.__get__(obj)
    with pytest.raises(RuntimeError):
        obj.install_catalog('qwen3-8b')
    # El modelo anterior sigue intacto: la verificación falló ANTES de sustituir.
    assert viejo.read_bytes() == antes
    assert not [p for p in models_dir.iterdir()
                if p.name.startswith('.' + entry['target'])]


def test_install_catalog_replaces_after_verification(installer, monkeypatch, make_gguf):
    obj, models_dir = installer
    entry = MODELS_CATALOG['qwen3-8b']
    viejo = models_dir / entry['target']
    viejo.write_bytes(b'viejo')
    nuevo = make_gguf(models_dir / 'nuevo.gguf', architecture='qwen3',
                      name='Nuevo', pad_to=1_100_000)
    contenido_nuevo = nuevo.read_bytes()
    nuevo.unlink()

    def fake_download(self, url, target, label, expected_sha256=None):
        Path(target).write_bytes(contenido_nuevo)
        return Path(target)

    obj._download = fake_download.__get__(obj)
    target = obj.install_catalog('qwen3-8b')
    assert target == viejo
    assert target.read_bytes() == contenido_nuevo
    assert not [p for p in models_dir.iterdir()
                if p.name.startswith('.' + entry['target'])]


def test_merge_parts_keeps_target_on_failure(installer, monkeypatch, tmp_path):
    obj, models_dir = installer
    runtime = tmp_path / 'runtime'
    runtime.mkdir()
    monkeypatch.setattr(dl, 'USER_RUNTIME', runtime)
    (runtime / 'llama-gguf-split.exe').write_bytes(b'splitter')
    target = models_dir / 'modelo.gguf'
    target.write_bytes(b'viejo')

    class FakeResult:
        returncode = 1
        stderr = 'fallo'
        stdout = ''

    monkeypatch.setattr(dl, 'proceso',
                        __import__('types').SimpleNamespace(
                            run=lambda *a, **k: FakeResult()))
    part = models_dir / 'parte-00001-of-00002.gguf'
    part.write_bytes(b'parte')
    with pytest.raises(RuntimeError):
        obj._merge_parts([part], target)
    assert target.read_bytes() == b'viejo'


def test_merge_parts_replaces_on_success(installer, monkeypatch, tmp_path):
    obj, models_dir = installer
    runtime = tmp_path / 'runtime'
    runtime.mkdir()
    monkeypatch.setattr(dl, 'USER_RUNTIME', runtime)
    (runtime / 'llama-gguf-split.exe').write_bytes(b'splitter')
    target = models_dir / 'modelo.gguf'
    target.write_bytes(b'viejo')

    class FakeResult:
        returncode = 0
        stderr = ''
        stdout = ''

    def fake_run(args, **kwargs):
        Path(args[-1]).write_bytes(b'unido')
        return FakeResult()

    monkeypatch.setattr(dl, 'proceso',
                        __import__('types').SimpleNamespace(run=fake_run))
    part = models_dir / 'parte-00001-of-00002.gguf'
    part.write_bytes(b'parte')
    result = obj._merge_parts([part], target)
    assert result == target
    assert target.read_bytes() == b'unido'
    assert not part.exists()
    assert not list(models_dir.glob('.*.staging*'))


def test_install_from_repo_builds_the_right_url(installer, make_gguf):
    obj, models_dir = installer
    captured = {}

    def fake_download(self, url, target, label, expected_sha256=None):
        captured['url'] = url
        captured['label'] = label
        make_gguf(target, pad_to=1_100_000)
        return Path(target)

    obj._download = fake_download.__get__(obj)
    target = obj.install_from_repo('Qwen/Qwen3-8B-GGUF', 'Qwen3-8B-Q4_K_M.gguf')

    assert captured['url'] == ('https://huggingface.co/Qwen/Qwen3-8B-GGUF/'
                               'resolve/main/Qwen3-8B-Q4_K_M.gguf?download=true')
    assert target.parent == models_dir
    assert target.name == 'Qwen3-8B-Q4_K_M.gguf'


def test_install_from_repo_keeps_subfolder_in_the_name(installer, make_gguf):
    obj, models_dir = installer

    def fake_download(self, url, target, label, expected_sha256=None):
        make_gguf(target, pad_to=1_100_000)
        return Path(target)

    obj._download = fake_download.__get__(obj)
    target = obj.install_from_repo('someone/repo', 'Q4_K_M/model.gguf')
    # El nombre conserva la carpeta porque es lo que identifica la cuantización.
    assert target.name == 'Q4_K_M-model.gguf'


def test_install_from_repo_refuses_to_overwrite(installer):
    obj, models_dir = installer
    (models_dir / 'Qwen3-8B-Q4_K_M.gguf').write_bytes(b'ya existe')
    with pytest.raises(RuntimeError) as excinfo:
        obj.install_from_repo('Qwen/Qwen3-8B-GGUF', 'Qwen3-8B-Q4_K_M.gguf')
    assert 'Ya existe' in str(excinfo.value)


def test_install_from_repo_deletes_invalid_download(installer):
    obj, models_dir = installer

    def fake_download(self, url, target, label, expected_sha256=None):
        Path(target).write_bytes(b'<html>404</html>' + b' ' * 1_100_000)
        return Path(target)

    obj._download = fake_download.__get__(obj)
    with pytest.raises(RuntimeError):
        obj.install_from_repo('Qwen/Qwen3-8B-GGUF', 'Qwen3-8B-Q4_K_M.gguf')
    # Un archivo que no es un GGUF no debe quedarse ocupando disco.
    assert not (models_dir / 'Qwen3-8B-Q4_K_M.gguf').exists()


def test_install_catalog_moves_file_to_the_declared_target(installer, make_gguf):
    obj, models_dir = installer

    def fake_download(self, url, target, label, expected_sha256=None):
        make_gguf(target, pad_to=1_100_000)
        return Path(target)

    obj._download = fake_download.__get__(obj)
    target = obj.install_catalog('qwen3-8b')
    assert target.name == MODELS_CATALOG['qwen3-8b']['target']
    assert target.exists()


def test_install_catalog_rejects_unknown_id(installer):
    obj, _ = installer
    with pytest.raises(ValueError):
        obj.install_catalog('no-existe')


def test_install_model_picks_something_that_fits(installer, make_gguf):
    obj, _ = installer
    seen = {}

    def fake_download(self, url, target, label, expected_sha256=None):
        seen['url'] = url
        make_gguf(target, pad_to=1_100_000)
        return Path(target)

    obj._download = fake_download.__get__(obj)
    obj.install_model({'profile': {'name': 'Básico'}})
    assert 'qwen2.5-3b' in seen['url']


# ============================================================ verificación de hash en la descarga
def test_download_rejects_wrong_sha256_and_deletes_file(installer, monkeypatch):
    # Un archivo manipulado en tránsito no debe quedarse en disco ni llegar
    # al motor: _download lo borra, registra download_checksum_mismatch y
    # aborta con un error en español.
    obj, models_dir = installer
    events = []
    monkeypatch.setattr(dl, 'audit', lambda event, detail='': events.append((event, detail)))

    payload = b'x' * 2048

    class FakeResponse:
        status_code = 200
        headers = {'content-length': str(len(payload))}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size):
            yield payload

    monkeypatch.setattr(dl.requests, 'get', lambda *a, **k: FakeResponse())

    target = models_dir / 'modelo.gguf'
    with pytest.raises(RuntimeError) as excinfo:
        obj._download('https://huggingface.co/a/b/resolve/main/modelo.gguf',
                      target, 'Modelo', expected_sha256='0' * 64)
    assert 'integridad' in str(excinfo.value)
    # El archivo sospechoso se descarta: no queda ni el .gguf, ni su .part,
    # ni un .sha256 que lo legitimara.
    assert not target.exists()
    assert not (models_dir / 'modelo.gguf.part').exists()
    assert not (models_dir / 'modelo.gguf.sha256').exists()
    assert ('download_checksum_mismatch',
            f'modelo.gguf:{hashlib.sha256(payload).hexdigest()}') in events


# ============================================================ mensajes de error
def test_http_message_timeout_is_spanish():
    msg = _http_message(Timeout())
    assert 'conexión' in msg.lower() or 'tardó' in msg.lower()
    assert 'Client Error' not in msg


def test_http_message_404_is_spanish():
    exc = MagicMock()
    exc.response = MagicMock(status_code=404)
    msg = _http_message(exc)
    assert '404' in msg
    assert 'Client Error' not in msg


def test_http_message_403_rate_limit():
    exc = MagicMock()
    exc.response = MagicMock(status_code=403)
    msg = _http_message(exc)
    assert '403' in msg
    assert 'github' in msg.lower() or 'rechazó' in msg.lower()


def test_http_message_429_rate_limit():
    exc = MagicMock()
    exc.response = MagicMock(status_code=429)
    msg = _http_message(exc)
    assert '429' in msg
    assert 'muchas' in msg.lower() or 'peticiones' in msg.lower()


def test_http_message_connection_error():
    msg = _http_message(ReqConnError())
    assert 'conectar' in msg.lower() or 'conexión' in msg.lower()
    assert 'Client Error' not in msg


def test_http_message_401_explains_gated_repos():
    # Los repos con *gating* (Llama oficial, GLM, Qwen3-Coder) devuelven 401.
    # El usuario debe entender que ese modelo no se puede instalar sin cuenta.
    exc = MagicMock()
    exc.response = MagicMock(status_code=401)
    msg = _http_message(exc)
    assert 'autenticación' in msg.lower()
    assert 'HuggingFace' in msg


def test_http_message_unknown_error_has_fallback():
    msg = _http_message(Exception('algo raro'))
    assert msg
    assert 'Client Error' not in msg


# ============================================================ GGUF
def test_read_gguf_metadata_of_valid_file(tmp_path, make_gguf):
    path = make_gguf(tmp_path / 'modelo.gguf', architecture='qwen2', name='Qwen2 7B Instruct')
    meta = read_gguf_metadata(path)
    assert meta['valid'] is True
    assert meta['architecture'] == 'qwen2'
    assert meta['name'] == 'Qwen2 7B Instruct'
    assert meta['version'] == 3


def test_read_gguf_metadata_rejects_html_page(tmp_path):
    path = tmp_path / 'modelo.gguf'
    path.write_bytes(b'<!doctype html><html>404 Not Found</html>' * 100)
    assert read_gguf_metadata(path)['valid'] is False


def test_read_gguf_metadata_handles_missing_file(tmp_path):
    assert read_gguf_metadata(tmp_path / 'no_existe.gguf')['valid'] is False


def test_read_gguf_metadata_survives_truncated_file(tmp_path, make_gguf):
    path = make_gguf(tmp_path / 'cortado.gguf', architecture='qwen2', name='X')
    path.write_bytes(path.read_bytes()[:20])
    assert isinstance(read_gguf_metadata(path), dict)


def test_verify_gguf_accepts_valid_file(tmp_path, make_gguf):
    assert verify_gguf(make_gguf(tmp_path / 'modelo.gguf', pad_to=1_100_000)) is True


def test_verify_gguf_rejects_html_saved_as_gguf(tmp_path):
    # El caso más frustrante: una página de error de 2 KB con extensión .gguf
    # llegaba hasta el motor y fallaba allí con "failed to load model".
    path = tmp_path / 'modelo.gguf'
    path.write_bytes(b'<html><body>404</body></html>' + b' ' * 1_100_000)
    with pytest.raises(RuntimeError) as excinfo:
        verify_gguf(path)
    assert 'GGUF' in str(excinfo.value)


def test_verify_gguf_rejects_incomplete_download(tmp_path, make_gguf):
    with pytest.raises(RuntimeError):
        verify_gguf(make_gguf(tmp_path / 'modelo.gguf'))


def test_verify_gguf_rejects_missing_file(tmp_path):
    with pytest.raises(RuntimeError):
        verify_gguf(tmp_path / 'no_existe.gguf')


# ============================================================ red (opcional)
@pytest.mark.skipif(not __import__('os').environ.get('MATEO_NETWORK_TESTS'),
                    reason='Activa MATEO_NETWORK_TESTS=1 para comprobar el catálogo contra HuggingFace')
def test_every_catalog_url_really_exists():
    """Comprueba contra HuggingFace que cada URL del catálogo responde 200 y que
    el tamaño real coincide con el declarado.

    No se ejecuta por defecto porque necesita red, pero es la prueba que evita
    el fallo más caro de este proyecto: publicar un catálogo con un nombre de
    archivo que ya no existe. Ejecútala antes de cada release:

        set MATEO_NETWORK_TESTS=1 && pytest tests/test_downloader.py -q
    """
    problems = []
    for model_id, entry in MODELS_CATALOG.items():
        for url in entry['files']:
            try:
                response = requests.get(url, stream=True, timeout=30, allow_redirects=True,
                                        headers={'User-Agent': 'MATEO-Windows/1.0'})
                if response.status_code != 200:
                    problems.append(f'{model_id}: HTTP {response.status_code}')
                    continue
                real = round(int(response.headers.get('content-length', 0)) / 1024 ** 3, 2)
                if abs(real - entry['size_gb']) > 0.05:
                    problems.append(f'{model_id}: declarado {entry["size_gb"]} GB, real {real} GB')
                response.close()
            except Exception as exc:
                problems.append(f'{model_id}: {type(exc).__name__}: {exc}')
    assert not problems, 'El catálogo apunta a URLs que fallan:\n' + '\n'.join(problems)
