"""1.7.39: controles negativos del P2-01 de la re-auditoría a 1.7.38.

ChatGPT reprodujo dos evasiones del detector AST: map(eval, codigos)
con iterable no literal, y un módulo dinámico de nombre no resoluble
usado como lanzador (x = import_module(modulo); x.run(...)). Cada
caso tiene aquí su control negativo, más variantes razonables. Sin
funciones nuevas ni cambio de diseño.
"""
import importlib.util, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    'detector_1736', ROOT / 'tests' / 'test_1736_proceso.py')
_det = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_det)
violaciones = _det.violaciones_en_fuente


# --- evasión 1: map(eval, codigos) no literal ---
def test_atrapa_map_eval_iterable_no_literal():
    assert violaciones("map(eval, codigos)\n")
    assert violaciones("list(map(eval, codigos))\n")
    assert violaciones("list(map(exec, codigos))\n")
    # alias de eval y la misma vía con filter()
    assert violaciones("e = eval\nlist(map(e, codigos))\n")
    assert violaciones("list(filter(eval, codigos))\n")
    assert violaciones("list(map(getattr, modulos, nombres))\n")


# --- evasión 2: módulo dinámico propagado a atributos ---
def test_atrapa_modulo_dinamico_como_lanzador():
    assert violaciones(
        "import importlib\nx = importlib.import_module(modulo)\n"
        "x.run(['x'])\n")
    assert violaciones(
        "import importlib\nimportlib.import_module(modulo).run(['x'])\n")
    # propagación por asignación y referencia sin llamar
    assert violaciones(
        "import importlib\nx = importlib.import_module(modulo)\n"
        "y = x\ny.Popen(['x'])\n")
    assert violaciones(
        "import importlib\nx = importlib.import_module(modulo)\n"
        "f = x.run\nf(['x'])\n")
    # vías dinámicas equivalentes sobre el módulo dinámico
    assert violaciones(
        "import importlib\nx = importlib.import_module(modulo)\n"
        "getattr(x, 'run')(['x'])\n")
    assert violaciones(
        "import importlib\nx = importlib.import_module(modulo)\n"
        "vars(x)['run'](['x'])\n")
    assert violaciones(
        "import importlib\nx = importlib.import_module(modulo)\n"
        "x.__dict__['system']('x')\n")


def test_acepta_usos_inocuos():
    # literal verificable y funciones inocuas sobre iterable variable
    assert not violaciones("list(map(eval, ['1+1']))\n")
    assert not violaciones("list(map(str, codigos))\n")
    # dependencia opcional: getattr con nombre no literal sobre un
    # módulo dinámico es la vía de core/knowledge_index.py
    assert not violaciones(
        "import importlib\nm = importlib.import_module(modulo)\n"
        "x = getattr(m, nombre, None)\n")
    assert not violaciones(
        "import importlib\nm = importlib.import_module('json')\n"
        "m.dumps({})\n")


def test_version_1739_en_todos_los_sitios():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 45)
    actual = (ROOT / 'VERSION').read_text().strip(); assert f"'{actual}'" in (ROOT / 'core/version.py').read_text()
    assert f'"{actual}"' in (ROOT / 'installer/MATEO.iss').read_text()
    demo = (ROOT / 'ui/react/src/lib/demoState.js').read_text()
    assert f'{actual} · demo' in demo
    assert '1.7.45' in (ROOT / 'CHANGELOG.md').read_text()
