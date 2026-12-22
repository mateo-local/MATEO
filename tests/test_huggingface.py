"""Pruebas del buscador de HuggingFace.

Es la parte que evita que el catálogo se quede obsoleto: en vez de depender de
una lista escrita a mano, el usuario consulta lo que hay publicado hoy. Se
prueba con respuestas simuladas para no depender de la red, más una prueba
real que solo corre si se pide explícitamente.
"""
import os

import pytest
import requests

import services.downloader as dl
from services.downloader import list_repo_files, search_huggingface

REPO_PAYLOAD = {
    'id': 'Qwen/Qwen3-8B-GGUF',
    'gated': False,
    'cardData': {'license': 'apache-2.0'},
    'siblings': [
        {'rfilename': 'Qwen3-8B-Q8_0.gguf', 'size': 8_700_000_000},
        {'rfilename': 'Qwen3-8B-Q4_K_M.gguf', 'size': 5_020_000_000},
        {'rfilename': 'mmproj-Qwen3-8B.gguf', 'size': 100_000_000},
        {'rfilename': 'qwen3-8b-q4_k_m-00001-of-00002.gguf', 'size': 3_000_000_000},
        {'rfilename': 'README.md', 'size': 1_000},
        {'rfilename': 'tokenizer.json', 'size': 2_000},
    ],
}

SEARCH_PAYLOAD = [
    {'id': 'Qwen/Qwen3-8B-GGUF', 'downloads': 1000, 'likes': 10, 'gated': False,
     'lastModified': '2026-08-01T10:00:00.000Z'},
    {'id': 'someone/gated-model-GGUF', 'downloads': 500, 'gated': True,
     'lastModified': '2026-07-01T10:00:00.000Z'},
    {'id': 'id-invalido-sin-barra', 'downloads': 400, 'gated': False},
    {'id': '../../etc/passwd', 'downloads': 300, 'gated': False},
    {'id': 'a/b/c', 'downloads': 200, 'gated': False},
]


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(response=self)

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
        return self._payload


def _patch_get(monkeypatch, payload, status=200, capture=None):
    def fake_get(url, **kwargs):
        if capture is not None:
            capture['url'] = url
            capture['params'] = kwargs.get('params')
        return FakeResponse(payload, status)
    monkeypatch.setattr(dl.requests, 'get', fake_get)


# ============================================================ búsqueda
def test_search_normalizes_results(monkeypatch):
    _patch_get(monkeypatch, SEARCH_PAYLOAD)
    results = search_huggingface('qwen3')
    assert results
    first = results[0]
    assert first['id'] == 'Qwen/Qwen3-8B-GGUF'
    assert first['downloads'] == 1000
    assert first['gated'] is False
    assert first['updated'] == '2026-08-01'


def test_search_drops_ids_that_are_not_user_slash_model(monkeypatch):
    # Un id como "../../etc/passwd" acabaría dentro de una URL: se descarta.
    _patch_get(monkeypatch, SEARCH_PAYLOAD)
    ids = [r['id'] for r in search_huggingface('qwen3')]
    assert 'id-invalido-sin-barra' not in ids
    assert '../../etc/passwd' not in ids
    assert 'a/b/c' not in ids


def test_search_keeps_gated_repos_but_flags_them(monkeypatch):
    # Un repo con *gating* existe pero no se puede descargar sin cuenta: se
    # muestra marcado en lugar de ocultarse, para que el usuario lo entienda.
    _patch_get(monkeypatch, SEARCH_PAYLOAD)
    gated = next(r for r in search_huggingface('qwen3') if r['id'] == 'someone/gated-model-GGUF')
    assert gated['gated'] is True


def test_search_sends_the_expected_query(monkeypatch):
    capture = {}
    _patch_get(monkeypatch, SEARCH_PAYLOAD, capture=capture)
    search_huggingface('mistral', limit=5)
    assert capture['params']['search'] == 'mistral'
    assert capture['params']['filter'] == 'gguf'
    assert capture['params']['sort'] == 'downloads'
    assert capture['params']['limit'] == 5


def test_search_with_empty_query_returns_nothing(monkeypatch):
    called = []
    monkeypatch.setattr(dl.requests, 'get', lambda *a, **k: called.append(1))
    assert search_huggingface('') == []
    assert search_huggingface('   ') == []
    assert search_huggingface(None) == []
    assert not called, 'No debe consultar la red sin término de búsqueda'


def test_search_clamps_the_limit(monkeypatch):
    capture = {}
    _patch_get(monkeypatch, SEARCH_PAYLOAD, capture=capture)
    search_huggingface('x', limit=9999)
    assert capture['params']['limit'] <= 50


def test_search_translates_network_errors(monkeypatch):
    _patch_get(monkeypatch, {}, status=429)
    with pytest.raises(RuntimeError) as excinfo:
        search_huggingface('qwen3')
    assert '429' in str(excinfo.value)
    assert 'Client Error' not in str(excinfo.value)


def test_search_tolerates_a_non_list_response(monkeypatch):
    _patch_get(monkeypatch, {'error': 'algo'})
    assert search_huggingface('qwen3') == []


# ============================================================ archivos
def test_list_repo_files_returns_only_gguf(monkeypatch):
    _patch_get(monkeypatch, REPO_PAYLOAD)
    data = list_repo_files('Qwen/Qwen3-8B-GGUF')
    names = [f['name'] for f in data['files']]
    assert 'README.md' not in names
    assert 'tokenizer.json' not in names
    assert 'Qwen3-8B-Q4_K_M.gguf' in names


def test_list_repo_files_sorts_by_size(monkeypatch):
    _patch_get(monkeypatch, REPO_PAYLOAD)
    sizes = [f['bytes'] for f in list_repo_files('Qwen/Qwen3-8B-GGUF')['files']]
    assert sizes == sorted(sizes)


def test_list_repo_files_flags_projectors_and_parts(monkeypatch):
    _patch_get(monkeypatch, REPO_PAYLOAD)
    files = {f['name']: f for f in list_repo_files('Qwen/Qwen3-8B-GGUF')['files']}
    assert files['mmproj-Qwen3-8B.gguf']['vision_projector'] is True
    assert files['qwen3-8b-q4_k_m-00001-of-00002.gguf']['parts'] is True
    assert files['Qwen3-8B-Q4_K_M.gguf']['parts'] is False
    assert files['Qwen3-8B-Q4_K_M.gguf']['vision_projector'] is False


def test_list_repo_files_reports_size_in_gb(monkeypatch):
    _patch_get(monkeypatch, REPO_PAYLOAD)
    files = {f['name']: f for f in list_repo_files('Qwen/Qwen3-8B-GGUF')['files']}
    assert files['Qwen3-8B-Q4_K_M.gguf']['size_gb'] == pytest.approx(4.68, abs=0.01)


def test_list_repo_files_includes_license(monkeypatch):
    _patch_get(monkeypatch, REPO_PAYLOAD)
    assert list_repo_files('Qwen/Qwen3-8B-GGUF')['license'] == 'apache-2.0'


def test_list_repo_files_rejects_bad_repo_id(monkeypatch):
    called = []
    monkeypatch.setattr(dl.requests, 'get', lambda *a, **k: called.append(1))
    for bad in ('../../etc', 'a', 'a/b/c', 'http://evil/x'):
        with pytest.raises(ValueError):
            list_repo_files(bad)
    assert not called, 'No debe consultar la red con un id inválido'


def test_list_repo_files_handles_missing_sizes(monkeypatch):
    payload = {'id': 'a/b', 'siblings': [{'rfilename': 'modelo.gguf'}]}
    _patch_get(monkeypatch, payload)
    files = list_repo_files('a/b')['files']
    assert files[0]['size_gb'] is None
    assert files[0]['bytes'] == 0


def test_list_repo_files_skips_traversal_names(monkeypatch):
    payload = {'id': 'a/b', 'siblings': [
        {'rfilename': '../evil.gguf', 'size': 1},
        {'rfilename': 'bueno.gguf', 'size': 1},
    ]}
    _patch_get(monkeypatch, payload)
    names = [f['name'] for f in list_repo_files('a/b')['files']]
    assert names == ['bueno.gguf']


# ============================================================ red (opcional)
@pytest.mark.skipif(not os.environ.get('MATEO_NETWORK_TESTS'),
                    reason='Activa MATEO_NETWORK_TESTS=1 para consultar HuggingFace de verdad')
def test_live_search_and_file_listing():
    results = search_huggingface('qwen3')
    assert results, 'La búsqueda no devolvió nada'
    assert all('/' in r['id'] for r in results)

    data = list_repo_files('Qwen/Qwen3-8B-GGUF')
    assert data['license'] == 'apache-2.0'
    assert any(f['name'] == 'Qwen3-8B-Q4_K_M.gguf' for f in data['files'])
