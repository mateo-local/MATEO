"""Hallazgo P1 (1.6.9, MEDIA) — tope de registros del limitador del bot.

Verificado contra el código real de 1.6.8 antes de tocar nada: `_limpiar()`
borraba registros viejos, pero dentro de una misma ventana cada usuario
nuevo creaba un registro en `_registros` sin límite de capacidad; en un
bot público (modo privado desactivado) muchos identificadores distintos
en 600 s podían hacer crecer la memoria sin freno. Medido: un registro
con 1 marca son ~1.040 B y con la ventana llena (30 marcas) ~1.660 B;
el tope por defecto de 500 deja la tabla por debajo de 1 MiB en el peor
caso y sobra para un bot personal.

Política de expulsión (documentada en `services/bot.py::_RateLimiter`):
al llegar un usuario nuevo con la tabla llena, primero se limpia lo
viejo; si sigue llena se expulsa al registro menos activo que se puede
soltar sin romper ningún límite — nunca uno bloqueado activamente ni
uno que ya agotó su cuota en la ventana; solo un usuario con cuota
restante y actividad más antigua. Si todos están bloqueados o en cuota,
el recién llegado espera sin crear registro (la memoria no crece).

El modo privado NO cambia: sigue desactivado por defecto por decisión
del proyecto (1.6.2, N-06).
"""
import core.config as config
from services.bot import (
    BOT_RATE_LIMIT_MAX_USERS,
    MateoBot,
    _RateLimiter,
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


# ------------------------------------------------- el tope de registros
def test_limiter_no_supera_el_tope_con_muchos_usuarios_distintos():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=30, window_seconds=600,
                           backoff_base_seconds=60,
                           backoff_max_seconds=600, max_users=5,
                           now=reloj.now)
    for i in range(20):
        assert limiter.check(('telegram', str(i))) is None
        assert len(limiter._registros) <= 5
    assert len(limiter._registros) == 5
    # LRU: quedan los 5 más recientes; los 15 primeros se expulsaron.
    assert set(limiter._registros) == {('telegram', str(i))
                                       for i in range(15, 20)}


def test_limiter_los_registros_viejos_liberan_sitio_sin_expulsar():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=30, window_seconds=60,
                           backoff_base_seconds=60,
                           backoff_max_seconds=600, max_users=2,
                           now=reloj.now)
    assert limiter.check('a') is None
    assert limiter.check('b') is None
    reloj.ahora += 61  # la ventana pasó: a y b ya son basura
    assert limiter.check('c') is None
    assert 'a' not in limiter._registros
    assert 'b' not in limiter._registros
    assert 'c' in limiter._registros
    assert len(limiter._registros) == 1


def test_limiter_la_expulsion_no_toca_a_un_usuario_bloqueado():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=3, window_seconds=600,
                           backoff_base_seconds=10,
                           backoff_max_seconds=100, max_users=3,
                           now=reloj.now)
    # 'a' agota su cuota y queda bloqueado hasta t=1010.
    assert limiter.check('a') is None
    assert limiter.check('a') is None
    assert limiter.check('a') is None
    assert limiter.check('a') == 10
    reloj.ahora += 1
    assert limiter.check('b') is None
    reloj.ahora += 1
    assert limiter.check('c') is None
    # Llegan usuarios nuevos hasta llenar y vaciar la tabla dos veces:
    # los expulsables son b, c, d... nunca 'a', que sigue bloqueado.
    for nuevo in ('d', 'e', 'f'):
        reloj.ahora += 1
        assert limiter.check(nuevo) is None
    assert 'a' in limiter._registros
    assert limiter._registros['a']['blocked_until'] == 1010.0
    # 'a' insiste antes de que caduque el bloqueo: la espera se duplica
    # (10 -> 20), prueba de que su registro y su castigo sobrevivieron.
    reloj.ahora += 1
    assert limiter.check('a') == 20


def test_limiter_la_expulsion_no_toca_a_un_usuario_que_agoto_su_cuota():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=2, window_seconds=600,
                           backoff_base_seconds=10,
                           backoff_max_seconds=100, max_users=3,
                           now=reloj.now)
    # 'a' agota su cuota (2 de 2) pero aún no está bloqueado: el bloqueo
    # solo se dispara cuando vuelve a pedir.
    assert limiter.check('a') is None
    assert limiter.check('a') is None
    reloj.ahora += 1
    assert limiter.check('b') is None
    reloj.ahora += 1
    assert limiter.check('c') is None
    # Cuatro usuarios nuevos: cada expulsión se lleva al más antiguo
    # con cuota restante (b, c, d, e...), nunca a 'a'.
    for nuevo in ('d', 'e', 'f', 'g'):
        reloj.ahora += 1
        assert limiter.check(nuevo) is None
    assert 'a' in limiter._registros
    assert len(limiter._registros['a']['times']) == 2
    # 'a' vuelve a pedir: su límite sigue intacto (bloqueo, no pase).
    assert limiter.check('a') == 10


def test_limiter_un_usuario_activo_reciente_conserva_su_limite():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=3, window_seconds=600,
                           backoff_base_seconds=10,
                           backoff_max_seconds=100, max_users=3,
                           now=reloj.now)
    assert limiter.check('a') is None          # t=1000, el más antiguo
    reloj.ahora += 1
    assert limiter.check('c') is None          # t=1001
    reloj.ahora += 1
    assert limiter.check('b') is None          # t=1002, el más reciente
    assert limiter.check('b') is None          # 'b' lleva 2 de 3
    reloj.ahora += 1
    assert limiter.check('d') is None          # expulsa a 'a'
    reloj.ahora += 1
    assert limiter.check('e') is None          # expulsa a 'c'
    assert 'a' not in limiter._registros
    assert 'c' not in limiter._registros
    assert 'b' in limiter._registros
    # El contador de 'b' no se reseteó: su tercera petición pasa y la
    # cuarta ya choca con el tope.
    reloj.ahora += 1
    assert limiter.check('b') is None
    assert limiter.check('b') == 10


def test_limiter_tabla_llena_de_bloqueados_no_crece_ni_rompe_bloqueos():
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=1, window_seconds=600,
                           backoff_base_seconds=10,
                           backoff_max_seconds=100, max_users=2,
                           now=reloj.now)
    assert limiter.check('a') is None
    assert limiter.check('a') == 10
    assert limiter.check('b') is None
    assert limiter.check('b') == 10
    # Tabla llena y todos bloqueados: el recién llegado espera SIN crear
    # registro (la memoria no crece) y los bloqueos quedan intactos.
    assert limiter.check('c') == 10
    assert 'c' not in limiter._registros
    assert len(limiter._registros) == 2
    assert limiter.check('d') == 10
    assert len(limiter._registros) == 2
    # 'a' insiste: su espera se duplica, su registro sobrevivió.
    assert limiter.check('a') == 20


def test_limiter_max_users_cero_vuelve_al_defecto_500():
    # [1.6.10, H-02] ESTE TEST CAMBIÓ DE SENTIDO: antes `max_users=0`
    # era "sin tope" (heredaba el comportamiento anterior a 1.6.9) y
    # 100 registros cabían sin más. Ahora el tope no se puede
    # desactivar: un 0 vuelve al valor seguro por defecto, 500. Con
    # 600 usuarios distintos la tabla se queda en 500 (expulsión LRU
    # de los menos activos) y la memoria no crece sin freno.
    reloj = _Reloj()
    limiter = _RateLimiter(max_per_window=30, window_seconds=600,
                           backoff_base_seconds=60,
                           backoff_max_seconds=600, max_users=0,
                           now=reloj.now)
    assert limiter.max_users == 500
    for i in range(600):
        assert limiter.check(('telegram', str(i))) is None
    assert len(limiter._registros) == 500


def test_limiter_desactivado_con_max_cero_no_guarda_nada():
    # Con el límite por usuario desactivado (max_per_window=0) el
    # comportamiento no cambia: check() pasa siempre sin guardar.
    limiter = _RateLimiter(max_per_window=0, max_users=5,
                           now=_Reloj().now)
    for i in range(100):
        assert limiter.check(('telegram', str(i))) is None
    assert len(limiter._registros) == 0


# ------------------------------------------- configurable, como los demás
def test_bot_tope_de_usuarios_por_defecto_es_500():
    mateo = _bot(env={})
    assert mateo.rate_limiter is not None
    assert mateo.rate_limiter.max_users == BOT_RATE_LIMIT_MAX_USERS == 500


def test_bot_tope_de_usuarios_por_constructor():
    mateo = _bot(env={}, rate_limit_max_users=7)
    assert mateo.rate_limiter.max_users == 7


def test_bot_tope_de_usuarios_por_variable_de_entorno(monkeypatch):
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '7')
    assert _bot().rate_limiter.max_users == 7


def test_bot_tope_de_usuarios_por_settings():
    settings = dict(SETTINGS)
    settings['bot_rate_limit_max_users'] = 7
    mateo = MateoBot(engine=FakeEngine(), settings=settings, env={})
    assert mateo.rate_limiter.max_users == 7


def test_bot_tope_de_usuarios_precedencia_constructor_antes_que_env(
        monkeypatch):
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '9')
    settings = dict(SETTINGS)
    settings['bot_rate_limit_max_users'] = 8
    mateo = MateoBot(engine=FakeEngine(), settings=settings,
                     rate_limit_max_users=7)
    assert mateo.rate_limiter.max_users == 7


def test_bot_tope_de_usuarios_invalido_vuelve_al_defecto(monkeypatch):
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', 'no-un-numero')
    assert _bot().rate_limiter.max_users == 500
    # [1.6.10, H-02] Un valor inválido (negativo) ya no es "sin tope":
    # el tope no se puede desactivar y vuelve al defecto seguro, 500.
    monkeypatch.setenv('BOT_RATE_LIMIT_MAX_USERS', '-5')
    assert _bot().rate_limiter.max_users == 500


def test_bot_con_limite_desactivado_no_tiene_limitador():
    mateo = _bot(env={}, rate_limit_max=0)
    assert mateo.rate_limiter is None


def test_config_conserva_el_tope_de_usuarios_en_settings_json():
    # Sin esta clave en DEFAULT, `_sanitize` la borraría de settings.json
    # (la misma trampa que en 1.6.8 tenían las otras cuatro claves).
    assert config._sanitize(
        {'bot_rate_limit_max_users': 7})['bot_rate_limit_max_users'] == 7
    assert config._sanitize({})['bot_rate_limit_max_users'] == 500
    assert config._sanitize(
        {'bot_rate_limit_max_users': 999999}
    )['bot_rate_limit_max_users'] == 10000
    assert config._sanitize(
        {'bot_rate_limit_max_users': 'caliente'}
    )['bot_rate_limit_max_users'] == 500


def test_modo_privado_sigue_desactivado_por_defecto():
    # Decisión documentada del proyecto (1.6.2, N-06): el hallazgo P1 no
    # la toca; el tope de registros protege al bot público sin cambiar
    # quién puede usarlo.
    assert _bot(env={}).private is False
