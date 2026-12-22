"""Hallazgo H-04 (1.6.8, MEDIA) — Piper: JSON con lectura HTTP en streaming.

`services/piper_tts.py::_find_piper_assets` pedía las releases de GitHub
con `requests.get()` sin `stream=True`: el cuerpo se descargaba entero
en memoria antes de que `leer_json` aplicara su tope duro. Ahora usa
`stream=True` y cierra la respuesta siempre (context manager), también
al reintentar. La verificación de que no queda ningún otro
`requests.get()/post()` sin `stream=True` en `piper_tts.py` es por
búsqueda en el código: `_find_piper_assets` es su única llamada HTTP.
"""
import json

import pytest

import services.piper_tts as piper


class _RespRegistradora:
    """Respuesta falsa que registra si se cerró y con qué kwargs se pidió."""

    headers = {}

    def __init__(self, payload):
        self._payload = payload
        self.closed = False
        self.entered = False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=65536):
        yield json.dumps(self._payload).encode('utf-8')

    def close(self):
        self.closed = True

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _releases():
    return [{'tag_name': '2023.11.14-2', 'assets': [
        {'name': 'piper_windows_amd64.zip',
         'browser_download_url': 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip',
         'size': piper.PIPER_ZIP_SIZE_BYTES},
    ]}]


def test_find_piper_assets_pide_con_stream_y_cierra_la_respuesta(monkeypatch):
    llamadas = []
    respuestas = []

    def fake_get(url, timeout=None, headers=None, stream=None):
        llamadas.append({'url': url, 'stream': stream})
        resp = _RespRegistradora(_releases())
        respuestas.append(resp)
        return resp

    monkeypatch.setattr(piper.requests, 'get', fake_get)
    assets = piper._find_piper_assets()
    assert len(assets) == 1
    assert assets[0]['name'] == 'piper_windows_amd64.zip'
    assert llamadas[0]['stream'] is True
    assert respuestas[0].entered is True
    assert respuestas[0].closed is True


def test_find_piper_assets_cierra_la_respuesta_al_reintentar(monkeypatch):
    # Primera respuesta con JSON inválido: `leer_json` la rechaza y se
    # reintenta; las dos respuestas tienen que quedar cerradas.
    monkeypatch.setattr(piper.time, 'sleep', lambda s: None)
    llamadas = []
    respuestas = []

    class _RespRota(_RespRegistradora):
        def iter_content(self, chunk_size=65536):
            yield b'esto no es json'

    def fake_get(url, timeout=None, headers=None, stream=None):
        llamadas.append(stream)
        resp = (_RespRota(None) if len(llamadas) == 1
                else _RespRegistradora(_releases()))
        respuestas.append(resp)
        return resp

    monkeypatch.setattr(piper.requests, 'get', fake_get)
    assets = piper._find_piper_assets()
    assert len(assets) == 1
    assert llamadas == [True, True]
    assert all(r.closed for r in respuestas)


def test_find_piper_assets_cierra_la_respuesta_si_github_devuelve_error(monkeypatch):
    # Un 500 de GitHub: `raise_for_status` levanta dentro del `with` y la
    # respuesta se cierra antes de reintentar (y de rendirse).
    monkeypatch.setattr(piper.time, 'sleep', lambda s: None)
    respuestas = []

    class _RespError(_RespRegistradora):
        def raise_for_status(self):
            import requests as _requests
            raise _requests.exceptions.HTTPError('500 Server Error')

    def fake_get(url, timeout=None, headers=None, stream=None):
        resp = _RespError(_releases())
        respuestas.append(resp)
        return resp

    monkeypatch.setattr(piper.requests, 'get', fake_get)
    with pytest.raises(RuntimeError, match='No se pudo completar'):
        piper._find_piper_assets()
    assert len(respuestas) == piper.MAX_RETRIES
    assert all(r.closed for r in respuestas)
