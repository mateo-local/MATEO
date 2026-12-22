"""Salida de voz (TTS) con motor nuevo por frase — arreglo del silencio
de Jarvis en Windows.

El fallo real: `Voice` guardaba un único motor pyttsx3 creado por el
primer hilo que llamaba a `is_available()` (podía ser la interfaz) y
después hablaba desde otro hilo; en Windows el objeto SAPI vive en el
apartamento COM de su hilo creador, así que la frase fallaba y el
`except: pass` lo convertía en silencio total.

Todo con mocks: sin audio real, sin pyttsx3 real y sin SAPI real. Se
comprueba el contrato nuevo: motor creado en el hilo que habla y
descartado por frase, `is_available()` sin crear motor, voz en español,
respaldo SAPI directo si pyttsx3 falla, error registrado y devuelto
(False + `last_error` + log), `stop()` que interrumpe y aviso visible
en el controlador de Jarvis cuando nada suena.
"""
import logging
import threading
import time

import pytest

import services.voice as voice
from services.voice import Voice


class VozFalsa:
    """Voz de la lista de pyttsx3 (`getProperty('voices')`)."""

    def __init__(self, id, name, languages):
        self.id = id
        self.name = name
        self.languages = languages


VOCES = [
    VozFalsa('voz-zira', 'Microsoft Zira Desktop', ['en-US']),
    VozFalsa('voz-sabina', 'Microsoft Sabina Desktop', ['es-MX']),
    VozFalsa('voz-helena', 'Microsoft Helena Desktop', ['es-ES']),
]


class MotorFalso:
    """Motor pyttsx3 mockeado: anota hilo, propiedades y frases."""

    def __init__(self, voces=None, bloqueante=False):
        self.hilo_creacion = threading.get_ident()
        self.voces = VOCES if voces is None else voces
        self.propiedades = {}
        self.dicho = []
        self.paradas = 0
        self.bloqueante = bloqueante
        self._suelta = threading.Event()

    def setProperty(self, nombre, valor):
        self.propiedades[nombre] = valor

    def getProperty(self, nombre):
        if nombre == 'voices':
            return list(self.voces)
        return self.propiedades.get(nombre)

    def say(self, texto):
        self.dicho.append((threading.get_ident(), texto))

    def runAndWait(self):
        if self.bloqueante:
            self._suelta.wait(timeout=10)

    def stop(self):
        self.paradas += 1
        self._suelta.set()


class TokenFalso:
    """Token de voz SAPI (`GetVoices()`)."""

    def __init__(self, descripcion, lenguaje):
        self._descripcion = descripcion
        self._lenguaje = lenguaje
        self.Id = 'token-' + descripcion

    def GetDescription(self):
        return self._descripcion

    def GetAttribute(self, nombre):
        assert nombre == 'Language'
        return self._lenguaje


class SapiFalsa:
    """Objeto `SAPI.SpVoice` mockeado."""

    def __init__(self, bloqueante=False):
        self.hilo_creacion = threading.get_ident()
        self.tokens = [
            TokenFalso('Microsoft Zira Desktop - English (United States)',
                       '409'),
            # 0x80A = es-MX (idioma primario 0x0A = español).
            TokenFalso('Microsoft Sabina Desktop - Spanish (Mexico)', '80A'),
        ]
        self.Voice = None
        self.Rate = None
        self.hablado = []
        self.bloqueante = bloqueante
        self._suelta = threading.Event()

    def GetVoices(self):
        return list(self.tokens)

    def Speak(self, texto, flags=0):
        self.hablado.append((texto, flags))
        if flags == 3:  # purga de stop()
            self._suelta.set()
        elif self.bloqueante:
            self._suelta.wait(timeout=10)


@pytest.fixture
def voz():
    """Instancia nueva (no el singleton) para aislar cada prueba."""
    return Voice()


def _fabrica_motores(monkeypatch, motores, **kwargs):
    def crear():
        motor = MotorFalso(**kwargs)
        motores.append(motor)
        return motor
    monkeypatch.setattr(voice, '_crear_motor_pyttsx3', crear)
    return crear


# ------------------------------------------------- motor en el hilo que habla
def test_motor_se_crea_en_el_hilo_que_habla(monkeypatch, voz):
    motores = []
    _fabrica_motores(monkeypatch, motores)
    resultado = {}
    hilo = threading.Thread(
        target=lambda: resultado.update(
            ok=voz.speak('Hola, soy Jarvis'), hilo=threading.get_ident()))
    hilo.start()
    hilo.join(timeout=5)
    assert resultado['ok'] is True
    assert len(motores) == 1
    # Nació y habló en el mismo hilo (el que llamó a speak), no en este.
    assert motores[0].hilo_creacion == resultado['hilo']
    assert motores[0].dicho == [(resultado['hilo'], 'Hola, soy Jarvis')]
    assert motores[0].hilo_creacion != threading.get_ident()


def test_cada_frase_crea_un_motor_nuevo(monkeypatch, voz):
    motores = []
    _fabrica_motores(monkeypatch, motores)
    assert voz.speak('Primera frase') is True
    assert voz.speak('Segunda frase') is True
    # Reutilizar el motor entre frases era parte del fallo original.
    assert len(motores) == 2
    assert motores[0] is not motores[1]
    assert voz.last_error is None


def test_is_available_no_crea_motor(monkeypatch, voz):
    creados = []
    monkeypatch.setattr(voice, '_crear_motor_pyttsx3',
                        lambda: creados.append(True))
    monkeypatch.setattr(voice, '_modulo_localizable',
                        lambda nombre: nombre == 'pyttsx3')
    assert voz.is_available() is True
    assert creados == []  # llamarla desde la interfaz es inocuo


def test_is_available_sin_ningun_motor_avisa(monkeypatch, voz):
    monkeypatch.setattr(voice, '_modulo_localizable', lambda nombre: False)
    monkeypatch.setattr(voice, '_es_windows', lambda: False)
    assert voz.is_available() is False
    assert voz.last_error and 'pyttsx3' in voz.last_error


def test_is_available_en_windows_acepta_el_respaldo_sapi(monkeypatch, voz):
    monkeypatch.setattr(voice, '_modulo_localizable',
                        lambda nombre: nombre == 'comtypes')
    monkeypatch.setattr(voice, '_es_windows', lambda: True)
    assert voz.is_available() is True


# ------------------------------------------------------------- voz en español
def test_elige_voz_en_espanol_y_ritmo_170(monkeypatch, voz):
    motores = []
    _fabrica_motores(monkeypatch, motores)
    assert voz.speak('Buenas tardes') is True
    assert motores[0].propiedades['rate'] == 170
    assert motores[0].propiedades['voice'] == 'voz-sabina'


def test_sin_voz_en_espanol_habla_con_la_de_defecto(monkeypatch, voz):
    motores = []
    _fabrica_motores(monkeypatch, motores, voces=[
        VozFalsa('voz-zir', 'Microsoft Zira Desktop', ['en-US'])])
    assert voz.speak('Buenas tardes') is True
    assert 'voice' not in motores[0].propiedades


def test_elegir_voz_espanola_por_nombre_sin_idioma():
    voces = [VozFalsa('a', 'Microsoft David Desktop', []),
             VozFalsa('b', 'Microsoft Helena Desktop', [])]
    assert voice._elegir_voz_espanola(voces) == 'b'
    assert voice._elegir_voz_espanola([]) is None
    assert voice._elegir_voz_espanola(None) is None


def test_elegir_token_sapi_por_lcid():
    tokens = [TokenFalso('Microsoft Zira Desktop', '409'),
              TokenFalso('Voz sin nombre reconocible', 'C0A')]  # es-ES
    assert voice._elegir_token_sapi_espanol(tokens) is tokens[1]


# ------------------------------------------------------------ respaldo SAPI
def test_si_pyttsx3_falla_habla_sapi_directo(monkeypatch, voz):
    def motor_roto():
        raise RuntimeError('fallo COM de prueba')
    monkeypatch.setattr(voice, '_crear_motor_pyttsx3', motor_roto)
    monkeypatch.setattr(voice, '_es_windows', lambda: True)
    sapi = SapiFalsa()
    monkeypatch.setattr(voice, '_crear_voz_sapi_directa', lambda: sapi)
    assert voz.speak('Hola por SAPI directo') is True
    assert sapi.hablado == [('Hola por SAPI directo', 0)]
    # También la voz en español y el ritmo en el respaldo.
    assert sapi.Voice is sapi.tokens[1]
    assert sapi.Rate == -1
    assert voz.last_error is None


def test_si_todo_falla_devuelve_false_y_registra_el_error(
        monkeypatch, voz, caplog):
    def motor_roto():
        raise RuntimeError('pyttsx3 roto')
    def sapi_rota():
        raise RuntimeError('SAPI rota')
    monkeypatch.setattr(voice, '_crear_motor_pyttsx3', motor_roto)
    monkeypatch.setattr(voice, '_crear_voz_sapi_directa', sapi_rota)
    monkeypatch.setattr(voice, '_es_windows', lambda: True)
    with caplog.at_level(logging.WARNING, logger='services.voice'):
        assert voz.speak('Esto no va a sonar') is False
    # Nada de silencio mudo: motivo guardado y en el log.
    assert 'pyttsx3 roto' in voz.last_error
    assert 'SAPI rota' in voz.last_error
    assert any('pyttsx3 roto' in registro.getMessage()
               for registro in caplog.records)


def test_fuera_de_windows_no_hay_respaldo_sapi(monkeypatch, voz):
    def motor_roto():
        raise RuntimeError('sin eSpeak')
    llamadas_sapi = []
    monkeypatch.setattr(voice, '_crear_motor_pyttsx3', motor_roto)
    monkeypatch.setattr(voice, '_crear_voz_sapi_directa',
                        lambda: llamadas_sapi.append(True))
    monkeypatch.setattr(voice, '_es_windows', lambda: False)
    assert voz.speak('Hola') is False
    assert llamadas_sapi == []
    assert 'sin eSpeak' in voz.last_error


def test_speak_vacio_no_crea_motor(monkeypatch, voz):
    creados = []
    monkeypatch.setattr(voice, '_crear_motor_pyttsx3',
                        lambda: creados.append(True))
    assert voz.speak('') is False
    assert voz.speak(None) is False
    assert voz.speak('**```codigo```**') is False
    assert creados == []


# --------------------------------------------------------------------- COM
class _FuncionFalsa:
    """Función de ctypes mockeada: acepta argtypes/restype."""

    def __init__(self, fn):
        self._fn = fn
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._fn(*args)


class Ole32Falso:
    def __init__(self, hr=0):
        self.hr = hr
        self.inicializaciones = 0
        self.desinicializaciones = 0
        self.CoInitializeEx = _FuncionFalsa(self._inicializar)
        self.CoUninitialize = _FuncionFalsa(self._desinicializar)

    def _inicializar(self, reservado, modo):
        assert modo == 0x2  # COINIT_APARTMENTTHREADED (STA)
        self.inicializaciones += 1
        return self.hr

    def _desinicializar(self):
        self.desinicializaciones += 1


def test_com_se_inicializa_y_cierra_en_el_hilo_que_habla(monkeypatch, voz):
    ole32 = Ole32Falso()
    monkeypatch.setattr(voice, '_es_windows', lambda: True)
    monkeypatch.setattr(voice, '_ole32', lambda: ole32)
    motores = []
    _fabrica_motores(monkeypatch, motores)
    assert voz.speak('Hola con COM') is True
    assert ole32.inicializaciones == 1
    assert ole32.desinicializaciones == 1


def test_com_en_otro_modo_no_se_desinicializa(monkeypatch, voz):
    # RPC_E_CHANGED_MODE: el hilo ya tenía COM (MTA); no es nuestro y
    # no hay que cerrarlo, pero la frase se intenta igual.
    ole32 = Ole32Falso(hr=-2147417850)
    monkeypatch.setattr(voice, '_es_windows', lambda: True)
    monkeypatch.setattr(voice, '_ole32', lambda: ole32)
    motores = []
    _fabrica_motores(monkeypatch, motores)
    assert voz.speak('Hola con COM ajeno') is True
    assert ole32.desinicializaciones == 0


# -------------------------------------------------------------------- stop()
def test_stop_interrumpe_el_motor_en_curso(monkeypatch, voz):
    motores = []
    _fabrica_motores(monkeypatch, motores, bloqueante=True)
    resultado = {}
    hilo = threading.Thread(
        target=lambda: resultado.update(ok=voz.speak('Frase larga')))
    hilo.start()
    limite = time.monotonic() + 5
    while not motores and time.monotonic() < limite:
        time.sleep(0.01)
    voz.stop()
    hilo.join(timeout=5)
    assert not hilo.is_alive()
    assert motores[0].paradas == 1
    assert resultado['ok'] is True  # sonó (interrumpida), no es un error


def test_stop_purga_sapi_directo(monkeypatch, voz):
    def motor_roto():
        raise RuntimeError('pyttsx3 roto')
    monkeypatch.setattr(voice, '_crear_motor_pyttsx3', motor_roto)
    monkeypatch.setattr(voice, '_es_windows', lambda: True)
    sapi = SapiFalsa(bloqueante=True)
    monkeypatch.setattr(voice, '_crear_voz_sapi_directa', lambda: sapi)
    hilo = threading.Thread(target=lambda: voz.speak('Frase por SAPI'))
    hilo.start()
    limite = time.monotonic() + 5
    while not sapi.hablado and time.monotonic() < limite:
        time.sleep(0.01)
    voz.stop()
    hilo.join(timeout=5)
    assert not hilo.is_alive()
    assert sapi.hablado[-1] == ('', 3)  # purga asíncrona de SAPI


def test_stop_cancela_la_frase_que_esperaba_turno(monkeypatch, voz):
    motores = []
    _fabrica_motores(monkeypatch, motores, bloqueante=True)
    resultados = {}
    primero = threading.Thread(
        target=lambda: resultados.update(uno=voz.speak('Primera')))
    primero.start()
    limite = time.monotonic() + 5
    while not motores and time.monotonic() < limite:
        time.sleep(0.01)
    segundo = threading.Thread(
        target=lambda: resultados.update(dos=voz.speak('Segunda')))
    segundo.start()
    time.sleep(0.2)  # que la segunda llegue a esperar turno
    voz.stop()
    primero.join(timeout=5)
    segundo.join(timeout=5)
    assert resultados == {'uno': True, 'dos': False}
    assert len(motores) == 1  # la cancelada ni creó motor


def test_stop_sin_nada_sonando_no_lanza(voz):
    voz.stop()
    voz.stop()


# ------------------------------------------- aviso visible en Jarvis (chat)
def test_altavoz_configurado_propaga_el_false_de_sapi(monkeypatch):
    import services.voice_chat as vc

    class VozQueFalla:
        last_error = 'motivo de prueba'
        def is_available(self):
            return True
        def speak(self, texto):
            return False
        def stop(self):
            pass

    class ClaseVozQueFalla:
        instancia = VozQueFalla()
        @classmethod
        def get(cls):
            return cls.instancia

    monkeypatch.setattr(vc, 'Voice', ClaseVozQueFalla)
    altavoz = vc.ConfiguredSpeaker(engine_fn=lambda: 'sapi')
    assert altavoz.speak('Hola') is False
    assert altavoz.last_error == 'motivo de prueba'


def test_controlador_avisa_una_vez_si_la_voz_no_suena(tmp_path):
    from services.voice_chat import VoiceChatController

    class AltavozMudo:
        last_error = 'pyttsx3 roto y SAPI también'
        def available(self):
            return True
        def speak(self, texto):
            return False
        def stop(self):
            pass

    eventos = []
    controlador = VoiceChatController(
        speaker=AltavozMudo(), on_event=eventos.append,
        wav_path=tmp_path / 'turno.wav')
    assert controlador._speak('Respuesta que no suena.', 0) is True
    assert controlador._speak('Otra respuesta muda.', 0) is True
    avisos = [e for e in eventos if e.get('type') == 'notice']
    assert len(avisos) == 1  # una vez por sesión, no en cada turno
    assert 'sigue por texto' in avisos[0]['message']
    assert 'pyttsx3 roto' in avisos[0]['message']
