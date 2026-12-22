"""D-02: validación compartida de respuestas externas."""
import json
from unittest.mock import MagicMock

import pytest
import requests

from core.respuestas_externas import (
    MAX_JSON_BYTES,
    RespuestaExternaError,
    comprobar_content_length,
    comprobar_tipo_contenido,
    exigir_ok,
    leer_bytes_limitados,
    leer_json,
    mensaje_error_http,
    resumen_error_seguro,
)
from requests.exceptions import ConnectionError as ReqConnError
from requests.exceptions import Timeout


def _respuesta(status=200, headers=None, json_datos=None, json_roto=False):
    resp = MagicMock()
    resp.status_code = status
    resp.ok = 200 <= status < 300
    resp.headers = headers or {}
    # `leer_json` lee el cuerpo por trozos con tope (`iter_content`), no
    # con `resp.json()`: el fake entrega los bytes tal cual.
    if json_roto:
        cuerpo = b'esto no es json{'
    else:
        cuerpo = json.dumps(json_datos).encode('utf-8')
    resp.iter_content = lambda chunk_size: iter([cuerpo])
    return resp


# ------------------------------------------------------- mensaje_error_http
def test_mensaje_timeout_y_conexion_en_espanol():
    assert 'tardó' in mensaje_error_http(Timeout())
    assert 'conexión' in mensaje_error_http(Timeout()).lower()
    assert 'Client Error' not in mensaje_error_http(Timeout())
    msg = mensaje_error_http(ReqConnError(), servicio='DuckDuckGo')
    assert 'DuckDuckGo' in msg
    assert 'internet' in msg.lower()


def test_mensaje_codigos_http():
    for code, trozo in ((401, '401'), (403, '403'), (404, '404'),
                        (429, '429'), (500, '500')):
        exc = MagicMock()
        exc.response = MagicMock(status_code=code)
        # MagicMock no es Timeout/ConnectionError: cae en la rama de código.
        assert trozo in mensaje_error_http(exc, servicio='HuggingFace/GitHub')


def test_mensaje_403_de_huggingface_menciona_el_servicio():
    exc = MagicMock()
    exc.response = MagicMock(status_code=403)
    assert 'rechazó' in mensaje_error_http(exc, servicio='HuggingFace/GitHub').lower()


def test_mensaje_no_incluye_la_url():
    exc = requests.exceptions.HTTPError('404 Client Error for url: https://ejemplo.com/secreto')
    exc.response = MagicMock(status_code=404)
    assert 'ejemplo.com' not in mensaje_error_http(exc)
    assert 'secreto' not in mensaje_error_http(exc)


# ------------------------------------------------------- resumen_error_seguro
def test_resumen_solo_tipo_y_estado():
    exc = requests.exceptions.HTTPError('403 for url: https://api.telegram.org/botTOKEN/getMe')
    exc.response = MagicMock(status_code=403)
    resumen = resumen_error_seguro(exc)
    assert resumen == 'HTTPError (HTTP 403)'
    assert 'TOKEN' not in resumen
    assert 'telegram' not in resumen.lower()
    assert resumen_error_seguro(Timeout()) == 'Timeout'
    assert resumen_error_seguro(ReqConnError()) == 'ConnectionError'


# ---------------------------------------------------------------- exigir_ok
def test_exigir_ok_pasa_con_200_y_traduce_403_429():
    assert exigir_ok(_respuesta(200), 'DuckDuckGo').status_code == 200
    with pytest.raises(RespuestaExternaError, match='403'):
        exigir_ok(_respuesta(403), 'DuckDuckGo')
    with pytest.raises(RespuestaExternaError, match='429'):
        exigir_ok(_respuesta(429), 'DuckDuckGo')
    with pytest.raises(RespuestaExternaError, match='404'):
        exigir_ok(_respuesta(404), 'DuckDuckGo')


# ------------------------------------------------- content-length y content-type
def test_content_length_por_encima_del_tope_se_rechaza_antes_de_leer():
    resp = _respuesta(headers={'Content-Length': '999999999'})
    with pytest.raises(RespuestaExternaError, match='demasiado grande'):
        comprobar_content_length(resp, 1024, 'la página')
    assert comprobar_content_length(_respuesta(headers={'Content-Length': '10'}), 1024, 'x') == 10
    assert comprobar_content_length(_respuesta(headers={}), 1024, 'x') == 0


def test_tipo_contenido_no_permitido_se_rechaza():
    resp = _respuesta(headers={'Content-Type': 'application/pdf'})
    with pytest.raises(RespuestaExternaError, match='no es del tipo esperado'):
        comprobar_tipo_contenido(resp, ('text/html', 'text/plain'), 'la página')
    assert 'text/html' in comprobar_tipo_contenido(
        _respuesta(headers={'Content-Type': 'text/html; charset=utf-8'}),
        ('text/html',), 'la página')
    # Sin Content-Type no se rechaza: se valida después por el contenido.
    assert comprobar_tipo_contenido(_respuesta(headers={}), ('text/html',), 'x') == ''


# ------------------------------------------------------------------ leer_json
def test_leer_json_valido_y_con_forma_esperada():
    assert leer_json(_respuesta(json_datos={'a': 1}), 'GitHub', esperado=dict) == {'a': 1}
    assert leer_json(_respuesta(json_datos=[1, 2]), 'GitHub', esperado=list) == [1, 2]


def test_leer_json_roto_o_con_otra_forma_es_error():
    with pytest.raises(RespuestaExternaError, match='no es JSON'):
        leer_json(_respuesta(json_roto=True), 'GitHub')
    with pytest.raises(RespuestaExternaError, match='forma inesperada'):
        leer_json(_respuesta(json_datos=[1]), 'GitHub', esperado=dict)
    with pytest.raises(RespuestaExternaError, match='demasiado grande'):
        leer_json(_respuesta(headers={'Content-Length': str(MAX_JSON_BYTES + 1)},
                             json_datos={}), 'GitHub')


def test_leer_json_sin_content_length_corta_por_tope_real():
    """A-11: sin `Content-Length`, el tope lo marcan los bytes leídos de
    verdad, no lo declarado: un cuerpo gigante se aborta a mitad."""
    resp = _respuesta()
    grande = b'{"a": "' + b'x' * (MAX_JSON_BYTES + 1) + b'"}'
    resp.iter_content = lambda chunk_size: iter([grande[:1000], grande[1000:]])
    with pytest.raises(RespuestaExternaError, match='demasiado grande'):
        leer_json(resp, 'GitHub')


def test_leer_json_content_length_mentiroso_no_cuela():
    """A-11: un servidor que declara 10 bytes y manda 2.000 no cuela: el
    tope se aplica a lo leído, no a lo declarado."""
    resp = _respuesta(headers={'Content-Length': '10'})
    grande = b'{"a": "' + b'x' * 2000 + b'"}'
    resp.iter_content = lambda chunk_size: iter([grande])
    with pytest.raises(RespuestaExternaError, match='demasiado grande'):
        leer_json(resp, 'GitHub', max_bytes=1024)


# ------------------------------------------------------- leer_bytes_limitados
def test_leer_bytes_limitados_corta_al_pasar_el_tope():
    resp = _respuesta()
    resp.iter_content = lambda chunk_size: iter([b'x' * 100, b'y' * 100])
    with pytest.raises(RespuestaExternaError, match='demasiado grande'):
        leer_bytes_limitados(resp, 150, 'la página')
    resp.iter_content = lambda chunk_size: iter([b'abc'])
    assert leer_bytes_limitados(resp, 150, 'la página') == b'abc'


def test_leer_bytes_limitados_convierte_un_corte_de_red():
    resp = _respuesta()

    def _corta(chunk_size):
        yield b'abc'
        raise requests.exceptions.ConnectionError('se cortó')

    resp.iter_content = _corta
    with pytest.raises(RespuestaExternaError, match='cortó'):
        leer_bytes_limitados(resp, 10000, 'la página')
