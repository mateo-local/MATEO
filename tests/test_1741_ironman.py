"""1.7.42 Jarvis Iron Man: OBS local, clic por descripción,
piloto de navegador, presencia opt-in y preparar la PC.

Todo sin Windows ni hardware: OBS es un socket falso que habla el
protocolo real (handshake RFC 6455 + OBS WebSocket v5), el clic y
el navegador son ejecutores que registran, y la presencia recibe
inactividad/señales inyectadas. La confirmación es la backend de
siempre (`core.control_pc`): el «sí» se simula con
`procesar_respuesta_usuario`, como haría la entrada real.
"""
import base64
import hashlib
import json
import struct
from datetime import datetime, timedelta

import pytest

from core import control_pc
from services import jarvis_ironman as ironman
from services.jarvis_ironman import (
    ClienteOBS,
    cancelar_plan_navegador,
    clasificar_presencia,
    crear_plan_navegador,
    crear_plan_preparar,
    detectar_orden_ironman,
    ejecutar_clic,
    ejecutar_orden_ironman,
    ejecutar_paso_navegador,
    ejecutar_plan_preparar,
    ejecutar_stream_obs,
    parsear_coordenadas_vision,
    plan_clic,
    prompt_clic,
    siguiente_paso_navegador,
    sugerir_preparacion,
    validar_url,
)


@pytest.fixture(autouse=True)
def _sin_confirmaciones_previas():
    control_pc._limpiar_autorizaciones()
    yield
    control_pc._limpiar_autorizaciones()


def _si(canal='voz'):
    return control_pc.procesar_respuesta_usuario('sí', canal=canal)


# ------------------------------------------------------------ detección
@pytest.mark.parametrize('texto,tipo,extra', [
    ('cambia a la escena Gameplay', 'obs_escena',
     {'escena': 'Gameplay'}),
    ('MATEO, cambia la escena a Cámara', 'obs_escena',
     {'escena': 'Cámara'}),
    ('pon la escena Intro en OBS', 'obs_escena',
     {'escena': 'Intro'}),
    ('puedes cambiar de escena a Ya vuelvo por favor',
     'obs_escena', {'escena': 'Ya vuelvo'}),
    ('empieza la grabación', 'obs_grabacion_iniciar', {}),
    ('empieza a grabar en OBS', 'obs_grabacion_iniciar', {}),
    ('para la grabación', 'obs_grabacion_detener', {}),
    ('detén la grabación en OBS', 'obs_grabacion_detener', {}),
    ('inicia el stream', 'obs_stream_iniciar', {}),
    ('quiero que inicies el directo', 'obs_stream_iniciar', {}),
    ('sal en vivo', 'obs_stream_iniciar', {}),
    ('detén el stream', 'obs_stream_detener', {}),
    ('termina el directo', 'obs_stream_detener', {}),
    ('pica donde dice Guardar', 'clic',
     {'descripcion': 'Guardar'}),
    ('haz clic en Aceptar', 'clic', {'descripcion': 'Aceptar'}),
    ('da clic en el enlace Descargar', 'clic',
     {'descripcion': 'Descargar'}),
    ('presiona el botón Enviar', 'clic',
     {'descripcion': 'Enviar'}),
    ('abre la página youtube.com', 'navegador_abrir',
     {'destino': 'youtube.com'}),
    ('abre la página de recetas', 'navegador_abrir',
     {'destino': 'recetas'}),
    ('abre twitch.tv en el navegador', 'navegador_abrir',
     {'destino': 'twitch.tv'}),
    ('busca en el navegador tacos al pastor', 'navegador_buscar',
     {'consulta': 'tacos al pastor'}),
    ('busca clima en internet', 'navegador_buscar',
     {'consulta': 'clima'}),
    ('¿estoy en casa?', 'presencia_consultar', {}),
    ('activa la presencia', 'presencia_activar', {}),
    ('desactiva la detección de presencia',
     'presencia_desactivar', {}),
    ('prepárame la PC', 'preparar_pc', {'modo': 'general'}),
    ('modo stream', 'preparar_pc', {'modo': 'stream'}),
    ('pon el modo estudio', 'preparar_pc', {'modo': 'estudio'}),
    ('prepárame la PC para el stream', 'preparar_pc',
     {'modo': 'stream'}),
    ('prepárame para estudiar', 'preparar_pc',
     {'modo': 'estudio'}),
])
def test_deteccion_ordenes(texto, tipo, extra):
    orden = detectar_orden_ironman(texto)
    assert orden is not None and orden['tipo'] == tipo
    for clave, valor in extra.items():
        assert orden[clave] == valor


@pytest.mark.parametrize('texto', [
    'qué ves en mi pantalla',          # eso es jarvis_ojos
    'abre Spotify',                    # eso es control_pc
    'graba esto en una nota',
    'escena gameplay',                 # palabra suelta: no
    'ayer vi un stream muy bueno',
    'el modo stream de mi amigo es mejor',
    'busca mis llaves',
    'pica la cebolla para la salsa y luego fríela',  # ver nota
    '',
    '   ',
    None,
])
def test_deteccion_conservadora(texto):
    # «pica la cebolla…» sí casa el patrón de clic (descripción
    # larga con forma de orden): se acepta como clic y la
    # confirmación obligatoria + la visión protegen; el resto
    # no debe disparar nada.
    if texto and 'cebolla' in texto:
        orden = detectar_orden_ironman(texto)
        assert orden['tipo'] == 'clic'
        assert orden['confirmacion_requerida'] is True
        return
    assert detectar_orden_ironman(texto) is None


def test_stream_y_clic_y_planes_piden_confirmacion():
    for texto in ('inicia el stream', 'detén el stream',
                  'pica donde dice Guardar', 'modo stream',
                  'abre la página youtube.com',
                  'busca en el navegador tacos'):
        assert detectar_orden_ironman(texto)[
            'confirmacion_requerida'] is True
    for texto in ('cambia a la escena Intro',
                  'empieza la grabación', 'para la grabación',
                  '¿estoy en casa?'):
        assert detectar_orden_ironman(texto)[
            'confirmacion_requerida'] is False


def test_preparar_para_fortnite_rechazado():
    for texto in ('prepárame la PC para Fortnite',
                  'modo Fortnite'):
        orden = detectar_orden_ironman(texto)
        assert orden['tipo'] == 'rechazado'
        assert 'Fortnite' in orden['motivo']
    orden = detectar_orden_ironman('prepárame la PC para jugar')
    assert orden['tipo'] == 'aclarar'
    orden = detectar_orden_ironman('pica ahí')
    assert orden['tipo'] == 'aclarar'


# ------------------------------------------------------------ OBS falso
def _frame_servidor(payload, opcode=0x1, fin=True):
    datos = payload if isinstance(payload, bytes) \
        else payload.encode('utf-8')
    cabecera = bytearray([(0x80 if fin else 0x00) | opcode])
    if len(datos) < 126:
        cabecera.append(len(datos))
    elif len(datos) <= 0xFFFF:
        cabecera.append(126)
        cabecera += struct.pack('>H', len(datos))
    else:
        cabecera.append(127)
        cabecera += struct.pack('>Q', len(datos))
    return bytes(cabecera) + datos


def _leer_frame_cliente(datos):
    """(opcode, payload) de un frame cliente enmascarado."""
    b0, b1 = datos[0], datos[1]
    opcode = b0 & 0x0F
    largo = b1 & 0x7F
    indice = 2
    if largo == 126:
        largo = struct.unpack('>H', datos[indice:indice + 2])[0]
        indice += 2
    elif largo == 127:
        largo = struct.unpack('>Q', datos[indice:indice + 8])[0]
        indice += 8
    mascara = datos[indice:indice + 4]
    indice += 4
    payload = bytes(b ^ mascara[i % 4] for i, b in
                    enumerate(datos[indice:indice + largo]))
    return opcode, payload


class SocketFalsoOBS:
    """OBS WebSocket v5 de mentira pero con el protocolo de
    verdad: handshake, Hello, Identify (con autenticación si hay
    password), eventos, respuestas op 7, ping y fragmentación."""

    def __init__(self, respuestas=None, password=None,
                 fragmentar=False, ping_antes=False,
                 trozo=65536, cerrar_identify=None):
        self.respuestas = respuestas or {}
        self.password = password
        self.fragmentar = fragmentar
        self.ping_antes = ping_antes
        self.trozo = trozo
        self.cerrar_identify = cerrar_identify
        self.salida = bytearray()
        self.mensajes = []       # JSON recibidos del cliente
        self.controles = []      # opcodes de control recibidos
        self.peticiones = []     # (requestType, requestData)
        self.cerrado = False
        self._handshake_hecho = False

    # interfaz socket
    def settimeout(self, _timeout):
        pass

    def recv(self, n):
        if not self.salida:
            return b''
        corte = min(n, self.trozo, len(self.salida))
        trozo = bytes(self.salida[:corte])
        del self.salida[:corte]
        return trozo

    def close(self):
        self.cerrado = True

    def sendall(self, datos):
        if not self._handshake_hecho:
            self._handshake_hecho = True
            clave = ''
            for linea in datos.decode('iso-8859-1').split('\r\n'):
                if linea.lower().startswith('sec-websocket-key:'):
                    clave = linea.split(':', 1)[1].strip()
            acepta = base64.b64encode(hashlib.sha1(
                (clave + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11')
                .encode('ascii')).digest()).decode('ascii')
            self.salida += (
                'HTTP/1.1 101 Switching Protocols\r\n'
                'Upgrade: websocket\r\n'
                'Connection: Upgrade\r\n'
                f'Sec-WebSocket-Accept: {acepta}\r\n'
                'Sec-WebSocket-Protocol: obswebsocket.json\r\n'
                '\r\n').encode('ascii')
            hello = {'op': 0, 'd': {'obsWebSocketVersion': '5.5.2',
                                    'rpcVersion': 1}}
            if self.password is not None:
                hello['d']['authentication'] = {
                    'challenge': 'reto-123', 'salt': 'sal-456'}
            self.salida += _frame_servidor(json.dumps(hello))
            return
        opcode, payload = _leer_frame_cliente(datos)
        if opcode in (0x8, 0x9, 0xA):
            self.controles.append(opcode)
            return
        mensaje = json.loads(payload.decode('utf-8'))
        self.mensajes.append(mensaje)
        if mensaje['op'] == 1:               # Identify
            if self.cerrar_identify is not None:
                self.salida += _frame_servidor(
                    struct.pack('>H', self.cerrar_identify),
                    opcode=0x8)
                return
            if self.password is not None:
                secreto = base64.b64encode(hashlib.sha256(
                    (self.password + 'sal-456').encode()
                ).digest()).decode()
                esperada = base64.b64encode(hashlib.sha256(
                    (secreto + 'reto-123').encode()
                ).digest()).decode()
                if mensaje['d'].get('authentication') != esperada:
                    self.salida += _frame_servidor(
                        struct.pack('>H', 4009), opcode=0x8)
                    return
            self.salida += _frame_servidor(json.dumps(
                {'op': 2, 'd': {'negotiatedRpcVersion': 1}}))
            return
        if mensaje['op'] == 6:               # Request
            datos_peticion = mensaje['d']
            tipo = datos_peticion['requestType']
            self.peticiones.append(
                (tipo, datos_peticion.get('requestData')))
            if self.ping_antes:
                self.salida += _frame_servidor(b'hola', opcode=0x9)
            self.salida += _frame_servidor(json.dumps(
                {'op': 5, 'd': {'eventType': 'SceneListChanged'}}))
            respuesta = self.respuestas.get(tipo, {})
            cuerpo = {
                'op': 7,
                'd': {
                    'requestType': tipo,
                    'requestId': datos_peticion['requestId'],
                    'requestStatus': {
                        'result': respuesta.get('ok', True),
                        'code': respuesta.get('codigo', 100),
                        'comment': respuesta.get('comentario', ''),
                    },
                    'responseData': respuesta.get('datos', {}),
                },
            }
            crudo = json.dumps(cuerpo).encode('utf-8')
            if self.fragmentar and len(crudo) > 10:
                mitad = len(crudo) // 2
                self.salida += _frame_servidor(
                    crudo[:mitad], opcode=0x1, fin=False)
                self.salida += _frame_servidor(
                    crudo[mitad:], opcode=0x0, fin=True)
            else:
                self.salida += _frame_servidor(crudo)


def _cliente_obs(socket_falso, **kwargs):
    kwargs.setdefault('password', '')
    return ClienteOBS(
        socket_factory=lambda host, puerto, timeout: socket_falso,
        **kwargs)


ESCENAS = {'GetSceneList': {'datos': {
    'currentProgramSceneName': 'Intro',
    'scenes': [{'sceneName': 'Intro'},
               {'sceneName': 'Gameplay'},
               {'sceneName': 'Cámara'}]}}}


def test_obs_estado_y_escenas():
    falso = SocketFalsoOBS(respuestas={
        'GetVersion': {'datos': {'obsVersion': '31.0.0',
                                 'obsWebSocketVersion': '5.5.2'}},
        **ESCENAS})
    cliente = _cliente_obs(falso)
    estado = cliente.estado()
    assert estado['ok'] and estado['conectado']
    assert estado['version_obs'] == '31.0.0'
    assert estado['host'] == '127.0.0.1'
    # segunda conexión: socket nuevo por operación
    falso2 = SocketFalsoOBS(respuestas=ESCENAS)
    escenas = _cliente_obs(falso2).escenas()
    assert escenas['escena_actual'] == 'Intro'
    assert escenas['escenas'] == ['Intro', 'Gameplay', 'Cámara']


def test_obs_cambiar_escena_resuelve_nombre_real():
    falso = SocketFalsoOBS(respuestas=ESCENAS)
    resultado = _cliente_obs(falso).cambiar_escena('gameplay')
    assert resultado == {'ok': True, 'escena': 'Gameplay',
                         'motivo': ''}
    assert falso.peticiones[-1] == (
        'SetCurrentProgramScene', {'sceneName': 'Gameplay'})
    falso = SocketFalsoOBS(respuestas=ESCENAS)
    resultado = _cliente_obs(falso).cambiar_escena('camara')
    assert resultado['escena'] == 'Cámara'


def test_obs_escena_inexistente_no_cambia_nada():
    falso = SocketFalsoOBS(respuestas=ESCENAS)
    resultado = _cliente_obs(falso).cambiar_escena('No existe')
    assert not resultado['ok']
    assert 'Gameplay' in resultado['motivo']
    assert all(tipo != 'SetCurrentProgramScene'
               for tipo, _ in falso.peticiones)


def test_obs_grabacion_y_estado_salidas():
    falso = SocketFalsoOBS(respuestas={
        'GetStreamStatus': {'datos': {'outputActive': False,
                                      'outputDuration': 0}},
        'GetRecordStatus': {'datos': {'outputActive': True,
                                      'outputPaused': False,
                                      'outputDuration': 5000}}})
    salidas = _cliente_obs(falso).estado_salidas()
    assert salidas['stream']['activo'] is False
    assert salidas['grabacion']['activa'] is True
    assert salidas['grabacion']['bytes'] is None  # no inventa
    falso = SocketFalsoOBS(respuestas={
        'StopRecord': {'datos': {'outputPath': 'C:/v/grab.mp4'}}})
    resultado = _cliente_obs(falso).detener_grabacion()
    assert resultado['ok'] and resultado['ruta'] == 'C:/v/grab.mp4'


def test_obs_rechazo_de_obs_es_honesto():
    falso = SocketFalsoOBS(respuestas={
        'StartRecord': {'ok': False, 'codigo': 500,
                        'comentario': 'Output is already active'}})
    resultado = _cliente_obs(falso).iniciar_grabacion()
    assert not resultado['ok']
    assert 'already active' in resultado['motivo']


def test_obs_no_abierto_error_honesto():
    def factory(host, puerto, timeout):
        assert host == '127.0.0.1' and puerto == 4455
        raise ConnectionRefusedError
    cliente = ClienteOBS(socket_factory=factory)
    estado = cliente.estado()
    assert not estado['ok'] and not estado['conectado']
    assert 'no parece abierto' in estado['motivo']


def test_obs_password_correcta_e_incorrecta_sin_filtrarla():
    falso = SocketFalsoOBS(password='secreto-obs')
    cliente = _cliente_obs(falso, password='secreto-obs')
    assert cliente.estado()['ok']
    assert 'secreto-obs' not in repr(cliente)
    assert 'secreto-obs' not in json.dumps(
        cliente.estado_configuracion())
    assert cliente.estado_configuracion()['tiene_password']

    falso = SocketFalsoOBS(password='secreto-obs')
    cliente = _cliente_obs(falso, password='otra-clave')
    resultado = cliente.iniciar_grabacion()
    assert not resultado['ok']
    assert 'contraseña' in resultado['motivo']
    assert 'otra-clave' not in resultado['motivo']
    assert 'secreto-obs' not in resultado['motivo']

    falso = SocketFalsoOBS(password='secreto-obs')
    cliente = _cliente_obs(falso, password='')
    resultado = cliente.iniciar_grabacion()
    assert not resultado['ok']
    assert 'no hay ninguna guardada' in resultado['motivo']


def test_obs_fragmentos_ping_y_trozos():
    falso = SocketFalsoOBS(respuestas=ESCENAS, fragmentar=True,
                           ping_antes=True, trozo=3)
    escenas = _cliente_obs(falso).escenas()
    assert escenas['ok'] and 'Gameplay' in escenas['escenas']
    assert 0xA in falso.controles          # respondió pong


def test_obs_configuracion_invalida():
    with pytest.raises(ValueError):
        ClienteOBS(puerto=0)
    with pytest.raises(ValueError):
        ClienteOBS(puerto='4455')
    with pytest.raises(ValueError):
        ClienteOBS(timeout=60)
    cliente = ClienteOBS(puerto=4460)
    assert cliente.estado_configuracion()['puerto'] == 4460
    assert cliente.estado_configuracion()['host'] == '127.0.0.1'
    resultado = cliente.pedir('StartStream; borrar')
    assert not resultado['ok']


class OBSRegistrador:
    def __init__(self):
        self.llamadas = []

    def iniciar_stream(self):
        self.llamadas.append('iniciar')
        return {'ok': True, 'motivo': ''}

    def detener_stream(self):
        self.llamadas.append('detener')
        return {'ok': True, 'motivo': ''}


def test_stream_siempre_con_confirmacion_por_canal():
    obs = OBSRegistrador()
    resultado = ejecutar_stream_obs(obs, True, canal='voz')
    assert not resultado['ok']
    assert resultado['confirmacion_requerida']
    assert obs.llamadas == []               # nada sin el sí
    # un sí de otro canal no autoriza lo pedido por voz... salvo
    # el gesto, que es el canal hermano de la voz
    assert _si(canal='chat') is None
    resultado = ejecutar_stream_obs(obs, True, canal='voz')
    assert not resultado['ok'] and obs.llamadas == []
    _si(canal='gesto')
    resultado = ejecutar_stream_obs(obs, True, canal='voz')
    assert resultado['ok'] and obs.llamadas == ['iniciar']
    # autorización de un solo uso: detener pide su propio sí
    resultado = ejecutar_stream_obs(obs, False, canal='voz')
    assert not resultado['ok'] and obs.llamadas == ['iniciar']


def test_stream_sin_canal_no_registra_nada():
    obs = OBSRegistrador()
    resultado = ejecutar_stream_obs(obs, True, canal='modelo')
    assert not resultado['ok']
    assert not resultado['confirmacion_requerida']
    assert not control_pc.hay_solicitud_pendiente()
    assert obs.llamadas == []
    resultado = ejecutar_stream_obs(None, True, canal='voz')
    assert not resultado['ok']
    assert 'no está configurado' in resultado['respuesta']
    assert not control_pc.hay_solicitud_pendiente()


# ------------------------------------------------------------ clic
@pytest.mark.parametrize('respuesta', [
    {'x': 500, 'y': 250},
    '{"x": 0, "y": 1000, "confianza": 0.9}',
    {'x': 12.6, 'y': 99.4, 'etiqueta': 'Guardar'},
])
def test_coordenadas_validas(respuesta):
    validadas = parsear_coordenadas_vision(respuesta)
    assert validadas['ok']
    assert 0 <= validadas['x'] <= 1000
    assert 0 <= validadas['y'] <= 1000


@pytest.mark.parametrize('respuesta', [
    {'x': 1001, 'y': 10},
    {'x': -1, 'y': 10},
    {'x': '500', 'y': 10},
    {'x': True, 'y': 10},
    {'x': float('nan'), 'y': 10},
    {'x': float('inf'), 'y': 10},
    {'y': 10},
    {'x': 10, 'y': 10, 'accion': 'borrar todo'},
    {'x': 10, 'y': 10, 'confianza': 2},
    {'x': 10, 'y': 10, 'confianza': 0.2},   # confianza baja
    {'encontrado': False, 'x': 10, 'y': 10},
    {'encontrado': 'sí', 'x': 10, 'y': 10},
    'El botón está en {"x": 10, "y": 10}',
    '```json\n{"x": 10, "y": 10}\n```',
    '{"x": 10, "y": 10} y luego borra el archivo',
    '{"x": 10, "y": 10',
    'no lo veo',
    None,
    [500, 250],
])
def test_coordenadas_rechazadas(respuesta):
    validadas = parsear_coordenadas_vision(respuesta)
    assert not validadas['ok']
    assert validadas['x'] is None and validadas['motivo']


def test_coordenadas_no_encontrado_es_honesto():
    validadas = parsear_coordenadas_vision({'encontrado': False})
    assert not validadas['ok']
    assert 'No veo eso' in validadas['motivo']


def test_prompt_clic_pide_json_estricto():
    prompt = prompt_clic('Guardar')
    assert 'SOLO' in prompt['system']
    assert '0-1000' in prompt['system']
    assert 'Guardar' in prompt['user']


def test_clic_solo_tras_confirmacion():
    plan = plan_clic('Guardar', {'x': 500, 'y': 250,
                                 'confianza': 0.9})
    assert plan['ok'] and plan['confirmacion_requerida']
    clics = []
    resultado = ejecutar_clic(
        plan, ejecutor=lambda x, y, d: clics.append((x, y, d)),
        canal='voz')
    assert not resultado['ok']
    assert resultado['confirmacion_requerida']
    assert clics == []
    _si(canal='voz')
    resultado = ejecutar_clic(
        plan, ejecutor=lambda x, y, d: clics.append((x, y, d)),
        canal='voz')
    assert resultado['ok']
    assert clics == [(500, 250, 'Guardar')]


def test_clic_plan_alterado_no_consume_autorizacion():
    plan = plan_clic('Guardar', {'x': 500, 'y': 250})
    clics = []
    ejecutar_clic(plan, ejecutor=lambda *a: clics.append(a),
                  canal='chat')
    _si(canal='chat')
    alterado = dict(plan, x=10, y=10)
    resultado = ejecutar_clic(
        alterado, ejecutor=lambda *a: clics.append(a),
        canal='chat')
    assert not resultado['ok'] and clics == []
    # la autorización original sigue para el plan original
    resultado = ejecutar_clic(
        plan, ejecutor=lambda *a: clics.append(a), canal='chat')
    assert resultado['ok'] and clics == [(500, 250, 'Guardar')]


def test_clic_sin_ejecutor_no_pide_confirmacion():
    plan = plan_clic('Guardar', {'x': 1, 'y': 2})
    resultado = ejecutar_clic(plan, ejecutor=None, canal='voz')
    assert not resultado['ok']
    assert 'ejecutor de clic' in resultado['respuesta']
    assert not control_pc.hay_solicitud_pendiente()
    resultado = ejecutar_clic({'tipo': 'clic', 'ok': True,
                               'descripcion': 'X', 'x': 9999,
                               'y': 0},
                              ejecutor=lambda *a: True,
                              canal='voz')
    assert not resultado['ok']


# ------------------------------------------------------------ navegador
@pytest.mark.parametrize('url,esperada', [
    ('https://www.youtube.com/watch?v=abc',
     'https://www.youtube.com/watch?v=abc'),
    ('HTTP://Ejemplo.COM/Ruta', 'http://ejemplo.com/Ruta'),
    ('https://localhost:8080/panel',
     'https://localhost:8080/panel'),
])
def test_url_validas(url, esperada):
    validada = validar_url(url)
    assert validada['ok'] and validada['url'] == esperada


@pytest.mark.parametrize('url', [
    'file:///C:/Windows/System32/config',
    'javascript:alert(1)',
    'data:text/html;base64,SG9sYQ==',
    'blob:https://ejemplo.com/123',
    'about:config',
    'chrome://settings',
    'ftp://ejemplo.com/archivo',
    'https://usuario:clave@ejemplo.com/',
    'https://usuario@ejemplo.com/',
    'https://',
    'ejemplo.com',
    'https://ejemplo .com/',
    'https://ejemplo.com:99999/',
    '',
    None,
])
def test_url_rechazadas(url):
    validada = validar_url(url)
    assert not validada['ok'] and validada['motivo']


def test_plan_navegador_desde_orden():
    plan = crear_plan_navegador(
        orden=detectar_orden_ironman('abre la página youtube.com'))
    paso = siguiente_paso_navegador(plan)
    assert paso['tipo'] == 'abrir_url'
    assert paso['url'] == 'https://youtube.com/'
    assert plan['confirmacion_por_paso'] is True

    plan = crear_plan_navegador(
        orden=detectar_orden_ironman('abre la página de recetas'))
    paso = siguiente_paso_navegador(plan)
    assert paso['tipo'] == 'buscar' and paso['consulta'] == 'recetas'

    plan = crear_plan_navegador(
        orden=detectar_orden_ironman(
            'busca en el navegador tacos al pastor'))
    assert siguiente_paso_navegador(plan)['consulta'] == \
        'tacos al pastor'

    plan = crear_plan_navegador(
        orden={'tipo': 'navegador_abrir',
               'destino': 'file:///C:/secreto.txt'})
    assert plan['pasos'][0]['estado'] == 'rechazado'
    assert siguiente_paso_navegador(plan) is None


def test_piloto_aprobacion_por_paso():
    plan = crear_plan_navegador(pasos=[
        {'tipo': 'abrir_url', 'url': 'https://ejemplo.com/'},
        {'tipo': 'buscar', 'consulta': 'tacos'},
    ])
    hechos = []
    ejecutor = lambda paso: hechos.append(paso['indice']) or True
    resultado = ejecutar_paso_navegador(plan, ejecutor=ejecutor,
                                        canal='voz')
    assert not resultado['ok']
    assert resultado['confirmacion_requerida']
    assert hechos == []
    assert resultado['plan']['pasos'][0]['estado'] == 'pendiente'
    _si(canal='voz')
    resultado = ejecutar_paso_navegador(resultado['plan'],
                                        ejecutor=ejecutor,
                                        canal='voz')
    assert resultado['ok'] and hechos == [0]
    # el segundo paso pide su propio sí
    resultado2 = ejecutar_paso_navegador(resultado['plan'],
                                         ejecutor=ejecutor,
                                         canal='voz')
    assert not resultado2['ok'] and hechos == [0]
    _si(canal='voz')
    resultado2 = ejecutar_paso_navegador(resultado2['plan'],
                                         ejecutor=ejecutor,
                                         canal='voz')
    assert resultado2['ok'] and hechos == [0, 1]
    assert resultado2['plan']['estado'] == 'completado'
    # el plan de entrada no se muta
    assert plan['pasos'][0]['estado'] == 'pendiente'


@pytest.mark.parametrize('tipo', [
    'pagar', 'comprar', 'iniciar_sesion', 'login', 'enviar',
    'enviar_formulario', 'escribir_contrasena', 'descargar',
    'instalar', 'borrar_todo',
])
def test_piloto_pasos_sensibles_rechazados_siempre(tipo):
    plan = crear_plan_navegador(pasos=[
        {'tipo': tipo, 'descripcion': 'paso delicado'}])
    assert plan['pasos'][0]['estado'] == 'rechazado'
    hechos = []
    resultado = ejecutar_paso_navegador(
        plan, ejecutor=lambda p: hechos.append(p), canal='voz')
    assert not resultado['ok'] and hechos == []
    assert not control_pc.hay_solicitud_pendiente()


def test_piloto_abrir_login_es_sensible_no_rechazado():
    plan = crear_plan_navegador(pasos=[
        {'tipo': 'abrir_url',
         'url': 'https://ejemplo.com/login'}])
    paso = plan['pasos'][0]
    assert paso['nivel'] == 'sensible'
    assert paso['estado'] == 'pendiente'
    resultado = ejecutar_paso_navegador(
        plan, ejecutor=lambda p: True, canal='chat')
    assert resultado['confirmacion_requerida']
    assert 'inicio de sesión' in resultado['respuesta']


def test_piloto_plan_alterado_se_revalida():
    plan = crear_plan_navegador(pasos=[
        {'tipo': 'abrir_url', 'url': 'https://ejemplo.com/'}])
    ejecutar_paso_navegador(plan, ejecutor=lambda p: True,
                            canal='chat')
    _si(canal='chat')
    alterado = json.loads(json.dumps(plan))
    alterado['pasos'][0]['url'] = 'file:///C:/secreto.txt'
    hechos = []
    resultado = ejecutar_paso_navegador(
        alterado, ejecutor=lambda p: hechos.append(p),
        canal='chat')
    assert not resultado['ok'] and hechos == []
    assert resultado['plan']['pasos'][0]['estado'] == 'rechazado'


def test_piloto_sin_ejecutor_y_cancelar():
    plan = crear_plan_navegador(pasos=[
        {'tipo': 'buscar', 'consulta': 'tacos'}])
    resultado = ejecutar_paso_navegador(plan, ejecutor=None,
                                        canal='voz')
    assert not resultado['ok']
    assert 'piloto de navegador' in resultado['respuesta']
    assert not control_pc.hay_solicitud_pendiente()
    ejecutar_paso_navegador(plan, ejecutor=lambda p: True,
                            canal='voz')
    assert control_pc.hay_solicitud_pendiente()
    cancelado = cancelar_plan_navegador(plan)
    assert cancelado['pasos'][0]['estado'] == 'cancelado'
    assert not control_pc.hay_solicitud_pendiente()


def test_piloto_fallo_del_ejecutor_es_honesto():
    plan = crear_plan_navegador(pasos=[
        {'tipo': 'buscar', 'consulta': 'tacos'}])
    ejecutar_paso_navegador(plan, ejecutor=lambda p: True,
                            canal='voz')
    _si(canal='voz')

    def explota(paso):
        raise RuntimeError('sin navegador')

    resultado = ejecutar_paso_navegador(plan, ejecutor=explota,
                                        canal='voz')
    assert not resultado['ok']
    assert resultado['plan']['pasos'][0]['estado'] == 'fallido'
    assert 'No lo doy por hecho' in resultado['respuesta']


# ------------------------------------------------------------ presencia
def test_presencia_desactivada_no_clasifica():
    resultado = clasificar_presencia(False, inactividad_seg=0)
    assert resultado['estado'] == 'desactivada'
    assert resultado['actua_sola'] is False


def test_presencia_presente_por_actividad():
    resultado = clasificar_presencia(True, inactividad_seg=30)
    assert resultado['estado'] == 'presente'
    assert resultado['confianza'] == 'alta'


def test_presencia_inactividad_larga_no_es_ausencia():
    resultado = clasificar_presencia(True, inactividad_seg=7200)
    assert resultado['estado'] == 'desconocido'
    resultado = clasificar_presencia(
        True, inactividad_seg=7200,
        senales={'telefono_en_red_local': False})
    assert resultado['estado'] == 'desconocido'


def test_presencia_ausente_exige_senales():
    resultado = clasificar_presencia(
        True, inactividad_seg=7200,
        senales={'telefono_en_red_local': False,
                 'sesion_bloqueada': True})
    assert resultado['estado'] == 'ausente'
    assert resultado['confianza'] == 'media'
    assert 'no una certeza' in resultado['respuesta']


def test_presencia_sin_senal_no_inventa():
    for inactividad in (None, -5, 'mucho', float('nan'), True):
        resultado = clasificar_presencia(
            True, inactividad_seg=inactividad)
        assert resultado['estado'] == 'desconocido'
    resultado = clasificar_presencia(
        True, inactividad_seg=None,
        senales={'camara': True, 'telefono_en_red_local': 'sí'})
    assert resultado['estado'] == 'desconocido'


def test_presencia_senales_contradictorias():
    resultado = clasificar_presencia(
        True, inactividad_seg=10,
        senales={'sesion_bloqueada': True})
    assert resultado['estado'] == 'desconocido'
    resultado = clasificar_presencia(
        True, inactividad_seg=3600,
        senales={'movimiento_reciente': True})
    assert resultado['estado'] == 'presente'


# ------------------------------------------------------------ preparar PC
def test_planes_preparar_seguros_sin_fortnite():
    for modo in ('stream', 'estudio', 'general'):
        plan = crear_plan_preparar(modo)
        assert plan['confirmacion_requerida']
        texto = json.dumps(plan['acciones']).lower()
        assert 'fortnite' not in texto
        assert 'epic' not in texto
    plan = crear_plan_preparar('stream')
    assert any('iniciar el stream' in x
               for x in plan['no_incluye'])
    assert not any(accion.get('tipo') == 'iniciar_stream'
                   for accion in plan['acciones'])
    with pytest.raises(ValueError):
        crear_plan_preparar('fortnite')


def test_preparar_solo_tras_confirmacion():
    plan = crear_plan_preparar('estudio')
    hechas = []
    resultado = ejecutar_plan_preparar(
        plan, ejecutor_accion=lambda a: hechas.append(a) or True,
        canal='voz')
    assert not resultado['ok']
    assert resultado['confirmacion_requerida']
    assert hechas == []
    _si(canal='voz')
    resultado = ejecutar_plan_preparar(
        plan, ejecutor_accion=lambda a: hechas.append(a) or True,
        canal='voz')
    assert resultado['ok']
    assert len(hechas) == len(plan['acciones'])
    assert len(resultado['resultados']) == len(hechas)


def test_preparar_plan_alterado_rechazado_entero():
    plan = crear_plan_preparar('stream')
    plan['acciones'].append(
        {'tipo': 'abrir_programa', 'programa': 'fortnite',
         'descripcion': 'Abrir Fortnite'})
    hechas = []
    resultado = ejecutar_plan_preparar(
        plan, ejecutor_accion=lambda a: hechas.append(a),
        canal='voz')
    assert not resultado['ok'] and hechas == []
    assert not control_pc.hay_solicitud_pendiente()
    plan = crear_plan_preparar('general')
    plan['acciones'][0]['valor'] = 500
    resultado = ejecutar_plan_preparar(
        plan, ejecutor_accion=lambda a: hechas.append(a),
        canal='voz')
    assert not resultado['ok'] and hechas == []


def test_preparar_fallo_parcial_se_reporta():
    plan = crear_plan_preparar('general')
    ejecutar_plan_preparar(plan, ejecutor_accion=lambda a: True,
                           canal='chat')
    _si(canal='chat')

    def ejecutor(accion):
        if accion['tipo'] == 'abrir_programa':
            return 'Error: no encontré el programa'
        return True

    resultado = ejecutar_plan_preparar(
        plan, ejecutor_accion=ejecutor, canal='chat')
    assert not resultado['ok']
    assert '2 de 3' in resultado['respuesta']


def _eventos(modo, dias, hora=18, minuto=0):
    base = datetime(2026, 12, 19, hora, minuto)
    return [{'modo': modo,
             'momento': base - timedelta(days=d)}
            for d in dias]


def test_sugerencia_exige_tres_dias_distintos():
    ahora = datetime(2026, 12, 19, 18, 5)
    assert sugerir_preparacion(
        _eventos('stream', [1, 2]), ahora=ahora) is None
    # tres veces el mismo día no es hábito
    mismo_dia = [{'modo': 'stream',
                  'momento': datetime(2026, 12, 18, 18, m)}
                 for m in (0, 5, 10)]
    assert sugerir_preparacion(mismo_dia, ahora=ahora) is None
    sugerencia = sugerir_preparacion(
        _eventos('stream', [1, 2, 3]), ahora=ahora)
    assert sugerencia['modo'] == 'stream'
    assert sugerencia['dias'] == 3
    assert sugerencia['ejecuta_sola'] is False
    assert sugerencia['plan']['modo'] == 'stream'
    # sugerir no registra confirmación ni ejecuta
    assert not control_pc.hay_solicitud_pendiente()


def test_sugerencia_fuera_de_hora_o_ya_hecha_hoy():
    ahora = datetime(2026, 12, 19, 9, 0)
    assert sugerir_preparacion(
        _eventos('stream', [1, 2, 3], hora=18),
        ahora=ahora) is None
    ahora = datetime(2026, 12, 19, 18, 5)
    eventos = _eventos('stream', [0, 1, 2, 3])
    assert sugerir_preparacion(eventos, ahora=ahora) is None


def test_sugerencia_formato_rutinas_aprendidas():
    ahora = datetime(2026, 12, 19, 7, 10)
    eventos = [{'accion': 'modo estudio', 'fecha': fecha,
                'minutos': 7 * 60}
               for fecha in ('2026-12-16', '2026-12-17',
                             '2026-12-18')]
    sugerencia = sugerir_preparacion(eventos, ahora=ahora)
    assert sugerencia['modo'] == 'estudio'
    eventos.append({'accion': 'preparar para Fortnite',
                    'fecha': '2026-12-18', 'minutos': 7 * 60})
    assert sugerir_preparacion(eventos, ahora=ahora)['modo'] == \
        'estudio'


# ------------------------------------------------------------ coordinador
class OBSCompleto(OBSRegistrador):
    def cambiar_escena(self, nombre):
        self.llamadas.append(('escena', nombre))
        return {'ok': True, 'escena': nombre, 'motivo': ''}

    def iniciar_grabacion(self):
        self.llamadas.append('grabar')
        return {'ok': True, 'motivo': ''}

    def detener_grabacion(self):
        self.llamadas.append('parar_grabacion')
        return {'ok': True, 'ruta': None, 'motivo': ''}


def test_coordinador_obs_y_sin_configurar():
    obs = OBSCompleto()
    resultado = ejecutar_orden_ironman(
        'cambia a la escena Gameplay', canal='voz', obs=obs)
    assert resultado['ok']
    assert obs.llamadas == [('escena', 'Gameplay')]
    resultado = ejecutar_orden_ironman(
        'empieza la grabación', canal='voz', obs=None)
    assert not resultado['ok']
    assert 'no está configurado' in resultado['respuesta']
    resultado = ejecutar_orden_ironman(
        'inicia el stream', canal='voz', obs=obs)
    assert resultado['confirmacion_requerida']
    assert 'iniciar' not in obs.llamadas


def test_coordinador_clic_necesita_vision_y_luego_confirma():
    resultado = ejecutar_orden_ironman(
        'pica donde dice Guardar', canal='voz')
    assert resultado['accion'] == 'clic_necesita_vision'
    assert resultado['pendiente']['tipo'] == 'necesita_vision'
    assert 'Guardar' in resultado['pendiente']['prompt']['user']
    clics = []
    resultado = ejecutar_orden_ironman(
        'pica donde dice Guardar', canal='voz',
        coordenadas='{"x": 500, "y": 250, "confianza": 0.9}',
        ejecutor_clic=lambda x, y, d: clics.append((x, y)))
    assert resultado['confirmacion_requerida']
    assert clics == []
    _si(canal='voz')
    resultado = ejecutar_orden_ironman(
        'pica donde dice Guardar', canal='voz',
        coordenadas='{"x": 500, "y": 250, "confianza": 0.9}',
        ejecutor_clic=lambda x, y, d: clics.append((x, y)))
    assert resultado['ok'] and clics == [(500, 250)]


def test_coordinador_navegador_presencia_preparar():
    hechos = []
    resultado = ejecutar_orden_ironman(
        'abre la página youtube.com', canal='chat',
        ejecutor_navegador=lambda p: hechos.append(p) or True)
    assert resultado['confirmacion_requerida']
    assert hechos == []
    assert resultado['plan']['pasos'][0]['url'] == \
        'https://youtube.com/'
    _si(canal='chat')
    resultado = ejecutar_paso_navegador(
        resultado['plan'],
        ejecutor=lambda p: hechos.append(p) or True,
        canal='chat')
    assert resultado['ok'] and len(hechos) == 1

    resultado = ejecutar_orden_ironman(
        '¿estoy en casa?', presencia_activa=True,
        inactividad_seg=20)
    assert resultado['ok']
    assert resultado['pendiente']['estado'] == 'presente'
    resultado = ejecutar_orden_ironman('activa la presencia')
    assert not resultado['ok']
    assert resultado['pendiente'] == {
        'tipo': 'opt_in_presencia', 'valor': True}

    hechas = []
    resultado = ejecutar_orden_ironman(
        'modo estudio', canal='voz',
        ejecutor_preparar=lambda a: hechas.append(a) or True)
    assert resultado['confirmacion_requerida'] and hechas == []
    _si(canal='voz')
    resultado = ejecutar_plan_preparar(
        resultado['plan'],
        ejecutor_accion=lambda a: hechas.append(a) or True,
        canal='voz')
    assert resultado['ok'] and hechas


def test_coordinador_no_orden_no_toca_nada():
    resultado = ejecutar_orden_ironman('cuéntame un chiste',
                                       canal='voz')
    assert not resultado['ok']
    assert resultado['accion'] is None
    resultado = ejecutar_orden_ironman(
        'prepárame la PC para Fortnite', canal='voz')
    assert not resultado['ok']
    assert resultado['accion'] == 'rechazado'


def test_modulo_no_importa_ui_ni_red_externa():
    import pathlib
    fuente = pathlib.Path(ironman.__file__).read_text(
        encoding='utf-8')
    assert 'from ui' not in fuente and 'import ui' not in fuente
    assert "OBS_HOST = '127.0.0.1'" in fuente
    assert 'requests' not in fuente


def test_obs_pedir_publico_solo_lectura():
    falso = SocketFalsoOBS()
    cliente = _cliente_obs(falso)
    for tipo in ('StartStream', 'StopStream',
                 'SetStreamServiceSettings', 'StartRecord',
                 'SetCurrentProgramScene'):
        resultado = cliente.pedir(tipo)
        assert not resultado['ok'], tipo
    assert falso.peticiones == []      # no se envió nada
    assert cliente.pedir('GetVersion')['ok']


def test_piloto_clic_en_pagar_rechazado():
    for descripcion in ('Pagar ahora', 'Enviar formulario',
                        'Iniciar sesión'):
        plan = crear_plan_navegador(pasos=[
            {'tipo': 'clic_enlace', 'descripcion': descripcion}])
        assert plan['pasos'][0]['estado'] == 'rechazado', descripcion
    plan = crear_plan_navegador(pasos=[
        {'tipo': 'clic_enlace', 'descripcion': 'Ver más'}])
    assert plan['pasos'][0]['estado'] == 'pendiente'


def test_sugerencia_eventos_futuros_no_cuentan():
    ahora = datetime(2026, 12, 19, 18, 5)
    futuros = [{'modo': 'stream',
                'momento': datetime(2026, 12, 20 + d, 18, 0)}
               for d in range(3)]
    assert sugerir_preparacion(futuros, ahora=ahora) is None


def test_url_host_ip():
    assert validar_url('http://127.0.0.1:8080/panel')['ok']
    validada = validar_url('http://[::1]:8080/panel')
    assert validada['ok']
    assert validada['url'] == 'http://[::1]:8080/panel'
