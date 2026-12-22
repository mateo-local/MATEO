"""Pruebas de MATEO 1.7.19: los 3 defectos de la auditoría de la 1.7.18.

P1 — Confirmación controlada por el propio modelo: la autorización vive en
el backend (`core/control_pc.py`), solo la crea un "sí" real del usuario en
el chat (`procesar_respuesta_usuario`, observada por `Backend.send()`), de
un solo uso y con caducidad. El `confirmado=True` del modelo YA NO autoriza
nada por sí solo.
P2 — Escape de carpetas seguras con `..`: la ruta se resuelve ANTES de
clasificar y se abre la ruta ya resuelta.
P2 — Allowlist de programas no estricta: se acabó el .exe genérico y la
búsqueda cruda en PATH; solo alias de PROGRAMAS.
(En la 1.7.19 se etiquetó P3 por error; la especificación de auditoría
la identifica como P2. Unificado en la 1.7.20, sin cambio de comportamiento.)

Cada arreglo tiene su control negativo: se revierte el arreglo con
monkeypatch y el test que lo prueba DEBE fallar (el control demuestra que
el test detecta la ausencia del arreglo, no solo que pasa con él).
"""
import json

import pytest

import core.storage as storage_module
import core.control_pc as control_pc
from core.control_pc import (
    abrir_archivo_o_carpeta,
    abrir_programa,
    accion_sistema,
    procesar_respuesta_usuario,
)
from core.tools import Toolbox

HOME = r'C:\Users\usuario'


class _FakeWin32:
    """Windows simulado (como el de 1.7.18, con las rutas resueltas que
    necesitan los tests de `..` y de symlinks)."""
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
            'winrar.exe': r'C:\Program Files\WinRAR\WinRAR.exe',
        }
        self.existing = {
            r'C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe',
            HOME + r'\Documentos\informe.pdf',
            HOME + r'\Escritorio\foto.png',
            HOME + r'\Secretos\clave.txt',
            HOME + r'\Documentos\..\Secretos\clave.txt',
            r'D:\cosas\nota.txt',
            r'D:\Secretos\foto.png',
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


@pytest.fixture
def win():
    return _FakeWin32()


@pytest.fixture(autouse=True)
def _sin_autorizaciones():
    control_pc._limpiar_autorizaciones()
    # [1.7.33] Entrada real simulada: canal chat propagado.
    with control_pc.con_canal('chat'):
        yield
    control_pc._limpiar_autorizaciones()


@pytest.fixture
def store(tmp_path, monkeypatch):
    storage_module.DB = tmp_path / 'tools.db'
    return storage_module.Store()


def _autorizar_y_llamar(funcion, *args, **kwargs):
    """Flujo completo del usuario: la herramienta pregunta, el usuario dice
    "sí" en el chat y la siguiente llamada ejecuta."""
    assert 'Confirmas' in funcion(*args, **kwargs) or 'fuera de tus carpetas' in funcion(*args, **kwargs) or 'confirmes' in funcion(*args, **kwargs)
    assert procesar_respuesta_usuario('sí') is not None
    return funcion(*args, **kwargs)


# --------------------------------------------------------------------- P1
def test_p1_confirmado_del_modelo_no_ejecuta_sistema(win):
    """El bypass de la 1.7.18: confirmado=True sin "sí" real ejecutaba."""
    for accion in ('bloquear', 'suspender', 'reiniciar', 'apagar'):
        resultado = accion_sistema(accion, confirmado=True, executor=win)
        assert 'Confirmas' in resultado
    assert win.commands == []


def test_p1_confirmado_del_modelo_no_ejecuta_admin_ni_ruta(win):
    resultado = abrir_programa('Chrome', como_admin=True, confirmado=True,
                               executor=win)
    assert 'confirmes' in resultado
    assert win.launched == []
    resultado = abrir_archivo_o_carpeta(r'D:\cosas\nota.txt', confirmado=True,
                                        executor=win, home=HOME)
    assert 'fuera de tus carpetas' in resultado
    assert win.opened == []


def test_p1_toolbox_ignora_confirmado_del_modelo(store, win):
    """Aunque el modelo mande confirmado=true en el JSON, el handler ya no
    lo pasa como autorización."""
    toolbox = Toolbox(store, settings={'tools_enabled': True})
    resultado = toolbox.execute(
        'accion_sistema', json.dumps({'accion': 'apagar', 'confirmado': True}))
    assert 'Confirmas' in resultado
    resultado = toolbox.execute(
        'abrir_programa',
        json.dumps({'nombre': 'Chrome', 'como_admin': True, 'confirmado': True}))
    assert 'confirmes' in resultado
    assert win.commands == [] and win.launched == []


def test_p1_si_real_autoriza_y_ejecuta(win):
    resultado = _autorizar_y_llamar(accion_sistema, 'apagar', executor=win)
    assert 'apagándose' in resultado
    assert win.commands == [['shutdown', '/s', '/t', '5']]


def test_p1_autorizacion_un_solo_uso(win):
    _autorizar_y_llamar(accion_sistema, 'apagar', executor=win)
    assert len(win.commands) == 1
    # Segundo uso sin un nuevo "sí": vuelve a preguntar, no ejecuta.
    resultado = accion_sistema('apagar', executor=win)
    assert 'Confirmas' in resultado
    assert len(win.commands) == 1
    # Con un nuevo "sí", sí ejecuta otra vez.
    assert procesar_respuesta_usuario('sí') is not None
    assert 'apagándose' in accion_sistema('apagar', executor=win)
    assert len(win.commands) == 2


def test_p1_si_sin_pendiente_no_hace_nada(win):
    assert procesar_respuesta_usuario('sí') is None
    assert procesar_respuesta_usuario('Si, hazlo') is None
    resultado = accion_sistema('apagar', executor=win)
    assert 'Confirmas' in resultado
    assert win.commands == []


@pytest.mark.parametrize('texto', [
    'no', 'mejor no', 'no lo hagas', 'cancela', 'no quiero',
    'sí, pero no estoy seguro', 'quizás', 'hola', 'apaga la pc',
    'sí o no', '', '   ',
])
def test_p1_textos_no_afirmativos_no_autorizan(texto, win):
    accion_sistema('apagar', executor=win)  # registra la pendiente
    assert procesar_respuesta_usuario(texto) is None
    assert 'Confirmas' in accion_sistema('apagar', executor=win)
    assert win.commands == []


def test_p1_no_cancela_la_pendiente(win):
    accion_sistema('apagar', executor=win)
    assert procesar_respuesta_usuario('no') is None
    # El "no" canceló la pendiente: un "sí" posterior ya no la revive.
    assert procesar_respuesta_usuario('sí') is None
    assert 'Confirmas' in accion_sistema('apagar', executor=win)
    assert win.commands == []


def test_p1_solo_la_mas_reciente_se_autoriza(win):
    accion_sistema('apagar', executor=win)
    accion_sistema('reiniciar', executor=win)  # la más reciente
    assert procesar_respuesta_usuario('sí') is not None
    assert 'reiniciándose' in accion_sistema('reiniciar', executor=win)
    # Apagar sigue sin autorización: su pendiente quedó atrás.
    assert 'Confirmas' in accion_sistema('apagar', executor=win)
    assert win.commands == [['shutdown', '/r', '/t', '5']]


def test_p1_autorizacion_caduca(monkeypatch, win):
    monkeypatch.setattr(control_pc, 'CADUCIDAD_AUTORIZACION_SEG', 0)
    accion_sistema('apagar', executor=win)
    assert procesar_respuesta_usuario('sí') is not None
    assert 'Confirmas' in accion_sistema('apagar', executor=win)
    assert win.commands == []


def test_p1_solicitud_caduca(monkeypatch, win):
    monkeypatch.setattr(control_pc, 'CADUCIDAD_SOLICITUD_SEG', 0)
    accion_sistema('apagar', executor=win)
    assert procesar_respuesta_usuario('sí') is None
    assert win.commands == []


def test_p1_control_negativo_sin_el_guardia_el_modelo_vuelve_a_mandar(monkeypatch, win):
    """Control negativo: si la puerta del backend se puentea (el consumo
    siempre dice que sí, como hacía el confirmado del modelo en 1.7.18),
    el test de no-ejecución FALLA: apagar se ejecuta sin "sí" real."""
    monkeypatch.setattr(control_pc, '_consumir_autorizacion',
                        lambda clave: True)
    assert 'apagándose' in accion_sistema('apagar', confirmado=True, executor=win)
    assert win.commands == [['shutdown', '/s', '/t', '5']]


def test_p1_descripciones_ya_no_piden_confirmado_true(store):
    """Las definiciones que ve el modelo ya no le dicen que llame con
    confirmado=true: le dicen que pregunte, espere y vuelva a llamar."""
    toolbox = Toolbox(store, settings={'tools_enabled': True})
    definiciones = {t['function']['name']: t['function']
                    for t in toolbox.definitions()}
    for nombre in ('abrir_programa', 'abrir_archivo_o_carpeta', 'accion_sistema'):
        funcion = definiciones[nombre]
        assert 'confirmado' not in funcion['parameters']['properties']
        # La única mención de confirmado=true es la prohibición, no la orden.
        assert 'solo llama con confirmado=true' not in funcion['description']
        assert 'NUNCA' in funcion['description'] and 'confirmado=true' in funcion['description']
        assert 'vuelve a llamar' in funcion['description']


def test_p1_backend_send_observa_el_si_del_usuario():
    """`Backend.send()` en ui/webstudio.py observa cada mensaje del usuario
    con `procesar_respuesta_usuario`: sin ese gancho el "sí" no llegaría
    nunca al almacén del backend."""
    from pathlib import Path
    texto = (Path(__file__).resolve().parents[1] / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    assert 'from core.control_pc import procesar_respuesta_usuario' in texto
    assert "procesar_respuesta_usuario(text, canal='chat')" in texto


# --------------------------------------------------------------------- P2
def test_p2_ruta_con_puntos_no_es_segura(win):
    """Documentos\\..\\Secretos sale de Documentos: es externa, no segura."""
    ruta = HOME + r'\Documentos\..\Secretos\clave.txt'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'fuera de tus carpetas' in resultado
    assert win.opened == []


def test_p2_ruta_con_puntos_se_abre_resuelta_tras_si(win):
    ruta = HOME + r'\Documentos\..\Secretos\clave.txt'
    resuelta = HOME + r'\Secretos\clave.txt'
    abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert procesar_respuesta_usuario('sí') is not None
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'Abierto' in resultado
    assert win.opened == [resuelta]  # la resuelta, no la cruda con ..


def test_p2_ruta_con_puntos_a_sistema_se_rechaza(win):
    """Documentos\\..\\..\\Windows sale hasta el sistema: rechazo siempre,
    incluso con el "sí" real del usuario."""
    ruta = HOME + r'\Documentos\..\..\Windows\System32\evil.exe'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'sistema' in resultado.lower()
    assert win.opened == []
    assert procesar_respuesta_usuario('sí') is None  # ni se registró pendiente
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'sistema' in resultado.lower()
    assert win.opened == []


def test_p2_symlink_en_documentos_que_apunta_fuera_no_es_seguro(win):
    """Un enlace dentro de Documentos que apunta fuera no es 'seguro'."""
    def resolver(ruta):
        mapa = {HOME + r'\Documentos\enlace\foto.png': r'D:\Secretos\foto.png'}
        return mapa.get(ruta, ruta)
    ruta = HOME + r'\Documentos\enlace\foto.png'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME,
                                        resolver=resolver)
    assert 'fuera de tus carpetas' in resultado
    assert win.opened == []
    assert procesar_respuesta_usuario('sí') is not None
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME,
                                        resolver=resolver)
    assert 'Abierto' in resultado
    assert win.opened == [r'D:\Secretos\foto.png']


def test_p2_rutas_seguras_normales_siguen_abriendo_sin_friccion(win):
    for ruta in (HOME + r'\Documentos\informe.pdf',
                 HOME + r'\Escritorio\foto.png'):
        resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
        assert 'Abierto' in resultado
    assert win.opened == [HOME + r'\Documentos\informe.pdf',
                          HOME + r'\Escritorio\foto.png']


def test_p2_control_negativo_sin_resolver_el_escape_pasa(monkeypatch, win):
    """Control negativo: si la resolución se quita (identidad), la ruta
    con `..` se clasifica 'segura' por sus componentes textuales y se abre
    sin preguntar: el test de escape FALLA sin el arreglo."""
    monkeypatch.setattr(control_pc, '_resolver_ruta',
                        lambda ruta, resolver=None: str(ruta))
    ruta = HOME + r'\Documentos\..\Secretos\clave.txt'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'Abierto' in resultado
    assert win.opened == [ruta]


# --------------------------------------------------------------------- P2
@pytest.mark.parametrize('nombre', [
    'desconocido.exe', 'malware.exe', 'otro-programa.exe', 'winrar.exe',
    'desconocido', 'winrar',
])
def test_p2_exe_fuera_de_la_allowlist_se_rechaza(nombre, win):
    """Ni .exe ni nombre crudo: si no es alias de PROGRAMAS, no se busca
    en el PATH ni se ejecuta. (winrar.exe SÍ está en el PATH del falso:
    la prueba es que ni así se lanza.)"""
    resultado = abrir_programa(nombre, executor=win)
    assert 'No conozco' in resultado
    assert 'lo añado a la lista' in resultado
    assert win.launched == []


def test_p2_alias_autorizados_siguen_abriendo(win):
    for alias, esperado in (
            ('Chrome', 'chrome.exe'), ('notepad', 'notepad.exe'),
            ('calculadora', 'calc.exe'), ('Fortnite', 'EpicGamesLauncher.exe')):
        resultado = abrir_programa(alias, executor=win)
        assert 'Abierto' in resultado, alias
        assert esperado in win.launched[-1][0]
    assert len(win.launched) == 4


def test_p2_control_negativo_sin_allowlist_el_exe_pasa(monkeypatch, win):
    """Control negativo: si la allowlist se amplía con el exe desconocido
    (el comportamiento genérico de la 1.7.18), el test de rechazo FALLA:
    el exe se lanza desde el PATH."""
    programas = dict(control_pc.PROGRAMAS)
    programas['desconocido.exe'] = ('desconocido.exe', [])
    monkeypatch.setattr(control_pc, 'PROGRAMAS', programas)
    win.which_map['desconocido.exe'] = r'C:\Temp\desconocido.exe'
    resultado = abrir_programa('desconocido.exe', executor=win)
    assert 'Abierto' in resultado
    assert win.launched == [(r'C:\Temp\desconocido.exe', [], False)]
