"""Backend 1.7.27: memoria larga, clima, agente de tareas, compañero
LAN y Kokoro. Con controles negativos: lo borrado no reaparece, sin
confirmación no se mueve nada, el traversal se rechaza, el LAN apagado
no arranca, sin token hay 401, el clima no inventa y Kokoro ausente no
rompe."""
import json
import urllib.error
import urllib.request
import wave
from pathlib import Path

import pytest

from services import agente_tareas, jarvis_clima, kokoro_tts
from services.lan_companion import CompanionLAN
from services.memoria_larga import MemoriaLarga, detectar_orden_memoria


# ---------------------------------------------------------------- memoria
@pytest.fixture
def memoria(tmp_path):
    return MemoriaLarga(tmp_path / 'memoria.db')


def test_memoria_guardar_listar_buscar(memoria):
    guardado = memoria.add('Mi cumpleaños es el 22 de noviembre',
                           categoria='personal')
    assert guardado['id'] >= 1
    memoria.add('Mi teclado es un Razer Huntsman', categoria='pc')
    assert memoria.contar() == 2
    assert memoria.listar(1)[0]['texto'].startswith('Mi teclado')
    assert memoria.ultimo()['categoria'] == 'pc'
    encontrados = memoria.buscar('cuándo es mi cumpleaños')
    assert [r['id'] for r in encontrados] == [guardado['id']]
    contexto = memoria.contexto_para('cumpleaños')
    assert '22 de noviembre' in contexto
    assert 'Razer' not in contexto
    with pytest.raises(ValueError):
        memoria.add('   ')


def test_memoria_borrada_no_reaparece(memoria):
    secreto = memoria.add('La clave del wifi es secreta123')
    memoria.add('Me gusta el regional mexicano')
    assert memoria.borrar(secreto['id']) is True
    assert memoria.borrar(secreto['id']) is False
    assert memoria.buscar('clave wifi secreta123') == []
    assert 'secreta123' not in memoria.contexto_para('wifi')
    assert all('secreta123' not in r['texto'] for r in memoria.listar())
    # Ni siquiera reabriendo la base: el DELETE fue real.
    reabierta = MemoriaLarga(memoria._ruta)
    assert reabierta.buscar('secreta123') == []
    assert reabierta.contar() == 1


def test_memoria_olvidar_coincidencias(memoria):
    memoria.add('Mi cumpleaños es el 22 de noviembre')
    memoria.add('El cumpleaños de mamá es en marzo')
    memoria.add('Juego Fortnite competitivo')
    assert memoria.olvidar_coincidencias('') == 0
    assert memoria.contar() == 3  # vacío no vacía la memoria
    assert memoria.olvidar_coincidencias('mi cumpleaños') == 1
    assert memoria.buscar('cumpleaños')[0]['texto'].startswith(
        'El cumpleaños de mamá')
    assert memoria.olvidar_coincidencias('fortnite') == 1
    assert memoria.contar() == 1


def test_detectar_orden_memoria():
    assert detectar_orden_memoria(
        'Recuerda que mi cumpleaños es el 22 de noviembre') == {
        'accion': 'guardar',
        'dato': 'mi cumpleaños es el 22 de noviembre'}
    assert detectar_orden_memoria('Acuérdate de que uso ethernet')[
        'accion'] == 'guardar'
    assert detectar_orden_memoria('¿Qué recuerdas de mí?') == {
        'accion': 'consultar', 'dato': ''}
    assert detectar_orden_memoria('qué sabes de mi PC') == {
        'accion': 'consultar', 'dato': 'mi pc'}
    assert detectar_orden_memoria('Olvida eso') == {
        'accion': 'olvidar', 'dato': ''}
    assert detectar_orden_memoria('olvida que uso ethernet') == {
        'accion': 'olvidar', 'dato': 'uso ethernet'}
    assert detectar_orden_memoria('olvida lo de mi cumpleaños') == {
        'accion': 'olvidar', 'dato': 'mi cumpleaños'}
    # Un recordatorio NO es memoria; una frase normal tampoco.
    assert detectar_orden_memoria(
        'Recuérdame en diez minutos que saque la basura') is None
    assert detectar_orden_memoria('pon un temporizador de cinco '
                                  'minutos') is None
    assert detectar_orden_memoria('¿Cómo está la PC?') is None
    assert detectar_orden_memoria('') is None


# ------------------------------------------------------------------ clima
def _fetcher_bueno(url, timeout):
    assert 'api.open-meteo.com' in url
    assert 'latitude=21.8853' in url
    assert timeout <= 5
    return {'current': {'temperature_2m': 24.4, 'weather_code': 1},
            'daily': {'temperature_2m_max': [30.1],
                      'temperature_2m_min': [12.2]}}


def test_clima_con_datos():
    clima = jarvis_clima.obtener_clima('Aguascalientes', True,
                                       fetcher=_fetcher_bueno)
    assert clima == {'ciudad': 'Aguascalientes', 'temperatura': 24,
                     'condicion': 'casi despejado', 'codigo': 1,
                     'minima': 12, 'maxima': 30, 'unidad': '°C',
                     'fuente': 'open-meteo'}
    mensaje = jarvis_clima.mensaje_clima(clima)
    assert '24 °C' in mensaje and 'Aguascalientes' in mensaje
    # Ciudad configurable con coordenadas propias.
    clima2 = jarvis_clima.obtener_clima(
        {'nombre': 'Mi rancho', 'latitud': 21.9, 'longitud': -102.3},
        True, fetcher=lambda url, timeout: {
            'current': {'temperature_2m': 20, 'weather_code': 0},
            'daily': {'temperature_2m_max': [28],
                      'temperature_2m_min': [10]}})
    assert clima2['ciudad'] == 'Mi rancho'


def test_clima_no_inventa():
    llamadas = []

    def fetcher_espia(url, timeout):
        llamadas.append(url)
        raise OSError('sin red')

    # Apagado: ni se toca la red.
    assert jarvis_clima.obtener_clima(
        'Aguascalientes', False, fetcher=fetcher_espia) is None
    assert llamadas == []
    assert 'apagado' in jarvis_clima.mensaje_clima(
        None, habilitado=False, ciudad='Aguascalientes')
    # Sin ciudad / ciudad desconocida: tampoco.
    assert jarvis_clima.obtener_clima(
        '', True, fetcher=fetcher_espia) is None
    assert jarvis_clima.obtener_clima(
        'Narnia', True, fetcher=fetcher_espia) is None
    assert llamadas == []
    assert 'ciudad' in jarvis_clima.mensaje_clima(None, ciudad='')
    # Fallo de red: None y mensaje honesto, sin números inventados.
    assert jarvis_clima.obtener_clima(
        'Aguascalientes', True, fetcher=fetcher_espia) is None
    mensaje = jarvis_clima.mensaje_clima(None, ciudad='Aguascalientes')
    assert 'No pude consultar' in mensaje and '°C' not in mensaje
    # Respuesta con forma rara: se descarta entera.
    for basura in (None, [], {}, {'current': {'temperature_2m': '24'}},
                   {'current': {'temperature_2m': 24,
                                'weather_code': 999},
                    'daily': {'temperature_2m_max': [30],
                              'temperature_2m_min': [12]}},
                   {'current': {'temperature_2m': 24, 'weather_code': 0},
                    'daily': {'temperature_2m_max': [10],
                              'temperature_2m_min': [30]}}):
        assert jarvis_clima.obtener_clima(
            'Aguascalientes', True,
            fetcher=lambda url, timeout, b=basura: b) is None


# ---------------------------------------------------------- agente tareas
@pytest.fixture
def descargas(tmp_path):
    base = tmp_path / 'Descargas'
    base.mkdir()
    (base / 'informe.pdf').write_text('pdf')
    (base / 'foto.jpg').write_text('jpg')
    (base / 'cancion.mp3').write_text('mp3')
    (base / 'raro.xyz').write_text('xyz')
    (base / 'YaEstaba').mkdir()
    (base / 'YaEstaba' / 'dentro.pdf').write_text('no tocar')
    return base


def test_agente_sin_confirmacion_no_mueve_nada(descargas, tmp_path):
    plan = agente_tareas.plan_organizar_por_tipo(descargas)
    registro = tmp_path / 'registro.json'
    resultado = agente_tareas.ejecutar_plan(
        plan, confirmado=False, registro_deshacer=registro)
    assert resultado['ejecutado'] is False
    assert (descargas / 'informe.pdf').exists()
    assert not (descargas / 'Documentos').exists()
    assert not registro.exists()


def test_agente_organizar_y_deshacer(descargas, tmp_path):
    plan = agente_tareas.plan_organizar_por_tipo(descargas)
    registro = tmp_path / 'registro.json'
    resultado = agente_tareas.ejecutar_plan(
        plan, confirmado=True, registro_deshacer=registro)
    assert resultado['ejecutado'] is True
    assert all(r['ok'] for r in resultado['resultados'])
    assert (descargas / 'Documentos' / 'informe.pdf').exists()
    assert (descargas / 'Imágenes' / 'foto.jpg').exists()
    assert (descargas / 'Audio' / 'cancion.mp3').exists()
    assert (descargas / 'Otros' / 'raro.xyz').exists()
    # Lo que ya estaba en subcarpeta no se tocó.
    assert (descargas / 'YaEstaba' / 'dentro.pdf').exists()
    assert json.loads(registro.read_text(encoding='utf-8'))[
        'movimientos']
    # Deshacer desde el JSON revierte todo y retira carpetas vacías.
    vuelta = agente_tareas.deshacer_plan(registro)
    assert all(r['ok'] for r in vuelta['resultados'])
    assert (descargas / 'informe.pdf').exists()
    assert (descargas / 'foto.jpg').exists()
    assert not (descargas / 'Documentos').exists()


def test_agente_no_sobrescribe(descargas):
    (descargas / 'Documentos').mkdir()
    (descargas / 'Documentos' / 'informe.pdf').write_text('original')
    plan = agente_tareas.plan_organizar_por_tipo(descargas)
    resultado = agente_tareas.ejecutar_plan(plan, confirmado=True)
    assert (descargas / 'Documentos' / 'informe.pdf').read_text() \
        == 'original'
    assert (descargas / 'Documentos' / 'informe (1).pdf').read_text() \
        == 'pdf'
    assert any('sin sobrescribir' in r['detalle']
               for r in resultado['resultados'])


def test_agente_crear_carpeta_y_mover(descargas):
    plan = agente_tareas.plan_crear_carpeta_y_mover(
        descargas, 'Escuela', '*.pdf')
    agente_tareas.ejecutar_plan(plan, confirmado=True)
    assert (descargas / 'Escuela' / 'informe.pdf').exists()
    assert (descargas / 'foto.jpg').exists()
    with pytest.raises(ValueError):
        agente_tareas.plan_crear_carpeta_y_mover(
            descargas, '../fuera', '*.pdf')


def test_agente_traversal_rechazado(descargas, tmp_path):
    fuera = tmp_path / 'fuera.txt'
    plan_malo = {
        'tipo': 'manual', 'base': str(descargas), 'resumen': 'malo',
        'omitidos': [],
        'pasos': [
            {'accion': 'mover', 'origen': str(descargas / 'informe.pdf'),
             'destino': str(tmp_path / 'robado.pdf'),
             'descripcion': 'sacar de la base'},
            {'accion': 'mover', 'origen': str(fuera),
             'destino': str(descargas / 'dentro.txt'),
             'descripcion': 'meter desde fuera'},
            {'accion': 'crear_carpeta', 'origen': None,
             'destino': str(tmp_path / 'carpeta-fuera'),
             'descripcion': 'crear fuera'},
        ]}
    resultado = agente_tareas.ejecutar_plan(plan_malo, confirmado=True)
    assert not any(r['ok'] for r in resultado['resultados'])
    assert (descargas / 'informe.pdf').exists()
    assert not (tmp_path / 'robado.pdf').exists()
    assert not (tmp_path / 'carpeta-fuera').exists()
    # Nombres con ruta en un plan normal: omitidos, no ejecutados.
    plan = agente_tareas.plan_crear_carpeta_y_mover(
        descargas, 'Segura', ['../fuera.txt', 'foto.jpg'])
    assert plan['omitidos'] and 'foto.jpg' in str(plan['pasos'])


def test_agente_symlink_no_se_sigue(descargas, tmp_path):
    secreto = tmp_path / 'secreto.pdf'
    secreto.write_text('secreto')
    try:
        (descargas / 'enlace.pdf').symlink_to(secreto)
    except OSError:
        pytest.skip('sin permiso para symlinks en este equipo')
    plan = agente_tareas.plan_organizar_por_tipo(descargas)
    assert any(o['nombre'] == 'enlace.pdf' for o in plan['omitidos'])
    agente_tareas.ejecutar_plan(plan, confirmado=True)
    assert secreto.read_text() == 'secreto'
    assert (descargas / 'enlace.pdf').is_symlink()


def test_agente_papelera_local_y_deshacer(descargas):
    plan = agente_tareas.plan_enviar_a_papelera(
        descargas, ['informe.pdf'])
    resultado = agente_tareas.ejecutar_plan(plan, confirmado=True)
    assert not (descargas / 'informe.pdf').exists()
    papelera = descargas / agente_tareas.PAPELERA / 'informe.pdf'
    assert papelera.exists()  # no hubo borrado permanente
    agente_tareas.deshacer_plan(resultado['registro'])
    assert (descargas / 'informe.pdf').exists()


# ------------------------------------------------------------ compañero LAN
def test_lan_apagado_no_arranca_ni_empareja():
    companion = CompanionLAN(activo=False,
                             callback_chat=lambda m: 'hola')
    assert companion.generar_codigo_emparejamiento() is None
    assert companion.emparejar('123456', 'iPhone') is None
    assert companion.iniciar(puerto=0) is None
    assert companion.estado()['escuchando'] is False


def test_lan_emparejamiento_y_revocacion(tmp_path):
    estado = tmp_path / 'lan.json'
    companion = CompanionLAN(activo=True, ruta_estado=estado)
    codigo = companion.generar_codigo_emparejamiento()
    assert len(codigo) == 6 and codigo.isdigit()
    assert companion.emparejar('000000' if codigo != '000000'
                               else '111111', 'iPhone') is None
    token = companion.emparejar(codigo, 'iPhone de Mateo')
    assert token and companion.validar_token(token)
    # El código es de un solo uso.
    assert companion.emparejar(codigo, 'Otro') is None
    # En disco solo vive el hash, nunca el token.
    guardado = estado.read_text(encoding='utf-8')
    assert token not in guardado
    assert companion.listar_sesiones()[0]['nombre'] == 'iPhone de Mateo'
    # La sesión sobrevive a reabrir (hash) y muere al revocar.
    reabierto = CompanionLAN(activo=True, ruta_estado=estado)
    assert reabierto.validar_token(token)
    assert reabierto.revocar(token) is True
    assert reabierto.validar_token(token) is False
    assert reabierto.revocar(token) is False


def _peticion(puerto, ruta, datos=None, token=None):
    cuerpo = json.dumps(datos).encode() if datos is not None else None
    peticion = urllib.request.Request(
        f'http://127.0.0.1:{puerto}{ruta}', data=cuerpo,
        headers={'Content-Type': 'application/json',
                 **({'Authorization': f'Bearer {token}'}
                    if token else {})},
        method='POST' if datos is not None else 'GET')
    try:
        with urllib.request.urlopen(peticion, timeout=5) as respuesta:
            return respuesta.status, respuesta.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def test_lan_servidor_http():
    recibidos = []
    companion = CompanionLAN(
        activo=True,
        callback_chat=lambda m: recibidos.append(m) or f'Eco: {m}')
    puerto = companion.iniciar(puerto=0)
    try:
        assert puerto and puerto > 0
        estado, pagina = _peticion(puerto, '/')
        assert estado == 200 and 'MATEO' in pagina
        assert 'gradient' not in pagina.lower()
        assert 'SpeechRecognition' in pagina
        # Sin token: 401 y el callback ni se entera.
        estado, _ = _peticion(puerto, '/api/chat', {'mensaje': 'hola'})
        assert estado == 401 and recibidos == []
        estado, _ = _peticion(puerto, '/api/chat', {'mensaje': 'hola'},
                              token='token-falso')
        assert estado == 401 and recibidos == []
        # Código malo no empareja; el bueno sí, una vez.
        codigo = companion.generar_codigo_emparejamiento()
        malo = '000000' if codigo != '000000' else '111111'
        estado, _ = _peticion(puerto, '/api/emparejar',
                              {'codigo': malo, 'nombre': 'iPhone'})
        assert estado == 401
        estado, cuerpo = _peticion(puerto, '/api/emparejar',
                                   {'codigo': codigo,
                                    'nombre': 'iPhone'})
        assert estado == 200
        token = json.loads(cuerpo)['token']
        estado, cuerpo = _peticion(puerto, '/api/chat',
                                   {'mensaje': 'qué hora es'},
                                   token=token)
        assert estado == 200
        assert json.loads(cuerpo)['respuesta'] == 'Eco: qué hora es'
        # Revocado: ya no entra.
        estado, _ = _peticion(puerto, '/api/revocar', {}, token=token)
        assert estado == 200
        estado, _ = _peticion(puerto, '/api/chat', {'mensaje': 'hola'},
                              token=token)
        assert estado == 401
        # Cuerpo gigante / JSON roto: 400, sin llamar al callback.
        antes = list(recibidos)
        peticion = urllib.request.Request(
            f'http://127.0.0.1:{puerto}/api/chat',
            data=b'x' * (70 * 1024), method='POST',
            headers={'Content-Type': 'application/json'})
        try:
            urllib.request.urlopen(peticion, timeout=5)
            raise AssertionError('debió rechazar el cuerpo gigante')
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
        assert recibidos == antes
    finally:
        companion.detener()
    assert companion.estado()['escuchando'] is False


# ----------------------------------------------------------------- kokoro
def test_kokoro_voces_y_estado(tmp_path):
    assert kokoro_tts.VOCES_ESPANOL == ('ef_dora', 'em_alex',
                                        'em_santa')
    assert kokoro_tts.KOKORO_LICENCIA == 'Apache-2.0'
    assert kokoro_tts.KOKORO_LANG_CODE == 'e'
    estado = kokoro_tts.estado_kokoro(tmp_path)
    assert estado['voices'] == ['ef_dora', 'em_alex', 'em_santa']
    assert estado['model_downloaded'] is False
    assert 'peninsular' in estado['note']
    assert kokoro_tts.ruta_modelo(tmp_path) == \
        tmp_path / 'kokoro' / 'Kokoro-82M'


def test_kokoro_sin_instalar_no_rompe(tmp_path, monkeypatch):
    monkeypatch.setattr(kokoro_tts, 'kokoro_disponible', lambda: False)
    assert kokoro_tts.estado_kokoro(tmp_path)['ready'] is False
    with pytest.raises(kokoro_tts.KokoroNoInstalado):
        kokoro_tts.sintetizar('Hola, Mateo', tmp_path / 'voz.wav')
    assert not (tmp_path / 'voz.wav').exists()
    with pytest.raises(ValueError):
        kokoro_tts.sintetizar('Hola', tmp_path / 'voz.wav',
                              voz='af_heart')
    with pytest.raises(ValueError):
        kokoro_tts.sintetizar('  ', tmp_path / 'voz.wav')


def test_kokoro_sintesis_con_pipeline_falso(tmp_path):
    llamadas = []

    class Trozo:
        audio = [0.0, 0.5, -0.5, 1.0]

    def fabrica(lang_code, repo_id):
        llamadas.append((lang_code, repo_id))
        return lambda texto, voice: [Trozo(), Trozo()]

    salida = kokoro_tts.sintetizar('Hola, Mateo', tmp_path / 'voz.wav',
                                   pipeline_factory=fabrica)
    assert llamadas == [('e', 'hexgrad/Kokoro-82M')]
    with wave.open(str(salida)) as wav:
        assert wav.getframerate() == 24000
        assert wav.getnframes() == 8


def test_kokoro_descarga_bajo_demanda(tmp_path):
    pedidos = []

    def descargador_falso(repo_id, destino, archivos):
        pedidos.append((repo_id, list(archivos)))
        for archivo in archivos:
            ruta = Path(destino) / archivo
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_bytes(b'x')

    destino = kokoro_tts.descargar_modelo(
        tmp_path, descargador=descargador_falso)
    assert pedidos[0][0] == 'hexgrad/Kokoro-82M'
    assert 'voices/em_alex.pt' in pedidos[0][1]
    assert kokoro_tts.modelo_descargado(tmp_path) is True
    assert destino == kokoro_tts.ruta_modelo(tmp_path)
    # Descarga incompleta: error claro, no «listo» fingido.
    with pytest.raises(RuntimeError):
        kokoro_tts.descargar_modelo(tmp_path / 'otro',
                                    descargador=lambda *a: None)
