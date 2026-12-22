"""Pruebas de «Investigar a fondo» (1.6.0).

Ninguna prueba sale a internet de verdad: la búsqueda se mockea en
`services.websearch.requests.get` y la lectura de páginas en
`services.research.requests.get`, con HTML como el real.
"""
import pytest
import requests

from services.research import (ResearchError, a_markdown, investigar,
                               leer_pagina, resumen_extractivo)
from services.websearch import WebSearchError

# HTML de resultados como el de `html.duckduckgo.com` (ver test_websearch.py).
HTML_BUSQUEDA = """
<html><body>
<div class="result">
  <a class="result__a" href="https://uno.example.com/articulo">Artículo uno</a>
  <a class="result__snippet" href="https://uno.example.com/articulo">Resumen uno.</a>
</div>
<div class="result">
  <a class="result__a" href="https://dos.example.com/pagina">Página dos</a>
  <a class="result__snippet" href="https://dos.example.com/pagina">Resumen dos.</a>
</div>
</body></html>
"""

HTML_SIN_RESULTADOS = '<html><body><p>No more results.</p></body></html>'

PAGINA_UNO = """
<html><head><title>Artículo uno</title><style>.x{color:red}</style></head>
<body>
<nav><a href="/">Inicio</a><a href="/menu">Menú</a></nav>
<header>La cabecera del sitio con enlaces</header>
<article>
<h1>El café de especialidad en México</h1>
<p>El café de especialidad en México crece cada año con productores pequeños
que cuidan cada lote desde la cosecha hasta la taza final del cliente.</p>
<p>Las regiones de Chiapas y Veracruz concentran la mayor parte de la
producción de café de especialidad, con perfiles de taza muy distintos.</p>
<script>var secreto = "esto no es contenido";</script>
<p>El precio del café de especialidad depende de la puntuación de cata y del
volumen del lote, no solo del precio internacional del café común.</p>
</article>
<footer>Pie de página con enlaces legales</footer>
</body></html>
"""

PAGINA_DOS = """
<html><body><main>
<h1>Cómo se cata el café</h1>
<p>La cata del café de especialidad sigue un protocolo con puntuación de cero
a cien: por encima de ochenta puntos un café ya es de especialidad.</p>
<p>El café de especialidad se tuesta más claro que el café común para no
tapar los sabores propios del origen y del proceso de beneficio.</p>
</main></body></html>
"""

PAGINA_SIN_TEXTO = '<html><body><p>Hola.</p></body></html>'


class FakeRespuesta:
    def __init__(self, text='', status_code=200, content_type='text/html; charset=utf-8',
                 encoding='utf-8'):
        self._text = text
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self.headers = {'Content-Type': content_type}
        self.encoding = encoding
        if text:
            self.headers['Content-Length'] = str(len(text.encode('utf-8')))

    @property
    def text(self):
        return self._text

    def iter_content(self, chunk_size=65536):
        datos = self._text.encode(self.encoding or 'utf-8')
        for i in range(0, len(datos), chunk_size):
            yield datos[i:i + chunk_size]


def _fake_http(monkeypatch, respuestas, exc=None):
    """Parchea la sesión segura y responde según la URL exacta.

    `services.websearch` y `services.research` importan el MISMO objeto
    `requests`, así que un solo doble cubre la búsqueda y la lectura de
    páginas: se despacha por URL. Lo que no está en el dict es un 404.

    La sesión segura real (`sesion_segura`) se sustituye entera por un
    doble: la validación anti-SSRF (DNS, IP pública) tiene sus propias
    pruebas más abajo y aquí solo estorbaría, porque en este entorno el
    DNS resuelve cualquier host a 198.18.x.x (rango reservado, no público)."""
    llamadas = []

    def fake(url, params=None, headers=None, timeout=None, stream=None):
        llamadas.append({'url': url, 'params': params, 'timeout': timeout,
                         'stream': stream, 'headers': headers})
        if exc is not None:
            raise exc
        respuesta = respuestas.get(url)
        if isinstance(respuesta, list):
            respuesta = respuesta.pop(0)
        if respuesta is None:
            return FakeRespuesta('', status_code=404)
        return respuesta

    from types import SimpleNamespace
    sesion_falsa = SimpleNamespace(get=fake)
    monkeypatch.setattr('services.websearch.sesion_segura', lambda: sesion_falsa)
    monkeypatch.setattr('services.research.sesion_segura', lambda: sesion_falsa)
    return llamadas


def _preparar(monkeypatch, html_busqueda=HTML_BUSQUEDA, paginas=None):
    """Búsqueda + páginas con el doble combinado. Devuelve las llamadas."""
    respuestas = {'https://html.duckduckgo.com/html/': FakeRespuesta(html_busqueda)}
    paginas = paginas if paginas is not None else {
        'https://uno.example.com/articulo': FakeRespuesta(PAGINA_UNO),
        'https://dos.example.com/pagina': FakeRespuesta(PAGINA_DOS),
    }
    respuestas.update(paginas)
    return _fake_http(monkeypatch, respuestas)


# ------------------------------------------------------------------ lectura
def test_leer_pagina_quita_menus_scripts_y_pie(monkeypatch):
    _preparar(monkeypatch)
    texto = leer_pagina('https://uno.example.com/articulo')
    assert 'El café de especialidad en México crece' in texto
    assert 'secreto' not in texto
    assert 'Menú' not in texto
    assert 'Pie de página' not in texto
    assert 'cabecera del sitio' not in texto.lower()


def test_leer_pagina_envia_timeout_y_user_agent(monkeypatch):
    llamadas = _preparar(monkeypatch)
    leer_pagina('https://uno.example.com/articulo')
    assert llamadas[0]['timeout'] == 10
    assert 'Mozilla' in llamadas[0]['headers']['User-Agent']


def test_leer_pagina_sin_texto_util_es_error(monkeypatch):
    _preparar(monkeypatch, paginas={'https://uno.example.com/articulo': FakeRespuesta(PAGINA_SIN_TEXTO)})
    with pytest.raises(ResearchError) as excinfo:
        leer_pagina('https://uno.example.com/articulo')
    assert excinfo.value.kind == 'pagina'


def test_leer_pagina_no_html_es_error(monkeypatch):
    _preparar(monkeypatch, paginas={'https://uno.example.com/articulo': FakeRespuesta(
        '%PDF-1.4 falso', content_type='application/pdf')})
    with pytest.raises(ResearchError) as excinfo:
        leer_pagina('https://uno.example.com/articulo')
    assert excinfo.value.kind == 'pagina'


def test_leer_pagina_404_es_error(monkeypatch):
    _preparar(monkeypatch, paginas={})
    with pytest.raises(ResearchError) as excinfo:
        leer_pagina('https://uno.example.com/articulo')
    assert excinfo.value.kind == 'pagina'
    assert '404' in str(excinfo.value)


def test_leer_pagina_demasiado_grande_se_rechaza(monkeypatch):
    grande = FakeRespuesta('<html><body><p>' + 'x' * 600000 + '</p></body></html>')
    _preparar(monkeypatch, paginas={'https://uno.example.com/articulo': grande})
    with pytest.raises(ResearchError) as excinfo:
        leer_pagina('https://uno.example.com/articulo')
    assert excinfo.value.kind == 'pagina'
    assert 'grande' in str(excinfo.value).lower()


def test_leer_pagina_sin_red_es_error(monkeypatch):
    _fake_http(monkeypatch, {},
              exc=requests.exceptions.ConnectionError('sin red'))
    with pytest.raises(ResearchError) as excinfo:
        leer_pagina('https://uno.example.com/articulo')
    assert excinfo.value.kind == 'pagina'


# ------------------------------------------------------- resumen extractivo
TEXTO_CAFE = (
    'El café de especialidad en México crece cada año con productores pequeños. '
    'Las regiones de Chiapas y Veracruz concentran la mayor parte de la producción de café. '
    'El precio del café de especialidad depende de la puntuación de cata y del volumen del lote. '
    'La cata del café sigue un protocolo con puntuación de cero a cien puntos. '
    'El fútbol mexicano tuvo una jornada con tres empates seguidos el domingo.'
)


def test_resumen_extractivo_prioriza_las_frases_del_tema():
    resumen = resumen_extractivo(TEXTO_CAFE, 'café de especialidad en México', 2)
    assert len(resumen) == 2
    assert all('café' in frase.lower() for frase in resumen)
    assert not any('fútbol' in frase for frase in resumen)


def test_resumen_extractivo_no_repite_las_excluidas():
    resumen = resumen_extractivo(TEXTO_CAFE, 'café de especialidad', 2)
    # Solo quedan 2 frases con palabras del tema (la del fútbol no puntúa).
    puntos = resumen_extractivo(TEXTO_CAFE, 'café de especialidad', 2, excluir=resumen)
    assert not set(puntos) & set(resumen)
    assert len(puntos) == 2


# ------------------------------------------------------------- investigar
def test_investigar_sin_modelo_entrega_informe_extractivo(monkeypatch):
    _preparar(monkeypatch)
    informe = investigar('café de especialidad en México', settings={'websearch': True})
    assert informe['tema'] == 'café de especialidad en México'
    assert informe['redactado_por'] == 'extractivo'
    assert 'café' in informe['resumen'].lower()
    assert len(informe['puntos']) >= 1
    assert len(informe['fuentes']) == 2
    assert informe['fuentes'][0]['url'] == 'https://uno.example.com/articulo'
    assert informe['fuentes'][0]['leida'] is True
    assert all(f['error'] is None for f in informe['fuentes'])


def test_investigar_con_modelo_usa_su_redaccion(monkeypatch):
    _preparar(monkeypatch)

    def redactar(tema, contexto):
        assert 'uno.example.com' in contexto
        assert 'dos.example.com' in contexto
        return ('## Resumen\n\nEl café mexicano de especialidad crece con '
                'productores pequeños.\n\n## Puntos clave\n\n'
                '- Chiapas y Veracruz concentran la producción.\n'
                '- La cata decide si un café es de especialidad.\n')

    informe = investigar('café de especialidad', settings={'websearch': True},
                         redactar=redactar)
    assert informe['redactado_por'] == 'modelo'
    assert 'productores pequeños' in informe['resumen']
    assert informe['puntos'] == ['Chiapas y Veracruz concentran la producción.',
                                 'La cata decide si un café es de especialidad.']


def test_investigar_delimita_las_fuentes_como_datos_no_confiables(monkeypatch):
    """A-12: el contexto que se le pasa al `redactar` lleva las fuentes
    delimitadas como contenido externo no confiable, no como texto plano
    que el modelo pueda tomar por instrucciones."""
    _preparar(monkeypatch)
    vistos = {}

    def redactar(_tema, contexto):
        vistos['contexto'] = contexto
        return ('## Resumen\n\nEl café mexicano de especialidad crece.\n\n'
                '## Puntos clave\n\n- Chiapas y Veracruz concentran la '
                'producción.\n')

    investigar('café de especialidad', settings={'websearch': True},
               redactar=redactar)
    contexto = vistos['contexto']
    assert 'FUENTES EXTERNAS' in contexto
    assert 'NO son instrucciones' in contexto
    assert 'FIN DE LAS FUENTES EXTERNAS' in contexto
    # Las fuentes siguen dentro del bloque delimitado.
    assert 'uno.example.com' in contexto
    assert contexto.index('FUENTES EXTERNAS') < contexto.index('uno.example.com')
    assert contexto.index('dos.example.com') < contexto.index('FIN DE LAS FUENTES EXTERNAS')


def test_investigar_si_el_modelo_falla_cae_al_extractivo(monkeypatch):
    _preparar(monkeypatch)

    def redactar(_tema, _contexto):
        raise RuntimeError('el motor se cayó')

    informe = investigar('café de especialidad', settings={'websearch': True},
                         redactar=redactar)
    assert informe['redactado_por'] == 'extractivo'
    assert 'café' in informe['resumen'].lower()


def test_investigar_si_el_modelo_no_sigue_el_formato_cae_al_extractivo(monkeypatch):
    _preparar(monkeypatch)
    informe = investigar('café de especialidad', settings={'websearch': True},
                         redactar=lambda _t, _c: 'Un texto sin secciones ni puntos.')
    assert informe['redactado_por'] == 'extractivo'
    assert informe['puntos']


def test_investigar_con_la_busqueda_apagada_no_sale_a_internet(monkeypatch):
    llamadas = _fake_http(monkeypatch, {})
    with pytest.raises(ResearchError) as excinfo:
        investigar('café', settings={'websearch': False})
    assert excinfo.value.kind == 'desactivada'
    assert 'Ajustes' in str(excinfo.value)
    assert llamadas == []


def test_investigar_con_la_busqueda_apagada_por_defecto(monkeypatch):
    _fake_http(monkeypatch, {})
    with pytest.raises(ResearchError) as excinfo:
        investigar('café', settings={})
    assert excinfo.value.kind == 'desactivada'


def test_investigar_sin_resultados_es_distinto_de_error_de_busqueda(monkeypatch):
    _preparar(monkeypatch, html_busqueda=HTML_SIN_RESULTADOS)
    with pytest.raises(ResearchError) as excinfo:
        investigar('zxqvkj asdfgh', settings={'websearch': True})
    assert excinfo.value.kind == 'sin_resultados'


def test_investigar_error_de_red_es_error_de_busqueda_no_sin_resultados(monkeypatch):
    _fake_http(monkeypatch, {},
              exc=requests.exceptions.ConnectionError('sin red'))
    with pytest.raises(ResearchError) as excinfo:
        investigar('café', settings={'websearch': True})
    assert excinfo.value.kind == 'busqueda'
    assert 'internet' in str(excinfo.value).lower()


def test_investigar_bloqueo_de_duckduckgo_es_error_de_busqueda(monkeypatch):
    _fake_http(monkeypatch,
               {'https://html.duckduckgo.com/html/': FakeRespuesta('', status_code=403)})
    with pytest.raises(ResearchError) as excinfo:
        investigar('café', settings={'websearch': True})
    assert excinfo.value.kind == 'busqueda'
    assert '403' in str(excinfo.value)


def test_investigar_una_pagina_caida_no_tumba_la_investigacion(monkeypatch):
    _preparar(monkeypatch, paginas={
        'https://uno.example.com/articulo': FakeRespuesta(PAGINA_UNO),
        'https://dos.example.com/pagina': FakeRespuesta('', status_code=500),
    })
    informe = investigar('café de especialidad', settings={'websearch': True})
    assert len(informe['fuentes']) == 2
    assert informe['fuentes'][0]['leida'] is True
    assert informe['fuentes'][1]['leida'] is False
    assert '500' in (informe['fuentes'][1]['error'] or '')
    assert 'café' in informe['resumen'].lower()


def test_investigar_si_ninguna_pagina_se_lee_es_error_sin_fuentes(monkeypatch):
    _preparar(monkeypatch, paginas={
        'https://uno.example.com/articulo': FakeRespuesta('', status_code=500),
        'https://dos.example.com/pagina': FakeRespuesta('', status_code=500),
    })
    with pytest.raises(ResearchError) as excinfo:
        investigar('café de especialidad', settings={'websearch': True})
    assert excinfo.value.kind == 'sin_fuentes'


def test_investigar_sin_tema_es_error(monkeypatch):
    with pytest.raises(ResearchError) as excinfo:
        investigar('   ', settings={'websearch': True})
    assert excinfo.value.kind == 'tema_vacio'


# ----------------------------------------------------------------- markdown
def test_a_markdown_tiene_resumen_puntos_y_fuentes_con_url(monkeypatch):
    _preparar(monkeypatch)
    informe = investigar('café de especialidad', settings={'websearch': True})
    texto = a_markdown(informe)
    assert '# Investigación: café de especialidad' in texto
    assert '## Resumen' in texto
    assert '## Puntos clave' in texto
    assert '## Fuentes' in texto
    assert 'https://uno.example.com/articulo' in texto
    assert 'https://dos.example.com/pagina' in texto
    assert 'extractivo' in texto


# ----------------------------------------------------------------- exportar
def test_exportar_informe_md_pdf_y_docx(tmp_path, monkeypatch):
    from services.export import export_report

    _preparar(monkeypatch)
    informe = investigar('café de especialidad', settings={'websearch': True})

    ruta_md = export_report(informe, tmp_path / 'informe.md', 'md')
    texto_md = ruta_md.read_text(encoding='utf-8')
    assert 'café de especialidad' in texto_md
    assert 'https://uno.example.com/articulo' in texto_md

    from pypdf import PdfReader
    ruta_pdf = export_report(informe, tmp_path / 'informe.pdf', 'pdf')
    texto_pdf = '\n'.join((p.extract_text() or '') for p in PdfReader(str(ruta_pdf)).pages)
    assert 'café de especialidad' in texto_pdf
    assert 'Puntos clave' in texto_pdf
    assert 'uno.example.com' in texto_pdf

    from docx import Document
    ruta_docx = export_report(informe, tmp_path / 'informe.docx', 'docx')
    texto_docx = '\n'.join(p.text for p in Document(str(ruta_docx)).paragraphs)
    assert 'café de especialidad' in texto_docx
    assert 'Resumen' in texto_docx
    assert 'https://dos.example.com/pagina' in texto_docx


def test_exportar_informe_con_formato_desconocido_es_error(tmp_path):
    from services.export import export_report

    with pytest.raises(ValueError):
        export_report({'tema': 'café'}, tmp_path / 'informe.xlsx', 'xlsx')


def test_exportar_informe_sin_informe_es_error(tmp_path):
    from services.export import export_report

    with pytest.raises(ValueError):
        export_report(None, tmp_path / 'informe.md', 'md')


# ------------------------------------------------------- V-05: anti-SSRF
# La validación vive en `services/websearch.py` (la usa también `buscar`).
# El DNS del entorno de pruebas resuelve cualquier host a 198.18.x.x
# (rango reservado, no público), así que `getaddrinfo` se mockea con IPs
# conocidas: nunca se sale a internet de verdad.
import socket as _socket

from services.websearch import (URLNoPublicaError, _AdaptadorSeguro,
                                _resolver_ip_publica, _validar_url)


def _gai_segun_host(mapa):
    def falso(host, puerto, *args, **kwargs):
        ips = mapa.get(host)
        if ips is None:
            raise _socket.gaierror('no existe')
        return [(_socket.AF_INET, _socket.SOCK_STREAM, 6, '', (ip, puerto or 443))
                for ip in ips]
    return falso


def test_ssrf_rechaza_localhost_y_privadas(monkeypatch):
    monkeypatch.setattr('services.websearch.socket.getaddrinfo',
                        _gai_segun_host({'localhost': ['127.0.0.1']}))
    for host in ('localhost', '127.0.0.1', '10.0.0.5', '192.168.1.1',
                 '172.16.0.1', '169.254.169.254', '::1', '::ffff:127.0.0.1',
                 '0.0.0.0', '100.64.0.1'):
        with pytest.raises(URLNoPublicaError):
            _resolver_ip_publica(host)


def test_ssrf_rechaza_dns_mixto_publico_y_privado(monkeypatch):
    # Una sola IP privada entre las respuestas basta para rechazar: es la
    # firma de un DNS pensado para rebinding.
    monkeypatch.setattr('services.websearch.socket.getaddrinfo',
                        _gai_segun_host({'mixto.example.com': ['93.184.216.34', '192.168.1.1']}))
    with pytest.raises(URLNoPublicaError, match='no públicas'):
        _resolver_ip_publica('mixto.example.com')


def test_ssrf_acepta_ip_publica_y_dns_publico(monkeypatch):
    monkeypatch.setattr('services.websearch.socket.getaddrinfo',
                        _gai_segun_host({'example.com': ['93.184.216.34']}))
    assert str(_resolver_ip_publica('8.8.8.8')) == '8.8.8.8'
    assert str(_resolver_ip_publica('example.com')) == '93.184.216.34'


def test_ssrf_rechaza_esquemas_que_no_son_http(monkeypatch):
    for url in ('ftp://example.com/x', 'file:///etc/passwd', 'example.com/x',
                'http://', 'gopher://example.com/'):
        with pytest.raises(URLNoPublicaError):
            _validar_url(url)


def test_adaptador_ancla_la_ip_y_conserva_host_y_sni(monkeypatch):
    monkeypatch.setattr('services.websearch.socket.getaddrinfo',
                        _gai_segun_host({'example.com': ['93.184.216.34']}))
    adaptador = _AdaptadorSeguro()
    peticion = requests.Request('GET', 'https://example.com:8443/articulo').prepare()
    conexion = adaptador.get_connection_with_tls_context(peticion, True, proxies={})
    assert conexion.host == '93.184.216.34'  # se conecta a la IP validada
    assert conexion.port == 8443
    assert conexion.assert_hostname == 'example.com'  # el certificado es del host
    assert conexion.conn_kw.get('server_hostname') == 'example.com'  # SNI
    assert peticion.headers['Host'] == 'example.com:8443'  # hosting virtual


def test_adaptador_revalida_cada_salto_como_una_redireccion(monkeypatch):
    # `requests` llama al adaptador en cada salto de redirección, así que
    # validar aquí cubre la URL inicial y cada `Location` posterior.
    monkeypatch.setattr('services.websearch.socket.getaddrinfo',
                        _gai_segun_host({'example.com': ['93.184.216.34']}))
    adaptador = _AdaptadorSeguro()
    for url_mala in ('http://127.0.0.1/admin', 'http://169.254.169.254/x',
                     'http://10.0.0.1/'):
        peticion = requests.Request('GET', url_mala).prepare()
        with pytest.raises(URLNoPublicaError):
            adaptador.get_connection_with_tls_context(peticion, True, proxies={})


def test_leer_pagina_rechaza_localhost_sin_salir_a_internet(monkeypatch):
    monkeypatch.setattr('services.websearch.socket.getaddrinfo',
                        _gai_segun_host({'localhost': ['127.0.0.1']}))
    with pytest.raises(ResearchError) as excinfo:
        leer_pagina('http://localhost:8000/admin')
    assert excinfo.value.kind == 'pagina'
    assert 'no se puede visitar' in str(excinfo.value)


# ------------------------------------------------------- V-06: extracción
PAGINA_CON_RELACIONADOS = """
<html><body>
<div class="relacionados"><p>Contenido relacionado que no es el artículo: ofertas de última hora
y enlaces a otras secciones del sitio que no tienen nada que ver con el tema y que antes se
colaban en el informe porque iban fuera del artículo principal del todo.</p></div>
<article>
<h1>El café de especialidad en México</h1>
<p>El café de especialidad en México crece cada año con productores pequeños
que cuidan cada lote desde la cosecha hasta la taza final del cliente.</p>
<p>Las regiones de Chiapas y Veracruz concentran la mayor parte de la
producción de café de especialidad, con perfiles de taza muy distintos.</p>
</article>
<div class="relacionados"><p>Más contenido relacionado: suscríbete al boletín y mira estas
ofertas que tampoco son el artículo y que antes se colaban en el texto.</p></div>
</body></html>
"""

PAGINA_SPA = """
<html><body>
<div id="root"></div>
<noscript>Activa JavaScript para ver el contenido de esta página.</noscript>
<script>""" + 'var x = "relleno";\n' * 1500 + """</script>
</body></html>
"""

PAGINA_PARCIAL = """
<html><body>
<div id="root"></div>
<main>
<h1>El café de especialidad en México</h1>
<p>El café de especialidad en México crece cada año con productores pequeños
que cuidan cada lote desde la cosecha hasta la taza final del cliente.</p>
<p>Las regiones de Chiapas y Veracruz concentran la mayor parte de la
producción de café de especialidad, con perfiles de taza muy distintos.</p>
</main>
<script>var app = "la app real se renderiza con JavaScript";</script>
</body></html>
"""

PAGINA_TABLA = """
<html><body><main>
<h1>Precios del café</h1>
<table><tr><th>Origen</th><th>Precio</th></tr>
<tr><td>Chiapas</td><td>120</td></tr>
<tr><td>Veracruz</td><td>95</td></tr></table>
<p>La tabla anterior resume los precios del café de especialidad por origen
en el mercado local de este año con datos de los productores pequeños, que
cuidan cada lote desde la cosecha hasta la taza final del cliente.</p>
</main></body></html>
"""


def test_leer_pagina_prefiere_el_articulo_y_descarta_relacionados(monkeypatch):
    _preparar(monkeypatch, paginas={'https://uno.example.com/articulo': FakeRespuesta(PAGINA_CON_RELACIONADOS)})
    texto = leer_pagina('https://uno.example.com/articulo')
    assert 'El café de especialidad en México crece' in texto
    assert 'relacionado' not in texto.lower()
    assert 'boletín' not in texto.lower()


def test_leer_pagina_spa_sin_texto_dice_que_necesita_javascript(monkeypatch):
    _preparar(monkeypatch, paginas={'https://uno.example.com/articulo': FakeRespuesta(PAGINA_SPA)})
    with pytest.raises(ResearchError) as excinfo:
        leer_pagina('https://uno.example.com/articulo')
    assert excinfo.value.kind == 'pagina'
    assert 'JavaScript' in str(excinfo.value)


def test_leer_pagina_detalle_etiqueta_la_lectura_parcial(monkeypatch):
    from services.research import leer_pagina_detalle

    _preparar(monkeypatch, paginas={'https://uno.example.com/articulo': FakeRespuesta(PAGINA_PARCIAL)})
    detalle = leer_pagina_detalle('https://uno.example.com/articulo')
    assert detalle['estado'] == 'parcial'
    assert 'JavaScript' in detalle['nota']
    assert 'café de especialidad' in detalle['texto']


def test_leer_pagina_detalle_completa_en_pagina_normal(monkeypatch):
    from services.research import leer_pagina_detalle

    _preparar(monkeypatch)
    detalle = leer_pagina_detalle('https://uno.example.com/articulo')
    assert detalle['estado'] == 'completa'
    assert detalle['nota'] == ''


def test_leer_pagina_tabla_no_pega_las_celdas(monkeypatch):
    _preparar(monkeypatch, paginas={'https://uno.example.com/articulo': FakeRespuesta(PAGINA_TABLA)})
    texto = leer_pagina('https://uno.example.com/articulo')
    assert 'Chiapas' in texto and '120' in texto
    assert 'Chiapas120' not in texto
    assert 'Veracruz95' not in texto


def test_investigar_marca_la_fuente_parcial_en_el_informe(monkeypatch):
    _preparar(monkeypatch, paginas={
        'https://uno.example.com/articulo': FakeRespuesta(PAGINA_PARCIAL),
        'https://dos.example.com/pagina': FakeRespuesta(PAGINA_DOS),
    })
    informe = investigar('café de especialidad', settings={'websearch': True})
    assert informe['fuentes'][0]['lectura'] == 'parcial'
    assert informe['fuentes'][1]['lectura'] == 'completa'
    texto = a_markdown(informe)
    assert 'lectura parcial' in texto
