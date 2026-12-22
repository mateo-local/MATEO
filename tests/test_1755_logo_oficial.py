"""1.7.55: logo oficial aprobado por Mateo (M cian/dorado, anillo Jarvis).

El logo va como icono .ico multi-tamaño del exe Windows, favicon,
marca en sidebar/bienvenida, icono de ventana y de bandeja.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def leer(ruta):
    return (RAIZ / ruta).read_text(encoding='utf-8')


def test_version_1755():
    actual = leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 55)
    assert f"'{actual}'" in leer('core/version.py')
    assert f'"{actual}"' in leer('installer/MATEO.iss')
    assert f'{actual} · demo' in leer('ui/react/src/lib/demoState.js')
    assert '1.7.55' in leer('CHANGELOG.md')


def test_logo_archivos_y_tamanos():
    from PIL import Image
    ico = Image.open(RAIZ / 'installer/MATEO.ico')
    tamanos = {s[0] for s in ico.info.get('sizes', [])}
    assert {16, 24, 32, 48, 64, 128, 256} <= tamanos
    assert Image.open(RAIZ / 'assets/logo.png').size == (512, 512)
    assert Image.open(RAIZ / 'ui/react/src/assets/logo.png').size == (256, 256)
    assert Image.open(RAIZ / 'ui/react/public/favicon.png').size == (64, 64)
    # El spec sigue apuntando al .ico del exe.
    assert 'installer\\\\MATEO.ico' in leer('MATEO.spec')


def test_logo_en_la_app():
    assert 'favicon.png' in leer('ui/react/index.html')
    sidebar = leer('ui/react/src/components/Sidebar.jsx')
    assert "from '../assets/logo.png'" in sidebar
    assert 'brand-logo' in sidebar
    bienvenida = leer('ui/react/src/components/Welcome.jsx')
    assert "from '../assets/logo.png'" in bienvenida
    assert 'hero-logo' in bienvenida
    css = leer('ui/react/src/styles/app.css').lower()
    assert '1.7.55' in css
    assert '.brand-logo' in css and '.hero-logo' in css
    assert 'linear-gradient' not in css
    webstudio = leer('ui/webstudio.py')
    assert "assets' / 'logo.png'" in webstudio
    assert 'setWindowIcon' in webstudio
