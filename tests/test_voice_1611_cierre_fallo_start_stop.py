"""MATEO 1.6.11 — H-01 (resto): el cierre defensivo también en los
fallos ordinarios de `start()`/`stop()`.

HALLAZGO H-01 (re-auditoría de 1.6.10, parcialmente corregido): la
arquitectura de 1.6.10 SÍ está implementada (hilo propietario,
ejecutor por señales, gates de conversación y dictado), pero quedaba
un camino sin el mismo tratamiento defensivo, verificado contra el
código real antes de arreglarlo:

- `services/voice_chat.py:674-691` (`_listen_turn`): si
  `recorder.start()` lanzaba una excepción ORDINARIA,
  `_run_with_timeout` devolvía `ok=False` sin llamar a `cancel` (el
  `cancel` solo corre con timeout, y en el `finally` del hilo `work`
  solo si `cancel_event` se marcó por un timeout) y el controlador
  solo emitía el error y soltaba el grabador: sin
  `_cerrar_grabador_defensivo()`, sin `_liberar_grabador()` y sin
  gate. Lo mismo en `stop()` (`:710-730`).
- `services/voice.py:2605-2608` (`_start_en_propietario`): la fuente
  se creaba ANTES de comprobar `source.start()`: si devolvía None o
  fallaba, la fuente quedaba creada en `self._source` sin pasar por
  el cierre explícito.
- `ui/webstudio.py:1840-1846` (`stopVoiceRecording`): si
  `recorder.stop()` fallaba, se emitía el error y se soltaba el
  grabador sin `close()` ni gate (el `start()` del dictado SÍ lo
  tenía desde 1.6.9 —ver `test_start_fallido_cierra_el_grabador`—).
- `VoiceRecorder.__del__` (`services/voice.py:2513`) solo para el
  hilo propietario: no sustituye la confirmación de destrucción de
  la fuente; por eso el arreglo es que los caminos explícitos corran
  antes de soltar el grabador, no tocar `__del__`.

ARREGLO (1.6.11):
- `voice_chat._listen_turn`: excepción ordinaria de `start()` o de
  `stop()` → cierre defensivo inmediato (el hilo `work` ya terminó:
  no hay operación abandonada en vuelo, así que el tratamiento de
  timeout NO aplica —no se declara cerrado nada antes de que termine
  una operación abandonada—) y gate si no se confirma.
- `voice._start_en_propietario`: si `start()` devuelve None o falla,
  la fuente creada se destruye por `_close_en_propietario()` con
  confirmación antes de re-lanzar el error.
- `webstudio.stopVoiceRecording`: mismo cierre defensivo y mismo
  gate que en `start()`; además `startVoiceRecording` ya no marca el
  gate si el constructor de `VoiceRecorder()` falla (antes el
  `except` llamaba a `close()` sobre un nombre sin ligar y el gate
  quedaba puesto sin haber abierto nada).

Los tests de Qt usan QObjects REALES en miniatura como en
`test_voice_1610_cierre_hilo_propietario.py` (PySide6.QtMultimedia
no importa en esta VM; no se exige). La señal `destroyed` confirma
la destrucción del objeto Qt, NO la liberación del dispositivo
físico por el driver.
"""
import gc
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
from services.voice import VoiceInputError, VoiceRecorder  # noqa: E402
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
        # [1.6.11] Los dos fallos de `start()` que el arreglo cubre:
        # devolver None (sin IO válido) y lanzar una excepción, con la
        # fuente ya creada en ambos casos.
        if _QtReal.fallar_start:
            raise RuntimeError('la fuente no arranca')
        if _QtReal.start_devuelve_none:
            return None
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

    `start_devuelve_none` / `fallar_start` simulan los fallos de
    `start()` de 1.6.11; `demora_start` / `demora_stop` simulan un
    dispositivo lento (como en 1.6.10)."""

    QAudioFormat = _FormatoFalso
    QMediaDevices = _DispositivosFalsos
    fuente_padre = None
    padre_auto = None
    demora_start = 0.0
    demora_stop = 0.0
    puerta_start = None
    start_devuelve_none = False
    fallar_start = False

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
    _QtReal.start_devuelve_none = False
    _QtReal.fallar_start = False
    _FuenteQt.destruidas.clear()
    yield
    _QtReal.fuente_padre = None
    _QtReal.padre_auto = None
    _QtReal.demora_start = 0.0
    _QtReal.demora_stop = 0.0
    _QtReal.puerta_start = None
    _QtReal.start_devuelve_none = False
    _QtReal.fallar_start = False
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


class _GrabadorFalso:
    """Imita a VoiceRecorder: registra start/stop/close y puede fallar
    en `start()` o en `stop()` con una excepción ordinaria."""

    instancias = []

    def __init__(self, *, cerrar_ok=True, fallar_start=False,
                 fallar_stop=False):
        self.cerrar_ok = cerrar_ok
        self.fallar_start = fallar_start
        self.fallar_stop = fallar_stop
        self.llamadas = []
        _GrabadorFalso.instancias.append(self)

    def start(self):
        self.llamadas.append('start')
        if self.fallar_start:
            raise RuntimeError('el micrófono no arranca')

    def stop(self, ruta):
        self.llamadas.append('stop')
        if self.fallar_stop:
            raise RuntimeError('no se pudo parar la grabación')
        return Path(ruta)

    def close(self):
        self.llamadas.append('close')
        return self.cerrar_ok


@pytest.fixture(autouse=True)
def _limpiar_instancias():
    _GrabadorFalso.instancias.clear()
    yield
    _GrabadorFalso.instancias.clear()


def _fabrica_secuencial(*grabadores):
    """Factoría que entrega los grabadores dados en orden; si se piden
    más, crea grabadores buenos nuevos."""
    cola = list(grabadores)

    def fabrica():
        if cola:
            return cola.pop(0)
        return _GrabadorFalso()

    return fabrica


# --------------------------- (a) start() con excepción ordinaria
def test_start_con_excepcion_cierra_defensivo_y_bloquea_si_no_se_confirma(
        tmp_path):
    """CAMINO (a): `start()` lanza una excepción ordinaria y el cierre
    defensivo NO confirma → la sesión falla con error fatal, el
    grabador se cerró defensivamente (stop + close) y la sesión
    siguiente NO arranca (gate). Antes de 1.6.11 el error se emitía y
    el grabador se soltaba sin cerrarlo ni bloquear."""
    eventos = []
    controlador = _controlador(
        tmp_path,
        lambda: _GrabadorFalso(fallar_start=True, cerrar_ok=False),
        eventos)
    assert controlador.start() is True
    esperar_hasta(lambda: controlador.running is False, timeout=10.0,
                  mensaje='que la sesión falle por el start() fallido')
    errores = [e for e in eventos if e.get('type') == 'error']
    assert len(errores) == 1
    assert errores[0]['fatal'] is True
    assert 'el micrófono no arranca' in errores[0]['message']
    assert 'reinicie la aplicación' in errores[0]['message']
    grabador = _GrabadorFalso.instancias[0]
    assert grabador.llamadas == ['start', 'stop', 'close'], (
        'el cierre defensivo corre tras el start() fallido')
    # La sesión siguiente NO arranca y el error lo dice claro.
    eventos.clear()
    assert controlador.start() is False
    assert 'reinicie la aplicación' in controlador.snapshot()['error']


def test_start_con_excepcion_sin_gate_si_el_cierre_se_confirma(tmp_path):
    """CAMINO (a), cierre confirmado: `start()` falla pero el cierre
    defensivo SÍ confirma → la sesión falla con el error, pero la
    sesión siguiente arranca y completa un turno (no hay gate
    espurio)."""
    eventos = []
    controlador = _controlador(
        tmp_path,
        _fabrica_secuencial(
            _GrabadorFalso(fallar_start=True, cerrar_ok=True)),
        eventos)
    assert controlador.start() is True
    esperar_hasta(lambda: controlador.running is False, timeout=10.0,
                  mensaje='que la sesión falle por el start() fallido')
    errores = [e for e in eventos if e.get('type') == 'error']
    assert len(errores) == 1
    assert 'el micrófono no arranca' in errores[0]['message']
    assert _GrabadorFalso.instancias[0].llamadas == [
        'start', 'stop', 'close']
    # Sin gate: la sesión siguiente arranca y completa un turno.
    eventos.clear()
    assert controlador.start() is True
    esperar_hasta(
        lambda: any(e.get('type') == 'transcript' for e in eventos),
        timeout=5.0, mensaje='que el turno de la sesión nueva complete')
    assert not [e for e in eventos if e.get('type') == 'error'], eventos
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que pare la sesión nueva')


# --------------------------- (b) stop() con excepción ordinaria
def test_stop_con_excepcion_cierra_defensivo_y_bloquea_si_no_se_confirma(
        tmp_path):
    """CAMINO (b): `stop()` lanza una excepción ordinaria y el cierre
    defensivo NO confirma → el turno falla con error fatal, el
    grabador se cerró defensivamente (el `stop()` defensivo también
    falla y luego `close()`) y la sesión siguiente NO arranca (gate).
    Antes de 1.6.11 el error se emitía y el grabador se soltaba sin
    cerrarlo ni bloquear."""
    eventos = []
    controlador = _controlador(
        tmp_path,
        lambda: _GrabadorFalso(fallar_stop=True, cerrar_ok=False),
        eventos)
    assert controlador.start() is True
    esperar_hasta(lambda: controlador.running is False, timeout=10.0,
                  mensaje='que la sesión falle por el stop() fallido')
    errores = [e for e in eventos if e.get('type') == 'error']
    assert len(errores) == 1
    assert errores[0]['fatal'] is True
    assert 'no se pudo parar la grabación' in errores[0]['message']
    assert 'reinicie la aplicación' in errores[0]['message']
    grabador = _GrabadorFalso.instancias[0]
    assert grabador.llamadas == ['start', 'stop', 'stop', 'close'], (
        'el stop() del turno, el stop() defensivo y el close()')
    # La sesión siguiente NO arranca y el error lo dice claro.
    eventos.clear()
    assert controlador.start() is False
    assert 'reinicie la aplicación' in controlador.snapshot()['error']


def test_stop_con_excepcion_sin_gate_si_el_cierre_se_confirma(tmp_path):
    """CAMINO (b), cierre confirmado: `stop()` falla pero el cierre
    defensivo SÍ confirma → el turno falla con el error, pero la
    sesión siguiente arranca y completa un turno (no hay gate
    espurio)."""
    eventos = []
    controlador = _controlador(
        tmp_path,
        _fabrica_secuencial(
            _GrabadorFalso(fallar_stop=True, cerrar_ok=True)),
        eventos)
    assert controlador.start() is True
    esperar_hasta(lambda: controlador.running is False, timeout=10.0,
                  mensaje='que la sesión falle por el stop() fallido')
    errores = [e for e in eventos if e.get('type') == 'error']
    assert len(errores) == 1
    assert 'no se pudo parar la grabación' in errores[0]['message']
    assert _GrabadorFalso.instancias[0].llamadas == [
        'start', 'stop', 'stop', 'close']
    # Sin gate: la sesión siguiente arranca y completa un turno.
    eventos.clear()
    assert controlador.start() is True
    esperar_hasta(
        lambda: any(e.get('type') == 'transcript' for e in eventos),
        timeout=5.0, mensaje='que el turno de la sesión nueva complete')
    assert not [e for e in eventos if e.get('type') == 'error'], eventos
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que pare la sesión nueva')


# --------------------------- (c) start() sin IO válido / que falla
def test_start_que_devuelve_none_destruye_la_fuente_con_confirmacion():
    """CAMINO (c): `source.start()` devuelve None (sin IO válido) con
    la fuente ya creada → `VoiceRecorder.start()` levanta
    `VoiceInputError`, pero ANTES la fuente se destruye por el camino
    explícito con confirmación (señal `destroyed`): no queda colgada
    y el `close()` posterior devuelve True (sin marca espuria)."""
    _QtReal.start_devuelve_none = True
    grabador = VoiceRecorder(qt=_QtReal)
    with pytest.raises(VoiceInputError, match='No se pudo abrir'):
        grabador.start()
    assert grabador._source is None
    assert len(_FuenteQt.destruidas) == 1
    assert _FuenteQt.destruidas[0]() is None  # la fuente murió de verdad
    assert grabador.close() is True
    del grabador
    gc.collect()


def test_start_que_falla_destruye_la_fuente_con_confirmacion():
    """CAMINO (c), variante excepción: `source.start()` lanza una
    excepción con la fuente ya creada → se destruye por el camino
    explícito con confirmación antes de re-lanzar el error, y el
    `close()` posterior devuelve True (sin marca espuria)."""
    _QtReal.fallar_start = True
    grabador = VoiceRecorder(qt=_QtReal)
    with pytest.raises(RuntimeError, match='la fuente no arranca'):
        grabador.start()
    assert grabador._source is None
    assert len(_FuenteQt.destruidas) == 1
    assert _FuenteQt.destruidas[0]() is None  # la fuente murió de verdad
    assert grabador.close() is True
    del grabador
    gc.collect()


def test_sesion_tras_start_none_no_queda_bloqueada(tmp_path):
    """CAMINO (c) a nivel controlador: con Qt real, `start()` devuelve
    None → la sesión falla con el error, la fuente se destruyó con
    confirmación y NO hay gate: la sesión siguiente arranca y completa
    un turno."""
    _QtReal.start_devuelve_none = True
    eventos = []
    controlador = _controlador(
        tmp_path, lambda: VoiceRecorder(qt=_QtReal, on_chunk=lambda d: None),
        eventos)
    assert controlador.start() is True
    esperar_hasta(lambda: controlador.running is False, timeout=10.0,
                  mensaje='que la sesión falle por el start() None')
    errores = [e for e in eventos if e.get('type') == 'error']
    assert len(errores) == 1
    assert 'No se pudo abrir el micrófono' in errores[0]['message']
    assert 'reinicie la aplicación' not in errores[0]['message']
    assert len(_FuenteQt.destruidas) == 1
    assert _FuenteQt.destruidas[0]() is None
    assert controlador._mic_sin_cerrar is False
    # Sin gate: la sesión siguiente arranca y completa un turno.
    _QtReal.start_devuelve_none = False
    eventos.clear()
    assert controlador.start() is True
    esperar_hasta(
        lambda: any(e.get('type') == 'transcript' for e in eventos),
        timeout=5.0, mensaje='que el turno de la sesión nueva complete')
    assert not [e for e in eventos if e.get('type') == 'error'], eventos
    assert len(_FuenteQt.destruidas) == 2
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que pare la sesión nueva')


# --------------------------- (d) dictado: stop() fallido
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


def test_dictado_stop_fallido_cierra_y_bloquea_si_no_se_confirma(
        monkeypatch, tmp_path):
    """DICTADO, camino (b): `stop()` falla y `close()` NO confirma →
    `stopVoiceRecording()` cierra el grabador defensivamente y marca
    el gate: el próximo dictado se niega con el error explícito.
    Antes de 1.6.11 el error se emitía y el grabador se soltaba sin
    cerrarlo ni bloquear."""
    fallos = []
    monkeypatch.setattr(webstudio, 'VoiceRecorder',
                        lambda: _GrabadorFalso(fallar_stop=True,
                                               cerrar_ok=False))
    monkeypatch.setattr(webstudio, 'transcribe', lambda wav: 'hola')
    monkeypatch.setattr(webstudio, 'DATA', tmp_path)
    backend = _backend()
    backend.failed = SimpleNamespace(emit=lambda msg: fallos.append(msg))
    backend.startVoiceRecording()
    assert _GrabadorFalso.instancias[0].llamadas == ['start']
    backend.stopVoiceRecording()
    assert _GrabadorFalso.instancias[0].llamadas == ['start', 'stop', 'close']
    assert getattr(backend, '_voice_cierre_sin_confirmar', False) is True
    assert fallos and 'No se pudo guardar la grabación' in fallos[-1]
    # El siguiente dictado NO arranca y el error lo dice claro.
    backend.startVoiceRecording()
    assert len(_GrabadorFalso.instancias) == 1, (
        'no se creó otro grabador con el micrófono quizá abierto')
    assert 'no se pudo cerrar de forma confirmada' in fallos[-1]
    assert 'Reinicia la aplicación' in fallos[-1]


def test_dictado_stop_fallido_sin_gate_si_el_cierre_se_confirma(
        monkeypatch, tmp_path):
    """DICTADO, camino (b), cierre confirmado: `stop()` falla pero
    `close()` SÍ confirma → no hay gate y el dictado siguiente
    arranca y se para normal."""
    monkeypatch.setattr(webstudio, 'VoiceRecorder',
                        lambda: _GrabadorFalso(fallar_stop=True,
                                               cerrar_ok=True))
    monkeypatch.setattr(webstudio, 'transcribe', lambda wav: 'hola')
    monkeypatch.setattr(webstudio, 'DATA', tmp_path)
    backend = _backend()
    backend.startVoiceRecording()
    backend.stopVoiceRecording()
    assert _GrabadorFalso.instancias[0].llamadas == ['start', 'stop', 'close']
    assert getattr(backend, '_voice_cierre_sin_confirmar', False) is False
    # Sin gate: el dictado siguiente arranca y se para normal.
    monkeypatch.setattr(webstudio, 'VoiceRecorder', _GrabadorFalso)
    backend.startVoiceRecording()
    assert len(_GrabadorFalso.instancias) == 2
    assert getattr(backend, '_voice_recorder', None) is not None
    backend.stopVoiceRecording()
    assert _GrabadorFalso.instancias[1].llamadas == ['start', 'stop', 'close']


def test_dictado_sin_microfono_no_activa_el_gate(monkeypatch, tmp_path):
    """DICTADO, constructor fallido: si `VoiceRecorder()` falla (sin
    micrófono) no hay grabador que cerrar y el gate NO se marca —antes
    el `except` llamaba a `close()` sobre un nombre sin ligar, el
    `NameError` se tragaba como cierre fallido y el gate quedaba
    puesto sin haber abierto nada—. El dictado siguiente arranca."""
    fallos = []

    def fabrica_fallida():
        raise VoiceInputError('No se encontró ningún micrófono en este '
                              'equipo. Conecta uno y vuelve a intentarlo.')

    monkeypatch.setattr(webstudio, 'VoiceRecorder', fabrica_fallida)
    monkeypatch.setattr(webstudio, 'DATA', tmp_path)
    backend = _backend()
    backend.failed = SimpleNamespace(emit=lambda msg: fallos.append(msg))
    backend.startVoiceRecording()
    assert fallos and 'No se encontró ningún micrófono' in fallos[-1]
    assert getattr(backend, '_voice_cierre_sin_confirmar', False) is False
    # Sin gate: el dictado siguiente arranca.
    monkeypatch.setattr(webstudio, 'VoiceRecorder', _GrabadorFalso)
    monkeypatch.setattr(webstudio, 'transcribe', lambda wav: 'hola')
    backend.startVoiceRecording()
    assert len(_GrabadorFalso.instancias) == 1
    assert getattr(backend, '_voice_recorder', None) is not None
    backend.stopVoiceRecording()
