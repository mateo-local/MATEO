"""Calendario local y correo opt-in — «vida completa» (1.7.31).

Backend puro y testeable, sin interfaz. Dos piezas:

Calendario: un SQLite local propio (como `services/memoria_larga.py`:
conexión por operación, sin handles abiertos) con eventos reales de
Mateo. El briefing sale SOLO de esos datos: sin eventos dice que no
hay nada, nunca se inventa un examen. La detección de órdenes es
determinista («agrega examen de matemáticas mañana», «qué tengo esta
semana»); sin fecha clara pide aclaración en vez de adivinar el día.

Correo: credenciales IMAP cifradas en disco y resumen de cabeceras
recientes. En Windows se usa DPAPI (CryptProtectData: solo ese
usuario en ese equipo puede descifrar). En otros sistemas,
AES-256-GCM de `cryptography` con una clave local en un archivo
hermano restringido a 0600 — protege si se copia solo el archivo de
credenciales o si alguien lo lee por encima, NO si alguien se lleva
la carpeta entera; DPAPI es la opción fuerte y es la de Windows, que
es donde vive MATEO. Sin criptografía seria NO se guarda nada en
texto plano: error honesto y ningún archivo. El archivo nunca
contiene la contraseña en claro, `estado_correo` nunca la devuelve,
y el resumen lee solo cabeceras (BODY.PEEK[HEADER.FIELDS…]): no
descarga cuerpos ni marca mensajes como leídos. Sin credenciales no
se inventan correos.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sqlite3
import threading
import unicodedata
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

MAX_TITULO = 300
MAX_NOTAS = 2000
DIAS_SEMANA = ('lunes', 'martes', 'miércoles', 'jueves', 'viernes',
               'sábado', 'domingo')
MESES = ('enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
         'julio', 'agosto', 'septiembre', 'octubre', 'noviembre',
         'diciembre')
TIPOS_CONOCIDOS = frozenset({'evento', 'examen', 'tarea', 'cita',
                             'clase', 'cumpleanos', 'recordatorio',
                             'partido', 'entrega'})


def _normalizar(texto):
    limpio = unicodedata.normalize('NFKD', str(texto or ''))
    limpio = ''.join(c for c in limpio if not unicodedata.combining(c))
    limpio = re.sub(r'[^a-z0-9/: ]+', ' ', limpio.lower())
    return ' '.join(limpio.split())


def _como_fecha(valor):
    """date desde date/datetime/'YYYY-MM-DD'/ISO con hora, o None."""
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor or '').strip()
    if not texto:
        return None
    try:
        return date.fromisoformat(texto[:10])
    except ValueError:
        return None


def _como_hora(valor):
    """'HH:MM' validada desde 'H:MM'/'HH:MM'/'HH:MM:SS', '' si viene
    vacía, None si es imposible."""
    texto = str(valor or '').strip()
    if not texto:
        return ''
    coincidencia = re.fullmatch(r'(\d{1,2}):(\d{2})(?::\d{2})?', texto)
    if not coincidencia:
        return None
    hora, minuto = int(coincidencia.group(1)), int(coincidencia.group(2))
    if hora > 23 or minuto > 59:
        return None
    return f'{hora:02d}:{minuto:02d}'


class CalendarioLocal:
    """Eventos persistentes en un SQLite local.

    Cada evento: {id, titulo, fecha ('YYYY-MM-DD'), hora ('HH:MM' o
    ''), tipo, notas, creado_en}. Id autoincremental sin reutilizar.
    """

    def __init__(self, ruta_db):
        self._ruta = Path(ruta_db)
        self._lock = threading.Lock()
        self._ruta.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conectar()) as db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS eventos('
                'id INTEGER PRIMARY KEY AUTOINCREMENT,'
                'titulo TEXT NOT NULL,'
                'fecha TEXT NOT NULL,'
                'hora TEXT NOT NULL DEFAULT \'\','
                'tipo TEXT NOT NULL DEFAULT \'evento\','
                'notas TEXT NOT NULL DEFAULT \'\','
                'creado_en TEXT NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS eventos_fecha '
                       'ON eventos(fecha)')
            db.commit()

    def _conectar(self):
        db = sqlite3.connect(self._ruta, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA busy_timeout=10000')
        return db

    @staticmethod
    def _fila(row):
        return {'id': row['id'], 'titulo': row['titulo'],
                'fecha': row['fecha'], 'hora': row['hora'],
                'tipo': row['tipo'], 'notas': row['notas'],
                'creado_en': row['creado_en']}

    def agregar(self, titulo, fecha_iso, hora='', tipo='evento',
                notas=''):
        """Guarda un evento y lo devuelve. Título vacío, fecha u hora
        imposibles: ValueError y no se guarda nada. `fecha_iso`
        acepta 'YYYY-MM-DD' o ISO con hora (la hora se toma de ahí
        si `hora` viene vacía)."""
        limpio = ' '.join(str(titulo or '').split()).strip()
        if not limpio:
            raise ValueError('El evento necesita un título.')
        fecha = _como_fecha(fecha_iso)
        if fecha is None:
            raise ValueError(
                f'Fecha no válida: «{fecha_iso}». Usa AAAA-MM-DD.')
        if not str(hora or '').strip() \
                and isinstance(fecha_iso, str) and 'T' in fecha_iso:
            hora = fecha_iso.split('T', 1)[1][:5]
        hora_valida = _como_hora(hora)
        if hora_valida is None:
            raise ValueError(f'Hora no válida: «{hora}». Usa HH:MM.')
        tipo_limpio = _normalizar(tipo).replace(' ', '_')[:40] \
            or 'evento'
        creado = datetime.now().isoformat(timespec='seconds')
        with self._lock, closing(self._conectar()) as db:
            cursor = db.execute(
                'INSERT INTO eventos(titulo, fecha, hora, tipo, '
                'notas, creado_en) VALUES(?,?,?,?,?,?)',
                (limpio[:MAX_TITULO], fecha.isoformat(), hora_valida,
                 tipo_limpio, str(notas or '')[:MAX_NOTAS], creado))
            db.commit()
            nuevo_id = cursor.lastrowid
        return {'id': nuevo_id, 'titulo': limpio[:MAX_TITULO],
                'fecha': fecha.isoformat(), 'hora': hora_valida,
                'tipo': tipo_limpio,
                'notas': str(notas or '')[:MAX_NOTAS],
                'creado_en': creado}

    def listar(self, desde=None, hasta=None, limite=50):
        """Eventos entre `desde` y `hasta` (ambos inclusive, fechas
        ISO o date; None = sin límite por ese lado), en orden de
        fecha y hora (con hora antes que sin hora el mismo día)."""
        limite = max(0, min(int(limite), 1000))
        condiciones, parametros = [], []
        fecha_desde, fecha_hasta = _como_fecha(desde), _como_fecha(hasta)
        if desde is not None and fecha_desde is None:
            raise ValueError(f'Fecha «desde» no válida: «{desde}».')
        if hasta is not None and fecha_hasta is None:
            raise ValueError(f'Fecha «hasta» no válida: «{hasta}».')
        if fecha_desde:
            condiciones.append('fecha >= ?')
            parametros.append(fecha_desde.isoformat())
        if fecha_hasta:
            condiciones.append('fecha <= ?')
            parametros.append(fecha_hasta.isoformat())
        donde = (' WHERE ' + ' AND '.join(condiciones)) \
            if condiciones else ''
        with self._lock, closing(self._conectar()) as db:
            filas = db.execute(
                'SELECT * FROM eventos' + donde +
                ' ORDER BY fecha, CASE WHEN hora = \'\' THEN 1 '
                'ELSE 0 END, hora, id LIMIT ?',
                (*parametros, limite)).fetchall()
        return [self._fila(f) for f in filas]

    def proximos(self, dias=7, ahora=None):
        """Eventos de hoy a hoy+`dias` (inclusive), en orden."""
        hoy = _como_fecha(ahora) or date.today()
        dias = max(0, min(int(dias), 366))
        return self.listar(desde=hoy, hasta=hoy + timedelta(days=dias),
                           limite=1000)

    def borrar(self, evento_id):
        """Borrado real por id. True si existía y se borró."""
        try:
            evento_id = int(evento_id)
        except (TypeError, ValueError):
            return False
        with self._lock, closing(self._conectar()) as db:
            cursor = db.execute('DELETE FROM eventos WHERE id=?',
                                (evento_id,))
            db.commit()
            return cursor.rowcount > 0

    @staticmethod
    def _frase_evento(evento):
        """«examen de matemáticas» sin duplicar el tipo si el título
        ya lo trae."""
        titulo = evento['titulo']
        tipo = evento.get('tipo') or 'evento'
        if tipo == 'evento' or _normalizar(titulo).startswith(
                _normalizar(tipo)):
            frase = titulo
        elif tipo == 'cumpleanos':
            frase = f'cumpleaños de {titulo}'
        else:
            frase = f'{tipo} de {titulo}'
        if evento.get('hora'):
            frase += f' a las {evento["hora"]}'
        return frase

    def lineas_briefing(self, ahora=None):
        """Frases del briefing («qué tengo hoy») SOLO desde datos.

        Hoy y mañana se nombran evento a evento; el resto de la
        semana se resume. Sin nada en 7 días: una línea honesta
        diciendo que no hay nada. Nunca un examen inventado.
        """
        hoy = _como_fecha(ahora) or date.today()
        manana = hoy + timedelta(days=1)
        eventos = self.proximos(dias=7, ahora=hoy)
        if not eventos:
            return ['No tienes nada en el calendario para hoy ni '
                    'para los próximos 7 días.']
        lineas = []
        de_hoy = [e for e in eventos if e['fecha'] == hoy.isoformat()]
        de_manana = [e for e in eventos
                     if e['fecha'] == manana.isoformat()]
        resto = [e for e in eventos
                 if e['fecha'] not in (hoy.isoformat(),
                                       manana.isoformat())]
        for etiqueta, lista in (('Hoy', de_hoy), ('Mañana', de_manana)):
            if lista:
                frases = '; '.join(self._frase_evento(e) for e in lista)
                lineas.append(f'{etiqueta} tienes {frases}.')
        if not de_hoy and not de_manana:
            lineas.append('Hoy y mañana no tienes nada en el '
                          'calendario.')
        if resto:
            partes = []
            for evento in resto[:4]:
                fecha = _como_fecha(evento['fecha'])
                dia = (f'el {DIAS_SEMANA[fecha.weekday()]} '
                       f'{fecha.day} de {MESES[fecha.month - 1]}')
                partes.append(f'{dia}, {self._frase_evento(evento)}')
            extra = (f' y {len(resto) - 4} más'
                     if len(resto) > 4 else '')
            lineas.append('En los próximos días: '
                          + '; '.join(partes) + extra + '.')
        return lineas


# ------------------------------------------------- órdenes en español
_DIAS_NORM = {'lunes': 0, 'martes': 1, 'miercoles': 2, 'jueves': 3,
              'viernes': 4, 'sabado': 5, 'domingo': 6}
_CONSULTAR_RE = re.compile(
    r'^(?:que\s+(?:tengo|hay)(?:\s+en\s+(?:mi\s+)?calendario)?'
    r'|que\s+hay\s+en\s+(?:mi\s+)?calendario'
    r'|mi\s+calendario|calendario)'
    r'(?:\s+(.+))?$')
# Verbos inequívocos de calendario: «pon»/«crea»/«guarda» quedan
# fuera a propósito (música, memoria, archivos…), no se roban frases.
_AGREGAR_RE = re.compile(
    r'^(?:agrega|agregar|anade|añade|apunta|apuntar|agenda|agendar|'
    r'nuevo\s+evento|nueva\s+cita)\b\s*',
    re.IGNORECASE)
_TENGO_RE = re.compile(r'^(?:yo\s+)?tengo\b\s*', re.IGNORECASE)
_FECHA_NUMERICA_RE = re.compile(
    r'\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b')
_HORA_RE = re.compile(
    r'\ba\s+las?\s+(\d{1,2})(?::(\d{2}))?\s*'
    r'(de\s+la\s+(manana|tarde|noche))?\b'
    r'|\b(\d{1,2}):(\d{2})\b')


def _extraer_fecha(norm, hoy):
    """(fecha|None, frase_consumida, error|None) sobre texto
    normalizado. «pasado mañana» antes que «mañana»; día de semana =
    su próxima aparición (hoy si hoy es ese día; «el próximo
    viernes» salta a la semana que viene si hoy ya es viernes).
    dd/mm sin año: este año, o el que viene si ya pasó."""
    if 'pasado manana' in norm:
        return hoy + timedelta(days=2), 'pasado manana', None
    if re.search(r'\bmanana\b', norm):
        return hoy + timedelta(days=1), 'manana', None
    if re.search(r'\bhoy\b', norm):
        return hoy, 'hoy', None
    coincidencia = _FECHA_NUMERICA_RE.search(norm)
    if coincidencia:
        dia, mes = int(coincidencia.group(1)), int(coincidencia.group(2))
        anio_txt = coincidencia.group(3)
        try:
            if anio_txt:
                anio = int(anio_txt)
                if anio < 100:
                    anio += 2000
                fecha = date(anio, mes, dia)
            else:
                fecha = date(hoy.year, mes, dia)
                if fecha < hoy:
                    fecha = date(hoy.year + 1, mes, dia)
        except ValueError:
            return None, coincidencia.group(0), (
                f'«{coincidencia.group(0)}» no es una fecha real '
                'del calendario.')
        return fecha, coincidencia.group(0), None
    for nombre, numero in _DIAS_NORM.items():
        coincidencia = re.search(
            r'\b(el\s+proximo\s+|el\s+|este\s+)?' + nombre + r'\b', norm)
        if coincidencia:
            delta = (numero - hoy.weekday()) % 7
            if delta == 0 and 'proximo' in coincidencia.group(0):
                delta = 7
            return hoy + timedelta(days=delta), \
                coincidencia.group(0), None
    return None, '', None


def _extraer_hora(norm):
    """('HH:MM'|'', frase_consumida). «a las 5 de la tarde» → 17:00;
    «a las 5» a secas se respeta tal cual (05:00): no se adivina."""
    coincidencia = _HORA_RE.search(norm)
    if not coincidencia:
        return '', ''
    if coincidencia.group(5) is not None:
        hora, minuto = int(coincidencia.group(5)), \
            int(coincidencia.group(6))
        parte = None
    else:
        hora = int(coincidencia.group(1))
        minuto = int(coincidencia.group(2) or 0)
        parte = coincidencia.group(4)
    if parte in ('tarde', 'noche') and hora < 12:
        hora += 12
    if hora > 23 or minuto > 59:
        return '', coincidencia.group(0)
    return f'{hora:02d}:{minuto:02d}', coincidencia.group(0)


def _limpiar_titulo(original, frases):
    """Título tal cual se dijo, sin el verbo ni las frases de
    fecha/hora (que vienen normalizadas: se quitan por patrón
    tolerante a acentos)."""
    titulo = ' ' + original.strip(' .¡!¿?') + ' '
    for frase in frases:
        if not frase:
            continue
        patron = r'\s' + r'\s+'.join(
            re.escape(p) for p in frase.split()) + r'\s'
        titulo = re.sub(patron, ' ', titulo, flags=re.IGNORECASE)
        # La misma frase con acentos («mañana», «miércoles»…).
        con_acentos = frase.replace('manana', 'mañana') \
            .replace('miercoles', 'miércoles') \
            .replace('sabado', 'sábado') \
            .replace('proximo', 'próximo')
        if con_acentos != frase:
            patron = r'\s' + r'\s+'.join(
                re.escape(p) for p in con_acentos.split()) + r'\s'
            titulo = re.sub(patron, ' ', titulo, flags=re.IGNORECASE)
    titulo = re.sub(r'\s+(?:el|la|para|a|de)\s*$', '', titulo.strip(),
                    flags=re.IGNORECASE)
    titulo = re.sub(r'^(?:el|la|un|una|para)\s+', '', titulo.strip(),
                    flags=re.IGNORECASE)
    return ' '.join(titulo.split()).strip(' .,')


def detectar_orden_calendario(texto, ahora=None):
    """Orden de calendario en español, o None si no es de las suyas.

    Devuelve dict con 'accion':
      · 'consultar' — {'desde', 'hasta', 'cuando'} para listar
        («qué tengo mañana / esta semana / el viernes»).
      · 'agregar' — {'titulo', 'fecha', 'hora', 'tipo'} listo para
        `CalendarioLocal.agregar`.
      · 'aclarar' — {'motivo', 'titulo'}: se entendió la intención
        pero falta la fecha o es imposible; NO se inventa un día.

    Fechas: hoy, mañana, pasado mañana, día de semana, dd/mm[/aaaa].
    «Esta semana» = de hoy a hoy+7. El tipo se infiere solo si la
    palabra viene en el título (examen, tarea, cita…).
    """
    hoy = _como_fecha(ahora) or date.today()
    original = ' '.join(str(texto or '').split()).strip(' .¡!¿?')
    if not original:
        return None
    norm = _normalizar(original)

    coincidencia = _CONSULTAR_RE.match(norm)
    if coincidencia:
        resto = coincidencia.group(1) or ''
        if 'esta semana' in resto or 'proximos dias' in resto:
            return {'accion': 'consultar', 'desde': hoy.isoformat(),
                    'hasta': (hoy + timedelta(days=7)).isoformat(),
                    'cuando': 'esta semana'}
        fecha, _frase, error = _extraer_fecha(resto, hoy)
        if error:
            return {'accion': 'aclarar', 'motivo': error, 'titulo': ''}
        if fecha is None:
            # «qué tengo» a secas: hoy y mañana, sin inventar rango.
            return {'accion': 'consultar', 'desde': hoy.isoformat(),
                    'hasta': (hoy + timedelta(days=1)).isoformat(),
                    'cuando': 'hoy y mañana'}
        return {'accion': 'consultar', 'desde': fecha.isoformat(),
                'hasta': fecha.isoformat(),
                'cuando': f'el {DIAS_SEMANA[fecha.weekday()]} '
                          f'{fecha.day} de {MESES[fecha.month - 1]}'}

    verbo = _AGREGAR_RE.match(original) or _TENGO_RE.match(original)
    if not verbo:
        return None
    cuerpo = original[verbo.end():].strip()
    norm_cuerpo = _normalizar(cuerpo)
    if norm_cuerpo.startswith('que '):
        # «tengo que estudiar mañana» es una obligación, no un
        # evento que guardar: que lo atienda quien toque.
        return None
    if not cuerpo:
        return {'accion': 'aclarar',
                'motivo': '¿Qué agrego y para qué día? No me invento '
                          'ni el evento ni la fecha.',
                'titulo': ''}
    fecha, frase_fecha, error = _extraer_fecha(norm_cuerpo, hoy)
    hora, frase_hora = _extraer_hora(norm_cuerpo)
    titulo = _limpiar_titulo(cuerpo, [frase_fecha, frase_hora])
    if error:
        return {'accion': 'aclarar', 'motivo': error, 'titulo': titulo}
    if fecha is None:
        return {'accion': 'aclarar',
                'motivo': (f'¿Para qué día es «{titulo}»? Dime hoy, '
                           'mañana, un día de la semana o una fecha '
                           'como 20/12 y lo agrego; no adivino el '
                           'día.'),
                'titulo': titulo}
    if not titulo:
        return {'accion': 'aclarar',
                'motivo': '¿Qué evento agrego ese día? Falta el '
                          'título y no me lo invento.',
                'titulo': ''}
    tipo = 'evento'
    for palabra in _normalizar(titulo).split():
        if palabra in TIPOS_CONOCIDOS:
            tipo = palabra
            break
    return {'accion': 'agregar', 'titulo': titulo,
            'fecha': fecha.isoformat(), 'hora': hora, 'tipo': tipo}


# ------------------------------------------------------ correo cifrado
MAGIA_CORREO = 'MATEO-CORREO-CIFRADO'
VERSION_CORREO = 1


class CorreoError(Exception):
    """Motivo legible; nunca se guarda la contraseña en claro."""


def _ruta_clave(ruta):
    ruta = Path(ruta)
    return ruta.with_name(ruta.name + '.clave')


def _restringir(ruta):
    try:
        os.chmod(ruta, 0o600)
    except OSError:
        pass


def _escribir_atomico(ruta, contenido_bytes):
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + '.tmp')
    descriptor = os.open(temporal, os.O_WRONLY | os.O_CREAT
                         | os.O_TRUNC, 0o600)
    try:
        os.write(descriptor, contenido_bytes)
    finally:
        os.close(descriptor)
    _restringir(temporal)
    os.replace(temporal, ruta)
    _restringir(ruta)


def _dpapi_disponible():
    return os.name == 'nt'


def _dpapi(cifrar, datos):
    """CryptProtectData/CryptUnprotectData vía ctypes (solo Windows).
    Devuelve bytes; lanza CorreoError si Windows dice que no."""
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD),
                    ('pbData', ctypes.POINTER(ctypes.c_char))]

    def _blob(contenido):
        buffer = ctypes.create_string_buffer(contenido, len(contenido))
        return DATA_BLOB(len(contenido),
                         ctypes.cast(buffer,
                                     ctypes.POINTER(ctypes.c_char))), \
            buffer

    entrada, _buffer = _blob(datos)
    salida = DATA_BLOB()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    if cifrar:
        funcion = crypt32.CryptProtectData
        # CRYPTPROTECT_UI_FORBIDDEN: sin ventanas sorpresa.
        ok = funcion(ctypes.byref(entrada), 'MATEO correo', None,
                     None, None, 0x1, ctypes.byref(salida))
    else:
        funcion = crypt32.CryptUnprotectData
        ok = funcion(ctypes.byref(entrada), None, None, None, None,
                     0x1, ctypes.byref(salida))
    if not ok:
        raise CorreoError('Windows (DPAPI) no pudo '
                          + ('cifrar' if cifrar else 'descifrar')
                          + ' las credenciales del correo; no se '
                            'guardó nada en claro.')
    try:
        return ctypes.string_at(salida.pbData, salida.cbData)
    finally:
        kernel32.LocalFree(salida.pbData)


def _clave_local(ruta, crear=False):
    """Clave AES de 32 bytes del archivo hermano (0600). Con
    `crear=False` y sin archivo: CorreoError honesto."""
    ruta_clave = _ruta_clave(ruta)
    if ruta_clave.exists():
        try:
            clave = base64.b64decode(
                ruta_clave.read_text(encoding='utf-8').strip(),
                validate=True)
        except Exception:
            raise CorreoError('El archivo de clave del correo está '
                              'dañado: no puedo descifrar las '
                              'credenciales.')
        if len(clave) != 32:
            raise CorreoError('El archivo de clave del correo está '
                              'dañado: no puedo descifrar las '
                              'credenciales.')
        return clave
    if not crear:
        raise CorreoError('Falta el archivo de clave del correo '
                          f'({ruta_clave.name}): sin él no puedo '
                          'descifrar las credenciales.')
    clave = os.urandom(32)
    ruta_clave.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(ruta_clave,
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(descriptor, base64.b64encode(clave))
    finally:
        os.close(descriptor)
    _restringir(ruta_clave)
    return clave


def _aesgcm():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        return AESGCM
    except Exception:
        return None


def guardar_credenciales_correo(ruta, host, usuario, contrasena,
                                puerto=993):
    """Guarda las credenciales IMAP cifradas. Devuelve el estado
    (sin contraseña). Datos inválidos o sin criptografía seria:
    CorreoError y NO se escribe ningún archivo en claro."""
    host = str(host or '').strip()
    usuario = str(usuario or '').strip()
    contrasena = str(contrasena or '')
    try:
        puerto = int(puerto)
    except (TypeError, ValueError):
        puerto = 0
    if not host or any(c.isspace() for c in host):
        raise CorreoError('Falta el servidor de correo (host IMAP, '
                          'como imap.gmail.com).')
    if not usuario:
        raise CorreoError('Falta el usuario del correo.')
    if not contrasena:
        raise CorreoError('Falta la contraseña del correo: sin ella '
                          'no guardo una conexión a medias.')
    if not 1 <= puerto <= 65535:
        raise CorreoError('El puerto IMAP no es válido (normalmente '
                          '993 con SSL).')
    claro = json.dumps({'host': host, 'usuario': usuario,
                        'contrasena': contrasena, 'puerto': puerto},
                       ensure_ascii=False).encode('utf-8')
    if _dpapi_disponible():
        metodo = 'dpapi'
        sobre = {'magia': MAGIA_CORREO, 'version': VERSION_CORREO,
                 'metodo': metodo,
                 'datos': base64.b64encode(
                     _dpapi(True, claro)).decode()}
    else:
        AESGCM = _aesgcm()
        if AESGCM is None:
            raise CorreoError(
                'Falta la librería cryptography y este sistema no '
                'tiene DPAPI: sin cifrado serio no guardo la '
                'contraseña en texto plano. Descarga cryptography '
                'desde Ajustes y vuelve a intentarlo.')
        metodo = 'aes-256-gcm'
        clave = _clave_local(ruta, crear=True)
        nonce = os.urandom(12)
        cabecera = {'magia': MAGIA_CORREO, 'version': VERSION_CORREO,
                    'metodo': metodo,
                    'nonce': base64.b64encode(nonce).decode()}
        aad = json.dumps(cabecera, sort_keys=True).encode('utf-8')
        cifrado = AESGCM(clave).encrypt(nonce, claro, aad)
        sobre = dict(cabecera)
        sobre['datos'] = base64.b64encode(cifrado).decode()
    _escribir_atomico(ruta, json.dumps(
        sobre, ensure_ascii=False, indent=2).encode('utf-8'))
    return estado_correo(ruta)


def cargar_credenciales_correo(ruta):
    """{'host', 'usuario', 'contrasena', 'puerto', 'metodo'} o None
    si no hay archivo. Archivo dañado o indescifrable: CorreoError
    (no se devuelve nada a medias)."""
    ruta = Path(ruta)
    if not ruta.exists():
        return None
    try:
        sobre = json.loads(ruta.read_text(encoding='utf-8'))
    except Exception:
        raise CorreoError('El archivo de credenciales del correo '
                          'está dañado.')
    if not isinstance(sobre, dict) \
            or sobre.get('magia') != MAGIA_CORREO \
            or sobre.get('version') != VERSION_CORREO:
        raise CorreoError('Ese archivo no es de credenciales de '
                          'correo de MATEO.')
    try:
        cifrado = base64.b64decode(sobre['datos'], validate=True)
    except Exception:
        raise CorreoError('El archivo de credenciales del correo '
                          'está dañado.')
    metodo = sobre.get('metodo')
    if metodo == 'dpapi':
        if not _dpapi_disponible():
            raise CorreoError('Esas credenciales se cifraron con '
                              'DPAPI en Windows y aquí no se pueden '
                              'descifrar.')
        claro = _dpapi(False, cifrado)
    elif metodo == 'aes-256-gcm':
        AESGCM = _aesgcm()
        if AESGCM is None:
            raise CorreoError('Falta la librería cryptography para '
                              'descifrar las credenciales del correo.')
        try:
            nonce = base64.b64decode(sobre['nonce'], validate=True)
        except Exception:
            raise CorreoError('El archivo de credenciales del correo '
                              'está dañado.')
        cabecera = {k: sobre[k] for k in
                    ('magia', 'version', 'metodo', 'nonce')}
        aad = json.dumps(cabecera, sort_keys=True).encode('utf-8')
        from cryptography.exceptions import InvalidTag
        try:
            claro = AESGCM(_clave_local(ruta)).decrypt(
                nonce, cifrado, aad)
        except InvalidTag:
            raise CorreoError('Las credenciales del correo no se '
                              'pudieron descifrar (archivo o clave '
                              'manipulados). Vuelve a conectar el '
                              'correo.')
    else:
        raise CorreoError('Método de cifrado de correo desconocido.')
    try:
        datos = json.loads(claro.decode('utf-8'))
    except Exception:
        raise CorreoError('Las credenciales del correo están '
                          'dañadas por dentro.')
    if not isinstance(datos, dict) or not datos.get('host') \
            or not datos.get('usuario') \
            or not datos.get('contrasena'):
        raise CorreoError('Las credenciales del correo están '
                          'dañadas por dentro.')
    return {'host': datos['host'], 'usuario': datos['usuario'],
            'contrasena': datos['contrasena'],
            'puerto': int(datos.get('puerto') or 993),
            'metodo': metodo}


def borrar_credenciales_correo(ruta):
    """Borra credenciales y su clave hermana. True si había algo."""
    ruta = Path(ruta)
    habia = ruta.exists()
    for archivo in (ruta, _ruta_clave(ruta)):
        try:
            archivo.unlink()
        except FileNotFoundError:
            pass
    return habia


def estado_correo(ruta):
    """Foto para la interfaz, NUNCA con la contraseña:
    {'configurado', 'conectado', 'host', 'usuario', 'puerto',
    'metodo', 'motivo'}. «Conectado» = credenciales guardadas y
    descifrables, no conexión comprobada en vivo."""
    try:
        credenciales = cargar_credenciales_correo(ruta)
    except CorreoError as error:
        return {'configurado': False, 'conectado': False, 'host': '',
                'usuario': '', 'puerto': 993, 'metodo': '',
                'motivo': str(error)}
    if credenciales is None:
        return {'configurado': False, 'conectado': False, 'host': '',
                'usuario': '', 'puerto': 993, 'metodo': '',
                'motivo': 'El correo no está conectado: conecta tu '
                          'cuenta en Ajustes y te resumo los '
                          'mensajes recientes. Sin conectar no me '
                          'invento correos.'}
    return {'configurado': True, 'conectado': True,
            'host': credenciales['host'],
            'usuario': credenciales['usuario'],
            'puerto': credenciales['puerto'],
            'metodo': credenciales['metodo'],
            'motivo': 'Correo conectado (credenciales guardadas '
                      'cifradas; conexión sin comprobar ahora).'}


def resumen_correo(ruta_credenciales, limite=5, imap_factory=None):
    """Cabeceras recientes de la bandeja de entrada.

    Sin credenciales: {'ok': False, 'motivo': 'correo no
    conectado…', 'correos': []} y cero red. Con ellas, IMAP-SSL
    (o `imap_factory(host, puerto)` inyectable con la interfaz de
    `imaplib.IMAP4_SSL`) y solo cabeceras recientes vía
    BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)]: no se descargan
    cuerpos ni se marcan leídos. Devuelve {'ok', 'motivo',
    'correos': [{'remitente', 'asunto', 'fecha'}]} del más reciente
    al más viejo. Fallo de red/login: ok False con motivo, sin
    correos inventados y sin la contraseña en el motivo.
    """
    limite = max(0, min(int(limite), 50))
    try:
        credenciales = cargar_credenciales_correo(ruta_credenciales)
    except CorreoError as error:
        return {'ok': False, 'motivo': str(error), 'correos': []}
    if credenciales is None:
        return {'ok': False,
                'motivo': 'El correo no está conectado: conecta tu '
                          'cuenta en Ajustes y te resumo los '
                          'mensajes recientes. Sin conectar no me '
                          'invento correos.',
                'correos': []}
    if limite == 0:
        return {'ok': True, 'motivo': '', 'correos': []}
    if imap_factory is None:
        import imaplib

        def imap_factory(host, puerto):
            return imaplib.IMAP4_SSL(host, puerto, timeout=15)
    conexion = None
    try:
        conexion = imap_factory(credenciales['host'],
                                credenciales['puerto'])
        conexion.login(credenciales['usuario'],
                       credenciales['contrasena'])
        estado, _datos = conexion.select('INBOX', readonly=True)
        if estado != 'OK':
            raise CorreoError('El servidor no dejó abrir la bandeja '
                              'de entrada.')
        estado, datos = conexion.search(None, 'ALL')
        if estado != 'OK' or not datos:
            raise CorreoError('El servidor no dejó listar la bandeja '
                              'de entrada.')
        ids = datos[0].split() if datos[0] else []
        correos = []
        for mensaje_id in reversed(ids[-limite:]):
            estado, partes = conexion.fetch(
                mensaje_id,
                '(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])')
            if estado != 'OK' or not partes:
                continue
            crudo = b''
            for parte in partes:
                if isinstance(parte, tuple) and len(parte) > 1 \
                        and isinstance(parte[1], (bytes, bytearray)):
                    crudo = bytes(parte[1])
                    break
            if not crudo:
                continue
            correos.append(_cabecera_a_dict(crudo))
        return {'ok': True, 'motivo': '', 'correos': correos}
    except CorreoError as error:
        return {'ok': False, 'motivo': str(error), 'correos': []}
    except Exception as error:
        motivo = (f'No pude leer el correo en '
                  f'{credenciales["host"]} ({type(error).__name__}): '
                  'revisa la conexión y que la contraseña sea de '
                  'aplicación si tu proveedor la exige. No te '
                  'invento mensajes.')
        # Cinturón y tirantes: la contraseña jamás en un motivo.
        if credenciales['contrasena'] in motivo:
            motivo = motivo.replace(credenciales['contrasena'], '•••')
        return {'ok': False, 'motivo': motivo, 'correos': []}
    finally:
        if conexion is not None:
            try:
                conexion.logout()
            except Exception:
                pass


def _cabecera_a_dict(crudo):
    from email import policy
    from email.parser import BytesParser
    mensaje = BytesParser(policy=policy.default).parsebytes(crudo)
    return {
        'remitente': ' '.join(str(mensaje.get('From') or '').split()),
        'asunto': ' '.join(str(mensaje.get('Subject') or '').split())
                  or '(sin asunto)',
        'fecha': ' '.join(str(mensaje.get('Date') or '').split()),
    }
