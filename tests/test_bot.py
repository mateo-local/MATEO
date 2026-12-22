"""Pruebas de MATEO como bot de Discord y Telegram (`services/bot.py`).

Ninguna prueba se conecta a Discord ni a Telegram de verdad, ni usa un
token real ni un modelo real: el motor es un doble, la HTTP de Telegram es
un doble y `discord.py` (que ni siquiera está instalado aquí) se sustituye
por un módulo falso en `sys.modules`.
"""
import asyncio
import sys
import types

import pytest

from services import bot as bot_module
from services.bot import (
    BUSY_TEXT,
    ERROR_TEXT,
    HELP_TEXT,
    NO_MODEL_TEXT,
    MateoBot,
    get_discord_token,
    get_telegram_token,
    handle_telegram_update,
    main,
    parse_incoming,
    run_discord,
    run_telegram,
    send_telegram_message,
    split_message,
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

    def __init__(self, reply='respuesta del modelo', fail=False):
        self.reply = reply
        self.fail = fail
        self.calls = []
        self.shutdown_called = False

    def chat(self, model, messages, options, stop, on_chunk, **kwargs):
        assert 'tools' not in kwargs, 'el bot no debe pedir herramientas'
        assert 'toolbox' not in kwargs, 'el bot no debe pedir herramientas'
        self.calls.append({'model': model, 'messages': messages,
                           'options': options})
        if self.fail:
            raise RuntimeError('el motor cayó')
        if on_chunk:
            on_chunk(self.reply)
        return self.reply

    def shutdown(self):
        self.shutdown_called = True


def _bot(engine=None, **settings):
    merged = dict(SETTINGS)
    merged.update(settings)
    return MateoBot(engine=engine or FakeEngine(), settings=merged)


# --------------------------------------------------------------------- tokens
def test_sin_token_las_funciones_devuelven_none(monkeypatch):
    monkeypatch.delenv('DISCORD_TOKEN', raising=False)
    monkeypatch.delenv('TELEGRAM_TOKEN', raising=False)
    assert get_discord_token() is None
    assert get_telegram_token() is None


def test_el_token_solo_se_lee_de_la_variable_de_entorno(monkeypatch):
    monkeypatch.setenv('DISCORD_TOKEN', '  token-de-prueba  ')
    monkeypatch.setenv('TELEGRAM_TOKEN', '')
    assert get_discord_token() == 'token-de-prueba'
    assert get_telegram_token() is None


# --------------------------------------------------------------------- parseo
@pytest.mark.parametrize('text,expected', [
    ('!mateo hola', ('chat', 'hola')),
    ('/mateo hola', ('chat', 'hola')),
    ('/mateo@MateoBot hola', ('chat', 'hola')),
    ('!MATEO hola', ('chat', 'hola')),
    ('!mateo', ('help', '')),
    ('/mateo', ('help', '')),
    ('!mateo ayuda', ('help', '')),
    ('/mateo help', ('help', '')),
    ('/start', ('help', '')),
    ('/help', ('help', '')),
    ('/ayuda', ('help', '')),
    ('!help', ('help', '')),
    ('hola', ('ignore', '')),
    ('/otrocomando hola', ('ignore', '')),
    ('', ('ignore', '')),
    ('   ', ('ignore', '')),
])
def test_parseo_de_comandos(text, expected):
    assert parse_incoming(text) == expected


def test_mencion_en_grupo_responde_y_mensaje_normal_se_ignora():
    assert parse_incoming('@MateoBot ¿qué hora es?', bot_username='MateoBot',
                          mentioned=True) == ('chat', '¿qué hora es?')
    assert parse_incoming('@MateoBot', bot_username='MateoBot',
                          mentioned=True) == ('help', '')
    assert parse_incoming('hola a todos') == ('ignore', '')


def test_en_privado_cualquier_texto_es_para_el_bot():
    assert parse_incoming('hola, ¿qué tal?', is_private=True) == ('chat', 'hola, ¿qué tal?')
    # …salvo comandos de otros bots, que no son para MATEO.
    assert parse_incoming('/clima', is_private=True) == ('ignore', '')


# ------------------------------------------------------------------- troceado
def test_split_message_no_parte_textos_cortos():
    assert split_message('hola', 2000) == ['hola']
    assert split_message('', 2000) == []


def test_split_message_respeta_el_limite_y_no_deja_trozos_vacios():
    text = ('línea de texto\n' * 300)  # ~4.800 caracteres
    chunks = split_message(text, 2000)
    assert len(chunks) > 1
    assert all(0 < len(c) <= 2000 for c in chunks)
    assert ''.join(c + '\n' for c in chunks).strip() == text.strip()


# ---------------------------------------------------------------------- núcleo
def test_respond_llama_al_motor_con_el_modelo_y_el_prompt():
    engine = FakeEngine()
    mateo = _bot(engine)
    reply = mateo.respond('¿qué es Python?', chat_id='chat-1')
    assert reply == 'respuesta del modelo'
    assert len(engine.calls) == 1
    call = engine.calls[0]
    assert call['model'] == 'modelo-de-prueba'
    assert call['options']['max_tokens'] == 2048
    user_messages = [m for m in call['messages'] if m['role'] == 'user']
    assert user_messages and user_messages[-1]['content'] == '¿qué es Python?'
    assert any(m['role'] == 'system' for m in call['messages'])


def test_respond_guarda_historial_por_chat():
    engine = FakeEngine()
    mateo = _bot(engine)
    mateo.respond('primera', chat_id='a')
    mateo.respond('segunda', chat_id='a')
    mateo.respond('otra', chat_id='b')
    second_call = engine.calls[1]['messages']
    contents = [m['content'] for m in second_call]
    assert 'primera' in contents and 'respuesta del modelo' in contents
    third_call = engine.calls[2]['messages']
    assert 'primera' not in [m['content'] for m in third_call]


def test_sin_modelo_no_llama_al_motor_y_lo_dice_claro():
    engine = FakeEngine()
    mateo = _bot(engine, model='')
    assert mateo.respond('hola') == NO_MODEL_TEXT
    assert engine.calls == []


def test_si_el_motor_falla_el_bot_contesta_un_error_y_sigue_vivo():
    engine = FakeEngine(fail=True)
    mateo = _bot(engine)
    assert mateo.respond('hola') == ERROR_TEXT
    engine.fail = False
    assert mateo.respond('hola') == 'respuesta del modelo'


def test_si_el_motor_esta_ocupado_avisa_en_vez_de_encolar():
    mateo = _bot()
    assert mateo._lock.acquire(blocking=False)  # lo tomamos nosotros
    try:
        assert mateo.respond('hola') == BUSY_TEXT
    finally:
        mateo._lock.release()


def test_handle_text_ignora_lo_que_no_va_para_el_bot():
    engine = FakeEngine()
    mateo = _bot(engine)
    assert mateo.handle_text('hola a todos') is None
    assert engine.calls == []
    assert mateo.handle_text('/start') == HELP_TEXT
    assert mateo.handle_text('!mateo hola') == 'respuesta del modelo'


def test_el_prompt_largo_se_recorta_antes_de_llegar_al_modelo():
    engine = FakeEngine()
    mateo = _bot(engine)
    mateo.respond('x' * 5000)
    user = [m for m in engine.calls[0]['messages'] if m['role'] == 'user'][-1]
    assert len(user['content']) <= 4000


# ------------------------------------------------------------------- Telegram
class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self._payload = payload or {}

    headers = {}

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_content(self, chunk_size=65536):
        import json as _json
        yield _json.dumps(self.json()).encode('utf-8')

    def json(self):
        return self._payload


def test_handle_telegram_update_privado_grupo_y_sin_mensaje():
    mateo = _bot()
    privado = {'message': {'text': 'hola', 'chat': {'id': 11, 'type': 'private'}}}
    assert handle_telegram_update(mateo, privado, 'MateoBot') == (
        11, 'respuesta del modelo')
    grupo = {'message': {'text': 'hola a todos',
                         'chat': {'id': 22, 'type': 'group'}}}
    assert handle_telegram_update(mateo, grupo, 'MateoBot') == (None, None)
    grupo_mateo = {'message': {'text': '/mateo hola',
                               'chat': {'id': 22, 'type': 'group'}}}
    assert handle_telegram_update(mateo, grupo_mateo, 'MateoBot')[0] == 22
    assert handle_telegram_update(mateo, {}, 'MateoBot') == (None, None)
    assert handle_telegram_update(mateo, {'message': {'chat': {'id': 1}}},
                                  'MateoBot') == (None, None)


def test_send_telegram_message_parte_respuestas_largas(monkeypatch):
    sent = []

    def fake_post(url, json=None, timeout=None, stream=None):
        sent.append({'url': url, 'json': json})
        return FakeResponse(200, {'ok': True})

    monkeypatch.setattr('services.bot.requests.post', fake_post)
    assert send_telegram_message('token', 7, 'x' * 5000) is True
    assert len(sent) == 2
    assert all(len(s['json']['text']) <= 4096 for s in sent)
    assert sent[0]['json']['chat_id'] == 7
    assert 'sendMessage' in sent[0]['url']


def test_send_telegram_message_devuelve_false_si_falla(monkeypatch):
    monkeypatch.setattr('services.bot.requests.post',
                        lambda *a, **k: FakeResponse(500, {}))
    assert send_telegram_message('token', 7, 'hola') is False


def test_run_telegram_sin_token_no_conecta(monkeypatch, capsys):
    monkeypatch.delenv('TELEGRAM_TOKEN', raising=False)
    assert run_telegram(bot=_bot()) == 2
    assert 'TELEGRAM_TOKEN' in capsys.readouterr().err


def test_run_telegram_sin_modelo_no_conecta(monkeypatch):
    monkeypatch.setenv('TELEGRAM_TOKEN', 'token-de-prueba')
    assert run_telegram(bot=_bot(model='')) == 2


def test_run_telegram_token_invalido_devuelve_2(monkeypatch):
    def fake_get(url, params=None, timeout=None, stream=None):
        return FakeResponse(401, {'ok': False})

    monkeypatch.setattr('services.bot.requests.get', fake_get)
    assert run_telegram(token='token-malo', bot=_bot()) == 2


def test_run_telegram_responde_a_un_update_sin_token_real(monkeypatch):
    engine = FakeEngine()
    mateo = _bot(engine)
    calls = {'get': 0}
    sent = []

    def fake_get(url, params=None, timeout=None, stream=None):
        calls['get'] += 1
        if 'getMe' in url:
            return FakeResponse(200, {'ok': True,
                                      'result': {'username': 'MateoBot'}})
        if calls['get'] == 2:
            return FakeResponse(200, {'ok': True, 'result': [{
                'update_id': 41,
                'message': {'text': '/mateo hola',
                            'chat': {'id': 99, 'type': 'group'}}}]})
        return FakeResponse(200, {'ok': True, 'result': []})

    def fake_post(url, json=None, timeout=None, stream=None):
        sent.append(json)
        return FakeResponse(200, {'ok': True})

    monkeypatch.setattr('services.bot.requests.get', fake_get)
    monkeypatch.setattr('services.bot.requests.post', fake_post)
    assert run_telegram(token='token-de-prueba', bot=mateo,
                        max_updates=2) == 0
    assert len(engine.calls) == 1
    assert sent == [{'chat_id': 99, 'text': 'respuesta del modelo'}]


# -------------------------------------------------------------------- Discord
class _FakeDiscordUser:
    def __init__(self, name='MateoBot'):
        self.name = name
        self.bot = False

    def __str__(self):
        return self.name


class _FakeDiscordChannel:
    def __init__(self, channel_id=123):
        self.id = channel_id
        self.sent = []

    async def send(self, text):
        self.sent.append(text)


class _FakeDiscordMessage:
    def __init__(self, content, channel, author=None, mentions=None):
        self.content = content
        self.channel = channel
        self.author = author or _FakeDiscordUser('alguien')
        self.mentions = mentions or []


class _FakeDiscordClient:
    instances = []

    def __init__(self, intents=None):
        self.intents = intents
        self.user = _FakeDiscordUser()
        self.handlers = {}
        self.run_token = None
        type(self).instances.append(self)

    def event(self, func):
        self.handlers[func.__name__] = func
        return func

    def run(self, token):
        self.run_token = token


class _FakeDiscordIntents:
    def __init__(self):
        self.message_content = False

    @classmethod
    def default(cls):
        return cls()


def _fake_discord_module(run_raises=None):
    module = types.ModuleType('discord')
    module.Intents = _FakeDiscordIntents
    # DMChannel es una clase DISTINTA del canal de grupo de las pruebas:
    # en Discord real un canal de texto no es un DM, y el bot solo trata
    # como privado lo que llega por DM de verdad.
    module.DMChannel = type('DMChannel', (), {})

    class LoginFailure(Exception):
        pass

    module.LoginFailure = LoginFailure

    class Client(_FakeDiscordClient):
        def run(self, token):
            self.run_token = token
            if run_raises is not None:
                raise run_raises

    module.Client = Client
    module._client_class = Client
    return module


def test_run_discord_sin_token_no_conecta(monkeypatch, capsys):
    monkeypatch.delenv('DISCORD_TOKEN', raising=False)
    assert run_discord(bot=_bot()) == 2
    assert 'DISCORD_TOKEN' in capsys.readouterr().err


def test_run_discord_sin_discord_py_avisa(monkeypatch, capsys):
    monkeypatch.setenv('DISCORD_TOKEN', 'token-de-prueba')
    monkeypatch.setitem(sys.modules, 'discord', None)
    assert run_discord(bot=_bot()) == 2
    assert 'discord.py' in capsys.readouterr().err


def test_run_discord_sin_modelo_no_conecta(monkeypatch):
    monkeypatch.setitem(sys.modules, 'discord', _fake_discord_module())
    assert run_discord(token='token-de-prueba', bot=_bot(model='')) == 2


def test_run_discord_login_invalido_devuelve_2(monkeypatch):
    module = _fake_discord_module(run_raises=None)
    # El run falso debe levantar LoginFailure del propio módulo falso.
    original_run = module.Client.run

    def failing_run(self, token):
        raise module.LoginFailure('bad token')

    module.Client.run = failing_run
    monkeypatch.setitem(sys.modules, 'discord', module)
    assert run_discord(token='token-malo', bot=_bot()) == 2
    module.Client.run = original_run


def test_run_discord_responde_a_una_mencion(monkeypatch):
    _FakeDiscordClient.instances.clear()
    module = _fake_discord_module()
    monkeypatch.setitem(sys.modules, 'discord', module)
    engine = FakeEngine()
    mateo = _bot(engine)
    assert run_discord(token='token-de-prueba', bot=mateo) == 0
    client = _FakeDiscordClient.instances[-1]
    assert client.run_token == 'token-de-prueba'
    assert client.intents.message_content is True, (
        'sin el intent message_content el bot no ve el texto de los mensajes')
    handler = client.handlers['on_message']
    channel = _FakeDiscordChannel()
    message = _FakeDiscordMessage('!mateo hola', channel,
                                  mentions=[client.user])
    asyncio.run(handler(message))
    assert channel.sent == ['respuesta del modelo']
    assert len(engine.calls) == 1
    # Un mensaje de grupo que no va para el bot no recibe respuesta.
    channel2 = _FakeDiscordChannel()
    asyncio.run(handler(_FakeDiscordMessage('hola a todos', channel2)))
    assert channel2.sent == []
    assert len(engine.calls) == 1


# ------------------------------------------------------------------------ CLI
def test_main_sin_plataforma_devuelve_2(capsys):
    assert main([]) == 2


def test_main_con_las_dos_plataformas_es_error_de_argparse():
    with pytest.raises(SystemExit) as exc:
        main(['--discord', '--telegram'])
    assert exc.value.code == 2


def test_main_help_sale_con_0():
    with pytest.raises(SystemExit) as exc:
        main(['--help'])
    assert exc.value.code == 0


def test_main_check_telegram_ok_sin_conectar(monkeypatch, capsys):
    monkeypatch.setenv('TELEGRAM_TOKEN', 'token-de-prueba')
    assert main(['--telegram', '--check', '--model', 'modelo-de-prueba']) == 0
    out = capsys.readouterr().out
    assert 'modelo-de-prueba' in out
    assert 'token-de-prueba' not in out, 'el token nunca debe imprimirse'


def test_main_check_sin_token_devuelve_2(monkeypatch):
    monkeypatch.delenv('TELEGRAM_TOKEN', raising=False)
    assert main(['--telegram', '--check', '--model', 'modelo-de-prueba']) == 2


def test_main_check_discord_sin_libreria_devuelve_2(monkeypatch):
    monkeypatch.setenv('DISCORD_TOKEN', 'token-de-prueba')
    monkeypatch.setitem(sys.modules, 'discord', None)
    assert main(['--discord', '--check', '--model', 'modelo-de-prueba']) == 2


# ------------------------------------------- S-05 / S-06 / V-03 / V-04 (1.6.0)
def test_http_error_summary_no_incluye_la_url_ni_el_token():
    import requests as _requests
    token = 'TOKEN-SECRETO-123'
    exc = _requests.exceptions.ConnectionError(
        f'HTTPSConnectionPool(host="api.telegram.org", url="/bot{token}/getUpdates")')
    resumen = bot_module._http_error_summary(exc)
    assert token not in resumen
    assert 'api.telegram.org' not in resumen
    assert 'ConnectionError' in resumen
    assert bot_module._redact(f'https://api.telegram.org/bot{token}/getMe',
                              token) == 'https://api.telegram.org/bot[TOKEN]/getMe'


def test_run_telegram_error_de_red_no_filtra_el_token(monkeypatch, capsys):
    import requests as _requests
    token = 'TOKEN-SECRETO-123'

    def fake_get(url, params=None, timeout=None, stream=None):
        raise _requests.exceptions.ConnectionError(
            f'falló https://api.telegram.org/bot{token}/getMe')

    monkeypatch.setattr('services.bot.requests.get', fake_get)
    assert run_telegram(token=token, bot=_bot()) == 1
    err = capsys.readouterr().err
    assert token not in err
    assert 'api.telegram.org' not in err
    assert 'ConnectionError' in err


def test_parse_id_list_ignora_basura_y_normaliza():
    assert bot_module._parse_id_list('111, 222 ;333') == {'111', '222', '333'}
    assert bot_module._parse_id_list(['111', 'no-un-id', 444]) == {'111', '444'}
    assert bot_module._parse_id_list('') == set()
    assert bot_module._parse_id_list(None) == set()


def test_modo_por_defecto_sigue_abierto_sin_lista_blanca():
    mateo = _bot()
    assert mateo.private is False
    assert mateo.handle_text('!mateo hola') == 'respuesta del modelo'


def test_modo_privado_deniega_por_defecto_y_autoriza_a_la_lista(monkeypatch):
    monkeypatch.setenv('BOT_PRIVATE', '1')
    monkeypatch.setenv('TELEGRAM_ALLOWED_USER_IDS', '111, 222')
    mateo = _bot()
    assert mateo.private is True
    assert mateo.is_authorized(111, 'telegram') is True
    assert mateo.is_authorized('222', 'telegram') is True
    assert mateo.is_authorized(999, 'telegram') is False
    assert mateo.is_authorized(None, 'telegram') is False
    assert mateo.is_authorized(111, 'discord') is False
    assert mateo.handle_text('!mateo hola', author_id=999,
                             platform='telegram') == bot_module.UNAUTHORIZED_TEXT
    assert mateo.handle_text('!mateo hola', author_id=111,
                             platform='telegram') == 'respuesta del modelo'
    # Sin autor identificado, en modo privado se deniega por defecto.
    assert mateo.handle_text('!mateo hola',
                             platform='telegram') == bot_module.UNAUTHORIZED_TEXT
    # Un mensaje de grupo que no va para el bot sigue sin respuesta.
    assert mateo.handle_text('hola a todos', author_id=999,
                             platform='telegram') is None


def test_modo_privado_por_settings_y_cli(monkeypatch, capsys):
    mateo = _bot(bot_private=True, bot_allowed_discord_ids=[777])
    assert mateo.private is True
    assert mateo.handle_text('!mateo hola', author_id=777,
                             platform='discord') == 'respuesta del modelo'
    assert mateo.handle_text('!mateo hola', author_id=1,
                             platform='discord') == bot_module.UNAUTHORIZED_TEXT
    monkeypatch.setenv('TELEGRAM_TOKEN', 'token-de-prueba')
    assert main(['--telegram', '--check', '--model', 'modelo-de-prueba',
                 '--private', '--allow-telegram', '555']) == 0
    assert 'privado' in capsys.readouterr().out


def test_discord_error_kind_distingue_permisos_rate_limit_y_conexion():
    module = types.ModuleType('discord')

    class Forbidden(Exception):
        pass

    class HTTPException(Exception):
        def __init__(self, status=None, retry_after=None):
            self.status = status
            self.retry_after = retry_after

    class ConnectionClosed(Exception):
        pass

    module.Forbidden = Forbidden
    module.HTTPException = HTTPException
    module.ConnectionClosed = ConnectionClosed
    assert bot_module._discord_error_kind(Forbidden(), module) == 'permissions'
    assert bot_module._discord_error_kind(HTTPException(429), module) == 'rate_limit'
    assert bot_module._discord_error_kind(HTTPException(403), module) == 'permissions'
    assert bot_module._discord_error_kind(ConnectionClosed(), module) == 'connection'
    assert bot_module._discord_error_kind(RuntimeError('boom'), module) == 'other'


def test_run_discord_sin_permiso_no_reintenta_ni_tumba_el_bot(monkeypatch):
    _FakeDiscordClient.instances.clear()
    module = _fake_discord_module()

    class Forbidden(Exception):
        pass

    module.Forbidden = Forbidden
    module.HTTPException = type('HTTPException', (Exception,), {})
    monkeypatch.setitem(sys.modules, 'discord', module)
    engine = FakeEngine()
    mateo = _bot(engine)
    assert run_discord(token='token-de-prueba', bot=mateo) == 0
    client = _FakeDiscordClient.instances[-1]
    handler = client.handlers['on_message']

    class _CanalSinPermiso(_FakeDiscordChannel):
        async def send(self, text):
            raise Forbidden('Missing Permissions')

    channel = _CanalSinPermiso()
    message = _FakeDiscordMessage('!mateo hola', channel,
                                  mentions=[client.user])
    asyncio.run(handler(message))
    assert len(engine.calls) == 1  # el modelo sí contestó…
    assert channel.sent == []  # …pero el envío falló por permisos


def test_run_discord_rate_limit_reintenta_una_vez(monkeypatch):
    _FakeDiscordClient.instances.clear()
    module = _fake_discord_module()

    class HTTPException(Exception):
        def __init__(self, status=None, retry_after=None):
            self.status = status
            self.retry_after = retry_after

    module.HTTPException = HTTPException
    module.Forbidden = type('Forbidden', (Exception,), {})
    monkeypatch.setitem(sys.modules, 'discord', module)
    engine = FakeEngine()
    mateo = _bot(engine)
    assert run_discord(token='token-de-prueba', bot=mateo) == 0
    client = _FakeDiscordClient.instances[-1]
    handler = client.handlers['on_message']

    class _CanalConRateLimit(_FakeDiscordChannel):
        def __init__(self):
            super().__init__()
            self.intentos = 0

        async def send(self, text):
            self.intentos += 1
            if self.intentos == 1:
                raise HTTPException(status=429, retry_after=0.01)
            self.sent.append(text)

    channel = _CanalConRateLimit()
    message = _FakeDiscordMessage('!mateo hola', channel,
                                  mentions=[client.user])
    asyncio.run(handler(message))
    assert channel.sent == ['respuesta del modelo']
    assert channel.intentos == 2


def test_handle_telegram_update_rechaza_estructuras_malformadas():
    mateo = _bot()
    assert handle_telegram_update(mateo, 'no-un-dict', 'MateoBot') == (None, None)
    assert handle_telegram_update(mateo, {'message': 'texto'}, 'MateoBot') == (None, None)
    assert handle_telegram_update(
        mateo, {'message': {'text': 123, 'chat': {'id': 1}}}, 'MateoBot') == (None, None)
    assert handle_telegram_update(
        mateo, {'message': {'text': 'hola', 'chat': {'id': [1]}}}, 'MateoBot') == (None, None)
    assert handle_telegram_update(
        mateo, {'message': {'text': 'hola', 'chat': {'id': 1, 'type': 7}}},
        'MateoBot') == (None, None)
    assert handle_telegram_update(mateo, {'message': {'text': 'hola'}},
                                  'MateoBot') == (None, None)
    # `from` con id no entero no rompe: en modo abierto contesta igual.
    update = {'message': {'text': 'hola', 'chat': {'id': 5, 'type': 'private'},
                          'from': {'id': 'no-entero'}}}
    assert handle_telegram_update(mateo, update, 'MateoBot')[0] == 5


def test_telegram_updates_from_valida_que_result_sea_lista():
    assert bot_module._telegram_updates_from({'result': 'no-una-lista'}) == []
    assert bot_module._telegram_updates_from({'result': {'update_id': 1}}) == []
    assert bot_module._telegram_updates_from('no-un-dict') == []
    assert bot_module._telegram_updates_from(
        {'result': [{'update_id': 1, 'message': {'text': 'hola',
                                                 'chat': {'id': 1}}},
                    'no-un-dict',
                    {'message': 'texto'}]})[0]['update_id'] == 1


def test_run_telegram_result_malformado_no_tumba_el_bot(monkeypatch):
    engine = FakeEngine()
    mateo = _bot(engine)
    calls = {'get': 0}

    def fake_get(url, params=None, timeout=None, stream=None):
        calls['get'] += 1
        if 'getMe' in url:
            return FakeResponse(200, {'ok': True,
                                      'result': {'username': 'MateoBot'}})
        # `result` como diccionario en vez de lista: antes se iteraban sus
        # claves y el bot moría con AttributeError.
        return FakeResponse(200, {'ok': True,
                                  'result': {'update_id': 41,
                                             'message': {'text': '/mateo hola',
                                                         'chat': {'id': 99}}}})

    monkeypatch.setattr('services.bot.requests.get', fake_get)
    assert run_telegram(token='token-de-prueba', bot=mateo,
                        max_updates=1) == 0
    assert engine.calls == []
