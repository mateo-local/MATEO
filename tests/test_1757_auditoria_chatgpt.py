"""1.7.57: correctiva de la auditoría ChatGPT de la 1.7.56.

Veredicto 1.7.56: NO APROBADA TODAVÍA. P1: el ZIP fuente importaba
``./pages/Tools.jsx`` en App.jsx pero el archivo no iba en el ZIP
(el empaquetador heredaba la lista de la versión anterior y la página
nueva de 1.7.52 nunca se añadió), así que el proyecto React no era
compilable desde el ZIP. Además: ``backdrop-filter`` en la capa nueva
contra la prohibición de 1.7.49, y 13 tests históricos que exigían la
versión exacta vieja o tokens/selectores del diseño esmeralda ya
sustituido por Nexo (1.7.51).

Estos tests fijan la corrección: Tools.jsx existe y es importable,
ningún import relativo de ``ui/react/src`` queda sin resolver, no hay
desenfoque de fondo en el CSS, y la versión es consistente en todos
los archivos que la declaran.
"""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SRC = RAIZ / 'ui' / 'react' / 'src'


def _leer(rel):
    return (RAIZ / rel).read_text(encoding='utf-8', errors='ignore')


def test_version_1757_consistente():
    actual = _leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 57)
    assert f"'{actual}'" in _leer('core/version.py')
    assert f'"{actual}"' in _leer('installer/MATEO.iss')
    assert f'{actual} · demo' in _leer('ui/react/src/lib/demoState.js')
    assert '1.7.57' in _leer('CHANGELOG.md')


def test_tools_jsx_existe_y_se_importa():
    # P1 de la auditoría: la página Herramientas y Memoria (1.7.52)
    # debe existir en el árbol Y viajar en el ZIP fuente.
    tools = SRC / 'pages' / 'Tools.jsx'
    assert tools.is_file()
    assert 'Herramientas y Memoria' in tools.read_text(encoding='utf-8')
    assert "from './pages/Tools.jsx'" in _leer('ui/react/src/App.jsx')


def test_ningun_import_relativo_sin_resolver():
    # Todo import relativo de la UI resuelve a un archivo real: así un
    # ZIP que omita un archivo nuevo se detecta antes de entregar.
    patron = re.compile(r"""(?:from|import)\s+['"](\.[^'"]+)['"]""")
    sin_resolver = []
    for archivo in sorted(SRC.rglob('*')):
        if archivo.suffix not in ('.js', '.jsx'):
            continue
        for destino in patron.findall(archivo.read_text(encoding='utf-8')):
            base = (archivo.parent / destino).resolve()
            candidatos = [base, base.with_suffix('.js'),
                          base.with_suffix('.jsx'), base / 'index.js',
                          base / 'index.jsx']
            if not any(c.is_file() for c in candidatos):
                sin_resolver.append(f'{archivo.name} -> {destino}')
    assert sin_resolver == []


def test_sin_desenfoque_de_fondo():
    css = _leer('ui/react/src/styles/app.css')
    assert 'backdrop-filter' not in css
    # El cristal de Jarvis sigue legible con fondo casi opaco.
    assert 'background: rgba(12, 20, 33, .94);' in css


def test_tokens_nexo_vigentes():
    css = _leer('ui/react/src/styles/app.css')
    assert '--bg: #14100c;' in css  # 1.7.61 negro cálido sin olor a AI
    assert '--brand: #e3c07f;' in css  # 1.7.61 dorado manda
    assert '.bubble-user { border: 1px solid rgba(0, 229, 255' in css
