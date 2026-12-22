"""1.7.63: cierre del P2-02 restante (auditoría ChatGPT de la 1.7.62).

A) Jarvis ya no está excluido del chequeo visual. B) Botones/campos
también se revisan en horizontal. C) Umbral de traslape estricto.
Semilla con seis defectos sembrados y evidencia de 41 capturas.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent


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


def test_a_jarvis_no_excluido_del_chequeo():
    script = _leer('ui/react/tools/capturas_1763.mjs')
    # La exclusión ya no contiene .jarvis-topo; solo canvas/svg decorativo.
    m = re.search(r"const excluido = el => el\.closest\(\s*'([^']+)'\)", script)
    assert m, 'no se encontró el selector de exclusión'
    assert '.jarvis-topo' not in m.group(1), m.group(1)
    assert 'canvas' in m.group(1) and 'svg' in m.group(1)
    # La semilla siembra un encimado dentro de Jarvis y exige atraparlo.
    assert 'SEMILLA-JARVIS' in script
    assert 'traslape en Jarvis' in script


def test_b_corte_horizontal_en_controles():
    script = _leer('ui/react/tools/capturas_1763.mjs')
    assert 'el.scrollWidth > el.clientWidth + 2' in script
    assert 'texto cortado horizontal en control' in script
    # Ellipsis/line-clamp intencional se reporta aparte, no falla.
    assert 'recorte intencional horizontal en control' in script
    assert 'SEMILLA-HORIZONTAL' in script


def test_c_umbral_traslape_estricto():
    script = _leer('ui/react/tools/capturas_1763.mjs')
    assert 'ix > 4 && iy > 4' in script
    assert 'menor * 0.03' in script
    assert 'menor * 0.25' not in script
    # Semilla de encimado parcial bajo el umbral viejo del 25 %.
    assert 'SEMILLA-PARCIAL' in script
    assert 'traslape parcial' in script
    assert 'SEMILLA ATRAPADA' in script


def test_evidencia_capturas_1763_en_el_arbol():
    carpeta = ROOT / 'capturas-1763'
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
                   'jarvis-1280x720.png',
                   'jarvis-escala125.png',
                   'ajustes-tema-claro-ignorado.png'):
        assert nombre in imagenes, nombre


def test_jarvis_intacto_y_sin_doxeo():
    jsx = _leer('ui/react/src/pages/VoiceChat.jsx')
    assert 'jarvis-topografia' in jsx and '100% LOCAL' in jsx
    assert 'Aguascalientes' not in jsx
    assert not re.search(r'-?\d{2}\.\d{4}', jsx)


def test_version_1763_consistente():
    actual = _leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 63)
    assert f"'{actual}'" in _leer('core/version.py')
    assert f'"{actual}"' in _leer('installer/MATEO.iss')
    assert f'{actual} · demo' in _leer('ui/react/src/lib/demoState.js')
    changelog = _leer('CHANGELOG.md')
    assert '1.7.63' in changelog and 'P2-02' in changelog
    assert 'capturas-1763/' in changelog and '41' in changelog
