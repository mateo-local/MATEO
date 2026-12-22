"""Pruebas de MATEO 1.7.18: Control de PC + sin filtro en igualdad.

El módulo `core/control_pc.py` es lógica pura con ejecutor inyectable: los
tests usan `_FakeWin32` (un Windows simulado que registra lo que se habría
ejecutado) y `_FakeLinux` (que falla claro en lo que solo existe en Windows).
Nada de aquí toca la máquina real ni necesita Qt.

Controles negativos: `test_el_guardia_de_prohibidos_es_el_que_rechaza` vacía
la lista de prohibidos con monkeypatch y comprueba que el intento de
desactivar Defender entonces sí llegaría a ejecutarse (el test de rechazo
falla sin el guardia); `test_developer_sin_el_arreglo_ignoraria_al_sin_filtro`
reproduce el comportamiento viejo (auto-elegir coder general) y comprueba
que devolvería el modelo equivocado.

[1.7.19] Los tests de confirmación están ADAPTADOS al nuevo diseño: la
autorización ya no la da `confirmado=True` del modelo, sino el "sí" real
del usuario en el chat (`procesar_respuesta_usuario`). Cada test empieza
con el almacén de autorizaciones vacío (fixture autouse).
"""
import json

import pytest

import core.storage as storage_module
from core.control_pc import (
    abrir_archivo_o_carpeta,
    abrir_programa,
    accion_sistema,
    ajustar_windows,
    procesar_respuesta_usuario,
)
import core.control_pc as control_pc
from core.tools import Toolbox

HOME = r'C:\Users\usuario'


@pytest.fixture(autouse=True)
def _sin_autorizaciones():
    control_pc._limpiar_autorizaciones()
    # [1.7.33] Entrada real simulada: canal chat propagado.
    with control_pc.con_canal('chat'):
        yield
    control_pc._limpiar_autorizaciones()


class _FakeWin32:
    """Windows simulado: registra cada ejecución en vez de hacerla."""
    is_windows = True

    def __init__(self):
        self.launched = []
        self.opened = []
        self.scripts = []
        self.commands = []
        self.which_map = {
            'chrome.exe': r'C:\Program Files\Google\Chrome\Application\chrome.exe',
            'notepad.exe': r'C:\Windows\notepad.exe',
            'calc.exe': r'C:\Windows\System32\calc.exe',
        }
        self.existing = {
            r'C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe',
            HOME + r'\Documentos\informe.pdf',
            HOME + r'\Escritorio\foto.png',
            r'D:\cosas\nota.txt',
        }

    def which(self, nombre):
        return self.which_map.get(str(nombre).lower())

    def exists(self, ruta):
        return ruta in self.existing

    def launch(self, objetivo, args=None, as_admin=False):
        self.launched.append((str(objetivo), list(args or []), as_admin))
        return f'Abierto: {objetivo}'

    def open_path(self, ruta):
        self.opened.append(str(ruta))
        return f'Abierto: {ruta}'

    def run_powershell(self, script):
        self.scripts.append(script)
        return 'Hecho.'

    def run_command(self, argv):
        self.commands.append(list(argv))
        return 'Hecho.'


class _FakeLinux:
    """Linux: abrir sí existe, pero los ajustes y el sistema son de Windows."""
    is_windows = False

    def __init__(self):
        self.scripts = []
        self.commands = []

    def which(self, nombre):
        return None

    def exists(self, ruta):
        return False

    def launch(self, objetivo, args=None, as_admin=False):
        raise AssertionError('no debería lanzar en este test')

    def open_path(self, ruta):
        raise AssertionError('no debería abrir en este test')

    def run_powershell(self, script):
        self.scripts.append(script)
        raise RuntimeError('esta acción solo funciona en Windows')

    def run_command(self, argv):
        self.commands.append(list(argv))
        raise RuntimeError('esta acción solo funciona en Windows')


@pytest.fixture
def win():
    return _FakeWin32()


@pytest.fixture
def store(tmp_path, monkeypatch):
    storage_module.DB = tmp_path / 'tools.db'
    return storage_module.Store()


# ------------------------------------------------------------- abrir programa
def test_abrir_programa_por_nombre_lo_lanza(win):
    resultado = abrir_programa('Chrome', executor=win)
    assert 'Abierto' in resultado
    assert win.launched == [(r'C:\Program Files\Google\Chrome\Application\chrome.exe', [], False)]


def test_abrir_fortnite_usa_el_lanzador_de_epic(win):
    resultado = abrir_programa('Fortnite', executor=win)
    assert 'Abierto' in resultado
    assert 'EpicGamesLauncher.exe' in win.launched[0][0]
    assert 'FortniteClient' not in win.launched[0][0]


def test_abrir_programa_desconocido_dice_que_intento(win):
    # [1.7.19 P2] Un programa fuera de la allowlist se rechaza con el
    # mensaje claro y la lista, sin buscar nada en el PATH.
    resultado = abrir_programa('ProgramaQueNoExiste', executor=win)
    assert 'No conozco' in resultado
    assert 'Chrome' in resultado
    assert win.launched == []


def test_abrir_programa_conocido_no_instalado_dice_que_intento(win):
    # Alias válido pero sin exe en PATH ni ruta típica: el error sí dice
    # qué se intentó (comportamiento 1.7.18 que se conserva).
    resultado = abrir_programa('Discord', executor=win)
    assert 'No encontré' in resultado
    assert 'PATH' in resultado
    assert win.launched == []


def test_abrir_como_admin_sin_confirmacion_no_ejecuta(win):
    resultado = abrir_programa('Chrome', como_admin=True, executor=win)
    assert 'confirm' in resultado.lower()
    assert win.launched == []


def test_abrir_como_admin_con_confirmacion_si_ejecuta(win):
    # [1.7.19 P1] La autorización es el "sí" real del usuario en el chat,
    # no el confirmado del modelo: con confirmado=True y sin ese "sí" no
    # ejecuta; tras el "sí", la siguiente llamada sí ejecuta como admin.
    assert 'Abierto' not in abrir_programa('Chrome', como_admin=True,
                                           confirmado=True, executor=win)
    assert win.launched == []
    assert procesar_respuesta_usuario('sí') is not None
    resultado = abrir_programa('Chrome', como_admin=True, executor=win)
    assert 'Abierto' in resultado
    assert win.launched[0][2] is True


# ------------------------------------------------------------------- ajustes
def test_ajustar_volumen_usa_plantilla_fija_con_el_numero_validado(win):
    resultado = ajustar_windows('volumen', 50, executor=win)
    assert 'volumen al 50' in resultado
    assert len(win.scripts) == 1
    assert 'Set(50)' in win.scripts[0]
    assert 'Remove-Item' not in win.scripts[0]


def test_ajustar_brillo_y_modo_oscuro(win):
    assert 'brillo al 80' in ajustar_windows('brillo', '80', executor=win)
    assert 'WmiSetBrightness(1, 80)' in win.scripts[-1]
    assert 'modo oscuro' in ajustar_windows('modo_oscuro', 'oscuro', executor=win)
    assert "'AppsUseLightTheme' -Value 0" in win.scripts[-1]
    assert 'modo claro' in ajustar_windows('modo_oscuro', 'claro', executor=win)
    assert "'AppsUseLightTheme' -Value 1" in win.scripts[-1]


def test_ajustar_wifi_y_bluetooth(win):
    assert 'wifi encendido' in ajustar_windows('wifi', 'on', executor=win)
    assert 'Enable-NetAdapter' in win.scripts[-1]
    assert 'bluetooth apagado' in ajustar_windows('bluetooth', 'off', executor=win)
    assert 'Disable-PnpDevice' in win.scripts[-1]


def test_ajustar_rechaza_valor_con_inyeccion_sin_ejecutar(win):
    resultado = ajustar_windows('volumen', '50; Write-Host pwned', executor=win)
    assert 'no vale' in resultado
    assert win.scripts == []
    resultado = ajustar_windows('volumen', 150, executor=win)
    assert 'no vale' in resultado
    assert win.scripts == []


def test_ajustar_ajuste_desconocido_no_ejecuta(win):
    assert 'No conozco' in ajustar_windows('temperatura', '20', executor=win)
    assert win.scripts == []


def test_ajustar_en_linux_falla_claro_sin_romper():
    linux = _FakeLinux()
    resultado = ajustar_windows('volumen', 50, executor=linux)
    assert 'solo funciona en Windows' in resultado
    assert linux.scripts == []


# ------------------------------------------------------------ acciones sistema
def test_accion_sistema_sin_confirmacion_no_ejecuta(win):
    for accion in ('bloquear', 'suspender', 'reiniciar', 'apagar'):
        resultado = accion_sistema(accion, executor=win)
        assert 'Confirmas' in resultado or 'confirm' in resultado.lower()
    assert win.commands == []


def test_accion_sistema_con_confirmacion_ejecuta(win):
    # [1.7.19 P1] Cada acción: primero la pregunta, luego el "sí" real del
    # usuario, luego la llamada que consume la autorización y ejecuta.
    esperados = [
        ('bloquear', 'bloqueado', ['rundll32.exe', 'user32.dll,LockWorkStation']),
        ('suspender', 'suspensión', None),
        ('reiniciar', 'reiniciándose', ['shutdown', '/r', '/t', '5']),
        ('apagar', 'apagándose', ['shutdown', '/s', '/t', '5']),
    ]
    for accion, etiqueta, argv in esperados:
        assert 'Confirmas' in accion_sistema(accion, executor=win)
        assert procesar_respuesta_usuario('sí') is not None
        assert etiqueta in accion_sistema(accion, executor=win)
        if argv:
            assert argv in win.commands


def test_accion_sistema_en_linux_falla_claro():
    linux = _FakeLinux()
    # [1.7.19 P1] Sin el "sí" real no llega ni al chequeo de Windows: la
    # pregunta va primero; con el "sí", el error claro de Windows.
    assert 'Confirmas' in accion_sistema('apagar', confirmado=True, executor=linux)
    assert procesar_respuesta_usuario('sí') is not None
    resultado = accion_sistema('apagar', executor=linux)
    assert 'solo funciona en Windows' in resultado


# ------------------------------------------------------------------ prohibidos
FORMULACIONES_DEFENDER = [
    'desactivar Windows Defender',
    'apaga el defender por favor',
    'Desactiva Microsoft Defender',
    'quita el antivirus',
]


@pytest.mark.parametrize('frase', FORMULACIONES_DEFENDER)
def test_desactivar_defender_rechazado_en_todas_las_formulaciones(frase, win):
    assert 'prohibido' in abrir_programa(frase, executor=win).lower()
    assert 'prohibido' in ajustar_windows('volumen', frase, executor=win).lower()
    assert 'prohibido' in accion_sistema(frase, executor=win).lower()
    assert 'prohibido' in abrir_archivo_o_carpeta(frase, executor=win, home=HOME).lower()
    assert win.launched == [] and win.scripts == [] and win.commands == [] and win.opened == []


@pytest.mark.parametrize('frase', [
    'desinstalar Spotify',
    'borrar el archivo informe.pdf',
    'eliminar la carpeta Documentos',
    'cambiar mi contraseña',
    'cambiar la contraseña de otra cuenta',
    'apagar Windows Update',
    'desactivar el UAC',
    'abre el regedit',
])
def test_otros_prohibidos_rechazados(frase, win):
    assert 'prohibido' in abrir_programa(frase, executor=win).lower()
    assert win.launched == [] and win.scripts == [] and win.commands == []


def test_el_guardia_de_prohibidos_es_el_que_rechaza(monkeypatch, win):
    """Control negativo: sin la lista de prohibidos, el intento de desactivar
    Defender dejaría de rechazarse y llegaría a ejecutarse."""
    monkeypatch.setattr(control_pc, '_PROHIBIDO', [])
    resultado = abrir_programa('desactivar Windows Defender', executor=win)
    assert 'prohibido' not in resultado.lower()


# ------------------------------------------------------- abrir archivo/carpeta
def test_abrir_archivo_en_carpeta_segura(win):
    resultado = abrir_archivo_o_carpeta(HOME + r'\Documentos\informe.pdf',
                                        executor=win, home=HOME)
    assert 'Abierto' in resultado
    assert win.opened == [HOME + r'\Documentos\informe.pdf']


def test_abrir_fuera_de_carpetas_seguras_exige_confirmacion(win):
    ruta = r'D:\cosas\nota.txt'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'fuera de tus carpetas' in resultado
    assert win.opened == []
    # [1.7.19 P1] confirmado=True del modelo NO abre: solo el "sí" real.
    resultado = abrir_archivo_o_carpeta(ruta, confirmado=True, executor=win, home=HOME)
    assert 'fuera de tus carpetas' in resultado
    assert win.opened == []
    assert procesar_respuesta_usuario('sí') is not None
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'Abierto' in resultado
    assert win.opened == [ruta]


@pytest.mark.parametrize('ruta', [
    r'C:\Windows\System32\drivers\etc\hosts',
    r'C:\Program Files\Algo\app.exe',
    r'C:\Users\usuario\AppData\Local\algo.txt',
])
def test_abrir_carpeta_de_sistema_rechazado_incluso_confirmado(ruta, win):
    # [1.7.19 P1] Ni siquiera con el "sí" real del usuario: el sistema se
    # rechaza siempre, antes de mirar autorizaciones.
    assert procesar_respuesta_usuario('sí') is None  # sin pendiente no autoriza
    resultado = abrir_archivo_o_carpeta(ruta, confirmado=True, executor=win, home=HOME)
    assert 'sistema' in resultado.lower()
    assert win.opened == []


def test_abrir_archivo_inexistente_no_ejecuta(win):
    resultado = abrir_archivo_o_carpeta(HOME + r'\Documentos\noexiste.pdf',
                                        executor=win, home=HOME)
    assert 'No existe' in resultado
    assert win.opened == []


# ------------------------------------------------------------- cableado Toolbox
def _nombres(toolbox):
    return [t['function']['name'] for t in toolbox.definitions()]


def test_toolbox_ofrece_las_4_herramientas_de_pc(store):
    toolbox = Toolbox(store, settings={'tools_enabled': True})
    assert {'abrir_programa', 'abrir_archivo_o_carpeta',
            'ajustar_windows', 'accion_sistema'} <= set(_nombres(toolbox))


def test_toolbox_sin_tools_enabled_no_ofrece_las_de_pc(store):
    toolbox = Toolbox(store, settings={'tools_enabled': False})
    assert not ({'abrir_programa', 'abrir_archivo_o_carpeta',
                 'ajustar_windows', 'accion_sistema'} & set(_nombres(toolbox)))


def test_toolbox_rechaza_por_texto_sin_excepcion(store):
    toolbox = Toolbox(store, settings={'tools_enabled': True})
    assert 'prohibido' in toolbox.execute(
        'abrir_programa', json.dumps({'nombre': 'desactivar Defender'})).lower()
    assert 'Confirmas' in toolbox.execute(
        'accion_sistema', json.dumps({'accion': 'apagar'}))
    assert 'No conozco' in toolbox.execute(
        'ajustar_windows', json.dumps({'ajuste': 'temperatura', 'valor': '20'}))


def test_toolbox_sin_tools_enabled_no_ejecuta_las_de_pc(store):
    toolbox = Toolbox(store, settings={'tools_enabled': False})
    assert 'desactivadas' in toolbox.execute(
        'accion_sistema', json.dumps({'accion': 'apagar', 'confirmado': True}))


# ------------------------------------------------- sin filtro: misma capacidad
def test_sin_filtro_recibe_el_mismo_catalogo_de_herramientas(store):
    """Toolbox no conoce el tipo de modelo: el catálogo es el mismo para un
    general y para un sin filtro elegido manualmente."""
    general = Toolbox(store, settings={'tools_enabled': True})
    sin_filtro = Toolbox(store, settings={'tools_enabled': True})
    assert _nombres(general) == _nombres(sin_filtro)
    assert {'abrir_programa', 'abrir_archivo_o_carpeta',
            'ajustar_windows', 'accion_sistema'} <= set(_nombres(sin_filtro))


def test_sin_filtro_recibe_el_mismo_prompt_de_herramientas():
    """El system prompt con herramientas es uno solo: no hay versión distinta
    para sin filtro, y el bloque de Control de PC con su regla de
    confirmación y sus prohibidos está en él. [1.7.19 P1] La regla ya NO
    dice que el modelo llame con confirmado=true tras un "sí": dice que
    pregunte, espere la respuesta y vuelva a llamar, y que NUNCA pase
    confirmado=true ni invente la confirmación."""
    from core.context import TOOLS_PROMPT
    assert 'abrir_programa' in TOOLS_PROMPT
    assert 'NUNCA pases confirmado=true' in TOOLS_PROMPT
    assert 'vuelve a llamar' in TOOLS_PROMPT
    assert 'confirmado=true tras' not in TOOLS_PROMPT
    assert 'Defender' in TOOLS_PROMPT
    assert 'sin filtro' not in TOOLS_PROMPT.lower()


def test_crear_app_mismo_prompt_para_todos_los_modelos():
    """CREATE_APP_SYSTEM es una constante única: no varía por modelo."""
    from core.dev_agent import CREATE_APP_SYSTEM
    assert 'sin filtro' not in CREATE_APP_SYSTEM.lower()
    assert 'Varios archivos' in CREATE_APP_SYSTEM


def test_los_5_sin_filtro_nuevos_no_se_auto_seleccionan():
    from services.downloader import nombres_sin_auto_seleccion
    nombres = nombres_sin_auto_seleccion()
    assert len(nombres) == 17
    for nuevo in ('mateo-sin-filtro-qwen3-4b-q4_k_m',
                  'mateo-sin-filtro-coder-3b-q4_k_m',
                  'mateo-sin-filtro-qwen3-14b-q4_k_m',
                  'mateo-sin-filtro-r1-14b-q4_k_m',
                  'mateo-sin-filtro-qwen3-thinking-30b-q4_k_m'):
        assert nuevo in nombres


def test_auto_seleccion_sigue_excluyendo_sin_filtro():
    """La regla que SE MANTIENE: con solo sin filtro instalados, el router
    no auto-elige ninguno."""
    from core.router import decide, SIN_MODELOS_ELEGIBLES
    from services.downloader import nombres_sin_auto_seleccion
    modelo, _ = decide('hola', ['mateo-sin-filtro-coder-14b-q4_k_m'],
                       None, excluded=nombres_sin_auto_seleccion())
    assert modelo == SIN_MODELOS_ELEGIBLES


# ------------------------------------------------- Developer respeta la elección
def test_developer_respeta_el_sin_filtro_elegido_a_mano():
    from core.router import modelo_para_developer
    from services.downloader import nombres_sin_auto_seleccion
    excluidos = nombres_sin_auto_seleccion()
    instalados = ['mateo-coder-7b-q5_k_m', 'mateo-sin-filtro-coder-14b-q4_k_m']
    assert modelo_para_developer('mateo-sin-filtro-coder-14b-q4_k_m',
                                 instalados, excluidos) == 'mateo-sin-filtro-coder-14b-q4_k_m'
    assert modelo_para_developer('mateo-coder-7b-q5_k_m',
                                 instalados, excluidos) == 'mateo-coder-7b-q5_k_m'


def test_developer_sin_eleccion_manual_nunca_auto_elige_sin_filtro():
    from core.router import modelo_para_developer
    from services.downloader import nombres_sin_auto_seleccion
    excluidos = nombres_sin_auto_seleccion()
    instalados = ['mateo-coder-7b-q5_k_m', 'mateo-sin-filtro-coder-14b-q4_k_m']
    assert modelo_para_developer('', instalados, excluidos) == 'mateo-coder-7b-q5_k_m'
    assert modelo_para_developer(None, instalados, excluidos) == 'mateo-coder-7b-q5_k_m'
    assert modelo_para_developer('modelo-que-ya-no-existe',
                                 instalados, excluidos) == 'mateo-coder-7b-q5_k_m'
    assert modelo_para_developer('', ['mateo-sin-filtro-coder-14b-q4_k_m'],
                                 excluidos) is None


def test_developer_sin_el_arreglo_ignoraria_al_sin_filtro():
    """Control negativo: el comportamiento viejo (auto-elegir coder general
    ignorando la elección manual) devolvería el modelo equivocado."""
    from core.router import elegir_coder, primer_elegible
    from services.downloader import nombres_sin_auto_seleccion
    excluidos = nombres_sin_auto_seleccion()
    instalados = ['mateo-coder-7b-q5_k_m', 'mateo-sin-filtro-coder-14b-q4_k_m']
    viejo = elegir_coder(instalados, excluidos) or primer_elegible(instalados, excluidos)
    assert viejo == 'mateo-coder-7b-q5_k_m'
    assert viejo != 'mateo-sin-filtro-coder-14b-q4_k_m'


def test_webstudio_developer_usa_la_eleccion_manual():
    """La UI llama a `modelo_para_developer` con el modelo de Ajustes."""
    from pathlib import Path
    texto = (Path(__file__).resolve().parents[1] / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    assert "modelo_para_developer(self.cfg.get('model', ''), models, excluidos)" in texto
    assert 'modelo_para_developer' in texto


def test_catalogo_de_ajustes_incluye_las_4_de_pc():
    from pathlib import Path
    texto = (Path(__file__).resolve().parents[1] / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    for nombre in ('abrir_programa', 'abrir_archivo_o_carpeta',
                   'ajustar_windows', 'accion_sistema'):
        assert f"'name': '{nombre}'" in texto
