"""Pruebas del servicio de vista previa (`services/vista_previa.py`).

Pruebas reales del servicio, sin GUI: clasificación de los 13 tipos, el
servidor local (sirve dentro de la raíz, 404 fuera de ella, rechaza `../`
y rutas absolutas, libera el puerto al detenerse) y la ejecución de
artefactos (salida real, timeout). Nada de esto simula la ventana.
"""
import socket
import sys
import textwrap
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from services.vista_previa import (
    clasificar_tipo,
    detener_servidor,
    dist_lista,
    ejecutar_artefacto,
    entrada_web,
    iniciar_servidor,
    motivo_no_disponible,
    raiz_dist,
    servidor_activo,
)


@pytest.fixture(autouse=True)
def sin_servidor():
    """Cada prueba empieza y termina sin servidor en pie."""
    detener_servidor()
    yield
    detener_servidor()


def _leer(url, timeout=5):
    """GET con urllib; devuelve (código, cuerpo). Los errores HTTP se
    devuelven como código, no como excepción."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status, resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode('utf-8', 'replace')


# ------------------------------------------------------------ clasificación
@pytest.mark.parametrize('tipo', ['web', 'juego', 'landing'])
def test_tipos_web_tienen_vista_previa_web(tipo):
    assert clasificar_tipo(tipo) == 'web'
    assert entrada_web(tipo) == 'index.html'
    assert motivo_no_disponible(tipo) == ''


def test_react_es_web_build_con_dist():
    assert clasificar_tipo('react') == 'web-build'
    assert entrada_web('react') == 'dist/index.html'
    assert motivo_no_disponible('react') == ''


@pytest.mark.parametrize('tipo', ['python', 'cli', 'sqlite'])
def test_tipos_ejecutables(tipo):
    assert clasificar_tipo(tipo) == 'ejecutable'
    assert entrada_web(tipo) is None
    assert motivo_no_disponible(tipo) == ''


@pytest.mark.parametrize('tipo', ['escritorio', 'pygame', 'api', 'discord', 'telegram', 'extension'])
def test_tipos_sin_vista_previa_explican_el_motivo(tipo):
    assert clasificar_tipo(tipo) == 'no_disponible'
    assert entrada_web(tipo) is None
    assert motivo_no_disponible(tipo) != ''


def test_los_13_tipos_estan_clasificados():
    tipos = ['web', 'python', 'react', 'juego', 'escritorio', 'api',
             'discord', 'telegram', 'extension', 'cli', 'pygame',
             'sqlite', 'landing']
    assert len(tipos) == 13
    assert all(clasificar_tipo(t) in
               {'web', 'web-build', 'ejecutable', 'no_disponible'} for t in tipos)


def test_tipo_desconocido_no_se_inventa():
    assert clasificar_tipo('inventado') == 'no_disponible'
    assert motivo_no_disponible('inventado') != ''
    assert clasificar_tipo('') == 'no_disponible'
    assert clasificar_tipo(None) == 'no_disponible'


# ------------------------------------------------------------------ servidor
def test_servidor_sirve_index_y_solo_127_0_0_1(tmp_path):
    (tmp_path / 'index.html').write_text('<h1>Hola</h1>', encoding='utf-8')
    (tmp_path / 'app.js').write_text('console.log(1);', encoding='utf-8')
    url, puerto = iniciar_servidor(tmp_path)
    assert url == f'http://127.0.0.1:{puerto}'
    assert puerto > 0
    assert servidor_activo() == (url, puerto)
    codigo, cuerpo = _leer(url + '/')
    assert codigo == 200
    assert '<h1>Hola</h1>' in cuerpo
    codigo, cuerpo = _leer(url + '/app.js')
    assert codigo == 200
    assert 'console.log(1);' in cuerpo


def test_servidor_404_fuera_de_la_raiz_y_sin_listado(tmp_path):
    (tmp_path / 'index.html').write_text('x', encoding='utf-8')
    fuera = tmp_path.parent / 'secreto.txt'
    fuera.write_text('no deberías leer esto', encoding='utf-8')
    url, _ = iniciar_servidor(tmp_path)
    # Archivo que existe fuera de la raíz: 404, no se sirve.
    assert _leer(url + '/secreto.txt')[0] == 404
    # Ruta inexistente dentro de la raíz: 404.
    assert _leer(url + '/no-existe.html')[0] == 404
    # Sin listado de directorios: una subcarpeta sin index.html es 404.
    (tmp_path / 'sub').mkdir()
    assert _leer(url + '/sub/')[0] == 404


def test_servidor_rechaza_dotdot_y_rutas_absolutas(tmp_path):
    (tmp_path / 'index.html').write_text('x', encoding='utf-8')
    fuera = tmp_path.parent / 'secreto.txt'
    fuera.write_text('no deberías leer esto', encoding='utf-8')
    url, _ = iniciar_servidor(tmp_path)
    for ruta in ('/../secreto.txt', '/..%2Fsecreto.txt', '/%2e%2e/secreto.txt',
                 '/..%2f..%2fsecreto.txt'):
        codigo, cuerpo = _leer(url + ruta)
        assert codigo == 404, ruta
        assert 'no deberías leer esto' not in cuerpo
    # Ruta absoluta del sistema, tal cual, tampoco se sirve.
    codigo, _ = _leer(url + str(fuera))
    assert codigo == 404


def test_servidor_rechaza_enlace_que_apunta_fuera(tmp_path):
    (tmp_path / 'index.html').write_text('x', encoding='utf-8')
    fuera = tmp_path.parent / 'secreto.txt'
    fuera.write_text('no deberías leer esto', encoding='utf-8')
    (tmp_path / 'enlace.txt').symlink_to(fuera)
    url, _ = iniciar_servidor(tmp_path)
    codigo, cuerpo = _leer(url + '/enlace.txt')
    assert codigo == 404
    assert 'no deberías leer esto' not in cuerpo


def test_servidor_rechaza_index_symlink_en_subdirectorio(tmp_path):
    """[1.7.4 H-01] Reproducción de la auditoría 1.7.3: un sub/index.html
    que es un enlace simbólico a un archivo fuera del proyecto NO se
    sirve al pedir /sub/ (antes devolvía 200 con el contenido externo,
    porque el `index.html` añadido al directorio no se volvía a
    comprobar)."""
    fuera = tmp_path / 'fuera.txt'
    fuera.write_text('SECRETO_FUERA_DEL_PROYECTO', encoding='utf-8')
    proyecto = tmp_path / 'proyecto'
    sub = proyecto / 'sub'
    sub.mkdir(parents=True)
    (proyecto / 'index.html').write_text('hola proyecto', encoding='utf-8')
    (sub / 'index.html').symlink_to(fuera)
    url, _ = iniciar_servidor(proyecto)
    codigo, cuerpo = _leer(url + '/sub/')
    assert codigo == 404
    assert 'SECRETO_FUERA_DEL_PROYECTO' not in cuerpo
    # La ruta directa al mismo enlace tampoco se sirve.
    codigo, cuerpo = _leer(url + '/sub/index.html')
    assert codigo == 404
    assert 'SECRETO_FUERA_DEL_PROYECTO' not in cuerpo
    # El proyecto legítimo sigue sirviéndose, y un subdirectorio real
    # con su propio index.html también.
    sub2 = proyecto / 'sub2'
    sub2.mkdir()
    (sub2 / 'index.html').write_text('dentro', encoding='utf-8')
    codigo, cuerpo = _leer(url + '/')
    assert codigo == 200
    assert 'hola proyecto' in cuerpo
    codigo, cuerpo = _leer(url + '/sub2/')
    assert codigo == 200
    assert 'dentro' in cuerpo


def test_detener_libera_el_puerto(tmp_path):
    (tmp_path / 'index.html').write_text('x', encoding='utf-8')
    url, puerto = iniciar_servidor(tmp_path)
    assert _leer(url + '/')[0] == 200
    assert detener_servidor() is True
    assert servidor_activo() == (None, None)
    assert detener_servidor() is False  # idempotente
    # El puerto ya no responde: conectar falla.
    with pytest.raises(OSError):
        socket.create_connection(('127.0.0.1', puerto), timeout=2)


def test_iniciar_dos_veces_sustituye_al_anterior(tmp_path):
    (tmp_path / 'index.html').write_text('uno', encoding='utf-8')
    otra = tmp_path / 'otra'
    otra.mkdir()
    (otra / 'index.html').write_text('dos', encoding='utf-8')
    url1, puerto1 = iniciar_servidor(tmp_path)
    url2, puerto2 = iniciar_servidor(otra)
    assert puerto1 != puerto2
    assert _leer(url2 + '/')[1] == 'dos'
    with pytest.raises(OSError):
        socket.create_connection(('127.0.0.1', puerto1), timeout=2)


def test_iniciar_con_raiz_inexistente_falla():
    with pytest.raises(ValueError):
        iniciar_servidor('/no/existe/esta/carpeta')


def test_dist_lista_detecta_el_build_de_react(tmp_path):
    assert dist_lista(tmp_path) is False
    (tmp_path / 'dist').mkdir()
    (tmp_path / 'dist' / 'index.html').write_text('x', encoding='utf-8')
    assert dist_lista(tmp_path) is True


def test_dist_lista_rechaza_dist_symlink_fuera(tmp_path):
    """[1.7.4 H-01] Reproducción de la auditoría 1.7.3: un `dist/` que es
    un enlace simbólico a una carpeta fuera del proyecto NO cuenta como
    build listo (antes devolvía True y el servidor usaba esa carpeta
    externa como raíz)."""
    fuera = tmp_path / 'fuera'
    fuera.mkdir()
    (fuera / 'index.html').write_text('fuera', encoding='utf-8')
    proyecto = tmp_path / 'proyecto'
    proyecto.mkdir()
    (proyecto / 'dist').symlink_to(fuera, target_is_directory=True)
    assert dist_lista(proyecto) is False
    assert raiz_dist(proyecto) is None


def test_raiz_dist_devuelve_la_raiz_resuelta(tmp_path):
    """El caso legítimo sigue funcionando y la raíz que se devuelve es
    la resuelta (la que `previewStart` pasa al servidor)."""
    dist = tmp_path / 'dist'
    dist.mkdir()
    (dist / 'index.html').write_text('x', encoding='utf-8')
    assert dist_lista(tmp_path) is True
    assert raiz_dist(tmp_path) == (tmp_path / 'dist').resolve()


def test_raiz_dist_rechaza_index_symlink_fuera(tmp_path):
    """[1.7.5 H-07] `dist/index.html` como symlink a un archivo fuera
    del proyecto: el build NO cuenta como listo (antes `dist_lista`
    devolvía True aunque el servidor luego lo bloqueara con 404)."""
    fuera = tmp_path / 'fuera.txt'
    fuera.write_text('fuera', encoding='utf-8')
    dist = tmp_path / 'dist'
    dist.mkdir()
    (dist / 'index.html').symlink_to(fuera)
    assert dist_lista(tmp_path) is False
    assert raiz_dist(tmp_path) is None


def test_raiz_dist_acepta_index_symlink_dentro(tmp_path):
    """Un symlink a un archivo DENTRO de `dist/` sigue siendo válido:
    la comprobación es de contención, no de tipo de archivo."""
    dist = tmp_path / 'dist'
    dist.mkdir()
    (dist / 'real.html').write_text('x', encoding='utf-8')
    (dist / 'index.html').symlink_to(dist / 'real.html')
    assert dist_lista(tmp_path) is True
    assert raiz_dist(tmp_path) == (tmp_path / 'dist').resolve()


def test_servidor_sirve_dist_como_raiz_para_react(tmp_path):
    # `previewStart` sirve la carpeta `dist/` como raíz (no el proyecto):
    # la entrada dentro de ella es `index.html`, no `dist/index.html`.
    dist = tmp_path / 'dist'
    dist.mkdir()
    (dist / 'index.html').write_text('<h1>App React</h1>', encoding='utf-8')
    (tmp_path / 'index.html').write_text('<h1>Esto no es la app</h1>', encoding='utf-8')
    url, _ = iniciar_servidor(dist)
    codigo, cuerpo = _leer(url + '/')
    assert codigo == 200
    assert 'App React' in cuerpo
    assert 'Esto no es la app' not in cuerpo


# --------------------------------------------------------- ejecutar artefacto
def test_ejecutar_python_devuelve_su_salida(tmp_path):
    (tmp_path / 'main.py').write_text("print('hola desde la app')\n", encoding='utf-8')
    resultado = ejecutar_artefacto(tmp_path, 'python')
    assert resultado['ok'] is True
    assert resultado['codigo'] == 0
    assert 'hola desde la app' in resultado['salida']
    assert resultado['timeout'] is False
    assert resultado['error'] == ''
    assert 'main.py' in resultado['comando']


def test_ejecutar_cli_usa_help(tmp_path):
    (tmp_path / 'main.py').write_text(textwrap.dedent("""\
        import argparse
        p = argparse.ArgumentParser(prog='demo')
        p.add_argument('--cosa', action='store_true')
        p.parse_args()
        print('cli ok')
        """), encoding='utf-8')
    resultado = ejecutar_artefacto(tmp_path, 'cli')
    assert resultado['ok'] is True
    assert '--cosa' in resultado['salida'] or 'cli ok' in resultado['salida']


def test_ejecutar_sqlite_usa_app_py(tmp_path):
    (tmp_path / 'app.py').write_text(textwrap.dedent("""\
        import argparse
        p = argparse.ArgumentParser(prog='demo')
        p.parse_args()
        print('sqlite ok')
        """), encoding='utf-8')
    resultado = ejecutar_artefacto(tmp_path, 'sqlite')
    assert resultado['ok'] is True
    assert 'app.py' in resultado['comando']


def test_ejecutar_sin_archivo_de_entrada_avisa(tmp_path):
    resultado = ejecutar_artefacto(tmp_path, 'python')
    assert resultado['ok'] is False
    assert 'main.py' in resultado['error']


def test_ejecutar_tipo_no_ejecutable_no_corre_nada(tmp_path):
    (tmp_path / 'main.py').write_text("print('no me ejecutes')\n", encoding='utf-8')
    resultado = ejecutar_artefacto(tmp_path, 'web')
    assert resultado['ok'] is False
    assert resultado['salida'] == ''


def test_ejecutar_codigo_de_salida_distinto_de_cero(tmp_path):
    (tmp_path / 'main.py').write_text(
        "import sys; print('fallo a propósito'); sys.exit(3)\n", encoding='utf-8')
    resultado = ejecutar_artefacto(tmp_path, 'python')
    assert resultado['ok'] is False
    assert resultado['codigo'] == 3
    assert 'fallo a propósito' in resultado['salida']


def test_timeout_corta_un_script_que_duerme(tmp_path):
    (tmp_path / 'main.py').write_text(
        "import time; print('empiezo', flush=True); time.sleep(30)\n", encoding='utf-8')
    inicio = time.monotonic()
    # [1.7.4 H-05] Timeout de 5 s (antes 2 s): en entornos lentos el
    # arranque del intérprete se comía la ventana y el hijo moría antes
    # de imprimir, así que la salida parcial llegaba vacía y el test
    # fallaba sin que el producto estuviera mal (la auditoría 1.7.3 lo
    # reprodujo). Con 5 s hay margen de sobra y el corte sigue siendo
    # mucho antes de los 30 s del sueño.
    resultado = ejecutar_artefacto(tmp_path, 'python', timeout=5)
    duracion = time.monotonic() - inicio
    assert resultado['timeout'] is True
    assert resultado['ok'] is False
    assert duracion < 15  # se cortó a los ~5 s, no esperó los 30 s
    assert 'empiezo' in resultado['salida']
