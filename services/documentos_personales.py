"""Leer documentos de Mateo (1.7.30) — índice local opt-in.

Solo se indexan las carpetas que Mateo elija en Ajustes (Documentos,
Descargas, Escritorio u otras). Fuera de esas carpetas NO se indexa
nada, y los enlaces simbólicos se rechazan siempre (archivo o
carpeta): un symlink dentro de Documentos no puede colar el resto
del disco. Formatos: PDF (pypdf, por páginas), Word .docx
(python-docx) y texto (.txt/.md), librerías que ya trae la app.

El índice es un SQLite local con fragmentos (archivo, página,
texto). Buscar devuelve fragmentos reales con cita archivo/página;
resumir usa el modelo local si quien llama lo pasa, y si no un
resumen extractivo de frases del propio documento. Sin índice o sin
coincidencias se dice tal cual: nunca se inventa contenido.
Borrar el índice es un botón en Ajustes.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

from services.jarvis import normalizar

EXTENSIONES = {'.pdf', '.docx', '.txt', '.md', '.markdown'}
MAX_BYTES_ARCHIVO = 50 * 1024 * 1024
MAX_FRAGMENTO = 1200
MAX_ARCHIVOS = 2000

_VACIAS = frozenset({
    'a', 'al', 'como', 'con', 'de', 'del', 'el', 'en', 'es', 'la',
    'las', 'lo', 'los', 'me', 'mi', 'mis', 'o', 'para', 'por', 'que',
    'se', 'su', 'un', 'una', 'y', 'ya', 'pdf', 'documento', 'archivo',
    'archivos',
})


def carpetas_sugeridas(home=None):
    home = Path(home) if home else Path.home()
    return [
        {'clave': 'documentos', 'etiqueta': 'Documentos',
         'ruta': str(home / 'Documents')},
        {'clave': 'descargas', 'etiqueta': 'Descargas',
         'ruta': str(home / 'Downloads')},
        {'clave': 'escritorio', 'etiqueta': 'Escritorio',
         'ruta': str(home / 'Desktop')},
    ]


def _fragmentos_texto(texto, pagina):
    limpio = '\n'.join(linea.strip() for linea in
                       str(texto or '').splitlines() if linea.strip())
    fragmentos = []
    while limpio:
        trozo = limpio[:MAX_FRAGMENTO]
        if len(limpio) > MAX_FRAGMENTO:
            corte = trozo.rfind('. ')
            if corte > MAX_FRAGMENTO // 3:
                trozo = trozo[:corte + 1]
        fragmentos.append({'pagina': pagina, 'texto': trozo.strip()})
        limpio = limpio[len(trozo):].strip()
    return [f for f in fragmentos if f['texto']]


def extraer_fragmentos(ruta):
    """[{pagina, texto}] de un PDF/Word/texto. Lanza ValueError con
    motivo legible si no se puede leer."""
    ruta = Path(ruta)
    sufijo = ruta.suffix.lower()
    if sufijo not in EXTENSIONES:
        raise ValueError(f'Formato no admitido: {sufijo or "sin extensión"}')
    if ruta.stat().st_size > MAX_BYTES_ARCHIVO:
        raise ValueError('Archivo demasiado grande para indexar.')
    if sufijo == '.pdf':
        from pypdf import PdfReader
        lector = PdfReader(str(ruta))
        fragmentos = []
        for numero, pagina in enumerate(lector.pages, start=1):
            try:
                texto = pagina.extract_text() or ''
            except Exception:
                texto = ''
            fragmentos.extend(_fragmentos_texto(texto, numero))
        return fragmentos
    if sufijo == '.docx':
        import docx
        documento = docx.Document(str(ruta))
        texto = '\n'.join(p.text for p in documento.paragraphs)
        for tabla in documento.tables:
            for fila in tabla.rows:
                texto += '\n' + ' | '.join(c.text for c in fila.cells)
        # Word no pagina al extraer: página 1 y se cita como tal.
        return _fragmentos_texto(texto, 1)
    texto = ruta.read_bytes()[:MAX_BYTES_ARCHIVO].decode(
        'utf-8', errors='replace')
    return _fragmentos_texto(texto, 1)


class IndiceDocumentos:
    """Índice SQLite local de las carpetas elegidas."""

    def __init__(self, db_path):
        self._ruta = Path(db_path)
        self._lock = threading.Lock()
        self._ruta.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conectar()) as db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS fragmentos('
                'id INTEGER PRIMARY KEY AUTOINCREMENT,'
                'archivo TEXT NOT NULL, ruta TEXT NOT NULL,'
                'pagina INTEGER NOT NULL, texto TEXT NOT NULL)')
            db.execute(
                'CREATE TABLE IF NOT EXISTS archivos('
                'ruta TEXT PRIMARY KEY, archivo TEXT NOT NULL,'
                'fragmentos INTEGER NOT NULL, indexado_en TEXT)')
            db.commit()

    def _conectar(self):
        db = sqlite3.connect(self._ruta, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA busy_timeout=10000')
        return db

    # -------------------------------------------------------- indexar
    def _archivos_de(self, carpetas):
        """Archivos indexables SOLO dentro de las carpetas elegidas,
        sin seguir symlinks en ningún nivel."""
        encontrados = []
        for carpeta in carpetas or []:
            raiz = Path(str(carpeta)).expanduser()
            if raiz.is_symlink() or not raiz.is_dir():
                continue
            raiz_real = raiz.resolve()
            pila = [raiz]
            while pila and len(encontrados) < MAX_ARCHIVOS:
                actual = pila.pop()
                try:
                    entradas = sorted(actual.iterdir())
                except OSError:
                    continue
                for entrada in entradas:
                    if entrada.is_symlink():
                        continue  # symlink: rechazado siempre
                    if entrada.is_dir():
                        pila.append(entrada)
                    elif entrada.is_file() and \
                            entrada.suffix.lower() in EXTENSIONES:
                        # Cinturón extra: la ruta real debe seguir
                        # dentro de la carpeta elegida.
                        try:
                            real = entrada.resolve()
                        except OSError:
                            continue
                        if raiz_real == real.parent or \
                                raiz_real in real.parents:
                            encontrados.append(entrada)
        return encontrados[:MAX_ARCHIVOS]

    def indexar(self, carpetas, extractor=None):
        """Reconstruye el índice desde las carpetas elegidas.
        Devuelve {archivos, fragmentos, errores}."""
        from datetime import datetime
        extractor = extractor or extraer_fragmentos
        archivos = self._archivos_de(carpetas)
        errores = []
        total_fragmentos = 0
        with self._lock, closing(self._conectar()) as db:
            db.execute('DELETE FROM fragmentos')
            db.execute('DELETE FROM archivos')
            for ruta in archivos:
                try:
                    fragmentos = extractor(ruta)
                except Exception as exc:
                    errores.append(f'{ruta.name}: {exc}')
                    continue
                for fragmento in fragmentos:
                    db.execute(
                        'INSERT INTO fragmentos(archivo, ruta, '
                        'pagina, texto) VALUES(?,?,?,?)',
                        (ruta.name, str(ruta), fragmento['pagina'],
                         fragmento['texto']))
                db.execute(
                    'INSERT OR REPLACE INTO archivos(ruta, archivo, '
                    'fragmentos, indexado_en) VALUES(?,?,?,?)',
                    (str(ruta), ruta.name, len(fragmentos),
                     datetime.now().isoformat(timespec='seconds')))
                total_fragmentos += len(fragmentos)
            db.commit()
        return {'archivos': len(archivos),
                'fragmentos': total_fragmentos,
                'errores': errores[:10]}

    def borrar_indice(self):
        with self._lock, closing(self._conectar()) as db:
            db.execute('DELETE FROM fragmentos')
            db.execute('DELETE FROM archivos')
            db.commit()
        return True

    def estado(self):
        with self._lock, closing(self._conectar()) as db:
            archivos = db.execute(
                'SELECT COUNT(*) FROM archivos').fetchone()[0]
            fragmentos = db.execute(
                'SELECT COUNT(*) FROM fragmentos').fetchone()[0]
            nombres = [f['archivo'] for f in db.execute(
                'SELECT archivo FROM archivos ORDER BY archivo '
                'LIMIT 50')]
        return {'archivos': archivos, 'fragmentos': fragmentos,
                'nombres': nombres}

    # --------------------------------------------------------- buscar
    def buscar(self, consulta, limite=5):
        """Fragmentos relevantes con cita {archivo, pagina, texto}.
        Sin palabras con contenido o sin coincidencias: []."""
        palabras = [t for t in normalizar(consulta).split()
                    if t not in _VACIAS and len(t) > 1]
        if not palabras:
            return []
        with self._lock, closing(self._conectar()) as db:
            filas = db.execute('SELECT * FROM fragmentos').fetchall()
        puntuados = []
        for fila in filas:
            texto_norm = normalizar(fila['texto'])
            nombre_norm = normalizar(fila['archivo'])
            puntos = 0
            for palabra in palabras:
                puntos += texto_norm.count(palabra) * 2
                if palabra in nombre_norm:
                    puntos += 3
            if puntos:
                puntuados.append((puntos, fila['id'], {
                    'archivo': fila['archivo'], 'ruta': fila['ruta'],
                    'pagina': fila['pagina'], 'texto': fila['texto']}))
        puntuados.sort(key=lambda i: (i[0], -i[1]), reverse=True)
        return [f for _p, _i, f in puntuados[:max(0, int(limite))]]

    def documento_por_nombre(self, consulta):
        """Archivo indexado cuyo nombre casa mejor con la consulta
        («el PDF de mi tarea» → tarea.pdf). None si no casa ninguno."""
        palabras = [t for t in normalizar(consulta).split()
                    if t not in _VACIAS and len(t) > 1]
        if not palabras:
            return None
        with self._lock, closing(self._conectar()) as db:
            filas = db.execute(
                'SELECT DISTINCT archivo, ruta FROM archivos'
            ).fetchall()
        mejor, mejor_puntos = None, 0
        for fila in filas:
            nombre = normalizar(Path(fila['archivo']).stem)
            puntos = sum(1 for p in palabras if p in nombre)
            if puntos > mejor_puntos:
                mejor, mejor_puntos = dict(fila), puntos
        return mejor

    def fragmentos_de(self, ruta, limite=40):
        with self._lock, closing(self._conectar()) as db:
            filas = db.execute(
                'SELECT * FROM fragmentos WHERE ruta=? '
                'ORDER BY pagina, id LIMIT ?', (str(ruta), limite)
            ).fetchall()
        return [{'archivo': f['archivo'], 'pagina': f['pagina'],
                 'texto': f['texto']} for f in filas]


def resumen_extractivo(fragmentos, max_frases=6):
    """Frases del propio documento, sin inventar: las primeras de
    cada fragmento hasta `max_frases`."""
    frases = []
    for fragmento in fragmentos:
        for frase in re.findall(r'[^.!?]+[.!?]', fragmento['texto']):
            frase = ' '.join(frase.split()).strip()
            if len(frase) > 25:
                frases.append(frase)
            if len(frases) >= max_frases:
                return ' '.join(frases)
    return ' '.join(frases)


def texto_busqueda(consulta, resultados):
    if not resultados:
        return (f'No encontré nada de «{consulta}» en tus archivos '
                'indexados, Mateo. Revisa que la carpeta esté '
                'elegida en Ajustes → Documentos y vuelve a '
                'indexar.')
    lineas = [f'Esto encontré de «{consulta}» en tus archivos:']
    for r in resultados:
        extracto = ' '.join(r['texto'].split())[:280]
        lineas.append(f'- {r["archivo"]}, página {r["pagina"]}: '
                      f'«{extracto}…»')
    return '\n'.join(lineas)


# ------------------------------------------------- órdenes deterministas
_BUSCAR = re.compile(
    r'^(?:busca|buscar|encuentra) en mis archivos (?:lo de |sobre |)'
    r'(.+)$')
_RESUMIR = re.compile(
    r'^resume (?:el |la |mi |)(?:pdf|documento|archivo)? ?'
    r'(?:de |del |)(.+)$')


def detectar_orden_documentos(texto):
    """{'accion': 'buscar'|'resumir'|'indexar', 'consulta'} o None.
    Forma cerrada: «busca en internet…» no casa aquí."""
    norm = normalizar(texto)
    if norm in ('indexa mis documentos', 'indexa mis archivos',
                'actualiza el indice de documentos',
                'reindexa mis documentos'):
        return {'accion': 'indexar', 'consulta': ''}
    m = _BUSCAR.match(norm)
    if m and m.group(1).strip():
        return {'accion': 'buscar', 'consulta': m.group(1).strip()}
    m = _RESUMIR.match(norm)
    if m and ('pdf' in norm or 'documento' in norm
              or 'archivo' in norm) and m.group(1).strip():
        return {'accion': 'resumir', 'consulta': m.group(1).strip()}
    return None
