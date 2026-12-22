"""1.7.52: Herramientas y Memoria en pantalla aparte, como la imagen Nexo."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def leer(ruta):
    return (RAIZ / ruta).read_text(encoding='utf-8')


def test_version_1752():
    actual = leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 52)
    assert f"'{actual}'" in leer('core/version.py')
    assert f'"{actual}"' in leer('installer/MATEO.iss')
    assert f'{actual} · demo' in leer('ui/react/src/lib/demoState.js')
    assert '1.7.52' in leer('CHANGELOG.md')


def test_pagina_propia_y_menu_lateral():
    pagina = leer('ui/react/src/pages/Tools.jsx')
    for texto in ('Herramientas', 'y Memoria', 'Memoria local', '100 % local'):
        assert texto in pagina
    sidebar = leer('ui/react/src/components/Sidebar.jsx')
    assert "{ id: 'tools', icono: 'wrench', texto: 'Herramientas' }" in sidebar
    app = leer('ui/react/src/App.jsx')
    assert "page === 'tools'" in app and '<Tools data={data} />' in app
    paleta = leer('ui/react/src/components/CommandPalette.jsx')
    assert "Ir a Herramientas y Memoria" in paleta


def test_bienvenida_ya_no_duplica_la_seccion():
    welcome = leer('ui/react/src/components/Welcome.jsx')
    assert 'tools-memory' not in welcome
    assert 'Memoria local' not in welcome
    # Las píldoras rápidas siguen, pero precargan en vez de enviar a medias.
    for texto in ('Resumir', 'Traducir', 'Ideas'):
        assert texto in welcome
    assert 'usarHerramienta' in welcome
    assert "onSugerencia('Resume" not in welcome


def test_herramientas_reales():
    pagina = leer('ui/react/src/pages/Tools.jsx')
    for texto in ('Resumir', 'Traducir', 'Ideas',
                  'Investigar a fondo', 'Developer', 'Imágenes'):
        assert texto in pagina
    # Resumir/Traducir/Ideas precargan el compositor; el resto navega.
    assert pagina.count('usarHerramienta') >= 3
    for destino in ("setPage('research')", "setPage('developer')",
                    "setPage('images')"):
        assert destino in pagina
    store = leer('ui/react/src/lib/store.js')
    assert 'usarHerramienta' in store and 'textoPendiente' in store
    composer = leer('ui/react/src/components/Composer.jsx')
    assert 'textoPendiente' in composer


def test_memoria_real_por_el_puente_existente():
    pagina = leer('ui/react/src/pages/Tools.jsx')
    # Lee el estado real y usa los slots que ya existían en el backend.
    assert 'data?.memories' in pagina
    for metodo in ('bridge.addMemory', 'bridge.editMemory',
                   'bridge.deleteMemory'):
        assert metodo in pagina
    backend = leer('ui/webstudio.py')
    for slot in ('def addMemory', 'def editMemory', 'def deleteMemory'):
        assert slot in backend
    # Honestidad: demo etiquetado y vacío real sin inventar recuerdos.
    assert 'Modo demostración' in pagina
    assert 'Todavía no hay recuerdos guardados' in pagina
    # En demo, añadir/editar/borrar también funciona (copia mutable).
    puente = leer('ui/react/src/lib/bridge.js')
    for caso in ("case 'addMemory'", "case 'editMemory'",
                 "case 'deleteMemory'"):
        assert caso in puente


def test_diseno_nexo_sin_degradados_e_iconos_lucide():
    css = leer('ui/react/src/styles/app.css').lower()
    assert '1.7.52' in css
    for color in ('#0a0d14', '#00e5ff', '#f5c451'):
        assert color in css
    assert 'linear-gradient' not in css
    assert 'radial-gradient' not in css
    iconos = leer('ui/react/src/components/Icon.jsx')
    for nombre in ('Wrench', 'Languages', 'Lightbulb', 'Brain'):
        assert nombre in iconos
    assert "from 'lucide-react'" in iconos
