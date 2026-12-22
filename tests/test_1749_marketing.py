"""1.7.49: aspecto marketing vendible (mockup -> implementación fiel)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def leer(p):
    return (ROOT / p).read_text(encoding='utf-8')


def test_version_1749():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 49)
    actual = leer('VERSION').strip()
    assert f"'{actual}'" in leer('core/version.py')
    assert f'"{actual}"' in leer('installer/MATEO.iss')
    assert f'{actual} · demo' in leer('ui/react/src/lib/demoState.js')
    assert '1.7.49' in leer('CHANGELOG.md')


def test_hero_marketing_honesto():
    welcome = leer('ui/react/src/components/Welcome.jsx')
    assert 'Tu IA. Tu PC.' in welcome
    assert 'Tus reglas.' in welcome
    assert 'hero-stats' in welcome
    for prueba in ('100 % local', '0 cuentas', 'Jarvis', 'Ojo del mundo'):
        assert prueba in welcome


def test_capa_marketing_sin_degradados():
    css = leer('ui/react/src/styles/app.css')
    assert '1.7.49 · Aspecto marketing' in css
    capa = css.split('1.7.49 · Aspecto marketing')[1]
    assert 'gradient' not in capa
    assert 'backdrop-filter' not in capa
    assert '.welcome::before' in capa          # halo de anillos sólidos
    assert 'clamp(42px, 5vw, 64px)' in capa  # tipografía protagonista
    assert '.hero-stat' in capa
    assert "content: '→'" in capa              # flecha microdetalle
    assert 'prefers-reduced-motion' in capa


def test_iconos_lucide_reales():
    assert 'lucide-react' in leer('ui/react/package.json')
