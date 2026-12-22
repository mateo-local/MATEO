"""Atajo global de teclado (capacidad 1.6.0).

Todo con mocks y sin ventana real: el registro de Windows se simula con un
``user32`` falso, y la visibilidad con una ventana falsa que tiene la misma
interfaz que ``QMainWindow``. Lo que NO se prueba aquí — porque exige
Windows real — es que el sistema entregue ``WM_HOTKEY`` al filtro nativo
de Qt; eso queda pendiente de verificar en el PC de Mateo (ver el reporte).
"""
import sys
from types import SimpleNamespace

import pytest

import core.config as config
from core.hotkey import (
    DEFAULT_HOTKEY,
    ERROR_HOTKEY_ALREADY_REGISTERED,
    HOTKEY_ID,
    HOTKEY_OPTIONS,
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    WINDOWS_MANUAL_CHECKLIST,
    WM_HOTKEY,
    HotkeyError,
    HotkeyManager,
    UnavailableHotkeyBackend,
    WindowsHotkeyBackend,
    normalize_combination,
    parse_combination,
    platform_support,
    toggle_visibility,
)

# La integración con `Backend` exige Qt. En un entorno sin las librerías de
# sistema de Qt (p. ej. esta VM sin libEGL) esos tests se saltan con motivo
# en vez de romper la recogida de toda la suite; la lógica pura de arriba
# corre siempre, con o sin Qt.
try:
    import ui.webstudio as webstudio
    from ui.webstudio import Backend
    _QT_DISPONIBLE = True
except ImportError:
    webstudio = None
    Backend = None
    _QT_DISPONIBLE = False

solo_qt = pytest.mark.skipif(not _QT_DISPONIBLE,
                             reason='Qt no se puede importar en este entorno '
                                    '(falta libEGL del sistema)')


# ------------------------------------------------------------- parseo
def test_parse_combination_por_defecto():
    modificadores, tecla = parse_combination('ctrl+alt+m')
    assert modificadores == MOD_CONTROL | MOD_ALT
    assert tecla == ord('M')


def test_parse_combination_tolera_espacios_y_mayusculas():
    assert parse_combination(' Ctrl + Alt + M ') == parse_combination('ctrl+alt+m')
    assert normalize_combination('CTRL+ALT+M') == 'ctrl+alt+m'


def test_parse_combination_espacio_y_funcion():
    _, tecla = parse_combination('ctrl+alt+espacio')
    assert tecla == 0x20
    _, tecla_f = parse_combination('ctrl+f5')
    assert tecla_f == 0x74


def test_parse_combination_rechaza_sin_modificador():
    with pytest.raises(HotkeyError, match='modificador'):
        parse_combination('m')


def test_parse_combination_rechaza_sin_tecla():
    with pytest.raises(HotkeyError, match='tecla'):
        parse_combination('ctrl+alt')


def test_parse_combination_rechaza_dos_teclas_y_tecla_invalida():
    with pytest.raises(HotkeyError, match='más de una tecla'):
        parse_combination('ctrl+m+n')
    with pytest.raises(HotkeyError, match='no es una tecla válida'):
        parse_combination('ctrl+alt+inicio')


def test_normalize_rechaza_fuera_de_opciones():
    # Es una combinación válida en general, pero Ajustes no la ofrece: un
    # settings.json editado a mano no debe colar atajos raros.
    with pytest.raises(HotkeyError, match='no está entre las opciones'):
        normalize_combination('ctrl+alt+z')


def test_opciones_incluyen_el_defecto_y_todas_parsean():
    valores = [op['value'] for op in HOTKEY_OPTIONS]
    assert DEFAULT_HOTKEY in valores
    assert len(valores) == len(set(valores))
    for valor in valores:
        assert normalize_combination(valor) == valor


# ------------------------------------------------------------- plataforma
def test_platform_support_linux_no_disponible():
    disponible, motivo = platform_support('linux')
    assert disponible is False
    assert 'Windows' in motivo


def test_platform_support_windows_disponible():
    assert platform_support('win32')[0] is True


# ------------------------------------------------------------- backend Windows (mock)
class _User32Falso:
    """Imita lo justo de user32: registrar, liberar y el último error."""

    def __init__(self, registrar_ok=True, ultimo_error=0, liberar_ok=True):
        self.registrar_ok = registrar_ok
        self.ultimo_error = ultimo_error
        self.liberar_ok = liberar_ok
        self.registrados = []
        self.liberados = []
        self.error_calls = 0

    def RegisterHotKey(self, hwnd, hotkey_id, modificadores, tecla):
        self.registrados.append((hwnd, hotkey_id, modificadores, tecla))
        return 1 if self.registrar_ok else 0

    def UnregisterHotKey(self, hwnd, hotkey_id):
        self.liberados.append((hwnd, hotkey_id))
        return 1 if self.liberar_ok else 0

    def GetLastError(self):
        self.error_calls += 1
        return self.ultimo_error


class _Kernel32Falso:
    """Imita lo justo de kernel32: solo el último error."""

    def __init__(self, ultimo_error=0):
        self.ultimo_error = ultimo_error
        self.error_calls = 0

    def GetLastError(self):
        self.error_calls += 1
        return self.ultimo_error


def test_backend_windows_registra_con_los_flags_correctos():
    user32 = _User32Falso()
    backend = WindowsHotkeyBackend(user32=user32)
    assert backend.register('ctrl+alt+m') == 'ctrl+alt+m'
    assert backend.registered is True
    hwnd, hotkey_id, modificadores, tecla = user32.registrados[-1]
    assert hwnd is None
    assert hotkey_id == HOTKEY_ID
    assert modificadores == MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
    assert tecla == ord('M')
    backend.unregister()
    assert backend.registered is False
    assert user32.liberados == [(None, HOTKEY_ID)]


def test_backend_windows_conflicto_explica_que_otra_app_lo_usa():
    user32 = _User32Falso(registrar_ok=False,
                          ultimo_error=ERROR_HOTKEY_ALREADY_REGISTERED)
    backend = WindowsHotkeyBackend(user32=user32)
    with pytest.raises(HotkeyError, match='otra aplicación'):
        backend.register('ctrl+alt+m')
    assert backend.registered is False


def test_backend_windows_otro_error_da_el_codigo():
    user32 = _User32Falso(registrar_ok=False, ultimo_error=5)
    backend = WindowsHotkeyBackend(user32=user32)
    with pytest.raises(HotkeyError, match='error de Windows 5'):
        backend.register('ctrl+alt+m')


def test_backend_windows_error_viene_de_kernel32_no_de_user32():
    # V-07: GetLastError vive en kernel32; user32 no la exporta, así que
    # antes el código siempre salía 0 y el conflicto (1409) nunca se
    # detectaba. El backend debe preguntar a kernel32, no a user32.
    user32 = _User32Falso(registrar_ok=False, ultimo_error=999)
    kernel32 = _Kernel32Falso(ultimo_error=ERROR_HOTKEY_ALREADY_REGISTERED)
    backend = WindowsHotkeyBackend(user32=user32, kernel32=kernel32)
    with pytest.raises(HotkeyError, match='otra aplicación'):
        backend.register('ctrl+alt+m')
    assert kernel32.error_calls == 1
    assert user32.error_calls == 0


def test_backend_windows_sin_kernel32_cae_a_user32():
    # Compatibilidad con los dobles viejos (y con el constructor de un solo
    # argumento): sin kernel32 inyectado, se usa el GetLastError de user32.
    user32 = _User32Falso(registrar_ok=False,
                          ultimo_error=ERROR_HOTKEY_ALREADY_REGISTERED)
    backend = WindowsHotkeyBackend(user32=user32)
    with pytest.raises(HotkeyError, match='otra aplicación'):
        backend.register('ctrl+alt+m')
    assert user32.error_calls == 1


def test_backend_windows_re_registrar_libera_antes_el_anterior():
    user32 = _User32Falso()
    backend = WindowsHotkeyBackend(user32=user32)
    backend.register('ctrl+alt+m')
    backend.register('ctrl+alt+n')
    assert len(user32.liberados) == 1
    assert backend.combination == 'ctrl+alt+n'


def test_backend_windows_unregister_fallido_conserva_estado_y_error():
    # A-13 (1.6.7): UnregisterHotKey() devuelve 0 y antes se ignoraba: el
    # atajo se marcaba como liberado aunque Windows lo hubiera rechazado.
    # 1419 es ERROR_HOTKEY_NOT_REGISTERED.
    user32 = _User32Falso(liberar_ok=False, ultimo_error=1419)
    backend = WindowsHotkeyBackend(user32=user32)
    backend.register('ctrl+alt+m')
    backend.unregister()
    assert backend.registered is True  # en Windows sigue registrado
    assert backend.combination == 'ctrl+alt+m'
    assert '1419' in backend.unregister_error
    assert 'cerrar la app' in backend.unregister_error
    # Reintentarlo tras arreglarse sí libera y limpia el error.
    user32.liberar_ok = True
    backend.unregister()
    assert backend.registered is False
    assert backend.combination is None
    assert backend.unregister_error == ''


def test_backend_windows_unregister_sin_registrar_no_llama_a_windows():
    # Sin atajo registrado, unregister() es un no-op: no llama a
    # UnregisterHotKey ni deja error.
    user32 = _User32Falso(liberar_ok=False, ultimo_error=1419)
    backend = WindowsHotkeyBackend(user32=user32)
    backend.unregister()
    assert user32.liberados == []
    assert backend.unregister_error == ''


def test_backend_windows_re_registrar_con_liberacion_fallida_avisa():
    # Si no se puede liberar el anterior, registrar otro no debe culpar
    # a otra aplicación: el 1409 que saldría es por nuestro propio atajo.
    user32 = _User32Falso(liberar_ok=False, ultimo_error=1419)
    backend = WindowsHotkeyBackend(user32=user32)
    backend.register('ctrl+alt+m')
    with pytest.raises(HotkeyError, match='No se pudo liberar'):
        backend.register('ctrl+alt+n')
    assert backend.registered is True
    assert backend.combination == 'ctrl+alt+m'


def test_backend_no_disponible_no_registra_nunca():
    backend = UnavailableHotkeyBackend('sin atajo aquí')
    assert backend.available is False
    with pytest.raises(HotkeyError, match='sin atajo aquí'):
        backend.register('ctrl+alt+m')
    backend.unregister()  # no rompe


# ------------------------------------------------------------- manager
def _manager_windows(**kwargs):
    user32 = _User32Falso()
    manager = HotkeyManager(backend=WindowsHotkeyBackend(user32=user32),
                            platform='win32', **kwargs)
    return manager, user32


def test_manager_windows_registra_al_arrancar():
    manager, user32 = _manager_windows()
    assert manager.start('ctrl+alt+m', enabled=True) is True
    assert manager.enabled is True
    assert manager.error == ''
    assert len(user32.registrados) == 1


def test_manager_desactivado_no_registra():
    manager, user32 = _manager_windows()
    assert manager.start('ctrl+alt+m', enabled=False) is False
    assert user32.registrados == []
    assert manager.enabled is False


def test_manager_linux_no_rompe_y_explica():
    manager = HotkeyManager(backend=UnavailableHotkeyBackend(),
                            platform='linux')
    assert manager.available is False
    assert manager.start('ctrl+alt+m', enabled=True) is False
    assert 'Windows' in manager.error
    estado = manager.status()
    assert estado['available'] is False
    assert estado['combination'] == 'ctrl+alt+m'
    assert estado['options']  # Ajustes enseña las opciones aunque no apliquen
    manager.stop()  # idempotente, no lanza


def test_manager_reconfigure_cambia_la_combinacion_en_caliente():
    manager, user32 = _manager_windows()
    manager.start('ctrl+alt+m', enabled=True)
    assert manager.reconfigure('ctrl+alt+n', enabled=True) is True
    assert manager.combination == 'ctrl+alt+n'
    assert len(user32.registrados) == 2
    assert len(user32.liberados) == 1


def test_manager_reconfigure_a_desactivado_libera():
    manager, user32 = _manager_windows()
    manager.start('ctrl+alt+m', enabled=True)
    manager.reconfigure('ctrl+alt+m', enabled=False)
    assert manager.enabled is False
    assert len(user32.liberados) == 1


def test_manager_conflicto_queda_en_error_sin_romper():
    user32 = _User32Falso(registrar_ok=False,
                          ultimo_error=ERROR_HOTKEY_ALREADY_REGISTERED)
    manager = HotkeyManager(backend=WindowsHotkeyBackend(user32=user32),
                            platform='win32')
    assert manager.start('ctrl+alt+m', enabled=True) is False
    assert 'otra aplicación' in manager.error
    assert manager.status()['error'] == manager.error


def test_manager_handle_hotkey_llama_al_callback_y_traga_errores():
    llamadas = []
    manager, _ = _manager_windows(on_toggle=lambda: llamadas.append(1))
    manager.handle_hotkey()
    assert llamadas == [1]
    # Un callback que falla no puede tumbar el bucle de mensajes.
    manager._on_toggle = lambda: 1 / 0
    manager.handle_hotkey()


def test_manager_sin_callback_no_hace_nada():
    manager, _ = _manager_windows()
    manager.handle_hotkey()


def test_manager_stop_es_idempotente_y_libera():
    manager, user32 = _manager_windows()
    manager.stop()
    manager.start('ctrl+alt+m', enabled=True)
    manager.stop()
    manager.stop()
    assert manager.enabled is False
    assert len(user32.liberados) == 1


def test_manager_stop_con_liberacion_fallida_guarda_el_error():
    # A-13 (1.6.7): el cierre no se rompe, pero el error queda visible
    # en status() en vez de darse por liberado en silencio.
    user32 = _User32Falso(liberar_ok=False, ultimo_error=1419)
    manager = HotkeyManager(backend=WindowsHotkeyBackend(user32=user32),
                            platform='win32')
    manager.start('ctrl+alt+m', enabled=True)
    manager.stop()
    assert manager.enabled is False
    assert '1419' in manager.error
    assert '1419' in manager.status()['error']
    # El backend sigue marcado como registrado: el siguiente stop()
    # reintenta liberarlo.
    user32.liberar_ok = True
    manager.stop()
    assert manager.error == ''
    assert len(user32.liberados) == 2


def test_manager_desactivar_con_liberacion_fallida_guarda_el_error():
    # Igual al cerrar: desactivar en Ajustes con una liberación fallida
    # deja el error en vez de limpiarlo.
    user32 = _User32Falso(liberar_ok=False, ultimo_error=1419)
    manager = HotkeyManager(backend=WindowsHotkeyBackend(user32=user32),
                            platform='win32')
    manager.start('ctrl+alt+m', enabled=True)
    assert manager.start('ctrl+alt+m', enabled=False) is False
    assert '1419' in manager.error


def test_manager_install_native_filter_sin_backend_no_hace_nada():
    manager = HotkeyManager(backend=UnavailableHotkeyBackend(),
                            platform='linux')
    assert manager.install_native_filter(object()) is None


# ------------------------------------------------------------- V-08: prueba pendiente en Windows
def test_windows_manual_checklist_cubre_la_prueba_pendiente():
    # V-08 no es un bug: es la verificación que los mocks no pueden hacer
    # (que Qt entregue WM_HOTKEY en Windows real). La lista tiene que
    # seguir en el código con los seis puntos, para que no se dé por
    # verificada sin pasar por ellos.
    texto = ' '.join(WINDOWS_MANUAL_CHECKLIST).lower()
    assert len(WINDOWS_MANUAL_CHECKLIST) == 6
    for punto in ('mostrar', 'ocultar', 'minimizada', 'cambiar la combinación',
                  'conflicto', 'cerrar'):
        assert punto in texto, punto


# ------------------------------------------------------------- alternar visibilidad
class _VentanaFalsa:
    def __init__(self, visible=True, minimizada=False):
        self._visible = visible
        self._minimizada = minimizada
        self.acciones = []

    def isVisible(self):
        return self._visible

    def isMinimized(self):
        return self._minimizada

    def hide(self):
        self.acciones.append('hide')
        self._visible = False

    def show(self):
        self.acciones.append('show')
        self._visible = True
        self._minimizada = False

    def showNormal(self):
        self.acciones.append('showNormal')
        self._visible = True
        self._minimizada = False

    def raise_(self):
        self.acciones.append('raise')

    def activateWindow(self):
        self.acciones.append('activate')


def test_toggle_oculta_si_esta_visible():
    ventana = _VentanaFalsa(visible=True)
    assert toggle_visibility(ventana) == 'oculta'
    assert ventana.acciones == ['hide']


def test_toggle_muestra_y_trae_al_frente_si_esta_oculta():
    ventana = _VentanaFalsa(visible=False)
    assert toggle_visibility(ventana) == 'visible'
    assert ventana.acciones == ['show', 'raise', 'activate']


def test_toggle_restaura_si_esta_minimizada():
    ventana = _VentanaFalsa(visible=True, minimizada=True)
    assert toggle_visibility(ventana) == 'visible'
    assert ventana.acciones[0] == 'showNormal'


# ------------------------------------------------------------- ajustes (config)
def test_config_sanitize_guarda_el_atajo_valido():
    resultado = config._sanitize({'hotkey': 'ctrl+alt+n', 'hotkey_enabled': False})
    assert resultado['hotkey'] == 'ctrl+alt+n'
    assert resultado['hotkey_enabled'] is False


def test_config_sanitize_atajo_invalido_vuelve_al_defecto():
    assert config._sanitize({'hotkey': 'm'})['hotkey'] == DEFAULT_HOTKEY
    assert config._sanitize({'hotkey': 'ctrl+alt+z'})['hotkey'] == DEFAULT_HOTKEY
    assert config._sanitize({'hotkey': 42})['hotkey'] == DEFAULT_HOTKEY


def test_config_default_cubre_el_atajo():
    assert config.DEFAULT['hotkey'] == DEFAULT_HOTKEY
    assert config.DEFAULT['hotkey_enabled'] is True


# ------------------------------------------------------------- integración Backend
def _backend_falso(**attrs):
    backend = Backend.__new__(Backend)
    backend.window = SimpleNamespace()
    backend.cfg = {'hotkey': 'ctrl+alt+m', 'hotkey_enabled': True}
    backend.hotkey_manager = None
    backend.emit_state = lambda: None
    backend.notice = SimpleNamespace(emit=lambda *a: None)
    backend.failed = SimpleNamespace(emit=lambda *a: None)
    for clave, valor in attrs.items():
        setattr(backend, clave, valor)
    return backend


@solo_qt
def test_set_setting_hotkey_valido_guarda_y_reconfigura(tmp_path, monkeypatch):
    manager, user32 = _manager_windows()
    manager.start('ctrl+alt+m', enabled=True)
    backend = _backend_falso(hotkey_manager=manager)
    monkeypatch.setattr(config, 'SETTINGS', tmp_path / 'settings.json')
    monkeypatch.setattr(webstudio, 'save_settings', config.save_settings)
    backend.setSetting('hotkey', 'ctrl+alt+n')
    assert backend.cfg['hotkey'] == 'ctrl+alt+n'
    assert manager.combination == 'ctrl+alt+n'
    assert len(user32.registrados) == 2


@solo_qt
def test_set_setting_hotkey_invalido_no_guarda_y_avisa():
    errores = []
    manager, user32 = _manager_windows()
    manager.start('ctrl+alt+m', enabled=True)
    backend = _backend_falso(hotkey_manager=manager)
    backend.failed = SimpleNamespace(emit=errores.append)
    backend.setSetting('hotkey', 'm')
    assert backend.cfg['hotkey'] == 'ctrl+alt+m'
    assert errores, 'el atajo inválido debe avisar, no fallar en silencio'
    assert len(user32.registrados) == 1  # no se re-registró nada


@solo_qt
def test_set_setting_hotkey_enabled_apaga_y_enciende():
    manager, user32 = _manager_windows()
    manager.start('ctrl+alt+m', enabled=True)
    backend = _backend_falso(hotkey_manager=manager)
    backend.setSetting('hotkey_enabled', 'false')
    assert backend.cfg['hotkey_enabled'] is False
    assert manager.enabled is False
    backend.setSetting('hotkey_enabled', 'true')
    assert manager.enabled is True


@solo_qt
def test_set_setting_hotkey_sin_manager_no_rompe():
    backend = _backend_falso(hotkey_manager=None)
    backend.setSetting('hotkey', 'ctrl+alt+n')
    assert backend.cfg['hotkey'] == 'ctrl+alt+n'


@solo_qt
def test_hotkey_state_sin_manager_refleja_la_plataforma():
    backend = _backend_falso(hotkey_manager=None)
    estado = backend._hotkey_state()
    assert estado['combination'] == 'ctrl+alt+m'
    assert estado['available'] == (sys.platform == 'win32')
    assert estado['options']


@solo_qt
def test_on_hotkey_alterna_la_ventana():
    ventana = _VentanaFalsa(visible=True)
    backend = _backend_falso()
    backend.window = ventana
    backend._on_hotkey()
    assert ventana.acciones == ['hide']
    backend._on_hotkey()
    assert ventana.acciones[0] == 'hide' and 'show' in ventana.acciones


@solo_qt
def test_close_libera_el_atajo(monkeypatch):
    # Backend.close toca motor, base de datos y diagnóstico: todo con dobles.
    manager, user32 = _manager_windows()
    manager.start('ctrl+alt+m', enabled=True)
    backend = _backend_falso(hotkey_manager=manager)
    backend._cerrado = False
    backend.stop_event = SimpleNamespace(set=lambda: None)
    backend.ai = SimpleNamespace(shutdown=lambda: None)
    backend.knowledge = SimpleNamespace(close=lambda: None)
    backend.db = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr('core.diagnostics.record_clean_shutdown', lambda: None)
    backend.close()
    assert manager.enabled is False
    assert len(user32.liberados) == 1
    backend.close()  # idempotente: la segunda vez no libera de nuevo
    assert len(user32.liberados) == 1
