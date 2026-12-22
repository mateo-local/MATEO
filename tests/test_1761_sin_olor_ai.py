"""1.7.61: diseño «Sin olor a AI» v2 redondeado y sin modo blanco.

Mateo aprobó en Figma la v2 redondeada (negro cálido, dorado suave,
cápsulas/pastillas, jerarquía editorial) y ordenó quitar el modo
blanco y checar que no hubiera letras encimadas ni cortes.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _leer(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


def test_diseno_calido_dorado_redondeado():
    css = _leer('ui/react/src/styles/app.css')
    assert '1.7.61' in css and 'Sin olor a AI' in css
    for token in ('--bg: #14100c', '--accent: #e3c07f',
                  '--font-display: Georgia', '--estado: #67e8f9'):
        assert token in css, token
    # Compositor cápsula, controles pastilla, serif editorial.
    assert 'border-radius: 30px' in css
    assert '.composer' in css and 'var(--r-pill)' in css
    assert 'font-family: var(--font-display)' in css
    # Cero degradados, cristal ni brillos.
    assert 'linear-gradient' not in css
    assert 'radial-gradient' not in css
    assert 'backdrop-filter' not in css


def test_sin_modo_blanco_en_ningun_sitio():
    css = _leer('ui/react/src/styles/app.css')
    assert ":root[data-theme='light']" not in css
    store = _leer('ui/react/src/lib/store.js')
    assert "theme: 'dark'" in store
    assert "setTheme('light')" not in store
    assert 'removeItem' in store and 'mateoTema' in store  # migración
    for rel in ('ui/react/src/App.jsx',
                'ui/react/src/components/Topbar.jsx',
                'ui/react/src/components/CommandPalette.jsx',
                'ui/react/src/pages/Settings.jsx'):
        texto = _leer(rel)
        assert "setTheme('light')" not in texto, rel
        assert 'Cambiar a claro' not in texto, rel
    ajustes = _leer('ui/react/src/pages/Settings.jsx')
    assert 'Oscuro cálido, como Jarvis. Sin modo blanco' in ajustes
    webstudio = _leer('ui/webstudio.py')
    assert "'light':" not in webstudio
    assert "return 'dark'" in webstudio


def test_jarvis_topografia_intacto_y_sin_doxeo():
    jsx = _leer('ui/react/src/pages/VoiceChat.jsx')
    assert 'jarvis-topografia' in jsx and '100% LOCAL' in jsx
    assert 'Aguascalientes' not in jsx
    assert not re.search(r'-?\d{2}\.\d{4}', jsx)


def test_version_1761_consistente():
    actual = _leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 61)
    assert f"'{actual}'" in _leer('core/version.py')
    assert f'"{actual}"' in _leer('installer/MATEO.iss')
    assert f'{actual} · demo' in _leer('ui/react/src/lib/demoState.js')
    assert '1.7.61' in _leer('CHANGELOG.md')
    assert 'sin modo blanco' in _leer('CHANGELOG.md').lower()
