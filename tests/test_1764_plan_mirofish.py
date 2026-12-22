"""1.7.64 — plan post-MiroFish aprobado por Mateo."""
from pathlib import Path

from services.downloader import (DEFAULT_FIRST_MODEL_ID, MODELS_CATALOG,
                                 catalog_entries, requisitos_modelo,
                                 tabla_requisitos)

ROOT = Path(__file__).resolve().parents[1]


def test_modelo_chico_por_defecto_es_ligero_del_catalogo():
    entry = MODELS_CATALOG[DEFAULT_FIRST_MODEL_ID]
    assert entry['kind'] == 'light'
    assert entry['size_gb'] <= 2  # primera descarga corta
    assert entry['min_ram_gb'] <= 6


def test_catalogo_marca_default_y_requisitos():
    items = catalog_entries()
    marcados = [i for i in items if i['default_first']]
    assert [i['id'] for i in marcados] == [DEFAULT_FIRST_MODEL_ID]
    for i in items:
        r = i['requisitos']
        assert r['ram_min_gb'] == i['min_ram_gb']
        assert r['ram_recomendada_gb'] >= r['ram_min_gb']
        assert r['vram_gpu_completa_gb'] > i['size_gb']
        assert r['corre_en_cpu'] is True


def test_tabla_requisitos_deriva_del_catalogo_real():
    filas = tabla_requisitos()
    assert len(filas) == 5
    tamanos = [f['size_gb'] for f in filas]
    assert tamanos == sorted(tamanos)
    for f in filas:
        entry = MODELS_CATALOG[f['id']]
        assert f['size_gb'] == entry['size_gb']
        assert f['ram_min_gb'] == entry['min_ram_gb']
        assert f == {**f, **requisitos_modelo(entry)}


def test_bienvenida_mensaje_y_modelo_ligero():
    onb = (ROOT / 'ui/react/src/pages/Onboarding.jsx').read_text(encoding='utf-8')
    assert 'Tus cosas nunca salen de tu PC' in onb
    assert 'Gratis, sin suscripción' in onb
    assert 'defaultFirstModel' in onb
    assert 'Descargar el modelo ligero y empezar' in onb
    # Ya no se recomienda el modelo grande al primer arranque.
    assert 'recommended?.general' not in onb


def test_modelos_muestra_tabla_requisitos():
    models = (ROOT / 'ui/react/src/pages/Models.jsx').read_text(encoding='utf-8')
    assert 'tablaRequisitos' in models
    assert 'Qué necesita tu PC' in models
    assert 'CPU: sí' in models


def test_estado_expone_default_y_tabla():
    ws = (ROOT / 'ui/webstudio.py').read_text(encoding='utf-8')
    assert "'defaultFirstModel': DEFAULT_FIRST_MODEL_ID" in ws
    assert "'tablaRequisitos': tabla_requisitos()" in ws
    # firstRun solo sin modelos: no se pisa una elección ya hecha.
    assert "'firstRun': not models" in ws
