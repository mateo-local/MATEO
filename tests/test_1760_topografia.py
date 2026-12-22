"""1.7.60: Jarvis topografía dorada (propuesta 13 aprobada en Figma).

Mateo aprobó la topografía mejorada y pidió meterla súper futurista:
negro cálido, líneas topográficas doradas vivas reactivas al nivel
real del micrófono, centro ojo/sol, tipografía editorial con texto
real, módulos en línea discreta y controles en menú mínimo. Cero
paneles/tarjetas/anillos HUD en la vista principal y jamás
coordenadas ni ciudad en la UI (privacidad anti-doxeo).
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _leer(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


def test_topografia_viva_reactiva_al_microfono():
    jsx = _leer('ui/react/src/pages/VoiceChat.jsx')
    assert 'function TopografiaJarvis' in jsx
    assert 'jarvis-topografia' in jsx
    # Expansión con nivel real y movimiento distinto por estado.
    assert 'nivelSuave * 0.16' in jsx
    assert "est === 'pensando'" in jsx
    assert 'pulsos.push' in jsx  # pulsos al hablar desde el centro
    assert 'prefers-reduced-motion' in jsx
    # Fuera el diseño anterior genérico.
    assert 'EsferaParticulas' not in jsx
    assert 'PALETA_AURORA' not in jsx
    assert 'jarvis-anillo-aurora' not in jsx


def test_editorial_sin_paneles_y_controles_en_menu():
    jsx = _leer('ui/react/src/pages/VoiceChat.jsx')
    assert 'jarvis-titular' in jsx
    assert 'textoPrincipal' in jsx
    assert 'jarvis-modulos-linea' in jsx
    assert '100% LOCAL' in jsx
    assert 'Controles' in jsx
    assert 'jarvis-controles-abiertos' in jsx
    css = _leer('ui/react/src/styles/app.css')
    assert '.jarvis-topografia' in css
    assert '.jarvis-titular' in css
    assert 'linear-gradient' not in css
    assert 'backdrop-filter' not in css


def test_sin_coordenadas_ni_ciudad_en_jarvis():
    jsx = _leer('ui/react/src/pages/VoiceChat.jsx')
    assert 'Aguascalientes' not in jsx
    # Sin coordenadas tipo 21.8853 / -102.2916 pintadas en la UI.
    assert not re.search(r'-?\d{2}\.\d{4}', jsx)
    assert 'destino.lat' not in jsx
    assert 'destino.lon' not in jsx


def test_version_1760_consistente():
    actual = _leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 60)
    assert f"'{actual}'" in _leer('core/version.py')
    assert f'"{actual}"' in _leer('installer/MATEO.iss')
    assert f'{actual} · demo' in _leer('ui/react/src/lib/demoState.js')
    assert '1.7.60' in _leer('CHANGELOG.md')
    assert 'topografía' in _leer('CHANGELOG.md').lower()
