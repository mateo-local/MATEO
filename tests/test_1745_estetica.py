"""1.7.45: pulido estético aprobado por Mateo.

HUD que cabe completo (botón no cortado), telemetría sin guiones,
mapa más grande, chat con vida flat y Modelos/Ajustes compactos.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def leer(ruta):
    return (ROOT / ruta).read_text(encoding='utf-8')


def test_version_1745():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 48)
    actual = leer('VERSION').strip()
    assert f"'{actual}'" in leer('core/version.py')
    assert f'"{actual}"' in leer('installer/MATEO.iss')
    assert f'{actual} · demo' in leer('ui/react/src/lib/demoState.js')
    assert '1.7.48' in leer('CHANGELOG.md')


def test_telemetria_sin_guiones():
    voz = leer('ui/react/src/pages/VoiceChat.jsx')
    assert 'jarvis-tele-vacia' in voz
    assert 'Sin lecturas todavía' in voz
    # Filas solo con dato real (sin batería inventada en escritorio).
    assert "esNumero(t.bateria)" in voz
    assert "esNumero(t.cpu)" in voz


def test_hud_cabe_y_mapa_grande():
    css = leer('ui/react/src/styles/app.css')
    assert '[1.7.45]' in css
    assert '348px minmax(0, 1fr) 318px' in css
    assert 'min(38vh, 440px, 92%)' in css
    assert '.jarvis-mapa-svg text' in css


def test_chat_con_vida_flat():
    css = leer('ui/react/src/styles/app.css')
    assert '.composer:focus-within' in css
    # Nexo (1.7.51) sustituyó el borde esmeralda por cian.
    assert '.bubble-user { border: 1px solid rgba(0, 229, 255' in css


def test_modelos_ajustes_compactos():
    css = leer('ui/react/src/styles/app.css')
    assert '-webkit-line-clamp: 2' in css
    assert '.catalog-card { padding: 16px 18px; }' in css
