import json, os, sqlite3, threading, time, uuid
from datetime import datetime
from .config import DB, ROOT


class StorageError(RuntimeError):
    """La base de datos no se pudo abrir. Lleva la ruta y el motivo dentro para
    que la interfaz pueda mostrar algo útil en vez de un traceback de sqlite3."""


def _open_database(path, attempts=5):
    """Abre la base con reintentos y sin depender de WAL.

    En Windows, `sqlite3.OperationalError: unable to open database file` no
    significa que el archivo esté corrupto: casi siempre es un bloqueo
    momentáneo del sistema (antivirus, otra instancia cerrando, una copia de
    seguridad). Antes, ese instante tumbaba la aplicación entera. Ahora se
    reintenta con una espera creciente y, si WAL no está disponible (unidad de
    red, carpeta sin permisos de escritura), se sigue en modo `DELETE`.
    """
    directory = path.parent
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StorageError(
            f'No se pudo crear la carpeta de datos:\n{directory}\n\n{exc}') from exc
    # `os.access` miente en Windows cuando el proceso tiene un token restringido
    # (por ejemplo, un ejecutable marcado con «integridad baja» por un sandbox):
    # dice que la carpeta es escribible y luego el `open()` falla con
    # PermissionError. La única prueba fiable es intentar escribir de verdad.
    probe = directory / '.mateo_escritura'
    try:
        probe.write_text('x', encoding='ascii')
        probe.unlink()
    except OSError as exc:
        raise StorageError(
            f'La carpeta de datos existe, pero este proceso no puede escribir en ella:\n'
            f'{directory}\n\nMotivo: {exc}\n\n'
            'Pasa cuando MATEO se ejecuta desde una carpeta con permisos restringidos '
            '(por ejemplo, una carpeta marcada como integridad baja por un sandbox o '
            'un antivirus). Copia la carpeta de MATEO a otra ubicación, por ejemplo '
            'C:\\MATEO, y ejecútala desde ahí.') from exc

    last = None
    for index in range(attempts):
        connection = None
        try:
            connection = sqlite3.connect(path, check_same_thread=False, timeout=10)
            connection.row_factory = sqlite3.Row
            connection.execute('PRAGMA busy_timeout=10000')
            try:
                connection.execute('PRAGMA journal_mode=WAL')
            except sqlite3.OperationalError:
                # Sin -wal/-shm no hay WAL, pero la aplicación puede funcionar.
                connection.execute('PRAGMA journal_mode=DELETE')
            return connection
        except sqlite3.OperationalError as exc:
            last = exc
            if connection is not None:
                try:
                    connection.close()
                except sqlite3.Error:
                    pass
            if index < attempts - 1:
                time.sleep(0.3 * (index + 1))
    raise StorageError(
        f'No se pudo abrir la base de datos:\n{path}\n\n'
        f'Motivo: {last}\n\n'
        'Cierra cualquier otra ventana de MATEO y vuelve a intentarlo. '
        'Si el problema continúa, ejecuta:  python main.py --reparar-db') from last


def now():
    return datetime.now().isoformat(timespec='seconds')


def repair_text(value):
    if not isinstance(value, str) or not any(mark in value for mark in ('Ã', 'Â', 'â€', 'ðŸ')):
        return value
    try:
        fixed = value.encode('latin-1').decode('utf-8')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value
    old_score = sum(value.count(mark) for mark in ('Ã', 'Â', 'â€', 'ðŸ'))
    new_score = sum(fixed.count(mark) for mark in ('Ã', 'Â', 'â€', 'ðŸ'))
    return fixed if new_score < old_score else value


def _like(term):
    """Escapa un término para usarlo en LIKE sin que `%` o `_` del usuario se
    interpreten como comodines. Sin esto, buscar "50%" devolvía todo."""
    escaped = term.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return f'%{escaped}%'


class Store:
    """El chat y las tareas de Developer corren en hilos de fondo mientras la UI
    puede seguir leyendo/escribiendo (nuevo mensaje, favorito, etc.) desde el
    hilo principal. sqlite3 con check_same_thread=False permite eso, pero sin
    protección propia dos operaciones simultáneas pueden chocar con
    "database is locked" o, peor, intercalarse sobre la misma conexión.

    Antes solo las escrituras tomaban el lock: las lecturas (chats(), messages(),
    memories()) se ejecutaban sin protección sobre la conexión compartida
    mientras un hilo de fondo escribía. Ahora todas las operaciones pasan por
    el mismo lock reentrante (_lock es RLock porque chats() llama a
    messages() internamente y necesita poder reentrar) y WAL + busy_timeout
    absorben cualquier choque puntual con otro proceso."""

    def __init__(self):
        self._lock = threading.RLock()
        self.closed = False
        self.db = _open_database(DB)
        # NORMAL es el ajuste recomendado con WAL: sigue siendo seguro ante
        # caídas de la aplicación, pero evita un fsync por transacción, que en
        # un chat con streaming se nota.
        self.db.execute('PRAGMA synchronous=NORMAL')
        self.db.executescript(
            """PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY,title TEXT,created TEXT,updated TEXT,favorite INTEGER DEFAULT 0,deleted TEXT);
            CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY,chat_id TEXT,role TEXT,content TEXT,created TEXT,FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE);
            CREATE TABLE IF NOT EXISTS memories(id TEXT PRIMARY KEY,content TEXT,created TEXT);
            CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,content TEXT,done INTEGER DEFAULT 0,created TEXT);
            CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id);
            CREATE INDEX IF NOT EXISTS idx_chats_updated ON chats(favorite DESC,updated DESC);"""
        )
        self.db.commit()
        self.migrate()
        self.repair_encoding()

    # ---------------------------------------------------------------- interno
    def _rows(self, sql, params=()):
        with self._lock:
            return [dict(x) for x in self.db.execute(sql, params)]

    def _write(self, sql, params=()):
        with self._lock:
            self.db.execute(sql, params)
            self.db.commit()

    def repair_encoding(self):
        changed = 0
        with self._lock:
            for table, column in (('messages', 'content'), ('chats', 'title'), ('memories', 'content'), ('tasks', 'content')):
                for row in self.db.execute(f'SELECT rowid,{column} FROM {table}').fetchall():
                    fixed = repair_text(row[1])
                    if fixed != row[1]:
                        self.db.execute(f'UPDATE {table} SET {column}=? WHERE rowid=?', (fixed, row[0]))
                        changed += 1
            if changed:
                self.db.commit()
        return changed

    def migrate(self):
        with self._lock:
            if self.db.execute('SELECT COUNT(*) FROM chats').fetchone()[0]:
                return
        p = ROOT / 'eco_chats.json'
        try:
            raw = json.loads(p.read_text(encoding='utf-8'))
        except Exception:
            return
        if not isinstance(raw, dict):
            return
        with self._lock:
            for cid, c in raw.items():
                if not isinstance(c, dict):
                    continue
                stamp = now()
                self.db.execute('INSERT OR IGNORE INTO chats VALUES(?,?,?,?,0,NULL)', (str(cid), c.get('title', c.get('titulo', 'Sesión')), stamp, stamp))
                for m in c.get('messages', c.get('mensajes', [])):
                    if not isinstance(m, dict):
                        continue
                    role = m.get('role') or ('user' if str(m.get('autor', '')).lower() in ('tu', 'tú', 'usuario') else 'assistant')
                    content = str(m.get('content', m.get('texto', '')))
                    self.db.execute('INSERT INTO messages VALUES(?,?,?,?,?)', (str(uuid.uuid4()), str(cid), role, content, stamp))
            self.db.commit()

    def close(self):
        """Cierra la conexión al salir. Sin esto, el proceso podía quedarse con
        el archivo .db y sus .wal/-shm abiertos hasta que Windows terminara."""
        with self._lock:
            if self.closed:
                return
            self.closed = True
            try:
                self.db.commit()
                self.db.close()
            except sqlite3.Error:
                pass

    # ------------------------------------------------------------------ chats
    def new_chat(self):
        cid = str(uuid.uuid4())
        n = now()
        self._write('INSERT INTO chats VALUES(?,?,?,?,0,NULL)', (cid, 'Nueva sesión', n, n))
        return cid

    def chats(self, q='', trash=False):
        """Lista de conversaciones. La búsqueda se resuelve en SQL en vez de
        traer todos los mensajes de todos los chats a memoria y filtrar en
        Python (que era O(n·m) y se notaba con historiales grandes)."""
        condition = 'c.deleted IS ' + ('NOT NULL' if trash else 'NULL')
        if not q:
            return self._rows(f'SELECT c.* FROM chats c WHERE {condition} ORDER BY c.favorite DESC,c.updated DESC')
        pattern = _like(q.lower())
        return self._rows(
            f"""SELECT DISTINCT c.* FROM chats c
                LEFT JOIN messages m ON m.chat_id=c.id
                WHERE {condition}
                  AND (LOWER(c.title) LIKE ? ESCAPE '\\' OR LOWER(m.content) LIKE ? ESCAPE '\\')
                ORDER BY c.favorite DESC,c.updated DESC""",
            (pattern, pattern),
        )

    def chat(self, cid):
        rows = self._rows('SELECT * FROM chats WHERE id=?', (cid,))
        return rows[0] if rows else None

    def messages(self, cid):
        return self._rows('SELECT role,content,created FROM messages WHERE chat_id=? ORDER BY rowid', (cid,))

    def add_message(self, cid, role, text):
        """Guarda un mensaje y devuelve su id.

        El id que devuelve es lo que permite el autoguardado durante el
        streaming (`update_message`): la respuesta del asistente se inserta
        vacía al empezar a generar y se reescribe a medida que llegan los
        tokens, así que matar el proceso a mitad de una respuesta ya no
        pierde lo generado hasta ese momento.
        """
        n = now()
        mid = str(uuid.uuid4())
        with self._lock:
            self.db.execute('INSERT INTO messages VALUES(?,?,?,?,?)', (mid, cid, role, text, n))
            self.db.execute('UPDATE chats SET updated=? WHERE id=?', (n, cid))
            self.db.commit()
        return mid

    def update_message(self, mid, text):
        """Reescribe el contenido de un mensaje y lo guarda en disco.

        Solo se usa para el autoguardado incremental de la respuesta del
        asistente mientras se genera (ver `Backend.send`): cada llamada hace
        commit, así que lo escrito sobrevive aunque el proceso muera justo
        después.
        """
        with self._lock:
            self.db.execute('UPDATE messages SET content=? WHERE id=?', (str(text), str(mid)))
            self.db.commit()

    def delete_message(self, mid):
        """Borra un mensaje por id.

        Se usa para retirar el marcador vacío de una generación que falló
        antes de producir nada, para que el chat no quede con una burbuja
        vacía del asistente.
        """
        with self._lock:
            self.db.execute('DELETE FROM messages WHERE id=?', (str(mid),))
            self.db.commit()

    def rename(self, cid, title):
        self._write('UPDATE chats SET title=? WHERE id=?', (str(title)[:80], cid))

    def delete_from(self, cid, index):
        """Borra el mensaje en la posición `index` y todos los posteriores.

        Se usa al editar un mensaje ya enviado: lo que venía después deja de
        tener sentido, porque el modelo respondió a una pregunta que ya no
        existe. Se identifica por posición y no por id para no cambiar el
        esquema ni la forma en que el frontend pinta la lista.

        Devuelve cuántos mensajes se han descartado."""
        with self._lock:
            filas = self.db.execute(
                'SELECT rowid FROM messages WHERE chat_id=? ORDER BY rowid', (cid,)).fetchall()
            if not filas or index < 0 or index >= len(filas):
                return 0
            desde = filas[index][0]
            cursor = self.db.execute(
                'DELETE FROM messages WHERE chat_id=? AND rowid>=?', (cid, desde))
            self.db.commit()
            return cursor.rowcount

    def pop_last_message(self, cid):
        """Elimina el último mensaje de un chat. Se usa al regenerar una
        respuesta: hay que descartar la anterior antes de volver a preguntar,
        o la historia que recibe el modelo incluiría la respuesta que
        justamente queremos sustituir."""
        with self._lock:
            row = self.db.execute(
                'SELECT rowid FROM messages WHERE chat_id=? ORDER BY rowid DESC LIMIT 1', (cid,)).fetchone()
            if row:
                self.db.execute('DELETE FROM messages WHERE rowid=?', (row[0],))
                self.db.commit()
                return True
        return False

    def favorite(self, cid):
        self._write('UPDATE chats SET favorite=1-favorite WHERE id=?', (cid,))

    def trash(self, cid):
        self._write('UPDATE chats SET deleted=? WHERE id=?', (now(), cid))

    def restore(self, cid):
        self._write('UPDATE chats SET deleted=NULL WHERE id=?', (cid,))

    def purge(self, cid):
        # foreign_keys=ON + ON DELETE CASCADE limpia también los mensajes; el
        # DELETE explícito de abajo es un cinturón de seguridad por si la
        # conexión se abrió alguna vez sin el pragma activo.
        with self._lock:
            self.db.execute('DELETE FROM messages WHERE chat_id=?', (cid,))
            self.db.execute('DELETE FROM chats WHERE id=?', (cid,))
            self.db.commit()

    # -------------------------------------------------------- memoria y tareas
    def memories(self):
        return self._rows('SELECT * FROM memories ORDER BY rowid DESC')

    def add_memory(self, x):
        text = str(x).strip()
        if not text:
            raise ValueError('La memoria no puede estar vacía.')
        with self._lock:
            self.db.execute('INSERT INTO memories VALUES(?,?,?)', (str(uuid.uuid4()), text[:2000], now()))
            self.db.commit()

    def del_memory(self, x):
        self._write('DELETE FROM memories WHERE id=?', (x,))

    def tasks(self):
        return self._rows('SELECT * FROM tasks ORDER BY done,rowid DESC')

    def add_task(self, x):
        text = str(x).strip()
        if not text:
            raise ValueError('La tarea no puede estar vacía.')
        with self._lock:
            self.db.execute('INSERT INTO tasks VALUES(?,?,0,?)', (str(uuid.uuid4()), text[:2000], now()))
            self.db.commit()

    def toggle_task(self, x):
        self._write('UPDATE tasks SET done=1-done WHERE id=?', (x,))

    def del_task(self, x):
        self._write('DELETE FROM tasks WHERE id=?', (x,))

    # ------------------------------------------------------------------ info
    def stats(self):
        with self._lock:
            def one(sql):
                return self.db.execute(sql).fetchone()[0]
            return {
                'chats': one('SELECT COUNT(*) FROM chats WHERE deleted IS NULL'),
                'trashed': one('SELECT COUNT(*) FROM chats WHERE deleted IS NOT NULL'),
                'messages': one('SELECT COUNT(*) FROM messages'),
                'memories': one('SELECT COUNT(*) FROM memories'),
                'tasks': one('SELECT COUNT(*) FROM tasks WHERE done=0'),
            }
