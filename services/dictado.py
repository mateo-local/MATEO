"""Dictado inteligente en cualquier app (1.7.30) — local y opt-in.

Flujo: atajo global configurable o «MATEO, activa el dictado» →
grabación con el micrófono → Whisper local (el de siempre) →
corrección/puntuación por reglas (+ modelo local SOLO si ya está
cargado, con tope de tiempo y sin bloquear: si tarda o falla, valen
las reglas) → pegar donde esté el cursor con Ctrl+V, restaurando el
portapapeles anterior SIEMPRE, también si el pegado falla.

Nada sale de la PC y nada se guarda: el texto dictado no va al chat
ni a la memoria. Apagado por defecto; el indicador visible lo pinta
la píldora/HUD desde el snapshot (`dictado`).
"""
from __future__ import annotations

import os
import re

from services.jarvis import normalizar

# Opciones de atajo del dictado (mismo formato que core/hotkey).
DICTADO_HOTKEY_OPTIONS = [
    {'value': 'ctrl+alt+d', 'label': 'Ctrl + Alt + D'},
    {'value': 'ctrl+alt+v', 'label': 'Ctrl + Alt + V'},
    {'value': 'ctrl+shift+d', 'label': 'Ctrl + Mayús + D'},
    {'value': 'alt+shift+d', 'label': 'Alt + Mayús + D'},
    {'value': 'ctrl+alt+espacio', 'label': 'Ctrl + Alt + Espacio'},
]
DICTADO_HOTKEY_DEFECTO = 'ctrl+alt+d'


def normalizar_atajo_dictado(valor):
    valor = str(valor or '').strip().lower()
    if valor in {o['value'] for o in DICTADO_HOTKEY_OPTIONS}:
        return valor
    return DICTADO_HOTKEY_DEFECTO


def detectar_orden_dictado(texto):
    """'activar' | 'desactivar' | None, forma cerrada."""
    norm = normalizar(texto)
    if norm in ('activa el dictado', 'activar dictado',
                'empieza el dictado', 'dictado',
                'quiero dictar', 'activa dictado'):
        return 'activar'
    if norm in ('desactiva el dictado', 'desactivar dictado',
                'apaga el dictado', 'para el dictado'):
        return 'desactivar'
    return None


# Puntuación dictada en español. Se aplica sobre el texto con
# acentos, insensible a mayúsculas, solo como palabra/frase suelta.
_PUNTUACION = [
    (r'\bnuevo párrafo\b', '\n\n'),
    (r'\bnueva línea\b', '\n'),
    (r'\bsigno de interrogación\b', '?'),
    (r'\bsigno de exclamación\b', '!'),
    (r'\bpunto y coma\b', ';'),
    (r'\bdos puntos\b', ':'),
    (r'\bpunto final\b', '.'),
    (r'\bpunto\b', '.'),
    (r'\bcoma\b', ','),
    (r'\babre paréntesis\b', '('),
    (r'\bcierra paréntesis\b', ')'),
    (r'\bcomillas\b', '"'),
]


def corregir_dictado(texto):
    """Corrección por reglas: puntuación dictada, espacios,
    mayúscula tras punto y al principio, cierre con punto si la
    frase quedó abierta. Determinista y testeable."""
    limpio = ' '.join(str(texto or '').split()).strip()
    if not limpio:
        return ''
    for patron, reemplazo in _PUNTUACION:
        limpio = re.sub(patron, reemplazo, limpio,
                        flags=re.IGNORECASE)
    # Espacios antes de signos y tras abrir paréntesis/comillas.
    limpio = re.sub(r'\s+([,.;:!?])', r'\1', limpio)
    limpio = re.sub(r'([¿¡(])\s+', r'\1', limpio)
    limpio = re.sub(r'([,.;:!?])(?=[^\s\d])', r'\1 ', limpio)
    limpio = re.sub(r'[ \t]+\n', '\n', limpio)
    limpio = re.sub(r'\n[ \t]+', '\n', limpio)
    # Mayúscula al principio y tras . ! ? o salto de párrafo.
    limpio = re.sub(
        r'(^|[.!?]\s+|\n\s*)([a-záéíóúñ])',
        lambda m: m.group(1) + m.group(2).upper(), limpio)
    if limpio and limpio[-1] not in '.!?…"\')':
        limpio += '.'
    return limpio.strip()


def corregir_con_modelo(texto, corrector=None, timeout_s=4.0):
    """Reglas primero; si hay corrector (modelo YA cargado) y
    responde a tiempo con algo sensato, se usa. Nunca bloquea más
    de `timeout_s` ni pierde el texto si el modelo falla."""
    base = corregir_dictado(texto)
    if not base or corrector is None:
        return base
    import threading
    resultado = {}

    def _trabajo():
        try:
            resultado['texto'] = corrector(base)
        except Exception:
            resultado['texto'] = None

    hilo = threading.Thread(target=_trabajo, daemon=True)
    hilo.start()
    hilo.join(timeout_s)
    candidato = resultado.get('texto')
    if isinstance(candidato, str) and candidato.strip() \
            and len(candidato) <= len(base) * 2 + 40:
        return candidato.strip()
    return base


class PortapapelesWindows:
    """Portapapeles de texto vía ctypes (CF_UNICODETEXT)."""

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    def __init__(self, user32=None, kernel32=None):
        if user32 is not None:
            self._u, self._k = user32, kernel32
        else:
            import ctypes
            self._u = ctypes.windll.user32
            self._k = ctypes.windll.kernel32

    def leer(self):
        import ctypes
        if not self._u.OpenClipboard(None):
            return None
        try:
            handle = self._u.GetClipboardData(self.CF_UNICODETEXT)
            if not handle:
                return ''
            puntero = self._k.GlobalLock(handle)
            if not puntero:
                return ''
            try:
                return ctypes.wstring_at(puntero)
            finally:
                self._k.GlobalUnlock(handle)
        finally:
            self._u.CloseClipboard()

    def escribir(self, texto):
        import ctypes
        datos = (str(texto) + '\0').encode('utf-16-le')
        if not self._u.OpenClipboard(None):
            raise OSError('No se pudo abrir el portapapeles.')
        try:
            self._u.EmptyClipboard()
            handle = self._k.GlobalAlloc(self.GMEM_MOVEABLE, len(datos))
            if not handle:
                raise OSError('Sin memoria para el portapapeles.')
            puntero = self._k.GlobalLock(handle)
            ctypes.memmove(puntero, datos, len(datos))
            self._k.GlobalUnlock(handle)
            if not self._u.SetClipboardData(
                    self.CF_UNICODETEXT, handle):
                self._k.GlobalFree(handle)
                raise OSError('Windows rechazó el portapapeles.')
        finally:
            self._u.CloseClipboard()


def _pegar_ctrl_v(user32=None):
    if user32 is None:
        import ctypes
        user32 = ctypes.windll.user32
    VK_CONTROL, VK_V, KEYUP = 0x11, 0x56, 0x0002
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_V, 0, 0, 0)
    user32.keybd_event(VK_V, 0, KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYUP, 0)


def pegar_restaurando(texto, portapapeles=None, pegar=None,
                      espera=None):
    """Pega `texto` donde esté el cursor y restaura el portapapeles
    anterior SIEMPRE (éxito o fallo). Devuelve {ok, motivo}.

    Si no se pudo leer el portapapeles anterior (p. ej. contenía una
    imagen), se pega igual y se restaura dejándolo vacío solo si la
    lectura devolvió '' ; si devolvió None (no se pudo abrir) no se
    toca nada y se devuelve ok=False sin pegar: mejor no dictar que
    destruir lo que Mateo tuviera copiado sin poder devolverlo.
    """
    if portapapeles is None:
        if os.name != 'nt':
            return {'ok': False,
                    'motivo': 'El dictado en cualquier app solo '
                              'funciona en Windows.'}
        portapapeles = PortapapelesWindows()
    if pegar is None:
        pegar = _pegar_ctrl_v
    anterior = portapapeles.leer()
    if anterior is None:
        return {'ok': False,
                'motivo': 'No pude leer tu portapapeles para '
                          'restaurarlo después; no pegué nada.'}
    try:
        portapapeles.escribir(texto)
        pegar()
        if espera is not None:
            espera()
        else:
            import time
            time.sleep(0.15)
        return {'ok': True, 'motivo': 'Dictado pegado.'}
    except Exception as exc:
        return {'ok': False,
                'motivo': f'No se pudo pegar el dictado '
                          f'({type(exc).__name__}).'}
    finally:
        # Restauración garantizada, también si escribir/pegar falló.
        try:
            portapapeles.escribir(anterior)
        except Exception:
            pass
