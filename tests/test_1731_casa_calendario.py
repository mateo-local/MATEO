"""Backend 1.7.31: casa inteligente (Home Assistant local opt-in) y
calendario/correo («vida completa»). Controles negativos incluidos:
URL pública rechazada, HA sin configurar no finge ni llama a la red,
el token no aparece en estado, orden ambigua no ejecuta, el briefing
sale de datos reales y sin eventos no inventa examen, la contraseña
no está en claro en disco y el correo sin conectar no inventa
correos."""
import io
import json
import os
import stat
from datetime import date

import pytest

TOKEN = 'token-secreto-de-prueba-123'
CONTRASENA = 'contrasena-super-secreta-456'


# ------------------------------------------------------------- casa: URL
def test_url_local_valida_se_normaliza():
    from services.casa_inteligente import validar_url_ha
    for url, esperada in (
            ('http://192.168.1.10:8123', 'http://192.168.1.10:8123'),
            ('http://192.168.1.10:8123/', 'http://192.168.1.10:8123'),
            ('https://10.0.0.5:8123', 'https://10.0.0.5:8123'),
            ('http://172.16.0.9:8123', 'http://172.16.0.9:8123'),
            ('http://127.0.0.1:8123', 'http://127.0.0.1:8123'),
            ('http://localhost:8123', 'http://localhost:8123'),
            ('http://homeassistant.local:8123',
             'http://homeassistant.local:8123'),
            ('http://[::1]:8123', 'http://[::1]:8123')):
        resultado = validar_url_ha(url)
        assert resultado['ok'], (url, resultado)
        assert resultado['url'] == esperada


@pytest.mark.parametrize('url', [
    'http://8.8.8.8:8123',               # IP pública
    'https://1.1.1.1:8123',              # IP pública
    'http://172.32.0.1:8123',            # justo fuera de 172.16/12
    'https://mi-casa.duckdns.org:8123',  # dominio de internet
    'https://example.com',               # dominio de internet
    'http://homeassistant:8123',         # nombre suelto sin .local
    'ftp://192.168.1.10:8123',           # esquema no http(s)
    'http://usuario:clave@192.168.1.10:8123',  # credenciales en URL
    'http://192.168.1.10:8123/?x=1',     # query en la base
    'http://192.168.1.10:99999',         # puerto imposible
    '', '   ', 'no-es-una-url',
])
def test_url_no_local_rechazada_con_motivo(url):
    from services.casa_inteligente import validar_url_ha
    resultado = validar_url_ha(url)
    assert resultado['ok'] is False
    assert resultado['url'] == ''
    assert resultado['motivo']


# ------------------------------------------------- casa: sin configurar
class _PeticionEspia:
    """Petición capturada por la conexión falsa (transporte fijado)."""

    def __init__(self, esquema, nombre_host, puerto, metodo, ruta,
                 datos, cabeceras):
        self.full_url = f'{esquema}://{nombre_host}:{puerto}{ruta}'
        self._metodo = metodo
        self.data = datos
        self._cabeceras = cabeceras

    def get_method(self):
        return self._metodo

    def get_header(self, nombre):
        return self._cabeceras.get(nombre)


class _RespuestaEspia:
    def __init__(self, cuerpo):
        self.status = 200
        self._cuerpo = cuerpo

    def read(self, n=-1):
        return self._cuerpo


class OpenerEspia:
    """[1.7.35] conexion_factory falsa: recibe la IP ya validada y
    registra la petición; responde JSON sin red real. (Antes era
    un opener tipo urllib; ese transporte ya no existe.)"""

    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.peticiones = []   # [(peticion, timeout)]
        self.destinos = []     # [(ip, puerto, nombre_host)]

    def __call__(self, esquema, ip, puerto, nombre_host, scope_id,
                 timeout):
        self.destinos.append((str(ip), puerto, nombre_host))
        espia = self

        class _Conexion:
            def connect(self):
                pass

            def request(self, metodo, ruta, body=None, headers=None):
                espia.peticiones.append((
                    _PeticionEspia(esquema, nombre_host, puerto,
                                   metodo, ruta, body,
                                   headers or {}), timeout))
                cuerpo = espia.respuestas.pop(0)
                if isinstance(cuerpo, Exception):
                    raise cuerpo
                self._cuerpo = json.dumps(cuerpo).encode('utf-8')

            def getresponse(self):
                return _RespuestaEspia(self._cuerpo)

            def close(self):
                pass

        return _Conexion()


def test_ha_sin_configurar_no_finge_ni_llama_red():
    from services.casa_inteligente import CasaInteligente
    espia = OpenerEspia([])
    for casa in (CasaInteligente(conexion_factory=espia),
                 CasaInteligente(url='http://192.168.1.10:8123',
                                 conexion_factory=espia),          # sin token
                 CasaInteligente(token=TOKEN, conexion_factory=espia),
                 CasaInteligente(url='https://example.com',
                                 token=TOKEN, conexion_factory=espia)):
        assert casa.configurada is False
        descubrimiento = casa.descubrir()
        assert descubrimiento['ok'] is False
        assert descubrimiento['dispositivos'] == []
        assert 'sin fingir' in descubrimiento['motivo'].lower() \
            or 'no finjo' in descubrimiento['motivo'].lower()
        control = casa.controlar('light.cocina', 'encender')
        assert control['ok'] is False
    assert espia.peticiones == []  # cero red


def test_estado_nunca_devuelve_el_token():
    from services.casa_inteligente import CasaInteligente
    casa = CasaInteligente(url='http://192.168.1.10:8123',
                           token=TOKEN, conexion_factory=OpenerEspia([]))
    estado = casa.estado()
    assert estado['configurada'] is True
    assert estado['tiene_token'] is True
    assert TOKEN not in json.dumps(estado)


def test_descubrir_filtra_dominios_utiles_y_manda_bearer():
    from services.casa_inteligente import CasaInteligente
    estados = [
        {'entity_id': 'light.cocina', 'state': 'off',
         'attributes': {'friendly_name': 'Luz cocina'}},
        {'entity_id': 'scene.cine', 'state': 'scening',
         'attributes': {'friendly_name': 'Cine'}},
        {'entity_id': 'sensor.temperatura', 'state': '21',
         'attributes': {'friendly_name': 'Temperatura'}},
        {'entity_id': 'lock.puerta', 'state': 'locked',
         'attributes': {'friendly_name': 'Cerradura'}},
        {'entity_id': 'switch.enchufe_tv', 'state': 'on',
         'attributes': {}},
        {'entity_id': 'basura', 'state': 'x', 'attributes': {}},
        'no-es-un-dict',
    ]
    espia = OpenerEspia([estados])
    # [1.7.32 P2-03] .local se resuelve antes de mandar el token:
    # el resolver falso confirma que apunta a la LAN.
    casa = CasaInteligente(
        url='http://homeassistant.local:8123', token=TOKEN,
        conexion_factory=espia,
        resolver=lambda h, p: [(2, 1, 6, '', ('192.168.1.10', 0))])
    resultado = casa.descubrir()
    assert resultado['ok'] is True
    ids = [d['entity_id'] for d in resultado['dispositivos']]
    assert ids == ['light.cocina', 'scene.cine', 'switch.enchufe_tv']
    luz = resultado['dispositivos'][0]
    assert luz == {'entity_id': 'light.cocina', 'dominio': 'light',
                   'nombre': 'Luz cocina', 'estado': 'off'}
    peticion, timeout = espia.peticiones[0]
    assert peticion.full_url == \
        'http://homeassistant.local:8123/api/states'
    assert peticion.get_method() == 'GET'
    assert peticion.get_header('Authorization') == f'Bearer {TOKEN}'
    assert timeout == 5


def test_descubrir_error_de_red_es_honesto_y_sin_token():
    from services.casa_inteligente import CasaInteligente
    espia = OpenerEspia([OSError('sin ruta')])
    casa = CasaInteligente(url='http://192.168.1.10:8123',
                           token=TOKEN, conexion_factory=espia)
    resultado = casa.descubrir()
    assert resultado['ok'] is False
    assert resultado['dispositivos'] == []
    assert TOKEN not in resultado['motivo']


def test_controlar_post_al_servicio_correcto():
    from services.casa_inteligente import CasaInteligente
    espia = OpenerEspia([[], [], [], []])
    casa = CasaInteligente(url='http://192.168.1.10:8123',
                           token=TOKEN, conexion_factory=espia)
    assert casa.controlar('light.cocina', 'encender')['ok'] is True
    assert casa.controlar('light.cocina', 'turn_off')['ok'] is True
    assert casa.controlar('scene.cine', 'activar')['ok'] is True
    assert casa.controlar('cover.persiana', 'apagar')['ok'] is True
    urls = [p.full_url for p, _t in espia.peticiones]
    assert urls == [
        'http://192.168.1.10:8123/api/services/light/turn_on',
        'http://192.168.1.10:8123/api/services/light/turn_off',
        'http://192.168.1.10:8123/api/services/scene/turn_on',
        'http://192.168.1.10:8123/api/services/cover/close_cover',
    ]
    cuerpo = json.loads(espia.peticiones[0][0].data.decode('utf-8'))
    assert cuerpo == {'entity_id': 'light.cocina'}
    assert espia.peticiones[0][0].get_method() == 'POST'


@pytest.mark.parametrize('entity_id,accion', [
    ('lock.puerta', 'encender'),      # cerradura: fuera de alcance
    ('alarm_panel.casa', 'apagar'),   # alarma: fuera de alcance
    ('sensor.temperatura', 'encender'),
    ('light.cocina', 'explotar'),
    ('scene.cine', 'apagar'),         # una escena no se apaga
    ('no-es-entidad', 'encender'),
])
def test_controlar_rechaza_sin_tocar_red(entity_id, accion):
    from services.casa_inteligente import CasaInteligente
    espia = OpenerEspia([])
    casa = CasaInteligente(url='http://192.168.1.10:8123',
                           token=TOKEN, conexion_factory=espia)
    resultado = casa.controlar(entity_id, accion)
    assert resultado['ok'] is False
    assert resultado['motivo']
    assert espia.peticiones == []


# ------------------------------------------------ casa: órdenes de voz
DISPOSITIVOS = [
    {'entity_id': 'light.cocina', 'dominio': 'light',
     'nombre': 'Luz cocina', 'estado': 'off'},
    {'entity_id': 'light.bano', 'dominio': 'light',
     'nombre': 'Luz baño', 'estado': 'on'},
    {'entity_id': 'scene.cine', 'dominio': 'scene',
     'nombre': 'Cine', 'estado': 'scening'},
    {'entity_id': 'fan.ventilador_sala', 'dominio': 'fan',
     'nombre': 'Ventilador sala', 'estado': 'off'},
]


def test_detectar_orden_casa_en_espanol():
    from services.casa_inteligente import detectar_orden_casa
    orden = detectar_orden_casa('Enciende la luz de la cocina',
                                DISPOSITIVOS)
    assert orden['accion'] == 'encender'
    assert orden['entity_id'] == 'light.cocina'
    orden = detectar_orden_casa('apaga la luz del baño', DISPOSITIVOS)
    assert orden['accion'] == 'apagar'
    assert orden['entity_id'] == 'light.bano'
    # Sin acentos en la transcripción también casa (bano = baño).
    orden = detectar_orden_casa('apaga la luz del bano', DISPOSITIVOS)
    assert orden['entity_id'] == 'light.bano'
    orden = detectar_orden_casa('activa la escena cine', DISPOSITIVOS)
    assert orden['accion'] == 'encender'
    assert orden['entity_id'] == 'scene.cine'
    # No es orden de casa: None, que responda quien toque.
    assert detectar_orden_casa('pon una canción de corridos',
                               DISPOSITIVOS) is None
    assert detectar_orden_casa('qué hora es', DISPOSITIVOS) is None
    # Verbo de casa sin coincidencia: aclarar honesto, no inventar.
    orden = detectar_orden_casa('enciende la luz del garaje',
                                DISPOSITIVOS)
    assert orden['accion'] == 'aclarar'
    assert 'garaje' in orden['motivo']


def test_orden_ambigua_pide_aclaracion_y_no_ejecuta():
    from services.casa_inteligente import (CasaInteligente,
                                           detectar_orden_casa,
                                           ejecutar_orden_casa)
    # «la luz» con dos luces: ambiguo.
    orden = detectar_orden_casa('enciende la luz', DISPOSITIVOS)
    assert orden['accion'] == 'aclarar'
    assert len(orden['candidatos']) == 2
    # Dos dispositivos con el mismo nombre: empate, aclarar.
    gemelos = DISPOSITIVOS + [
        {'entity_id': 'light.cocina_2', 'dominio': 'light',
         'nombre': 'Luz cocina', 'estado': 'off'}]
    orden = detectar_orden_casa('enciende la luz de la cocina', gemelos)
    assert orden['accion'] == 'aclarar'
    assert len(orden['candidatos']) == 2
    # Y al ejecutar, cero llamadas de control.
    espia = OpenerEspia([])
    casa = CasaInteligente(url='http://192.168.1.10:8123',
                           token=TOKEN, conexion_factory=espia)
    salida = ejecutar_orden_casa('enciende la luz', casa, DISPOSITIVOS)
    assert salida['ok'] is False
    assert salida['pendiente'] is None
    assert espia.peticiones == []


def test_ejecutar_orden_casa_respuesta_hablada():
    from services.casa_inteligente import (CasaInteligente,
                                           ejecutar_orden_casa)
    espia = OpenerEspia([[]])
    casa = CasaInteligente(url='http://192.168.1.10:8123',
                           token=TOKEN, conexion_factory=espia)
    salida = ejecutar_orden_casa('enciende la luz de la cocina', casa,
                                 DISPOSITIVOS)
    assert salida['ok'] is True
    assert 'Luz cocina' in salida['respuesta']
    assert len(espia.peticiones) == 1
    # Sin configurar: ni red ni fingir.
    espia2 = OpenerEspia([])
    salida = ejecutar_orden_casa(
        'enciende la luz de la cocina',
        CasaInteligente(conexion_factory=espia2), DISPOSITIVOS)
    assert salida['ok'] is False
    assert 'no finjo' in salida['respuesta'].lower()
    assert espia2.peticiones == []


def test_escena_y_cerradura_piden_confirmacion_sin_ejecutar():
    from services.casa_inteligente import (CasaInteligente,
                                           ejecutar_orden_casa)
    espia = OpenerEspia([])
    casa = CasaInteligente(url='http://192.168.1.10:8123',
                           token=TOKEN, conexion_factory=espia)
    salida = ejecutar_orden_casa('activa la escena cine', casa,
                                 DISPOSITIVOS)
    assert salida['ok'] is False
    assert salida['pendiente']['entity_id'] == 'scene.cine'
    assert salida['pendiente']['confirmacion_requerida'] is True
    assert 'confirmas' in salida['respuesta'].lower()
    con_cerradura = DISPOSITIVOS + [
        {'entity_id': 'lock.puerta', 'dominio': 'lock',
         'nombre': 'Cerradura puerta', 'estado': 'unlocked'}]
    salida = ejecutar_orden_casa('cierra la cerradura de la puerta',
                                 casa, con_cerradura)
    assert salida['ok'] is False
    assert salida['pendiente']['entity_id'] == 'lock.puerta'
    assert espia.peticiones == []  # nada se ejecutó


def test_ejecutar_descubre_dispositivos_si_no_se_pasan():
    from services.casa_inteligente import (CasaInteligente,
                                           ejecutar_orden_casa)
    estados = [{'entity_id': 'light.cocina', 'state': 'off',
                'attributes': {'friendly_name': 'Luz cocina'}}]
    espia = OpenerEspia([estados, []])
    casa = CasaInteligente(url='http://192.168.1.10:8123',
                           token=TOKEN, conexion_factory=espia)
    salida = ejecutar_orden_casa('enciende la luz de la cocina', casa)
    assert salida['ok'] is True
    assert [p.get_method() for p, _t in espia.peticiones] == [
        'GET', 'POST']


# ----------------------------------------------------------- calendario
HOY = date(2026, 12, 17)  # jueves


def _calendario(tmp_path):
    from services.calendario_correo import CalendarioLocal
    return CalendarioLocal(tmp_path / 'calendario.db')


def test_calendario_agregar_listar_proximos_borrar(tmp_path):
    calendario = _calendario(tmp_path)
    examen = calendario.agregar('Matemáticas', '2026-12-18',
                                hora='09:00', tipo='examen')
    assert examen['id'] >= 1
    assert examen['fecha'] == '2026-12-18'
    calendario.agregar('Dentista', '2026-12-17', hora='17:30',
                       tipo='cita')
    calendario.agregar('Cumpleaños de mamá', '2027-01-20')
    proximos = calendario.proximos(dias=7, ahora=HOY)
    assert [e['titulo'] for e in proximos] == ['Dentista',
                                               'Matemáticas']
    rango = calendario.listar(desde='2026-12-18', hasta='2027-01-20')
    assert [e['titulo'] for e in rango] == ['Matemáticas',
                                            'Cumpleaños de mamá']
    assert calendario.borrar(examen['id']) is True
    assert calendario.borrar(examen['id']) is False
    assert [e['titulo'] for e in calendario.listar()] == [
        'Dentista', 'Cumpleaños de mamá']
    with pytest.raises(ValueError):
        calendario.agregar('', '2026-12-18')
    with pytest.raises(ValueError):
        calendario.agregar('Algo', '18/12/2026')
    with pytest.raises(ValueError):
        calendario.agregar('Algo', '2026-12-18', hora='25:99')


def test_briefing_sale_de_datos_reales_y_sin_eventos_no_inventa(
        tmp_path):
    calendario = _calendario(tmp_path)
    lineas = calendario.lineas_briefing(ahora=HOY)
    assert len(lineas) == 1
    assert 'no tienes nada' in lineas[0].lower()
    assert 'examen' not in lineas[0].lower()
    calendario.agregar('Matemáticas', '2026-12-18', hora='09:00',
                       tipo='examen')
    calendario.agregar('Entrenamiento', '2026-12-21')
    lineas = calendario.lineas_briefing(ahora=HOY)
    assert lineas[0] == ('Mañana tienes examen de Matemáticas '
                         'a las 09:00.')
    assert any('lunes 21 de diciembre' in linea
               and 'Entrenamiento' in linea for linea in lineas)
    # Título que ya trae el tipo: no se duplica.
    calendario.agregar('examen de historia', '2026-12-17',
                       tipo='examen')
    lineas = calendario.lineas_briefing(ahora=HOY)
    assert lineas[0] == 'Hoy tienes examen de historia.'


def test_detectar_orden_calendario_agregar():
    from services.calendario_correo import detectar_orden_calendario
    orden = detectar_orden_calendario(
        'agrega examen de matemáticas mañana', ahora=HOY)
    assert orden == {'accion': 'agregar',
                     'titulo': 'examen de matemáticas',
                     'fecha': '2026-12-18', 'hora': '',
                     'tipo': 'examen'}
    orden = detectar_orden_calendario('tengo examen el viernes',
                                      ahora=HOY)
    assert orden['accion'] == 'agregar'
    assert orden['fecha'] == '2026-12-18'  # HOY es jueves
    assert orden['titulo'] == 'examen'
    orden = detectar_orden_calendario(
        'apunta dentista pasado mañana a las 5 de la tarde',
        ahora=HOY)
    assert orden['fecha'] == '2026-12-19'
    assert orden['hora'] == '17:00'
    assert orden['titulo'] == 'dentista'
    orden = detectar_orden_calendario(
        'agrega tarea de historia el 20/12', ahora=HOY)
    assert orden['fecha'] == '2026-12-20'
    assert orden['tipo'] == 'tarea'
    # dd/mm ya pasado este año: se entiende el año que viene.
    orden = detectar_orden_calendario('agrega revisión el 10/01',
                                      ahora=HOY)
    assert orden['fecha'] == '2027-01-10'


def test_detectar_orden_calendario_consultar_y_aclarar():
    from services.calendario_correo import detectar_orden_calendario
    orden = detectar_orden_calendario('qué tengo mañana', ahora=HOY)
    assert orden['accion'] == 'consultar'
    assert orden['desde'] == orden['hasta'] == '2026-12-18'
    orden = detectar_orden_calendario('qué tengo esta semana',
                                      ahora=HOY)
    assert orden['accion'] == 'consultar'
    assert orden['desde'] == '2026-12-17'
    assert orden['hasta'] == '2026-12-24'
    # Sin fecha clara: aclarar, no inventa el día.
    orden = detectar_orden_calendario('agrega examen de matemáticas',
                                      ahora=HOY)
    assert orden['accion'] == 'aclarar'
    assert orden['titulo'] == 'examen de matemáticas'
    # Fecha imposible: aclarar.
    orden = detectar_orden_calendario('agrega algo el 31/02',
                                      ahora=HOY)
    assert orden['accion'] == 'aclarar'
    # No es de calendario: None.
    assert detectar_orden_calendario('enciende la luz de la cocina',
                                     ahora=HOY) is None
    assert detectar_orden_calendario('qué hora es', ahora=HOY) is None


# ---------------------------------------------------------------- correo
def test_contrasena_no_esta_en_claro_en_disco(tmp_path):
    from services.calendario_correo import (
        cargar_credenciales_correo, estado_correo,
        guardar_credenciales_correo)
    ruta = tmp_path / 'correo.json'
    estado = guardar_credenciales_correo(
        ruta, 'imap.ejemplo.com', 'mateo@ejemplo.com', CONTRASENA)
    assert estado['configurado'] is True
    assert estado['host'] == 'imap.ejemplo.com'
    assert CONTRASENA not in json.dumps(estado)
    assert CONTRASENA not in json.dumps(estado_correo(ruta))
    # Ni en el archivo de credenciales ni en la clave hermana.
    for archivo in tmp_path.iterdir():
        assert CONTRASENA.encode() not in archivo.read_bytes(), archivo
    cargadas = cargar_credenciales_correo(ruta)
    assert cargadas['contrasena'] == CONTRASENA
    assert cargadas['usuario'] == 'mateo@ejemplo.com'
    assert cargadas['puerto'] == 993
    if os.name != 'nt':
        # Clave hermana restringida a 0600.
        clave = tmp_path / 'correo.json.clave'
        assert clave.exists()
        assert stat.S_IMODE(clave.stat().st_mode) == 0o600
        assert stat.S_IMODE(ruta.stat().st_mode) == 0o600


def test_correo_sin_conectar_no_inventa_correos(tmp_path):
    from services.calendario_correo import (estado_correo,
                                           resumen_correo)
    ruta = tmp_path / 'correo.json'
    estado = estado_correo(ruta)
    assert estado['configurado'] is False
    assert 'no está conectado' in estado['motivo']
    resumen = resumen_correo(ruta)
    assert resumen['ok'] is False
    assert resumen['correos'] == []
    assert 'no está conectado' in resumen['motivo']


def test_guardar_correo_invalido_no_escribe_nada(tmp_path):
    from services.calendario_correo import (CorreoError,
                                           guardar_credenciales_correo)
    ruta = tmp_path / 'correo.json'
    for argumentos in (('', 'u@e.com', CONTRASENA),
                       ('imap.ejemplo.com', '', CONTRASENA),
                       ('imap.ejemplo.com', 'u@e.com', '')):
        with pytest.raises(CorreoError):
            guardar_credenciales_correo(ruta, *argumentos)
    assert not ruta.exists()


def test_sin_cripto_seria_no_guarda_texto_plano(tmp_path, monkeypatch):
    import services.calendario_correo as modulo
    monkeypatch.setattr(modulo, '_dpapi_disponible', lambda: False)
    monkeypatch.setattr(modulo, '_aesgcm', lambda: None)
    ruta = tmp_path / 'correo.json'
    with pytest.raises(modulo.CorreoError):
        modulo.guardar_credenciales_correo(
            ruta, 'imap.ejemplo.com', 'mateo@ejemplo.com', CONTRASENA)
    assert list(tmp_path.iterdir()) == []  # ni credenciales ni clave


def test_borrar_credenciales_correo(tmp_path):
    from services.calendario_correo import (
        borrar_credenciales_correo, estado_correo,
        guardar_credenciales_correo)
    ruta = tmp_path / 'correo.json'
    guardar_credenciales_correo(ruta, 'imap.ejemplo.com',
                                'mateo@ejemplo.com', CONTRASENA)
    assert borrar_credenciales_correo(ruta) is True
    assert estado_correo(ruta)['configurado'] is False
    assert borrar_credenciales_correo(ruta) is False
    assert list(tmp_path.iterdir()) == []  # clave hermana también fuera


class ImapFalso:
    """IMAP inyectable: registra qué se pidió (solo cabeceras)."""

    def __init__(self):
        self.fetch_specs = []
        self.login_args = None

    def login(self, usuario, contrasena):
        self.login_args = (usuario, contrasena)
        return 'OK', [b'']

    def select(self, buzon, readonly=False):
        assert buzon == 'INBOX' and readonly is True
        return 'OK', [b'2']

    def search(self, charset, criterio):
        return 'OK', [b'1 2']

    def fetch(self, mensaje_id, spec):
        self.fetch_specs.append(spec)
        cabeceras = {
            b'1': (b'From: Escuela <avisos@escuela.example>\r\n'
                   b'Subject: =?utf-8?q?Examen_ma=C3=B1ana?=\r\n'
                   b'Date: Thu, 17 Dec 2026 08:00:00 -0600\r\n\r\n'),
            b'2': (b'From: mama@example.com\r\n'
                   b'Subject: La comida\r\n'
                   b'Date: Thu, 17 Dec 2026 09:30:00 -0600\r\n\r\n'),
        }
        return 'OK', [(b'1 (BODY[HEADER.FIELDS] {10}',
                       cabeceras[mensaje_id]), b')']

    def logout(self):
        return 'BYE', [b'']


def test_resumen_correo_solo_cabeceras_recientes(tmp_path):
    from services.calendario_correo import (guardar_credenciales_correo,
                                           resumen_correo)
    ruta = tmp_path / 'correo.json'
    guardar_credenciales_correo(ruta, 'imap.ejemplo.com',
                                'mateo@ejemplo.com', CONTRASENA)
    falso = ImapFalso()
    resumen = resumen_correo(
        ruta, limite=5,
        imap_factory=lambda host, puerto: falso)
    assert resumen['ok'] is True
    assert [c['asunto'] for c in resumen['correos']] == [
        'La comida', 'Examen mañana']  # más reciente primero
    assert resumen['correos'][1]['remitente'] == \
        'Escuela <avisos@escuela.example>'
    assert falso.login_args == ('mateo@ejemplo.com', CONTRASENA)
    # Solo cabeceras, con PEEK (no marca leídos), nunca el cuerpo.
    assert falso.fetch_specs
    for spec in falso.fetch_specs:
        assert 'HEADER.FIELDS (FROM SUBJECT DATE)' in spec
        assert 'BODY.PEEK' in spec
        assert spec != '(RFC822)'


def test_resumen_correo_fallo_no_inventa_ni_filtra_contrasena(
        tmp_path):
    from services.calendario_correo import (guardar_credenciales_correo,
                                           resumen_correo)
    ruta = tmp_path / 'correo.json'
    guardar_credenciales_correo(ruta, 'imap.ejemplo.com',
                                'mateo@ejemplo.com', CONTRASENA)

    def factory_rota(host, puerto):
        raise OSError('red caída')

    resumen = resumen_correo(ruta, imap_factory=factory_rota)
    assert resumen['ok'] is False
    assert resumen['correos'] == []
    assert CONTRASENA not in resumen['motivo']
