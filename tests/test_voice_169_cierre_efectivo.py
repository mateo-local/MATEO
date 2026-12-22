"""MATEO 1.6.9 — cierre EFECTIVO del micrófono y `_liberar_grabador`.

HALLAZGO 2 (ALTA, P0 — verificado contra el código real y con Qt real
en esta VM): `VoiceRecorder.close()` devolvía True si `stop()` y
`deleteLater()` no lanzaban excepciones, pero eso solo confirmaba que
se PIDIO la destrucción. Peor: verificado con Qt real, `deleteLater()`
sin bucle de eventos en el hilo propietario no solo no se entrega
nunca, sino que además BLOQUEA la destrucción por soltar la referencia
(el objeto queda retenido por el borrado pendiente) —el diseño anterior
dejaba la fuente viva y el micrófono potencialmente abierto aunque
`close()` devolviera True. Arreglo (`services/voice.py`):
`close()` ya NO llama a `deleteLater()`; destruye la fuente soltando
la última referencia y lo CONFIRMA con la señal `destroyed` del objeto
(la destrucción por referencia es síncrona, verificada en los
experimentos `/tmp/exp_qt_cierre.py` y `/tmp/exp_qt_cierre2.py`:
sin `deleteLater()` el objeto muere al soltar la ref; con
`deleteLater()` pendiente, no; `QCoreApplication.processEvents()` NO
entrega el borrado diferido; solo lo entrega un `QEventLoop` en
ejecución en el hilo propietario). Si la señal no se emite en el plazo,
el cierre NO se confirma (fail-closed). Y
`VoiceChatController._liberar_grabador()` (`services/voice_chat.py`)
ya no ignora el resultado de `close()`: si no se confirma, registra
una advertencia en el log y devuelve False, sin romper el turno.

Los tests de Qt usan QObjects REALES (no mocks): un `QAudioSource` en
miniatura que es un QObject de verdad. QtMultimedia no se puede probar
aquí (la VM perdió libEGL y `PySide6.QtMultimedia` no importa), así que
no hay prueba con un `QAudioSource` real ni con micrófono real: queda
pendiente en Windows real, y así queda documentado en el docstring de
`close()`.

[1.6.10, H-01] Tres tests de este archivo cambiaron de sentido porque
el arreglo (hilo propietario del QAudioSource + ejecutor por
señal/slot) elimina el límite que documentaban: el cierre entre hilos
ahora se confirma, el padre retenedor debe vivir en el hilo
propietario y el turno con cierre no confirmado para la sesión (gate
del flujo normal). Cada uno lo dice en su docstring; la prueba a fondo
está en `tests/test_voice_1610_cierre_hilo_propietario.py`.
"""
import gc
import logging
import threading
import time
import weakref
from pathlib import Path

import pytest

QtCore = pytest.importorskip('PySide6.QtCore')
shiboken6 = pytest.importorskip('shiboken6')

QCoreApplication = QtCore.QCoreApplication
QObject = QtCore.QObject
Signal = QtCore.Signal

import services.voice as voice  # noqa: E402
from services.voice import VoiceRecorder  # noqa: E402
from services.voice_chat import VoiceChatController  # noqa: E402


@pytest.fixture(scope='module', autouse=True)
def _app_qt():
    """Una aplicación Qt para la sesión del módulo (la reutiliza si ya
    existe una de otro módulo, p. ej. test_ui). Sin ella no hay señales
    ni `deleteLater()` que probar."""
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
    real: al morir la fuente muere también su dispositivo."""

    def __init__(self, padre=None):
        super().__init__(padre)
        self._io = _IoQt()
        self._io.setParent(self)
        self.parada = False

    def start(self):
        return self._io

    def stop(self):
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
    """Qt mínimo con una `QAudioSource` REAL (QObject). `fuente_padre`
    permite simular una fuente poseída por C++ (con padre vivo): soltar
    la referencia del grabador no la destruye. [1.6.10] `'auto'` crea
    el padre EN el hilo propietario (la factoría corre ahí): un padre
    de otro hilo lo rechaza Qt y no retiene nada."""

    QAudioFormat = _FormatoFalso
    QMediaDevices = _DispositivosFalsos
    fuente_padre = None
    padre_auto = None

    @staticmethod
    def QAudioSource(device, fmt):
        padre = _QtReal.fuente_padre
        if padre == 'auto':
            if _QtReal.padre_auto is None:
                _QtReal.padre_auto = QObject()
            padre = _QtReal.padre_auto
        return _FuenteQt(padre=padre)


@pytest.fixture(autouse=True)
def _sin_padre():
    _QtReal.fuente_padre = None
    _QtReal.padre_auto = None
    yield
    _QtReal.fuente_padre = None
    _QtReal.padre_auto = None


# --------------------------- HALLAZGO 2a: confirmación efectiva (Qt real)
def test_close_qt_real_destruye_la_fuente_y_lo_confirma():
    """La fuente es un QObject real: `close()` devuelve True, la señal
    `destroyed` se emite y nadie retiene la fuente (el envoltorio
    muere). Si `close()` siguiera llamando a `deleteLater()`, este test
    fallaría: con un borrado diferido pendiente, soltar la referencia
    no destruye el objeto (verificado en el experimento)."""
    grabador = VoiceRecorder(qt=_QtReal)
    grabador.start()
    ref = weakref.ref(grabador._source)
    destruida = []
    grabador._source.destroyed.connect(lambda: destruida.append(True))
    assert grabador.close() is True
    assert destruida == [True]
    assert ref() is None
    assert grabador._source is None
    assert grabador._io is None
    assert grabador._recording is False


def test_close_qt_real_desde_otro_hilo_ahora_se_confirma():
    """[1.6.10, H-01] ESTE TEST CAMBIÓ DE SENTIDO: antes documentaba el
    límite verificado (si `close()` se llamaba desde un hilo distinto
    al propietario de la fuente, la destrucción NO se podía confirmar
    —soltar la referencia desde otro hilo no destruye el C++, ni
    siquiera con el hilo propietario ya terminado; tampoco lo hacen
    `deleteLater()`, `moveToThread()` ni `shiboken6.delete()`—) y
    `close()` devolvía False sin esperar el plazo. Ese era el caso del
    flujo normal de voz. El arreglo (hilo propietario + ejecutor por
    señal/slot) hace que `close()` desde otro hilo SÍ confirme: la
    fuente muere en su hilo propietario, `destroyed` se emite y el
    cierre es rápido. La prueba a fondo está en
    `tests/test_voice_1610_cierre_hilo_propietario.py`."""
    caja = {}
    listo = threading.Event()
    salir = threading.Event()

    def _ciclo():
        grabador = VoiceRecorder(qt=_QtReal)
        grabador.start()
        caja['grabador'] = grabador
        destruida = []
        grabador._source.destroyed.connect(lambda: destruida.append(True))
        caja['destruida'] = destruida
        listo.set()
        salir.wait(timeout=10)

    hilo = threading.Thread(target=_ciclo, daemon=True)
    hilo.start()
    assert listo.wait(timeout=5.0)
    inicio = time.monotonic()
    assert caja['grabador'].close() is True
    assert time.monotonic() - inicio < 2.0, 'el cierre confirmado es rápido'
    assert caja['destruida'] == [True]  # la destrucción se confirmó
    assert caja['grabador']._source is None  # las refs se sueltan igual
    salir.set()
    hilo.join(timeout=5.0)


def test_close_qt_real_con_padre_no_se_confirma():
    """SENSIBILIDAD: la fuente tiene un padre C++ vivo, así que soltar
    la referencia del grabador NO la destruye: su señal `destroyed` no
    se emite y `close()` devuelve False (no afirma que el micrófono
    está cerrado). La fuente sigue viva —`padre.children()` la
    muestra— hasta que muere el padre. Si la confirmación fuera un
    formalismo, este test fallaría. [1.6.10] El padre se crea en el
    hilo propietario (`fuente_padre = 'auto'`): un padre del hilo
    principal lo rechaza Qt (otro hilo) y no retendría nada."""
    _QtReal.fuente_padre = 'auto'
    try:
        grabador = VoiceRecorder(qt=_QtReal)
        grabador.start()
        assert grabador.close() is False
        padre = _QtReal.padre_auto
        assert len(padre.children()) == 1  # la fuente sigue viva
        assert grabador._source is None  # las refs se sueltan igual
    finally:
        _QtReal.fuente_padre = None
        _QtReal.padre_auto = None
        gc.collect()


def test_close_qt_real_permite_volver_a_grabar():
    """Cerrar y volver a abrir con Qt real: cada `start()` crea una
    fuente nueva."""
    grabador = VoiceRecorder(qt=_QtReal)
    grabador.start()
    assert grabador.close() is True
    grabador.start()
    assert grabador._recording is True
    assert grabador.close() is True


def test_close_qt_real_con_stop_que_falla_devuelve_false():
    """Parar la fuente falla: el cierre no se confirma aunque la
    fuente se destruya después (el `stop()` fallido ya es un no)."""

    class _FuenteQueNoPara(_FuenteQt):
        def stop(self):
            raise RuntimeError('El dispositivo no responde al stop.')

    class _QtRoto(_QtReal):
        @staticmethod
        def QAudioSource(device, fmt):
            return _FuenteQueNoPara()

    grabador = VoiceRecorder(qt=_QtRoto)
    grabador.start()
    assert grabador.close() is False
    assert grabador._source is None


# --------------------------- HALLAZGO 2a: fakes (sensibilidad del cableado)
class _Senal:
    def __init__(self):
        self.handlers = []

    def connect(self, fn):
        self.handlers.append(fn)

    def emit(self):
        for fn in self.handlers:
            fn()


class _IoFalso:
    def __init__(self):
        self.readyRead = _Senal()

    def readAll(self):
        return b'\x01\x00'


class _FuenteFalsa:
    """QAudioSource mockeado con señal `destroyed` que se emite en
    `__del__`, como en un QObject real. `retener` simula una fuente
    poseída por C++: nunca se destruye. `delete_roto` simula un
    `deleteLater()` que explota."""

    _retenidas = []

    def __init__(self, falla_stop=False, retener=False, delete_roto=False):
        self._io = _IoFalso()
        self.parada = False
        self.destroyed = _Senal()
        self._falla_stop = falla_stop
        self._delete_roto = delete_roto
        if retener:
            _FuenteFalsa._retenidas.append(self)

    def __del__(self):
        try:
            self.destroyed.emit()
        except Exception:
            pass

    def start(self):
        return self._io

    def stop(self):
        if self._falla_stop:
            raise RuntimeError('El dispositivo no responde al stop.')
        self.parada = True

    def deleteLater(self):
        if self._delete_roto:
            raise RuntimeError('No se pudo programar el borrado.')


def _qt_falso(**kwargs):
    class _Qt:
        QAudioFormat = _FormatoFalso
        QAudioSource = lambda device, fmt: _FuenteFalsa(**kwargs)  # noqa: E731
        QMediaDevices = _DispositivosFalsos

    return _Qt


class _FuenteSinSenal:
    """Fuente sin señal `destroyed` (mock antiguo): no hay nada que
    observar y se mantiene la semántica anterior (True si parar no
    falló)."""

    def __init__(self):
        self._io = _IoFalso()
        self.parada = False

    def start(self):
        return self._io

    def stop(self):
        self.parada = True


def _qt_sin_senal():
    class _Qt:
        QAudioFormat = _FormatoFalso
        QAudioSource = lambda device, fmt: _FuenteSinSenal()  # noqa: E731
        QMediaDevices = _DispositivosFalsos

    return _Qt


@pytest.fixture(autouse=True)
def _limpiar_retenidas():
    _FuenteFalsa._retenidas.clear()
    yield
    _FuenteFalsa._retenidas.clear()


def test_close_no_llama_a_delete_later():
    """Si `close()` llamara a `deleteLater()`, este test fallaría: la
    fuente finge que `deleteLater()` explota. La ausencia de la llamada
    es el arreglo: un borrado diferido pendiente impediría la
    destrucción por referencia."""
    grabador = VoiceRecorder(qt=_qt_falso(delete_roto=True))
    grabador.start()
    assert grabador.close() is True


def test_close_con_senal_que_nunca_dispara_devuelve_false():
    """La fuente tiene señal `destroyed` pero nunca se destruye
    (retenida): el cierre NO se confirma."""
    grabador = VoiceRecorder(qt=_qt_falso(retener=True))
    grabador.start()
    assert grabador.close() is False
    assert grabador._source is None


def test_close_sin_senal_destroyed_mantiene_best_effort():
    """Sin señal `destroyed` no hay nada que observar: True si parar no
    falló (semántica anterior, documentada en el docstring)."""
    grabador = VoiceRecorder(qt=_qt_sin_senal())
    grabador.start()
    assert grabador.close() is True


# --------------------------- HALLAZGO 2b: `_liberar_grabador`
class _GrabadorCierre:
    def __init__(self, cierre=True):
        self.cierre = cierre  # True, False, None o una excepción
        self.cierres = 0

    def close(self):
        self.cierres += 1
        if isinstance(self.cierre, Exception):
            raise self.cierre
        return self.cierre


class _GrabadorSinClose:
    pass


def test_liberar_grabador_devuelve_false_y_avisa_si_no_se_confirma(caplog):
    """El resultado de `close()` ya no se ignora en el flujo normal:
    un cierre no confirmado se registra como advertencia y se devuelve
    False (sin afirmar que el micrófono quedó cerrado)."""
    caplog.set_level(logging.WARNING)
    assert VoiceChatController._liberar_grabador(
        _GrabadorCierre(cierre=False)) is False
    assert 'No se pudo confirmar el cierre del micrófono' in caplog.text
    assert 'puede seguir abierto' in caplog.text


def test_liberar_grabador_devuelve_false_y_avisa_si_close_lanza(caplog):
    caplog.set_level(logging.WARNING)
    assert VoiceChatController._liberar_grabador(_GrabadorCierre(
        cierre=RuntimeError('No se pudo liberar.'))) is False
    assert 'No se pudo confirmar el cierre del micrófono' in caplog.text


def test_liberar_grabador_devuelve_true_si_se_confirma(caplog):
    caplog.set_level(logging.WARNING)
    assert VoiceChatController._liberar_grabador(
        _GrabadorCierre(cierre=True)) is True
    assert 'No se pudo confirmar el cierre del micrófono' not in caplog.text


def test_liberar_grabador_trata_none_como_confirmado(caplog):
    """Misma convención que el cierre defensivo: un `close()` que no
    devuelve nada sin levantar error cuenta como confirmado."""
    caplog.set_level(logging.WARNING)
    assert VoiceChatController._liberar_grabador(
        _GrabadorCierre(cierre=None)) is True
    assert 'No se pudo confirmar el cierre del micrófono' not in caplog.text


def test_liberar_grabador_sin_close_devuelve_true(caplog):
    """Grabador sin `close()`: no hay nada que confirmar."""
    caplog.set_level(logging.WARNING)
    assert VoiceChatController._liberar_grabador(_GrabadorSinClose()) is True
    assert 'No se pudo confirmar el cierre del micrófono' not in caplog.text


# --------------------------- HALLAZGO 2b: un turno completo
class _GrabadorTurno:
    """Grabador mínimo para un turno completo: `close()` no confirma."""

    def __init__(self):
        self.cierres = 0

    def start(self):
        pass

    def stop(self, path):
        Path(path).write_bytes(b'\x00\x00')
        return Path(path)

    def close(self):
        self.cierres += 1
        return False


class _AltavozFalso:
    def available(self):
        return True

    def speak(self, text):
        pass

    def stop(self):
        pass


def test_turno_completo_con_cierre_no_confirmado_para_la_sesion(tmp_path, caplog):
    """[1.6.10] ESTE TEST CAMBIÓ DE SENTIDO: antes un turno normal con
    `close()` que no confirma se completaba igual (no se rompía nada),
    solo quedaba la advertencia en el log y el bloqueo estricto era
    solo el del camino defensivo tras timeout. Ahora el gate del flujo
    normal para la sesión con un error FATAL y explícito, el turno no
    se transcribe y la sesión siguiente NO arranca hasta reiniciar la
    app. La prueba a fondo está en
    `tests/test_voice_1610_cierre_hilo_propietario.py`."""
    caplog.set_level(logging.WARNING)
    grabador = _GrabadorTurno()
    eventos = []
    controlador = VoiceChatController(
        respond_fn=lambda text, history, stop_event: 'De acuerdo.',
        recorder_factory=lambda: grabador,
        transcribe_fn=lambda wav, timeout=None: 'hola',
        speaker=_AltavozFalso(),
        on_event=eventos.append,
        wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=0.1,
        mic_timeout=2.0,
        stop_timeout=2.0,
        join_grace=0.2,
    )
    assert controlador.start() is True
    esperar_hasta(lambda: grabador.cierres >= 1, timeout=5.0,
                  mensaje='que un turno complete y libere el grabador')
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que la sesión pare por el cierre no confirmado')
    assert 'No se pudo confirmar el cierre del micrófono' in caplog.text
    errores = [e for e in eventos if e.get('type') == 'error']
    assert len(errores) == 1
    assert errores[0]['fatal'] is True
    assert 'no se pudo cerrar de forma confirmada tras el turno' in (
        errores[0]['message'])
    assert not [e for e in eventos if e.get('type') == 'transcript'], (
        'el turno abortado no se transcribe')
    assert controlador.start() is False
    assert 'no se pudo cerrar de forma confirmada tras el turno' in (
        controlador.snapshot()['error'])
