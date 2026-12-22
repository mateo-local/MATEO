"""Pruebas del aviso de crash (MATEO 1.4.5, arreglo 1).

El aviso salía en cada arranque para siempre: se mostraba si `crashes.log`
tenía algo y nada lo limpiaba jamás. El único crash registrado era un
`ImportError: libEGL.so.1` ya resuelto.

La solución elegida (opción b del encargo) es avisar solo si el último crash
es más reciente que el último apagado limpio, con un marcador que escribe
`Backend.close()`. No se eligió borrar `crashes.log` tras un arranque limpio
(opción a) porque el propio aviso invita a generar un informe de diagnóstico
y ese informe incluye los fallos recientes: borrar el registro le quitaría
la evidencia al usuario antes de que pueda adjuntarla.
"""
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from core import diagnostics

ROOT = Path(__file__).resolve().parents[1]
PY = (ROOT / 'ui' / 'webstudio.py').read_text(encoding='utf-8')


def _escribir_crash(ruta, cuando, mensaje='ValueError: fallo de prueba'):
    """Añade una entrada al registro con el formato de `_write_crash`."""
    cabecera = f'--- {cuando.isoformat(timespec="seconds")} · MATEO 1.4.4 · hilo: principal\n'
    with open(ruta, 'a', encoding='utf-8') as handle:
        handle.write(cabecera + mensaje + '\n\n')


@pytest.fixture
def datos(tmp_path, monkeypatch):
    """Carpeta de datos aislada: el registro y el marcador viven en ella."""
    monkeypatch.setattr('core.config.DATA', tmp_path)
    return tmp_path


def test_sin_registro_no_hay_aviso(datos):
    assert diagnostics.has_unacknowledged_crash() is False


def test_crash_sin_apagado_limpio_si_hay_aviso(datos):
    _escribir_crash(datos / 'crashes.log', datetime.now() - timedelta(hours=1))
    assert diagnostics.has_unacknowledged_crash() is True


def test_crash_viejo_mas_apagado_limpio_no_hay_aviso(datos):
    """El caso que motivó el arreglo: crash viejo y un arranque limpio
    después (que dejó su marca al cerrarse) → el aviso no vuelve a salir."""
    _escribir_crash(datos / 'crashes.log', datetime.now() - timedelta(days=2))
    diagnostics.record_clean_shutdown()
    assert diagnostics.has_unacknowledged_crash() is False


def test_crash_reciente_sin_apagado_posterior_si_hay_aviso(datos):
    diagnostics.record_clean_shutdown()
    _escribir_crash(datos / 'crashes.log', datetime.now())
    assert diagnostics.has_unacknowledged_crash() is True


def test_crash_nuevo_tras_apagado_limpio_vuelve_a_avisar(datos):
    """Un crash viejo ya reconocido no silencia un crash nuevo."""
    _escribir_crash(datos / 'crashes.log', datetime.now() - timedelta(days=2))
    diagnostics.record_clean_shutdown()
    assert diagnostics.has_unacknowledged_crash() is False
    _escribir_crash(datos / 'crashes.log', datetime.now())
    assert diagnostics.has_unacknowledged_crash() is True


def test_marcador_corrupto_avisa_por_seguridad(datos):
    """Si no se puede leer la marca de apagado limpio, no se puede descartar
    que el crash sea de la sesión anterior: se avisa."""
    _escribir_crash(datos / 'crashes.log', datetime.now() - timedelta(days=1))
    (datos / 'apagado_limpio.txt').write_text('esto no es una fecha', encoding='utf-8')
    assert diagnostics.has_unacknowledged_crash() is True


def test_registro_sin_fecha_legible_no_avisa(datos):
    (datos / 'crashes.log').write_text('--- basura sin fecha\ntraza\n\n', encoding='utf-8')
    assert diagnostics.last_crash_time() is None
    assert diagnostics.has_unacknowledged_crash() is False


def test_record_clean_shutdown_escribe_fecha_legible(datos):
    diagnostics.record_clean_shutdown()
    texto = (datos / 'apagado_limpio.txt').read_text(encoding='utf-8').strip()
    fecha = datetime.fromisoformat(texto)
    assert abs((datetime.now() - fecha).total_seconds()) < 60


def test_record_clean_shutdown_nunca_lanza(monkeypatch):
    """Si no se puede escribir la marca, el cierre no puede romperse por eso:
    lo peor que pasa es un aviso de crash de más en el próximo arranque."""
    def boom():
        raise OSError('disco lleno')
    monkeypatch.setattr(diagnostics, 'clean_shutdown_path', boom)
    diagnostics.record_clean_shutdown()  # no debe lanzar


def test_last_crash_time_devuelve_el_mas_reciente(datos):
    viejo = datetime.now() - timedelta(days=3)
    nuevo = datetime.now() - timedelta(hours=1)
    _escribir_crash(datos / 'crashes.log', viejo)
    _escribir_crash(datos / 'crashes.log', nuevo)
    # La cabecera del registro tiene precisión de segundos.
    assert diagnostics.last_crash_time() == nuevo.replace(microsecond=0)


# ------------------------------------------------------- cableado en la UI
def test_initialize_usa_el_aviso_reconocido_y_no_read_crashes():
    """`initialize()` ya no mira si el registro tiene algo, sino si el crash
    está sin reconocer."""
    assert 'has_unacknowledged_crash' in PY
    assert 'read_crashes(limit=1)' not in PY


def test_close_registra_el_apagado_limpio():
    """`Backend.close()` (desde `Window.closeEvent`) deja la marca."""
    assert 'record_clean_shutdown' in PY
    assert re.search(r'def close\(self\):.*?record_clean_shutdown', PY, re.S)
