"""Pruebas de los dos defectos de auto-corrección (1.7.16, auditoría 1.7.15).

H-01: el límite de 3 vueltas se podía superar pasando max_vueltas mayor.
H-02: la auto-corrección aceptaba cambios del modelo en archivos que no
tenían errores. El modelo real se sustituye por motores falsos que
devuelven JSON enlatado; ninguna prueba descarga nada.
"""
import json

from core.dev_agent import MAX_VUELTAS_AUTOCORRECCION, autocorregir_aplicacion


class MotorFalso:
    """Motor que devuelve respuestas enlatadas en orden. Guarda las llamadas."""

    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []

    def chat(self, model, messages, options, stop, on_chunk, **kw):
        self.llamadas.append({'model': model, 'messages': messages,
                              'options': options})
        if not self.respuestas:
            raise AssertionError('el motor falso se quedó sin respuestas')
        return self.respuestas.pop(0)


def _respuesta_cambios(cambios, resumen='cambio'):
    return json.dumps({'changes': cambios, 'summary': resumen, 'tests': []},
                      ensure_ascii=False)


ROTO = 'def f(:\n    pass\n'
ARREGLADO = 'def f():\n    pass\n'
SANO = 'print("original")\n'
MODIFICADO = 'print("MODIFICADO")\n'


def test_limite_absoluto_tres_vueltas(tmp_path):
    """H-01: aunque se pidan 5 vueltas, solo se hacen 3 como máximo."""
    assert MAX_VUELTAS_AUTOCORRECCION == 3
    respuestas = [_respuesta_cambios(
        [{'path': 'x.py', 'content': ROTO}], 'sigo roto')] * 5
    motor = MotorFalso(respuestas)
    resultado = autocorregir_aplicacion(
        tmp_path, [{'path': 'x.py', 'content': ROTO}],
        motor, 'falso', 'app', 'python', max_vueltas=5)
    assert resultado['ok'] is False
    assert resultado['vueltas'] == 3
    assert len(motor.llamadas) == 3
    assert 'No se entrega como válida' in resultado['reporte']


def test_limite_cero_vueltas_no_llama_al_modelo(tmp_path):
    """H-01 (borde): con max_vueltas=0 no se pide ninguna corrección."""
    motor = MotorFalso([])
    resultado = autocorregir_aplicacion(
        tmp_path, [{'path': 'x.py', 'content': ROTO}],
        motor, 'falso', 'app', 'python', max_vueltas=0)
    assert resultado['ok'] is False
    assert resultado['vueltas'] == 0
    assert len(motor.llamadas) == 0


def test_ignora_archivos_sin_errores(tmp_path):
    """H-02: el modelo devuelve también un cambio en good.py (sano) y se
    ignora: good.py queda intacto, x.py se corrige y queda registrado."""
    motor = MotorFalso([_respuesta_cambios(
        [{'path': 'x.py', 'content': ARREGLADO},
         {'path': 'good.py', 'content': MODIFICADO}], 'corregido')])
    resultado = autocorregir_aplicacion(
        tmp_path,
        [{'path': 'x.py', 'content': ROTO},
         {'path': 'good.py', 'content': SANO}],
        motor, 'falso', 'app', 'python')
    assert resultado['ok'] is True
    assert resultado['vueltas'] == 1
    por_ruta = {c['path']: c['content'] for c in resultado['changes']}
    assert por_ruta['x.py'] == ARREGLADO
    assert por_ruta['good.py'] == SANO
    assert resultado['historial'][0]['ignorados'] == ['good.py']


def test_solo_cambio_ajeno_no_toca_nada(tmp_path):
    """H-02 (borde): si el modelo solo devuelve un cambio en el archivo
    sano, no se aplica nada y la app sigue rota con su error original."""
    motor = MotorFalso([_respuesta_cambios(
        [{'path': 'good.py', 'content': MODIFICADO}], 'nada útil')] * 3)
    resultado = autocorregir_aplicacion(
        tmp_path,
        [{'path': 'x.py', 'content': ROTO},
         {'path': 'good.py', 'content': SANO}],
        motor, 'falso', 'app', 'python')
    assert resultado['ok'] is False
    assert resultado['vueltas'] == 3
    por_ruta = {c['path']: c['content'] for c in resultado['changes']}
    assert por_ruta['good.py'] == SANO
    assert por_ruta['x.py'] == ROTO
    assert resultado['errores'][0]['path'] == 'x.py'
    assert all(e['ignorados'] == ['good.py'] for e in resultado['historial'])
