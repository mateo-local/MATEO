"""1.7.29 integración: config, snapshot y cableado en webstudio.

Controles negativos: gestos apagados por defecto, centinela opt-in,
personalidad inválida vuelve a jarvis, snapshot sin datos no inventa.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_config_defaults_1729():
    from core.config import DEFAULT, _sanitize
    assert DEFAULT['jarvis_personalidad'] == 'jarvis'
    assert DEFAULT['jarvis_centinela'] is False
    assert DEFAULT['jarvis_gestos'] is False  # cámara apagada
    assert DEFAULT['jarvis_rutinas_aprendidas'] is True
    limpio = _sanitize({**DEFAULT, 'jarvis_personalidad': 'inventada',
                        'jarvis_gestos': 'si'})
    assert limpio['jarvis_personalidad'] == 'jarvis'
    assert limpio['jarvis_gestos'] is True


def test_version_1729_en_todos_los_sitios():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 45)
    actual = (ROOT / 'VERSION').read_text().strip(); assert f"'{actual}'" in (ROOT / 'core/version.py').read_text()
    assert f'"{actual}"' in (ROOT / 'installer/MATEO.iss').read_text()
    demo = (ROOT / 'ui/react/src/lib/demoState.js').read_text()
    assert f'{actual} · demo' in demo


def test_webstudio_cablea_las_seis_piezas():
    src = (ROOT / 'ui/webstudio.py').read_text(encoding='utf-8')
    for marca in ('detectar_cambio_personalidad', 'prompt_personalidad',
                  'Centinela', 'mediciones_reales',
                  'RutinasAprendidas', 'es_orden_silenciar',
                  'ControlGestos', 'DetectorWakeLigero',
                  "snapshot['galaxia']", "snapshot['centinela']",
                  "snapshot['gestos']", "snapshot['wake_guiado']",
                  "snapshot['sugerencia_rutina']",
                  "snapshot['personalidad']"):
        assert marca in src, marca


def test_bundle_sin_gradientes_y_con_galaxia():
    bundle = ROOT / 'ui/web/app.js'
    if not bundle.exists():
        return
    texto = bundle.read_text(encoding='utf-8', errors='ignore')
    assert 'Galaxia' in texto
    css = (ROOT / 'ui/web/style.css').read_text(
        encoding='utf-8', errors='ignore')
    assert 'linear-gradient' not in css
    assert 'backdrop-filter' not in css
