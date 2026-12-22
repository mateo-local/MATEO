"""Jarvis nivel Iron Man — 1.7.25.

Rutinas deterministas, recordatorios/temporizadores persistentes,
más control de PC (cerrar con confirmación, captura, buscar archivos,
carpetas conocidas), personalidad y saludo según la hora, nivel real
de micrófono para el aro y TTS por frases.

Controles negativos: un turno sin «MATEO» no despierta ni se guarda;
«buenas noches» no apaga sin confirmación; un recordatorio mal
parseado no se crea; cerrar un programa pide confirmación y sin el
«sí» real no se cierra nada; la rutina no inventa clima sin ubicación.
"""
import array
import time
from datetime import datetime
from pathlib import Path

import pytest

from core import control_pc
from core.control_pc import (buscar_archivos, captura_pantalla,
                             cerrar_programa, procesar_respuesta_usuario)
from services.jarvis import (PROMPT_JARVIS, dividir_en_frases,
                             saludo_de_sesion, saludo_segun_hora)
from services.jarvis_rutinas import (AlmacenRecordatorios, estado_pc,
                                     interpretar_orden, parsear_duracion,
                                     resumen_del_dia, texto_estado_pc)
from services.voice_chat import VoiceChatController

RAIZ = Path(__file__).resolve().parents[1]
AHORA = datetime(2026, 12, 17, 9, 5)  # jueves
ESTADO = {'cpu': 12, 'ram': 43, 'disco_libre_gb': 210,
          'disco_total_gb': 1000, 'bateria': None, 'bateria_cargando': None}
VOZ_LISTA = {'ready': True, 'binary_installed': True, 'installed': True}


@pytest.fixture(autouse=True)
def _sin_autorizaciones():
    control_pc._limpiar_autorizaciones()
    # [1.7.33] Entrada real simulada: canal chat propagado.
    with control_pc.con_canal('chat'):
        yield
    control_pc._limpiar_autorizaciones()


class AccionesFalsas(dict):
    """Acciones de PC falsas que registran lo que se habría hecho."""

    def __init__(self):
        self.llamadas = []

        def registrar(nombre, respuesta):
            def accion(*args):
                self.llamadas.append((nombre, args))
                return respuesta
            return accion

        super().__init__(
            abrir_programa=registrar('abrir', 'Abierto.'),
            cerrar_programa=registrar(
                'cerrar', '¿Confirmas que quieres cerrar "spotify"?'),
            abrir_carpeta=registrar('carpeta', 'Abierto: Descargas'),
            ajustar=registrar('ajustar', 'Listo.'),
            sistema=registrar('sistema', '¿Confirmas que quieres apagar?'),
            captura=registrar('captura', 'Captura guardada.'),
            buscar=registrar('buscar', 'Encontré uno.'),
            alias=('spotify', 'chrome'),
        )


def almacen(tmp_path, reloj=None):
    return AlmacenRecordatorios(tmp_path / 'recordatorios.json',
                                reloj=reloj or (lambda: 1000.0))


def interpretar(texto, tmp_path, acciones=None, **kw):
    return interpretar_orden(texto, almacen=almacen(tmp_path), ahora=AHORA,
                             estado_fn=lambda: dict(ESTADO),
                             acciones=acciones or AccionesFalsas(), **kw)


# ---------------------------------------------------------- personalidad
def test_saludo_segun_hora():
    assert saludo_segun_hora(datetime(2026, 1, 1, 9)) == 'Buenos días, Mateo.'
    assert saludo_segun_hora(datetime(2026, 1, 1, 16)) == 'Buenas tardes, Mateo.'
    assert saludo_segun_hora(datetime(2026, 1, 1, 23)) == 'Buenas noches, Mateo.'


def test_saludo_de_sesion_con_hora_y_activacion():
    saludo = saludo_de_sesion(True, AHORA)
    assert saludo.startswith('Buenos días, Mateo. Son las 9:05 de la mañana.')
    assert 'Di MATEO' in saludo


def test_prompt_personalidad_jarvis():
    assert 'Jarvis' in PROMPT_JARVIS
    assert 'humor seco' in PROMPT_JARVIS
    assert 'de vez en cuando, no en cada frase' in PROMPT_JARVIS
    assert 'sin Markdown' in PROMPT_JARVIS
    assert 'nunca inventes esa confirmación' in PROMPT_JARVIS


# ---------------------------------------------------------------- rutinas
def test_buenos_dias_resumen_sin_clima_inventado(tmp_path):
    resultado = interpretar('buenos días', tmp_path)
    respuesta = resultado['respuesta']
    assert 'Buenos días, Mateo' in respuesta
    assert 'jueves 17 de diciembre de 2026' in respuesta
    assert 'procesador al 12 %' in respuesta
    assert '210 GB libres' in respuesta
    # Sin ubicación guardada no hay clima: ni grados ni «soleado».
    for invento in ('°', 'grados', 'soleado', 'lluvia', 'clima'):
        assert invento not in respuesta.lower()


def test_resumen_solo_incluye_clima_si_se_le_da():
    sin = resumen_del_dia(AHORA, dict(ESTADO), None)
    con = resumen_del_dia(AHORA, dict(ESTADO), None,
                          clima='Fuera hace 24 grados.')
    assert 'grados' not in sin and '24 grados' in con


def test_que_tengo_hoy_con_tareas_y_recordatorios(tmp_path):
    alm = almacen(tmp_path)
    alm.crear('sacar la basura', 600)
    resultado = interpretar_orden(
        'qué tengo hoy', almacen=alm, ahora=AHORA,
        estado_fn=lambda: dict(ESTADO), acciones=AccionesFalsas(),
        tareas=['Revisar el informe'])
    assert 'una tarea pendiente: Revisar el informe' in resultado['respuesta']
    assert 'sacar la basura' in resultado['respuesta']


def test_buenas_noches_no_apaga_sin_confirmacion(tmp_path):
    """Control negativo: la rutina ofrece, no ejecuta. La acción del
    sistema ni siquiera se llama."""
    acciones = AccionesFalsas()
    resultado = interpretar('buenas noches', tmp_path, acciones)
    assert acciones.llamadas == []
    assert resultado['pendiente'] == ('oferta_noche',)
    assert 'apague la PC o la deje en suspensión' in resultado['respuesta']
    assert 'confirmación' in resultado['respuesta']


def test_como_esta_la_pc(tmp_path):
    resultado = interpretar('cómo está la PC', tmp_path)
    assert resultado['respuesta'] == texto_estado_pc(ESTADO)
    assert 'tranquila' in resultado['respuesta']


def test_estado_pc_con_psutil_inyectado():
    class Memoria:
        percent = 43.2

    class Disco:
        free = 210_000_000_000
        total = 1_000_000_000_000

    class Bateria:
        percent = 87.4
        power_plugged = True

    class PsutilFalso:
        @staticmethod
        def cpu_percent(interval=None):
            return 12.4

        @staticmethod
        def virtual_memory():
            return Memoria()

        @staticmethod
        def disk_usage(_ruta):
            return Disco()

        @staticmethod
        def sensors_battery():
            return Bateria()

    estado = estado_pc(modulo_psutil=PsutilFalso, ruta_disco='/')
    assert estado == {'cpu': 12, 'ram': 43, 'disco_libre_gb': 210,
                      'disco_total_gb': 1000, 'bateria': 87,
                      'bateria_cargando': True}
    assert 'batería al 87 %, cargando' in texto_estado_pc(estado)


# ------------------------------------------------- parseo de duraciones
@pytest.mark.parametrize('texto,segundos', [
    ('diez minutos', 600), ('5 minutos', 300), ('media hora', 1800),
    ('una hora y media', 5400), ('un minuto y medio', 90),
    ('1 hora y 30 minutos', 5400), ('cuarenta y cinco minutos', 2700),
    ('treinta segundos', 30), ('dos horas', 7200), ('un cuarto de hora', 900),
])
def test_parsear_duracion(texto, segundos):
    assert parsear_duracion(texto) == segundos


@pytest.mark.parametrize('texto', [
    '', 'mucho rato', 'diez minutos de siesta', '0 minutos', 'minutos',
    'en un rato', 'cien años',
])
def test_parsear_duracion_invalida(texto):
    assert parsear_duracion(texto) is None


# ------------------------------------------------------------ recordatorios
def test_crear_y_listar_recordatorio(tmp_path):
    alm = almacen(tmp_path)
    resultado = interpretar_orden(
        'recuérdame en diez minutos que llame a mamá', almacen=alm,
        ahora=AHORA, acciones=AccionesFalsas())
    assert 'te recuerdo: llame a mamá' in resultado['respuesta']
    pendientes = alm.listar()
    assert len(pendientes) == 1
    assert pendientes[0]['texto'] == 'llame a mamá'
    assert pendientes[0]['vence_en'] == 1000.0 + 600


def test_temporizador_y_listado(tmp_path):
    alm = almacen(tmp_path)
    interpretar_orden('pon un temporizador de cinco minutos', almacen=alm,
                      ahora=AHORA, acciones=AccionesFalsas())
    resultado = interpretar_orden('qué recordatorios tengo', almacen=alm,
                                  ahora=AHORA, acciones=AccionesFalsas())
    assert 'temporizador que vence en 5 minutos' in resultado['respuesta']


def test_recordatorio_mal_parseado_no_se_crea(tmp_path):
    """Control negativo: sin duración entendible no se guarda nada."""
    alm = almacen(tmp_path)
    for orden in ('recuérdame que compre leche',
                  'recuérdame en un rato que compre leche',
                  'pon un temporizador de mucho'):
        resultado = interpretar_orden(orden, almacen=alm, ahora=AHORA,
                                      acciones=AccionesFalsas())
        assert resultado['tipo'] == 'error'
        assert 'no creé nada' in resultado['respuesta'] or \
            'No entendí' in resultado['respuesta']
    assert alm.listar() == []


def test_vencimiento_con_reloj_inyectado(tmp_path):
    reloj = [1000.0]
    alm = almacen(tmp_path, reloj=lambda: reloj[0])
    alm.crear('sacar la basura', 600)
    alm.crear('temporizador', 60, tipo='temporizador')
    assert alm.vencidos() == []
    reloj[0] = 1061.0
    vencidos = alm.vencidos()
    assert [v['tipo'] for v in vencidos] == ['temporizador']
    assert alm.vencidos() == []  # cada aviso, una sola vez
    reloj[0] = 2000.0
    assert [v['texto'] for v in alm.vencidos()] == ['sacar la basura']
    assert alm.listar() == []


def test_persistencia_entre_instancias(tmp_path):
    almacen(tmp_path).crear('llamar a mamá', 600)
    assert almacen(tmp_path).listar()[0]['texto'] == 'llamar a mamá'


def test_cancelar_recordatorio(tmp_path):
    alm = almacen(tmp_path)
    alm.crear('sacar la basura', 600)
    alm.crear('llamar a mamá', 900)
    resultado = interpretar_orden('cancela el recordatorio de la basura',
                                  almacen=alm, ahora=AHORA,
                                  acciones=AccionesFalsas())
    assert 'Cancelado: sacar la basura' in resultado['respuesta']
    assert [r['texto'] for r in alm.listar()] == ['llamar a mamá']


def test_cancelar_ambiguo_no_cancela_nada(tmp_path):
    alm = almacen(tmp_path)
    alm.crear('comprar leche', 600)
    alm.crear('comprar pan', 900)
    cancelados, error = alm.cancelar('comprar')
    assert cancelados == [] and error
    assert len(alm.listar()) == 2


# ------------------------------------------------------------- control de PC
class EjecutorFalso:
    is_windows = True

    def __init__(self, cierre='cerrado'):
        self.cerrados = []
        self.capturas = []
        self.abiertos = []
        self._cierre = cierre

    def which(self, _nombre):
        return None

    def exists(self, _ruta):
        return True

    def open_path(self, ruta):
        self.abiertos.append(ruta)
        return f'Abierto: {ruta}'

    def close_program(self, exe):
        self.cerrados.append(exe)
        return self._cierre

    def screenshot(self, destino):
        self.capturas.append(destino)
        return 'capturada'


def test_cerrar_programa_pide_confirmacion(tmp_path):
    """Control negativo: sin el «sí» real no se cierra nada; con él,
    se cierra una vez y la autorización se consume."""
    ejecutor = EjecutorFalso()
    respuesta = cerrar_programa('spotify', executor=ejecutor)
    assert 'Confirmas' in respuesta
    assert ejecutor.cerrados == []
    procesar_respuesta_usuario('sí')
    assert 'cerrado' in cerrar_programa('spotify', executor=ejecutor)
    assert ejecutor.cerrados == ['Spotify.exe']
    # Segundo cierre sin nuevo «sí»: vuelve a preguntar.
    assert 'Confirmas' in cerrar_programa('spotify', executor=ejecutor)
    assert ejecutor.cerrados == ['Spotify.exe']


def test_cerrar_desconocido_no_pregunta():
    assert 'No conozco' in cerrar_programa('programa-inventado',
                                           executor=EjecutorFalso())


def test_orden_cierra_queda_pendiente_de_confirmacion(tmp_path):
    acciones = AccionesFalsas()
    resultado = interpretar('cierra Spotify', tmp_path, acciones)
    assert resultado['pendiente'] == ('cerrar', 'spotify')
    assert 'Confirmas' in resultado['respuesta']


def test_captura_pantalla(tmp_path):
    ejecutor = EjecutorFalso()
    destino = str(tmp_path / 'captura.png')
    respuesta = captura_pantalla(destino=destino, executor=ejecutor)
    assert ejecutor.capturas == [destino]
    assert destino in respuesta


def test_buscar_archivos_en_carpetas(tmp_path):
    (tmp_path / 'Downloads').mkdir()
    (tmp_path / 'Downloads' / 'informe final.pdf').write_text('x')
    (tmp_path / 'Documents').mkdir()
    (tmp_path / 'Documents' / 'foto.png').write_text('x')
    respuesta = buscar_archivos('informe', home=str(tmp_path))
    assert 'informe final.pdf' in respuesta
    assert 'No encontré' in buscar_archivos('noexiste', home=str(tmp_path))


def test_ordenes_pc_deterministas(tmp_path):
    acciones = AccionesFalsas()
    interpretar('abre descargas', tmp_path, acciones)
    interpretar('pon el volumen a setenta', tmp_path, acciones)
    interpretar('haz una captura', tmp_path, acciones)
    interpretar('busca el archivo informe', tmp_path, acciones)
    interpretar('abre Spotify', tmp_path, acciones)
    assert acciones.llamadas == [
        ('carpeta', ('descargas',)), ('ajustar', ('volumen', '70')),
        ('captura', ()), ('buscar', ('informe',)),
        ('abrir', ('spotify',)),
    ]


def test_apaga_queda_pendiente_y_no_ejecuta(tmp_path):
    acciones = AccionesFalsas()
    resultado = interpretar('apaga la PC', tmp_path, acciones)
    assert resultado['pendiente'] == ('sistema', 'apagar')
    assert 'Confirmas' in resultado['respuesta']


def test_orden_libre_va_al_modelo(tmp_path):
    assert interpretar('cuéntame un chiste', tmp_path) is None
    assert interpretar('abre Spotify y pon música', tmp_path) is None


def test_herramientas_nuevas_en_el_catalogo():
    from core.tools import Toolbox

    class StoreFalso:
        pass

    toolbox = Toolbox(StoreFalso(), settings={'tools_enabled': True})
    nombres = {t['function']['name'] for t in toolbox.definitions()}
    assert {'cerrar_programa', 'captura_pantalla',
            'buscar_archivos'} <= nombres
    apagada = Toolbox(StoreFalso(), settings={'tools_enabled': False})
    nombres_off = {t['function']['name'] for t in apagada.definitions()}
    assert not ({'cerrar_programa', 'captura_pantalla',
                 'buscar_archivos'} & nombres_off)


# ------------------------------------------------- nivel de micrófono y TTS
class GrabadorFalso:
    def start(self):
        pass

    def stop(self, path):
        path.write_bytes(b'RIFF-falso')
        return path


class AltavozFalso:
    def __init__(self):
        self.hablado = []

    def available(self):
        return True

    def speak(self, text):
        self.hablado.append(text)

    def stop(self):
        pass


def hacer_controlador(tmp_path, guion, respuesta='Hecho.'):
    altavoz = AltavozFalso()
    textos = list(guion)
    llamadas = []

    def responder(text, history, stop_event):
        llamadas.append(text)
        return respuesta

    controlador = VoiceChatController(
        respond_fn=responder, recorder_factory=GrabadorFalso,
        transcribe_fn=lambda wav, timeout=None: textos.pop(0) if textos else '',
        speaker=altavoz, wav_path=tmp_path / 'turno.wav',
        max_listen_seconds=0.25, mic_timeout=2.0, stop_timeout=2.0,
        join_grace=1.0, wake_word=True)
    return controlador, altavoz, llamadas


def esperar(condicion, timeout=6.0):
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if condicion():
            return
        time.sleep(0.02)
    raise AssertionError('condición no cumplida a tiempo')


def test_turno_sin_mateo_no_despierta_ni_se_guarda(tmp_path):
    controlador, altavoz, llamadas = hacer_controlador(
        tmp_path, ['buenas noches', 'MATEO, buenos días'])
    assert controlador.start(models=['modelo'], voice_state=dict(VOZ_LISTA))
    esperar(lambda: llamadas)
    controlador.stop()
    assert llamadas == ['buenos días']
    historial = [t['text'] for t in controlador.snapshot()['history']]
    assert 'buenas noches' not in historial


def test_nivel_de_microfono_real(tmp_path):
    controlador, _altavoz, _llamadas = hacer_controlador(tmp_path, [])
    assert controlador.snapshot()['micLevel'] == 0.0
    silencio = array.array('h', [0] * 1000).tobytes()
    voz = array.array('h', [6000] * 1000).tobytes()
    controlador._on_audio_chunk(silencio)
    assert controlador.snapshot()['micLevel'] == 0.0
    controlador._on_audio_chunk(voz)
    nivel = controlador.snapshot()['micLevel']
    assert 0.5 < nivel <= 1.0
    assert controlador.snapshot()['speechHeard'] is True


def test_dividir_en_frases_agrupa_cortas():
    trozos = dividir_en_frases(
        'Vale. Hecho. ' + 'Esta es una frase bastante más larga que '
        'las anteriores y sirve para probar el corte. ' * 2)
    assert len(trozos) >= 2
    assert trozos[0].startswith('Vale. Hecho.')
    assert dividir_en_frases('') == []


def test_tts_por_frases_en_respuestas_largas(tmp_path):
    respuesta = ('Primera frase de la respuesta, suficientemente larga '
                 'para contar como trozo propio al hablar. '
                 'Segunda frase también larga, con contenido de sobra '
                 'para no agruparse con la anterior al sintetizar. '
                 'Y una tercera frase final para cerrar la respuesta '
                 'con la misma longitud aproximada que las demás.')
    controlador, altavoz, _llamadas = hacer_controlador(
        tmp_path, ['MATEO, cuéntame algo'], respuesta=respuesta)
    assert controlador.start(models=['modelo'], voice_state=dict(VOZ_LISTA))
    esperar(lambda: len(altavoz.hablado) >= 2)
    controlador.stop()
    assert altavoz.hablado[0].startswith('Primera frase')


# ------------------------------------------------------------------- cableado
def test_backend_determinista_antes_que_el_modelo():
    fuente = (RAIZ / 'ui' / 'webstudio.py').read_text(encoding='utf-8')
    bloque = fuente.split('def _voice_chat_respond')[1].split('\n    def ')[0]
    assert '_jarvis_determinista(text, canal=canal)' in bloque
    assert bloque.index('_jarvis_determinista') < bloque.index('self.ai.chat')
    assert 'saludo_de_sesion(con_activacion)' in fuente
    assert '_revisar_recordatorios_jarvis' in fuente
    assert 'jarvis-recordatorios.json' in fuente


def test_pantalla_jarvis_inmersiva_sin_degradados():
    jsx = (RAIZ / 'ui' / 'react' / 'src' / 'pages'
           / 'VoiceChat.jsx').read_text(encoding='utf-8')
    css = (RAIZ / 'ui' / 'react' / 'src' / 'styles'
           / 'app.css').read_text(encoding='utf-8')
    assert 'jarvis-topografia' in jsx and 'micLevel' in jsx  # 1.7.60 topografía
    assert 'requestAnimationFrame' in jsx
    assert 'prefers-reduced-motion' in jsx
    for estado in ('esperando', 'escuchando', 'pensando', 'hablando'):
        assert f"data-estado='{estado}'" in css
    # Cero degradados en toda la app, Jarvis incluida.
    assert 'gradient' not in css
