"""Hallazgo 5 (1.6.9, BAJA) — `parse_combination` aceptaba sintaxis mal formada.

`core/hotkey.py::parse_combination` descartaba en silencio los segmentos
vacíos (`value.split('+')` con filtro `if p.strip()`) y los modificadores
repetidos (`continue`), así que "ctrl++alt+m" y "ctrl+ctrl+alt+m" se
normalizaban a ctrl+alt+m sin quejarse. Ahora la sintaxis se valida ANTES
de normalizar: separadores consecutivos o sobrantes (al inicio/final) y
modificadores repetidos (también por alias: "ctrl+control+alt+m") se
rechazan con `HotkeyError`.

Lo que ya era válido sigue siéndolo y ningún test existente aceptaba la
sintaxis laxa a propósito (los tests viejos solo usan espacios alrededor
de '+' y mayúsculas/minúsculas, que se siguen aceptando): por eso no se
toca ningún test existente.
"""
import pytest

from core.hotkey import HotkeyError, normalize_combination, parse_combination

# (modificadores, tecla) de 'ctrl+alt+m' para comparar sin repetir literales.
CTRL_ALT_M = parse_combination('ctrl+alt+m')


@pytest.mark.parametrize('malo', [
    'ctrl++alt+m',      # separador repetido en medio
    'ctrl+alt++m',      # separador repetido antes de la tecla
    '+ctrl+alt+m',      # separador sobrante al inicio
    'ctrl+alt+m+',      # separador sobrante al final
    'ctrl+ +alt+m',     # segmento vacío con espacio
    '++',               # solo separadores
    '+',                # un solo separador
    'ctrl+ctrl+alt+m',  # modificador repetido, mismo nombre
    'ctrl+control+alt+m',  # modificador repetido por alias
    'CTRL+Ctrl+alt+m',  # modificador repetido con mayúsculas
    'alt+alt+shift+m',  # otro modificador repetido
    'shift+mayus+ctrl+m',  # 'shift' y 'mayus' son el mismo modificador
    'win+windows+alt+m',   # 'win' y 'windows' son el mismo modificador
])
def test_parse_rechaza_sintaxis_mal_formada(malo):
    """H-05: separadores consecutivos/sobrantes y modificadores repetidos
    se rechazan con `HotkeyError` en vez de normalizarse en silencio."""
    with pytest.raises(HotkeyError):
        parse_combination(malo)


@pytest.mark.parametrize('malo', [
    'ctrl++alt+m',
    '+ctrl+alt+m',
    'ctrl+alt+m+',
])
def test_mensaje_del_separador_explica_el_problema(malo):
    with pytest.raises(HotkeyError, match='sobrante o repetido'):
        parse_combination(malo)


@pytest.mark.parametrize('malo', [
    'ctrl+ctrl+alt+m',
    'ctrl+control+alt+m',
])
def test_mensaje_del_modificador_repetido_explica_el_problema(malo):
    with pytest.raises(HotkeyError, match='repite el modificador'):
        parse_combination(malo)


@pytest.mark.parametrize('bueno', [
    'ctrl+alt+m',
    ' Ctrl + Alt + M ',   # espacios alrededor de '+' y de la cadena
    'CTRL+ALT+M',         # mayúsculas
    'ctrl +alt+ m',       # espacios irregulares
    'control+alt+m',      # alias de modificador
    'ctrl+alt+espacio',   # tecla especial
    'ctrl+alt+F12',       # tecla de función con mayúscula
])
def test_parse_sigue_aceptando_lo_valido(bueno):
    """H-05 (regresión): espacios, mayúsculas y alias siguen siendo válidos
    y normalizan a lo mismo que la forma canónica."""
    assert parse_combination(bueno) == parse_combination(
        {'ctrl+alt+m': 'ctrl+alt+m',
         ' Ctrl + Alt + M ': 'ctrl+alt+m',
         'CTRL+ALT+M': 'ctrl+alt+m',
         'ctrl +alt+ m': 'ctrl+alt+m',
         'control+alt+m': 'ctrl+alt+m',
         'ctrl+alt+espacio': 'ctrl+alt+espacio',
         'ctrl+alt+F12': 'ctrl+alt+f12'}[bueno])


def test_normalize_tambien_rechaza_la_sintaxis_mal_formada():
    """H-05: `normalize_combination` valida a través de `parse_combination`,
    así que la sintaxis laxa tampoco cuela por Ajustes ni por
    `settings.json`."""
    for malo in ('ctrl++alt+m', 'ctrl+ctrl+alt+m', '+ctrl+alt+m'):
        with pytest.raises(HotkeyError):
            normalize_combination(malo)
    assert normalize_combination(' Ctrl + Alt + M ') == 'ctrl+alt+m'


def test_tecla_repetida_seguia_rechazada():
    """Regresión: una tecla repetida ('ctrl+alt+m+m') ya se rechazaba antes
    con 'más de una tecla' y se sigue rechazando."""
    with pytest.raises(HotkeyError, match='más de una tecla'):
        parse_combination('ctrl+alt+m+m')
