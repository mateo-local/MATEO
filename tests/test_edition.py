from core.edition import FEATURES, describe, enabled


def test_every_advertised_feature_is_enabled():
    # En RC9 'voice' y 'vision' decían True sin estar conectadas a nada. Estas
    # banderas deben describir lo que la interfaz ofrece de verdad.
    for key in ('chat', 'knowledge', 'projects', 'voice', 'vision',
                'safe_terminal', 'model_manager', 'backups', 'memory', 'tasks'):
        assert enabled(key) is True, key


def test_unknown_feature_is_disabled():
    assert enabled('teletransporte') is False
    assert enabled('') is False


def test_describe_covers_every_feature():
    items = describe()
    assert {item['key'] for item in items} == set(FEATURES)
    for item in items:
        assert item['label']
        assert isinstance(item['enabled'], bool)


def test_describe_has_spanish_labels():
    labels = {item['key']: item['label'] for item in describe()}
    assert labels['knowledge'] == 'Conocimiento local'
    assert labels['safe_terminal'] == 'Terminal restringida'
