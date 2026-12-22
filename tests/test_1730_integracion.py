"""1.7.32 integración: config, snapshot, cableado webstudio/UI y
versión en todos los sitios. Defaults seguros: dictado y documentos
apagados, gestos apagados, carpetas vacías."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_config_defaults_1730():
    from core.config import DEFAULT, _sanitize
    assert DEFAULT['jarvis_ventanas'] is True
    assert DEFAULT['dictado_enabled'] is False
    assert DEFAULT['dictado_hotkey'] == 'ctrl+alt+d'
    assert DEFAULT['documentos_enabled'] is False
    assert DEFAULT['documentos_carpetas'] == []
    assert DEFAULT['estudio_enabled'] is True
    assert DEFAULT['jarvis_gestos'] is False
    limpio = _sanitize({**DEFAULT,
                        'dictado_hotkey': 'ctrl+alt+z',
                        'documentos_carpetas': 'no-es-lista',
                        'dictado_enabled': 'si'})
    assert limpio['dictado_hotkey'] == 'ctrl+alt+d'
    assert limpio['documentos_carpetas'] == []
    assert limpio['dictado_enabled'] is True
    limpio = _sanitize({**DEFAULT,
                        'documentos_carpetas': ['C:/Docs', 42, '']})
    assert limpio['documentos_carpetas'] == ['C:/Docs']


def test_version_1730_en_todos_los_sitios():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 45)
    actual = (ROOT / 'VERSION').read_text().strip(); assert f"'{actual}'" in (ROOT / 'core/version.py').read_text()
    assert f'"{actual}"' in (ROOT / 'installer/MATEO.iss').read_text()
    demo = (ROOT / 'ui/react/src/lib/demoState.js').read_text()
    assert f'{actual} · demo' in demo


def test_webstudio_cablea_las_seis_piezas():
    src = (ROOT / 'ui/webstudio.py').read_text(encoding='utf-8')
    for marca in ('installGestosLibs', 'BucleGestos',
                  '_on_accion_gesto', 'hay_solicitud_pendiente',
                  'detectar_orden_ventana', 'ejecutar_orden_ventana',
                  '_dictado_toggle', 'pegar_restaurando',
                  'DICTADO_HOTKEY_ID', 'documentosIndexar',
                  'documentosBorrarIndice', '_orden_documentos',
                  '_orden_estudio', 'SesionExamen',
                  'exportRespaldoCifrado', 'importRespaldoCifrado',
                  "snapshot['dictado']", "snapshot['documentos']",
                  "snapshot['estudio']", "snapshot['gestos_libs']",
                  '_orden_chat_1730'):
        assert marca in src, marca


def test_ui_ajustes_y_bridge_1730():
    settings = (ROOT / 'ui/react/src/pages/Settings.jsx').read_text(
        encoding='utf-8')
    for marca in ('Librerías de gestos', 'Dictado inteligente',
                  'Leer mis documentos', 'Modo estudio',
                  'Respaldo cifrado', 'installGestosLibs',
                  'exportRespaldoCifrado'):
        assert marca in settings, marca
    bridge = (ROOT / 'ui/react/src/lib/bridge.js').read_text(
        encoding='utf-8')
    for marca in ('installGestosLibs', 'documentosIndexar',
                  'importRespaldoCifrado'):
        assert marca in bridge, marca


def test_bundle_sin_gradientes_y_con_1730():
    bundle = ROOT / 'ui/web/app.js'
    if not bundle.exists():
        return
    texto = bundle.read_text(encoding='utf-8', errors='ignore')
    assert (ROOT / 'VERSION').read_text().strip() in texto
    assert 'Respaldo cifrado' in texto
    css = (ROOT / 'ui/web/style.css').read_text(
        encoding='utf-8', errors='ignore')
    assert 'linear-gradient' not in css
    assert 'backdrop-filter' not in css


def test_requirements_cryptography_fijada():
    req = (ROOT / 'requirements.txt').read_text(encoding='utf-8')
    assert 'cryptography==44.0.3' in req
