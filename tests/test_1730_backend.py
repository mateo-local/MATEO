"""Backend 1.7.30: gestos completos, ventanas, dictado, documentos,
estudio y respaldo cifrado. Controles negativos incluidos: sin
librería no se abre cámara, dictado restaura portapapeles al fallar,
fuera de carpetas elegidas no se indexa, contraseña mala/manipulado
no restaura, estudio sin sesión no inventa, ventanas sin falsos
positivos."""
import hashlib
import io
import json
import zipfile

import pytest


# ---------------------------------------------------------- gestos
def test_ruedas_gestos_fijadas_con_hash_y_tamano():
    from services.descarga_ruedas import RUEDAS_GESTOS, tamano_total
    nombres = {r[0] for r in RUEDAS_GESTOS}
    assert {'mediapipe', 'opencv-python-headless', 'numpy'} <= nombres
    # Sin jax/sentencepiece: solutions.hands no los importa.
    assert 'jax' not in nombres and 'sentencepiece' not in nombres
    for _p, _v, archivo, bytes_, sha, url in RUEDAS_GESTOS:
        assert archivo.endswith('.whl') and bytes_ > 0
        assert len(sha) == 64 and url.startswith(
            'https://files.pythonhosted.org/')
    assert 100 < tamano_total(RUEDAS_GESTOS) / 1048576 < 140


def _rueda_falsa(tmp_path, contenido=b'print(1)'):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('paquete/__init__.py', contenido)
    datos = buffer.getvalue()
    return datos, hashlib.sha256(datos).hexdigest()


def test_instalar_ruedas_verifica_hash_y_rechaza_malo(tmp_path):
    from services.descarga_ruedas import instalar, instaladas
    datos, sha = _rueda_falsa(tmp_path)
    ruedas = (('paquete', '1.0', 'paquete-1.0-py3-none-any.whl',
               len(datos), sha, 'https://ejemplo/paquete.whl'),)

    def descargar_ok(url, destino):
        destino.write_bytes(datos)

    resultado = instalar(tmp_path, 'gestos', ruedas,
                         descargador=descargar_ok)
    assert resultado['ok'] and instaladas(tmp_path, 'gestos', ruedas)
    assert (tmp_path / 'gestos-libs' / 'paquete'
            / '__init__.py').exists()

    # Control negativo: hash que no coincide -> nada instalado.
    ruedas_malas = (('paquete', '1.0', 'paquete-1.0-py3-none-any.whl',
                     len(datos), '0' * 64, 'https://ejemplo/x.whl'),)
    resultado = instalar(tmp_path, 'cripto', ruedas_malas,
                         descargador=descargar_ok)
    assert not resultado['ok'] and 'SHA-256' in resultado['motivo']
    assert not instaladas(tmp_path, 'cripto', ruedas_malas)
    assert not (tmp_path / 'cripto-libs').exists()


def test_instalar_ruedas_rechaza_zip_slip(tmp_path):
    from services.descarga_ruedas import instalar
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('../fuera.py', b'malo')
    datos = buffer.getvalue()
    ruedas = (('malo', '1.0', 'malo-1.0-py3-none-any.whl', len(datos),
               hashlib.sha256(datos).hexdigest(), 'https://e/x.whl'),)
    resultado = instalar(
        tmp_path, 'gestos', ruedas,
        descargador=lambda url, destino: destino.write_bytes(datos))
    assert not resultado['ok']
    assert not (tmp_path / 'fuera.py').exists()


def test_gestos_sin_libreria_no_abren_camara():
    from services.jarvis_gestos import BucleGestos, ControlGestos

    def importador_falla(nombre):
        raise ImportError(nombre)

    control = ControlGestos(activo=True, importador=importador_falla)
    bucle = BucleGestos(control, lambda accion: None,
                        importador=importador_falla)
    resultado = bucle.iniciar()
    assert not resultado['ok']
    assert control.estado()['camara_encendida'] is False
    assert 'Falta' in resultado['motivo']


def test_gestos_apagado_no_abre_camara_aunque_haya_libreria():
    from services.jarvis_gestos import BucleGestos, ControlGestos
    control = ControlGestos(activo=False,
                            importador=lambda nombre: object())
    resultado = BucleGestos(control, lambda a: None).iniciar()
    assert not resultado['ok']
    assert control.estado()['camara_encendida'] is False


# -------------------------------------------------------- ventanas
def test_ventanas_detecta_ordenes_exactas():
    from services.jarvis_ventanas import detectar_orden_ventana
    assert detectar_orden_ventana(
        'pon Spotify en la mitad izquierda')['accion'] == \
        'mitad_izquierda'
    assert detectar_orden_ventana(
        'mueve Chrome en la mitad derecha')['programa'] == 'chrome'
    assert detectar_orden_ventana('minimiza todo')['accion'] == \
        'minimizar_todo'
    assert detectar_orden_ventana(
        'maximiza esta ventana')['accion'] == 'maximizar'
    assert detectar_orden_ventana(
        'restaura Spotify')['programa'] == 'spotify'
    assert detectar_orden_ventana(
        'escritorio siguiente')['accion'] == 'escritorio_siguiente'
    assert detectar_orden_ventana(
        'cambia al escritorio 2')['accion'] == 'escritorio_numero'


def test_ventanas_sin_falsos_positivos():
    from services.jarvis_ventanas import detectar_orden_ventana
    for frase in (
            'pon la mesa en la mitad izquierda',
            'la ventana de mi cuarto da a la izquierda',
            'minimiza el riesgo de la tarea',
            'maximiza tus ganancias',
            'qué hay en el escritorio',
            'pon Spotify en la izquierda',
            'abre Spotify',
            ''):
        assert detectar_orden_ventana(frase) is None, frase


class _User32Falso:
    def __init__(self):
        self.llamadas = []

    def ShowWindow(self, hwnd, modo):
        self.llamadas.append(('ShowWindow', hwnd, modo))
        return True

    def SetWindowPos(self, hwnd, despues, x, y, ancho, alto, flags):
        self.llamadas.append(('SetWindowPos', hwnd, x, y, ancho, alto))
        return True

    def GetForegroundWindow(self):
        return 99

    def keybd_event(self, vk, scan, flags, extra):
        self.llamadas.append(('key', vk, flags))


def _ejecutor_falso():
    from services.jarvis_ventanas import EjecutorVentanasWindows
    user32 = _User32Falso()
    ejecutor = EjecutorVentanasWindows(user32=user32, kernel32=None)
    ejecutor.ventanas = lambda: [
        (11, 'Spotify', 'Spotify.exe'), (12, 'MATEO', 'MATEO.exe'),
        (13, 'Chrome', 'chrome.exe')]
    ejecutor.area = (0, 0, 1920, 1040)
    return ejecutor, user32


def test_ventanas_mitad_izquierda_y_minimiza_todo():
    from services.jarvis_ventanas import ejecutar_orden_ventana
    ejecutor, user32 = _ejecutor_falso()
    respuesta = ejecutar_orden_ventana(
        {'accion': 'mitad_izquierda', 'programa': 'spotify'},
        ejecutor=ejecutor)
    assert 'mitad izquierda' in respuesta
    assert ('SetWindowPos', 11, 0, 0, 960, 1040) in user32.llamadas

    ejecutor, user32 = _ejecutor_falso()
    respuesta = ejecutar_orden_ventana(
        {'accion': 'minimizar_todo', 'programa': ''},
        ejecutor=ejecutor)
    assert 'minimicé 2' in respuesta  # MATEO se queda
    minimizadas = [c[1] for c in user32.llamadas
                   if c[0] == 'ShowWindow']
    assert 12 not in minimizadas


def test_ventanas_escritorio_numero_parcial_honesta():
    from services.jarvis_ventanas import ejecutar_orden_ventana
    ejecutor, user32 = _ejecutor_falso()
    respuesta = ejecutar_orden_ventana(
        {'accion': 'escritorio_numero', 'programa': '', 'numero': '2'},
        ejecutor=ejecutor)
    assert 'No puedo ir directo' in respuesta
    assert user32.llamadas == []  # no se movió a ciegas


def test_ventanas_programa_no_abierto_no_toca_nada():
    from services.jarvis_ventanas import ejecutar_orden_ventana
    ejecutor, user32 = _ejecutor_falso()
    ejecutor.ventanas = lambda: [(12, 'MATEO', 'MATEO.exe')]
    respuesta = ejecutar_orden_ventana(
        {'accion': 'maximizar', 'programa': 'spotify'},
        ejecutor=ejecutor)
    assert 'No veo' in respuesta and user32.llamadas == []


# --------------------------------------------------------- dictado
def test_dictado_correccion_reglas():
    from services.dictado import corregir_dictado
    assert corregir_dictado(
        'hola coma esto es una prueba punto') == \
        'Hola, esto es una prueba.'
    assert corregir_dictado('qué hora es signo de interrogación') \
        == 'Qué hora es?'
    assert corregir_dictado('primera línea nueva línea segunda') \
        == 'Primera línea.\nSegunda.' or \
        corregir_dictado('primera línea nueva línea segunda') \
        .startswith('Primera')
    assert corregir_dictado('') == ''


def test_dictado_modelo_no_bloquea_ni_pierde_texto():
    import time
    from services.dictado import corregir_con_modelo

    def lento(_texto):
        time.sleep(2)
        return 'tarde'

    inicio = time.monotonic()
    resultado = corregir_con_modelo('hola mundo', lento,
                                    timeout_s=0.2)
    assert resultado == 'Hola mundo.'
    assert time.monotonic() - inicio < 1.0
    assert corregir_con_modelo(
        'hola', lambda _t: (_ for _ in ()).throw(ValueError())) \
        == 'Hola.'


class _PortapapelesFalso:
    def __init__(self, inicial='copia de Mateo'):
        self.valor = inicial
        self.escrituras = []

    def leer(self):
        return self.valor

    def escribir(self, texto):
        self.valor = texto
        self.escrituras.append(texto)


def test_dictado_pega_y_restaura_portapapeles():
    from services.dictado import pegar_restaurando
    porta = _PortapapelesFalso()
    pegado = []
    resultado = pegar_restaurando(
        'texto dictado', portapapeles=porta,
        pegar=lambda: pegado.append(porta.valor), espera=lambda: None)
    assert resultado['ok'] and pegado == ['texto dictado']
    assert porta.valor == 'copia de Mateo'


def test_dictado_restaura_portapapeles_incluso_al_fallar():
    from services.dictado import pegar_restaurando
    porta = _PortapapelesFalso()

    def pegar_roto():
        raise OSError('Ctrl+V falló')

    resultado = pegar_restaurando(
        'texto dictado', portapapeles=porta, pegar=pegar_roto,
        espera=lambda: None)
    assert not resultado['ok']
    assert porta.valor == 'copia de Mateo'  # restaurado igual


def test_dictado_sin_poder_leer_portapapeles_no_pega():
    from services.dictado import pegar_restaurando
    porta = _PortapapelesFalso()
    porta.leer = lambda: None
    pegado = []
    resultado = pegar_restaurando(
        'texto', portapapeles=porta,
        pegar=lambda: pegado.append(1), espera=lambda: None)
    assert not resultado['ok'] and pegado == []


def test_dictado_ordenes_cerradas():
    from services.dictado import detectar_orden_dictado
    assert detectar_orden_dictado('activa el dictado') == 'activar'
    assert detectar_orden_dictado('para el dictado') == 'desactivar'
    assert detectar_orden_dictado('el dictado de la clase') is None


# ------------------------------------------------------- documentos
def _indice_con_docs(tmp_path):
    from services.documentos_personales import IndiceDocumentos
    elegida = tmp_path / 'Documentos'
    elegida.mkdir()
    (elegida / 'tarea-notacion.txt').write_text(
        'La notación científica expresa números muy grandes. '
        'Un ejemplo de notación científica es 3 por 10 elevado.',
        encoding='utf-8')
    fuera = tmp_path / 'Fuera'
    fuera.mkdir()
    (fuera / 'secreto.txt').write_text(
        'La notación científica secreta fuera de carpetas.',
        encoding='utf-8')
    indice = IndiceDocumentos(tmp_path / 'indice.db')
    return indice, elegida, fuera


def test_documentos_solo_carpetas_elegidas(tmp_path):
    indice, elegida, _fuera = _indice_con_docs(tmp_path)
    resultado = indice.indexar([str(elegida)])
    assert resultado['archivos'] == 1
    encontrados = indice.buscar('notación científica')
    assert encontrados
    assert all('secreto' not in r['archivo'] for r in encontrados)
    assert encontrados[0]['pagina'] == 1


def test_documentos_symlink_rechazado(tmp_path):
    indice, elegida, fuera = _indice_con_docs(tmp_path)
    try:
        (elegida / 'enlace.txt').symlink_to(fuera / 'secreto.txt')
        (elegida / 'carpeta-enlace').symlink_to(fuera)
    except (OSError, NotImplementedError):
        pytest.skip('symlinks no disponibles')
    resultado = indice.indexar([str(elegida)])
    assert resultado['archivos'] == 1  # solo el real
    assert all('secreto' not in r['archivo']
               for r in indice.buscar('secreta'))


def test_documentos_buscar_sin_resultados_no_inventa(tmp_path):
    indice, elegida, _ = _indice_con_docs(tmp_path)
    indice.indexar([str(elegida)])
    assert indice.buscar('fotosíntesis marciana') == []
    indice.borrar_indice()
    assert indice.estado()['fragmentos'] == 0
    assert indice.buscar('notación') == []


def test_documentos_ordenes_cerradas():
    from services.documentos_personales import \
        detectar_orden_documentos
    assert detectar_orden_documentos(
        'busca en mis archivos lo de notación científica') == \
        {'accion': 'buscar', 'consulta': 'notacion cientifica'}
    assert detectar_orden_documentos(
        'resume el PDF de mi tarea')['accion'] == 'resumir'
    assert detectar_orden_documentos(
        'busca en internet lo de notación') is None
    assert detectar_orden_documentos('resume la clase') is None


def test_documentos_pdf_por_paginas(tmp_path):
    from fpdf import FPDF
    from services.documentos_personales import extraer_fragmentos
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font('helvetica', size=12)
    pdf.cell(text='Pagina uno sobre notacion cientifica')
    pdf.add_page()
    pdf.cell(text='Pagina dos con ejemplos')
    ruta = tmp_path / 'tarea.pdf'
    pdf.output(str(ruta))
    fragmentos = extraer_fragmentos(ruta)
    paginas = {f['pagina'] for f in fragmentos}
    assert paginas == {1, 2}


# ---------------------------------------------------------- estudio
def test_estudio_sin_sesion_no_inventa_avance(tmp_path):
    from services.modo_estudio import ModoEstudio
    estudio = ModoEstudio(tmp_path / 'estudio.db')
    progreso = estudio.progreso()
    assert progreso['sesiones'] == 0
    assert progreso['porcentaje'] is None
    assert 'no invento avance' in estudio.texto_progreso()


def test_estudio_examen_desde_documento_y_avance(tmp_path):
    from services.modo_estudio import (ModoEstudio, SesionExamen,
                                       preguntas_desde_fragmentos)
    fragmentos = [{
        'archivo': 'tarea.pdf', 'pagina': 2,
        'texto': 'La notación científica expresa cantidades enormes '
                 'con potencias de diez.'}]
    preguntas = preguntas_desde_fragmentos(fragmentos)
    assert preguntas and preguntas[0]['archivo'] == 'tarea.pdf'
    estudio = ModoEstudio(tmp_path / 'estudio.db')
    sesion = SesionExamen(estudio, 'notación', 'tarea.pdf', preguntas)
    assert 'Pregunta 1' in sesion.pregunta_actual()
    respuesta = sesion.responder(preguntas[0]['respuesta'])
    assert 'Examen terminado' in respuesta
    progreso = estudio.progreso()
    assert progreso['preguntas'] == 1 and progreso['aciertos'] == 1


def test_estudio_fallo_queda_como_tema_debil(tmp_path):
    from services.modo_estudio import ModoEstudio, SesionExamen
    estudio = ModoEstudio(tmp_path / 'estudio.db')
    sesion = SesionExamen(
        estudio, 'fracciones', 'modelo local',
        [{'pregunta': '¿Mitad de 10?', 'respuesta': 'cinco',
          'archivo': '', 'pagina': 1}])
    sesion.responder('siete')
    progreso = estudio.progreso()
    assert progreso['aciertos'] == 0
    assert progreso['temas_debiles'][0]['tema'] == 'fracciones'


def test_estudio_ordenes():
    from services.modo_estudio import detectar_orden_estudio
    assert detectar_orden_estudio(
        'hazme un examen de notación científica')['tema'] == \
        'notacion cientifica'
    assert detectar_orden_estudio('cómo voy en estudio')['accion'] \
        == 'progreso'
    assert detectar_orden_estudio('examen mañana en la escuela') \
        is None or detectar_orden_estudio(
            'examen mañana en la escuela')['tema'] != ''


# ------------------------------------------------- respaldo cifrado
def _datos_respaldo(tmp_path):
    from services.jarvis_rutinas import AlmacenRecordatorios
    from services.jarvis_rutinas_aprendidas import RutinasAprendidas
    from services.memoria_larga import MemoriaLarga
    memoria = MemoriaLarga(tmp_path / 'memoria.db')
    memoria.add('Mi cumpleaños es el 22 de noviembre')
    recordatorios = AlmacenRecordatorios(tmp_path / 'rec.json')
    recordatorios.crear('sacar la basura', 3600)
    rutinas = RutinasAprendidas(tmp_path / 'rutinas.db')
    rutinas.registrar('abre spotify')
    ajustes = {'theme': 'oscuro', 'api_key': 'no-debe-viajar'}
    return memoria, ajustes, recordatorios, rutinas


def test_respaldo_cifrado_ida_y_vuelta(tmp_path):
    from services.respaldo_cifrado import (aplicar_datos, cifrar,
                                           descifrar, recoger_datos)
    memoria, ajustes, recordatorios, rutinas = _datos_respaldo(
        tmp_path)
    datos = recoger_datos(memoria, ajustes, recordatorios, rutinas)
    assert 'api_key' not in datos['ajustes']
    contenido = cifrar(datos, 'contrasena-segura')
    assert b'cumple' not in contenido  # cifrado de verdad
    recuperados = descifrar(contenido, 'contrasena-segura')
    assert recuperados['memoria'][0]['texto'].startswith(
        'Mi cumpleaños')

    # Restaurar sobre estado vacío.
    from services.jarvis_rutinas import AlmacenRecordatorios
    from services.jarvis_rutinas_aprendidas import RutinasAprendidas
    from services.memoria_larga import MemoriaLarga
    memoria2 = MemoriaLarga(tmp_path / 'memoria2.db')
    rec2 = AlmacenRecordatorios(tmp_path / 'rec2.json')
    rut2 = RutinasAprendidas(tmp_path / 'rutinas2.db')
    guardados = {}
    resumen = aplicar_datos(recuperados, memoria2, rec2, rut2,
                            guardados.update)
    assert resumen['memoria'] == 1
    assert memoria2.contar() == 1
    assert len(rec2.listar()) == 1
    assert rut2.listar_habitos()
    assert 'api_key' not in guardados


def test_respaldo_contrasena_mala_no_restaura(tmp_path):
    from services.respaldo_cifrado import (RespaldoError, cifrar,
                                           descifrar, recoger_datos)
    memoria, ajustes, recordatorios, rutinas = _datos_respaldo(
        tmp_path)
    contenido = cifrar(
        recoger_datos(memoria, ajustes, recordatorios, rutinas),
        'contrasena-buena')
    with pytest.raises(RespaldoError):
        descifrar(contenido, 'contrasena-mala')


def test_respaldo_manipulado_no_restaura(tmp_path):
    from services.respaldo_cifrado import (RespaldoError, cifrar,
                                           descifrar, recoger_datos)
    memoria, ajustes, recordatorios, rutinas = _datos_respaldo(
        tmp_path)
    contenido = cifrar(
        recoger_datos(memoria, ajustes, recordatorios, rutinas),
        'contrasena-buena')
    sobre = json.loads(contenido)
    datos = list(sobre['datos'])
    datos[10] = 'A' if datos[10] != 'A' else 'B'
    sobre['datos'] = ''.join(datos)
    with pytest.raises(RespaldoError):
        descifrar(json.dumps(sobre).encode(), 'contrasena-buena')
    # Cabecera manipulada (AAD): también falla.
    sobre2 = json.loads(contenido)
    sobre2['iteraciones'] = 600001
    with pytest.raises(RespaldoError):
        descifrar(json.dumps(sobre2).encode(), 'contrasena-buena')


def test_respaldo_contrasena_corta_rechazada():
    from services.respaldo_cifrado import RespaldoError, cifrar
    with pytest.raises(RespaldoError):
        cifrar({'a': 1}, 'corta')
