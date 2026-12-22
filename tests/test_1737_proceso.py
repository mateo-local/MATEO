"""1.7.37: controles negativos del P2-01 de la re-auditoría a 1.7.36.

ChatGPT reprodujo tres evasiones del detector y dos plantillas mal
aceptadas; cada caso tiene aquí su control negativo. Sin funciones
nuevas ni cambio de diseño.
"""
import importlib.util, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    'detector_1736', ROOT / 'tests' / 'test_1736_proceso.py')
_det = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_det)
violaciones = _det.violaciones_en_fuente


# --- las tres evasiones reproducidas por la auditoría ---
def test_atrapa_alias_de_modulo():
    assert violaciones("import subprocess as sp\nsp.Popen(['x'])\n")


def test_atrapa_import_directo():
    assert violaciones("from subprocess import run\nrun(['x'])\n")
    assert violaciones("from subprocess import Popen as P\nP(['x'])\n")


def test_atrapa_getattr():
    assert violaciones(
        "import subprocess\ngetattr(subprocess, 'run')(['x'])\n")
    # nombre no literal: no se puede probar seguro, se marca igual
    assert violaciones(
        "import subprocess\nnombre = 'ru' + 'n'\n"
        "getattr(subprocess, nombre)(['x'])\n")


# --- variantes razonables de la misma evasión ---
def test_atrapa_import_dinamico():
    assert violaciones("__import__('subprocess').run(['x'])\n")
    assert violaciones(
        "import importlib\nimportlib.import_module('subprocess').run(['x'])\n")
    assert violaciones(
        "from importlib import import_module\n"
        "import_module('subprocess').Popen(['x'])\n")
    assert violaciones("sp = __import__('subprocess')\nsp.run(['x'])\n")


def test_atrapa_alias_por_asignacion():
    assert violaciones(
        "import subprocess\nlanzador = subprocess.run\nlanzador(['x'])\n")
    assert violaciones(
        "import subprocess\nmodulo = subprocess\nmodulo.run(['x'])\n")
    assert violaciones(
        "import subprocess as sp\notro = sp\notro.check_output(['x'])\n")
    # referencia sin llamar (callback) también es lanzamiento fuera del helper
    assert violaciones(
        "import subprocess\nregistrar(subprocess.run)\n")


def test_atrapa_vars_y_eval():
    assert violaciones(
        "import subprocess\nvars(subprocess)['run'](['x'])\n")
    assert violaciones(
        "eval(\"import subprocess; subprocess.run(['x'])\")\n")


def test_atrapa_os_system_y_popen():
    assert violaciones("import os\nos.system('x')\n")
    assert violaciones("import os as o\no.popen('x')\n")
    assert violaciones("from os import system\nsystem('x')\n")
    assert violaciones("import os\nos.spawnlp(os.P_WAIT, 'x', 'x')\n")


def test_acepta_os_startfile_y_getattr_inocuo():
    # startfile abre la app asociada a ruta/URL validada, no crea consola
    assert not violaciones("import os\nos.startfile('C:/carpeta')\n")
    assert not violaciones(
        "import subprocess\ngetattr(subprocess, 'DEVNULL')\n")


# --- plantillas: la bandera debe estar aplicada, no solo mencionada ---
def test_plantilla_bandera_en_argumento_ajeno_falla():
    # Caso reproducido por la auditoría: CREATE_NO_WINDOW en un
    # argumento que no es creationflags.
    fuente = (
        "plantilla = '''\n"
        "import subprocess\n"
        "subprocess.run(['x'], env={'CREATE_NO_WINDOW': '1'})\n"
        "'''\n")
    assert violaciones(fuente)


def test_plantilla_mencion_despues_del_lanzamiento_falla():
    # Caso reproducido por la auditoría: mención tras el lanzamiento.
    fuente = (
        "plantilla = '''\n"
        "import subprocess\n"
        "subprocess.run(['x'])\n"
        "print('CREATE_NO_WINDOW')\n"
        "'''\n")
    assert violaciones(fuente)


def test_plantilla_creationflags_cero_falla():
    fuente = (
        "plantilla = '''\n"
        "import subprocess\n"
        "subprocess.run(['x'], creationflags=0)\n"
        "'''\n")
    assert violaciones(fuente)


def test_plantilla_correcta_pasa():
    fuente = (
        "plantilla = '''\n"
        "import subprocess\n"
        "subprocess.run(['x'], creationflags="
        "getattr(subprocess, 'CREATE_NO_WINDOW', 0))\n"
        "'''\n")
    assert not violaciones(fuente)


def test_plantilla_alias_con_bandera_pasa_sin_bandera_falla():
    buena = (
        "plantilla = '''\n"
        "import subprocess as sp\n"
        "sp.run(['x'], creationflags=sp.CREATE_NO_WINDOW)\n"
        "'''\n")
    mala = (
        "plantilla = '''\n"
        "import subprocess as sp\n"
        "sp.run(['x'])\n"
        "'''\n")
    assert not violaciones(buena)
    assert violaciones(mala)


def test_version_1738_en_todos_los_sitios_1737():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 45)
    actual = (ROOT / 'VERSION').read_text().strip(); assert f"'{actual}'" in (ROOT / 'core/version.py').read_text()
    assert f'"{actual}"' in (ROOT / 'installer/MATEO.iss').read_text()
    demo = (ROOT / 'ui/react/src/lib/demoState.js').read_text()
    assert f'{actual} · demo' in demo
    assert '1.7.45' in (ROOT / 'CHANGELOG.md').read_text()
