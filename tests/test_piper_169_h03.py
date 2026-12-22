"""Hallazgo 3 (1.6.9, MEDIA) — Piper: el manifiesto fuera de la transacción.

`services/piper_tts.py::_atomic_replace_dir` movía el directorio anterior
con `os.replace(target, backup)` y calculaba su manifiesto con
`_snapshot_dir(backup)` ANTES del `try` que protege la sustitución: si el
cálculo del manifiesto fallaba después del movimiento, no se ejecutaba la
restauración prevista y Piper quedaba fuera de su ubicación original. El
arreglo mete el movimiento y el manifiesto DENTRO de la transacción
protegida: cualquier fallo posterior al movimiento (incluido el del
manifiesto) entra en el rollback verificado —mismo patrón
`RollbackParcialError` que ya usaba la función— y si el manifiesto no se
puede calcular ni recalculándolo desde el respaldo, el respaldo se
conserva para restaurarlo a mano. Si falla el propio movimiento, el
original sigue en su sitio y no hay nada que restaurar.

Las pruebas simulan los fallos con `monkeypatch` sobre `_snapshot_dir` y
`os.replace`: no hace falta romper el disco de verdad para comprobar el
camino de rollback. Todo con rutas temporales locales, sin descargar nada.
"""
import os
import shutil
from pathlib import Path

import pytest

import services.piper_tts as piper
from services.piper_tts import _atomic_replace_dir, _snapshot_dir
from services.voice import RollbackParcialError

ORIGINAL = {'piper.exe': b'VIEJO', 'espeak-ng-data/a.txt': b'viejo'}
NUEVO = {'piper.exe': b'NUEVO', 'espeak-ng-data/a.txt': b'nuevo'}


def _arbol(base, archivos):
    base = Path(base)
    for rel, datos in archivos.items():
        ruta = base / rel
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(datos)
    return base


def _contenido(base):
    base = Path(base)
    return {p.relative_to(base).as_posix(): p.read_bytes()
            for p in base.rglob('*') if p.is_file()}


def _restos_transaccion(padre):
    """Temporales de la transacción que no deberían quedar tras cada test."""
    return [p for p in Path(padre).iterdir()
            if '.bak-' in p.name or '.restore-' in p.name]


def test_manifiesto_que_falla_tras_mover_restaura_el_original(tmp_path, monkeypatch):
    """H-03 (1.6.9): si `_snapshot_dir` falla DESPUÉS de mover el original,
    el rollback verificado restaura la versión anterior y se relanza el
    error original (no un `RollbackParcialError`: la restauración sí se
    pudo confirmar)."""
    real_snapshot = _snapshot_dir
    llamadas = {'n': 0}

    def _snapshot_falla_una_vez(root):
        llamadas['n'] += 1
        if llamadas['n'] == 1:
            raise OSError('fallo simulado al calcular el manifiesto')
        return real_snapshot(root)

    monkeypatch.setattr(piper, '_snapshot_dir', _snapshot_falla_una_vez)
    target = _arbol(tmp_path / 'piper', ORIGINAL)
    stage = _arbol(tmp_path / 'stage', NUEVO)

    with pytest.raises(OSError, match='fallo simulado al calcular el manifiesto'):
        _atomic_replace_dir(stage, target)

    # La versión anterior volvió a su sitio, verificada contra el respaldo.
    assert _contenido(target) == ORIGINAL
    assert llamadas['n'] >= 3  # manifiesto, copia restaurada, destino restaurado
    assert _restos_transaccion(tmp_path) == []


def test_manifiesto_imposible_de_calcular_conserva_el_respaldo(tmp_path, monkeypatch):
    """H-03 (1.6.9): si el manifiesto no se puede calcular ni siquiera
    recalculándolo desde el respaldo, no hay restauración verificable
    posible: se lanza `RollbackParcialError`, el respaldo SE CONSERVA con
    su ruta en el mensaje y el destino queda sin restaurar (no se inventa
    una restauración sin verificar)."""
    def _snapshot_siempre_falla(root):
        raise OSError('no se puede leer el respaldo')

    monkeypatch.setattr(piper, '_snapshot_dir', _snapshot_siempre_falla)
    target = _arbol(tmp_path / 'piper', ORIGINAL)
    stage = _arbol(tmp_path / 'stage', NUEVO)

    with pytest.raises(RollbackParcialError) as excinfo:
        _atomic_replace_dir(stage, target)

    assert 'respaldo se conserva' in str(excinfo.value)
    assert not target.exists()  # movido y no restaurado: no se finge nada
    restos = _restos_transaccion(tmp_path)
    assert len(restos) == 1
    assert str(restos[0]) in str(excinfo.value)  # la ruta está en el mensaje
    assert _contenido(restos[0]) == ORIGINAL  # el respaldo trae lo viejo


def test_fallo_del_movimiento_deja_el_original_en_su_sitio(tmp_path, monkeypatch):
    """H-03 (1.6.9): si falla el propio `os.replace(target, backup)`, el
    original nunca se movió: se relanza el error tal cual, sin intentar
    ningún rollback y sin dejar temporales."""
    real_replace = os.replace
    llamadas = {'n': 0}

    def _replace_falla_una_vez(src, dst):
        llamadas['n'] += 1
        if llamadas['n'] == 1:
            raise OSError('fallo simulado al mover el original')
        return real_replace(src, dst)

    monkeypatch.setattr(os, 'replace', _replace_falla_una_vez)
    target = _arbol(tmp_path / 'piper', ORIGINAL)
    stage = _arbol(tmp_path / 'stage', NUEVO)

    with pytest.raises(OSError, match='fallo simulado al mover el original'):
        _atomic_replace_dir(stage, target)

    assert _contenido(target) == ORIGINAL  # nunca se movió
    assert _contenido(stage) == NUEVO
    assert _restos_transaccion(tmp_path) == []


def test_reemplazo_normal_sigue_funcionando(tmp_path):
    """Regresión: sin fallos, el reemplazo sustituye el directorio, devuelve
    True y no deja respaldo ni temporales."""
    target = _arbol(tmp_path / 'piper', ORIGINAL)
    stage = _arbol(tmp_path / 'stage', NUEVO)

    assert _atomic_replace_dir(stage, target) is True
    assert _contenido(target) == NUEVO
    assert not stage.exists()
    assert _restos_transaccion(tmp_path) == []


def test_reemplazo_sin_version_anterior_sigue_funcionando(tmp_path):
    """Regresión: si no había versión anterior, el reemplazo instala el
    stage y devuelve False (no había nada que sustituir)."""
    target = tmp_path / 'piper'
    stage = _arbol(tmp_path / 'stage', NUEVO)

    assert _atomic_replace_dir(stage, target) is False
    assert _contenido(target) == NUEVO
    assert _restos_transaccion(tmp_path) == []
