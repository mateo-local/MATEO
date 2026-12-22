"""1.7.62: correctiva de la auditoría ChatGPT de la 1.7.61.

P2-01 superficies diferenciadas, P2-02 chequeo visual que atrapa
traslapes/cortes, P3-01 evidencia de capturas dentro del ZIP.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
SUPERFICIES = ('.card', '.catalog-card', '.tool-card', '.memory-panel',
               '.onb-card', '.palette', '.model-menu', '.toast',
               '.jarvis-panel')


def _leer(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


def _evidencia_visual_vigente():
    """Evidencia de la versión actual (la que sí viaja en el ZIP).

    Arreglo P3-01 (auditoría ChatGPT de la 1.7.64): el ZIP fuente solo
    empaqueta las capturas de la versión vigente, no las históricas de
    cada versión anterior. Exigir la carpeta histórica dentro del ZIP
    actual rompía la reproducibilidad sin señalar ningún fallo de la
    app. Si la carpeta histórica no está empaquetada, se valida con la
    misma fuerza la evidencia vigente: 41 imágenes o más y pantallas clave.
    """
    version = _leer('VERSION').strip()
    sufijo = version.replace('.', '')
    carpeta = ROOT / f'capturas-{sufijo}'
    assert carpeta.is_dir(), f'falta evidencia visual vigente capturas-{sufijo}/'
    imagenes = sorted(p.name for p in carpeta.glob('*.png'))
    # 41 o más: desde la 1.7.66 la evidencia vigente añade Ayuda y el
    # tutorial (46 imágenes); el mínimo histórico sigue exigido.
    assert len(imagenes) >= 41, imagenes
    for nombre in ('chat-bienvenida-1440-arriba.png',
                   'modelos-1440-arriba.png',
                   'herramientas-memoria-1440-arriba.png',
                   'ajustes-1440-arriba.png',
                   'jarvis-1440-arriba.png',
                   'ajustes-tema-claro-ignorado.png'):
        assert nombre in imagenes, nombre
    return imagenes


def _bloques(css):
    """Reglas CSS simples: selector -> cuerpo (última gana)."""
    reglas = {}
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    for selector, cuerpo in re.findall(r'([^{}]+)\{([^{}]*)\}', css):
        for sel in selector.split(','):
            sel = sel.strip()
            if sel:
                reglas.setdefault(sel, []).append(cuerpo.strip())
    return reglas


def test_p2_01_superficies_diferenciadas():
    css = _leer('ui/react/src/styles/app.css')
    assert '[1.7.62] P2-01' in css or 'P2-01' in css
    # Ya no existe la regla agrupada idéntica señalada por la auditoría.
    assert ('.card, .catalog-card, .tool-card, .memory-panel, .onb-card'
            not in css)
    reglas = _bloques(css)
    tratamientos = {}
    for sup in SUPERFICIES:
        assert sup in reglas, sup
        # Último tratamiento completo de la superficie en el bloque 1.7.61/62.
        cuerpos = [c for c in reglas[sup] if 'background' in c]
        assert cuerpos, sup
        tratamientos[sup] = re.sub(r'\s+', ' ', cuerpos[-1])
    # Ningún par comparte el tratamiento completo idéntico.
    assert len(set(tratamientos.values())) == len(SUPERFICIES), tratamientos
    # Composición, no solo color: separadores y disco de icono.
    assert '.catalog-card .meta-row' in css
    assert '.memory-row' in css and 'border-top' in css
    assert '.tool-card .ico' in css and 'border-radius: 50%' in css
    # Sin volver a cristal/degradados/brillos ni modo blanco.
    assert 'linear-gradient' not in css
    assert 'radial-gradient' not in css
    assert 'backdrop-filter' not in css
    assert ":root[data-theme='light']" not in css


def test_p2_02_chequeo_visual_atrapa_encimados_y_cortes():
    script = _leer('ui/react/tools/capturas_1762.mjs')
    for marca in ('traslape', 'texto cortado', 'oculto por overflow',
                  'altura insuficiente', 'SEMILLA', 'SEMILLA ATRAPADA',
                  'pageerror', 'desborde horizontal', 'fuera de pantalla',
                  'tema no oscuro', 'TOTAL CAPTURAS'):
        assert marca in script, marca
    assert '41' in script  # total consistente de capturas


def test_p3_01_evidencia_capturas_en_el_arbol():
    carpeta = ROOT / 'capturas-1762'
    if not carpeta.is_dir():
        # Evidencia histórica no empaquetada en el ZIP vigente
        # (P3-01, auditoría 1.7.64): se valida la vigente.
        _evidencia_visual_vigente()
        return
    imagenes = sorted(p.name for p in carpeta.glob('*.png'))
    assert len(imagenes) == 41, imagenes
    for nombre in ('chat-bienvenida-1440-arriba.png',
                   'modelos-1440-arriba.png',
                   'herramientas-memoria-1440-arriba.png',
                   'ajustes-1440-arriba.png',
                   'jarvis-1440-arriba.png',
                   'ajustes-tema-claro-ignorado.png'):
        assert nombre in imagenes, nombre


def test_jarvis_intacto_y_sin_doxeo():
    jsx = _leer('ui/react/src/pages/VoiceChat.jsx')
    assert 'jarvis-topografia' in jsx and '100% LOCAL' in jsx
    assert 'Aguascalientes' not in jsx
    assert not re.search(r'-?\d{2}\.\d{4}', jsx)


def test_version_1762_consistente():
    actual = _leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 62)
    assert f"'{actual}'" in _leer('core/version.py')
    assert f'"{actual}"' in _leer('installer/MATEO.iss')
    assert f'{actual} · demo' in _leer('ui/react/src/lib/demoState.js')
    changelog = _leer('CHANGELOG.md')
    assert '1.7.62' in changelog and 'P2-01' in changelog
