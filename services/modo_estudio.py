"""Modo estudio (1.7.30): examen oral que enseña, no tarea disfrazada.

· Desde un documento indexado de Mateo: preguntas de hueco hechas
  con frases reales del documento (se tapa la palabra clave y la
  corrección cita archivo/página). Sin documento no se inventa el
  contenido.
· Desde un tema suelto: las preguntas las genera el modelo local
  (quien llama pasa el generador); sin modelo se dice tal cual.
· Una pregunta a la vez, corrección hablada inmediata y avance
  guardado en local (sesiones, aciertos, temas débiles). Sin sesión
  no hay avance que enseñar: el progreso vacío es vacío, no cero
  disfrazado de dato.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path

from services.jarvis import normalizar

_VACIAS = frozenset({
    'a', 'al', 'como', 'con', 'de', 'del', 'el', 'en', 'es', 'esta',
    'este', 'la', 'las', 'lo', 'los', 'mas', 'muy', 'o', 'para',
    'por', 'que', 'se', 'son', 'su', 'un', 'una', 'y', 'ya',
})


def _palabras_clave(texto):
    return [t for t in normalizar(texto).split()
            if t not in _VACIAS and len(t) > 3]


def preguntas_desde_fragmentos(fragmentos, maximo=8):
    """Preguntas de hueco desde frases reales: [{pregunta, respuesta,
    archivo, pagina}]. La respuesta es la palabra tapada, tal cual
    aparece en el documento."""
    preguntas = []
    vistas = set()
    for fragmento in fragmentos:
        for frase in re.findall(r'[^.!?]+[.!?]', fragmento['texto']):
            frase = ' '.join(frase.split()).strip()
            if not 40 <= len(frase) <= 220:
                continue
            candidatas = [p for p in re.findall(
                r'[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{5,}', frase)
                if normalizar(p) not in _VACIAS]
            if not candidatas:
                continue
            # La palabra más larga suele ser el concepto.
            clave = max(candidatas, key=len)
            if normalizar(clave) in vistas:
                continue
            vistas.add(normalizar(clave))
            pregunta = re.sub(r'\b' + re.escape(clave) + r'\b',
                              '_____', frase, count=1)
            preguntas.append({
                'pregunta': f'Completa: {pregunta}',
                'respuesta': clave,
                'archivo': fragmento.get('archivo', ''),
                'pagina': fragmento.get('pagina', 1),
            })
            if len(preguntas) >= maximo:
                return preguntas
    return preguntas


def corregir_respuesta(respuesta_mateo, esperada):
    """(acierto, explicación). Acierta si la palabra clave aparece
    en su respuesta (sin acentos); parcial si comparte raíz."""
    dada = normalizar(respuesta_mateo)
    clave = normalizar(esperada)
    if not dada:
        return False, f'No dijiste nada, Mateo. Era «{esperada}».'
    if clave and clave in dada.split():
        return True, f'¡Correcto! Era «{esperada}».'
    if clave and any(p.startswith(clave[:5]) for p in dada.split()
                     if len(p) > 4):
        return True, f'Casi exacto: era «{esperada}». Te lo doy por bueno.'
    return False, f'No, Mateo. Era «{esperada}».'


class ModoEstudio:
    """Sesiones y avance en un SQLite local."""

    def __init__(self, db_path):
        self._ruta = Path(db_path)
        self._lock = threading.Lock()
        self._ruta.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conectar()) as db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS sesiones('
                'id INTEGER PRIMARY KEY AUTOINCREMENT,'
                'tema TEXT NOT NULL, fuente TEXT NOT NULL,'
                'inicio TEXT NOT NULL, fin TEXT,'
                'preguntas INTEGER NOT NULL DEFAULT 0,'
                'aciertos INTEGER NOT NULL DEFAULT 0)')
            db.execute(
                'CREATE TABLE IF NOT EXISTS respuestas('
                'id INTEGER PRIMARY KEY AUTOINCREMENT,'
                'sesion_id INTEGER NOT NULL, tema TEXT NOT NULL,'
                'pregunta TEXT NOT NULL, esperada TEXT NOT NULL,'
                'dada TEXT NOT NULL, acierto INTEGER NOT NULL,'
                'creado_en TEXT NOT NULL)')
            db.commit()

    def _conectar(self):
        db = sqlite3.connect(self._ruta, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA busy_timeout=10000')
        return db

    def iniciar_sesion(self, tema, fuente):
        with self._lock, closing(self._conectar()) as db:
            cursor = db.execute(
                'INSERT INTO sesiones(tema, fuente, inicio) '
                'VALUES(?,?,?)',
                (str(tema)[:120], str(fuente)[:200],
                 datetime.now().isoformat(timespec='seconds')))
            db.commit()
            return cursor.lastrowid

    def registrar_respuesta(self, sesion_id, tema, pregunta,
                            esperada, dada, acierto):
        with self._lock, closing(self._conectar()) as db:
            db.execute(
                'INSERT INTO respuestas(sesion_id, tema, pregunta, '
                'esperada, dada, acierto, creado_en) '
                'VALUES(?,?,?,?,?,?,?)',
                (sesion_id, str(tema)[:120], pregunta, esperada,
                 str(dada)[:500], 1 if acierto else 0,
                 datetime.now().isoformat(timespec='seconds')))
            db.execute(
                'UPDATE sesiones SET preguntas=preguntas+1, '
                'aciertos=aciertos+? WHERE id=?',
                (1 if acierto else 0, sesion_id))
            db.commit()

    def cerrar_sesion(self, sesion_id):
        with self._lock, closing(self._conectar()) as db:
            db.execute('UPDATE sesiones SET fin=? WHERE id=?',
                       (datetime.now().isoformat(timespec='seconds'),
                        sesion_id))
            db.commit()

    def progreso(self):
        """Avance real o vacío honesto: {sesiones, preguntas,
        aciertos, porcentaje|None, temas_debiles, ultimas}."""
        with self._lock, closing(self._conectar()) as db:
            sesiones = db.execute(
                'SELECT COUNT(*) FROM sesiones').fetchone()[0]
            fila = db.execute(
                'SELECT COALESCE(SUM(preguntas),0), '
                'COALESCE(SUM(aciertos),0) FROM sesiones').fetchone()
            preguntas, aciertos = fila[0], fila[1]
            debiles = db.execute(
                'SELECT tema, COUNT(*) AS fallos FROM respuestas '
                'WHERE acierto=0 GROUP BY tema ORDER BY fallos DESC '
                'LIMIT 5').fetchall()
            ultimas = db.execute(
                'SELECT tema, fuente, inicio, preguntas, aciertos '
                'FROM sesiones ORDER BY id DESC LIMIT 5').fetchall()
        return {
            'sesiones': sesiones, 'preguntas': preguntas,
            'aciertos': aciertos,
            'porcentaje': (round(100 * aciertos / preguntas)
                           if preguntas else None),
            'temas_debiles': [{'tema': f['tema'],
                               'fallos': f['fallos']}
                              for f in debiles],
            'ultimas': [dict(f) for f in ultimas],
        }

    def texto_progreso(self):
        p = self.progreso()
        if not p['sesiones'] or not p['preguntas']:
            return ('Todavía no tienes sesiones de estudio, Mateo: '
                    'sin examen no invento avance. Di «hazme un '
                    'examen de…» y empezamos.')
        texto = (f'Vas {p["aciertos"]} de {p["preguntas"]} '
                 f'({p["porcentaje"]} %) en {p["sesiones"]} '
                 'sesión(es).')
        if p['temas_debiles']:
            temas = ', '.join(t['tema'] for t in p['temas_debiles'])
            texto += f' Temas a repasar: {temas}.'
        return texto


class SesionExamen:
    """Examen en curso: una pregunta a la vez."""

    def __init__(self, estudio, tema, fuente, preguntas):
        self._estudio = estudio
        self.tema = tema
        self.fuente = fuente
        self.preguntas = list(preguntas)
        self.indice = 0
        self.aciertos = 0
        self.sesion_id = estudio.iniciar_sesion(tema, fuente)

    @property
    def terminada(self):
        return self.indice >= len(self.preguntas)

    def pregunta_actual(self):
        if self.terminada:
            return None
        p = self.preguntas[self.indice]
        return (f'Pregunta {self.indice + 1} de '
                f'{len(self.preguntas)}. {p["pregunta"]}')

    def responder(self, texto):
        """Corrección + siguiente pregunta (o cierre con avance)."""
        if self.terminada:
            return 'El examen ya terminó, Mateo.'
        p = self.preguntas[self.indice]
        acierto, explicacion = corregir_respuesta(texto, p['respuesta'])
        self._estudio.registrar_respuesta(
            self.sesion_id, self.tema, p['pregunta'], p['respuesta'],
            texto, acierto)
        if acierto:
            self.aciertos += 1
        self.indice += 1
        cita = ''
        if p.get('archivo'):
            cita = (f' (Sale de {p["archivo"]}, página '
                    f'{p.get("pagina", 1)}.)')
        if self.terminada:
            self._estudio.cerrar_sesion(self.sesion_id)
            return (f'{explicacion}{cita} Examen terminado, Mateo: '
                    f'{self.aciertos} de {len(self.preguntas)}. '
                    + self._estudio.texto_progreso())
        return f'{explicacion}{cita} {self.pregunta_actual()}'

    def cancelar(self):
        self._estudio.cerrar_sesion(self.sesion_id)
        return (f'Vale, paro el examen, Mateo. Llevabas '
                f'{self.aciertos} acierto(s) de {self.indice} '
                'pregunta(s); queda guardado tu avance.')


_EXAMEN = re.compile(
    r'^(?:hazme un examen|examen|preguntame|modo estudio|'
    r'estudiemos|quiero estudiar)(?: de| sobre| del)? (.+)$')
_PROGRESO = frozenset({
    'como voy en estudio', 'mi progreso de estudio',
    'como voy estudiando', 'mi avance de estudio',
})
_TERMINAR = frozenset({
    'termina el examen', 'para el examen', 'sal del examen',
    'terminar examen', 'ya no quiero examen',
})


def detectar_orden_estudio(texto):
    """{'accion': 'examen'|'progreso'|'terminar', 'tema'} o None."""
    norm = normalizar(texto)
    if norm in _PROGRESO:
        return {'accion': 'progreso', 'tema': ''}
    if norm in _TERMINAR:
        return {'accion': 'terminar', 'tema': ''}
    if norm in ('modo estudio', 'quiero estudiar'):
        return {'accion': 'examen', 'tema': ''}
    m = _EXAMEN.match(norm)
    if m and m.group(1).strip():
        return {'accion': 'examen', 'tema': m.group(1).strip()}
    return None
