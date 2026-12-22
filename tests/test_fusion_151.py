"""Fusión MATEO 1.5.1: slot `removeAttachment` y guardia anti-doble-chat.

1. `removeAttachment` (hallazgo 18 de la revisión 1.5.0): la X de un adjunto
   llamaba a `clearAttachments` y borraba todos. El frontend ya llama a
   `bridge.removeAttachment(nombre)`; aquí se prueba el slot del backend.
2. Guardia anti-doble-chat: `newChat` ya devolvía el mismo chat si llegaba
   dos veces seguidas, pero el chat que el backend crea solo al arrancar
   (sin chats) y al mover el actual a la papelera (sin que quede otro) no
   armaba la guardia: un clic en «Nueva conversación» justo después creaba
   un segundo chat vacío y parecía un doble chat. Ahora esos dos sitios
   llaman a `_registrar_chat_nuevo`.

Todo con mocks y archivos locales: nada descarga modelos ni llama al motor.
"""
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import ui.webstudio as webstudio
from ui.webstudio import Backend


class _TiendaFalsa:
    """Store mínima con la interfaz que usan `newChat` y `trashChat`."""

    def __init__(self):
        self._chats = {}
        self._mensajes = {}
        self._n = 0

    def new_chat(self):
        self._n += 1
        cid = f'chat-{self._n}'
        self._chats[cid] = {'id': cid, 'title': 'Nueva sesión', 'deleted': None}
        self._mensajes[cid] = []
        return cid

    def chat(self, cid):
        return self._chats.get(cid)

    def chats(self):
        return [c for c in self._chats.values() if not c.get('deleted')]

    def messages(self, cid):
        return list(self._mensajes.get(cid, []))

    def add_message(self, cid, role, text):
        self._mensajes.setdefault(cid, []).append({'role': role, 'content': text})

    def trash(self, cid):
        if cid in self._chats:
            self._chats[cid]['deleted'] = 'ahora'


def _backend(**attrs):
    backend = Backend.__new__(Backend)
    backend.attachments = []
    backend._previews = {}
    backend._ultimo_nuevo_chat = 0.0
    backend._ultimo_nuevo_chat_id = None
    backend.emit_state = lambda: None
    backend.db = _TiendaFalsa()
    backend.cid = None
    for clave, valor in attrs.items():
        setattr(backend, clave, valor)
    return backend


# ------------------------------------------------------- removeAttachment
def test_remove_attachment_quita_solo_esa_imagen(tmp_path):
    backend = _backend()
    foto = tmp_path / 'foto.png'
    foto.write_bytes(b'\x89PNG')
    notas = tmp_path / 'notas.txt'
    notas.write_text('hola')
    backend.attachments = [foto, notas]
    backend._previews = {str(foto): 'data:image/jpeg;base64,x'}
    backend.removeAttachment('foto.png')
    assert backend.attachments == [notas]
    assert backend._previews == {}


def test_remove_attachment_con_nombre_inexistente_no_toca_nada(tmp_path):
    backend = _backend()
    foto = tmp_path / 'foto.png'
    foto.write_bytes(b'\x89PNG')
    backend.attachments = [foto]
    backend._previews = {str(foto): 'data:image/jpeg;base64,x'}
    backend.removeAttachment('otra.png')
    assert backend.attachments == [foto]
    assert backend._previews == {str(foto): 'data:image/jpeg;base64,x'}


# ------------------------------------------------------- guardia anti-doble-chat
def test_new_chat_doble_llamada_devuelve_el_mismo():
    backend = _backend()
    backend.newChat()
    cid = backend.cid
    assert cid is not None
    backend.newChat()
    assert backend.cid == cid
    assert len(backend.db.chats()) == 1


def test_registrar_chat_nuevo_arma_la_guardia():
    backend = _backend()
    backend._registrar_chat_nuevo('chat-9')
    assert backend._ultimo_nuevo_chat_id == 'chat-9'
    assert backend._ultimo_nuevo_chat > 0
    # Un `newChat` inmediato, con ese chat existiendo, lo devuelve.
    backend.db._chats['chat-9'] = {'id': 'chat-9', 'title': 'X', 'deleted': None}
    backend.newChat()
    assert backend.cid == 'chat-9'


def test_trash_chat_sin_otros_arma_la_guardia(monkeypatch):
    backend = _backend()
    backend._confirmar = lambda *a, **k: True
    cid = backend.db.new_chat()
    backend.cid = cid
    backend.trashChat(cid)
    assert len(backend.db.chats()) == 1  # el de respaldo
    respaldo = backend.cid
    assert respaldo != cid
    # Un `newChat` inmediato devuelve el respaldo, no crea otro.
    backend.newChat()
    assert backend.cid == respaldo
    assert len(backend.db.chats()) == 1


def test_guardia_caduca_y_crea_otro_chat():
    # Con mensajes en el chat actual: al caducar la guardia, `newChat`
    # crea otro. (Sin mensajes manda la regla del chat vacío, que
    # reutiliza el actual aunque la guardia haya caducado.)
    backend = _backend()
    backend.newChat()
    primero = backend.cid
    backend.db.add_message(primero, 'user', 'hola')
    backend._ultimo_nuevo_chat = time.monotonic() - 10.0
    backend.newChat()
    assert backend.cid != primero
    assert len(backend.db.chats()) == 2


# ------------------------------------------- fallo G (1.5.1): chat vacío
def test_new_chat_reutiliza_el_actual_vacio_con_guardia_caducada():
    """El fallo G: el chat automático se crea al arrancar y la UI tarda
    ~74 s en ser usable; al primer clic la guardia de 1,5 s ya caducó y
    se creaba un segundo chat vacío. Con el chat actual vacío, `newChat`
    debe quedarse en él aunque la guardia haya caducado."""
    backend = _backend()
    backend.newChat()
    primero = backend.cid
    backend._ultimo_nuevo_chat = time.monotonic() - 74.0
    backend.newChat()
    assert backend.cid == primero
    assert len(backend.db.chats()) == 1


def test_new_chat_con_mensajes_crea_otro_tras_caducar_guardia():
    """Si el chat actual ya tiene mensajes, «Nueva conversación» sí crea
    otro: reutilizarlo borraría el contexto de la conversación."""
    backend = _backend()
    backend.newChat()
    primero = backend.cid
    backend.db.add_message(primero, 'user', 'hola')
    backend._ultimo_nuevo_chat = time.monotonic() - 74.0
    backend.newChat()
    assert backend.cid != primero
    assert len(backend.db.chats()) == 2


def test_new_chat_doble_llamada_rapida_en_chat_vacio():
    """Doble llamada rápida sobre un chat vacío: mismo id, un solo chat
    (la regla del vacío y la guardia temporal coinciden aquí)."""
    backend = _backend()
    backend.newChat()
    primero = backend.cid
    backend.newChat()
    backend.newChat()
    assert backend.cid == primero
    assert len(backend.db.chats()) == 1


def test_new_chat_sin_chat_actual_crea_uno():
    """Sin chat actual (cid vacío, p. ej. backend a medio construir),
    `newChat` crea uno como antes: la regla del vacío no debe romper
    el arranque."""
    backend = _backend()
    backend.cid = ''
    backend.newChat()
    assert backend.cid
    assert len(backend.db.chats()) == 1


# ------------------------------------------- fallo I (1.5.1): cierre
class _CierreQueFalla:
    """Motor/conocimiento/base que falla al cerrarse: simula la parte del
    apagado que se puede colgar. `close()` debe seguir adelante."""

    def __init__(self):
        self.llamado = False

    def shutdown(self):
        self.llamado = True
        raise RuntimeError('el motor no se deja parar')

    def close(self):
        self.llamado = True
        raise RuntimeError('no se puede cerrar')


def _backend_para_cierre(tmp_path, monkeypatch):
    """`Backend` sin `__init__`, con la carpeta de datos aislada y todas
    las piezas de cierre fallando."""
    monkeypatch.setattr('core.config.DATA', tmp_path)
    backend = Backend.__new__(Backend)
    backend.stop_event = threading.Event()
    backend.ai = _CierreQueFalla()
    backend.knowledge = _CierreQueFalla()
    backend.db = _CierreQueFalla()
    return backend


def test_close_escribe_marcador_aunque_falle_el_cierre(tmp_path, monkeypatch):
    """Fallo I: al cerrar, la marca de apagado limpio debe escribirse
    ANTES de la parte que se puede colgar. Si el motor, el índice o la
    base fallan al cerrarse, la marca tiene que estar igualmente."""
    backend = _backend_para_cierre(tmp_path, monkeypatch)
    backend.close()  # no debe lanzar
    texto = (tmp_path / 'apagado_limpio.txt').read_text(encoding='utf-8').strip()
    fecha = datetime.fromisoformat(texto)
    assert abs((datetime.now() - fecha).total_seconds()) < 60
    # El cierre sigue intentando cada pieza aunque una falle.
    assert backend.ai.llamado
    assert backend.knowledge.llamado
    assert backend.db.llamado


def test_close_es_idempotente(tmp_path, monkeypatch):
    """`closeEvent` puede llegar dos veces: el segundo `close()` no debe
    re-cerrar la base de datos ni romper nada."""
    backend = _backend_para_cierre(tmp_path, monkeypatch)
    backend.close()
    backend.close()  # no debe lanzar
    assert (tmp_path / 'apagado_limpio.txt').exists()


def test_close_event_desmonta_la_vista_y_pide_salir(monkeypatch):
    """`Window.closeEvent` desmonta la vista web (la que dejaba el
    compositor vivo al 98 % CPU), pide la salida explícita y arma la red
    de seguridad que fuerza la salida a los 3 s si el bucle no sale."""
    llamadas = {}

    class _Evento:
        def accept(self):
            llamadas['accept'] = True

    class _Vista:
        def stop(self):
            llamadas['stop'] = True

        def setPage(self, pagina):
            llamadas['setPage'] = pagina

        def deleteLater(self):
            llamadas['deleteLater'] = True

    class _Aplicacion:
        @staticmethod
        def quit():
            llamadas['quit'] = True

    class _Temporizador:
        @staticmethod
        def singleShot(msec, fn):
            llamadas['singleShot'] = (msec, fn)

    monkeypatch.setattr(webstudio, 'QApplication', _Aplicacion)
    monkeypatch.setattr(webstudio, 'QTimer', _Temporizador)

    ventana = webstudio.Window.__new__(webstudio.Window)
    ventana.backend = SimpleNamespace(close=lambda: llamadas.setdefault('close', True))
    ventana.web = _Vista()
    ventana.closeEvent(_Evento())

    assert llamadas.get('close') is True
    assert llamadas.get('accept') is True
    assert llamadas.get('stop') is True
    assert llamadas.get('setPage') is None  # desmontar la página
    assert llamadas.get('deleteLater') is True
    assert llamadas.get('quit') is True
    msec, fn = llamadas['singleShot']
    assert msec == 3000
    assert callable(fn)
