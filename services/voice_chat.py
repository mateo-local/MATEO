"""Modo conversación por voz continuo — [1.6.0 capacidad 2].

Ciclo: micrófono → transcripción local con Whisper (reutiliza
`services/voice.py`) → respuesta del modelo local → respuesta hablada →
vuelve a escuchar. Todo en local, sin internet.

Máquina de estados (siempre uno solo, visible en la interfaz):

    parado → escuchando → transcribiendo → pensando → hablando → escuchando …

`parado` es el estado inicial y final. `transcribiendo` es la fase entre
que se para la grabación y llega el texto: Whisper es por lotes, así que no
hay transcripción parcial en streaming; lo que la interfaz enseña como
"transcripción parcial" es el último texto transcrito de la turno en curso.

Voz de respuesta: la que esté configurada en Ajustes (`tts_engine`):
Piper (voz natural en español de México, capacidad 1 de 1.6.0) si está
elegida e instalada, y SAPI5 (pyttsx3) en cualquier otro caso. Si Piper
falla al hablar, se cae a SAPI5 igual que el botón «Escuchar», y si no hay
altavoz la conversación sigue por texto. El altavoz es un protocolo
inyectable —cualquier objeto con `speak(text)`, `stop()` y `available()`—,
así que se puede probar sin binarios y cambiar de motor sin tocar el
controlador.

Parada limpia (el punto delicado del modo):

* `stop()` termina la sesión: pone el evento de parada, detiene el altavoz
  y el hilo del ciclo sale en el siguiente punto de control. Es idempotente
  y se puede llamar desde cualquier hilo (botón Parar, tecla Esc, cierre).
* `interrupt_speech()` solo detiene la respuesta hablada y vuelve a
  escuchar: la sesión sigue. Es lo que pasa si el usuario interrumpe
  mientras MATEO habla.
* Nunca hay dos grabaciones a la vez: `start()` con el ciclo en marcha es
  un no-op (devuelve False) y la grabación se abre y se cierra en el mismo
  hilo del ciclo.
* Timeouts: abrir el micrófono y parar la grabación van con timeout
  (`mic_timeout`, `stop_timeout`); si el micrófono no responde, el modo
  explica qué pasó y se para en vez de colgarse. La transcripción también
  lleva su timeout. Y si el timeout deja el
  hilo a medias (A-08), se intenta el cierre defensivo del grabador —en
  el momento del timeout y otra vez si la operación termina tarde— y no
  se arranca otra sesión hasta confirmar que el micrófono se cerró.
  [1.6.8] "Confirmar" es literal: el cierre defensivo devuelve True
  solo si `close()` del grabador lo confirma (o `stop()` si no tiene
  `close()`), y `start()` exige además que el hilo abandonado
  terminara. Un cierre fallido deja la sesión bloqueada y reporta el
  error; nunca se afirma que el micrófono está cerrado sin esa
  confirmación.
* Turnos: el grabador avisa con cada trozo de audio (`on_chunk`) y el
  controlador mide su energía: cuando se oyó voz y luego hay `silence_seconds`
  de silencio, el turno se cierra y se transcribe —sin esperar el máximo—.
  Sin detección de voz (o si el grabador no avisa), el turno dura como
  máximo `max_listen_seconds`. Es energía RMS simple, sin librerías: el
  ruido de fondo queda muy por debajo del umbral y la voz muy por encima.
* Si un turno sale vacío ("no se reconoció nada") no es fatal: se avisa y
  se vuelve a escuchar. Si falla el modelo al responder, la sesión se para
  con el error en pantalla en vez de reintentar en bucle.

Sin nada instalado el modo no se rompe: `check_requirements()` dice qué
falta (modelo de texto, motor de voz, modelo de voz) con mensajes claros
y `start()` se niega a arrancar. Sin altavoz de respuesta la conversación
sigue por texto y se avisa una sola vez por sesión.
"""
from __future__ import annotations

import array
import inspect
import logging
import queue
import math
import threading
import time
from pathlib import Path

from core.config import DATA
from services.jarvis import (DESPEDIDA, RESPUESTA_ACTIVACION, comando_local,
                             detectar_activacion, dividir_en_frases,
                             es_eco_de_mi_voz, texto_para_voz,
                             ExtractorFrasesStreaming)
from services.piper_tts import piper_status, speak_piper, stop as stop_piper
from services.voice import Voice, VoiceRecorder, transcribe, voice_status

_log = logging.getLogger(__name__)

# Estados. Son cadenas (no Enum) para que viajen tal cual por JSON al puente.
PARADO = 'parado'
# [1.7.24 Jarvis] Con palabra de activación, «esperando» es escuchar sin
# responder: solo un turno que empieza por «MATEO» despierta la sesión.
ESPERANDO = 'esperando'
ESCUCHANDO = 'escuchando'
TRANSCRIBIENDO = 'transcribiendo'
PENSANDO = 'pensando'
HABLANDO = 'hablando'
ESTADOS = (PARADO, ESPERANDO, ESCUCHANDO, TRANSCRIBIENDO, PENSANDO, HABLANDO)
# [1.7.24 Jarvis] Ventana tras despertar en la que se aceptan órdenes de
# seguimiento sin repetir «MATEO» (confirmar un «sí», corregir, etc.).
DEFAULT_WAKE_WINDOW_SECONDS = 45.0
# Centinelas internos de `_listen_turn` (nunca llegan al modelo ni al
# historial): activación sin orden y comando local de parar.
_SOLO_ACTIVACION = '\x00jarvis-dime'
_PARAR_POR_VOZ = '\x00jarvis-parar'

# Turnos que se guardan en el historial corto (ida y vuelta cuentan como uno).
MAX_TURNS = 10
# Turno de escucha: sin detección de voz en el grabador actual, cada turno
# dura como máximo esto; el usuario también puede parar la sesión en
# cualquier momento. 30 s es suficiente para una frase larga sin dejar el
# micrófono abierto indefinidamente si nadie habla. En la práctica el turno
# se cierra antes: `silence_seconds` de silencio después de oír voz.
DEFAULT_MAX_LISTEN_SECONDS = 30.0
# Silencio tras la voz que cierra el turno (ver `_on_audio_chunk`).
DEFAULT_SILENCE_SECONDS = 2.0
# Energía RMS (muestras int16, máximo 32767) que cuenta como voz. El ruido
# de fondo de un micrófono normal queda en decenas o pocos cientos; la voz
# hablada, en miles. Con 500 un susurro no abre el turno, pero una frase
# normal sí, sin que el ventilador del PC lo dispare.
SPEECH_RMS_THRESHOLD = 500
# Si abrir el micrófono tarda más que esto, no responde: se aborta el turno.
DEFAULT_MIC_TIMEOUT = 10.0
# Si parar la grabación tarda más que esto, se abandona el turno.
DEFAULT_STOP_TIMEOUT = 5.0
# Timeout de la transcripción de un turno (whisper.cpp en local, tiny).
DEFAULT_TRANSCRIBE_TIMEOUT = 120
# Gracia para que el hilo de respuesta o de voz termine tras pedirle parar
# antes de abandonar el hilo (daemon) y salir del ciclo igualmente.
DEFAULT_JOIN_GRACE = 10.0


def check_requirements(models, voice_state=None):
    """Qué falta para poder conversar. Devuelve una lista (vacía = listo).

    `models` es la lista de modelos de texto instalados; `voice_state` es el
    dict de `services.voice.voice_status()` (si no se pasa, se calcula).
    Cada falta es {'code', 'message', 'installable'}: `installable` dice si
    la interfaz puede ofrecer instalarlo desde ahí (modelo de voz) o solo
    ir a Modelos (modelo de texto). El micrófono no se puede comprobar sin
    abrirlo: si no hay, el error llega al arrancar con su propio mensaje.
    """
    if voice_state is None:
        try:
            voice_state = voice_status()
        except Exception:
            voice_state = {'ready': False, 'binary_installed': False,
                           'installed': False}
    missing = []
    if not models:
        missing.append({
            'code': 'sin_modelo',
            'message': 'No hay ningún modelo de texto instalado. Instala uno '
                       'desde la pestaña Modelos para poder conversar.',
            'installable': False,
        })
    if not voice_state.get('binary_installed') and not voice_state.get('installed'):
        missing.append({
            'code': 'sin_motor_ni_modelo_voz',
            'message': 'Falta el motor de voz (whisper.cpp, ~9 MB) y el '
                       'modelo de voz «Whisper tiny» (~74 MB). Pulsa '
                       '«Instalar lo que falta» y se descargan los dos.',
            'installable': True,
        })
    elif not voice_state.get('binary_installed'):
        # [1.7.40] El caso de Mateo: modelo instalado, motor no. Decirlo
        # tal cual; antes el mensaje pedía instalar el modelo otra vez.
        missing.append({
            'code': 'sin_motor_voz',
            'message': 'El modelo de voz ya está instalado; falta solo el '
                       'motor whisper.cpp (~9 MB). Pulsa «Instalar lo que '
                       'falta» y Jarvis queda listo sin reiniciar.',
            'installable': True,
        })
    elif not voice_state.get('installed'):
        missing.append({
            'code': 'sin_modelo_voz',
            'message': 'El motor de voz ya está instalado; falta solo el '
                       'modelo de voz «Whisper tiny» (~74 MB). Pulsa '
                       '«Instalar lo que falta».',
            'installable': True,
        })
    return missing


class ConfiguredSpeaker:
    """Altavoz con la voz configurada en Ajustes (`tts_engine`).

    Piper si está elegida e instalada; SAPI5 (pyttsx3) en cualquier otro
    caso, con la misma caída que el botón «Escuchar»: si Piper falla al
    hablar, se usa la voz de Windows. `stop()` para los dos motores, así
    que interrumpir funciona hable quien hable. `engine_fn` se lee en cada
    uso, de modo que cambiar el ajuste a mitad de sesión surte efecto en
    el siguiente turno sin reiniciar nada.
    """

    def __init__(self, engine_fn=None):
        self._engine_fn = engine_fn or (lambda: 'sapi')

    def _engine(self):
        try:
            return self._engine_fn() or 'sapi'
        except Exception:
            return 'sapi'

    def available(self):
        if self._engine() == 'kokoro':
            try:
                from core.config import DATA
                from services.kokoro_tts import estado_kokoro
                if estado_kokoro(DATA)['ready']:
                    return True
            except Exception:
                pass
            # Sin Kokoro listo se cae a Piper/SAPI5, no se queda mudo.
            try:
                return bool(piper_status().get('ready')) or Voice.get().is_available()
            except Exception:
                return False
        if self._engine() == 'piper':
            try:
                return bool(piper_status().get('ready'))
            except Exception:
                return False
        try:
            return Voice.get().is_available()
        except Exception:
            return False

    @property
    def last_error(self):
        """Último fallo de la voz de Windows (`Voice.last_error`), para
        que el controlador avise con el motivo real y no en silencio."""
        try:
            return Voice.get().last_error
        except Exception:
            return None

    def speak(self, text):
        """Habla con el motor configurado. Devuelve True si la frase
        sonó y False si ningún motor pudo hablarla (antes el fallo de
        SAPI se tragaba y Jarvis se quedaba mudo sin avisar). Un
        altavoz de pruebas que devuelve None se trata como que sonó:
        solo un False explícito cuenta como fallo."""
        if self._engine() == 'kokoro':
            try:
                from core.config import DATA
                from services.kokoro_tts import speak_kokoro
                speak_kokoro(text, data_dir=DATA)
                return True
            except Exception:
                pass  # cae a Piper/SAPI5
            try:
                speak_piper(text)
                return True
            except Exception:
                pass
        if self._engine() == 'piper':
            try:
                speak_piper(text)
                return True
            except Exception:
                pass  # cae a SAPI5, igual que `Backend.speak`
        return Voice.get().speak(text) is not False

    def stop(self):
        try:
            Voice.get().stop()
        except Exception:
            pass
        try:
            stop_piper()
        except Exception:
            pass
        try:
            from services.kokoro_tts import stop_kokoro
            stop_kokoro()
        except Exception:
            pass


def _run_with_timeout(fn, timeout, what, cancel=None, done=None,
                      closed=None):
    """Ejecuta `fn()` en un hilo daemon y espera `timeout` segundos.

    Devuelve (ok, result_or_error): `ok` es False si no terminó a tiempo
    (el hilo sigue como daemon y se abandona) o si lanzó una excepción.
    Así un micrófono que no responde no cuelga el ciclo.

    `cancel` es el cierre defensivo que se intenta cuando vence el
    tiempo (por ejemplo, forzar el cierre del grabador): se llama en el
    hilo que esperaba y, si la operación termina DESPUÉS del timeout, se
    vuelve a llamar al salir el hilo, porque la primera llamada pudo
    llegar antes de que hubiera nada que cerrar (un `start()` que abre
    el micrófono tarde). `done` es un `threading.Event` que se marca
    cuando el hilo termina de verdad (después de ese segundo cierre):
    quien llamó puede comprobar que la operación abandonada se cerró
    antes de empezar otra.

    [1.6.8] `done` solo dice que el hilo terminó, NO que el micrófono
    se cerró: un cierre defensivo que falla marcaba `done` igual y la
    sesión siguiente arrancaba creyendo el micrófono cerrado. Por eso
    `cancel` ahora devuelve True solo si el cierre quedó confirmado, y
    `closed` (otro `threading.Event`) solo lo marca la llamada a
    `cancel` que corre DESPUÉS de que `fn` terminó —la del `finally`
    del hilo—, no la del momento del timeout, que puede llegar antes de
    que el micrófono se abriera siquiera. Quien llamó exige los dos
    eventos (`done` y `closed`) antes de arrancar otra sesión: si el
    cierre no se confirma, la sesión queda bloqueada y se reporta el
    error, nunca se afirma que el micrófono está cerrado.
    """
    box = {}
    cancel_event = threading.Event()

    def work():
        try:
            box['result'] = fn()
        except Exception as exc:  # noqa: BLE001 - se devuelve como valor
            box['error'] = exc
        finally:
            if cancel is not None and cancel_event.is_set():
                try:
                    confirmado = cancel()
                except Exception:
                    confirmado = False
                if confirmado and closed is not None:
                    closed.set()
            if done is not None:
                done.set()

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(timeout=timeout)
    if thread.is_alive():
        cancel_event.set()
        if cancel is not None:
            try:
                cancel()
            except Exception:
                pass
        return False, TimeoutError(f'{what} no respondió en {timeout:g} s.')
    if 'error' in box:
        return False, box['error']
    return True, box.get('result')


class VoiceChatController:
    """Controlador del modo conversación. Un solo hilo de ciclo, parable.

    Las dependencias se inyectan para poder probar sin micrófono, modelo ni
    binarios: `recorder_factory` crea un grabador con `start()`/`stop(path)`,
    `transcribe_fn` transcribe un WAV, `respond_fn(text, history,
    stop_event)` devuelve la respuesta del modelo y `speaker` la habla.
    En uso real los valores por defecto son los de la app.
    """

    def __init__(self, respond_fn=None, recorder_factory=None,
                 transcribe_fn=None, speaker=None, on_event=None,
                 wav_path=None, max_listen_seconds=DEFAULT_MAX_LISTEN_SECONDS,
                 silence_seconds=DEFAULT_SILENCE_SECONDS,
                 speech_threshold=SPEECH_RMS_THRESHOLD,
                 mic_timeout=DEFAULT_MIC_TIMEOUT,
                 stop_timeout=DEFAULT_STOP_TIMEOUT,
                 transcribe_timeout=DEFAULT_TRANSCRIBE_TIMEOUT,
                 join_grace=DEFAULT_JOIN_GRACE,
                 max_turns=MAX_TURNS, wake_word=False,
                 wake_window_seconds=DEFAULT_WAKE_WINDOW_SECONDS,
                 greeting=None, barge_in=False,
                 barge_recorder_factory=None, wake_detector=None):
        self._respond_fn = respond_fn
        # Por defecto el grabador avisa con cada trozo de audio para
        # detectar el fin de la frase; una factoría inyectada (pruebas) no
        # tiene por qué hacerlo y entonces el turno dura el máximo.
        self._recorder_factory = (recorder_factory or
                                  (lambda: VoiceRecorder(
                                      on_chunk=self._on_audio_chunk)))
        self._transcribe_fn = transcribe_fn or transcribe
        self._speaker = speaker or ConfiguredSpeaker()
        self._on_event = on_event or (lambda _event: None)
        self._wav_path = Path(wav_path) if wav_path is not None else DATA / 'voice-chat-turn.wav'
        self._max_listen_seconds = float(max_listen_seconds)
        self._silence_seconds = float(silence_seconds)
        self._speech_threshold = float(speech_threshold)
        self._mic_timeout = float(mic_timeout)
        self._stop_timeout = float(stop_timeout)
        self._transcribe_timeout = transcribe_timeout
        self._join_grace = float(join_grace)
        self._max_turns = int(max_turns)
        # [1.7.24 Jarvis] Palabra de activación sobre la transcripción
        # local (ver `services/jarvis.py`): sin ella la sesión responde a
        # todo lo que oye, como la conversación continua de siempre.
        self._wake_word = bool(wake_word)
        self._wake_window_seconds = float(wake_window_seconds)
        self._greeting = greeting
        self._awake_until = 0.0
        # [1.7.26 Jarvis] Fluidez: interrumpir hablando (barge-in) y
        # palabra de activación instantánea opcional. El barge-in abre
        # el micrófono mientras Jarvis habla y, si oye voz sostenida
        # por encima de un umbral alto, corta el TTS y transcribe lo
        # oído: si es el eco de su propia voz por el altavoz, reanuda
        # (y sube el umbral para la próxima); si es una orden nueva o
        # «para», obedece. Con auriculares funciona limpio; con
        # altavoz a todo volumen puede pausar una frase al confundir
        # el eco, por eso el umbral es adaptativo.
        self._barge_in = bool(barge_in)
        self._barge_recorder_factory = (
            barge_recorder_factory or
            (lambda: VoiceRecorder(on_chunk=self._on_barge_chunk)))
        self._barge_factor = 2.4
        self._barge_trigger = threading.Event()
        self._barge_desde = 0.0
        self._barge_sobre_desde = None
        self._pending_text = None
        # Detector instantáneo (services/wake_word.py) o None: sin él,
        # la activación sigue siendo sobre la transcripción.
        self._wake_detector = wake_detector
        self._wake_instant = False
        self._wake_lock = threading.Lock()

        self._lock = threading.Lock()
        self._state = PARADO
        self._partial = ''
        self._history = []  # [{'role': 'user'|'assistant', 'text': ...}]
        self._error = ''
        self._stop_event = threading.Event()
        self._speak_stop = threading.Event()
        self._thread = None
        self._running = False
        # Detección de fin de frase del turno en curso: si se oyó voz y
        # luego llega silencio, el turno se cierra sin esperar el máximo.
        self._speech_heard = False
        self._last_speech_at = 0.0
        # [1.7.25 Jarvis] Nivel real del micrófono (0..1) a partir del
        # RMS que ya se medía para detectar el fin de frase: la interfaz
        # lo usa para que el aro pulse con la voz de verdad, no con una
        # animación fingida. Se emite como mucho cada 0,12 s.
        self._mic_level = 0.0
        self._last_level_emit = 0.0
        # Generación del ciclo: cada `start()` suma una. El `finally` del
        # hilo solo toca el estado si su generación sigue siendo la actual:
        # si el micrófono se colgó, se paró y se reinició rápido, el hilo
        # viejo no puede pisar a PARADO la sesión nueva al terminar.
        self._generation = 0
        self._warned_no_speaker = False
        # Aviso único por sesión cuando el altavoz existe pero la
        # frase no suena (speak() devuelve False): sin esto Jarvis
        # respondía solo por texto y nadie sabía por qué.
        self._warned_speak_failed = False
        # Micrófono sin cerrar limpio (A-08): si abrir o parar la
        # grabación superó su timeout, el hilo abandonado puede abrir el
        # micrófono después. Mientras `_mic_sin_cerrar` esté puesto,
        # `start()` se niega a arrancar otra sesión: solo se levanta
        # cuando el evento de cierre de ese hilo se marca, o sea, cuando
        # la operación abandonada terminó y se intentó el cierre
        # defensivo.
        # [1.6.8] El evento de cierre (`_mic_cierre`) solo dice que el
        # hilo terminó; `_mic_cierre_confirmado` es el que dice que el
        # cierre defensivo confirmó el micrófono cerrado. `start()` exige
        # los dos: un hilo terminado con el cierre sin confirmar sigue
        # bloqueando la sesión siguiente.
        self._mic_sin_cerrar = False
        self._mic_cierre = None  # threading.Event del hilo abandonado
        self._mic_cierre_confirmado = None  # threading.Event del cierre
        # [1.6.10] Mensaje explícito del bloqueo (gate del flujo normal):
        # `start()` lo muestra al negarse a arrancar; None = genérico.
        self._mic_bloqueo_mensaje = None

    # ------------------------------------------------------------ estado
    @property
    def state(self):
        with self._lock:
            return self._state

    @property
    def running(self):
        with self._lock:
            return self._running

    def snapshot(self):
        """Estado completo para la interfaz: estado, último texto entendido,
        historial corto y último error (vacío si no hay)."""
        with self._lock:
            return {
                'state': self._state,
                'partial': self._partial,
                'history': [dict(turn) for turn in self._history],
                'error': self._error,
                # [1.7.24 Jarvis] La interfaz enseña si hace falta decir
                # «MATEO» y si la sesión está despierta ahora mismo.
                'wakeWord': self._wake_word,
                'awake': self._despierto(),
                # [1.7.25 Jarvis] Nivel real de micrófono y si ya se oyó
                # voz en el turno: el aro de la pantalla Jarvis reacciona
                # a esto mientras escucha.
                'micLevel': round(self._mic_level, 3),
                'speechHeard': self._speech_heard,
                # [1.7.26 Jarvis] Para el HUD: si se puede interrumpir
                # hablando y si la activación es instantánea.
                'bargeIn': self._barge_in,
                'wakeInstant': bool(self._wake_detector is not None
                                    and getattr(self._wake_detector,
                                                'disponible', False)),
            }

    def _despierto(self):
        """True si la sesión acepta órdenes sin palabra de activación:
        siempre sin activación, o dentro de la ventana tras despertar."""
        return (not self._wake_word
                or time.monotonic() < self._awake_until)

    def _set_state(self, state):
        with self._lock:
            self._state = state
        self._emit({'type': 'state', 'state': state})

    def _emit(self, event, generation=None):
        # `generation` marca de qué ciclo viene el evento: si ya hay una
        # sesión nueva, los errores y avisos del hilo viejo se descartan en
        # silencio (sin generación = evento del ciclo de vida, siempre pasa).
        if generation is not None:
            with self._lock:
                if generation != self._generation:
                    return
        try:
            self._on_event(event)
        except Exception:
            pass  # un oyente roto no puede tumbar el ciclo

    def _set_error(self, message):
        with self._lock:
            self._error = message

    def _marcar_mic_sin_cerrar(self, cierre, cierre_confirmado=None,
                               mensaje=None):
        """Marca que una operación del grabador se abandonó por timeout:
        el hilo puede abrir el micrófono después, así que no se arranca
        otra sesión hasta que `cierre` (el evento `done` de ese hilo) se
        marque Y `cierre_confirmado` (el evento `closed`) confirme que
        el cierre defensivo dejó el micrófono cerrado. [1.6.8] Antes
        bastaba `done`: un hilo terminado con el cierre fallido
        desbloqueaba la sesión siguiente como si el micrófono estuviera
        cerrado.

        [1.6.10] También lo usa el gate del flujo normal
        (`_listen_turn`): ahí no hay hilo abandonado, así que `cierre`
        llega ya marcado y `cierre_confirmado` es un evento que nunca
        se marca —el bloqueo solo se levanta reiniciando la app—.
        `mensaje` es el texto explícito que `start()` mostrará al
        negarse a arrancar; sin él se usa el genérico del timeout."""
        with self._lock:
            self._mic_sin_cerrar = True
            self._mic_cierre = cierre
            self._mic_cierre_confirmado = cierre_confirmado
            if mensaje is not None:
                self._mic_bloqueo_mensaje = mensaje

    def _cerrar_grabador_defensivo(self, recorder):
        """Cierre defensivo del grabador tras un timeout (A-08).

        Intenta parar la grabación (si llegó a abrirse) y, si el grabador
        tiene `close()`, cerrarlo. El WAV que `stop()` escriba va a un
        archivo aparte y se borra: es audio de una sesión abortada y
        nunca debe pisar el WAV del turno en curso. No lanza excepciones
        nunca: un cierre que falla no puede romper nada más.

        [1.6.8] Devuelve True SOLO si el cierre quedó confirmado: si el
        grabador tiene `close()`, que `close()` devuelva True (o no
        devuelva nada sin levantar error); si no lo tiene (grabador
        antiguo o inyectado sin ese método), que `stop()` terminara sin
        error, que es lo único que hay para comprobar. Un `stop()`
        fallido o un `close()` que devuelve False o levanta una
        excepción es un cierre NO confirmado: `_run_with_timeout` no
        marca el evento de cierre y `start()` sigue bloqueando la
        sesión siguiente, sin afirmar que el micrófono está cerrado.
        """
        temporal = self._wav_path.with_name(
            self._wav_path.name + '.cierre-defensivo.wav')
        stop_ok = True
        try:
            recorder.stop(temporal)
        except Exception:
            stop_ok = False
        close = getattr(recorder, 'close', None)
        if callable(close):
            try:
                confirmado = close()
            except Exception:
                confirmado = False
            else:
                confirmado = True if confirmado is None else bool(confirmado)
            self._discard_wav(temporal)
            return bool(confirmado)
        self._discard_wav(temporal)
        return stop_ok

    @staticmethod
    def _liberar_grabador(recorder):
        """Libera el dispositivo tras un turno normal y devuelve True
        solo si el cierre quedó confirmado [1.6.9].

        El WAV ya está escrito y el grabador se descarta, pero el
        dispositivo no debería esperar al recolector. Si el grabador no
        tiene `close()`, no hay nada que confirmar y se devuelve True.
        Si `close()` existe y NO confirma el cierre (devuelve False o
        levanta una excepción), se registra el fallo con una advertencia
        en el log y se devuelve False: [1.6.10] quien lo llama
        (`_listen_turn`) actúa —la sesión se para con un error
        explícito y no se arranca otra hasta reiniciar la app— y NO se
        afirma que el micrófono quedó cerrado. Antes el resultado de
        `close()` se ignoraba en el flujo normal y un cierre sin
        confirmar pasaba en silencio. No lanza excepciones nunca."""
        close = getattr(recorder, 'close', None)
        if not callable(close):
            return True
        try:
            confirmado = close()
        except Exception:
            _log.warning('No se pudo confirmar el cierre del micrófono '
                         'tras el turno: close() levantó una excepción y '
                         'el dispositivo puede seguir abierto.',
                         exc_info=True)
            return False
        confirmado = True if confirmado is None else bool(confirmado)
        if not confirmado:
            _log.warning('No se pudo confirmar el cierre del micrófono '
                         'tras el turno: close() devolvió False y el '
                         'dispositivo puede seguir abierto.')
        return confirmado

    def _remember(self, role, text):
        with self._lock:
            self._history.append({'role': role, 'text': text})
            # Historial corto: solo los últimos turnos.
            while len(self._history) > self._max_turns * 2:
                self._history.pop(0)

    # -------------------------------------------------------- ciclo de vida
    def start(self, models=None, voice_state=None):
        """Arranca el ciclo. Devuelve False (sin arrancar) si ya está en
        marcha o si falta algo según `check_requirements()`.

        `models`/`voice_state` son los requisitos a comprobar; si no se
        pasan, el controlador arranca sin comprobar (el llamador —el
        backend— ya comprobó). En ambos casos, sin `respond_fn` no hay
        modelo que responda y no se arranca.
        """
        with self._lock:
            if self._running:
                return False
        if self._respond_fn is None:
            message = ('No hay modelo para responder. Instala un modelo de '
                       'texto desde la pestaña Modelos.')
            self._set_error(message)
            self._emit({'type': 'error', 'message': message, 'fatal': True})
            return False
        if models is not None or voice_state is not None:
            missing = check_requirements(models or [], voice_state)
            if missing:
                message = ' '.join(m['message'] for m in missing)
                self._set_error(message)
                self._emit({'type': 'error', 'message': message,
                            'fatal': True, 'missing': missing})
                return False
        # (A-08) Sin cerrar el micrófono de la sesión anterior no se
        # arranca otra: el hilo abandonado puede seguir grabando. Si su
        # evento de cierre ya se marcó, la operación terminó y se levanta
        # el bloqueo; si sigue vivo, se devuelve el error y no se arranca.
        # [1.6.8] No basta con que el hilo terminara (`_mic_cierre`):
        # el cierre defensivo tiene que haber CONFIRMADO el micrófono
        # cerrado (`_mic_cierre_confirmado`). Un hilo terminado con el
        # cierre sin confirmar sigue bloqueando: el micrófono puede
        # seguir abierto y no se afirma lo contrario.
        with self._lock:
            mic_bloqueado = False
            mensaje_bloqueo = None
            if self._mic_sin_cerrar:
                cierre_confirmado = (
                    self._mic_cierre is not None
                    and self._mic_cierre.is_set()
                    and self._mic_cierre_confirmado is not None
                    and self._mic_cierre_confirmado.is_set())
                if cierre_confirmado:
                    self._mic_sin_cerrar = False
                    self._mic_cierre = None
                    self._mic_cierre_confirmado = None
                    self._mic_bloqueo_mensaje = None
                else:
                    mic_bloqueado = True
                    mensaje_bloqueo = self._mic_bloqueo_mensaje
        if mic_bloqueado:
            message = mensaje_bloqueo or (
                'El micrófono de la sesión anterior no terminó de '
                'cerrarse (no se pudo confirmar el cierre). Espera '
                'unos segundos e inténtalo de nuevo.')
            self._set_error(message)
            self._emit({'type': 'error', 'message': message, 'fatal': True})
            return False
        with self._lock:
            if self._running:
                return False
            self._running = True
            self._error = ''
            self._warned_no_speaker = False
            self._warned_speak_failed = False
            self._generation += 1
            generation = self._generation
        self._stop_event.clear()
        self._speak_stop.clear()
        self._awake_until = 0.0
        self._thread = threading.Thread(target=self._loop, args=(generation,),
                                        daemon=True, name='voice-chat')
        self._thread.start()
        return True

    def stop(self):
        """Para la sesión: detiene la voz que suena y el ciclo sale en el
        siguiente punto de control. Idempotente; no lanza excepciones."""
        self._stop_event.set()
        with self._lock:
            self._generation += 1
        try:
            self._speaker.stop()
        except Exception:
            pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=self._join_grace + 2.0)
        with self._lock:
            self._running = False
            self._state = PARADO
        self._emit({'type': 'state', 'state': PARADO})
        return True

    def interrupt_speech(self):
        """Interrumpe solo la respuesta hablada y vuelve a escuchar.

        Devuelve False si no se estaba hablando (no hay nada que
        interrumpir). No para la sesión: el ciclo sigue.
        """
        if self.state != HABLANDO:
            return False
        self._speak_stop.set()
        try:
            self._speaker.stop()
        except Exception:
            pass
        return True

    # ------------------------------------------------------------- el ciclo
    def _on_audio_chunk(self, data):
        """Energía del trozo de audio que acaba de llegar del micrófono.

        Si supera el umbral, es voz: se marca que se oyó hablar y cuándo.
        El silencio solo cierra el turno después de haber oído voz, así que
        un micrófono en silencio no corta el turno a los 2 s de empezar.
        Se llama desde el hilo de Qt (vía `VoiceRecorder.on_chunk`); por
        eso solo toca dos atributos y no bloquea nunca."""
        try:
            samples = array.array('h')
            samples.frombytes(bytes(data)[:len(data) // 2 * 2])
            if not samples:
                return
            rms = math.sqrt(sum(s * s for s in samples) / len(samples))
        except Exception:
            return
        if rms >= self._speech_threshold:
            self._speech_heard = True
            self._last_speech_at = time.monotonic()
        # Nivel 0..1 con escala de raíz (el oído no es lineal): voz
        # normal (RMS de miles) llena el aro sin saturar con un grito.
        # Suavizado ataque rápido / caída lenta para que no parpadee.
        nivel = min(1.0, math.sqrt(rms / 9000.0)) if rms > 0 else 0.0
        if nivel > self._mic_level:
            self._mic_level = nivel
        else:
            self._mic_level += (nivel - self._mic_level) * 0.35
        ahora = time.monotonic()
        if ahora - self._last_level_emit >= 0.12:
            self._last_level_emit = ahora
            self._emit({'type': 'level',
                        'micLevel': round(self._mic_level, 3),
                        'speechHeard': self._speech_heard})
        # [1.7.26 Jarvis] Activación instantánea: dormido, cada trozo
        # pasa por el detector de palabra (si hay modelo propio). Al
        # sonar «MATEO» despierta en el acto, sin esperar a transcribir
        # la frase entera; el turno en curso ya se acepta como orden.
        if (self._wake_detector is not None and self._wake_word
                and not self._despierto() and not self._wake_instant
                and self._wake_lock.acquire(blocking=False)):
            try:
                if self._wake_detector.feed(data):
                    self._wake_instant = True
                    self._awake_until = (time.monotonic()
                                         + self._wake_window_seconds)
                    try:
                        self._wake_detector.reset()
                    except Exception:
                        pass
                    self._set_state(ESCUCHANDO)
            except Exception:
                pass
            finally:
                self._wake_lock.release()

    def _on_barge_chunk(self, data):
        """[1.7.26 Jarvis] Energía mientras Jarvis habla (barge-in).

        Solo dispara con voz SOSTENIDA por encima de un umbral alto
        (factor sobre el umbral de voz normal) y tras una gracia
        inicial, para que el arranque del TTS o un golpe no corten la
        respuesta. Que sea el usuario o el eco del altavoz lo decide
        después la transcripción (`es_eco_de_mi_voz`), no el volumen."""
        try:
            samples = array.array('h')
            samples.frombytes(bytes(data)[:len(data) // 2 * 2])
            if not samples:
                return
            rms = math.sqrt(sum(x * x for x in samples) / len(samples))
        except Exception:
            return
        nivel = min(1.0, math.sqrt(rms / 9000.0)) if rms > 0 else 0.0
        self._mic_level = nivel if nivel > self._mic_level else \
            self._mic_level + (nivel - self._mic_level) * 0.35
        ahora = time.monotonic()
        # La waveform del HUD también vive mientras Jarvis habla.
        if ahora - self._last_level_emit >= 0.12:
            self._last_level_emit = ahora
            self._emit({'type': 'level',
                        'micLevel': round(self._mic_level, 3),
                        'speechHeard': self._speech_heard})
        if ahora - self._barge_desde < 0.7:
            return  # gracia: el TTS acaba de arrancar
        if rms >= self._speech_threshold * self._barge_factor:
            if self._barge_sobre_desde is None:
                self._barge_sobre_desde = ahora
            elif ahora - self._barge_sobre_desde >= 0.35:
                self._barge_trigger.set()
        else:
            self._barge_sobre_desde = None

    def _loop(self, generation):
        try:
            self._run(generation)
        finally:
            # Solo la generación actual toca el estado: un hilo viejo que
            # termina tarde (micrófono colgado) no pisa la sesión nueva.
            with self._lock:
                if generation != self._generation:
                    return
                self._running = False
                self._state = PARADO
            self._emit({'type': 'state', 'state': PARADO})

    def _run(self, generation):
        # [1.7.24 Jarvis] Saludo hablado al arrancar: confirma que el
        # modo está en marcha y cómo se le habla, sin tocar la pantalla.
        if self._greeting and not self._stop_event.is_set():
            if not self._speak(self._greeting, generation):
                return
        while not self._stop_event.is_set():
            if self._pending_text:
                # [1.7.26 Jarvis] Orden oída interrumpiendo la respuesta
                # anterior: entra directa, sin volver a escuchar.
                text, self._pending_text = self._pending_text, None
            else:
                text = self._listen_turn(generation)
            if text is None:
                # None = parar (sesión parada o error fatal ya emitido).
                return
            if not text:
                # Turno vacío: se avisó dentro de `_listen_turn`; a escuchar.
                continue
            if text == _SOLO_ACTIVACION:
                # Dijeron solo «MATEO»: se confirma en voz alta y la
                # ventana de seguimiento ya quedó abierta.
                if not self._speak(RESPUESTA_ACTIVACION, generation):
                    return
                continue
            if text == _PARAR_POR_VOZ:
                # Comando local «para»: despedida corta y fin de sesión.
                self._speak(DESPEDIDA, generation)
                self._stop_event.set()
                return
            with self._lock:
                history = [dict(turn) for turn in self._history]
            # [1.7.26 Jarvis] Pensar y hablar solapados: la primera
            # frase suena mientras el modelo genera el resto, y se
            # puede interrumpir hablando.
            resultado = self._think_and_speak(text, history, generation)
            if resultado == 'parar_sesion':
                return
            if resultado == 'parar_voz':
                self._speak(DESPEDIDA, generation)
                self._stop_event.set()
                return
            if self._wake_word:
                # La ventana de seguimiento cuenta desde que Jarvis
                # termina de hablar: un «sí» de confirmación no puede
                # caducar mientras el modelo pensaba.
                self._awake_until = (time.monotonic()
                                     + self._wake_window_seconds)

    def _listen_turn(self, generation):
        """Un turno de escucha. Devuelve el texto transcrito, '' si no se
        entendió nada (hay que volver a escuchar) o None si hay que parar
        (sesión parada o error fatal)."""
        self._set_state(ESCUCHANDO if self._despierto() else ESPERANDO)
        try:
            recorder = self._recorder_factory()
        except Exception as exc:
            message = str(exc) or 'No se pudo abrir el micrófono.'
            self._set_error(message)
            self._emit({'type': 'error', 'message': message, 'fatal': True}, generation)
            return None
        cierre_inicio = threading.Event()
        cierre_inicio_confirmado = threading.Event()
        ok, result = _run_with_timeout(
            recorder.start, self._mic_timeout, 'El micrófono',
            cancel=lambda: self._cerrar_grabador_defensivo(recorder),
            done=cierre_inicio, closed=cierre_inicio_confirmado)
        if not ok:
            if isinstance(result, TimeoutError):
                # (A-08) El hilo abandonado puede abrir el micrófono
                # después: se marca sin cerrar y no se arranca otra
                # sesión hasta confirmar el cierre.
                self._marcar_mic_sin_cerrar(cierre_inicio,
                                            cierre_inicio_confirmado)
                message = (str(result) + ' El micrófono puede seguir '
                           'abierto: no se iniciará otra grabación hasta '
                           'confirmar que se cerró.')
            else:
                # [1.6.11 H-01] Excepción ordinaria de `start()` (NO
                # timeout): el hilo `work` ya terminó, así que no hay
                # operación abandonada que pueda abrir el micrófono
                # después y se puede cerrar ya. La fuente pudo quedar
                # creada (`start()` devolvió None o falló a medias),
                # así que se ejecuta el cierre defensivo y, si no se
                # confirma, se activa el mismo gate que en el flujo
                # normal: no se arranca otra sesión hasta reiniciar
                # la app. Antes de 1.6.11 este camino solo emitía el
                # error y soltaba el grabador sin cerrarlo ni bloquear.
                message = str(result)
                if not self._cerrar_grabador_defensivo(recorder):
                    message += (' El micrófono puede seguir abierto: no '
                                'se iniciará otra grabación hasta que se '
                                'reinicie la aplicación.')
                    cierre_listo = threading.Event()
                    cierre_listo.set()
                    self._marcar_mic_sin_cerrar(
                        cierre_listo, threading.Event(), mensaje=message)
            self._set_error(message)
            self._emit({'type': 'error', 'message': message, 'fatal': True}, generation)
            return None
        # Esperar a que termine el turno (o a que paren la sesión), en
        # rebanadas cortas para reaccionar rápido a `stop()`. El turno se
        # cierra antes si se oyó voz y luego hay silencio: hablar 3 s no
        # tiene por qué esperar los 30 s del máximo.
        self._speech_heard = False
        self._last_speech_at = time.monotonic()
        deadline = time.monotonic() + self._max_listen_seconds
        while not self._stop_event.is_set():
            if time.monotonic() >= deadline:
                break
            if (self._speech_heard and
                    time.monotonic() - self._last_speech_at >= self._silence_seconds):
                break
            time.sleep(0.05)
        stopped = self._stop_event.is_set()
        cierre_parada = threading.Event()
        cierre_parada_confirmado = threading.Event()
        ok, wav = _run_with_timeout(
            lambda: recorder.stop(self._wav_path),
            self._stop_timeout, 'Parar la grabación',
            cancel=lambda: self._cerrar_grabador_defensivo(recorder),
            done=cierre_parada, closed=cierre_parada_confirmado)
        if not ok:
            sufijo = ''
            if isinstance(wav, TimeoutError):
                # (A-08) Igual que al abrir: la parada abandonada puede
                # dejar el micrófono abierto; no se reinicia hasta
                # confirmar el cierre.
                self._marcar_mic_sin_cerrar(cierre_parada,
                                            cierre_parada_confirmado)
                sufijo = (' El micrófono puede seguir abierto: no se '
                          'iniciará otra grabación hasta confirmar que '
                          'se cerró.')
            else:
                # [1.6.11 H-01] Excepción ordinaria de `stop()` (NO
                # timeout): el hilo `work` ya terminó, así que no hay
                # parada abandonada en vuelo y se puede cerrar ya.
                # Igual que en `start()`: cierre defensivo y gate si
                # no se confirma. Antes de 1.6.11 este camino solo
                # emitía el error y soltaba el grabador sin cerrarlo
                # ni bloquear.
                if not self._cerrar_grabador_defensivo(recorder):
                    sufijo = (' El micrófono puede seguir abierto: no '
                              'se iniciará otra grabación hasta que se '
                              'reinicie la aplicación.')
                    cierre_listo = threading.Event()
                    cierre_listo.set()
                    self._marcar_mic_sin_cerrar(
                        cierre_listo, threading.Event(),
                        mensaje=str(wav) + sufijo)
            if stopped:
                return None
            message = str(wav) + sufijo
            self._set_error(message)
            self._emit({'type': 'error', 'message': message, 'fatal': True}, generation)
            return None
        # El turno ya tiene su WAV: se libera el dispositivo ahora, sin
        # esperar a que el recolector destruya el grabador.
        # [1.6.10] Gate del flujo normal: si el cierre NO se confirma,
        # la sesión se para con un error explícito y NO se arranca otra
        # hasta reiniciar la app (`_marcar_mic_sin_cerrar` con un
        # `closed` que nunca se marca): abrir un micrófono nuevo con
        # el anterior quizá abierto es justo lo que el gate impide.
        cerrado = self._liberar_grabador(recorder)
        if not cerrado:
            self._discard_wav(wav)
            message = ('El micrófono no se pudo cerrar de forma '
                       'confirmada tras el turno y puede seguir abierto. '
                       'No se iniciará otra sesión de voz hasta que se '
                       'reinicie la aplicación.')
            self._set_error(message)
            self._emit({'type': 'error', 'message': message, 'fatal': True},
                       generation)
            cierre_listo = threading.Event()
            cierre_listo.set()
            self._marcar_mic_sin_cerrar(cierre_listo, threading.Event(),
                                        mensaje=message)
            return None
        if stopped:
            # Pararon la sesión mientras se grababa: se descarta el turno.
            self._discard_wav(wav)
            return None
        self._set_state(TRANSCRIBIENDO)
        try:
            text = self._transcribe_fn(wav, timeout=self._transcribe_timeout)
        except Exception as exc:
            # Sin modelo/binario de voz es fatal (hay que instalar); lo
            # demás (no se reconoció nada, fallo puntual) vuelve a escuchar.
            message = str(exc)
            if 'modelo de voz' in message or 'whisper.cpp' in message:
                self._set_error(message)
                self._emit({'type': 'error', 'message': message, 'fatal': True}, generation)
                return None
            self._emit({'type': 'notice', 'message': message, 'fatal': False}, generation)
            return ''
        finally:
            self._discard_wav(wav)
        text = (text or '').strip()
        if self._stop_event.is_set():
            return None
        if not text:
            self._emit({'type': 'notice',
                        'message': 'No se reconoció ninguna palabra. Sigo escuchando.',
                        'fatal': False}, generation)
            return ''
        # [1.7.24 Jarvis] Palabra de activación: dormido, un turno que
        # no empieza por «MATEO» se descarta sin guardarse ni emitirse
        # (conversaciones de fondo no quedan en el historial). Despierto,
        # la palabra se quita si viene y la ventana se renueva con cada
        # orden aceptada.
        if self._wake_word:
            activado, resto = detectar_activacion(text)
            # [1.7.26] Si el detector instantáneo ya despertó en este
            # turno, la orden vale aunque la transcripción no traiga
            # la palabra (sonó antes de que empezara la frase útil).
            if self._wake_instant:
                activado = True
                self._wake_instant = False
            if not self._despierto() and not activado:
                return ''
            if activado:
                text = resto
            self._awake_until = (time.monotonic()
                                 + self._wake_window_seconds)
            if not text:
                return _SOLO_ACTIVACION
        # Comando local determinista («para»): no pasa por el modelo.
        if comando_local(text) == 'parar':
            return _PARAR_POR_VOZ
        with self._lock:
            self._partial = text
        self._emit({'type': 'transcript', 'text': text}, generation)
        self._remember('user', text)
        return text

    def _think(self, text, history, generation):
        """Pide la respuesta al modelo. Devuelve la respuesta, '' si está
        vacía (volver a escuchar) o None si hay que parar."""
        self._set_state(PENSANDO)
        box = {}

        def work():
            try:
                box['reply'] = self._respond_fn(text, history, self._stop_event)
            except Exception as exc:  # noqa: BLE001 - se emite como error
                box['error'] = exc

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        while thread.is_alive():
            thread.join(timeout=0.1)
            if self._stop_event.is_set():
                # El motor recibe el mismo evento, así que debería parar
                # solo; se le da una gracia y si no, se abandona el hilo.
                thread.join(timeout=self._join_grace)
                return None
        if 'error' in box:
            message = str(box['error']) or 'El modelo no pudo responder.'
            self._set_error(message)
            self._emit({'type': 'error', 'message': message, 'fatal': True}, generation)
            return None
        reply = (box.get('reply') or '').strip()
        if self._stop_event.is_set():
            return None
        if not reply:
            self._emit({'type': 'notice',
                        'message': 'El modelo respondió vacío. Sigo escuchando.',
                        'fatal': False}, generation)
            return ''
        self._remember('assistant', reply)
        self._emit({'type': 'turn', 'user': text, 'assistant': reply}, generation)
        return reply

    # ------------------------------------------- fluidez (1.7.26)
    def _respond_acepta_streaming(self):
        """True si `respond_fn` acepta un 4º argumento `on_chunk`."""
        try:
            params = inspect.signature(self._respond_fn).parameters
        except (TypeError, ValueError):
            return False
        if any(pr.kind == inspect.Parameter.VAR_POSITIONAL
               for pr in params.values()):
            return True
        posicionales = [pr for pr in params.values()
                        if pr.kind in (inspect.Parameter.POSITIONAL_ONLY,
                                       inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        return len(posicionales) >= 4

    def _think_and_speak(self, text, history, generation):
        """[1.7.26 Jarvis] Genera y habla solapados.

        La respuesta se pide en un hilo; si `respond_fn` acepta
        `on_chunk`, cada token alimenta un extractor de frases y la
        primera frase completa se habla mientras el modelo genera el
        resto (streaming token→voz). Sin streaming (rutinas
        deterministas, respuestas cortas) se habla al final, por
        frases y con barge-in igual. Devuelve 'ok', 'parar_voz'
        (dijeron «para» interrumpiendo), 'parar_sesion' o 'error'."""
        self._set_state(PENSANDO)
        cola = queue.Queue()
        extractor = ExtractorFrasesStreaming()
        turn_stop = threading.Event()
        box = {}
        hablado_chars = [0]

        def encolar(frase):
            limpia = texto_para_voz(frase)
            if not limpia or hablado_chars[0] >= 600:
                return
            hablado_chars[0] += len(limpia)
            cola.put(limpia)

        def on_chunk(trozo):
            # None = reset: la ronda era preámbulo de herramientas y
            # lo aún no hablado se descarta (lo hablado, hablado está).
            nonlocal extractor
            if trozo is None:
                extractor = ExtractorFrasesStreaming()
                return
            for frase in extractor.feed(trozo):
                encolar(frase)

        def work():
            try:
                if self._respond_acepta_streaming():
                    box['reply'] = self._respond_fn(
                        text, history, turn_stop, on_chunk)
                else:
                    box['reply'] = self._respond_fn(
                        text, history, turn_stop)
            except Exception as exc:  # noqa: BLE001
                box['error'] = exc
            finally:
                resto = extractor.flush()
                if resto:
                    encolar(resto)
                cola.put(None)

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        habladas = []
        resultado = 'ok'
        while True:
            if self._stop_event.is_set():
                turn_stop.set()
                resultado = 'parar_sesion'
                break
            try:
                frase = cola.get(timeout=0.1)
            except queue.Empty:
                if not thread.is_alive() and cola.empty():
                    break
                continue
            if frase is None:
                break
            salida = self._speak_trozo(frase, generation,
                                       ' '.join(habladas + [frase]))
            habladas.append(frase)
            if salida == 'parar_sesion':
                turn_stop.set()
                resultado = 'parar_sesion'
                break
            if salida == 'parar_voz':
                turn_stop.set()
                resultado = 'parar_voz'
                break
            if salida == 'saltar':
                turn_stop.set()
                break
            if salida:  # orden nueva oída interrumpiendo
                turn_stop.set()
                self._pending_text = salida
                break
        thread.join(timeout=self._join_grace)
        if resultado == 'parar_sesion':
            return resultado
        if 'error' in box and not habladas:
            message = str(box['error']) or 'El modelo no pudo responder.'
            self._set_error(message)
            self._emit({'type': 'error', 'message': message,
                        'fatal': True}, generation)
            return 'parar_sesion'
        reply = (box.get('reply') or '').strip()
        if not reply and not habladas:
            if 'error' not in box:
                self._emit({'type': 'notice',
                            'message': 'El modelo respondió vacío. '
                                       'Sigo escuchando.',
                            'fatal': False}, generation)
            return 'ok'
        if reply:
            self._remember('assistant', reply)
            self._emit({'type': 'turn', 'user': text,
                        'assistant': reply}, generation)
        if not habladas and reply and resultado == 'ok' \
                and not self._pending_text:
            # Sin streaming: hablar la respuesta completa por frases.
            hablable = texto_para_voz(reply)
            trozos = (dividir_en_frases(hablable)
                      if len(hablable) > 220 else [hablable])
            for trozo in trozos:
                if not trozo:
                    continue
                salida = self._speak_trozo(trozo, generation, hablable)
                if salida in ('parar_sesion', 'parar_voz', 'saltar'):
                    return salida if salida != 'saltar' else 'ok'
                if salida:
                    self._pending_text = salida
                    break
        return resultado

    def _speak_trozo(self, trozo, generation, contexto_eco='',
                     con_barge=True):
        """Habla un trozo con barge-in. Devuelve None si sonó entero,
        'saltar' (botón Saltar), 'parar_voz', 'parar_sesion' o el
        texto de la orden nueva oída interrumpiendo."""
        self._set_state(HABLANDO)
        self._speak_stop.clear()
        if not self._speaker_available():
            if not self._warned_no_speaker:
                self._warned_no_speaker = True
                self._emit({'type': 'notice',
                            'message': 'La voz de respuesta no está '
                                       'disponible en este equipo: la '
                                       'conversación sigue por texto.',
                            'fatal': False}, generation)
            return None
        grabador = None
        if self._barge_in and con_barge:
            try:
                grabador = self._barge_recorder_factory()
                self._barge_trigger.clear()
                self._barge_sobre_desde = None
                self._barge_desde = time.monotonic()
                grabador.start()
            except Exception:
                grabador = None  # sin micrófono libre: se habla igual
        box = {}

        def work():
            try:
                if self._speaker.speak(trozo) is False:
                    box['sin_voz'] = True
            except Exception as exc:  # noqa: BLE001
                box['error'] = exc

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        salida = None
        while thread.is_alive():
            thread.join(timeout=0.05)
            if self._stop_event.is_set():
                self._parar_altavoz()
                thread.join(timeout=self._join_grace)
                salida = 'parar_sesion'
                break
            if self._speak_stop.is_set():
                self._parar_altavoz()
                thread.join(timeout=self._join_grace)
                self._speak_stop.clear()
                salida = 'saltar'
                break
            if grabador is not None and self._barge_trigger.is_set():
                self._parar_altavoz()
                thread.join(timeout=self._join_grace)
                salida = self._resolver_barge(grabador, trozo,
                                              contexto_eco, generation)
                grabador = None  # ya cerrado en _resolver_barge
                break
        if grabador is not None:
            self._cerrar_barge(grabador)
        if box.get('sin_voz') and salida is None:
            self._avisar_fallo_voz(generation)
        if 'error' in box and salida is None:
            self._emit({'type': 'notice',
                        'message': 'No se pudo reproducir la respuesta: '
                                   + str(box['error']),
                        'fatal': False}, generation)
        return salida

    def _parar_altavoz(self):
        try:
            self._speaker.stop()
        except Exception:
            pass

    def _cerrar_barge(self, grabador):
        """Cierra el grabador de barge-in sin transcribir (la frase
        sonó entera): su audio se descarta, nunca se guarda."""
        ruta = self._wav_path.with_name('voice-chat-barge.wav')
        try:
            grabador.stop(ruta)
        except Exception:
            pass
        self._liberar_grabador(grabador)
        self._discard_wav(ruta)

    def _resolver_barge(self, grabador, trozo, contexto_eco, generation):
        """[1.7.26] Alguien habló encima: transcribe lo oído y decide.

        Eco de la propia voz → reanuda el trozo sin monitor y sube el
        umbral (altavoz). «Para» → parar. Orden nueva → se devuelve
        como texto pendiente. Nada entendido → reanuda."""
        ruta = self._wav_path.with_name('voice-chat-barge.wav')
        try:
            wav = grabador.stop(ruta)
        except Exception:
            wav = ruta
        self._liberar_grabador(grabador)
        try:
            oido = (self._transcribe_fn(
                wav, timeout=self._transcribe_timeout) or '').strip()
        except Exception:
            oido = ''
        finally:
            self._discard_wav(wav)
        if self._stop_event.is_set():
            return 'parar_sesion'
        if oido and comando_local(oido) == 'parar':
            return 'parar_voz'
        if not oido or es_eco_de_mi_voz(oido, contexto_eco or trozo):
            # Eco (o ruido): no interrumpirse a sí mismo. Umbral más
            # alto la próxima vez y el trozo se reanuda sin monitor
            # para no entrar en bucle con el altavoz.
            self._barge_factor = min(8.0, self._barge_factor * 1.5)
            return self._speak_trozo(trozo, generation, contexto_eco,
                                     con_barge=False)
        activado, resto = detectar_activacion(oido)
        orden = resto if activado else oido
        if not orden:
            return None  # solo «MATEO»: despierto y a escuchar
        with self._lock:
            self._partial = orden
        self._emit({'type': 'transcript', 'text': orden}, generation)
        self._remember('user', orden)
        return orden


    def _speak(self, reply, generation):
        """Habla la respuesta. Devuelve False solo si pararon la sesión
        mientras sonaba (hay que salir del ciclo); True en cualquier otro
        caso, incluida la interrupción (que vuelve a escuchar)."""
        self._set_state(HABLANDO)
        self._speak_stop.clear()
        if not self._speaker_available():
            if not self._warned_no_speaker:
                self._warned_no_speaker = True
                self._emit({'type': 'notice',
                            'message': 'La voz de respuesta no está disponible '
                                       'en este equipo: la conversación sigue '
                                       'por texto.',
                            'fatal': False}, generation)
            return True
        box = {}

        # [1.7.24 Jarvis] Se habla la versión limpia (sin Markdown ni
        # código, acotada); la completa ya quedó en el historial.
        hablable = texto_para_voz(reply)
        if not hablable:
            return True

        # [1.7.25 Jarvis] TTS por frases: en respuestas largas se habla
        # frase a frase, así la primera suena sin esperar a sintetizar
        # el resto (Piper sintetiza antes de reproducir). Las cortas van
        # de una vez, como siempre. La generación del modelo sigue
        # siendo completa antes de hablar: el motor no entrega tokens a
        # este controlador y forzar ese streaming sería un refactor
        # arriesgado; el ahorro real aquí es la síntesis.
        trozos = (dividir_en_frases(hablable) if len(hablable) > 220
                  else [hablable])

        def work():
            try:
                for trozo in trozos:
                    if self._stop_event.is_set() \
                            or self._speak_stop.is_set():
                        break
                    if self._speaker.speak(trozo) is False:
                        # Ningún motor pudo hablar: avisar una vez y no
                        # seguir fallando frase a frase en silencio.
                        box['sin_voz'] = True
                        break
            except Exception as exc:  # noqa: BLE001 - se emite como aviso
                box['error'] = exc

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        while thread.is_alive():
            thread.join(timeout=0.1)
            if self._stop_event.is_set():
                try:
                    self._speaker.stop()
                except Exception:
                    pass
                thread.join(timeout=self._join_grace)
                return False
            if self._speak_stop.is_set():
                try:
                    self._speaker.stop()
                except Exception:
                    pass
                thread.join(timeout=self._join_grace)
                self._speak_stop.clear()
                return True
        if box.get('sin_voz'):
            self._avisar_fallo_voz(generation)
        if 'error' in box:
            self._emit({'type': 'notice',
                        'message': 'No se pudo reproducir la respuesta: '
                                   + str(box['error']),
                        'fatal': False}, generation)
        return True

    def _avisar_fallo_voz(self, generation):
        """Aviso único por sesión: hay altavoz pero la frase no sonó.
        Incluye el motivo real si el altavoz lo conoce
        (`last_error`), para no quedarse mudo sin explicación."""
        if self._warned_speak_failed:
            return
        self._warned_speak_failed = True
        detalle = getattr(self._speaker, 'last_error', None)
        mensaje = ('No se pudo reproducir la respuesta en voz alta: la '
                   'conversación sigue por texto.')
        if detalle:
            mensaje += f' Motivo: {detalle}'
        self._emit({'type': 'notice', 'message': mensaje,
                    'fatal': False}, generation)

    def _speaker_available(self):
        try:
            available = self._speaker.available
        except AttributeError:
            return True  # altavoz sin `available()`: se intenta hablar igual
        try:
            return bool(available())
        except Exception:
            return False

    @staticmethod
    def _discard_wav(wav):
        try:
            Path(wav).unlink(missing_ok=True)
        except Exception:
            pass
