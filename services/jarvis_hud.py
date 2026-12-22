"""Diseño Jarvis 1.7.28 — lógica pura del HUD y la píldora flotante.

Aquí vive lo testeable sin Qt ni React: tokens de color por estado y
por tema, validación de tema/núcleo, el checklist de arranque a partir
de datos REALES que le pasa el backend (este módulo no mide nada ni
inventa: si un dato no llega, el ítem dice «sin comprobar») y la
Media Bay en memoria (captura/imagen/resultado del HUD).

Reglas que este módulo garantiza por construcción:

- Color por estado semántico y fijo, sea cual sea el tema:
  cian escuchando/hablando, dorado procesando (pensando/
  transcribiendo), rojo alerta/error, gris sin modelo/desconectado/
  parado. El tema (cian/dorado/rojo) tiñe el acento del HUD
  (brackets, títulos, arcos), nunca el significado del estado.
- La Media Bay NO escribe archivos: guarda en memoria una miniatura
  (data URI) y texto. La captura temporal de «¿qué ves?» se sigue
  borrando en `ui/webstudio.py`; solo queda guardada en disco la
  captura que Mateo pide expresamente («haz una captura»), que ya
  guardaba `core.control_pc.captura_pantalla` antes de esta versión.
- Sin assets de terceros, sin degradados: colores sólidos sobrios.
"""
from __future__ import annotations

import threading
import time

# ------------------------------------------------------------ tokens HUD
# Fondo casi negro azulado, paneles sólidos, texto frío. Los tres temas
# comparten fondo/texto y cambian solo el acento (sobrio, sin neón
# chillón): cian hielo, dorado mate, rojo apagado tipo alerta serena.
TEMAS = {
    'cian': {
        'acento': '#67e8f9',
        'acento_suave': 'rgba(103, 232, 249, .55)',
        'acento_tenue': 'rgba(103, 232, 249, .16)',
    },
    'dorado': {
        'acento': '#d4af6a',
        'acento_suave': 'rgba(212, 175, 106, .55)',
        'acento_tenue': 'rgba(212, 175, 106, .16)',
    },
    'rojo': {
        'acento': '#e0655f',
        'acento_suave': 'rgba(224, 101, 95, .55)',
        'acento_tenue': 'rgba(224, 101, 95, .16)',
    },
}
TEMA_DEFECTO = 'cian'

NUCLEOS = ('esfera', 'aro')
NUCLEO_DEFECTO = 'esfera'

# Color semántico por estado (ver cabecera). `esperando` es cian tenue:
# está escuchando la palabra «MATEO», pero aún no a Mateo.
COLORES_ESTADO = {
    'escuchando': '#67e8f9',      # cian
    'hablando': '#67e8f9',        # cian
    'esperando': '#3d8fa8',       # cian tenue
    'pensando': '#d4af6a',        # dorado: procesando
    'transcribiendo': '#d4af6a',  # dorado: procesando
    'error': '#e0655f',           # rojo: alerta
    'alerta': '#e0655f',          # rojo: alerta
    'parado': '#8b98a3',          # gris: desconectado
    'sin_modelo': '#8b98a3',      # gris: sin modelo
    'desconectado': '#8b98a3',    # gris
}
COLOR_GRIS = COLORES_ESTADO['parado']


def tema_valido(valor):
    """Tema guardado o el de defecto: un valor inventado en
    settings.json no rompe el HUD, vuelve a cian."""
    return valor if valor in TEMAS else TEMA_DEFECTO


def nucleo_valido(valor):
    return valor if valor in NUCLEOS else NUCLEO_DEFECTO


def otro_nucleo(valor):
    """Alternar aro↔esfera (tecla V y botón del HUD)."""
    return 'aro' if nucleo_valido(valor) == 'esfera' else 'esfera'


def color_por_estado(estado, *, error='', sin_modelo=False):
    """Hex del estado. Un error presente manda sobre todo (rojo) y
    «sin modelo» pinta gris aunque el ciclo diga otra cosa: es el
    dato que Mateo tiene que ver primero."""
    if error:
        return COLORES_ESTADO['error']
    if sin_modelo:
        return COLORES_ESTADO['sin_modelo']
    return COLORES_ESTADO.get(str(estado or ''), COLOR_GRIS)


def nombre_color_estado(estado, *, error='', sin_modelo=False):
    """Nombre del color semántico ('cian'/'dorado'/'rojo'/'gris'),
    para `data-color` en React y para los tests."""
    hex_color = color_por_estado(estado, error=error,
                                 sin_modelo=sin_modelo)
    return {
        '#67e8f9': 'cian',
        '#3d8fa8': 'cian',
        '#d4af6a': 'dorado',
        '#e0655f': 'rojo',
        '#8b98a3': 'gris',
    }[hex_color]


# ------------------------------------------------- checklist de arranque
# Estados de ítem: 'ok' (comprobado y listo), 'falta' (comprobado y
# no está), 'apagado' (desactivado a propósito en Ajustes) y
# 'sin_comprobar' (el dato no llegó: se dice tal cual, no se inventa).
def _item(id_, etiqueta, estado, detalle):
    return {'id': id_, 'etiqueta': etiqueta, 'estado': estado,
            'detalle': detalle}


def checklist_arranque(*, microfono=None, modelo=None, voz=None,
                       memoria=None, wake=None):
    """Checklist real de arranque a partir de datos ya medidos.

    Cada argumento es un dict (o None si no se pudo medir):
    - microfono: {'nombre': str, 'formato_ok': bool|None}
    - modelo: {'nombre': str, 'instalados': int}
    - voz: {'motor': 'piper'|'kokoro'|'sapi', 'listo': bool,
            'detalle': str}
    - memoria: {'activada': bool, 'recuerdos': int}
    - wake: {'activada': bool, 'instantanea': bool}
    """
    items = []

    if microfono is None:
        items.append(_item('microfono', 'Micrófono', 'sin_comprobar',
                           'No se pudo comprobar sin abrirlo'))
    elif not microfono.get('nombre'):
        items.append(_item('microfono', 'Micrófono', 'falta',
                           'Sin micrófono predeterminado'))
    elif microfono.get('formato_ok') is False:
        items.append(_item(
            'microfono', 'Micrófono', 'falta',
            f"{microfono['nombre']} · no admite 16 kHz mono"))
    else:
        items.append(_item('microfono', 'Micrófono', 'ok',
                           str(microfono['nombre'])))

    if modelo is None:
        items.append(_item('modelo', 'Modelo local', 'sin_comprobar',
                           'Sin comprobar'))
    elif not modelo.get('instalados'):
        items.append(_item('modelo', 'Modelo local', 'falta',
                           'Sin modelo instalado · ve a Modelos'))
    else:
        nombre = modelo.get('nombre') or 'modelo instalado'
        items.append(_item('modelo', 'Modelo local', 'ok', str(nombre)))

    if voz is None:
        items.append(_item('voz', 'Voz de respuesta', 'sin_comprobar',
                           'Sin comprobar'))
    elif voz.get('listo'):
        items.append(_item('voz', 'Voz de respuesta', 'ok',
                           str(voz.get('detalle') or voz.get('motor')
                               or 'lista')))
    else:
        # Piper/Kokoro elegida pero no instalada: se habla con SAPI5,
        # y eso es lo que se enseña, no un falso «Piper lista».
        items.append(_item('voz', 'Voz de respuesta', 'falta',
                           str(voz.get('detalle')
                               or 'Falta la voz elegida · suena SAPI5')))

    if memoria is None:
        items.append(_item('memoria', 'Memoria larga', 'sin_comprobar',
                           'Sin comprobar'))
    elif not memoria.get('activada'):
        items.append(_item('memoria', 'Memoria larga', 'apagado',
                           'Desactivada en Ajustes'))
    else:
        n = int(memoria.get('recuerdos') or 0)
        detalle = ('1 recuerdo guardado' if n == 1
                   else f'{n} recuerdos guardados')
        items.append(_item('memoria', 'Memoria larga', 'ok', detalle))

    if wake is None:
        items.append(_item('wake', 'Activación «MATEO»',
                           'sin_comprobar', 'Sin comprobar'))
    elif not wake.get('activada'):
        items.append(_item('wake', 'Activación «MATEO»', 'apagado',
                           'Responde a todo lo que oye'))
    elif wake.get('instantanea'):
        items.append(_item('wake', 'Activación «MATEO»', 'ok',
                           'Instantánea con tu modelo propio'))
    else:
        items.append(_item('wake', 'Activación «MATEO»', 'ok',
                           'Sobre la transcripción local'))

    return items


# Frases de captura pedida expresamente (esa sí se guarda en
# Imágenes, como desde 1.7.25). Una sola lista para rutinas y para
# la Media Bay: si divergieran, la bay enseñaría otra cosa.
FRASES_CAPTURA = ('captura de pantalla', 'haz una captura',
                  'toma una captura', 'haz captura de pantalla',
                  'toma captura de pantalla', 'captura la pantalla',
                  'pantallazo', 'haz un pantallazo')

# ------------------------------------------------------------ Media Bay
MAX_DETALLE_MEDIA = 600
# Tope de la miniatura que viaja al HUD en base64: una captura 1080p
# reducida a JPEG ronda 60-150 KB; 1,5 MB deja margen sin atascar el
# puente QWebChannel en cada emisión de estado.
MAX_BYTES_MEDIA_URI = 1_500_000


class MediaBay:
    """Lo que el HUD enseña en el panel Media Bay. Solo memoria.

    `mostrar` no toca disco: recibe la imagen ya convertida a data
    URI (miniatura) por quien llama. `guardada` solo es True cuando
    Mateo pidió la captura expresamente y el archivo ya existe en
    Imágenes (lo guardó la orden de captura de siempre); la bay en
    sí jamás guarda nada, y `cerrar` olvida la miniatura.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._actual = None
        self._contador = 0

    def mostrar(self, *, tipo='captura', titulo='', detalle='',
                imagen='', guardada=False):
        if tipo not in ('captura', 'imagen', 'resultado'):
            tipo = 'resultado'
        uri = str(imagen or '')
        if len(uri) > MAX_BYTES_MEDIA_URI or (
                uri and not uri.startswith('data:image/')):
            # Una URI desmedida o que no es imagen no entra: el panel
            # enseña el texto y dice que no hay vista previa.
            uri = ''
        with self._lock:
            self._contador += 1
            self._actual = {
                'id': self._contador,
                'tipo': tipo,
                'titulo': str(titulo or '')[:120],
                'detalle': str(detalle or '')[:MAX_DETALLE_MEDIA],
                'imagen': uri,
                'guardada': bool(guardada),
                'cuando': time.time(),
            }
            return dict(self._actual)

    def actualizar_detalle(self, detalle):
        """El resultado llega después de la imagen («¿qué ves?»:
        primero la captura, luego lo que Jarvis vio)."""
        with self._lock:
            if self._actual is None:
                return None
            self._actual['detalle'] = str(detalle or '')[
                :MAX_DETALLE_MEDIA]
            return dict(self._actual)

    def cerrar(self):
        with self._lock:
            habia = self._actual is not None
            self._actual = None
            return habia

    def snapshot(self):
        with self._lock:
            return dict(self._actual) if self._actual else None
