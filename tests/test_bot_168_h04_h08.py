"""Hallazgos H-04 y H-08 (1.6.8, MEDIA) — bot de Discord/Telegram.

H-04: las peticiones JSON a Telegram (`getMe`, `getUpdates`) y el envío
(`sendMessage`) usaban `requests` sin `stream=True`: el cuerpo se
descargaba entero en memoria antes de que `leer_json` aplicara su tope.
Ahora usan `stream=True` y cierran la respuesta siempre (context
manager), también al reintentar o al fallar.

H-08: el candado global impedía generaciones simultáneas pero no había
cuotas por usuario. Ahora cada usuario tiene un tope generoso de
generaciones por ventana de tiempo, configurable, con pausa progresiva
(backoff que se duplica) al insistir. El modo privado NO cambia: sigue
desactivado por defecto por decisión del proyecto (1.6.2, N-06).

Ninguna prueba se conecta a Telegram de verdad: la HTTP es un doble.
"""
import json

import pytest

from services.bot import (
    BOT_RATE_LIMIT_BACKOFF_BASE_SECONDS,
    BOT_RATE_LIMIT_BACKOFF_MAX_SECONDS,
    BOT_RATE_LIMIT_MAX,
    BOT_RATE_LIMIT_WINDOW_SECONDS,
    HELP_TEXT,
    RATE_LIMIT_TEXT,
    MateoBot,
    _RateLimiter,
    main,
    run_telegram,
    send_telegram_message,
)

SETTINGS = {
    'model': 'modelo-de-prueba',
    'temperature': 0.7,
    'top_p': 0.95,
    'repeat_penalty': 1.1,
    'max_tokens': 2048,
    'profile': 'General',
    'num_ctx': 8192,
    'knowledge_enabled': False,
    'websearch': False,
}


class FakeEngine:
    """Doble del motor local: contesta sin arrancar llama-server."""

    def __init__(self, reply='respuesta del modelo'):
        self.reply = reply
        self.calls = []

    def chat(self, model, messages, options, stop, on_chunk, **kwargs):
        self.calls.append(model)
        if on_chunk:
            on_chunk(self.reply)
        return self.reply

    def shutdown(self):
        pass


def _bot(engine=None, **settings):
    merged = dict(SETTINGS)
    merged.update(settings)
    return MateoBot(engine=engine or FakeEngine(), settings=merged)


def _bot_con_limite(engine, maximo, ventana=600, base=60, tope=600):
    return MateoBot(engine=engine, settings=dict(SETTINGS), env={},
                    rate_limit_max=maximo, rate_limit_window=ventana,
                    rate_limit_backoff_base=base, rate_limit_backoff_max=tope)


class _RespRegistradora:
    """Respuesta falsa que registra si se cerró y con qué kwargs se pidió."""

    headers = {}

    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self._payload = payload or {}
        self.closed = False
        self.entered = False

    def iter_content(self, chunk_size=65536):
        yield json.dumps(self._payload).encode('utf-8')

    def json(self):
        return self._payload

    def close(self):
        self.closed = True

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, *exc):
        self.close()
        return False


# ------------------------------------------------------------------ H-04
def test_run_telegram_pide_con_stream_y_cierra_getme_y_getupdates(monkeypatch):
    engine = FakeEngine()
    mateo = _bot(engine)
    llamadas = []
    respuestas = []

    def fake_get(url, params=None, timeout=None, stream=None):
        if 'getUpdates' in url:
            payload = {'ok': True, 'result': []}
        else:
            payload = {'ok': True, 'result': {'username': 'MateoBot'}}
        llamadas.append({'url': url, 'stream': stream})
        resp = _RespRegistradora(200, payload)
        respuestas.append(resp)
        return resp

    monkeypatch.setattr('services.bot.requests.get', fake_get)
    assert run_telegram(token='token-de-prueba', bot=mateo, max_updates=1) == 0
    assert len(llamadas) == 2  # getMe + un getUpdates
    assert all(c['stream'] is True for c in llamadas)
    assert all(r.entered for r in respuestas)
    assert all(r.closed for r in respuestas)


def test_run_telegram_cierra_la_respuesta_aunque_el_json_no_valga(monkeypatch):
    mateo = _bot()
    respuestas = []

    class _RespRota(_RespRegistradora):
        def iter_content(self, chunk_size=65536):
            yield b'esto no es json'

    def fake_get(url, params=None, timeout=None, stream=None):
        resp = _RespRota(200, {})
        respuestas.append(resp)
        return resp

    monkeypatch.setattr('services.bot.requests.get', fake_get)
    # getMe con JSON inválido (se sigue sin nombre) + getUpdates inválido
    # (se salta como poll vacío): el bot arranca y para limpio.
    assert run_telegram(token='token-de-prueba', bot=mateo, max_updates=1) == 0
    assert len(respuestas) == 2
    assert all(r.closed for r in respuestas)


def test_send_telegram_message_pide_con_stream_y_cierra(monkeypatch):
    llamadas = []
    respuestas = []

    def fake_post(url, json=None, timeout=None, stream=None):
        llamadas.append({'url': url, 'stream': stream})
        resp = _RespRegistradora(200, {'ok': True})
        respuestas.append(resp)
        return resp

    monkeypatch.setattr('services.bot.requests.post', fake_post)
    assert send_telegram_message('token', 7, 'hola') is True
    assert len(llamadas) == 1
    assert llamadas[0]['stream'] is True
    assert respuestas[0].closed is True


# ------------------------------------------------------- H-08: el limitador
class _Reloj:
    def __init__(self, ahora=1000.0):
        self.ahora = ahora

    def now(self):
        return self.ahora


def test_limiter_permite_hasta_el_tope_y_bloquea_con_la_pausa_base():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=3, window_seconds=60,
                           backoff_base_seconds=10, backoff_max_seconds=100,
                           now=reloj.now)
    assert limiter.check('u1') is None
    assert limiter.check('u1') is None
    assert limiter.check('u1') is None
    assert limiter.check('u1') == 10


def test_limiter_la_pausa_se_duplica_al_insistir_y_tiene_tope():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=1, window_seconds=60,
                           backoff_base_seconds=10, backoff_max_seconds=25,
                           now=reloj.now)
    assert limiter.check('u1') is None
    assert limiter.check('u1') == 10  # primer exceso: pausa base
    reloj.ahora += 1
    assert limiter.check('u1') == 20  # insiste: se duplica
    reloj.ahora += 1
    assert limiter.check('u1') == 25  # 40, pero con tope de 25
    reloj.ahora += 1
    assert limiter.check('u1') == 25  # se queda en el tope


def test_limiter_la_ventana_libera_sitio_y_el_bloqueo_caduca():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=2, window_seconds=60,
                           backoff_base_seconds=10, backoff_max_seconds=100,
                           now=reloj.now)
    assert limiter.check('u1') is None
    assert limiter.check('u1') is None
    assert limiter.check('u1') == 10
    reloj.ahora += 61  # fuera de la ventana y del bloqueo
    assert limiter.check('u1') is None
    assert limiter.check('u1') is None


def test_limiter_tras_la_pausa_sigue_el_tope_si_la_ventana_no_paso():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=1, window_seconds=60,
                           backoff_base_seconds=10, backoff_max_seconds=100,
                           now=reloj.now)
    assert limiter.check('u1') is None
    assert limiter.check('u1') == 10
    reloj.ahora += 11  # la pausa pasó, la ventana (60 s) no
    assert limiter.check('u1') == 10  # vuelve a toparse con el tope


def test_limiter_un_usuario_bloqueado_no_bloquea_a_otro():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=1, window_seconds=60,
                           backoff_base_seconds=10, backoff_max_seconds=100,
                           now=reloj.now)
    assert limiter.check(('telegram', '111')) is None
    assert limiter.check(('telegram', '111')) == 10
    assert limiter.check(('telegram', '222')) is None
    assert limiter.check(('discord', '111')) is None


def test_limiter_desactivado_con_max_cero():
    limiter = _RateLimiter(max_per_window=0, now=_Reloj().now)
    for _ in range(100):
        assert limiter.check('u1') is None


# -------------------------------------------- H-08: integrado en MateoBot
def test_handle_text_limita_por_usuario_y_no_llama_al_modelo():
    engine = FakeEngine()
    mateo = _bot_con_limite(engine, maximo=2)
    assert mateo.handle_text('!mateo hola', author_id=111,
                             platform='telegram') == 'respuesta del modelo'
    assert mateo.handle_text('!mateo hola', author_id=111,
                             platform='telegram') == 'respuesta del modelo'
    assert len(engine.calls) == 2
    respuesta = mateo.handle_text('!mateo hola', author_id=111,
                                  platform='telegram')
    assert respuesta == RATE_LIMIT_TEXT.format(segundos=60)
    assert len(engine.calls) == 2  # el modelo no se llamó la tercera vez


def test_handle_text_el_limite_es_por_usuario_no_global():
    engine = FakeEngine()
    mateo = _bot_con_limite(engine, maximo=1)
    assert mateo.handle_text('!mateo hola', author_id=111,
                             platform='telegram') == 'respuesta del modelo'
    assert 'Espera' in mateo.handle_text('!mateo hola', author_id=111,
                                         platform='telegram')
    assert mateo.handle_text('!mateo hola', author_id=222,
                             platform='telegram') == 'respuesta del modelo'
    assert mateo.handle_text('!mateo hola', author_id=111,
                             platform='discord') == 'respuesta del modelo'


def test_handle_text_la_ayuda_no_cuenta_para_el_limite():
    engine = FakeEngine()
    mateo = _bot_con_limite(engine, maximo=1)
    for _ in range(5):
        assert mateo.handle_text('/help', author_id=111,
                                 platform='telegram') == HELP_TEXT
    assert mateo.handle_text('!mateo hola', author_id=111,
                             platform='telegram') == 'respuesta del modelo'
    assert 'Espera' in mateo.handle_text('!mateo hola', author_id=111,
                                         platform='telegram')


def test_por_defecto_el_limite_es_generoso_y_el_modo_privado_no_cambia(monkeypatch):
    for var in ('BOT_RATE_LIMIT_MAX', 'BOT_RATE_LIMIT_WINDOW_SECONDS',
                'BOT_RATE_LIMIT_BACKOFF_SECONDS',
                'BOT_RATE_LIMIT_BACKOFF_MAX_SECONDS'):
        monkeypatch.delenv(var, raising=False)
    mateo = _bot()
    assert mateo.private is False  # N-06: decisión del proyecto, no se toca
    assert mateo.rate_limiter is not None
    assert mateo.rate_limiter.max_per_window == BOT_RATE_LIMIT_MAX == 30
    assert mateo.rate_limiter.window_seconds == BOT_RATE_LIMIT_WINDOW_SECONDS == 600
    assert mateo.rate_limiter.backoff_base_seconds == BOT_RATE_LIMIT_BACKOFF_BASE_SECONDS == 60
    assert mateo.rate_limiter.backoff_max_seconds == BOT_RATE_LIMIT_BACKOFF_MAX_SECONDS == 600


def test_limite_se_configura_por_entorno_y_se_desactiva_con_cero(monkeypatch):
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX', '0')
    assert _bot().rate_limiter is None
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX', '5')
    monkeypatch.setenv('BOT_RATE_LIMIT_WINDOW_SECONDS', '120')
    mateo = _bot()
    assert mateo.rate_limiter.max_per_window == 5
    assert mateo.rate_limiter.window_seconds == 120


def test_limite_se_configura_por_settings_y_el_constructor_manda(monkeypatch):
    for var in ('BOT_RATE_LIMIT_MAX', 'BOT_RATE_LIMIT_WINDOW_SECONDS'):
        monkeypatch.delenv(var, raising=False)
    mateo = _bot(bot_rate_limit_max=7, bot_rate_limit_window_seconds=90)
    assert mateo.rate_limiter.max_per_window == 7
    assert mateo.rate_limiter.window_seconds == 90
    directo = MateoBot(engine=FakeEngine(), settings=dict(SETTINGS),
                       rate_limit_max=3)
    assert directo.rate_limiter.max_per_window == 3


def test_limite_ignora_valores_invalidos_y_usa_el_defecto(monkeypatch):
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX', 'no-un-numero')
    monkeypatch.setenv('BOT_RATE_LIMIT_WINDOW_SECONDS', '-5')
    mateo = _bot()
    assert mateo.rate_limiter.max_per_window == BOT_RATE_LIMIT_MAX
    assert mateo.rate_limiter.window_seconds == 1  # mínimo, no el defecto


def test_check_ensena_el_limite_por_usuario(monkeypatch, capsys):
    monkeypatch.setenv('TELEGRAM_TOKEN', 'token-de-prueba')
    for var in ('BOT_RATE_LIMIT_MAX', 'BOT_RATE_LIMIT_WINDOW_SECONDS'):
        monkeypatch.delenv(var, raising=False)
    assert main(['--telegram', '--check', '--model',
                 'modelo-de-prueba']) == 0
    out = capsys.readouterr().out
    assert 'Límite por usuario: 30 respuestas cada 10 min' in out
