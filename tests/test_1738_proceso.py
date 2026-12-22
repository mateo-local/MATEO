"""1.7.38: controles negativos del P2-01 de la re-auditoría a 1.7.37.

ChatGPT reprodujo evasiones del detector AST: eval/exec con
__import__ encadenado, getattr/vars asignados a variable y alias de
importlib.import_module. Cada caso tiene aquí su control negativo,
más variantes razonables de la misma evasión. Sin funciones nuevas
ni cambio de diseño.
"""
import importlib.util, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    'detector_1736', ROOT / 'tests' / 'test_1736_proceso.py')
_det = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_det)
violaciones = _det.violaciones_en_fuente


# --- evasiones reproducidas por la auditoría a 1.7.37 ---
def test_atrapa_eval_y_exec_con_import_dinamico():
    assert violaciones("""eval("__import__('subprocess').run(['x'])")""")
    assert violaciones("""exec("__import__('subprocess').run(['x'])")""")
    assert violaciones(
        """eval("import importlib; """
        """importlib.import_module('subprocess').run(['x'])")""")
    assert violaciones(
        """exec("c=__import__('importlib').import_module; """
        """c('subprocess').run(['x'])")""")


def test_atrapa_getattr_y_vars_asignados():
    # la función dinámica misma asignada a una variable
    assert violaciones(
        "import subprocess\ng = getattr\ng(subprocess, 'run')(['x'])\n")
    assert violaciones(
        "import subprocess\nv = vars\nv(subprocess)['run'](['x'])\n")
    # la referencia obtenida dinámicamente, asignada y usada después
    assert violaciones(
        "import subprocess\nf = getattr(subprocess, 'run')\nf(['x'])\n")
    assert violaciones(
        "import subprocess\nf = vars(subprocess)['run']\nf(['x'])\n")
    assert violaciones(
        "import subprocess\nd = vars(subprocess)\nd['run'](['x'])\n")
    assert violaciones(
        "import subprocess\nnombre = 'ru' + 'n'\n"
        "f = getattr(subprocess, nombre)\nf(['x'])\n")


def test_atrapa_alias_de_import_module():
    assert violaciones(
        "import importlib\ncargar = importlib.import_module\n"
        "cargar('subprocess').run(['x'])\n")
    # propagación en cadena del alias cargador
    assert violaciones(
        "import importlib\na = importlib.import_module\nb = a\n"
        "b('subprocess').Popen(['x'])\n")
    assert violaciones(
        "imp = __import__\nimp('subprocess').run(['x'])\n")


# --- variantes razonables de la misma evasión ---
def test_atrapa_eval_alias_y_codigo_guardado():
    assert violaciones(
        "e = eval\ne(\"import subprocess; subprocess.run(['x'])\")\n")
    assert violaciones(
        "codigo = \"__import__('subprocess').run(['x'])\"\neval(codigo)\n")
    assert violaciones(
        "eval(\"__import__('sub\" + \"process').run(['x'])\")\n")
    assert violaciones(
        "eval(compile(\"__import__('subprocess').run(['x'])\", "
        "'<s>', 'eval'))\n")
    assert violaciones(
        "c = compile(\"import subprocess; subprocess.run(['x'])\", "
        "'<s>', 'exec')\nexec(c)\n")
    # código no verificable estáticamente: no se puede probar seguro
    assert violaciones("eval(codigo_externo)\n")


def test_atrapa_nombres_resueltos_desde_variables():
    assert violaciones(
        "nombre = 'sub' + 'process'\n__import__(nombre).run(['x'])\n")
    assert violaciones(
        "import importlib\nimportlib.import_module(name='subprocess')"
        ".run(['x'])\n")
    assert violaciones(
        "import subprocess\ngetattr(object=subprocess, name='run')(['x'])\n")


def test_atrapa_dict_de_modulo_y_sys_modules():
    assert violaciones(
        "import subprocess\nsubprocess.__dict__['run'](['x'])\n")
    assert violaciones(
        "import sys\nsys.modules['subprocess'].run(['x'])\n")
    assert violaciones(
        "import importlib\ngetattr(importlib, 'import_module')"
        "('subprocess').run(['x'])\n")
    assert violaciones(
        "import importlib\nvars(importlib)['import_module']('os')"
        ".system('x')\n")
    assert violaciones(
        "globals()['eval'](\"import subprocess; subprocess.run(['x'])\")\n")


def test_atrapa_attrgetter_partial_y_map():
    assert violaciones(
        "import subprocess, operator\n"
        "operator.attrgetter('run')(subprocess)(['x'])\n")
    assert violaciones(
        "import subprocess\nfrom functools import partial\n"
        "f = partial(getattr, subprocess, 'run')\nf()(['x'])\n")
    assert violaciones(
        "list(map(eval, [\"__import__('subprocess').run(['x'])\"]))\n")


def test_atrapa_asyncio_y_pty():
    assert violaciones(
        "import asyncio\nasyncio.create_subprocess_exec('x')\n")
    assert violaciones(
        "__import__('asyncio').create_subprocess_shell('x')\n")
    assert violaciones("import pty\npty.spawn(['x'])\n")


def test_acepta_usos_inocuos():
    # importar dinámicamente otro módulo o uno de nombre variable
    # (dependencia opcional) no es un lanzamiento
    assert not violaciones(
        "import importlib\nm = importlib.import_module('json')\n")
    assert not violaciones(
        "import importlib\nm = importlib.import_module(modulo)\n"
        "x = getattr(m, nombre, None)\n")
    assert not violaciones("x = eval('1+1')\n")
    assert not violaciones("compile(contenido, ruta, 'exec')\n")
    assert not violaciones(
        "import asyncio\nasyncio.run(main())\n")


def test_version_1738_en_todos_los_sitios():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 45)
    actual = (ROOT / 'VERSION').read_text().strip(); assert f"'{actual}'" in (ROOT / 'core/version.py').read_text()
    assert f'"{actual}"' in (ROOT / 'installer/MATEO.iss').read_text()
    demo = (ROOT / 'ui/react/src/lib/demoState.js').read_text()
    assert f'{actual} · demo' in demo
    assert '1.7.45' in (ROOT / 'CHANGELOG.md').read_text()
