"""Identidad local de Jarvis: «solo mi voz» y «mi cara» (1.7.31).

Reconocimiento LOCAL y honesto, con los límites dichos en voz
alta: esto NO es seguridad bancaria ni un candado. Es un filtro
de comodidad para que la tele, un hermano o una visita no le den
órdenes sensibles a Jarvis por accidente. Una grabación de la
voz de Mateo reproducida junto al micrófono probablemente lo
engañe, y una foto frente a la cámara puede engañar lo facial.
Por eso la identidad NUNCA sustituye la confirmación hablada de
las acciones peligrosas: suma, no reemplaza (ver
`puede_ejecutar_sensible`).

· Voz (`PerfilVoz`): plantilla JSON local con el centroide de
  las características MFCC-lite de `wake_detector_ligero`
  (reutilizadas tal cual, stdlib pura) de varias grabaciones de
  Mateo, su dispersión y un umbral de distancia conservador
  derivado de cuánto varían sus propias muestras. También acepta
  embeddings ya calculados por quien integre
  (`entrenar_desde_embeddings`). Sin perfil, con audio inválido o
  con una voz lejana: `coincide` es False con el motivo. Nunca
  True por defecto, nunca True sin plantilla.
· Cara (`PerfilFacial`): plantilla JSON local SOLO con landmarks
  normalizados (centro y escala quitados): no se guarda imagen
  ni video, y la plantilla se puede borrar con `borrar()`. Sin
  plantilla o con landmarks de otro tamaño: False.
· `extraer_landmarks_faciales()` saca landmarks de un frame que
  ya tenga quien llama; NO abre la cámara por sí solo. Sin
  MediaPipe devuelve el motivo honesto, como los gestos.

Todo vive en el equipo de Mateo: ningún audio, cara ni plantilla
sale a ningún sitio.
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from core.config import DATA
from services.wake_detector_ligero import extraer_features
from services.wake_entrenamiento import _leer_wav, _remuestrear

NOMBRE_PERFIL_VOZ = 'jarvis-perfil-voz.json'
NOMBRE_PERFIL_FACIAL = 'jarvis-perfil-facial.json'

MIN_MUESTRAS_VOZ = 3        # con menos, el centroide es humo
_DURACION_MIN_S = 0.3
_DURACION_MAX_S = 15.0
_SAMPLE_RATE = 16000

# Umbral facial: distancia RMS por punto entre landmarks ya
# normalizados (radio RMS = 1). 0,07 es conservador: la misma cara
# con ruido de detección queda muy por debajo; otra cara, no.
UMBRAL_FACIAL = 0.07
_MIN_PUNTOS_FACIALES = 4


def _ahora_iso():
    return datetime.now(timezone.utc).isoformat()


def _guardar_json(ruta, datos):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + '.tmp')
    temporal.write_text(json.dumps(datos, ensure_ascii=False),
                        encoding='utf-8')
    os.replace(temporal, ruta)


def _borrar_plantilla(ruta, que):
    try:
        ruta.unlink()
        return {'ok': True,
                'motivo': f'Plantilla {que} borrada del equipo.'}
    except FileNotFoundError:
        return {'ok': True,
                'motivo': f'No había plantilla {que} que borrar.'}
    except OSError as exc:
        return {'ok': False,
                'motivo': f'No se pudo borrar la plantilla {que}: '
                          f'{exc}'}


def _vector_valido(vector):
    """Lista de float finitos o None."""
    if vector is None:
        return None
    try:
        valores = [float(v) for v in vector]
    except (TypeError, ValueError):
        return None
    if not valores or not all(math.isfinite(v) for v in valores):
        return None
    return valores


# ------------------------------------------------------------------- voz
class PerfilVoz:
    """Plantilla de la voz de Mateo en un JSON local.

    `ruta` es el archivo de la plantilla (por defecto
    ``DATA/jarvis-perfil-voz.json``). Entrenar exige al menos
    `MIN_MUESTRAS_VOZ` muestras válidas; verificar sin plantilla
    devuelve siempre ``coincide=False`` con el motivo.
    """

    def __init__(self, ruta=None):
        self._ruta = Path(ruta) if ruta else DATA / NOMBRE_PERFIL_VOZ
        self._plantilla = None
        self._motivo_carga = None
        if self._ruta.exists():
            resultado = self._cargar()
            if not resultado['ok']:
                self._motivo_carga = resultado['motivo']

    # ------------------------------------------------------------- disco
    def _cargar(self):
        try:
            datos = json.loads(self._ruta.read_text(encoding='utf-8'))
            self._validar(datos)
        except (OSError, ValueError) as exc:
            return {'ok': False,
                    'motivo': f'Plantilla de voz ilegible ({exc}); '
                              'sin plantilla válida no se reconoce '
                              'a nadie.'}
        self._plantilla = datos
        self._motivo_carga = None
        return {'ok': True, 'motivo': 'Plantilla de voz cargada.'}

    @staticmethod
    def _validar(datos):
        if not isinstance(datos, dict) \
                or datos.get('tipo') != 'perfil-voz':
            raise ValueError('no es una plantilla perfil-voz')
        centroide = _vector_valido(datos.get('centroide'))
        escala = _vector_valido(datos.get('escala'))
        if centroide is None or escala is None \
                or len(centroide) != len(escala) \
                or any(v <= 0 for v in escala):
            raise ValueError('centroide/escala inválidos')
        umbral = datos.get('umbral_distancia')
        if not isinstance(umbral, (int, float)) \
                or not math.isfinite(umbral) or umbral <= 0:
            raise ValueError('umbral inválido')

    def estado(self):
        """``{entrenado, motivo, muestras, origen, ruta}``."""
        if self._plantilla is None:
            return {'entrenado': False,
                    'motivo': self._motivo_carga or (
                        'Sin perfil de voz entrenado: graba tu voz '
                        'en la sesión guiada. Mientras tanto, '
                        '«solo mi voz» no reconoce a nadie.'),
                    'muestras': 0, 'origen': None,
                    'ruta': str(self._ruta)}
        return {'entrenado': True,
                'motivo': ('Perfil de voz entrenado con '
                           f"{self._plantilla.get('muestras', 0)} "
                           'muestras. Es un filtro local de '
                           'comodidad, no seguridad bancaria: una '
                           'grabación de tu voz podría engañarlo.'),
                'muestras': self._plantilla.get('muestras', 0),
                'origen': self._plantilla.get('origen'),
                'ruta': str(self._ruta)}

    def borrar(self):
        """Borra la plantilla del disco y de memoria. Tras borrar,
        verificar devuelve False siempre."""
        resultado = _borrar_plantilla(self._ruta, 'de voz')
        if resultado['ok']:
            self._plantilla = None
            self._motivo_carga = None
        return resultado

    # ------------------------------------------------------ entrenamiento
    def _entrenar_vectores(self, vectores, origen, rechazadas):
        if len(vectores) < MIN_MUESTRAS_VOZ:
            return {'ok': False,
                    'motivo': (f'Muestras válidas insuficientes: '
                               f'{len(vectores)} (mínimo '
                               f'{MIN_MUESTRAS_VOZ}). No se ha '
                               'creado ni tocado ninguna plantilla.'),
                    'muestras': len(vectores),
                    'rechazadas': rechazadas,
                    'ruta': str(self._ruta)}
        dimension = len(vectores[0])
        if any(len(v) != dimension for v in vectores):
            return {'ok': False,
                    'motivo': 'Las muestras no tienen todas la '
                              'misma dimensión; no se entrena con '
                              'datos mezclados.',
                    'muestras': len(vectores),
                    'rechazadas': rechazadas,
                    'ruta': str(self._ruta)}
        centroide, escala = [], []
        for k in range(dimension):
            valores = [v[k] for v in vectores]
            media = sum(valores) / len(valores)
            varianza = sum((v - media) ** 2 for v in valores) \
                / len(valores)
            centroide.append(media)
            # Suelo de escala proporcional: una dimensión casi
            # constante en el entrenamiento no debe explotar con
            # la primera variación normal de la voz.
            escala.append(max(math.sqrt(varianza),
                              0.05 + 0.02 * abs(media)))

        def distancia(vector):
            return math.sqrt(
                sum(((x - c) / s) ** 2
                    for x, c, s in zip(vector, centroide, escala))
                / dimension)

        radio = max(distancia(v) for v in vectores)
        # Conservador: el umbral sale de cuánto varían las propias
        # muestras de Mateo, con margen, no de una constante mágica
        # que acepte a cualquiera.
        umbral = max(radio * 1.8, radio + 0.35)
        plantilla = {
            'version': 1,
            'tipo': 'perfil-voz',
            'origen': origen,
            'dimensiones': dimension,
            'centroide': centroide,
            'escala': escala,
            'umbral_distancia': umbral,
            'muestras': len(vectores),
            'creado_en': _ahora_iso(),
        }
        try:
            _guardar_json(self._ruta, plantilla)
        except OSError as exc:
            return {'ok': False,
                    'motivo': f'No se pudo guardar la plantilla: '
                              f'{exc}',
                    'muestras': len(vectores),
                    'rechazadas': rechazadas,
                    'ruta': str(self._ruta)}
        self._plantilla = plantilla
        self._motivo_carga = None
        return {'ok': True,
                'motivo': (f'Perfil de voz entrenado con '
                           f'{len(vectores)} muestras, guardado '
                           'solo en tu equipo.'),
                'muestras': len(vectores),
                'rechazadas': rechazadas,
                'ruta': str(self._ruta)}

    def entrenar_desde_embeddings(self, vectores):
        """Entrena desde embeddings ya calculados (listas de
        números, todos de la misma dimensión)."""
        validos, rechazadas = [], []
        for i, vector in enumerate(vectores or []):
            limpio = _vector_valido(vector)
            if limpio is None:
                rechazadas.append({'indice': i,
                                   'motivo': 'Embedding inválido.'})
            else:
                validos.append(limpio)
        return self._entrenar_vectores(validos, 'embeddings',
                                       rechazadas)

    def _features_de_wav(self, ruta):
        """(features, error) de un WAV con las MFCC-lite de
        `wake_detector_ligero`."""
        try:
            muestras, rate, _canales = _leer_wav(ruta)
        except (ValueError, OSError) as exc:
            return None, f'WAV ilegible: {exc}'
        duracion = len(muestras) / rate if rate else 0.0
        if not (_DURACION_MIN_S <= duracion <= _DURACION_MAX_S):
            return None, (f'Duración {duracion:.2f} s fuera del '
                          f'rango {_DURACION_MIN_S}–'
                          f'{_DURACION_MAX_S} s.')
        if rate != _SAMPLE_RATE:
            muestras = _remuestrear(muestras, rate, _SAMPLE_RATE)
        features = extraer_features(muestras)
        if features is None:
            return None, 'Silencio o nivel insuficiente.'
        return features, None

    def entrenar_desde_wavs(self, rutas):
        """Entrena desde grabaciones WAV de Mateo (la misma frase
        en todas, p. ej. «Mateo, soy yo»). Las inválidas se
        rechazan con su motivo; con menos de `MIN_MUESTRAS_VOZ`
        válidas no se crea plantilla."""
        vectores, rechazadas = [], []
        for ruta in rutas or []:
            features, error = self._features_de_wav(ruta)
            if error:
                rechazadas.append({'ruta': str(ruta),
                                   'motivo': error})
            else:
                vectores.append(features)
        return self._entrenar_vectores(vectores, 'wav-mfcc-lite',
                                       rechazadas)

    # ------------------------------------------------------- verificación
    def _verificar_vector(self, vector):
        if self._plantilla is None:
            return {'coincide': False,
                    'motivo': self._motivo_carga or (
                        'Sin perfil de voz entrenado: no se '
                        'reconoce a nadie.'),
                    'distancia': None, 'umbral': None}
        limpio = _vector_valido(vector)
        if limpio is None:
            return {'coincide': False,
                    'motivo': 'Audio/embedding inválido.',
                    'distancia': None,
                    'umbral': self._plantilla['umbral_distancia']}
        if len(limpio) != len(self._plantilla['centroide']):
            return {'coincide': False,
                    'motivo': ('La muestra no tiene la dimensión '
                               'de la plantilla (¿otro origen de '
                               'entrenamiento?).'),
                    'distancia': None,
                    'umbral': self._plantilla['umbral_distancia']}
        distancia = math.sqrt(
            sum(((x - c) / s) ** 2 for x, c, s in zip(
                limpio, self._plantilla['centroide'],
                self._plantilla['escala']))
            / len(limpio))
        umbral = float(self._plantilla['umbral_distancia'])
        coincide = distancia <= umbral
        return {'coincide': coincide,
                'motivo': ('La voz coincide con tu perfil.'
                           if coincide else
                           'La voz no coincide con tu perfil.'),
                'distancia': distancia, 'umbral': umbral}

    def verificar_embedding(self, vector):
        """``{coincide, motivo, distancia, umbral}``. Sin perfil o
        con un vector lejano/inválido: coincide False."""
        return self._verificar_vector(vector)

    def verificar_wav(self, ruta):
        """Como `verificar_embedding` pero desde un archivo WAV.
        Audio inválido o silencio: coincide False con el motivo,
        nunca True."""
        if self._plantilla is None:
            return self._verificar_vector(None)
        features, error = self._features_de_wav(ruta)
        if error:
            return {'coincide': False, 'motivo': error,
                    'distancia': None,
                    'umbral': self._plantilla['umbral_distancia']}
        return self._verificar_vector(features)


# ------------------------------------------------------------------ cara
def _puntos_faciales(landmarks):
    """Lista de (x, y) float o None: acepta tuplas/listas,
    dicts ``{x, y}`` y objetos con atributos x/y (MediaPipe)."""
    if landmarks is None:
        return None
    try:
        lista = list(landmarks)
    except TypeError:
        return None
    if len(lista) < _MIN_PUNTOS_FACIALES:
        return None
    puntos = []
    for punto in lista:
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


def _normalizar_puntos(puntos):
    """Quita centro y escala (radio RMS = 1): la misma cara cerca
    o lejos de la cámara da casi los mismos puntos. None si todos
    los puntos son el mismo (no es una cara)."""
    n = len(puntos)
    cx = sum(p[0] for p in puntos) / n
    cy = sum(p[1] for p in puntos) / n
    centrados = [(x - cx, y - cy) for x, y in puntos]
    radio = math.sqrt(sum(x * x + y * y for x, y in centrados) / n)
    if radio <= 1e-9:
        return None
    return [[x / radio, y / radio] for x, y in centrados]


class PerfilFacial:
    """Plantilla facial de landmarks normalizados, sin imagen.

    `ruta` por defecto ``DATA/jarvis-perfil-facial.json``. Solo se
    guardan los puntos normalizados; `borrar()` los elimina.
    """

    def __init__(self, ruta=None):
        self._ruta = Path(ruta) if ruta else DATA / NOMBRE_PERFIL_FACIAL
        self._plantilla = None
        self._motivo_carga = None
        if self._ruta.exists():
            resultado = self._cargar()
            if not resultado['ok']:
                self._motivo_carga = resultado['motivo']

    def _cargar(self):
        try:
            datos = json.loads(self._ruta.read_text(encoding='utf-8'))
            if not isinstance(datos, dict) \
                    or datos.get('tipo') != 'perfil-facial' \
                    or _puntos_faciales(datos.get('puntos')) is None:
                raise ValueError('no es una plantilla perfil-facial')
        except (OSError, ValueError) as exc:
            return {'ok': False,
                    'motivo': f'Plantilla facial ilegible ({exc}); '
                              'sin plantilla válida no se reconoce '
                              'a nadie.'}
        self._plantilla = datos
        self._motivo_carga = None
        return {'ok': True, 'motivo': 'Plantilla facial cargada.'}

    def estado(self):
        """``{entrenado, motivo, puntos, ruta}``."""
        if self._plantilla is None:
            return {'entrenado': False,
                    'motivo': self._motivo_carga or (
                        'Sin perfil facial guardado.'),
                    'puntos': 0, 'ruta': str(self._ruta)}
        return {'entrenado': True,
                'motivo': ('Perfil facial guardado solo como '
                           'landmarks normalizados, sin imagen ni '
                           'video. Es un filtro local, no '
                           'seguridad bancaria.'),
                'puntos': len(self._plantilla.get('puntos', [])),
                'ruta': str(self._ruta)}

    def borrar(self):
        resultado = _borrar_plantilla(self._ruta, 'facial')
        if resultado['ok']:
            self._plantilla = None
            self._motivo_carga = None
        return resultado

    def guardar_plantilla(self, landmarks):
        """Guarda la plantilla desde los landmarks de la cara de
        Mateo (lista de (x, y) o dicts, p. ej. los 468 de
        MediaPipe Face Mesh). Landmarks inválidos: ok=False y no
        se toca la plantilla anterior."""
        puntos = _puntos_faciales(landmarks)
        normalizados = _normalizar_puntos(puntos) if puntos else None
        if normalizados is None:
            return {'ok': False,
                    'motivo': ('Landmarks inválidos o degenerados: '
                               'no se ha guardado ninguna '
                               'plantilla.'),
                    'ruta': str(self._ruta)}
        plantilla = {
            'version': 1,
            'tipo': 'perfil-facial',
            'puntos': normalizados,
            'umbral_distancia': UMBRAL_FACIAL,
            'creado_en': _ahora_iso(),
        }
        try:
            _guardar_json(self._ruta, plantilla)
        except OSError as exc:
            return {'ok': False,
                    'motivo': f'No se pudo guardar la plantilla: '
                              f'{exc}',
                    'ruta': str(self._ruta)}
        self._plantilla = plantilla
        self._motivo_carga = None
        return {'ok': True,
                'motivo': ('Plantilla facial guardada solo como '
                           'landmarks normalizados, sin imagen.'),
                'ruta': str(self._ruta)}

    def verificar_landmarks(self, landmarks):
        """``{coincide, motivo, distancia, umbral}``. Sin plantilla,
        con otro número de puntos o con otra cara: False."""
        if self._plantilla is None:
            return {'coincide': False,
                    'motivo': self._motivo_carga or (
                        'Sin perfil facial guardado: no se '
                        'reconoce a nadie.'),
                    'distancia': None, 'umbral': None}
        umbral = float(self._plantilla.get('umbral_distancia',
                                           UMBRAL_FACIAL))
        puntos = _puntos_faciales(landmarks)
        normalizados = _normalizar_puntos(puntos) if puntos else None
        if normalizados is None:
            return {'coincide': False,
                    'motivo': 'Landmarks inválidos.',
                    'distancia': None, 'umbral': umbral}
        guardados = self._plantilla['puntos']
        if len(normalizados) != len(guardados):
            return {'coincide': False,
                    'motivo': ('Los landmarks no tienen el mismo '
                               'número de puntos que la plantilla.'),
                    'distancia': None, 'umbral': umbral}
        distancia = math.sqrt(
            sum((x - gx) ** 2 + (y - gy) ** 2
                for (x, y), (gx, gy) in zip(normalizados, guardados))
            / len(guardados))
        coincide = distancia <= umbral
        return {'coincide': coincide,
                'motivo': ('La cara coincide con tu perfil.'
                           if coincide else
                           'La cara no coincide con tu perfil.'),
                'distancia': distancia, 'umbral': umbral}


def extraer_landmarks_faciales(frame, mediapipe_mod=None):
    """Landmarks faciales de un frame RGB que ya tenga quien
    llama: ``{ok, landmarks, motivo}`` con landmarks como lista
    de (x, y) normalizados de imagen, o None con el motivo.

    NO abre la cámara: sin frame o sin MediaPipe devuelve
    ok=False y lo dice, igual que los gestos. `mediapipe_mod` es
    inyectable para tests.
    """
    if frame is None:
        return {'ok': False, 'landmarks': None,
                'motivo': 'Sin frame de cámara: no hay cara que '
                          'leer y esta función no abre la cámara.'}
    modulo = mediapipe_mod
    if modulo is None:
        try:
            import mediapipe as modulo
        except Exception:
            return {'ok': False, 'landmarks': None,
                    'motivo': ('Falta MediaPipe para leer la cara; '
                               'es una librería opcional que solo '
                               'se instala bajo demanda con tu '
                               'confirmación. Sin ella no se finge '
                               'reconocimiento facial.')}
    try:
        malla = modulo.solutions.face_mesh.FaceMesh(
            static_image_mode=True, max_num_faces=1,
            refine_landmarks=False,
            min_detection_confidence=0.6)
        try:
            resultado = malla.process(frame)
        finally:
            cerrar = getattr(malla, 'close', None)
            if cerrar is not None:
                cerrar()
    except Exception as exc:
        return {'ok': False, 'landmarks': None,
                'motivo': f'No se pudo leer la cara del frame: {exc}'}
    caras = getattr(resultado, 'multi_face_landmarks', None)
    if not caras:
        return {'ok': False, 'landmarks': None,
                'motivo': 'No se detectó ninguna cara en el frame.'}
    landmarks = [(float(p.x), float(p.y))
                 for p in caras[0].landmark]
    if _puntos_faciales(landmarks) is None:
        return {'ok': False, 'landmarks': None,
                'motivo': 'Los landmarks detectados no son válidos.'}
    return {'ok': True, 'landmarks': landmarks,
            'motivo': 'Cara detectada en el frame.'}


# ------------------------------------------------------- puerta sensible
def _coincide(verificacion):
    """True/False/None desde un dict de verificación o un bool."""
    if verificacion is None:
        return None
    if isinstance(verificacion, dict):
        return bool(verificacion.get('coincide'))
    return bool(verificacion)


def puede_ejecutar_sensible(cfg, verificacion_voz=None,
                            verificacion_cara=None):
    """¿La identidad permite una acción sensible?

    Devuelve ``{permitido, motivo, requiere_confirmacion,
    voz_coincide, cara_coincide}``. Reglas, sin excepciones:

    · `jarvis_solo_mi_voz` apagado → permitido por identidad (las
      confirmaciones habladas de siempre siguen aparte).
    · Encendido y la voz no coincide (o no hay verificación) →
      bloqueado. La cara sola NO desbloquea: solo suma confianza.
    · `requiere_confirmacion` es siempre True: ni la voz ni la
      cara sustituyen el «sí» hablado ante una acción peligrosa.
    """
    if isinstance(cfg, dict):
        solo_mi_voz = cfg.get('jarvis_solo_mi_voz')
    else:
        solo_mi_voz = getattr(cfg, 'jarvis_solo_mi_voz', None)
    voz = _coincide(verificacion_voz)
    cara = _coincide(verificacion_cara)
    base = {'requiere_confirmacion': True,
            'voz_coincide': voz, 'cara_coincide': cara}
    if not solo_mi_voz:
        return {**base, 'permitido': True,
                'motivo': ('«Solo mi voz» está apagado: la '
                           'identidad no bloquea nada. La '
                           'confirmación hablada sigue siendo '
                           'obligatoria para acciones peligrosas.')}
    if voz is not True:
        return {**base, 'permitido': False,
                'motivo': ('«Solo mi voz» está encendido y la voz '
                           'no coincide con tu perfil: acción '
                           'sensible bloqueada.')}
    motivo = 'La voz coincide con tu perfil.'
    if cara is True:
        motivo += ' La cara también coincide: confianza extra.'
    elif cara is False:
        motivo += (' Ojo: la cara no coincidió; la voz manda, '
                   'pero confirma con cuidado.')
    motivo += (' Aun así hace falta tu confirmación hablada: la '
               'identidad no la sustituye.')
    return {**base, 'permitido': True, 'motivo': motivo}
