"""Pruebas de exportación de chats a PDF, Word y Excel.

Cada formato se verifica de ida y vuelta: se escribe el archivo y se
vuelve a leer con la librería que lo lee (`pypdf`, `python-docx`,
`openpyxl`), comprobando que el título y los mensajes —con acentos—
están dentro. Así un cambio en `services/export.py` que rompa un formato
se caza aquí y no en el PC de Mateo.
"""
from pathlib import Path

import pytest

from services.export import export_chat, export_chat_docx, export_chat_pdf, export_chat_xlsx

MENSAJES = [
    {'role': 'user', 'content': '¿Cómo está el café de la mañana?', 'created': '2026-12-02 10:00'},
    {'role': 'assistant', 'content': 'Está buenísimo, con azúcar y canela. ¡Ánimo, compa!', 'created': '2026-12-02 10:01'},
    {'role': 'user', 'content': 'Haz una lista:\n- pan\n- café\n- azúcar', 'created': '2026-12-02 10:02'},
]
TITULO = 'Charla con acentos: café, niño y pingüino'


def test_pdf_se_crea_y_se_relee_con_titulo_y_mensajes(tmp_path):
    from pypdf import PdfReader

    ruta = export_chat_pdf(TITULO, MENSAJES, tmp_path / 'chat.pdf')
    assert ruta.exists() and ruta.stat().st_size > 0
    texto = '\n'.join((pagina.extract_text() or '') for pagina in PdfReader(str(ruta)).pages)
    assert TITULO in texto
    assert 'café de la mañana' in texto
    assert 'Ánimo, compa!' in texto
    assert 'Tú' in texto and 'MATEO' in texto


def test_docx_se_crea_y_se_relee_con_titulo_y_mensajes(tmp_path):
    from docx import Document

    ruta = export_chat_docx(TITULO, MENSAJES, tmp_path / 'chat.docx')
    assert ruta.exists() and ruta.stat().st_size > 0
    texto = '\n'.join(p.text for p in Document(str(ruta)).paragraphs)
    assert TITULO in texto
    assert 'café de la mañana' in texto
    assert 'pan' in texto and 'azúcar' in texto


def test_xlsx_se_crea_y_se_relee_con_una_fila_por_mensaje(tmp_path):
    from openpyxl import load_workbook

    ruta = export_chat_xlsx(TITULO, MENSAJES, tmp_path / 'chat.xlsx')
    assert ruta.exists() and ruta.stat().st_size > 0
    hoja = load_workbook(str(ruta)).active
    filas = list(hoja.values)
    assert filas[0] == ('Fecha', 'Autor', 'Mensaje')
    assert len(filas) == 1 + len(MENSAJES)
    assert filas[1][1] == 'Tú' and 'café de la mañana' in filas[1][2]
    assert filas[2][1] == 'MATEO' and 'Ánimo, compa!' in filas[2][2]


def test_export_chat_despacha_por_formato(tmp_path):
    for formato in ('pdf', 'docx', 'xlsx'):
        ruta = export_chat(TITULO, MENSAJES, tmp_path / f'chat.{formato}', formato)
        assert ruta.exists() and ruta.stat().st_size > 0
    with pytest.raises(ValueError):
        export_chat(TITULO, MENSAJES, tmp_path / 'chat.txt', 'txt')


def test_chat_sin_mensajes_no_exporta_ni_archivo_vacio(tmp_path):
    """Un chat vacío o con solo un borrador (que no vive en BD, así que aquí
    llega como lista vacía) no produce archivo: se rechaza con un error
    claro en los 3 formatos y por el despachador, sin crear el archivo."""
    for formato, exportador in (
        ('pdf', export_chat_pdf),
        ('docx', export_chat_docx),
        ('xlsx', export_chat_xlsx),
    ):
        ruta = tmp_path / f'vacio.{formato}'
        with pytest.raises(ValueError, match='No hay mensajes para exportar'):
            exportador(TITULO, [], ruta)
        assert not ruta.exists()
        with pytest.raises(ValueError, match='No hay mensajes para exportar'):
            export_chat(TITULO, [], ruta, formato)
        assert not ruta.exists()
    # `None` es lo mismo que vacío: tampoco exporta.
    with pytest.raises(ValueError, match='No hay mensajes para exportar'):
        export_chat_pdf(TITULO, None, tmp_path / 'vacio.pdf')


MENSAJES_CON_SISTEMA = [
    {'role': 'system', 'content': 'Eres MATEO, un asistente local.', 'created': '2026-12-02 09:59'},
    {'role': 'tool', 'content': 'clima: soleado, 24 °C', 'created': '2026-12-02 09:59'},
    {'role': 'user', 'content': '¿Qué tiempo hace?', 'created': '2026-12-02 10:00'},
]


def test_roles_system_y_tool_se_etiquetan_en_espanol_en_pdf(tmp_path):
    from pypdf import PdfReader

    ruta = export_chat_pdf(TITULO, MENSAJES_CON_SISTEMA, tmp_path / 'roles.pdf')
    texto = '\n'.join((p.extract_text() or '') for p in PdfReader(str(ruta)).pages)
    assert 'Sistema' in texto and 'Herramienta' in texto
    assert 'system' not in texto and 'tool' not in texto


def test_roles_system_y_tool_se_etiquetan_en_espanol_en_docx(tmp_path):
    from docx import Document

    ruta = export_chat_docx(TITULO, MENSAJES_CON_SISTEMA, tmp_path / 'roles.docx')
    texto = '\n'.join(p.text for p in Document(str(ruta)).paragraphs)
    assert 'Sistema' in texto and 'Herramienta' in texto
    assert 'system' not in texto and 'tool' not in texto


def test_roles_system_y_tool_se_etiquetan_en_espanol_en_xlsx(tmp_path):
    from openpyxl import load_workbook

    ruta = export_chat_xlsx(TITULO, MENSAJES_CON_SISTEMA, tmp_path / 'roles.xlsx')
    filas = list(load_workbook(str(ruta)).active.values)
    autores = [fila[1] for fila in filas[1:]]
    assert autores == ['Sistema', 'Herramienta', 'Tú']


def test_pdf_conserva_unicode_y_sustituye_solo_lo_que_no_cabe_en_la_fuente(tmp_path):
    """V-12: con la fuente Unicode empaquetada, el PDF ya no tira todo lo
    que no es Latin-1. El emoji 😀 y la ❤ están en DejaVu y se conservan;
    🔥 y el chino no están y se sustituyen por `?`, sin romper nada."""
    from pypdf import PdfReader

    ruta = export_chat_pdf(TITULO, [{'role': 'user', 'content': 'emoji 😀 y ❤, fuego 🔥, chino \u4f60\u597d y café'}], tmp_path / 'emoji.pdf')
    texto = '\n'.join((p.extract_text() or '') for p in PdfReader(str(ruta)).pages)
    assert 'café' in texto
    assert '😀' in texto
    assert '❤' in texto
    assert '🔥' not in texto
    assert '\u4f60' not in texto
    assert '?' in texto


def test_pdf_conserva_griego_y_cirilico(tmp_path):
    """V-12: otros alfabetos que DejaVu sí cubre (griego, cirílico) ya no
    se pierden en el PDF."""
    from pypdf import PdfReader

    ruta = export_chat_pdf(TITULO, [{'role': 'user', 'content': 'Griego: Αλφάβητο. Ruso: Привет мир.'}], tmp_path / 'alfabetos.pdf')
    texto = '\n'.join((p.extract_text() or '') for p in PdfReader(str(ruta)).pages)
    assert 'Αλφάβητο' in texto
    assert 'Привет мир' in texto


def test_menu_exportar_avisa_de_emojis_y_se_desactiva_sin_mensajes():
    """Comprobación estática de `ExportMenu.jsx`: el aviso de emojis es texto
    visible del menú, el botón se desactiva cuando no hay mensajes reales
    (los de BD; el borrador no cuenta) y la llamada al backend se difiere
    para que el menú se cierre antes de abrirse el diálogo "Guardar como"."""
    from pathlib import Path as _Path

    jsx = (_Path(__file__).parent.parent / 'ui' / 'react' / 'src' / 'components' / 'ExportMenu.jsx').read_text(encoding='utf-8')
    # (1.6.1) El aviso ya no dice que el PDF no conserva emojis: con DejaVu
    # (V-12) conserva los comunes (✓ ★ → ❤ 😀) y solo los que la fuente no
    # trae se ven como «?».
    assert 'El PDF conserva acentos' in jsx
    assert 'No hay mensajes para exportar' in jsx
    assert 'mensajesReales' in jsx and 'sinMensajes' in jsx
    assert 'deshabilitado || sinMensajes' in jsx
    assert 'setTimeout' in jsx


# ----------------------------------------------------------------- V-11
MENSAJES_FORMULA = [
    {'role': 'user', 'content': '=2+2', 'created': '2026-12-02 10:00'},
    {'role': 'user', 'content': '+2+2', 'created': '2026-12-02 10:01'},
    {'role': 'user', 'content': '-2+2', 'created': '2026-12-02 10:02'},
    {'role': 'user', 'content': '@SUMA(A1:A2)', 'created': '2026-12-02 10:03'},
    {'role': 'user', 'content': '=cmd|\'/C calc\'!A0', 'created': '2026-12-02 10:04'},
    {'role': 'user', 'content': '  =2+2', 'created': '2026-12-02 10:05'},
    {'role': 'user', 'content': '\t=2+2', 'created': '2026-12-02 10:06'},
    {'role': 'assistant', 'content': '2+2 son 4, sin fórmula.', 'created': '2026-12-02 10:07'},
]


def test_xlsx_neutraliza_formulas_y_las_deja_como_texto(tmp_path):
    """V-11: un mensaje que empiece por `=`, `+`, `-`, `@` o similar no
    puede salir como fórmula de Excel: se neutraliza y la celda queda como
    texto explícito, verificado tras generar."""
    from openpyxl import load_workbook

    ruta = export_chat_xlsx('=Título con igual', MENSAJES_FORMULA, tmp_path / 'formulas.xlsx')
    hoja = load_workbook(str(ruta)).active
    filas = list(hoja.values)
    assert filas[0] == ('Fecha', 'Autor', 'Mensaje')
    for fila in filas[1:]:
        celda = fila[2]
        assert isinstance(celda, str)
        assert not celda.startswith(('=', '+', '-', '@', '|', '%'))
    # Los mensajes peligrosos llevan el apóstrofo de texto; el normal no.
    assert filas[1][2] == "'=2+2"
    assert filas[5][2] == "'=cmd|'/C calc'!A0"
    assert filas[6][2] == "'  =2+2"
    assert filas[8][2] == '2+2 son 4, sin fórmula.'
    # Y el tipo de celda reabierto es texto, nunca fórmula.
    for fila in hoja.iter_rows():
        for celda in fila:
            assert celda.data_type != 'f', f'{celda.coordinate} quedó como fórmula'


def test_para_xlsx_neutraliza_prefijos_peligrosos():
    from services.export import _para_xlsx

    for texto in ('=2+2', '+2', '-2', '@x', '|x', '%x', '  =2', '\t=2'):
        assert _para_xlsx(texto).startswith("'")
    for texto in ('2+2 son 4', 'hola = adiós', ''):
        assert not _para_xlsx(texto).startswith("'")


def test_verificar_xlsx_rechaza_un_archivo_con_formulas(tmp_path):
    """V-11: la verificación tras generar caza una fórmula aunque no haya
    pasado por `_para_xlsx` (p. ej. un cambio futuro que se salte el
    neutralizador): el archivo se borra y no se entrega."""
    from openpyxl import Workbook

    from services.export import _verificar_xlsx_sin_formulas

    ruta = tmp_path / 'con-formula.xlsx'
    libro = Workbook()
    libro.active['A1'] = '=2+2'
    libro.save(ruta)
    with pytest.raises(ValueError, match='fórmula'):
        _verificar_xlsx_sin_formulas(ruta)
    assert not ruta.exists(), 'el archivo con la fórmula no debe quedar'


def test_xlsx_sin_formulas_pasa_la_verificacion(tmp_path):
    from services.export import _verificar_xlsx_sin_formulas

    ruta = export_chat_xlsx(TITULO, MENSAJES, tmp_path / 'chat.xlsx')
    assert _verificar_xlsx_sin_formulas(ruta) > 0


# ----------------------------------------------------------------- V-12
def test_pdf_sin_fuentes_unicode_vuelve_a_helvetica_sin_romper(tmp_path, monkeypatch):
    """V-12: si las fuentes empaquetadas no están (zip incompleto), el PDF
    sigue saliendo con Helvetica y la sustitución Latin-1 de antes."""
    import services.export as export_module

    monkeypatch.setattr(export_module, '_FUENTES_PDF', None)
    from pypdf import PdfReader

    ruta = export_chat_pdf(TITULO, [{'role': 'user', 'content': 'emoji 😀 y café'}], tmp_path / 'respaldo.pdf')
    texto = '\n'.join((p.extract_text() or '') for p in PdfReader(str(ruta)).pages)
    assert 'café' in texto
    assert '?' in texto
    assert '😀' not in texto


def test_pdf_unicode_no_infla_el_archivo(tmp_path):
    """V-12: fpdf2 incrusta solo los glifos usados: un chat normal no debe
    pesar ni de lejos lo que pesan las TTF completas (~1,4 MB)."""
    ruta = export_chat_pdf(TITULO, MENSAJES, tmp_path / 'chat.pdf')
    assert ruta.stat().st_size < 200 * 1024


# ----------------------------------------------------------------- V-13
MENSAJE_MARKDOWN = """# Guía rápida

Texto con **negrita**, *cursiva* y `código en línea`.

- pan
- café
- azúcar

1. primero
2. segundo

```python
print("hola")
```

> Una cita para recordar.

| Origen | Precio |
| ------ | ------ |
| Chiapas | 120 |
| Veracruz | 95 |
"""


def test_docx_conserva_la_estructura_markdown(tmp_path):
    """V-13: encabezados, listas, código, citas y tablas del mensaje llegan
    a Word como estructura, no como párrafos planos."""
    from docx import Document

    ruta = export_chat_docx(TITULO, [{'role': 'assistant', 'content': MENSAJE_MARKDOWN}], tmp_path / 'md.docx')
    doc = Document(str(ruta))
    estilos = [p.style.name for p in doc.paragraphs]
    textos = [p.text for p in doc.paragraphs]
    assert 'Guía rápida' in textos
    assert estilos[textos.index('Guía rápida')].startswith('Heading')
    assert 'List Bullet' in estilos
    assert 'List Number' in estilos
    assert 'Intense Quote' in estilos
    assert any('Una cita para recordar' in t for t in textos)
    # Tabla real con sus celdas, no texto con tuberías.
    assert len(doc.tables) == 1
    tabla = doc.tables[0]
    assert tabla.cell(0, 0).text == 'Origen'
    assert tabla.cell(1, 0).text == 'Chiapas'
    assert tabla.cell(1, 1).text == '120'
    assert not any('|' in t for t in textos), 'la tabla no debe quedar como texto'
    # El bloque de código es monoespaciado y la negrita/código en línea
    # quedan como runs con formato.
    assert any(p.text == 'print("hola")' for p in doc.paragraphs)
    runs_codigo = [r for p in doc.paragraphs for r in p.runs
                   if r.text == 'print("hola")']
    assert runs_codigo and runs_codigo[0].font.name == 'Consolas'
    runs_negrita = [r for p in doc.paragraphs for r in p.runs if r.text == 'negrita']
    assert runs_negrita and runs_negrita[0].bold
    runs_linea = [r for p in doc.paragraphs for r in p.runs if r.text == 'código en línea']
    assert runs_linea and runs_linea[0].font.name == 'Consolas'


def test_docx_informe_con_resumen_markdown(tmp_path):
    """V-13: el resumen del informe (que puede venir con Markdown del
    modelo) también conserva su estructura en Word."""
    from docx import Document

    from services.export import export_report_docx

    informe = {'tema': 'café', 'fecha': '03/12/2026 10:00',
               'redactado_por': 'modelo',
               'resumen': '## Lo esencial\n\nEl **café** crece.\n\n- Chiapas\n- Veracruz',
               'puntos': ['Chiapas concentra la producción.'],
               'fuentes': [{'titulo': 'Artículo', 'url': 'https://uno.example.com',
                            'leida': True, 'lectura': 'completa', 'error': None}]}
    ruta = export_report_docx(informe, tmp_path / 'informe.docx')
    doc = Document(str(ruta))
    textos = [p.text for p in doc.paragraphs]
    assert 'Lo esencial' in textos
    assert any(p.style.name.startswith('Heading') and p.text == 'Lo esencial'
               for p in doc.paragraphs)
    assert 'List Bullet' in [p.style.name for p in doc.paragraphs]
