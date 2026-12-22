"""MATEO 1.6.10 — H-01: el cierre del micrófono ahora se confirma en el
flujo normal de voz.

HALLAZGO H-01 (ALTA, confirmado contra el código real): `close()` de
`VoiceRecorder` nunca se confirmaba en el flujo normal —la fuente se
creaba en un hilo `work` de `_run_with_timeout` (ya terminado al
cerrar) y `close()` corría en el hilo del ciclo, así que soltar la
referencia desde otro hilo no destruía el C++ (`hilo_distinto` en
`services/voice.py`, `_preparar_cierre_fuente`) y
`_liberar_grabador()` solo lo registraba como advertencia
(`services/voice_chat.py:718`).

ARREGLO (`services/voice.py`): cada grabador tiene su propio hilo Qt
con bucle de eventos (`_HiloPropietarioAudio`) y TODA la vida de la
fuente (crear, parar, destruir) se ordena a ese hilo con un ejecutor
por señal/slot. El diseño se eligió por experimentos Qt reales en
esta VM (`/tmp/exp_qt_1610.py`): la señal llega al hilo propietario y
la función corre en él; soltar la última referencia AHÍ destruye el
C++ y `destroyed` lo confirma; soltarla desde otro hilo NO lo
destruye; `deleteLater()` entregado por el bucle también destruye,
pero el borrado por referencia en el hilo propietario es síncrono y
basta; sin `QCoreApplication` no hay bucle que entregar (fallback a
ejecución directa, como antes); `QMetaObject.invokeMethod` con un
callable Python no funciona (`Q_ARG(object, ...)` no tiene
QMetaType), por eso el marshalling es una señal.

GATE (`services/voice_chat.py`, `ui/webstudio.py`): si el cierre de
un turno normal (o de un dictado) no se confirma, la sesión se para
con un error explícito y NO se arranca otra hasta reiniciar la app.

Los tests de Qt usan QObjects REALES (no mocks): un `QAudioSource`
en miniatura. QtMultimedia no se puede probar aquí (la VM no tiene
libEGL para `PySide6.QtMultimedia`), así que no hay prueba con un
`QAudioSource` real ni con micrófono real: queda pendiente en
Windows real. Y la señal `destroyed` confirma la destrucción del
objeto Qt, NO la liberación del dispositivo físico por el driver.
"""
import gc
import logging
import threading
import time
import weakref
from pathlib import Path
from types import SimpleNamespace

import pytest

QtCore = pytest.importorskip('PySide6.QtCore')

QCoreApplication = QtCore.QCoreApplication
QObject = QtCore.QObject
Signal = QtCore.Signal

import services.voice as voice  # noqa: E402
from services.voice import VoiceRecorder  # noqa: E402
from services.voice_chat import VoiceChatController  # noqa: E402
import ui.webstudio as webstudio  # noqa: E402
from ui.webstudio import Backend  # noqa: E402


@pytest.fixture(scope='module', autouse=True)
def _app_qt():
    """Una aplicación Qt para la sesión del módulo (la reutiliza si ya
    existe una de otro módulo). Sin ella no hay hilo propietario: el
    grabador cae al fallback directo."""
    app = QCoreApplication.instance()
    if app is None:
        app = QCoreApplication([])
    yield app


def esperar_hasta(condicion, timeout=5.0, mensaje='condición'):
    """Espera a que `condicion()` sea verdad, o falla con lo último visto."""
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.02)
    raise AssertionError(f'no se cumplió en {timeout} s: {mensaje}')


# ------------------------------------------------- Qt real (grabación)
class _IoQt(QObject):
    """QIODevice real en miniatura: un QObject con señal `readyRead`."""

    readyRead = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._datos = [b'\x01\x00\x02\x00\x03\x00\x04\x00']

    def readAll(self):
        return self._datos.pop(0) if self._datos else b''


class _FuenteQt(QObject):
    """QAudioSource real en miniatura: un QObject con `stop()`/`start()`.
    El `QIODevice` es hijo C++ de la fuente, como en el `QAudioSource`
    real: al morir la fuente muere también su dispositivo.

    `destruidas` registra cada fuente destruida (por referencia débil:
    la conexión a `destroyed` no debe retener la fuente, que es justo
    el fallo que cazaron los tests de 1.6.9)."""

    destruidas = []

    def __init__(self, padre=None):
        super().__init__(padre)
        self._io = _IoQt()
        self._io.setParent(self)
        self.parada = False
        ref = weakref.ref(self)
        self.destroyed.connect(lambda *a: _FuenteQt.destruidas.append(ref))

    def start(self):
        return self._io

    def stop(self):
        if _QtReal.demora_stop:
            time.sleep(_QtReal.demora_stop)
        self.parada = True


class _FormatoFalso:
    Int16 = 0

    def setSampleRate(self, value):
        pass

    def setChannelCount(self, value):
        pass

    def setSampleFormat(self, value):
        pass


class _DispositivoFalso:
    def isFormatSupported(self, fmt):
        return True


class _DispositivosFalsos:
    @staticmethod
    def audioInputs():
        return [object()]

    @staticmethod
    def defaultAudioInput():
        return _DispositivoFalso()


class _QtReal:
    """Qt mínimo con una `QAudioSource` REAL (QObject).

    `fuente_padre`: None (sin padre), un QObject, o 'auto' (crear el
    padre EN el hilo propietario, en la factoría: un padre de otro
    hilo lo rechaza Qt y no retiene nada). `demora_start` /
    `demora_stop` simulan un dispositivo lento; `puerta_start` (un
    `threading.Event`) simula un `start()` colgado hasta que el test
    la abre."""

    QAudioFormat = _FormatoFalso
    QMediaDevices = _DispositivosFalsos
    fuente_padre = None
    padre_auto = None
    demora_start = 0.0
    demora_stop = 0.0
    puerta_start = None

    @staticmethod
    def QAudioSource(device, fmt):
        if _QtReal.demora_start:
            time.sleep(_QtReal.demora_start)
        if _QtReal.puerta_start is not None:
            _QtReal.puerta_start.wait(timeout=30)
        padre = _QtReal.fuente_padre
        if padre == 'auto':
            if _QtReal.padre_auto is None:
                _QtReal.padre_auto = QObject()
            padre = _QtReal.padre_auto
        return _FuenteQt(padre=padre)


@pytest.fixture(autouse=True)
def _reset_qt_real():
    _QtReal.fuente_padre = None
    _QtReal.padre_auto = None
    _QtReal.demora_start = 0.0
    _QtReal.demora_stop = 0.0
    _QtReal.puerta_start = None
    _FuenteQt.destruidas.clear()
    yield
    _QtReal.fuente_padre = None
    _QtReal.padre_auto = None
    _QtReal.demora_start = 0.0
    _QtReal.demora_stop = 0.0
    _QtReal.puerta_start = None
    _FuenteQt.destruidas.clear()
    gc.collect()


class _AltavozFalso:
    def available(self):
        return True

    def speak(self, text):
        pass

    def stop(self):
        pass


def _controlador(tmp_path, fabrica, eventos, **kwargs):
    """Un controlador con un turno corto, listo para arrancar."""
    opciones = dict(
        respond_fn=lambda text, history, stop_event: 'De acuerdo.',
        recorder_factory=fabrica,
        transcribe_fn=lambda wav, timeout=None: 'hola',
        speaker=_AltavozFalso(),
        on_event=eventos.append,
        wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=0.1,
        mic_timeout=2.0,
        stop_timeout=2.0,
        join_grace=0.2,
    )
    opciones.update(kwargs)
    return VoiceChatController(**opciones)


# --------------------------- (a) cierre confirmado en turnos normales
def test_close_desde_otro_hilo_ahora_se_confirma():
    """EL ARREGLO, en miniatura: el grabador se crea y se arranca en un
    hilo plano (como el ciclo de voz) y `close()` se llama desde el
    hilo principal (como `_liberar_grabador` desde el ciclo). Antes de
    1.6.10 esto devolvía False y la fuente no se destruía (test
    `test_close_qt_real_desde_otro_hilo_no_se_puede_confirmar` de
    1.6.9, hoy actualizado). Ahora la fuente muere EN su hilo
    propietario, `destroyed` se emite y el hilo propietario se para
    limpio al soltar el grabador."""
    caja = {}
    listo = threading.Event()
    salir = threading.Event()

    def _ciclo():
        grabador = VoiceRecorder(qt=_QtReal)
        grabador.start()
        caja['grabador'] = grabador
        caja['hilo'] = grabador._hilo_propietario._hilo
        listo.set()
        salir.wait(timeout=10)

    hilo = threading.Thread(target=_ciclo, daemon=True)
    hilo.start()
    assert listo.wait(timeout=5.0)
    grabador = caja['grabador']
    assert grabador._hilo_propietario is not None
    inicio = time.monotonic()
    assert grabador.close() is True
    assert time.monotonic() - inicio < 2.0, 'el cierre confirmado es rápido'
    assert len(_FuenteQt.destruidas) == 1
    assert _FuenteQt.destruidas[0]() is None  # la fuente murió de verdad
    assert grabador._source is None
    # El hilo propietario sigue vivo mientras vive el grabador: se para
    # al soltarlo, no en `close()` (ver `_HiloPropietarioAudio`).
    assert grabador._hilo_propietario is not None
    hilo_propietario = caja['hilo']
    salir.set()
    hilo.join(timeout=5.0)
    del grabador
    caja.clear()
    gc.collect()
    esperar_hasta(lambda: hilo_propietario.isFinished(), timeout=5.0,
                  mensaje='que el hilo propietario se pare al soltar el '
                          'grabador')


def test_turno_completo_normal_confirma_el_cierre_y_la_sesion_sigue(tmp_path):
    """Un turno normal entero con el diseño nuevo: el turno se completa
    sin errores, el cierre se confirma (la fuente real se destruye) y
    la sesión siguiente arranca sin bloqueo. El `close()` corre en el
    hilo del ciclo y el `start()`/`stop()` en hilos `work`, como en la
    app real; el hilo propietario es el que unifica los tres."""
    grabadores = []
    eventos = []

    def fabrica():
        grabador = VoiceRecorder(qt=_QtReal, on_chunk=lambda data: None)
        grabadores.append(grabador)
        return grabador

    controlador = _controlador(tmp_path, fabrica, eventos)
    assert controlador.start() is True
    esperar_hasta(
        lambda: any(e.get('type') == 'transcript' for e in eventos),
        timeout=5.0, mensaje='que un turno complete y transcriba')
    assert len(_FuenteQt.destruidas) == 1
    assert _FuenteQt.destruidas[0]() is None
    # El hilo propietario sigue vivo mientras vive el grabador.
    assert grabadores[0]._hilo_propietario is not None
    assert not [e for e in eventos if e.get('type') == 'error'], eventos
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que pare la sesión')
    # La sesión siguiente arranca: nada quedó bloqueado.
    eventos.clear()
    assert controlador.start() is True
    esperar_hasta(
        lambda: any(e.get('type') == 'transcript' for e in eventos),
        timeout=5.0, mensaje='que el turno de la sesión nueva complete')
    assert not [e for e in eventos if e.get('type') == 'error'], eventos
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que pare la segunda sesión')
    # Al soltar los grabadores, sus hilos propietarios se paran (no
    # queda un hilo por turno).
    hilos = [g._hilo_propietario._hilo for g in grabadores]
    grabadores.clear()
    gc.collect()
    for hilo in hilos:
        esperar_hasta(lambda h=hilo: h.isFinished(), timeout=5.0,
                      mensaje='que el hilo propietario se pare al soltar '
                              'el grabador')


def test_sin_aplicacion_qt_el_fallback_directo_no_confirma_entre_hilos(monkeypatch):
    """LÍMITE DEL DISEÑO: sin `QCoreApplication` no hay bucle de eventos
    que entregar y no se crea el hilo propietario: el grabador ejecuta
    directo en el hilo que llama, como antes de 1.6.10, y el cierre
    entre hilos vuelve a no confirmarse (fail-closed). En la app real
    siempre hay QApplication, así que el fallback solo afecta a
    contextos sin Qt (pruebas sin fixture, scripts)."""
    monkeypatch.setattr(QtCore.QCoreApplication, 'instance',
                        staticmethod(lambda: None))
    caja = {}
    listo = threading.Event()

    def _ciclo():
        grabador = VoiceRecorder(qt=_QtReal)
        grabador.start()
        caja['grabador'] = grabador
        listo.set()

    hilo = threading.Thread(target=_ciclo, daemon=True)
    hilo.start()
    assert listo.wait(timeout=5.0)
    assert caja['grabador']._hilo_propietario is None
    assert caja['grabador'].close() is False
    assert _FuenteQt.destruidas == []
    hilo.join(timeout=5.0)


# --------------------------- (b) cierres tras timeout de start/stop
def test_timeout_de_start_con_exito_tardio_desbloquea_la_sesion_siguiente(tmp_path):
    """`start()` lento (0,6 s) con timeout de 0,3 s: la sesión falla con
    el error de timeout, pero el cierre defensivo corre en el hilo
    propietario cuando el `start()` termina y CONFIRMA el micrófono
    cerrado —antes de 1.6.10 ese segundo cierre corría en el `finally`
    del hilo `work` y solo confirmaba si la fuente se había creado en
    ese mismo hilo—. La sesión siguiente arranca y completa un turno."""
    _QtReal.demora_start = 0.6
    eventos = []
    controlador = _controlador(
        tmp_path, lambda: VoiceRecorder(qt=_QtReal, on_chunk=lambda d: None),
        eventos, mic_timeout=0.3, stop_timeout=2.0)
    assert controlador.start() is True
    esperar_hasta(lambda: controlador.running is False, timeout=10.0,
                  mensaje='que la sesión falle por el timeout de start()')
    errores = [e for e in eventos if e.get('type') == 'error']
    assert len(errores) == 1
    assert 'no respondió en 0.3 s' in errores[0]['message']
    assert 'puede seguir abierto' in errores[0]['message']
    # El `finally` del hilo `work` corre DESPUÉS de que la sesión pare:
    # hay que esperar a que el cierre defensivo se confirme, no solo a
    # que la sesión termine, o la sesión siguiente se negaría por una
    # carrera del test (no del código).
    esperar_hasta(
        lambda: (controlador._mic_cierre_confirmado is not None
                 and controlador._mic_cierre_confirmado.is_set()),
        timeout=10.0, mensaje='que el cierre defensivo se confirme')
    # El cierre defensivo confirmó: la sesión siguiente arranca.
    _QtReal.demora_start = 0.0
    eventos.clear()
    assert controlador.start() is True
    esperar_hasta(
        lambda: any(e.get('type') == 'transcript' for e in eventos),
        timeout=5.0, mensaje='que el turno de la sesión nueva complete')
    assert not [e for e in eventos if e.get('type') == 'error'], eventos
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que pare la sesión nueva')


def test_timeout_de_start_con_fuente_retenida_no_desbloquea(tmp_path):
    """Fail-closed del doble `cancel()`: `start()` lento (0,6 s) con
    timeout de 0,3 s Y fuente retenida por un padre C++. El primer
    cierre defensivo no confirma (la fuente sigue viva) y el segundo
    `close()` —el del `finally` del hilo— NO puede blanquearlo con un
    True trivial: la marca `_cierre_sin_confirmar` lo impide y la
    sesión siguiente se niega. Sin esa marca, el segundo `close()`
    devolvería True (fuente ya soltada) y `closed` se marcaría con el
    micrófono quizá abierto."""
    _QtReal.demora_start = 0.6
    _QtReal.fuente_padre = 'auto'
    eventos = []
    controlador = _controlador(
        tmp_path, lambda: VoiceRecorder(qt=_QtReal, on_chunk=lambda d: None),
        eventos, mic_timeout=0.3, stop_timeout=2.0)
    assert controlador.start() is True
    esperar_hasta(lambda: controlador.running is False, timeout=10.0,
                  mensaje='que la sesión falle por el timeout de start()')
    errores = [e for e in eventos if e.get('type') == 'error']
    assert len(errores) == 1
    assert 'no respondió en 0.3 s' in errores[0]['message']
    # El hilo `work` terminó (su `finally` ya reintentó el cierre): aun
    # así el cierre NO se confirmó y la sesión siguiente NO arranca.
    esperar_hasta(lambda: (controlador._mic_cierre is not None
                           and controlador._mic_cierre.is_set()),
                  timeout=10.0, mensaje='que el hilo abandonado termine')
    assert controlador.start() is False
    assert 'no terminó de cerrarse' in controlador.snapshot()['error']


def test_timeout_de_stop_con_parada_tardia_desbloquea_la_sesion_siguiente(tmp_path):
    """`stop()` lento (0,6 s) con timeout de 0,3 s: la parada se abandona
    y el cierre defensivo la reintenta en el hilo propietario cuando el
    bucle se libera; el micrófono se confirma cerrado y la sesión
    siguiente arranca. Antes de 1.6.10, si el `stop()` se había creado
    en otro hilo `work`, ese cierre tampoco se podía confirmar y la
    sesión quedaba bloqueada."""
    _QtReal.demora_stop = 0.6
    eventos = []
    controlador = _controlador(
        tmp_path, lambda: VoiceRecorder(qt=_QtReal, on_chunk=lambda d: None),
        eventos, mic_timeout=2.0, stop_timeout=0.3)
    assert controlador.start() is True
    esperar_hasta(lambda: controlador.running is False, timeout=10.0,
                  mensaje='que la sesión falle por el timeout de stop()')
    errores = [e for e in eventos if e.get('type') == 'error']
    assert len(errores) == 1
    assert 'no respondió en 0.3 s' in errores[0]['message']
    # Como en el test de `start()`: esperar a que el cierre defensivo
    # se confirme, no solo a que la sesión termine.
    esperar_hasta(
        lambda: (controlador._mic_cierre_confirmado is not None
                 and controlador._mic_cierre_confirmado.is_set()),
        timeout=10.0, mensaje='que el cierre defensivo se confirme')
    _QtReal.demora_stop = 0.0
    eventos.clear()
    assert controlador.start() is True
    esperar_hasta(
        lambda: any(e.get('type') == 'transcript' for e in eventos),
        timeout=5.0, mensaje='que el turno de la sesión nueva complete')
    assert not [e for e in eventos if e.get('type') == 'error'], eventos
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que pare la sesión nueva')


def test_timeout_de_start_colgado_bloquea_la_sesion_siguiente(tmp_path):
    """Fail-closed: `start()` colgado (no vuelve nunca por sí solo) —
    el cierre defensivo no puede entrar en el bucle propietario
    atascado y NO confirma; la sesión siguiente se niega con el error
    explícito del timeout. La puerta se abre al final para que el hilo
    abandonado termine limpio y no quede colgado tras el test."""
    puerta = threading.Event()
    _QtReal.puerta_start = puerta
    eventos = []
    controlador = _controlador(
        tmp_path, lambda: VoiceRecorder(qt=_QtReal, on_chunk=lambda d: None),
        eventos, mic_timeout=0.3, stop_timeout=2.0)
    try:
        assert controlador.start() is True
        esperar_hasta(lambda: controlador.running is False, timeout=10.0,
                      mensaje='que la sesión falle por el timeout de start()')
        errores = [e for e in eventos if e.get('type') == 'error']
        assert len(errores) == 1
        assert 'no respondió en 0.3 s' in errores[0]['message']
        # El cierre no se confirmó: la sesión siguiente NO arranca.
        eventos.clear()
        assert controlador.start() is False
        assert 'no terminó de cerrarse' in controlador.snapshot()['error']
    finally:
        puerta.set()  # el `start()` abandonado termina y se cierra
        time.sleep(0.5)


# --------------------------- (c) gate del flujo normal
def test_sesion_nueva_no_arranca_si_el_cierre_del_turno_fallo(tmp_path, caplog):
    """GATE DEL FLUJO NORMAL: la fuente queda retenida por un padre C++
    (creado en el hilo propietario, donde sí retiene) y `close()` no
    confirma el cierre tras un turno por lo demás normal. La sesión se
    para con un error FATAL y explícito, y la sesión siguiente se niega
    con ese mismo mensaje: antes de 1.6.10 el turno seguía como si
    nada y solo quedaba una advertencia en el log."""
    _QtReal.fuente_padre = 'auto'
    eventos = []
    controlador = _controlador(
        tmp_path, lambda: VoiceRecorder(qt=_QtReal, on_chunk=lambda d: None),
        eventos)
    assert controlador.start() is True
    esperar_hasta(lambda: controlador.running is False, timeout=10.0,
                  mensaje='que la sesión pare por el cierre no confirmado')
    errores = [e for e in eventos if e.get('type') == 'error']
    assert len(errores) == 1
    assert errores[0]['fatal'] is True
    assert 'no se pudo cerrar de forma confirmada tras el turno' in errores[0]['message']
    assert 'reinicie la aplicación' in errores[0]['message']
    assert not [e for e in eventos if e.get('type') == 'transcript'], (
        'el turno abortado no se transcribe')
    # La sesión siguiente NO arranca y el error lo dice claro.
    eventos.clear()
    assert controlador.start() is False
    assert 'no se pudo cerrar de forma confirmada tras el turno' in (
        controlador.snapshot()['error'])
    assert controlador.running is False


# --------------------------- (d) regresión 1.6.9: defensivo y dictado
def _backend(**attrs):
    backend = Backend.__new__(Backend)
    backend.window = SimpleNamespace()
    backend.attachments = []
    backend._previews = {}
    backend._voice_thread = None
    backend.emit_state = lambda: None
    backend.notice = SimpleNamespace(emit=lambda *a: None)
    backend.failed = SimpleNamespace(emit=lambda *a: None)
    backend.voiceStopped = SimpleNamespace(emit=lambda *a: None)
    backend.voiceTranscribed = SimpleNamespace(emit=lambda *a: None)
    backend._voice_state = lambda: {'ready': True}
    for clave, valor in attrs.items():
        setattr(backend, clave, valor)
    return backend


class _GrabadorFalso:
    """Imita a VoiceRecorder: registra start/stop/close."""
    instancias = []

    def __init__(self, *, cerrar_ok=True):
        self.cerrar_ok = cerrar_ok
        self.llamadas = []
        _GrabadorFalso.instancias.append(self)

    def start(self):
        self.llamadas.append('start')

    def stop(self, ruta):
        self.llamadas.append('stop')
        return Path(ruta)

    def close(self):
        self.llamadas.append('close')
        return self.cerrar_ok


@pytest.fixture(autouse=True)
def _limpiar_instancias():
    _GrabadorFalso.instancias.clear()
    yield
    _GrabadorFalso.instancias.clear()


def test_dictado_con_cierre_no_confirmado_bloquea_el_siguiente_dictado(
        monkeypatch, tmp_path, caplog):
    """GATE DEL DICTADO: si `close()` no confirma tras un dictado, el
    próximo dictado se niega con un error explícito (cada dictado crea
    un grabador nuevo; abrirlo con el anterior quizá abierto es lo que
    el gate impide). La transcripción del turno abortado sigue igual."""
    fallos = []
    monkeypatch.setattr(webstudio, 'VoiceRecorder', _GrabadorFalso)
    monkeypatch.setattr(webstudio, 'transcribe', lambda wav: 'hola')
    monkeypatch.setattr(webstudio, 'DATA', tmp_path)
    backend = _backend()
    backend.failed = SimpleNamespace(emit=lambda msg: fallos.append(msg))
    monkeypatch.setattr(webstudio, 'VoiceRecorder',
                        lambda: _GrabadorFalso(cerrar_ok=False))
    backend.startVoiceRecording()
    with caplog.at_level(logging.WARNING):
        backend.stopVoiceRecording()
    assert 'no se pudo cerrar' in caplog.text.lower()
    assert _GrabadorFalso.instancias[0].llamadas == ['start', 'stop', 'close']
    # El siguiente dictado NO arranca y el error lo dice claro.
    backend.startVoiceRecording()
    assert len(_GrabadorFalso.instancias) == 1, (
        'no se creó otro grabador con el micrófono quizá abierto')
    assert fallos, 'el dictado negado avisa con un error'
    assert 'no se pudo cerrar de forma confirmada' in fallos[-1]
    assert 'Reinicia la aplicación' in fallos[-1]


def test_dictado_qt_real_cierra_confirmado_y_permite_otro_dictado(
        monkeypatch, tmp_path):
    """REGRESIÓN: el dictado con Qt real (hilo propietario) cierra
    confirmado y el dictado siguiente arranca sin gate. El `close()`
    corre en el hilo de la interfaz y la fuente vive en su hilo
    propietario."""
    monkeypatch.setattr(webstudio, 'VoiceRecorder',
                        lambda: VoiceRecorder(qt=_QtReal))
    monkeypatch.setattr(webstudio, 'transcribe', lambda wav: 'hola')
    monkeypatch.setattr(webstudio, 'DATA', tmp_path)
    backend = _backend()
    backend.startVoiceRecording()
    assert getattr(backend, '_voice_recorder', None) is not None
    backend.stopVoiceRecording()
    assert getattr(backend, '_voice_recorder', None) is None
    assert getattr(backend, '_voice_cierre_sin_confirmar', False) is False
    assert len(_FuenteQt.destruidas) == 1
    assert _FuenteQt.destruidas[0]() is None
    backend.startVoiceRecording()
    assert getattr(backend, '_voice_recorder', None) is not None
    backend.stopVoiceRecording()
    assert len(_FuenteQt.destruidas) == 2
