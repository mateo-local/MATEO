"""Control por gestos de Jarvis — lógica pura, cámara solo si
Mateo la enciende (1.7.29).

La clasificación de gestos es geometría sobre los 21 landmarks de
una mano en formato MediaPipe (0 muñeca; pulgar 1-4; índice 5-8;
medio 9-12; anular 13-16; meñique 17-20). No necesita cámara ni
MediaPipe para funcionar ni para probarse: `clasificar_gesto()`
recibe puntos ``{x, y}`` o tuplas ``(x, y)`` y decide por
distancias entre articulaciones, así que da igual mano izquierda o
derecha y da igual que la mano esté girada —las distancias no
cambian al espejar ni al rotar—.

Gestos y su acción (`accion_de_gesto`):

· ``palma`` (mano abierta)        → ``parar``
· ``pulgar_arriba``               → ``confirmar``, SOLO si hay una
  confirmación pendiente; sin pregunta abierta no confirma nada
  (un pulgar al aire no puede dar un «sí» que nadie pidió).
· ``llamar`` (pulgar y meñique, el «llámame») → ``expandir``

La cámara es otra historia y va con candado: `ControlGestos` nace
apagado (`activo=False`), `procesar()` apagado devuelve None sin
tocar nada, y `abrir_camara()` se niega si no está activo. Encender
la cámara exige las dos cosas: que Mateo active el control y que
OpenCV + MediaPipe estén instalados; si faltan, devuelve el motivo
honesto y no finge. Esas librerías son pesadas y opcionales: desde
1.7.30 se descargan bajo demanda desde Ajustes (ruedas oficiales de
PyPI fijadas por versión y SHA-256 a `DATA/gestos-libs`, ver
`services/descarga_ruedas.py`), solo con confirmación de Mateo.
El bucle de cámara (`BucleGestos`) lee frames, saca landmarks con
MediaPipe Hands y los pasa por `procesar_accion`: no guarda video
ni frames, y la cámara se cierra al parar Jarvis o apagar el
control.
"""
from __future__ import annotations

import importlib.util
import math
import time
from datetime import datetime

GESTOS = ('palma', 'pulgar_arriba', 'llamar')

# Índices MediaPipe por dedo: (MCP, PIP, DIP, punta). El pulgar va
# aparte: (CMC, MCP, IP, punta) = 1, 2, 3, 4.
_DEDOS = {
    'indice': (5, 6, 7, 8),
    'medio': (9, 10, 11, 12),
    'anular': (13, 14, 15, 16),
    'menique': (17, 18, 19, 20),
}
_MUNECA = 0
_PULGAR = (1, 2, 3, 4)


def _puntos(landmarks):
    """21 puntos (x, y) float o None si la entrada no es una mano
    válida (menos de 21 puntos, valores no numéricos, NaN…)."""
    if landmarks is None:
        return None
    try:
        lista = list(landmarks)
    except TypeError:
        return None
    if len(lista) < 21:
        return None
    puntos = []
    for punto in lista[:21]:
        try:
            if isinstance(punto, dict):
                x, y = punto['x'], punto['y']
            elif hasattr(punto, 'x') and hasattr(punto, 'y'):
                x, y = punto.x, punto.y
            else:
                x, y = punto[0], punto[1]
            x, y = float(x), float(y)
        except (TypeError, ValueError, KeyError, IndexError):
            return None
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        puntos.append((x, y))
    return puntos


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _dedo_extendido(puntos, dedo):
    """Dedo estirado: la punta queda claramente más lejos de la
    muñeca que la articulación PIP. Con el dedo doblado la punta
    vuelve hacia la palma y esa distancia se acorta."""
    mcp, pip, _dip, punta = _DEDOS[dedo]
    muneca = puntos[_MUNECA]
    return _dist(puntos[punta], muneca) > \
        _dist(puntos[pip], muneca) * 1.05


def _dedo_doblado(puntos, dedo):
    """Dedo doblado de verdad (no «ni estirado ni doblado»): la
    punta está más cerca de la muñeca que el PIP, o pegada a su
    nudillo MCP."""
    mcp, pip, _dip, punta = _DEDOS[dedo]
    muneca = puntos[_MUNECA]
    return _dist(puntos[punta], muneca) < \
        _dist(puntos[pip], muneca) * 0.98 or \
        _dist(puntos[punta], puntos[mcp]) < \
        _dist(puntos[pip], puntos[mcp])


def _pulgar_extendido(puntos):
    """Pulgar fuera de la palma: su punta se aleja del meñique y
    del índice más que su articulación IP. Con el pulgar cruzado
    sobre los dedos (puño) la punta cae hacia el meñique y esto
    da False. Vale para mano izquierda y derecha porque todo son
    distancias."""
    _cmc, mcp, ip, punta = _PULGAR
    menique_mcp = puntos[_DEDOS['menique'][0]]
    indice_mcp = puntos[_DEDOS['indice'][0]]
    return _dist(puntos[punta], menique_mcp) > \
        _dist(puntos[ip], menique_mcp) * 1.02 and \
        _dist(puntos[punta], indice_mcp) > \
        _dist(puntos[ip], indice_mcp) * 0.95 and \
        _dist(puntos[punta], puntos[_MUNECA]) > \
        _dist(puntos[mcp], puntos[_MUNECA])


def _pulgar_hacia_arriba(puntos):
    """La punta del pulgar es lo más alto de la mano (en
    coordenadas de imagen, la y menor) y queda por encima de su
    MCP: un pulgar estirado de lado es «llamar» o palma, no un
    pulgar arriba."""
    _cmc, mcp, _ip, punta = _PULGAR
    if puntos[punta][1] >= puntos[mcp][1]:
        return False
    return all(puntos[punta][1] <= puntos[i][1] + 1e-9
               for i in range(21))


def clasificar_gesto(landmarks):
    """``'palma'`` | ``'pulgar_arriba'`` | ``'llamar'`` | None.

    None para todo lo demás: puño, «victoria», mano a medias,
    entrada inválida. Mejor no reconocer que reconocer mal: un
    gesto mal leído podría parar Jarvis o confirmar algo.
    """
    puntos = _puntos(landmarks)
    if puntos is None:
        return None
    extendidos = {dedo: _dedo_extendido(puntos, dedo)
                  for dedo in _DEDOS}
    doblados = {dedo: _dedo_doblado(puntos, dedo) for dedo in _DEDOS}
    pulgar = _pulgar_extendido(puntos)

    if all(extendidos.values()) and pulgar:
        return 'palma'
    if pulgar and extendidos['menique'] and all(
            doblados[dedo] for dedo in ('indice', 'medio', 'anular')):
        return 'llamar'
    if pulgar and _pulgar_hacia_arriba(puntos) and all(
            doblados.values()):
        return 'pulgar_arriba'
    return None


def accion_de_gesto(gesto, confirmacion_pendiente=False):
    """Acción de un gesto: ``'parar'`` | ``'confirmar'`` |
    ``'expandir'`` | None.

    El pulgar arriba SOLO confirma si hay una confirmación
    pendiente esperando respuesta; sin pregunta abierta devuelve
    None. Las confirmaciones de seguridad no se saltan por gesto:
    el gesto ES la respuesta a la pregunta, nunca un atajo.
    """
    if gesto == 'palma':
        return 'parar'
    if gesto == 'llamar':
        return 'expandir'
    if gesto == 'pulgar_arriba':
        return 'confirmar' if confirmacion_pendiente else None
    return None


def _instante(ahora):
    if ahora is None:
        return time.monotonic()
    if isinstance(ahora, datetime):
        return ahora.timestamp()
    try:
        return float(ahora)
    except (TypeError, ValueError):
        return time.monotonic()


class ControlGestos:
    """Control por gestos con candado y debounce.

    Nace apagado. `procesar(landmarks)` devuelve el gesto
    reconocido (o None): apagado siempre None y jamás abre la
    cámara; encendido, el mismo gesto sostenido no dispara en
    repetido dentro de `cooldown_s` (bajar la mano —un frame sin
    gesto— rearme el disparo). Quien llama mapea el gesto con
    `accion_de_gesto()` o usa `procesar_accion()` directo.

    `importador` es inyectable para tests: recibe el nombre del
    módulo y lo devuelve o lanza ImportError.
    """

    def __init__(self, activo=False, cooldown_s=1.5, importador=None):
        self.activo = bool(activo)
        self.cooldown_s = max(0.0, float(cooldown_s))
        self._importador = importador
        self._camara = None
        self._ultimo_gesto = None
        self._ultimo_disparo = None

    # ------------------------------------------------------------ estado
    def _librerias_presentes(self):
        """(cv2, mediapipe) importables sin importarlos de verdad
        (find_spec no ejecuta el módulo ni toca la cámara). Con
        importador inyectado se le pregunta a él."""
        if self._importador is not None:
            presentes = []
            for nombre in ('cv2', 'mediapipe'):
                try:
                    self._importador(nombre)
                    presentes.append(True)
                except Exception:
                    presentes.append(False)
            return tuple(presentes)
        presentes = []
        for nombre in ('cv2', 'mediapipe'):
            try:
                presentes.append(
                    importlib.util.find_spec(nombre) is not None)
            except (ImportError, ValueError):
                presentes.append(False)
        return tuple(presentes)

    def estado(self):
        """``{activo, camara_encendida, disponible, motivo}``.
        `disponible` dice si OpenCV + MediaPipe están instalados;
        no abre la cámara para comprobarlo."""
        cv2_ok, mediapipe_ok = self._librerias_presentes()
        disponible = cv2_ok and mediapipe_ok
        if not self.activo:
            motivo = ('Control por gestos apagado: la cámara no se '
                      'abre hasta que lo actives.')
        elif not disponible:
            faltan = [nombre for nombre, ok in
                      (('OpenCV', cv2_ok), ('MediaPipe', mediapipe_ok))
                      if not ok]
            motivo = ('Falta ' + ' y '.join(faltan) + ' para leer '
                      'gestos con la cámara; son librerías '
                      'opcionales y pesadas que solo se instalan '
                      'bajo demanda con tu confirmación. Sin '
                      'ellas, los gestos no funcionan y no se '
                      'finge que sí.')
        elif self._camara is not None:
            motivo = 'Control por gestos activo con la cámara abierta.'
        else:
            motivo = ('Control por gestos activo; la cámara se '
                      'abre solo cuando se pide con abrir_camara().')
        return {'activo': self.activo,
                'camara_encendida': self._camara is not None,
                'disponible': disponible,
                'motivo': motivo}

    def activar(self):
        """Enciende el control (sin abrir la cámara todavía)."""
        self.activo = True
        return self.estado()

    def desactivar(self):
        """Apaga el control y cierra la cámara si estaba abierta."""
        self.activo = False
        self.cerrar_camara()
        self._ultimo_gesto = None
        self._ultimo_disparo = None
        return self.estado()

    # ------------------------------------------------------------- cámara
    def abrir_camara(self):
        """Abre la cámara SOLO si el control está activo y las
        librerías opcionales están. Devuelve ``{ok, motivo}``;
        cualquier fallo es ok=False con el motivo honesto, nunca
        una cámara fingida."""
        if not self.activo:
            return {'ok': False,
                    'motivo': 'El control por gestos está apagado: '
                              'la cámara no se abre.'}
        if self._camara is not None:
            return {'ok': True, 'motivo': 'La cámara ya estaba '
                                          'abierta.'}
        importador = self._importador
        if importador is None:
            import importlib
            importador = importlib.import_module
        try:
            cv2 = importador('cv2')
            importador('mediapipe')
        except Exception:
            estado = self.estado()
            return {'ok': False, 'motivo': estado['motivo']}
        try:
            camara = cv2.VideoCapture(0)
            abierta = bool(camara is not None
                           and camara.isOpened())
        except Exception as exc:
            return {'ok': False,
                    'motivo': f'No se pudo abrir la cámara '
                              f'({type(exc).__name__}).'}
        if not abierta:
            try:
                camara.release()
            except Exception:
                pass
            return {'ok': False,
                    'motivo': 'La cámara no respondió al abrirla; '
                              'puede estar en uso por otro programa.'}
        self._camara = camara
        return {'ok': True, 'motivo': 'Cámara abierta para gestos.'}

    def cerrar_camara(self):
        if self._camara is not None:
            try:
                self._camara.release()
            except Exception:
                pass
            self._camara = None
        return {'ok': True, 'motivo': 'Cámara cerrada.'}

    # ----------------------------------------------------------- procesar
    def procesar(self, landmarks, ahora=None):
        """Gesto reconocido en este frame, o None. Apagado: None
        siempre, sin clasificar y sin tocar la cámara. Encendido:
        debounce —el mismo gesto sostenido dispara una vez y no
        repite hasta que pase el cooldown o la mano desaparezca—.
        """
        if not self.activo:
            return None
        gesto = clasificar_gesto(landmarks)
        instante = _instante(ahora)
        if gesto is None:
            self._ultimo_gesto = None
            return None
        if gesto == self._ultimo_gesto \
                and self._ultimo_disparo is not None \
                and instante - self._ultimo_disparo < self.cooldown_s:
            return None
        self._ultimo_gesto = gesto
        self._ultimo_disparo = instante
        return gesto

    def procesar_accion(self, landmarks, confirmacion_pendiente=False,
                        ahora=None):
        """Atajo: gesto de este frame ya mapeado a acción con
        `accion_de_gesto()` (el pulgar solo confirma si hay
        confirmación pendiente; un pulgar levantado ANTES de la
        pregunta no confirma después: hay que bajarlo y volver a
        levantarlo, como un «sí» dicho tras escuchar la pregunta).
        """
        gesto = self.procesar(landmarks, ahora=ahora)
        if gesto is None:
            return None
        return accion_de_gesto(gesto, confirmacion_pendiente)


def estado_librerias(base):
    """Estado de las librerías de gestos para Ajustes/HUD (1.7.30):
    instaladas en DATA, tamaño de la descarga y motivo si no están.
    No importa cv2/mediapipe ni abre la cámara."""
    from services.descarga_ruedas import (RUEDAS_GESTOS, instaladas,
                                          plataforma_compatible,
                                          tamano_total)
    ok_plataforma, motivo_plataforma = plataforma_compatible()
    ya = instaladas(base, 'gestos', RUEDAS_GESTOS)
    return {
        'instaladas': ya,
        'descarga_mb': round(tamano_total(RUEDAS_GESTOS) / 1048576),
        'plataforma_ok': ok_plataforma,
        'motivo': ('' if ya else
                   motivo_plataforma or
                   'MediaPipe + OpenCV no están descargados todavía. '
                   'Se descargan una sola vez desde Ajustes, con tu '
                   'confirmación, y quedan en tu carpeta de datos.'),
    }


class BucleGestos:
    """Hilo de cámara: frames → landmarks → acción (1.7.30).

    Solo arranca si el control está activo Y las librerías están;
    si no, `iniciar()` devuelve el motivo y la cámara ni se toca.
    `on_accion(accion)` recibe 'parar'|'confirmar'|'expandir';
    `confirmacion_pendiente()` se consulta en cada frame para que
    el pulgar arriba solo confirme con pregunta abierta. No se
    guarda ningún frame ni video.
    """

    def __init__(self, control, on_accion,
                 confirmacion_pendiente=None, importador=None):
        self._control = control
        self._on_accion = on_accion
        self._pendiente = confirmacion_pendiente or (lambda: False)
        self._importador = importador
        self._hilo = None
        self._parar = None

    @property
    def en_marcha(self):
        return self._hilo is not None and self._hilo.is_alive()

    def iniciar(self):
        if self.en_marcha:
            return {'ok': True, 'motivo': 'Gestos ya en marcha.'}
        apertura = self._control.abrir_camara()
        if not apertura['ok']:
            return apertura
        import threading
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._bucle, daemon=True)
        self._hilo.start()
        return {'ok': True,
                'motivo': 'Cámara encendida para gestos.'}

    def detener(self):
        if self._parar is not None:
            self._parar.set()
        self._control.cerrar_camara()
        self._hilo = None
        return {'ok': True, 'motivo': 'Cámara de gestos cerrada.'}

    def _bucle(self):
        import importlib
        importador = self._importador or importlib.import_module
        try:
            cv2 = importador('cv2')
            mp = importador('mediapipe')
            manos = mp.solutions.hands.Hands(
                static_image_mode=False, max_num_hands=1,
                min_detection_confidence=0.6,
                min_tracking_confidence=0.6)
        except Exception:
            self._control.cerrar_camara()
            return
        camara = self._control._camara
        try:
            while not self._parar.is_set() and camara is not None:
                ok, frame = camara.read()
                if not ok:
                    break
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                resultado = manos.process(rgb)
                landmarks = None
                if getattr(resultado, 'multi_hand_landmarks', None):
                    landmarks = resultado.multi_hand_landmarks[0].landmark
                accion = self._control.procesar_accion(
                    landmarks,
                    confirmacion_pendiente=bool(self._pendiente()))
                if accion:
                    try:
                        self._on_accion(accion)
                    except Exception:
                        pass
        finally:
            try:
                manos.close()
            except Exception:
                pass
            self._control.cerrar_camara()
