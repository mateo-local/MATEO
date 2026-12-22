"""MATEO 1.6.8 — cierre real del micrófono y lectura segura del registro.

Hallazgos verificados contra el código real de la 1.6.7 y arreglados en
`services/voice.py` y `services/voice_chat.py`:

HALLAZGO 1 (ALTA, REAL — `services/voice_chat.py:369-390` de la 1.6.7):
`_cerrar_grabador_defensivo()` tragaba cualquier excepción, llamaba a
`close()` solo si existía y no devolvía nada; `_run_with_timeout()`
marcaba `done` aunque el cierre hubiera fallado, y `start()` tomaba ese
`done` como "micrófono cerrado" y desbloqueaba la sesión siguiente.
Además `VoiceRecorder` no tenía `close()` propio
(`services/voice.py:1620-1699`). Arreglo: `VoiceRecorder.close()` real
(para el flujo, desconecta `readyRead`, suelta la fuente con
`deleteLater()` + soltar la referencia, devuelve True solo si quedó
cerrado); `_cerrar_grabador_defensivo()` devuelve True solo si el
cierre quedó confirmado; `_run_with_timeout()` marca un evento
`closed` aparte, solo con la confirmación del cierre llamado DESPUÉS
de que la operación terminó; `start()` exige `done` Y `closed`. Un
cierre que falla deja la sesión bloqueada y reporta el error, nunca
afirma que el micrófono está cerrado.

HALLAZGO 2 (MEDIA, REAL — `services/voice.py:805-812` de la 1.6.7): la
revalidación de la ACL se hacía DESPUÉS de `read_text()` + `json.loads()`,
así que el programa consumía el contenido antes de comprobar que el
archivo y su directorio estaban protegidos; además `read_text()` no
tenía límite de tamaño. Arreglo (`_leer_registro_seguro()`): abrir sin
seguir enlaces (`O_NOFOLLOW`), comprobar la protección efectiva ANTES
de leer ni un byte, verificar que el archivo abierto es el mismo que
nombra la ruta (dispositivo e inodo) y que es regular, y leer por
bloques con un tope duro de 1 MB.

EXTRA (parte del hallazgo 4): `services/voice.py:1213` hacía
`requests.get()` sin `stream=True` alimentando `leer_json()`. Arreglo:
`stream=True` con cierre garantizado (`with`, mismo patrón que
`Installer._download` en `services/downloader.py`). Verificado por
búsqueda: era el único `requests.get()`/`post()` de `services/voice.py`
que alimentaba `leer_json()`.

Todo con mocks: sin micrófono real, sin modelo, sin descargas. La rama
Windows de la ACL no se puede probar en este Linux: lo que se prueba es
el cableado fail-closed, igual que en 1.6.6/1.6.7.
"""
import json
import os
import shutil
import threading
import time
from pathlib import Path

import pytest

import services.voice as voice
from services.voice import (
    VoiceRecorder,
    _find_whisper_assets,
    _sha256_file,
)
from services.voice_chat import (
    ESCUCHANDO,
    PARADO,
    VoiceChatController,
    _run_with_timeout,
)

VOZ_LISTA = {'ready': True, 'binary_installed': True, 'installed': True}


def esperar_hasta(condicion, timeout=5.0, mensaje='condición'):
    """Espera a que `condicion()` sea verdad, o falla con lo último visto."""
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.02)
    raise AssertionError(f'no se cumplió en {timeout} s: {mensaje}')


@pytest.fixture(autouse=True)
def _limpiar_registro():
    """Cada test empieza sin registro: las pruebas comparten el
    `MATEO_HOME` temporal de `conftest.py`."""
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)
    (voice.INTEGRITY_REGISTRY_DIR / 'install-records.lock').unlink(missing_ok=True)
    yield
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)
    (voice.INTEGRITY_REGISTRY_DIR / 'install-records.lock').unlink(missing_ok=True)


# ==================================================== Qt falso (grabación)
class _Senal:
    def __init__(self):
        self.handlers = []

    def connect(self, fn):
        self.handlers.append(fn)

    def emit(self):
        for fn in self.handlers:
            fn()


class _IoFalso:
    def __init__(self, trozos):
        self._trozos = list(trozos)
        self.readyRead = _Senal()

    def readAll(self):
        return self._trozos.pop(0) if self._trozos else b''


class _FuenteFalsa:
    """QAudioSource mockeado. `falla_stop` simula un dispositivo que no
    se deja parar. `retener` simula una fuente poseída por C++ (p. ej.
    con un padre que sigue vivo): el grabador suelta su referencia pero
    el objeto no se destruye, así que su señal `destroyed` no se emite
    nunca y el cierre no se puede confirmar.

    [1.6.9] La señal `destroyed` se emite en `__del__`, como en un
    QObject real: es lo que `VoiceRecorder.close()` observa para
    confirmar la destrucción efectiva. `deleteLater()` ya no lo llama
    `close()`: con un borrado diferido pendiente, soltar la referencia
    no destruye el objeto (verificado con Qt real), así que el
    `falla_delete` de la 1.6.8 ya no tiene sentido y se eliminó."""

    _retenidas = []

    def __init__(self, device, fmt, falla_stop=False, retener=False):
        self._io = _IoFalso([b'\x01\x00\x02\x00\x03\x00\x04\x00'])
        self.parada = False
        self.destruida = False
        self.destroyed = _Senal()
        self._falla_stop = falla_stop
        if retener:
            _FuenteFalsa._retenidas.append(self)

    def __del__(self):
        try:
            self.destruida = True
            self.destroyed.emit()
        except Exception:
            pass

    def start(self):
        return self._io

    def stop(self):
        if self._falla_stop:
            raise RuntimeError('El dispositivo no responde al stop.')
        self.parada = True
        self._io.readyRead.emit()

    def deleteLater(self):
        pass


class _FormatoFalso:
    Int16 = 0

    def setSampleRate(self, value):
        pass

    def setChannelCount(self, value):
        pass

    def setSampleFormat(self, value):
        pass


class _DispositivoFalso:
    soporta_formato = True

    def isFormatSupported(self, fmt):
        return self.soporta_formato


class _DispositivosFalsos:
    entradas = [object()]

    @staticmethod
    def audioInputs():
        return list(_DispositivosFalsos.entradas)

    @staticmethod
    def defaultAudioInput():
        return _DispositivoFalso()


def _qt_falso(falla_stop=False, retener=False):
    class _Qt:
        QAudioFormat = _FormatoFalso
        QAudioSource = lambda device, fmt: _FuenteFalsa(  # noqa: E731
            device, fmt, falla_stop=falla_stop, retener=retener)
        QMediaDevices = _DispositivosFalsos

    return _Qt


@pytest.fixture(autouse=True)
def _reiniciar_qt_falso():
    _DispositivosFalsos.entradas = [object()]
    _DispositivoFalso.soporta_formato = True
    _FuenteFalsa._retenidas.clear()
    yield
    _DispositivosFalsos.entradas = [object()]
    _DispositivoFalso.soporta_formato = True
    _FuenteFalsa._retenidas.clear()


# ------------------------------------------------- HALLAZGO 1: close() real
def test_close_libera_el_dispositivo_y_devuelve_true(tmp_path):
    """[1.6.9] La confirmación es efectiva: la fuente se destruye de
    verdad al cerrar (señal `destroyed` emitida y envoltorio muerto),
    no solo se pide su borrado. El test NO retiene una referencia
    fuerte a la fuente —retenerla impediría su destrucción y el cierre
    no se podría confirmar—: se observa con `weakref`."""
    import weakref

    grabador = VoiceRecorder(qt=_qt_falso())
    grabador.start()
    ref = weakref.ref(grabador._source)
    destruida = []
    grabador._source.destroyed.connect(lambda: destruida.append(True))
    assert grabador.close() is True
    assert destruida == [True]  # la destrucción se confirmó
    assert ref() is None  # nadie retiene la fuente: murió de verdad
    assert grabador._source is None
    assert grabador._io is None
    assert grabador._recording is False


def test_close_sin_start_devuelve_true_y_no_hace_nada(tmp_path):
    grabador = VoiceRecorder(qt=_qt_falso())
    assert grabador.close() is True
    assert grabador._source is None


def test_close_tras_stop_libera_y_permite_volver_a_grabar(tmp_path):
    grabador = VoiceRecorder(qt=_qt_falso())
    grabador.start()
    wav = grabador.stop(tmp_path / 'dictado.wav')
    assert wav.is_file()
    assert grabador.close() is True
    assert grabador._source is None
    # Volver a abrir funciona: cada `start()` crea una fuente nueva.
    grabador.start()
    assert grabador._recording is True
    assert grabador.close() is True


def test_close_con_stop_que_falla_devuelve_false(tmp_path):
    grabador = VoiceRecorder(qt=_qt_falso(falla_stop=True))
    grabador.start()
    assert grabador.close() is False
    # Aunque no se pudo confirmar, las referencias se sueltan igual.
    assert grabador._source is None
    assert grabador._recording is False


def test_close_sin_confirmacion_de_destruccion_devuelve_false(tmp_path):
    """[1.6.9] Reemplaza al test de `deleteLater()` que fallaba de la
    1.6.8: `close()` ya no llama a `deleteLater()` —con un borrado
    diferido pendiente, soltar la referencia no destruye el objeto
    (verificado con Qt real), así que ese camino no existe—. El modo de
    fallo que sí importa ahora es una fuente que no se destruye al
    soltar la referencia (poseída por C++, p. ej. con padre vivo): su
    señal `destroyed` no se emite, el cierre NO se confirma y
    `close()` devuelve False, aunque se suelten las referencias."""
    grabador = VoiceRecorder(qt=_qt_falso(retener=True))
    grabador.start()
    assert grabador.close() is False
    assert grabador._source is None
    assert grabador._recording is False


def test_close_es_idempotente(tmp_path):
    grabador = VoiceRecorder(qt=_qt_falso())
    grabador.start()
    assert grabador.close() is True
    assert grabador.close() is True


# ------------------------------------------- fakes del controlador (voz)
class GrabadorFalso:
    """Grabador mínimo con `close()`: cuenta cierres y lleva si el
    micrófono sigue abierto."""

    def __init__(self):
        self.abierto = False
        self.cierres = 0
        self._lock = threading.Lock()

    def start(self):
        with self._lock:
            self.abierto = True

    def stop(self, path):
        with self._lock:
            self.cierres += 1
            self.abierto = False
        return path

    def close(self):
        return True


class GrabadorQueAbreTarde:
    """`start()` tarda más que el timeout y abre el micrófono DESPUÉS.
    El `close()` que se le pase decide si el cierre se confirma."""

    def __init__(self, retardo=0.6, cierre=True):
        self.retardo = retardo
        self.cierre = cierre  # True, False, o una excepción a lanzar
        self.abierto = False
        self.cierres = 0
        self.cierres_close = 0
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

    def close(self):
        with self._lock:
            self.cierres_close += 1
        if isinstance(self.cierre, Exception):
            raise self.cierre
        return bool(self.cierre)


class GrabadorSinCloseQueNoPara:
    """`start()` tarda más que el timeout y abre tarde; `stop()` falla
    siempre y no hay `close()`: el cierre no se puede confirmar."""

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
        raise RuntimeError('El dispositivo no se deja parar.')


class AltavozFalso:
    def __init__(self):
        self.hablado = []

    def available(self):
        return True

    def speak(self, text):
        self.hablado.append(text)

    def stop(self):
        pass


class TranscriptorFalso:
    def __init__(self, guion):
        self.guion = list(guion)
        self.llamadas = []

    def __call__(self, wav, timeout=None):
        self.llamadas.append(str(wav))
        return self.guion.pop(0) if self.guion else ''


class RespondedorFalso:
    def __init__(self, respuesta='Claro, vamos por partes.'):
        self.respuesta = respuesta
        self.llamadas = []

    def __call__(self, text, history, stop_event):
        self.llamadas.append((text, list(history), stop_event))
        return self.respuesta


def _hacer_controlador(tmp_path, grabador, **extras):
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
        **extras,
    )
    return controlador, eventos, transcriptor


# --------------------------------- HALLAZGO 1: cierre fallido = bloqueado
def test_cierre_que_devuelve_false_deja_la_sesion_bloqueada(tmp_path):
    """Reproduce el hallazgo 1: el cierre defensivo falla (el grabador
    dice que no cerró) y el hilo viejo termina igual. Con el código de
    la 1.6.7, `done` bastaba y la sesión siguiente arrancaba creyendo
    el micrófono cerrado; ahora tiene que seguir bloqueada y decir que
    el cierre no se pudo confirmar, sin afirmar que está cerrado."""
    grabador = GrabadorQueAbreTarde(retardo=0.6, cierre=False)
    controlador, eventos, _ = _hacer_controlador(tmp_path, grabador)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que aborte por timeout del micrófono')
    assert grabador.cierres >= 1  # el cierre defensivo se intentó
    # El hilo viejo termina (el segundo cierre también dice False):
    # se espera a que termine de verdad y AÚN ASÍ no se puede reiniciar.
    esperar_hasta(lambda: grabador.cierres >= 2, timeout=5.0,
                  mensaje='que el hilo viejo termine y reintente el cierre')
    time.sleep(0.2)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is False
    error = controlador.snapshot()['error']
    assert 'no se pudo confirmar el cierre' in error
    assert 'cerrado' not in error.replace('no se pudo confirmar el cierre', '')
    # El error fatal del aborto no afirma que el micrófono esté cerrado:
    # dice que PUEDE seguir abierto.
    errores = [e for e in eventos if e.get('type') == 'error']
    assert errores and 'puede seguir abierto' in errores[0]['message']
    # Y pasado más tiempo, sigue bloqueado: no se desbloquea solo.
    time.sleep(0.5)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is False


def test_cierre_que_lanza_excepcion_deja_la_sesion_bloqueada(tmp_path):
    """Igual que el anterior, pero `close()` levanta en vez de devolver
    False: tampoco se confirma el cierre y la sesión sigue bloqueada."""
    grabador = GrabadorQueAbreTarde(
        retardo=0.6, cierre=RuntimeError('No se pudo liberar el micrófono.'))
    controlador, eventos, _ = _hacer_controlador(tmp_path, grabador)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que aborte por timeout del micrófono')
    esperar_hasta(lambda: grabador.cierres >= 2, timeout=5.0,
                  mensaje='que el hilo viejo termine y reintente el cierre')
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is False
    assert 'no se pudo confirmar el cierre' in controlador.snapshot()['error']


def test_stop_fallido_sin_close_tampoco_desbloquea(tmp_path):
    """Grabador sin `close()` cuyo `stop()` falla: lo único que hay para
    comprobar es `stop()` y falló, así que el cierre no se confirma y
    la sesión sigue bloqueada aunque el hilo viejo ya terminara."""
    grabador = GrabadorSinCloseQueNoPara(retardo=0.6)
    controlador, eventos, _ = _hacer_controlador(tmp_path, grabador)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que aborte por timeout del micrófono')
    esperar_hasta(lambda: grabador.cierres >= 2, timeout=5.0,
                  mensaje='que el hilo viejo termine y reintente el cierre')
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is False
    assert 'no se pudo confirmar el cierre' in controlador.snapshot()['error']


def test_cierre_confirmado_si_desbloquea_tras_terminar_el_hilo(tmp_path):
    """Contrapartida: si `close()` confirma el cierre, la sesión nueva
    sí arranca cuando el hilo viejo termina (comportamiento A-08 de la
    1.6.7, conservado)."""
    grabador = GrabadorQueAbreTarde(retardo=0.6, cierre=True)
    controlador, eventos, transcriptor = _hacer_controlador(tmp_path, grabador)
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True
    esperar_hasta(lambda: controlador.running is False, timeout=5.0,
                  mensaje='que aborte por timeout del micrófono')
    assert controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is False
    esperar_hasta(
        lambda: controlador.start(models=['m'], voice_state=dict(VOZ_LISTA)) is True,
        timeout=5.0, mensaje='que se pueda reiniciar tras el cierre confirmado')
    assert grabador.cierres_close >= 2  # el cierre llegó dos veces
    esperar_hasta(lambda: len(transcriptor.llamadas) >= 1, timeout=5.0,
                  mensaje='que la sesión nueva complete un turno')
    controlador.stop()
    esperar_hasta(lambda: controlador.running is False, mensaje='que pare')
    assert grabador.abierto is False


def test_run_with_timeout_solo_marca_closed_con_cierre_confirmado():
    """`done` se marca siempre al terminar el hilo; `closed` solo cuando
    el cierre llamado DESPUÉS de terminar confirma el micrófono."""
    listo = threading.Event()
    confirmado = threading.Event()
    ok, error = _run_with_timeout(lambda: time.sleep(0.6), timeout=0.2,
                                  what='lento', cancel=lambda: False,
                                  done=listo, closed=confirmado)
    assert ok is False
    assert isinstance(error, TimeoutError)
    assert listo.wait(timeout=5.0)  # el hilo terminó de verdad
    assert confirmado.is_set() is False  # pero el cierre dijo que no

    listo2 = threading.Event()
    confirmado2 = threading.Event()
    ok, _error = _run_with_timeout(lambda: time.sleep(0.6), timeout=0.2,
                                   what='lento', cancel=lambda: True,
                                   done=listo2, closed=confirmado2)
    assert ok is False
    assert listo2.wait(timeout=5.0)
    assert confirmado2.is_set() is True  # cierre confirmado


def test_cerrar_grabador_defensivo_devuelve_si_se_confirmo(tmp_path):
    """El cierre defensivo ya no es un "intento silencioso": devuelve
    True solo si se confirmó, False en caso contrario, y nunca lanza."""
    controlador, _, _ = _hacer_controlador(tmp_path, GrabadorFalso())
    assert controlador._cerrar_grabador_defensivo(GrabadorFalso()) is True
    assert controlador._cerrar_grabador_defensivo(
        GrabadorQueAbreTarde(cierre=False)) is False
    assert controlador._cerrar_grabador_defensivo(
        GrabadorQueAbreTarde(
            cierre=RuntimeError('No se pudo liberar.'))) is False
    assert controlador._cerrar_grabador_defensivo(
        GrabadorSinCloseQueNoPara()) is False
    # Y el WAV temporal del cierre defensivo se borra siempre.
    temporal = Path(tmp_path / 'turno.wav.cierre-defensivo.wav')
    assert not temporal.exists()


# ------------------------------------------------ HALLAZGO 2: el registro
def _fake_binary(content=b'MZ'):
    target = voice.USER_RUNTIME / 'whisper-cli.exe'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def _espiar_json_loads(monkeypatch):
    """Espía `json.loads`: registra si se llamó y delega en el real."""
    llamadas = []
    real = json.loads

    def _espia(*args, **kwargs):
        llamadas.append(True)
        return real(*args, **kwargs)

    monkeypatch.setattr(json, 'loads', _espia)
    return llamadas


def test_registro_con_acl_rota_se_rechaza_antes_de_parsear(monkeypatch):
    """HALLAZGO 2: el registro es JSON válido con checksum correcto, pero
    sus permisos ya no son restrictivos (0644). No debe llegar a
    parsearse: `json.loads` no se llama y no se usa ninguna entrada."""
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target)
    llamadas = _espiar_json_loads(monkeypatch)
    os.chmod(voice.INTEGRITY_REGISTRY_PATH, 0o644)  # ACL rota
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is False
    assert entries == {}
    assert llamadas == [], 'el contenido se parseó antes de comprobar la ACL'
    assert voice.voice_status()['registry_trusted'] is False


def test_registro_mayor_que_el_limite_se_rechaza_sin_parsear(monkeypatch):
    """Un registro mayor de 1 MB se rechaza sin leerlo entero ni
    parsearlo, aunque sus permisos sean correctos."""
    voice.INTEGRITY_REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(voice.INTEGRITY_REGISTRY_DIR, 0o700)
    voice.INTEGRITY_REGISTRY_PATH.write_bytes(
        b'x' * (voice._REGISTRO_MAX_BYTES + 1024))
    os.chmod(voice.INTEGRITY_REGISTRY_PATH, 0o600)
    llamadas = _espiar_json_loads(monkeypatch)
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is False
    assert entries == {}
    assert llamadas == [], 'el registro gigante se parseó antes de rechazarlo'


def test_registro_enlace_simbolico_se_rechaza_sin_parsear(monkeypatch, tmp_path):
    """El registro es un enlace simbólico a un archivo válido: no se
    sigue el enlace y no se parsea nada."""
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target)
    contenido = voice.INTEGRITY_REGISTRY_PATH.read_bytes()
    destino = tmp_path / 'registro-ajeno.json'
    destino.write_bytes(contenido)
    os.chmod(destino, 0o600)
    voice.INTEGRITY_REGISTRY_PATH.unlink()
    os.symlink(destino, voice.INTEGRITY_REGISTRY_PATH)
    llamadas = _espiar_json_loads(monkeypatch)
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is False
    assert entries == {}
    assert llamadas == [], 'el enlace simbólico se siguió y se parseó'


def test_registro_valido_con_permisos_correctos_sigue_cargando(monkeypatch):
    """Control positivo: un registro válido y protegido se sigue
    cargando igual que antes (el endurecimiento no bloquea lo bueno)."""
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target)
    llamadas = _espiar_json_loads(monkeypatch)
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert entries['whisper-engine']['sha256'] == _sha256_file(target)
    assert llamadas, 'el registro válido tiene que parsearse'


def test_sin_registro_sigue_siendo_vacio_y_confiable():
    assert voice._cargar_registro_instalacion() == ({}, True)


# ------------------------------------------------- EXTRA: stream + cierre
def test_find_whisper_assets_usa_stream_y_cierra_la_respuesta(monkeypatch):
    """`_find_whisper_assets` pide la API con `stream=True` y cierra la
    respuesta (`with`): sin `stream`, `requests` descargaba el cuerpo
    entero al hacer el `get` y `leer_json` ya no podía frenarlo."""
    visto = {}

    class Respuesta:
        headers = {}

        def __init__(self):
            self.cerrada = False

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.cerrada = True
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size=65536):
            yield json.dumps([{'assets': [{
                'name': 'whisper-bin-x64.zip',
                'browser_download_url': 'https://example.invalid/cpu.zip',
            }]}]).encode('utf-8')

    def _get(url, **kwargs):
        visto.update(kwargs)
        respuesta = Respuesta()
        visto['respuesta'] = respuesta
        return respuesta

    monkeypatch.setattr(voice.requests, 'get', _get)
    assets = _find_whisper_assets()
    assert visto.get('stream') is True
    assert visto['respuesta'].cerrada is True
    assert len(assets) == 1
    assert assets[0]['name'] == 'whisper-bin-x64.zip'
