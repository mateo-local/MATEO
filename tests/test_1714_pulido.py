"""Pruebas del pulido de diseño 1.7.14 (solo presentación).

Nada funcional: estas pruebas atan que el cambio de tema cruce de color, que
los hovers se vean, que los botones planos tengan estado presionado, que los
estados vacíos usen la pieza `.vacio` y que el onboarding escalone sus pasos.
Si alguna falla, el cambio de diseño se revierte en vez de parcharse.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'ui' / 'react' / 'src'
CSS = (SRC / 'styles' / 'app.css').read_text(encoding='utf-8')


def test_el_cambio_de_tema_cruza_de_color():
    """Antes el claro↔oscuro cambiaba de golpe. `body` y las superficies sin
    transición propia animan `background-color` (y borde y texto) en
    --t-base con la curva de siempre."""
    assert 'transition: background-color var(--t-base) var(--ease), color var(--t-base) var(--ease);' in CSS, \
        'body no cruza de color al cambiar de tema'
    for superficie in ('.sidebar', '.topbar', '.dock', '.page', '.card',
                       '.bubble-user', '.onb-card', '.palette', '.toast',
                       '.model-pill', '.nav-pill'):
        assert superficie in CSS, f'falta la superficie {superficie} en el estilo'
    grupo = re.search(r'16\.1 Transición de tema\.(.*?)\n\}', CSS, re.S).group(1)
    assert 'background-color var(--t-base) var(--ease)' in grupo


def test_los_hovers_tienen_fondo_visible():
    """La navegación y las filas de chat solo cambiaban de color al pasar el
    ratón. Ahora toman fondo, igual que los ítems de la paleta y la píldora
    del modelo toma borde."""
    assert re.search(r'\.nav:hover \{[^}]*background: var\(--glass-1\)', CSS), \
        'la navegación no toma fondo al pasar el ratón'
    assert re.search(r'\.chat-row:hover \{[^}]*background: var\(--glass-1\)', CSS), \
        'las filas de chat no toman fondo al pasar el ratón'
    assert '.palette-item:hover' in CSS, 'los ítems de la paleta no tienen hover'
    assert '.model-pill:hover' in CSS, 'la píldora del modelo no tiene hover'
    assert re.search(r'\.bubble a:hover \{[^}]*text-decoration-thickness: 2px', CSS), \
        'los enlaces no engrosan el subrayado al pasar el ratón'


def test_los_botones_planos_tienen_estado_presionado():
    """Los botones que usan las primitivas con `whileTap` ya se encogían al
    pulsar. Los planos (`.btn`, `.chip`, `.icon-btn`, `.tool-btn`, `.send`)
    no tenían nada: ahora escalan, y el pomo del interruptor crece."""
    for selector in ('.btn:active', '.chip:active', '.icon-btn:active',
                     '.tool-btn:active', '.send:active'):
        assert selector in CSS, f'falta el estado presionado {selector}'
        assert re.search(re.escape(selector) + r'[^{]*\{[^}]*scale\(', CSS), \
            f'{selector} no escala al pulsar'
    assert '.switch:active i { scale: 1.15; }' in CSS, \
        'el pomo del interruptor no crece al pulsarlo'


def test_el_estado_vacio_existe_y_se_usa():
    """Modelos sin resultados y Papelera vacía eran una línea gris. Ahora
    usan la pieza `.vacio`: icono en círculo, título y ayuda, centrados."""
    for selector in ('.vacio {', '.vacio .vacio-ico {', '.vacio b {', '.vacio p {'):
        assert selector in CSS, f'falta el estilo {selector}'
    modelos = (SRC / 'pages' / 'Models.jsx').read_text(encoding='utf-8')
    assert 'className="vacio"' in modelos, 'Modelos no usa el estado vacío'
    assert 'Sin resultados en esta categoría' in modelos
    papelera = (SRC / 'pages' / 'Trash.jsx').read_text(encoding='utf-8')
    assert 'className="card vacio"' in papelera, 'Papelera no usa el estado vacío'
    assert 'Papelera vacía' in papelera


def test_el_foco_en_filas_va_por_dentro():
    """El anillo de foco global lleva `outline-offset: 2px`; en las filas a
    todo lo ancho se recortaba contra el borde de la barra lateral. Ahora va
    por dentro."""
    assert '.nav:focus-visible, .chat-row:focus-visible { outline-offset: -2px; }' in CSS


def test_sin_degradados_ni_blur():
    """El estilo plano tipo ChatGPT no admite degradados ni cristal. La
    sección 16 solo añade transiciones de color y la pieza de vacío."""
    assert 'linear-gradient' not in CSS, 'queda un degradado en el estilo'
    assert 'radial-gradient' not in CSS, 'queda un degradado radial en el estilo'
    assert 'backdrop-filter' not in CSS, 'queda un backdrop-filter en el estilo'


def test_sin_modo_blanco_ni_tokens_claros():
    """1.7.61: fuera el modo blanco; --faint cálido con contraste AA."""
    assert ":root[data-theme='light']" not in CSS
    oscuro = re.search(r':root\s*\{(.*?)\}', CSS, re.S).group(1)
    assert '--faint: #a08e6f;' in oscuro


def test_el_onboarding_escalona_sus_pasos():
    """Los tres pasos de «Bienvenido a MATEO» aparecían a la vez. Ahora
    entran escalonados con la variante compartida `hijoEscalonado`."""
    onboarding = (SRC / 'pages' / 'Onboarding.jsx').read_text(encoding='utf-8')
    assert 'hijoEscalonado' in onboarding, 'el onboarding no usa hijoEscalonado'
    assert 'staggerChildren' in onboarding, 'los pasos no se escalonan'
    assert onboarding.count('variants={hijoEscalonado}') == 3, \
        'los tres pasos tienen que entrar escalonados'
