"""MATEO 1.7.6: H-08 (voz) y H-09 (títulos) no auto-seleccionan un sin filtro.

[1.7.5 H-06] cerró el respaldo `models[0]` del router, pero dos caminos
de generación seguían con su propio respaldo sin filtrar:
- `_voice_chat_respond` (voz) pedía `models[0]` cuando el modelo
  configurado ya no estaba instalado.
- `_autoname` (títulos) pedía `models[0]` cuando no había activo válido.

Ambos aplican ahora la misma política de modelos elegibles que el chat:
el primer elegible, y si solo quedan sin filtro, la voz da error claro
y los títulos se saltan. Un modelo elegido a mano que sí está instalado
se mantiene en los dos caminos (elección explícita).
"""
import threading
from types import SimpleNamespace

import pytest

import ui.webstudio as webstudio
from ui.webstudio import Backend

SIN_FILTRO_CODER = 'mateo-sin-filtro-coder-14b-q4_k_m'
GENERAL = 'mateo-general-7b-q5_k_m'
MENSAJE_SIN_ELEGIBLE = 'Solo tienes modelos sin filtro instalados'


def _backend(**attrs):
    backend = Backend.__new__(Backend)
    backend.window = SimpleNamespace()
    backend.lock = threading.Lock()
    backend.emit_state = lambda: None
    backend.notice = SimpleNamespace(emit=lambda *a: None)
    backend.failed = SimpleNamespace(emit=lambda *a: None)
    for clave, valor in attrs.items():
        setattr(backend, clave, valor)
    return backend


# ---------------------------------------------------------- H-08: voz
def _backend_voz(modelos, modelo_cfg):
    llamadas = []

    # [1.7.24 Jarvis] La voz pasa herramientas al motor como el chat.
    def chat(model, messages, options, stop_event, on_token, **kwargs):
        llamadas.append(model)
        return 'respuesta de voz'

    backend = _backend(
        cid='chat-prueba',
        cfg={'model': modelo_cfg, 'temperature': .7, 'top_p': .95,
             'repeat_penalty': 1.1, 'max_tokens': 2048},
        ai=SimpleNamespace(models=lambda: list(modelos), chat=chat),
        db=SimpleNamespace(messages=lambda cid: [{'role': 'user', 'content': 'hola'}]),
    )
    return backend, llamadas


def test_voz_solo_sin_filtro_y_modelo_invalido_da_error_sin_generar():
    """[1.7.6 H-08] Solo hay sin filtro y el configurado ya no existe:
    la voz avisa que falta un modelo elegible y no genera con el sin filtro."""
    backend, llamadas = _backend_voz([SIN_FILTRO_CODER], 'modelo-que-no-existe')
    with pytest.raises(RuntimeError, match=MENSAJE_SIN_ELEGIBLE):
        backend._voice_chat_respond('hola', [], threading.Event())
    assert llamadas == [], 'la voz no debe generar con un sin filtro no elegido'
    assert backend.lock.locked() is False, 'el error es antes de tomar el lock'


def test_voz_modelo_invalido_autoelige_coder_normal():
    backend, llamadas = _backend_voz([GENERAL], 'modelo-que-no-existe')
    respuesta = backend._voice_chat_respond('hola', [], threading.Event())
    assert respuesta == 'respuesta de voz'
    assert llamadas == [GENERAL]
    assert backend.lock.locked() is False, 'el lock se libera al terminar'


def test_voz_sin_filtro_elegido_a_mano_se_mantiene():
    backend, llamadas = _backend_voz([SIN_FILTRO_CODER], SIN_FILTRO_CODER)
    backend._voice_chat_respond('hola', [], threading.Event())
    assert llamadas == [SIN_FILTRO_CODER]


def test_voz_sin_ningun_modelo_mantiene_el_error_original():
    backend, llamadas = _backend_voz([], '')
    with pytest.raises(RuntimeError, match='No hay ningún modelo de texto instalado'):
        backend._voice_chat_respond('hola', [], threading.Event())
    assert llamadas == []


# ------------------------------------------------------- H-09: títulos
def _backend_titulo(modelos, activo, monkeypatch):
    llamadas = []
    renombrados = []

    def chat(model, prompt, options, stop_event, on_token):
        llamadas.append(model)
        return 'Título corto de prueba'

    backend = _backend(
        cfg={'autoname': True},
        ai=SimpleNamespace(models=lambda: list(modelos), active=activo, chat=chat),
        db=SimpleNamespace(
            messages=lambda cid: [{'role': 'user', 'content': 'hola'},
                                  {'role': 'assistant', 'content': 'hola'}],
            chat=lambda cid: {'id': cid},
            rename=lambda cid, titulo: renombrados.append((cid, titulo)),
        ),
    )
    monkeypatch.setattr(webstudio, 'audit', lambda *a: None)
    return backend, llamadas, renombrados


def test_titulo_solo_sin_filtro_sin_activo_valido_no_genera(monkeypatch):
    """[1.7.6 H-09] Solo hay sin filtro y no hay activo válido: no se
    genera título con el sin filtro (el título se salta)."""
    backend, llamadas, renombrados = _backend_titulo(
        [SIN_FILTRO_CODER], 'modelo-que-no-existe', monkeypatch)
    backend._autoname('chat-prueba', 'hola, cuéntame algo')
    assert llamadas == [], 'el título no debe generarse con un sin filtro no elegido'
    assert renombrados == []


def test_titulo_con_coder_normal_usa_el_coder(monkeypatch):
    backend, llamadas, renombrados = _backend_titulo(
        [GENERAL], 'modelo-que-no-existe', monkeypatch)
    backend._autoname('chat-prueba', 'hola, cuéntame algo')
    assert llamadas == [GENERAL]
    assert renombrados == [('chat-prueba', 'Título corto de prueba')]


def test_titulo_con_activo_valido_lo_mantiene(monkeypatch):
    backend, llamadas, renombrados = _backend_titulo([GENERAL], GENERAL, monkeypatch)
    backend._autoname('chat-prueba', 'hola, cuéntame algo')
    assert llamadas == [GENERAL]


def test_titulo_con_sin_filtro_activo_elegido_a_mano_se_mantiene(monkeypatch):
    backend, llamadas, renombrados = _backend_titulo(
        [SIN_FILTRO_CODER], SIN_FILTRO_CODER, monkeypatch)
    backend._autoname('chat-prueba', 'hola, cuéntame algo')
    assert llamadas == [SIN_FILTRO_CODER]
