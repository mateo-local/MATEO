"""Modo Jarvis — 1.7.24.

Lo nuevo sobre la conversación por voz de 1.6.0: palabra de activación
«MATEO» sobre la transcripción local (los turnos sin ella se descartan
sin guardarse), ventana de seguimiento, comando local «para», saludo
hablado, texto limpio para voz y herramientas de PC por voz con la
misma confirmación del chat escrito.

Controles negativos: sin el filtro de activación, el turno de fondo
llegaría al modelo y al historial (test que lo caza); «apaga la PC» no
es comando local (pasa por la herramienta con confirmación); una frase
con «Mateo» en mitad no despierta.
"""
import time

import pytest

from services.jarvis import (DESPEDIDA, PROMPT_JARVIS, RESPUESTA_ACTIVACION,
                             SALUDO_CON_ACTIVACION, comando_local,
                             detectar_activacion, texto_para_voz)
from services.voice_chat import ESPERANDO, PARADO, VoiceChatController

VOZ_LISTA = {'ready': True, 'binary_installed': True, 'installed': True}


def esperar_hasta(condicion, timeout=6.0, mensaje='condición'):
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.02)
    raise AssertionError(f'no se cumplió en {timeout} s: {mensaje}')


class GrabadorFalso:
    def start(self):
        pass

    def stop(self, path):
        path.write_bytes(b'RIFF-falso')
        return path


class AltavozFalso:
    def __init__(self):
        self.hablado = []
        self.paradas = 0

    def available(self):
        return True

    def speak(self, text):
        self.hablado.append(text)

    def stop(self):
        self.paradas += 1


def hacer(tmp_path, guion, respuesta='Hecho.', **extras):
    eventos, altavoz, llamadas = [], AltavozFalso(), []
    textos = list(guion)

    def responder(text, history, stop_event):
        llamadas.append(text)
        return respuesta

    controlador = VoiceChatController(
        respond_fn=responder,
        recorder_factory=GrabadorFalso,
        transcribe_fn=lambda wav, timeout=None: textos.pop(0) if textos else '',
        speaker=altavoz,
        on_event=eventos.append,
        wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=0.25,
        mic_timeout=2.0,
        stop_timeout=2.0,
        join_grace=1.0,
        **extras,
    )
    return controlador, eventos, altavoz, llamadas


def arrancar(controlador):
    assert controlador.start(models=['modelo'], voice_state=dict(VOZ_LISTA))


# ------------------------------------------------- palabra de activación
@pytest.mark.parametrize('frase,resto', [
    ('MATEO, abre Spotify', 'abre Spotify'),
    ('oye Mateo sube el volumen', 'sube el volumen'),
    ('Hey, Mateo. ¿Qué hora es?', '¿Qué hora es?'),
    ('hola mateo', ''),
    ('Matheo, abre Chrome', 'abre Chrome'),
])
def test_detectar_activacion_al_principio(frase, resto):
    assert detectar_activacion(frase) == (True, resto)


@pytest.mark.parametrize('frase', [
    'mi amigo Mateo dijo que sí',
    'abre Spotify',
    'mateos hay muchos',
    '',
])
def test_sin_activacion_no_despierta(frase):
    activado, _ = detectar_activacion(frase)
    assert activado is False


def test_turno_sin_activacion_se_descarta_sin_guardarse(tmp_path):
    """Control negativo del filtro: la conversación de fondo no llega
    al modelo, no se habla y no queda en el historial."""
    controlador, eventos, altavoz, llamadas = hacer(
        tmp_path,
        ['pon la tele más alta', 'MATEO, abre Spotify'],
        wake_word=True)
    arrancar(controlador)
    esperar_hasta(lambda: altavoz.hablado, mensaje='que responda a la orden')
    controlador.stop()
    assert llamadas == ['abre Spotify']          # sin la palabra de activación
    historial = [t['text'] for t in controlador.snapshot()['history']]
    assert 'pon la tele más alta' not in historial
    assert not any(e.get('type') == 'transcript'
                   and 'tele' in e.get('text', '') for e in eventos)


def test_estado_esperando_mientras_duerme(tmp_path):
    controlador, eventos, altavoz, llamadas = hacer(
        tmp_path, [], wake_word=True)
    arrancar(controlador)
    esperar_hasta(lambda: controlador.state == ESPERANDO,
                  mensaje='estado esperando')
    assert controlador.snapshot()['wakeWord'] is True
    assert controlador.snapshot()['awake'] is False
    controlador.stop()
    assert controlador.state == PARADO


def test_solo_mateo_confirma_y_abre_ventana(tmp_path):
    controlador, eventos, altavoz, llamadas = hacer(
        tmp_path, ['MATEO', 'abre Spotify'], wake_word=True)
    arrancar(controlador)
    esperar_hasta(lambda: len(altavoz.hablado) >= 2,
                  mensaje='«Dime» y la respuesta al seguimiento')
    controlador.stop()
    assert altavoz.hablado[0] == RESPUESTA_ACTIVACION
    # El seguimiento dentro de la ventana no repite «MATEO».
    assert llamadas == ['abre Spotify']


def test_ventana_caducada_vuelve_a_exigir_mateo(tmp_path):
    controlador, eventos, altavoz, llamadas = hacer(
        tmp_path,
        ['MATEO, abre Spotify', 'sube el volumen'],
        wake_word=True, wake_window_seconds=0.01)
    arrancar(controlador)
    esperar_hasta(lambda: llamadas == ['abre Spotify'],
                  mensaje='primera orden')
    time.sleep(1.2)  # la ventana (0,01 s) caduca de sobra
    controlador.stop()
    assert llamadas == ['abre Spotify']  # el seguimiento dormido se descartó


def test_sin_activacion_responde_a_todo(tmp_path):
    controlador, eventos, altavoz, llamadas = hacer(
        tmp_path, ['abre Spotify'], wake_word=False)
    arrancar(controlador)
    esperar_hasta(lambda: altavoz.hablado, mensaje='respuesta sin activación')
    controlador.stop()
    assert llamadas == ['abre Spotify']


# ------------------------------------------------------------ comando parar
@pytest.mark.parametrize('frase', ['para', '¡Para!', 'detente',
                                   'deja de escuchar', 'apaga el modo Jarvis'])
def test_comando_local_parar(frase):
    assert comando_local(frase) == 'parar'


@pytest.mark.parametrize('frase', ['apaga la PC', 'para el vídeo',
                                   'bloquea la PC', 'sí'])
def test_lo_delicado_no_es_comando_local(frase):
    """«Apaga la PC» pasa por la herramienta con confirmación, nunca
    por el atajo local."""
    assert comando_local(frase) is None


def test_decir_para_termina_la_sesion(tmp_path):
    controlador, eventos, altavoz, llamadas = hacer(
        tmp_path, ['MATEO, para'], wake_word=True)
    arrancar(controlador)
    esperar_hasta(lambda: not controlador.running,
                  mensaje='que la sesión pare sola')
    assert altavoz.hablado == [DESPEDIDA]
    assert llamadas == []  # el modelo ni se entera


# ------------------------------------------------------------------- saludo
def test_saludo_hablado_al_arrancar(tmp_path):
    controlador, eventos, altavoz, llamadas = hacer(
        tmp_path, [], wake_word=True, greeting=SALUDO_CON_ACTIVACION)
    arrancar(controlador)
    esperar_hasta(lambda: altavoz.hablado, mensaje='saludo')
    controlador.stop()
    assert altavoz.hablado[0] == SALUDO_CON_ACTIVACION


# ------------------------------------------------------------- texto a voz
def test_texto_para_voz_limpia_markdown_y_codigo():
    respuesta = ('## Resultado\n'
                 'Mira **esto** y [la guía](https://ejemplo.com/x):\n'
                 '```python\nprint("hola")\n```\n'
                 '- primer punto\n- segundo punto')
    hablable = texto_para_voz(respuesta)
    assert '```' not in hablable and 'print' not in hablable
    assert 'https://' not in hablable and '**' not in hablable
    assert 'Resultado' in hablable and 'primer punto' in hablable
    assert 'en pantalla' in hablable


def test_texto_para_voz_acota_respuestas_largas():
    hablable = texto_para_voz('Frase de relleno. ' * 80)
    assert len(hablable) <= 640
    assert hablable.endswith('El resto queda en pantalla.')


def test_lo_que_se_habla_va_limpio_pero_el_historial_no(tmp_path):
    controlador, eventos, altavoz, llamadas = hacer(
        tmp_path, ['MATEO, dame código'],
        respuesta='Claro:\n```python\nx = 1\n```',
        wake_word=True)
    arrancar(controlador)
    esperar_hasta(lambda: altavoz.hablado, mensaje='respuesta hablada')
    controlador.stop()
    assert '```' not in altavoz.hablado[0]
    historial = controlador.snapshot()['history']
    assert '```python' in historial[-1]['text']  # completo en pantalla


# ------------------------------------------------- herramientas por voz
def test_prompt_jarvis_exige_confirmacion_hablada():
    assert 'confirmación' in PROMPT_JARVIS
    assert 'nunca inventes esa confirmación' in PROMPT_JARVIS


def test_respond_de_voz_usa_herramientas_y_autorizacion():
    """El cableado del backend: el turno de voz observa el «sí» para la
    autorización y pasa las herramientas al motor, igual que el chat."""
    from pathlib import Path
    fuente = (Path(__file__).resolve().parents[1]
              / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    bloque = fuente.split('def _voice_chat_respond')[1].split('\n    def ')[0]
    # [1.7.33] El canal se propaga (voz por defecto, telefono si
    # viene del iPhone): nunca se fija a 'voz'.
    assert "procesar_respuesta_usuario(text, canal=canal)" in bloque
    assert 'tools=tools' in bloque and 'toolbox=toolbox' in bloque
    assert 'PROMPT_JARVIS' in bloque
    assert 'wake_word=con_activacion' in fuente
