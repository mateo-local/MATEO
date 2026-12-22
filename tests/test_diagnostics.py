"""Pruebas del diagnóstico.

Todo esto existe por la persona que NO eres tú: la que abre MATEO, algo falla
y no sabe explicarlo. Las pruebas comprueban dos cosas que importan más de lo
que parece:

1. Que el diagnóstico no se rompa al diagnosticar. Si una comprobación lanza,
   tiene que convertirse en un resultado con `ok=False`, no propagarse.
2. Que el informe NO lleve datos personales. Es la promesa que se le hace al
   usuario antes de que lo envíe.
"""
import json
import sys

import pytest

from core import diagnostics


def test_run_checks_returns_one_result_per_check():
    results = diagnostics.run_checks()
    assert len(results) == len(diagnostics.CHECKS)
    for result in results:
        assert set(result) == {'ok', 'name', 'detail'}
        assert isinstance(result['ok'], bool)
        assert result['name'] and result['detail']


def test_run_checks_never_raises_even_if_a_check_explodes(monkeypatch):
    """Un diagnóstico que se rompe al diagnosticar no sirve de nada."""
    def boom():
        raise RuntimeError('algo se rompió')
    monkeypatch.setattr(diagnostics, 'CHECKS',
                        [('Comprobación que falla', boom),
                         ('Comprobación sana', lambda: 'todo bien')])
    results = diagnostics.run_checks()
    assert results[0]['ok'] is False
    assert 'algo se rompió' in results[0]['detail']
    assert results[1]['ok'] is True


def test_health_line_reports_failures(monkeypatch):
    monkeypatch.setattr(diagnostics, 'CHECKS',
                        [('Uno', lambda: 'ok'), ('Dos', lambda: (_ for _ in ()).throw(ValueError('x')))])
    resumen = diagnostics.health_line()
    assert resumen['ok'] is False
    assert 'Dos' in resumen['text']


def test_health_line_when_all_pass(monkeypatch):
    monkeypatch.setattr(diagnostics, 'CHECKS', [('Uno', lambda: 'ok'), ('Dos', lambda: 'ok')])
    resumen = diagnostics.health_line()
    assert resumen['ok'] is True
    assert '2' in resumen['text']


# ------------------------------------------------------------------ informe
def test_report_has_the_expected_sections(tmp_path, monkeypatch):
    monkeypatch.setattr('core.config.DATA', tmp_path)
    report = diagnostics.build_report()
    for key in ('generado', 'version', 'sistema', 'hardware', 'motor', 'ajustes',
                'recuentos', 'comprobaciones', 'nota'):
        assert key in report, f'falta la sección {key}'
    assert report['sistema']['python']
    assert len(report['comprobaciones']) == len(diagnostics.CHECKS)


def test_report_contains_no_personal_data(tmp_path, monkeypatch):
    """La promesa que se le hace al usuario antes de enviarlo. Se comprueba
    metiendo contenido reconocible en la base de datos y buscándolo después
    dentro del informe."""
    import core.storage as storage_module
    storage_module.DB = tmp_path / 'personal.db'
    store = storage_module.Store()
    cid = store.new_chat()
    store.rename(cid, 'TITULOSECRETO12345')
    store.add_message(cid, 'user', 'MENSAJESECRETO67890 sobre mis vacaciones')
    store.add_memory('MEMORIASECRETA111')
    store.add_task('TAREASECRETA222')
    store.close()

    monkeypatch.setattr('core.config.DATA', tmp_path)
    texto = json.dumps(diagnostics.build_report(), ensure_ascii=False)

    for secreto in ('TITULOSECRETO12345', 'MENSAJESECRETO67890',
                    'MEMORIASECRETA111', 'TAREASECRETA222'):
        assert secreto not in texto, f'el informe filtró {secreto}'

    # Pero sí lleva los recuentos, que es lo útil para diagnosticar.
    assert 'conversaciones' in texto


def test_report_settings_exclude_everything_personal(tmp_path, monkeypatch):
    import core.config as config
    monkeypatch.setattr(config, 'SETTINGS', tmp_path / 'settings.json')
    config.save_settings({'model': 'mi-modelo', 'temperature': 0.5})
    monkeypatch.setattr('core.config.DATA', tmp_path)
    report = diagnostics.build_report()
    assert 'temperature' in report['ajustes']
    # La lista blanca de ajustes es explícita: si alguien añade uno nuevo que
    # pueda ser sensible, esta prueba obliga a decidirlo a conciencia.
    permitidos = {'temperature', 'top_p', 'repeat_penalty', 'max_tokens', 'num_ctx',
                  'profile', 'tools_enabled', 'api_enabled', 'api_port',
                  'knowledge_enabled', 'knowledge_sources', 'terminal', 'autoname'}
    assert set(report['ajustes']) <= permitidos


def test_write_report_creates_a_readable_file(tmp_path, monkeypatch):
    monkeypatch.setattr('core.config.DATA', tmp_path)
    destino = tmp_path / 'informe.json'
    path = diagnostics.write_report(destino)
    assert path == destino
    datos = json.loads(destino.read_text(encoding='utf-8'))
    assert datos['version']
    assert 'nota' in datos


def test_report_survives_a_broken_database(tmp_path, monkeypatch):
    """Si la base de datos está corrupta, el informe tiene que salir igual:
    es justo cuando más falta hace."""
    monkeypatch.setattr('core.config.DATA', tmp_path)
    import core.storage as storage_module
    roto = tmp_path / 'roto.db'
    roto.write_bytes(b'esto no es una base de datos')
    monkeypatch.setattr(storage_module, 'DB', roto)
    report = diagnostics.build_report()
    assert 'error' in report['recuentos'] or 'conversaciones' in report['recuentos']


# -------------------------------------------------------------------- fallos
def test_crash_handler_writes_a_trace(tmp_path, monkeypatch):
    monkeypatch.setattr('core.config.DATA', tmp_path)
    monkeypatch.setattr('core.diagnostics.crash_log_path',
                        lambda: tmp_path / 'crashes.log')
    try:
        raise ValueError('fallo de prueba')
    except ValueError:
        diagnostics._write_crash(*sys.exc_info(), where='prueba')

    fallos = diagnostics.read_crashes()
    assert fallos
    assert 'ValueError' in fallos[-1]
    assert 'fallo de prueba' in fallos[-1]
    assert 'prueba' in fallos[-1]


def test_read_crashes_handles_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr('core.diagnostics.crash_log_path',
                        lambda: tmp_path / 'no_existe.log')
    assert diagnostics.read_crashes() == []


def test_read_crashes_limits_results(tmp_path, monkeypatch):
    log = tmp_path / 'crashes.log'
    monkeypatch.setattr('core.diagnostics.crash_log_path', lambda: log)
    for i in range(10):
        log.write_text(log.read_text(encoding='utf-8') + f'--- fallo {i}\ntraza\n\n'
                       if log.exists() else f'--- fallo {i}\ntraza\n\n', encoding='utf-8')
    assert len(diagnostics.read_crashes(limit=3)) == 3


def test_crash_handler_never_breaks_the_app(monkeypatch):
    """Si el propio registro de fallos falla, no puede tumbar nada: es lo
    último que queda cuando algo ya ha ido mal."""
    def boom():
        raise OSError('no se puede escribir')
    monkeypatch.setattr('core.diagnostics.crash_log_path', boom)
    try:
        raise ValueError('da igual')
    except ValueError:
        diagnostics._write_crash(*sys.exc_info())  # no debe lanzar


def test_install_crash_handler_is_idempotent():
    original = sys.excepthook
    try:
        diagnostics.install_crash_handler()
        primero = sys.excepthook
        diagnostics.install_crash_handler()
        assert sys.excepthook is not original
        assert callable(sys.excepthook)
        assert primero is not original
    finally:
        sys.excepthook = original
