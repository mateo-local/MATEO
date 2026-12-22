"""1.7.42: bugs reales de Mateo en Windows.

1. Voz: modelo Whisper instalado («✓ INSTALADO / ✓ LISTO PARA DICTAR» en
   Modelos) pero Jarvis decía «Falta el motor de voz» y su botón no
   instalaba nada (installVoiceModel retornaba si el modelo existía,
   aunque faltara el motor; la caché TTL de «missing» servía la falta
   vieja sin reemitir). Además solo se reconocía tiny, no base.
2. Borrado: los modelos con punto en el nombre (1.5b, 0.6b) no se
   borraban: Path(name).stem los recortaba y missing_ok lo callaba.
3. Selector de modelo nativo con fondo blanco de sistema en Windows.
"""
import pathlib

import pytest

import core.models as models_module
import services.voice as voice
from core.models import ModelManager
from services.voice_chat import check_requirements

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _voz_tmp(tmp_path, monkeypatch):
    vdir = tmp_path / 'voice'
    runtime = tmp_path / 'runtime'
    vdir.mkdir(); runtime.mkdir()
    monkeypatch.setattr(voice, 'VOICE_DIR', vdir)
    monkeypatch.setattr(voice, 'USER_RUNTIME', runtime)
    return vdir, runtime


def _modelo_voz(vdir, model_id):
    entry = voice.VOICE_MODELS[model_id]
    p = vdir / entry['file']
    with open(p, 'wb') as fh:
        fh.truncate(entry['min_bytes'] + 1)
    return p


def test_modelo_instalado_sin_motor_se_dice_exacto():
    faltas = check_requirements(
        ['mateo-sin-filtro-7b-q4_k_m'],
        {'ready': False, 'binary_installed': False, 'installed': True})
    assert [f['code'] for f in faltas] == ['sin_motor_voz']
    assert 'ya está instalado' in faltas[0]['message']
    assert 'solo el motor' in faltas[0]['message']
    assert faltas[0]['installable'] is True


def test_sin_motor_ni_modelo_se_dicen_los_dos():
    faltas = check_requirements(
        ['m'], {'ready': False, 'binary_installed': False, 'installed': False})
    assert [f['code'] for f in faltas] == ['sin_motor_ni_modelo_voz']
    assert '9 MB' in faltas[0]['message'] and '74 MB' in faltas[0]['message']


def test_base_instalado_se_reconoce_como_listo(tmp_path, monkeypatch):
    vdir, runtime = _voz_tmp(tmp_path, monkeypatch)
    _modelo_voz(vdir, 'base')
    (runtime / 'whisper-cli.exe').write_bytes(b'MZ')
    estado = voice.voice_status()
    assert estado['id'] == 'base'
    assert estado['installed'] is True
    assert estado['ready'] is True
    assert estado['models']['base']['installed'] is True
    assert estado['models']['tiny']['installed'] is False
    assert check_requirements(['m'], estado) == []


def test_tiny_instalado_sin_motor_no_listo_pero_reconocido(tmp_path, monkeypatch):
    vdir, _ = _voz_tmp(tmp_path, monkeypatch)
    _modelo_voz(vdir, 'tiny')
    estado = voice.voice_status()
    assert estado['installed'] is True
    assert estado['binary_installed'] is False
    assert estado['ready'] is False
    assert [f['code'] for f in check_requirements(['m'], estado)] == ['sin_motor_voz']


def test_install_voice_no_retorna_si_falta_el_motor():
    src = (ROOT / 'ui/webstudio.py').read_text(encoding='utf-8')
    assert 'if modelo_esta and motor_esta:' in src
    assert '_refrescar_estado_voz' in src
    # La clave TTL de missing incluye el estado de voz (no sirve falta vieja).
    assert "_clave_missing" in src


def test_borrar_modelos_con_punto_en_el_nombre(tmp_path, monkeypatch):
    models_dir = tmp_path / 'models'; models_dir.mkdir()
    monkeypatch.setattr(models_module, 'MODELS', models_dir)
    manager = ModelManager()
    for nombre in ('mateo-mini-general-1.5b-q5_k_m',
                   'mateo-nano-0.6b-q8_0',
                   'mateo-sin-filtro-7b-q4_k_m'):
        (models_dir / f'{nombre}.gguf').write_bytes(b'x' * 2048)
        (models_dir / f'{nombre}.gguf.sha256').write_text('abc\n')
    manager.delete('mateo-mini-general-1.5b-q5_k_m')
    manager.delete('mateo-nano-0.6b-q8_0')
    assert sorted(p.name for p in models_dir.iterdir()) == [
        'mateo-sin-filtro-7b-q4_k_m.gguf',
        'mateo-sin-filtro-7b-q4_k_m.gguf.sha256']


def test_borrar_inexistente_avisa_no_silencio(tmp_path, monkeypatch):
    models_dir = tmp_path / 'models'; models_dir.mkdir()
    monkeypatch.setattr(models_module, 'MODELS', models_dir)
    with pytest.raises(FileNotFoundError, match='No se encontró'):
        ModelManager().delete('mateo-mini-general-1.5b-q5_k_m')


def test_borrar_traversal_rechazado(tmp_path, monkeypatch):
    models_dir = tmp_path / 'models'; models_dir.mkdir()
    monkeypatch.setattr(models_module, 'MODELS', models_dir)
    fuera = tmp_path / 'secreto.gguf'; fuera.write_bytes(b'x')
    for nombre in ('../secreto', '..\\secreto', '', '..'):
        with pytest.raises(ValueError):
            ModelManager().delete(nombre)
    assert fuera.exists()


def test_selector_modelo_no_es_select_nativo():
    topbar = (ROOT / 'ui/react/src/components/Topbar.jsx').read_text(encoding='utf-8')
    assert '<select' not in topbar
    assert 'model-menu' in topbar and 'role="listbox"' in topbar
    css = (ROOT / 'ui/react/src/styles/app.css').read_text(encoding='utf-8')
    assert '.model-menu {' in css
    assert 'background: var(--glass-3)' in css
    assert 'select option' in css


def test_version_1740():
    # [1.7.59 P3 auditoría] Sin pin exacto de versión vieja: se comprueba
    # la consistencia de la versión actual y que la entrada histórica de
    # la 1.7.45 sigue en el CHANGELOG (como en los tests 1.7.50+).
    actual = (ROOT / 'VERSION').read_text().strip()
    assert tuple(map(int, actual.split('.'))) >= (1, 7, 40)
    assert f"'{actual}'" in (ROOT / 'core/version.py').read_text()
    assert f'"{actual}"' in (ROOT / 'installer/MATEO.iss').read_text()
    demo = (ROOT / 'ui/react/src/lib/demoState.js').read_text()
    assert f'{actual} · demo' in demo
    assert '1.7.45' in (ROOT / 'CHANGELOG.md').read_text()


def test_pantalla_gris_error_boundary():
    # «Detenido» y «Local · privado» solo navegan a Ajustes; el gris era
    # un error de render sin red: React desmontaba todo el árbol.
    app = (ROOT / 'ui/react/src/App.jsx').read_text(encoding='utf-8')
    assert 'ErrorBoundary' in app
    assert "onVolver={() => acciones.setPage('chat')}" in app
    boundary = (ROOT / 'ui/react/src/components/ErrorBoundary.jsx').read_text(encoding='utf-8')
    assert 'getDerivedStateFromError' in boundary
    assert 'Algo falló al abrir esta pantalla' in boundary
    assert 'Volver al chat' in boundary and 'Reintentar' in boundary
    settings = (ROOT / 'ui/react/src/pages/Settings.jsx').read_text(encoding='utf-8')
    assert 'Array.isArray(healthCrudo)' in settings
    assert "String(m?.content ?? '')" in settings
