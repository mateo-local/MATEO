"""Atajo global de teclado para mostrar u ocultar la ventana de MATEO.

Pulsar el atajo desde cualquier aplicación trae la ventana al frente si está
oculta o minimizada, y la oculta si está visible. Es un atajo *global* de
verdad, a nivel de sistema: un ``QShortcut`` de Qt no sirve, porque solo
funciona con la ventana enfocada.

Implementación por plataforma
-----------------------------
* **Windows** (donde corre la app de verdad): la API nativa
  ``RegisterHotKey`` / ``UnregisterHotKey`` de ``user32.dll`` vía ``ctypes``,
  sin ninguna dependencia nueva que instalar. El mensaje ``WM_HOTKEY`` lo
  recibe el hilo principal y se caza con un ``QAbstractNativeEventFilter``
  de Qt (ver ``HotkeyManager.install_native_filter``). No hace falta ser
  administrador: registrar un hotkey es una operación de usuario normal.
* **Linux / macOS**: no hay backend. La app arranca igual y Ajustes explica
  que el atajo no está disponible en este sistema (``available: False``).
  En Linux un hotkey global necesitaría además permisos de root para leer
  ``/dev/input`` (librerías como ``keyboard``) o un demonio de escritorio
  concreto, así que degradarse sin romperse es la decisión correcta aquí.

Este módulo no importa Qt al cargarse (solo dentro de
``install_native_filter``), así que toda la lógica — parseo, registro,
conflictos, alternar visibilidad — se puede probar con mocks y sin
ventana real. Lo que solo se puede probar con Windows real es que el
sistema entregue ``WM_HOTKEY`` al filtro nativo; eso queda documentado
como pendiente de verificar en el PC de Mateo (ver
``WINDOWS_MANUAL_CHECKLIST`` más abajo).
"""
from __future__ import annotations

import os
import sys

# Mensaje de Windows que llega al registrar un hotkey, y modificadores de
# `RegisterHotKey`. MOD_NOREPEAT evita que mantener la tecla pulsada
# dispare el atajo una y otra vez (mostrar-ocultar-mostrar).
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
# Identificador del hotkey dentro de nuestro proceso. Tiene que ser único
# por hilo; 0x4D41 son las iniciales «MA» de MATEO.
HOTKEY_ID = 0x4D41
# [1.7.30] Segundo atajo global: dictado en cualquier app.
DICTADO_HOTKEY_ID = 0x4D44
# `RegisterHotKey` devuelve 0 y este código cuando otra aplicación ya tiene
# esa combinación registrada.
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

# Combinación por defecto. Ctrl+Alt+M no choca con los atajos habituales de
# Windows ni de Fortnite.
DEFAULT_HOTKEY = 'ctrl+alt+m'

# Prueba pendiente en Windows real (V-08: NO es un bug, es una verificación
# que falta). Los tests de este módulo usan mocks: prueban el parseo, el
# registro y el alternar visibilidad, pero NO pueden probar que Qt entregue
# de verdad el mensaje WM_HOTKEY al filtro nativo instalado por
# ``HotkeyManager.install_native_filter`` — eso solo ocurre con la ventana
# real corriendo en Windows, con el bucle de mensajes de Qt en marcha.
# Para darla por verificada hay que comprobar, en el PC de Mateo y con la
# app abierta, cada punto de esta lista en orden:
WINDOWS_MANUAL_CHECKLIST = (
    'Mostrar la ventana oculta al pulsar el atajo',
    'Ocultar la ventana visible al pulsar el atajo',
    'Restaurar la ventana minimizada al pulsar el atajo',
    'Cambiar la combinación en Ajustes sin reiniciar la app',
    'Conflicto: si otra aplicación ya usa la combinación, Ajustes avisa '
    'y el atajo no se registra',
    'Liberar el atajo al cerrar la app (no queda registrado para la '
    'siguiente sesión)',
)

# Opciones que ofrece Ajustes. Pocas y sensatas: todas llevan Ctrl o Alt
# para no pisar los atajos de una sola tecla de los juegos y editores.
HOTKEY_OPTIONS = [
    {'value': 'ctrl+alt+m', 'label': 'Ctrl + Alt + M'},
    {'value': 'ctrl+alt+n', 'label': 'Ctrl + Alt + N'},
    {'value': 'ctrl+alt+q', 'label': 'Ctrl + Alt + Q'},
    {'value': 'ctrl+shift+m', 'label': 'Ctrl + Mayús + M'},
    {'value': 'alt+shift+m', 'label': 'Alt + Mayús + M'},
    {'value': 'ctrl+alt+espacio', 'label': 'Ctrl + Alt + Espacio'},
]

_MODIFICADORES = {
    'ctrl': MOD_CONTROL, 'control': MOD_CONTROL,
    'alt': MOD_ALT,
    'shift': MOD_SHIFT, 'mayus': MOD_SHIFT, 'mayús': MOD_SHIFT,
    'win': MOD_WIN, 'windows': MOD_WIN, 'super': MOD_WIN, 'meta': MOD_WIN,
}
# Orden canónico al normalizar: siempre Ctrl, Alt, Mayús, Win, tecla.
_ORDEN_MODIFICADORES = ('ctrl', 'alt', 'shift', 'win')
_TECLAS_ESPECIALES = {'espacio': 0x20, 'space': 0x20}


class HotkeyError(Exception):
    """El atajo no es válido, no se pudo registrar o no está disponible."""


def parse_combination(value):
    """Descompone una combinación en ``(modificadores, codigo_tecla)``.

    Acepta ``'ctrl+alt+m'`` (también con espacios y mayúsculas) y devuelve
    la máscara de modificadores de Win32 y el código de tecla virtual.
    Exige al menos un modificador y exactamente una tecla (letra, dígito,
    F1–F12 o Espacio): un atajo global de una sola tecla pisaría el teclado
    de cualquier aplicación.
    """
    if not isinstance(value, str) or not value.strip():
        raise HotkeyError('El atajo está vacío. Elige una combinación de la lista.')
    # (1.6.9, hallazgo 5) La sintaxis se valida ANTES de normalizar: un
    # separador sobrante o repetido ('ctrl++alt+m', '+ctrl+alt+m',
    # 'ctrl+alt+m+', 'ctrl+ +alt+m') y un modificador repetido
    # ('ctrl+ctrl+alt+m', 'ctrl+control+alt+m') se RECHAZAN con un error
    # claro en vez de descartarse en silencio y normalizarse a ctrl+alt+m.
    # Los espacios alrededor de '+' y las mayúsculas/minúsculas siguen
    # siendo válidos: solo se exige que cada segmento entre '+' tenga
    # contenido y que cada modificador aparezca una sola vez.
    partes = [p.strip().lower() for p in value.split('+')]
    if any(not p for p in partes):
        raise HotkeyError(
            f'El atajo «{value}» tiene un «+» sobrante o repetido. Escribe '
            'la combinación con un solo «+» entre cada tecla, por ejemplo '
            '«ctrl+alt+m».')
    modificadores = 0
    vistos_mod = set()
    tecla = None
    for parte in partes:
        if parte in _MODIFICADORES:
            if _MODIFICADORES[parte] in vistos_mod:
                raise HotkeyError(
                    f'El atajo «{value}» repite el modificador «{parte}». '
                    'Escríbelo una sola vez, por ejemplo «ctrl+alt+m».')
            vistos_mod.add(_MODIFICADORES[parte])
            modificadores |= _MODIFICADORES[parte]
        elif tecla is not None:
            raise HotkeyError(
                f'El atajo «{value}» tiene más de una tecla. Usa un solo carácter, '
                'una tecla de función (F1–F12) o Espacio.')
        elif parte in _TECLAS_ESPECIALES:
            tecla = _TECLAS_ESPECIALES[parte]
        elif len(parte) == 1 and (parte.isalpha() or parte.isdigit()):
            tecla = ord(parte.upper())
        elif parte.startswith('f') and parte[1:].isdigit() and 1 <= int(parte[1:]) <= 12:
            tecla = 0x6F + int(parte[1:])
        else:
            raise HotkeyError(
                f'«{parte}» no es una tecla válida para el atajo. Usa una letra, '
                'un número, una tecla de función (F1–F12) o Espacio.')
    if modificadores == 0:
        raise HotkeyError(
            f'El atajo «{value}» no tiene modificador. Añade Ctrl, Alt o Mayús: '
            'un atajo global sin modificador pisaría el teclado de otras apps.')
    if tecla is None:
        raise HotkeyError(
            f'Al atajo «{value}» le falta la tecla. Añade una letra, un número, '
            'una tecla de función o Espacio.')
    return modificadores, tecla


def normalize_combination(value, options=None):
    """Devuelve la forma canónica (``'ctrl+alt+m'``) o lanza ``HotkeyError``.

    Además de validar, rechaza combinaciones fuera de la lista de opciones:
    Ajustes solo ofrece esas, y un ``settings.json`` editado a mano no debe
    poder colar un atajo raro.
    """
    modificadores, tecla = parse_combination(value)
    partes = [nombre for nombre in _ORDEN_MODIFICADORES
              if modificadores & _MODIFICADORES[nombre]]
    if tecla == 0x20:
        partes.append('espacio')
    elif 0x70 <= tecla <= 0x7B:
        partes.append(f'f{tecla - 0x6F}')
    else:
        partes.append(chr(tecla).lower())
    canonica = '+'.join(partes)
    opciones = options if options is not None else HOTKEY_OPTIONS
    if canonica not in {op['value'] for op in opciones}:
        validas = ', '.join(op['label'] for op in opciones)
        raise HotkeyError(
            f'El atajo «{value}» no está entre las opciones disponibles: {validas}.')
    return canonica


def platform_support(platform=None):
    """Dice si el atajo global funciona en esta plataforma.

    Devuelve ``(disponible, motivo)``. En Windows siempre está disponible;
    en el resto, el motivo es el texto que enseña Ajustes.
    """
    plataforma = platform if platform is not None else sys.platform
    if plataforma == 'win32' or os.name == 'nt':
        return True, ''
    return False, ('El atajo global solo funciona en Windows. En este sistema '
                   'MATEO se abre desde su icono o desde ejecutar.bat.')


class WindowsHotkeyBackend:
    """Registra el atajo con ``RegisterHotKey`` de user32 (ctypes).

    ``user32`` se puede inyectar (un mock en los tests): por defecto se
    carga ``ctypes.windll.user32`` solo en Windows. ``hwnd=None`` registra
    el hotkey para la cola de mensajes del hilo que llama — el hilo
    principal de Qt — y es ahí donde ``QAbstractNativeEventFilter`` lo caza.

    El último error de Windows se consulta con ``kernel32.GetLastError()``
    (también inyectable como ``kernel32``), NO con ``user32.GetLastError()``:
    esa función vive en kernel32 y user32 no la exporta, así que antes el
    código de error siempre salía 0 y el aviso de «otra aplicación ya usa
    esta combinación» (1409) nunca podía dispararse. Si solo se inyecta
    ``user32`` (los tests viejos), se cae a su ``GetLastError`` como
    compatibilidad, pero en uso real siempre se usa kernel32.
    """

    def __init__(self, user32=None, kernel32=None, hotkey_id=HOTKEY_ID,
                 options=None):
        self._hotkey_id = hotkey_id
        self._options = options
        if user32 is not None:
            self._user32 = user32
            self._kernel32 = kernel32
        else:
            import ctypes
            self._user32 = ctypes.windll.user32
            self._kernel32 = ctypes.windll.kernel32
        self._registered = False
        self._combination = None
        # A-13 (1.6.7): si Windows rechaza liberar el atajo, el error
        # queda aquí (ver `unregister`). Vacío cuando no hay error.
        self._unregister_error = ''

    def _last_error(self):
        """Código del último error de Windows, consultado inmediatamente
        después del fallo (cualquier otra llamada Win32 lo pisaría)."""
        for dll in (self._kernel32, self._user32):
            getter = getattr(dll, 'GetLastError', None) if dll is not None else None
            if getter is None:
                continue
            try:
                return int(getter())
            except Exception:
                continue
        return 0

    @property
    def available(self):
        return True

    @property
    def registered(self):
        return self._registered

    @property
    def combination(self):
        return self._combination

    @property
    def unregister_error(self):
        """Error del último intento de liberar el atajo ('' si no hay)."""
        return self._unregister_error

    def register(self, combination):
        # (1.6.8, hallazgo 7) La combinación se normaliza y valida
        # COMPLETA —incluida la lista de opciones— ANTES de llamar a
        # RegisterHotKey. Antes se registraba primero y se normalizaba
        # después, así que una combinación que parse_combination() acepta
        # pero normalize_combination() rechaza (p. ej. 'ctrl+alt+z', fuera
        # de las opciones) quedaba registrada en Windows sin que el
        # backend lo supiera: `_registered` quedaba en False, `unregister()`
        # era un no-op y no había forma de liberarla, y el siguiente
        # registro válido fallaba con 1409 culpando a otra aplicación.
        # Si la validación falla aquí, no se registra nada y el estado
        # interno queda intacto.
        canonica = normalize_combination(combination, self._options)
        modificadores, tecla = parse_combination(canonica)
        if self._registered:
            self.unregister()
            if self._registered:
                # A-13 (1.6.7): no se pudo liberar el anterior, así que
                # registrar otro con el mismo identificador fallaría con
                # 1409 y el mensaje culparía a otra aplicación, cuando
                # el atajo que estorba es el nuestro.
                raise HotkeyError(self._unregister_error or
                                  'No se pudo liberar el atajo anterior.')
        ok = self._user32.RegisterHotKey(
            None, self._hotkey_id, modificadores | MOD_NOREPEAT, tecla)
        if not ok:
            # Inmediatamente después del fallo: GetLastError() hay que
            # leerlo antes que cualquier otra llamada al sistema.
            codigo = self._last_error()
            if codigo == ERROR_HOTKEY_ALREADY_REGISTERED:
                raise HotkeyError(
                    f'La combinación {combination} ya la usa otra aplicación. '
                    'Elige otra en Ajustes → Atajo global.')
            raise HotkeyError(
                f'No se pudo registrar el atajo {combination} '
                f'(error de Windows {codigo}). Prueba con otra combinación.')
        self._registered = True
        self._combination = canonica
        self._unregister_error = ''
        return self._combination

    def unregister(self):
        if not self._registered:
            return
        # A-13 (1.6.7): antes el valor de retorno de UnregisterHotKey()
        # se ignoraba y el atajo se marcaba como liberado aunque Windows
        # hubiera rechazado la operación. Ahora se comprueba: si falla,
        # el atajo sigue marcado como registrado (en Windows sigue
        # registrado) y el error queda en `unregister_error` para que
        # Ajustes lo enseñe. El cierre no se rompe: los hotkeys mueren
        # con el hilo/proceso, así que al cerrar la app se libera igual.
        ok = False
        try:
            ok = bool(self._user32.UnregisterHotKey(None, self._hotkey_id))
        except Exception:
            ok = False
        if not ok:
            codigo = self._last_error()
            self._unregister_error = (
                f'No se pudo liberar el atajo {self._combination} '
                f'(error de Windows {codigo}); se liberará al cerrar la app.')
            return
        self._unregister_error = ''
        self._registered = False
        self._combination = None


class UnavailableHotkeyBackend:
    """Backend que no registra nada: Linux, macOS o Windows sin user32."""

    def __init__(self, reason=''):
        self._reason = reason or platform_support()[1]

    @property
    def available(self):
        return False

    @property
    def registered(self):
        return False

    @property
    def combination(self):
        return None

    @property
    def unregister_error(self):
        return ''  # nunca registra nada: no hay nada que liberar

    def register(self, combination):
        raise HotkeyError(self._reason)

    def unregister(self):
        return None


def toggle_visibility(window):
    """Muestra u oculta una ventana, como hace el atajo global.

    Funciona con cualquier objeto que tenga la interfaz de ``QMainWindow``
    (``isVisible``, ``isMinimized``, ``hide``, ``show``, ``showNormal``,
    ``raise_`` y ``activateWindow``), así que se prueba con un doble sin
    abrir ninguna ventana real. Devuelve ``'visible'`` u ``'oculta'``.
    """
    if window.isVisible() and not window.isMinimized():
        window.hide()
        return 'oculta'
    if window.isMinimized():
        window.showNormal()
    else:
        window.show()
    window.raise_()
    window.activateWindow()
    return 'visible'


class HotkeyManager:
    """Dueño del atajo global: registra, reconfigura y libera.

    ``on_toggle`` es lo que se ejecuta al pulsar el atajo (normalmente
    alternar la visibilidad de la ventana principal). El manager no sabe
    nada de Qt salvo en ``install_native_filter``; el registro en sí es
    ctypes puro y se prueba con mocks.
    """

    def __init__(self, on_toggle=None, backend=None, platform=None,
                 hotkey_id=HOTKEY_ID, options=None, default=None):
        self._hotkey_id = hotkey_id
        self._options = options
        self._default = default or DEFAULT_HOTKEY
        self._on_toggle = on_toggle
        self._platform = platform if platform is not None else sys.platform
        if backend is not None:
            self._backend = backend
        elif self._platform == 'win32' or os.name == 'nt':
            try:
                self._backend = WindowsHotkeyBackend(hotkey_id=hotkey_id,
                                                 options=options)
            except Exception as exc:
                self._backend = UnavailableHotkeyBackend(
                    f'No se pudo cargar el registro de atajos de Windows: {exc}')
        else:
            self._backend = UnavailableHotkeyBackend()
        self._enabled = False
        self._combination = self._default
        self._error = ''
        if not self._backend.available:
            self._error = getattr(self._backend, '_reason', '')
        self._native_filter = None

    @property
    def available(self):
        return self._backend.available

    @property
    def enabled(self):
        return self._enabled and self._backend.registered

    @property
    def combination(self):
        return self._combination

    @property
    def error(self):
        return self._error

    def start(self, combination=None, enabled=True):
        if combination is None:
            combination = self._default
        """Registra el atajo. Si no está disponible o está desactivado, no
        lanza nada: deja el error en ``status()`` para que Ajustes lo enseñe.

        (1.6.8, hallazgo 7) La combinación guardada solo cambia cuando el
        registro tiene éxito (o cuando se elige estando desactivado / no
        disponible, que es solo la preferencia guardada): si el registro
        falla, la combinación anterior sigue vigente en vez de quedarse
        la combinación inválida que se pidió.
        """
        self._enabled = bool(enabled)
        self._error = ''
        if not self._enabled:
            self._combination = combination
            self._backend.unregister()
            if getattr(self._backend, 'unregister_error', ''):
                self._error = self._backend.unregister_error
            return False
        if not self._backend.available:
            self._combination = combination
            self._error = getattr(self._backend, '_reason', '')
            return False
        try:
            self._combination = self._backend.register(combination)
        except HotkeyError as exc:
            self._error = str(exc)
            return False
        return True

    def stop(self):
        """Libera el atajo. Es idempotente: se puede llamar al cerrar aunque
        nunca se registrara nada. Si Windows no libera el atajo (A-13),
        el error queda en `error` (y el backend sigue marcado como
        registrado): el cierre sigue su curso — el atajo muere con el
        proceso — pero no se da por liberado algo que no lo está."""
        self._enabled = False
        try:
            self._backend.unregister()
        except Exception:
            pass
        unregister_error = getattr(self._backend, 'unregister_error', '')
        if unregister_error:
            self._error = unregister_error
        elif self._backend.available:
            self._error = ''

    def reconfigure(self, combination, enabled=True):
        """Cambia la combinación (o la activa/desactiva) en caliente, sin
        reiniciar la app. Es lo que llama Ajustes al guardar."""
        return self.start(combination, enabled)

    def handle_hotkey(self):
        """Lo que se ejecuta al pulsar el atajo. Nunca propaga excepciones:
        un fallo aquí no puede tumbar el bucle de mensajes de Windows."""
        if self._on_toggle is None:
            return
        try:
            self._on_toggle()
        except Exception:
            pass

    def status(self):
        """Estado para Ajustes: qué atajo, si está activo y por qué no."""
        return {
            'available': bool(self._backend.available),
            'enabled': bool(self._enabled),
            'registered': bool(self._backend.registered),
            'combination': self._combination,
            'error': self._error,
            'platform': self._platform,
            'reason': '' if self._backend.available else self._error,
            'options': [{'value': op['value'], 'label': op['label']}
                        for op in (self._options or HOTKEY_OPTIONS)],
            'default': self._default,
        }

    def install_native_filter(self, app):
        """Instala el filtro que caza ``WM_HOTKEY`` en el bucle de Qt.

        Devuelve el filtro instalado (hay que guardarlo: si se destruye, el
        atajo deja de llegar) o ``None`` si no hay Qt o no hay backend.
        En Linux no hace nada: no hay nada que cazar.

        Que este filtro reciba de verdad el mensaje en Windows real es la
        prueba pendiente de ``WINDOWS_MANUAL_CHECKLIST``: los tests con
        mocks no la cubren.
        """
        if not self._backend.available or app is None:
            return None
        try:
            from PySide6.QtCore import QAbstractNativeEventFilter
        except Exception:
            return None
        manager = self

        class _NativeHotkeyFilter(QAbstractNativeEventFilter):
            def nativeEventFilter(self, event_type, message):
                try:
                    import ctypes
                    from ctypes import wintypes
                    if event_type != 'windows_generic_MSG':
                        return False, 0
                    msg = ctypes.cast(message, ctypes.POINTER(wintypes.MSG)).contents
                    if msg.message == WM_HOTKEY and msg.wParam == manager._hotkey_id:
                        manager.handle_hotkey()
                        return True, 0
                except Exception:
                    pass
                return False, 0

        self._native_filter = _NativeHotkeyFilter()
        try:
            app.installNativeEventFilter(self._native_filter)
        except Exception:
            self._native_filter = None
            return None
        return self._native_filter
