"""Regresiones de la 1.7.23: los 3 problemas de services/backup.py que
encontró la revisión de Claude (gratis) del 2026-12-15.

1. `with sqlite3.connect(...)` no cierra la conexión (solo commit/rollback):
   en Windows el archivo queda bloqueado y `_prune()` puede fallar en
   silencio. Arreglo: `contextlib.closing` en ambas conexiones.
2. El fallback `shutil.copy2` reintroducía el bug del WAL: si la base estaba
   bloqueada, copiaba el .db crudo sin su -wal y la copia incompleta quedaba
   marcada como copiada. Arreglo: copy2 solo si el archivo no es una base
   válida; si es válida pero falla, False (sale en `skipped`).
3. Un backup incompleto contaba como válido y `_prune()` podía borrar la
   copia buena más antigua. Arreglo: si no se copió nada o alguna base quedó
   en `skipped`, no podar y registrar `backup_incomplete`.
"""
import sqlite3
from types import SimpleNamespace

import services.backup as backup
from services.backup import create_backup


def _prepare(tmp_path, monkeypatch):
    """Aísla DATA y BACKUPS en carpetas temporales y captura la auditoría."""
    data = tmp_path / 'data'
    data.mkdir()
    backups = tmp_path / 'backups'
    backups.mkdir()
    monkeypatch.setattr(backup, 'DATA', data)
    monkeypatch.setattr(backup, 'BACKUPS', backups)
    eventos = []
    monkeypatch.setattr(backup, 'audit',
                        lambda evento, detalle='': eventos.append((evento, detalle)))
    return data, backups, eventos


def _crear_db(path):
    connection = sqlite3.connect(path)
    connection.execute('CREATE TABLE mensajes(texto TEXT)')
    connection.execute("INSERT INTO mensajes VALUES('hola')")
    connection.commit()
    connection.close()


def _carpetas_viejas(backups, cuantas=backup.MAX_BACKUPS):
    for index in range(cuantas):
        (backups / f'backup_20200101_{index:06d}').mkdir()


# ---------------------------------------------------------- 1: cierre real

def test_copy_database_cierra_ambas_conexiones(tmp_path, monkeypatch):
    # El `with` de sqlite3 no cierra: sin `closing`, close() nunca se llama
    # y en Windows el archivo queda bloqueado. Este test falla con el código
    # de la 1.7.22 (ninguna conexión se cerraba).
    cerradas = []

    class ConexionFalsa:
        def __init__(self, nombre):
            self.nombre = nombre

        def backup(self, destino):
            pass

        def close(self):
            cerradas.append(self.nombre)

        # El código viejo usaba la conexión como context manager.
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    nombres = iter(['origen', 'destino'])
    monkeypatch.setattr(backup, 'sqlite3', SimpleNamespace(
        connect=lambda *a, **k: ConexionFalsa(next(nombres)),
        Error=sqlite3.Error,
        OperationalError=sqlite3.OperationalError,
        DatabaseError=sqlite3.DatabaseError,
    ))

    assert backup._copy_database(tmp_path / 'mateo.db',
                                 tmp_path / 'copia.db') is True
    # closing() cierra en orden inverso (destino, origen); lo que importa
    # es que ambas se cierren.
    assert sorted(cerradas) == ['destino', 'origen']


# ------------------------------------------- 2: fallback solo para no-base

def _sqlite3_que_falla_en_backup(excepcion):
    class ConexionFalsa:
        def backup(self, destino):
            raise excepcion

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    return SimpleNamespace(
        connect=lambda *a, **k: ConexionFalsa(),
        Error=sqlite3.Error,
        OperationalError=sqlite3.OperationalError,
        DatabaseError=sqlite3.DatabaseError,
    )


def test_base_bloqueada_no_se_copia_cruda(tmp_path, monkeypatch):
    # OperationalError (base válida pero bloqueada): NO debe caer al copy2,
    # porque copiar el .db sin su -wal es la copia incompleta que se quiere
    # evitar. Con la 1.7.22 devolvía True y creaba el destino crudo.
    source = tmp_path / 'mateo.db'
    _crear_db(source)
    target = tmp_path / 'copia.db'
    monkeypatch.setattr(backup, 'sqlite3', _sqlite3_que_falla_en_backup(
        sqlite3.OperationalError('database is locked')))

    assert backup._copy_database(source, target) is False
    assert not target.exists()


def test_archivo_que_no_es_base_se_copia_tal_cual(tmp_path):
    # DatabaseError real: el archivo no es SQLite, no hay WAL que perder y
    # el fallback copy2 sigue siendo correcto.
    source = tmp_path / 'mateo.db'
    source.write_bytes(b'esto no es una base sqlite' * 10)
    target = tmp_path / 'copia.db'

    assert backup._copy_database(source, target) is True
    assert target.read_bytes() == source.read_bytes()


# ------------------------------------------------- 3: no podar si incompleto

def test_backup_incompleto_no_poda_las_copias_buenas(tmp_path, monkeypatch):
    # Con la 1.7.22, aunque mateo.db fallara, _prune() borraba la copia
    # buena más antigua. Ahora deben quedar las 10 viejas + la nueva.
    data, backups, eventos = _prepare(tmp_path, monkeypatch)
    _crear_db(data / 'mateo.db')
    (data / 'settings.json').write_text('{"model": "x"}', encoding='utf-8')
    _carpetas_viejas(backups)
    monkeypatch.setattr(backup, '_copy_database', lambda s, t: False)

    info = create_backup()

    assert 'mateo.db' in info['skipped']
    assert len(list(backups.glob('backup_*'))) == backup.MAX_BACKUPS + 1
    assert any(evento == 'backup_incomplete' for evento, _ in eventos)


def test_backup_sin_nada_copiado_no_poda(tmp_path, monkeypatch):
    _, backups, eventos = _prepare(tmp_path, monkeypatch)
    _carpetas_viejas(backups)

    info = create_backup()

    assert info['files'] == 0
    assert len(list(backups.glob('backup_*'))) == backup.MAX_BACKUPS + 1
    assert any(evento == 'backup_incomplete' for evento, _ in eventos)


def test_backup_completo_si_poda(tmp_path, monkeypatch):
    # La poda normal no se rompe: con todo copiado quedan MAX_BACKUPS.
    data, backups, eventos = _prepare(tmp_path, monkeypatch)
    _crear_db(data / 'mateo.db')
    (data / 'settings.json').write_text('{"model": "x"}', encoding='utf-8')
    _carpetas_viejas(backups)

    info = create_backup()

    assert info['skipped'] == []
    assert len(list(backups.glob('backup_*'))) == backup.MAX_BACKUPS
    assert not any(evento == 'backup_incomplete' for evento, _ in eventos)
