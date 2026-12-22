"""1.7.48: diseño premium proceso tipo Figma (mockup -> implementación)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def leer(p):
    return (ROOT / p).read_text(encoding='utf-8')


def test_version_1748():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 48)
    actual = leer('VERSION').strip()
    assert f"'{actual}'" in leer('core/version.py')
    assert f'"{actual}"' in leer('installer/MATEO.iss')
    assert f'{actual} · demo' in leer('ui/react/src/lib/demoState.js')
    assert '1.7.48' in leer('CHANGELOG.md')


def test_tokens_premium_sin_neon():
    css = leer('ui/react/src/styles/app.css')
    # Nexo (1.7.51) sustituyó los tokens esmeralda de 1.7.48:
    # obsidiana, cian eléctrico y cristal translúcido sólido.
    assert '--bg: #14100c;' in css  # 1.7.61 negro cálido sin olor a AI
    assert '--brand: #e3c07f;' in css  # 1.7.61 dorado manda
    assert '--glass-1: #1d1812;' in css
    assert '--glass-3: #171310;' in css
    # ni el verde neón viejo ni el esmeralda son ya el acento
    assert '--brand: #53fc18;' not in css
    assert '--brand: #2fbf71;' not in css


def test_capa_premium_fiel_al_mockup():
    css = leer('ui/react/src/styles/app.css')
    assert '1.7.48 · Diseño premium (proceso tipo Figma)' in css
    assert 'border-radius: 26px' in css          # composer flotante
    assert 'border-radius: 20px 20px 6px 20px' in css  # burbuja con cola
    assert ".nav[data-active='true']::before" in css    # barra de acento
    assert 'translateY(-2px)' in css             # hover tarjetas modelos
    # sin degradados morado/azul en la capa nueva
    capa = css.split('1.7.48 · Diseño premium')[1]
    assert 'linear-gradient' not in capa
    assert 'purple' not in capa and '#8b5cf6' not in capa


def test_iconos_lucide_reales():
    pkg = leer('ui/react/package.json')
    assert 'lucide-react' in pkg
