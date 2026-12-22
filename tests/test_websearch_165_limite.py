"""DuckDuckGo con límite de tamaño — [1.6.5 agente D].

Hallazgo (REAL, verificado contra `services/websearch.py:397-419`): la
respuesta HTML de DuckDuckGo se cargaba completa en memoria con
`parser.feed(respuesta.text)`, sin `stream=True`, sin comprobar
`Content-Length` y sin ningún máximo de bytes.

Arreglo: `buscar()` pide la respuesta con `stream=True`, rechaza antes de
leer nada si el `Content-Length` declarado supera `MAX_RESPUESTA_BYTES`
(1 MB) y lee por trozos con tope duro (`comprobar_content_length` +
`leer_bytes_limitados`, el mismo patrón compartido que
`leer_pagina_detalle` en `services/research.py`).

Ninguna prueba sale a internet de verdad: la sesión segura se sustituye
por un doble con `iter_content` por trozos.
"""
from types import SimpleNamespace

import pytest

from services.websearch import MAX_RESPUESTA_BYTES, WebSearchError, buscar

HTML_DOS_RESULTADOS = """
<html><body>
<div class="result">
  <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fnoticia">Noticia de ejemplo</a>
  <a class="result__snippet" href="https://example.com/noticia">Resumen de la noticia.</a>
</div>
</body></html>
"""


class FakeResponse:
    def __init__(self, chunks, status_code=200, headers=None, encoding='utf-8'):
        self._chunks = list(chunks)
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self.headers = dict(headers or {})
        self.encoding = encoding
        self.iter_content_calls = 0

    @property
    def text(self):
        # Si `buscar()` volviera a usar `.text`, este test lo cazaría:
        # el cuerpo solo existe por trozos.
        raise AssertionError('buscar() no debe leer respuesta.text')

    def iter_content(self, chunk_size=65536):
        self.iter_content_calls += 1
        yield from self._chunks


def _fake_get(monkeypatch, response):
    def fake(url, params=None, headers=None, timeout=None, **kwargs):
        fake.last = {'url': url, 'params': params, 'timeout': timeout,
                     'stream': kwargs.get('stream')}
        return response
    monkeypatch.setattr('services.websearch.sesion_segura',
                        lambda: SimpleNamespace(get=fake))
    return fake


def _chunks_of(data, size=65536):
    return [data[i:i + size] for i in range(0, len(data), size)]


def test_busqueda_pide_stream_y_lee_por_trozos(monkeypatch):
    fake = _fake_get(monkeypatch, FakeResponse(
        _chunks_of(HTML_DOS_RESULTADOS.encode('utf-8'), 100)))
    resultados = buscar('noticias de hoy')
    assert fake.last['stream'] is True
    assert len(resultados) == 1
    assert resultados[0]['titulo'] == 'Noticia de ejemplo'
    assert resultados[0]['url'] == 'https://example.com/noticia'


def test_content_length_grande_se_rechaza_antes_de_leer(monkeypatch):
    respuesta = FakeResponse(
        _chunks_of(HTML_DOS_RESULTADOS.encode('utf-8')),
        headers={'Content-Length': str(MAX_RESPUESTA_BYTES + 1)})
    _fake_get(monkeypatch, respuesta)
    with pytest.raises(WebSearchError) as excinfo:
        buscar('algo')
    assert 'grande' in str(excinfo.value).lower()
    # No se leyó ni un trozo: el rechazo fue por la cabecera declarada.
    assert respuesta.iter_content_calls == 0


def test_cuerpo_grande_sin_content_length_se_corta(monkeypatch):
    # Cuerpo válido al principio y relleno después, sin Content-Length:
    # la lectura por trozos tiene que cortarlo al superar el tope en vez
    # de cargarlo entero en memoria.
    relleno = b'<!-- ' + b'x' * (MAX_RESPUESTA_BYTES + 1024) + b' -->'
    cuerpo = HTML_DOS_RESULTADOS.encode('utf-8') + relleno
    _fake_get(monkeypatch, FakeResponse(_chunks_of(cuerpo)))
    with pytest.raises(WebSearchError) as excinfo:
        buscar('algo')
    assert 'grande' in str(excinfo.value).lower()


def test_cuerpo_justo_bajo_el_limite_se_lee_entero(monkeypatch):
    # Relleno dentro de un comentario HTML hasta quedar justo por debajo
    # del tope: una página grande pero legítima no se rechaza.
    relleno = b'<!-- ' + b'x' * (MAX_RESPUESTA_BYTES - len(HTML_DOS_RESULTADOS) - 100) + b' -->'
    cuerpo = HTML_DOS_RESULTADOS.encode('utf-8') + relleno
    assert len(cuerpo) < MAX_RESPUESTA_BYTES
    _fake_get(monkeypatch, FakeResponse(_chunks_of(cuerpo)))
    resultados = buscar('algo')
    assert len(resultados) == 1
    assert resultados[0]['titulo'] == 'Noticia de ejemplo'


def test_content_length_mentiroso_no_evita_el_tope(monkeypatch):
    # El servidor declara poco pero entrega mucho: el tope por trozos es
    # el que manda, no la cabecera.
    relleno = b'<!-- ' + b'x' * (MAX_RESPUESTA_BYTES + 1024) + b' -->'
    cuerpo = HTML_DOS_RESULTADOS.encode('utf-8') + relleno
    _fake_get(monkeypatch, FakeResponse(
        _chunks_of(cuerpo), headers={'Content-Length': '1234'}))
    with pytest.raises(WebSearchError) as excinfo:
        buscar('algo')
    assert 'grande' in str(excinfo.value).lower()
