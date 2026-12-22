"""Adjuntos de audio y documentos en el chat — [1.6.0 adjuntos].

Todo con archivos pequeños creados en el propio test: un WAV mínimo (a
8 kHz y a 16 kHz), un TXT, un DOCX, un XLSX y un PDF real (fpdf2). Sin
modelos reales, sin binarios, sin descargas y sin micrófono: la
transcripción se prueba con `transcribe` mockeado y el resumen con modelo
con `ai.chat` mockeado. Lo que se comprueba es el contrato: clasificación,
límites, errores claros sin tracebacks, conversión a 16 kHz mono, resumen
extractivo de respaldo y que los slots guarden el resultado en el hilo.
"""
import math
import struct
import threading
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

import services.adjuntos as adjuntos
import ui.webstudio as webstudio
from services.adjuntos import (
    MAX_ADJUNTO_BYTES,
    AdjuntoError,
    clasificar_adjunto,
    construir_prompt_resumen,
    es_audio,
    es_resumible,
    leer_documento,
    preparar_audio_para_transcribir,
    resumen_extractivo,
    transcribir_audio_subido,
)
from services.voice import VoiceModelNotInstalled
from ui.webstudio import Backend


# ------------------------------------------------------------------ fixtures
def _wav(ruta, rate=8000, canales=1, segundos=1, bits=16):
    """WAV mínimo: un tono de 440 Hz. `bits` 8/16/24/32, `canales` 1/2."""
    n = rate * segundos
    if bits == 8:
        frames = bytes(int(127 + 127 * math.sin(2 * math.pi * 440 * i / rate))
                       for i in range(n * canales))
    elif bits == 16:
        frames = b''.join(struct.pack('<h', int(12000 * math.sin(2 * math.pi * 440 * i / rate)))
                          for i in range(n * canales))
    elif bits == 24:
        frames = b''.join(int(12000 * math.sin(2 * math.pi * 440 * i / rate)).to_bytes(3, 'little', signed=True)
                          for i in range(n * canales))
    else:
        frames = b''.join(struct.pack('<i', int(12000 * math.sin(2 * math.pi * 440 * i / rate)))
                          for i in range(n * canales))
    with wave.open(str(ruta), 'wb') as handle:
        handle.setnchannels(canales)
        handle.setsampwidth(bits // 8)
        handle.setframerate(rate)
        handle.writeframes(frames)
    return Path(ruta)


def _txt(tmp_path, nombre='nota.txt', texto=None):
    ruta = tmp_path / nombre
    ruta.write_text(texto or (
        'El gato persa duerme en el tejado. El gato persa caza ratones de noche. '
        'El tejado es el lugar favorito del gato persa. Los ratones huyen del gato.'),
        encoding='utf-8')
    return ruta


def _docx(tmp_path, nombre='informe.docx'):
    from docx import Document
    ruta = tmp_path / nombre
    doc = Document()
    doc.add_paragraph('El proyecto MATEO es un asistente local.')
    doc.add_paragraph('MATEO funciona sin internet y guarda todo en el equipo.')
    doc.save(ruta)
    return ruta


def _xlsx(tmp_path, nombre='tabla.xlsx'):
    from openpyxl import Workbook
    ruta = tmp_path / nombre
    libro = Workbook()
    hoja = libro.active
    hoja['A1'] = 'Concepto'
    hoja['B1'] = 'Importe'
    hoja['A2'] = 'Teclado'
    hoja['B2'] = 120
    libro.save(ruta)
    return ruta


def _pdf(tmp_path, nombre='documento.pdf'):
    from fpdf import FPDF
    ruta = tmp_path / nombre
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font('Helvetica', size=12)
    pdf.cell(0, 10, 'El contrato se firma el lunes en Culiacan.')
    pdf.ln()
    pdf.cell(0, 10, 'La segunda clausula habla del pago mensual.')
    pdf.output(ruta)
    return ruta


def _esperar(condicion, timeout=5.0):
    fin = time.time() + timeout
    while time.time() < fin:
        if condicion():
            return True
        time.sleep(0.05)
    return False


def _backend(**attrs):
    backend = Backend.__new__(Backend)
    backend.window = SimpleNamespace()
    backend.attachments = []
    backend._previews = {}
    backend.emit_state = lambda: None
    backend.notice = SimpleNamespace(emit=lambda *a: None)
    backend.failed = SimpleNamespace(emit=lambda *a: None)
    backend.finished = SimpleNamespace(emit=lambda *a: None)
    for clave, valor in attrs.items():
        setattr(backend, clave, valor)
    return backend


def _backend_slots(tmp_path, modelos=None, chat_mock=None, lock_tomado=False):
    """Backend mínimo para probar los slots, con la BD simulada en memoria."""
    guardados = []

    def _agregar(cid, rol, texto):
        # Ids posicionales: la BD real devuelve UUIDs, pero aquí basta el
        # índice porque nada reordena la lista (el borrado solo se usa en
        # el camino de fallo, que estos tests no ejercitan).
        guardados.append((rol, texto))
        return len(guardados) - 1

    def _actualizar(mid, texto):
        rol, _viejo = guardados[mid]
        guardados[mid] = (rol, texto)

    def _borrar(mid):
        del guardados[mid]

    backend = _backend(
        cid='chat-prueba',
        lock=threading.Lock(),
        stop_event=threading.Event(),
        db=SimpleNamespace(
            add_message=_agregar,
            update_message=_actualizar,
            delete_message=_borrar),
    )
    backend.ai = SimpleNamespace(
        models=lambda: list(modelos or []),
        active=(modelos or [None])[0],
        chat=chat_mock or (lambda *a, **k: 'Resumen del modelo.'))
    if lock_tomado:
        backend.lock.acquire()
    backend._guardados = guardados
    return backend


# -------------------------------------------------------------- clasificación
def test_clasificar_adjunto_por_extension():
    assert clasificar_adjunto('nota.wav') == 'audio'
    assert clasificar_adjunto('nota.MP3') == 'audio'
    assert clasificar_adjunto('nota.ogg') == 'audio'
    assert clasificar_adjunto('nota.m4a') == 'audio'
    assert clasificar_adjunto('informe.pdf') == 'documento'
    assert clasificar_adjunto('informe.docx') == 'documento'
    assert clasificar_adjunto('tabla.xlsx') == 'documento'
    assert clasificar_adjunto('nota.txt') == 'documento'
    assert clasificar_adjunto('nota.md') == 'texto'
    assert clasificar_adjunto('codigo.py') == 'texto'
    assert clasificar_adjunto('foto.png') == 'imagen'
    assert clasificar_adjunto('cosa.exe') == 'no_soportado'
    assert clasificar_adjunto('cosa.zip') == 'no_soportado'


def test_es_audio_y_es_resumible():
    assert es_audio('a.mp3') and not es_audio('a.pdf')
    assert es_resumible('a.pdf') and es_resumible('a.txt') and es_resumible('a.md')
    assert not es_resumible('a.mp3') and not es_resumible('a.png')


# ------------------------------------------------------------ leer_documento
def test_leer_txt_docx_xlsx_pdf(tmp_path):
    assert 'gato persa' in leer_documento(_txt(tmp_path))
    assert 'asistente local' in leer_documento(_docx(tmp_path))
    texto_xlsx = leer_documento(_xlsx(tmp_path))
    assert 'Teclado' in texto_xlsx and '120' in texto_xlsx
    texto_pdf = leer_documento(_pdf(tmp_path))
    assert 'contrato' in texto_pdf and 'Culiacan' in texto_pdf


def test_leer_documento_vacio_y_ausente(tmp_path):
    vacio = tmp_path / 'vacio.txt'
    vacio.write_text('', encoding='utf-8')
    with pytest.raises(AdjuntoError, match='vacío'):
        leer_documento(vacio)
    with pytest.raises(AdjuntoError, match='no existe'):
        leer_documento(tmp_path / 'no-existe.pdf')


def test_leer_documento_formato_no_soportado(tmp_path):
    exe = tmp_path / 'cosa.exe'
    exe.write_bytes(b'MZ' + b'\x00' * 100)
    with pytest.raises(AdjuntoError, match='no es un documento'):
        leer_documento(exe)


def test_leer_documento_corrupto_sin_traceback(tmp_path):
    corrupto = tmp_path / 'roto.docx'
    corrupto.write_bytes(b'esto no es un docx' * 10)
    with pytest.raises(AdjuntoError) as info:
        leer_documento(corrupto)
    assert 'corrupto' in str(info.value) or 'formato no válido' in str(info.value)
    assert 'Traceback' not in str(info.value)
    pdf_roto = tmp_path / 'roto.pdf'
    pdf_roto.write_bytes(b'%PDF-basura' * 10)
    with pytest.raises(AdjuntoError):
        leer_documento(pdf_roto)


def test_leer_documento_demasiado_grande(tmp_path, monkeypatch):
    grande = tmp_path / 'grande.txt'
    grande.write_bytes(b'x' * (MAX_ADJUNTO_BYTES + 1))
    with pytest.raises(AdjuntoError, match='supera el tamaño máximo'):
        leer_documento(grande)


def test_leer_documento_txt_que_crece_tras_el_stat_se_rechaza(tmp_path, monkeypatch):
    """A-14: un TXT que era pequeño en el `stat()` y creció después no
    cuela: la lectura desde el descriptor lleva su propio tope (12 MB + 1
    byte para detectar el exceso) y se rechaza sin leer el archivo entero."""
    ruta = tmp_path / 'crece.txt'
    ruta.write_bytes(b'x' * (MAX_ADJUNTO_BYTES + 100))
    stat_real = Path.stat

    def stat_mentiroso(self, *args, **kwargs):
        if self == ruta:
            # Tamaño mentiroso (pequeño) pero modo de archivo regular,
            # que es lo que `Path.is_file()` consulta del mismo stat.
            return SimpleNamespace(st_size=100, st_mode=0o100644)
        return stat_real(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'stat', stat_mentiroso)
    with pytest.raises(AdjuntoError, match='supera el tamaño máximo'):
        leer_documento(ruta)


def test_leer_documento_trunca_con_aviso_real(tmp_path):
    ruta = tmp_path / 'largo.txt'
    ruta.write_text('palabra ' * 100000, encoding='utf-8')
    texto = leer_documento(ruta, max_chars=1000)
    assert len(texto) < 2000 and 'truncado' in texto


# --------------------------------------------------------- resumen extractivo
def test_resumen_extractivo_elige_las_frases_clave():
    texto = ('El gato persa duerme en el tejado. El gato persa caza ratones de noche. '
             'El tejado es el lugar favorito del gato persa. Los ratones huyen del gato. '
             'Ayer llovió mucho en Culiacán y se mojó la calle.')
    resumen = resumen_extractivo(texto, max_frases=2)
    assert 'gato persa' in resumen
    assert 'Culiacán' not in resumen, 'la frase suelta no debe entrar en el resumen'
    assert len(resumen.split('.')) <= 3


def test_resumen_extractivo_sin_modelo_no_inventa():
    texto = 'La reunión es el martes a las diez. Se hablará del presupuesto anual.'
    resumen = resumen_extractivo(texto)
    for frase in resumen.split('. '):
        frase = frase.strip().rstrip('.')
        assert not frase or frase in texto


def test_resumen_extractivo_vacio():
    assert resumen_extractivo('') == ''
    assert resumen_extractivo('   ') == ''


def test_construir_prompt_resumen_recorta_y_avisa():
    mensajes = construir_prompt_resumen('doc.txt', 'x' * 50000)
    assert mensajes[0]['role'] == 'system'
    assert 'Resumen' in mensajes[0]['content'] or 'resume' in mensajes[0]['content'].lower()
    assert len(mensajes[1]['content']) < 20000
    assert 'parcial' in mensajes[1]['content']
    cortos = construir_prompt_resumen('doc.txt', 'texto corto')
    assert 'parcial' not in cortos[1]['content']


# -------------------------------------------------------------- preparar audio
def test_wav_16k_mono_se_pasa_tal_cual(tmp_path):
    ruta = _wav(tmp_path / 'voz.wav', rate=16000, canales=1)
    lista, temporal = preparar_audio_para_transcribir(ruta)
    assert lista == ruta and temporal is False


def test_wav_8k_se_convierte_a_16k_mono(tmp_path):
    ruta = _wav(tmp_path / 'voz8k.wav', rate=8000, canales=1, segundos=1)
    lista, temporal = preparar_audio_para_transcribir(ruta)
    assert temporal is True and lista != ruta
    assert lista.is_file()
    with wave.open(str(lista), 'rb') as handle:
        assert handle.getframerate() == 16000
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2
        assert 15000 <= handle.getnframes() <= 17000
    lista.unlink(missing_ok=True)


def test_wav_estereo_44100_se_convierte_a_mono_16k(tmp_path):
    ruta = _wav(tmp_path / 'estereo.wav', rate=44100, canales=2, segundos=1)
    lista, temporal = preparar_audio_para_transcribir(ruta)
    assert temporal is True
    with wave.open(str(lista), 'rb') as handle:
        assert handle.getframerate() == 16000 and handle.getnchannels() == 1
    lista.unlink(missing_ok=True)


def test_wav_24_bits_se_convierte(tmp_path):
    ruta = _wav(tmp_path / 'voz24.wav', rate=22050, canales=1, segundos=1, bits=24)
    lista, temporal = preparar_audio_para_transcribir(ruta)
    assert temporal is True
    with wave.open(str(lista), 'rb') as handle:
        assert handle.getframerate() == 16000
    lista.unlink(missing_ok=True)


def test_audio_vacio_y_corrupto(tmp_path):
    vacio = tmp_path / 'vacio.wav'
    with wave.open(str(vacio), 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
    with pytest.raises(AdjuntoError, match='vacío'):
        preparar_audio_para_transcribir(vacio)
    corrupto = tmp_path / 'roto.wav'
    corrupto.write_bytes(b'RIFF-basura' * 10)
    with pytest.raises(AdjuntoError, match='corrupto'):
        preparar_audio_para_transcribir(corrupto)
    cero = tmp_path / 'cero.mp3'
    cero.write_bytes(b'')
    with pytest.raises(AdjuntoError, match='vacío'):
        preparar_audio_para_transcribir(cero)


def test_audio_no_admitido_y_demasiado_grande(tmp_path):
    exe = tmp_path / 'cosa.exe'
    exe.write_bytes(b'MZ' + b'\x00' * 100)
    with pytest.raises(AdjuntoError, match='no es un audio'):
        preparar_audio_para_transcribir(exe)
    grande = tmp_path / 'grande.wav'
    grande.write_bytes(b'\x00' * (MAX_ADJUNTO_BYTES + 1))
    with pytest.raises(AdjuntoError, match='supera el tamaño máximo'):
        preparar_audio_para_transcribir(grande)
    with pytest.raises(AdjuntoError, match='no existe'):
        preparar_audio_para_transcribir(tmp_path / 'falta.wav')


def test_mp3_se_pasa_tal_cual_sin_leerlo(tmp_path):
    # whisper.cpp lee MP3 directamente: no se convierte ni se valida el
    # contenido aquí; si el MP3 está roto, el error llega de whisper.cpp.
    ruta = tmp_path / 'nota.mp3'
    ruta.write_bytes(b'\xff\xfb' + b'\x00' * 100)
    lista, temporal = preparar_audio_para_transcribir(ruta)
    assert lista == ruta and temporal is False


def test_ogg_sin_ffmpeg_da_error_claro(tmp_path, monkeypatch):
    ruta = tmp_path / 'nota.ogg'
    ruta.write_bytes(b'OggS' + b'\x00' * 100)
    monkeypatch.setattr(adjuntos.shutil, 'which', lambda *_a, **_k: None)
    with pytest.raises(AdjuntoError) as info:
        preparar_audio_para_transcribir(ruta)
    assert 'ffmpeg' in str(info.value)
    assert 'WAV o MP3' in str(info.value)


# --------------------------------------------------- transcribir_audio_subido
def test_transcribir_audio_subido_usa_whisper_local(tmp_path, monkeypatch):
    ruta = _wav(tmp_path / 'voz8k.wav', rate=8000, segundos=1)
    llamadas = []

    def falso_transcribe(wav_path, model_id='tiny', language='es', _runner=None):
        llamadas.append(Path(wav_path))
        with wave.open(str(wav_path), 'rb') as handle:
            assert handle.getframerate() == 16000 and handle.getnchannels() == 1
        return 'hola MATEO, ¿qué tal?'

    monkeypatch.setattr(adjuntos, 'transcribe', falso_transcribe)
    assert transcribir_audio_subido(ruta) == 'hola MATEO, ¿qué tal?'
    assert len(llamadas) == 1
    # El WAV temporal se borra siempre; el original del usuario sigue ahí.
    assert not llamadas[0].exists()
    assert ruta.is_file()


def test_transcribir_audio_subido_sin_modelo_de_voz_avisa(tmp_path, monkeypatch):
    ruta = _wav(tmp_path / 'voz.wav', rate=16000, segundos=1)

    def falso_transcribe(*_a, **_k):
        raise VoiceModelNotInstalled('Falta el modelo de voz.')

    monkeypatch.setattr(adjuntos, 'transcribe', falso_transcribe)
    with pytest.raises(VoiceModelNotInstalled, match='Falta el modelo de voz'):
        transcribir_audio_subido(ruta)


# ------------------------------------------------------------------- backend
def test_attachment_text_ignora_audio(tmp_path):
    backend = _backend()
    mp3 = tmp_path / 'nota.mp3'
    mp3.write_bytes(b'\xff\xfb' + b'\x00' * 100)
    assert backend._attachment_text(mp3) == ''


def test_transcribe_attachment_guarda_en_el_hilo(tmp_path, monkeypatch):
    audio = _wav(tmp_path / 'nota.wav', rate=16000, segundos=1)
    backend = _backend_slots(tmp_path)
    backend.attachments = [audio]
    fallos = []
    backend.failed = SimpleNamespace(emit=fallos.append)
    monkeypatch.setattr(webstudio, 'transcribir_audio_subido',
                        lambda ruta: 'hola MATEO, ¿qué tal?')
    backend.transcribeAttachment('nota.wav')
    assert _esperar(lambda: len(backend._guardados) == 2), 'el hilo no se guardó'
    assert backend._guardados[0] == ('user', 'Transcribe el audio «nota.wav»')
    assert backend._guardados[1][0] == 'assistant'
    assert 'hola MATEO' in backend._guardados[1][1]
    assert backend.attachments == [], 'el audio transcrito sale de los adjuntos'
    assert fallos == []


def test_transcribe_attachment_no_audio_o_ausente(tmp_path):
    backend = _backend_slots(tmp_path)
    doc = _txt(tmp_path)
    backend.attachments = [doc]
    fallos = []
    backend.failed = SimpleNamespace(emit=fallos.append)
    backend.transcribeAttachment('nota.txt')
    assert fallos and 'no es un archivo de audio' in fallos[0]
    backend.transcribeAttachment('falta.wav')
    assert 'ya no está adjunto' in fallos[-1]
    assert backend._guardados == []


def test_transcribe_attachment_sin_modelo_de_voz_conserva_el_audio(tmp_path, monkeypatch):
    audio = _wav(tmp_path / 'nota.wav', rate=16000, segundos=1)
    backend = _backend_slots(tmp_path)
    backend.attachments = [audio]
    fallos = []
    backend.failed = SimpleNamespace(emit=fallos.append)

    def sin_modelo(_ruta):
        raise VoiceModelNotInstalled('Falta el modelo de voz.\n\nInstálalo desde Modelos.')

    monkeypatch.setattr(webstudio, 'transcribir_audio_subido', sin_modelo)
    backend.transcribeAttachment('nota.wav')
    assert _esperar(lambda: bool(fallos)), 'el error no llegó'
    assert 'Falta el modelo de voz' in fallos[0]
    assert 'Instálalo' in fallos[0]
    assert backend.attachments == [audio], 'el audio se conserva para reintentarlo'
    assert backend._guardados == []


def test_summarize_attachment_sin_modelo_usa_extractivo(tmp_path):
    doc = _txt(tmp_path)
    backend = _backend_slots(tmp_path, modelos=[])
    backend.attachments = [doc]
    backend.summarizeAttachment('nota.txt')
    assert len(backend._guardados) == 2
    assert backend._guardados[0] == ('user', 'Resume el documento «nota.txt»')
    assert backend._guardados[1][0] == 'assistant'
    assert 'gato persa' in backend._guardados[1][1]
    assert 'sin modelo' in backend._guardados[1][1]
    assert backend.attachments == [doc], 'el documento sigue adjunto para preguntar'


def test_summarize_attachment_con_modelo_usa_el_modelo(tmp_path):
    doc = _txt(tmp_path)
    backend = _backend_slots(tmp_path, modelos=['mateo-general-7b-q5_k_m'])
    backend.attachments = [doc]
    backend.summarizeAttachment('nota.txt')
    assert _esperar(lambda: len(backend._guardados) == 2), 'el resumen no llegó'
    assert 'Resumen del modelo.' in backend._guardados[1][1]
    assert backend.attachments == [doc], 'el documento sigue adjunto'
    assert backend.lock.locked() is False, 'el lock debe liberarse al terminar'


def test_summarize_attachment_corrupto_y_no_documento(tmp_path):
    backend = _backend_slots(tmp_path, modelos=[])
    roto = tmp_path / 'roto.docx'
    roto.write_bytes(b'esto no es un docx' * 10)
    audio = _wav(tmp_path / 'nota.wav', rate=16000, segundos=1)
    backend.attachments = [roto, audio]
    fallos = []
    backend.failed = SimpleNamespace(emit=fallos.append)
    backend.summarizeAttachment('roto.docx')
    assert fallos and 'corrupto' in fallos[0]
    backend.summarizeAttachment('nota.wav')
    assert 'no es un documento' in fallos[-1]
    backend.summarizeAttachment('falta.pdf')
    assert 'ya no está adjunto' in fallos[-1]
    assert backend._guardados == []


def test_summarize_attachment_con_lock_tomado_no_arranca(tmp_path):
    doc = _txt(tmp_path)
    backend = _backend_slots(tmp_path, modelos=['mateo-general-7b-q5_k_m'],
                             lock_tomado=True)
    backend.attachments = [doc]
    fallos = []
    backend.failed = SimpleNamespace(emit=fallos.append)
    try:
        backend.summarizeAttachment('nota.txt')
    finally:
        backend.lock.release()
    assert fallos and 'ya está procesando' in fallos[0]
    assert backend._guardados == []


def test_send_con_audio_vacio_sugiere_transcribir(tmp_path, monkeypatch):
    monkeypatch.setattr(webstudio, '_vision_status',
                        lambda: {'ready': False, 'model_installed': False})
    backend = _backend_slots(tmp_path, modelos=['mateo-general-7b-q5_k_m'])
    audio = _wav(tmp_path / 'nota.wav', rate=16000, segundos=1)
    backend.attachments = [audio]
    fallos = []
    backend.failed = SimpleNamespace(emit=fallos.append)
    backend.tool_mode = 'auto'
    backend.send('', '')
    assert fallos and 'Transcribir' in fallos[0]
    assert 'adjunta una imagen' not in fallos[0]


# ------------------------------------------------------- V-09: zip-bomb
def _docx_con_tamano_declarado(tmp_path, declarado_mb):
    """Un .docx válido al que se le infla el tamaño descomprimido declarado
    en el directorio central del ZIP (sin añadir ni un byte real): es como
    se ve una bomba de descompresión antes de abrirla."""
    import struct

    ruta = _docx(tmp_path, 'bomba.docx')
    datos = bytearray(ruta.read_bytes())
    firma = b'PK\x01\x02'
    inicio = 0
    tocados = 0
    while True:
        pos = datos.find(firma, inicio)
        if pos < 0:
            break
        # En la cabecera central, el tamaño sin comprimir está a +24.
        struct.pack_into('<I', datos, pos + 24, declarado_mb * 1024 * 1024)
        tocados += 1
        inicio = pos + 4
    assert tocados > 0, 'el docx no trae directorio central'
    ruta.write_bytes(bytes(datos))
    return ruta


def test_leer_documento_rechaza_bomba_de_descompresion(tmp_path):
    ruta = _docx_con_tamano_declarado(tmp_path, 100)
    assert ruta.stat().st_size < MAX_ADJUNTO_BYTES, 'la bomba cabe en 12 MB'
    with pytest.raises(AdjuntoError) as info:
        leer_documento(ruta)
    assert 'descomprimidos' in str(info.value)


def test_leer_documento_rechaza_demasiadas_entradas_zip(tmp_path):
    import zipfile

    ruta = _docx(tmp_path, 'muchas.docx')
    with zipfile.ZipFile(ruta, 'a') as zf:
        for i in range(1001):
            zf.writestr(f'relleno/{i}.txt', b'x')
    with pytest.raises(AdjuntoError) as info:
        leer_documento(ruta)
    assert 'partes internas' in str(info.value)


def test_validar_zip_rechaza_rutas_con_salida(tmp_path):
    import zipfile

    from core.knowledge_index import ArchivoZipInseguroError, _validar_zip_seguro

    ruta = tmp_path / 'rutas.zip'
    with zipfile.ZipFile(ruta, 'w') as zf:
        zf.writestr('../mal.txt', b'x')
    with pytest.raises(ArchivoZipInseguroError, match='rutas internas'):
        _validar_zip_seguro(ruta)


def test_validar_zip_acepta_docx_y_xlsx_normales(tmp_path):
    from core.knowledge_index import _validar_zip_seguro

    _validar_zip_seguro(_docx(tmp_path))
    _validar_zip_seguro(_xlsx(tmp_path))


def test_indice_salta_el_documento_bomba_sin_romper(tmp_path, monkeypatch):
    from core.knowledge_index import KnowledgeIndex

    ruta = _docx_con_tamano_declarado(tmp_path, 100)
    idx = KnowledgeIndex(path=str(tmp_path / 'prueba.db'))
    assert idx.index_file(ruta) == 0
    idx.close()


# ------------------------------------------------------- V-10: remuestreo
def _tono(rate, freq, segundos=1):
    return [math.sin(2 * math.pi * freq * i / rate) for i in range(rate * segundos)]


def _rms(muestras):
    return math.sqrt(sum(v * v for v in muestras) / len(muestras))


def test_remuestreo_con_antialiasing_atenua_lo_que_pasa_de_8khz():
    from services.adjuntos import _remuestrear_a_16k

    # 12 kHz está por encima del Nyquist de 16 kHz (8 kHz): con
    # interpolación lineal se aliaba a 4 kHz con casi toda su amplitud
    # (RMS 0,557); con el filtro tiene que quedar casi en silencio.
    salida = _remuestrear_a_16k(_tono(44100, 12000), 44100)
    assert len(salida) == 16000
    assert _rms(salida) < 0.05


def test_remuestreo_conserva_el_tono_de_voz():
    from services.adjuntos import _remuestrear_a_16k

    salida = _remuestrear_a_16k(_tono(44100, 440), 44100)
    assert len(salida) == 16000
    assert abs(_rms(salida) - 0.707) < 0.02
    cruces = sum(1 for a, b in zip(salida, salida[1:]) if a < 0 <= b)
    frecuencia = cruces / (len(salida) / 16000)
    assert 430 <= frecuencia <= 450


def test_remuestreo_subir_de_frecuencia_conserva_el_tono():
    from services.adjuntos import _remuestrear_a_16k

    salida = _remuestrear_a_16k(_tono(8000, 440), 8000)
    assert len(salida) == 16000
    assert abs(_rms(salida) - 0.707) < 0.02


def test_remuestreo_a_16k_se_pasa_tal_cual_y_valida_la_entrada():
    from services.adjuntos import _remuestrear_a_16k

    muestras = _tono(16000, 440)
    assert _remuestrear_a_16k(muestras, 16000) == muestras
    with pytest.raises(AdjuntoError):
        _remuestrear_a_16k([], 44100)
    with pytest.raises(AdjuntoError):
        _remuestrear_a_16k(_tono(44100, 440), 0)


# ------------------------------------------------------- D-04: límites
def test_limites_centralizados_son_los_mismos_en_los_tres_modulos():
    import core.limites as limites

    assert adjuntos.MAX_ADJUNTO_BYTES == limites.MAX_ADJUNTO_BYTES
    assert webstudio.MAX_ADJUNTO_BYTES == limites.MAX_ADJUNTO_BYTES
    assert webstudio.MAX_ADJUNTOS == limites.MAX_ADJUNTOS
    assert webstudio.MAX_ADJUNTOS_BYTES_TOTAL == limites.MAX_ADJUNTOS_BYTES_TOTAL
    assert webstudio.MAX_IMAGENES_ADJUNTAS == limites.MAX_IMAGENES_ADJUNTAS
    assert limites.MAX_ADJUNTO_BYTES == 12 * 1024 * 1024
    assert limites.MAX_ADJUNTOS_BYTES_TOTAL == 30 * 1024 * 1024


def test_attach_files_aplica_el_limite_centralizado(tmp_path, monkeypatch):
    backend = _backend()
    avisos = []
    backend.notice = SimpleNamespace(emit=avisos.append)
    grande = tmp_path / 'grande.txt'
    grande.write_bytes(b'x' * (MAX_ADJUNTO_BYTES + 1))
    chicos = []
    for i in range(6):
        ruta = tmp_path / f'nota{i}.txt'
        ruta.write_text('nota', encoding='utf-8')
        chicos.append(ruta)
    monkeypatch.setattr(webstudio.QFileDialog, 'getOpenFileNames',
                        lambda *a, **k: ([str(grande)] + [str(p) for p in chicos], ''))
    backend.attachFiles()
    assert grande not in backend.attachments
    assert len(backend.attachments) == 5, 'el límite de archivos es el centralizado'
    assert avisos and 'supera 12 MB' in avisos[0]
    assert 'límite de 5 archivos' in avisos[0]


def test_attach_image_aplica_el_limite_centralizado_de_imagenes(tmp_path, monkeypatch):
    backend = _backend()
    backend.notice = SimpleNamespace(emit=lambda *a: None)
    monkeypatch.setattr(webstudio, '_vision_status',
                        lambda: {'ready': True, 'model_installed': True})
    fotos = []
    for i in range(5):
        ruta = tmp_path / f'foto{i}.png'
        ruta.write_bytes(b'\x89PNG' + b'\x00' * 100)
        fotos.append(ruta)
    monkeypatch.setattr(webstudio.QFileDialog, 'getOpenFileNames',
                        lambda *a, **k: ([str(p) for p in fotos], ''))
    backend.attachImage()
    assert len(backend.attachments) == 4, 'el límite de imágenes es el centralizado'
