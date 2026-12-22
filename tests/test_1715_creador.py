"""Pruebas de la mejora del creador de aplicaciones (1.7.15).

Multi-archivo, auto-corrección (hasta 3 vueltas), 5 tipos nuevos con
persistencia local (inventario, clientes, gastos, citas, tienda) y
cambios pedidos con palabras sobre proyectos existentes (con el respaldo
de Developer que ya existe). El modelo real se sustituye por motores
falsos que devuelven JSON enlatado; ninguna prueba descarga nada.
"""
import importlib.util
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from core.dev_agent import (MAX_VUELTAS_AUTOCORRECCION, TIPOS_APP,
                            aplicar_cambio_con_palabras,
                            autocorregir_aplicacion, crear_aplicacion,
                            es_multiarchivo, generar_plan_aplicacion,
                            resumen_estructura, scaffold_changes,
                            validar_archivos)
from core.project_tools import apply_changes, restore_snapshot
from services.vista_previa import (AVISO_FILE_SOLO_UN_ARCHIVO,
                                    clasificar_tipo, comando_artefacto,
                                    detener_servidor, ejecutar_artefacto,
                                    iniciar_servidor)


class MotorFalso:
    """Motor que devuelve respuestas enlatadas en orden, como lo haría el
    modelo real con el esquema restringido. Guarda las llamadas."""

    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []

    def chat(self, model, messages, options, stop, on_chunk, **kw):
        self.llamadas.append({'model': model, 'messages': messages,
                              'options': options})
        if not self.respuestas:
            raise AssertionError('el motor falso se quedó sin respuestas')
        return self.respuestas.pop(0)


def _respuesta_cambios(cambios, resumen='cambio'):
    return json.dumps({'changes': cambios, 'summary': resumen, 'tests': []},
                      ensure_ascii=False)


def _escribir_proyecto(raiz, cambios):
    """Escribe los cambios en `raiz` con el aplicar transaccional (respaldo
    incluido) y devuelve (snapshot, escritos)."""
    return apply_changes(raiz, cambios)


def _cargar_db(proyecto, nombre_modulo):
    """Importa el db.py generado de un proyecto, sin tocar el sys.path."""
    ruta = Path(proyecto) / 'db.py'
    spec = importlib.util.spec_from_file_location(nombre_modulo, ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _leer(url, timeout=5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status, resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode('utf-8', 'replace')


@pytest.fixture(autouse=True)
def sin_servidor():
    detener_servidor()
    yield
    detener_servidor()


# ------------------------------------------------------------- multi-archivo
def test_plan_web_describe_la_estructura_por_roles():
    plan = generar_plan_aplicacion('una lista de tareas', 'web', 'mi-lista')
    roles = {e['archivo']: e['rol'] for e in plan['estructura']}
    assert roles['index.html'] == 'interfaz'
    assert roles['styles.css'] == 'interfaz'
    assert roles['app.js'] == 'lógica'
    assert roles['README.md'] == 'documentación'
    assert plan['archivos'] == [e['archivo'] for e in plan['estructura']]


def test_plan_inventario_separa_logica_datos_y_pruebas():
    plan = generar_plan_aplicacion('inventario de ferretería', 'inventario', 'ferre')
    roles = {e['archivo']: e['rol'] for e in plan['estructura']}
    assert roles['app.py'] == 'lógica'
    assert roles['db.py'] == 'datos'
    assert roles['tests/test_app.py'] == 'pruebas'


def test_scaffold_web_es_multiarchivo_con_interfaz_logica_y_datos():
    cambios = scaffold_changes('web', 'mi-lista', 'una lista de tareas')
    assert es_multiarchivo(cambios)
    assert len(cambios) == 5
    por_ruta = {c['path']: c['content'] for c in cambios}
    assert 'styles.css' in por_ruta['index.html']
    assert 'app.js' in por_ruta['index.html']
    assert not es_multiarchivo([{'path': 'main.py', 'content': 'print(1)\n'}])


def test_crear_con_motor_multiarchivo_incluye_datos_separados(tmp_path):
    cambios_modelo = [
        {'path': 'index.html',
         'content': '<!doctype html>\n<html><head><link rel="stylesheet" href="styles.css"></head>'
                    '<body><h1>Lista</h1><script src="datos.js"></script>'
                    '<script src="app.js"></script></body></html>\n'},
        {'path': 'datos.js', 'content': 'const TAREAS = ["comprar pan"];\n'},
        {'path': 'app.js', 'content': 'console.log(TAREAS.length);\n'},
    ]
    motor = MotorFalso([_respuesta_cambios(cambios_modelo, 'Lista multi-archivo')])
    resultado = crear_aplicacion(tmp_path, 'una lista de tareas', 'web',
                                 'mi-lista', engine=motor, model='falso')
    assert resultado['origen'] == 'modelo'
    assert resultado['valido'] is True
    por_ruta = {c['path']: c['content'] for c in resultado['changes']}
    assert 'datos.js' in por_ruta and 'app.js' in por_ruta
    assert es_multiarchivo(resultado['changes'])
    roles = {e['archivo']: e['rol'] for e in resumen_estructura(resultado['changes'])}
    assert roles['datos.js'] == 'datos'
    assert roles['app.js'] == 'lógica'


def test_vista_previa_sirve_una_app_web_multiarchivo(tmp_path):
    (tmp_path / 'index.html').write_text(
        '<!doctype html><html><head><link rel="stylesheet" href="styles.css">'
        '</head><body><h1>Lista</h1><script src="datos.js"></script>'
        '<script src="app.js"></script></body></html>', encoding='utf-8')
    (tmp_path / 'styles.css').write_text('h1 { color: red; }', encoding='utf-8')
    (tmp_path / 'datos.js').write_text('const TAREAS = ["comprar pan"];\n', encoding='utf-8')
    (tmp_path / 'app.js').write_text('console.log(TAREAS.length);\n', encoding='utf-8')
    url, _ = iniciar_servidor(tmp_path)
    for ruta, esperado in [('index.html', '<h1>Lista</h1>'),
                           ('styles.css', 'color: red'),
                           ('datos.js', 'comprar pan'),
                           ('app.js', 'TAREAS.length')]:
        codigo, cuerpo = _leer(url + '/' + ruta)
        assert codigo == 200, ruta
        assert esperado in cuerpo, ruta
    # La raíz sirve el index.html, que referencia los demás archivos.
    assert _leer(url + '/')[1].count('styles.css') == 1


# ------------------------------------------------------------- auto-corrección
def test_validar_detecta_errores_de_python_html_js_y_json():
    errores = validar_archivos([
        {'path': 'main.py', 'content': 'def f(:\n    pass\n'},
        {'path': 'index.html', 'content': '<html><head></head><body><p>hola</p>\n'},
        {'path': 'app.js', 'content': 'function f() { return 1;\n'},
        {'path': 'package.json', 'content': '{"name": "x",\n'},
    ])
    por_ruta = {}
    for e in errores:
        por_ruta.setdefault(e['path'], []).append(e['error'])
    assert any('sintaxis' in e for e in por_ruta['main.py'])
    assert any('</html>' in e for e in por_ruta['index.html'])
    assert any('</body>' in e for e in por_ruta['index.html'])
    assert any('sin cierre' in e for e in por_ruta['app.js'])
    assert any('JSON' in e for e in por_ruta['package.json'])


def test_validar_no_bloquea_lo_que_no_puede_comprobar():
    # JSX, CSS, TOML y Markdown no se validan: no bloquean.
    assert validar_archivos([
        {'path': 'src/App.jsx', 'content': 'export default function App() { return <main>hola</main>; }\n'},
        {'path': 'styles.css', 'content': 'body { color: red; }\n'},
        {'path': 'pyproject.toml', 'content': '[project]\nname = "x"\n'},
        {'path': 'README.md', 'content': '# Hola\n'},
        {'path': 'main.py', 'content': 'def f():\n    return 1\n'},
        {'path': 'index.html', 'content': '<p>fragmento sin html</p>\n'},
        {'path': 'app.js', 'content': 'const s = "llave { dentro de cadena}";\n'},
    ]) == []


def test_autocorreccion_corrige_un_error_de_sintaxis_en_una_vuelta(tmp_path):
    roto = {'path': 'main.py', 'content': 'def main(:\n    print("hola")\n'}
    fijo = {'path': 'main.py', 'content': 'def main():\n    print("hola")\n\n\nif __name__ == "__main__":\n    main()\n'}
    motor = MotorFalso([
        _respuesta_cambios([roto], 'Script con error'),
        _respuesta_cambios([fijo], 'Script corregido'),
    ])
    resultado = crear_aplicacion(tmp_path, 'un script que saluda', 'python',
                                 'saludo', engine=motor, model='falso')
    assert resultado['valido'] is True
    assert resultado['validacion']['vueltas'] == 1
    assert len(motor.llamadas) == 2
    historial = resultado['validacion']['historial']
    assert len(historial) == 1
    assert historial[0]['vuelta'] == 1
    assert historial[0]['errores'][0]['path'] == 'main.py'
    assert 'sintaxis' in historial[0]['errores'][0]['error']
    por_ruta = {c['path']: c['content'] for c in resultado['changes']}
    assert por_ruta['main.py'] == fijo['content']
    assert 'se corrigió en 1 vuelta' in resultado['validacion']['reporte']


def test_autocorreccion_sin_errores_no_llama_al_modelo_de_nuevo(tmp_path):
    cambios = [{'path': 'main.py', 'content': 'print("hola")\n'}]
    motor = MotorFalso([_respuesta_cambios(cambios, 'Script correcto')])
    resultado = crear_aplicacion(tmp_path, 'un script que saluda', 'python',
                                 'saludo', engine=motor, model='falso')
    assert resultado['valido'] is True
    assert resultado['validacion']['vueltas'] == 0
    assert resultado['validacion']['historial'] == []
    assert len(motor.llamadas) == 1


def test_autocorreccion_tras_tres_vueltas_reporta_sin_entregar_roto(tmp_path):
    roto = {'path': 'main.py', 'content': 'def main(:\n    print("hola")\n'}
    motor = MotorFalso([_respuesta_cambios([roto], 'Script con error')] * 4)
    resultado = crear_aplicacion(tmp_path, 'un script que saluda', 'python',
                                 'saludo', engine=motor, model='falso')
    assert resultado['valido'] is False
    assert resultado['validacion']['vueltas'] == MAX_VUELTAS_AUTOCORRECCION == 3
    assert len(motor.llamadas) == 4  # 1 creación + 3 correcciones
    assert len(resultado['validacion']['historial']) == 3
    assert all('main.py' in str(e) for e in resultado['validacion']['historial'])
    reporte = resultado['validacion']['reporte']
    assert 'tras 3 vuelta' in reporte
    assert 'No se entrega como válida' in reporte
    assert 'sintaxis' in reporte


def test_autocorreccion_control_negativo_sin_correccion_el_test_fallaria(tmp_path):
    """Control negativo: con la corrección desactivada, el mismo modelo
    que devuelve código roto produce un resultado NO válido. Si se quitara
    la corrección de `crear_aplicacion`, el test de una vuelta fallaría:
    es la corrección lo que lo hace pasar."""
    roto = {'path': 'main.py', 'content': 'def main(:\n    print("hola")\n'}
    motor = MotorFalso([_respuesta_cambios([roto], 'Script con error')])
    resultado = crear_aplicacion(tmp_path, 'un script que saluda', 'python',
                                 'saludo', engine=motor, model='falso',
                                 autocorregir=False)
    assert resultado['valido'] is False
    assert resultado['validacion']['vueltas'] == 0
    assert len(motor.llamadas) == 1
    assert resultado['validacion']['errores'][0]['path'] == 'main.py'


def test_autocorregir_directo_con_motor_que_no_responde(tmp_path):
    """Si el modelo no devuelve correcciones válidas, la función lo registra
    en el historial y reporta el fallo en vez de inventar un arreglo."""

    class MotorRoto:
        def chat(self, *args, **kwargs):
            raise RuntimeError('el modelo se cayó')

    resultado = autocorregir_aplicacion(
        tmp_path, [{'path': 'main.py', 'content': 'def main(:\n    pass\n'}],
        MotorRoto(), 'falso', 'un script', 'python')
    assert resultado['ok'] is False
    assert resultado['vueltas'] == 1
    assert 'se cayó' in resultado['historial'][0]['error']
    assert 'No se entrega como válida' in resultado['reporte']


# ------------------------------------------------------------- persistencia
TIPOS_CON_DATOS = ['inventario', 'clientes', 'gastos', 'citas', 'tienda']


def test_los_18_tipos_existen_y_los_5_nuevos_son_ejecutables():
    assert len(TIPOS_APP) == 18
    for tipo in TIPOS_CON_DATOS:
        assert clasificar_tipo(tipo) == 'ejecutable'
        assert comando_artefacto(tipo) == [sys.executable, 'app.py', '--help']
        assert TIPOS_APP[tipo]['pruebas'] == ['python -m pytest -q']
        assert 'SQLite' in TIPOS_APP[tipo]['descripcion'] or 'local' in TIPOS_APP[tipo]['descripcion']


@pytest.mark.parametrize('tipo', TIPOS_CON_DATOS)
def test_tipo_nuevo_guarda_y_recupera_datos_en_local(tmp_path, tipo):
    """Cada tipo nuevo: su plantilla genera archivos, su db.py guarda y
    recupera en un SQLite local, y sus propias pruebas pasan."""
    cambios = scaffold_changes(tipo, f'{tipo}-prueba', f'App de {tipo}')
    proyecto = tmp_path / tipo
    proyecto.mkdir()
    _escribir_proyecto(proyecto, cambios)
    # Las pruebas que trae la propia plantilla pasan en el proyecto generado.
    pruebas = subprocess.run(
        [sys.executable, '-m', 'pytest', '-q'], cwd=proyecto,
        capture_output=True, text=True, timeout=120)
    assert pruebas.returncode == 0, pruebas.stdout + pruebas.stderr
    # Persistencia real: lo guardado se lee de vuelta del archivo .db.
    db = _cargar_db(proyecto, f'db_{tipo}')
    ruta_bd = tmp_path / f'{tipo}.db'
    if tipo == 'inventario':
        assert db.agregar_producto(ruta_bd, 'Martillo', 10, 150.0) == 1
        db.agregar_producto(ruta_bd, 'Martillo', 5, 150.0)
        assert db.listar_productos(ruta_bd)[0]['cantidad'] == 15
        assert db.valor_total(ruta_bd) == 2250.0
        assert (tmp_path / f'{tipo}.db').exists()
    elif tipo == 'clientes':
        assert db.agregar_cliente(ruta_bd, 'Mateo', '6671234567') == 1
        assert db.buscar_cliente(ruta_bd, 'mateo')[0]['telefono'] == '6671234567'
        assert len(db.listar_clientes(ruta_bd)) == 1
    elif tipo == 'gastos':
        db.agregar_gasto(ruta_bd, 'Tacos', 120.0, 'comida', '2026-12-01')
        db.agregar_gasto(ruta_bd, 'Camión', 15.0, 'transporte', '2026-12-02')
        assert db.total_por_categoria(ruta_bd)[0]['total'] == 120.0
        assert 'comida' in db.grafico_barras(ruta_bd)
        assert db.total_general(ruta_bd) == 135.0
    elif tipo == 'citas':
        assert db.agendar_cita(ruta_bd, 'Mateo', '2026-12-10', '10:00', 'Corte') == 1
        with pytest.raises(ValueError, match='Ya hay una cita'):
            db.agendar_cita(ruta_bd, 'Ana', '2026-12-10', '10:00')
        assert len(db.citas_del_dia(ruta_bd, '2026-12-10')) == 1
    elif tipo == 'tienda':
        db.agregar_producto(ruta_bd, 'Playera', 200.0, 10)
        db.agregar_al_carrito(ruta_bd, 1, 2)
        assert db.ver_carrito(ruta_bd)['total'] == 400.0
        assert db.comprar(ruta_bd) == 400.0
        assert db.listar_productos(ruta_bd)[0]['stock'] == 8
        assert db.ver_carrito(ruta_bd)['items'] == []


def test_los_tipos_nuevos_se_ejecutan_como_artefacto(tmp_path):
    proyecto = tmp_path / 'inventario'
    proyecto.mkdir()
    _escribir_proyecto(proyecto, scaffold_changes(
        'inventario', 'ferre', 'Inventario de ferretería'))
    resultado = ejecutar_artefacto(proyecto, 'inventario')
    assert resultado['ok'] is True
    assert 'agregar' in resultado['salida']


def test_aviso_file_solo_un_archivo_documentado():
    assert 'solo-un-archivo' in AVISO_FILE_SOLO_UN_ARCHIVO
    assert 'servidor local' in AVISO_FILE_SOLO_UN_ARCHIVO


# ------------------------------------------------------- cambios con palabras
def _proyecto_web_aplicado(tmp_path):
    """Proyecto web con la plantilla ya aplicada en disco."""
    proyecto = tmp_path / 'proyecto'
    proyecto.mkdir()
    cambios = scaffold_changes('web', 'mi-lista', 'una lista de tareas')
    _escribir_proyecto(proyecto, cambios)
    return proyecto, {c['path']: c['content'] for c in cambios}


def test_cambio_con_palabras_toca_varios_archivos_con_respaldo(tmp_path):
    proyecto, originales = _proyecto_web_aplicado(tmp_path)
    cambios_modelo = [
        {'path': 'index.html',
         'content': originales['index.html'].replace(
             '<button id="boton" type="button">Haz clic</button>',
             '<button id="boton" type="button">Haz clic</button>\n    <button id="borrar" type="button">Borrar</button>')},
        {'path': 'app.js',
         'content': originales['app.js'] + '\n'
                    'document.getElementById("borrar").addEventListener("click", () => {\n'
                    '  clics = 0;\n  contador.textContent = clics;\n});\n'},
    ]
    motor = MotorFalso([_respuesta_cambios(cambios_modelo, 'Botón de borrar')])
    resultado = aplicar_cambio_con_palabras(
        proyecto, 'agrégale un botón de borrar', engine=motor, model='falso')
    assert resultado['respaldo'] is True
    assert set(resultado['archivos']) == {'index.html', 'app.js'}
    assert 'Borrar' in (proyecto / 'index.html').read_text(encoding='utf-8')
    assert 'borrar' in (proyecto / 'app.js').read_text(encoding='utf-8')
    # El respaldo se creó ANTES del cambio: guarda el contenido previo.
    snapshot = Path(resultado['snapshot'])
    assert snapshot.is_dir()
    manifiesto = json.loads((snapshot / 'manifest.json').read_text(encoding='utf-8'))
    assert {f['path'] for f in manifiesto['files']} == {'index.html', 'app.js'}
    assert (snapshot / 'app.js').read_text(encoding='utf-8') == originales['app.js']
    assert (snapshot / 'index.html').read_text(encoding='utf-8') == originales['index.html']
    # Y deshacer devuelve los archivos a su contenido previo.
    restore_snapshot(snapshot.name)
    assert (proyecto / 'app.js').read_text(encoding='utf-8') == originales['app.js']
    assert (proyecto / 'index.html').read_text(encoding='utf-8') == originales['index.html']


def test_cambio_con_palabras_pasa_el_contexto_del_proyecto_al_modelo(tmp_path):
    proyecto, _ = _proyecto_web_aplicado(tmp_path)
    motor = MotorFalso([_respuesta_cambios([], 'Sin cambios')])
    resultado = aplicar_cambio_con_palabras(
        proyecto, 'cambia el contador de clics', engine=motor, model='falso')
    assert resultado['archivos'] == []
    assert resultado['respaldo'] is False
    texto_pedido = json.dumps(motor.llamadas[0]['messages'], ensure_ascii=False)
    assert 'contador' in texto_pedido  # el modelo vio el app.js existente
    assert 'index.html' in texto_pedido


def test_cambio_con_palabras_sin_respaldo_no_se_aplica(tmp_path):
    """Control negativo: con con_respaldo=False no se toca el disco."""
    proyecto, originales = _proyecto_web_aplicado(tmp_path)
    motor = MotorFalso([_respuesta_cambios(
        [{'path': 'app.js', 'content': '// cambiado\n'}], 'Cambio')])
    with pytest.raises(ValueError, match='sin respaldo'):
        aplicar_cambio_con_palabras(
            proyecto, 'cambia algo', engine=motor, model='falso',
            con_respaldo=False)
    assert (proyecto / 'app.js').read_text(encoding='utf-8') == originales['app.js']
    assert len(motor.llamadas) == 0  # ni siquiera se llamó al modelo


def test_cambio_con_palabras_sin_respaldo_devuelto_no_se_aplica(tmp_path):
    """Control negativo: si el aplicar no devuelve respaldo habiendo
    archivos que escribir, se rechaza y no se da por aplicado."""
    proyecto, originales = _proyecto_web_aplicado(tmp_path)
    motor = MotorFalso([_respuesta_cambios(
        [{'path': 'app.js', 'content': '// cambiado\n'}], 'Cambio')])

    def aplicar_sin_respaldo(root, cambios):
        return None, ['app.js']  # dice haber escrito, sin snapshot

    with pytest.raises(ValueError, match='No se creó la copia de seguridad'):
        aplicar_cambio_con_palabras(
            proyecto, 'cambia algo', engine=motor, model='falso',
            aplicar_fn=aplicar_sin_respaldo)
    assert (proyecto / 'app.js').read_text(encoding='utf-8') == originales['app.js']


def test_cambio_con_palabras_sin_modelo_no_toca_el_disco(tmp_path):
    proyecto, originales = _proyecto_web_aplicado(tmp_path)
    with pytest.raises(ValueError, match='Falta el modelo'):
        aplicar_cambio_con_palabras(proyecto, 'cambia algo', engine=None)
    assert (proyecto / 'app.js').read_text(encoding='utf-8') == originales['app.js']


def test_cambio_con_palabras_rechaza_descripcion_vacia(tmp_path):
    proyecto, _ = _proyecto_web_aplicado(tmp_path)
    with pytest.raises(ValueError, match='Describe el cambio'):
        aplicar_cambio_con_palabras(proyecto, '   ', engine=MotorFalso([]))
