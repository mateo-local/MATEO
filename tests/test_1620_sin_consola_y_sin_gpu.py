"""MATEO 1.6.20: GPU apagada por defecto y arranque sin consola.

1. Mateo grabó su PC con la 1.6.19: la vista web pinta rectángulos negros
   y tarjetas cortadas a la mitad, y el HUD de NVIDIA se superpone. Causa:
   QtWebEngine con composición GPU en su RTX 5060. El arreglo ya existía
   en `_configure_webengine()` pero era opt-in con MATEO_SIN_GPU=1, que
   Mateo nunca puso. Desde 1.6.20 la GPU está apagada por defecto.
2. `ejecutar.bat` lanzaba python.exe en primer plano y la ventana negra de
   cmd.exe se quedaba abierta todo el rato. Ahora usa pythonw.exe con
   `start`, sin consola.

1.6.22 cambió el valor por defecto: con la GPU apagada la app se puso
lenta en su PC (el blur pasa a CPU) y el HUD de NVIDIA siguió saliendo,
así que el HUD no viene del uso de GPU. Ahora la GPU está encendida por
defecto con solo `--disable-direct-composition` (la ruta que el overlay
de NVIDIA engancha); MATEO_SIN_GPU=1 sigue apagándola del todo.

Todo con archivos locales: nada descarga modelos ni llama al motor.
"""
import os
from pathlib import Path

import pytest

import ui.webstudio as webstudio

RAIZ = Path(__file__).resolve().parents[1]
FLAGS = ('--disable-gpu', '--disable-gpu-compositing')


@pytest.fixture(autouse=True)
def _entorno_limpio(monkeypatch):
    """Cada test parte sin variables de GPU ni flags heredados."""
    for var in ('MATEO_CON_GPU', 'MATEO_SIN_GPU', 'QTWEBENGINE_CHROMIUM_FLAGS'):
        monkeypatch.delenv(var, raising=False)
    yield


def test_por_defecto_enciende_la_gpu_con_direct_composition_desactivada():
    """1.6.22: por defecto la GPU está encendida (nada de --disable-gpu)
    y solo se desactiva DirectComposition, el arreglo ligero contra los
    rectángulos negros."""
    webstudio._configure_webengine()
    flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '').split()
    for flag in FLAGS:
        assert flag not in flags, f'{flag} no debería añadirse por defecto'
    assert '--disable-direct-composition' in flags


def test_por_defecto_no_duplica_direct_composition_si_se_llama_dos_veces():
    webstudio._configure_webengine()
    webstudio._configure_webengine()
    flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '').split()
    assert flags.count('--disable-direct-composition') == 1
    for flag in FLAGS:
        assert flag not in flags


def test_con_gpu_quita_todos_los_arreglos(monkeypatch):
    """MATEO_CON_GPU=1: GPU sin ningún arreglo; quita los flags
    desactivadores y --disable-direct-composition, y conserva los demás."""
    monkeypatch.setenv('MATEO_CON_GPU', '1')
    monkeypatch.setenv('QTWEBENGINE_CHROMIUM_FLAGS',
                       '--disable-gpu --disable-gpu-compositing '
                       '--disable-direct-composition --otro-flag')
    webstudio._configure_webengine()
    flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '').split()
    for flag in FLAGS + ('--disable-direct-composition',):
        assert flag not in flags, f'{flag} debería quitarse con MATEO_CON_GPU=1'
    assert '--otro-flag' in flags


def test_sin_gpu_sigue_apagando_la_gpu(monkeypatch):
    monkeypatch.setenv('MATEO_SIN_GPU', '1')
    webstudio._configure_webengine()
    flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '').split()
    for flag in FLAGS:
        assert flag in flags, f'falta {flag} con MATEO_SIN_GPU=1'


def test_sin_gpu_tiene_prioridad_sobre_con_gpu(monkeypatch):
    monkeypatch.setenv('MATEO_CON_GPU', '1')
    monkeypatch.setenv('MATEO_SIN_GPU', '1')
    webstudio._configure_webengine()
    flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '').split()
    for flag in FLAGS:
        assert flag in flags, f'{flag} debería añadirse si MATEO_SIN_GPU=1 manda'


def test_los_flags_existentes_se_conservan(monkeypatch):
    """Por defecto los flags heredados que no son de GPU se conservan y
    solo se añade --disable-direct-composition."""
    monkeypatch.setenv('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-smooth-scrolling')
    webstudio._configure_webengine()
    flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '').split()
    assert '--disable-smooth-scrolling' in flags
    assert '--disable-direct-composition' in flags
    for flag in FLAGS:
        assert flag not in flags


def test_por_defecto_normaliza_direct_composition_heredada_duplicada(monkeypatch):
    """1.6.23, H-01 de la auditoría de la 1.6.22: con dos copias heredadas
    de --disable-direct-composition, el resultado trae exactamente una y
    conserva los demás flags; una segunda llamada no duplica."""
    monkeypatch.setenv('QTWEBENGINE_CHROMIUM_FLAGS',
                       '--otro-flag --disable-direct-composition '
                       '--disable-direct-composition')
    webstudio._configure_webengine()
    flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '').split()
    assert flags.count('--disable-direct-composition') == 1
    assert '--otro-flag' in flags
    webstudio._configure_webengine()
    flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '').split()
    assert flags.count('--disable-direct-composition') == 1
    assert '--otro-flag' in flags


def test_sin_gpu_quita_duplicados_heredados(monkeypatch):
    """1.6.22, P3 Bajo de la auditoría de la 1.6.21: con MATEO_SIN_GPU=1
    los flags desactivadores heredados y duplicados quedan una sola vez.
    Desde 1.6.23 también se normaliza --disable-direct-composition."""
    monkeypatch.setenv('MATEO_SIN_GPU', '1')
    monkeypatch.setenv('QTWEBENGINE_CHROMIUM_FLAGS',
                       '--disable-gpu --disable-gpu --disable-gpu-compositing '
                       '--disable-direct-composition --disable-direct-composition')
    webstudio._configure_webengine()
    flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '').split()
    for flag in FLAGS + ('--disable-direct-composition',):
        assert flags.count(flag) == 1, f'{flag} duplicado con MATEO_SIN_GPU=1'


def test_con_gpu_quita_los_flags_desactivadores_heredados(monkeypatch):
    """1.6.21, P3 de la re-auditoría de 1.6.20: con MATEO_CON_GPU=1 los
    flags --disable-gpu y --disable-gpu-compositing heredados en el
    entorno deben ELIMINARSE; si no, pedir la GPU no la volvía a
    encender. Los demás flags heredados se conservan."""
    monkeypatch.setenv('MATEO_CON_GPU', '1')
    monkeypatch.setenv('QTWEBENGINE_CHROMIUM_FLAGS',
                       '--disable-gpu --disable-gpu-compositing --otro-flag')
    webstudio._configure_webengine()
    flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '').split()
    for flag in FLAGS:
        assert flag not in flags, f'{flag} heredado debería quitarse con MATEO_CON_GPU=1'
    assert '--otro-flag' in flags, 'los demás flags heredados se conservan'


def test_ejecutar_bat_arranca_sin_consola_y_conserva_la_comprobacion():
    """`ejecutar.bat` debe lanzar pythonw.exe con `start` (sin ventana de
    cmd) y seguir comprobando la sintaxis de main.py con py_compile antes
    de arrancar. El viejo bloque de errorlevel tras el arranque ya no tiene
    sentido con `start`: debe haber un solo `if errorlevel 1`."""
    bat = (RAIZ / 'ejecutar.bat').read_text(encoding='utf-8')
    assert 'start "" ".venv\\Scripts\\pythonw.exe" main.py' in bat, \
        'ejecutar.bat no arranca con pythonw.exe y start'
    assert '-m py_compile main.py' in bat, 'se perdió la comprobación de sintaxis'
    assert bat.count('if errorlevel 1') == 1, \
        'queda el bloque de errorlevel tras el arranque, que ya no tiene sentido con start'
    lineas = [ln.strip() for ln in bat.splitlines()]
    assert not any(ln == '".venv\\Scripts\\python.exe" main.py' for ln in lineas), \
        'sigue el lanzamiento en primer plano con python.exe'
    assert '--diagnostico' in bat, 'falta la mención al informe de diagnóstico'
