from __future__ import annotations
import multiprocessing as mp
import os
import re, shutil, sqlite3, threading, unicodedata, zipfile
from itertools import islice
from pathlib import Path
from .config import DATA, KNOW
from .limites import (MAX_PAGINAS_PDF, MAX_SEGUNDOS_EXTRACCION_PDF,
                      MAX_ZIP_DESCOMPRIMIDO_BYTES, MAX_ZIP_ENTRADAS)


class ArchivoZipInseguroError(ValueError):
    """Un .docx/.xlsx (que por dentro es un ZIP) es sospechoso de bomba de
    descompresión: declara demasiado contenido descomprimido, demasiadas
    entradas o nombres raros. Es `ValueError` para que quien lo lea (el
    índice o los adjuntos) lo convierta en su mensaje claro sin traceback."""


class DocumentoDemasiadoGrandeError(ValueError):
    """Un PDF supera los límites de extracción (demasiadas páginas o la
    extracción tarda demasiado). Es `ValueError` como
    `ArchivoZipInseguroError`: quien lo lee lo convierte en su mensaje
    claro sin traceback. Se rechaza el documento entero en vez de
    devolver las primeras páginas en silencio: si el PDF es legítimo pero
    enorme, el usuario lo sabe y puede partirlo; si es malicioso, no se
    le regala ni una página de CPU."""


def _validar_zip_seguro(path):
    """Comprueba un ZIP (docx/xlsx) ANTES de abrirlo con `python-docx` o
    `openpyxl`, leyendo solo su directorio central (sin descomprimir nada).

    Un archivo comprimido de 12 MB puede declarar gigabytes descomprimidos:
    sin este tope, un .docx malicioso agotaría la memoria al abrirse. Se
    rechaza si el total descomprimido supera `MAX_ZIP_DESCOMPRIMIDO_BYTES`
    (64 MB), si trae más de `MAX_ZIP_ENTRADAS` entradas, si alguna entrada
    declara más que el total permitido, si hay nombres duplicados o si algún
    nombre es absoluto o sale del ZIP (`..`): esas son las anomalías
    típicas de un ZIP fabricado a mano, no de un documento real."""
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
    except zipfile.BadZipFile as exc:
        raise ArchivoZipInseguroError(
            'El archivo está corrupto o tiene un formato no válido '
            '(su contenido ZIP está dañado).') from exc
    if len(infos) > MAX_ZIP_ENTRADAS:
        raise ArchivoZipInseguroError(
            f'El documento trae {len(infos)} partes internas (máximo '
            f'{MAX_ZIP_ENTRADAS}): su estructura es anómala.')
    total = 0
    vistos = set()
    for info in infos:
        nombre = info.filename
        if (not nombre or nombre.startswith(('/', '\\'))
                or '..' in Path(nombre).parts
                or re.match(r'^[a-zA-Z]:', nombre)):
            raise ArchivoZipInseguroError(
                'El documento trae rutas internas no válidas en su contenido.')
        if nombre in vistos:
            raise ArchivoZipInseguroError(
                'El documento trae partes internas duplicadas: su estructura es anómala.')
        vistos.add(nombre)
        if info.file_size > MAX_ZIP_DESCOMPRIMIDO_BYTES:
            raise ArchivoZipInseguroError(
                f'El documento declara una parte interna de '
                f'{info.file_size // (1024 * 1024)} MB descomprimidos '
                f'(máximo {MAX_ZIP_DESCOMPRIMIDO_BYTES // (1024 * 1024)} MB).')
        total += info.file_size
        if total > MAX_ZIP_DESCOMPRIMIDO_BYTES:
            raise ArchivoZipInseguroError(
                f'El documento se expandiría a más de '
                f'{MAX_ZIP_DESCOMPRIMIDO_BYTES // (1024 * 1024)} MB '
                'descomprimidos: demasiado grande para abrirlo con seguridad.')

# ------------------------------------------- PDF: extracción en proceso hijo
# H9 (1.6.3): el límite de tiempo de extracción de PDF se comprobaba solo
# ANTES de cada página (`time.monotonic()` en el bucle de `extract`): una
# sola página patológica podía dejar `pagina.extract_text()` bloqueado
# mucho más de `MAX_SEGUNDOS_EXTRACCION_PDF` sin que nadie lo
# interrumpiera, porque desde el mismo proceso no hay forma de abortar
# esa llamada. Ahora toda la lectura del PDF (abrir, contar páginas y
# extraer) corre en un proceso hijo que el padre vigila con
# `poll(tiempo_max_s)`: si no responde en el presupuesto, el padre lo
# termina (`terminate`, y `kill` si se resiste) y lo recoge (`join`), así
# que no cuelga ni deja zombis.
#
# Método de arranque: `fork` en POSIX, `spawn` en Windows (el único
# método disponible allí). `fork` hereda el `pypdf` ya importado (y los
# dobles de prueba que mockean `PdfReader`), así que las pruebas
# existentes siguen funcionando y el hijo no tiene que reimportar nada
# dentro de un proceso con hilos (Qt); `spawn` reimporta los módulos en
# el hijo, con el mismo protocolo y las mismas garantías de tiempo. En
# Windows, `main.py` ya tiene el guarda `if __name__ == '__main__'`,
# así que la reimportación de `__main__` en el hijo es segura en la
# distribución por código fuente; en la build congelada de PyInstaller
# hace falta además `multiprocessing.freeze_support()` en ese guarda
# antes de distribuir, o el hijo relanzaría la app (pendiente fuera de
# este módulo: ver `main.py`).
#
# Esto es aislamiento para el LÍMITE DE TIEMPO, no un sandbox de
# seguridad del sistema: pypdf sigue parseando una entrada no confiable,
# pero ahora con un interruptor de apagado real. El hijo solo recibe la
# ruta y los límites, solo devuelve texto (o el error), y no escribe
# nada: no abre la base de datos, no toca archivos y no ejecuta nada del
# PDF. La garantía es por construcción (este es todo el código que el
# hijo ejecuta) más el apagado forzoso del padre.
def _extraer_pdf_trabajador(ruta, max_chars, max_pages, conexion):
    """Proceso hijo: extrae el texto del PDF y lo devuelve por el pipe.

    Es el mismo bucle que hacía `KnowledgeIndex.extract` en el proceso
    principal, sin el chequeo de tiempo (ahora lo impone el padre desde
    fuera, que es lo único que puede interrumpir un `extract_text()`
    bloqueado): tope de páginas ANTES de extraer y corte temprano por
    caracteres DURANTE la lectura. Cualquier error se devuelve como datos
    para que el padre lo relance con su clase original; el hijo nunca
    escribe en disco ni toca el estado del padre."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(ruta))
        paginas = reader.pages
        if len(paginas) > max_pages:
            conexion.send(('demasiado_grande',
                           f'El PDF trae {len(paginas)} páginas (máximo {max_pages}): '
                           'demasiado grande para leerlo con seguridad. Pártelo en '
                           'varias partes más pequeñas y adjúntalas por separado.'))
            return
        partes = []
        total = 0
        for pagina in paginas:
            texto_pagina = pagina.extract_text() or ''
            partes.append(texto_pagina)
            total += len(texto_pagina)
            if max_chars is not None and total >= max_chars:
                break
        texto = '\n'.join(partes)
        if max_chars is not None and len(texto) > max_chars:
            texto = texto[:max_chars]
        conexion.send(('ok', texto))
    except Exception as exc:  # noqa: BLE001 - el hijo comunica, no propaga
        conexion.send(('error', (f'{type(exc).__module__}.{type(exc).__qualname__}',
                                 str(exc) or repr(exc))))
    finally:
        try:
            conexion.close()
        except Exception:
            pass


def _recrear_error_pdf(clase, mensaje):
    """Relanza en el padre el mismo error que falló en el hijo.

    `clase` es `módulo.Cualificada` y solo la produce el propio hijo a
    partir de excepciones de `pypdf` o del sistema (nunca del contenido
    del PDF): si no se puede importar o instanciar, se usa `ValueError`
    con el mismo mensaje, que `leer_documento` convierte en «corrupto»
    igual que antes."""
    try:
        import importlib
        modulo, _, nombre = clase.rpartition('.')
        tipo = getattr(importlib.import_module(modulo), nombre, None)
        if isinstance(tipo, type) and issubclass(tipo, BaseException):
            return tipo(mensaje)
    except Exception:
        pass
    return ValueError(mensaje)


def _terminar_proceso_pdf(proceso):
    """Termina a un hijo de extracción y lo recoge, sin dejar zombis.

    `terminate` (SIGTERM) y, si se resiste 5 s, `kill` (SIGKILL); en
    ambos casos `join` recoge el proceso para que no quede zombi."""
    try:
        if proceso.is_alive():
            proceso.terminate()
            proceso.join(5)
        if proceso.is_alive():
            proceso.kill()
            proceso.join(5)
    except Exception:
        pass


def _extraer_pdf_aislado(ruta, max_chars, max_pages, tiempo_max_s):
    """Extrae el texto de un PDF en un proceso hijo con límite real.

    - `tiempo_max_s <= 0` se rechaza sin ni siquiera arrancar el hijo
      (mismo comportamiento que antes: presupuesto cero no lee ni una
      página).
    - El padre espera la respuesta con `poll(tiempo_max_s)`; si no llega,
      mata al hijo, lo recoge y lanza `DocumentoDemasiadoGrandeError`
      con el mismo mensaje de «tardó más de X segundos» de antes.
    - Si el hijo muere sin responder (fallo grave del parseo), se lanza
      un error claro en vez de colgar esperando un mensaje que no llega.
    - El hijo se recoge SIEMPRE (`finally`): ni timeout, ni error, ni
      éxito dejan procesos zombi."""
    if tiempo_max_s is None:
        tiempo_max_s = MAX_SEGUNDOS_EXTRACCION_PDF
    if tiempo_max_s <= 0:
        raise DocumentoDemasiadoGrandeError(
            f'La lectura del PDF tardó más de {tiempo_max_s} segundos '
            'y se canceló: el documento es demasiado pesado de extraer.')
    contexto = mp.get_context('fork' if os.name == 'posix' else 'spawn')
    recepcion, envio = contexto.Pipe(duplex=False)
    proceso = contexto.Process(target=_extraer_pdf_trabajador,
                               args=(str(ruta), max_chars, max_pages, envio),
                               daemon=True)
    proceso.start()
    envio.close()  # el padre no escribe: si el hijo muere, `recv` ve EOF
    try:
        if not recepcion.poll(tiempo_max_s):
            _terminar_proceso_pdf(proceso)
            raise DocumentoDemasiadoGrandeError(
                f'La lectura del PDF tardó más de {tiempo_max_s} segundos '
                'y se canceló: el documento es demasiado pesado de extraer.')
        try:
            estado, carga = recepcion.recv()
        except EOFError:
            _terminar_proceso_pdf(proceso)
            raise ValueError(
                'La lectura del PDF se interrumpió antes de terminar: el '
                'documento puede estar corrupto o ser demasiado pesado.') from None
        if estado == 'ok':
            return carga
        if estado == 'demasiado_grande':
            raise DocumentoDemasiadoGrandeError(carga)
        raise _recrear_error_pdf(*carga)  # ('error', (clase, mensaje))
    finally:
        # Recoger SIEMPRE al hijo (también tras éxito o timeout): un
        # proceso terminado sin `join` queda zombi hasta que el padre
        # muere, y MATEO es de larga vida.
        try:
            _terminar_proceso_pdf(proceso)
            proceso.join(5)
        except Exception:
            pass
        try:
            proceso.close()
        except Exception:
            pass
        try:
            recepcion.close()
        except Exception:
            pass


# Extensiones que el índice sabe leer. Debe coincidir con `extract()`: si se
# añade un formato aquí y no allí, `rebuild()` lo acepta y luego falla al leerlo.
ALLOWED = {'.txt', '.md', '.markdown', '.py', '.json', '.csv', '.tsv', '.js', '.mjs',
           '.ts', '.html', '.htm', '.css', '.java', '.c', '.h', '.cpp', '.hpp',
           '.go', '.rs', '.cs', '.php', '.sql', '.sh', '.bat', '.ps1', '.yml',
           '.yaml', '.toml', '.ini', '.log', '.pdf', '.docx', '.xlsx'}

MAX_FILE_BYTES = 25_000_000
SEARCH_CANDIDATES = 48
# Límites estructurales DOCX/XLSX (1.6.5, agente C): antes el extractor
# cargaba el documento entero y solo recortaba después, así que un
# .docx/.xlsx fabricado a mano agotaba memoria antes de que ningún tope
# actuara. Ahora los topes se aplican DURANTE la lectura, párrafo a
# párrafo / fila a fila (ver `extract`): son generosos para un documento
# legítimo (un .docx de 20.000 párrafos o un .xlsx de 50 hojas por
# 20.000 filas ya es un libro o una base de datos) y a la vez acotan el
# trabajo del extractor cuando no hay `max_chars` (el índice, que llama
# a `extract` sin tope de caracteres). El freno de memoria del archivo
# en sí sigue siendo la validación ZIP previa (64 MB descomprimidos).
MAX_HOJAS_XLSX = 50
MAX_FILAS_XLSX_POR_HOJA = 20_000
MAX_COLUMNAS_XLSX = 100
MAX_PARRAFOS_DOCX = 20_000
STOPWORDS = {
    'and', 'or', 'not', 'near', 'que', 'para', 'por', 'con', 'del', 'las',
    'los', 'una', 'uno', 'unos', 'unas', 'como', 'this', 'that', 'the',
}


class KnowledgeIndex:
    """Índice FTS5 del conocimiento local (`%LOCALAPPDATA%\\MATEO\\conocimiento`).

    Antes `context.build()` hacía `KnowledgeIndex()` en cada mensaje: eso abría
    una conexión SQLite nueva por mensaje y no la cerraba nunca, así que el
    proceso iba acumulando descriptores de archivo durante toda la sesión.
    Ahora la instancia se comparte (`KnowledgeIndex.get()`) y hay un `close()`
    explícito al salir."""

    _instance = None
    _instance_lock = threading.Lock()

    def __init__(self, path=None):
        self._lock = threading.RLock()
        self._path = Path(path) if path else DATA / 'knowledge.db'
        self._db = None

    @property
    def db(self):
        """Conexión perezosa. Antes se abría en el constructor, así que
        cualquier código que solo importara el módulo (o los tests) creaba el
        archivo knowledge.db en la carpeta de datos del usuario sin
        necesitarlo."""
        if self._db is None:
            with self._lock:
                if self._db is None:
                    conn = sqlite3.connect(self._path, check_same_thread=False)
                    conn.execute('PRAGMA busy_timeout=5000')
                    conn.execute('CREATE VIRTUAL TABLE IF NOT EXISTS chunks '
                                 'USING fts5(path, content, tokenize="unicode61")')
                    conn.commit()
                    self._db = conn
        return self._db

    @classmethod
    def get(cls):
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def close(self):
        with self._lock:
            if self._db is None:
                return
            try:
                self._db.commit()
                self._db.close()
            except sqlite3.Error:
                pass
            finally:
                self._db = None

    # ------------------------------------------------------------- extracción
    def extract(self, path, max_chars=None, max_pages=MAX_PAGINAS_PDF,
                tiempo_max_s=MAX_SEGUNDOS_EXTRACCION_PDF):
        """Extrae el texto de un documento (PDF, Word, Excel o texto plano).

        Límites (N-02): antes el PDF se extraía ENTERO —`'\\n'.join(...)`
        sobre todas las páginas— y solo después lo truncaba quien lo pedía,
        así que un PDF fabricado a mano agotaba memoria/CPU antes de que
        ningún tope actuara. Ahora:

        - PDF: se comprueba el número de páginas ANTES de extraer (con
          `len(reader.pages)`, barato: pypdf carga las páginas bajo
          demanda) y se rechaza si supera `max_pages`.
        - PDF: el texto se acumula página a página y se CORTA en cuanto se
          alcanza `max_chars` (si se pasa uno): las páginas que sobran ni
          se leen. Sin `max_chars` no hay tope de caracteres.
        - PDF: el tiempo lo impone el PROCESO PADRE desde fuera
          (`_extraer_pdf_aislado`): toda la lectura corre en un proceso
          hijo y si no responde en `tiempo_max_s` se le termina a la
          fuerza. El chequeo por página de antes no podía interrumpir
          un `extract_text()` bloqueado en una sola página patológica
          (H9, 1.6.3): ahora el límite es real.
        - DOCX/XLSX: el texto se acumula párrafo a párrafo / fila a fila
          y se CORTA en cuanto se alcanza `max_chars` (si se pasa uno):
          los párrafos y filas que sobran ni se leen (1.6.5). Además hay
          topes estructurales aunque no se pase `max_chars` (el índice
          llama sin tope): `MAX_PARRAFOS_DOCX` párrafos, `MAX_HOJAS_XLSX`
          hojas, `MAX_FILAS_XLSX_POR_HOJA` filas por hoja y
          `MAX_COLUMNAS_XLSX` columnas por fila. Límite honesto: en
          DOCX, `Document()` parsea el `document.xml` entero al
          construirse; ese parseo está acotado por la validación ZIP
          previa (64 MB descomprimidos) y lo que aquí se corta durante
          la lectura es la acumulación del texto. En XLSX el libro se
          cierra explícitamente (`book.close()` en `finally`, también
          al cortar antes de tiempo): antes quedaba abierto.
        - XLSX: el formato es el mismo que usaba el chat (`HOJA: título`
          por hoja y columnas separadas por tabulador), para que un
          documento se lea igual adjunto al chat que guardado en
          conocimiento: antes había dos formatos distintos.
        """
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix == '.pdf':
            return _extraer_pdf_aislado(path, max_chars, max_pages,
                                        tiempo_max_s)
        if suffix == '.docx':
            # Un .docx es un ZIP: antes de descomprimirlo se comprueba que
            # lo declarado no sea una bomba de descompresión (V-09).
            _validar_zip_seguro(path)
            from docx import Document
            partes = []
            total = 0
            # `islice` corta la iteración misma en el tope (un `enumerate`
            # con `break` consumiría un párrafo de más antes de comprobar).
            for parrafo in islice(Document(str(path)).paragraphs,
                                  MAX_PARRAFOS_DOCX):
                texto_parrafo = parrafo.text
                partes.append(texto_parrafo)
                total += len(texto_parrafo) + 1
                if max_chars is not None and total >= max_chars:
                    break
            texto = '\n'.join(partes)
            if max_chars is not None and len(texto) > max_chars:
                texto = texto[:max_chars]
            return texto
        if suffix == '.xlsx':
            _validar_zip_seguro(path)
            from openpyxl import load_workbook
            book = load_workbook(path, read_only=True, data_only=True)
            try:
                partes = []
                total = 0
                cortado = False
                for sheet in islice(book.worksheets, MAX_HOJAS_XLSX):
                    encabezado = 'HOJA: ' + sheet.title
                    partes.append(encabezado)
                    total += len(encabezado) + 1
                    for row in islice(sheet.iter_rows(values_only=True),
                                      MAX_FILAS_XLSX_POR_HOJA):
                        linea = '\t'.join(
                            '' if v is None else str(v)
                            for v in row[:MAX_COLUMNAS_XLSX])
                        partes.append(linea)
                        total += len(linea) + 1
                        if max_chars is not None and total >= max_chars:
                            cortado = True
                            break
                    if cortado:
                        break
                texto = '\n'.join(partes)
                if max_chars is not None and len(texto) > max_chars:
                    texto = texto[:max_chars]
                return texto
            finally:
                book.close()
        return path.read_text(encoding='utf-8', errors='replace')

    def _chunks(self, text, target=1800, overlap=400):
        """Trocea el texto intentando cerrar cada fragmento en un salto de
        párrafo o línea, en vez de una ventana fija que parte líneas de
        código o frases a mitad. Mantiene solape entre fragmentos contiguos
        para no perder contexto en el borde."""
        if not text:
            return
        if len(text) <= target:
            yield text
            return
        start = 0
        n = len(text)
        while start < n:
            end = min(start + target, n)
            if end < n:
                boundary = text.rfind('\n\n', start, end)
                if boundary <= start:
                    boundary = text.rfind('\n', start, end)
                if boundary > start + target // 2:
                    end = boundary + 1
            yield text[start:end]
            if end >= n:
                break
            # `max(end - overlap, start + 1)` garantiza avance estricto: sin el
            # +1, un `end` que cayera dentro del solape dejaría el bucle dando
            # vueltas sobre el mismo fragmento para siempre.
            start = max(end - overlap, start + 1)

    # --------------------------------------------------------------- indexado
    def _relative(self, path):
        try:
            return str(Path(path).resolve().relative_to(KNOW.resolve()))
        except ValueError:
            return str(path)

    def index_file(self, path):
        """Indexa (o reindexa) un único archivo. Devuelve el número de
        fragmentos añadidos, o 0 si no se pudo leer."""
        path = Path(path)
        rel = self._relative(path)
        try:
            text = self.extract(path)
        except Exception:
            return 0
        chunks = [c for c in self._chunks(text) if c.strip()]
        with self._lock:
            self.db.execute('DELETE FROM chunks WHERE path=?', (rel,))
            for chunk in chunks:
                self.db.execute('INSERT INTO chunks(path,content) VALUES(?,?)', (rel, chunk))
            self.db.commit()
        return len(chunks)

    def add_document(self, source):
        """Copia un documento del usuario a la carpeta de conocimiento y lo
        indexa. Devuelve la ruta destino."""
        source = Path(source).resolve()
        if not source.is_file():
            raise ValueError('El archivo no existe.')
        if source.suffix.lower() not in ALLOWED:
            raise ValueError('Formato no soportado para el conocimiento local.')
        if source.stat().st_size > MAX_FILE_BYTES:
            raise ValueError('El archivo supera el tamaño máximo admitido (25 MB).')
        KNOW.mkdir(parents=True, exist_ok=True)
        target = KNOW / source.name
        if source != target.resolve():
            shutil.copy2(source, target)
        self.index_file(target)
        return target

    def remove_document(self, name):
        """Quita un documento del conocimiento: borra el archivo de la carpeta
        y sus fragmentos del índice. `Path(name).name` descarta cualquier
        componente de carpeta, así que un '../algo' nunca sale de KNOW."""
        target = KNOW / Path(str(name)).name
        try:
            target.resolve().relative_to(KNOW.resolve())
        except ValueError:
            raise ValueError('Ruta no válida.')
        target.unlink(missing_ok=True)
        with self._lock:
            self.db.execute('DELETE FROM chunks WHERE path=?', (Path(str(name)).name,))
            self.db.commit()

    def rebuild(self):
        self.clear()
        count = 0
        for path in sorted(KNOW.rglob('*')):
            if not path.is_file() or path.suffix.lower() not in ALLOWED:
                continue
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            count += self.index_file(path)
        return count

    def clear(self):
        with self._lock:
            self.db.execute('DELETE FROM chunks')
            self.db.commit()

    # ---------------------------------------------------------------- consulta
    @staticmethod
    def _query_terms(query):
        """Normaliza una consulta y añade variantes morfológicas baratas.

        FTS5 es muy rápido, pero una búsqueda literal de «facturas» puede no
        encontrar «factura». Estas variantes no sustituyen embeddings: son una
        capa local, determinista y sin descargar otro modelo que mejora
        plurales, acentos y formas frecuentes en español e inglés.
        """
        raw = re.findall(r'[\wáéíóúüñ]{3,}', str(query).lower())
        terms = []
        for term in raw:
            plain = ''.join(
                ch for ch in unicodedata.normalize('NFKD', term)
                if not unicodedata.combining(ch)
            )
            if term in STOPWORDS or plain in STOPWORDS:
                continue
            variants = [term]
            if plain != term:
                variants.append(plain)
            for suffix in ('amientos', 'imientos', 'aciones', 'iciones',
                           'mente', 'ando', 'iendo', 'es', 'os', 'as', 's'):
                if len(plain) > len(suffix) + 3 and plain.endswith(suffix):
                    variants.append(plain[:-len(suffix)])
                    break
            for variant in variants:
                if variant and variant not in terms:
                    terms.append(variant)
        return terms

    def search(self, query, limit=5):
        """Búsqueda híbrida local: FTS5 + ranking por cobertura y relevancia.

        Primero recupera candidatos con el índice invertido y después los
        vuelve a ordenar considerando cuántos términos distintos cubre cada
        fragmento, coincidencias en la ruta y coincidencias de frase. Así una
        fuente que responde a toda la pregunta queda delante de otra que solo
        comparte una palabra. Todo ocurre en SQLite y memoria local.
        """
        terms = self._query_terms(query)
        if not terms:
            return []
        match = ' OR '.join('"' + t.replace('"', '""') + '"' for t in terms)
        try:
            with self._lock:
                rows = self.db.execute(
                    'SELECT path,content FROM chunks WHERE chunks MATCH ? '
                    'ORDER BY bm25(chunks) LIMIT ?', (match, max(int(limit) * 8, SEARCH_CANDIDATES))).fetchall()
        except sqlite3.Error:
            return []
        query_plain = ' '.join(terms)
        ranked = []
        for row in rows:
            path, content = row[0], row[1]
            low_content = str(content).lower()
            low_path = str(path).lower()
            coverage = sum(1 for term in terms if term in low_content or term in low_path)
            occurrences = sum(min(4, low_content.count(term)) for term in terms)
            path_hits = sum(2 for term in terms if term in low_path)
            phrase = 3 if len(query_plain.split()) > 1 and query_plain in low_content else 0
            score = coverage * 10 + occurrences + path_hits + phrase
            if score:
                ranked.append((score, path, content))
        ranked.sort(key=lambda item: (-item[0], item[1]))
        return [dict(path=path, content=content) for _, path, content in ranked[:max(1, int(limit))]]

    def documents(self):
        with self._lock:
            rows = self.db.execute(
                'SELECT path,COUNT(*) AS chunks,SUM(LENGTH(content)) AS chars '
                'FROM chunks GROUP BY path ORDER BY path').fetchall()
        return [dict(path=r[0], chunks=r[1], chars=r[2] or 0) for r in rows]

    def stats(self):
        with self._lock:
            row = self.db.execute(
                'SELECT COUNT(*),COUNT(DISTINCT path),COALESCE(SUM(LENGTH(content)),0) FROM chunks').fetchone()
        return {'chunks': row[0], 'documents': row[1], 'chars': row[2]}
