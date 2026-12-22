"""Modo conversación por voz continuo — [1.6.0 capacidad 2].

Todo con mocks: sin micrófono real, sin modelo, sin whisper.cpp ni
pyttsx3. Lo que se comprueba es el contrato del controlador: máquina de
estados, ciclo escuchar → transcribir → responder → hablar → escuchar,
parada limpia (Parar/Esc), interrupción mientras habla, una sola
grabación a la vez, timeouts y mensajes claros cuando falta algo.
"""
import threading
import time

import pytest

from services.voice import VoiceInputError
from services.voice_chat import (
    ESCUCHANDO,
    HABLANDO,
    PARADO,
    PENSANDO,
    TRANSCRIBIENDO,
    ConfiguredSpeaker,
    VoiceChatController,
    _run_with_timeout,
    check_requirements,
)

VOZ_LISTA = {'ready': True, 'binary_installed': True, 'installed': True}
VOZ_SIN_MOTOR = {'ready': False, 'binary_installed': False, 'installed': False}
VOZ_SIN_MODELO = {'ready': False, 'binary_installed': True, 'installed': False}


def esperar_hasta(condicion, timeout=5.0, mensaje='condición'):
    """Espera a que `condicion()` sea verdad, o falla con lo último visto."""
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.02)
    raise AssertionError(f'no se cumplió en {timeout} s: {mensaje}')


# ------------------------------------------------------------------- fakes
class GrabadorFalso:
    """Grabador con QAudioSource mockeado. Lleva la cuenta de grabaciones
    simultáneas: si el controlador abriera dos a la vez, `max_activas`
    pasaría de 1 y el test lo caza."""
    activas = 0
    max_activas = 0
    _lock = threading.Lock()

    def __init__(self, falla_inicio=None, falla_parada=None):
        self.falla_inicio = falla_inicio
        self.falla_parada = falla_parada
        self.inicios = 0
        self.paradas = 0

    def start(self):
        if self.falla_inicio is not None:
            raise self.falla_inicio
        with GrabadorFalso._lock:
            GrabadorFalso.activas += 1
            GrabadorFalso.max_activas = max(GrabadorFalso.max_activas,
                                            GrabadorFalso.activas)
        self.inicios += 1

    def stop(self, path):
        if self.falla_parada is not None:
            raise self.falla_parada
        with GrabadorFalso._lock:
            GrabadorFalso.activas = max(0, GrabadorFalso.activas - 1)
        self.paradas += 1
        path.write_bytes(b'RIFF-falso')
        return path


class GrabadorLento:
    """Micrófono que no responde: `start()` no vuelve nunca a tiempo."""

    def start(self):
        time.sleep(30)

    def stop(self, path):
        return path


class AltavozFalso:
    """Altavoz mockeado. Con `bloqueante=True`, `speak()` no vuelve hasta
    que alguien llame a `stop()` (o a `liberar()`), como un TTS real que
    está sonando."""

    def __init__(self, bloqueante=False, disponible=True):
        self.bloqueante = bloqueante
        self.disponible = disponible
        self.hablado = []
        self.paradas = 0
        self._suelta = threading.Event()

    def available(self):
        return self.disponible

    def speak(self, text):
        self.hablado.append(text)
        if self.bloqueante:
            self._suelta.wait(timeout=10)

    def stop(self):
        self.paradas += 1
        self._suelta.set()

    def liberar(self):
        self._suelta.set()


class TranscriptorFalso:
    """Devuelve los textos del guion en orden; agotado el guion, '' (turno
    vacío, que no genera respuesta y vuelve a escuchar)."""

    def __init__(self, guion):
        self.guion = list(guion)
        self.llamadas = []
        self.timeouts = []

    def __call__(self, wav, timeout=None):
        self.llamadas.append(str(wav))
        self.timeouts.append(timeout)
        return self.guion.pop(0) if self.guion else ''


class RespondedorFalso:
    """Responde siempre lo mismo; guarda con qué le llamaron."""

    def __init__(self, respuesta='Claro, vamos por partes.', falla=None):
        self.respuesta = respuesta
        self.falla = falla
        self.llamadas = []

    def __call__(self, text, history, stop_event):
        self.llamadas.append((text, list(history), stop_event))
        if self.falla is not None:
            raise self.falla
        return self.respuesta


def hacer_controlador(tmp_path, guion=('hola mateo',), respuesta='Claro, vamos por partes.',
                      bloqueante=False, disponible=True, max_listen_seconds=0.3, **extras):
    """Controlador con todo mockeado y turnos cortos (0,3 s de escucha)."""
    eventos = []
    grabadores = []
    altavoz = AltavozFalso(bloqueante=bloqueante, disponible=disponible)
    transcriptor = TranscriptorFalso(guion)
    respondedor = RespondedorFalso(respuesta)

    def fabrica_grabador():
        grabador = GrabadorFalso()
        grabadores.append(grabador)
        return grabador

    controlador = VoiceChatController(
        respond_fn=respondedor,
        recorder_factory=fabrica_grabador,
        transcribe_fn=transcriptor,
        speaker=altavoz,
        on_event=eventos.append,
        wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=max_listen_seconds,
        mic_timeout=2.0,
        stop_timeout=2.0,
        join_grace=1.0,
        **extras,
    )
    return controlador, eventos, grabadores, altavoz, transcriptor, respondedor


def estados_vistos(eventos):
    return [e['state'] for e in eventos if e.get('type') == 'state']


def es_subsecuencia(aguja, pajar):
    """`aguja` aparece en orden dentro de `pajar` (no hace falta contigua)."""
    indice = 0
    for elemento in pajar:
        if indice < len(aguja) and elemento == aguja[indice]:
            indice += 1
    return indice == len(aguja)


@pytest.fixture(autouse=True)
def _reiniciar_contador_grabador():
    GrabadorFalso.activas = 0
    GrabadorFalso.max_activas = 0
    yield
    GrabadorFalso.activas = 0
    GrabadorFalso.max_activas = 0


# -------------------------------------------------------------- requisitos
def test_check_requirements_con_todo_listo_no_falta_nada():
    assert check_requirements(['modelo-general'], VOZ_LISTA) == []


def test_check_requirements_sin_modelo_de_texto():
    faltas = check_requirements([], VOZ_LISTA)
    assert [f['code'] for f in faltas] == ['sin_modelo']
    assert 'Modelo' in faltas[0]['message'] or 'modelo' in faltas[0]['message']
    assert faltas[0]['installable'] is False


def test_check_requirements_sin_motor_de_voz():
    faltas = check_requirements(['modelo-general'], VOZ_SIN_MOTOR)
    assert [f['code'] for f in faltas] == ['sin_motor_ni_modelo_voz']
    assert 'whisper.cpp' in faltas[0]['message']
    assert faltas[0]['installable'] is True


def test_check_requirements_sin_modelo_de_voz():
    faltas = check_requirements(['modelo-general'], VOZ_SIN_MODELO)
    assert [f['code'] for f in faltas] == ['sin_modelo_voz']
    assert '74 MB' in faltas[0]['message']
    assert faltas[0]['installable'] is True


def test_check_requirements_acumula_varias_faltas():
    faltas = check_requirements([], VOZ_SIN_MOTOR)
    assert [f['code'] for f in faltas] == ['sin_modelo', 'sin_motor_ni_modelo_voz']


# ------------------------------------------------------------ estado inicial
def test_estado_inicial_parado_snapshot_vacio(tmp_path):
    controlador, _, _, _, _, _ = hacer_controlador(tmp_path)
    assert controlador.state == PARADO
    assert controlador.running is False
    assert controlador.snapshot() == {
        'state': PARADO, 'partial': '', 'history': [], 'error': '',
        # [1.7.24 Jarvis] activación por voz en el snapshot.
        'wakeWord': False, 'awake': True,
        # [1.7.25 Jarvis] nivel real de micrófono para el aro.
        'micLevel': 0.0, 'speechHeard': False,
        # [1.7.26 Jarvis] barge-in y activación instantánea en el HUD.
        'bargeIn': False, 'wakeInstant': False,
    }


def test_stop_en_reposo_es_idempotente_y_no_falla(tmp_path):
    controlador, _, _, _, _, _ = hacer_controlador(tmp_path)
    assert controlador.stop() is True
    assert controlador.stop() is True
    assert controlador.state == PARADO


def test_interrupt_speech_en_reposo_no_hace_nada(tmp_path):
    controlador, _, _, _, _, _ = hacer_controlador(tmp_path)
    assert controlador.interrupt_speech() is False


# -------------------------------------------------------------------- ciclo
def test_ciclo_completo_y_parar_limpio(tmp_path):
    controlador, eventos, grabadores, altavoz, transcriptor, _ = hacer_controlador(tmp_path)
    assert controlador.start(models=['modelo-general'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: len(altavoz.hablado) >= 1, mensaje='que hable la respuesta')
    # Esperar a que el ciclo vuelva a escuchar ANTES de parar: si se para
    # justo al empezar a hablar, el segundo ESCUCHANDO no llega a emitirse
    # y la comprobación de la secuencia sería una carrera, no un fallo.
    esperar_hasta(lambda: controlador.state == ESCUCHANDO
                  and controlador.snapshot()['history'],
                  mensaje='que el ciclo vuelva a escuchar')
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare el ciclo')
    assert controlador.state == PARADO

    # La máquina pasó por todos los estados en orden.
    vistos = estados_vistos(eventos)
    assert es_subsecuencia(
        [ESCUCHANDO, TRANSCRIBIENDO, PENSANDO, HABLANDO, ESCUCHANDO], vistos), vistos
    # El turno quedó en el historial corto y la respuesta se habló.
    historial = controlador.snapshot()['history']
    assert historial == [{'role': 'user', 'text': 'hola mateo'},
                         {'role': 'assistant', 'text': 'Claro, vamos por partes.'}]
    assert controlador.snapshot()['partial'] == 'hola mateo'
    assert altavoz.hablado == ['Claro, vamos por partes.']
    # La transcripción recibió su timeout.
    assert transcriptor.timeouts and transcriptor.timeouts[0] == 120
    # Una sola grabación a la vez y ninguna abierta al parar.
    assert GrabadorFalso.max_activas == 1
    assert sum(g.inicios for g in grabadores) == sum(g.paradas for g in grabadores)
    # Tras parar, no se generan más turnos.
    turnos_al_parar = len(controlador.snapshot()['history'])
    time.sleep(0.5)
    assert len(controlador.snapshot()['history']) == turnos_al_parar


def test_start_dos_veces_no_duplica_el_ciclo(tmp_path):
    controlador, _, grabadores, _, _, _ = hacer_controlador(tmp_path)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is False
    esperar_hasta(lambda: len(grabadores) >= 1, mensaje='que empiece a grabar')
    time.sleep(0.4)
    assert GrabadorFalso.max_activas == 1
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')


def test_parar_mientras_habla_detiene_la_voz_y_el_ciclo(tmp_path):
    controlador, _, _, altavoz, _, _ = hacer_controlador(
        tmp_path, bloqueante=True)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.state == HABLANDO, mensaje='que empiece a hablar')
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare el ciclo')
    assert controlador.state == PARADO
    assert altavoz.paradas >= 1  # la voz que sonaba se detuvo


def test_interrumpir_mientras_habla_vuelve_a_escuchar(tmp_path):
    controlador, eventos, _, altavoz, _, _ = hacer_controlador(
        tmp_path, bloqueante=True)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.state == HABLANDO, mensaje='que empiece a hablar')
    assert controlador.interrupt_speech() is True
    assert altavoz.paradas >= 1
    esperar_hasta(lambda: controlador.state == ESCUCHANDO, mensaje='que vuelva a escuchar')
    assert controlador.running is True  # la sesión sigue: no se paró
    assert controlador.state != PARADO
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')


def test_parar_en_escucha_descarta_el_turno_sin_transcribir(tmp_path):
    controlador, _, _, _, transcriptor, _ = hacer_controlador(
        tmp_path, max_listen_seconds=5.0)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.state == ESCUCHANDO, mensaje='que escuche')
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')
    assert transcriptor.llamadas == []
    assert controlador.snapshot()['history'] == []


# ------------------------------------------------------- cuando falta algo
def test_sin_modelo_no_arranca_y_no_graba(tmp_path):
    controlador, eventos, grabadores, _, _, _ = hacer_controlador(tmp_path)
    assert controlador.start(models=[], voice_state=dict(VOZ_LISTA)) is False
    assert grabadores == []
    assert controlador.state == PARADO
    errores = [e for e in eventos if e.get('type') == 'error']
    assert errores and errores[0]['fatal'] is True
    assert 'modelo de texto' in errores[0]['message']


def test_sin_motor_de_voz_no_arranca(tmp_path):
    controlador, eventos, grabadores, _, _, _ = hacer_controlador(tmp_path)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_SIN_MOTOR)) is False
    assert grabadores == []
    errores = [e for e in eventos if e.get('type') == 'error']
    assert errores and 'whisper.cpp' in errores[0]['message']
    assert errores[0].get('missing')[0]['code'] == 'sin_motor_ni_modelo_voz'


def test_sin_respond_fn_no_arranca(tmp_path):
    controlador = VoiceChatController(
        respond_fn=None, wav_path=tmp_path / 'turno.wav')
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is False
    assert controlador.state == PARADO


def test_sin_microfono_error_claro_y_para(tmp_path):
    eventos = []

    def fabrica():
        raise VoiceInputError('No se encontró ningún micrófono en este equipo.')

    controlador = VoiceChatController(
        respond_fn=RespondedorFalso(), recorder_factory=fabrica,
        transcribe_fn=TranscriptorFalso(('hola',)), speaker=AltavozFalso(),
        on_event=eventos.append, wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=0.3)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare tras el error')
    assert controlador.state == PARADO
    errores = [e for e in eventos if e.get('type') == 'error']
    assert errores and 'micrófono' in errores[0]['message']
    assert errores[0]['fatal'] is True


def test_microfono_que_no_responde_aborta_por_timeout(tmp_path):
    eventos = []
    controlador = VoiceChatController(
        respond_fn=RespondedorFalso(), recorder_factory=GrabadorLento,
        transcribe_fn=TranscriptorFalso(('hola',)), speaker=AltavozFalso(),
        on_event=eventos.append, wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=0.3, mic_timeout=0.5)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que aborte por timeout del micrófono')
    errores = [e for e in eventos if e.get('type') == 'error']
    assert errores and 'no respondió' in errores[0]['message']


def test_turno_vacio_no_es_fatal_vuelve_a_escuchar(tmp_path):
    controlador, eventos, _, altavoz, _, _ = hacer_controlador(
        tmp_path, guion=('', 'hola de nuevo'))
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: len(altavoz.hablado) >= 1, mensaje='que hable tras el turno vacío')
    avisos = [e for e in eventos if e.get('type') == 'notice']
    assert avisos  # el turno vacío se avisó y se siguió escuchando
    assert controlador.running is True
    assert controlador.snapshot()['history'][0] == {'role': 'user', 'text': 'hola de nuevo'}
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')


def test_error_del_modelo_para_sin_bucle_infinito(tmp_path):
    controlador, eventos, _, _, _, respondedor = hacer_controlador(
        tmp_path, respuesta='nunca')
    respondedor.falla = RuntimeError('El motor local no responde.')
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare tras el error')
    assert controlador.state == PARADO
    assert len(respondedor.llamadas) == 1  # un intento, no reintentos en bucle
    errores = [e for e in eventos if e.get('type') == 'error']
    assert errores and 'no responde' in errores[0]['message']


def test_sin_altavoz_la_conversacion_sigue_por_texto(tmp_path):
    controlador, eventos, _, altavoz, _, _ = hacer_controlador(
        tmp_path, disponible=False)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.snapshot()['history'], mensaje='que haya turno')
    assert altavoz.hablado == []
    # El aviso de "sin voz" lo emite `_speak`, que corre DESPUÉS del turno:
    # hay que esperarlo, no leer los eventos justo al aparecer el historial.
    esperar_hasta(
        lambda: any(e.get('type') == 'notice' and 'voz de respuesta no está disponible' in e.get('message', '')
                    for e in eventos),
        mensaje='que avise que no hay voz de respuesta')
    assert controlador.running is True  # no se rompe: sigue por texto
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')


# ------------------------------------------------------------- historial
def test_historial_corto_se_recorta_a_max_turns(tmp_path):
    guion = [f'pregunta {i}' for i in range(6)]
    controlador, eventos, _, _, _, _ = hacer_controlador(
        tmp_path, guion=guion, max_turns=2)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(
        lambda: len([e for e in eventos if e.get('type') == 'turn']) >= 4,
        timeout=8.0, mensaje='que haya 4 turnos')
    historial = controlador.snapshot()['history']
    assert len(historial) == 4  # 2 turnos = 4 mensajes
    assert historial[0] == {'role': 'user', 'text': 'pregunta 2'}
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')


def test_respond_recibe_el_historial_previo(tmp_path):
    controlador, _, _, _, _, respondedor = hacer_controlador(
        tmp_path, guion=('primera', 'segunda'))
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: len(respondedor.llamadas) >= 2, mensaje='dos respuestas')
    segunda = respondedor.llamadas[1]
    assert segunda[0] == 'segunda'
    assert {'role': 'user', 'text': 'primera'} in segunda[1]
    assert {'role': 'assistant', 'text': 'Claro, vamos por partes.'} in segunda[1]
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')


# -------------------------------------------------------------- utilidades
def test_run_with_timeout_rapido_lento_y_error():
    ok, resultado = _run_with_timeout(lambda: 42, timeout=2.0, what='prueba')
    assert (ok, resultado) == (True, 42)
    ok, error = _run_with_timeout(lambda: time.sleep(5), timeout=0.2, what='lento')
    assert ok is False
    assert isinstance(error, TimeoutError) and 'no respondió' in str(error)

    def falla():
        raise ValueError('fallo de prueba')

    ok, error = _run_with_timeout(falla, timeout=2.0, what='prueba')
    assert ok is False
    assert isinstance(error, ValueError)


# --------------------------------------------------- altavoz configurado
class _VozFalsa:
    """pyttsx3 mockeado: `Voice.get()` devuelve siempre esta instancia."""

    def __init__(self):
        self.hablado = []
        self.paradas = 0
        self.disponible = True

    def is_available(self):
        return self.disponible

    def speak(self, text):
        self.hablado.append(text)

    def stop(self):
        self.paradas += 1


class _ClaseVozFalsa:
    instancia = None

    @classmethod
    def get(cls):
        if cls.instancia is None:
            cls.instancia = _VozFalsa()
        return cls.instancia


def test_altavoz_usa_piper_si_esta_elegida_e_instalada(monkeypatch):
    import services.voice_chat as vc

    hablado_piper = []
    paradas_piper = []
    monkeypatch.setattr(vc, 'speak_piper', lambda texto: hablado_piper.append(texto))
    monkeypatch.setattr(vc, 'stop_piper', lambda: paradas_piper.append(True))
    monkeypatch.setattr(vc, 'piper_status', lambda: {'ready': True})
    altavoz = ConfiguredSpeaker(engine_fn=lambda: 'piper')
    assert altavoz.available() is True
    altavoz.speak('Hola, ¿qué tal?')
    assert hablado_piper == ['Hola, ¿qué tal?']
    altavoz.stop()
    assert paradas_piper == [True]


def test_altavoz_cae_a_sapi_si_piper_falla(monkeypatch):
    import services.voice_chat as vc

    def piper_rota(_texto):
        raise RuntimeError('Piper no está instalado.')

    monkeypatch.setattr(vc, 'speak_piper', piper_rota)
    monkeypatch.setattr(vc, 'stop_piper', lambda: None)
    monkeypatch.setattr(vc, 'piper_status', lambda: {'ready': True})
    _ClaseVozFalsa.instancia = _VozFalsa()
    monkeypatch.setattr(vc, 'Voice', _ClaseVozFalsa)
    altavoz = ConfiguredSpeaker(engine_fn=lambda: 'piper')
    altavoz.speak('Hola de nuevo')
    # Piper falló: la respuesta salió por SAPI5 en vez de perderse.
    assert _ClaseVozFalsa.instancia.hablado == ['Hola de nuevo']


def test_altavoz_usa_sapi_cuando_no_hay_piper_elegida(monkeypatch):
    import services.voice_chat as vc

    llamadas_piper = []
    monkeypatch.setattr(vc, 'speak_piper', lambda texto: llamadas_piper.append(texto))
    monkeypatch.setattr(vc, 'piper_status', lambda: {'ready': True})
    _ClaseVozFalsa.instancia = _VozFalsa()
    monkeypatch.setattr(vc, 'Voice', _ClaseVozFalsa)
    altavoz = ConfiguredSpeaker(engine_fn=lambda: 'sapi')
    assert altavoz.available() is True
    altavoz.speak('Hola por SAPI5')
    assert llamadas_piper == []
    assert _ClaseVozFalsa.instancia.hablado == ['Hola por SAPI5']


def test_altavoz_piper_no_lista_no_esta_disponible(monkeypatch):
    import services.voice_chat as vc

    monkeypatch.setattr(vc, 'piper_status', lambda: {'ready': False})
    altavoz = ConfiguredSpeaker(engine_fn=lambda: 'piper')
    assert altavoz.available() is False


# ------------------------------------------- hilo viejo tras reiniciar rápido
def test_hilo_viejo_no_pisa_la_sesion_nueva_tras_reiniciar(tmp_path):
    """Regresión: micrófono que no responde, parar y reiniciar rápido. El
    hilo viejo termina tarde (timeout del micrófono) y no debe poner en
    PARADO la sesión nueva ni enseñar su error como si fuera de ahora."""
    eventos = []
    cola_grabadores = [GrabadorLento(), GrabadorFalso()]
    transcriptor = TranscriptorFalso(('hola',))
    respondedor = RespondedorFalso()

    controlador = VoiceChatController(
        respond_fn=respondedor,
        recorder_factory=lambda: cola_grabadores.pop(0),
        transcribe_fn=transcriptor,
        speaker=AltavozFalso(),
        on_event=eventos.append,
        wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=5.0,
        mic_timeout=3.0,
        stop_timeout=2.0,
        join_grace=0.2,
    )
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    time.sleep(0.1)  # el hilo viejo está atascado abriendo el micrófono
    controlador.stop()
    # Reinicio inmediato, con grabador bueno: la sesión nueva escucha.
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.state == ESCUCHANDO, mensaje='que escuche la sesión nueva')
    # El hilo viejo termina a los ~3 s (timeout del micrófono): la sesión
    # nueva tiene que seguir en marcha y sin su error.
    time.sleep(3.5)
    assert controlador.running is True
    assert controlador.state != PARADO
    errores_viejos = [e for e in eventos
                      if e.get('type') == 'error' and 'no respondió' in e.get('message', '')]
    assert errores_viejos == []
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')


# ------------------------------------------------- detección de fin de frase
def test_on_audio_chunk_silencio_no_es_voz_y_fuerte_si(tmp_path):
    controlador, _, _, _, _, _ = hacer_controlador(tmp_path)
    assert controlador._speech_heard is False
    controlador._on_audio_chunk(b'\x00\x00' * 1000)  # silencio
    assert controlador._speech_heard is False
    controlador._on_audio_chunk(b'\x00\x10' * 1000)  # muestras a 4096
    assert controlador._speech_heard is True


def test_turno_se_cierra_por_silencio_sin_esperar_el_maximo(tmp_path):
    """El grabador simula una frase al empezar y luego silencio: el turno
    tiene que transcribirse a los ~0,3 s de silencio, no a los 10 s del
    máximo. Sin esto, hablar 3 s obligaba a esperar 30 s por respuesta."""
    eventos = []
    transcriptor = TranscriptorFalso(('hola',))
    respondedor = RespondedorFalso()

    class GrabadorConVoz(GrabadorFalso):
        def __init__(self, on_chunk):
            super().__init__()
            self._on_chunk = on_chunk

        def start(self):
            super().start()
            # La frase llega DESPUÉS de abrir el micrófono, como en uso
            # real (Qt emite readyRead de forma asíncrona): si llegara
            # dentro de start(), el reseteo de flags del turno la borraría.
            threading.Thread(target=self._frase, daemon=True).start()

        def _frase(self):
            time.sleep(0.1)
            self._on_chunk(b'\x00\x10' * 2000)  # frase fuerte al empezar

    controlador = VoiceChatController(
        respond_fn=respondedor,
        recorder_factory=lambda: GrabadorConVoz(controlador._on_audio_chunk),
        transcribe_fn=transcriptor,
        speaker=AltavozFalso(),
        on_event=eventos.append,
        wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=10.0,
        silence_seconds=0.3,
        join_grace=1.0,
    )
    inicio = time.monotonic()
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: len(transcriptor.llamadas) >= 1, timeout=5.0,
                  mensaje='que el turno se cierre por silencio')
    assert time.monotonic() - inicio < 5.0  # muy por debajo del máximo (10 s)
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')


def test_sin_voz_el_turno_espera_el_maximo(tmp_path):
    """Sin trozos de audio (el grabador no avisa), el silencio no cierra
    el turno: se espera el máximo y luego se transcribe (vacío) y se sigue
    escuchando. Es el comportamiento anterior, conservado como respaldo."""
    controlador, eventos, _, _, transcriptor, _ = hacer_controlador(
        tmp_path, guion=('',), max_listen_seconds=0.3, silence_seconds=0.1)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: len(transcriptor.llamadas) >= 1, timeout=5.0,
                  mensaje='que se transcriba al llegar el máximo')
    assert controlador.running is True
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')

# ------------------------------------------------- A-08: timeout no deja el mic abierto
class GrabadorQueAbreTarde:
    """`start()` tarda más que el timeout y abre el micrófono DESPUÉS:
    sin cierre defensivo, el micrófono quedaría abierto con la sesión
    ya terminada. `stop()` lo cierra y cuenta los cierres. La segunda
    vez abre rápido, para que la sesión de después del cierre arranque."""

    def __init__(self, retardo=0.6):
        self.retardo = retardo
        self.abierto = False
        self.cierres = 0
        self._lock = threading.Lock()
        self._primera_vez = True

    def start(self):
        if self._primera_vez:
            self._primera_vez = False
            time.sleep(self.retardo)
        with self._lock:
            self.abierto = True

    def stop(self, path):
        with self._lock:
            self.cierres += 1
            self.abierto = False
        return path


class GrabadorQueNoPara:
    """`stop()` tarda más que el timeout: la grabación puede seguir
    abierta cuando el turno se aborta. La segunda parada es rápida."""

    def __init__(self, retardo=0.8):
        self.retardo = retardo
        self.abierto = False
        self.cierres = 0
        self._lock = threading.Lock()
        self._primera_vez = True

    def start(self):
        with self._lock:
            self.abierto = True

    def stop(self, path):
        if self._primera_vez:
            self._primera_vez = False
            time.sleep(self.retardo)
        with self._lock:
            self.cierres += 1
            self.abierto = False
        return path


def test_timeout_al_abrir_cierra_el_microfono_y_bloquea_reinicio(tmp_path):
    """A-08: si `start()` supera el timeout, el micrófono queda cerrado
    (cierre defensivo, también si se abre tarde) y no se puede iniciar
    otra grabación hasta confirmar el cierre."""
    grabador = GrabadorQueAbreTarde(retardo=0.6)
    eventos = []
    transcriptor = TranscriptorFalso(('hola',))
    controlador = VoiceChatController(
        respond_fn=RespondedorFalso(),
        recorder_factory=lambda: grabador,
        transcribe_fn=transcriptor,
        speaker=AltavozFalso(),
        on_event=eventos.append,
        wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=0.3,
        mic_timeout=0.2,
        stop_timeout=2.0,
        join_grace=0.2,
    )
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que aborte por timeout del micrófono')
    # El cierre defensivo se intentó al vencer el timeout.
    assert grabador.cierres >= 1
    # El hilo viejo sigue vivo (abre a los 0,6 s): no se puede reiniciar.
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is False
    assert 'micrófono' in controlador.snapshot()['error'].lower()
    # Cuando el hilo viejo termina, el segundo cierre lo deja cerrado y
    # ya se puede volver a arrancar.
    esperar_hasta(
        lambda: controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True,
        timeout=5.0, mensaje='que se pueda reiniciar tras el cierre')
    assert grabador.cierres >= 2  # el cierre defensivo llegó dos veces
    # La sesión nueva completa un turno: el micrófono se abrió y se
    # cerró limpio al terminar el turno.
    esperar_hasta(lambda: len(transcriptor.llamadas) >= 1, timeout=5.0,
                  mensaje='que la sesión nueva complete un turno')
    # Y al parar limpio, el micrófono queda cerrado (no en el turno
    # siguiente, que ya estaría grabando otra vez).
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')
    assert grabador.abierto is False


def test_timeout_al_parar_cierra_el_microfono_y_bloquea_reinicio(tmp_path):
    """A-08: si `stop()` supera el timeout, tampoco se reinicia hasta
    confirmar el cierre, y el micrófono queda cerrado."""
    grabador = GrabadorQueNoPara(retardo=0.8)
    eventos = []
    transcriptor = TranscriptorFalso(('hola',))
    controlador = VoiceChatController(
        respond_fn=RespondedorFalso(),
        recorder_factory=lambda: grabador,
        transcribe_fn=transcriptor,
        speaker=AltavozFalso(),
        on_event=eventos.append,
        wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=0.3,
        mic_timeout=2.0,
        stop_timeout=0.2,
        join_grace=0.2,
    )
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que aborte por timeout al parar')
    # El cierre defensivo se intentó al vencer el timeout.
    assert grabador.cierres >= 1
    # El hilo viejo sigue parando (0,8 s): no se puede reiniciar.
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is False
    esperar_hasta(
        lambda: controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True,
        timeout=5.0, mensaje='que se pueda reiniciar tras el cierre')
    # La sesión nueva completa un turno y al parar limpio el micrófono
    # queda cerrado (no en el turno siguiente, que ya estaría grabando
    # otra vez).
    esperar_hasta(lambda: len(transcriptor.llamadas) >= 1, timeout=5.0,
                  mensaje='que la sesión nueva complete un turno')
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')
    assert grabador.abierto is False


def test_run_with_timeout_llama_al_cierre_defensivo_al_vencer():
    """A-08: `_run_with_timeout` llama a `cancel` al vencer el tiempo y
    otra vez si la operación termina tarde."""
    cierres = []
    listo = threading.Event()
    ok, error = _run_with_timeout(lambda: time.sleep(0.6), timeout=0.2,
                                  what='lento', cancel=lambda: cierres.append(1),
                                  done=listo)
    assert ok is False
    assert isinstance(error, TimeoutError)
    assert len(cierres) == 1  # el cierre del momento del timeout
    assert listo.wait(timeout=5.0)  # el hilo termina de verdad
    assert len(cierres) == 2  # y el segundo cierre, al terminar tarde
