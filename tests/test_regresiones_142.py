"""Regresiones de la auditoría de 1.4.2.

Cada prueba de este archivo falla con el código anterior y pasa con el
arreglo. Están escritas así a propósito: una prueba que no distingue el
código roto del sano no protege de nada.

Los fallos que cubren, por orden:

1. El streaming no se emitía con las herramientas activadas (que es el valor
   por defecto), así que la respuesta aparecía de golpe.
2. Al pedir una herramienta, el preámbulo ya emitido se quedaba en pantalla.
3. `shutdown()` no paraba el motor si la API estaba publicada: el proceso
   quedaba huérfano ocupando VRAM.
4. Cambiar el puerto de la API con la API activa no reiniciaba nada.
5. La allowlist de terminal permitía mutar el repositorio y escribir archivos
   fuera del proyecto (`git branch -D`, `git remote add`, `--output=`).
6. El contexto de Ajustes no llegaba a `--ctx-size`.
7. El arranque probaba primero la configuración conservadora y se quedaba en
   ella para siempre (20 capas, 2048 de contexto).
8. Se prefería el runtime CUDA 12.4 aunque hubiera uno más moderno, que es
   justo lo que no funciona en una GPU Blackwell.
9. Las memorias no tenían cuota y podían comerse el contexto entero.
"""
import threading

import pytest

from core import engine as engine_module
from core.engine import LocalEngine
from core import context as context_module
from core.security import parse_command
from services.downloader import _cuda_rank


# ------------------------------------------------------------------ utilidades
class _StubManager:
    def runtime_path(self):
        return 'C:/runtime/llama-server.exe'

    def list(self):
        return [{'name': 'modelo', 'path': 'C:/models/modelo.gguf'}]


class _StubToolbox:
    def __init__(self):
        self.executed = []

    def execute(self, name, arguments):
        self.executed.append(name)
        return 'resultado de la herramienta'


def _engine(monkeypatch=None, tmp_path=None):
    """Instancia sin `__init__`: no lanza PowerShell ni toca el disco."""
    engine = LocalEngine.__new__(LocalEngine)
    engine.manager = _StubManager()
    engine.port = 8123
    engine.api_enabled = False
    engine.api_port = 8080
    engine.api_key = ''
    engine.json_mode = 'auto'
    engine.process = None
    engine.active = None
    engine.lock = threading.RLock()
    engine.last_error = ''
    engine.profile_used = None
    engine.attempt_used = ''
    engine.requested_ctx = None
    engine._stderr = __import__('collections').deque(maxlen=10)
    if monkeypatch is not None and tmp_path is not None:
        monkeypatch.setattr(engine_module, 'PROFILE_MEMORY', tmp_path / 'engine_profile.json')
    return engine


TOOLS = [{'type': 'function', 'function': {'name': 'buscar', 'parameters': {}}}]


# ------------------------------------------------------- 1 y 2: streaming
def test_streaming_se_emite_aunque_haya_herramientas():
    """Con herramientas activadas y el modelo respondiendo sin usarlas, el
    texto tiene que llegar token a token. Antes llegaba entero al final."""
    engine = _engine()
    engine.start = lambda model: None
    engine.active = 'modelo'
    emitido = []

    def ronda(model, messages, options, stop, on_chunk, tools=None):
        on_chunk('Ho')
        on_chunk('la')
        return 'Hola mundo', []

    engine._stream_round = ronda
    salida = engine.chat('modelo', [{'role': 'user', 'content': 'hola'}], {},
                         threading.Event(), emitido.append,
                         tools=TOOLS, toolbox=_StubToolbox())

    assert emitido == ['Ho', 'la'], 'el texto no se emitió en streaming'
    assert salida == 'Hola mundo'


def test_se_avisa_para_borrar_el_preambulo_cuando_el_modelo_pide_herramienta():
    """Si la ronda acaba en tool_calls, lo emitido era un preámbulo."""
    engine = _engine()
    engine.start = lambda model: None
    engine.active = 'modelo'
    rondas = iter([
        ('Voy a buscar en tus documentos…', [{'id': '1', 'name': 'buscar', 'arguments': '{}'}]),
        ('Ya está: son tres facturas.', []),
    ])
    engine._stream_round = lambda *a, **k: next(rondas)
    resets = []
    toolbox = _StubToolbox()

    salida = engine.chat('modelo', [{'role': 'user', 'content': 'hola'}], {},
                         threading.Event(), lambda _: None,
                         tools=TOOLS, toolbox=toolbox,
                         on_reset=lambda: resets.append(True))

    assert resets == [True], 'no se pidió borrar el preámbulo'
    assert salida == 'Ya está: son tres facturas.'
    assert toolbox.executed == ['buscar']


def test_sin_herramientas_no_se_pide_reset():
    engine = _engine()
    engine.start = lambda model: None
    engine.active = 'modelo'
    engine._stream_round = lambda *a, **k: ('Respuesta directa', [])
    resets = []

    salida = engine.chat('modelo', [{'role': 'user', 'content': 'hola'}], {},
                         threading.Event(), lambda _: None, on_reset=lambda: resets.append(True))

    assert resets == []
    assert salida == 'Respuesta directa'


# ------------------------------------------------------- 3: cierre del motor
class _FakeProc:
    def __init__(self):
        self.terminated = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


def test_shutdown_para_el_motor_aunque_la_api_este_publicada():
    engine = _engine()
    process = _FakeProc()
    engine.process = process
    engine.active = 'modelo'
    engine.api_enabled = True

    engine.shutdown()

    assert process.terminated, 'el proceso hijo se quedaba huérfano al cerrar'


def test_shutdown_sin_api_tambien_para():
    engine = _engine()
    process = _FakeProc()
    engine.process = process
    engine.active = 'modelo'
    engine.api_enabled = False

    engine.shutdown()

    assert process.terminated


# ------------------------------------------------- 4: puerto de la API
def test_cambiar_el_puerto_de_la_api_obliga_a_reiniciar():
    engine = _engine()
    engine.api_enabled = True
    engine.api_port = 8080
    engine.api_key = 'clave'

    assert engine.set_api(True, 9090, 'clave') is True
    assert engine.api_port == 9090


def test_mismo_puerto_y_misma_clave_no_reinician_nada():
    engine = _engine()
    engine.api_enabled = True
    engine.api_port = 8080
    engine.api_key = 'clave'

    assert engine.set_api(True, 8080, 'clave') is False


# ------------------------------------------------------ 5: allowlist
@pytest.mark.parametrize('orden', [
    'git branch -D main',
    'git branch -m otra',
    'git remote add origen https://ejemplo.com/x.git',
    'git remote remove origen',
    'git log --output=C:/Windows/Temp/pwn.txt',
    'git diff --output=fuera.txt',
    'git show HEAD --output=../x.txt',
    'git log -Ocalc.exe',
])
def test_los_comandos_que_escriben_o_ejecutan_se_bloquean(orden):
    assert parse_command(orden) is None, f'seguía permitiendo: {orden}'


@pytest.mark.parametrize('orden', [
    'git status',
    'git diff',
    'git log -n 5',
    'git branch',
    'git branch --list',
    'git remote -v',
    'git show HEAD~1',
    'pip list',
])
def test_las_consultas_de_verdad_siguen_permitidas(orden):
    assert parse_command(orden) is not None, f'se bloqueó una consulta legítima: {orden}'


# ------------------------------------------------------ 6: ventana de contexto
def test_el_contexto_de_ajustes_llega_al_motor(monkeypatch, tmp_path):
    engine = _engine(monkeypatch, tmp_path)
    engine.hardware = {'profile': {'name': 'Prueba', 'ctx': 4096,
                                   'gpu_layers': 999, 'threads': 4}}
    engine.requested_ctx = 16384
    engine._free_port = lambda: 1234
    lanzados = []

    def arranque(args, model):
        lanzados.append(args)
        return True

    engine._try_start = arranque
    engine.stop = lambda force=False: None
    engine.start('modelo')

    args = lanzados[0]
    assert args[args.index('--ctx-size') + 1] == '16384', \
        'el motor seguía usando el contexto del perfil y no el de Ajustes'


def test_set_context_limit_normaliza_y_detecta_cambios():
    engine = _engine()
    assert engine.set_context_limit(4096) is True
    assert engine.set_context_limit(4096) is False
    engine.set_context_limit(10)
    assert engine.requested_ctx == 512


# ------------------------------------------------- 7: orden de arranque
def test_el_primer_intento_es_el_de_maximo_rendimiento():
    engine = _engine()
    plan = engine._attempt_plan({'gpu_layers': 999, 'threads': 4}, 8192)
    assert plan[0][0] == 'completa', 'seguía empezando por la configuración conservadora'
    assert plan[0][1]['ctx_override'] == 8192


def test_en_un_equipo_sin_gpu_no_se_fuerzan_capas():
    engine = _engine()
    plan = engine._attempt_plan({'gpu_layers': 0, 'threads': 4}, 4096)
    assert all(options.get('gpu_override') in (None, 0) for _, options in plan)


def test_se_recuerda_el_intento_que_funciono(monkeypatch, tmp_path):
    engine = _engine(monkeypatch, tmp_path)
    engine.hardware = {'profile': {'name': 'Prueba', 'ctx': 4096,
                                   'gpu_layers': 999, 'threads': 4}}
    engine._free_port = lambda: 1234
    intentos = []
    fallar_el_primero = {'activo': True}

    def arranque(args, model):
        intentos.append(args)
        # El primer intento de la primera tanda falla; el segundo arranca.
        if fallar_el_primero['activo'] and len(intentos) == 1:
            return False
        return True

    engine._try_start = arranque
    engine.stop = lambda force=False: None
    engine.start('modelo')
    assert engine.attempt_used == 'sin flash-attn'
    assert engine._load_choice('modelo') == 'sin flash-attn'

    # Segundo arranque: ya sabemos qué funciona, así que va directo.
    intentos.clear()
    fallar_el_primero['activo'] = False
    engine.active = None
    engine.start('modelo')
    assert len(intentos) == 1, 'el arranque recordado no se probó primero'


def test_al_reintentar_se_mata_el_proceso_fallido():
    """Con la API publicada, `stop()` sin force no hacía nada y el proceso
    muerto se quedaba ocupando el puerto."""
    engine = _engine()
    engine.hardware = {'profile': {'name': 'Prueba', 'ctx': 4096,
                                   'gpu_layers': 999, 'threads': 4}}
    engine.api_enabled = True
    engine.api_port = 8080
    engine._free_port = lambda: 1234
    engine._wait_port_released = lambda timeout=6: True
    paradas = []

    engine._try_start = lambda args, model: False
    engine.stop = lambda force=False: paradas.append(force)

    with pytest.raises(Exception):
        engine.start('modelo')

    assert paradas and all(paradas), 'algún reintento no paró el proceso anterior'


# ------------------------------------------------------------- 8: CUDA
def test_se_prefiere_el_cuda_mas_moderno_compatible():
    moderno = {'name': 'llama-b1-bin-win-cuda-13.4-x64.zip'}
    viejo = {'name': 'llama-b1-bin-win-cuda-12.4-x64.zip'}
    # GPU Ada (8.9): los dos valen y debe ganar el moderno.
    assert _cuda_rank(moderno, 8.9) < _cuda_rank(viejo, 8.9)


def test_en_blackwell_se_descarta_cuda_12_4():
    moderno = {'name': 'llama-b1-bin-win-cuda-13.4-x64.zip'}
    viejo = {'name': 'llama-b1-bin-win-cuda-12.4-x64.zip'}
    # RTX 50 (sm_120) necesita 12.8 o superior: 12.4 queda detrás.
    assert _cuda_rank(viejo, 12.0) > _cuda_rank(moderno, 12.0)


def test_en_pascal_no_se_elige_cuda_13():
    moderno = {'name': 'llama-b1-bin-win-cuda-13.4-x64.zip'}
    viejo = {'name': 'llama-b1-bin-win-cuda-12.4-x64.zip'}
    # GTX 10xx (sm_61): CUDA 13 ya no la soporta.
    assert _cuda_rank(viejo, 6.1) < _cuda_rank(moderno, 6.1)


# ------------------------------------------------------- 9: memorias
def test_las_memorias_no_se_comen_el_contexto():
    memorias = [{'content': 'dato ' * 500} for _ in range(30)]  # ~9.000 tokens
    mensajes = context_module.build({'profile': 'General', 'num_ctx': 2048},
                                    [], memorias, 'hola')
    system = mensajes[0]['content']
    # La cuota es el 15 % de un presupuesto de ~600 tokens: sobra margen.
    assert len(system) < 6000, f'el system prompt creció a {len(system)} caracteres'
    assert 'Memoria autorizada' in system

# ------------------------------------------ 10: el layout no puede desbordar
def test_el_layout_limita_la_altura_de_sus_filas():
    """Medido en el navegador: `.app` declaraba `height: 100dvh` pero ninguna
    fila, así que la fila implícita crecía con el contenido. El contenedor
    medía 760 px y sus hijos 876: los últimos 116 px quedaban fuera de la
    ventana y `overflow: hidden` los recortaba. El compositor se veía cortado
    por abajo y no había forma de llegar a él."""
    import re
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')
    bloque = re.search(r'\.app\s*\{(.*?)\}', css, re.S).group(1)
    assert 'grid-template-rows' in bloque, \
        'sin fila explícita, la implícita crece con el contenido y desborda'
    assert 'minmax(0, 1fr)' in bloque
    assert 'overflow: hidden' in bloque


def test_la_cadena_de_grids_propaga_la_altura():
    """Un grid anidado no hereda la altura: cada nivel tiene que decirla. Sin
    esto, el hilo crece con su contenido y empuja el compositor fuera."""
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')
    assert '.page-host > * { height: 100%; min-height: 0; }' in css
    assert '.chat { height: 100%; min-height: 0; }' in css


def test_el_hilo_puede_desplazarse():
    import re
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')
    hilo = re.search(r'\.thread\s*\{(.*?)\}', css, re.S).group(1)
    assert 'overflow-y: auto' in hilo
    chat = re.search(r'\.chat\s*\{(.*?)\}', css, re.S).group(1)
    assert 'minmax(0, 1fr)' in chat, 'la fila del hilo debe poder encogerse'


# ------------------------------- 11: salida para la superposición de NVIDIA
def test_la_interfaz_puede_desactivar_su_propia_gpu():
    """QtWebEngine crea un contexto Direct3D y el driver de NVIDIA trata a
    MATEO como un juego: superpone su HUD encima de la ventana, y en algunas
    máquinas la vista web pinta rectángulos negros y tarjetas cortadas a la
    mitad. Desde 1.6.20 la GPU está apagada por defecto; `MATEO_CON_GPU=1`
    la vuelve a encender y `MATEO_SIN_GPU=1` sigue apagándola por
    compatibilidad.

    Se comprueba sobre el texto porque importar `webstudio` exige PySide6, que
    no está instalado en el entorno de pruebas. El comportamiento real se
    comprueba en tests/test_1620_sin_consola_y_sin_gpu.py."""
    from pathlib import Path

    py = (Path(__file__).resolve().parents[1] / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    assert 'MATEO_CON_GPU' in py, 'desapareció la variable para volver a encender la GPU'
    assert 'MATEO_SIN_GPU' in py, 'desapareció la variable de compatibilidad'
    assert '_configure_webengine()' in py, 'la configuración no se está aplicando'
    assert '--disable-gpu' in py
    assert '--disable-gpu-compositing' in py


# ------------------------------------ 12: el primer arranque es una capa
def test_el_primer_arranque_es_una_capa_y_no_sustituye_la_app():
    """El onboarding se monta encima del shell, no en lugar de él. Si se
    ocultara la aplicación para mostrarlo, un fallo en el onboarding dejaría
    una ventana en blanco sin nada debajo."""
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[1]
    css = (raiz / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')
    jsx = (raiz / 'ui' / 'react' / 'src' / 'pages' / 'Onboarding.jsx').read_text(encoding='utf-8')

    assert '.onb-wrap' in css
    assert 'position: fixed' in css.split('.onb-wrap')[1][:200]
    assert 'onb-wrap' in jsx
    # Nunca se oculta la raíz de React para pintar el onboarding.
    assert '#root' not in css or 'display: none' not in css.split('#root')[1][:80]


# ------------------------------------ 13: foco visible
def test_el_foco_del_teclado_tiene_indicador():
    """Al rehacer un tema es fácil poner `outline: 0` en todo y llevarse por
    delante la navegación con Tab. Medido en su momento: `outline: 3px none`."""
    import re
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')
    assert re.search(r':focus-visible\s*\{[^}]*outline:/s*2px solid', css), \
        'falta el anillo de foco para :focus-visible'


# ------------------------------------ 14: el estado no reenvía los mensajes
def test_el_estado_no_reenvia_los_mensajes_cuando_no_cambian():
    """Con 120 mensajes el payload ronda los 93 KB y se serializaba en cada
    evento. Los mensajes son el 99 % de ese peso y solo cambian al conversar."""
    from pathlib import Path

    py = (Path(__file__).resolve().parents[1] / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    assert '_mensajes_firma' in py, 'no hay firma para detectar mensajes sin cambios'
    assert "payload.pop('messages'" in py, 'los mensajes nunca se omiten'


# ------------------------------------ 15: el streaming no re-renderiza todo
def test_el_texto_del_streaming_vive_en_el_chat():
    """Cada token re-renderizaba la interfaz entera cuando el texto estaba en
    el estado global. Ahora lo guarda el componente del chat y solo se
    repinta la burbuja en curso."""
    from pathlib import Path

    chat = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'components' / 'Chat.jsx').read_text(encoding='utf-8')
    assert 'useState' in chat
    assert "on('token'" in chat

# ------------------------------------------ 10: el layout no puede desbordar
def test_el_layout_limita_la_altura_de_sus_filas():
    """Medido en el navegador: `.app` declaraba `height: 100dvh` pero ninguna
    fila, así que la fila implícita crecía con el contenido. El contenedor
    medía 760 px y sus hijos 876: los últimos 116 px quedaban fuera de la
    ventana y `overflow: hidden` los recortaba. El compositor se veía cortado
    por abajo y no había forma de llegar a él."""
    import re
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')
    bloque = re.search(r'\.app\s*\{(.*?)\}', css, re.S).group(1)
    assert 'grid-template-rows' in bloque, \
        'sin fila explícita, la implícita crece con el contenido y desborda'
    assert 'minmax(0, 1fr)' in bloque
    assert 'overflow: hidden' in bloque


def test_la_cadena_de_grids_propaga_la_altura():
    """Un grid anidado no hereda la altura: cada nivel tiene que decirla. Sin
    esto, el hilo crece con su contenido y empuja el compositor fuera."""
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')
    assert '.page-host > * { height: 100%; min-height: 0; }' in css
    assert '.chat { height: 100%; min-height: 0; }' in css


def test_el_hilo_puede_desplazarse():
    import re
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')
    hilo = re.search(r'\.thread\s*\{(.*?)\}', css, re.S).group(1)
    assert 'overflow-y: auto' in hilo
    chat = re.search(r'\.chat\s*\{(.*?)\}', css, re.S).group(1)
    assert 'minmax(0, 1fr)' in chat, 'la fila del hilo debe poder encogerse'


# ------------------------------- 11: salida para la superposición de NVIDIA
def test_la_interfaz_puede_desactivar_su_propia_gpu():
    """QtWebEngine crea un contexto Direct3D y el driver de NVIDIA trata a
    MATEO como un juego: superpone su HUD encima de la ventana, y en algunas
    máquinas la vista web pinta rectángulos negros y tarjetas cortadas a la
    mitad. Desde 1.6.20 la GPU está apagada por defecto; `MATEO_CON_GPU=1`
    la vuelve a encender y `MATEO_SIN_GPU=1` sigue apagándola por
    compatibilidad.

    Se comprueba sobre el texto porque importar `webstudio` exige PySide6, que
    no está instalado en el entorno de pruebas. El comportamiento real se
    comprueba en tests/test_1620_sin_consola_y_sin_gpu.py."""
    from pathlib import Path

    py = (Path(__file__).resolve().parents[1] / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    assert 'MATEO_CON_GPU' in py, 'desapareció la variable para volver a encender la GPU'
    assert 'MATEO_SIN_GPU' in py, 'desapareció la variable de compatibilidad'
    assert '_configure_webengine()' in py, 'la configuración no se está aplicando'
    assert '--disable-gpu' in py
    assert '--disable-gpu-compositing' in py


# ------------------------------------ 12: el primer arranque es una capa
def test_el_primer_arranque_es_una_capa_y_no_sustituye_la_app():
    """El onboarding se monta encima del shell, no en lugar de él. Si se
    ocultara la aplicación para mostrarlo, un fallo en el onboarding dejaría
    una ventana en blanco sin nada debajo."""
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[1]
    css = (raiz / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')
    jsx = (raiz / 'ui' / 'react' / 'src' / 'pages' / 'Onboarding.jsx').read_text(encoding='utf-8')

    assert '.onb-wrap' in css
    assert 'position: fixed' in css.split('.onb-wrap')[1][:200]
    assert 'onb-wrap' in jsx
    # Nunca se oculta la raíz de React para pintar el onboarding.
    assert '#root' not in css or 'display: none' not in css.split('#root')[1][:80]


# ------------------------------------ 13: foco visible
def test_el_foco_del_teclado_tiene_indicador():
    """Al rehacer un tema es fácil poner `outline: 0` en todo y llevarse por
    delante la navegación con Tab. Medido en su momento: `outline: 3px none`."""
    import re
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'styles' / 'app.css').read_text(encoding='utf-8')
    assert re.search(r':focus-visible\s*\{[^}]*outline:\s*2px solid', css), \
        'falta el anillo de foco para :focus-visible'


# ------------------------------------ 14: el estado no reenvía los mensajes
def test_el_estado_no_reenvia_los_mensajes_cuando_no_cambian():
    """Con 120 mensajes el payload ronda los 93 KB y se serializaba en cada
    evento. Los mensajes son el 99 % de ese peso y solo cambian al conversar."""
    from pathlib import Path

    py = (Path(__file__).resolve().parents[1] / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    assert '_mensajes_firma' in py, 'no hay firma para detectar mensajes sin cambios'
    assert "payload.pop('messages'" in py, 'los mensajes nunca se omiten'


# ------------------------------------ 15: el streaming no re-renderiza todo
def test_el_texto_del_streaming_vive_en_el_chat():
    """Cada token re-renderizaba la interfaz entera cuando el texto estaba en
    el estado global. Ahora lo guarda el componente del chat y solo se
    repinta la burbuja en curso."""
    from pathlib import Path

    chat = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'components' / 'Chat.jsx').read_text(encoding='utf-8')
    assert 'useState' in chat
    assert "on('token'" in chat


# ------------------------------- 16: el hilo no pinta todo el historial
def test_el_hilo_acota_los_mensajes_que_pinta():
    """Medido con 300 mensajes: el DOM llegaba a 10.937 nodos y el montaje
    subía de 191 a 308 ms, porque React creaba una burbuja por mensaje. Nadie
    lee 300 mensajes de golpe: se pintan los últimos y el resto se pide.

    Con el tope, la misma conversación deja 859 nodos y el montaje vuelve a
    185 ms, sin crecer con el historial."""
    from pathlib import Path

    chat = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'components' / 'Chat.jsx').read_text(encoding='utf-8')

    assert 'useState(40)' in chat, 'no hay tope de mensajes pintados'
    assert 'mensajes.slice(desde)' in chat, 'se siguen pintando todos'
    assert 'Mostrar 40 anteriores' in chat, 'faltan los anteriores'


# ------------------------------- 16: el hilo no pinta todo el historial
def test_el_hilo_acota_los_mensajes_que_pinta():
    """Medido con 300 mensajes: el DOM llegaba a 10.937 nodos y el montaje
    subía de 191 a 308 ms, porque React creaba una burbuja por mensaje. Nadie
    lee 300 mensajes de golpe: se pintan los últimos y el resto se pide.

    Con el tope, la misma conversación deja 859 nodos y el montaje vuelve a
    185 ms, sin crecer con el historial."""
    from pathlib import Path

    chat = (Path(__file__).resolve().parents[1] / 'ui' / 'react' / 'src' / 'components' / 'Chat.jsx').read_text(encoding='utf-8')

    assert 'useState(40)' in chat, 'no hay tope de mensajes pintados'
    assert 'mensajes.slice(desde)' in chat, 'se siguen pintando todos'
    assert 'Mostrar 40 anteriores' in chat, 'faltan los anteriores'
