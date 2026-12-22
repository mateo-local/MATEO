from core import context


def _no_sources(monkeypatch):
    # Evita tocar la base de conocimiento real del usuario durante los tests.
    monkeypatch.setattr(context.KnowledgeIndex, 'search', lambda self, q, limit=5: [])


def test_estimate_tokens_basic():
    assert context.estimate_tokens('') == 0
    assert context.estimate_tokens('hola') >= 1
    # ~3.5 chars/token => 3500 chars ~ 1000 tokens
    assert context.estimate_tokens('x' * 3500) == 1000


def test_trim_preserves_short_text():
    assert context._trim('corto', 100) == 'corto'


def test_trim_marks_truncation_at_boundary():
    text = 'primera linea.\nsegunda linea.\ntercera linea.'
    trimmed = context._trim(text, 1)  # presupuesto minúsculo
    assert '[…]' in trimmed
    assert len(trimmed) < len(text)


def test_build_orders_messages(monkeypatch):
    _no_sources(monkeypatch)
    settings = {'profile': 'General', 'num_ctx': 8192}
    history = [{'role': 'user', 'content': 'pregunta previa'},
               {'role': 'assistant', 'content': 'respuesta previa'}]
    msgs = context.build(settings, history, [], 'nueva pregunta')
    assert msgs[0]['role'] == 'system'
    assert 'MATEO' in msgs[0]['content']
    assert msgs[-1] == {'role': 'user', 'content': 'nueva pregunta'}
    assert msgs[1]['content'] == 'pregunta previa'
    assert msgs[2]['content'] == 'respuesta previa'


def test_build_trims_large_history(monkeypatch):
    _no_sources(monkeypatch)
    # num_ctx pequeño fuerza recorte de la historia
    settings = {'profile': 'General', 'num_ctx': 1024}
    big = 'x' * 20000  # ~5700 tokens por mensaje
    history = [{'role': 'user', 'content': big} for _ in range(10)]
    msgs = context.build(settings, history, [], 'pregunta')
    # El sistema + el mensaje nuevo caben, pero no los 10 bloques gigantes
    assert len(msgs) < len(history) + 2
    assert msgs[-1]['content'] == 'pregunta'
    assert msgs[0]['role'] == 'system'


def test_build_keeps_recent_history_when_budget_allows(monkeypatch):
    _no_sources(monkeypatch)
    settings = {'profile': 'General', 'num_ctx': 8192}
    history = [{'role': 'user', 'content': f'mensaje {i}'}
               for i in range(5)] + [{'role': 'assistant', 'content': 'ok'}]
    msgs = context.build(settings, history, [], 'ahora')
    # Con presupuesto amplio toda la historia cabe en orden
    contents = [m['content'] for m in msgs[1:-1]]
    assert contents[-1] == 'ok'


def test_build_respects_num_ctx_setting(monkeypatch):
    _no_sources(monkeypatch)
    # Con num_ctx minúsculo, incluso la historia corta se recorta
    settings = {'profile': 'General', 'num_ctx': 512}
    history = [{'role': 'user', 'content': 'y' * 3000}]
    msgs = context.build(settings, history, [], 'pregunta')
    # El mensaje histórico debe haberse recortado o descartado
    historical = [m for m in msgs if m['role'] == 'user' and m['content'] != 'pregunta']
    if historical:
        assert '[…]' in historical[0]['content'] or len(historical[0]['content']) < 3000


def test_system_prompt_includes_profile(monkeypatch):
    _no_sources(monkeypatch)
    msgs = context.build({'profile': 'Profesor', 'num_ctx': 4096}, [], [], 'hola')
    assert 'Profesor' in msgs[0]['content']
    assert 'paso a paso' in msgs[0]['content']


def test_system_prompt_states_local_privacy(monkeypatch):
    _no_sources(monkeypatch)
    msgs = context.build({'profile': 'General', 'num_ctx': 4096}, [], [], 'hola')
    assert 'local' in msgs[0]['content'].lower()
    assert 'no inventes' in msgs[0]['content'].lower()


def test_unknown_profile_falls_back_to_general(monkeypatch):
    _no_sources(monkeypatch)
    msgs = context.build({'profile': 'Inexistente', 'num_ctx': 4096}, [], [], 'hola')
    assert context.PROFILES['General'] in msgs[0]['content']


def test_memories_are_injected_into_system(monkeypatch):
    _no_sources(monkeypatch)
    memories = [{'content': 'prefiere respuestas en español'}]
    msgs = context.build({'profile': 'General', 'num_ctx': 8192}, [], memories, 'hola')
    assert 'prefiere respuestas en español' in msgs[0]['content']


def test_knowledge_sources_are_included(monkeypatch):
    monkeypatch.setattr(context.KnowledgeIndex, 'search',
                        lambda self, q, limit=5: [{'path': 'manual.md', 'content': 'contenido relevante'}])
    msgs = context.build({'profile': 'General', 'num_ctx': 8192}, [], [], 'pregunta')
    # [1.7.32 P2-05] Las fuentes van como datos no confiables en un
    # mensaje de usuario delimitado, nunca en el system.
    assert 'manual.md' not in msgs[0]['content']
    bloque = [m for m in msgs if 'manual.md' in str(m['content'])]
    assert len(bloque) == 1 and bloque[0]['role'] == 'user'
    assert 'contenido relevante' in bloque[0]['content']
    assert '<documentos>' in bloque[0]['content']


def test_knowledge_search_can_be_disabled(monkeypatch):
    calls = []

    def fake_search(self, q, limit=5):
        calls.append(q)
        return []

    monkeypatch.setattr(context.KnowledgeIndex, 'search', fake_search)

    context.build({'profile': 'General', 'num_ctx': 8192, 'knowledge_enabled': False}, [], [], 'hola')
    assert calls == [], 'No se debe buscar en el conocimiento si está desactivado'

    context.build({'profile': 'General', 'num_ctx': 8192, 'knowledge_sources': 0}, [], [], 'hola')
    assert calls == [], 'Con 0 fuentes no se debe buscar'

    context.build({'profile': 'General', 'num_ctx': 8192}, [], [], 'hola')
    assert calls == ['hola']


def test_knowledge_failure_does_not_break_the_chat(monkeypatch):
    def boom(self, q, limit=5):
        raise RuntimeError('índice corrupto')

    monkeypatch.setattr(context.KnowledgeIndex, 'search', boom)
    msgs = context.build({'profile': 'General', 'num_ctx': 8192}, [], [], 'hola')
    assert msgs[-1]['content'] == 'hola'


def test_knowledge_respects_its_token_budget(monkeypatch):
    huge = 'x' * 200000
    monkeypatch.setattr(context.KnowledgeIndex, 'search',
                        lambda self, q, limit=5: [{'path': 'gigante.md', 'content': huge}])
    msgs = context.build({'profile': 'General', 'num_ctx': 4096}, [], [], 'pregunta')
    # El conocimiento no puede comerse la ventana entera.
    assert len(msgs[0]['content']) < 200000
    assert 'gigante.md' not in msgs[0]['content']
    bloque = [m for m in msgs if 'gigante.md' in str(m['content'])]
    assert len(bloque) == 1 and bloque[0]['role'] == 'user'
    assert len(bloque[0]['content']) < 200000


def test_image_message_replaces_last_message(monkeypatch):
    _no_sources(monkeypatch)
    image = {'role': 'user', 'content': [{'type': 'text', 'text': 'mira'},
                                         {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,AA'}}]}
    msgs = context.build({'profile': 'General', 'num_ctx': 8192}, [], [], 'mira', image)
    assert msgs[-1] is image


def test_history_entries_without_content_do_not_crash(monkeypatch):
    _no_sources(monkeypatch)
    msgs = context.build({'profile': 'General', 'num_ctx': 8192}, [{'role': 'user'}], [], 'hola')
    assert msgs[-1]['content'] == 'hola'


def test_settings_none_does_not_crash(monkeypatch):
    _no_sources(monkeypatch)
    msgs = context.build(None, [], [], 'hola')
    assert msgs[-1]['content'] == 'hola'
