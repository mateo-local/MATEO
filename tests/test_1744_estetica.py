"""1.7.44: revisión estética página por página (10 rondas).

Fija los arreglos que salieron de mirar capturas de cada página:
mapa sin etiquetas encimadas, «Usar» modelo con target real, paleta
con Jarvis/Investigar y exportar con id, onboarding que cierra,
demo que avisa, Developer deshabilitado sin proyecto y textos
honestos sobre internet.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def leer(ruta):
    return (ROOT / ruta).read_text(encoding='utf-8')


def test_version_1744():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 48)
    actual = leer('VERSION').strip()
    assert f"'{actual}'" in leer('core/version.py')
    assert f'"{actual}"' in leer('installer/MATEO.iss')
    assert f'{actual} · demo' in leer('ui/react/src/lib/demoState.js')
    assert '1.7.48' in leer('CHANGELOG.md')


def test_mapa_etiquetas_sin_encimar():
    voz = leer('ui/react/src/pages/VoiceChat.jsx')
    assert 'textAnchor={a.ancla}' in voz
    assert "'Centro / Plaza Patria'" in voz
    assert 'San Fco. de los Romo' in voz


def test_usar_modelo_pasa_target_no_etiqueta():
    modelos = leer('ui/react/src/pages/Models.jsx')
    assert 'bridge.setModel(recomendado.label)' not in modelos
    assert 'bridge.setModel(modelo.label)' not in modelos
    assert 'recomendado.target' in modelos
    # El backend también resuelve la etiqueta por defensa.
    assert "entrada['label']" in leer('ui/webstudio.py')


def test_paleta_completa_y_exporta_con_id():
    paleta = leer('ui/react/src/components/CommandPalette.jsx')
    assert "setPage('voiceChat')" in paleta
    assert "setPage('research')" in paleta
    assert 'bridge.exportChat(data.currentChat)' in paleta


def test_onboarding_cierra_al_navegar():
    onb = leer('ui/react/src/pages/Onboarding.jsx')
    assert onb.count('omitirOnboarding()') >= 3


def test_demo_avisa_en_vez_de_callar():
    bridge = leer('ui/react/src/lib/bridge.js')
    assert 'Modo demostración: esa acción solo funciona en la app real.' in bridge
    assert 'mapa: demoState.voiceChat.mapa' in bridge


def test_developer_sin_proyecto_deshabilitado():
    dev = leer('ui/react/src/pages/Developer.jsx')
    assert 'disabled={!hayProyecto}' in dev
    assert '<span className="badge">Nuevo</span>' not in dev


def test_textos_honestos_internet():
    assert 'Nada sale de aquí' not in leer('ui/react/src/pages/Models.jsx')
    assert 'Todo en local, sin internet' not in leer('ui/react/src/pages/VoiceChat.jsx')
    assert 'Tus datos no salen de este equipo' not in leer('ui/react/src/components/Sidebar.jsx')
