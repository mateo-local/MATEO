"""Rutinas aprendidas de Jarvis — sugiere hábitos reales, no
ejecuta nada (1.7.29).

Si Mateo abre Spotify casi cada mañana a las 8, Jarvis puede
decirlo: «son las 8:05 y a esta hora sueles abrir Spotify, ¿lo
hago?». Eso es todo lo que hace este módulo: registrar acciones con
su hora, detectar el patrón y devolver el texto de la sugerencia.
Nunca ejecuta la acción: quien llama pregunta, Mateo confirma (o
no) y la confirmación de siempre manda.

Para no ser un pesado ni inventar hábitos, la sugerencia exige
patrón de verdad:

· La misma acción al menos 3 veces en días DISTINTOS (tres veces el
  mismo día es un antojo, no un hábito; un solo evento nunca
  sugiere nada).
· Dentro de ±`ventana_min` minutos de la hora actual (45 por
  defecto), contando el cruce de medianoche.
· Que hoy no se haya hecho ya esa acción y que no se haya sugerido
  ya hoy: una sugerencia al día por hábito, como mucho.
· Que Mateo no la haya silenciado («no me sugieras eso»):
  `silenciar()` es persistente hasta que `reactivar()` lo deshaga.

Todo local: un SQLite propio, sin red y sin dependencias nuevas,
con el mismo patrón de `memoria_larga` (conexión por operación, sin
handles abiertos que peleen con Windows).
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path

from services.jarvis import normalizar

MIN_DIAS = 3          # días distintos para que sea hábito
VENTANA_DEFECTO = 45  # minutos a cada lado de la hora actual
MAX_ACCION = 200


def _limpiar_accion(accion):
    limpio = ' '.join(str(accion or '').split()).strip(' .')
    if not limpio:
        raise ValueError('La acción no puede estar vacía.')
    return limpio[:MAX_ACCION]


def _minutos_del_dia(momento):
    return momento.hour * 60 + momento.minute


def _distancia_minutos(a, b):
    """Distancia circular en minutos entre dos horas del día:
    23:50 y 00:10 están a 20 minutos, no a 1.420."""
    diferencia = abs(a - b) % 1440
    return min(diferencia, 1440 - diferencia)


class RutinasAprendidas:
    """Hábitos en un SQLite local. `db_path` es la ruta del archivo
    (su carpeta se crea si falta)."""

    def __init__(self, db_path):
        self._ruta = Path(db_path)
        self._lock = threading.Lock()
        self._ruta.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conectar()) as db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS eventos('
                'id INTEGER PRIMARY KEY AUTOINCREMENT,'
                'accion TEXT NOT NULL,'
                'accion_norm TEXT NOT NULL,'
                'fecha TEXT NOT NULL,'
                'minutos INTEGER NOT NULL,'
                'registrado_en TEXT NOT NULL)')
            db.execute(
                'CREATE TABLE IF NOT EXISTS silencios('
                'accion_norm TEXT PRIMARY KEY,'
                'accion TEXT NOT NULL,'
                'creado_en TEXT NOT NULL)')
            db.execute(
                'CREATE TABLE IF NOT EXISTS sugerencias('
                'accion_norm TEXT NOT NULL,'
                'fecha TEXT NOT NULL,'
                'PRIMARY KEY(accion_norm, fecha))')
            db.commit()

    def _conectar(self):
        db = sqlite3.connect(self._ruta, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA busy_timeout=10000')
        return db

    # -------------------------------------------------------- registro
    def registrar(self, accion, ahora=None):
        """Anota que `accion` acaba de pasar. Devuelve
        ``{accion, registrado_en}``. Acción vacía: ValueError y no
        se guarda nada."""
        accion = _limpiar_accion(accion)
        ahora = ahora or datetime.now()
        registrado = ahora.isoformat(timespec='seconds')
        with self._lock, closing(self._conectar()) as db:
            db.execute(
                'INSERT INTO eventos(accion, accion_norm, fecha, '
                'minutos, registrado_en) VALUES(?,?,?,?,?)',
                (accion, normalizar(accion),
                 ahora.date().isoformat(),
                 _minutos_del_dia(ahora), registrado))
            db.commit()
        return {'accion': accion, 'registrado_en': registrado}

    # ------------------------------------------------------ sugerencia
    def sugerencia(self, ahora=None, ventana_min=VENTANA_DEFECTO):
        """``{accion, veces, dias, mensaje}`` si hay un hábito real
        a esta hora, o None. Al devolverla queda marcada como
        sugerida hoy, así que llamarla otra vez hoy devuelve None
        para esa acción (puede salir otro hábito distinto).

        Solo sugiere texto: no ejecuta nada ni marca la acción como
        hecha. Si Mateo acepta y la acción pasa, quien llama la
        registra con `registrar()` como cualquier otra vez.
        """
        ahora = ahora or datetime.now()
        ventana = max(0, int(ventana_min))
        hoy = ahora.date().isoformat()
        minutos_ahora = _minutos_del_dia(ahora)
        with self._lock, closing(self._conectar()) as db:
            eventos = db.execute(
                'SELECT accion, accion_norm, fecha, minutos, '
                'registrado_en FROM eventos').fetchall()
            silenciadas = {fila['accion_norm'] for fila in db.execute(
                'SELECT accion_norm FROM silencios')}
            sugeridas_hoy = {fila['accion_norm'] for fila in
                             db.execute(
                                 'SELECT accion_norm FROM '
                                 'sugerencias WHERE fecha=?', (hoy,))}
            hechas_hoy = {fila['accion_norm'] for fila in eventos
                          if fila['fecha'] == hoy}

            por_accion = {}
            for fila in eventos:
                if fila['fecha'] == hoy:
                    continue  # el patrón se aprende de días pasados
                if _distancia_minutos(fila['minutos'],
                                      minutos_ahora) > ventana:
                    continue
                grupo = por_accion.setdefault(fila['accion_norm'], {
                    'accion': fila['accion'], 'veces': 0,
                    'dias': set(), 'ultima': ''})
                grupo['veces'] += 1
                grupo['dias'].add(fila['fecha'])
                if fila['registrado_en'] >= grupo['ultima']:
                    grupo['ultima'] = fila['registrado_en']
                    grupo['accion'] = fila['accion']

            candidatos = []
            for norm, grupo in por_accion.items():
                if len(grupo['dias']) < MIN_DIAS:
                    continue
                if norm in silenciadas or norm in sugeridas_hoy \
                        or norm in hechas_hoy:
                    continue
                candidatos.append((len(grupo['dias']),
                                   grupo['veces'], grupo['ultima'],
                                   norm, grupo))
            if not candidatos:
                return None
            candidatos.sort(reverse=True)
            _dias, veces, _ultima, norm, grupo = candidatos[0]
            db.execute(
                'INSERT OR IGNORE INTO sugerencias(accion_norm, '
                'fecha) VALUES(?,?)', (norm, hoy))
            db.commit()

        accion = grupo['accion']
        mensaje = (
            f'Son las {ahora.hour}:{ahora.minute:02d} y a esta hora '
            f'sueles {accion} (lo has hecho {veces} veces en '
            f'{len(grupo["dias"])} días distintos). ¿Quieres que lo '
            'haga?')
        return {'accion': accion, 'veces': veces,
                'dias': len(grupo['dias']), 'mensaje': mensaje}

    # -------------------------------------------------------- silencio
    def silenciar(self, accion):
        """«No me sugieras eso»: deja de sugerir `accion` para
        siempre (hasta `reactivar`). No borra el historial: si un
        día se reactiva, el hábito sigue ahí. True si quedó
        silenciada."""
        accion = _limpiar_accion(accion)
        with self._lock, closing(self._conectar()) as db:
            db.execute(
                'INSERT OR REPLACE INTO silencios(accion_norm, '
                'accion, creado_en) VALUES(?,?,?)',
                (normalizar(accion), accion,
                 datetime.now().isoformat(timespec='seconds')))
            db.commit()
        return True

    def reactivar(self, accion=None):
        """Deshace el silencio de `accion`, o de todas si no se pasa
        ninguna. Devuelve cuántos silencios se quitaron."""
        with self._lock, closing(self._conectar()) as db:
            if accion is None:
                cursor = db.execute('DELETE FROM silencios')
            else:
                cursor = db.execute(
                    'DELETE FROM silencios WHERE accion_norm=?',
                    (normalizar(_limpiar_accion(accion)),))
            db.commit()
            return cursor.rowcount

    def esta_silenciada(self, accion):
        with self._lock, closing(self._conectar()) as db:
            fila = db.execute(
                'SELECT 1 FROM silencios WHERE accion_norm=?',
                (normalizar(str(accion or '')),)).fetchone()
        return fila is not None

    # --------------------------------------------------------- listado
    def listar_habitos(self):
        """Todos los hábitos registrados, más repetidos primero:
        ``[{accion, veces, dias, ultima_vez, silenciado}, ...]``.
        Incluye los que aún no llegan a patrón (dias < 3): es el
        listado honesto de lo registrado, no solo de lo sugerible.
        """
        with self._lock, closing(self._conectar()) as db:
            eventos = db.execute(
                'SELECT accion, accion_norm, fecha, registrado_en '
                'FROM eventos').fetchall()
            silenciadas = {fila['accion_norm'] for fila in db.execute(
                'SELECT accion_norm FROM silencios')}
        por_accion = {}
        for fila in eventos:
            grupo = por_accion.setdefault(fila['accion_norm'], {
                'accion': fila['accion'], 'veces': 0, 'dias': set(),
                'ultima_vez': ''})
            grupo['veces'] += 1
            grupo['dias'].add(fila['fecha'])
            if fila['registrado_en'] >= grupo['ultima_vez']:
                grupo['ultima_vez'] = fila['registrado_en']
                grupo['accion'] = fila['accion']
        habitos = [{
            'accion': grupo['accion'],
            'veces': grupo['veces'],
            'dias': len(grupo['dias']),
            'ultima_vez': grupo['ultima_vez'],
            'silenciado': norm in silenciadas,
        } for norm, grupo in por_accion.items()]
        habitos.sort(key=lambda h: (h['dias'], h['veces'],
                                    h['ultima_vez']), reverse=True)
        return habitos


    # [1.7.30] Respaldo cifrado: exportar/importar hábitos y silencios.
    def exportar(self):
        with self._lock, closing(self._conectar()) as db:
            eventos = [dict(f) for f in db.execute(
                'SELECT accion, accion_norm, fecha, minutos, '
                'registrado_en FROM eventos')]
            silencios = [dict(f) for f in db.execute(
                'SELECT accion_norm, accion, creado_en '
                'FROM silencios')]
        return {'eventos': eventos, 'silencios': silencios}

    def importar(self, datos):
        datos = datos if isinstance(datos, dict) else {}
        eventos, silencios = [], []
        for e in datos.get('eventos') or []:
            if isinstance(e, dict) and str(e.get('accion') or '').strip() \
                    and isinstance(e.get('minutos'), int):
                eventos.append((
                    str(e['accion'])[:200],
                    normalizar(e['accion']),
                    str(e.get('fecha') or '')[:10],
                    max(0, min(1439, e['minutos'])),
                    str(e.get('registrado_en') or '')[:40]))
        for s in datos.get('silencios') or []:
            if isinstance(s, dict) and str(s.get('accion') or '').strip():
                silencios.append((
                    normalizar(s['accion']), str(s['accion'])[:200],
                    str(s.get('creado_en') or '')[:40]))
        with self._lock, closing(self._conectar()) as db:
            db.execute('DELETE FROM eventos')
            db.execute('DELETE FROM silencios')
            db.execute('DELETE FROM sugerencias')
            db.executemany(
                'INSERT INTO eventos(accion, accion_norm, fecha, '
                'minutos, registrado_en) VALUES(?,?,?,?,?)', eventos)
            db.executemany(
                'INSERT OR REPLACE INTO silencios(accion_norm, '
                'accion, creado_en) VALUES(?,?,?)', silencios)
            db.commit()
        return {'eventos': len(eventos), 'silencios': len(silencios)}


# «no me sugieras eso», «deja de sugerirme eso», «no me lo sugieras
# más»… para que el coordinador lo resuelva en código, sin modelo.
_ORDENES_SILENCIO = frozenset({
    'no me sugieras eso', 'no me sugieras eso mas',
    'no me lo sugieras', 'no me lo sugieras mas',
    'deja de sugerirme eso', 'deja de sugerirlo',
    'no me recuerdes eso', 'silencia eso', 'silencia esa sugerencia',
})


def es_orden_silenciar(texto):
    """True si la frase es «no me sugieras eso» y compañía. Quien
    llama sabe cuál fue la última acción sugerida y la pasa a
    `silenciar()`; aquí no se adivina cuál."""
    return normalizar(texto) in _ORDENES_SILENCIO
