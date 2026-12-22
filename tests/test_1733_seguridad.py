"""1.7.33 solo seguridad: canal de extremo a extremo y fail-closed.

Comportamiento real, no presencia de strings: un «sí» del teléfono
no confirma lo pedido por voz aunque pase por el motor de respuesta,
y ninguna herramienta registra confirmación sin canal verificable.
"""
import threading

import pytest

from core import control_pc
from core.control_pc import (abrir_archivo_o_carpeta, abrir_programa,
                             accion_sistema, cerrar_programa,
                             hay_solicitud_pendiente,
                             procesar_respuesta_usuario,
                             registrar_solicitud_confirmacion)


@pytest.fixture(autouse=True)
def _limpio():
    control_pc._limpiar_autorizaciones()
    yield
    control_pc._limpiar_autorizaciones()


class _Win:
    is_windows = True

    def __init__(self):
        self.commands = []
        self.launched = []
        self.opened = []
        self.closed = []

    def which(self, exe):
        return 'C:\\fake\\' + exe

    def exists(self, ruta):
        return True

    def launch(self, ruta, as_admin=False):
        self.launched.append((ruta, as_admin))
        return 'Abierto.'

    def open_path(self, ruta):
        self.opened.append(ruta)
        return 'Abierto.'

    def run_command(self, argv):
        self.commands.append(argv)

    def close_program(self, exe):
        self.closed.append(exe)
        return 'cerrado'


# ------------------------------------------------------- P1-01-A canal
def test_telefono_no_se_reprocesa_como_voz():
    """La ruta _chat_desde_telefono -> _voice_chat_respond propaga
    canal='telefono' de extremo a extremo."""
    from ui.webstudio import Backend

    visto = {}

    class Falso:
        def _jarvis_determinista(self, texto, canal='voz'):
            visto['determinista'] = canal
            return None  # no determinista: sigue el motor

        def _voice_chat_respond(self, texto, history, stop_event,
                                on_chunk=None, canal='voz'):
            visto['motor'] = canal
            return 'respuesta'

    resultado = Backend._chat_desde_telefono(Falso(), 'hola')
    assert resultado == 'respuesta'
    assert visto == {'determinista': 'telefono', 'motor': 'telefono'}


def test_si_del_telefono_no_confirma_peticion_de_voz():
    registrar_solicitud_confirmacion(('sistema', 'apagar'), '¿apago?',
                                     canal='voz')
    assert procesar_respuesta_usuario('sí', canal='telefono') is None
    assert hay_solicitud_pendiente('voz') is True
    assert procesar_respuesta_usuario('sí', canal='voz') == '¿apago?'


# --------------------------------------------------- P1-01-B fail-closed
def test_registro_sin_canales_no_registra_nada():
    registrar_solicitud_confirmacion(('agente', 'x'), 'plan')
    registrar_solicitud_confirmacion(('agente', 'y'), 'plan',
                                     canal=None)
    registrar_solicitud_confirmacion(('agente', 'z'), 'plan',
                                     canal='modelo')
    assert hay_solicitud_pendiente() is False
    assert procesar_respuesta_usuario('sí', canal='chat') is None


def test_herramientas_sin_canal_se_rechazan():
    win = _Win()
    for resultado in (
            accion_sistema('apagar', executor=win),
            cerrar_programa('spotify', executor=win),
            abrir_programa('chrome', como_admin=True, executor=win),
            abrir_archivo_o_carpeta(r'D:\Secretos\foto.png',
                                    executor=win,
                                    home=r'C:\Users\usuario')):
        assert 'sin saber de qué canal' in resultado
    assert hay_solicitud_pendiente() is False
    assert win.commands == [] and win.launched == []
    assert win.opened == [] and win.closed == []


def test_herramienta_con_canal_solo_confirma_ese_canal():
    win = _Win()
    pregunta = accion_sistema('apagar', executor=win, canal='telefono')
    assert 'Confirmas' in pregunta
    # Un «sí» por voz NO autoriza lo pedido desde el teléfono.
    assert procesar_respuesta_usuario('sí', canal='voz') is None
    assert hay_solicitud_pendiente('telefono') is True
    assert procesar_respuesta_usuario('sí', canal='telefono') \
        is not None
    resultado = accion_sistema('apagar', executor=win,
                               canal='telefono')
    assert 'apagándose' in resultado
    assert win.commands  # ejecutó solo tras el sí del canal correcto


def test_voz_admite_gesto_chat_no():
    win = _Win()
    assert 'Confirmas' in cerrar_programa('spotify', executor=win,
                                          canal='voz')
    assert procesar_respuesta_usuario('sí', canal='gesto') is not None
    assert 'cerrado' in cerrar_programa('spotify', executor=win,
                                        canal='voz')
    control_pc._limpiar_autorizaciones()
    assert 'Confirmas' in cerrar_programa('spotify', executor=win,
                                          canal='chat')
    assert procesar_respuesta_usuario('sí', canal='gesto') is None
    assert hay_solicitud_pendiente('chat') is True


def test_toolbox_sin_canal_no_registra_y_con_canal_si():
    from core.tools import Toolbox

    class Store:
        pass

    sin_canal = Toolbox(Store(), settings={'tools_enabled': True})
    resultado = sin_canal.execute('accion_sistema',
                               '{"accion": "apagar"}')
    assert 'sin saber de qué canal' in resultado
    assert hay_solicitud_pendiente() is False

    con_canal = Toolbox(Store(), settings={'tools_enabled': True},
                        canal='telefono')
    resultado = con_canal.execute('accion_sistema',
                               '{"accion": "apagar"}')
    assert 'Confirmas' in resultado
    assert hay_solicitud_pendiente('telefono') is True
    assert hay_solicitud_pendiente('voz') is False


def test_contexto_con_canal_propaga_y_restaura():
    win = _Win()
    with control_pc.con_canal('chat'):
        assert 'Confirmas' in accion_sistema('bloquear', executor=win)
    assert hay_solicitud_pendiente('chat') is True
    # Fuera del contexto ya no hay canal: fail-closed otra vez.
    control_pc._limpiar_autorizaciones()
    assert 'sin saber de qué canal' in accion_sistema(
        'bloquear', executor=win)
    assert threading.current_thread() is not None
