"""Ventanas y escritorio por voz (1.7.30) — determinista, sin matar
procesos y sin falsos positivos.

Órdenes exactas (tras normalizar, sin acentos ni puntuación):
· «pon Spotify en la mitad izquierda/derecha» (también «mueve…»,
  «coloca…», «a la izquierda/derecha» solo con «mitad»).
· «maximiza/minimiza/restaura esta ventana» (la que tiene el foco).
· «maximiza/minimiza/restaura Spotify» (ventana de un programa
  conocido de la allowlist de `core/control_pc.PROGRAMAS`).
· «minimiza todo» / «minimiza todas las ventanas»: minimiza las
  ventanas visibles excepto MATEO (para poder deshacerlo hablando).
· «escritorio siguiente/anterior»: Win+Ctrl+flecha, el atajo oficial
  de Windows. «Cambia al escritorio 2» NO se finge: Windows no expone
  una API pública para saber en qué escritorio virtual estás, así que
  se explica y se ofrece siguiente/anterior (parcial honesta).

Todo lo demás devuelve None y responde el modelo como siempre: una
frase que mencione «ventana» o «izquierda» en otro contexto no mueve
nada. La ejecución real es ctypes/user32 en Windows; el ejecutor es
inyectable para tests y en Linux se dice que solo funciona en Windows.
"""
from __future__ import annotations

import os
import re

from services.jarvis import normalizar

# Verbos de colocar con mitad: forma cerrada a propósito.
_COLOCAR = re.compile(
    r'^(?:pon|mueve|coloca|manda) (.+?) en la mitad '
    r'(izquierda|derecha)$')
_ACCION_VENTANA = re.compile(
    r'^(maximiza|minimiza|restaura) (?:la ventana de |la |el |)'
    r'(.+)$')
_MINIMIZAR_TODO = frozenset({
    'minimiza todo', 'minimiza todas las ventanas',
    'minimiza todas', 'oculta todo',
})
_ESCRITORIO_RELATIVO = {
    'escritorio siguiente': 'siguiente',
    'cambia al escritorio siguiente': 'siguiente',
    'pasate al escritorio siguiente': 'siguiente',
    'escritorio anterior': 'anterior',
    'cambia al escritorio anterior': 'anterior',
    'pasate al escritorio anterior': 'anterior',
    'vuelve al escritorio anterior': 'anterior',
}
_ESCRITORIO_NUMERO = re.compile(
    r'^(?:cambia|pasate|ve|vete) al escritorio (\d+|uno|dos|tres|'
    r'cuatro|cinco)$')
_ESTA_VENTANA = frozenset({'esta ventana', 'esta', 'la ventana actual',
                           'la ventana activa'})


def detectar_orden_ventana(texto, alias_conocidos=None):
    """Orden de ventana/escritorio o None.

    Devuelve dict con `accion` en: mitad_izquierda, mitad_derecha,
    maximizar, minimizar, restaurar, minimizar_todo,
    escritorio_siguiente, escritorio_anterior, escritorio_numero
    (este último solo para explicar la parcial, nunca se ejecuta a
    ciegas). `programa` es el alias normalizado o '' para «esta
    ventana». Un programa que no esté en la allowlist no casa: así
    «pon la mesa en la mitad izquierda» no es una orden de PC.
    """
    norm = normalizar(texto)
    if not norm:
        return None
    if alias_conocidos is None:
        from core.control_pc import PROGRAMAS
        alias_conocidos = set(PROGRAMAS)
    if norm in _MINIMIZAR_TODO:
        return {'accion': 'minimizar_todo', 'programa': ''}
    if norm in _ESCRITORIO_RELATIVO:
        return {'accion': 'escritorio_' + _ESCRITORIO_RELATIVO[norm],
                'programa': ''}
    m = _ESCRITORIO_NUMERO.match(norm)
    if m:
        return {'accion': 'escritorio_numero', 'programa': '',
                'numero': m.group(1)}
    m = _COLOCAR.match(norm)
    if m and m.group(1).strip() in alias_conocidos:
        lado = 'izquierda' if m.group(2) == 'izquierda' else 'derecha'
        return {'accion': f'mitad_{lado}',
                'programa': m.group(1).strip()}
    m = _ACCION_VENTANA.match(norm)
    if m:
        verbo, objetivo = m.group(1), m.group(2).strip()
        accion = {'maximiza': 'maximizar', 'minimiza': 'minimizar',
                  'restaura': 'restaurar'}[verbo]
        if objetivo in _ESTA_VENTANA:
            return {'accion': accion, 'programa': ''}
        if objetivo in alias_conocidos:
            return {'accion': accion, 'programa': objetivo}
    return None


class EjecutorVentanasWindows:
    """user32 vía ctypes. `user32`/`kernel32` inyectables (tests)."""

    SW_MINIMIZE = 6
    SW_MAXIMIZE = 3
    SW_RESTORE = 9
    SWP_NOZORDER = 0x0004
    SWP_SHOWWINDOW = 0x0040
    SPI_GETWORKAREA = 0x0030
    KEYEVENTF_KEYUP = 0x0002
    VK_LWIN = 0x5B
    VK_CONTROL = 0x11
    VK_LEFT = 0x25
    VK_RIGHT = 0x27

    def __init__(self, user32=None, kernel32=None, exe_de_hwnd=None):
        if user32 is not None:
            self._u = user32
            self._k = kernel32
        else:
            import ctypes
            self._u = ctypes.windll.user32
            self._k = ctypes.windll.kernel32
        self._exe_de_hwnd = exe_de_hwnd

    # ---------------------------------------------------------- buscar
    def _exe(self, hwnd):
        if self._exe_de_hwnd is not None:
            return self._exe_de_hwnd(hwnd)
        import ctypes
        from ctypes import wintypes
        pid = wintypes.DWORD()
        self._u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = self._k.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return ''
        try:
            buffer = ctypes.create_unicode_buffer(1024)
            tamano = wintypes.DWORD(len(buffer))
            if self._k.QueryFullProcessImageNameW(
                    handle, 0, buffer, ctypes.byref(tamano)):
                return os.path.basename(buffer.value)
            return ''
        finally:
            self._k.CloseHandle(handle)

    def ventanas(self):
        """[(hwnd, titulo, exe)] visibles con título. En tests el
        doble puede dar `ventanas` ya hechas vía atributo."""
        import ctypes
        from ctypes import wintypes
        resultado = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _cb(hwnd, _lparam):
            if self._u.IsWindowVisible(hwnd):
                largo = self._u.GetWindowTextLengthW(hwnd)
                if largo:
                    buffer = ctypes.create_unicode_buffer(largo + 1)
                    self._u.GetWindowTextW(hwnd, buffer, largo + 1)
                    resultado.append(
                        (hwnd, buffer.value, self._exe(hwnd)))
            return True

        self._u.EnumWindows(_cb, 0)
        return resultado

    def buscar(self, exe_nombre):
        objetivo = (exe_nombre or '').lower()
        for hwnd, _titulo, exe in self.ventanas():
            if exe.lower() == objetivo:
                return hwnd
        return None

    def area_trabajo(self, hwnd=None):
        """(izq, arr, der, abj) del área útil del monitor de la
        ventana (sin barra de tareas). Con dobles de test se puede
        inyectar `area` como atributo."""
        area = getattr(self, 'area', None)
        if area is not None:
            return area
        import ctypes
        from ctypes import wintypes

        class RECT(ctypes.Structure):
            _fields_ = [('left', wintypes.LONG), ('top', wintypes.LONG),
                        ('right', wintypes.LONG),
                        ('bottom', wintypes.LONG)]

        class MONITORINFO(ctypes.Structure):
            _fields_ = [('cbSize', wintypes.DWORD),
                        ('rcMonitor', RECT), ('rcWork', RECT),
                        ('dwFlags', wintypes.DWORD)]

        MONITOR_DEFAULTTONEAREST = 2
        if hwnd:
            monitor = self._u.MonitorFromWindow(
                hwnd, MONITOR_DEFAULTTONEAREST)
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if monitor and self._u.GetMonitorInfoW(
                    monitor, ctypes.byref(info)):
                r = info.rcWork
                return r.left, r.top, r.right, r.bottom
        rect = RECT()
        self._u.SystemParametersInfoW(
            self.SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
        return rect.left, rect.top, rect.right, rect.bottom

    # -------------------------------------------------------- ejecutar
    def ejecutar(self, orden, exe_nombre='', titulo_programa=''):
        accion = orden['accion']
        if accion == 'escritorio_numero':
            return ('No puedo ir directo al escritorio '
                    f'{orden.get("numero", "")}, Mateo: Windows no '
                    'deja saber en qué escritorio virtual estás con '
                    'una API pública, y no quiero moverme a ciegas. '
                    'Di «escritorio siguiente» o «escritorio '
                    'anterior» y lo cambio con Win+Ctrl+flecha.')
        if accion in ('escritorio_siguiente', 'escritorio_anterior'):
            tecla = (self.VK_RIGHT if accion.endswith('siguiente')
                     else self.VK_LEFT)
            for vk in (self.VK_LWIN, self.VK_CONTROL, tecla):
                self._u.keybd_event(vk, 0, 0, 0)
            for vk in (tecla, self.VK_CONTROL, self.VK_LWIN):
                self._u.keybd_event(vk, 0, self.KEYEVENTF_KEYUP, 0)
            lado = 'siguiente' if accion.endswith('siguiente') \
                else 'anterior'
            return f'Listo, Mateo: escritorio {lado}.'
        if accion == 'minimizar_todo':
            hechas = 0
            for hwnd, _titulo, exe in self.ventanas():
                if exe.lower() in ('mateo.exe',):
                    continue
                self._u.ShowWindow(hwnd, self.SW_MINIMIZE)
                hechas += 1
            if not hechas:
                return ('No había ventanas que minimizar, Mateo '
                        '(MATEO se queda para que puedas pedirme '
                        'que las restaure).')
            return (f'Listo, Mateo: minimicé {hechas} ventana(s). '
                    'MATEO se queda visible.')
        if exe_nombre:
            hwnd = self.buscar(exe_nombre)
            if hwnd is None:
                nombre = titulo_programa or exe_nombre
                return (f'No veo ninguna ventana de {nombre} abierta, '
                        'Mateo; no toqué nada.')
        else:
            hwnd = self._u.GetForegroundWindow()
            if not hwnd:
                return 'No hay ventana activa que tocar, Mateo.'
        nombre = titulo_programa or 'esta ventana'
        if accion == 'maximizar':
            self._u.ShowWindow(hwnd, self.SW_MAXIMIZE)
            return f'Listo, Mateo: {nombre} maximizada.'
        if accion == 'minimizar':
            self._u.ShowWindow(hwnd, self.SW_MINIMIZE)
            return f'Listo, Mateo: {nombre} minimizada.'
        if accion == 'restaurar':
            self._u.ShowWindow(hwnd, self.SW_RESTORE)
            return f'Listo, Mateo: {nombre} restaurada.'
        if accion in ('mitad_izquierda', 'mitad_derecha'):
            self._u.ShowWindow(hwnd, self.SW_RESTORE)
            izq, arr, der, abj = self.area_trabajo(hwnd)
            mitad = (der - izq) // 2
            x = izq if accion == 'mitad_izquierda' else izq + mitad
            ancho = mitad if accion == 'mitad_izquierda' \
                else (der - izq) - mitad
            self._u.SetWindowPos(
                hwnd, 0, x, arr, ancho, abj - arr,
                self.SWP_NOZORDER | self.SWP_SHOWWINDOW)
            lado = 'izquierda' if accion == 'mitad_izquierda' \
                else 'derecha'
            return f'Listo, Mateo: {nombre} en la mitad {lado}.'
        return None


def ejecutar_orden_ventana(orden, ejecutor=None):
    """Ejecuta una orden detectada; fuera de Windows lo dice claro."""
    if ejecutor is None:
        if os.name != 'nt':
            return ('Mover ventanas por voz solo funciona en '
                    'Windows, Mateo.')
        ejecutor = EjecutorVentanasWindows()
    exe_nombre = ''
    titulo = ''
    if orden.get('programa'):
        from core.control_pc import PROGRAMAS
        exe_nombre = PROGRAMAS[orden['programa']][0]
        titulo = orden['programa'].title()
    return ejecutor.ejecutar(orden, exe_nombre=exe_nombre,
                             titulo_programa=titulo)
