"""[1.7.42] Mapa HUD offline, ojo que todo lo ve, MCP y satélites."""
from pathlib import Path

from services.jarvis_ojo_mapa import (
    OjoQueTodoLoVe, SatelitesLAN, ServidorMCP, buscar_lugar,
    detectar_orden_ojo_mapa, distancia_km, es_ip_privada_o_loopback,
    estado_mapa, proyectar, CENTRO_AGS)

ROOT = Path(__file__).resolve().parents[1]


def test_mapa_offline_sin_red_por_defecto():
    mapa = estado_mapa()
    assert mapa['modo'] == 'offline'
    assert mapa['tiles_url'] is None
    assert mapa['centro']['nombre'] == 'Aguascalientes'
    assert len(mapa['lugares']) >= 6
    for lugar in mapa['lugares']:
        assert 0 <= lugar['x'] <= 1000
        assert 0 <= lugar['y'] <= 1000
        assert lugar['distancia_km'] >= 0


def test_tiles_solo_con_permiso():
    assert estado_mapa(tiles_permitidos=True)['tiles_url']


def test_proyeccion_y_distancia():
    centro = proyectar(CENTRO_AGS['lat'], CENTRO_AGS['lon'])
    assert centro == {'x': 500.0, 'y': 500.0}
    assert distancia_km(CENTRO_AGS, CENTRO_AGS) == 0.0
    assert buscar_lugar('calvillo')['nombre'] == 'Calvillo'
    assert buscar_lugar('marte') is None


def test_ojo_exige_confirmacion_y_nunca_graba():
    ojo = OjoQueTodoLoVe(detector=lambda frame: 2)
    assert ojo.encender()['confirmacion_requerida']
    assert not ojo.activo
    assert ojo.encender(confirmado=True)['ok']
    estado = ojo.estado()
    # 1.7.46: sin cámara real no hay indicador «cámara activa»
    assert not estado['indicador_visible'] and not estado['grabando']
    assert estado['camara_real'] is False
    resultado = ojo.analizar(fotograma=b'frame')
    assert resultado['personas'] == 2 and resultado['alerta']
    ojo.apagar()
    assert ojo.analizar()['personas'] is None


def test_ojo_sin_detector_no_inventa():
    ojo = OjoQueTodoLoVe()
    ojo.encender(confirmado=True)
    assert ojo.analizar()['personas'] is None


def test_ojo_alertas_con_enfriamiento():
    ahora = [1000.0]
    ojo = OjoQueTodoLoVe(detector=lambda f: 1,
                         reloj=lambda: ahora[0], enfriamiento=120)
    ojo.encender(confirmado=True)
    assert ojo.analizar()['alerta']
    ahora[0] += 10
    assert ojo.analizar()['alerta'] is None
    ahora[0] += 200
    assert ojo.analizar()['alerta']


def test_mcp_solo_lectura_token_y_local():
    mcp = ServidorMCP(activo=True, token='secreto')
    lista = mcp.manejar({'id': 1, 'method': 'tools/list'},
                        token='secreto')
    nombres = [t['name'] for t in lista['result']['tools']]
    assert 'mateo_mapa_aguascalientes' in nombres
    assert not any('clic' in n or 'obs' in n for n in nombres)
    assert 'error' in mcp.manejar(
        {'id': 2, 'method': 'tools/list'}, token='malo')
    assert 'error' in mcp.manejar(
        {'id': 3, 'method': 'tools/list'}, ip='8.8.8.8',
        token='secreto')
    apagado = ServidorMCP(activo=False, token='secreto')
    assert 'error' in apagado.manejar(
        {'id': 4, 'method': 'tools/list'}, token='secreto')


def test_satelites_emparejamiento_un_solo_uso():
    sat = SatelitesLAN(activo=True)
    codigo = sat.generar_codigo()
    assert len(codigo) == 6
    ok = sat.emparejar('cuarto', '192.168.1.50', codigo)
    assert ok['ok']
    assert not sat.emparejar('otro', '192.168.1.51', codigo)['ok']
    assert sat.recibir_texto(ok['token'], '192.168.1.50',
                             'hola jarvis')['ok']
    assert not sat.recibir_texto(ok['token'], '192.168.1.99',
                                 'hola')['ok']
    assert not SatelitesLAN(activo=False).generar_codigo()


def test_ips():
    assert es_ip_privada_o_loopback('127.0.0.1')
    assert es_ip_privada_o_loopback('192.168.1.10')
    assert not es_ip_privada_o_loopback('8.8.8.8')
    assert not es_ip_privada_o_loopback('basura')


def test_ordenes_conservadoras():
    assert detectar_orden_ojo_mapa(
        'MATEO, muéstrame el mapa')['tipo'] == 'mapa'
    assert detectar_orden_ojo_mapa(
        'enciende el ojo')['tipo'] == 'ojo_encender'
    assert detectar_orden_ojo_mapa('apaga el ojo')['tipo'] \
        == 'ojo_apagar'
    assert detectar_orden_ojo_mapa('qué ves en el futuro') is None
    assert detectar_orden_ojo_mapa('hola') is None


def test_version_y_opt_in_por_defecto():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 48)
    config = (ROOT / 'core/config.py').read_text()
    for clave in ('jarvis_mapa', 'jarvis_mapa_tiles',
                  'jarvis_ojo_camara', 'jarvis_mcp',
                  'jarvis_satelites'):
        assert f"'{clave}':False" in config
    voz = (ROOT / 'ui/react/src/pages/VoiceChat.jsx').read_text()
    assert 'PanelMapaOjo' in voz and 'OJO ENCENDIDO' in voz


def test_ojo_del_mundo_opt_in_e_internet():
    from services.jarvis_ojo_mapa import OjoDelMundo
    datos = {'features': [{'geometry': {'coordinates': [-102.3, 21.9]},
                           'properties': {'mag': 4.1,
                                          'place': 'AGS'}}]}
    ojo = OjoDelMundo(activo=True, internet_permitido=False,
                      descargar=lambda url: datos)
    assert not ojo.capa('terremotos')['ok']
    ojo2 = OjoDelMundo(activo=True, internet_permitido=True,
                       descargar=lambda url: datos)
    capa = ojo2.capa('terremotos')
    assert capa['ok'] and capa['puntos'][0]['magnitud'] == 4.1
    assert 'USGS' in capa['atribucion']
    assert not OjoDelMundo().capa('vuelos')['ok']
    estado = ojo2.estado()
    assert set(estado['capas']) == {'terremotos', 'vuelos',
                                    'satelites', 'radio'}


def test_parseos_mundo():
    from services.jarvis_ojo_mapa import (parsear_radio,
                                          parsear_satelites_tle,
                                          parsear_vuelos)
    vuelos = parsear_vuelos({'states': [
        ['abc', 'AMX123 ', 'MX', 0, 0, -102.3, 21.9, 10000]]})
    assert vuelos[0]['indicativo'] == 'AMX123'
    radio = parsear_radio([{'name': 'Radio AGS', 'geo_lat': 21.9,
                            'geo_long': -102.3, 'country': 'MX'},
                           {'name': 'sin geo'}])
    assert len(radio) == 1
    sats = parsear_satelites_tle('ISS\n1 25544\n2 25544\n')
    assert sats == [{'nombre': 'ISS'}]
