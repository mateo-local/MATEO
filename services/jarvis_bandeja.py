"""Jarvis siempre despierto: bandeja del sistema y arranque con
Windows (1.7.31).

Backend puro y testeable de la bandeja: aquí NO se crea ningún
icono ni ventana (eso es de la UI); aquí vive la lógica que la UI
consulta para no inventar reglas en JavaScript:

· `comando_arranque()` construye el comando que Windows lanzaría
  al iniciar sesión, con el entrecomillado correcto de Windows
  (rutas con espacios como ``C:\\Program Files\\...`` no se rompen).
· `aplicar_arranque_windows()` / `estado_arranque_windows()`
  escriben, borran y leen la entrada ``MATEO Jarvis`` de
  ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`` con
  `winreg`, SOLO en Windows y solo para el usuario actual (sin
  permisos de administrador). Fuera de Windows devuelven
  ``ok=False`` con el motivo: no se finge un arranque automático
  que no existe. Desactivar borra la entrada, no la deja puesta.
· `debe_ocultar_al_cerrar()` decide si cerrar la ventana oculta a
  la bandeja (Jarvis sigue escuchando) o cierra de verdad. Solo
  oculta si la bandeja Y el siempre-despierto están activos, y
  nunca ante una salida real («Salir» de la bandeja siempre sale:
  un programa que no se puede cerrar es una trampa).
· `tooltip_bandeja()` es el texto al pasar el ratón por el icono:
  dice en claro si el micrófono está activo, pausado o parado.
  Nada de iconos ambiguos: si escucha, lo dice.
· `pausa_total_orden()` reconoce la orden de pausa total
  («pausa Jarvis», «silencio total») de forma estricta: frases
  parecidas como «pausa la música, Jarvis» NO pausan nada.

El registro es inyectable para tests: cualquier objeto con
``leer(nombre) -> str | None``, ``escribir(nombre, valor)`` y
``borrar(nombre) -> bool`` (True si la entrada existía). Con un
registro inyectado se usa tal cual en cualquier sistema; sin él,
en Windows se usa `winreg` de verdad y fuera de Windows no se
toca nada.
"""
from __future__ import annotations

import os
import re
import sys
import unicodedata

NOMBRE_ENTRADA = 'MATEO Jarvis'
CLAVE_RUN = r'Software\Microsoft\Windows\CurrentVersion\Run'
ARGUMENTO_BANDEJA = '--jarvis-bandeja'

_NOMBRES_PERSONALIDAD = {
    'jarvis': 'Jarvis',
    'friday': 'Friday',
    'compa': 'Compa',
}

# Estados que la UI puede pasar; cualquier otro se trata como
# parado (ante la duda, el tooltip NO dice que escucha).
_ESTADOS_ACTIVOS = {'activo', 'escuchando', 'despierto', 'en_marcha'}
_ESTADOS_PAUSADOS = {'pausado', 'pausa', 'silencio', 'silenciado'}


def _es_windows():
    return os.name == 'nt'


# ------------------------------------------------------------- comando
def _entrecomillar_windows(texto):
    """Un argumento entrecomillado según las reglas que Windows
    usa al parsear la línea de comandos (CommandLineToArgvW):
    comillas solo si hacen falta, barras invertidas escapadas
    cuando van antes de una comilla o al final."""
    texto = str(texto)
    if texto and not any(c in texto for c in ' \t"'):
        return texto
    salida = ['"']
    barras = 0
    for caracter in texto:
        if caracter == '\\':
            barras += 1
            continue
        if caracter == '"':
            salida.append('\\' * (barras * 2 + 1))
            salida.append('"')
        else:
            salida.append('\\' * barras)
            salida.append(caracter)
        barras = 0
    salida.append('\\' * (barras * 2))
    salida.append('"')
    return ''.join(salida)


def comando_arranque(executable=None, argumentos=(ARGUMENTO_BANDEJA,)):
    """Comando de arranque automático, seguro para rutas con
    espacios: ``"C:\\...\\MATEO.exe" --jarvis-bandeja``.

    Sin `executable` usa el ejecutable actual (`sys.executable`):
    en el portable es el propio MATEO.exe; en desarrollo, el
    Python del venv, y así se dice —quien integra puede pasar la
    ruta real si difiere—.
    """
    exe = str(executable) if executable else sys.executable
    partes = [_entrecomillar_windows(exe)]
    for argumento in argumentos or ():
        partes.append(_entrecomillar_windows(argumento))
    return ' '.join(partes)


# -------------------------------------------------------------- registro
class _RegistroWindows:
    """Adaptador `winreg` de la interfaz leer/escribir/borrar
    sobre HKCU\\...\\Run. Solo se construye en Windows."""

    def __init__(self):
        import winreg
        self._winreg = winreg

    def _abrir(self, acceso):
        return self._winreg.OpenKey(self._winreg.HKEY_CURRENT_USER,
                                    CLAVE_RUN, 0, acceso)

    def leer(self, nombre):
        try:
            with self._abrir(self._winreg.KEY_READ) as clave:
                valor, _tipo = self._winreg.QueryValueEx(clave, nombre)
        except OSError:
            return None
        return valor if isinstance(valor, str) else None

    def escribir(self, nombre, valor):
        with self._abrir(self._winreg.KEY_SET_VALUE) as clave:
            self._winreg.SetValueEx(clave, nombre, 0,
                                    self._winreg.REG_SZ, valor)

    def borrar(self, nombre):
        try:
            with self._abrir(self._winreg.KEY_SET_VALUE) as clave:
                self._winreg.DeleteValue(clave, nombre)
        except OSError:
            return False
        return True


def _registro_o_motivo(registro):
    """(registro, None) si hay dónde escribir de verdad, o
    (None, motivo) honesto si no: fuera de Windows y sin registro
    inyectado no hay arranque automático que aplicar."""
    if registro is not None:
        return registro, None
    if not _es_windows():
        return None, ('El arranque automático con Windows solo '
                      'existe en Windows; en este sistema no se ha '
                      'aplicado nada.')
    try:
        return _RegistroWindows(), None
    except Exception as exc:  # winreg ausente en un Python raro
        return None, f'No se pudo abrir el registro de Windows: {exc}'


def aplicar_arranque_windows(activo, comando=None, registro=None):
    """Activa o desactiva el arranque de Jarvis con Windows.

    Activar escribe la entrada ``MATEO Jarvis`` en HKCU Run con
    `comando` (por defecto `comando_arranque()`); desactivar la
    BORRA. Devuelve ``{ok, activo, comando, motivo}``; fuera de
    Windows (y sin registro inyectado) ``ok`` es False y no se
    finge que quedó aplicado.
    """
    registro_real, motivo = _registro_o_motivo(registro)
    if registro_real is None:
        return {'ok': False, 'activo': False, 'comando': None,
                'motivo': motivo}
    try:
        if activo:
            comando_final = comando or comando_arranque()
            registro_real.escribir(NOMBRE_ENTRADA, comando_final)
            return {'ok': True, 'activo': True,
                    'comando': comando_final,
                    'motivo': 'Jarvis arrancará con Windows en la '
                              'bandeja del sistema.'}
        existia = registro_real.borrar(NOMBRE_ENTRADA)
        return {'ok': True, 'activo': False, 'comando': None,
                'motivo': ('Arranque automático desactivado: la '
                           'entrada se borró del registro.'
                           if existia else
                           'El arranque automático ya estaba '
                           'desactivado; no había entrada que borrar.')}
    except Exception as exc:
        return {'ok': False, 'activo': False, 'comando': None,
                'motivo': f'No se pudo tocar el registro: {exc}'}


def estado_arranque_windows(registro=None):
    """``{ok, disponible, activo, comando, motivo}`` leyendo la
    entrada real. Fuera de Windows: ``disponible`` False y
    ``activo`` False, sin inventar un estado."""
    registro_real, motivo = _registro_o_motivo(registro)
    if registro_real is None:
        return {'ok': False, 'disponible': False, 'activo': False,
                'comando': None, 'motivo': motivo}
    try:
        comando = registro_real.leer(NOMBRE_ENTRADA)
    except Exception as exc:
        return {'ok': True, 'disponible': True, 'activo': False,
                'comando': None,
                'motivo': f'No se pudo leer el registro: {exc}'}
    if comando:
        return {'ok': True, 'disponible': True, 'activo': True,
                'comando': comando,
                'motivo': 'Jarvis arranca con Windows en la bandeja.'}
    return {'ok': True, 'disponible': True, 'activo': False,
            'comando': None,
            'motivo': 'Jarvis no arranca solo con Windows.'}


# --------------------------------------------------------- cerrar ventana
def _cfg_valor(cfg, clave):
    if isinstance(cfg, dict):
        return cfg.get(clave)
    return getattr(cfg, clave, None)


def debe_ocultar_al_cerrar(cfg, salida_real=False):
    """True si cerrar la ventana debe ocultar a la bandeja en vez
    de salir: solo con `jarvis_bandeja` Y `jarvis_siempre_despierto`
    activos en la configuración, y nunca si `salida_real` (el
    «Salir» de la bandeja, apagar el equipo, etc.: eso cierra)."""
    if salida_real:
        return False
    return bool(_cfg_valor(cfg, 'jarvis_bandeja')) and \
        bool(_cfg_valor(cfg, 'jarvis_siempre_despierto'))


# --------------------------------------------------------------- tooltip
def tooltip_bandeja(estado, personalidad='jarvis'):
    """Texto del icono de bandeja, con el micrófono en claro.

    ``escuchando``/``activo`` → micrófono activo; ``pausado`` →
    micrófono pausado (no escucha nada); cualquier otra cosa →
    parado. Nunca dice que escucha si no consta que escucha.
    """
    nombre = _NOMBRES_PERSONALIDAD.get(
        str(personalidad or 'jarvis').strip().lower(), 'Jarvis')
    estado_norm = str(estado or '').strip().lower()
    if estado_norm in _ESTADOS_ACTIVOS:
        texto = (f'{nombre} — micrófono activo: escuchando '
                 '«Mateo»')
    elif estado_norm in _ESTADOS_PAUSADOS:
        texto = (f'{nombre} — micrófono pausado: no está '
                 'escuchando')
    else:
        texto = f'{nombre} — parado: micrófono apagado'
    # El tooltip de Windows admite 127 caracteres; el nuestro cabe
    # de sobra, pero se recorta por si el nombre cambia algún día.
    return texto[:127]


# ----------------------------------------------------------- pausa total
def _normalizar(texto):
    texto = unicodedata.normalize('NFKD', str(texto or '').lower())
    texto = ''.join(c for c in texto
                    if not unicodedata.combining(c))
    return re.sub(r'[^a-z0-9 ]+', ' ', texto).split()


# Órdenes exactas (tras quitar el «Mateo» inicial y el «por favor»
# final). Estricto a propósito: «pausa la música, Jarvis» o «no
# pausa Jarvis» no son la orden y no pausan nada.
_ORDENES_PAUSA_TOTAL = {
    ('pausa', 'jarvis'),
    ('jarvis', 'pausa'),
    ('pausa', 'total'),
    ('pausa', 'total', 'jarvis'),
    ('jarvis', 'pausa', 'total'),
    ('silencio', 'total'),
    ('silencio', 'total', 'jarvis'),
    ('jarvis', 'silencio', 'total'),
}


def pausa_total_orden(texto):
    """True si `texto` ES la orden de pausa total («pausa Jarvis»,
    «silencio total», con «Mateo» delante o «por favor» detrás si
    se quiere). Todo lo demás, False: pausar el micrófono por un
    falso positivo dejaría a Jarvis sordo sin que Mateo lo pidiera.
    """
    palabras = _normalizar(texto)
    if palabras[:2] == ['oye', 'mateo']:
        palabras = palabras[2:]
    elif palabras[:1] == ['mateo']:
        palabras = palabras[1:]
    if palabras[-2:] == ['por', 'favor']:
        palabras = palabras[:-2]
    return tuple(palabras) in _ORDENES_PAUSA_TOTAL
