"""Adjuntos de audio y documentos en el chat — [1.6.0 adjuntos].

Dos capacidades que faltaban en el chat:

1. **Audio subido**: adjuntar un archivo de audio (wav, mp3, ogg, m4a, flac,
   opus) y transcribirlo con el Whisper local que ya usa el dictado por
   micrófono (`services/voice.py`). El audio se deja listo a 16 kHz mono
   antes de llamar a whisper.cpp: los WAV se convierten con la biblioteca
   estándar (sin ffmpeg ni dependencias nuevas), los mp3 los lee whisper.cpp
   directamente y el resto de formatos se convierten con ffmpeg si está
   instalado. Si el modelo de voz no está instalado, el error es el mismo
   `VoiceModelNotInstalled` del dictado, con la ayuda de instalación.

2. **Documento subido**: adjuntar un PDF, Word (.docx), Excel (.xlsx) o TXT
   (y el resto de texto plano que ya se adjuntaba) y resumirlo. La lectura
   reutiliza `KnowledgeIndex.extract` (`core/knowledge_index.py`), la misma
   que usa el conocimiento local. Con modelo instalado, el resumen lo hace el
   modelo local; sin modelo, hay un resumen extractivo de respaldo
   (`resumen_extractivo`) que no inventa nada: solo reordena frases del
   propio documento. Para preguntar sobre el contenido no hace falta nada
   nuevo: el documento sigue adjunto y `_augment` ya lo mete en el contexto.

Todo en este módulo es lógica pura (sin Qt): se puede probar sin abrir la
interfaz y sin ningún modelo. La parte de interfaz vive en los slots
`transcribeAttachment` / `summarizeAttachment` de `ui/webstudio.py`.
"""
from __future__ import annotations

import math
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from array import array
from operator import mul
from pathlib import Path
from core import proceso

# Límites de adjuntos centralizados (12 MB por archivo, 30 MB en total,
# 5 archivos, 4 imágenes): los mismos que usa `ui/webstudio.py` al adjuntar
# en el chat. `MAX_ADJUNTO_BYTES` se reexporta para no romper a quien lo
# importaba de aquí. Los topes de duración/muestras del WAV (N-03) también
# viven en `core/limites.py`: se comprueban en la cabecera del WAV, antes
# de leer ni un frame.
from core.limites import (MAX_ADJUNTO_BYTES, MAX_AUDIO_DURACION_SEGUNDOS,
                          MAX_AUDIO_MUESTRAS)
from services.voice import transcribe

# Cuánto texto se lee de un documento como máximo. Un PDF de 200.000
# caracteres ya es un libro corto; por encima se trunca y se avisa, en vez
# de meter medio millón de caracteres en el contexto del modelo.
MAX_TEXTO_DOCUMENTO = 200_000
# Cuánto texto del documento se le pasa al modelo para resumir. 12.000
# caracteres son ~3.000 tokens: cabe en el contexto (8192) dejando sitio
# para el resumen sin recortar la respuesta.
MAX_TEXTO_PARA_MODELO = 12_000
# Frases del resumen extractivo de respaldo (sin modelo).
MAX_FRASES_RESUMEN = 6

AUDIO_SUFFIXES = {'.wav', '.mp3', '.ogg', '.m4a', '.flac', '.opus'}
DOCUMENTO_SUFFIXES = {'.pdf', '.docx', '.xlsx', '.txt'}
# Texto plano que ya se adjuntaba al chat: también se puede resumir, porque
# se lee con `read_text` igual que un TXT.
TEXTO_SUFFIXES = {'.txt', '.md', '.markdown', '.py', '.js', '.jsx', '.ts', '.tsx',
                  '.html', '.htm', '.css', '.json', '.yaml', '.yml', '.toml', '.ini',
                  '.log', '.csv', '.tsv', '.java', '.c', '.cpp', '.h', '.hpp', '.go',
                  '.rs', '.cs', '.php', '.sql', '.sh', '.bat', '.ps1', '.xml'}
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'}
RESUMIBLE_SUFFIXES = DOCUMENTO_SUFFIXES | TEXTO_SUFFIXES

# Palabras que no aportan nada al puntuar frases para el resumen extractivo.
_STOPWORDS_RESUMEN = {
    'que', 'para', 'por', 'con', 'del', 'las', 'los', 'una', 'uno', 'unos',
    'unas', 'como', 'este', 'esta', 'estos', 'estas', 'pero', 'más', 'muy',
    'sin', 'sobre', 'entre', 'cuando', 'donde', 'también', 'the', 'and',
    'for', 'with', 'this', 'that',
}


class AdjuntoError(ValueError):
    """Un adjunto no se puede usar (formato, tamaño, vacío o corrupto).

    Es `ValueError` y no `RuntimeError` a propósito: el mensaje ya es el
    texto que se enseña al usuario, sin traceback ni tecnicismos. La
    interfaz lo captura y lo muestra tal cual.
    """


def clasificar_adjunto(path):
    """Tipo de adjunto según su extensión: 'audio', 'documento', 'texto',
    'imagen' o 'no_soportado'. Es lo que la interfaz usa para decidir qué
    botón enseñar (Transcribir / Resumir / ninguno)."""
    sufijo = Path(path).suffix.lower()
    if sufijo in AUDIO_SUFFIXES:
        return 'audio'
    if sufijo in DOCUMENTO_SUFFIXES:
        return 'documento'
    if sufijo in TEXTO_SUFFIXES:
        return 'texto'
    if sufijo in IMAGE_SUFFIXES:
        return 'imagen'
    return 'no_soportado'


def es_audio(path):
    return clasificar_adjunto(path) == 'audio'


def es_resumible(path):
    return clasificar_adjunto(path) in ('documento', 'texto')


# --------------------------------------------------------------- documentos
def leer_documento(path, max_chars=MAX_TEXTO_DOCUMENTO):
    """Lee el texto de un documento (PDF, Word, Excel, TXT y texto plano).

    Reutiliza `KnowledgeIndex.extract`: la misma lectura que el índice de
    conocimiento local, para que un documento se lea igual adjunto al chat
    que guardado en conocimiento. Devuelve el texto, truncado a `max_chars`
    con aviso si era más largo.

    Errores con mensaje claro, sin traceback: archivo que no existe,
    formato no soportado, demasiado grande, vacío (o PDF escaneado sin
    texto) y archivo corrupto o con formato no válido.
    """
    path = Path(path)
    if not path.is_file():
        raise AdjuntoError('El archivo no existe o ya no está en esa ruta.')
    sufijo = path.suffix.lower()
    if sufijo not in RESUMIBLE_SUFFIXES:
        raise AdjuntoError(
            f'«{path.name}» no es un documento que se pueda leer. '
            'Formatos admitidos: PDF, Word (.docx), Excel (.xlsx) y TXT.')
    try:
        size = path.stat().st_size
    except OSError:
        raise AdjuntoError('No se pudo leer el archivo.')
    if size > MAX_ADJUNTO_BYTES:
        raise AdjuntoError(
            f'«{path.name}» supera el tamaño máximo por archivo '
            f'({MAX_ADJUNTO_BYTES // (1024 * 1024)} MB).')
    if size == 0:
        raise AdjuntoError(f'«{path.name}» está vacío.')
    # (A-14) Texto plano: se lee desde el descriptor abierto, como máximo
    # `MAX_ADJUNTO_BYTES + 1` bytes para detectar el exceso, en vez de
    # fiarse del `stat()` previo y leer después sin tope: si el archivo
    # crece entre ambas operaciones, el límite inicial quedaba obsoleto.
    # Los binarios (PDF/DOCX/XLSX) siguen limitados por `stat()` aquí y
    # por los topes internos de `KnowledgeIndex.extract` durante la
    # lectura.
    crudo_texto = None
    if sufijo in TEXTO_SUFFIXES:
        try:
            with open(path, 'rb') as handle:
                crudo_texto = handle.read(MAX_ADJUNTO_BYTES + 1)
        except OSError:
            raise AdjuntoError('No se pudo leer el archivo.')
        if len(crudo_texto) > MAX_ADJUNTO_BYTES:
            raise AdjuntoError(
                f'«{path.name}» supera el tamaño máximo por archivo '
                f'({MAX_ADJUNTO_BYTES // (1024 * 1024)} MB).')
        if not crudo_texto:
            raise AdjuntoError(f'«{path.name}» está vacío.')
    try:
        if sufijo in TEXTO_SUFFIXES:
            texto = crudo_texto.decode('utf-8', errors='replace')
        else:
            from core.knowledge_index import (ArchivoZipInseguroError,
                                              DocumentoDemasiadoGrandeError,
                                              KnowledgeIndex)
            try:
                # N-02: el tope de caracteres se pasa a `extract`, que en
                # PDF corta DURANTE la lectura (página a página) en vez de
                # extraer el documento entero y recortar después.
                texto = KnowledgeIndex().extract(path, max_chars=max_chars)
            except (ArchivoZipInseguroError, DocumentoDemasiadoGrandeError) as exc:
                # Bomba de descompresión, ZIP anómalo o PDF que supera los
                # límites de extracción: el mensaje ya es claro y no es un
                # «corrupto» genérico.
                raise AdjuntoError(str(exc))
    except AdjuntoError:
        raise
    except Exception:
        raise AdjuntoError(
            f'No se pudo leer «{path.name}»: el archivo está corrupto o '
            'tiene un formato no válido.')
    texto = (texto or '')
    # PDF, DOCX y XLSX: `extract` ya cortó en `max_chars` DURANTE la
    # lectura (página a página / párrafo a párrafo / fila a fila), así
    # que si el texto llega al límite se avisó aunque el recorte dejara
    # el texto justo en el tope (el total real no se conoce: las
    # páginas, párrafos y filas que sobran ni se leyeron). [1.6.5,
    # agente C: en DOCX/XLSX el recorte ya no es posterior, como decía
    # antes este comentario.]
    llego_al_limite_extract = (sufijo not in TEXTO_SUFFIXES
                               and len(texto) >= max_chars)
    texto = texto.strip()
    if not texto:
        raise AdjuntoError(
            f'«{path.name}» no tiene texto que leer. Si es un PDF escaneado '
            '(una foto de las páginas), hace falta pasarlo por OCR antes.')
    if len(texto) > max_chars:
        total = len(texto)
        texto = (texto[:max_chars] +
                 f'\n\n[… documento truncado: se leyeron los primeros '
                 f'{max_chars} caracteres de {total}.]')
    elif llego_al_limite_extract:
        texto += (f'\n\n[… documento truncado: se leyeron los primeros '
                  f'{max_chars} caracteres (límite alcanzado; el documento '
                  f'continúa).]')
    return texto


def _frases(texto):
    """Parte el texto en frases por punto, exclamación, interrogación o salto
    de línea. Las frases de menos de 3 palabras no resumen nada y se
    descartan (títulos sueltos, pies de página)."""
    partes = re.split(r'(?<=[.!?])\s+|\n+', texto)
    return [p.strip() for p in partes if len(p.split()) >= 3]


def resumen_extractivo(texto, max_frases=MAX_FRASES_RESUMEN):
    """Resumen sin modelo: elige las frases más representativas del texto.

    Puntúa cada frase por la frecuencia de sus palabras (sin stopwords) en
    todo el documento y se queda con las mejores, en su orden original. No
    inventa nada: cada frase del resumen está tal cual en el documento. Es
    el respaldo cuando no hay modelo instalado; con modelo, el resumen lo
    hace el modelo y esto no se usa.
    """
    texto = (texto or '').strip()
    if not texto:
        return ''
    frases = _frases(texto)
    if not frases:
        return texto[:600]
    palabras = re.findall(r'[\wáéíóúüñ]{3,}', texto.lower())
    frecuencia = {}
    for palabra in palabras:
        if palabra in _STOPWORDS_RESUMEN:
            continue
        frecuencia[palabra] = frecuencia.get(palabra, 0) + 1
    puntuadas = []
    for indice, frase in enumerate(frases):
        puntos = sum(frecuencia.get(p, 0)
                     for p in re.findall(r'[\wáéíóúüñ]{3,}', frase.lower()))
        # Las frases larguísimas acumulan puntos solo por tener más palabras:
        # se normaliza por la raíz de su longitud para que no ganen siempre.
        puntos /= math.sqrt(len(frase.split()))
        puntuadas.append((puntos, indice, frase))
    elegidas = sorted(puntuadas, reverse=True)[:max(1, int(max_frases))]
    elegidas.sort(key=lambda item: item[1])
    return ' '.join(frase for _, _, frase in elegidas)


def construir_prompt_resumen(nombre, texto):
    """Mensajes para que el modelo local resuma el documento.

    El texto se limita a `MAX_TEXTO_PARA_MODELO` caracteres: el documento
    completo ya lo leyó `leer_documento`, pero al modelo solo le cabe una
    parte en el contexto. Si se recorta, se le dice para que no invente lo
    que no vio.
    """
    recortado = texto[:MAX_TEXTO_PARA_MODELO]
    aviso = ''
    if len(texto) > MAX_TEXTO_PARA_MODELO:
        aviso = (f'\n\n(Nota: el documento es más largo; solo ves los primeros '
                 f'{MAX_TEXTO_PARA_MODELO} caracteres. Resume lo que ves y '
                 f'di que es un resumen parcial.)')
    return [
        {'role': 'system',
         'content': 'Resume el documento en español, en 5-8 frases claras, '
                    'sin añadir nada que no esté en el texto. Si el documento '
                    'tiene partes (capítulos, secciones), menciona las '
                    'principales.'},
        {'role': 'user',
         'content': f'Documento «{nombre}»:\n\n{recortado}{aviso}'},
    ]


# -------------------------------------------------------------------- audio
# Cuántos frames se leen de cada vez del WAV. 65.536 frames son ~1,5 s a
# 44,1 kHz: bloques pequeños para que la lectura nunca tenga el archivo
# entero en bytes crudos además de las muestras ya decodificadas.
_BLOQUE_FRAMES_WAV = 65536


def _decodificar_bloque_wav(crudo, ancho, canales):
    """Decodifica un bloque de bytes PCM a muestras mono flotantes (-1..1).

    Devuelve un `array('f')`: 4 bytes por muestra, frente a los ~28 bytes
    de un flotante de Python en una lista (más 8 bytes de puntero por
    elemento). Para 8/16/32 bits se usa el `array` de la biblioteca
    estándar; el 24 bits no tiene tipo de array y se decodifica muestra a
    muestra, pero el resultado sigue siendo compacto. Si hay varios
    canales, se mezclan a mono por frame."""
    if ancho == 1:  # 8 bits, sin signo
        valores = array('f', ((b - 128) / 128.0 for b in crudo))
    elif ancho == 2:
        enteros = array('h')
        enteros.frombytes(crudo[:len(crudo) // 2 * 2])
        if sys.byteorder != 'little':
            enteros.byteswap()
        valores = array('f', (v / 32768.0 for v in enteros))
    elif ancho == 3:  # 24 bits, little-endian
        valores = array('f', (int.from_bytes(crudo[i:i + 3], 'little', signed=True) / 8388608.0
                              for i in range(0, len(crudo) - 2, 3)))
    else:  # ancho == 4
        enteros = array('i')
        enteros.frombytes(crudo[:len(crudo) // 4 * 4])
        if sys.byteorder != 'little':
            enteros.byteswap()
        valores = array('f', (v / 2147483648.0 for v in enteros))
    if canales == 1:
        return valores
    # A mono: media de los canales, frame a frame.
    n_frames = len(valores) // canales
    return array('f', (sum(valores[i * canales:(i + 1) * canales]) / canales
                       for i in range(n_frames)))


def _cabecera_wav_validada(handle):
    """Valida la cabecera de un WAV ya abierto y devuelve
    `(canales, ancho_bytes, rate, frames)`.

    Los topes (N-03) se comprueban AQUÍ, antes de leer ni un frame: la
    cabecera ya dice cuántos frames trae y a qué frecuencia, así que la
    duración y el número de muestras se frenan sin leer nada —también
    frena cabeceras forjadas que declaran millones de frames con pocos
    bytes reales—. La usan `_leer_muestras_wav` y el generador por
    bloques `_iterar_bloques_wav_16k`, para que el mismo límite se aplique
    por los dos caminos con los mismos mensajes."""
    canales = handle.getnchannels()
    ancho = handle.getsampwidth()
    rate = handle.getframerate()
    frames = handle.getnframes()
    if canales < 1:
        raise AdjuntoError('El WAV no trae ningún canal de audio.')
    if ancho not in (1, 2, 3, 4):
        raise AdjuntoError('El WAV tiene un formato de muestra no admitido.')
    if rate <= 0:
        raise AdjuntoError('El audio tiene una frecuencia no válida.')
    if frames == 0:
        raise AdjuntoError('El audio está vacío: no tiene sonido que transcribir.')
    duracion = frames / rate
    if duracion > MAX_AUDIO_DURACION_SEGUNDOS:
        raise AdjuntoError(
            f'El audio dura {duracion / 60:.0f} minutos (máximo '
            f'{MAX_AUDIO_DURACION_SEGUNDOS // 60}): demasiado largo '
            'para transcribirlo. Recórtalo y adjúntalo por partes.')
    if frames > MAX_AUDIO_MUESTRAS:
        raise AdjuntoError(
            f'El audio trae más de {MAX_AUDIO_MUESTRAS:,} muestras '
            '(máximo admitido): demasiado grande para procesarlo '
            'con seguridad.')
    return canales, ancho, rate, frames


def _leer_muestras_wav(ruta):
    """Lee un WAV PCM y devuelve (muestras_mono_float, sample_rate).

    Las muestras son un `array('f')` mono, no una lista de flotantes de
    Python: antes, `readframes()` leía el audio entero y lo convertía en
    listas de enteros y luego de flotantes, así que 12 MB de audio se
    volvían cientos de MB de objetos (un flotante de Python ocupa ~28
    bytes, un `array('f')` 4). Ahora se lee por bloques y cada bloque se
    decodifica y mezcla a mono antes de leer el siguiente, así que en
    memoria solo viven los arrays compactos.

    Límites ANTES de leer (N-03): la cabecera del WAV ya dice cuántos
    frames trae y a qué frecuencia, así que la duración y el número de
    muestras se comprueban sin leer ni un frame —también frena cabeceras
    forjadas que declaran millones de frames con pocos bytes reales—.
    Soporta 8/16/24/32 bits y cualquier número de canales (se mezclan a
    mono). Un WAV comprimido (p. ej. MP3 dentro de un .wav) no es PCM y
    `wave` lo rechaza: eso se convierte en `AdjuntoError` con mensaje claro,
    no en un traceback.

    Esta función sigue existiendo para quien necesite las muestras en
    memoria (las pruebas y el remuestreo sobre arrays); el camino de
    transcribir un WAV (`preparar_audio_para_transcribir`) ya no pasa por
    ella: usa `_iterar_bloques_wav_16k`, que lee, remuestrea y escribe por
    bloques sin acumular el audio completo (P4, 1.6.4)."""
    try:
        with wave.open(str(ruta), 'rb') as handle:
            canales, ancho, rate, frames = _cabecera_wav_validada(handle)
            muestras = array('f')
            while True:
                crudo = handle.readframes(_BLOQUE_FRAMES_WAV)
                if not crudo:
                    break
                muestras.extend(_decodificar_bloque_wav(crudo, ancho, canales))
    except AdjuntoError:
        raise
    except (wave.Error, EOFError, OSError):
        raise AdjuntoError(
            'El archivo de audio está corrupto o no es un WAV válido. '
            'Prueba a convertirlo a WAV o MP3.')
    if not muestras:
        raise AdjuntoError('El audio está vacío: no tiene sonido que transcribir.')
    return muestras, rate


# Remuestreo a 16 kHz con antialiasing (filtro FIR polifásico).
#
# Decisión: implementación propia en la biblioteca estándar, sin scipy ni
# numpy. scipy (~40 MB) y numpy (~15 MB) inflarían el zip de MATEO solo
# para convertir la voz antes de whisper.cpp, y el remuestreo que se
# necesita aquí es de un solo destino fijo (16 kHz). La alternativa
# barata —interpolación lineal, lo que había antes— no filtra nada: un tono
# de 12 kHz a 44,1 kHz se aliasaba a 4 kHz con casi toda su amplitud
# (RMS 0,557 de 0,707) y llegaba así a whisper.
#
# El filtro es un sinc con ventana Blackman y corte en el Nyquist de
# salida (0,5/ratio) o de entrada (0,5 al subir de frecuencia), con
# 32 coeficientes por muestra de salida y 256 fases precalculadas
# (cuantizar la fase evita evaluar el sinc por muestra). Medido en este
# equipo: un tono de 12 kHz baja de RMS 0,557 (lineal) a 0,002, un tono
# de 440 Hz pasa intacto (RMS 0,707 → 0,707, frecuencia medida 439 Hz) y
# el peor caso (12 MB a 44,1 kHz estéreo, ~85 s) tarda ~3 s.
_REMUESTREO_TAPS = 32
_REMUESTREO_FASES = 256
_TABLAS_CACHE = {}


def _tablas_polifase(ratio, fases=_REMUESTREO_FASES, taps=_REMUESTREO_TAPS):
    """Coeficientes del filtro, una tabla por fase fraccionaria.

    Cada tabla suma 1 (ganancia unidad en continua) y su corte es el
    Nyquist de salida cuando se baja de frecuencia, o el de entrada
    cuando se sube: nunca entra en la salida lo que está por encima del
    Nyquist de destino."""
    fc = 0.5 / max(1.0, ratio) * 0.95
    tablas = []
    for fase in range(fases):
        frac = fase / fases
        coefs = []
        for k in range(taps):
            t = (k - (taps - 1) / 2.0) - frac
            x = 2 * fc * t
            sinc = 1.0 if abs(x) < 1e-9 else math.sin(math.pi * x) / (math.pi * x)
            u = t / (taps / 2.0)
            if abs(u) > 1:
                ventana = 0.0
            else:
                ventana = (0.42 - 0.5 * math.cos(math.pi * (u + 1))
                           + 0.08 * math.cos(2 * math.pi * (u + 1)))
            coefs.append(2 * fc * sinc * ventana)
        total = sum(coefs)
        tablas.append([c / total for c in coefs])
    return tablas


# Cuántas muestras de salida produce cada bloque de `_remuestrear_a_16k`
# y de `_iterar_bloques_wav_16k` (H10, 1.6.3). 4.096 muestras son 0,256 s a
# 16 kHz. Por bloque, la ventana de entrada necesaria es de ~4.096 * ratio
# muestras más los 32 taps de solapamiento del filtro: a 44,1 kHz son
# ~11.300 muestras (~45 KB), y en el peor caso admitido (192 kHz → ratio
# 12) ~49.200 muestras (~197 KB). Lo bastante grande para que el coste por
# bloque (construir la ventana) sea despreciable frente al bucle por
# muestra, y lo bastante pequeño para que la memoria de trabajo del
# remuestreo sea proporcional al bloque y no al audio completo. La salida
# completa sigue siendo el valor de retorno de `_remuestrear_a_16k` (esa
# función trabaja sobre arrays en memoria, por diseño); el camino de
# extremo a extremo ya no pasa por ella (ver P4, 1.6.4, en su docstring).
_BLOQUE_SALIDA_REMUESTREO = 4096


def _remuestrear_a_16k(muestras, rate_origen):
    """Remuestrea a 16 kHz con filtro antialiasing (sinc + Blackman).

    Sustituye a la interpolación lineal: antes de bajar de frecuencia, el
    filtro quita lo que está por encima de 8 kHz, así que no se aliasa
    dentro de la banda de voz que ve whisper.cpp. Los bordes se rellenan
    repitiendo la primera y última muestra para no perder el inicio ni el
    final del audio.

    El resultado conserva el contenedor de la entrada: si entran las
    muestras como `array('f')` (lo que devuelve `_leer_muestras_wav`),
    sale un `array('f')` compacto y nunca se construye una lista gigante
    de flotantes de Python; si entra una lista, sale una lista (las
    pruebas y el resto del código que pasa listas no cambian de
    comportamiento).

    Remuestreo por bloques (H10, 1.6.3): antes se construía una copia
    acolchada COMPLETA de la entrada (`extendidas`, un `array('f')` del
    tamaño del audio entero) y se recorría en un solo bucle. Ahora la
    salida se produce en bloques de `_BLOQUE_SALIDA_REMUESTREO` muestras
    y por bloque solo se materializa la ventana de entrada que ese bloque
    necesita —el tramo de entrada cubierto por el bloque más los 32 taps
    de solapamiento del filtro, con los bordes acolchados repitiendo la
    primera/última muestra igual que antes—. La memoria de trabajo es
    proporcional al bloque, no al audio: en el peor caso admitido
    (192 kHz → ratio 12) la ventana es de ~49.200 muestras (~197 KB).
    La salida muestra a muestra es la misma que la del algoritmo
    monolítico (mismas tablas, mismo orden de suma por muestra): el test
    `test_adjuntos_163_h10_bloques.py` compara ambas muestra por muestra.

    Límite honesto de ESTA función (no del camino completo): la entrada y
    la salida completas siguen existiendo como `array('f')` porque así lo
    exige su firma —trabaja sobre muestras ya en memoria—. El streaming
    de extremo a extremo (leer WAV → remuestrear → escribir, sin acumular
    la entrada ni la salida) ya existe y es lo que usa
    `preparar_audio_para_transcribir` desde 1.6.4 (P4):
    `_iterar_bloques_wav_16k` + `_convertir_wav_a_16k_streaming`, con el
    mismo filtro, las mismas tablas y el mismo orden de suma por muestra,
    así que el PCM que escriben es byte a byte el mismo que el del camino
    viejo (lo demuestra `tests/test_adjuntos_164_p4_streaming.py`)."""
    if rate_origen == 16000:
        if isinstance(muestras, array):
            return array('f', muestras)
        return list(muestras)
    if rate_origen <= 0 or not muestras:
        raise AdjuntoError('El audio tiene una frecuencia no válida.')
    ratio = rate_origen / 16000
    tablas = _TABLAS_CACHE.get(ratio)
    if tablas is None:
        tablas = _tablas_polifase(ratio)
        _TABLAS_CACHE[ratio] = tablas
    n_out = max(1, int(round(len(muestras) * 16000 / rate_origen)))
    taps = _REMUESTREO_TAPS
    fases = _REMUESTREO_FASES
    medio = taps // 2
    n_in = len(muestras)
    es_array = isinstance(muestras, array)
    salida = array('f') if es_array else []
    for i0 in range(0, n_out, _BLOQUE_SALIDA_REMUESTREO):
        i1 = min(n_out, i0 + _BLOQUE_SALIDA_REMUESTREO)
        # Ventana acolchada que este bloque necesita, en coordenadas de
        # entrada (sin acolchar): del primer tap de la primera salida del
        # bloque al último tap de la última salida. Los índices fuera de
        # [0, n_in) se rellenan con la muestra del borde, igual que hacía
        # la copia acolchada completa de antes.
        base_primero = int(i0 * ratio)
        base_ultimo = int((i1 - 1) * ratio)
        lo = base_primero - medio
        hi = base_ultimo + taps - medio
        if es_array:
            ventana = array('f')
            if lo < 0:
                ventana.extend(array('f', [muestras[0]] * (-lo)))
            ventana.extend(muestras[max(lo, 0):min(hi, n_in)])
            if hi > n_in:
                ventana.extend(array('f', [muestras[-1]] * (hi - n_in)))
            bloque = array('f')
        else:
            ventana = []
            if lo < 0:
                ventana.extend([muestras[0]] * (-lo))
            ventana.extend(muestras[max(lo, 0):min(hi, n_in)])
            if hi > n_in:
                ventana.extend([muestras[-1]] * (hi - n_in))
            bloque = []
        for i in range(i0, i1):
            pos = i * ratio
            base = int(pos)
            tabla = tablas[min(fases - 1, int((pos - base) * fases))]
            inicio = base - base_primero
            bloque.append(sum(map(mul, tabla, ventana[inicio:inicio + taps])))
        salida.extend(bloque)
    return salida


# ------------------------------------------------- remuestreo por streaming
# P4 (MEDIA, 1.6.4): el remuestreo por bloques de H10 quitó la copia
# acolchada completa, pero la entrada completa seguía acumulándose en
# `_leer_muestras_wav`, la salida completa en `_remuestrear_a_16k` y el
# PCM completo en `_escribir_wav_16k`, que además lo escribía en una sola
# operación. El camino de transcribir un WAV ya no pasa por esas tres
# funciones: `_iterar_bloques_wav_16k` lee el WAV por bloques, conserva
# solo el solapamiento que el filtro necesita entre bloques, remuestrea
# cada bloque con las mismas tablas y el mismo orden de suma por muestra
# que `_remuestrear_a_16k`, y `_convertir_wav_a_16k_streaming` escribe
# cada bloque convertido directamente al archivo de salida. En ningún
# momento viven en memoria la entrada ni la salida completas: el búfer
# es una lectura de `_BLOQUE_FRAMES_WAV` frames como máximo más la
# ventana del bloque actual (~197 KB en el peor caso, 192 kHz), más un
# bloque de salida (4.096 muestras, 16 KB) y su PCM (8 KB).


def _iterar_bloques_wav_16k(ruta):
    """Generador: lee un WAV por bloques y produce bloques de muestras
    mono a 16 kHz (`array('f')`, cada uno de
    `_BLOQUE_SALIDA_REMUESTREO` muestras como máximo), sin acumular la
    entrada ni la salida completas.

    La cabecera se valida antes de leer nada (`_cabecera_wav_validada`:
    mismos topes de 600 s y 30 M de muestras, mismos mensajes, que
    `_leer_muestras_wav`). Cada bloque de salida se calcula con la misma
    ventana de entrada que `_remuestrear_a_16k` —el tramo cubierto por el
    bloque más los 32 taps de solapamiento, con los bordes acolchados
    repitiendo la primera/última muestra— y con el mismo orden de suma
    por muestra, así que el audio que produce es el mismo (los tests lo
    comparan byte a byte en PCM contra el camino viejo). Entre bloques
    solo se conserva el solapamiento: lo que el siguiente bloque ya no
    necesita se descarta del búfer.

    A 16 kHz no se filtra nada (igual que `_remuestrear_a_16k`, que ahí
    devuelve la entrada tal cual): solo se decodifica y se mezcla a mono
    por bloques.

    WAV truncado (la cabecera declara más frames de los que trae el
    archivo): las salidas se calculan sobre los frames que hay de verdad
    —igual que hacía el camino viejo, que remuestreaba lo que `_leer`
    había llegado a leer—. Las salidas cuya ventana queda fuera de los
    datos leídos no se emiten hasta llegar al final del archivo, que es
    cuando se conoce el total real y la última muestra para el acolchado.
    """
    try:
        handle = wave.open(str(ruta), 'rb')
    except (wave.Error, EOFError, OSError):
        raise AdjuntoError(
            'El archivo de audio está corrupto o no es un WAV válido. '
            'Prueba a convertirlo a WAV o MP3.')
    with handle:
        canales, ancho, rate, frames_declarados = _cabecera_wav_validada(handle)
        if rate == 16000:
            total = 0
            while True:
                crudo = handle.readframes(_BLOQUE_SALIDA_REMUESTREO)
                if not crudo:
                    break
                bloque = _decodificar_bloque_wav(crudo, ancho, canales)
                total += len(bloque)
                yield bloque
            if total == 0:
                raise AdjuntoError(
                    'El audio está vacío: no tiene sonido que transcribir.')
            return
        ratio = rate / 16000
        tablas = _TABLAS_CACHE.get(ratio)
        if tablas is None:
            tablas = _tablas_polifase(ratio)
            _TABLAS_CACHE[ratio] = tablas
        taps = _REMUESTREO_TAPS
        fases = _REMUESTREO_FASES
        medio = taps // 2
        n_out_declarado = max(1, int(round(frames_declarados * 16000 / rate)))
        buf = array('f')
        buf_inicio = 0  # índice absoluto (en muestras mono) de `buf[0]`
        eof = False
        primera = None  # primera muestra del audio, para el acolchado

        def asegurar(hasta):
            """Lee del WAV hasta que el búfer cubra el índice `hasta`
            (exclusivo) o se acabe el archivo."""
            nonlocal eof, primera
            while not eof and buf_inicio + len(buf) < hasta:
                falta = hasta - (buf_inicio + len(buf))
                crudo = handle.readframes(min(falta, _BLOQUE_FRAMES_WAV))
                if not crudo:
                    eof = True
                    break
                trozo = _decodificar_bloque_wav(crudo, ancho, canales)
                if primera is None and trozo:
                    primera = trozo[0]
                buf.extend(trozo)

        i0 = 0
        while i0 < n_out_declarado:
            i1 = min(n_out_declarado, i0 + _BLOQUE_SALIDA_REMUESTREO)
            base_primero = int(i0 * ratio)
            base_ultimo = int((i1 - 1) * ratio)
            lo = base_primero - medio
            hi = base_ultimo + taps - medio
            asegurar(hi)
            if eof:
                n_in = buf_inicio + len(buf)
                if n_in == 0:
                    raise AdjuntoError(
                        'El audio está vacío: no tiene sonido que transcribir.')
                n_out = max(1, int(round(n_in * 16000 / rate)))
                if i0 >= n_out:
                    break
                if i1 > n_out:
                    i1 = n_out
                    base_ultimo = int((i1 - 1) * ratio)
                    hi = base_ultimo + taps - medio
            # Ventana de entrada de este bloque: ventana[0] corresponde
            # al índice absoluto `lo`, igual que en `_remuestrear_a_16k`.
            # Lo que queda fuera de [0, n_in) se acolcha con la primera /
            # última muestra; lo que queda fuera del búfer solo puede
            # pasar al llegar al final del archivo.
            ventana = array('f')
            if lo < 0:
                ventana.extend(array('f', [primera] * (-lo)))
            fin_buf = buf_inicio + len(buf)
            inicio_ventana = max(lo, buf_inicio)
            fin_ventana = min(hi, fin_buf)
            if fin_ventana > inicio_ventana:
                ventana.extend(
                    buf[inicio_ventana - buf_inicio:fin_ventana - buf_inicio])
            if hi > fin_buf:
                ventana.extend(array('f', [buf[-1]] * (hi - fin_buf)))
            bloque = array('f')
            for i in range(i0, i1):
                pos = i * ratio
                base = int(pos)
                tabla = tablas[min(fases - 1, int((pos - base) * fases))]
                inicio = base - base_primero
                bloque.append(sum(map(mul, tabla, ventana[inicio:inicio + taps])))
            yield bloque
            # Descarta del búfer lo que el siguiente bloque ya no
            # necesita: solo se conserva el solapamiento del filtro.
            i0 = i1
            siguiente_lo = int(i0 * ratio) - medio
            descartar = max(0, siguiente_lo - buf_inicio)
            if descartar:
                del buf[:descartar]
                buf_inicio += descartar


def _escribir_bloque_pcm_16k(handle, bloque):
    """Escribe un bloque de muestras float (-1..1) como PCM 16 bits en el
    WAV ya abierto: la misma conversión (redondeo + recorte) que
    `_escribir_wav_16k`, pero por bloque y sin acumular el PCM completo."""
    pcm = array('h', (max(-32768, min(32767, int(round(v * 32767))))
                      for v in bloque))
    if sys.byteorder != 'little':
        pcm.byteswap()
    handle.writeframes(pcm.tobytes())


def _convertir_wav_a_16k_streaming(origen, destino):
    """Convierte un WAV a WAV 16 kHz mono 16 bits por streaming y devuelve
    la ruta de destino.

    Lee, remuestrea y escribe bloque a bloque
    (`_iterar_bloques_wav_16k` + `_escribir_bloque_pcm_16k`): el PCM de
    cada bloque se escribe directamente al archivo de salida, sin
    acumular la entrada, la salida ni el PCM completos en memoria. El
    archivo resultante es byte a byte el mismo que escribía el camino
    viejo (`_leer_muestras_wav` + `_remuestrear_a_16k` +
    `_escribir_wav_16k`). El primer bloque se pide antes de abrir el
    destino, para que un WAV vacío o corrupto no deje un archivo a
    medias."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    bloques = _iterar_bloques_wav_16k(origen)
    try:
        primer = next(bloques)
    except StopIteration:
        # No debería pasar: un WAV vacío sube `AdjuntoError` dentro del
        # generador. Si pasara, no se deja un archivo vacío a medias.
        raise AdjuntoError('El audio está vacío: no tiene sonido que transcribir.')
    with wave.open(str(destino), 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        _escribir_bloque_pcm_16k(handle, primer)
        for bloque in bloques:
            _escribir_bloque_pcm_16k(handle, bloque)
    return destino


def _escribir_wav_16k(ruta, muestras):
    """Escribe las muestras (float -1..1) como WAV 16 kHz mono 16 bits, que
    es exactamente lo que pide whisper.cpp. El PCM se construye como
    `array('h')` (2 bytes por muestra) en vez de un `join` de un
    `struct.pack` por muestra: mismo archivo, sin un objeto `bytes`
    temporal por muestra.

    Sigue existiendo para quien ya tenga las muestras en memoria (las
    pruebas); el camino de transcribir un WAV ya no pasa por ella: usa
    `_convertir_wav_a_16k_streaming`, que escribe el PCM bloque a bloque
    sin construirlo entero (P4, 1.6.4)."""
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    pcm = array('h', (max(-32768, min(32767, int(round(v * 32767))))
                      for v in muestras))
    if sys.byteorder != 'little':
        pcm.byteswap()
    with wave.open(str(ruta), 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(pcm.tobytes())
    return ruta


def _convertir_con_ffmpeg(origen, destino):
    """Convierte cualquier audio a WAV 16 kHz mono con ffmpeg, si está
    instalado. Devuelve True si convirtió, False si no hay ffmpeg."""
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        return False
    try:
        resultado = proceso.run(
            [ffmpeg, '-y', '-v', 'error', '-i', str(origen),
             '-ar', '16000', '-ac', '1', str(destino)],
            capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return resultado.returncode == 0 and Path(destino).is_file()


def preparar_audio_para_transcribir(path):
    """Deja un audio listo para whisper.cpp y devuelve `(ruta, es_temporal)`.

    - WAV a 16 kHz mono 16 bits: se pasa tal cual, sin copiar nada.
    - WAV a otra frecuencia / estéreo / 8-24-32 bits: se convierte con la
      biblioteca estándar a un WAV temporal a 16 kHz mono.
    - MP3: whisper.cpp lo lee directamente (minimp3) y remuestrea dentro,
      así que se pasa tal cual.
    - OGG, M4A, FLAC, Opus: se convierten con ffmpeg si está instalado; si
      no hay ffmpeg, error claro diciendo que convierta el audio a WAV o MP3.

    `es_temporal` dice si la ruta devuelta hay que borrarla al terminar (el
    que llama la borra; el original del usuario nunca se toca).
    """
    path = Path(path)
    if not path.is_file():
        raise AdjuntoError('El archivo de audio no existe o ya no está en esa ruta.')
    sufijo = path.suffix.lower()
    if sufijo not in AUDIO_SUFFIXES:
        raise AdjuntoError(
            f'«{path.name}» no es un audio admitido. Formatos: '
            'WAV, MP3, OGG, M4A, FLAC y Opus.')
    try:
        size = path.stat().st_size
    except OSError:
        raise AdjuntoError('No se pudo leer el archivo de audio.')
    if size > MAX_ADJUNTO_BYTES:
        raise AdjuntoError(
            f'«{path.name}» supera el tamaño máximo por archivo '
            f'({MAX_ADJUNTO_BYTES // (1024 * 1024)} MB).')
    if size == 0:
        raise AdjuntoError(f'«{path.name}» está vacío.')
    if sufijo == '.wav':
        # La cabecera se valida (topes de duración/muestras) y se mira si
        # ya es 16 kHz mono 16 bits, sin leer ni una muestra: el paso
        # directo no necesita convertir nada.
        try:
            with wave.open(str(path), 'rb') as handle:
                canales, ancho, rate, _frames = _cabecera_wav_validada(handle)
        except AdjuntoError:
            raise
        except (wave.Error, EOFError, OSError):
            raise AdjuntoError(
                'El archivo de audio está corrupto o no es un WAV válido. '
                'Prueba a convertirlo a WAV o MP3.')
        if rate == 16000 and canales == 1 and ancho == 2:
            return path, False
        destino = Path(tempfile.mkdtemp(prefix='mateo-audio-')) / 'audio-16k.wav'
        return _convertir_wav_a_16k_streaming(path, destino), True
    if sufijo == '.mp3':
        return path, False
    destino = Path(tempfile.mkdtemp(prefix='mateo-audio-')) / 'audio-16k.wav'
    if _convertir_con_ffmpeg(path, destino):
        return destino, True
    raise AdjuntoError(
        f'«{path.name}» es {sufijo[1:].upper()} y en este equipo no hay '
        'ffmpeg para convertirlo. Convierte el audio a WAV o MP3 (por '
        'ejemplo con VLC: Medio → Convertir) y adjúntalo de nuevo.')


def transcribir_audio_subido(path, model_id='tiny', language='es', _runner=None):
    """Transcribe un audio subido con el Whisper local.

    Es el mismo motor que el dictado por micrófono: prepara el audio a
    16 kHz mono (`preparar_audio_para_transcribir`) y llama a
    `services.voice.transcribe`. Si falta el binario o el modelo de voz,
    sube `VoiceModelNotInstalled` con la ayuda de instalación, igual que el
    dictado: la interfaz enseña ese mensaje y el botón de instalar. El WAV
    temporal, si lo hubo, se borra siempre; el archivo del usuario no se
    toca nunca. `_runner` solo existe para las pruebas.
    """
    ruta_lista, es_temporal = preparar_audio_para_transcribir(path)
    try:
        return transcribe(ruta_lista, model_id=model_id, language=language,
                          _runner=_runner)
    finally:
        if es_temporal:
            try:
                ruta_lista.unlink(missing_ok=True)
                ruta_lista.parent.rmdir()
            except OSError:
                pass
