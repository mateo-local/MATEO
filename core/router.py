from __future__ import annotations
import re

# Detección de intención de programación por límites de palabra. Antes se
# usaba `word in low` (subcadena), así que "programación" disparaba el modo
# coder por contener "programa", "java" coincidía dentro de "javascript" y
# "api" aparecía dentro de cualquier palabra que la contuviera. Con \b solo
# se activa cuando el término aparece como palabra real.
#
# "programa" se quitó a propósito: en español es ambiguo (programa de radio,
# programa de mano, programa electoral) y generaba falsos positivos. Se
# conserva "programación", que sí es inequívoca.
CODING_RE = re.compile(
    r'\b(c[oó]digo|programaci[oó]n|programar|python|javascript|typescript|java|kotlin|'
    r'swift|ruby|php|golang|rust|c\+\+|c#|html|css|sql|git|funci[oó]n|m[eé]todo|clase|'
    r'objeto|api|endpoint|backend|frontend|servidor|error|bug|excepci[oó]n|stack ?trace|'
    r'refactor(izar)?|prueba|test|compilar|compilador|depurar|debug|algoritmo|regex|'
    r'expresi[oó]n regular|docker|kubernetes|yaml|json|xml|webpack|npm|pip|makefile|'
    r'shell|bash|powershell|script|consola|terminal|librer[íi]a|framework|django|flask|'
    r'react|vue|angular|node|express|laravel|crud|consulta sql|base de datos|'
    r'repositorio|commit|rama|merge|pull request|desplegar|deploy|orm|migraci[oó]n)\b',
    re.IGNORECASE,
)

REASONING_RE = re.compile(
    r'\b(razona|razonamiento|demuestra|demostraci[oó]n|l[oó]gica|matem[aá]tica|'
    r'calcula|optimiza|compara|eval[uú]a|analiza|estrategia|hip[oó]tesis|'
    r'probabilidad|algoritmo|arquitectura|decisi[oó]n|pros y contras)\b',
    re.IGNORECASE,
)

# Señales de que el usuario ha pegado código en vez de describirlo. Un bloque
# con ``` ya lo cubre, pero pegar una traza o una declaración suelta también
# significa "esto es un problema de programación".
CODE_SHAPE_RE = re.compile(
    r'(^\s*(def|class|function|import|from|const|let|var|public|private|package|'
    r'#include|using|namespace|async|await|SELECT|INSERT|UPDATE|DELETE)\b)'
    r'|(Traceback \(most recent call last\))'
    r'|(\bFile "[^"]+", line \d+)'
    r'|(^\s*at \S+ \()'
    # Flecha de función solo cuando va precedida de una asignación: así
    # "lento => necesito otra cosa" en prosa no se confunde con código.
    r'|(\w+\s*=\s*\(?[\w\s,]*\)?\s*=>)'
    r'|(\w+->\w+)'
    r'|(\)\s*\{\s*$)',
    re.MULTILINE,
)


def is_coding(text):
    text = str(text or '')
    if not text.strip():
        return False
    if '```' in text:
        return True
    if CODING_RE.search(text):
        return True
    return bool(CODE_SHAPE_RE.search(text))


def route_intent(text, has_images=False):
    """Clasifica la petición en una intención pequeña y explicable.

    No pretende adivinar el contenido: solo busca señales claras para elegir
    un modelo especializado. Si no hay señal suficiente devuelve ``general``.
    """
    if has_images:
        return 'vision'
    if is_coding(text):
        return 'coding'
    if REASONING_RE.search(str(text or '')):
        return 'reasoning'
    return 'general'


# Centinela de "no hay modelo elegible" ([1.7.5 H-06]): `decide` lo
# devuelve cuando solo hay modelos excluidos (sin filtro) instalados y
# el modelo actual no es válido. La interfaz debe avisar al usuario que
# instale un modelo General o Coder; nunca auto-elegir un sin filtro.
SIN_MODELOS_ELEGIBLES = 'Sin modelos elegibles'


def _specialized_model(models, kind, excluded=()):
    """Busca un modelo especializado por nombre, sin depender del catálogo.

    [1.7.4 H-02] Los modelos en `excluded` (nombres instalados, ver
    `services/downloader.py::nombres_sin_auto_seleccion`) nunca se
    devuelven: los sin filtro no se auto-seleccionan aunque su nombre
    contenga 'coder', 'r1' o 'deepseek'. Solo se usan cuando el usuario
    los elige a mano (entonces `decide` los mantiene por ser `current`)."""
    excluidos = set(excluded or ())
    aliases = {
        'coding': ('coder', 'code'),
        'reasoning': ('reasoning', 'reasoner', 'r1', 'deepseek'),
        'vision': ('vl', 'vision', 'visual'),
    }
    for model in models:
        if model in excluidos:
            continue
        low = model.lower()
        if any(alias in low for alias in aliases.get(kind, ())):
            return model
    return None


def elegir_coder(models, excluded=()):
    """Primer modelo coder instalado que no esté excluido, o None.

    Para Developer (`ui/webstudio.py`): elige el coder con el que se
    programa, sin auto-elegir nunca un sin filtro."""
    excluidos = set(excluded or ())
    for model in models or []:
        if model in excluidos:
            continue
        if 'coder' in model.lower():
            return model
    return None


def primer_elegible(models, excluded=()):
    """Primer modelo instalado que no esté excluido, o None."""
    excluidos = set(excluded or ())
    for model in models or []:
        if model not in excluidos:
            return model
    return None


def decide(text, models, current, has_images=False, excluded=()):
    """Devuelve (modelo, motivo). Separar el motivo permite que la interfaz
    explique por qué cambió de modelo en vez de hacerlo en silencio.

    `excluded` son los nombres instalados que nunca se auto-seleccionan
    (los sin filtro, [1.7.4 H-02]): si el usuario ya tiene uno de ellos
    como `current`, se mantiene (elección explícita), pero el router no
    lo propone por su cuenta. Si no queda ningún modelo elegible y
    `current` no es válido, devuelve `SIN_MODELOS_ELEGIBLES` (nunca un
    excluido, [1.7.5 H-06])."""
    models = list(models or [])
    if not models:
        return 'Sin modelos', 'No hay ningún modelo instalado.'
    intent = route_intent(text, has_images)
    specialized = _specialized_model(models, intent, excluded)
    if specialized and specialized != current:
        reasons = {
            'coding': 'La petición parece de programación: se usa el modelo Coder.',
            'reasoning': 'La petición necesita análisis: se usa el modelo de razonamiento.',
            'vision': 'Hay imágenes adjuntas: se busca un modelo con visión.',
        }
        return specialized, reasons[intent]
    if current in models:
        return current, 'Se mantiene el modelo seleccionado.'
    primero = primer_elegible(models, excluded)
    if primero is not None:
        return primero, 'El modelo seleccionado ya no está instalado; se usa el primero disponible.'
    # Solo quedan modelos excluidos instalados: NO se auto-selecciona
    # ninguno ([1.7.5 H-06]). Devolver models[0] recuperaba justo el
    # comportamiento que H-02 prohibía. La interfaz avisa que hace
    # falta instalar un modelo elegible (General o Coder).
    return SIN_MODELOS_ELEGIBLES, ('Solo tienes modelos sin filtro instalados: '
        'MATEO no los elige solo. Instala un modelo General o Coder '
        'desde la pestaña Modelos para poder responder.')


def choose(text, models, current, has_images=False, excluded=()):
    return decide(text, models, current, has_images, excluded)[0]


def modelo_para_developer(elegido_manual, models, excluded=()):
    """Modelo que usa Developer («Crear aplicación» / cambios / plan).

    [1.7.18] Antes Developer ignoraba el modelo que el usuario había elegido
    a mano y auto-elegía siempre un coder general: un usuario con un sin
    filtro seleccionado (p. ej. el Coder 14B sin filtro, elegido a mano para
    programar) veía cómo Developer programaba con otro modelo distinto, sin
    avisar. Eso era un trato distinto que NO es la auto-selección: la
    elección manual se respeta, sea el modelo que sea, incluido un sin
    filtro. La exclusión de la auto-selección SE MANTIENE: solo cuando el
    usuario no tiene ningún modelo elegido (o ya no está instalado) se
    auto-elige un coder elegible, y nunca un sin filtro. Devuelve None si
    no hay ningún modelo usable."""
    models = list(models or [])
    if elegido_manual and elegido_manual in models:
        return elegido_manual
    return elegir_coder(models, excluded) or primer_elegible(models, excluded)
