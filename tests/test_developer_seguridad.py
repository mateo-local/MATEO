"""D-03 (Developer: ejecución de código) y EXTRA (aislamiento del puente
QWebChannel). Corrección única de MATEO 1.6.0.

D-03: las pruebas de un proyecto ejecutan el código de ese proyecto con los
permisos del usuario y sin sandbox. Los tests atan que (a) la interfaz avisa
de eso antes de ejecutar, (b) nada se ejecuta solo por abrir un proyecto y
(c) la UI no promete un «Modo seguro» que no existe.

EXTRA: el puente QWebChannel vive en la página de la vista web, así que un
documento externo cargado en ella podría llamar a los slots del backend.
Los tests atan que (a) ningún contenido externo puede entrar en esa página
y (b) la vista nunca navega fuera de su bundle local.
"""
import ast
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PY = (ROOT / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
DEV_AGENT = (ROOT / 'core' / 'dev_agent.py').read_text(encoding='utf-8')
SRC = ROOT / 'ui' / 'react' / 'src'
BRIDGE = (SRC / 'lib' / 'bridge.js').read_text(encoding='utf-8')
MARKDOWN = (SRC / 'lib' / 'markdown.jsx').read_text(encoding='utf-8')
DEVELOPER_JSX = (SRC / 'pages' / 'Developer.jsx').read_text(encoding='utf-8')
BUNDLE = (ROOT / 'ui' / 'web' / 'app.js').read_text(encoding='utf-8')


def _fuente_metodo(nombre):
    """Fuente del método `nombre` de `Backend` en `ui/webstudio.py`."""
    arbol = ast.parse(PY)
    backend = next(n for n in arbol.body
                   if isinstance(n, ast.ClassDef) and n.name == 'Backend')
    metodo = next(n for n in backend.body
                  if isinstance(n, ast.FunctionDef) and n.name == nombre)
    lineas = PY.splitlines()
    return '\n'.join(lineas[metodo.lineno - 1:metodo.end_lineno])


# --------------------------------------------------------------------- D-03

def test_aviso_de_pruebas_no_promete_aislamiento():
    from core.dev_agent import AVISO_EJECUCION_PRUEBAS, ejecutar_pruebas
    assert 'sin aislamiento' in AVISO_EJECUCION_PRUEBAS
    assert 'no usa contenedores ni sandbox' in AVISO_EJECUCION_PRUEBAS
    assert 'confíes' in AVISO_EJECUCION_PRUEBAS
    assert 'Sin aislamiento' in (ejecutar_pruebas.__doc__ or '')


def test_detectar_pruebas_no_ejecuta_nada(tmp_path):
    """Detectar es solo mirar marcadores: ni siquiera un test que escribiría
    un archivo llega a ejecutarse."""
    from core.dev_agent import detectar_pruebas
    (tmp_path / 'pyproject.toml').write_text('[project]\nname="x"\n', encoding='utf-8')
    tests = tmp_path / 'tests'
    tests.mkdir()
    (tests / 'test_marca.py').write_text(
        'def test_marca():\n'
        '    from pathlib import Path\n'
        "    Path(__file__).with_name('EJECUTADO').write_text('x')\n",
        encoding='utf-8')
    candidatos = detectar_pruebas(tmp_path)
    assert len(candidatos) == 1
    assert not (tests / 'EJECUTADO').exists()


def test_ejecutar_pruebas_corre_en_el_proyecto_sin_sandbox(tmp_path):
    """La ejecución es real y con permisos del usuario: el test escribe en la
    carpeta del proyecto. Es el comportamiento documentado, no un sandbox."""
    from core.dev_agent import ejecutar_pruebas
    (tmp_path / 'pyproject.toml').write_text('[project]\nname="x"\n', encoding='utf-8')
    tests = tmp_path / 'tests'
    tests.mkdir()
    (tests / 'test_marca.py').write_text(
        'def test_marca():\n'
        '    from pathlib import Path\n'
        "    Path(__file__).with_name('EJECUTADO').write_text('x')\n",
        encoding='utf-8')
    assert not (tests / 'EJECUTADO').exists()
    informe = ejecutar_pruebas(tmp_path)
    assert informe['ok'] is True
    assert informe['estado'] == 'PASARON'
    assert (tests / 'EJECUTADO').exists()


def test_ejecutar_pruebas_informa_del_fallo(tmp_path):
    from core.dev_agent import ejecutar_pruebas
    (tmp_path / 'pyproject.toml').write_text('[project]\nname="x"\n', encoding='utf-8')
    tests = tmp_path / 'tests'
    tests.mkdir()
    (tests / 'test_roto.py').write_text('def test_roto():\n    assert False\n', encoding='utf-8')
    informe = ejecutar_pruebas(tmp_path)
    assert informe['ok'] is False
    assert informe['estado'] == 'FALLARON'


def test_confirmaciones_de_pruebas_muestran_el_aviso():
    """Los dos diálogos que ejecutan código del proyecto muestran el aviso de
    falta de aislamiento antes de preguntar si continuar."""
    assert 'AVISO_EJECUCION_PRUEBAS' in _fuente_metodo('runTests')
    assert 'AVISO_EJECUCION_PRUEBAS' in _fuente_metodo('applyAndTestChanges')
    # Y el aviso existe de verdad en dev_agent, no es un nombre suelto.
    assert 'AVISO_EJECUCION_PRUEBAS = (' in DEV_AGENT


def test_la_ui_no_promete_modo_seguro():
    """La etiqueta «Modo seguro» era falsa: las pruebas no tienen sandbox.
    La página Developer lo dice claro y el bundle compilado lo incluye."""
    assert 'Modo seguro' not in DEVELOPER_JSX
    assert 'Ejecuta código del proyecto' in DEVELOPER_JSX
    assert 'sin aislamiento' in DEVELOPER_JSX
    assert 'sin aislamiento' in BUNDLE
    assert 'Ejecuta código del proyecto' in BUNDLE


# -------------------------------------------------------------------- EXTRA

def test_puente_solo_carga_qwebchannel_local():
    """bridge.js carga qwebchannel.js solo desde `qrc:///` (recurso Qt
    local) y no carga nada remoto: sin `fetch`, sin `XMLHttpRequest`, sin
    `src` remoto. El único `https://` del archivo es texto de ejemplo dentro
    del simulador de demo (`[Página de ejemplo](https://example.com/…)`),
    que nunca se descarga ni se carga."""
    assert 'qrc:///qtwebchannel/qwebchannel.js' in BRIDGE
    assert 'fetch(' not in BRIDGE
    assert 'XMLHttpRequest' not in BRIDGE
    assert 'http://' not in BRIDGE.replace('http://127.0.0.1', '')
    urls = re.findall(r'https?://[^\s\'")`]+', BRIDGE)
    assert urls == ['https://example.com/pagina'], urls


def test_react_sin_vias_de_inyeccion_de_html():
    """Nada en la interfaz inyecta HTML ni evalúa código: sin
    `dangerouslySetInnerHTML`, sin `innerHTML`, sin `eval`/`Function` y sin
    iframes, SALVO el único iframe de vista previa de Developer.jsx. El
    contenido externo (respuestas del modelo, informes web) se renderiza a
    JSX y React escapa el texto."""
    for ruta in sorted(SRC.rglob('*')):
        if ruta.suffix not in ('.js', '.jsx'):
            continue
        texto = ruta.read_text(encoding='utf-8')
        for prohibido in ('dangerouslySetInnerHTML', 'innerHTML', 'eval(',
                          'new Function'):
            assert prohibido not in texto, f'{prohibido} en {ruta.relative_to(ROOT)}'
        if ruta.name != 'Developer.jsx':
            assert '<iframe' not in texto, f'<iframe en {ruta.relative_to(ROOT)}'


def test_el_unico_iframe_es_la_vista_previa_confinada():
    """[1.7.3 vista previa] La única excepción al veto de iframes es la vista
    previa de apps: el iframe lo crea el backend (`_inyectar_iframe_vista_
    previa` en ui/webstudio.py) con `createElement` + `setAttribute` ANTES
    de insertarlo — el creado por el JS de la propia página falla su
    primera navegación en este QtWebEngine (verificado en la GUI 1.7.3).
    Exactamente una creación, con `sandbox="allow-scripts"` y SIN
    `allow-same-origin` (el JS generado no puede alcanzar el puente
    QWebChannel del padre), y con `src` tomado solo de la URL del servidor
    local (parámetro `url`), nunca una URL escrita a mano. React solo
    renderiza el contenedor vacío con el id estable."""
    dev = (SRC / 'pages' / 'Developer.jsx').read_text(encoding='utf-8')
    assert '<iframe' not in dev
    assert "createElement('iframe')" not in dev
    assert 'id="contenedor-vista-previa"' in dev
    estudio = (ROOT / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    assert estudio.count("createElement('iframe')") == 1, \
        'la vista previa debe crear exactamente un iframe'
    assert "setAttribute('sandbox', 'allow-same-origin')" not in estudio
    assert "setAttribute('sandbox', 'allow-scripts')" in estudio
    assert "f.setAttribute('src', \" + url_js + \");" in estudio
    assert 'src="http' not in estudio and "src='http" not in estudio


def test_local_content_file_urls_se_queda_encendido_por_diseno():
    """[1.7.4 H-03] `LocalContentCanAccessFileUrls` es True a propósito y
    no se apaga "por seguridad": la interfaz es file:// (el bundle
    ui/web/ carga app.js/style.css) y la página Imágenes muestra
    imágenes por file:// fuera de ui/web/. En el experimento H-03 con
    QtWebEngine real, con la opción en False la propia interfaz no
    cargó ni sus subrecursos del mismo directorio ni las imágenes
    file://. El aislamiento del iframe de vista previa NO depende de
    esta opción: con sandbox="allow-scripts" sin allow-same-origin su
    origen es opaco y en el mismo experimento no vio
    qt.webChannelTransport, su fetch a un archivo fuera del proyecto
    falló y tampoco cargó sus propios sub.js/css. Por eso el respaldo
    file:// se queda, con su guardia `_es_archivo_de_vista_previa`
    (solo dentro de la raíz activa) como segunda capa."""
    estudio = (ROOT / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    assert 'LocalContentCanAccessFileUrls, True' in estudio
    assert 'LocalContentCanAccessFileUrls, False' not in estudio
    assert '_es_archivo_de_vista_previa' in estudio
    assert 'set_preview_raiz' in estudio


def test_markdown_solo_enlaces_externos_en_pestana_nueva():
    """El único `<a>` de toda la interfaz está en el renderizador de
    markdown: solo `http(s)`/`mailto:`, siempre `target="_blank"` (nunca
    navega la vista principal), y un `javascript:` se queda como texto."""
    enlaces = [ruta for ruta in sorted(SRC.rglob('*.jsx'))
               if '<a ' in ruta.read_text(encoding='utf-8')]
    assert enlaces == [SRC / 'lib' / 'markdown.jsx']
    assert '/^(https?:|mailto:)/' in MARKDOWN
    assert 'target="_blank"' in MARKDOWN


def test_vista_web_bloquea_contenido_remoto():
    """La vista no deja entrar contenido remoto ni abrir ventanas con JS, el
    backend se registra una sola vez y la ventana usa la vista segura."""
    assert 'LocalContentCanAccessRemoteUrls, False' in PY
    assert 'JavascriptCanOpenWindows, False' in PY
    assert PY.count("registerObject('backend'") == 1
    assert 'class _PaginaSegura' in PY
    assert 'class _VistaSegura' in PY
    assert '_VistaSegura(raiz_web=' in PY


def _cargar_guardia():
    """Importa el guardia de navegación; salta si QtWebEngine no arranca en
    este entorno (p. ej. sin X ni offscreen)."""
    try:
        os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX', '1')
        from ui.webstudio import _navegacion_permitida
        return _navegacion_permitida
    except Exception as exc:
        pytest.skip(f'QtWebEngine no disponible en este entorno: {exc}')


def test_navegacion_solo_bundle_local():
    _navegacion_permitida = _cargar_guardia()
    from PySide6.QtCore import QUrl
    raiz = ROOT / 'ui' / 'web'
    assert _navegacion_permitida(QUrl.fromLocalFile(str(raiz / 'index.html')), raiz)
    assert _navegacion_permitida(QUrl.fromLocalFile(str(raiz / 'app.js')), raiz)
    assert not _navegacion_permitida(QUrl.fromLocalFile('/etc/passwd'), raiz)
    assert not _navegacion_permitida(QUrl('https://example.com/'), raiz)
    assert not _navegacion_permitida(QUrl('http://127.0.0.1:8080/v1'), raiz)
    assert not _navegacion_permitida(
        QUrl('data:text/html,<script>alert(1)</script>'), raiz)
    assert not _navegacion_permitida(QUrl('javascript:alert(1)'), raiz)
    assert _navegacion_permitida(QUrl('about:blank'), raiz)


def test_url_de_vista_previa_solo_origen_activo():
    """`_es_url_de_vista_previa` (1.7.3): solo el mismo origen que el
    servidor de vista previa activo; todo lo demás se deniega."""
    try:
        os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX', '1')
        from ui.webstudio import _es_url_de_vista_previa
    except Exception as exc:
        pytest.skip(f'QtWebEngine no disponible en este entorno: {exc}')
    from PySide6.QtCore import QUrl
    previa = 'http://127.0.0.1:46537/'
    assert _es_url_de_vista_previa(QUrl('http://127.0.0.1:46537/'), previa)
    assert _es_url_de_vista_previa(
        QUrl('http://127.0.0.1:46537/index.html'), previa)
    assert _es_url_de_vista_previa(
        QUrl('http://127.0.0.1:46537/styles.css'), previa)
    assert not _es_url_de_vista_previa(
        QUrl('http://127.0.0.1:9999/'), previa)
    assert not _es_url_de_vista_previa(QUrl('http://example.com/'), previa)
    assert not _es_url_de_vista_previa(
        QUrl('https://127.0.0.1:46537/'), previa)
    assert not _es_url_de_vista_previa(
        QUrl('file:///home/usuario/workspace/index.html'), previa)
    assert not _es_url_de_vista_previa(
        QUrl('http://127.0.0.1:46537/'), None)
    assert not _es_url_de_vista_previa(
        QUrl('http://127.0.0.1:46537/'), '')
    assert not _es_url_de_vista_previa(
        QUrl('http://127.0.0.1:46537/'), 'http://127.0.0.1/')
    assert not _es_url_de_vista_previa(
        QUrl('http://127.0.0.1:46537/'), 'https://127.0.0.1:46537/')


def test_archivo_de_vista_previa_solo_dentro_de_la_raiz():
    """`_es_archivo_de_vista_previa` (1.7.3 respaldo): solo `file://`
    dentro de la raíz de vista previa activa; todo lo demás se deniega."""
    try:
        os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX', '1')
        from ui.webstudio import _es_archivo_de_vista_previa
    except Exception as exc:
        pytest.skip(f'QtWebEngine no disponible en este entorno: {exc}')
    from PySide6.QtCore import QUrl
    raiz = ROOT / 'ui' / 'web'
    assert _es_archivo_de_vista_previa(
        QUrl.fromLocalFile(str(raiz / 'index.html')), raiz)
    assert _es_archivo_de_vista_previa(
        QUrl.fromLocalFile(str(raiz / 'index.html')), str(raiz))
    assert not _es_archivo_de_vista_previa(
        QUrl.fromLocalFile(str(ROOT / 'VERSION')), raiz)
    assert not _es_archivo_de_vista_previa(
        QUrl.fromLocalFile(str(raiz / '..' / 'VERSION')), raiz)
    assert not _es_archivo_de_vista_previa(
        QUrl('http://127.0.0.1:46537/index.html'), raiz)
    assert not _es_archivo_de_vista_previa(
        QUrl.fromLocalFile(str(raiz / 'index.html')), None)
    assert not _es_archivo_de_vista_previa(
        QUrl.fromLocalFile(str(raiz / 'index.html')), '')


def test_pagina_segura_deniega_lo_externo_y_acepta_lo_local(tmp_path):
    """Prueba en vivo (offscreen) de `_PaginaSegura.acceptNavigationRequest`:
    una URL remota se deniega y una local del bundle se permite."""
    try:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX', '1')
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QUrl
        QApplication.instance() or QApplication([])
        from ui.webstudio import _PaginaSegura, _VistaSegura
    except Exception as exc:
        pytest.skip(f'QtWebEngine no disponible en este entorno: {exc}')
    raiz = ROOT / 'ui' / 'web'
    pagina = _PaginaSegura(raiz_web=raiz, principal=True)
    assert pagina.acceptNavigationRequest(QUrl('https://example.com/'), 0, True) is False
    assert pagina.acceptNavigationRequest(
        QUrl.fromLocalFile(str(raiz / 'index.html')), 0, True) is True
    # [1.7.3] Vista previa: el sub-marco al origen activo se permite, el
    # marco principal al mismo origen sigue yendo fuera (se deniega aquí)
    # y cualquier otro puerto/host se deniega; al limpiar la URL, todo
    # vuelve a denegarse.
    pagina.set_preview_url('http://127.0.0.1:46537/')
    assert pagina.acceptNavigationRequest(
        QUrl('http://127.0.0.1:46537/index.html'), 0, False) is True
    assert pagina.acceptNavigationRequest(
        QUrl('http://127.0.0.1:46537/'), 0, True) is False
    assert pagina.acceptNavigationRequest(
        QUrl('http://127.0.0.1:9999/'), 0, False) is False
    assert pagina.acceptNavigationRequest(
        QUrl('http://example.com/'), 0, False) is False
    pagina.set_preview_url(None)
    assert pagina.acceptNavigationRequest(
        QUrl('http://127.0.0.1:46537/'), 0, False) is False
    # [1.7.3 respaldo] `file://` dentro de la raíz activa se permite
    # solo como sub-marco; fuera de ella, como marco principal o al
    # limpiar la raíz, se deniega. La raíz es un directorio temporal
    # (fuera del bundle) para que el caso "limpio" no lo tape
    # `_navegacion_permitida`, que siempre permite `ui/web/`.
    (tmp_path / 'index.html').write_text('<h1>x</h1>', encoding='utf-8')
    pagina.set_preview_raiz(tmp_path)
    assert pagina.acceptNavigationRequest(
        QUrl.fromLocalFile(str(tmp_path / 'index.html')), 0, False) is True
    assert pagina.acceptNavigationRequest(
        QUrl.fromLocalFile(str(tmp_path / 'index.html')), 0, True) is False
    assert pagina.acceptNavigationRequest(
        QUrl.fromLocalFile(str(ROOT / 'VERSION')), 0, False) is False
    pagina.set_preview_raiz(None)
    assert pagina.acceptNavigationRequest(
        QUrl.fromLocalFile(str(tmp_path / 'index.html')), 0, False) is False
    vista = _VistaSegura(raiz_web=raiz)
    assert type(vista.page()).__name__ == '_PaginaSegura'
    assert type(vista.createWindow(0)).__name__ == '_VistaSegura'
