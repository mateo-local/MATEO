"""Telemetría real para el HUD de Jarvis — lógica pura y testeable.

El anillo de Jarvis ya pulsa con el nivel real del micrófono; esto es
lo mismo para el resto de la PC: CPU, RAM, disco, red, GPU y batería
medidos de verdad, para que la interfaz los pinte sin inventar nada.
Regla de la casa, igual que en `jarvis_rutinas.estado_pc`: lo que no
se pueda medir va a None. Sin `nvidia-smi`, sin GPU NVIDIA o con el
comando fallando, `gpuPct` y `gpuNombre` son None — nunca un número
de adorno. En un sobremesa sin batería, `bateria` es None.

Fuentes, todas locales y sin dependencias nuevas:

· CPU/RAM/disco/red/batería con psutil (ya es dependencia de la app).
  La red es el delta de contadores entre dos fotos dividido por el
  tiempo transcurrido: la primera foto no tiene delta que medir y
  devuelve None en red, no un 0 falso. Si los contadores retroceden
  (reinicio de la interfaz de red), esa foto también da None.
· GPU con `nvidia-smi` (viene con el driver de NVIDIA; en la PC de
  Mateo, una RTX 5060). Se consulta como mucho cada ~2 s, con timeout
  corto, y se parsea `utilization.gpu` + `name`. Un fallo también se
  cachea ese intervalo: no se lanza un proceso que falla ocho veces
  por segundo.
· Sin psutil, el disco aún se mide con la stdlib (`shutil`) y el
  resto va a None; la GPU sigue intentándose por `nvidia-smi`.

`foto()` cachea ~1 s: la UI puede pedirla en cada frame que solo se
mide una vez por segundo. Las dependencias son inyectables
(`modulo_psutil`, `runner`, `reloj`) para probar sin tocar la máquina:
`runner(argv, timeout)` debe devolver la salida estándar como texto
(o un objeto tipo `CompletedProcess` con `stdout`/`returncode`) y
lanzar una excepción si el comando no existe o falla.

Las claves van en camelCase para que el JSON llegue directo al HUD
sin traducción en la interfaz. Porcentajes enteros 0-100, disco libre
en GB con un decimal y red en kilobits por segundo con un decimal.
"""
from __future__ import annotations

import math
import shutil
import subprocess
import threading
import time
from pathlib import Path
from core import proceso

# Centinela para distinguir «no me inyectaron psutil» (importarlo) de
# «me inyectaron None a propósito» (simular que no está instalado).
_SIN_INYECTAR = object()

_COMANDO_GPU = ('nvidia-smi', '--query-gpu=utilization.gpu,name',
                '--format=csv,noheader,nounits')
_TIMEOUT_GPU = 3.0  # segundos; nvidia-smi sano responde en ms


def _porcentaje(valor):
    """Entero 0-100 o None si el valor no es un número usable."""
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numero):
        return None
    return max(0, min(100, round(numero)))


def parsear_nvidia_smi(salida):
    """(gpuPct, gpuNombre) de la salida CSV de `nvidia-smi`, o
    (None, None) si no se entiende. Con varias GPU se toma la primera
    línea: el HUD enseña una y la de Mateo es la única."""
    for linea in str(salida or '').splitlines():
        linea = linea.strip()
        if not linea:
            continue
        uso, separador, nombre = linea.partition(',')
        if not separador:
            return None, None
        nombre = nombre.strip() or None
        # «[N/A]» y similares: el driver no sabe el uso; no se inventa.
        return _porcentaje(uso.strip()), nombre
    return None, None


def _runner_real(argv, timeout):
    """Ejecuta el comando y devuelve su stdout; lanza si falla."""
    proc = proceso.run(list(argv), capture_output=True, text=True,
                          timeout=timeout)
    if proc.returncode != 0:
        detalle = (proc.stderr or proc.stdout or '').strip()
        raise RuntimeError(detalle or f'{argv[0]} devolvió '
                           f'{proc.returncode}')
    return proc.stdout


class Telemetria:
    """Foto del sistema para el HUD, con caché y dependencias
    inyectables. Una instancia por sesión de Jarvis: guarda los
    contadores de red anteriores y la última foto."""

    def __init__(self, modulo_psutil=_SIN_INYECTAR, runner=None,
                 reloj=None, ruta_disco=None, intervalo_cache=1.0,
                 intervalo_gpu=5.0):
        if modulo_psutil is _SIN_INYECTAR:
            try:
                import psutil as _psutil
                modulo_psutil = _psutil
            except Exception:
                modulo_psutil = None
        self._psutil = modulo_psutil
        self._runner = runner or _runner_real
        self._reloj = reloj or time.monotonic
        self._reloj_inyectado = reloj is not None
        self._ruta_disco = ruta_disco or Path.home().anchor or '/'
        self._intervalo_cache = max(0.0, float(intervalo_cache))
        self._intervalo_gpu = max(0.0, float(intervalo_gpu))
        self._candado = threading.Lock()
        self._foto = None          # (instante, dict) de la última foto
        self._gpu = None           # (instante, (pct, nombre))
        self._red_previa = None    # (instante, bytes_recv, bytes_sent)
        self._refrescando = False
        if self._psutil is not None:
            # Primera llamada de cebado: `cpu_percent(interval=None)`
            # mide desde la llamada anterior y la primera de todas
            # devuelve 0.0 sin medir nada. Cebando aquí, la primera
            # foto ya es una medición real, sin bloquear 0,1 s.
            try:
                self._psutil.cpu_percent(interval=None)
            except Exception:
                pass

    def foto(self):
        """Dict de telemetría listo para JSON (ver cabecera del
        módulo). Dentro del intervalo de caché devuelve la misma
        medición —una copia, para que quien la reciba no pueda
        envenenar la caché mutándola—."""
        # [1.7.35] Nunca bloquear la UI: si ya hay foto, se devuelve
        # al instante y el refresco (nvidia-smi incluido) corre en
        # un hilo. Solo la primera foto mide en línea.
        with self._candado:
            ahora = self._reloj()
            if self._foto is not None:
                if ahora - self._foto[0] >= self._intervalo_cache \
                        and not self._refrescando:
                    if self._reloj_inyectado:
                        # Tests con reloj falso: refresco en línea,
                        # determinista. En producción nunca bloquea.
                        datos = self._medir(ahora)
                        self._foto = (ahora, datos)
                        return dict(datos)
                    self._refrescando = True
                    threading.Thread(target=self._refrescar,
                                     daemon=True).start()
                return dict(self._foto[1])
            datos = self._medir(ahora)
            self._foto = (ahora, datos)
            return dict(datos)

    def _refrescar(self):
        try:
            ahora = self._reloj()
            datos = self._medir(ahora)
            with self._candado:
                self._foto = (ahora, datos)
        except Exception:
            pass
        finally:
            with self._candado:
                self._refrescando = False

    # ---------------------------------------------------------- medición
    def _medir(self, ahora):
        datos = {'cpu': None, 'ram': None, 'discoPct': None,
                 'discoLibreGb': None, 'redDownKbps': None,
                 'redUpKbps': None, 'gpuPct': None, 'gpuNombre': None,
                 'bateria': None}
        psutil = self._psutil
        if psutil is not None:
            try:
                datos['cpu'] = _porcentaje(
                    psutil.cpu_percent(interval=None))
            except Exception:
                pass
            try:
                datos['ram'] = _porcentaje(psutil.virtual_memory().percent)
            except Exception:
                pass
            try:
                self._rellenar_disco(datos, psutil.disk_usage(
                    self._ruta_disco))
            except Exception:
                pass
            datos['redDownKbps'], datos['redUpKbps'] = \
                self._medir_red(ahora)
            try:
                bateria = psutil.sensors_battery()
                if bateria is not None:
                    datos['bateria'] = _porcentaje(bateria.percent)
            except Exception:
                pass
        if datos['discoLibreGb'] is None:
            # Sin psutil (o si su disco falló), la stdlib sí puede.
            try:
                self._rellenar_disco(datos, shutil.disk_usage(
                    self._ruta_disco))
            except Exception:
                pass
        datos['gpuPct'], datos['gpuNombre'] = self._medir_gpu(ahora)
        return datos

    @staticmethod
    def _rellenar_disco(datos, uso):
        datos['discoLibreGb'] = round(uso.free / 1e9, 1)
        porcentaje = getattr(uso, 'percent', None)
        if porcentaje is None and uso.total:
            porcentaje = uso.used / uso.total * 100
        datos['discoPct'] = _porcentaje(porcentaje)

    def _medir_red(self, ahora):
        """(bajada, subida) en Kbps desde la foto anterior, o
        (None, None) en la primera, si los contadores retrocedieron
        o si no pasó tiempo medible."""
        try:
            contadores = self._psutil.net_io_counters()
            recv = float(contadores.bytes_recv)
            sent = float(contadores.bytes_sent)
        except Exception:
            self._red_previa = None
            return None, None
        previa, self._red_previa = self._red_previa, (ahora, recv, sent)
        if previa is None:
            return None, None
        dt = ahora - previa[0]
        if dt <= 0 or recv < previa[1] or sent < previa[2]:
            return None, None
        bajada = (recv - previa[1]) * 8 / dt / 1000
        subida = (sent - previa[2]) * 8 / dt / 1000
        return round(bajada, 1), round(subida, 1)

    def _medir_gpu(self, ahora):
        """(pct, nombre) vía nvidia-smi con su propia caché; cualquier
        fallo (no existe, timeout, salida rara) es (None, None) y
        también se cachea el intervalo para no reintentar en bucle."""
        if self._gpu is not None and \
                ahora - self._gpu[0] < self._intervalo_gpu:
            return self._gpu[1]
        try:
            salida = self._runner(list(_COMANDO_GPU),
                                  timeout=_TIMEOUT_GPU)
            if not isinstance(salida, str):
                if getattr(salida, 'returncode', 0):
                    raise RuntimeError('nvidia-smi devolvió error')
                salida = getattr(salida, 'stdout', '')
            resultado = parsear_nvidia_smi(salida)
        except Exception:
            resultado = (None, None)
        self._gpu = (ahora, resultado)
        return resultado
