"""1.7.47: personas HOG+Haar, globo épico, cliente satélite LAN."""
import json
import urllib.request
from pathlib import Path

from services.jarvis_ojo_mapa import (
    PAGINA_SATELITE, OjoQueTodoLoVe, SatelitesLAN,
    ServidorLocalJarvis, _contar_sin_solapar)

ROOT = Path(__file__).resolve().parents[1]


def test_nms_cuenta_sin_duplicar():
    cajas = [(0, 0, 100, 200), (5, 5, 100, 200), (400, 0, 100, 200)]
    assert _contar_sin_solapar(cajas) == 2
    assert _contar_sin_solapar([]) == 0
    assert _contar_sin_solapar([(0, 0, 0, 10)]) == 0


def test_detector_personas_hog_mas_haar():
    fuente = (ROOT / 'services/jarvis_ojo_mapa.py').read_text(
        encoding='utf-8')
    assert 'HOGDescriptor_getDefaultPeopleDetector' in fuente
    assert '_detector_personas' in fuente
    ojo = OjoQueTodoLoVe(detector=lambda f: 1)
    assert ojo.estado()['detector'] == 'inyectado'
    assert ojo.estado()['grabando'] is False


def test_pagina_satelite_voz_y_texto_sin_audio_guardado():
    assert 'SpeechRecognition' in PAGINA_SATELITE
    assert 'es-MX' in PAGINA_SATELITE
    assert '/satelite/emparejar' in PAGINA_SATELITE
    assert '/satelite/texto' in PAGINA_SATELITE
    assert 'sessionStorage' in PAGINA_SATELITE
    assert 'localStorage' not in PAGINA_SATELITE


def test_satelite_antifuerza_bruta():
    sat = SatelitesLAN(activo=True)
    sat.generar_codigo()
    for _ in range(8):
        sat.emparejar('sala', '192.168.1.50', '000000')
    r = sat.emparejar('sala', '192.168.1.50', '000000')
    assert not r['ok'] and 'Demasiados intentos' in r['respuesta']


def test_servidor_sirve_cliente_satelite_solo_local():
    sat = SatelitesLAN(activo=True)
    codigo = sat.generar_codigo()
    recibidos = []
    servidor = ServidorLocalJarvis(satelites=sat,
                                  al_recibir=recibidos.append)
    servidor.arrancar()
    try:
        base = f'http://127.0.0.1:{servidor.puerto}'
        with urllib.request.urlopen(base + '/satelite',
                                    timeout=5) as r:
            html = r.read().decode()
            assert r.headers['Cache-Control'] == 'no-store'
        assert 'SATÉLITE' in html
        peticion = urllib.request.Request(
            base + '/satelite/emparejar',
            data=json.dumps({'nombre': 'sala',
                             'codigo': codigo}).encode(),
            headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(peticion, timeout=5) as r:
            datos = json.loads(r.read())
        assert datos['ok'] and datos['token']
        peticion = urllib.request.Request(
            base + '/satelite/texto',
            data=json.dumps({'token': datos['token'],
                             'texto': 'MATEO, ¿qué hora es?'}
                            ).encode(),
            headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(peticion, timeout=5) as r:
            assert json.loads(r.read())['ok']
        assert recibidos == ['MATEO, ¿qué hora es?']
    finally:
        servidor.detener()


def test_globo_epico_en_hud():
    jsx = (ROOT / 'ui/react/src/pages/VoiceChat.jsx').read_text(
        encoding='utf-8')
    assert 'jarvis-globo-svg' in jsx
    assert 'globoLuz' in jsx
    assert 'OJO DEL MUNDO' in jsx
    assert 'satelite_url' in jsx


def test_version_1747():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 48)
