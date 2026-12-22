"""Backend 1.7.29: personalidades, centinela, rutinas aprendidas,
gestos y detector ligero de «Mateo». Con controles negativos: el
tono nunca salta confirmaciones, sin medición no hay alerta ni
temperatura inventada, un solo evento no es un hábito, el pulgar
sin pregunta no confirma, la cámara apagada no se abre y el
detector sin entrenar no dispara ni con ruido."""
import array
import io
import math
import random
import wave
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from services.jarvis_centinela import Centinela, mediciones_reales
from services.jarvis_gestos import (ControlGestos, accion_de_gesto,
                                    clasificar_gesto)
from services.jarvis_personalidades import (
    PERSONALIDADES, detectar_cambio_personalidad,
    personalidad_valida, prompt_personalidad, saludo_personalidad)
from services.jarvis_rutinas_aprendidas import (RutinasAprendidas,
                                                es_orden_silenciar)
from services.wake_detector_ligero import (DetectorWakeLigero,
                                           extraer_features,
                                           sesion_guiada_pasos)

DIA = datetime(2026, 12, 17, 8, 0)


# --------------------------------------------------------- personalidades
def test_personalidades_registro_y_clave_segura():
    assert set(PERSONALIDADES) == {'jarvis', 'friday', 'compa'}
    assert personalidad_valida('compa') == 'compa'
    assert personalidad_valida(' Friday ') == 'friday'
    assert personalidad_valida('sinaloense') == 'compa'
    # Lo desconocido cae a jarvis, nunca a una personalidad inventada.
    for raro in (None, '', 'inventada', 42, ['compa']):
        assert personalidad_valida(raro) == 'jarvis'


def test_prompt_personalidad_nunca_salta_confirmaciones():
    for clave in PERSONALIDADES:
        prompt = prompt_personalidad(clave)
        assert 'confirmaciones de seguridad se mantienen' in prompt
        assert 'nunca' in prompt.lower()
    assert 'sinaloense' in prompt_personalidad('compa')
    assert 'relajado' in prompt_personalidad('friday')
    # Clave rara: prompt de jarvis, no un error.
    assert prompt_personalidad('???') == prompt_personalidad('jarvis')


def test_saludo_personalidad_segun_hora():
    assert saludo_personalidad('jarvis', DIA.replace(hour=9)) == \
        'Buenos días, Mateo.'
    assert 'Buenas tardes' in saludo_personalidad(
        'friday', DIA.replace(hour=15))
    assert 'compa' in saludo_personalidad(
        'compa', DIA.replace(hour=23)).lower()
    assert 'buenas noches' in saludo_personalidad(
        'compa', DIA.replace(hour=23)).lower()
    assert saludo_personalidad('inventada', DIA.replace(hour=9)) == \
        saludo_personalidad('jarvis', DIA.replace(hour=9))


@pytest.mark.parametrize('frase,esperada', [
    ('ponte en modo compa', 'compa'),
    ('modo friday', 'friday'),
    ('vuelve a ser jarvis', 'jarvis'),
    ('habla como compa', 'compa'),
    ('háblame como Friday por favor', 'friday'),
    ('cambia tu personalidad a compa', 'compa'),
    ('quiero que seas friday', 'friday'),
    ('oye Mateo, ponte en modo jarvis', 'jarvis'),
    ('ponte como compa', 'compa'),
    ('habla en modo friday', 'friday'),
])
def test_detectar_cambio_personalidad(frase, esperada):
    assert detectar_cambio_personalidad(frase) == esperada


@pytest.mark.parametrize('frase', [
    'mi compa Juan viene hoy',       # nombrar a un compa no cambia
    'habla con mi compa',
    'habla como mi compa Juan',
    'el jarvis de la película está bueno',
    'modo avión',
    'ponte a trabajar',
    'qué onda compa',
    '',
    None,
])
def test_detectar_cambio_sin_falsos_positivos(frase):
    assert detectar_cambio_personalidad(frase) is None


# -------------------------------------------------------------- centinela
def test_centinela_cpu_sostenida_y_antispam():
    centinela = Centinela()  # cpu 90, sostenido 3, cooldown 600
    assert centinela.evaluar({'cpu_pct': 95}, ahora=DIA) == []
    assert centinela.evaluar({'cpu_pct': 95},
                             ahora=DIA + timedelta(seconds=10)) == []
    alertas = centinela.evaluar({'cpu_pct': 95},
                                ahora=DIA + timedelta(seconds=20))
    assert [a['tipo'] for a in alertas] == ['cpu']
    assert alertas[0]['severidad'] == 'aviso'
    assert '95' in alertas[0]['mensaje']
    # Sostenida pero dentro del cooldown: no repite.
    assert centinela.evaluar({'cpu_pct': 95},
                             ahora=DIA + timedelta(seconds=60)) == []
    # Pasado el cooldown vuelve a avisar si sigue arriba.
    alertas = centinela.evaluar({'cpu_pct': 95},
                                ahora=DIA + timedelta(seconds=700))
    assert [a['tipo'] for a in alertas] == ['cpu']


def test_centinela_racha_se_rompe_al_bajar_o_faltar_dato():
    centinela = Centinela()
    centinela.evaluar({'ram_pct': 99}, ahora=DIA)
    centinela.evaluar({'ram_pct': 99}, ahora=DIA)
    centinela.evaluar({'ram_pct': 40}, ahora=DIA)  # bajó: racha a 0
    assert centinela.evaluar({'ram_pct': 99}, ahora=DIA) == []
    centinela.evaluar({'ram_pct': 99}, ahora=DIA)
    centinela.evaluar({}, ahora=DIA)               # sin dato: se rompe
    assert centinela.evaluar({'ram_pct': 99}, ahora=DIA) == []


def test_centinela_empeorar_severidad_salta_el_cooldown():
    centinela = Centinela(sostenido=1)
    primera = centinela.evaluar({'disco_libre_gb': 8}, ahora=DIA)
    assert primera[0]['severidad'] == 'aviso'
    assert centinela.evaluar({'disco_libre_gb': 7},
                             ahora=DIA + timedelta(seconds=60)) == []
    critica = centinela.evaluar({'disco_libre_gb': 2},
                                ahora=DIA + timedelta(seconds=120))
    assert critica[0]['tipo'] == 'disco'
    assert critica[0]['severidad'] == 'critica'


def test_centinela_sin_datos_no_inventa():
    centinela = Centinela(sostenido=1)
    assert centinela.evaluar(None, ahora=DIA) == []
    assert centinela.evaluar({}, ahora=DIA) == []
    assert centinela.evaluar(
        {'cpu_pct': None, 'ram_pct': None, 'disco_libre_gb': None,
         'proceso_pct': None}, ahora=DIA) == []
    # Ni bool ni NaN ni texto son mediciones.
    assert centinela.evaluar(
        {'cpu_pct': True, 'temp_c': float('nan'),
         'disco_libre_gb': 'poco'}, ahora=DIA) == []
    # Sin temp_c no hay alerta de temperatura aunque todo lo demás
    # esté fatal.
    alertas = centinela.evaluar(
        {'cpu_pct': 99, 'disco_libre_gb': 1}, ahora=DIA)
    assert 'temperatura' not in [a['tipo'] for a in alertas]


def test_centinela_proceso_y_temperatura_con_dato():
    centinela = Centinela(sostenido=1)
    alertas = centinela.evaluar(
        {'proceso_pct': 88, 'proceso_nombre': 'Fortnite',
         'temp_c': 91}, ahora=DIA)
    tipos = {a['tipo']: a for a in alertas}
    assert 'Fortnite' in tipos['proceso']['mensaje']
    assert '91' in tipos['temperatura']['mensaje']
    # Claves camelCase de la foto de telemetría también valen.
    otro = Centinela(sostenido=1)
    alertas = otro.evaluar({'cpu': 99, 'discoLibreGb': 3}, ahora=DIA)
    assert {a['tipo'] for a in alertas} == {'cpu', 'disco'}


def test_mediciones_reales_sin_psutil_no_inventa():
    datos = mediciones_reales(modulo_psutil=None)
    assert datos['cpu_pct'] is None
    assert datos['temp_c'] is None
    assert datos['temp_motivo']  # motivo honesto, no silencio


def _psutil_falso(con_sensores):
    falso = SimpleNamespace(
        cpu_percent=lambda interval=None: 55.0,
        virtual_memory=lambda: SimpleNamespace(percent=70.0),
        disk_usage=lambda ruta: SimpleNamespace(free=50_000_000_000),
        process_iter=lambda attrs=None: iter([
            SimpleNamespace(info={'name': 'Spotify',
                                  'cpu_percent': 12.0}),
            SimpleNamespace(info={'name': 'Fortnite',
                                  'cpu_percent': 87.5}),
        ]),
    )
    if con_sensores:
        falso.sensors_temperatures = lambda: {
            'cpu': [SimpleNamespace(current=72.0),
                    SimpleNamespace(current=78.5)]}
    return falso


def test_mediciones_reales_con_psutil_y_sensores():
    datos = mediciones_reales(modulo_psutil=_psutil_falso(True))
    assert datos['cpu_pct'] == 55.0
    assert datos['ram_pct'] == 70.0
    assert datos['disco_libre_gb'] == 50.0
    assert datos['proceso_nombre'] == 'Fortnite'
    assert datos['proceso_pct'] == 87.5
    assert datos['temp_c'] == 78.5
    assert datos['temp_motivo'] is None


def test_mediciones_reales_windows_sin_sensores():
    # Como en Windows: psutil sin sensors_temperatures.
    datos = mediciones_reales(modulo_psutil=_psutil_falso(False))
    assert datos['temp_c'] is None
    assert 'no se inventa' in datos['temp_motivo']
    assert datos['cpu_pct'] == 55.0  # el resto sí se mide


# ------------------------------------------------------- rutinas aprendidas
@pytest.fixture
def rutinas(tmp_path):
    return RutinasAprendidas(tmp_path / 'rutinas.db')


def _habito(rutinas, accion='abrir Spotify', dias=3, hora=8):
    for i in range(dias):
        rutinas.registrar(
            accion,
            ahora=(DIA - timedelta(days=dias - i))
            .replace(hour=hora, minute=5))


def test_rutina_sugiere_solo_con_patron_real(rutinas):
    _habito(rutinas)
    sugerencia = rutinas.sugerencia(ahora=DIA.replace(minute=20))
    assert sugerencia is not None
    assert sugerencia['accion'] == 'abrir Spotify'
    assert sugerencia['veces'] == 3
    assert sugerencia['dias'] == 3
    assert 'Spotify' in sugerencia['mensaje']
    # Ya sugerida hoy: no insiste.
    assert rutinas.sugerencia(ahora=DIA.replace(minute=25)) is None
    # Mañana puede volver a sugerirla.
    assert rutinas.sugerencia(
        ahora=DIA + timedelta(days=1, minutes=20)) is not None


def test_rutina_un_solo_evento_nunca_sugiere(rutinas):
    rutinas.registrar('abrir Spotify', ahora=DIA - timedelta(days=1))
    assert rutinas.sugerencia(ahora=DIA) is None


def test_rutina_tres_veces_el_mismo_dia_no_es_habito(rutinas):
    for minuto in (0, 10, 20):
        rutinas.registrar('abrir Spotify',
                          ahora=(DIA - timedelta(days=1))
                          .replace(minute=minuto))
    assert rutinas.sugerencia(ahora=DIA) is None


def test_rutina_fuera_de_ventana_no_sugiere(rutinas):
    _habito(rutinas, hora=8)
    assert rutinas.sugerencia(ahora=DIA.replace(hour=15)) is None
    # Ventana más ancha a petición: sí.
    assert rutinas.sugerencia(ahora=DIA.replace(hour=8, minute=50),
                              ventana_min=60) is not None


def test_rutina_ventana_cruza_medianoche(rutinas):
    for i in range(3):
        rutinas.registrar('apagar la PC',
                          ahora=(DIA - timedelta(days=3 - i))
                          .replace(hour=23, minute=55))
    sugerencia = rutinas.sugerencia(
        ahora=(DIA + timedelta(days=1)).replace(hour=0, minute=10))
    assert sugerencia is not None
    assert sugerencia['accion'] == 'apagar la PC'


def test_rutina_ya_hecha_hoy_no_sugiere(rutinas):
    _habito(rutinas)
    rutinas.registrar('abrir Spotify', ahora=DIA.replace(minute=2))
    assert rutinas.sugerencia(ahora=DIA.replace(minute=20)) is None


def test_rutina_silenciar_persistente_y_reactivar(rutinas, tmp_path):
    _habito(rutinas)
    assert es_orden_silenciar('no me sugieras eso')
    assert not es_orden_silenciar('sugiéreme algo')
    rutinas.silenciar('abrir Spotify')
    assert rutinas.sugerencia(ahora=DIA.replace(minute=20)) is None
    # Persistente: reabriendo la base sigue silenciada.
    reabierta = RutinasAprendidas(tmp_path / 'rutinas.db')
    assert reabierta.esta_silenciada('Abrir Spotify')
    assert reabierta.sugerencia(ahora=DIA.replace(minute=20)) is None
    assert reabierta.reactivar('abrir Spotify') == 1
    assert reabierta.sugerencia(
        ahora=DIA.replace(minute=20)) is not None
    # Reactivar sin argumento quita todos los silencios.
    reabierta.silenciar('abrir Spotify')
    assert reabierta.reactivar() == 1


def test_rutina_listar_habitos_y_validacion(rutinas):
    _habito(rutinas)
    rutinas.registrar('abrir Fortnite', ahora=DIA - timedelta(days=1))
    habitos = rutinas.listar_habitos()
    assert habitos[0]['accion'] == 'abrir Spotify'
    assert habitos[0]['dias'] == 3
    assert habitos[0]['silenciado'] is False
    assert habitos[1]['veces'] == 1
    with pytest.raises(ValueError):
        rutinas.registrar('   ')


# ------------------------------------------------------------------ gestos
def _mano(extendidos=(), pulgar='doblado'):
    """21 landmarks sintéticos: dedos estirados hacia arriba o
    doblados hacia la palma, pulgar fuera/arriba/doblado."""
    puntos = [None] * 21
    puntos[0] = (0.5, 0.9)
    nudillos = {'indice': (0.38, 0.62), 'medio': (0.47, 0.60),
                'anular': (0.56, 0.62), 'menique': (0.65, 0.65)}
    bases = {'indice': 5, 'medio': 9, 'anular': 13, 'menique': 17}
    for dedo, nudillo in nudillos.items():
        base = bases[dedo]
        puntos[base] = nudillo
        if dedo in extendidos:
            puntos[base + 1] = (nudillo[0], nudillo[1] - 0.12)
            puntos[base + 2] = (nudillo[0], nudillo[1] - 0.20)
            puntos[base + 3] = (nudillo[0], nudillo[1] - 0.27)
        else:
            puntos[base + 1] = (nudillo[0], nudillo[1] - 0.08)
            puntos[base + 2] = (nudillo[0] + 0.02, nudillo[1] - 0.02)
            puntos[base + 3] = (nudillo[0] + 0.02, nudillo[1] + 0.06)
    if pulgar == 'fuera':
        puntos[1:5] = [(0.44, 0.82), (0.38, 0.74), (0.31, 0.66),
                       (0.24, 0.57)]
    elif pulgar == 'arriba':
        puntos[1:5] = [(0.44, 0.82), (0.42, 0.72), (0.42, 0.57),
                       (0.42, 0.41)]
    else:
        puntos[1:5] = [(0.44, 0.82), (0.44, 0.75), (0.50, 0.68),
                       (0.57, 0.65)]
    return puntos


PALMA = _mano(('indice', 'medio', 'anular', 'menique'), 'fuera')
PULGAR = _mano((), 'arriba')
LLAMAR = _mano(('menique',), 'fuera')


def test_clasificar_gestos_y_espejo():
    for mano, esperado in ((PALMA, 'palma'),
                           (PULGAR, 'pulgar_arriba'),
                           (LLAMAR, 'llamar')):
        assert clasificar_gesto(mano) == esperado
        # Mano contraria (espejo): mismo gesto.
        assert clasificar_gesto([(1 - x, y) for x, y in mano]) \
            == esperado
        # Formato dict {x, y} de MediaPipe también.
        assert clasificar_gesto([{'x': x, 'y': y} for x, y in mano]) \
            == esperado


def test_clasificar_gestos_negativos():
    assert clasificar_gesto(_mano()) is None                    # puño
    assert clasificar_gesto(_mano(('indice', 'medio'))) is None  # ✌
    assert clasificar_gesto(None) is None
    assert clasificar_gesto(PALMA[:20]) is None
    assert clasificar_gesto([(float('nan'), 0.5)] * 21) is None
    assert clasificar_gesto('no es una mano') is None


def test_accion_de_gesto_pulgar_solo_confirma_con_pregunta():
    assert accion_de_gesto('palma') == 'parar'
    assert accion_de_gesto('llamar') == 'expandir'
    assert accion_de_gesto('pulgar_arriba',
                           confirmacion_pendiente=True) == 'confirmar'
    # Sin confirmación pendiente, el pulgar no confirma nada.
    assert accion_de_gesto('pulgar_arriba',
                           confirmacion_pendiente=False) is None
    assert accion_de_gesto(None, confirmacion_pendiente=True) is None
    assert accion_de_gesto('inventado') is None


def test_control_gestos_apagado_nunca_abre_camara():
    aperturas = []

    def importador(nombre):
        if nombre == 'cv2':
            return SimpleNamespace(
                VideoCapture=lambda i: aperturas.append(i))
        return SimpleNamespace()

    control = ControlGestos(activo=False, importador=importador)
    assert control.procesar(PALMA, ahora=0) is None
    assert control.abrir_camara()['ok'] is False
    estado = control.estado()
    assert estado['activo'] is False
    assert estado['camara_encendida'] is False
    assert aperturas == []  # la cámara ni se tocó


def test_control_gestos_debounce():
    control = ControlGestos(activo=True, cooldown_s=1.5)
    assert control.procesar(PALMA, ahora=0.0) == 'palma'
    assert control.procesar(PALMA, ahora=0.5) is None   # sostenido
    assert control.procesar(PALMA, ahora=1.0) is None
    assert control.procesar(PALMA, ahora=2.0) == 'palma'
    # Bajar la mano rearme el disparo aunque no pase el cooldown.
    assert control.procesar(_mano(), ahora=2.2) is None
    assert control.procesar(PALMA, ahora=2.4) == 'palma'
    # procesar_accion mapea y respeta la confirmación pendiente.
    assert control.procesar_accion(
        PULGAR, confirmacion_pendiente=False, ahora=5.0) is None
    control.procesar(_mano(), ahora=5.2)
    assert control.procesar_accion(
        PULGAR, confirmacion_pendiente=True, ahora=5.4) == 'confirmar'


def test_control_gestos_sin_librerias_motivo_honesto():
    def importador(nombre):
        raise ImportError(nombre)

    control = ControlGestos(activo=True, importador=importador)
    estado = control.estado()
    assert estado['disponible'] is False
    assert estado['camara_encendida'] is False
    assert 'no se finge' in estado['motivo']
    assert control.abrir_camara()['ok'] is False
    assert control.estado()['camara_encendida'] is False


def test_control_gestos_camara_con_librerias_falsas():
    cerradas = []

    class CamaraFalsa:
        def isOpened(self):
            return True

        def release(self):
            cerradas.append(True)

    def importador(nombre):
        if nombre == 'cv2':
            return SimpleNamespace(VideoCapture=lambda i: CamaraFalsa())
        return SimpleNamespace()

    control = ControlGestos(activo=True, importador=importador)
    assert control.estado()['disponible'] is True
    assert control.abrir_camara()['ok'] is True
    assert control.estado()['camara_encendida'] is True
    control.desactivar()
    assert cerradas == [True]
    assert control.estado()['camara_encendida'] is False


# ------------------------------------------------------- detector ligero
def _sintetizar(segmentos, semilla=0, jitter=0.03, duracion=0.18):
    """«Palabra» sintética: tres vocales (pares de formantes) en
    secuencia. Positiva a-e-o, negativa u-o-i: trayectorias
    distintas, como palabras distintas."""
    rnd = random.Random(semilla)
    muestras, fases = [], [0.0, 0.0]
    for f1, f2 in segmentos:
        f1 *= 1 + rnd.uniform(-jitter, jitter)
        f2 *= 1 + rnd.uniform(-jitter, jitter)
        n = int(duracion * 16000)
        for i in range(n):
            envolvente = math.sin(math.pi * i / n) ** 0.5
            fases[0] += 2 * math.pi * f1 / 16000
            fases[1] += 2 * math.pi * f2 / 16000
            muestras.append(0.22 * envolvente
                            * (math.sin(fases[0])
                               + 0.7 * math.sin(fases[1])))
    return muestras


_POS = [(730, 1090), (530, 1840), (570, 840)]
_NEG = [(300, 870), (440, 1020), (270, 2290)]


def _wav(muestras):
    bufer = io.BytesIO()
    with wave.open(bufer, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(array.array(
            'h', [max(-32768, min(32767, round(v * 32767)))
                  for v in muestras]).tobytes())
    return bufer.getvalue()


def _muestras_wav(segmentos, base, cantidad=6):
    return [_wav(_sintetizar(segmentos, semilla=base + i))
            for i in range(cantidad)]


@pytest.fixture(scope='module')
def detector_entrenado(tmp_path_factory):
    carpeta = tmp_path_factory.mktemp('wake-ligero')
    detector = DetectorWakeLigero(data_dir=carpeta)
    resultado = detector.entrenar(_muestras_wav(_POS, 0),
                                  _muestras_wav(_NEG, 100))
    assert resultado['ok'], resultado
    return detector


def test_detector_sin_entrenar_no_dispara_ni_finge(tmp_path):
    detector = DetectorWakeLigero(data_dir=tmp_path)
    assert detector.disponible is False
    assert detector.estado()['disponible'] is False
    assert detector.puntuacion(_sintetizar(_POS, semilla=7)) == 0.0
    audio = array.array(
        'h', [round(v * 32767)
              for v in _sintetizar(_POS, semilla=7)]).tobytes()
    assert detector.feed(audio) is False
    # Guardar sin modelo no crea ningún archivo de mentira.
    assert detector.guardar()['ok'] is False
    assert not (tmp_path / 'jarvis-mateo-ligero.json').exists()


def test_detector_entrena_y_separa(detector_entrenado):
    detector = detector_entrenado
    assert detector.disponible is True
    assert detector.estado()['positivas'] == 6
    # Muestras nuevas (otra semilla): separa de verdad.
    assert detector.puntuacion(
        _sintetizar(_POS, semilla=999)) >= detector.umbral
    assert detector.puntuacion(
        _sintetizar(_NEG, semilla=888)) < detector.umbral


def test_detector_silencio_ruido_y_tono_no_disparan(detector_entrenado):
    detector = detector_entrenado
    assert detector.puntuacion([0.0] * 16000) == 0.0
    rnd = random.Random(1)
    ruido = [rnd.uniform(-0.25, 0.25) for _ in range(9600)]
    assert detector.puntuacion(ruido) < detector.umbral
    tono = [0.3 * math.sin(2 * math.pi * 440 * i / 16000)
            for i in range(9600)]
    assert detector.puntuacion(tono) < detector.umbral
    # Y por feed, en trozos, el ruido tampoco despierta.
    detector.reset()
    ruido_bytes = array.array(
        'h', [round(v * 32767) for v in ruido * 2]).tobytes()
    disparos = [detector.feed(ruido_bytes[i:i + 2560])
                for i in range(0, len(ruido_bytes), 2560)]
    assert not any(disparos)


def test_detector_feed_dispara_una_vez(detector_entrenado):
    detector = detector_entrenado
    detector.reset()
    audio = [0.0] * 4000 + _sintetizar(_POS, semilla=555) \
        + [0.0] * 8000
    datos = array.array(
        'h', [round(v * 32767) for v in audio]).tobytes()
    disparos = [detector.feed(datos[i:i + 2560])
                for i in range(0, len(datos), 2560)]
    assert disparos.count(True) == 1
    assert detector.puntuacion() >= detector.umbral


def test_detector_modelo_json_roundtrip(detector_entrenado, tmp_path):
    ruta = tmp_path / 'modelo.json'
    assert detector_entrenado.guardar(ruta)['ok'] is True
    nuevo = DetectorWakeLigero(ruta=ruta)
    assert nuevo.disponible is True
    assert nuevo.puntuacion(
        _sintetizar(_POS, semilla=777)) >= nuevo.umbral
    # JSON corrupto: no disponible y motivo, sin modelo falso.
    ruta.write_text('{esto no es json', encoding='utf-8')
    corrupto = DetectorWakeLigero(ruta=ruta)
    assert corrupto.disponible is False
    assert corrupto.estado()['motivo']


def test_detector_muestras_insuficientes_no_crea_modelo(tmp_path):
    detector = DetectorWakeLigero(data_dir=tmp_path)
    resultado = detector.entrenar(_muestras_wav(_POS, 0, cantidad=2),
                                  _muestras_wav(_NEG, 100, cantidad=6))
    assert resultado['ok'] is False
    assert detector.disponible is False
    assert not (tmp_path / 'jarvis-mateo-ligero.json').exists()
    # WAV inválidos y silencio se rechazan contando el motivo.
    resultado = detector.entrenar(
        [b'no es un wav'] * 4, [_wav([0.0] * 9600)] * 4)
    assert resultado['ok'] is False
    assert len(resultado['rechazadas']) == 8


def test_detector_reentreno_fallido_conserva_el_modelo(
        detector_entrenado):
    resultado = detector_entrenado.entrenar(
        _muestras_wav(_POS, 0, cantidad=1),
        _muestras_wav(_NEG, 100, cantidad=1))
    assert resultado['ok'] is False
    assert detector_entrenado.disponible is True


def test_detector_entrenar_desde_muestras(tmp_path):
    detector = DetectorWakeLigero(data_dir=tmp_path)
    assert detector.entrenar_desde_muestras(tmp_path)['ok'] is False
    for tipo, segmentos, base in (('positivas', _POS, 0),
                                  ('negativas', _NEG, 100)):
        carpeta = tmp_path / 'wake-muestras' / tipo
        carpeta.mkdir(parents=True)
        for i, datos in enumerate(_muestras_wav(segmentos, base)):
            (carpeta / f'muestra-{i}.wav').write_bytes(datos)
    resultado = detector.entrenar_desde_muestras(tmp_path)
    assert resultado['ok'] is True
    assert detector.disponible is True


def test_features_y_sesion_guiada():
    features = extraer_features(_sintetizar(_POS, semilla=3))
    assert features is not None and len(features) == 109
    assert extraer_features([0.0] * 16000) is None
    pasos = sesion_guiada_pasos()
    assert [p['numero'] for p in pasos] == [1, 2, 3, 4, 5]
    textos = ' '.join(p['titulo'] + p['descripcion'] for p in pasos)
    assert 'Mateo' in textos
    assert pasos[1]['cantidad'] >= 3
    assert pasos[2]['cantidad'] >= 3
