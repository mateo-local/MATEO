"""H9 (1.6.3): la extracción de PDF corre en un proceso hijo con límite
de tiempo REAL.

Antes el tope de 30 s se comprobaba solo antes de cada página: una sola
página patológica podía dejar `extract_text()` bloqueado mucho más de
30 s. Ahora el padre espera con `poll(tiempo_max_s)` y mata al hijo si
no responde. Los tests usan PDFs reales (fpdf2) y un `PdfReader` falso
que duerme en `extract_text`: bajo `fork` (POSIX) el mock del padre
llega al hijo, que es justo lo que se comprueba —el hijo hereda el
proceso— y el aborto se mide contra el presupuesto, no contra el sueño.
"""
import multiprocessing
import time
from pathlib import Path

import pytest

from core.knowledge_index import DocumentoDemasiadoGrandeError, KnowledgeIndex
from core.limites import MAX_PAGINAS_PDF
from services.adjuntos import AdjuntoError, leer_documento


def _pdf(tmp_path, nombre, paginas):
    """PDF real con una página por elemento de `paginas`."""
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


def test_extract_pdf_normal_devuelve_el_mismo_texto_que_antes(tmp_path):
    """Un PDF normal se extrae igual que antes: byte a byte el mismo
    texto que leyendo directamente con pypdf en este proceso."""
    from pypdf import PdfReader

    ruta = _pdf(tmp_path, 'normal.pdf',
                ['Primera pagina de prueba.', 'Segunda pagina de prueba.',
                 'Tercera pagina de prueba.'])
    esperado = '\n'.join((p.extract_text() or '')
                         for p in PdfReader(str(ruta)).pages)
    idx = KnowledgeIndex(path=':memory:')
    try:
        assert idx.extract(ruta) == esperado
    finally:
        idx.close()


def test_extract_pdf_muchas_paginas_se_rechaza_en_el_hijo(tmp_path):
    """El tope de 200 páginas se mantiene: lo comprueba el hijo antes de
    extraer, y el error llega al padre con su clase y mensaje de antes."""
    ruta = _pdf(tmp_path, 'muchas.pdf',
                [f'Pagina {i} con poco texto.'
                 for i in range(MAX_PAGINAS_PDF + 1)])
    idx = KnowledgeIndex(path=':memory:')
    try:
        with pytest.raises(DocumentoDemasiadoGrandeError, match='páginas'):
            idx.extract(ruta)
        with pytest.raises(AdjuntoError, match='páginas'):
            leer_documento(ruta)
    finally:
        idx.close()


def test_extract_pdf_pagina_lenta_se_aborta_dentro_del_presupuesto(
        tmp_path, monkeypatch):
    """Una página cuyo `extract_text` duerme 10 s: con presupuesto de 2 s
    la extracción se aborta con error de tiempo agotado, sin esperar a
    que la página termine, sin dejar procesos hijo vivos y con la
    maquinaria sana para el siguiente PDF."""
    class PaginaLenta:
        def extract_text(self):
            time.sleep(10)
            return 'esto nunca llega'

    class LectorLento:
        def __init__(self, ruta):
            self.pages = [PaginaLenta()]

    ruta = _pdf(tmp_path, 'pequeno.pdf', ['Texto corto de prueba.'])
    monkeypatch.setattr('pypdf.PdfReader', LectorLento)
    idx = KnowledgeIndex(path=':memory:')
    try:
        inicio = time.monotonic()
        with pytest.raises(DocumentoDemasiadoGrandeError, match='segundos'):
            idx.extract(ruta, tiempo_max_s=2)
        duracion = time.monotonic() - inicio
        assert duracion < 8, (
            f'la extracción tardó {duracion:.1f} s pese al tope de 2 s')
        assert multiprocessing.active_children() == [], (
            'quedó un proceso hijo vivo tras el timeout')
        # La maquinaria sigue sana tras el aborto: con el lector real, el
        # mismo PDF se lee bien.
        monkeypatch.undo()
        assert 'Texto corto' in idx.extract(ruta)
        assert multiprocessing.active_children() == []
    finally:
        idx.close()


def test_extract_pdf_hijo_muerto_sin_responder_da_error_claro(
        tmp_path, monkeypatch):
    """Si el lector muere en el hijo sin responder (aquí, saliendo del
    proceso), el padre no cuelga esperando: lanza un error claro."""
    import os

    class LectorMortal:
        def __init__(self, ruta):
            os._exit(3)

    ruta = _pdf(tmp_path, 'pequeno.pdf', ['Texto corto de prueba.'])
    monkeypatch.setattr('pypdf.PdfReader', LectorMortal)
    idx = KnowledgeIndex(path=':memory:')
    try:
        inicio = time.monotonic()
        with pytest.raises(ValueError, match='interrumpió'):
            idx.extract(ruta, tiempo_max_s=10)
        assert time.monotonic() - inicio < 8
        assert multiprocessing.active_children() == []
    finally:
        idx.close()
