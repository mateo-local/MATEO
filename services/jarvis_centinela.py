"""Centinela de Jarvis — avisos de la PC solo con datos reales
(1.7.29).

Jarvis ya sabe decir cómo está la PC cuando se le pregunta
(`jarvis_rutinas.estado_pc`, `jarvis_telemetria`). El centinela es lo
contrario: vigila en silencio y avisa solo cuando algo pasa de un
umbral de verdad —CPU o RAM sostenidas arriba, disco casi lleno, un
proceso comiéndose la CPU, temperatura alta SI se puede medir—.

Reglas de la casa, las mismas de siempre:

· Lo que no se mide, no se avisa. `evaluar()` solo mira las claves
  presentes y numéricas en `mediciones`; una clave ausente, None o
  no numérica es «no sé» y produce cero alertas de ese tipo. Nunca
  se rellena con un 0 ni con un valor de adorno.
· Temperatura solo si `mediciones` trae `temp_c` numérica. En
  Windows, psutil normalmente ni expone sensores de temperatura
  (harían falta drivers de terceros, y no se meten drivers raros):
  `mediciones_reales()` devuelve `temp_c=None` y el motivo honesto
  en `temp_motivo`, no una temperatura inventada.
· Sin spam: la misma alerta no se repite dentro del cooldown
  (600 s por defecto) salvo que empeore de severidad. Y CPU/RAM
  tienen que superar el umbral en varias evaluaciones seguidas
  (3 por defecto): un pico de un segundo al abrir un juego no es
  un aviso, es la vida.

La lógica de `evaluar()` es pura y testeable: recibe el dict de
mediciones y el instante, y devuelve la lista de alertas
``{tipo, mensaje, severidad}`` listas para hablar. Quién llama
decide cada cuánto evaluar y qué hacer con las alertas; aquí no se
mata ningún proceso ni se toca nada.
"""
from __future__ import annotations

import math
import time
from datetime import datetime

# Centinela para distinguir «no me inyectaron psutil» (importarlo) de
# «me inyectaron None a propósito» (simular que no está), igual que
# en `jarvis_telemetria`.
_SIN_INYECTAR = object()

SEVERIDAD_AVISO = 'aviso'
SEVERIDAD_CRITICA = 'critica'
_NIVEL = {SEVERIDAD_AVISO: 1, SEVERIDAD_CRITICA: 2}

# Claves aceptadas en `mediciones` por magnitud: las de este módulo
# y las camelCase del HUD (`jarvis_telemetria.foto()`), para que el
# coordinador pueda pasar la foto de telemetría tal cual.
_CLAVES = {
    'cpu': ('cpu_pct', 'cpu', 'cpuPct'),
    'ram': ('ram_pct', 'ram', 'ramPct'),
    'disco': ('disco_libre_gb', 'discoLibreGb', 'disco_libre'),
    'proceso': ('proceso_pct', 'procesoPct'),
    'temp': ('temp_c', 'temperatura_c', 'tempC'),
}
_CLAVES_NOMBRE_PROCESO = ('proceso_nombre', 'procesoNombre',
                          'nombre_proceso')


def _numero(valor):
    """Float finito o None. Los bool no son mediciones (True no es
    un 1 % de CPU) y NaN/infinito tampoco."""
    if isinstance(valor, bool) or valor is None:
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


def _medicion(mediciones, magnitud):
    for clave in _CLAVES[magnitud]:
        if clave in mediciones:
            return _numero(mediciones[clave])
    return None


def _instante(ahora):
    """Segundos comparables desde un datetime, un número o None."""
    if ahora is None:
        return time.time()
    if isinstance(ahora, datetime):
        return ahora.timestamp()
    numero = _numero(ahora)
    return numero if numero is not None else time.time()


class Centinela:
    """Vigilante con umbrales y anti-spam. Una instancia por sesión:
    guarda la racha de CPU/RAM y cuándo avisó de cada cosa.

    Umbrales: `cpu_pct`/`ram_pct`/`proceso_pct` en % (avisa por
    encima), `disco_libre_gb` en GB libres (avisa por debajo) y
    `temp_c` en °C (avisa por encima, solo si hay medición).
    `cooldown_s` es el silencio mínimo entre avisos del mismo tipo
    y `sostenido` las evaluaciones seguidas que CPU/RAM deben pasar
    del umbral antes de avisar.
    """

    def __init__(self, cpu_pct=90.0, ram_pct=90.0, disco_libre_gb=10.0,
                 proceso_pct=80.0, temp_c=85.0, cooldown_s=600.0,
                 sostenido=3, **alias):
        # Alias tolerados para quien integre: cooldown=…,
        # evaluaciones_sostenidas=….
        if 'cooldown' in alias:
            cooldown_s = alias.pop('cooldown')
        if 'evaluaciones_sostenidas' in alias:
            sostenido = alias.pop('evaluaciones_sostenidas')
        if alias:
            raise TypeError('Argumentos no conocidos: '
                            + ', '.join(sorted(alias)))
        self.cpu_pct = float(cpu_pct)
        self.ram_pct = float(ram_pct)
        self.disco_libre_gb = float(disco_libre_gb)
        self.proceso_pct = float(proceso_pct)
        self.temp_c = float(temp_c)
        self.cooldown_s = max(0.0, float(cooldown_s))
        self.sostenido = max(1, int(sostenido))
        self._racha = {'cpu': 0, 'ram': 0}
        self._ultimo_aviso = {}  # tipo -> (instante, nivel severidad)

    # ---------------------------------------------------------- evaluar
    def evaluar(self, mediciones, ahora=None):
        """Alertas nuevas para estas mediciones:
        ``[{'tipo', 'mensaje', 'severidad'}, ...]``.

        Sin mediciones (None, vacío, claves a None) devuelve []: el
        centinela no inventa. `ahora` acepta datetime o segundos;
        por defecto, el reloj real.
        """
        if not isinstance(mediciones, dict) or not mediciones:
            # Sin datos la racha se rompe: «sostenido» exige
            # evaluaciones seguidas CON medición por encima.
            self._racha = {'cpu': 0, 'ram': 0}
            return []
        instante = _instante(ahora)
        alertas = []
        for magnitud, tipo, umbral, etiqueta in (
                ('cpu', 'cpu', self.cpu_pct, 'La CPU'),
                ('ram', 'ram', self.ram_pct, 'La RAM')):
            valor = _medicion(mediciones, magnitud)
            if valor is None or valor <= umbral:
                self._racha[magnitud] = 0
                continue
            self._racha[magnitud] += 1
            if self._racha[magnitud] < self.sostenido:
                continue
            severidad = (SEVERIDAD_CRITICA
                         if valor >= min(100.0, umbral + 7.0)
                         else SEVERIDAD_AVISO)
            mensaje = (f'{etiqueta} lleva un rato al '
                       f'{valor:.0f} %, por encima del '
                       f'{umbral:.0f} % que marcaste.')
            self._quizas_avisar(alertas, tipo, mensaje, severidad,
                                instante)

        disco = _medicion(mediciones, 'disco')
        if disco is not None and disco < self.disco_libre_gb:
            severidad = (SEVERIDAD_CRITICA
                         if disco <= max(1.0, self.disco_libre_gb / 2)
                         else SEVERIDAD_AVISO)
            mensaje = (f'Quedan {disco:.1f} GB libres en el disco, '
                       f'por debajo de los '
                       f'{self.disco_libre_gb:.0f} GB que marcaste.')
            self._quizas_avisar(alertas, 'disco', mensaje, severidad,
                                instante)

        proceso = _medicion(mediciones, 'proceso')
        if proceso is not None and proceso > self.proceso_pct:
            nombre = None
            for clave in _CLAVES_NOMBRE_PROCESO:
                valor_nombre = mediciones.get(clave)
                if isinstance(valor_nombre, str) \
                        and valor_nombre.strip():
                    nombre = valor_nombre.strip()
                    break
            severidad = (SEVERIDAD_CRITICA
                         if proceso >= min(100.0,
                                           self.proceso_pct + 15.0)
                         else SEVERIDAD_AVISO)
            quien = f'«{nombre}»' if nombre else 'Un proceso'
            mensaje = (f'{quien} está usando el {proceso:.0f} % de '
                       f'la CPU, por encima del '
                       f'{self.proceso_pct:.0f} % que marcaste.')
            self._quizas_avisar(alertas, 'proceso', mensaje,
                                severidad, instante)

        # Temperatura: solo con medición numérica presente. Sin
        # `temp_c` no hay alerta de temperatura, ni «parece que
        # calienta»: no se sabe y se dice que no se sabe en otro
        # sitio (`mediciones_reales()['temp_motivo']`).
        temp = _medicion(mediciones, 'temp')
        if temp is not None and temp > self.temp_c:
            severidad = (SEVERIDAD_CRITICA
                         if temp >= self.temp_c + 10.0
                         else SEVERIDAD_AVISO)
            mensaje = (f'La temperatura está a {temp:.0f} °C, por '
                       f'encima de los {self.temp_c:.0f} °C que '
                       'marcaste.')
            self._quizas_avisar(alertas, 'temperatura', mensaje,
                                severidad, instante)
        return alertas

    def _quizas_avisar(self, alertas, tipo, mensaje, severidad,
                       instante):
        """Anti-spam: dentro del cooldown solo pasa si la severidad
        empeoró respecto al último aviso de ese tipo. Un aviso
        suprimido NO renueva el cooldown (si no, nunca volvería a
        avisar mientras el problema siga)."""
        nivel = _NIVEL[severidad]
        ultimo = self._ultimo_aviso.get(tipo)
        if ultimo is not None:
            cuando, nivel_previo = ultimo
            if instante - cuando < self.cooldown_s \
                    and nivel <= nivel_previo:
                return
        self._ultimo_aviso[tipo] = (instante, nivel)
        alertas.append({'tipo': tipo, 'mensaje': mensaje,
                        'severidad': severidad})

    def reiniciar(self):
        """Olvida rachas y cooldowns (al apagar/encender el
        centinela o cambiar umbrales)."""
        self._racha = {'cpu': 0, 'ram': 0}
        self._ultimo_aviso.clear()


def mediciones_reales(modulo_psutil=_SIN_INYECTAR, ruta_disco=None):
    """Mediciones de verdad para `Centinela.evaluar`, con psutil si
    está. Lo que no se pueda medir va a None:

    ``{cpu_pct, ram_pct, disco_libre_gb, proceso_pct,
    proceso_nombre, temp_c, temp_motivo}``

    La temperatura solo sale de `psutil.sensors_temperatures()` si
    la plataforma lo expone y devuelve sensores; en Windows
    normalmente no existe esa función y `temp_c` es None con el
    motivo en `temp_motivo`. Sin drivers raros y sin inventar.

    `modulo_psutil` es inyectable para tests (None simula que
    psutil no está instalado).
    """
    if modulo_psutil is _SIN_INYECTAR:
        try:
            import psutil as _psutil
            modulo_psutil = _psutil
        except Exception:
            modulo_psutil = None
    datos = {'cpu_pct': None, 'ram_pct': None, 'disco_libre_gb': None,
             'proceso_pct': None, 'proceso_nombre': None,
             'temp_c': None, 'temp_motivo': None}
    if modulo_psutil is None:
        datos['temp_motivo'] = (
            'Sin psutil no se puede medir la temperatura (ni el '
            'resto); el centinela no avisa de lo que no mide.')
        datos['motivo'] = 'psutil no está disponible.'
        return datos
    psutil = modulo_psutil
    try:
        # interval corto: la primera llamada con interval=None
        # devuelve 0.0 sin medir nada (ver jarvis_telemetria).
        try:
            datos['cpu_pct'] = _numero(
                psutil.cpu_percent(interval=0.1))
        except TypeError:
            datos['cpu_pct'] = _numero(psutil.cpu_percent())
    except Exception:
        pass
    try:
        datos['ram_pct'] = _numero(psutil.virtual_memory().percent)
    except Exception:
        pass
    try:
        from pathlib import Path
        ruta = ruta_disco or Path.home().anchor or '/'
        uso = psutil.disk_usage(ruta)
        libre = _numero(getattr(uso, 'free', None))
        datos['disco_libre_gb'] = (round(libre / 1e9, 1)
                                   if libre is not None else None)
    except Exception:
        pass
    datos['proceso_pct'], datos['proceso_nombre'] = \
        _proceso_top(psutil)
    datos['temp_c'], datos['temp_motivo'] = _temperatura(psutil)
    return datos


def _proceso_top(psutil):
    """(pct, nombre) del proceso que más CPU usa según psutil, o
    (None, None) si no se puede listar. Ojo honesto: el
    `cpu_percent` de un proceso recién visto por psutil puede ser
    0.0 hasta que hay una medición anterior con la que comparar,
    así que el valor es orientativo y por eso el umbral por
    defecto es alto."""
    mejor_pct, mejor_nombre = None, None
    try:
        procesos = psutil.process_iter(['name', 'cpu_percent'])
    except TypeError:
        try:
            procesos = psutil.process_iter()
        except Exception:
            return None, None
    except Exception:
        return None, None
    for proceso in procesos or []:
        try:
            info = getattr(proceso, 'info', None)
            if isinstance(info, dict):
                pct = _numero(info.get('cpu_percent'))
                nombre = info.get('name')
            elif isinstance(proceso, dict):
                pct = _numero(proceso.get('cpu_percent'))
                nombre = proceso.get('name')
            else:
                pct = _numero(proceso.cpu_percent(interval=None))
                nombre = proceso.name()
        except Exception:
            continue  # proceso que murió o sin permiso: se salta
        if pct is None:
            continue
        if mejor_pct is None or pct > mejor_pct:
            mejor_pct = pct
            mejor_nombre = (nombre.strip()
                            if isinstance(nombre, str)
                            and nombre.strip() else None)
    if mejor_pct is None:
        return None, None
    return round(mejor_pct, 1), mejor_nombre


def _temperatura(psutil):
    """(temp_c, motivo): la mayor temperatura de sensor que psutil
    exponga, o (None, motivo honesto)."""
    sensores = getattr(psutil, 'sensors_temperatures', None)
    if not callable(sensores):
        return None, (
            'psutil no expone sensores de temperatura en esta '
            'plataforma (en Windows normalmente no hay sin drivers '
            'de terceros, y no se instalan drivers raros): la '
            'temperatura no se mide y no se inventa.')
    try:
        lecturas = sensores()
    except Exception as exc:
        return None, (f'psutil falló al leer la temperatura '
                      f'({type(exc).__name__}); no se inventa.')
    valores = []
    if isinstance(lecturas, dict):
        for entradas in lecturas.values():
            for entrada in entradas or []:
                valor = _numero(getattr(entrada, 'current', None))
                if valor is not None:
                    valores.append(valor)
    if not valores:
        return None, ('psutil no devolvió ningún sensor de '
                      'temperatura en este equipo; no se inventa.')
    return round(max(valores), 1), None
