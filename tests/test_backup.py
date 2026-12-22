import sqlite3
from pathlib import Path

import services.backup as backup
from services.backup import create_backup, list_backups


def _prepare(tmp_path, monkeypatch):
    """Aísla DATA y BACKUPS en carpetas temporales y silencia la auditoría."""
    data = tmp_path / 'data'
    data.mkdir()
    backups = tmp_path / 'backups'
    backups.mkdir()
    monkeypatch.setattr(backup, 'DATA', data)
    monkeypatch.setattr(backup, 'BACKUPS', backups)
    monkeypatch.setattr(backup, 'audit', lambda *a, **k: None)

    db = data / 'mateo.db'
    connection = sqlite3.connect(db)
    connection.execute('CREATE TABLE mensajes(texto TEXT)')
    connection.execute("INSERT INTO mensajes VALUES('hola')")
    connection.commit()
    connection.close()

    (data / 'settings.json').write_text('{"model": "x"}', encoding='utf-8')
    return data, backups, db


def test_create_backup_copies_user_data(tmp_path, monkeypatch):
    data, backups, db = _prepare(tmp_path, monkeypatch)
    info = create_backup()

    folder = Path(info['path'])
    assert folder.is_dir()
    assert (folder / 'mateo.db').exists()
    assert (folder / 'settings.json').exists()
    assert info['files'] >= 2
    assert info['skipped'] == []
    assert (folder / 'manifest.json').exists()


def test_backup_database_is_readable(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    info = create_backup()

    copied = Path(info['path']) / 'mateo.db'
    connection = sqlite3.connect(copied)
    rows = connection.execute('SELECT texto FROM mensajes').fetchall()
    connection.close()
    assert rows == [('hola',)]


def test_backup_skips_wal_auxiliary_files(tmp_path, monkeypatch):
    # Los .db-wal y .db-shm se copiaban tal cual: un -wal desincronizado junto
    # a un .db ya consolidado puede dejar la copia ilegible al restaurarla.
    data, backups, db = _prepare(tmp_path, monkeypatch)
    (data / 'mateo.db-wal').write_bytes(b'basura')
    (data / 'mateo.db-shm').write_bytes(b'basura')
    (data / 'settings.tmp').write_text('temporal', encoding='utf-8')

    info = create_backup()
    folder = Path(info['path'])
    assert not (folder / 'mateo.db-wal').exists()
    assert not (folder / 'mateo.db-shm').exists()
    assert not (folder / 'settings.tmp').exists()


def test_two_backups_in_the_same_second_do_not_collide(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    first = create_backup()
    second = create_backup()
    assert first['path'] != second['path']
    assert Path(first['path']).is_dir() and Path(second['path']).is_dir()


def test_list_backups_reports_newest_first(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    created = [create_backup()['id'] for _ in range(3)]
    listed = [b['id'] for b in list_backups()]
    assert set(listed) == set(created)
    assert listed == sorted(listed, reverse=True)
    assert all(b['files'] >= 2 for b in list_backups())


def test_list_backups_without_manifest_still_works(tmp_path, monkeypatch):
    _, backups, _ = _prepare(tmp_path, monkeypatch)
    folder = backups / 'backup_20200101_000000'
    folder.mkdir()
    (folder / 'algo.txt').write_text('x', encoding='utf-8')
    listed = list_backups()
    assert listed[0]['id'] == 'backup_20200101_000000'
    assert listed[0]['files'] == 1


def test_prune_keeps_only_the_ten_most_recent(tmp_path, monkeypatch):
    _, backups, _ = _prepare(tmp_path, monkeypatch)
    for index in range(15):
        (backups / f'backup_2020010{index // 10}_{index:06d}').mkdir()
    backup._prune()
    remaining = sorted(p.name for p in backups.glob('backup_*'))
    assert len(remaining) == backup.MAX_BACKUPS


def test_create_backup_without_database_files(tmp_path, monkeypatch):
    data = tmp_path / 'data'
    data.mkdir()
    backups = tmp_path / 'backups'
    backups.mkdir()
    monkeypatch.setattr(backup, 'DATA', data)
    monkeypatch.setattr(backup, 'BACKUPS', backups)
    monkeypatch.setattr(backup, 'audit', lambda *a, **k: None)

    info = create_backup()
    assert info['files'] == 0
    assert Path(info['path']).is_dir()
