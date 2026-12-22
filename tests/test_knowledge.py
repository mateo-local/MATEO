import pytest

import core.knowledge_index as ki


def _index(tmp_path, monkeypatch, name='knowledge.db'):
    know = tmp_path / 'know'
    know.mkdir(exist_ok=True)
    monkeypatch.setattr(ki, 'KNOW', know)
    return ki.KnowledgeIndex(tmp_path / name), know


def test_constructor_does_not_touch_disk(tmp_path):
    # La conexión es perezosa: antes, solo importar el módulo (o construir el
    # índice) creaba knowledge.db en la carpeta de datos del usuario.
    idx = ki.KnowledgeIndex(tmp_path / 'no_deberia_existir.db')
    assert not (tmp_path / 'no_deberia_existir.db').exists()
    assert idx._db is None
    idx.close()  # cerrar sin haber abierto no debe lanzar


def test_chunks_split_long_text(tmp_path):
    idx = ki.KnowledgeIndex(tmp_path / 'x.db')
    text = '\n\n'.join(f'Párrafo {i} ' + 'x' * 200 for i in range(40))
    chunks = list(idx._chunks(text))
    assert len(chunks) > 1
    assert all(chunk.strip() for chunk in chunks)
    assert all(len(chunk) <= 1800 for chunk in chunks)


def test_chunks_terminate_without_any_boundary(tmp_path):
    # Texto sin un solo salto de línea: el bucle debe avanzar siempre y
    # terminar, sin quedarse girando sobre el mismo fragmento.
    idx = ki.KnowledgeIndex(tmp_path / 'x.db')
    chunks = list(idx._chunks('x' * 10000))
    assert len(chunks) >= 5
    assert len(chunks) < 20


def test_chunks_short_text_is_a_single_chunk(tmp_path):
    idx = ki.KnowledgeIndex(tmp_path / 'x.db')
    assert list(idx._chunks('texto corto')) == ['texto corto']
    assert list(idx._chunks('')) == []


def test_index_search_and_stats(tmp_path, monkeypatch):
    idx, know = _index(tmp_path, monkeypatch)
    document = know / 'manual.md'
    document.write_text('La función principal calcula la factura mensual del cliente.', encoding='utf-8')

    assert idx.index_file(document) >= 1
    results = idx.search('factura')
    assert results
    assert results[0]['path'] == 'manual.md'
    assert 'factura' in results[0]['content']

    stats = idx.stats()
    assert stats['documents'] == 1
    assert stats['chunks'] >= 1
    assert stats['chars'] > 0

    documents = idx.documents()
    assert documents[0]['path'] == 'manual.md'


def test_search_handles_plural_and_accents_with_local_ranking(tmp_path, monkeypatch):
    idx, know = _index(tmp_path, monkeypatch)
    broad = know / 'notas.md'
    exact = know / 'facturacion.md'
    broad.write_text('La factura mensual se archiva junto con otros documentos.', encoding='utf-8')
    exact.write_text('La facturación mensual del cliente y sus facturas.', encoding='utf-8')
    idx.index_file(broad)
    idx.index_file(exact)

    results = idx.search('facturas mensuales')
    assert results
    assert results[0]['path'] == 'facturacion.md'


def test_search_survives_fts_syntax_characters(tmp_path, monkeypatch):
    # Una consulta con paréntesis, comillas o asteriscos hacía fallar el MATCH
    # de FTS5 con OperationalError, que se tragaba el except y devolvía cero
    # fuentes en silencio aunque hubiera documentos indexados.
    idx, know = _index(tmp_path, monkeypatch)
    (know / 'doc.md').write_text('La función principal usa paréntesis y asteriscos.', encoding='utf-8')
    idx.index_file(know / 'doc.md')

    assert idx.search('función (paréntesis)*')
    assert idx.search('función "sin cerrar')
    assert idx.search('paréntesis]')
    # Consultas que no deben encontrar nada pero tampoco lanzar:
    assert idx.search('"comillas sin cerrar') == []
    assert idx.search('AND OR NOT NEAR') == []
    assert idx.search('***') == []
    assert idx.search('') == []
    assert idx.search('de') == []  # términos de menos de 3 caracteres se ignoran


def test_reindex_replaces_previous_chunks(tmp_path, monkeypatch):
    idx, know = _index(tmp_path, monkeypatch)
    document = know / 'notas.txt'
    document.write_text('versión uno con palabra vieja', encoding='utf-8')
    idx.index_file(document)
    assert idx.search('vieja')

    document.write_text('versión dos con palabra nueva', encoding='utf-8')
    idx.index_file(document)

    assert idx.search('nueva')
    assert idx.search('vieja') == []
    assert idx.stats()['documents'] == 1


def test_add_document_copies_and_indexes(tmp_path, monkeypatch):
    idx, know = _index(tmp_path, monkeypatch)
    source = tmp_path / 'informe.txt'
    source.write_text('El informe trimestral contiene los ingresos.', encoding='utf-8')

    target = idx.add_document(source)
    assert target.parent == know
    assert target.exists()
    assert idx.search('trimestral')


def test_add_document_rejects_unsupported_format(tmp_path, monkeypatch):
    idx, _ = _index(tmp_path, monkeypatch)
    bad = tmp_path / 'programa.exe'
    bad.write_bytes(b'MZ')
    try:
        idx.add_document(bad)
    except ValueError as exc:
        assert 'Formato' in str(exc) or 'formato' in str(exc)
    else:
        raise AssertionError('Se aceptó un formato no soportado')


def test_add_document_rejects_missing_file(tmp_path, monkeypatch):
    idx, _ = _index(tmp_path, monkeypatch)
    try:
        idx.add_document(tmp_path / 'no_existe.txt')
    except ValueError:
        pass
    else:
        raise AssertionError('Se aceptó un archivo inexistente')


def test_remove_document_deletes_file_and_chunks(tmp_path, monkeypatch):
    idx, know = _index(tmp_path, monkeypatch)
    source = tmp_path / 'borrar.txt'
    source.write_text('contenido efímero con palabra rastreable', encoding='utf-8')
    idx.add_document(source)
    assert idx.search('rastreable')

    idx.remove_document('borrar.txt')
    assert not (know / 'borrar.txt').exists()
    assert idx.search('rastreable') == []


def test_remove_document_cannot_escape_knowledge_folder(tmp_path, monkeypatch):
    idx, know = _index(tmp_path, monkeypatch)
    outside = tmp_path / 'importante.txt'
    outside.write_text('no debe borrarse', encoding='utf-8')

    idx.remove_document('../importante.txt')
    assert outside.exists()


def test_rebuild_scans_knowledge_folder(tmp_path, monkeypatch):
    idx, know = _index(tmp_path, monkeypatch)
    (know / 'uno.txt').write_text('documento uno sobre redes', encoding='utf-8')
    (know / 'dos.md').write_text('documento dos sobre bases de datos', encoding='utf-8')
    (know / 'ignorado.bin').write_bytes(b'\x00\x01\x02')

    chunks = idx.rebuild()
    assert chunks >= 2
    assert idx.stats()['documents'] == 2
    assert idx.search('redes')
    assert idx.search('datos')


def test_clear_empties_the_index(tmp_path, monkeypatch):
    idx, know = _index(tmp_path, monkeypatch)
    (know / 'algo.txt').write_text('contenido indexable sobre grafos', encoding='utf-8')
    idx.rebuild()
    assert idx.stats()['chunks'] > 0
    idx.clear()
    assert idx.stats()['chunks'] == 0
    # El archivo del usuario sigue ahí: solo se vacía el índice.
    assert (know / 'algo.txt').exists()


def test_extract_reads_plain_text(tmp_path, monkeypatch):
    idx, know = _index(tmp_path, monkeypatch)
    document = know / 'simple.txt'
    document.write_text('acentos: ñ á é í ó ú', encoding='utf-8')
    assert 'acentos' in idx.extract(document)


# ------------------------------------------------------- V-09: zip-bomb
def test_extract_rechaza_bomba_de_descompresion(tmp_path, monkeypatch):
    """Un .docx de pocos KB que declara 100 MB descomprimidos no se abre:
    el tope se comprueba en el directorio central del ZIP, sin
    descomprimir nada."""
    import struct

    from docx import Document

    idx, know = _index(tmp_path, monkeypatch)
    ruta = know / 'bomba.docx'
    doc = Document()
    doc.add_paragraph('El proyecto MATEO es un asistente local.')
    doc.save(ruta)
    assert ruta.stat().st_size < 25_000_000
    datos = bytearray(ruta.read_bytes())
    inicio, tocados = 0, 0
    while True:
        pos = datos.find(b'PK\x01\x02', inicio)
        if pos < 0:
            break
        struct.pack_into('<I', datos, pos + 24, 100 * 1024 * 1024)
        tocados += 1
        inicio = pos + 4
    assert tocados > 0
    ruta.write_bytes(bytes(datos))
    with pytest.raises(ki.ArchivoZipInseguroError, match='descomprimidos'):
        idx.extract(ruta)
    idx.close()


def test_extract_acepta_docx_y_xlsx_normales(tmp_path, monkeypatch):
    from docx import Document
    from openpyxl import Workbook

    idx, know = _index(tmp_path, monkeypatch)
    ruta_docx = know / 'normal.docx'
    doc = Document()
    doc.add_paragraph('El proyecto MATEO es un asistente local.')
    doc.save(ruta_docx)
    assert 'asistente local' in idx.extract(ruta_docx)
    ruta_xlsx = know / 'normal.xlsx'
    libro = Workbook()
    libro.active['A1'] = 'Teclado'
    libro.save(ruta_xlsx)
    assert 'Teclado' in idx.extract(ruta_xlsx)
    idx.close()


def test_index_file_salta_el_documento_bomba(tmp_path, monkeypatch):
    """Indexar un documento bomba no rompe el índice: se salta y devuelve 0,
    como con un archivo corrupto."""
    import struct

    from docx import Document

    idx, know = _index(tmp_path, monkeypatch)
    ruta = know / 'bomba.docx'
    doc = Document()
    doc.add_paragraph('El proyecto MATEO es un asistente local.')
    doc.save(ruta)
    datos = bytearray(ruta.read_bytes())
    inicio = 0
    while True:
        pos = datos.find(b'PK\x01\x02', inicio)
        if pos < 0:
            break
        struct.pack_into('<I', datos, pos + 24, 100 * 1024 * 1024)
        inicio = pos + 4
    ruta.write_bytes(bytes(datos))
    assert idx.index_file(ruta) == 0
    assert idx.stats()['documents'] == 0
    idx.close()
