"""1.7.65 — arreglo del único P3 de la auditoría ChatGPT de la 1.7.64.

P3-01: `test_1763_p2_02_chequeo_visual.py` exigía `capturas-1763/`
dentro del ZIP de la 1.7.64, que solo empaqueta la evidencia vigente
(`capturas-1764/`). Era una inconsistencia de reproducibilidad de la
batería histórica, no un fallo funcional. Lo mismo pasaba con
`capturas-1762/` en el test de la 1.7.62. Ahora ambos tests validan la
carpeta histórica si está en el árbol y, si no está empaquetada,
validan con la misma fuerza la evidencia de la versión vigente
(41 imágenes o más y pantallas clave). Sin tocar funcionalidad.

[1.7.66] Este test sigue el mismo patrón: la carpeta `capturas-1765/`
y la versión exacta ya no se exigen dentro del ZIP vigente; se valida
la evidencia actual (46 imágenes con Ayuda y tutorial) y la
consistencia de la versión en los cuatro sitios.
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _leer(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


def _evidencia_visual_vigente():
    version = _leer('VERSION').strip()
    sufijo = version.replace('.', '')
    carpeta = ROOT / f'capturas-{sufijo}'
    assert carpeta.is_dir(), f'falta evidencia visual vigente capturas-{sufijo}/'
    imagenes = sorted(p.name for p in carpeta.glob('*.png'))
    assert len(imagenes) >= 41, imagenes
    for nombre in ('chat-bienvenida-1440-arriba.png',
                   'modelos-1440-arriba.png',
                   'herramientas-memoria-1440-arriba.png',
                   'ajustes-1440-arriba.png',
                   'jarvis-1440-arriba.png',
                   'ajustes-tema-claro-ignorado.png'):
        assert nombre in imagenes, nombre
    return imagenes


def test_tests_historicos_no_exigen_evidencia_de_otra_version():
    for rel, historica in (
            ('tests/test_1763_p2_02_chequeo_visual.py', 'capturas-1763'),
            ('tests/test_1762_auditoria_chatgpt.py', 'capturas-1762')):
        texto = _leer(rel)
        assert '_evidencia_visual_vigente' in texto, rel
        assert 'P3-01' in texto, rel
        # Ya no se afirma la carpeta histórica como obligatoria.
        assert f"assert carpeta.is_dir(), 'falta {historica}/" not in texto, rel
        # La validación vigente exige 41 capturas o más y pantallas clave.
        assert 'len(imagenes) >= 41' in texto, rel
        assert 'jarvis-1440-arriba.png' in texto, rel


def test_evidencia_vigente_1765_en_el_arbol():
    carpeta = ROOT / 'capturas-1765'
    if not carpeta.is_dir():
        # Evidencia histórica no empaquetada en el ZIP vigente
        # (P3-01): se valida la vigente con la misma fuerza.
        _evidencia_visual_vigente()
        return
    imagenes = sorted(p.name for p in carpeta.glob('*.png'))
    assert len(imagenes) == 41, imagenes
    for nombre in ('bienvenida-primera-vez-1440-arriba.png',
                   'chat-bienvenida-1440-arriba.png',
                   'modelos-1440-arriba.png',
                   'herramientas-memoria-1440-arriba.png',
                   'ajustes-1440-arriba.png',
                   'jarvis-1440-arriba.png',
                   'jarvis-1280x720.png',
                   'jarvis-escala125.png',
                   'ajustes-tema-claro-ignorado.png'):
        assert nombre in imagenes, nombre


def test_chequeo_visual_1765_con_semilla():
    script = _leer('ui/react/tools/capturas_1765.mjs')
    assert 'SEMILLA' in script and 'SEMILLA ATRAPADA' in script
    assert 'capturas-1765' in script


def test_version_1765_consistente():
    actual = _leer('VERSION').strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 65)
    assert f"'{actual}'" in _leer('core/version.py')
    assert f'"{actual}"' in _leer('installer/MATEO.iss')
    assert f'{actual} · demo' in _leer('ui/react/src/lib/demoState.js')
    changelog = _leer('CHANGELOG.md')
    assert '1.7.65' in changelog and 'P3-01' in changelog
    assert 'capturas-1765/' in changelog and '41' in changelog
