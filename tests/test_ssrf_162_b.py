"""V-05 (1.6.2, agente B): SSRF — las dos rutas de `requests` y el proxy.

Hallazgos de la re-auditoría de ChatGPT sobre 1.6.1:

· Problema A: `_AdaptadorSeguro` solo sobrescribía
  `get_connection_with_tls_context` (ruta de Requests >= 2.32), pero
  `requirements.txt` permitía Requests 2.31, donde ese método no existe y
  `send()` llamaba a `get_connection`: la protección quedaba inactiva.
  El arreglo sobrescribe AMBOS métodos con la misma validación y sube el
  mínimo a 2.32 (la ruta 2.31 queda como red de seguridad).
· Problema B: la sesión segura heredaba los proxies del entorno
  (`trust_env=True` por defecto) y el adaptador, con proxy, solo validaba
  el destino y dejaba que el proxy resolviera y conectara, rompiendo el
  anclaje a la IP validada. El arreglo pone `trust_env=False` en la sesión
  y hace que el adaptador RECHACE cualquier petición con proxy.

Ninguna prueba sale a internet de verdad: `getaddrinfo` se mockea con
IPs conocidas (el DNS de este entorno resuelve cualquier host a
198.18.x.x, rango reservado, no público).
"""
import re
import socket as _socket

import pytest
import requests

from services.websearch import (URLNoPublicaError, _AdaptadorSeguro,
                                sesion_segura)

URLS_PRIVADAS = (
    'http://localhost/admin',
    'http://127.0.0.1/admin',
    'http://10.0.0.5/',
    'http://192.168.1.1/',
    'http://172.16.0.1/',
    'http://169.254.169.254/latest/meta-data/',
    'http://[::1]/',
    'http://[::ffff:127.0.0.1]/',
    'http://0.0.0.0/',
    'http://100.64.0.1/',
)


def _gai_segun_host(mapa):
    def falso(host, puerto, *args, **kwargs):
        ips = mapa.get(host)
        if ips is None:
            raise _socket.gaierror('no existe')
        return [(_socket.AF_INET, _socket.SOCK_STREAM, 6, '', (ip, puerto or 443))
                for ip in ips]
    return falso


@pytest.fixture
def dns_publico(monkeypatch):
    monkeypatch.setattr('services.websearch.socket.getaddrinfo',
                        _gai_segun_host({'example.com': ['93.184.216.34']}))
    return monkeypatch


# ------------------------------------------------- problema A: las dos rutas
def test_ambas_rutas_sobrescritas_en_el_adaptador():
    # Si una de las dos falta, una versión de Requests queda sin proteger.
    assert 'get_connection_with_tls_context' in _AdaptadorSeguro.__dict__
    assert 'get_connection' in _AdaptadorSeguro.__dict__


@pytest.mark.parametrize('url', URLS_PRIVADAS)
def test_ruta_tls_rechaza_destinos_privados(url):
    adaptador = _AdaptadorSeguro()
    peticion = requests.Request('GET', url).prepare()
    with pytest.raises(URLNoPublicaError):
        adaptador.get_connection_with_tls_context(peticion, True, proxies={})


@pytest.mark.parametrize('url', URLS_PRIVADAS)
def test_ruta_231_rechaza_destinos_privados(url):
    # Simula el flujo de Requests 2.31: `send()` llamaba a `get_connection`
    # (el método TLS no existía) y es esa la ruta que antes no se protegía.
    adaptador = _AdaptadorSeguro()
    with pytest.raises(URLNoPublicaError):
        adaptador.get_connection(url, proxies={})


def test_ruta_tls_acepta_publico_y_ancla_ip(dns_publico):
    adaptador = _AdaptadorSeguro()
    peticion = requests.Request('GET', 'https://example.com:8443/articulo').prepare()
    conexion = adaptador.get_connection_with_tls_context(peticion, True, proxies={})
    assert conexion.host == '93.184.216.34'  # se conecta a la IP validada
    assert conexion.port == 8443
    assert conexion.assert_hostname == 'example.com'
    assert conexion.conn_kw.get('server_hostname') == 'example.com'  # SNI
    assert peticion.headers['Host'] == 'example.com:8443'


def test_ruta_231_acepta_publico_y_ancla_ip(dns_publico):
    adaptador = _AdaptadorSeguro()
    conexion = adaptador.get_connection('https://example.com:8443/articulo',
                                        proxies={})
    assert conexion.host == '93.184.216.34'  # se conecta a la IP validada
    assert conexion.port == 8443
    assert conexion.assert_hostname == 'example.com'
    assert conexion.conn_kw.get('server_hostname') == 'example.com'  # SNI
    conexion_http = adaptador.get_connection('http://example.com/x', proxies={})
    assert conexion_http.host == '93.184.216.34'
    assert conexion_http.port == 80


def test_minimo_requests_en_requirements_es_232_o_mas(tmp_path):
    # El mínimo subió de 2.31 a 2.32: la ruta TLS es la normal y la de 2.31
    # queda solo como red de seguridad. Se lee el requirements real del
    # proyecto, no una copia.
    import pathlib
    raiz = pathlib.Path(__file__).resolve().parents[1]
    texto = (raiz / 'requirements.txt').read_text(encoding='utf-8')
    linea = next(l for l in texto.splitlines()
                 if l.strip().startswith('requests>='))
    minimo = re.search(r'requests>=([0-9.]+)', linea).group(1)
    mayor, menor = (int(p) for p in minimo.split('.')[:2])
    assert (mayor, menor) >= (2, 32), linea


# ------------------------------------------------ problema B: nada de proxies
def test_ruta_tls_rechaza_cualquier_proxy(dns_publico):
    adaptador = _AdaptadorSeguro()
    peticion = requests.Request('GET', 'https://example.com/x').prepare()
    with pytest.raises(URLNoPublicaError, match='proxy'):
        adaptador.get_connection_with_tls_context(
            peticion, True, proxies={'https': 'http://127.0.0.1:8888'})


def test_ruta_231_rechaza_cualquier_proxy(dns_publico):
    adaptador = _AdaptadorSeguro()
    with pytest.raises(URLNoPublicaError, match='proxy'):
        adaptador.get_connection('https://example.com/x',
                                 proxies={'https': 'http://127.0.0.1:8888'})


def test_sesion_segura_no_hereda_proxies_del_entorno(monkeypatch):
    monkeypatch.setenv('HTTP_PROXY', 'http://127.0.0.1:8888')
    monkeypatch.setenv('HTTPS_PROXY', 'http://127.0.0.1:8888')
    monkeypatch.setenv('http_proxy', 'http://127.0.0.1:8888')
    monkeypatch.setenv('https_proxy', 'http://127.0.0.1:8888')
    monkeypatch.setenv('ALL_PROXY', 'http://127.0.0.1:8888')
    sesion = sesion_segura()
    assert sesion.trust_env is False
    assert sesion.proxies == {}
    # Esto es exactamente lo que `Session.send` usa para calcular los
    # proxies de cada petición: con proxy ambiental configurado, la
    # sesión protegida no entrega ninguno.
    ajustes = sesion.merge_environment_settings(
        'https://example.com/', {}, None, None, None)
    assert not ajustes['proxies']


def test_sesion_segura_no_pasa_proxy_al_adaptador_aunque_haya_en_el_entorno(
        monkeypatch, dns_publico):
    # Prueba de extremo a extremo del flujo (sin salir a internet): con
    # proxies ambientales puestos, la petición que llega al adaptador no
    # lleva proxy. El `send` real se sustituye por un doble que registra
    # lo que recibe y devuelve una respuesta mínima.
    monkeypatch.setenv('HTTP_PROXY', 'http://127.0.0.1:8888')
    monkeypatch.setenv('HTTPS_PROXY', 'http://127.0.0.1:8888')
    vistos = {}

    def send_falso(self, request, **kwargs):
        vistos['proxies'] = kwargs.get('proxies')
        respuesta = requests.Response()
        respuesta.status_code = 200
        respuesta._content = b''
        respuesta.headers['Content-Type'] = 'text/html'
        respuesta.url = request.url
        respuesta.request = request
        return respuesta

    monkeypatch.setattr(_AdaptadorSeguro, 'send', send_falso)
    sesion = sesion_segura()
    respuesta = sesion.get('https://example.com/x', timeout=5)
    assert respuesta.status_code == 200
    assert not vistos['proxies']
