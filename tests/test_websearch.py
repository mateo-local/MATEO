"""Pruebas de la búsqueda web (DuckDuckGo) y de su interruptor.

Ninguna prueba sale a internet de verdad: `requests.get` se sustituye por
un doble que devuelve HTML como el de `html.duckduckgo.com`.
"""
import json

import pytest
import requests

import core.storage as storage_module
from core.config import DEFAULT, _sanitize, load_settings
from core.tools import Toolbox
from services.websearch import WebSearchError, buscar

# HTML mínimo con la forma real de DuckDuckGo: el enlace es una redirección
# `//duckduckgo.com/l/?uddg=<url-codificada>` y el resumen va aparte.
HTML_DOS_RESULTADOS = """
<html><body>
<div class="result">
  <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fnoticia">Noticia de ejemplo</a>
  <a class="result__snippet" href="https://example.com/noticia">Resumen de la noticia.</a>
</div>
<div class="result">
  <a class="result__a" href="https://segundo.example.org/pagina">Segunda página</a>
  <a class="result__snippet" href="https://segundo.example.org/pagina">Otro resumen.</a>
</div>
</body></html>
"""

HTML_SIN_RESULTADOS = '<html><body><p>No more results.</p></body></html>'


class FakeResponse:
    def __init__(self, text='', status_code=200, headers=None):
        self.text = text
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self.headers = dict(headers or {})
        self.encoding = 'utf-8'

    def iter_content(self, chunk_size=65536):
        # `buscar()` lee por trozos con tope ([1.6.5 agente D]): el doble
        # entrega el cuerpo en trozos como una respuesta con stream=True.
        datos = self.text.encode('utf-8')
        for inicio in range(0, len(datos), chunk_size):
            yield datos[inicio:inicio + chunk_size]


def _fake_get(monkeypatch, text='', status_code=200, exc=None,
              response_headers=None):
    """Sustituye la sesión segura por un doble que devuelve HTML fijo.

    La sesión segura real (`sesion_segura`) hace la validación anti-SSRF
    con el DNS del equipo, y en este entorno el DNS resuelve cualquier
    host a 198.18.x.x (rango reservado, no público): aquí se prueba el
    buscador, no la validación, que tiene sus pruebas en
    `test_research.py`."""
    from types import SimpleNamespace

    def fake(url, params=None, headers=None, timeout=None, **kwargs):
        if exc is not None:
            raise exc
        fake.last = {'url': url, 'params': params, 'timeout': timeout,
                     'stream': kwargs.get('stream')}
        return FakeResponse(text, status_code, headers=response_headers)
    monkeypatch.setattr('services.websearch.sesion_segura',
                        lambda: SimpleNamespace(get=fake))
    return fake


@pytest.fixture
def store(tmp_path):
    storage_module.DB = tmp_path / 'websearch.db'
    return storage_module.Store()


# ------------------------------------------------------------------ servicio
def test_busqueda_correcta_devuelve_titulo_url_y_resumen(monkeypatch):
    _fake_get(monkeypatch, HTML_DOS_RESULTADOS)
    resultados = buscar('noticias de hoy')
    assert len(resultados) == 2
    assert resultados[0]['titulo'] == 'Noticia de ejemplo'
    # La redirección uddg se decodifica a la URL de destino.
    assert resultados[0]['url'] == 'https://example.com/noticia'
    assert resultados[0]['resumen'] == 'Resumen de la noticia.'
    assert resultados[1]['url'] == 'https://segundo.example.org/pagina'


def test_busqueda_envia_la_consulta_y_respeta_el_timeout(monkeypatch):
    fake = _fake_get(monkeypatch, HTML_SIN_RESULTADOS)
    buscar('clima en culiacán')
    assert fake.last['params'] == {'q': 'clima en culiacán'}
    assert fake.last['timeout'] == 10
    assert 'html.duckduckgo.com' in fake.last['url']


def test_sin_resultados_devuelve_lista_vacia(monkeypatch):
    _fake_get(monkeypatch, HTML_SIN_RESULTADOS)
    assert buscar('zxqvkj asdfgh') == []


def test_error_de_red_es_un_error_claro_no_un_crash(monkeypatch):
    _fake_get(monkeypatch, exc=requests.exceptions.ConnectionError('sin red'))
    with pytest.raises(WebSearchError) as excinfo:
        buscar('algo')
    assert 'internet' in str(excinfo.value).lower()


def test_bloqueo_de_duckduckgo_es_un_error_claro(monkeypatch):
    _fake_get(monkeypatch, '', status_code=403)
    with pytest.raises(WebSearchError) as excinfo:
        buscar('algo')
    assert '403' in str(excinfo.value)


def test_consulta_vacia_es_un_error(monkeypatch):
    with pytest.raises(WebSearchError):
        buscar('   ')


# --------------------------------- contrato del parser: sin snippet y sin formato
HTML_RESULTADO_SIN_SNIPPET = """
<html><body>
<div class="result">
  <a class="result__a" href="https://solo-titulo.example.com/pagina">Solo título</a>
</div>
<div class="result">
  <a class="result__a" href="https://con-resumen.example.com/pagina">Con resumen</a>
  <a class="result__snippet" href="https://con-resumen.example.com/pagina">Tiene resumen.</a>
</div>
</body></html>
"""

HTML_TRES_RESULTADOS_UNO_SIN_SNIPPET = """
<html><body>
<div class="result">
  <a class="result__a" href="https://uno.example.com">Uno</a>
  <a class="result__snippet" href="https://uno.example.com">Resumen uno.</a>
</div>
<div class="result">
  <a class="result__a" href="https://dos.example.com">Dos</a>
</div>
<div class="result">
  <a class="result__a" href="https://tres.example.com">Tres</a>
  <a class="result__snippet" href="https://tres.example.com">Resumen tres.</a>
</div>
</body></html>
"""

HTML_FORMATO_DESCONOCIDO = """
<html><body>
<div class="otra-cosa">
  <a class="enlace" href="https://desconocido.example.com">Algo</a>
  <p>Esta página no es DuckDuckGo o cambió de formato.</p>
</div>
</body></html>
"""


def test_resultado_sin_snippet_se_conserva_con_resumen_vacio(monkeypatch):
    # Antes el parser emparejaba por orden y un resultado sin snippet se
    # descartaba en silencio. Ahora queda con resumen ''.
    _fake_get(monkeypatch, HTML_RESULTADO_SIN_SNIPPET)
    resultados = buscar('algo')
    assert len(resultados) == 2
    assert resultados[0]['titulo'] == 'Solo título'
    assert resultados[0]['url'] == 'https://solo-titulo.example.com/pagina'
    assert resultados[0]['resumen'] == ''
    assert resultados[1]['resumen'] == 'Tiene resumen.'


def test_resultado_del_medio_sin_snippet_no_desplaza_los_demas(monkeypatch):
    _fake_get(monkeypatch, HTML_TRES_RESULTADOS_UNO_SIN_SNIPPET)
    resultados = buscar('algo')
    assert [r['titulo'] for r in resultados] == ['Uno', 'Dos', 'Tres']
    assert resultados[1]['resumen'] == ''
    assert resultados[0]['resumen'] == 'Resumen uno.'
    assert resultados[2]['resumen'] == 'Resumen tres.'


def test_html_con_formato_desconocido_es_error_no_lista_vacia(monkeypatch):
    # Si DuckDuckGo cambia el HTML, devolver [] mentiría: el modelo lo
    # presentaría como "sin resultados". Tiene que ser un error distinguible.
    _fake_get(monkeypatch, HTML_FORMATO_DESCONOCIDO)
    with pytest.raises(WebSearchError) as excinfo:
        buscar('algo')
    assert 'formato' in str(excinfo.value).lower()


def test_pagina_vacia_es_error_no_lista_vacia(monkeypatch):
    _fake_get(monkeypatch, '')
    with pytest.raises(WebSearchError) as excinfo:
        buscar('algo')
    assert 'formato' in str(excinfo.value).lower()


def test_herramienta_con_formato_desconocido_lo_explica_al_modelo(store, monkeypatch):
    _fake_get(monkeypatch, HTML_FORMATO_DESCONOCIDO)
    box = Toolbox(store, settings={'websearch': True})
    resultado = box.execute('buscar_web', json.dumps({'consulta': 'algo'}))
    assert 'No se pudo buscar' in resultado
    assert 'formato' in resultado.lower()


# ------------------------------------------------------- herramienta / ajustes
def test_busqueda_apagada_por_defecto():
    assert DEFAULT['websearch'] is False
    assert _sanitize({})['websearch'] is False
    assert load_settings().get('websearch') is False


def test_herramienta_no_se_ofrece_con_el_interruptor_apagado(store):
    box = Toolbox(store, settings={})
    nombres = [t['function']['name'] for t in box.definitions()]
    assert 'buscar_web' not in nombres


def test_herramienta_se_ofrece_con_el_interruptor_encendido(store):
    box = Toolbox(store, settings={'websearch': True})
    nombres = [t['function']['name'] for t in box.definitions()]
    assert 'buscar_web' in nombres


def test_herramienta_bloqueada_cuando_el_interruptor_esta_apagado(store):
    box = Toolbox(store, settings={'websearch': False})
    resultado = box.execute('buscar_web', json.dumps({'consulta': 'algo'}))
    assert 'desactivada' in resultado.lower()


def test_herramienta_devuelve_resultados_al_modelo(store, monkeypatch):
    _fake_get(monkeypatch, HTML_DOS_RESULTADOS)
    box = Toolbox(store, settings={'websearch': True})
    resultado = box.execute('buscar_web', json.dumps({'consulta': 'noticias de hoy'}))
    assert 'Noticia de ejemplo' in resultado
    assert 'https://example.com/noticia' in resultado
    assert box.used and box.used[0]['name'] == 'buscar_web'


def test_herramienta_sin_resultados_lo_dice(store, monkeypatch):
    _fake_get(monkeypatch, HTML_SIN_RESULTADOS)
    box = Toolbox(store, settings={'websearch': True})
    resultado = box.execute('buscar_web', json.dumps({'consulta': 'zxqvkj asdfgh'}))
    assert 'ningún resultado' in resultado.lower()


def test_herramienta_con_error_de_red_lo_explica_al_modelo(store, monkeypatch):
    _fake_get(monkeypatch, exc=requests.exceptions.ConnectionError('sin red'))
    box = Toolbox(store, settings={'websearch': True})
    resultado = box.execute('buscar_web', json.dumps({'consulta': 'algo'}))
    assert 'internet' in resultado.lower()


def test_herramienta_sin_consulta_lo_dice(store):
    box = Toolbox(store, settings={'websearch': True})
    assert 'falta' in box.execute('buscar_web', '{}').lower()
