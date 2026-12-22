from core.router import (decide, elegir_coder, is_coding, choose,
                         primer_elegible, route_intent,
                         SIN_MODELOS_ELEGIBLES)


def test_is_coding_detects_code_block():
    assert is_coding('arregla esto\n```python\nprint(1)\n```')


def test_word_boundary_avoids_false_positives():
    # "programa" se eliminó del vocabulario: es ambiguo en español (programa
    # de TV/radio) y antes disparaba el modo coder por la subcadena.
    assert not is_coding('¿a qué hora empieza el programa de la tele?')
    # "apio" contiene "api" como subcadena, pero \bapi\b no coincide dentro
    # de la palabra: no activa coder por un ingrediente.
    assert not is_coding('¿le pongo apio a la ensalada?')


def test_plain_conversation_is_not_coding():
    for text in ('¿qué tiempo hace en Madrid?',
                 'escríbeme un correo para el proveedor',
                 'resume este texto en tres ideas',
                 '¿me recomiendas una película?',
                 'gracias, hasta luego',
                 'Hola; ¿cómo estás?'):
        assert not is_coding(text), text


def test_empty_text_is_not_coding():
    for text in ('', '   ', None):
        assert not is_coding(text)


def test_detects_explicit_coding_terms():
    assert is_coding('escribe una función en python')
    assert is_coding('tengo un bug en la clase Usuario')
    assert is_coding('pasa el test del módulo de pagos')
    assert is_coding('la programación de este script es clara')
    # "javascript" sí es un término de código (no es un falso positivo de "java")
    assert is_coding('voy a aprender javascript y luego node')


def test_detects_new_vocabulary():
    assert is_coding('necesito un endpoint para el backend')
    assert is_coding('añade una migración a la base de datos')
    assert is_coding('revisa el repositorio y haz un commit')
    assert is_coding('esto falla con una excepción de tipo ValueError')
    assert is_coding('usa un framework como django o laravel')
    assert is_coding('revisa el archivo yaml de docker')


def test_detects_pasted_traceback():
    assert is_coding('Traceback (most recent call last):\n  File "x.py", line 3, in <module>')


def test_detects_pasted_declaration():
    assert is_coding('def calcular_total(items):\n    return sum(items)')
    assert is_coding('function suma(a, b) {\n  return a + b\n}')
    assert is_coding('const x = items.map(i => i.price)')


def test_arrow_in_prose_is_not_coding():
    # Antes bastaba con ver "=>" en cualquier sitio para activar el modo coder;
    # ahora la flecha solo cuenta si va precedida de una asignación.
    assert not is_coding('el proceso es lento => necesito otra solución distinta')


def test_arrow_assignment_is_coding():
    assert is_coding('const doble = x => x * 2')
    assert is_coding('callback = (a, b) => a + b')


def test_pointer_access_is_coding():
    assert is_coding('revisa puntero->campo antes de usarlo')


def test_choose_prefers_coder_when_coding():
    models = ['mateo-general-7b', 'mateo-coder-7b']
    assert choose('crea una función python', models, 'mateo-general-7b') == 'mateo-coder-7b'


def test_route_intent_detects_reasoning_and_images():
    assert route_intent('demuestra por qué esta estrategia es mejor') == 'reasoning'
    assert route_intent('¿qué contiene esta captura?', has_images=True) == 'vision'
    assert route_intent('escríbeme un saludo') == 'general'


def test_choose_prefers_reasoning_model_when_needed():
    models = ['mateo-general-7b', 'mateo-r1-qwen3-8b']
    assert choose('compara las alternativas y analiza los pros y contras',
                  models, 'mateo-general-7b') == 'mateo-r1-qwen3-8b'


def test_choose_keeps_selected_when_not_coding():
    models = ['mateo-general-7b', 'mateo-coder-7b']
    assert choose('¿qué hora es?', models, 'mateo-general-7b') == 'mateo-general-7b'


def test_choose_keeps_coder_when_already_selected():
    models = ['mateo-general-7b', 'mateo-coder-7b']
    assert choose('crea una función python', models, 'mateo-coder-7b') == 'mateo-coder-7b'


def test_choose_falls_back_to_first_when_selected_invalid():
    models = ['mateo-general-7b']
    assert choose('hola', models, 'modelo-borrado') == 'mateo-general-7b'


def test_choose_returns_marker_when_no_models():
    assert choose('hola', [], '') == 'Sin modelos'
    assert choose('hola', None, None) == 'Sin modelos'


def test_decide_explains_its_choice():
    models = ['mateo-general-7b', 'mateo-coder-7b']
    model, reason = decide('crea una función python', models, 'mateo-general-7b')
    assert model == 'mateo-coder-7b'
    assert reason

    model, reason = decide('hola', models, 'mateo-general-7b')
    assert model == 'mateo-general-7b'
    assert 'mantiene' in reason.lower()


def test_decide_without_models():
    model, reason = decide('hola', [], '')
    assert model == 'Sin modelos'
    assert reason


# ------------------------------------------------------- [1.7.4 H-02] sin filtro
# Los modelos kind='uncensored' nunca se auto-seleccionan, aunque su nombre
# contenga 'coder', 'r1' o 'deepseek'. Solo se usan si el usuario los elige
# a mano (entonces `decide` los mantiene por ser el modelo actual).
SIN_FILTRO_CODER_14B = 'mateo-sin-filtro-coder-14b-q4_k_m'
SIN_FILTRO_R1_32B = 'mateo-sin-filtro-r1-32b-q4_k_m'
GENERAL_7B = 'mateo-general-7b-q5_k_m'
CODER_7B = 'mateo-coder-7b-q4_k_m'


def test_decide_no_autoelige_coder_sin_filtro():
    """Reproducción de la auditoría 1.7.3: petición de código con el coder
    sin filtro instalado NO lo elige solo; se queda en el general."""
    modelos = [GENERAL_7B, SIN_FILTRO_CODER_14B]
    elegido, _motivo = decide('escribe una función en Python', modelos,
                              GENERAL_7B, excluded={SIN_FILTRO_CODER_14B})
    assert elegido == GENERAL_7B


def test_decide_sigue_eligiendo_coder_normal():
    """El coder normal (kind='coder') se sigue auto-eligiendo aunque haya
    un sin filtro instalado."""
    modelos = [GENERAL_7B, CODER_7B, SIN_FILTRO_CODER_14B]
    elegido, _motivo = decide('escribe una función en Python', modelos,
                              GENERAL_7B, excluded={SIN_FILTRO_CODER_14B})
    assert elegido == CODER_7B


def test_decide_mantiene_sin_filtro_elegido_a_mano():
    """Si el usuario ya tiene el sin filtro como modelo actual, se
    mantiene: la prohibición es a la auto-selección, no al uso."""
    modelos = [GENERAL_7B, SIN_FILTRO_CODER_14B]
    elegido, _motivo = decide('escribe una función en Python', modelos,
                              SIN_FILTRO_CODER_14B,
                              excluded={SIN_FILTRO_CODER_14B})
    assert elegido == SIN_FILTRO_CODER_14B


def test_decide_no_autoelige_r1_sin_filtro_para_razonar():
    """El alias 'r1' tampoco auto-elige al R1 sin filtro para razonar."""
    modelos = [GENERAL_7B, SIN_FILTRO_R1_32B]
    elegido, _motivo = decide('demuestra este teorema con lógica', modelos,
                              GENERAL_7B, excluded={SIN_FILTRO_R1_32B})
    assert elegido == GENERAL_7B


def test_elegir_coder_salta_los_excluidos():
    """La elección de Developer: salta los sin filtro y usa el coder
    normal; sin exclusión el comportamiento anterior no cambia."""
    modelos = [SIN_FILTRO_CODER_14B, CODER_7B]
    assert elegir_coder(modelos, {SIN_FILTRO_CODER_14B}) == CODER_7B
    assert elegir_coder(modelos, set()) == SIN_FILTRO_CODER_14B
    assert elegir_coder([SIN_FILTRO_CODER_14B],
                        {SIN_FILTRO_CODER_14B}) is None
    assert primer_elegible(modelos, {SIN_FILTRO_CODER_14B}) == CODER_7B
    assert primer_elegible([SIN_FILTRO_CODER_14B],
                           {SIN_FILTRO_CODER_14B}) is None


def test_decide_sin_excluidos_sigue_igual():
    """Sin `excluded` no cambia nada: compatibilidad con los llamadores
    que no pasan el filtro (diagnóstico, tests viejos)."""
    modelos = [GENERAL_7B, CODER_7B]
    assert choose('crea una función python', modelos, GENERAL_7B) == CODER_7B


# ------------------------------------------------------- [1.7.5 H-06] sin modelo elegible
# Cuando solo hay modelos excluidos instalados, `decide` NO auto-elige
# ninguno: devuelve el centinela SIN_MODELOS_ELEGIBLES (la 1.7.4 hacía
# `return models[0]` y recuperaba justo el comportamiento prohibido).
SIN_FILTRO_VL_7B = 'mateo-sin-filtro-vl-7b-q4_k_m'


def test_decide_solo_excluidos_no_autoelige_para_codigo():
    """Reproducción de la auditoría 1.7.4 (H-06): un único modelo
    instalado y es un coder sin filtro → sin modelo elegible."""
    elegido, motivo = decide('escribe una función en Python',
                             [SIN_FILTRO_CODER_14B], 'modelo-borrado',
                             excluded={SIN_FILTRO_CODER_14B})
    assert elegido == SIN_MODELOS_ELEGIBLES
    assert 'sin filtro' in motivo.lower()


def test_decide_solo_excluidos_no_autoelige_para_razonar():
    """El mismo respaldo prohibido en el intent de razonamiento."""
    elegido, _motivo = decide('demuestra este teorema con lógica',
                              [SIN_FILTRO_R1_32B], 'modelo-borrado',
                              excluded={SIN_FILTRO_R1_32B})
    assert elegido == SIN_MODELOS_ELEGIBLES


def test_decide_solo_excluidos_no_autoelige_para_vision():
    """Y en el intent de visión (alias 'vl' en el nombre)."""
    elegido, _motivo = decide('describe esta imagen',
                              [SIN_FILTRO_VL_7B], 'modelo-borrado',
                              has_images=True,
                              excluded={SIN_FILTRO_VL_7B})
    assert elegido == SIN_MODELOS_ELEGIBLES


def test_choose_solo_excluidos_devuelve_el_centinela():
    """`choose` es solo `decide()[0]`: también devuelve el centinela,
    nunca el uncensored."""
    assert choose('escribe una función en Python', [SIN_FILTRO_CODER_14B],
                  'modelo-borrado',
                  excluded={SIN_FILTRO_CODER_14B}) == SIN_MODELOS_ELEGIBLES
