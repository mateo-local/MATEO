"""Modo privado del bot (N-06, MATEO 1.6.2, agente E).

Cubre lo que la re-auditoría pidió verificar y arreglar sin cambiar el
comportamiento por defecto:

1. El bot sigue público por defecto (decisión del proyecto, fijada aquí
   para que nadie lo cambie a escondidas).
2. En público, el aviso `PUBLIC_MODE_WARNING` sale en el registro al
   arrancar (Discord y Telegram), en `--check` y en el estado que lee
   Ajustes → Bot (`Backend._bot_state`).
3. Activar el modo privado es trivial: interruptor en Ajustes → Bot
   (`setSetting('bot_private', ...)`), `BOT_PRIVATE=1` o `--private`, y
   las listas blancas se editan desde la UI y sobreviven a guardar y
   cargar los ajustes (antes `core/config.py` las borraba al sanitizar).

Ninguna prueba se conecta de verdad ni usa un token o un modelo real:
el motor es un doble, la HTTP de Telegram es un doble y `discord.py` se
sustituye por un módulo falso en `sys.modules`.
"""
import inspect
import sys
import types
from types import SimpleNamespace

import pytest

from services import bot as bot_module
from services.bot import (
    PUBLIC_MODE_WARNING,
    MateoBot,
    main,
    public_mode_warning,
    run_discord,
    run_telegram,
)
from core.config import DEFAULT, load_settings, save_settings
import ui.webstudio as webstudio
from ui.webstudio import Backend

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

AVISO = 'Cualquiera que encuentre tu bot puede usar tu modelo local'


class FakeEngine:
    """Doble del motor local: contesta sin arrancar llama-server."""

    def __init__(self, reply='respuesta del modelo'):
        self.reply = reply

    def chat(self, model, messages, options, stop, on_chunk, **kwargs):
        if on_chunk:
            on_chunk(self.reply)
        return self.reply

    def shutdown(self):
        pass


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


def _bot(**settings):
    merged = dict(SETTINGS)
    merged.update(settings)
    return MateoBot(engine=FakeEngine(), settings=merged, env={})


def _fake_discord_module():
    """`discord.py` mínimo: solo lo que `run_discord` toca antes de
    conectar (el aviso sale antes de `client.run`, así que el `run` falso
    no hace nada)."""
    module = types.ModuleType('discord')

    class Intents:
        def __init__(self):
            self.message_content = False

        @classmethod
        def default(cls):
            return cls()

    module.Intents = Intents
    module.DMChannel = type('DMChannel', (), {})

    class LoginFailure(Exception):
        pass

    module.LoginFailure = LoginFailure

    class Client:
        def __init__(self, intents=None):
            self.intents = intents
            self.handlers = {}

        def event(self, func):
            self.handlers[func.__name__] = func
            return func

        def run(self, token):
            return None

    module.Client = Client
    return module


def _fake_telegram_get(url, params=None, timeout=None, stream=None):
    if 'getMe' in url:
        return FakeResponse(200, {'ok': True,
                                  'result': {'username': 'MateoBot'}})
    return FakeResponse(200, {'ok': True, 'result': []})


def _backend(cfg):
    """Backend sin ventana real, como en `test_webstudio_fixes_151.py`:
    solo lo que tocan `_bot_state` y `setSetting`."""
    backend = Backend.__new__(Backend)
    backend.window = SimpleNamespace()
    backend.cfg = cfg
    backend.attachments = []
    backend._previews = {}
    backend.emit_state = lambda: None
    backend.notice = SimpleNamespace(emit=lambda *a: None)
    backend.failed = SimpleNamespace(emit=lambda *a: None)
    return backend


# ------------------------------------------------------- 1. valor por defecto
def test_por_defecto_el_bot_sigue_publico_decision_del_proyecto():
    """N-06: el modo privado viene DESACTIVADO por defecto y así se queda
    por decisión del proyecto. Este test fija la decisión: si alguien
    cambia el comportamiento por defecto, tiene que cambiar este test
    a propósito, no por accidente."""
    mateo = _bot()
    assert mateo.private is False
    assert mateo.is_authorized(12345, 'discord') is True
    assert mateo.is_authorized(12345, 'telegram') is True


def test_public_mode_warning_devuelve_el_aviso_en_publico_y_nada_en_privado():
    publico = _bot()
    assert public_mode_warning(publico) == PUBLIC_MODE_WARNING
    assert AVISO in public_mode_warning(publico)
    privado = _bot(bot_private=True, bot_allowed_discord_ids=[777])
    assert public_mode_warning(privado) is None
    # Un objeto sin atributo `private` se trata como público, nunca como
    # privado por accidente.
    assert public_mode_warning(SimpleNamespace()) == PUBLIC_MODE_WARNING


# ------------------------------------------------------------- 2. el aviso
def test_check_en_publico_avisa_del_riesgo(monkeypatch, capsys):
    monkeypatch.setenv('TELEGRAM_TOKEN', 'token-de-prueba')
    monkeypatch.delenv('BOT_PRIVATE', raising=False)
    assert main(['--telegram', '--check', '--model',
                 'modelo-de-prueba']) == 0
    out = capsys.readouterr().out
    assert 'Modo abierto' in out, 'se conserva la línea de antes'
    assert AVISO in out
    assert 'token-de-prueba' not in out, 'el token nunca debe imprimirse'


def test_check_en_privado_no_avisa(monkeypatch, capsys):
    monkeypatch.setenv('TELEGRAM_TOKEN', 'token-de-prueba')
    assert main(['--telegram', '--check', '--model', 'modelo-de-prueba',
                 '--private', '--allow-telegram', '555']) == 0
    out = capsys.readouterr().out
    assert 'privado' in out
    assert AVISO not in out


def test_run_telegram_en_publico_deja_aviso_en_el_registro(monkeypatch, capsys):
    monkeypatch.setattr('services.bot.requests.get', _fake_telegram_get)
    assert run_telegram(token='<redacted>', bot=_bot(), max_updates=1) == 0
    err = capsys.readouterr().err
    assert AVISO in err
    assert '<redacted>' not in err


def test_run_telegram_en_privado_no_avisa(monkeypatch, capsys):
    monkeypatch.setattr('services.bot.requests.get', _fake_telegram_get)
    mateo = _bot(bot_private=True, bot_allowed_telegram_ids=[111])
    assert run_telegram(token='<redacted>', bot=mateo, max_updates=1) == 0
    assert AVISO not in capsys.readouterr().err


def test_run_discord_en_publico_deja_aviso_en_el_registro(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, 'discord', _fake_discord_module())
    assert run_discord(token='<redacted>', bot=_bot()) == 0
    err = capsys.readouterr().err
    assert AVISO in err
    assert '<redacted>' not in err


def test_run_discord_en_privado_no_avisa(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, 'discord', _fake_discord_module())
    mateo = _bot(bot_private=True, bot_allowed_discord_ids=[777])
    assert run_discord(token='<redacted>', bot=mateo) == 0
    assert AVISO not in capsys.readouterr().err


# ------------------------------------------------------- 3. activar el modo
def test_activar_modo_privado_por_env(monkeypatch):
    monkeypatch.setenv('BOT_PRIVATE', '1')
    assert MateoBot(engine=FakeEngine(),
                    settings=dict(SETTINGS)).private is True
    monkeypatch.setenv('BOT_PRIVATE', '0')
    assert MateoBot(engine=FakeEngine(),
                    settings=dict(SETTINGS)).private is False


def test_env_manda_sobre_ajustes_cuando_esta_definida(monkeypatch):
    """La variable de entorno es el interruptor sin tocar archivos: si
    está definida manda, también para apagar. Sin ella, mandan los
    ajustes guardados (el interruptor de Ajustes → Bot)."""
    monkeypatch.setenv('BOT_PRIVATE', '1')
    mateo = MateoBot(engine=FakeEngine(),
                     settings=dict(SETTINGS, bot_private=False))
    assert mateo.private is True
    monkeypatch.setenv('BOT_PRIVATE', '0')
    mateo = MateoBot(engine=FakeEngine(),
                     settings=dict(SETTINGS, bot_private=True))
    assert mateo.private is False
    monkeypatch.delenv('BOT_PRIVATE', raising=False)
    mateo = MateoBot(engine=FakeEngine(),
                     settings=dict(SETTINGS, bot_private=True))
    assert mateo.private is True


def test_lista_blanca_sobrevive_a_guardar_y_cargar_ajustes():
    """N-06b (derivado): la ruta por `settings` que documentaba `bot.py`
    estaba muerta — `core/config.py` borraba `bot_private` y las listas
    al sanitizar, así que el bot siempre arrancaba público aunque se
    guardara el modo privado. Ahora sobrevive a la vuelta completa."""
    try:
        save_settings({'model': 'modelo-de-prueba', 'bot_private': True,
                       'bot_allowed_discord_ids': '123,456',
                       'bot_allowed_telegram_ids': '789'})
        cargados = load_settings()
        assert cargados['bot_private'] is True
        assert cargados['bot_allowed_discord_ids'] == '123,456'
        assert cargados['bot_allowed_telegram_ids'] == '789'
        mateo = MateoBot(engine=FakeEngine(), settings=cargados)
        assert mateo.private is True
        assert mateo.is_authorized(123, 'discord') is True
        assert mateo.is_authorized(999, 'discord') is False
        assert mateo.is_authorized(789, 'telegram') is True
    finally:
        save_settings(dict(DEFAULT))


# ------------------------------------------------------------- 4. la UI
def test_ajustes_bot_en_webstudio_persisten_y_se_canonizan(monkeypatch):
    """El interruptor y las listas de Ajustes → Bot se guardan en
    `settings.json` y vuelven a leerse; la lista se guarda canónica
    ('123,456') y lo que no es un entero se ignora sin romper nada."""
    monkeypatch.delenv('BOT_PRIVATE', raising=False)
    try:
        backend = _backend(dict(DEFAULT))
        backend.setSetting('bot_private', 'true')
        assert backend.cfg['bot_private'] is True
        assert load_settings()['bot_private'] is True
        backend.setSetting('bot_allowed_discord_ids', ' 12a, 123 ,456,,')
        assert backend.cfg['bot_allowed_discord_ids'] == '123,456'
        assert (load_settings()['bot_allowed_discord_ids']
                == '123,456')
        backend.setSetting('bot_allowed_telegram_ids', 'basura')
        assert backend.cfg['bot_allowed_telegram_ids'] == ''
        backend.setSetting('bot_private', 'false')
        assert backend.cfg['bot_private'] is False
        # Una clave parecida pero no permitida no se guarda ni rompe nada.
        backend.setSetting('bot_private_x', 'true')
        assert 'bot_private_x' not in backend.cfg
    finally:
        save_settings(dict(DEFAULT))


def test_bot_state_de_webstudio_avisa_en_publico_y_calla_en_privado(monkeypatch):
    monkeypatch.delenv('BOT_PRIVATE', raising=False)
    monkeypatch.delenv('DISCORD_ALLOWED_USER_IDS', raising=False)
    monkeypatch.delenv('TELEGRAM_ALLOWED_USER_IDS', raising=False)
    backend = _backend(dict(DEFAULT))
    estado = backend._bot_state()
    assert estado['private'] is False
    # Con DEFAULT la clave existe (False): el origen es Ajustes, no el
    # entorno. 'off' solo sale cuando ni el entorno ni los ajustes
    # definen nada (p. ej. un settings.json anterior a la 1.6.2).
    assert estado['privateSource'] == 'settings'
    assert estado['warning'] == PUBLIC_MODE_WARNING
    assert AVISO in estado['warning']
    assert estado['discordIds'] == []
    assert estado['telegramIds'] == []
    backend_sin_clave = _backend({'model': 'm'})
    assert backend_sin_clave._bot_state()['privateSource'] == 'off'

    backend.cfg.update({'bot_private': True,
                        'bot_allowed_discord_ids': '456,123',
                        'bot_allowed_telegram_ids': '789'})
    estado = backend._bot_state()
    assert estado['private'] is True
    assert estado['privateSource'] == 'settings'
    assert estado['warning'] is None
    assert estado['discordIds'] == ['123', '456']
    assert estado['telegramIds'] == ['789']

    # Con BOT_PRIVATE definida manda el entorno, y las listas también se
    # pueden venir por variables de entorno.
    monkeypatch.setenv('BOT_PRIVATE', '1')
    monkeypatch.setenv('DISCORD_ALLOWED_USER_IDS', '999')
    backend.cfg.update({'bot_private': False,
                        'bot_allowed_discord_ids': ''})
    estado = backend._bot_state()
    assert estado['private'] is True
    assert estado['privateSource'] == 'env'
    assert estado['warning'] is None
    assert estado['discordIds'] == ['999']


def test_state_expone_las_claves_del_bot_a_la_interfaz():
    """El puente `state()` es lo que lee Ajustes: las claves del bot
    tienen que estar en el `settings` que se emite y el bloque `bot` con
    el aviso tiene que estar en el estado."""
    fuente = inspect.getsource(Backend.state)
    assert "'bot_private'" in fuente
    assert "'bot_allowed_discord_ids'" in fuente
    assert "'bot_allowed_telegram_ids'" in fuente
    assert "'bot': self._bot_state()" in fuente


def test_ajustes_bot_no_escribe_los_ids_en_el_registro(monkeypatch):
    """La auditoría guarda el conteo de IDs autorizados, no los IDs en
    claro (el registro se comparte al reportar fallos y no se rota)."""
    monkeypatch.delenv('BOT_PRIVATE', raising=False)
    registro = webstudio.DATA / 'audit.jsonl'
    antes = (registro.read_text(encoding='utf-8')
             if registro.exists() else '')
    try:
        backend = _backend(dict(DEFAULT))
        backend.setSetting('bot_allowed_discord_ids', '123,456')
        nuevas = (registro.read_text(encoding='utf-8')
                  if registro.exists() else '')[len(antes):]
        assert 'bot_allowed_discord_ids=2 IDs' in nuevas
        assert '123' not in nuevas
        assert '456' not in nuevas
    finally:
        save_settings(dict(DEFAULT))
