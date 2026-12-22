import threading

import core.storage as storage_module


def _fresh_store(tmp_path):
    # Store() usa el nombre de archivo de base de datos leído del módulo en el
    # momento de conectarse, así que apuntarlo a un tmp_path aislado antes de
    # instanciar Store alcanza para no tocar la base de datos real del usuario.
    storage_module.DB = tmp_path / 'test.db'
    return storage_module.Store()


def test_new_chat_and_messages(tmp_path):
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    store.add_message(cid, 'user', 'hola')
    store.add_message(cid, 'assistant', 'hola de vuelta')
    roles = [m['role'] for m in store.messages(cid)]
    assert roles == ['user', 'assistant']


def test_favorite_trash_restore_purge(tmp_path):
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    store.favorite(cid)
    assert store.chats()[0]['favorite'] == 1
    store.trash(cid)
    assert store.chats() == []
    assert len(store.chats(trash=True)) == 1
    store.restore(cid)
    assert len(store.chats()) == 1
    store.purge(cid)
    assert store.chats() == []


def test_purge_removes_messages_too(tmp_path):
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    store.add_message(cid, 'user', 'hola')
    store.purge(cid)
    assert store.messages(cid) == []
    assert store.stats()['messages'] == 0


def test_memories_and_tasks(tmp_path):
    store = _fresh_store(tmp_path)
    store.add_memory('le gusta el café por la mañana')
    assert store.memories()[0]['content'] == 'le gusta el café por la mañana'
    store.add_task('revisar PR')
    task = store.tasks()[0]
    assert task['done'] == 0
    store.toggle_task(task['id'])
    assert store.tasks()[0]['done'] == 1
    store.del_task(task['id'])
    assert store.tasks() == []


def test_empty_memory_and_task_are_rejected(tmp_path):
    store = _fresh_store(tmp_path)
    for value in ('', '   ', '\n'):
        try:
            store.add_memory(value)
        except ValueError:
            pass
        else:
            raise AssertionError('Se aceptó una memoria vacía')
        try:
            store.add_task(value)
        except ValueError:
            pass
        else:
            raise AssertionError('Se aceptó una tarea vacía')


def test_concurrent_writes_do_not_raise(tmp_path):
    # Antes de añadir el lock + WAL en Store, escrituras simultáneas desde
    # varios hilos (como pasa entre el chat y Developer corriendo en threads
    # de fondo) podían chocar con "database is locked".
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    errors = []

    def worker(n):
        try:
            for i in range(20):
                store.add_message(cid, 'user', f'msg {n}-{i}')
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(store.messages(cid)) == 160


def test_concurrent_reads_and_writes_do_not_raise(tmp_path):
    # Las lecturas también comparten la conexión: antes solo las escrituras
    # tomaban el lock, así que un hilo de fondo podía escribir mientras la
    # interfaz leía la lista de chats o los mensajes.
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    errors = []
    stop = threading.Event()

    def writer():
        try:
            for i in range(80):
                store.add_message(cid, 'user', f'mensaje {i}')
        except Exception as e:
            errors.append(e)
        finally:
            stop.set()

    def reader():
        try:
            while not stop.is_set():
                store.chats()
                store.messages(cid)
                store.stats()
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=writer)] + [threading.Thread(target=reader) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors


def test_search_finds_title_and_body(tmp_path):
    store = _fresh_store(tmp_path)
    cocina = store.new_chat()
    store.rename(cocina, 'Recetas de cocina')
    store.add_message(cocina, 'user', 'hablamos de la paella valenciana')

    codigo = store.new_chat()
    store.rename(codigo, 'Proyecto MATEO')
    store.add_message(codigo, 'user', 'hablamos de python y sqlite')

    assert [c['id'] for c in store.chats('recetas')] == [cocina]
    assert [c['id'] for c in store.chats('paella')] == [cocina]
    assert [c['id'] for c in store.chats('python')] == [codigo]
    assert store.chats('no-existe-en-ningun-sitio') == []


def test_search_escapes_like_wildcards(tmp_path):
    # Sin escapar, buscar "%" devolvía todas las conversaciones porque el
    # carácter se interpretaba como comodín de LIKE.
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    store.rename(cid, 'Conversación normal')
    store.add_message(cid, 'user', 'contenido corriente')

    assert store.chats('%') == []
    assert store.chats('_') == []
    assert store.chats('normal') != []


def test_search_ignores_trashed_chats(tmp_path):
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    store.add_message(cid, 'user', 'palabra clave unica')
    assert len(store.chats('unica')) == 1
    store.trash(cid)
    assert store.chats('unica') == []


def test_pop_last_message(tmp_path):
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    store.add_message(cid, 'user', 'pregunta')
    store.add_message(cid, 'assistant', 'respuesta vieja')
    assert store.pop_last_message(cid) is True
    assert [m['content'] for m in store.messages(cid)] == ['pregunta']
    assert store.pop_last_message(cid) is True
    assert store.pop_last_message(cid) is False


def test_stats_counts(tmp_path):
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    store.add_message(cid, 'user', 'hola')
    store.add_memory('algo')
    store.add_task('pendiente')
    stats = store.stats()
    assert stats['chats'] == 1
    assert stats['messages'] == 1
    assert stats['memories'] == 1
    assert stats['tasks'] == 1


def test_close_is_idempotent(tmp_path):
    store = _fresh_store(tmp_path)
    store.close()
    store.close()  # no debe lanzar


def test_repair_text_fixes_mojibake():
    broken = 'ProgramaciÃ³n'
    assert storage_module.repair_text(broken) == 'Programación'
    assert storage_module.repair_text('texto normal') == 'texto normal'
    assert storage_module.repair_text(None) is None


def test_delete_from_descarta_el_mensaje_y_lo_posterior(tmp_path):
    """Editar un mensaje ya enviado obliga a borrar lo que vino después: el
    modelo respondió a una pregunta que ya no existe."""
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    for role, texto in (('user', 'uno'), ('assistant', 'dos'),
                        ('user', 'tres'), ('assistant', 'cuatro')):
        store.add_message(cid, role, texto)

    borrados = store.delete_from(cid, 1)

    assert borrados == 3
    assert [m['content'] for m in store.messages(cid)] == ['uno']


def test_delete_from_con_indice_fuera_de_rango_no_toca_nada(tmp_path):
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    store.add_message(cid, 'user', 'uno')

    assert store.delete_from(cid, 5) == 0
    assert store.delete_from(cid, -1) == 0
    assert len(store.messages(cid)) == 1


def test_delete_from_no_afecta_a_otras_conversaciones(tmp_path):
    store = _fresh_store(tmp_path)
    a = store.new_chat()
    b = store.new_chat()
    store.add_message(a, 'user', 'de a')
    store.add_message(a, 'assistant', 'respuesta a')
    store.add_message(b, 'user', 'de b')

    store.delete_from(a, 0)

    assert store.messages(a) == []
    assert len(store.messages(b)) == 1


def test_delete_from_descarta_el_mensaje_y_lo_posterior(tmp_path):
    """Editar un mensaje ya enviado obliga a borrar lo que vino después: el
    modelo respondió a una pregunta que ya no existe."""
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    for role, texto in (('user', 'uno'), ('assistant', 'dos'),
                        ('user', 'tres'), ('assistant', 'cuatro')):
        store.add_message(cid, role, texto)

    borrados = store.delete_from(cid, 1)

    assert borrados == 3
    assert [m['content'] for m in store.messages(cid)] == ['uno']


def test_delete_from_con_indice_fuera_de_rango_no_toca_nada(tmp_path):
    store = _fresh_store(tmp_path)
    cid = store.new_chat()
    store.add_message(cid, 'user', 'uno')

    assert store.delete_from(cid, 5) == 0
    assert store.delete_from(cid, -1) == 0
    assert len(store.messages(cid)) == 1


def test_delete_from_no_afecta_a_otras_conversaciones(tmp_path):
    store = _fresh_store(tmp_path)
    a = store.new_chat()
    b = store.new_chat()
    store.add_message(a, 'user', 'de a')
    store.add_message(a, 'assistant', 'respuesta a')
    store.add_message(b, 'user', 'de b')

    store.delete_from(a, 0)

    assert store.messages(a) == []
    assert len(store.messages(b)) == 1
