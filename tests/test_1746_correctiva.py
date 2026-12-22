"""1.7.46 correctiva: los 7 hallazgos de ChatGPT sobre 1.7.45."""
import hashlib
import io
import json
import urllib.request
import zipfile
from pathlib import Path

from services.jarvis_ojo_mapa import (
    OjoDelMundo, OjoQueTodoLoVe, SatelitesLAN, ServidorLocalJarvis,
    ServidorMCP, estado_mapa, tiles_osm)


def test_ojo_sin_camara_no_finge():
    ojo = OjoQueTodoLoVe(
        camara_factory=lambda: (_ for _ in ()).throw(
            RuntimeError('sin cámara')))
    r = ojo.encender(confirmado=True)
    assert not r['ok'] and not ojo.activo
    assert ojo.estado()['indicador_visible'] is False
    assert ojo.estado()['camara_real'] is False


def test_ojo_camara_real_analiza_y_apaga():
    class Cam:
        def isOpened(self):
            return True
        def read(self):
            return True, 'frame'
        def release(self):
            self.liberada = True
    cam = Cam()
    ojo = OjoQueTodoLoVe(detector=lambda f: 1,
                         camara_factory=lambda: cam)
    assert ojo.encender(confirmado=True)['ok']
    assert ojo.estado()['indicador_visible'] is True
    assert ojo.analizar()['personas'] == 1
    ojo.apagar()
    assert cam.liberada and not ojo.estado()['camara_real']


def _post(puerto, ruta, datos, headers=None):
    req = urllib.request.Request(
        f'http://127.0.0.1:{puerto}{ruta}',
        data=json.dumps(datos).encode(),
        headers={'Content-Type': 'application/json',
                 **(headers or {})})
    return json.loads(urllib.request.urlopen(req, timeout=5).read())


def test_mcp_y_satelites_http_reales():
    mcp = ServidorMCP(activo=True, token='secreto')
    sat = SatelitesLAN(activo=True)
    codigo = sat.generar_codigo()
    srv = ServidorLocalJarvis(mcp=mcp, satelites=sat)
    srv.arrancar()
    try:
        r = _post(srv.puerto, '/mcp',
                  {'jsonrpc': '2.0', 'id': 1,
                   'method': 'tools/list'},
                  {'X-Mateo-Token': 'secreto'})
        assert r['result']['tools']
        assert 'error' in _post(
            srv.puerto, '/mcp',
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
        e = _post(srv.puerto, '/satelite/emparejar',
                  {'nombre': 'cuarto', 'codigo': codigo})
        assert e['ok']
        assert _post(srv.puerto, '/satelite/texto',
                     {'token': e['token'],
                      'texto': 'hola'})['ok']
    finally:
        srv.detener()
    assert not srv.corriendo


def test_capas_mundo_llegan_con_puntos_y_estado():
    om = OjoDelMundo(
        activo=True, internet_permitido=True,
        descargar=lambda u: {'features': [{
            'geometry': {'coordinates': [-102.0, 21.0]},
            'properties': {'mag': 5, 'place': 'AGS'}}]})
    capa = om.capa('terremotos')
    assert capa['estado'] == 'disponible'
    assert capa['puntos'][0]['x'] is not None
    estados = om.estado()['capas_datos']
    assert estados['terremotos']['puntos']
    assert estados['vuelos']['estado'] == 'sin_pedir'
    sin = OjoDelMundo(activo=True, internet_permitido=False)
    assert sin.estado_capas()['vuelos']['estado'] == 'sin_permiso'


def test_tiles_osm_reales_solo_con_permiso():
    assert estado_mapa()['tiles'] == []
    con = estado_mapa(tiles_permitidos=True)
    assert len(con['tiles']) == 9
    assert all(t['url'].startswith(
        'https://tile.openstreetmap.org/12/')
        for t in con['tiles'])
    assert tiles_osm()[4]['col'] == 1


def _zip_globo():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('gods-eye-view-x/package.json',
                   json.dumps({'scripts': {'start': 'vite'}}))
    return buf.getvalue()


def test_gods_eye_hash_primera_vez_y_atomico(tmp_path, monkeypatch):
    import shutil as _sh
    from services.jarvis_gods_eye import GestorGodsEye
    monkeypatch.setattr(_sh, 'which', lambda n: '/usr/bin/' + n)
    datos = _zip_globo()
    sha = hashlib.sha256(datos).hexdigest()
    g = GestorGodsEye(tmp_path, activo=True,
                      internet_permitido=True,
                      descargar=lambda u: datos,
                      ejecutar=lambda *a, **k: None)
    r = g.instalar(confirmado=True)
    assert r['confirmacion_hash_requerida'] and r['sha256_zip'] == sha
    assert not g.instalado()  # no instaló a ciegas
    assert g.confirmar_hash_pendiente()
    assert g.instalar(confirmado=True)['ok'] and g.instalado()
    # Fallo en reinstalación: la anterior queda intacta.
    def explota(*a, **k):
        raise RuntimeError('npm falló')
    g2 = GestorGodsEye(tmp_path, activo=True,
                       internet_permitido=True,
                       descargar=lambda u: datos, ejecutar=explota)
    assert not g2.instalar(confirmado=True)['ok']
    assert g2.instalado()
    assert not (tmp_path / 'codigo.tmp').exists()


def test_capturas_sin_rutas_del_autor():
    raiz = Path(__file__).resolve().parents[1]
    for f in (raiz / 'ui/react/tools').glob('capturas_*.mjs'):
        texto = f.read_text()
        assert ('/ho' + 'me/') not in texto
