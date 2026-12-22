"""1.7.53: menú lateral escondido que se abre con botón.

Mateo pidió que no se vean todas las opciones. La barra lateral nace
escondida, se abre/cierra con el botón de panel de la cabecera (también
Ctrl+B, Esc, botón dentro de la barra y paleta de comandos), con
animación suave, y el estado se recuerda en settings.json (lo guarda el
motor: el localStorage por file:// no persiste entre sesiones).
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def leer(ruta):
    return (RAIZ / ruta).read_text(encoding='utf-8')


def test_version_1753():
    actual = leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 53)
    assert f"'{actual}'" in leer('core/version.py')
    assert f'"{actual}"' in leer('installer/MATEO.iss')
    assert f'{actual} · demo' in leer('ui/react/src/lib/demoState.js')
    assert '1.7.53' in leer('CHANGELOG.md')


def test_ajuste_menu_oculto_en_el_motor():
    config = leer('core/config.py')
    # Nace escondido, como pidió Mateo, y se sanea a booleano.
    assert "'menu_oculto':True" in config
    assert "'menu_oculto'" in config.split('merged[key]=bool')[0].rsplit('for key in', 1)[-1]
    backend = leer('ui/webstudio.py')
    # Viaja en el estado y se puede guardar por el puente existente.
    assert "'menu_oculto': bool(self.cfg.get('menu_oculto', True))" in backend
    assert backend.count("'menu_oculto'") >= 3  # estado + permitido + booleano


def test_saneado_de_settings():
    from core.config import DEFAULT, _sanitize

    assert DEFAULT['menu_oculto'] is True
    assert _sanitize({})['menu_oculto'] is True
    assert _sanitize({'menu_oculto': False})['menu_oculto'] is False
    # Un valor raro editado a mano no rompe el arranque.
    assert _sanitize({'menu_oculto': 'sí'})['menu_oculto'] is True
    assert _sanitize({'menu_oculto': 0})['menu_oculto'] is False


def test_boton_en_cabecera_y_atajos():
    topbar = leer('ui/react/src/components/Topbar.jsx')
    # Botón siempre visible (ya no solo móvil), con estado accesible.
    assert 'solo-movil' not in topbar
    assert 'menu-btn' in topbar
    assert "'Abrir menú'" in topbar and "'Esconder menú'" in topbar
    assert 'aria-expanded' in topbar
    assert 'Ctrl+B' in topbar
    app = leer('ui/react/src/App.jsx')
    assert "data-menu={menuOculto ? 'oculto' : 'visible'}" in app
    assert 'acciones.alternarMenu()' in app
    assert "evento.key.toLowerCase() === 'b'" in app
    # Esc esconde el menú abierto sin robarle el gesto a la voz.
    assert 'acciones.setMenuOculto(true)' in app
    sidebar = leer('ui/react/src/components/Sidebar.jsx')
    assert 'onEsconder' in sidebar and 'Esconder menú' in sidebar
    # Escondido de verdad: fuera del foco y del lector de pantalla.
    assert 'aria-hidden={oculto' in sidebar and 'inert={oculto' in sidebar
    paleta = leer('ui/react/src/components/CommandPalette.jsx')
    assert 'Mostrar el menú lateral' in paleta
    assert 'Esconder el menú lateral' in paleta


def test_estado_recordado_por_el_puente():
    store = leer('ui/react/src/lib/store.js')
    assert 'setMenuOculto(oculto)' in store
    assert 'alternarMenu()' in store
    # Optimista al instante + guardado real en settings.json.
    assert "acciones.aplicarAjuste('menu_oculto', oculto)" in store
    assert "bridge.setSetting('menu_oculto', String(oculto))" in store
    # Sin ajuste guardado, escondido por defecto.
    assert 'menu_oculto ?? true' in store
    demo = leer('ui/react/src/lib/demoState.js')
    assert 'menu_oculto: true' in demo
    # En demo, guardar un ajuste no revierte los demás.
    puente = leer('ui/react/src/lib/bridge.js')
    assert 'ajustesDemo' in puente


def test_animacion_suave_y_diseno_nexo():
    css = leer('ui/react/src/styles/app.css').lower()
    assert '1.7.53' in css
    assert ".app[data-menu='oculto']" in css
    assert 'grid-template-columns: 0 minmax(0, 1fr)' in css
    assert 'transform: translatex(-105%)' in css
    assert 'transition: grid-template-columns .34s' in css
    # Solo escritorio: el panel deslizante móvil no se toca.
    assert '@media (min-width: 761px)' in css
    assert 'prefers-reduced-motion' in css
    for color in ('#0a0d14', '#00e5ff', '#f5c451'):
        assert color in css
    assert 'linear-gradient' not in css
    assert 'radial-gradient' not in css
    iconos = leer('ui/react/src/components/Icon.jsx')
    assert 'PanelLeft' in iconos
    assert "from 'lucide-react'" in iconos
