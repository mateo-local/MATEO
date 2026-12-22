"""Hallazgo H-02 máximo / H-04 (1.6.11, re-auditoría de 1.6.10) — el
tope de usuarios del limitador del bot no se puede subir por encima
de 10000 por ninguna vía.

Verificado contra el código real de 1.6.10 antes de tocar nada: el
hallazgo es REAL, pero solo en dos de las tres capas. La capa de
settings.json ya acotaba: `core/config.py::LIMITS`
(`bot_rate_limit_max_users` = (0, 10000), línea ~124) y `_sanitize`
(líneas ~150-161) dejaban un 999999 en 10000, y el test de 1.6.10
`test_config_sanitize_max_users_cero_o_negativo_vuelve_a_500` ya lo
cubría. En cambio `services/bot.py::_entero_config` (líneas 381-397)
no tenía parámetro de máximo y devolvía el entero tal cual si era
>= 1, así que `BOT_RATE_LIMIT_MAX_USERS=1000000000` llegaba a
`_config_limites` (líneas 443-445) sin acotar; y
`_RateLimiter.__init__` (líneas 495-497) hacía `self.max_users =
_usuarios if _usuarios >= 1 else 500`, sin tope superior — su
comentario decía que `core/config.py` lo acotaba, pero eso solo
valía cuando el valor venía de settings.json, no por constructor
ni por variable de entorno. Reproducido en 1.6.10 antes del
arreglo: env 1000000000 -> 1000000000, override 1000000000 ->
1000000000 y `_RateLimiter(max_users=1000000000).max_users` ->
1000000000.

Decisión (sigue el patrón del proyecto, no rechaza con error):
`core/config.py::_clamp` ya corrige la configuración inválida en
silencio hacia un valor seguro, y 1.6.10 hizo lo mismo con el 0 y
los negativos (vuelven al defecto 500). Así que un valor > 10000
queda en 10000 (clamp) en las tres capas: (1) settings.json, en
`core/config.py` (ya existía, se verifica aquí sin cambiar nada);
(2) resolución de valores en `services/bot.py::_entero_config` /
`_config_limites`, con el nuevo parámetro `maximo`; (3) el
constructor de `_RateLimiter` como última defensa, con la nueva
constante `BOT_RATE_LIMIT_MAX_USERS_MAX = 10000`. El 0 o negativo
sigue volviendo a 500 (comportamiento 1.6.10, intacto) y 500 y 1000
se mantienen tal cual. No cambia el default de 500 ni el modo
privado del bot (sigue desactivado por defecto, decisión de Mateo
desde 1.6.2; no se toca).
"""
import core.config as config
from services.bot import (
    BOT_RATE_LIMIT_MAX_USERS,
    BOT_RATE_LIMIT_MAX_USERS_MAX,
    MateoBot,
    _RateLimiter,
    _config_limites,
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
    """Doble del motor local: el limitador no lo necesita, pero MateoBot
    lo pide para construirse."""

    def chat(self, model, messages, options, stop, on_chunk, **kwargs):
        return 'respuesta del modelo'

    def shutdown(self):
        pass


class _Reloj:
    def __init__(self, ahora=1000.0):
        self.ahora = ahora

    def now(self):
        return self.ahora


def _bot(**kwargs):
    return MateoBot(engine=FakeEngine(), settings=dict(SETTINGS), **kwargs)


def _limiter(**kwargs):
    base = dict(max_per_window=30, window_seconds=600,
                backoff_base_seconds=60, backoff_max_seconds=600,
                now=_Reloj().now)
    base.update(kwargs)
    return _RateLimiter(**base)


# ------------- (a) constructor del limitador: > 10000 queda en 10000
def test_limiter_max_users_enorme_queda_en_10000():
    assert BOT_RATE_LIMIT_MAX_USERS_MAX == 10000
    for valor in (10001, 20000, 1000000000):
        assert _limiter(max_users=valor).max_users == 10000


def test_limiter_max_users_borde_10000_y_valores_validos():
    # 10000 se respeta tal cual; 1000 y 500 también (no se tocan).
    assert _limiter(max_users=10000).max_users == 10000
    assert _limiter(max_users=1000).max_users == 1000
    assert _limiter(max_users=500).max_users == 500
    # Y el 0 o negativo sigue volviendo al defecto 500 (1.6.10, H-02).
    assert _limiter(max_users=0).max_users == 500
    assert _limiter(max_users=-1).max_users == 500
    assert _limiter(max_users=-100).max_users == 500


def test_limiter_max_users_enorme_no_deja_crecer_registros():
    # El tope acotado se cumple de verdad en check(): con
    # max_users=1000000000, 10001 usuarios distintos no pasan de
    # 10000 registros.
    limiter = _limiter(max_users=1000000000)
    assert limiter.max_users == 10000
    for i in range(10001):
        assert limiter.check(('telegram', str(i))) is None
    assert len(limiter._registros) == 10000


# ------- (b) resolución de valores: env, settings y constructor
def test_config_limites_max_users_enorme_queda_en_10000(monkeypatch):
    # Variable de entorno (la vía que denunciaba el hallazgo).
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '1000000000')
    assert _config_limites(env=None, settings={})[4] == 10000
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '10001')
    assert _config_limites(env=None, settings={})[4] == 10000
    # settings sin pasar por _sanitize (como lo recibe MateoBot con el
    # dict directo): la capa de bot.py lo acota igual.
    assert _config_limites(
        env={}, settings={'bot_rate_limit_max_users': 1000000000})[4] \
        == 10000
    # Argumento del constructor (overrides, con precedencia).
    assert _config_limites(
        env={}, settings={}, overrides={'max_users': 1000000000})[4] \
        == 10000
    # El borde y los valores válidos no se tocan por ninguna vía.
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '10000')
    assert _config_limites(env=None, settings={})[4] == 10000
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '1000')
    assert _config_limites(env=None, settings={})[4] == 1000
    assert _config_limites(
        env={}, settings={'bot_rate_limit_max_users': 500})[4] == 500


def test_bot_max_users_enorme_por_constructor_queda_en_10000():
    assert _bot(env={}, rate_limit_max_users=1000000000
                ).rate_limiter.max_users == 10000
    assert _bot(env={}, rate_limit_max_users=10001
                ).rate_limiter.max_users == 10000
    assert _bot(env={}, rate_limit_max_users=10000
                ).rate_limiter.max_users == 10000
    assert _bot(env={}, rate_limit_max_users=1000
                ).rate_limiter.max_users == 1000


def test_bot_max_users_enorme_por_variable_de_entorno_queda_en_10000(
        monkeypatch):
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '1000000000')
    assert _bot().rate_limiter.max_users == 10000
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '10001')
    assert _bot().rate_limiter.max_users == 10000
    # Con el constructor por encima, manda el constructor (también
    # acotado a 10000).
    assert _bot(rate_limit_max_users=999999).rate_limiter.max_users \
        == 10000


def test_bot_max_users_enorme_por_settings_queda_en_10000():
    settings = dict(SETTINGS)
    settings['bot_rate_limit_max_users'] = 1000000000
    mateo = MateoBot(engine=FakeEngine(), settings=settings, env={})
    assert mateo.rate_limiter.max_users == 10000
    settings['bot_rate_limit_max_users'] = 10001
    mateo = MateoBot(engine=FakeEngine(), settings=settings, env={})
    assert mateo.rate_limiter.max_users == 10000


# ------------- (c) settings.json: la capa 1 ya acotaba (verificación)
def test_config_sanitize_max_users_enorme_queda_en_10000():
    # settings.json pasa por _sanitize al cargar (load_settings) y al
    # guardar (save_settings): un valor guardado a mano por encima de
    # 10000 queda en 10000 antes de llegar al bot. Esta capa ya
    # existía en 1.6.10; el test la fija para que ninguna de las tres
    # capas pueda perder el máximo en el futuro.
    assert config._sanitize(
        {'bot_rate_limit_max_users': 1000000000}
    )['bot_rate_limit_max_users'] == 10000
    assert config._sanitize(
        {'bot_rate_limit_max_users': 10001}
    )['bot_rate_limit_max_users'] == 10000
    assert config._sanitize(
        {'bot_rate_limit_max_users': 10000}
    )['bot_rate_limit_max_users'] == 10000
    # El default sigue siendo 500.
    assert config._sanitize({})['bot_rate_limit_max_users'] == 500
    assert BOT_RATE_LIMIT_MAX_USERS == 500
