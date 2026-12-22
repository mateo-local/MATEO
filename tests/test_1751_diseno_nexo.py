"""1.7.51: diseño Nexo adaptado a MATEO en PC."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def leer(ruta):
    return (RAIZ / ruta).read_text(encoding='utf-8')


def test_version_1751():
    assert tuple(map(int, leer('VERSION').strip().split('.'))) >= (1, 7, 51)
    assert '1.7.51' in leer('CHANGELOG.md')


def test_colores_nexo_exactos():
    css = leer('ui/react/src/styles/app.css').lower()
    for color in ('#0a0d14', '#00e5ff', '#f5c451'):
        assert color in css
    assert '1.7.51' in css
    assert 'linear-gradient' not in css
    assert 'radial-gradient' not in css


def test_chat_pills_y_herramientas_memoria():
    welcome = leer('ui/react/src/components/Welcome.jsx')
    # 1.7.52: Herramientas y Memoria se mudó a su propia pantalla;
    # en la bienvenida quedan las píldoras rápidas.
    for texto in ('Resumir', 'Traducir', 'Ideas', 'quick-pill'):
        assert texto in welcome
    assert 'tools-memory' not in welcome
    # Marca MATEO intacta: Nexo es la referencia de diseño, no el nombre.
    assert 'MATEO · espacio privado' in welcome


def test_jarvis_anillos_cian_dorado():
    css = leer('ui/react/src/styles/app.css')
    assert '.jarvis-arco-a' in css and '#00e5ff' in css.lower()
    assert '.jarvis-arco-b' in css and '#f5c451' in css.lower()
    assert '.jarvis-waveform-barras' in css
