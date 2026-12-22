"""Jarvis proactivo de verdad — avisa solo con datos reales (1.7.31).

El centinela (1.7.29) vigila umbrales de la PC y las rutinas
aprendidas sugieren hábitos; este motor junta eso con la vida de
Mateo —examen o tarea mañana, recordatorio vencido, lluvia mañana
según el pronóstico real— y decide si vale la pena interrumpir.

Reglas de la casa, las mismas de siempre:

· Opt-in estricto: sin ``contexto['activo'] is True`` no hay avisos,
  y en horario de silencio (22:30–07:30 por defecto, cruza
  medianoche) tampoco, ni siquiera el disco casi lleno. Silencio
  total y predecible: quien integra decide si despierta a Mateo
  por otra vía, aquí no se cuela nada.
· Lo que no viene en el contexto, no se avisa. Sin
  ``clima_manana`` no hay lluvia; sin eventos no hay examen; la PC
  «saturada» exige sostenido de verdad (``sostenido=True`` o
  muestras seguidas por encima del umbral), un pico no basta.
· Sugiere, nunca ejecuta: cada aviso lleva
  ``solo_sugerencia=True`` y el mensaje pregunta o propone.
· Sin spam entre arranques: el último aviso de cada tipo se
  guarda en un JSON propio (``ruta_estado``) y no se repite
  dentro del cooldown (6 h por defecto).

Backend puro y testeable: ``evaluar(contexto, ahora)`` no lee
sensores ni red; quien llama arma el contexto con datos reales
(telemetría, calendario, clima opt-in) y decide cómo hablar.
"""
from __future__ import annotations

import json
import math
import re
import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path

SILENCIO_INICIO_DEFECTO = '22:30'
SILENCIO_FIN_DEFECTO = '07:30'
COOLDOWN_DEFECTO = 21600  # 6 h entre avisos del mismo tipo
DISCO_MIN_GB_DEFECTO = 10.0
CPU_UMBRAL_DEFECTO = 90.0
RAM_UMBRAL_DEFECTO = 90.0
MUESTRAS_MINIMAS_DEFECTO = 3

SEVERIDAD_INFO = 'info'
SEVERIDAD_AVISO = 'aviso'
SEVERIDAD_CRITICA = 'critica'
_NIVEL = {SEVERIDAD_INFO: 0, SEVERIDAD_AVISO: 1, SEVERIDAD_CRITICA: 2}

_PALABRAS_LLUVIA = ('lluvia', 'llover', 'llovera', 'chubasco',
                    'tormenta', 'precipitacion', 'aguacero')
_NEGACIONES_LLUVIA = ('sin lluvia', 'no llovera', 'no va a llover',
                      'sin precipitaciones', 'no se espera lluvia',
                      'probabilidad de lluvia 0', '0% de lluvia',
                      '0 % de lluvia')
_TIPOS_EVENTO = ('examen', 'prueba', 'tarea', 'entrega', 'proyecto')


def _numero(valor):
    """Float finito o None. Los bool no son mediciones."""
    if isinstance(valor, bool) or valor is None:
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


def _normalizar(texto):
    """Minúsculas sin acentos, para comparar palabras clave."""
    texto = str(texto or '').lower()
    for origen, destino in (('á', 'a'), ('é', 'e'), ('í', 'i'),
                            ('ó', 'o'), ('ú', 'u'), ('ñ', 'n')):
        texto = texto.replace(origen, destino)
    return ' '.join(texto.split())


def _hora(valor):
    """time desde 'HH:MM', time o datetime. ValueError si no parsea."""
    if isinstance(valor, datetime):
        return valor.time()
    if isinstance(valor, time):
        return valor
    texto = str(valor or '').strip()
    coincidencia = re.fullmatch(r'(\d{1,2}):(\d{2})(?::(\d{2}))?', texto)
    if not coincidencia:
        raise ValueError(f'Hora no válida: {valor!r} (usa HH:MM).')
    hora, minuto, segundo = coincidencia.groups()
    return time(int(hora), int(minuto), int(segundo or 0))


def en_horario_silencio(ahora, inicio=SILENCIO_INICIO_DEFECTO,
                        fin=SILENCIO_FIN_DEFECTO):
    """¿`ahora` cae en la ventana de silencio [inicio, fin)?

    Soporta cruce de medianoche (22:30–07:30: silencio a las 23:00
    y a las 03:00, no a las 12:00). `ahora` acepta datetime, time
    o 'HH:MM'. Si `inicio` o `fin` es None no hay ventana (False);
    si inicio == fin tampoco (ventana vacía, no 24 h de silencio).
    Hora mal escrita: ValueError, para que el error se vea al
    configurar y no en silencio a las 3 a.m.
    """
    if inicio is None or fin is None:
        return False
    momento = _hora(ahora)
    desde = _hora(inicio)
    hasta = _hora(fin)
    if desde == hasta:
        return False
    if desde < hasta:
        return desde <= momento < hasta
    return momento >= desde or momento < hasta


def _instante(ahora):
    if ahora is None:
        return datetime.now()
    if isinstance(ahora, datetime):
        return ahora
    numero = _numero(ahora)
    if numero is not None:
        return datetime.fromtimestamp(numero)
    raise TypeError('ahora debe ser datetime, timestamp o None.')


def _fecha_evento(valor):
    """date desde date/datetime/ISO ('2026-12-18' o con hora) o None."""
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor or '').strip()
    if not texto:
        return None
    try:
        return datetime.fromisoformat(texto).date()
    except ValueError:
        pass
    try:
        return date.fromisoformat(texto[:10])
    except ValueError:
        return None


class MotorProactivo:
    """Decide qué avisos proactivos tocan ahora, sin repetir.

    `ruta_estado` es el JSON propio donde se guarda cuándo se
    avisó por última vez de cada tipo (anti-spam entre arranques);
    None = solo memoria de esta sesión. Un estado corrupto o
    ilegible se ignora (se empieza de cero) en vez de tumbar el
    motor: lo peor que pasa es un aviso repetido, no un crash.
    """

    def __init__(self, ruta_estado=None,
                 cooldown_segundos=COOLDOWN_DEFECTO,
                 disco_min_gb=DISCO_MIN_GB_DEFECTO,
                 cpu_umbral=CPU_UMBRAL_DEFECTO,
                 ram_umbral=RAM_UMBRAL_DEFECTO,
                 muestras_minimas=MUESTRAS_MINIMAS_DEFECTO):
        self.ruta_estado = Path(ruta_estado) if ruta_estado else None
        self.cooldown_segundos = max(0.0, float(cooldown_segundos))
        self.disco_min_gb = float(disco_min_gb)
        self.cpu_umbral = float(cpu_umbral)
        self.ram_umbral = float(ram_umbral)
        self.muestras_minimas = max(1, int(muestras_minimas))
        self.error_estado = None
        self._lock = threading.Lock()
        self._ultimos = self._cargar_estado()

    # ---------------------------------------------------------- estado
    def _cargar_estado(self):
        if not self.ruta_estado:
            return {}
        try:
            datos = json.loads(
                self.ruta_estado.read_text(encoding='utf-8'))
            ultimos = datos.get('ultimos', {}) if isinstance(
                datos, dict) else {}
            cargados = {}
            for tipo, marca in ultimos.items():
                try:
                    cargados[str(tipo)] = datetime.fromisoformat(
                        str(marca))
                except ValueError:
                    continue
            return cargados
        except (OSError, ValueError):
            return {}

    def _guardar_estado(self):
        if not self.ruta_estado:
            return
        try:
            self.ruta_estado.parent.mkdir(parents=True, exist_ok=True)
            temporal = self.ruta_estado.with_name(
                self.ruta_estado.name + '.tmp')
            temporal.write_text(json.dumps(
                {'ultimos': {tipo: marca.isoformat(timespec='seconds')
                             for tipo, marca in self._ultimos.items()}},
                ensure_ascii=False, indent=1), encoding='utf-8')
            temporal.replace(self.ruta_estado)
            self.error_estado = None
        except OSError as error:
            # El aviso ya salió; que no se pueda persistir no lo
            # convierte en error para Mateo, pero queda anotado.
            self.error_estado = str(error)

    # ---------------------------------------------------------- reglas
    def _sostenido(self, contexto):
        """True solo con evidencia: flag explícito o muestras
        seguidas (las últimas N) por encima del umbral."""
        if contexto.get('sostenido') is True:
            return True
        series = []
        for clave, umbral in (('muestras_cpu', self.cpu_umbral),
                              ('muestras_ram', self.ram_umbral)):
            valores = contexto.get(clave)
            if isinstance(valores, (list, tuple)):
                series.append(([_numero(v) for v in valores], umbral))
        muestras = contexto.get('muestras')
        if isinstance(muestras, (list, tuple)):
            for clave, umbral in (('cpu_pct', self.cpu_umbral),
                                  ('ram_pct', self.ram_umbral)):
                series.append((
                    [_numero(m.get(clave)) if isinstance(m, dict)
                     else None for m in muestras], umbral))
        for valores, umbral in series:
            ultimas = valores[-self.muestras_minimas:]
            if (len(ultimas) == self.muestras_minimas
                    and all(v is not None and v >= umbral
                            for v in ultimas)):
                return True
        return False

    def _candidatos(self, contexto, ahora):
        candidatos = []

        def aviso(tipo, mensaje, severidad=SEVERIDAD_AVISO):
            candidatos.append({'tipo': tipo, 'mensaje': mensaje,
                               'severidad': severidad,
                               'solo_sugerencia': True})

        # PC saturada sostenida: pico suelto no avisa.
        cpu = _numero(contexto.get('cpu_pct'))
        ram = _numero(contexto.get('ram_pct'))
        saturadas = []
        if cpu is not None and cpu >= self.cpu_umbral:
            saturadas.append(f'CPU al {cpu:.0f}%')
        if ram is not None and ram >= self.ram_umbral:
            saturadas.append(f'RAM al {ram:.0f}%')
        if saturadas and self._sostenido(contexto):
            aviso('pc_saturada',
                  'La PC lleva un rato saturada: '
                  + ' y '.join(saturadas)
                  + '. ¿Quieres que revisemos qué la está cargando?')

        # Disco bajo (umbral configurable por contexto o motor).
        disco = _numero(contexto.get('disco_libre_gb'))
        minimo = _numero(contexto.get('disco_min_gb'))
        minimo = self.disco_min_gb if minimo is None else minimo
        if disco is not None and disco < minimo:
            aviso('disco_bajo',
                  f'Quedan {disco:.1f} GB libres en el disco. '
                  '¿Quieres que veamos qué se puede liberar?',
                  SEVERIDAD_CRITICA if disco < 2 else SEVERIDAD_AVISO)

        # Examen/tarea de mañana, solo si el evento lo dice.
        manana = ahora.date() + timedelta(days=1)
        eventos = contexto.get('eventos_proximos')
        if isinstance(eventos, (list, tuple)):
            for evento in eventos:
                if not isinstance(evento, dict):
                    continue
                if _fecha_evento(evento.get('fecha')) != manana:
                    continue
                titulo = ' '.join(
                    str(evento.get('titulo') or '').split())[:120]
                tipo_evento = _normalizar(evento.get('tipo'))
                texto = _normalizar(f'{tipo_evento} {titulo}')
                clase = next((p for p in _TIPOS_EVENTO if p in texto),
                             None)
                if clase is None:
                    continue
                nombre = titulo or clase
                if clase in ('examen', 'prueba'):
                    aviso('examen_manana',
                          f'Mañana tienes examen: {nombre}. '
                          '¿Quieres que repasemos un rato hoy?')
                else:
                    aviso('tarea_manana',
                          f'Mañana vence: {nombre}. '
                          '¿Quieres que la dejemos lista hoy?')

        # Recordatorios ya vencidos.
        vencidos = contexto.get('recordatorios_vencidos')
        if isinstance(vencidos, (list, tuple)) and vencidos:
            titulos = []
            for item in vencidos:
                if isinstance(item, dict):
                    texto = item.get('titulo') or item.get('texto') or ''
                else:
                    texto = item
                texto = ' '.join(str(texto or '').split())[:120]
                if texto:
                    titulos.append(texto)
            if titulos:
                detalle = titulos[0]
                if len(titulos) > 1:
                    detalle += f' (y {len(titulos) - 1} más)'
                aviso('recordatorio_vencido',
                      f'Tienes un recordatorio vencido: {detalle}. '
                      '¿Lo revisamos?')

        # Lluvia mañana solo si el pronóstico real lo dice.
        clima = contexto.get('clima_manana')
        if isinstance(clima, str) and clima.strip():
            texto = _normalizar(clima)
            if (any(p in texto for p in _PALABRAS_LLUVIA)
                    and not any(n in texto
                                for n in _NEGACIONES_LLUVIA)):
                aviso('lluvia_manana',
                      'Mañana pinta lluvia según el pronóstico: '
                      f'«{clima.strip()[:160]}». '
                      '¿Te recuerdo llevar paraguas?',
                      SEVERIDAD_INFO)

        # Sugerencia de rutina aprendida: se pasa tal cual, sigue
        # siendo pregunta; aquí nunca se ejecuta la acción.
        rutina = contexto.get('sugerencia_rutina')
        mensaje_rutina = None
        if isinstance(rutina, str) and rutina.strip():
            mensaje_rutina = rutina.strip()[:240]
        elif isinstance(rutina, dict):
            if str(rutina.get('mensaje') or '').strip():
                mensaje_rutina = str(rutina['mensaje']).strip()[:240]
            elif str(rutina.get('accion') or '').strip():
                mensaje_rutina = (
                    'A esta hora sueles '
                    + str(rutina['accion']).strip()[:160]
                    + '. ¿Lo hago?')
        if mensaje_rutina:
            aviso('rutina', mensaje_rutina, SEVERIDAD_INFO)

        return candidatos

    # ---------------------------------------------------------- evaluar
    def evaluar(self, contexto, ahora=None):
        """Avisos nuevos ``[{tipo, mensaje, severidad,
        solo_sugerencia}]`` para este contexto.

        Apagado (``activo`` no es True), en silencio o sin datos
        => []. La ventana de silencio mal configurada también da
        [] (fail-closed: mejor callar que despertar a Mateo por un
        typo). Cooldown por tipo contra el estado guardado: repetir
        la evaluación no duplica avisos, tampoco tras reiniciar si
        hay ``ruta_estado``.
        """
        if not isinstance(contexto, dict):
            return []
        if contexto.get('activo') is not True:
            return []
        momento = _instante(ahora)
        inicio = contexto.get('silencio_inicio',
                              SILENCIO_INICIO_DEFECTO)
        fin = contexto.get('silencio_fin', SILENCIO_FIN_DEFECTO)
        try:
            if en_horario_silencio(momento, inicio, fin):
                return []
        except ValueError:
            return []

        candidatos = self._candidatos(contexto, momento)
        with self._lock:
            previos = dict(self._ultimos)
            nuevos = []
            for candidato in candidatos:
                ultimo = previos.get(candidato['tipo'])
                if ultimo is not None:
                    diferencia = (momento - ultimo).total_seconds()
                    # Reloj hacia atrás también cuenta como dentro
                    # del cooldown: ante la duda, no repetir.
                    if diferencia < self.cooldown_segundos:
                        continue
                nuevos.append(candidato)
            if nuevos:
                for candidato in nuevos:
                    self._ultimos[candidato['tipo']] = momento
                self._guardar_estado()
        nuevos.sort(key=lambda a: -_NIVEL.get(a['severidad'], 0))
        return nuevos


def mensaje_proactivo(avisos):
    """Texto breve para hablar: '' si no hay nada que decir."""
    mensajes = [str(a.get('mensaje') or '').strip()
                for a in (avisos or []) if isinstance(a, dict)]
    mensajes = [m for m in mensajes if m]
    if not mensajes:
        return ''
    if len(mensajes) == 1:
        return mensajes[0]
    visibles = mensajes[:3]
    texto = f'Tengo {len(mensajes)} avisos: ' + ' '.join(visibles)
    if len(mensajes) > 3:
        texto += f' Y {len(mensajes) - 3} más cuando quieras.'
    return texto
