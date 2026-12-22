"""1.7.50: cero errores visibles (foto real de Mateo en su PC)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def leer(p):
    return (ROOT / p).read_text(encoding='utf-8')


def test_version_1750():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 50)
    actual = leer('VERSION').strip()
    assert f"'{actual}'" in leer('core/version.py')
    assert f'"{actual}"' in leer('installer/MATEO.iss')
    assert f'{actual} · demo' in leer('ui/react/src/lib/demoState.js')
    assert '1.7.50' in leer('CHANGELOG.md')


def test_app_real_nunca_cae_en_demo():
    bridge = leer('ui/react/src/lib/bridge.js')
    assert 'QtWebEngine' in bridge
    assert 'errorPuente' in bridge
    assert 'esperarTransporteQt' in bridge
    # El demo solo se devuelve fuera de Qt.
    assert bridge.index('if (!esQtWebEngine())') < bridge.index('return demoState')
    store = leer('ui/react/src/lib/store.js')
    assert 'errorPuente' in store
    app = leer('ui/react/src/App.jsx')
    assert 'No se pudo conectar con el motor local' in app
    assert 'Reintentar' in app


def test_sin_cajas_vacias_ni_guiones():
    vc = leer('ui/react/src/pages/VoiceChat.jsx')
    assert "'—'" not in vc
    assert 'Sin turnos todavía' in vc
    assert 'Sin comprobar' in vc


def test_escena_cabe_y_paginas_empiezan_arriba():
    css = leer('ui/react/src/styles/app.css')
    assert '1.7.50' in css
    assert '@media (max-height: 860px)' in css
    assert '.mas-abajo { position: static; }' in css
    app = leer('ui/react/src/App.jsx')
    assert "el.scrollTop = 0" in app
