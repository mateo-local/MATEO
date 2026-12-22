"""Pruebas estructurales de la interfaz.

La interfaz es React sobre el puente QWebChannel. Un nombre mal escrito en
cualquiera de las dos orillas no rompe los tests ni el arranque: simplemente el
botón deja de hacer nada, y eso es muy difícil de detectar a mano. Estas pruebas
comparan las dos orillas.

Desde 2.0 la fuente no es `ui/web/app.js` —ese archivo ahora es el bundle
compilado— sino `ui/react/src`. Se comprueban las fuentes, no el resultado de la
compilación, porque un fallo en el bundle siempre viene de un fallo en el fuente.
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'ui' / 'react' / 'src'
HTML = (ROOT / 'ui' / 'web' / 'index.html').read_text(encoding='utf-8')
CSS = (SRC / 'styles' / 'app.css').read_text(encoding='utf-8')
PY = (ROOT / 'ui' / 'webstudio.py').read_text(encoding='utf-8')


def _fuentes():
    """Todo el código de la interfaz, concatenado, para los tests de texto."""
    return '\n'.join(
        p.read_text(encoding='utf-8')
        for p in sorted(SRC.rglob('*'))
        if p.suffix in ('.js', '.jsx')
    )


JS = _fuentes()
BRIDGE = (SRC / 'lib' / 'bridge.js').read_text(encoding='utf-8')


def _decorator_name(decorator):
    node = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(node, ast.Attribute):
        return node.attr
    return getattr(node, 'id', '')


def _backend_members():
    tree = ast.parse(PY)
    backend = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Backend')
    slots, signals = set(), set()
    for node in backend.body:
        if isinstance(node, ast.FunctionDef):
            if 'Slot' in {_decorator_name(d) for d in node.decorator_list}:
                slots.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and isinstance(node.value, ast.Call) \
                        and _decorator_name(node.value) == 'Signal':
                    signals.add(target.id)
    return slots, signals


# --------------------------------------------------------------- empaquetado

def test_el_html_carga_el_bundle_como_script_clasico():
    """QtWebEngine abre la interfaz por `file://`. En ese esquema un
    `<script type="module">` se bloquea por origen opaco y la ventana queda en
    blanco, sin ningún error visible. El build tiene que salir como IIFE y la
    etiqueta no puede llevar `type="module"`."""
    assert 'type="module"' not in HTML, 'el script no puede ser un módulo ES'
    assert re.search(r'<script defer src="\./app\.js">', HTML), 'falta el script clásico'
    assert 'href="./style.css"' in HTML
    bundle = (ROOT / 'ui' / 'web' / 'app.js').read_text(encoding='utf-8')
    assert bundle.lstrip().startswith('(function'), 'el bundle no es un IIFE'


def test_qwebchannel_se_carga_en_tiempo_de_ejecucion():
    """El script del canal solo existe en el esquema `qrc://`, así que se carga
    desde el puente y no desde el HTML. Si falta, entra el modo demostración en
    vez de quedarse en blanco."""
    assert 'qrc:///qtwebchannel/qwebchannel.js' in BRIDGE
    assert 'objects.backend' in BRIDGE
    assert 'modoDemo = true' in BRIDGE


# ------------------------------------------------------------------ contrato

def test_every_bridge_call_has_a_slot():
    slots, _ = _backend_members()
    called = set(re.findall(r'bridge\.([A-Za-z_]\w*)\s*\(', JS))
    assert called, 'La interfaz no llama a ningún método del backend'
    missing = sorted(called - slots)
    assert not missing, f'la interfaz llama a métodos que no existen en Backend: {missing}'


def test_el_adaptador_no_declara_metodos_inventados():
    """El objeto `bridge` declara los métodos uno a uno. Si alguien añade uno
    que Python no tiene, el botón no haría nada."""
    slots, _ = _backend_members()
    bloque = BRIDGE.split('export const bridge = {', 1)[1]
    declarados = set(re.findall(r'^  ([a-zA-Z]\w*):', bloque, re.M))
    assert len(declarados) >= 50, f'solo se declararon {len(declarados)} métodos'
    missing = sorted(declarados - slots)
    assert not missing, f'el adaptador declara métodos que no existen en Backend: {missing}'


def test_every_subscribed_signal_is_declared():
    _, signals = _backend_members()
    # [1.7.50] Las señales se conectan con el helper tolerante
    # `conectarSenal('nombre', ...)`; se aceptan ambas formas.
    subscribed = set(re.findall(r'backend\.([A-Za-z_]\w*)\.connect\(', BRIDGE))
    subscribed |= set(re.findall(r"conectarSenal\('([A-Za-z_]\w*)'", BRIDGE))
    assert subscribed, 'el puente no se suscribe a ninguna señal'
    missing = sorted(subscribed - signals)
    assert not missing, f'el puente se suscribe a señales que no existen: {missing}'


def test_cada_accion_del_backend_tiene_un_punto_de_entrada():
    """Las funciones que solo existen en Python no se pueden usar. Estas son
    las que tienen que estar alcanzables desde algún componente."""
    for nombre in ('send', 'stop', 'regenerate', 'addDocuments', 'reindexKnowledge',
                   'removeDocument', 'clearKnowledge', 'addMemory', 'deleteMemory',
                   'addTask', 'toggleTask', 'deleteTask', 'createBackup', 'openFolder',
                   'runTerminal', 'undoChanges', 'restartEngine', 'stopEngine',
                   'importRuntime', 'setSetting', 'refreshState', 'runHealthCheck',
                   'exportDiagnostics', 'installCatalog', 'deleteModel',
                   'browseHuggingFace', 'listRepoFiles', 'installRepoFile'):
        assert f'bridge.{nombre}(' in JS, f'nadie llama a bridge.{nombre}'


def test_backend_defines_a_slot_for_every_documented_action():
    slots, _ = _backend_members()
    for name in ('send', 'stop', 'regenerate', 'addDocuments', 'reindexKnowledge',
                 'removeDocument', 'clearKnowledge', 'addMemory', 'deleteMemory',
                 'addTask', 'toggleTask', 'deleteTask', 'createBackup', 'openFolder',
                 'runTerminal', 'undoChanges', 'restartEngine', 'stopEngine',
                 'importRuntime', 'setSetting', 'refreshState'):
        assert name in slots, f'falta el slot {name}'


# ------------------------------------------------------------------ seguridad

def test_no_se_inyecta_html_del_modelo():
    """React escapa el texto por su cuenta. La regla es que no haya ni un
    `dangerouslySetInnerHTML` ni un `innerHTML`: si aparece uno, una respuesta
    del modelo podría inyectar etiquetas."""
    assert 'dangerouslySetInnerHTML' not in JS
    assert 'innerHTML' not in JS


def test_el_markdown_devuelve_elementos_y_no_cadenas():
    markdown = (SRC / 'lib' / 'markdown.jsx').read_text(encoding='utf-8')
    assert 'export function Markdown' in markdown
    assert '<strong' in markdown and '<pre>' in markdown
    assert 'dangerouslySetInnerHTML' not in markdown


def test_los_enlaces_solo_admiten_esquemas_seguros():
    markdown = (SRC / 'lib' / 'markdown.jsx').read_text(encoding='utf-8')
    assert 'https?:|mailto:' in markdown, 'falta la lista blanca de esquemas'


# ------------------------------------------------------------------ pantallas

def test_first_run_onboarding_is_wired():
    """Un desconocido que abre MATEO sin modelo veía un chat vacío que no
    respondía. Ahora ve una bienvenida que explica qué falta y le ofrece
    instalarlo, con una salida para quien no quiera descargar nada."""
    onboarding = (SRC / 'pages' / 'Onboarding.jsx').read_text(encoding='utf-8')
    assert 'firstRun' in JS
    assert 'onb-card' in onboarding
    assert 'omitirOnboarding' in JS, 'no hay forma de saltar el primer arranque'
    assert '.onb-card' in CSS


def test_diagnostics_panel_is_wired():
    assert 'bridge.runHealthCheck(' in JS
    assert 'bridge.exportDiagnostics(' in JS
    assert "on('health'" in (SRC / 'lib' / 'store.js').read_text(encoding='utf-8')
    slots, signals = _backend_members()
    assert {'runHealthCheck', 'exportDiagnostics'} <= slots
    assert 'healthResult' in signals


def test_tool_activity_indicator_is_wired():
    """El aviso de «estoy usando una herramienta» es lo que sustituye al
    preámbulo que el modelo escribe y se descarta en las rondas intermedias."""
    store = (SRC / 'lib' / 'store.js').read_text(encoding='utf-8')
    assert "on('toolUsed'" in store
    assert 'toolActivity' in store


def test_editar_un_mensaje_esta_cableado():
    """Reescribir un mensaje obliga a descartar lo posterior: el modelo
    respondió a una pregunta que ya no existe."""
    chat = (SRC / 'components' / 'Chat.jsx').read_text(encoding='utf-8')
    assert 'bridge.editMessage(' in chat
    assert 'editando' in chat


# ---------------------------------------------------------------------- estilo

def test_el_estilo_define_las_piezas_del_sistema():
    # 1.7.0 quitó el fondo vivo (.ambient-orb): el diseño es plano.
    for selector in ('.glass', '.nav-pill', '.badge', '.switch',
                     '.composer', '.bubble-assistant', '.catalog-card', '.onb-card',
                     '.page-host', '.toast'):
        assert selector in CSS, f'falta el estilo {selector}'


def test_el_estilo_tiene_movimiento_y_accesibilidad():
    """Una interfaz sin transiciones se siente muerta, y sin anillo de foco
    navegar con el teclado es a ciegas."""
    assert '@keyframes' in CSS
    assert 'transition' in CSS
    assert ':focus-visible' in CSS
    assert 'prefers-reduced-motion' in CSS, 'hay que respetar la preferencia de movimiento reducido'


def test_sin_modo_blanco_un_solo_tema_oscuro_calido():
    """1.7.61: Mateo quitó el modo blanco. Un solo tema, oscuro cálido."""
    assert ":root[data-theme='light']" not in CSS
    oscuro = re.search(r':root\s*\{(.*?)\}', CSS, re.S).group(1)
    tokens_oscuro = set(re.findall(r'(--[\w-]+)\s*:', oscuro))
    for token in ('--bg', '--text', '--muted', '--accent', '--glass-1',
                  '--glass-2', '--glass-line', '--r-sm', '--r-md',
                  '--r-lg', '--t-fast', '--t-base', '--t-slow'):
        assert token in tokens_oscuro, f'falta el token {token}'


def test_el_tema_claro_no_hereda_sombras_de_fondo_oscuro():
    """El error clásico: un degradado escrito a mano para el tema oscuro que en
    claro se ve como una franja negra bajo el compositor. Desde 1.7.0 no hay
    velo ni degradados en ningún tema: el compositor es plano."""
    assert ":root[data-theme='light']" not in CSS  # 1.7.61 sin modo blanco
    # El velo del compositor ya no existe: fondo sólido del tema.
    assert 'linear-gradient' not in CSS, 'queda un degradado en el estilo'
    assert 'radial-gradient' not in CSS, 'queda un degradado radial en el estilo'
    assert 'background: var(--bg);' in CSS


# ------------------------------------------------------- catálogo del modo demo

def _luminancia(hex_color):
    """Luminancia relativa WCAG de un color #rrggbb."""
    hex_color = hex_color.lstrip('#')
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (0, 2, 4))
    canal = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = canal(r), canal(g), canal(b)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contraste(fg, bg):
    """Ratio de contraste WCAG entre dos colores #rrggbb."""
    claro, oscuro = max(_luminancia(fg), _luminancia(bg)), min(_luminancia(fg), _luminancia(bg))
    return (claro + 0.05) / (oscuro + 0.05)


def test_los_textos_secundarios_cumplen_contraste_aa():
    """1.7.1 (H-01 de la auditoría de la 1.7.0): en el tema claro --faint era
    #8e8e8e con 3.28:1 sobre blanco y 2.98:1 sobre #f4f4f4, por debajo del
    mínimo WCAG AA de 4.5:1 para texto normal. Los textos de color --text,
    --muted y --faint tienen que llegar a 4.5:1 en los dos temas y sobre las
    dos superficies donde aparecen (--bg y --glass-1, las tarjetas)."""
    def tokens(bloque):
        # 1.7.52: --glass-1 oscuro es rgba translúcido (cristal Nexo);
        # se compone sobre --bg para medir el contraste real resultante.
        resultado = dict(re.findall(r'(--[\w-]+):\s*(#[0-9a-fA-F]{6})', bloque))
        for nombre, r, g, b, a in re.findall(
                r'(--[\w-]+):\s*rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([\d.]+)\)',
                bloque):
            fondo = resultado.get('--bg', '#000000')
            fr, fg, fb = (int(fondo[i:i + 2], 16) for i in (1, 3, 5))
            alfa = float(a)
            mezcla = [round(int(c) * alfa + f * (1 - alfa))
                      for c, f in zip((r, g, b), (fr, fg, fb))]
            resultado[nombre] = '#%02x%02x%02x' % tuple(mezcla)
        return resultado
    oscuro = tokens(re.search(r':root\s*\{(.*?)\}', CSS, re.S).group(1))
    for nombre, tema in (('oscuro cálido', oscuro),):
        for superficie in ('--bg', '--glass-1'):
            for token in ('--text', '--muted', '--faint'):
                ratio = _contraste(tema[token], tema[superficie])
                assert ratio >= 4.5, (
                    f'{token} {tema[token]} sobre {superficie} {tema[superficie]} '
                    f'en tema {nombre}: {ratio:.2f}:1, mínimo 4.5:1')


def _catalogo_demo():
    """Entradas del `catalog` de `demoState.js` como dicts."""
    texto = (SRC / 'lib' / 'demoState.js').read_text(encoding='utf-8')
    bloque = re.search(r'catalog: \[(.*?)\n  \],', texto, re.S).group(1)
    patron = re.compile(
        r"id: '([^']+)', label: '([^']+)', family: '([^']+)', kind: '([^']+)',"
        r"\s*size_gb: ([\d.]+), min_ram_gb: (\d+), license: '([^']+)', repo: '([^']+)'")
    entradas = []
    for m in patron.finditer(bloque):
        entradas.append({
            'id': m.group(1), 'label': m.group(2), 'family': m.group(3),
            'kind': m.group(4), 'size_gb': float(m.group(5)),
            'min_ram_gb': int(m.group(6)), 'license': m.group(7), 'repo': m.group(8),
        })
    assert entradas, 'no se pudo leer el catálogo del modo demo'
    return texto, entradas


def test_el_catalogo_demo_espeja_el_catalogo_real():
    """Las capturas de `capturas/` y los `PREVIEW_*.png` se generan desde el
    modo demo. El demo tenía solo 6 modelos de 22 (2 sin filtro de 5, 4 en
    General de 8) y dos tamaños inventados (Sin filtro 7B 4.68 GB en vez de
    4.36, Sin filtro 14B 8.99 GB en vez de 8.37), así que las capturas mentían
    sobre el catálogo real. El demo es de ejemplo, pero sus números no pueden
    ser otros que los reales."""
    from services.downloader import MODELS_CATALOG
    _, entradas = _catalogo_demo()
    assert {e['id'] for e in entradas} == set(MODELS_CATALOG), (
        'el catálogo demo no cubre el catálogo real: '
        f"faltan {sorted(set(MODELS_CATALOG) - {e['id'] for e in entradas})}, "
        f"sobran {sorted({e['id'] for e in entradas} - set(MODELS_CATALOG))}")
    for entrada in entradas:
        real = MODELS_CATALOG[entrada['id']]
        for campo in ('label', 'family', 'kind', 'license', 'repo'):
            assert entrada[campo] == real[campo], (
                f"{entrada['id']}: {campo} demo {entrada[campo]!r} != real {real[campo]!r}")
        assert entrada['size_gb'] == real['size_gb'], (
            f"{entrada['id']}: size_gb demo {entrada['size_gb']} != real {real['size_gb']}")
        assert entrada['min_ram_gb'] == real['min_ram_gb'], (
            f"{entrada['id']}: min_ram_gb demo {entrada['min_ram_gb']} != real {real['min_ram_gb']}")
    sin_filtro = [e for e in entradas if e['kind'] == 'uncensored']
    # [1.7.2] Eran 5; se agregan 4 potentes (Mistral 24B, 32B, Qwen3 32B, R1 32B).
    # [1.7.3] Se agregan 3 coders sin filtro (Coder 32B, Coder 14B, Qwen3 Coder 30B MoE).
    # [1.7.18] Se agregan 5 sin filtro (Qwen3 4B, Coder 3B, Qwen3 14B, R1 14B, Qwen3 Thinking 30B MoE).
    assert len(sin_filtro) == 17, f'la pestaña Sin filtro debe tener 17 modelos, tiene {len(sin_filtro)}'
    general = [e for e in entradas if e['kind'] == 'general']
    assert len(general) == 8, f'la pestaña General debe tener 8 modelos, tiene {len(general)}'


def test_el_demo_no_inventa_version_ni_tamanos_instalados():
    """El pie del demo decía '2.0 · demo' cuando la versión real es la de
    `VERSION`, y los dos modelos instalados de ejemplo pesaban 5.4 y 5.2 GB
    cuando el catálogo real les da 5.07 GB a ambos."""
    from services.downloader import MODELS_CATALOG
    texto, _ = _catalogo_demo()
    version_real = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
    assert f"version: '{version_real} · demo'" in texto, (
        'la versión del demo debe ser la real seguida de "· demo"')
    detalles = re.findall(
        r"\{ name: '([^']+)', (?:file: '[^']+', )?size_gb: ([\d.]+),", texto)
    assert detalles, 'no se leyeron los modelDetails del demo'
    por_destino = {v['target'][:-5]: v for v in MODELS_CATALOG.values()}
    for nombre, tamano in detalles:
        assert nombre in por_destino, f'modelo instalado de ejemplo desconocido: {nombre}'
        assert float(tamano) == por_destino[nombre]['size_gb'], (
            f'{nombre}: size_gb demo {tamano} != real {por_destino[nombre]["size_gb"]}')


# ------------------------------------------------- [1.6.3 H11] integridad Piper

def test_el_puente_transmite_la_integridad_de_piper():
    """`_tts_state` pasa el dictado de `piper_status()` tal cual (con sus
    campos `integrity_engine` / `integrity_voices` / `integrity_note`) y el
    estado completo lo incluye como `tts`: si el puente filtrara campos, la
    tarjeta de Ajustes no podría mostrarlos por mucho que el backend los
    calculara."""
    assert "'tts': self._tts_state()" in PY, 'el estado no incluye la clave tts'
    assert 'estado = piper_status()' in PY, '_tts_state no pasa piper_status()'


def test_la_tarjeta_piper_muestra_la_integridad_por_componente():
    """[1.6.3 H11] La tarjeta de Piper en Ajustes tiene que mostrar el motor
    (`integrity_engine`) y la voz (`integrity_voices`) por separado, con sus
    tres estados distinguibles por texto y por color (verde / ámbar / gris),
    y sin presentar nada como verificado cuando el campo falta o Piper no
    está instalada."""
    settings = (SRC / 'pages' / 'Settings.jsx').read_text(encoding='utf-8')
    assert 'integrity_engine' in settings, 'Ajustes no lee integrity_engine'
    assert 'integrity_voices' in settings, 'Ajustes no lee integrity_voices'
    assert 'integrity_note' in settings, 'Ajustes no muestra integrity_note'
    for texto in ('Verificado', 'Parcial', 'Sin verificar'):
        assert texto in settings, f'falta el estado {texto!r} en Ajustes'
    # Cada estado tiene su propio color: verde verificado, ámbar parcial,
    # gris sin verificar. Sin esto los tres se verían como texto gris.
    assert 'badge-ok' in settings and 'badge-warn' in settings, (
        'los estados de integridad no se distinguen por color')
    # Un campo ausente (estado de reserva de `_tts_state`) o Piper sin
    # instalar cae a 'unverified', nunca a verificado.
    assert ": 'unverified'" in settings, (
        'falta el repliegue a unverified cuando el campo no llega o no hay Piper')
