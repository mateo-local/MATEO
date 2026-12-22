"""1.7.35 solo seguridad: cierre de los dos hallazgos restantes de
la re-auditoría de ChatGPT a 1.7.33.

P1-01-B: registrar una confirmación pasando un conjunto de canales
sin procedencia ya es imposible en toda la API; solo vale el canal
de origen real (`canal=`) y quién puede confirmar se deriva de él.
P2-03: Home Assistant ya no acepta un `opener` tipo urllib; el
único transporte es el interno fijado a la IP validada, que nunca
sigue redirecciones con el token.

Comportamiento real, no presencia de strings.
"""
import inspect
import io
import json
from pathlib import Path

import pytest

from core import control_pc
from core.control_pc import (canales_para_origen, con_canal,
                             consumir_autorizacion,
                             hay_solicitud_pendiente,
                             procesar_respuesta_usuario,
                             registrar_solicitud_confirmacion)

ROOT = Path(__file__).resolve().parent.parent
TOK = 'tok-1734-no-debe-salir'


@pytest.fixture(autouse=True)
def _limpio():
    control_pc._limpiar_autorizaciones()
    yield
    control_pc._limpiar_autorizaciones()


# ------------------------------------------------------- P1-01-B canales
def test_registrar_con_conjunto_de_canales_es_imposible():
    # La API pública no acepta canales=: TypeError y nada registrado.
    with pytest.raises(TypeError):
        registrar_solicitud_confirmacion(
            ('agente', 'x'), 'plan', canales={'voz', 'gesto'})
    # Ni la interna.
    with pytest.raises(TypeError):
        control_pc._registrar_solicitud(
            ('agente', 'y'), 'plan', canales={'voz'})
    assert hay_solicitud_pendiente() is False
    assert procesar_respuesta_usuario('sí', canal='voz') is None
    # Y la firma no lo ofrece en ningún sitio de registro.
    for funcion in (registrar_solicitud_confirmacion,
                    control_pc._registrar_solicitud):
        assert 'canales' not in inspect.signature(funcion).parameters
        assert 'canal' in inspect.signature(funcion).parameters


def test_ninguna_llamada_interna_pasa_conjunto_de_canales():
    for ruta in ('core/control_pc.py', 'core/tools.py',
                 'ui/webstudio.py', 'services/jarvis_rutinas.py'):
        texto = (ROOT / ruta).read_text()
        assert 'canales=self' not in texto, ruta
        assert 'canales=canales' not in texto, ruta
        assert 'canales={' not in texto, ruta


def test_origen_voz_admite_gesto_y_solo_eso():
    registrar_solicitud_confirmacion(('sistema', 'apagar'), '¿apago?',
                                     canal='voz')
    assert procesar_respuesta_usuario('sí', canal='telefono') is None
    assert procesar_respuesta_usuario('sí', canal='chat') is None
    assert procesar_respuesta_usuario('sí', canal='gesto') == '¿apago?'
    assert consumir_autorizacion(('sistema', 'apagar')) is True


def test_origen_telefono_solo_confirma_telefono():
    registrar_solicitud_confirmacion(('casa', 'escena'), '¿escena?',
                                     canal='telefono')
    assert procesar_respuesta_usuario('sí', canal='voz') is None
    assert procesar_respuesta_usuario('sí', canal='gesto') is None
    assert procesar_respuesta_usuario('sí', canal='telefono') == '¿escena?'


def test_sin_canal_verificable_no_se_registra():
    for canal in (None, '', 'modelo', 'documento', 'inventado'):
        respuesta = registrar_solicitud_confirmacion(
            ('agente', str(canal)), 'plan', canal=canal)
        assert 'sin saber de qué canal' in respuesta
    assert hay_solicitud_pendiente() is False


def test_contexto_con_canal_registra_con_ese_origen():
    with con_canal('chat'):
        registrar_solicitud_confirmacion(('agente', 'c'), 'plan')
    assert procesar_respuesta_usuario('sí', canal='voz') is None
    assert procesar_respuesta_usuario('sí', canal='chat') == 'plan'
    # Fuera del contexto no queda canal heredado.
    registrar_solicitud_confirmacion(('agente', 'd'), 'plan')
    assert hay_solicitud_pendiente() is False


def test_canales_para_origen_es_la_unica_derivacion():
    assert canales_para_origen('voz') == frozenset({'voz', 'gesto'})
    assert canales_para_origen('telefono') == frozenset({'telefono'})
    assert canales_para_origen('chat') == frozenset({'chat'})
    assert canales_para_origen('gesto') == frozenset({'gesto'})
    assert canales_para_origen(None) == frozenset()
    assert canales_para_origen('modelo') == frozenset()


# ------------------------------------------------------------ P2-03 casa
class _ConexionFalsa:
    def __init__(self, fabrica, ip, puerto, nombre_host):
        self.fabrica = fabrica
        self.ip = str(ip)
        self.puerto = puerto
        self.nombre_host = nombre_host
        self.peticiones = []

    def connect(self):
        pass

    def request(self, metodo, ruta, body=None, headers=None):
        self.peticiones.append(
            {'metodo': metodo, 'ruta': ruta, 'headers': headers or {}})

    def getresponse(self):
        estado, cuerpo = self.fabrica.respuestas.pop(0)
        respuesta = io.BytesIO(
            cuerpo if isinstance(cuerpo, bytes)
            else json.dumps(cuerpo).encode('utf-8'))
        respuesta.status = estado
        return respuesta

    def close(self):
        pass


class _FabricaFalsa:
    def __init__(self, respuestas=()):
        self.respuestas = list(respuestas)
        self.conexiones = []

    def __call__(self, esquema, ip, puerto, nombre_host, scope_id,
                 timeout):
        conexion = _ConexionFalsa(self, ip, puerto, nombre_host)
        self.conexiones.append(conexion)
        return conexion


def _resolver_a(*ips):
    def resolver(host, puerto):
        return [(2, 1, 6, '', (ip, 0)) for ip in ips]
    return resolver


def test_casa_no_acepta_opener_arbitrario():
    from services import casa_inteligente
    from services.casa_inteligente import CasaInteligente
    assert 'opener' not in inspect.signature(
        CasaInteligente.__init__).parameters
    with pytest.raises(TypeError):
        CasaInteligente(url='http://192.168.1.10:8123', token=TOK,
                        opener=lambda *a, **k: None)
    # La ruta alternativa y el handler sin instalar ya no existen.
    assert not hasattr(casa_inteligente, '_SinRedirecciones')
    assert not hasattr(CasaInteligente, '_pedir_con_opener')


def test_casa_302_no_se_sigue_y_token_no_sale_a_otro_destino():
    from services.casa_inteligente import CasaInteligente
    fabrica = _FabricaFalsa(respuestas=[(302, b'')])
    casa = CasaInteligente(
        url='http://homeassistant.local:8123', token=TOK,
        resolver=_resolver_a('192.168.1.10'),
        conexion_factory=fabrica)
    resultado = casa.controlar('light.cocina', 'encender')
    assert resultado['ok'] is False
    assert 'redirección' in resultado['motivo']
    assert TOK not in resultado['motivo']
    # Una sola conexión, a la IP validada, una sola petición.
    assert len(fabrica.conexiones) == 1
    assert fabrica.conexiones[0].ip == '192.168.1.10'
    assert len(fabrica.conexiones[0].peticiones) == 1


def test_casa_destino_fuera_no_conecta_ni_manda_token():
    from services.casa_inteligente import CasaInteligente
    fabrica = _FabricaFalsa()
    casa = CasaInteligente(
        url='http://homeassistant.local:8123', token=TOK,
        resolver=_resolver_a('8.8.8.8'), conexion_factory=fabrica)
    resultado = casa.descubrir()
    assert resultado['ok'] is False
    assert 'no mando el token' in resultado['motivo']
    assert fabrica.conexiones == []


def test_casa_token_solo_va_a_la_ip_validada_con_host_original():
    from services.casa_inteligente import CasaInteligente
    fabrica = _FabricaFalsa(respuestas=[(200, [])])
    casa = CasaInteligente(
        url='http://homeassistant.local:8123', token=TOK,
        resolver=_resolver_a('192.168.1.10'),
        conexion_factory=fabrica)
    assert casa.descubrir()['ok'] is True
    conexion = fabrica.conexiones[0]
    assert conexion.ip == '192.168.1.10'
    peticion = conexion.peticiones[0]
    assert peticion['headers']['Host'] == 'homeassistant.local:8123'
    assert peticion['headers']['Authorization'] == f'Bearer {TOK}'


# -------------------------------------------------------------- versión
def test_version_1734_en_todos_los_sitios():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 45)
    actual = (ROOT / 'VERSION').read_text().strip(); assert f"'{actual}'" in (ROOT / 'core/version.py').read_text()
    assert f'"{actual}"' in (ROOT / 'installer/MATEO.iss').read_text()
    demo = (ROOT / 'ui/react/src/lib/demoState.js').read_text()
    assert f'{actual} · demo' in demo
    assert '1.7.45' in (ROOT / 'CHANGELOG.md').read_text()
