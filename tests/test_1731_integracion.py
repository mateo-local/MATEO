"""1.7.32 integración: config segura, cableado webstudio/UI y
versión en todos los sitios. Todo opt-in apagado salvo calendario."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_config_defaults_1731():
    from core.config import DEFAULT, _sanitize
    for clave in ('jarvis_bandeja', 'jarvis_siempre_despierto',
                  'jarvis_arranque_windows', 'jarvis_solo_mi_voz',
                  'jarvis_cara', 'casa_enabled', 'correo_enabled',
                  'proactivo_enabled', 'jarvis_modo_bocina',
                  'jarvis_autorreparacion'):
        assert DEFAULT[clave] is False, clave
    assert DEFAULT['calendario_enabled'] is True
    assert DEFAULT['casa_url'] == ''
    assert DEFAULT['jarvis_salida_audio'] == ''
    limpio = _sanitize({**DEFAULT,
                        'proactivo_silencio_inicio': '99:99',
                        'proactivo_silencio_fin': '7:5',
                        'casa_url': 42,
                        'jarvis_bandeja': 'si'})
    assert limpio['proactivo_silencio_inicio'] == '22:30'
    assert limpio['proactivo_silencio_fin'] == '07:05'
    assert limpio['casa_url'] == ''
    assert limpio['jarvis_bandeja'] is True
    # Ningún secreto vive en settings.
    assert 'casa_token' not in DEFAULT
    assert 'correo_contrasena' not in DEFAULT


def test_version_1731_en_todos_los_sitios():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 45)
    actual = (ROOT / 'VERSION').read_text().strip(); assert f"'{actual}'" in (ROOT / 'core/version.py').read_text()
    assert f'"{actual}"' in (ROOT / 'installer/MATEO.iss').read_text()
    demo = (ROOT / 'ui/react/src/lib/demoState.js').read_text()
    assert f'{actual} · demo' in demo


def test_webstudio_cablea_las_siete_piezas():
    src = (ROOT / 'ui/webstudio.py').read_text(encoding='utf-8')
    for marca in ('QSystemTrayIcon', 'debe_ocultar_al_cerrar',
                  'salir_de_verdad', 'jarvisPausaTotal',
                  'aplicar_arranque_windows', 'PerfilVoz',
                  'PerfilFacial', 'puede_ejecutar_sensible',
                  'identidadEntrenarVoz', 'identidadCapturarCara',
                  'CasaInteligente', 'casaGuardar', 'casaDescubrir',
                  'ejecutar_orden_casa', 'CalendarioLocal',
                  'calendarioAgregar', 'resumen_correo',
                  'correoGuardar', 'MotorProactivo',
                  'mensaje_proactivo', 'diagnosticar_emergencia',
                  'reparar_seguro', 'emergenciaDiagnosticar',
                  'set_salida_audio', 'jarvisProbarBocina',
                  "snapshot['jarvis_verdad']", '_orden_verdad',
                  'callback_estado'):
        assert marca in src, marca


def test_ui_ajustes_y_bridge_1731():
    settings = (ROOT / 'ui/react/src/pages/Settings.jsx').read_text(
        encoding='utf-8')
    for marca in ('Jarvis de verdad', 'Bandeja del sistema',
                  'Siempre despierto', 'Solo mi voz',
                  'Casa inteligente', 'Calendario local',
                  'Correo en el briefing', 'Avisos proactivos',
                  'Horario de silencio', 'Modo bocina',
                  'Autoreparación segura', 'casaGuardar',
                  'emergenciaDiagnosticar'):
        assert marca in settings, marca
    bridge = (ROOT / 'ui/react/src/lib/bridge.js').read_text(
        encoding='utf-8')
    for marca in ('jarvisPausaTotal', 'identidadEntrenarVoz',
                  'casaGuardar', 'calendarioAgregar', 'correoGuardar',
                  'emergenciaReparar', 'jarvisProbarBocina'):
        assert marca in bridge, marca
    voice = (ROOT / 'ui/react/src/pages/VoiceChat.jsx').read_text(
        encoding='utf-8')
    assert 'jarvis_verdad' in voice
    assert 'Micrófono activo' in voice


def test_lan_jarvis_completo():
    src = (ROOT / 'services/lan_companion.py').read_text(
        encoding='utf-8')
    for marca in ('/api/estado', 'pildora', 'rapidas', 'continua',
                  'callback_estado'):
        assert marca in src, marca


def test_bundle_sin_gradientes_y_con_1731():
    bundle = ROOT / 'ui/web/app.js'
    if not bundle.exists():
        return
    texto = bundle.read_text(encoding='utf-8', errors='ignore')
    assert (ROOT / 'VERSION').read_text().strip() in texto
    assert 'Jarvis de verdad' in texto
    css = (ROOT / 'ui/web/style.css').read_text(
        encoding='utf-8', errors='ignore')
    assert 'linear-gradient' not in css
    assert 'backdrop-filter' not in css
