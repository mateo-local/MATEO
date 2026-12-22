"""Límites compartidos de la app: una sola fuente de verdad.

Antes cada módulo escribía sus propios números a mano (12 MB por archivo
en `services/adjuntos.py` y otra vez en `ui/webstudio.py`, 30 MB y 5
archivos solo en la interfaz): si un límite cambiaba en un sitio y no en
el otro, un archivo pasaba por un lado y se rechazaba por el otro. Ahora
todos importan de aquí.

Sin dependencias: este módulo no importa nada de la app, así que lo puede
importar cualquiera (`core`, `services` o `ui`) sin ciclos.
"""
from __future__ import annotations

# ------------------------------------------------------------ adjuntos (chat)
# Tamaño máximo de UN archivo adjunto (audio, documento, imagen o texto).
# Lo aplican `services/adjuntos.py` (transcribir/resumir) y `ui/webstudio.py`
# (adjuntar en el chat): un adjunto no debe poder colar un archivo mayor por
# una vía que por la otra.
MAX_ADJUNTO_BYTES = 12 * 1024 * 1024
# Tamaño máximo del CONJUNTO de adjuntos de un mensaje.
MAX_ADJUNTOS_BYTES_TOTAL = 30 * 1024 * 1024
# Cuántos archivos se pueden adjuntar a un mismo mensaje.
MAX_ADJUNTOS = 5
# Cuántas imágenes (para el modelo de visión) caben en un mismo mensaje.
# Es menor que MAX_ADJUNTOS porque `_image_message` solo manda 4.
MAX_IMAGENES_ADJUNTAS = 4

# ------------------------------------------------- ZIP: docx/xlsx (zip-bomb)
# Un .docx/.xlsx es un ZIP: el tamaño del archivo comprimido no dice nada
# de lo que ocupa descomprimido. Estos topes los comprueba
# `core/knowledge_index.py` (y con él `services/adjuntos.py`) ANTES de
# abrir el documento, leyendo solo el directorio central del ZIP.
# 64 MB descomprimidos es generoso para un documento legítimo (un .docx de
# 12 MB con texto e imágenes rara vez pasa de 30-40 MB) y a la vez acota lo
# que `python-docx`/`openpyxl` pueden llegar a meter en memoria.
MAX_ZIP_DESCOMPRIMIDO_BYTES = 64 * 1024 * 1024
# Entradas máximas en el ZIP: un .docx/.xlsx normal trae entre 10 y 30
# (documento, estilos, imágenes...). 1.000 deja margen de sobra y frena los
# ZIP con miles de entradas diminutas pensados para agotar recursos.
MAX_ZIP_ENTRADAS = 1000

# ------------------------------------------------- PDF: extracción de texto
# Un PDF no es un ZIP: la protección de arriba no lo cubre, y `pypdf` no
# tiene tope propio. Sin estos límites, un PDF fabricado a mano (miles de
# páginas, o páginas con texto gigantesco) se extraía entero en memoria
# antes de que nadie lo truncara (`core/knowledge_index.py:extract` hacía
# `'\n'.join(...)` sobre TODAS las páginas y `services/adjuntos.py` solo
# recortaba después). Los dos topes se aplican DURANTE la lectura, página
# a página, y el de caracteres corta en cuanto se alcanza.
# 200 páginas es generoso para un documento adjunto al chat o guardado en
# conocimiento (con ~2.000 caracteres por página, el tope de 200.000
# caracteres de `services/adjuntos.py` se alcanza antes, hacia la página
# 100); el tope de páginas solo muerde en PDFs raros con muchísimas
# páginas de poco texto, que son justo los que agotan CPU sin aportar
# contenido. Un PDF con más páginas se rechaza con mensaje claro, no se
# lee a medias en silencio.
MAX_PAGINAS_PDF = 200
# Tiempo máximo de extracción de un PDF (segundos). Es el tercer freno,
# para páginas patológicas que tardan mucho en extraerse aunque haya
# pocas: pasado ese tiempo se rechaza el documento. 30 s es generoso (un
# PDF normal de 200 páginas se extrae en pocos segundos).
MAX_SEGUNDOS_EXTRACCION_PDF = 30

# ------------------------------------------------- Audio WAV: remuestreo
# Un WAV se lee entero en memoria antes de remuestrearlo a 16 kHz para
# whisper.cpp. El tamaño de archivo (12 MB) no acota la duración: un WAV
# de 12 MB a 8 kHz 8 bits mono dura 25 minutos, y uno a 192 kHz dura poco
# más de un minuto pero trae decenas de millones de muestras. Estos dos
# topes se comprueban en la CABECERA, antes de leer ni un frame, y acotan
# las dos dimensiones a la vez: 10 minutos es más que suficiente para
# transcribir un audio de chat, y 30 millones de muestras mono (120 MB
# como `array('f')`, mucho más como lista de flotantes de Python) es el
# máximo que el remuestreo llega a tener en memoria.
MAX_AUDIO_DURACION_SEGUNDOS = 600
MAX_AUDIO_MUESTRAS = 30_000_000
