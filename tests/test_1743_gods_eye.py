"""[1.7.43] God's Eye View oficial bajo demanda + vuelo por voz."""
import hashlib
import io
import json
import zipfile
from pathlib import Path

from services.jarvis_gods_eye import (
    COMMIT_FIJADO, GestorGodsEye, detectar_orden_globo,
    entorno_seguro, escanear_codigo, extraer_seguro,
    geocodificar, url_con_destino, validar_url_descarga,
    URL_DESCARGA)

ROOT = Path(__file__).resolve().parents[1]


def _zip_falso():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('gods-eye-view-x/package.json', json.dumps({
            'scripts': {'build': 'vite build',
                        'preview': 'vite preview',
                        'postinstall': 'node malo.js'},
            'dependencies': {'cesium': '1.0.0'}}))
        z.writestr('gods-eye-view-x/src/main.js',
                   "fetch('https://opensky-network.org/api')")
        z.writestr('gods-eye-view-x/malo.exe', b'MZ')
        z.writestr('gods-eye-view-x/../fuera.txt', 'escape')
    return buf.getvalue()


def test_ordenes_globo_y_destino():
    assert detectar_orden_globo(
        'MATEO, abre el ojo del mundo')['tipo'] == 'globo_abrir'
    orden = detectar_orden_globo('MATEO, llévame a Guadalajara')
    assert orden == {'tipo': 'globo_destino',
                     'destino': 'guadalajara'}
    orden = detectar_orden_globo(
        'ponme la Torre Eiffel en el globo')
    assert orden['destino'] == 'la torre eiffel'
    assert detectar_orden_globo('llévame a casa') is None
    assert detectar_orden_globo('hola') is None


def test_geocodificar_offline_e_internet():
    lugar = geocodificar('guadalajara')
    assert lugar['lat'] == 20.6597 and lugar['fuente'] == 'offline'
    assert geocodificar('calle inventada 123') is None
    datos = [{'lat': '21.88', 'lon': '-102.29',
              'display_name': 'Aguascalientes, México'}]
    lugar = geocodificar('ags centro', internet_permitido=True,
                         descargar_json=lambda url: datos)
    assert lugar['lat'] == 21.88
    assert 'Nominatim' in lugar['fuente']
    malo = [{'lat': '999', 'lon': '0'}]
    assert geocodificar('x', internet_permitido=True,
                        descargar_json=lambda url: malo) is None


def test_url_con_destino():
    url = url_con_destino('http://127.0.0.1:4173/',
                          {'nombre': 'Guadalajara',
                           'lat': 20.6597, 'lon': -103.3496})
    assert 'lat=20.6597' in url and 'Guadalajara' in url
    assert url.endswith('#20.6597,-103.3496,12')


def test_descarga_solo_oficial_fijada():
    assert validar_url_descarga(URL_DESCARGA)
    assert COMMIT_FIJADO in URL_DESCARGA
    assert not validar_url_descarga(
        'https://codeload.github.com/otro/gods-eye-view/zip/x')
    assert not validar_url_descarga(
        'http://codeload.github.com/bilawalsidhu/'
        f'gods-eye-view/zip/{COMMIT_FIJADO}')


def test_extraccion_segura_cuarentena_y_sin_escape(tmp_path):
    resultado = extraer_seguro(_zip_falso(), tmp_path / 'codigo')
    assert (tmp_path / 'codigo' / 'package.json').is_file()
    assert not (tmp_path / 'codigo' / 'malo.exe').exists()
    assert not (tmp_path / 'fuera.txt').exists()
    assert resultado['cuarentena']


def test_escaneo_reporta_scripts_y_hosts(tmp_path):
    extraer_seguro(_zip_falso(), tmp_path / 'codigo')
    escaneo = escanear_codigo(tmp_path / 'codigo')
    assert escaneo['scripts_instalacion'] == ['postinstall']
    assert 'opensky-network.org' in escaneo['hosts_salientes']
    assert escaneo['dependencias'] == 1


def test_entorno_sin_claves_y_localhost(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'secreto')
    entorno = entorno_seguro(4173)
    assert entorno['HOST'] == '127.0.0.1'
    assert entorno['PORT'] == '4173'
    assert 'OPENAI_API_KEY' not in entorno


def test_instalar_exige_opt_in_internet_y_confirmacion(tmp_path):
    gestor = GestorGodsEye(tmp_path)
    assert not gestor.instalar(confirmado=True)['ok']
    gestor = GestorGodsEye(tmp_path, activo=True)
    assert not gestor.instalar(confirmado=True)['ok']
    gestor = GestorGodsEye(tmp_path, activo=True,
                           internet_permitido=True)
    assert gestor.instalar()['confirmacion_requerida']


def test_instalar_hash_y_sin_scripts(tmp_path, monkeypatch):
    datos = _zip_falso()
    comandos = []
    monkeypatch.setattr('services.jarvis_gods_eye.shutil.which',
                        lambda nombre: f'/usr/bin/{nombre}')
    gestor = GestorGodsEye(
        tmp_path, activo=True, internet_permitido=True,
        descargar=lambda url: datos,
        ejecutar=lambda cmd, **kw: comandos.append(cmd))
    # 1.7.47: primera vez enseña hash y exige confirmarlo
    primero = gestor.instalar(confirmado=True)
    assert primero['confirmacion_hash_requerida']
    assert gestor.confirmar_hash_pendiente()
    resultado = gestor.instalar(confirmado=True)
    assert resultado['ok']
    assert resultado['sha256_zip'] == hashlib.sha256(
        datos).hexdigest()
    assert gestor.instalado()
    # npm ci siempre con --ignore-scripts.
    assert '--ignore-scripts' in comandos[0]
    manifiesto = json.loads(
        (tmp_path / 'manifiesto.json').read_text())
    assert manifiesto['commit'] == COMMIT_FIJADO
    assert manifiesto['licencia'] == 'MIT'
    # Re-descarga con hash distinto: rechazada.
    gestor2 = GestorGodsEye(
        tmp_path, activo=True, internet_permitido=True,
        descargar=lambda url: datos + b'x',
        ejecutar=lambda cmd, **kw: None)
    assert not gestor2.instalar(confirmado=True)['ok']


def test_estado_atribucion_y_opt_in(tmp_path):
    estado = GestorGodsEye(tmp_path).estado()
    assert not estado['activo'] and not estado['instalado']
    assert 'Bilawal Sidhu' in estado['atribucion']
    assert estado['url'] is None


def test_version_y_cableado():
    assert tuple(map(int, (ROOT / 'VERSION').read_text().strip().split('.'))) >= (1, 7, 48)
    config = (ROOT / 'core/config.py').read_text()
    assert "'jarvis_gods_eye':False" in config
    assert "'jarvis_gods_eye_internet':False" in config
    ajustes = (ROOT / 'ui/react/src/pages/Settings.jsx').read_text()
    assert "God's Eye View oficial" in ajustes
    voz = (ROOT / 'ui/react/src/pages/VoiceChat.jsx').read_text()
    assert 'jarvis-gods-eye-frame' in voz
    backend = (ROOT / 'ui/webstudio.py').read_text()
    assert '_orden_globo' in backend
    assert 'registrar_solicitud_confirmacion' in backend
