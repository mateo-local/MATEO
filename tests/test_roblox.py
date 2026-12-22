"""Pruebas de la conexión con Roblox Studio.

Dos orillas otra vez: el plugin de Luau habla con la API compatible con OpenAI
que publica MATEO, y el perfil «Roblox» añade las reglas de Luau al prompt. Si
una de las dos se desalinea, el plugin deja de responder o responde con Lua 5.1
sin que nada avise.
"""
import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = (ROOT / 'plugin' / 'MATEO.plugin.lua').read_text(encoding='utf-8')
CONFIG = (ROOT / 'core' / 'config.py').read_text(encoding='utf-8')
CONTEXT = (ROOT / 'core' / 'context.py').read_text(encoding='utf-8')
NODE = Path('C:/Users/USER/.workbuddy-ai/binaries/node/versions/22.22.2-6/node.exe')


# ------------------------------------------------------------------- el plugin

def test_el_plugin_habla_con_la_api_compatible_con_openai():
    assert 'HttpService:RequestAsync' in PLUGIN
    assert '/v1/chat/completions' in PLUGIN
    assert '127.0.0.1' in PLUGIN, 'la petición tiene que quedarse en este equipo'


def test_el_puerto_del_plugin_coincide_con_el_del_backend():
    """Si el valor por defecto se separa del de `config.py`, el plugin arranca
    apuntando a un puerto donde no escucha nadie."""
    del_plugin = re.search(r'ajuste\("mateo_puerto",\s*(\d+)\)', PLUGIN)
    del_backend = re.search(r"'api_port':\s*(\d+)", CONFIG)
    assert del_plugin and del_backend
    assert del_plugin.group(1) == del_backend.group(1)


def test_el_plugin_comprueba_las_tres_causas_de_fallo():
    """El mensaje de error tiene que decir qué mirar, no solo que falló."""
    assert 'HttpEnabled' in PLUGIN, 'falta el aviso de HTTP desactivado'
    assert 'StatusCode == 401' in PLUGIN, 'falta el caso de token incorrecto'
    assert 'Publicar la API' in PLUGIN, 'el error no dice qué activar'


def test_el_plugin_inserta_codigo_con_deshacer():
    assert 'ChangeHistoryService' in PLUGIN
    assert 'TryBeginRecording' in PLUGIN
    # La llamada va protegida: en versiones antiguas de Studio no existe.
    assert 'pcall(function()\n\t\treturn ChangeHistoryService:TryBeginRecording' in PLUGIN


def test_el_plugin_lee_el_script_seleccionado():
    assert 'Selection:Get()' in PLUGIN
    assert 'LuaSourceContainer' in PLUGIN
    assert '.Source' in PLUGIN


def test_el_plugin_guarda_puerto_y_token():
    """Sin persistencia habría que reescribirlos en cada arranque de Studio."""
    assert 'plugin:GetSetting' in PLUGIN
    assert 'plugin:SetSetting' in PLUGIN


def test_el_plugin_no_usa_lua_obsoleto_en_su_propio_guion():
    """El guion que se envía al modelo tiene que pedir `task.wait` y advertir
    de que `wait` está obsoleto. Si solo dijera «escribe Luau», el modelo
    seguiría escribiendo Lua 5.1, que es lo que trae de fábrica."""
    assert 'task.wait' in PLUGIN
    assert 'en lugar de wait' in PLUGIN, 'el guion no advierte de que wait está obsoleto'


# ------------------------------------------------------------------- el perfil

def test_el_perfil_roblox_existe():
    assert "'Roblox':" in CONFIG, 'falta el perfil en PROFILES'


def test_el_perfil_anade_las_reglas_de_luau_al_prompt():
    from core.context import build

    mensajes = build({'profile': 'Roblox'}, [], [], 'haz que gire')
    sistema = mensajes[0]['content']

    assert 'Luau' in sistema
    assert 'task.wait' in sistema
    assert 'ServerScriptService' in sistema
    assert 'RemoteEvent' in sistema
    assert 'game:GetService' in sistema


def test_las_reglas_de_luau_no_se_cuelan_en_otros_perfiles():
    """Un usuario que programa en Python no tiene por qué recibir reglas de
    Roblox en cada respuesta."""
    from core.context import ROBLOX_PROMPT, build

    mensajes = build({'profile': 'Programador'}, [], [], 'hola')
    assert ROBLOX_PROMPT not in mensajes[0]['content']


# --------------------------------------------------------------- instalación

def test_el_instalador_copia_a_la_carpeta_de_plugins():
    instalador = (ROOT / 'plugin' / 'instalar_plugin_roblox.bat').read_text(encoding='utf-8')
    assert 'LOCALAPPDATA' in instalador
    assert 'Roblox\\Plugins' in instalador
    assert 'MATEO.plugin.lua' in instalador


def test_la_documentacion_explica_los_requisitos():
    doc = (ROOT / 'ROBLOX.md').read_text(encoding='utf-8')
    for pieza in ('Allow HTTP Requests', 'Publicar la API', '127.0.0.1',
                  '%LOCALAPPDATA%\\Roblox\\Plugins'):
        assert pieza in doc, f'la documentación no menciona {pieza}'


@pytest.mark.skipif(not NODE.exists(), reason='hace falta Node para validar la sintaxis')
def test_el_plugin_tiene_sintaxis_valida():
    """Luau no está instalado, pero el plugin se escribió sin anotaciones de
    tipo ni `continue` para que un parser de Lua 5.1 pueda revisarlo."""
    react = ROOT / 'ui' / 'react'
    if not (react / 'node_modules' / 'luaparse').exists():
        pytest.skip('falta luaparse')

    resultado = subprocess.run(
        [str(NODE), 'tools/validar_lua.mjs', str(ROOT / 'plugin' / 'MATEO.plugin.lua')],
        cwd=react, capture_output=True, text=True, timeout=60,
    )
    assert resultado.returncode == 0, resultado.stderr or resultado.stdout
