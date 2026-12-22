"""1.7.66 — tutorial de tres pasos, velocidad medida y ayuda local.

Aprobado por Mateo: solo eso. Rechazó expresamente el control
parental, así que estos tests también fijan que no aparece nada de
control parental, PIN ni modo seguro en lo nuevo.
"""
import pathlib
import threading

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _leer(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


# ------------------------------------------------------------ velocidad real
class _MotorFalso:
    """Motor de mentira con reloj controlable: la medición debe salir
    de los trozos y tiempos reales que este motor emite."""

    def __init__(self, reloj, trozos, activo=None):
        self.reloj = reloj
        self.trozos = trozos  # [(segundos_tras_inicio, texto)]
        self.active = activo
        self.process = None

    def chat(self, model, messages, options, stop, on_chunk, **kw):
        assert model == 'modelo-ligero'
        assert options['max_tokens'] == 160
        texto = ''
        for instante, trozo in self.trozos:
            self.reloj.ahora = instante
            on_chunk(trozo)
            texto += trozo
        self.reloj.ahora = self.trozos[-1][0] + 1.0
        return texto


class _Reloj:
    def __init__(self):
        self.ahora = 100.0

    def __call__(self):
        return self.ahora


def test_medicion_sale_de_trozos_y_tiempos_reales():
    from core.engine import medir_velocidad_modelo
    reloj = _Reloj()
    # Primera palabra a los 2 s; 13 palabras en total; fin a los 6 s.
    motor = _MotorFalso(reloj, [
        (102.0, 'El cielo se ve azul '),
        (104.0, 'por la luz del sol '),
        (105.0, 'durante el día.'),
    ])
    resultado = medir_velocidad_modelo(
        motor, 'modelo-ligero', stop=threading.Event(), reloj=reloj)
    assert resultado['primera_respuesta_s'] == 2.0
    assert resultado['duracion_s'] == 6.0
    assert resultado['palabras'] == 13
    # Generación: 13 palabras entre la primera (2 s) y el fin (6 s).
    assert resultado['palabras_por_segundo'] == 3.2
    assert resultado['cargado_antes'] is False


def test_sin_texto_no_hay_cifra():
    from core.engine import EngineError, medir_velocidad_modelo
    reloj = _Reloj()
    motor = _MotorFalso(reloj, [(101.0, '')])
    with pytest.raises(EngineError):
        medir_velocidad_modelo(
            motor, 'modelo-ligero', stop=threading.Event(), reloj=reloj)


def test_slot_speed_test_y_auto_medicion_ligera():
    backend = _leer('ui/webstudio.py')
    assert 'def speedTest(self):' in backend
    assert 'medir_velocidad_modelo' in backend
    assert "'speedTest': self._speed_test_state(models, current)" in backend
    # Sin modelo se dice tal cual, sin cifra.
    assert "'estado': 'sin_modelo'" in backend
    assert 'sin cifras inventadas' in backend
    # Al instalar o activar un ligero se mide; los grandes no se cargan
    # por sorpresa.
    assert '_tras_instalar_ligero' in backend
    assert "entry.get('kind') not in {'light'}" in backend
    assert '_es_modelo_ligero(name)' in backend
    # Corre en hilo con el candado del chat y Detener la corta.
    assert 'threading.Thread(target=work, daemon=True).start()' in backend
    assert 'self._speed_stop.set()' in backend


def test_demo_no_inventa_velocidad():
    demo = _leer('ui/react/src/lib/demoState.js')
    assert "estado: 'demo'" in demo
    assert 'no se inventan cifras' in demo
    bridge = _leer('ui/react/src/lib/bridge.js')
    assert "case 'speedTest':" in bridge
    assert 'speedTest: () => llamar(' in bridge
    tarjeta = _leer('ui/react/src/components/SpeedTestCard.jsx')
    assert 'bridge.speedTest()' in tarjeta
    assert 'palabras por segundo' in tarjeta
    assert 'sin cifras inventadas' in tarjeta


# ------------------------------------------------------------------ tutorial
def test_tutorial_tres_pasos_saltable_y_reabrible():
    tutorial = _leer('ui/react/src/components/Tutorial.jsx')
    assert tutorial.count("titulo: '") == 3
    assert 'Saltar el tutorial' in tutorial
    assert 'acciones.cerrarTutorial()' in tutorial
    app = _leer('ui/react/src/App.jsx')
    assert 'mostrarTutorial' in app
    assert "data.settings?.tutorial_visto === false" in app
    assert "{page === 'help' && <Help data={data} />}" in app
    store = _leer('ui/react/src/lib/store.js')
    assert 'abrirTutorial()' in store and 'cerrarTutorial()' in store
    assert "bridge.setSetting('tutorial_visto', 'true')" in store
    # Reabrible desde Ayuda, Ajustes, bienvenida y paleta.
    assert 'acciones.abrirTutorial()' in _leer('ui/react/src/pages/Help.jsx')
    assert 'acciones.abrirTutorial()' in _leer('ui/react/src/pages/Settings.jsx')
    assert 'acciones.abrirTutorial()' in _leer('ui/react/src/pages/Onboarding.jsx')
    assert 'acciones.abrirTutorial()' in _leer(
        'ui/react/src/components/CommandPalette.jsx')


def test_ajuste_tutorial_visto_en_el_motor():
    config = _leer('core/config.py')
    assert "'tutorial_visto':False" in config
    backend = _leer('ui/webstudio.py')
    assert "'tutorial_visto': bool(self.cfg.get('tutorial_visto', False))" in backend
    assert backend.count("'tutorial_visto'") >= 3  # estado + permitido + booleano
    from core.config import DEFAULT, _sanitize
    assert DEFAULT['tutorial_visto'] is False
    assert _sanitize({})['tutorial_visto'] is False
    assert _sanitize({'tutorial_visto': True})['tutorial_visto'] is True
    assert _sanitize({'tutorial_visto': 0})['tutorial_visto'] is False


# ---------------------------------------------------------------------- ayuda
def test_ayuda_local_buscable_en_el_menu():
    sidebar = _leer('ui/react/src/components/Sidebar.jsx')
    assert "{ id: 'help', icono: 'help', texto: 'Ayuda' }" in sidebar
    ayuda = _leer('ui/react/src/pages/Help.jsx')
    for grupo in ('Primeros pasos', 'Modelos y requisitos', 'Jarvis',
                  'Privacidad', 'Problemas frecuentes'):
        assert grupo in ayuda, grupo
    assert 'Buscar en la ayuda' in ayuda
    assert 'sinAcentos' in ayuda  # buscable con o sin acentos
    assert 'SpeedTestCard' in ayuda
    assert 'PASOS_TUTORIAL' in ayuda
    # Sin internet ni cuentas: ningún enlace externo en la ayuda.
    assert 'http://' not in ayuda and 'https://' not in ayuda


def test_sin_control_parental_ni_pin_ni_modo_seguro():
    # Rechazo expreso de Mateo: nada de eso en lo nuevo de la 1.7.66.
    for rel in ('ui/react/src/pages/Help.jsx',
                'ui/react/src/components/Tutorial.jsx',
                'ui/react/src/components/SpeedTestCard.jsx'):
        texto = _leer(rel).lower()
        assert 'control parental' not in texto, rel
        assert 'modo seguro' not in texto, rel
        assert ' pin' not in texto and 'pin ' not in texto, rel


# ------------------------------------------------------------- versión y ZIP
def test_evidencia_capturas_1766():
    script = _leer('ui/react/tools/capturas_1766.mjs')
    assert 'SEMILLA' in script and 'SEMILLA ATRAPADA' in script
    assert 'capturas-1766' in script
    assert "['ayuda', '?pagina=help']" in script
    assert 'tutorial-1440.png' in script
    assert 'total !== 46' in script
    carpeta = ROOT / 'capturas-1766'
    assert carpeta.is_dir(), 'falta capturas-1766/'
    imagenes = sorted(p.name for p in carpeta.glob('*.png'))
    assert len(imagenes) == 46, imagenes
    for nombre in ('ayuda-1440-arriba.png', 'ayuda-1440-abajo.png',
                   'ayuda-1280x720.png', 'ayuda-escala125.png',
                   'tutorial-1440.png', 'modelos-1440-arriba.png',
                   'jarvis-1440-arriba.png',
                   'ajustes-tema-claro-ignorado.png'):
        assert nombre in imagenes, nombre


def test_version_1766_consistente():
    actual = _leer('VERSION').strip()
    assert actual == '1.7.66'
    assert f"'{actual}'" in _leer('core/version.py')
    assert f'"{actual}"' in _leer('installer/MATEO.iss')
    assert f'{actual} · demo' in _leer('ui/react/src/lib/demoState.js')
    changelog = _leer('CHANGELOG.md')
    assert '1.7.66' in changelog
    assert 'capturas-1766/' in changelog and '46' in changelog
    assert 'control parental' in changelog  # rechazo expreso registrado
