"""Jarvis 1.7.26 paquete 1 — fluidez: streaming, barge-in, wake instantánea.

Controles negativos: el eco de la propia voz NO interrumpe, sin
palabra de activación no despierta, el extractor no corta decimales
ni abreviaturas, y sin modelo propio la wake instantánea se declara
no disponible en vez de fingir.
"""
import struct
import threading
import time

from services.jarvis import ExtractorFrasesStreaming, es_eco_de_mi_voz
from services.voice_chat import VoiceChatController
from services.wake_word import DetectorWakeWord, estado_wake_instantaneo


def esperar(condicion, timeout=6.0):
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.02)
    raise AssertionError('condición no cumplida')


# ------------------------------------------------------- extractor
def test_extractor_primera_frase_antes_de_terminar():
    e = ExtractorFrasesStreaming()
    assert e.feed('Buenos días, Mateo. Son las ') == ['Buenos días, Mateo.']
    assert e.feed('nueve en punto. ') == ['Son las nueve en punto.']
    assert e.flush() == ''


def test_extractor_no_corta_decimales_ni_abreviaturas():
    e = ExtractorFrasesStreaming()
    frases = e.feed('La CPU va al 3.5 por ciento, Sr. Mateo, y la RAM '
                    'también va bien. ')
    assert frases == ['La CPU va al 3.5 por ciento, Sr. Mateo, y la '
                      'RAM también va bien.']


def test_extractor_agrupa_frases_cortas_y_flush():
    e = ExtractorFrasesStreaming()
    assert e.feed('Vale. Hecho, Mateo, ya quedó todo listo. ') == \
        ['Vale. Hecho, Mateo, ya quedó todo listo.']
    assert e.feed('Y sin punto final') == []
    assert e.flush() == 'Y sin punto final'


# ------------------------------------------------------------- eco
def test_eco_de_la_propia_voz_no_interrumpe():
    hablado = 'Buenos días, Mateo. Tu PC está al veinte por ciento.'
    assert es_eco_de_mi_voz('tu pc está al veinte por ciento', hablado)
    assert es_eco_de_mi_voz('', hablado)


def test_orden_nueva_y_para_no_son_eco():
    hablado = 'Claro, Mateo, abro el navegador ahora mismo para ti.'
    assert not es_eco_de_mi_voz('para', hablado)
    assert not es_eco_de_mi_voz('mejor abre Spotify', hablado)
    assert not es_eco_de_mi_voz('MATEO, sube el volumen', hablado)


# ------------------------------------------------- wake instantánea
def test_sin_modelo_propio_no_finge_disponible(tmp_path):
    estado = estado_wake_instantaneo(data_dir=tmp_path)
    assert estado['disponible'] is False
    assert 'transcripción' in estado['motivo']


def test_detector_con_modelo_inyectado():
    class Modelo:
        def predict(self, entrada):
            return {'mateo': 0.9}
    d = DetectorWakeWord(modelo=Modelo())
    assert d.disponible
    assert d.feed(struct.pack('<h', 100) * 1600) is True

    class ModeloSordo:
        def predict(self, entrada):
            return {'mateo': 0.1}
    d2 = DetectorWakeWord(modelo=ModeloSordo())
    assert d2.feed(struct.pack('<h', 100) * 1600) is False


# ------------------------------------------- controlador: fakes
class GrabadorGuion:
    """Grabador que al parar escribe un WAV falso; el transcriptor
    decide el texto por orden de llamada."""
    def __init__(self):
        self.inicios = 0

    def start(self):
        self.inicios += 1

    def stop(self, path):
        path.write_bytes(b'RIFF-falso')
        return path

    def close(self):
        return True


class AltavozLento:
    def __init__(self):
        self.hablado = []
        self._suelta = threading.Event()

    def available(self):
        return True

    def speak(self, texto):
        self.hablado.append(texto)
        self._suelta.wait(timeout=5)
        self._suelta.clear()

    def stop(self):
        self._suelta.set()


def hacer(tmp_path, respond, guion, **kwargs):
    textos = list(guion)

    def transcribir(_wav, timeout=None):
        return textos.pop(0) if textos else ''

    controlador = VoiceChatController(
        respond_fn=respond,
        recorder_factory=GrabadorGuion,
        transcribe_fn=transcribir,
        speaker=kwargs.pop('speaker', AltavozLento()),
        wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=0.3, silence_seconds=0.1,
        join_grace=1.0, **kwargs)
    return controlador


def test_streaming_habla_primera_frase_mientras_genera(tmp_path):
    altavoz = AltavozLento()
    generando = threading.Event()

    def respond(texto, historial, stop, on_chunk):
        on_chunk('Primera frase de la respuesta. ')
        generando.set()
        # La generación sigue: la primera frase ya debe estar sonando.
        time.sleep(1.2)
        on_chunk('Segunda frase de la respuesta.')
        return 'Primera frase de la respuesta. Segunda frase de la respuesta.'

    c = hacer(tmp_path, respond, ['hola jarvis'], speaker=altavoz)
    assert c.start()
    try:
        esperar(lambda: altavoz.hablado)
        # Sonó la primera frase sin esperar a que termine de generar.
        assert altavoz.hablado[0] == 'Primera frase de la respuesta.'
        altavoz.stop()
        esperar(lambda: len(altavoz.hablado) >= 2)
        assert altavoz.hablado[1] == 'Segunda frase de la respuesta.'
        altavoz.stop()
    finally:
        c.stop()


def _preparar_barge(tmp_path, guion_barge):
    """Sesión con barge-in: responde largo, el usuario habla encima."""
    altavoz = AltavozLento()
    ordenes = []

    def respond(texto, historial, stop, on_chunk=None):
        ordenes.append(texto)
        if texto == 'cuéntame algo largo':
            return ('Esta es una respuesta muy larga que Jarvis está '
                    'diciendo en voz alta ahora mismo.')
        return f'Vale, hago esto: {texto}.'

    # Transcripciones: turno inicial, barge, y luego vacío.
    c = hacer(tmp_path, respond,
              ['cuéntame algo largo'] + guion_barge,
              speaker=altavoz, barge_in=True,
              barge_recorder_factory=GrabadorGuion)
    return c, altavoz, ordenes


def _disparar_barge(c):
    # Voz sostenida por encima del umbral tras la gracia inicial.
    c._barge_desde = time.monotonic() - 1.0
    chunk = struct.pack('<h', 8000) * 1600
    c._on_barge_chunk(chunk)
    c._barge_sobre_desde = time.monotonic() - 1.0
    c._on_barge_chunk(chunk)
    assert c._barge_trigger.is_set()


def test_barge_in_orden_nueva_interrumpe_y_obedece(tmp_path):
    c, altavoz, ordenes = _preparar_barge(tmp_path, ['abre Spotify'])
    assert c.start()
    try:
        esperar(lambda: altavoz.hablado)
        _disparar_barge(c)
        esperar(lambda: 'abre Spotify' in ordenes)
        esperar(lambda: any('abre Spotify' in t for t in altavoz.hablado))
        altavoz.stop()
    finally:
        c.stop()


def test_barge_in_eco_no_se_autointerrumpe(tmp_path):
    eco = 'esta es una respuesta muy larga que jarvis está diciendo'
    c, altavoz, ordenes = _preparar_barge(tmp_path, [eco])
    assert c.start()
    try:
        esperar(lambda: altavoz.hablado)
        factor_antes = c._barge_factor
        _disparar_barge(c)
        # Reanuda el mismo trozo sin monitor y sube el umbral; la
        # orden eco NO entra como turno nuevo.
        esperar(lambda: len(altavoz.hablado) >= 2)
        assert altavoz.hablado[1] == altavoz.hablado[0]
        assert c._barge_factor > factor_antes
        assert ordenes == ['cuéntame algo largo']
        altavoz.stop()
    finally:
        c.stop()


def test_barge_in_para_detiene_la_sesion(tmp_path):
    c, altavoz, ordenes = _preparar_barge(tmp_path, ['para'])
    assert c.start()
    try:
        esperar(lambda: altavoz.hablado)
        _disparar_barge(c)
        esperar(lambda: not c.running)
    finally:
        c.stop()


def test_wake_instantanea_despierta_sin_palabra_en_transcripcion(tmp_path):
    class Detector:
        disponible = True

        def feed(self, chunk):
            return True

        def reset(self):
            pass

    altavoz = AltavozLento()
    ordenes = []

    def respond(texto, historial, stop, on_chunk=None):
        ordenes.append(texto)
        return 'Hecho, Mateo.'

    c = hacer(tmp_path, respond, ['abre Spotify'], speaker=altavoz,
              wake_word=True, wake_detector=Detector())
    assert c.start()
    try:
        # Dormido: el detector oye «MATEO» en el audio crudo.
        c._on_audio_chunk(struct.pack('<h', 3000) * 1600)
        assert c._wake_instant or ordenes
        esperar(lambda: ordenes == ['abre Spotify'])
        altavoz.stop()
    finally:
        c.stop()


def test_sin_wake_ni_palabra_sigue_descartando(tmp_path):
    altavoz = AltavozLento()
    ordenes = []

    def respond(texto, historial, stop, on_chunk=None):
        ordenes.append(texto)
        return 'Hecho.'

    c = hacer(tmp_path, respond, ['conversación de fondo'],
              speaker=altavoz, wake_word=True)
    assert c.start()
    try:
        time.sleep(1.0)
        assert ordenes == []
        assert c.snapshot()['history'] == []
    finally:
        c.stop()


def test_cableado_webstudio_1726():
    """El backend conecta streaming, barge-in, ojos, multimedia y
    telemetría; la captura de ojos se borra en finally."""
    from pathlib import Path
    fuente = Path('ui/webstudio.py').read_text(encoding='utf-8')
    assert 'barge_in=True' in fuente
    assert 'on_chunk if on_chunk is not None' in fuente
    assert 'detectar_pregunta_visual' in fuente
    assert 'borrar_captura(captura)' in fuente
    assert 'detectar_multimedia' in fuente
    assert "snapshot['telemetry']" in fuente
    assert "snapshot['visionReady']" in fuente
