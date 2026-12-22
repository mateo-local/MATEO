"""Hallazgo 7 (1.6.8, BAJA) — Orden de validación del atajo global.

`WindowsHotkeyBackend.register` registraba primero en Windows
(`RegisterHotKey`) y normalizaba después: una combinación que
`parse_combination()` acepta pero `normalize_combination()` rechaza
(fuera de la lista de opciones, p. ej. 'ctrl+alt+z') quedaba registrada
en el sistema sin que el backend lo supiera (`_registered` en False,
`unregister()` era un no-op y no había forma de liberarla) y el
siguiente registro válido fallaba con 1409 culpando a otra aplicación.
Ahora la validación completa ocurre ANTES de `RegisterHotKey`: si
falla, no se registra nada y el estado interno queda intacto.
"""
import pytest

from core.hotkey import (
    DEFAULT_HOTKEY,
    HOTKEY_ID,
    HotkeyError,
    HotkeyManager,
    WindowsHotkeyBackend,
    normalize_combination,
    parse_combination,
)


class _User32Falso:
    """Imita lo justo de user32: registrar y liberar."""

    def __init__(self):
        self.registrados = []
        self.liberados = []

    def RegisterHotKey(self, hwnd, hotkey_id, modificadores, tecla):
        self.registrados.append((hwnd, hotkey_id, modificadores, tecla))
        return 1

    def UnregisterHotKey(self, hwnd, hotkey_id):
        self.liberados.append((hwnd, hotkey_id))
        return 1


def test_parse_acepta_pero_normalize_rechaza_ctrl_alt_z():
    # El caso que dispara el hallazgo: parse la acepta (letra con
    # modificador), normalize la rechaza (fuera de las opciones).
    parse_combination('ctrl+alt+z')
    with pytest.raises(HotkeyError, match='no está entre las opciones'):
        normalize_combination('ctrl+alt+z')


def test_backend_no_registra_si_normalize_rechaza():
    user32 = _User32Falso()
    backend = WindowsHotkeyBackend(user32=user32)
    with pytest.raises(HotkeyError, match='no está entre las opciones'):
        backend.register('ctrl+alt+z')
    # No se llamó a RegisterHotKey ni una vez: nada quedó registrado en
    # Windows y el estado interno está intacto.
    assert user32.registrados == []
    assert backend.registered is False
    assert backend.combination is None


def test_backend_no_registra_si_normalize_rechaza_con_espacios_y_mayusculas():
    # La forma con espacios y mayúsculas también parsea bien y también
    # se rechaza en normalize: la validación es sobre la forma canónica.
    user32 = _User32Falso()
    backend = WindowsHotkeyBackend(user32=user32)
    with pytest.raises(HotkeyError, match='no está entre las opciones'):
        backend.register(' Ctrl + Alt + Z ')
    assert user32.registrados == []
    assert backend.registered is False


def test_backend_registro_valido_despues_de_un_rechazo():
    # Tras un intento rechazado no queda ningún registro huérfano: el
    # siguiente registro válido es el ÚNICO que llega a Windows (antes
    # el rechazado ya había registrado y este fallaría con 1409).
    user32 = _User32Falso()
    backend = WindowsHotkeyBackend(user32=user32)
    with pytest.raises(HotkeyError):
        backend.register('ctrl+alt+z')
    assert backend.register('ctrl+alt+m') == 'ctrl+alt+m'
    assert len(user32.registrados) == 1
    assert user32.registrados[0][1] == HOTKEY_ID
    assert backend.registered is True
    assert backend.combination == 'ctrl+alt+m'


def test_manager_reconfigure_invalido_conserva_el_anterior():
    user32 = _User32Falso()
    manager = HotkeyManager(backend=WindowsHotkeyBackend(user32=user32),
                            platform='win32')
    assert manager.start('ctrl+alt+m', enabled=True) is True
    assert manager.reconfigure('ctrl+alt+z', enabled=True) is False
    assert 'no está entre las opciones' in manager.error
    # El atajo anterior sigue vigente: ni se registró nada nuevo ni se
    # perdió la combinación que funcionaba.
    assert manager.combination == 'ctrl+alt+m'
    assert manager.enabled is True
    assert len(user32.registrados) == 1
    assert len(user32.liberados) == 0


def test_manager_start_invalido_sin_registro_previo():
    user32 = _User32Falso()
    manager = HotkeyManager(backend=WindowsHotkeyBackend(user32=user32),
                            platform='win32')
    assert manager.start('ctrl+alt+z', enabled=True) is False
    assert 'no está entre las opciones' in manager.error
    assert manager.combination == DEFAULT_HOTKEY
    assert manager.enabled is False
    assert user32.registrados == []
