import json

import core.config as config


def test_default_covers_every_setting_the_ui_reads():
    # Antes faltaban top_p, repeat_penalty y max_tokens: la interfaz los leía
    # con sus propios valores por defecto escritos a mano en JavaScript, así
    # que cambiar DEFAULT no tenía ningún efecto y los dos sitios podían
    # divergir sin que nadie se enterara.
    for key in ('model', 'temperature', 'top_p', 'repeat_penalty', 'max_tokens',
                'num_ctx', 'profile', 'theme', 'terminal', 'autoname',
                'knowledge_enabled', 'knowledge_sources'):
        assert key in config.DEFAULT, f'falta {key} en DEFAULT'


def test_sanitize_fills_missing_keys():
    result = config._sanitize({})
    for key, value in config.DEFAULT.items():
        assert result[key] == value


def test_sanitize_clamps_out_of_range_values():
    result = config._sanitize({'num_ctx': 1, 'temperature': 99, 'max_tokens': 10 ** 9,
                               'top_p': -3, 'repeat_penalty': 12})
    assert result['num_ctx'] == config.LIMITS['num_ctx'][0]
    assert result['temperature'] == config.LIMITS['temperature'][1]
    assert result['max_tokens'] == config.LIMITS['max_tokens'][1]
    assert result['top_p'] == config.LIMITS['top_p'][0]
    assert result['repeat_penalty'] == config.LIMITS['repeat_penalty'][1]


def test_sanitize_rejects_unknown_profile():
    assert config._sanitize({'profile': 'Inventado'})['profile'] == config.DEFAULT['profile']
    assert config._sanitize({'profile': 'Profesor'})['profile'] == 'Profesor'


def test_sanitize_ignores_wrong_types():
    result = config._sanitize({'temperature': 'caliente', 'terminal': 'sí', 'model': 42})
    assert result['temperature'] == config.DEFAULT['temperature']
    assert result['terminal'] is True
    assert result['model'] == ''


def test_sanitize_tolerates_non_dict_input():
    assert config._sanitize(['no', 'es', 'un', 'dict']) == dict(config.DEFAULT)
    assert config._sanitize(None) == dict(config.DEFAULT)


def test_load_settings_recovers_from_corrupt_file(tmp_path, monkeypatch):
    bad = tmp_path / 'settings.json'
    bad.write_text('{ esto no es json', encoding='utf-8')
    monkeypatch.setattr(config, 'SETTINGS', bad)

    loaded = config.load_settings()
    assert loaded == dict(config.DEFAULT)
    # El archivo roto se aparta para poder revisarlo en lugar de perderse.
    assert bad.with_suffix('.json.corrupto').exists()


def test_load_settings_returns_defaults_when_file_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'SETTINGS', tmp_path / 'no_existe.json')
    assert config.load_settings() == dict(config.DEFAULT)


def test_save_settings_is_atomic_and_sanitized(tmp_path, monkeypatch):
    target = tmp_path / 'settings.json'
    monkeypatch.setattr(config, 'SETTINGS', target)

    config.save_settings({'temperature': 0.3, 'num_ctx': 4096, 'inventado': 'x'})

    data = json.loads(target.read_text(encoding='utf-8'))
    assert data['temperature'] == 0.3
    assert data['num_ctx'] == 4096
    assert 'inventado' not in data
    # No queda ningún temporal a medias.
    assert not list(tmp_path.glob('*.tmp'))


def test_save_settings_clamps_before_writing(tmp_path, monkeypatch):
    target = tmp_path / 'settings.json'
    monkeypatch.setattr(config, 'SETTINGS', target)
    config.save_settings({'num_ctx': 999999})
    assert json.loads(target.read_text(encoding='utf-8'))['num_ctx'] == config.LIMITS['num_ctx'][1]
