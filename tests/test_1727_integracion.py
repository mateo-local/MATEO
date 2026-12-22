"""Integración 1.7.27: memoria, clima, agente, LAN, wake, Kokoro.

Controles negativos: clima apagado no inventa, agente sin «sí» no
mueve nada, LAN apagado por defecto, wake sin modelo no finge,
Kokoro sin paquete cae sin romper, memoria borrada no reaparece.
"""
import json

from core.config import DEFAULT, _sanitize
from services.agente_tareas import (deshacer_plan, ejecutar_plan,
                                    plan_organizar_por_tipo)
from services.jarvis_clima import mensaje_clima, obtener_clima
from services.jarvis_rutinas import interpretar_orden
from services.kokoro_tts import estado_kokoro
from services.lan_companion import CompanionLAN
from services.memoria_larga import MemoriaLarga, detectar_orden_memoria
from services.wake_entrenamiento import estado_entrenamiento, entrenar


def test_config_1727_defaults_seguros():
    assert DEFAULT['clima_enabled'] is False
    assert DEFAULT['clima_ciudad'] == 'Aguascalientes'
    assert DEFAULT['lan_enabled'] is False
    assert DEFAULT['memoria_enabled'] is True
    limpio = _sanitize({'tts_engine': 'kokoro', 'clima_ciudad': '  ',
                        'lan_port': 80})
    assert limpio['tts_engine'] == 'kokoro'
    assert limpio['clima_ciudad'] == 'Aguascalientes'
    assert limpio['lan_port'] == 1024


def test_memoria_ordenes_y_borrado_no_reaparece(tmp_path):
    memoria = MemoriaLarga(tmp_path / 'm.db')
    orden = detectar_orden_memoria(
        'recuerda que mi cumpleaños es el 22 de noviembre')
    assert orden['accion'] == 'guardar'
    memoria.add(orden['dato'])
    assert memoria.buscar('cuándo es mi cumpleaños')
    assert '22 de noviembre' in memoria.contexto_para('cumpleaños')
    assert detectar_orden_memoria('qué recuerdas de mí')['accion'] == 'consultar'
    assert detectar_orden_memoria('olvida eso')['accion'] == 'olvidar'
    ultimo = memoria.ultimo()
    assert memoria.borrar(ultimo['id'])
    assert memoria.buscar('cumpleaños') == []
    assert memoria.contexto_para('cumpleaños') == ''


def test_clima_apagado_no_inventa_y_briefing_sin_clima():
    assert obtener_clima('Aguascalientes', False) is None
    assert 'apagado' in mensaje_clima(None, habilitado=False)
    resultado = interpretar_orden('buenos días', clima=None)
    assert '°C' not in resultado['respuesta']
    resultado = interpretar_orden('qué clima hace', clima=None)
    assert 'no' in resultado['respuesta'].lower()
    con_clima = interpretar_orden(
        'buenos días', clima='En Aguascalientes hay 24 °C, despejado.')
    assert '24 °C' in con_clima['respuesta']


def test_agente_sin_confirmacion_no_mueve_y_deshacer(tmp_path):
    (tmp_path / 'foto.png').write_bytes(b'x')
    (tmp_path / 'tarea.pdf').write_bytes(b'y')
    plan = plan_organizar_por_tipo(tmp_path)
    resultado = ejecutar_plan(plan, confirmado=False)
    assert (tmp_path / 'foto.png').exists()
    registro = tmp_path / 'registro.json'
    resultado = ejecutar_plan(plan, confirmado=True,
                              registro_deshacer=registro)
    assert (tmp_path / 'Imágenes' / 'foto.png').exists()
    assert (tmp_path / 'Documentos' / 'tarea.pdf').exists()
    deshacer_plan(registro)
    assert (tmp_path / 'foto.png').exists()
    assert (tmp_path / 'tarea.pdf').exists()


def test_lan_apagado_por_defecto_y_sin_token_no_entra(tmp_path):
    lan = CompanionLAN(activo=False, callback_chat=lambda m: 'hola',
                       ruta_estado=tmp_path / 'lan.json')
    assert lan.iniciar(0) is None
    assert lan.generar_codigo_emparejamiento() is None
    assert lan.validar_token('loquesea') is False
    lan2 = CompanionLAN(activo=True, callback_chat=lambda m: 'hola ' + m,
                        ruta_estado=tmp_path / 'lan2.json')
    codigo = lan2.generar_codigo_emparejamiento()
    assert codigo and len(codigo) == 6
    assert lan2.emparejar('000000' if codigo != '000000' else '111111') is None
    token = lan2.emparejar(codigo, 'iPhone de Mateo')
    assert token and lan2.validar_token(token)
    assert lan2.revocar(token)
    assert lan2.validar_token(token) is False
    guardado = json.loads((tmp_path / 'lan2.json').read_text())
    assert token not in json.dumps(guardado)


def test_wake_sin_dependencias_no_finge(tmp_path):
    estado = estado_entrenamiento(tmp_path)
    assert estado['modelo_existe'] is False
    resultado = entrenar(tmp_path)
    assert resultado['ok'] is False
    assert not (tmp_path / 'jarvis-mateo.onnx').exists()


def test_kokoro_estado_honesto(tmp_path):
    estado = estado_kokoro(tmp_path)
    assert estado['voices'] == ['ef_dora', 'em_alex', 'em_santa']
    assert estado['model_downloaded'] is False
    assert estado['ready'] is False
    assert 'peninsular' in estado['note']
