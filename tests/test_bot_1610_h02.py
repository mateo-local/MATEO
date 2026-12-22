"""Hallazgo H-02 (1.6.10, re-auditoría de 1.6.9) — el tope de usuarios
del limitador del bot NO se puede desactivar.

Verificado contra el código real de 1.6.9 antes de tocar nada: el
hallazgo es REAL. `services/bot.py::_RateLimiter.__init__` hacía
`self.max_users = max(0, int(max_users))` (línea 474) y `check()`
solo aplicaba el tope `if self.max_users > 0` (líneas 487-488), así
que `max_users=0` dejaba `_registros` sin límite de capacidad. La
misma vía existía en la configuración: `_config_limites` pasaba
mínimo 0 para `max_users` (líneas 429-431) y `core/config.py`
`LIMITS['bot_rate_limit_max_users'] = (0, 10000)` (línea 120), así
que un 0 o negativo en constructor, variable de entorno o
settings.json quitaba la protección de memoria del hallazgo P1 de
1.6.9. ChatGPT lo clasifica como NO vulnerabilidad explotable por
defecto (hace falta que alguien con acceso al equipo o a la
configuración lo desactive a propósito), pero la protección debe
existir siempre, aunque la configuración intente quitarla.

Decisión (sigue el patrón del proyecto, no rechaza con error):
`core/config.py::_clamp`/`_sanitize` y `services/bot.py::
_entero_config` ya corrigen la configuración inválida en silencio
hacia un valor seguro (nunca rompen el arranque), y el test de 1.6.9
`test_bot_tope_de_usuarios_invalido_vuelve_al_defecto` ya
documenta "inválido vuelve al defecto" para un valor no numérico.
Así que un 0 o negativo vuelve al valor seguro por defecto (500),
no al mínimo 1 (un tope de 1 expulsaría a casi todo el mundo) ni a
un rechazo con error. Subir el tope por configuración sigue
permitido, acotado a 10000 por `core/config.py` (LIMITS).

NOTA para el coordinador: dos tests de 1.6.9 codifican el
comportamiento antiguo y hay que actualizarlos aparte (este archivo
no los toca): `test_limiter_sin_tope_de_usuarios_con_max_users_cero`
(esperaba 100 registros sin tope con max_users=0) y
`test_bot_tope_de_usuarios_invalido_vuelve_al_defecto` (esperaba
max_users == 0 con la variable de entorno en '-5'); con el arreglo
ambos esperan 500.
"""
import core.config as config
from services.bot import (
    BOT_RATE_LIMIT_MAX_USERS,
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


# --------------------------------- (a) constructor: 0 o negativo -> 500
def test_limiter_max_users_cero_vuelve_al_defecto_500():
    limiter = _RateLimiter(max_per_window=30, window_seconds=600,
                           backoff_base_seconds=60,
                           backoff_max_seconds=600, max_users=0,
                           now=_Reloj().now)
    assert limiter.max_users == BOT_RATE_LIMIT_MAX_USERS == 500
    # Con el tope activo, 600 usuarios distintos ya no crecen sin freno.
    for i in range(600):
        assert limiter.check(('telegram', str(i))) is None
    assert len(limiter._registros) == 500


def test_limiter_max_users_negativo_vuelve_al_defecto_500():
    for valor in (-1, -3, -500):
        limiter = _RateLimiter(max_per_window=30, window_seconds=600,
                               backoff_base_seconds=60,
                               backoff_max_seconds=600, max_users=valor,
                               now=_Reloj().now)
        assert limiter.max_users == 500


def test_bot_max_users_cero_o_negativo_por_constructor_vuelve_a_500():
    assert _bot(env={}, rate_limit_max_users=0).rate_limiter.max_users == 500
    assert _bot(env={}, rate_limit_max_users=-7).rate_limiter.max_users == 500


# ----------------------- (b) negativo por cada vía de configuración
def test_config_limites_max_users_negativo_vuelve_a_500(monkeypatch):
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '-5')
    assert _config_limites(env=None, settings={})[4] == 500
    assert _config_limites(
        env={}, settings={'bot_rate_limit_max_users': -5})[4] == 500
    assert _config_limites(
        env={}, settings={}, overrides={'max_users': -1})[4] == 500


# ---------------- (c) 0 por variable de entorno y por settings.json
def test_bot_max_users_cero_por_variable_de_entorno_vuelve_a_500(
        monkeypatch):
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '0')
    assert _bot().rate_limiter.max_users == 500
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '-5')
    assert _bot().rate_limiter.max_users == 500


def test_bot_max_users_cero_por_settings_vuelve_a_500():
    # settings SIN pasar por _sanitize (como lo recibe MateoBot cuando
    # se le pasa el dict directo): la capa de bot.py lo corrige.
    settings = dict(SETTINGS)
    settings['bot_rate_limit_max_users'] = 0
    mateo = MateoBot(engine=FakeEngine(), settings=settings, env={})
    assert mateo.rate_limiter.max_users == 500
    settings['bot_rate_limit_max_users'] = -10
    mateo = MateoBot(engine=FakeEngine(), settings=settings, env={})
    assert mateo.rate_limiter.max_users == 500


def test_config_sanitize_max_users_cero_o_negativo_vuelve_a_500():
    # settings.json pasa por _sanitize al cargar (load_settings): un 0
    # o negativo guardado a mano vuelve a 500 antes de llegar al bot.
    assert config._sanitize(
        {'bot_rate_limit_max_users': 0})['bot_rate_limit_max_users'] == 500
    assert config._sanitize(
        {'bot_rate_limit_max_users': -5})['bot_rate_limit_max_users'] == 500
    # Lo no numérico ya volvía al defecto en 1.6.9 y sigue igual.
    assert config._sanitize(
        {'bot_rate_limit_max_users': 'caliente'}
    )['bot_rate_limit_max_users'] == 500
    # Y el máximo 10000 se mantiene.
    assert config._sanitize(
        {'bot_rate_limit_max_users': 999999}
    )['bot_rate_limit_max_users'] == 10000


# ---------------- (d) el límite sigue funcionando con 500 (LRU intacta)
def test_limiter_tope_por_defecto_500_expulsa_lru():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=30, window_seconds=600,
                           backoff_base_seconds=60,
                           backoff_max_seconds=600,
                           now=reloj.now)
    assert limiter.max_users == 500
    for i in range(600):
        assert limiter.check(('telegram', str(i))) is None
        assert len(limiter._registros) <= 500
    assert len(limiter._registros) == 500
    # LRU: quedan los 500 más recientes; los 100 primeros se expulsaron.
    assert set(limiter._registros) == {('telegram', str(i))
                                       for i in range(100, 600)}


def test_limiter_tope_500_tras_intento_de_desactivarlo_expulsa_lru():
    # El mismo comportamiento con max_users=0: el intento de quitar el
    # tope deja el límite de 500 intacto, incluida la expulsión LRU.
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=30, window_seconds=600,
                           backoff_base_seconds=60,
                           backoff_max_seconds=600, max_users=0,
                           now=reloj.now)
    for i in range(600):
        assert limiter.check(('telegram', str(i))) is None
    assert len(limiter._registros) == 500
    assert set(limiter._registros) == {('telegram', str(i))
                                       for i in range(100, 600)}


# ---------------- (e) un valor válido distinto sigue respetándose
def test_limiter_max_users_valido_distinto_se_respeta():
    limiter = _RateLimiter(max_per_window=30, window_seconds=600,
                           backoff_base_seconds=60,
                           backoff_max_seconds=600, max_users=100,
                           now=_Reloj().now)
    assert limiter.max_users == 100
    for i in range(150):
        assert limiter.check(('telegram', str(i))) is None
    assert len(limiter._registros) == 100


def test_bot_max_users_valido_distinto_por_env_y_settings(monkeypatch):
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '100')
    assert _bot().rate_limiter.max_users == 100
    settings = dict(SETTINGS)
    settings['bot_rate_limit_max_users'] = 100
    mateo = MateoBot(engine=FakeEngine(), settings=settings, env={})
    assert mateo.rate_limiter.max_users == 100
    # Y por constructor, con precedencia sobre entorno y settings.
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '9')
    settings['bot_rate_limit_max_users'] = 8
    mateo = MateoBot(engine=FakeEngine(), settings=settings,
                     rate_limit_max_users=100)
    assert mateo.rate_limiter.max_users == 100
