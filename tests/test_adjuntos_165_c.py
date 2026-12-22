"""Adjuntos 1.6.5 — agente C: extracción unificada con el lector seguro y
límites efectivos DOCX/XLSX.

Hallazgo 1 (MEDIA): `Backend._attachment_text` (`ui/webstudio.py`) abría
el PDF directo con `PdfReader` en el proceso principal (sin aislamiento
ni límite de tiempo) y el DOCX/XLSX sin pasar por `_validar_zip_seguro()`;
además `send()` llamaba a `_augment()` en el hilo de interfaz, antes del
hilo de generación. Ahora `_attachment_text` delega en
`KnowledgeIndex.extract` (PDF en proceso hijo con tiempo real, DOCX/XLSX
validados como ZIP) y la extracción corre dentro del hilo de generación,
con los adjuntos fotografiados en `send()`.

Hallazgo 2 (MEDIA): `KnowledgeIndex.extract` cargaba el DOCX/XLSX entero
antes de aplicar `max_chars` (su propio docstring lo admitía) y no
cerraba el libro XLSX. Ahora los límites se aplican DURANTE la lectura
(párrafo a párrafo / fila a fila), con topes estructurales aunque no se
pase `max_chars`, y el libro se cierra siempre.

Sin modelos, sin binarios y sin descargas.
"""
import inspect
import struct
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import ui.webstudio as webstudio
from core.knowledge_index import (
    MAX_COLUMNAS_XLSX,
    MAX_FILAS_XLSX_POR_HOJA,
    MAX_HOJAS_XLSX,
    MAX_PARRAFOS_DOCX,
    ArchivoZipInseguroError,
    DocumentoDemasiadoGrandeError,
    KnowledgeIndex,
)
from ui.webstudio import Backend


# ------------------------------------------------------------------ helpers
def _pdf(tmp_path, nombre, paginas):
    """PDF real con `paginas` páginas; cada elemento es el texto de una
    página (o None para una página casi vacía)."""
    from fpdf import FPDF

    ruta = tmp_path / nombre
    pdf = FPDF()
    pdf.set_font('Helvetica', size=10)
    for texto in paginas:
        pdf.add_page()
        if texto:
            pdf.multi_cell(0, 5, texto)
    pdf.output(ruta)
    return ruta


def _docx(tmp_path, nombre='doc.docx', parrafos=None):
    from docx import Document

    ruta = tmp_path / nombre
    doc = Document()
    for texto in (parrafos if parrafos is not None
                  else ['El proyecto MATEO es un asistente local.']):
        doc.add_paragraph(texto)
    doc.save(ruta)
    return ruta


def _xlsx(tmp_path, nombre='libro.xlsx', filas=None, hojas=None):
    from openpyxl import Workbook

    ruta = tmp_path / nombre
    libro = Workbook()
    if hojas:
        for titulo, contenido in hojas:
            hoja = libro.create_sheet(titulo) if titulo else libro.active
            for fila in contenido:
                hoja.append(list(fila))
        if 'Sheet' in libro.sheetnames and len(libro.sheetnames) > 1:
            del libro['Sheet']
    else:
        hoja = libro.active
        for fila in (filas if filas is not None else [('Teclado', 120)]):
            hoja.append(list(fila))
    libro.save(ruta)
    libro.close()
    return ruta


def _docx_bomba(tmp_path, nombre='bomba.docx', declarado_mb=100):
    """Un .docx válido al que se le infla el tamaño descomprimido declarado
    en el directorio central del ZIP (sin añadir ni un byte real)."""
    ruta = _docx(tmp_path, nombre)
    datos = bytearray(ruta.read_bytes())
    inicio, tocados = 0, 0
    while True:
        pos = datos.find(b'PK\x01\x02', inicio)
        if pos < 0:
            break
        struct.pack_into('<I', datos, pos + 24, declarado_mb * 1024 * 1024)
        tocados += 1
        inicio = pos + 4
    assert tocados > 0, 'el docx no trae directorio central'
    ruta.write_bytes(bytes(datos))
    return ruta


def _texto_viejo_pdf(path):
    """Lo que hacía `_attachment_text` antes para un PDF: 30 páginas."""
    from pypdf import PdfReader

    pages = PdfReader(str(path)).pages[:30]
    return '\n'.join((page.extract_text() or '') for page in pages)


def _texto_viejo_docx(path):
    """Lo que hacía `_attachment_text` antes para un DOCX."""
    from docx import Document

    return '\n'.join(p.text for p in Document(str(path)).paragraphs)


def _texto_viejo_xlsx(path):
    """Lo que hacía `_attachment_text` antes para un XLSX: 5 hojas,
    200 filas por hoja, 30 columnas, separador tabulador."""
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = []
        for sheet in book.worksheets[:5]:
            rows.append('HOJA: ' + sheet.title)
            for row in sheet.iter_rows(max_row=200, values_only=True):
                rows.append('\t'.join('' if v is None else str(v)
                                     for v in row[:30]))
        return '\n'.join(rows)
    finally:
        book.close()


def _backend(**attrs):
    backend = Backend.__new__(Backend)
    backend.window = SimpleNamespace()
    backend.attachments = []
    backend._previews = {}
    backend.emit_state = lambda: None
    backend.notice = SimpleNamespace(emit=lambda *a: None)
    backend.failed = SimpleNamespace(emit=lambda *a: None)
    backend.finished = SimpleNamespace(emit=lambda *a: None)
    backend.tool_mode = 'auto'
    backend.project = None
    for clave, valor in attrs.items():
        setattr(backend, clave, valor)
    return backend


def _backend_envio(tmp_path, modelos):
    """Backend mínimo para probar `send()`, con la BD simulada."""
    backend = _backend()
    backend.cid = 'chat-prueba'
    backend.lock = threading.Lock()
    backend.stop_event = threading.Event()
    backend.cfg = {'tools_enabled': False, 'autoname': False}
    backend.ai = SimpleNamespace(
        models=lambda: list(modelos),
        active=None,
        process=None,
        chat=lambda *a, **k: 'Respuesta de prueba.',
    )
    guardados = []

    def _agregar(cid, rol, texto):
        # Ids posicionales: la BD real devuelve UUIDs, pero aquí basta el
        # índice porque nada reordena la lista (el borrado solo se usa en
        # el camino de fallo, que estos tests no ejercitan).
        guardados.append((rol, texto))
        return len(guardados) - 1

    def _actualizar(mid, texto):
        rol, _viejo = guardados[mid]
        guardados[mid] = (rol, texto)

    def _borrar(mid):
        del guardados[mid]

    backend.db = SimpleNamespace(
        messages=lambda cid: [],
        add_message=_agregar,
        update_message=_actualizar,
        delete_message=_borrar,
        rename=lambda cid, titulo: None,
        memories=lambda: [],
    )
    backend._guardados = guardados
    backend.token = SimpleNamespace(emit=lambda *a: None)
    backend.streamReset = SimpleNamespace(emit=lambda *a: None)
    backend.toolUsed = SimpleNamespace(emit=lambda *a: None)
    return backend


def _esperar(condicion, timeout=10.0):
    fin = time.monotonic() + timeout
    while time.monotonic() < fin:
        if condicion():
            return True
        time.sleep(0.05)
    return False


# ------------------------------------------------- hallazgo 1: mismo texto
def test_attachment_text_pdf_igual_que_antes(tmp_path):
    backend = _backend()
    ruta = _pdf(tmp_path, 'corto.pdf',
                ['Primera pagina de prueba.', 'Segunda pagina de prueba.',
                 'Tercera pagina de prueba.'])
    assert backend._attachment_text(ruta) == _texto_viejo_pdf(ruta)


def test_attachment_text_docx_igual_que_antes(tmp_path):
    backend = _backend()
    ruta = _docx(tmp_path, parrafos=['Primer parrafo del informe.',
                                     'Segundo parrafo con mas texto.'])
    assert backend._attachment_text(ruta) == _texto_viejo_docx(ruta)


def test_attachment_text_xlsx_igual_que_antes(tmp_path):
    backend = _backend()
    ruta = _xlsx(tmp_path, filas=[('Teclado', 120), ('Raton', 45)],
                 hojas=None)
    assert backend._attachment_text(ruta) == _texto_viejo_xlsx(ruta)


def test_attachment_text_txt_igual_que_antes(tmp_path):
    backend = _backend()
    ruta = tmp_path / 'nota.txt'
    ruta.write_text('El gato persa duerme en el tejado.', encoding='utf-8')
    assert (backend._attachment_text(ruta)
            == ruta.read_text(encoding='utf-8', errors='replace'))


def test_attachment_text_pdf_largo_corta_en_14000_durante_la_lectura(tmp_path):
    """40 páginas de ~4.000 caracteres: el chat solo ve los primeros
    14.000 (el tope que `_augment` aplicaba después), y el centinela de
    la última página no aparece."""
    backend = _backend()
    paginas = [f'Pagina {i} ' + 'palabra ' * 500 for i in range(39)]
    paginas.append('SENTINELAFINAL ' + 'palabra ' * 500)
    ruta = _pdf(tmp_path, 'largo.pdf', paginas)
    texto = backend._attachment_text(ruta)
    assert len(texto) == 14000
    assert 'Pagina 0' in texto
    assert 'SENTINELAFINAL' not in texto


# --------------------------------------- hallazgo 1: el malicioso no se abre
def test_attachment_text_bomba_docx_no_llega_a_python_docx(tmp_path, monkeypatch):
    """La bomba se rechaza en la validación ZIP, ANTES de abrirla: si
    `python-docx` llegara a tocarla, el falso lo registraría."""
    llamadas = []
    backend = _backend()
    ruta = _docx_bomba(tmp_path)

    class DocumentoFalso:
        def __init__(self, *a, **k):
            llamadas.append(a)

    monkeypatch.setattr('docx.Document', DocumentoFalso)
    with pytest.raises(ArchivoZipInseguroError, match='descomprimidos'):
        backend._attachment_text(ruta)
    assert llamadas == [], 'python-docx no debe abrir la bomba'


def test_attachment_text_bomba_xlsx_no_llega_a_openpyxl(tmp_path, monkeypatch):
    """Lo mismo para XLSX: la validación ZIP salta antes de `load_workbook`."""
    import zipfile

    llamadas = []
    backend = _backend()
    ruta = _xlsx(tmp_path, 'bomba.xlsx')
    with zipfile.ZipFile(ruta, 'a') as zf:
        for i in range(1001):
            zf.writestr(f'relleno/{i}.txt', b'x')
    monkeypatch.setattr('openpyxl.load_workbook',
                        lambda *a, **k: llamadas.append(a))
    with pytest.raises(ArchivoZipInseguroError, match='partes internas'):
        backend._attachment_text(ruta)
    assert llamadas == [], 'openpyxl no debe abrir el XLSX anómalo'


def test_attachment_text_pdf_demasiadas_paginas_se_rechaza(tmp_path):
    """Un PDF de 201 páginas se rechaza (tope de 200) en vez de extraerse
    entero en el proceso principal: el límite lo impone el lector seguro."""
    backend = _backend()
    ruta = _pdf(tmp_path, 'muchas.pdf',
                [f'Pagina {i} con poco texto.' for i in range(201)])
    with pytest.raises(DocumentoDemasiadoGrandeError, match='páginas'):
        backend._attachment_text(ruta)


def test_augment_con_documento_bomba_avisa_sin_romper_el_envio(tmp_path):
    """`_augment` convierte el rechazo en «No se pudo leer», como con
    cualquier otro adjunto ilegible: el mensaje sigue enviándose."""
    backend = _backend()
    backend.attachments = [_docx_bomba(tmp_path)]
    texto = backend._augment('¿qué dice el documento?')
    assert 'No se pudo leer bomba.docx' in texto
    assert '¿qué dice el documento?' in texto


# --------------------------------- hallazgo 1: fuera del hilo de interfaz
def test_send_llama_a_augment_fuera_del_hilo_de_interfaz():
    """Estructural: en `send()`, `_augment`, `_image_message` y
    `build_context` ya no aparecen antes de `def work()`; viven dentro
    del hilo de generación."""
    fuente = inspect.getsource(Backend.send)
    antes, _, dentro = fuente.partition('def work')
    assert 'def work' in fuente
    for llamada in ('_augment(', '_image_message(', 'build_context('):
        assert llamada not in antes, (
            f'{llamada} sigue corriendo en el hilo de interfaz')
        assert llamada in dentro, f'{llamada} no está en el hilo de generación'


def test_send_no_bloquea_la_interfaz_mientras_extrae(tmp_path, monkeypatch):
    """Conductual: con una extracción bloqueada, `send()` vuelve enseguida
    (antes se quedaba colgado en `_augment`) y el lock sigue tomado hasta
    que la extracción termina y llega la respuesta."""
    backend = _backend_envio(tmp_path, ['mateo-general-7b-q5_k_m'])
    entro = threading.Event()
    liberar = threading.Event()

    def augment_bloqueado(texto, adjuntos=None):
        entro.set()
        assert liberar.wait(timeout=10), 'el test no liberó la extracción'
        return texto

    backend._augment = augment_bloqueado
    monkeypatch.setattr(webstudio, 'build_context', lambda *a, **k: [])
    hilo = threading.Thread(
        target=lambda: backend.send('hola', 'mateo-general-7b-q5_k_m'),
        daemon=True)
    hilo.start()
    assert entro.wait(timeout=10), 'la extracción no arrancó en el hilo'
    hilo.join(timeout=5)
    assert not hilo.is_alive(), (
        'send() se quedó bloqueado en la extracción (hilo de interfaz)')
    assert backend.lock.locked(), (
        'el lock debe seguir tomado mientras se extrae')
    liberar.set()
    assert _esperar(
        lambda: len(backend._guardados) >= 2
        and backend._guardados[-1][0] == 'assistant'), (
        'la respuesta no llegó tras liberar la extracción')
    assert backend.lock.locked() is False, 'el lock debe liberarse al terminar'


def test_send_usa_la_foto_de_adjuntos_en_el_hilo(tmp_path, monkeypatch):
    """Los adjuntos se consumen en `send()` (la lista queda vacía al
    volver) pero el hilo de generación recibe la foto: el documento
    adjunto llega al contexto aunque `self.attachments` ya esté vacía."""
    backend = _backend_envio(tmp_path, ['mateo-general-7b-q5_k_m'])
    doc = _docx(tmp_path, parrafos=['El proyecto MATEO es un asistente local.'])
    backend.attachments = [doc]
    vistos = []
    contextos = []

    def augment_con_foto(texto, adjuntos=None):
        vistos.append(list(adjuntos or []))
        return texto + ' [con adjuntos: asistente local]'

    backend._augment = augment_con_foto

    def contexto_falso(*a, **k):
        contextos.append(a)
        return []

    monkeypatch.setattr(webstudio, 'build_context', contexto_falso)
    backend.send('¿qué dice?', 'mateo-general-7b-q5_k_m')
    assert backend.attachments == [], 'los adjuntos se consumen al enviar'
    assert _esperar(lambda: len(backend._guardados) >= 2), (
        'la respuesta no llegó')
    assert vistos == [[doc]], 'el hilo no recibió la foto de adjuntos'
    assert contextos and '[con adjuntos: asistente local]' in contextos[0][3], (
        'el texto aumentado no llegó al contexto')


def test_send_con_fallo_en_extraccion_avisa_y_libera_el_lock(tmp_path, monkeypatch):
    """Si `_augment` falla dentro del hilo, se emite `failed`, el lock se
    libera y el mensaje del usuario queda guardado (ya se guardó en
    `send()`, antes de extraer)."""
    backend = _backend_envio(tmp_path, ['mateo-general-7b-q5_k_m'])
    fallos = []
    backend.failed = SimpleNamespace(emit=fallos.append)

    def augment_roto(texto, adjuntos=None):
        raise RuntimeError('el PDF está roto')

    backend._augment = augment_roto
    monkeypatch.setattr(webstudio, 'build_context', lambda *a, **k: [])
    backend.send('hola', 'mateo-general-7b-q5_k_m')
    assert _esperar(lambda: bool(fallos)), 'el fallo de extracción no llegó'
    assert 'No se pudo preparar la petición' in fallos[0]
    assert backend.lock.locked() is False, 'el lock debe liberarse al fallar'
    assert backend._guardados == [('user', 'hola')], (
        'el mensaje del usuario debe quedar guardado')


# ------------------------------------------------ hallazgo 2: límites DOCX
def test_extract_docx_corta_durante_la_lectura(tmp_path):
    """DOCX real de 500 párrafos, tope de 1.000 caracteres: el texto mide
    justo el tope y el centinela del último párrafo no aparece."""
    idx = KnowledgeIndex(path=':memory:')
    parrafos = [f'Parrafo {i} ' + 'palabra ' * 20 for i in range(499)]
    parrafos.append('SENTINELAFINAL ' + 'palabra ' * 20)
    ruta = _docx(tmp_path, parrafos=parrafos)
    texto = idx.extract(ruta, max_chars=1000)
    assert len(texto) == 1000
    assert 'Parrafo 0' in texto
    assert 'SENTINELAFINAL' not in texto
    idx.close()


def test_extract_docx_deja_de_iterar_parrafos_al_llegar_al_tope(tmp_path, monkeypatch):
    """Con un `Document` falso que cuenta los párrafos iterados, extraer
    100 caracteres de un DOCX de 5.000 párrafos solo itera 2: el corte es
    durante la lectura, no un `join` entero recortado después."""
    idx = KnowledgeIndex(path=':memory:')
    ruta = _docx(tmp_path)

    class ParrafoFalso:
        def __init__(self, texto):
            self.text = texto

    class ParrafosContados:
        def __init__(self, total):
            self._total = total
            self.iterados = 0

        def __iter__(self):
            for _ in range(self._total):
                self.iterados += 1
                yield ParrafoFalso('palabra ' * 10)  # ~80 caracteres

        def __len__(self):
            return self._total

    parrafos = ParrafosContados(5000)

    class DocumentoFalso:
        def __init__(self, *a, **k):
            self.paragraphs = parrafos

    monkeypatch.setattr('docx.Document', DocumentoFalso)
    texto = idx.extract(ruta, max_chars=100)
    assert len(texto) == 100
    assert parrafos.iterados == 2, (
        f'se iteraron {parrafos.iterados} párrafos para 100 caracteres')
    idx.close()


def test_extract_docx_respeta_el_tope_de_parrafos(tmp_path, monkeypatch):
    """Sin `max_chars`, el tope estructural manda: de 30.000 párrafos
    falsos solo se leen `MAX_PARRAFOS_DOCX`."""
    idx = KnowledgeIndex(path=':memory:')
    ruta = _docx(tmp_path)

    class ParrafoFalso:
        def __init__(self):
            self.text = 'x'

    class ParrafosContados:
        def __init__(self, total):
            self._total = total
            self.iterados = 0

        def __iter__(self):
            for _ in range(self._total):
                self.iterados += 1
                yield ParrafoFalso()

        def __len__(self):
            return self._total

    parrafos = ParrafosContados(30000)

    class DocumentoFalso:
        def __init__(self, *a, **k):
            self.paragraphs = parrafos

    monkeypatch.setattr('docx.Document', DocumentoFalso)
    texto = idx.extract(ruta)
    assert parrafos.iterados == MAX_PARRAFOS_DOCX
    assert texto.count('x') == MAX_PARRAFOS_DOCX
    idx.close()


# ------------------------------------------------ hallazgo 2: límites XLSX
def test_extract_xlsx_corta_durante_la_lectura(tmp_path):
    """XLSX real de 3.000 filas, tope de 500 caracteres: el texto mide
    justo el tope y el centinela de la última fila no aparece."""
    idx = KnowledgeIndex(path=':memory:')
    filas = [(f'Fila {i}', 'palabra ' * 10) for i in range(2999)]
    filas.append(('SENTINELAFINAL', 'palabra ' * 10))
    ruta = _xlsx(tmp_path, filas=filas)
    texto = idx.extract(ruta, max_chars=500)
    assert len(texto) == 500
    assert 'Fila 0' in texto
    assert 'SENTINELAFINAL' not in texto
    idx.close()


def test_extract_xlsx_deja_de_iterar_filas_al_llegar_al_tope(tmp_path, monkeypatch):
    """Con un libro falso que cuenta las filas, extraer 100 caracteres de
    una hoja de 5.000 filas solo itera 2 filas, y el libro queda cerrado
    aunque se corte antes de tiempo."""
    idx = KnowledgeIndex(path=':memory:')
    ruta = _xlsx(tmp_path)

    class HojaFalsa:
        title = 'Hoja1'

        def __init__(self, total):
            self._total = total
            self.leidas = 0

        def iter_rows(self, values_only=True):
            for i in range(self._total):
                self.leidas += 1
                yield ('celda ' * 10, i)  # ~60 caracteres por fila

    class LibroFalso:
        def __init__(self, hoja):
            self.worksheets = [hoja]
            self.cerrado = False

        def close(self):
            self.cerrado = True

    hoja = HojaFalsa(5000)
    libro = LibroFalso(hoja)
    monkeypatch.setattr('openpyxl.load_workbook',
                        lambda *a, **k: libro)
    texto = idx.extract(ruta, max_chars=100)
    assert len(texto) == 100
    assert hoja.leidas == 2, (
        f'se leyeron {hoja.leidas} filas para 100 caracteres')
    assert libro.cerrado is True, 'el libro debe cerrarse al cortar'
    idx.close()


def test_extract_xlsx_respeta_el_tope_de_filas_y_cierra_el_libro(tmp_path, monkeypatch):
    """Sin `max_chars`, el tope estructural manda: de 50.000 filas falsas
    solo se leen `MAX_FILAS_XLSX_POR_HOJA`, y el libro se cierra igual."""
    idx = KnowledgeIndex(path=':memory:')
    ruta = _xlsx(tmp_path)

    class HojaFalsa:
        title = 'Hoja1'

        def __init__(self, total):
            self._total = total
            self.leidas = 0

        def iter_rows(self, values_only=True):
            for i in range(self._total):
                self.leidas += 1
                yield ('x', i)

    class LibroFalso:
        def __init__(self, hoja):
            self.worksheets = [hoja]
            self.cerrado = False

        def close(self):
            self.cerrado = True

    hoja = HojaFalsa(50000)
    libro = LibroFalso(hoja)
    monkeypatch.setattr('openpyxl.load_workbook',
                        lambda *a, **k: libro)
    idx.extract(ruta)
    assert hoja.leidas == MAX_FILAS_XLSX_POR_HOJA
    assert libro.cerrado is True
    idx.close()


def test_extract_xlsx_respeta_el_tope_de_hojas(tmp_path):
    """XLSX real de 60 hojas: solo se leen las primeras `MAX_HOJAS_XLSX`."""
    idx = KnowledgeIndex(path=':memory:')
    hojas = [(f'Hoja{i}', [(f'contenido {i}',)]) for i in range(1, 61)]
    ruta = _xlsx(tmp_path, hojas=hojas)
    texto = idx.extract(ruta)
    assert 'HOJA: Hoja50' in texto
    assert 'contenido 50' in texto
    assert 'HOJA: Hoja51' not in texto
    assert 'contenido 60' not in texto
    idx.close()


def test_extract_xlsx_respeta_el_tope_de_columnas(tmp_path):
    """Una fila real de 150 columnas: solo se leen `MAX_COLUMNAS_XLSX`."""
    idx = KnowledgeIndex(path=':memory:')
    ruta = _xlsx(tmp_path, filas=[[f'c{i}' for i in range(150)]])
    texto = idx.extract(ruta)
    assert 'c99' in texto
    assert 'c100' not in texto
    assert texto.count('\t') == MAX_COLUMNAS_XLSX - 1
    idx.close()


def test_extract_xlsx_mantiene_el_formato_del_chat(tmp_path):
    """El formato unificado es el que usaba el chat: cabecera `HOJA:` por
    hoja y columnas separadas por tabulador."""
    idx = KnowledgeIndex(path=':memory:')
    ruta = _xlsx(tmp_path, filas=[('Teclado', 120), ('Raton', 45)])
    texto = idx.extract(ruta)
    assert texto.splitlines()[0].startswith('HOJA: ')
    assert 'Teclado\t120' in texto
    assert 'Raton\t45' in texto
    idx.close()
