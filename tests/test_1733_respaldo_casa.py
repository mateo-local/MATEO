"""1.7.33 solo seguridad: P2-04 (restaurar respaldo cifrado exige
copia previa COMPLETA, no solo que create_backup no lance), P2-03
(Home Assistant: conectar a la IP validada sin re-resolver, Host y
SNI con el nombre original, sin seguir redirecciones con el token)
y P2-01 (aviso LAN reforzado en Ajustes)."""
import io
import json
import ssl
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOKEN = 'token-secreto-1733'


# ---------------------------------------------------------- P2-04 respaldo
@pytest.mark.parametrize('resumen,esperado', [
    ({'files': 3, 'skipped': [], 'completo': True}, True),
    ({'files': 3, 'skipped': []}, True),          # resumen sin la clave
    ({'files': 3, 'skipped': ['mateo.db']}, False),
    ({'files': 3, 'skipped': ['settings.json']}, False),  # no solo bases
    ({'files': 0, 'skipped': []}, False),          # no se copió nada
    ({'files': 3, 'skipped': [], 'completo': False}, False),
    ({'skipped': []}, False),                      # falta files
    ({'files': 3}, False),                         # falta skipped
    ({'files': True, 'skipped': []}, False),       # bool no es un conteo
    ({'files': 3, 'skipped': 'mateo.db'}, False),  # forma rara
    (None, False),
    ('backup_20261217', False),
])
def test_copia_previa_completa(resumen, esperado):
    from services.backup import copia_previa_completa
    assert copia_previa_completa(resumen) is esperado


def _preparar_backup(tmp_path, monkeypatch):
    import services.backup as backup
    data = tmp_path / 'data'
    data.mkdir()
    backups = tmp_path / 'backups'
    backups.mkdir()
    monkeypatch.setattr(backup, 'DATA', data)
    monkeypatch.setattr(backup, 'BACKUPS', backups)
    monkeypatch.setattr(backup, 'audit', lambda *a, **k: None)
    (data / 'mateo.db').write_bytes(b'base')
    (data / 'settings.json').write_text('{}', encoding='utf-8')
    return backup


def test_backup_incompleto_sin_excepcion_no_vale_para_restaurar(
        tmp_path, monkeypatch):
    # El caso P2-04 real: create_backup NO lanza, devuelve resumen
    # con skipped. Ese resumen no debe autorizar la restauración.
    backup = _preparar_backup(tmp_path, monkeypatch)
    monkeypatch.setattr(backup, '_copy_database', lambda s, t: False)
    resumen = backup.create_backup()
    assert resumen['skipped'] == ['mateo.db']
    assert resumen['completo'] is False
    assert backup.copia_previa_completa(resumen) is False


def test_backup_completo_real_si_vale_para_restaurar(
        tmp_path, monkeypatch):
    backup = _preparar_backup(tmp_path, monkeypatch)
    monkeypatch.setattr(backup, '_copy_database',
                        lambda s, t: Path(t).write_bytes(b'ok') or True)
    resumen = backup.create_backup()
    assert resumen['skipped'] == []
    assert resumen['completo'] is True
    assert backup.copia_previa_completa(resumen) is True


def test_import_respaldo_verifica_resumen_antes_de_aplicar():
    texto = (ROOT / 'ui/webstudio.py').read_text()
    bloque = texto[texto.index('def importRespaldoCifrado'):]
    bloque = bloque[:bloque.index('# -------------------------------------------')]
    assert 'resumen_previo = create_backup()' in bloque
    assert 'copia_previa_completa(resumen_previo)' in bloque
    assert 'No restauré nada' in bloque
    # La verificación y el abort van ANTES de sustituir datos.
    assert bloque.index('copia_previa_completa(resumen_previo)') \
        < bloque.index('aplicar_datos(')


# ---------------------------------------------------------- P2-03 casa
class _RespuestaFalsa:
    def __init__(self, estado, cuerpo):
        self.status = estado
        self._cuerpo = cuerpo

    def read(self, n=-1):
        return self._cuerpo[:n] if n and n > 0 else self._cuerpo


class _ConexionFalsa:
    def __init__(self, fabrica, esquema, ip, puerto, nombre_host,
                 scope_id, timeout):
        self.fabrica = fabrica
        self.esquema = esquema
        self.ip = str(ip)
        self.puerto = puerto
        self.nombre_host = nombre_host
        self.scope_id = scope_id
        self.timeout = timeout
        self.conectada = False
        self.peticiones = []
        self.cerrada = False

    def connect(self):
        if self.ip in self.fabrica.ips_que_fallan:
            raise OSError('sin ruta (falso)')
        self.conectada = True

    def request(self, metodo, ruta, body=None, headers=None):
        self.peticiones.append(
            {'metodo': metodo, 'ruta': ruta, 'body': body,
             'headers': dict(headers or {})})

    def getresponse(self):
        estado, cuerpo = self.fabrica.respuestas.pop(0)
        if isinstance(cuerpo, (dict, list)):
            cuerpo = json.dumps(cuerpo).encode('utf-8')
        return _RespuestaFalsa(estado, cuerpo)

    def close(self):
        self.cerrada = True


class _FabricaFalsa:
    """conexion_factory inyectable: captura destino y petición."""

    def __init__(self, respuestas=(), ips_que_fallan=()):
        self.respuestas = list(respuestas)
        self.ips_que_fallan = set(ips_que_fallan)
        self.conexiones = []

    def __call__(self, esquema, ip, puerto, nombre_host, scope_id,
                 timeout):
        conexion = _ConexionFalsa(self, esquema, ip, puerto,
                                  nombre_host, scope_id, timeout)
        self.conexiones.append(conexion)
        return conexion


def _resolver_a(*ips):
    llamadas = []

    def resolver(host, puerto):
        llamadas.append(host)
        return [(2, 1, 6, '', (ip, 0)) for ip in ips]

    resolver.llamadas = llamadas
    return resolver


def test_casa_conecta_a_ip_validada_sin_re_resolver():
    from services.casa_inteligente import CasaInteligente
    # Si algo volviera a resolver, la segunda respuesta apuntaría
    # fuera: el pinning debe conectar a la IP de la ÚNICA resolución.
    respuestas_dns = [[(2, 1, 6, '', ('192.168.1.10', 0))],
                      [(2, 1, 6, '', ('8.8.8.8', 0))]]
    llamadas = []

    def resolver(host, puerto):
        llamadas.append(host)
        return respuestas_dns.pop(0)

    fabrica = _FabricaFalsa(respuestas=[(200, [
        {'entity_id': 'light.cocina', 'state': 'off',
         'attributes': {'friendly_name': 'Luz cocina'}}])])
    casa = CasaInteligente(
        url='http://homeassistant.local:8123', token=TOKEN,
        resolver=resolver, conexion_factory=fabrica)
    resultado = casa.descubrir()
    assert resultado['ok'] is True
    assert llamadas == ['homeassistant.local']  # una sola resolución
    assert len(fabrica.conexiones) == 1
    conexion = fabrica.conexiones[0]
    assert conexion.ip == '192.168.1.10'        # destino = IP validada
    assert conexion.puerto == 8123
    assert conexion.nombre_host == 'homeassistant.local'
    peticion = conexion.peticiones[0]
    assert peticion['ruta'] == '/api/states'
    assert peticion['headers']['Host'] == 'homeassistant.local:8123'
    assert peticion['headers']['Authorization'] == f'Bearer {TOKEN}'


@pytest.mark.parametrize('resolver', [
    _resolver_a('8.8.8.8'),                    # resuelve fuera
    _resolver_a('192.168.1.10', '8.8.8.8'),    # mixto: una fuera
    _resolver_a(),                             # sin IPs
])
def test_casa_destino_no_garantizado_aborta_sin_token(resolver):
    from services.casa_inteligente import CasaInteligente
    fabrica = _FabricaFalsa()
    casa = CasaInteligente(
        url='http://homeassistant.local:8123', token=TOKEN,
        resolver=resolver, conexion_factory=fabrica)
    resultado = casa.descubrir()
    assert resultado['ok'] is False
    assert 'no mando el token' in resultado['motivo']
    assert TOKEN not in resultado['motivo']
    assert fabrica.conexiones == []  # ni conectar ni mandar token


def test_casa_resolver_que_falla_aborta_sin_token():
    from services.casa_inteligente import CasaInteligente

    def resolver_roto(host, puerto):
        raise OSError('mDNS caído')

    fabrica = _FabricaFalsa()
    casa = CasaInteligente(
        url='http://homeassistant.local:8123', token=TOKEN,
        resolver=resolver_roto, conexion_factory=fabrica)
    assert casa.descubrir()['ok'] is False
    assert fabrica.conexiones == []


def test_casa_ip_literal_no_resuelve_nada():
    from services.casa_inteligente import CasaInteligente

    def resolver_prohibido(host, puerto):
        raise AssertionError('una IP literal no se resuelve')

    fabrica = _FabricaFalsa(respuestas=[(200, [])])
    casa = CasaInteligente(
        url='http://192.168.1.10:8123', token=TOKEN,
        resolver=resolver_prohibido, conexion_factory=fabrica)
    assert casa.descubrir()['ok'] is True
    assert fabrica.conexiones[0].ip == '192.168.1.10'
    assert fabrica.conexiones[0].peticiones[0]['headers']['Host'] \
        == '192.168.1.10:8123'


def test_casa_redireccion_no_se_sigue_con_el_token():
    from services.casa_inteligente import CasaInteligente
    fabrica = _FabricaFalsa(respuestas=[(302, b'')])
    casa = CasaInteligente(
        url='http://homeassistant.local:8123', token=TOKEN,
        resolver=_resolver_a('192.168.1.10'),
        conexion_factory=fabrica)
    resultado = casa.controlar('light.cocina', 'encender')
    assert resultado['ok'] is False
    assert 'redirección' in resultado['motivo']
    assert 'no la seguí' in resultado['motivo']
    # Una sola conexión (a la IP validada) y una sola petición: el
    # token no salió hacia ningún segundo destino.
    assert len(fabrica.conexiones) == 1
    assert fabrica.conexiones[0].ip == '192.168.1.10'
    assert len(fabrica.conexiones[0].peticiones) == 1


def test_casa_sin_opener_inyectable_ni_ruta_alternativa():
    # [1.7.35 P2-03] El opener tipo urllib desapareció: pasarlo es
    # imposible y el único transporte es el fijado a la IP validada.
    import inspect

    from services.casa_inteligente import CasaInteligente
    assert 'opener' not in inspect.signature(
        CasaInteligente.__init__).parameters
    with pytest.raises(TypeError):
        CasaInteligente(url='http://homeassistant.local:8123',
                        token=TOKEN, opener=lambda *a, **k: None)


def test_casa_fallo_al_conectar_prueba_otra_ip_validada():
    from services.casa_inteligente import CasaInteligente
    fabrica = _FabricaFalsa(respuestas=[(200, [])],
                            ips_que_fallan={'192.168.1.10'})
    casa = CasaInteligente(
        url='http://homeassistant.local:8123', token=TOKEN,
        resolver=_resolver_a('192.168.1.10', '192.168.1.11'),
        conexion_factory=fabrica)
    assert casa.descubrir()['ok'] is True
    assert [c.ip for c in fabrica.conexiones] == \
        ['192.168.1.10', '192.168.1.11']
    # El token solo salió en la conexión que sí se estableció.
    assert fabrica.conexiones[0].peticiones == []
    assert len(fabrica.conexiones[1].peticiones) == 1


def test_casa_sin_conexion_posible_no_manda_token():
    from services.casa_inteligente import CasaInteligente
    fabrica = _FabricaFalsa(ips_que_fallan={'192.168.1.10'})
    casa = CasaInteligente(
        url='http://homeassistant.local:8123', token=TOKEN,
        resolver=_resolver_a('192.168.1.10'),
        conexion_factory=fabrica)
    resultado = casa.descubrir()
    assert resultado['ok'] is False
    assert fabrica.conexiones[0].peticiones == []


def test_casa_https_verifica_certificado_contra_el_nombre(monkeypatch):
    # Pinning a la IP sin bajar la verificación TLS: el socket va a
    # la IP validada y el certificado se verifica contra el nombre
    # .local (SNI incluido), con el contexto por defecto de ssl.
    import ipaddress

    import services.casa_inteligente as casa_mod

    conexion = casa_mod._ConexionHTTPSFijada(
        ipaddress.ip_address('192.168.1.10'), 8123,
        'homeassistant.local', timeout=5)
    assert conexion._context.check_hostname is True
    assert conexion._context.verify_mode == ssl.CERT_REQUIRED

    destinos = []
    socket_crudo = object()

    def socket_falso(ip, puerto, scope_id, timeout):
        destinos.append((str(ip), puerto))
        return socket_crudo

    monkeypatch.setattr(casa_mod, '_socket_a_ip', socket_falso)
    envuelto = {}

    class ContextoFalso:
        def wrap_socket(self, sock, server_hostname=None):
            envuelto['sock'] = sock
            envuelto['server_hostname'] = server_hostname
            return 'socket-tls'

    conexion._context = ContextoFalso()
    conexion.connect()
    assert destinos == [('192.168.1.10', 8123)]
    assert envuelto == {'sock': socket_crudo,
                        'server_hostname': 'homeassistant.local'}
    assert conexion.sock == 'socket-tls'


def test_casa_https_pasa_esquema_y_nombre_a_la_fabrica():
    from services.casa_inteligente import CasaInteligente
    fabrica = _FabricaFalsa(respuestas=[(200, [])])
    casa = CasaInteligente(
        url='https://homeassistant.local:8123', token=TOKEN,
        resolver=_resolver_a('192.168.1.10'),
        conexion_factory=fabrica)
    assert casa.descubrir()['ok'] is True
    conexion = fabrica.conexiones[0]
    assert conexion.esquema == 'https'
    assert conexion.ip == '192.168.1.10'
    assert conexion.nombre_host == 'homeassistant.local'


# ---------------------------------------------------------- P2-01 aviso LAN
def test_aviso_lan_ip_privada_no_identifica_red_domestica():
    ajustes = (ROOT / 'ui/react/src/pages/Settings.jsx').read_text()
    assert 'IP privada NO identifica tu red doméstica' in ajustes
    assert 'Wi-Fi públicas o compartidas' in ajustes
    assert 'solo en tu Wi-Fi de casa' in ajustes
