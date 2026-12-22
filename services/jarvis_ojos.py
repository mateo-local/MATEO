"""Los ojos de Jarvis: «¿qué ves?» — lógica pura y testeable.

Cuando Mateo pregunta por su pantalla, Jarvis captura una imagen,
se la pasa al modelo de visión local (Qwen2-VL 7B del catálogo, el
mismo que ya describe imágenes adjuntas en el chat) y responde por
voz. Todo local: la captura se procesa en esta PC, vive en un archivo
temporal dentro del directorio de datos de la app y quien llama debe
borrarla con `borrar_captura` en un `finally`. Nunca va a Imágenes ni
se guarda salvo que Mateo pida una captura expresamente (eso ya lo
hace `core.control_pc.captura_pantalla`, que es otra cosa).

Este módulo no captura por su cuenta salvo en `capturar_temporal`, no
habla con el motor y no importa Qt: detecta la pregunta, prepara el
prompt, comprueba si el modelo de visión está descargado de verdad y
convierte la imagen a data URI (el formato `image_url` que ya usa
`ui/webstudio.py` con los adjuntos).

Detección CONSERVADORA a propósito: un falso positivo significa
capturar la pantalla sin que Mateo lo pidiera, y eso es inaceptable.
Solo frases claras y completas sobre la pantalla («qué ves», «qué hay
en mi pantalla», «qué dice este error», «lee la pantalla»…); «qué ves
en el futuro», «no veo nada» o una pregunta normal devuelven None y
responde el modelo como siempre. Ante la duda, no se mira.

Lectura de texto: no hay OCR local viable sin dependencias nuevas
(la app no trae Pillow ni Tesseract; ver requirements.txt), así que
quien lee es Qwen2-VL sobre la imagen. Lee bien titulares y errores
grandes; el texto pequeño puede no distinguirse, y el prompt le
obliga a decirlo en vez de inventarlo.
"""
from __future__ import annotations

import base64
import re
import uuid
from pathlib import Path

from services.jarvis import detectar_activacion, normalizar

# Tope para la imagen que viaja al motor en base64. Una captura PNG de
# escritorio 1080p/1440p pesa 1-5 MB; 10 MiB deja margen sin mandar
# un adjunto desmedido al llama-server local.
MAX_BYTES_IMAGEN = 10 * 1024 * 1024

# Mismos sufijos de imagen que acepta el chat (ui/webstudio.py).
_MIME_POR_SUFIJO = {
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.webp': 'image/webp',
    '.gif': 'image/gif',
    '.bmp': 'image/bmp',
}

# Firma PNG: la captura temporal es siempre PNG (System.Drawing).
_FIRMA_PNG = b'\x89PNG\r\n\x1a\n'

# ------------------------------------------------------------- detección
# Muletillas que pueden preceder a la pregunta sin cambiar su sentido.
# Se quitan una vez, antes de casar los patrones completos.
_PREFIJOS = re.compile(
    r'^(?:oye|eh|hey|hola|por favor|puedes|podrias|quiero que|'
    r'necesito que|dime|a ver) +')
# «mira mi pantalla y dime qué hay» / «fíjate en la pantalla y…».
_PREFIJO_MIRAR = re.compile(
    r'^(?:mira|fijate|checa|revisa)(?: en)? (?:mi|la|esta) '
    r'(?:pantalla|monitor) y (?:dime )?')
_SALIDA = r'(?:pantalla|monitor)'
# «en mi pantalla» o «en pantalla» a secas.
_EN_SALIDA = r'en (?:(?:mi|la|esta) )?' + _SALIDA
# Imperativo e infinitivo («lee…», «puedes leer…»).
_LEE = r'(?:lee(?:me)?|leer)'
_DESCRIBE = r'(?:describe(?:me)?|describir)'
_COLA = r'(?: ahora(?: mismo)?| ahi| por favor)?$'

_PATRONES_ERROR = (
    # «qué dice este error», «qué dice el mensaje de error»
    r'^que (?:dice|pone) (?:este|ese|el) '
    r'(?:error|mensaje(?: de error)?|aviso|dialogo|cuadro de dialogo)'
    r'(?: ' + _EN_SALIDA + r')?' + _COLA,
    # «qué error es este», «qué error me salió»
    r'^que (?:error|mensaje) (?:es este|es ese|me salio|salio|'
    r'aparecio|hay ' + _EN_SALIDA + r')' + _COLA,
    # «lee el error», «léeme este mensaje de error»
    r'^' + _LEE + r' (?:este|ese|el) (?:error|mensaje(?: de error)?)'
    r'(?: ' + _EN_SALIDA + r')?' + _COLA,
    # «qué significa este error»
    r'^que significa (?:este|ese|el) error' + _COLA,
    # «por qué me salió este error»
    r'^por que (?:me )?(?:salio|sale|aparecio|aparece) '
    r'(?:este|ese|un) error' + _COLA,
)

_PATRONES_LEE = (
    # «lee la pantalla», «léeme mi pantalla», «puedes leer la pantalla»
    r'^' + _LEE + r' (?:mi|la|esta) ' + _SALIDA + _COLA,
    # «lee lo que dice en pantalla», «qué dice en mi pantalla»
    r'^(?:' + _LEE + r' lo que (?:dice|pone|hay)|que (?:dice|pone)) '
    + _EN_SALIDA + _COLA,
    # «qué texto hay en la pantalla», «lee el texto de la pantalla»
    r'^(?:que texto hay en|' + _LEE + r' (?:el|este) texto '
    r'(?:de|en) (?:mi|la|esta)) ' + _SALIDA + _COLA,
)

_PATRONES_DESCRIBE = (
    # «qué ves», «qué ves en mi pantalla», «qué estás viendo ahí»
    r'^que (?:ves|estas viendo)'
    r'(?: ' + _EN_SALIDA + r')?' + _COLA,
    r'^que ves (?:ahi|ahora)$',
    # «qué hay en mi pantalla», «qué se ve en pantalla»
    r'^que (?:hay|se ve|aparece|sale|tengo) ' + _EN_SALIDA + _COLA,
    # «describe mi pantalla», «descríbeme lo que ves»
    r'^' + _DESCRIBE + r' (?:mi|la|esta) (?:' + _SALIDA + r'|ventana)'
    + _COLA,
    r'^' + _DESCRIBE + r' lo que (?:ves|hay ' + _EN_SALIDA + r')'
    + _COLA,
    # «mira mi pantalla» a secas (con «y dime…» lo quita el prefijo)
    r'^mira (?:mi|la|esta) ' + _SALIDA + _COLA,
    # «qué ventana tengo abierta»
    r'^que (?:ventana|programa|aplicacion) (?:tengo|hay) '
    r'(?:abierta|abierto)(?: ' + _EN_SALIDA + r')?' + _COLA,
)

_PATRONES = tuple(
    (tipo, re.compile(patron))
    for tipo, patrones in (('error', _PATRONES_ERROR),
                           ('lee', _PATRONES_LEE),
                           ('describe', _PATRONES_DESCRIBE))
    for patron in patrones)


def detectar_pregunta_visual(texto):
    """Si la frase pide mirar la pantalla, {'tipo', 'pregunta'} con
    tipo 'describe', 'error' o 'lee' y la pregunta original intacta;
    si no, None. Conservador: frase completa y clara o nada (ver la
    cabecera del módulo). Acepta la palabra de activación delante
    («MATEO, qué ves») aunque lo normal es que ya venga quitada."""
    original = str(texto or '').strip()
    if not original:
        return None
    _activado, resto = detectar_activacion(original)
    norm = normalizar(resto)
    norm = _PREFIJO_MIRAR.sub('', norm)
    norm = _PREFIJOS.sub('', norm)
    for tipo, patron in _PATRONES:
        if patron.match(norm):
            return {'tipo': tipo, 'pregunta': original}
    return None


# ---------------------------------------------------------------- prompt
_SISTEMA_COMUN = (
    'Eres Jarvis, el asistente de Mateo. Te paso una captura de su '
    'pantalla tomada ahora mismo. Describe solo lo que se ve en la '
    'imagen: no inventes texto, programas ni datos que no distingas; '
    'si algo no se distingue, dilo tal cual («no se distingue»). '
    'Responde en español, breve y hablado, en dos o tres frases, sin '
    'Markdown ni listas: tu respuesta se lee en voz alta. Si en la '
    'pantalla se ve una contraseña o un código de verificación, no lo '
    'leas: avisa de que hay uno visible y sigue con el resto.')

_INSTRUCCION_POR_TIPO = {
    'describe': (
        'Di qué programa o ventana se ve y qué está pasando en la '
        'pantalla, en lo esencial.'),
    'error': (
        'Lee el mensaje de error tal cual, entre comillas, con su '
        'código si lo hay. Después, solo si se deduce de lo visible, '
        'explica en una frase qué significa; no inventes la causa. '
        'Si no hay ningún error visible, dilo.'),
    'lee': (
        'Lee el texto principal que se ve, tal cual. Si hay mucho '
        'texto, lee el titular y resume el resto en una frase, '
        'diciendo que hay más. No completes palabras que no se '
        'distingan.'),
}


def prompt_visual(tipo, pregunta):
    """{'system', 'user'} para el modelo de visión según el tipo de
    pregunta detectada. La imagen la adjunta quien llama como parte
    `image_url` del mensaje de usuario, igual que los adjuntos del
    chat. Tipo desconocido: ValueError (es un contrato interno, no
    texto del usuario)."""
    if tipo not in _INSTRUCCION_POR_TIPO:
        raise ValueError(f'tipo de pregunta visual desconocido: {tipo!r}')
    pregunta = str(pregunta or '').strip() or '¿Qué ves en mi pantalla?'
    return {
        'system': _SISTEMA_COMUN + ' ' + _INSTRUCCION_POR_TIPO[tipo],
        'user': pregunta,
    }


# ------------------------------------------------------- modelo de visión
def estado_vision(modulo_downloader=None):
    """{'lista', 'modelo', 'mensaje'}: si el modelo de visión está
    descargado de verdad (modelo + proyector mmproj con tamaño
    válido, según `services.downloader.vision_status`) y, si no, el
    mensaje honesto para decir por voz ofreciendo descargarlo desde
    Modelos. Nunca `lista` sin comprobar los dos archivos."""
    if modulo_downloader is None:
        try:
            from services import downloader as modulo_downloader
        except Exception:
            modulo_downloader = None
    if modulo_downloader is None:
        return {'lista': False, 'modelo': None,
                'mensaje': 'No pude comprobar si el modelo de visión '
                           'está descargado, Mateo, así que no miro '
                           'nada por ahora.'}
    try:
        estado = modulo_downloader.vision_status() or {}
        entradas = modulo_downloader.vision_entries() or {}
    except Exception:
        return {'lista': False, 'modelo': None,
                'mensaje': 'No pude comprobar si el modelo de visión '
                           'está descargado, Mateo, así que no miro '
                           'nada por ahora.'}
    etiqueta = estado.get('label') or getattr(
        modulo_downloader, 'VISION_LABEL', None)
    # Defensa: `ready` solo vale con los dos archivos confirmados.
    lista = bool(estado.get('ready')
                 and estado.get('model_installed')
                 and estado.get('mmproj_installed'))
    if lista:
        return {'lista': True, 'modelo': etiqueta,
                'mensaje': f'El modelo de visión {etiqueta} está listo.'}
    if not entradas:
        return {'lista': False, 'modelo': None,
                'mensaje': 'No hay ningún modelo de visión en el '
                           'catálogo, Mateo, así que todavía no puedo '
                           'ver tu pantalla.'}
    tamano = ''
    for entrada in entradas.values():
        gb = entrada.get('size_gb') if isinstance(entrada, dict) else None
        if gb:
            tamano = f' (unos {str(gb).replace(".", ",")} GB con su ' \
                     'proyector)'
            break
    nombre = etiqueta or 'el modelo de visión'
    if estado.get('model_installed') and not estado.get('mmproj_installed'):
        falta = (f'está el modelo pero falta su proyector de visión '
                 f'(mmproj), y sin él no puedo ver imágenes')
    elif estado.get('mmproj_installed') and not estado.get('model_installed'):
        falta = 'está el proyector pero falta el modelo de visión'
    else:
        falta = f'falta descargar {nombre}{tamano}'
    return {'lista': False, 'modelo': None,
            'mensaje': f'Todavía no puedo ver tu pantalla, Mateo: '
                       f'{falta}. Puedes descargarlo desde la sección '
                       f'Modelos y luego pregúntame otra vez.'}


# ------------------------------------------------- captura temporal local
def _carpeta_capturas(directorio_datos=None):
    """DATA/jarvis-ojos: el único sitio donde viven las capturas
    temporales de «¿qué ves?» y el único del que se borra."""
    if directorio_datos is None:
        from core.config import DATA
        directorio_datos = DATA
    return Path(directorio_datos) / 'jarvis-ojos'


def capturar_temporal(directorio_datos=None, executor=None):
    """Captura la pantalla a un PNG temporal en DATA/jarvis-ojos y
    devuelve su Path, o None si no se pudo (no es Windows, falló la
    captura o el archivo no es un PNG válido). Reutiliza el mismo
    mecanismo de `core.control_pc.captura_pantalla` (System.Drawing
    vía PowerShell) pero con destino temporal: nada va a Imágenes.
    Quien llama debe borrarla con `borrar_captura` en un `finally`,
    la use o no; la captura no se guarda ni se registra en ningún
    otro sitio."""
    carpeta = _carpeta_capturas(directorio_datos)
    try:
        carpeta.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    ruta = carpeta / f'captura-{uuid.uuid4().hex}.png'
    try:
        from core.control_pc import captura_pantalla
        captura_pantalla(destino=str(ruta), executor=executor)
        with open(ruta, 'rb') as archivo:
            firma = archivo.read(len(_FIRMA_PNG))
        if firma != _FIRMA_PNG or ruta.stat().st_size <= len(_FIRMA_PNG):
            raise ValueError('la captura no es un PNG válido')
    except Exception:
        borrar_captura(ruta, directorio_datos=directorio_datos)
        return None
    return ruta


def borrar_captura(path, directorio_datos=None):
    """Borra una captura temporal SOLO si está dentro de
    DATA/jarvis-ojos (resolviendo symlinks: un enlace que apunta
    fuera no borra nada fuera). Devuelve True si borró. Fuera de esa
    carpeta, directorios y rutas que no existen: False, sin tocar
    nada y sin lanzar."""
    if not path:
        return False
    try:
        carpeta = _carpeta_capturas(directorio_datos).resolve()
        destino = Path(path).resolve()
        if carpeta not in destino.parents or not destino.is_file():
            return False
        Path(path).unlink()
        return True
    except (OSError, RuntimeError):
        return False


def imagen_a_data_uri(path, max_bytes=MAX_BYTES_IMAGEN):
    """`data:<mime>;base64,…` de una imagen, listo para la parte
    `image_url` del mensaje al motor (mismo formato que los adjuntos
    del chat). Mime por extensión, de la lista cerrada de imágenes.
    ValueError si el sufijo no es de imagen, si está vacía o si pasa
    de `max_bytes`; OSError si no se puede leer."""
    ruta = Path(path)
    mime = _MIME_POR_SUFIJO.get(ruta.suffix.lower())
    if mime is None:
        raise ValueError(f'no es una imagen admitida: {ruta.name}')
    datos = ruta.read_bytes()
    if not datos:
        raise ValueError(f'la imagen está vacía: {ruta.name}')
    if len(datos) > max_bytes:
        raise ValueError(
            f'la imagen pesa {len(datos) / 1e6:.1f} MB y el tope es '
            f'{max_bytes / 1e6:.0f} MB')
    return f'data:{mime};base64,' + base64.b64encode(datos).decode('ascii')
