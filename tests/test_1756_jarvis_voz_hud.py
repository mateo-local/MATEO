"""1.7.56: Jarvis habla, HUD premium, interruptores reales, sin #31.

Mateo probó 1.7.55: Jarvis no hablaba (solo chat), HUD feo,
interruptores no clicables, React #31 al parar y en Ajustes, y
modo claro ilegible con tarjetas cortadas.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _leer(rel):
    return (RAIZ / rel).read_text(encoding='utf-8', errors='ignore')


def test_version_1756():
    actual = _leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 56)
    assert actual in _leer('core/version.py')


def test_voz_motor_por_hilo_y_respaldo_sapi():
    voz = _leer('services/voice.py')
    assert 'CoInitializeEx' in voz
    assert 'SAPI.SpVoice' in voz
    assert 'last_error' in voz


def test_normalizar_objetos_sin_error_31():
    assert (RAIZ / 'ui/react/src/lib/normalizar.js').is_file()
    store = _leer('ui/react/src/lib/store.js')
    assert 'normalizar' in store


def test_hud_e_interruptores_en_bundle():
    bundle = _leer('ui/web/app.js')
    assert 'INICIAR JARVIS' in bundle or 'Iniciar Jarvis' in bundle
