"""Exportar el contenido de un chat a PDF, Word (.docx) y Excel (.xlsx).

La app ya leía estos tres formatos (con `pypdf`, `python-docx` y `openpyxl`
en `core/tools.py`), pero no los producía. Este módulo cierra ese hueco:
recibe el título del chat y su lista de mensajes (diccionarios con `role`,
`content` y, opcionalmente, `created`) y escribe el archivo en la ruta dada.

Acentos y caracteres en español: los tres formatos se escriben en UTF-8.
El PDF usa DejaVu Sans (fuente Unicode empaquetada en `assets/fonts/`,
licencia Bitstream Vera, ver `assets/fonts/LICENSE-DejaVu.txt`): cubre
latín, griego y cirílico además de los acentos; lo que la fuente no trae
(CJK, la mayoría de emojis) se sustituye por `?` para que la exportación
no falle a mitad del archivo. Si las fuentes no están disponibles (zip
incompleto), se vuelve a la fuente base Helvetica con la misma sustitución
a Latin-1. Word y Excel aceptan el texto tal cual.

Excel: las celdas nunca se escriben como fórmulas. Un mensaje que empiece
por `=`, `+`, `-`, `@`, `|` o `%` (o por espacios y luego uno de esos) se
neutraliza con un apóstrofo inicial y se fuerza el tipo de celda a texto;
después de guardar se reabre el archivo y se verifica que ninguna celda
quedó como fórmula.

Word: el contenido Markdown de los mensajes se convierte por bloques
(encabezados, listas, bloques de código, tablas, citas) en vez de volcar
cada línea como un párrafo plano.
"""
from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

FORMATOS = ('pdf', 'docx', 'xlsx')
ETIQUETAS_ROL = {
    'user': 'Tú',
    'assistant': 'MATEO',
    'system': 'Sistema',
    'tool': 'Herramienta',
}

# Prefijos que Excel interpreta como fórmula (o como DDE/órdenes) al abrir
# una celda: `=`, `+`, `-` y `@` son fórmulas; `|` y `%` son el inicio de
# una orden DDE en las variantes que Excel acepta. OWASP recomienda
# neutralizarlos todos, también cuando vienen tras espacios o tabulaciones.
_PREFIJOS_FORMULA = ('=', '+', '-', '@', '|', '%')


def _exigir_mensajes(mensajes):
    """Un chat sin mensajes reales no se exporta.

    El borrador vive solo en sesión (no en BD) y un chat vacío o con solo
    un borrador producía un archivo con solo el título, que parecía roto.
    `webstudio.py` convierte este ValueError en el aviso
    «No se pudo exportar: ...» y no se crea ningún archivo.
    """
    if not mensajes:
        raise ValueError('No hay mensajes para exportar: el chat está vacío o solo tiene un borrador sin enviar')


def _etiqueta(mensaje):
    """Nombre visible del autor de un mensaje."""
    return ETIQUETAS_ROL.get(mensaje.get('role', ''), str(mensaje.get('role', '')) or 'MATEO')


def _candidatos_fuente(nombre):
    """Dónde puede estar una fuente TTF empaquetada con la app.

    El orden cubre las tres formas de ejecutar MATEO: desde el código
    fuente (la carpeta `assets` está junto a `services`), con PyInstaller
    en un solo archivo (`_MEIPASS`) y con PyInstaller en carpeta (junto al
    ejecutable). Es el mismo patrón que `core/version.py` usa para `VERSION`."""
    yield Path(__file__).resolve().parents[1] / 'assets' / 'fonts' / nombre
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        yield Path(meipass) / 'assets' / 'fonts' / nombre
    if getattr(sys, 'frozen', False):
        yield Path(sys.executable).resolve().parent / 'assets' / 'fonts' / nombre


_FUENTES_PDF = ...  # se resuelve perezosamente: dict o None (sin fuentes)


def _fuentes_pdf():
    """Fuentes Unicode para el PDF: `{'regular', 'bold', 'cmap'}` o None.

    Decisión (V-12): empaquetar DejaVu Sans (regular + negrita, ~1,4 MB en
    el zip, licencia Bitstream Vera) en vez de depender de una fuente del
    sistema Windows: en el PC de Mateo la fuente del sistema no está
    garantizada y el PDF debe salir igual en cualquier equipo. fpdf2
    incrusta solo los glifos usados (subsetting), así que un PDF típico
    sigue pesando decenas de KB, no megabytes. `cmap` es el conjunto de
    caracteres que la fuente trae, para sustituir por `?` solo lo que de
    verdad no cabe (CJK, la mayoría de emojis) en vez de tirar todo lo que
    no es Latin-1. fontTools ya viene con fpdf2: no es una dependencia nueva.
    Si las fuentes no están (zip incompleto) o no se pueden leer, devuelve
    None y el PDF vuelve a Helvetica + Latin-1, como antes."""
    global _FUENTES_PDF
    if _FUENTES_PDF is not ...:
        return _FUENTES_PDF
    _FUENTES_PDF = None
    try:
        regular = next((p for p in _candidatos_fuente('DejaVuSans.ttf') if p.is_file()), None)
        bold = next((p for p in _candidatos_fuente('DejaVuSans-Bold.ttf') if p.is_file()), None)
        if regular is None or bold is None:
            return None
        from fontTools.ttLib import TTFont
        cmap = frozenset(TTFont(str(regular)).getBestCmap())
        _FUENTES_PDF = {'regular': regular, 'bold': bold, 'cmap': cmap}
    except Exception:
        _FUENTES_PDF = None
    return _FUENTES_PDF


def _preparar_pdf():
    """Un FPDF listo para escribir, con su fuente y su cmap.

    Devuelve `(pdf, familia, cmap)`: `familia` es `'DejaVu'` cuando las
    fuentes empaquetadas están disponibles y `'Helvetica'` si no; `cmap`
    es None en ese segundo caso."""
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=20)
    fuentes = _fuentes_pdf()
    if fuentes is not None:
        pdf.add_font('DejaVu', '', str(fuentes['regular']))
        pdf.add_font('DejaVu', 'B', str(fuentes['bold']))
        return pdf, 'DejaVu', fuentes['cmap']
    return pdf, 'Helvetica', None


def _para_pdf(texto, cmap=None):
    """Deja el texto apto para la fuente del PDF.

    Con fuente Unicode (`cmap` dado): pasa todo lo que la fuente trae
    (acentos, ñ, griego, cirílico, algunos símbolos) y sustituye por `?`
    solo lo que no trae (CJK, la mayoría de emojis). Sin fuente Unicode
    (`cmap` None, Helvetica): el comportamiento de antes, Latin-1 con `?`
    fuera de rango. Los saltos de línea y tabulaciones se conservan
    siempre: `multi_cell` los necesita para partir el texto."""
    texto = str(texto or '')
    if cmap is None:
        return texto.encode('latin-1', errors='replace').decode('latin-1')
    return ''.join(ch if ch in '\n\r\t' or ord(ch) in cmap else '?'
                   for ch in texto)


def _para_xlsx(texto):
    """Deja el texto apto para una celda de Excel, sin fórmulas.

    Excel no admite caracteres de control en las celdas: se quitan. Y una
    celda que empiece por `=`, `+`, `-`, `@`, `|` o `%` (también tras
    espacios o tabulaciones) se neutraliza con un apóstrofo inicial: Excel
    lo toma como marcador de texto y no evalúa la celda como fórmula.
    El tipo de celda se fuerza a texto al escribir y se verifica tras
    guardar (`_verificar_xlsx_sin_formulas`)."""
    texto = ''.join(ch for ch in str(texto or '') if ch >= ' ' or ch in ('\n', '\t'))
    if texto.lstrip(' \t')[:1] in _PREFIJOS_FORMULA:
        return "'" + texto
    return texto


def _verificar_xlsx_sin_formulas(ruta):
    """Reabre el XLSX generado y comprueba que ninguna celda sea una fórmula.

    Es la verificación tras generar que pide la auditoría: si algo se coló
    (por ejemplo un título o un nombre de campo que no pasó por
    `_para_xlsx`), el archivo no se entrega: se borra y se lanza el error.
    Devuelve el número de celdas comprobadas."""
    from openpyxl import load_workbook

    libro = load_workbook(ruta)
    comprobadas = 0
    for hoja in libro.worksheets:
        for fila in hoja.iter_rows():
            for celda in fila:
                comprobadas += 1
                if celda.data_type == 'f':
                    ruta.unlink(missing_ok=True)
                    raise ValueError(
                        'La exportación a Excel dejó una fórmula en '
                        f'{hoja.title}!{celda.coordinate}: el archivo no se '
                        'entrega por seguridad.')
    return comprobadas


def export_chat_pdf(titulo, mensajes, ruta):
    """Escribe el chat como PDF. Devuelve la ruta escrita."""
    _exigir_mensajes(mensajes)
    ruta = Path(ruta)
    pdf, familia, cmap = _preparar_pdf()
    pdf.add_page()
    pdf.set_font(familia, 'B', 16)
    # new_x/new_y explícitos: sin ellos multi_cell deja el cursor en el
    # margen derecho y la siguiente llamada no tiene ancho para ni un carácter.
    pdf.multi_cell(0, 9, _para_pdf(titulo or 'Conversación', cmap), new_x='LMARGIN', new_y='NEXT')
    pdf.set_font(familia, '', 10)
    pdf.set_text_color(110, 110, 110)
    pdf.cell(0, 7, _para_pdf('Exportado de MATEO el ' + datetime.now().strftime('%d/%m/%Y %H:%M'), cmap), new_x='LMARGIN', new_y='NEXT')
    pdf.set_text_color(0, 0, 0)
    pdf.ln(4)
    for mensaje in mensajes or []:
        pdf.set_font(familia, 'B', 11)
        creado = mensaje.get('created') or ''
        encabezado = _para_pdf(_etiqueta(mensaje) + (f' · {creado}' if creado else ''), cmap)
        pdf.multi_cell(0, 7, encabezado, new_x='LMARGIN', new_y='NEXT')
        pdf.set_font(familia, '', 11)
        pdf.multi_cell(0, 6, _para_pdf(mensaje.get('content', ''), cmap), new_x='LMARGIN', new_y='NEXT')
        pdf.ln(3)
    pdf.output(str(ruta))
    return ruta


# ------------------------------------------------------- Markdown a Word
def _agregar_runs(parrafo, texto):
    """Runs con el formato en línea de Markdown: **negrita**, *cursiva* y
    `código` (monoespaciada). Lo que no es formato queda como texto normal.
    Sin dependencias nuevas: solo `python-docx`."""
    for parte in re.split(r'(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)', str(texto or '')):
        if not parte:
            continue
        if parte.startswith('**') and parte.endswith('**') and len(parte) > 4:
            parrafo.add_run(parte[2:-2]).bold = True
        elif parte.startswith('*') and parte.endswith('*') and len(parte) > 2:
            parrafo.add_run(parte[1:-1]).italic = True
        elif parte.startswith('`') and parte.endswith('`') and len(parte) > 2:
            run = parrafo.add_run(parte[1:-1])
            run.font.name = 'Consolas'
        else:
            parrafo.add_run(parte)


def _agregar_markdown_a_doc(doc, texto):
    """Añade texto Markdown a un documento de Word, por bloques.

    Encabezados (`#`, `##`, `###`), listas con viñetas y numeradas, bloques
    de código (```, en monoespaciada), citas (`>`) y tablas (`| a | b |`)
    se convierten a su elemento de Word equivalente; el resto son párrafos
    normales con el formato en línea de `_agregar_runs`. Las líneas
    divisorias (`---`) se saltan: no aportan contenido. Lo que no se
    reconoce se conserva como párrafo normal: nunca se pierde texto."""
    from docx.shared import Pt

    lineas = str(texto or '').split('\n')
    i = 0
    while i < len(lineas):
        linea = lineas[i]
        pelada = linea.strip()
        if pelada.startswith('```'):
            bloque = []
            i += 1
            while i < len(lineas) and not lineas[i].strip().startswith('```'):
                bloque.append(lineas[i])
                i += 1
            i += 1  # la línea de cierre, si la hay
            for linea_codigo in bloque:
                parrafo = doc.add_paragraph()
                run = parrafo.add_run(linea_codigo if linea_codigo else ' ')
                run.font.name = 'Consolas'
                run.font.size = Pt(9)
                parrafo.paragraph_format.space_after = Pt(0)
                parrafo.paragraph_format.space_before = Pt(0)
            continue
        encabezado = re.match(r'^(#{1,3})\s+(.*)', pelada)
        if encabezado:
            doc.add_heading(encabezado.group(2).strip(), level=len(encabezado.group(1)))
            i += 1
            continue
        if pelada.startswith('|'):
            filas = []
            while i < len(lineas) and lineas[i].strip().startswith('|'):
                filas.append([c.strip() for c in lineas[i].strip().strip('|').split('|')])
                i += 1
            # La fila separadora (|---|---|) no es contenido.
            filas = [f for f in filas
                     if not all(c and set(c) <= set('-: ') for c in f)]
            if filas:
                tabla = doc.add_table(rows=len(filas),
                                      cols=max(len(f) for f in filas))
                tabla.style = 'Table Grid'
                for ri, fila in enumerate(filas):
                    for ci, celda in enumerate(fila):
                        if ci >= len(tabla.rows[ri].cells):
                            continue
                        celda_docx = tabla.rows[ri].cells[ci]
                        celda_docx.text = ''
                        _agregar_runs(celda_docx.paragraphs[0], celda)
                        if ri == 0:
                            for run in celda_docx.paragraphs[0].runs:
                                run.bold = True
            continue
        viñeta = re.match(r'^\s*[-*•]\s+(.*)', linea)
        if viñeta:
            _agregar_runs(doc.add_paragraph(style='List Bullet'), viñeta.group(1))
            i += 1
            continue
        numerada = re.match(r'^\s*\d+[.)]\s+(.*)', linea)
        if numerada:
            _agregar_runs(doc.add_paragraph(style='List Number'), numerada.group(1))
            i += 1
            continue
        cita = re.match(r'^\s*>\s?(.*)', linea)
        if cita:
            _agregar_runs(doc.add_paragraph(style='Intense Quote'), cita.group(1))
            i += 1
            continue
        if re.match(r'^([-*_])(\s*\1){2,}\s*$', pelada):
            i += 1  # línea divisoria: no es contenido
            continue
        if pelada:
            _agregar_runs(doc.add_paragraph(), linea)
        i += 1


def export_chat_docx(titulo, mensajes, ruta):
    """Escribe el chat como documento de Word (.docx). Devuelve la ruta escrita."""
    from docx import Document

    _exigir_mensajes(mensajes)
    ruta = Path(ruta)
    doc = Document()
    doc.add_heading(titulo or 'Conversación', level=1)
    doc.add_paragraph('Exportado de MATEO el ' + datetime.now().strftime('%d/%m/%Y %H:%M'))
    for mensaje in mensajes or []:
        creado = mensaje.get('created') or ''
        encabezado = _etiqueta(mensaje) + (f' · {creado}' if creado else '')
        parrafo = doc.add_paragraph()
        parrafo.add_run(encabezado).bold = True
        _agregar_markdown_a_doc(doc, mensaje.get('content', ''))
    doc.save(str(ruta))
    return ruta


def export_chat_xlsx(titulo, mensajes, ruta):
    """Escribe el chat como hoja de Excel (.xlsx). Devuelve la ruta escrita.

    Una fila por mensaje: fecha, autor y contenido. El título del chat queda
    como nombre de la hoja (recortado a los 31 caracteres que permite Excel).
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    _exigir_mensajes(mensajes)
    ruta = Path(ruta)
    libro = Workbook()
    hoja = libro.active
    # Excel prohíbe []:*?/\ en el nombre de la hoja y lo limita a 31 caracteres.
    nombre_hoja = ''.join('-' if ch in '[]:*?/\\' else ch for ch in (titulo or 'Conversación'))[:31] or 'Conversación'
    hoja.title = nombre_hoja
    hoja.append(['Fecha', 'Autor', 'Mensaje'])
    for celda in hoja[1]:
        celda.font = Font(bold=True)
    for mensaje in mensajes or []:
        hoja.append([
            _para_xlsx(mensaje.get('created', '')),
            _para_xlsx(_etiqueta(mensaje)),
            _para_xlsx(mensaje.get('content', '')),
        ])
    # Todas las celdas son texto, aunque su contenido empiece por `=` o
    # similar (eso ya lo neutraliza `_para_xlsx` con el apóstrofo): se fuerza
    # el tipo para que ni openpyxl ni Excel las tomen por fórmulas.
    for fila in hoja.iter_rows():
        for celda in fila:
            if isinstance(celda.value, str):
                celda.data_type = 's'
    for fila in hoja.iter_rows(min_row=2):
        fila[2].alignment = Alignment(wrap_text=True, vertical='top')
    hoja.column_dimensions['A'].width = 20
    hoja.column_dimensions['B'].width = 12
    hoja.column_dimensions['C'].width = 100
    hoja.freeze_panes = 'A2'
    libro.save(str(ruta))
    # Verificación tras generar: reabrir y comprobar que ninguna celda quedó
    # como fórmula (incluidos título y nombres de campo, que también pasan
    # por `_para_xlsx`). Si algo se coló, el archivo se borra y se avisa.
    _verificar_xlsx_sin_formulas(ruta)
    return ruta


_EXPORTADORES = {
    'pdf': export_chat_pdf,
    'docx': export_chat_docx,
    'xlsx': export_chat_xlsx,
}


def export_chat(titulo, mensajes, ruta, formato):
    """Despacha al exportador del formato pedido (`pdf`, `docx` o `xlsx`)."""
    formato = str(formato).lower().lstrip('.')
    try:
        exportador = _EXPORTADORES[formato]
    except KeyError:
        raise ValueError(f'Formato no soportado: {formato!r} (usa pdf, docx o xlsx)') from None
    return exportador(titulo, mensajes, ruta)


# ------------------------------------------------- informes de investigación
# [1.6.0 investigar] Guardar el informe de «Investigar a fondo» en
# Markdown, PDF o Word. El informe es el diccionario que devuelve
# `services.research.investigar`: `tema`, `resumen`, `puntos`, `fuentes`,
# `redactado_por` y `fecha`. El Markdown sale de `a_markdown` (el mismo
# texto que se muestra en la página Investigar); PDF y Word reusan los
# ayudantes de arriba (`_para_pdf` con la fuente Unicode, `_para_xlsx` y
# `_agregar_markdown_a_doc`) y la misma estructura de secciones.

def _titulo_reporte(reporte):
    """Título del informe a partir de su tema."""
    tema = str((reporte or {}).get('tema') or 'Investigación').strip()
    return f'Investigación: {tema}'


def _nota_redaccion(reporte):
    """Cómo se redactó el informe, para ponerlo bajo el título."""
    if (reporte or {}).get('redactado_por') == 'modelo':
        modo = 'redactado por el modelo local'
    else:
        modo = ('resumen extractivo (sin modelo instalado: se tomaron las '
                'frases más relevantes de las fuentes)')
    fecha = (reporte or {}).get('fecha') or ''
    return f'Investigado el {fecha} · {modo}' if fecha else modo


def export_report_md(reporte, ruta):
    """Escribe el informe como Markdown. Devuelve la ruta escrita."""
    from services.research import a_markdown

    if not reporte:
        raise ValueError('No hay ningún informe para exportar.')
    ruta = Path(ruta)
    ruta.write_text(a_markdown(reporte), encoding='utf-8')
    return ruta


def export_report_pdf(reporte, ruta):
    """Escribe el informe como PDF. Devuelve la ruta escrita."""
    if not reporte:
        raise ValueError('No hay ningún informe para exportar.')
    ruta = Path(ruta)
    pdf, familia, cmap = _preparar_pdf()
    pdf.add_page()
    pdf.set_font(familia, 'B', 16)
    pdf.multi_cell(0, 9, _para_pdf(_titulo_reporte(reporte), cmap), new_x='LMARGIN', new_y='NEXT')
    pdf.set_font(familia, '', 10)
    pdf.set_text_color(110, 110, 110)
    pdf.multi_cell(0, 6, _para_pdf(_nota_redaccion(reporte), cmap), new_x='LMARGIN', new_y='NEXT')
    pdf.set_text_color(0, 0, 0)
    pdf.ln(4)
    pdf.set_font(familia, 'B', 13)
    pdf.multi_cell(0, 8, _para_pdf('Resumen', cmap), new_x='LMARGIN', new_y='NEXT')
    pdf.set_font(familia, '', 11)
    pdf.multi_cell(0, 6, _para_pdf(reporte.get('resumen', ''), cmap), new_x='LMARGIN', new_y='NEXT')
    pdf.ln(3)
    pdf.set_font(familia, 'B', 13)
    pdf.multi_cell(0, 8, _para_pdf('Puntos clave', cmap), new_x='LMARGIN', new_y='NEXT')
    pdf.set_font(familia, '', 11)
    for punto in reporte.get('puntos', []):
        pdf.multi_cell(0, 6, _para_pdf('· ' + str(punto), cmap), new_x='LMARGIN', new_y='NEXT')
    pdf.ln(3)
    pdf.set_font(familia, 'B', 13)
    pdf.multi_cell(0, 8, _para_pdf('Fuentes', cmap), new_x='LMARGIN', new_y='NEXT')
    pdf.set_font(familia, '', 11)
    for indice, fuente in enumerate(reporte.get('fuentes', []), 1):
        titulo = fuente.get('titulo') or fuente.get('url', '')
        linea = f'{indice}. {titulo}\n   {fuente.get("url", "")}'
        if not fuente.get('leida'):
            linea += f'\n   (no se pudo leer: {fuente.get("error", "")})'
        elif fuente.get('lectura') == 'parcial':
            linea += '\n   (lectura parcial: parte del contenido parece generarse con JavaScript)'
        pdf.multi_cell(0, 6, _para_pdf(linea, cmap), new_x='LMARGIN', new_y='NEXT')
    pdf.output(str(ruta))
    return ruta


def export_report_docx(reporte, ruta):
    """Escribe el informe como documento de Word (.docx). Devuelve la ruta escrita."""
    from docx import Document

    if not reporte:
        raise ValueError('No hay ningún informe para exportar.')
    ruta = Path(ruta)
    doc = Document()
    doc.add_heading(_titulo_reporte(reporte), level=1)
    doc.add_paragraph(_nota_redaccion(reporte))
    doc.add_heading('Resumen', level=2)
    _agregar_markdown_a_doc(doc, reporte.get('resumen', ''))
    doc.add_heading('Puntos clave', level=2)
    for punto in reporte.get('puntos', []):
        doc.add_paragraph(str(punto), style='List Bullet')
    doc.add_heading('Fuentes', level=2)
    for indice, fuente in enumerate(reporte.get('fuentes', []), 1):
        titulo = fuente.get('titulo') or fuente.get('url', '')
        linea = f'{indice}. {titulo} — {fuente.get("url", "")}'
        if not fuente.get('leida'):
            linea += f' (no se pudo leer: {fuente.get("error", "")})'
        elif fuente.get('lectura') == 'parcial':
            linea += ' (lectura parcial: parte del contenido parece generarse con JavaScript)'
        doc.add_paragraph(linea)
    doc.save(str(ruta))
    return ruta


_EXPORTADORES_REPORTE = {
    'md': export_report_md,
    'pdf': export_report_pdf,
    'docx': export_report_docx,
}


def export_report(reporte, ruta, formato):
    """Despacha al exportador de informes del formato pedido (`md`, `pdf` o `docx`)."""
    formato = str(formato).lower().lstrip('.')
    try:
        exportador = _EXPORTADORES_REPORTE[formato]
    except KeyError:
        raise ValueError(f'Formato no soportado: {formato!r} (usa md, pdf o docx)') from None
    return exportador(reporte, ruta)

