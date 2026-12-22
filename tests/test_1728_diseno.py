"""1.7.28: solo diseño Jarvis — píldora, HUD, temas, checklist, Media Bay.

Controles negativos incluidos: la píldora no captura audio sola (no
importa nada de micrófono y solo pinta snapshots), la Media Bay no
guarda la captura de «¿qué ves?» (se borra y `guardada` es False),
un tema/núcleo inventado vuelve al defecto, el checklist no finge
«listo» sin datos y el color de estado no depende del tema.
"""
import json
import os
import threading
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import core.config as config
from services.jarvis_hud import (FRASES_CAPTURA, MediaBay,
                                checklist_arranque, color_por_estado,
                                nombre_color_estado, nucleo_valido,
                                otro_nucleo, tema_valido)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'ui' / 'react' / 'src'


# ------------------------------------------------------- color por estado
def test_color_por_estado_semantico():
    assert nombre_color_estado('escuchando') == 'cian'
    assert nombre_color_estado('hablando') == 'cian'
    assert nombre_color_estado('esperando') == 'cian'
    assert nombre_color_estado('pensando') == 'dorado'
    assert nombre_color_estado('transcribiendo') == 'dorado'
    assert nombre_color_estado('error') == 'rojo'
    assert nombre_color_estado('parado') == 'gris'
    assert nombre_color_estado('sin_modelo') == 'gris'
    assert nombre_color_estado('inventado') == 'gris'
    assert color_por_estado('escuchando') == '#67e8f9'
    assert color_por_estado('pensando') == '#d4af6a'


def test_error_y_sin_modelo_mandan_sobre_el_estado():
    assert nombre_color_estado('escuchando', error='falló') == 'rojo'
    assert nombre_color_estado('hablando', sin_modelo=True) == 'gris'
    # El error manda incluso sobre sin_modelo: es la alerta visible.
    assert nombre_color_estado('parado', error='x',
                               sin_modelo=True) == 'rojo'


# ------------------------------------------------------------ temas/núcleo
def test_tema_y_nucleo_validos_con_defecto():
    for tema in ('cian', 'dorado', 'rojo'):
        assert tema_valido(tema) == tema
    assert tema_valido('morado') == 'cian'
    assert tema_valido(None) == 'cian'
    assert nucleo_valido('aro') == 'aro'
    assert nucleo_valido('esfera') == 'esfera'
    assert nucleo_valido('cubo') == 'esfera'
    assert otro_nucleo('esfera') == 'aro'
    assert otro_nucleo('aro') == 'esfera'
    assert otro_nucleo('basura') == 'aro'


def test_temas_persisten_en_settings(tmp_path, monkeypatch):
    target = tmp_path / 'settings.json'
    monkeypatch.setattr(config, 'SETTINGS', target)
    config.save_settings({'jarvis_tema': 'dorado',
                          'jarvis_nucleo': 'aro',
                          'jarvis_pildora': False,
                          'jarvis_pildora_click_through': True})
    cargado = config.load_settings()
    assert cargado['jarvis_tema'] == 'dorado'
    assert cargado['jarvis_nucleo'] == 'aro'
    assert cargado['jarvis_pildora'] is False
    assert cargado['jarvis_pildora_click_through'] is True
    # Control negativo: valores inventados a mano no persisten.
    config.save_settings({'jarvis_tema': 'morado',
                          'jarvis_nucleo': 'cubo'})
    cargado = config.load_settings()
    assert cargado['jarvis_tema'] == 'cian'
    assert cargado['jarvis_nucleo'] == 'esfera'


def test_setsetting_tema_invalido_no_cambia_nada(monkeypatch):
    import ui.webstudio as webstudio
    monkeypatch.setattr(webstudio, 'save_settings',
                        lambda v: config._sanitize(v))
    monkeypatch.setattr(webstudio, 'audit', lambda *a, **k: None)
    obj = webstudio.Backend.__new__(webstudio.Backend)
    obj.cfg = config._sanitize({})
    obj.window = SimpleNamespace()
    obj.emit_state = lambda: None
    obj.voiceChatUpdate = SimpleNamespace(emit=lambda _j: None)
    obj._voice_chat_state = lambda: {}
    avisos = []
    obj._avisar_pildora = lambda *a: avisos.append(a)

    obj.setSetting('jarvis_tema', 'morado')
    assert obj.cfg['jarvis_tema'] == 'cian'
    obj.setSetting('jarvis_tema', 'rojo')
    assert obj.cfg['jarvis_tema'] == 'rojo'
    obj.setSetting('jarvis_nucleo', 'aro')
    assert obj.cfg['jarvis_nucleo'] == 'aro'
    obj.setSetting('jarvis_pildora', 'false')
    assert obj.cfg['jarvis_pildora'] is False
    assert avisos, 'cambiar diseño debe avisar a la píldora'


# ------------------------------------------------------------- checklist
def _checklist_completo():
    return checklist_arranque(
        microfono={'nombre': 'Micrófono USB', 'formato_ok': True},
        modelo={'nombre': 'mateo-general-7b', 'instalados': 2},
        voz={'motor': 'piper', 'listo': True,
             'detalle': 'Piper · es_MX natural'},
        memoria={'activada': True, 'recuerdos': 3},
        wake={'activada': True, 'instantanea': False})


def test_checklist_con_datos_reales():
    items = {i['id']: i for i in _checklist_completo()}
    assert [i['id'] for i in _checklist_completo()] == [
        'microfono', 'modelo', 'voz', 'memoria', 'wake']
    assert items['microfono']['estado'] == 'ok'
    assert 'Micrófono USB' in items['microfono']['detalle']
    assert items['modelo']['detalle'] == 'mateo-general-7b'
    assert items['memoria']['detalle'] == '3 recuerdos guardados'
    # Wake por transcripción se dice tal cual, no «instantánea».
    assert items['wake']['detalle'] == 'Sobre la transcripción local'


def test_checklist_no_finge_sin_datos():
    items = {i['id']: i for i in checklist_arranque()}
    assert all(i['estado'] == 'sin_comprobar' for i in items.values())


def test_checklist_faltas_y_apagados_honestos():
    items = {i['id']: i for i in checklist_arranque(
        microfono={'nombre': '', 'formato_ok': None},
        modelo={'nombre': '', 'instalados': 0},
        voz={'motor': 'piper', 'listo': False,
             'detalle': 'Piper no instalada · suena SAPI5'},
        memoria={'activada': False, 'recuerdos': 0},
        wake={'activada': False, 'instantanea': False})}
    assert items['microfono']['estado'] == 'falta'
    assert items['modelo']['estado'] == 'falta'
    assert items['voz']['estado'] == 'falta'
    assert 'SAPI5' in items['voz']['detalle']
    assert items['memoria']['estado'] == 'apagado'
    assert items['wake']['estado'] == 'apagado'
    # Micrófono con formato incompatible: falta, con el porqué.
    items = {i['id']: i for i in checklist_arranque(
        microfono={'nombre': 'Micrófono raro', 'formato_ok': False})}
    assert items['microfono']['estado'] == 'falta'
    assert '16 kHz' in items['microfono']['detalle']
    # Wake instantánea solo si el modelo propio está de verdad.
    items = {i['id']: i for i in checklist_arranque(
        wake={'activada': True, 'instantanea': True})}
    assert 'Instantánea' in items['wake']['detalle']


def test_checklist_backend_usa_datos_reales(monkeypatch):
    import ui.webstudio as webstudio
    obj = webstudio.Backend.__new__(webstudio.Backend)
    obj.cfg = config._sanitize({'tts_engine': 'piper',
                                'model': 'modelo-a'})
    obj._microfono_real = lambda: {'nombre': 'Micrófono USB',
                                   'formato_ok': True}
    obj._tts_state = lambda: {'ready': False}
    obj._memoria = lambda: SimpleNamespace(contar=lambda: 1)
    obj._jarvis_checklist_cache = None
    items = {i['id']: i for i in obj._jarvis_checklist(
        ['modelo-a'], {'wakeInstant': False})}
    assert items['microfono']['estado'] == 'ok'
    assert items['modelo']['detalle'] == 'modelo-a'
    # Piper elegida pero no instalada: falta, no «lista».
    assert items['voz']['estado'] == 'falta'
    assert items['memoria']['detalle'] == '1 recuerdo guardado'
    # Caché: segunda llamada inmediata devuelve lo mismo sin remedir.
    obj._microfono_real = lambda: None
    items2 = {i['id']: i for i in obj._jarvis_checklist(
        ['modelo-a'], {'wakeInstant': False})}
    assert items2['microfono']['estado'] == 'ok'


# ------------------------------------------------------------- Media Bay
def test_media_bay_no_guarda_sin_pedirlo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    bay = MediaBay()
    foto = bay.mostrar(tipo='captura', titulo='Tu pantalla',
                       detalle='Mirando…',
                       imagen='data:image/jpeg;base64,AAAA')
    assert foto['guardada'] is False
    bay.actualizar_detalle('Se ve el escritorio.')
    assert bay.snapshot()['detalle'] == 'Se ve el escritorio.'
    # Ni un archivo creado por mostrar/actualizar/cerrar.
    assert list(tmp_path.iterdir()) == []
    assert bay.cerrar() is True
    assert bay.snapshot() is None
    assert bay.cerrar() is False


def test_media_bay_rechaza_uri_invalida_o_desmedida():
    bay = MediaBay()
    foto = bay.mostrar(imagen='https://ejemplo.invalid/x.png')
    assert foto['imagen'] == ''
    foto = bay.mostrar(imagen='data:image/png;base64,' + 'A' * 2_000_000)
    assert foto['imagen'] == ''
    foto = bay.mostrar(tipo='inventado', detalle='x' * 5000)
    assert foto['tipo'] == 'resultado'
    assert len(foto['detalle']) == 600


def test_que_ves_no_guarda_la_captura(tmp_path, monkeypatch):
    """«¿Qué ves?» enseña la miniatura en la Media Bay y la captura
    temporal se borra: guardada=False y ningún archivo queda."""
    import ui.webstudio as webstudio
    captura = tmp_path / 'captura-temporal.png'
    captura.write_bytes(b'\x89PNG\r\n\x1a\n' + b'x' * 64)
    obj = webstudio.Backend.__new__(webstudio.Backend)
    obj.cfg = config._sanitize({})
    obj.lock = threading.Lock()
    obj._jarvis_media = MediaBay()
    obj.voiceChatUpdate = SimpleNamespace(emit=lambda _j: None)
    obj._voice_chat_state = lambda: {}
    obj._miniatura_data_uri = lambda _r: 'data:image/jpeg;base64,AAAA'
    obj.ai = SimpleNamespace(
        chat=lambda *a, **k: 'Se ve tu escritorio, Mateo.')
    monkeypatch.setattr(webstudio, 'estado_vision',
                        lambda: {'lista': True, 'mensaje': ''})
    monkeypatch.setattr(webstudio, 'capturar_temporal',
                        lambda: captura)
    monkeypatch.setattr(webstudio, 'borrar_captura',
                        lambda ruta: Path(ruta).unlink() or True)
    monkeypatch.setattr(webstudio, 'imagen_a_data_uri',
                        lambda _r: 'data:image/png;base64,AAAA')
    import services.downloader as downloader
    monkeypatch.setattr(downloader, 'vision_status',
                        lambda: {'model': 'vision-7b'})

    respuesta = obj._jarvis_mirar_pantalla(
        {'tipo': 'describe', 'pregunta': '¿qué ves?'},
        threading.Event())
    assert respuesta == 'Se ve tu escritorio, Mateo.'
    media = obj._jarvis_media.snapshot()
    assert media['guardada'] is False
    assert media['detalle'] == 'Se ve tu escritorio, Mateo.'
    assert not captura.exists(), 'la captura temporal debe borrarse'


def test_captura_pedida_por_voz_si_queda_guardada(tmp_path, monkeypatch):
    """La captura pedida expresamente ya se guardaba en Imágenes
    (1.7.25): la bay la enseña con guardada=True y cerrar el panel
    NO borra el archivo."""
    import ui.webstudio as webstudio
    archivo = tmp_path / 'captura-2026.png'
    archivo.write_bytes(b'\x89PNG\r\n\x1a\n' + b'x' * 64)
    obj = webstudio.Backend.__new__(webstudio.Backend)
    obj.cfg = config._sanitize({})
    obj.db = SimpleNamespace(tasks=lambda: [])
    obj._jarvis_media = MediaBay()
    obj._jarvis_pendiente = None
    obj._jarvis_recordatorios = SimpleNamespace()
    obj.voiceChatUpdate = SimpleNamespace(emit=lambda _j: None)
    obj._voice_chat_state = lambda: {}
    obj._miniatura_data_uri = lambda _r: 'data:image/jpeg;base64,AAAA'
    obj._orden_memoria = lambda _t: None
    obj._orden_agente = lambda _t, canal='voz': None
    monkeypatch.setattr(
        webstudio, 'interpretar_orden',
        lambda *a, **k: {'respuesta': f'Captura guardada en {archivo}.',
                         'pendiente': None})
    respuesta = obj._jarvis_determinista('haz una captura')
    assert 'Captura guardada' in respuesta
    media = obj._jarvis_media.snapshot()
    assert media['guardada'] is True
    assert media['detalle'] == archivo.name
    obj.closeJarvisMedia()
    assert obj._jarvis_media.snapshot() is None
    assert archivo.exists(), 'cerrar la bay no borra la captura pedida'
    assert 'haz una captura' in FRASES_CAPTURA


# ---------------------------------------------------------------- píldora
def _app_qt():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_pildora_no_captura_audio_sola():
    fuente = (ROOT / 'ui' / 'jarvis_pildora.py').read_text(
        encoding='utf-8')
    for prohibido in ('QAudioSource', 'QMediaDevices', 'VoiceRecorder',
                      'sounddevice', 'pyaudio', 'services.voice',
                      'wake_word'):
        assert prohibido not in fuente, (
            f'la píldora no debe tocar audio: {prohibido}')
    assert 'def actualizar(self, snapshot' in fuente


def test_pildora_ventana_y_subtitulos():
    _app_qt()
    from PySide6.QtCore import Qt
    from ui.jarvis_pildora import PildoraJarvis
    pildora = PildoraJarvis()
    flags = pildora.windowFlags()
    assert flags & Qt.WindowType.FramelessWindowHint
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    assert not (flags & Qt.WindowType.WindowTransparentForInput)
    pildora.actualizar({
        'state': 'escuchando', 'micLevel': 0.7,
        'partial': 'qué ves', 'error': '', 'missing': [],
        'history': [{'role': 'assistant', 'text': 'Te escucho.'}]})
    assert pildora._mateo == 'qué ves'
    assert pildora._jarvis == 'Te escucho.'
    assert list(pildora._historial_nivel)[-1] == 0.7
    # Click-through opcional: Qt lo permite y se puede quitar.
    pildora.set_click_through(True)
    assert pildora.windowFlags() & Qt.WindowType.WindowTransparentForInput
    pildora.set_click_through(False)
    assert not (pildora.windowFlags()
                & Qt.WindowType.WindowTransparentForInput)
    pildora.close()


def test_pildora_clic_expande_y_x_oculta():
    _app_qt()
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from ui.jarvis_pildora import PildoraJarvis
    eventos = []
    pildora = PildoraJarvis(
        on_expandir=lambda: eventos.append('expandir'),
        on_ocultar=lambda: eventos.append('ocultar'))
    pildora.show()
    QTest.mouseClick(pildora, Qt.MouseButton.LeftButton,
                     pos=QPoint(180, 52))
    assert eventos == ['expandir']
    QTest.mouseClick(pildora, Qt.MouseButton.LeftButton,
                     pos=QPoint(384 - 21, 21))
    assert eventos == ['expandir', 'ocultar']
    assert not pildora.isVisible()
    pildora.close()


# ------------------------------------------------------- cableado y diseño
def test_fuentes_locales_empaquetadas_con_licencia():
    for nombre in ('Orbitron.ttf', 'Rajdhani-Regular.ttf',
                   'Rajdhani-SemiBold.ttf', 'Rajdhani-Bold.ttf'):
        assert (ROOT / 'assets' / 'fonts' / nombre).is_file()
        assert (SRC / 'assets' / 'fonts' / nombre).is_file()
        # En el bundle van como archivos locales (file://, sin red).
        assert (ROOT / 'ui' / 'web' / nombre).is_file()
    assert (ROOT / 'assets' / 'fonts' / 'OFL-Orbitron.txt').is_file()
    assert (ROOT / 'assets' / 'fonts' / 'OFL-Rajdhani.txt').is_file()
    css = (SRC / 'styles' / 'app.css').read_text(encoding='utf-8')
    assert "@font-face" in css and 'Orbitron' in css and 'Rajdhani' in css
    assert 'http://' not in css.split('@font-face')[1].split('}')[0]
    assert 'gradient' not in css
    assert 'backdrop-filter' not in css


def test_hud_temas_brackets_parallax_y_media_en_fuente():
    jsx = (SRC / 'pages' / 'VoiceChat.jsx').read_text(encoding='utf-8')
    css = (SRC / 'styles' / 'app.css').read_text(encoding='utf-8')
    for pieza in ('data-tema', 'data-color', 'data-nucleo',
                  'ChecklistArranque', 'MediaBay', 'closeJarvisMedia',
                  'prefers-reduced-motion', "evento.key.toLowerCase()",
                  'jarvis-tema-punto', 'parallax'):
        assert pieza in jsx, f'falta {pieza} en VoiceChat.jsx'
    for pieza in ("[data-tema='dorado']", "[data-tema='rojo']",
                  "[data-color='dorado']", "[data-color='rojo']",
                  "[data-color='gris']", '.jarvis-media',
                  '.jarvis-checklist', '.jarvis-panel::before',
                  '--jarvis-display'):
        assert pieza in css, f'falta {pieza} en app.css'
    ajustes = (SRC / 'pages' / 'Settings.jsx').read_text(encoding='utf-8')
    for clave in ('jarvis_pildora', 'jarvis_pildora_click_through',
                  'jarvis_tema', 'jarvis_nucleo'):
        assert clave in ajustes, f'falta {clave} en Ajustes'
    puente = (SRC / 'lib' / 'bridge.js').read_text(encoding='utf-8')
    assert 'closeJarvisMedia' in puente
    backend = (ROOT / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    for pieza in ('def closeJarvisMedia', 'def pildora_actualizar',
                  'def expandir_jarvis', 'mateo:abrir-jarvis',
                  'checklist', 'MediaBay'):
        assert pieza in backend, f'falta {pieza} en webstudio.py'


def test_bundle_lleva_la_version_y_el_diseno():
    bundle = (ROOT / 'ui' / 'web' / 'app.js').read_text(encoding='utf-8')
    assert (ROOT / 'VERSION').read_text().strip() + ' · demo' in bundle
    assert 'Media Bay' in bundle
    css = (ROOT / 'ui' / 'web' / 'style.css').read_text(encoding='utf-8')
    assert 'Orbitron' in css and 'gradient' not in css
    assert json.dumps('ok')
