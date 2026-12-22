"""Pruebas de la comparación de dos modelos (`services/comparar.py`).

Pruebas reales del servicio, sin GUI y sin motor real: validación de la
petición y orquestación secuencial con un motor falso. Nada de esto descarga
modelos ni arranca llama-server.
"""
import threading

import pytest

from core.engine import EngineError
from services.comparar import comparar, validar

MODELO_A = 'modelo-a'
MODELO_B = 'modelo-b'
INSTALADOS = [MODELO_A, MODELO_B, 'modelo-c']
PREGUNTA = 'Explica qué es un bucle en una frase.'
MENSAJES = [{'role': 'user', 'content': PREGUNTA}]


class MotorFalso:
    """Motor con la firma de `LocalEngine.chat`: devuelve texto enlatado por
    modelo, registra cada llamada y puede fallar en un modelo o pedir la
    parada al terminar un lado."""

    def __init__(self, respuestas=None, fallar_en=None, parar_tras=None):
        self.respuestas = respuestas or {MODELO_A: 'Respuesta de A.',
                                         MODELO_B: 'Respuesta de B.'}
        self.fallar_en = fallar_en
        self.parar_tras = parar_tras
        self.llamadas = []  # dicts con modelo, mensajes, options, tools, toolbox

    def chat(self, model, messages, options, stop, on_chunk,
             tools=None, toolbox=None, on_tool=None, max_rounds=4,
             on_reset=None):
        self.llamadas.append({'modelo': model, 'mensajes': list(messages),
                              'options': dict(options), 'tools': tools,
                              'toolbox': toolbox})
        if model == self.fallar_en:
            if on_chunk:
                on_chunk(f'Mitad de {model} ')
            raise EngineError('fallo simulado al arrancar el modelo')
        texto = self.respuestas[model]
        if on_chunk:
            on_chunk(texto)
        if model == self.parar_tras:
            stop.set()
        return texto


# ---------------------------------------------------------------- validación
def test_validar_acepta_dos_modelos_distintos_instalados():
    assert validar(MODELO_A, MODELO_B, INSTALADOS, PREGUNTA) is None


@pytest.mark.parametrize('texto', ['', '   ', None])
def test_validar_rechaza_pregunta_vacia(texto):
    error = validar(MODELO_A, MODELO_B, INSTALADOS, texto)
    assert error, 'una pregunta vacía no tiene error'
    assert 'pregunta' in error.lower()


def test_validar_rechaza_el_mismo_modelo_en_los_dos_lados():
    error = validar(MODELO_A, MODELO_A, INSTALADOS, PREGUNTA)
    assert error, 'comparar un modelo consigo mismo no tiene error'
    assert 'distintos' in error


@pytest.mark.parametrize('a,b', [(MODELO_A, 'modelo-que-no-existe'),
                                 ('modelo-que-no-existe', MODELO_B)])
def test_validar_rechaza_modelo_no_instalado(a, b):
    error = validar(a, b, INSTALADOS, PREGUNTA)
    assert error, 'un modelo no instalado no tiene error'
    assert 'no está instalado' in error


def test_validar_rechaza_modelo_vacio():
    assert validar('', MODELO_B, INSTALADOS, PREGUNTA)
    assert validar(MODELO_A, '', INSTALADOS, PREGUNTA)


# -------------------------------------------------------------- orquestación
def test_comparar_corre_a_y_luego_b_en_secuencia():
    motor = MotorFalso()
    resultado = comparar(motor, MODELO_A, MODELO_B, MENSAJES, {'temperature': 0.7},
                         threading.Event())
    assert [c['modelo'] for c in motor.llamadas] == [MODELO_A, MODELO_B]
    assert resultado['a'] == {'modelo': MODELO_A, 'texto': 'Respuesta de A.',
                              'segundos': pytest.approx(0, abs=60), 'error': None}
    assert resultado['b']['modelo'] == MODELO_B
    assert resultado['b']['texto'] == 'Respuesta de B.'
    assert resultado['b']['error'] is None
    assert resultado['b']['segundos'] >= 0


def test_comparar_emite_el_streaming_por_lado_en_orden():
    motor = MotorFalso()
    trozos = []
    comparar(motor, MODELO_A, MODELO_B, MENSAJES, {},
             threading.Event(), lambda lado, texto: trozos.append((lado, texto)))
    assert trozos == [('a', 'Respuesta de A.'), ('b', 'Respuesta de B.')]


def test_comparar_pasa_solo_el_prompt_sin_historial():
    motor = MotorFalso()
    comparar(motor, MODELO_A, MODELO_B, MENSAJES, {}, threading.Event())
    for llamada in motor.llamadas:
        assert llamada['mensajes'] == MENSAJES


def test_comparar_no_pide_herramientas_en_ningun_lado():
    motor = MotorFalso()
    comparar(motor, MODELO_A, MODELO_B, MENSAJES, {}, threading.Event())
    assert len(motor.llamadas) == 2
    for llamada in motor.llamadas:
        assert llamada['tools'] is None, 'la comparación no debe pedir herramientas'
        assert llamada['toolbox'] is None


def test_el_error_en_a_no_bloquea_a_b():
    motor = MotorFalso(fallar_en=MODELO_A)
    resultado = comparar(motor, MODELO_A, MODELO_B, MENSAJES, {},
                         threading.Event())
    assert [c['modelo'] for c in motor.llamadas] == [MODELO_A, MODELO_B]
    assert resultado['a']['error'] == 'fallo simulado al arrancar el modelo'
    # El texto parcial que llegó por streaming antes del fallo se conserva.
    assert resultado['a']['texto'] == 'Mitad de modelo-a '
    assert resultado['b']['texto'] == 'Respuesta de B.'
    assert resultado['b']['error'] is None


def test_el_error_en_b_no_borra_la_respuesta_de_a():
    motor = MotorFalso(fallar_en=MODELO_B)
    resultado = comparar(motor, MODELO_A, MODELO_B, MENSAJES, {},
                         threading.Event())
    assert resultado['a']['texto'] == 'Respuesta de A.'
    assert resultado['a']['error'] is None
    assert resultado['b']['error'] == 'fallo simulado al arrancar el modelo'
    # También en B se conserva el parcial que llegó por streaming.
    assert resultado['b']['texto'] == 'Mitad de modelo-b '


def test_parar_entre_lados_impide_arrancar_b():
    motor = MotorFalso(parar_tras=MODELO_A)
    resultado = comparar(motor, MODELO_A, MODELO_B, MENSAJES, {},
                         threading.Event())
    assert [c['modelo'] for c in motor.llamadas] == [MODELO_A]
    assert resultado['a']['texto'] == 'Respuesta de A.'
    assert resultado['b']['texto'] == ''
    assert resultado['b']['error'] is not None
    assert 'detenida' in resultado['b']['error']


def test_parar_antes_de_empezar_no_arranca_ningun_modelo():
    motor = MotorFalso()
    stop = threading.Event()
    stop.set()
    resultado = comparar(motor, MODELO_A, MODELO_B, MENSAJES, {}, stop)
    assert motor.llamadas == []
    assert resultado['a']['error'] is not None
    assert resultado['b']['error'] is not None


def test_comparar_rechaza_el_mismo_modelo_y_la_pregunta_vacia():
    motor = MotorFalso()
    with pytest.raises(ValueError):
        comparar(motor, MODELO_A, MODELO_A, MENSAJES, {}, threading.Event())
    with pytest.raises(ValueError):
        comparar(motor, MODELO_A, MODELO_B, [], {}, threading.Event())
    with pytest.raises(ValueError):
        comparar(motor, MODELO_A, MODELO_B,
                 [{'role': 'user', 'content': '   '}], {}, threading.Event())
    assert motor.llamadas == []
