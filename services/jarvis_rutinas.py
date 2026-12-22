"""Rutinas y recordatorios de Jarvis — lógica determinista (1.7.25).

Lo que Jarvis puede resolver sin pasar por el modelo, lo resuelve aquí:
saludos con hora y fecha, estado de la PC, temporizadores y
recordatorios por voz, y las órdenes de PC más comunes (abrir/cerrar
programas, volumen, brillo, captura, buscar archivos, carpetas
conocidas, bloquear/suspender/apagar). Es más rápido que generar con
el modelo y, sobre todo, predecible: «buenas noches» nunca apaga nada
por sí solo, solo ofrece hacerlo y la acción sigue exigiendo la
confirmación del backend (`core/control_pc.py`), igual que en el chat
escrito. El «sí» hablado lo observa `procesar_respuesta_usuario` y la
autorización sigue viviendo fuera del modelo.

Privacidad: todo es local. No hay clima: una fuente gratis sin clave
(open-meteo) exige coordenadas, y la app no guarda ninguna ubicación;
sin ubicación guardada no se inventa el tiempo y sin red por defecto
(la búsqueda web está apagada salvo que el usuario la active) tampoco
se consulta. Si algún día hay ubicación guardada y permiso de red,
`resumen_del_dia` acepta un `clima` ya obtenido y lo incluye; este
módulo nunca sale a internet por su cuenta.

Los recordatorios se guardan en un JSON en el directorio de datos de
la app (`DATA/jarvis-recordatorios.json`), con escritura atómica. El
reloj es inyectable para poder probar el vencimiento sin esperar.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from services.jarvis import normalizar, saludo_segun_hora
from services.jarvis_hud import FRASES_CAPTURA

# ------------------------------------------------------------------ fechas
DIAS = ('lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado',
        'domingo')
MESES = ('enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio',
         'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre')


def fecha_en_espanol(ahora):
    return (f'{DIAS[ahora.weekday()]} {ahora.day} de '
            f'{MESES[ahora.month - 1]} de {ahora.year}')


def hora_en_espanol(ahora):
    """«9:05 de la mañana», «12:30 del mediodía», «8:15 de la noche»."""
    hora = ahora.hour
    if 6 <= hora < 12:
        tramo = 'de la mañana'
    elif 12 <= hora < 14:
        tramo = 'del mediodía'
    elif 14 <= hora < 21:
        tramo = 'de la tarde'
    else:
        tramo = 'de la noche'
    hora12 = hora % 12 or 12
    return f'{hora12}:{ahora.minute:02d} {tramo}'


def _duracion_legible(segundos):
    segundos = int(round(segundos))
    if segundos < 60:
        return f'{segundos} segundo' + ('s' if segundos != 1 else '')
    if segundos < 3600:
        minutos = segundos // 60
        resto = segundos % 60
        texto = f'{minutos} minuto' + ('s' if minutos != 1 else '')
        if resto:
            texto += f' y {resto} segundos'
        return texto
    horas = segundos // 3600
    minutos = (segundos % 3600) // 60
    texto = f'{horas} hora' + ('s' if horas != 1 else '')
    if minutos:
        texto += f' y {minutos} minutos'
    return texto


# ------------------------------------------------------- parseo de duración
_NUMEROS = {
    'un': 1, 'una': 1, 'uno': 1, 'dos': 2, 'tres': 3, 'cuatro': 4,
    'cinco': 5, 'seis': 6, 'siete': 7, 'ocho': 8, 'nueve': 9,
    'diez': 10, 'once': 11, 'doce': 12, 'trece': 13, 'catorce': 14,
    'quince': 15, 'dieciseis': 16, 'diecisiete': 17, 'dieciocho': 18,
    'diecinueve': 19, 'veinte': 20, 'veintiuno': 21, 'veintiun': 21,
    'veintidos': 22, 'veintitres': 23, 'veinticuatro': 24,
    'veinticinco': 25, 'veintiseis': 26, 'veintisiete': 27,
    'veintiocho': 28, 'veintinueve': 29, 'treinta': 30, 'cuarenta': 40,
    'cincuenta': 50, 'sesenta': 60, 'setenta': 70, 'ochenta': 80,
    'noventa': 90,
}
_UNIDADES = {
    'segundo': 1, 'segundos': 1, 'minuto': 60, 'minutos': 60,
    'hora': 3600, 'horas': 3600, 'dia': 86400, 'dias': 86400,
}
MAX_SEGUNDOS = 7 * 86400  # una semana: más que eso no es un temporizador


def _numero(tokens, i):
    """(valor, siguiente_i) si en tokens[i] empieza un número (dígitos o
    palabra, incluidos compuestos «cuarenta y cinco»), o (None, i)."""
    if i >= len(tokens):
        return None, i
    token = tokens[i]
    if token.isdigit():
        return int(token), i + 1
    if token not in _NUMEROS:
        return None, i
    valor = _NUMEROS[token]
    # Compuesto: «treinta y cinco» (decena + y + unidad menor que diez).
    if (valor >= 30 and valor % 10 == 0 and i + 2 < len(tokens)
            and tokens[i + 1] == 'y' and tokens[i + 2] in _NUMEROS
            and _NUMEROS[tokens[i + 2]] < 10):
        return valor + _NUMEROS[tokens[i + 2]], i + 3
    return valor, i + 1


def _duracion_desde(tokens, i):
    """Lee una duración que empieza en tokens[i]: «diez minutos»,
    «una hora y media», «media hora», «1 hora 30 minutos»…
    Devuelve (segundos, siguiente_i) o (None, i) si no hay duración."""
    total = 0
    leido = False
    while i < len(tokens):
        if tokens[i] == 'y' and leido:
            # «y» solo sigue si detrás viene otra parte de la duración.
            siguiente, _ = _duracion_desde(tokens, i + 1)
            if siguiente is None:
                break
            i += 1
            continue
        if tokens[i] == 'media' and i + 1 < len(tokens) \
                and tokens[i + 1] in ('hora', 'horas'):
            total += 1800
            i += 2
            leido = True
            continue
        if tokens[i] == 'medio' and i + 1 < len(tokens) \
                and tokens[i + 1] in ('minuto', 'minutos'):
            total += 30
            i += 2
            leido = True
            continue
        if tokens[i:i + 4] in (['un', 'cuarto', 'de', 'hora'],
                               ['una', 'cuarto', 'de', 'hora']):
            total += 900
            i += 4
            leido = True
            continue
        if tokens[i] == 'cuarto' and tokens[i + 1:i + 3] == ['de', 'hora']:
            total += 900
            i += 3
            leido = True
            continue
        valor, j = _numero(tokens, i)
        if valor is None:
            break
        if j < len(tokens) and tokens[j] in _UNIDADES:
            unidad = _UNIDADES[tokens[j]]
            total += valor * unidad
            i = j + 1
            leido = True
            # «una hora y media» / «un minuto y medio»: el medio suma la
            # mitad de la unidad recién leída.
            if tokens[i:i + 2] in (['y', 'media'], ['y', 'medio']):
                total += unidad // 2
                i += 2
            continue
        break
    if not leido or total <= 0 or total > MAX_SEGUNDOS:
        return None, i
    return total, i


def parsear_duracion(texto):
    """Segundos de una duración en español («diez minutos», «media
    hora», «1 hora y 30 minutos») o None si no se entiende entera.
    Un texto con sobras no vale: «diez minutos de siesta» no es una
    duración, es otra cosa."""
    tokens = normalizar(texto).split()
    if not tokens:
        return None
    segundos, i = _duracion_desde(tokens, 0)
    if segundos is None or i != len(tokens):
        return None
    return segundos


# ------------------------------------------------------------- recordatorios
class AlmacenRecordatorios:
    """Recordatorios y temporizadores persistentes en un JSON local.

    Cada uno: {id, texto, tipo ('recordatorio'|'temporizador'),
    creado_en, vence_en} en segundos epoch. El reloj se inyecta
    (`reloj`, por defecto `time.time`) para probar vencimientos.
    Escritura atómica (temporal + replace); un JSON corrupto se aparta
    como `.corrupto` y se empieza de cero, igual que settings.json.
    """

    def __init__(self, ruta, reloj=None):
        self._ruta = Path(ruta)
        self._reloj = reloj or time.time
        self._lock = threading.Lock()

    # -- persistencia -------------------------------------------------
    def _leer(self):
        try:
            datos = json.loads(self._ruta.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            try:
                self._ruta.replace(self._ruta.with_suffix('.json.corrupto'))
            except OSError:
                pass
            return []
        if not isinstance(datos, list):
            return []
        return [d for d in datos if isinstance(d, dict)
                and isinstance(d.get('vence_en'), (int, float))
                and str(d.get('texto') or '').strip()]

    def _guardar(self, lista):
        self._ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = self._ruta.with_suffix('.tmp')
        temporal.write_text(json.dumps(lista, ensure_ascii=False, indent=2),
                            encoding='utf-8')
        os.replace(temporal, self._ruta)

    def ahora(self):
        return self._reloj()

    # -- operaciones --------------------------------------------------
    def crear(self, texto, segundos, tipo='recordatorio'):
        """Crea y persiste. Devuelve el recordatorio, o None si el texto
        está vacío o la duración no es válida (no se crea nada)."""
        texto = ' '.join(str(texto or '').split()).strip()
        if not texto or not segundos or segundos <= 0 \
                or segundos > MAX_SEGUNDOS:
            return None
        ahora = self._reloj()
        nuevo = {
            'id': uuid.uuid4().hex[:8],
            'texto': texto[:200],
            'tipo': tipo if tipo in ('recordatorio', 'temporizador')
                    else 'recordatorio',
            'creado_en': ahora,
            'vence_en': ahora + float(segundos),
        }
        with self._lock:
            lista = self._leer()
            lista.append(nuevo)
            self._guardar(lista)
        return dict(nuevo)

    def listar(self):
        """Pendientes ordenados por vencimiento (sin los ya vencidos
        que aún no se hayan recogido con `vencidos`)."""
        ahora = self._reloj()
        with self._lock:
            lista = [d for d in self._leer() if d['vence_en'] > ahora]
        return sorted((dict(d) for d in lista),
                      key=lambda d: d['vence_en'])

    def vencidos(self, ahora=None):
        """Los que ya vencieron: se retiran del almacén al recogerlos,
        así cada aviso suena una sola vez."""
        ahora = self._reloj() if ahora is None else ahora
        with self._lock:
            lista = self._leer()
            vencidos = [d for d in lista if d['vence_en'] <= ahora]
            if vencidos:
                self._guardar([d for d in lista if d['vence_en'] > ahora])
        return sorted((dict(d) for d in vencidos),
                      key=lambda d: d['vence_en'])

    def cancelar(self, consulta=''):
        """Cancela por texto (o todos con «todos»). Devuelve
        (cancelados, error): si la consulta casa con varios, no cancela
        ninguno y el error los enumera para que se concrete."""
        consulta_norm = normalizar(consulta)
        with self._lock:
            lista = self._leer()
            if consulta_norm in ('', 'todos', 'todo'):
                if not lista:
                    return [], None
                self._guardar([])
                return [dict(d) for d in lista], None
            casa = [d for d in lista
                    if consulta_norm in normalizar(d['texto'])
                    or consulta_norm in (d.get('tipo') or '')]
            if not casa:
                return [], (f'No tengo ningún recordatorio que case con '
                            f'«{consulta}».')
            if len(casa) > 1:
                nombres = '; '.join(d['texto'] for d in casa)
                return [], (f'Hay {len(casa)} que casan: {nombres}. '
                            'Dime cuál cancelo, con más detalle.')
            self._guardar([d for d in lista if d['id'] != casa[0]['id']])
            return [dict(casa[0])], None

    # [1.7.30] Respaldo cifrado: exportar/importar pendientes.
    def exportar(self):
        with self._lock:
            return [dict(d) for d in self._leer()]

    def importar(self, lista):
        limpios = []
        for d in lista or []:
            if isinstance(d, dict) \
                    and isinstance(d.get('vence_en'), (int, float)) \
                    and str(d.get('texto') or '').strip():
                limpios.append({
                    'id': str(d.get('id') or uuid.uuid4().hex[:8])[:32],
                    'texto': str(d['texto'])[:200],
                    'tipo': d.get('tipo') if d.get('tipo') in
                    ('recordatorio', 'temporizador') else 'recordatorio',
                    'creado_en': float(d.get('creado_en') or
                                       self._reloj()),
                    'vence_en': float(d['vence_en']),
                })
        with self._lock:
            self._guardar(limpios)
        return len(limpios)


def texto_recordatorios(almacen, ahora_epoch=None):
    pendientes = almacen.listar() if almacen is not None else []
    if not pendientes:
        return 'No tienes recordatorios ni temporizadores pendientes.'
    ahora = (almacen.ahora() if almacen is not None else time.time()) \
        if ahora_epoch is None else ahora_epoch
    partes = []
    for rec in pendientes:
        falta = _duracion_legible(max(0, rec['vence_en'] - ahora))
        if rec.get('tipo') == 'temporizador':
            partes.append(f'un temporizador de {falta} para {rec["texto"]}'
                          if rec['texto'] != 'temporizador'
                          else f'un temporizador que vence en {falta}')
        else:
            partes.append(f'en {falta}: {rec["texto"]}')
    if len(partes) == 1:
        return f'Tienes uno pendiente: {partes[0]}.'
    return (f'Tienes {len(partes)} pendientes: '
            + '; '.join(partes) + '.')


# ------------------------------------------------------------ estado de la PC
def estado_pc(modulo_psutil=None, ruta_disco=None):
    """Foto del sistema con psutil (ya es dependencia de la app):
    CPU %, RAM %, disco libre/total en GB y batería si existe.
    Lo que no se pueda medir va a None: nunca se inventa un número."""
    estado = {'cpu': None, 'ram': None, 'disco_libre_gb': None,
              'disco_total_gb': None, 'bateria': None,
              'bateria_cargando': None}
    psutil = modulo_psutil
    if psutil is None:
        try:
            import psutil as _psutil
            psutil = _psutil
        except Exception:
            psutil = None
    if psutil is not None:
        try:
            estado['cpu'] = round(float(psutil.cpu_percent(interval=0.1)))
        except Exception:
            pass
        try:
            estado['ram'] = round(float(psutil.virtual_memory().percent))
        except Exception:
            pass
        try:
            uso = psutil.disk_usage(
                ruta_disco or Path.home().anchor or '/')
            estado['disco_libre_gb'] = round(uso.free / 1e9)
            estado['disco_total_gb'] = round(uso.total / 1e9)
        except Exception:
            pass
        try:
            bateria = psutil.sensors_battery()
            if bateria is not None:
                estado['bateria'] = round(float(bateria.percent))
                estado['bateria_cargando'] = bool(bateria.power_plugged)
        except Exception:
            pass
    if estado['disco_libre_gb'] is None:
        # Sin psutil, el disco sí se puede medir con la stdlib.
        try:
            import shutil
            uso = shutil.disk_usage(ruta_disco or Path.home().anchor or '/')
            estado['disco_libre_gb'] = round(uso.free / 1e9)
            estado['disco_total_gb'] = round(uso.total / 1e9)
        except Exception:
            pass
    return estado


def texto_estado_pc(estado):
    estado = estado or {}
    datos = []
    if estado.get('cpu') is not None:
        datos.append(f'procesador al {estado["cpu"]} %')
    if estado.get('ram') is not None:
        datos.append(f'memoria al {estado["ram"]} %')
    if estado.get('disco_libre_gb') is not None:
        datos.append(f'{estado["disco_libre_gb"]} GB libres en disco')
    if estado.get('bateria') is not None:
        cargando = ', cargando' if estado.get('bateria_cargando') else ''
        datos.append(f'batería al {estado["bateria"]} %{cargando}')
    if not datos:
        return 'No pude medir el estado de la PC ahora mismo.'
    cpu = estado.get('cpu') or 0
    ram = estado.get('ram') or 0
    if cpu >= 85 or ram >= 90:
        arranque = 'La PC va cargada, Mateo'
    elif cpu >= 50 or ram >= 70:
        arranque = 'La PC va trabajando'
    else:
        arranque = 'La PC va tranquila'
    return f'{arranque}: ' + ', '.join(datos) + '.'


# ------------------------------------------------------------------- rutinas
def resumen_del_dia(ahora=None, estado=None, almacen=None, tareas=None,
                    clima=None):
    """«Buenos días» / «qué tengo hoy»: saludo según la hora, fecha,
    estado de la PC, tareas y recordatorios. El clima solo aparece si
    quien llama ya lo obtuvo con ubicación guardada y permiso de red;
    aquí no se consulta ni se inventa (ver cabecera del módulo)."""
    ahora = ahora or datetime.now()
    partes = [f'{saludo_segun_hora(ahora)} Hoy es '
              f'{fecha_en_espanol(ahora)} y son las '
              f'{hora_en_espanol(ahora)}.']
    if clima:
        partes.append(str(clima).strip())
    if estado is not None:
        partes.append(texto_estado_pc(estado))
    pendientes_tareas = [t for t in (tareas or []) if str(t).strip()]
    if pendientes_tareas:
        if len(pendientes_tareas) == 1:
            partes.append(f'Tienes una tarea pendiente: '
                          f'{pendientes_tareas[0]}.')
        else:
            partes.append(f'Tienes {len(pendientes_tareas)} tareas '
                          f'pendientes; la primera: '
                          f'{pendientes_tareas[0]}.')
    if almacen is not None:
        partes.append(texto_recordatorios(almacen))
    return ' '.join(partes)


def resumen_buenas_noches(ahora=None, estado=None, almacen=None):
    """Cierre del día: resumen corto y OFERTA de apagar o suspender.
    Nunca ejecuta nada: la acción, si Mateo la pide, pasa después por
    la confirmación del backend como cualquier acción del sistema."""
    ahora = ahora or datetime.now()
    partes = [f'Buenas noches, Mateo. Son las {hora_en_espanol(ahora)} '
              f'del {fecha_en_espanol(ahora)}.']
    if estado is not None:
        partes.append(texto_estado_pc(estado))
    if almacen is not None:
        pendientes = almacen.listar()
        if pendientes:
            partes.append(f'Quedan {len(pendientes)} recordatorios '
                          'pendientes; te avisaré cuando venzan '
                          'mientras la app siga abierta.')
    partes.append('¿Quieres que apague la PC o la deje en suspensión? '
                  'Dime «apaga» o «suspende» y te pido confirmación '
                  'antes de tocar nada.')
    return ' '.join(partes)


# ------------------------------------------------------- órdenes deterministas
_CARPETAS = {
    'descargas': 'descargas', 'documentos': 'documentos',
    'escritorio': 'escritorio', 'imagenes': 'imagenes',
    'musica': 'musica', 'videos': 'videos',
}
_SISTEMA = {
    'bloquea': 'bloquear', 'suspende': 'suspender',
    'reinicia': 'reiniciar', 'apaga': 'apagar',
}


def _acciones_por_defecto(acciones, canal=None):
    if acciones is not None:
        return acciones
    from core import control_pc
    # [1.7.33 P1-01] El canal de origen viaja a cada registro de
    # confirmación; sin canal, control_pc rechaza (fail-closed).
    return {
        'abrir_programa': lambda n: control_pc.abrir_programa(
            n, canal=canal),
        'cerrar_programa': lambda n: control_pc.cerrar_programa(
            n, canal=canal),
        'abrir_carpeta': control_pc.abrir_carpeta_conocida,
        'ajustar': control_pc.ajustar_windows,
        'sistema': lambda a: control_pc.accion_sistema(a, canal=canal),
        'captura': control_pc.captura_pantalla,
        'buscar': control_pc.buscar_archivos,
        'alias': tuple(control_pc.PROGRAMAS),
    }


def _resultado(respuesta, tipo, pendiente=None):
    return {'respuesta': respuesta, 'tipo': tipo, 'pendiente': pendiente}


def _crear_recordatorio(tokens, original, almacen, tipo):
    """Parsea «… en <duración> que <texto>» / «temporizador de
    <duración> para <texto>» sobre tokens normalizados. El texto se
    recupera del original cuando se puede, para conservar acentos."""
    # Localizar dónde empieza la duración: tras «en»/«de»/«dentro de».
    for i, token in enumerate(tokens):
        if token in ('en', 'de') and i + 1 < len(tokens):
            segundos, j = _duracion_desde(tokens, i + 1)
            if segundos is not None:
                resto = tokens[j:]
                if resto and resto[0] in ('que', 'para', 'de'):
                    resto = resto[1:]
                texto = ' '.join(resto).strip()
                # El texto, mejor del original: conserva acentos y
                # mayúsculas («que llame a mamá», no «que llame a mama»).
                m_original = re.search(r'\b(?:que|para)\s+(.+)$',
                                       original, re.IGNORECASE)
                if m_original and texto and normalizar(
                        m_original.group(1)).startswith(texto.split()[0]):
                    texto = m_original.group(1).strip(' .')
                if tipo == 'temporizador' and not texto:
                    texto = 'temporizador'
                if not texto:
                    return _resultado(
                        '¿Qué quieres que te recuerde? Dime, por ejemplo: '
                        'recuérdame en diez minutos que saque la basura.',
                        'error')
                if almacen is None:
                    return _resultado(
                        'Ahora mismo no puedo guardar recordatorios.',
                        'error')
                creado = almacen.crear(texto, segundos, tipo=tipo)
                if creado is None:
                    return _resultado(
                        'No pude crear ese recordatorio; prueba con otra '
                        'duración, por ejemplo diez minutos.', 'error')
                if tipo == 'temporizador':
                    aviso = (f'Temporizador de '
                             f'{_duracion_legible(segundos)} en marcha'
                             + (f' para {texto}.' if texto != 'temporizador'
                                else '.'))
                else:
                    aviso = (f'Hecho, Mateo. En '
                             f'{_duracion_legible(segundos)} te recuerdo: '
                             f'{texto}.')
                return _resultado(aviso, tipo)
    return _resultado(
        'No entendí la duración, así que no creé nada. Dime, por '
        'ejemplo: recuérdame en diez minutos que saque la basura, o pon '
        'un temporizador de cinco minutos.', 'error')


def interpretar_orden(texto, almacen=None, ahora=None, estado_fn=None,
                      acciones=None, tareas=None, clima=None, canal=None):
    """Orden determinista de Jarvis o None si no es de las suyas (y
    entonces responde el modelo como siempre).

    Devuelve {'respuesta', 'tipo', 'pendiente'}: `pendiente` marca lo
    que espera el «sí» de Mateo —('sistema', acción), ('cerrar',
    programa) u ('oferta_noche',)— para que el backend reintente la
    acción tras la confirmación hablada. La confirmación en sí la
    registra `core.control_pc.procesar_respuesta_usuario`; aquí no se
    autoriza nada.
    """
    original = str(texto or '').strip()
    norm = normalizar(original)
    if not norm:
        return None
    tokens = norm.split()
    ahora = ahora or datetime.now()
    estado = (lambda: estado_fn()) if estado_fn else (lambda: estado_pc())

    # -- rutinas ------------------------------------------------------
    if norm in ('buenos dias', 'que tengo hoy', 'resumen del dia',
                'como va el dia', 'que hay hoy', 'buenas tardes',
                'buenas') or norm.startswith(
                    ('buenos dias ', 'que tengo hoy')):
        return _resultado(
            resumen_del_dia(ahora, estado(), almacen, tareas=tareas,
                            clima=clima),
            'rutina')
    if norm in ('buenas noches', 'a dormir', 'me voy a dormir',
                'cierre del dia') or norm.startswith('buenas noches '):
        return _resultado(
            resumen_buenas_noches(ahora, estado(), almacen), 'rutina',
            pendiente=('oferta_noche',))
    if norm in ('como esta la pc', 'estado del sistema',
                'estado de la pc', 'como va la pc', 'diagnostico',
                'estado del equipo'):
        return _resultado(texto_estado_pc(estado()), 'rutina')
    if norm in ('que clima hace', 'como esta el clima', 'clima de hoy',
                'que tiempo hace', 'va a llover hoy'):
        if clima:
            return _resultado(str(clima).strip(), 'rutina')
        return _resultado(
            'No tengo el clima, Mateo: actívalo en Ajustes con tu '
            'ciudad y lo consulto al momento. Sin eso no te lo invento.',
            'rutina')
    if norm in ('que hora es', 'dime la hora', 'la hora'):
        return _resultado(
            f'Son las {hora_en_espanol(ahora)}, Mateo.', 'rutina')
    if norm in ('que dia es hoy', 'que fecha es hoy', 'dime la fecha',
                'en que dia estamos'):
        return _resultado(f'Hoy es {fecha_en_espanol(ahora)}.', 'rutina')

    # -- recordatorios y temporizadores -------------------------------
    if norm in ('que recordatorios tengo', 'mis recordatorios',
                'lista de recordatorios', 'que temporizadores tengo',
                'recordatorios pendientes'):
        return _resultado(texto_recordatorios(almacen), 'recordatorios')
    if tokens[0] in ('cancela', 'cancelar', 'quita', 'borra') and (
            'recordatorio' in norm or 'temporizador' in norm):
        consulta = norm
        for muletilla in ('cancela', 'cancelar', 'quita', 'borra', 'el',
                          'la', 'los', 'las', 'recordatorio',
                          'recordatorios', 'temporizador',
                          'temporizadores', 'de'):
            consulta = re.sub(rf'\b{muletilla}\b', ' ', consulta)
        consulta = ' '.join(consulta.split())
        if almacen is None:
            return _resultado('No tengo recordatorios guardados.',
                              'recordatorios')
        if not consulta:
            # «cancela el temporizador» cancela temporizadores, no todo.
            consulta = 'temporizador' if 'temporizador' in norm \
                else 'recordatorio' if 'recordatorio' in norm else 'todos'
        cancelados, error = almacen.cancelar(consulta)
        if error:
            return _resultado(error, 'error')
        if not cancelados:
            return _resultado('No había nada que cancelar.',
                              'recordatorios')
        if len(cancelados) == 1:
            return _resultado(
                f'Cancelado: {cancelados[0]["texto"]}.', 'recordatorios')
        return _resultado(
            f'Cancelados los {len(cancelados)} recordatorios.',
            'recordatorios')
    if norm.startswith(('recuerdame', 'avisame', 'pon un recordatorio',
                        'crea un recordatorio')):
        return _crear_recordatorio(tokens, original, almacen,
                                   'recordatorio')
    if norm.startswith(('pon un temporizador', 'pon temporizador',
                        'temporizador de', 'pon una cuenta atras',
                        'cuenta atras de')):
        return _crear_recordatorio(tokens, original, almacen,
                                   'temporizador')

    # -- control de PC --------------------------------------------------
    acc = _acciones_por_defecto(acciones, canal=canal)

    # Volumen / brillo absolutos: «pon el volumen a setenta».
    m = re.match(r'^(?:pon|sube|baja|ajusta|deja)? ?(?:el |la )?'
                 r'(volumen|brillo) (?:a|al|en) (.+)$', norm)
    if m:
        valor, j = _numero(m.group(2).split(), 0)
        if valor is not None and j == len(m.group(2).split()) \
                and 0 <= valor <= 100:
            return _resultado(acc['ajustar'](m.group(1), str(valor)),
                              'pc')
        return _resultado(
            f'El {m.group(1)} va de 0 a 100. Dime, por ejemplo: '
            f'pon el {m.group(1)} a 50.', 'error')

    if norm in ('sube el volumen', 'baja el volumen', 'sube el brillo',
                'baja el brillo', 'mas volumen', 'menos volumen'):
        ajuste = 'brillo' if 'brillo' in norm else 'volumen'
        return _resultado(
            f'¿A cuánto dejo el {ajuste}, Mateo? Dime un número de 0 a '
            f'100, por ejemplo: pon el {ajuste} a 70.', 'pc')

    # Captura de pantalla.
    if norm in FRASES_CAPTURA:
        return _resultado(acc['captura'](), 'pc')

    # Buscar archivos en las carpetas habituales.
    m = re.match(r'^(?:busca|encuentra|localiza) (?:el |la |un |una )?'
                 r'(?:archivo |fichero |documento )?(?:llamado |que se '
                 r'llame )?(.+)$', norm)
    if m and tokens[0] in ('busca', 'encuentra', 'localiza') and not any(
            pista in norm for pista in ('en internet', 'en la web',
                                        'informacion sobre', 'noticias')):
        consulta = m.group(1).strip()
        if consulta:
            return _resultado(acc['buscar'](consulta), 'pc')

    # Carpetas conocidas: «abre descargas», «abre la carpeta de documentos».
    m = re.match(r'^abre (?:la carpeta (?:de )?)?'
                 r'(descargas|documentos|escritorio|imagenes|musica|'
                 r'videos)$', norm)
    if m:
        return _resultado(acc['abrir_carpeta'](_CARPETAS[m.group(1)]),
                          'pc')

    # Acciones del sistema: siempre con confirmación del backend.
    m = re.match(r'^(bloquea|suspende|reinicia|apaga)'
                 r'(?: la pc| el equipo| el ordenador| la computadora)?$',
                 norm)
    if m:
        accion = _SISTEMA[m.group(1)]
        respuesta = acc['sistema'](accion)
        pendiente = ('sistema', accion) if 'Confirmas' in respuesta \
            else None
        return _resultado(respuesta, 'pc', pendiente=pendiente)

    # Abrir / cerrar programas conocidos (orden exacta, sin coletillas:
    # «abre Spotify y pon música» sigue siendo para el modelo).
    alias = {normalizar(a): a for a in acc.get('alias', ())}
    m = re.match(r'^(abre|cierra|cerrar|abrir) (?:el |la )?(.+)$', norm)
    if m and m.group(2) in alias:
        nombre = alias[m.group(2)]
        if m.group(1) in ('abre', 'abrir'):
            return _resultado(acc['abrir_programa'](nombre), 'pc')
        respuesta = acc['cerrar_programa'](nombre)
        pendiente = ('cerrar', nombre) if 'Confirmas' in respuesta \
            else None
        return _resultado(respuesta, 'pc', pendiente=pendiente)

    return None
