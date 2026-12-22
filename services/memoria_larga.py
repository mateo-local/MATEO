"""Memoria larga de Jarvis — recuerdos persistentes locales (1.7.27).

La memoria que ya trae la app (`core/storage.py`, tabla `memories`) es
una lista plana que la interfaz edita a mano. Esto es otra cosa: la
memoria que Jarvis usa al hablar —«recuerda que mi cumpleaños es el 22
de noviembre», «qué recuerdas de mí», «olvida eso»— con búsqueda por
relevancia para meter en el prompt solo lo que viene al caso, en vez de
volcar todos los recuerdos en cada turno.

Todo es local: un SQLite propio en el directorio de datos, sin red y
sin dependencias nuevas. Cada operación abre y cierra su conexión
(`contextlib.closing`): no queda ningún handle abierto entre turnos, así
el archivo se puede copiar o borrar con la app en marcha sin pelear con
Windows por bloqueos, y un recuerdo borrado desaparece de verdad
(`DELETE`, sin papelera ni marca de «borrado»): lo que Mateo pide
olvidar no reaparece ni en `buscar` ni en `contexto_para`.

La detección de órdenes (`detectar_orden_memoria`) es determinista,
como el resto de Jarvis: lo que se puede resolver sin el modelo se
resuelve en código. «Recuérdame en diez minutos que…» NO es una orden
de memoria —es un recordatorio y lo atiende `services/jarvis_rutinas`—;
aquí solo entra «recuerda que…» y compañía.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path

from services.jarvis import normalizar

MAX_TEXTO = 2000
MAX_CATEGORIA = 40

# Palabras que no aportan relevancia al buscar: si la consulta es «qué
# sabes de mi cumpleaños», lo que manda es «cumpleanos», no «que»/«de».
_VACIAS = frozenset({
    'a', 'al', 'como', 'con', 'cual', 'cuales', 'cuando', 'de', 'del',
    'el', 'ella', 'en', 'es', 'esta', 'este', 'esto', 'hay', 'la', 'las',
    'le', 'lo', 'los', 'me', 'mi', 'mis', 'o', 'para', 'por', 'que',
    'quien', 'se', 'son', 'su', 'sus', 'tu', 'un', 'una', 'unas',
    'unos', 'y', 'ya',
})


def _palabras(texto):
    """Tokens normalizados con contenido (sin palabras vacías)."""
    return [t for t in normalizar(texto).split()
            if t not in _VACIAS and len(t) > 1]


class MemoriaLarga:
    """Recuerdos persistentes en un SQLite local.

    Cada recuerdo: {id, texto, categoria, creado_en} con `creado_en` en
    ISO local. El id es entero autoincremental y nunca se reutiliza
    (`AUTOINCREMENT`): borrar el recuerdo 3 y guardar otro no produce
    un nuevo 3 que pudiera confundirse con el olvidado.
    """

    def __init__(self, db_path):
        self._ruta = Path(db_path)
        self._lock = threading.Lock()
        self._ruta.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conectar()) as db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS recuerdos('
                'id INTEGER PRIMARY KEY AUTOINCREMENT,'
                'texto TEXT NOT NULL,'
                'categoria TEXT NOT NULL DEFAULT \'general\','
                'creado_en TEXT NOT NULL)')
            db.commit()

    def _conectar(self):
        db = sqlite3.connect(self._ruta, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA busy_timeout=10000')
        return db

    @staticmethod
    def _fila(row):
        return {'id': row['id'], 'texto': row['texto'],
                'categoria': row['categoria'],
                'creado_en': row['creado_en']}

    # -------------------------------------------------------- operaciones
    def add(self, texto, categoria='general'):
        """Guarda un recuerdo y lo devuelve. Texto vacío: ValueError y
        no se guarda nada (igual que `Store.add_memory`)."""
        limpio = ' '.join(str(texto or '').split()).strip()
        if not limpio:
            raise ValueError('El recuerdo no puede estar vacío.')
        categoria = ' '.join(str(categoria or 'general').split()).strip() \
            or 'general'
        creado = datetime.now().isoformat(timespec='seconds')
        with self._lock, closing(self._conectar()) as db:
            cursor = db.execute(
                'INSERT INTO recuerdos(texto, categoria, creado_en) '
                'VALUES(?,?,?)',
                (limpio[:MAX_TEXTO], categoria[:MAX_CATEGORIA], creado))
            db.commit()
            nuevo_id = cursor.lastrowid
        return {'id': nuevo_id, 'texto': limpio[:MAX_TEXTO],
                'categoria': categoria[:MAX_CATEGORIA],
                'creado_en': creado}

    def listar(self, limite=50):
        """Los recuerdos más recientes primero."""
        limite = max(0, int(limite))
        with self._lock, closing(self._conectar()) as db:
            filas = db.execute(
                'SELECT * FROM recuerdos ORDER BY id DESC LIMIT ?',
                (limite,)).fetchall()
        return [self._fila(f) for f in filas]

    def ultimo(self):
        """El recuerdo más reciente, o None. Es el «eso» de «olvida
        eso» cuando Mateo acaba de pedir que se guardara algo."""
        recientes = self.listar(1)
        return recientes[0] if recientes else None

    def contar(self):
        with self._lock, closing(self._conectar()) as db:
            return db.execute(
                'SELECT COUNT(*) FROM recuerdos').fetchone()[0]

    def buscar(self, query, limite=10):
        """Recuerdos relevantes para `query`, mejor primero.

        Relevancia por palabras, sin vectores ni modelo: cada palabra
        con contenido de la consulta suma si aparece como palabra del
        recuerdo (peso 2), como trozo de una palabra (peso 1, para
        «cumple» → «cumpleaños») o en la categoría (peso 1). Empates:
        el más reciente primero. Sin palabras con contenido o sin
        coincidencias devuelve [] — nunca rellena con recuerdos que no
        vienen al caso.
        """
        palabras = _palabras(query)
        limite = max(0, int(limite))
        if not palabras or not limite:
            return []
        with self._lock, closing(self._conectar()) as db:
            filas = db.execute('SELECT * FROM recuerdos').fetchall()
        puntuados = []
        for fila in filas:
            tokens = normalizar(fila['texto']).split()
            conjunto = set(tokens)
            categoria = normalizar(fila['categoria'])
            puntos = 0
            for palabra in palabras:
                if palabra in conjunto:
                    puntos += 2
                elif any(palabra in token for token in tokens):
                    puntos += 1
                if palabra == categoria:
                    puntos += 1
            if puntos:
                puntuados.append((puntos, fila['id'], self._fila(fila)))
        puntuados.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [recuerdo for _p, _i, recuerdo in puntuados[:limite]]

    def borrar(self, recuerdo_id):
        """Borrado real por id. True si existía y se borró."""
        try:
            recuerdo_id = int(recuerdo_id)
        except (TypeError, ValueError):
            return False
        with self._lock, closing(self._conectar()) as db:
            cursor = db.execute('DELETE FROM recuerdos WHERE id=?',
                                (recuerdo_id,))
            db.commit()
            return cursor.rowcount > 0

    def olvidar_coincidencias(self, texto):
        """Borra los recuerdos que coinciden con `texto` y devuelve
        cuántos cayeron. Coincide si la frase normalizada aparece tal
        cual en el recuerdo o si todas sus palabras con contenido
        están en él («olvida lo de mi cumpleaños» borra «mi cumpleaños
        es el 22 de noviembre»). Texto vacío o sin palabras con
        contenido borra NADA: olvidar «eso» se resuelve con `ultimo()`
        y `borrar()`, nunca vaciando la memoria por accidente.
        """
        frase = normalizar(texto)
        palabras = _palabras(texto)
        if not frase or not palabras:
            return 0
        with self._lock, closing(self._conectar()) as db:
            filas = db.execute('SELECT id, texto FROM recuerdos').fetchall()
            # La frase exacta manda: «mi cumpleaños» no debe llevarse
            # por delante «el cumpleaños de mamá» solo porque comparten
            # la palabra con contenido. Solo si la frase no casa con
            # nada se cae a «todas las palabras están en el recuerdo».
            ids = [fila['id'] for fila in filas
                   if frase in normalizar(fila['texto'])]
            if not ids:
                ids = [fila['id'] for fila in filas
                       if all(p in set(normalizar(fila['texto']).split())
                              for p in palabras)]
            for recuerdo_id in ids:
                db.execute('DELETE FROM recuerdos WHERE id=?',
                           (recuerdo_id,))
            db.commit()
        return len(ids)

    # [1.7.30] Respaldo cifrado: exportar/importar tal cual.
    def exportar(self):
        return self.listar(100000)

    def importar(self, recuerdos):
        """Sustituye TODA la memoria por `recuerdos` (validado antes
        por quien llama). Devuelve cuántos quedaron."""
        limpios = []
        for r in recuerdos or []:
            if not isinstance(r, dict):
                continue
            texto = ' '.join(str(r.get('texto') or '').split()).strip()
            if not texto:
                continue
            limpios.append((
                texto[:MAX_TEXTO],
                (' '.join(str(r.get('categoria') or 'general')
                          .split()).strip() or 'general')[:MAX_CATEGORIA],
                str(r.get('creado_en') or
                    datetime.now().isoformat(timespec='seconds'))[:40]))
        with self._lock, closing(self._conectar()) as db:
            db.execute('DELETE FROM recuerdos')
            db.executemany(
                'INSERT INTO recuerdos(texto, categoria, creado_en) '
                'VALUES(?,?,?)', limpios)
            db.commit()
        return len(limpios)

    def contexto_para(self, query, limite=5):
        """Bloque listo para pegar en el prompt, o '' si no hay nada
        relevante que decir. Sin consulta, los más recientes: sirve
        para el saludo («qué tengo hoy») sin inventar contexto."""
        if str(query or '').strip():
            recuerdos = self.buscar(query, limite)
        else:
            recuerdos = self.listar(limite)
        if not recuerdos:
            return ''
        lineas = ['Recuerdos guardados de Mateo (úsalos solo si vienen '
                  'al caso):']
        lineas += [f'- {r["texto"]}' for r in recuerdos]
        return '\n'.join(lineas)


# ------------------------------------------------- órdenes deterministas
# «recuerda que X», «acuérdate de que X», «guarda en tu memoria que X»,
# «no olvides que X». El dato se captura del texto ORIGINAL para
# conservar acentos y mayúsculas. Ojo: «recuérdame…» no casa aquí (el
# \b tras «recuerda» lo impide) porque eso es un recordatorio.
_GUARDAR = re.compile(
    r'^(?:oye\s+|hey\s+|hola\s+)?(?:mateo[, ]+)?'
    r'(?:recuerda|acuerdate|acuérdate|no\s+olvides|'
    r'guarda(?:lo)?\s+en\s+tu\s+memoria|apunta(?:lo)?)'
    r'(?:\s+de)?\s+que\s+(.+)$', re.IGNORECASE)
# «olvida que X», «olvida lo de X», «borra de tu memoria X»…
_OLVIDAR_DATO = re.compile(
    r'^(?:mateo[, ]+)?(?:olvida|borra|elimina|quita)'
    r'(?:\s+de\s+tu\s+memoria)?'
    r'(?:\s+que|\s+lo\s+de|\s+el\s+dato\s+de)?\s+(.+)$', re.IGNORECASE)
_OLVIDAR_ESO = frozenset({
    'olvida eso', 'olvida lo anterior', 'olvida lo ultimo',
    'borra eso', 'elimina eso', 'quita eso',
    'olvida eso ultimo', 'mejor olvida eso',
})
_CONSULTAR = re.compile(
    r'^(?:que\s+(?:recuerdas|sabes|tienes\s+guardado|guardaste)'
    r'(?:\s+(?:de|sobre)\s+(.+))?'
    r'|que\s+hay\s+en\s+tu\s+memoria'
    r'|que\s+tienes\s+en\s+tu\s+memoria)$')


def detectar_orden_memoria(texto):
    """Orden de memoria en lenguaje natural, o None si no es de las
    suyas (y entonces responde el modelo como siempre).

    Devuelve {'accion', 'dato'} con accion en:
      · 'guardar'   — dato: lo que hay que recordar, tal cual se dijo.
      · 'consultar' — dato: el tema preguntado ('' si es «de mí» en
                      general, para listar lo guardado).
      · 'olvidar'   — dato: lo que hay que olvidar; '' en «olvida eso»
                      (quien llama resuelve el «eso»: el último
                      recuerdo guardado en la conversación).
    """
    original = ' '.join(str(texto or '').split()).strip(' .¡!¿?')
    if not original:
        return None
    norm = normalizar(original)

    # Recordatorios («recuérdame en diez minutos que…») no son memoria.
    if norm.startswith(('recuerdame', 'avisame')):
        return None

    if norm in _OLVIDAR_ESO:
        return {'accion': 'olvidar', 'dato': ''}

    m = _GUARDAR.match(original)
    if m:
        dato = m.group(1).strip(' .')
        if dato:
            return {'accion': 'guardar', 'dato': dato}
        return None

    m = _CONSULTAR.match(norm)
    if m:
        tema = (m.group(1) or '').strip()
        # «qué recuerdas de mí» pregunta en general, no por un tema.
        if tema in ('mi', 'mateo', 'nosotros'):
            tema = ''
        return {'accion': 'consultar', 'dato': tema}

    m = _OLVIDAR_DATO.match(original)
    if m:
        dato = m.group(1).strip(' .')
        # «olvida eso» ya salió arriba; un dato «eso» suelto aquí es lo
        # mismo. Y «olvida» a secas no casa (exige dato detrás).
        if normalizar(dato) in ('eso', 'lo anterior', 'lo ultimo'):
            return {'accion': 'olvidar', 'dato': ''}
        if dato:
            return {'accion': 'olvidar', 'dato': dato}
    return None
