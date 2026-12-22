"""1.7.54: bienvenida limpia, sin tarjetas cortadas.

Mateo vio en la captura de la 1.7.53 que abajo del chat se alcanzaban
a ver unas tarjetas cortadas tras el compositor (las sugerencias
«Crear algo / Resolver / Entender», que a 720p no cabían completas) y
pidió quitarlas. No tiene su PC a disposición: depende de las
capturas, así que la bienvenida debe verse limpia y completa.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def leer(ruta):
    return (RAIZ / ruta).read_text(encoding='utf-8')


def test_version_1754():
    actual = leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 54)
    assert f"'{actual}'" in leer('core/version.py')
    assert f'"{actual}"' in leer('installer/MATEO.iss')
    assert f'{actual} · demo' in leer('ui/react/src/lib/demoState.js')
    assert '1.7.54' in leer('CHANGELOG.md')


def test_sin_tarjetas_de_sugerencias():
    bienvenida = leer('ui/react/src/components/Welcome.jsx')
    # Las tarjetas cortadas ya no existen en la bienvenida.
    assert 'suggests' not in bienvenida
    assert 'SUGERENCIAS' not in bienvenida
    for titulo in ('Crear algo', 'Resolver', 'Entender'):
        assert titulo not in bienvenida
    # Ni la prop muerta que las alimentaba.
    assert 'onSugerencia' not in bienvenida
    chat = leer('ui/react/src/components/Chat.jsx')
    assert '<Welcome />' in chat
    assert 'onSugerencia' not in chat


def test_bienvenida_completa_y_limpia():
    bienvenida = leer('ui/react/src/components/Welcome.jsx')
    # Lo que sí queda: hero, prueba honesta y píldoras reales.
    for texto in ('Tu IA. Tu PC.', 'Tus reglas.', '100 % local',
                  '0 cuentas', 'Jarvis', 'Ojo del mundo',
                  'Resumir', 'Traducir', 'Ideas'):
        assert texto in bienvenida
    css = leer('ui/react/src/styles/app.css').lower()
    assert '1.7.54' in css
    # Aire abajo: las píldoras no quedan pegadas al compositor.
    assert '.welcome { padding-bottom: 30px; }' in css
    # Diseño Nexo intacto, cero degradados.
    for color in ('#0a0d14', '#00e5ff', '#f5c451'):
        assert color in css
    assert 'linear-gradient' not in css
    assert 'radial-gradient' not in css
