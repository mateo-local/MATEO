"""Ojos, telemetría y multimedia de Jarvis — 1.7.26 (en preparación).

Telemetría real para el HUD (`jarvis_telemetria`), «¿qué ves?» con el
modelo de visión local (`jarvis_ojos`) y teclas multimedia
deterministas (`jarvis_multimedia`). Todo con dependencias inyectadas:
ni psutil real, ni nvidia-smi real, ni PowerShell real.

Controles negativos: sin GPU no se inventa un porcentaje; la primera
foto no inventa red; «qué ves en el futuro» no captura la pantalla;
sin modelo de visión descargado no se afirma que se puede ver;
borrar una captura fuera de DATA/jarvis-ojos no borra nada; «pausa el
temporizador» no pausa la música; en no-Windows multimedia no finge
éxito.
"""
from types import SimpleNamespace

import pytest

from services.jarvis_multimedia import (TECLAS, detectar_multimedia,
                                        ejecutar_multimedia)
from services.jarvis_ojos import (borrar_captura, capturar_temporal,
                                  detectar_pregunta_visual,
                                  estado_vision, imagen_a_data_uri,
                                  prompt_visual)
from services.jarvis_telemetria import Telemetria, parsear_nvidia_smi

PNG_MINIMO = b'\x89PNG\r\n\x1a\n' + b'\x00' * 32


# ------------------------------------------------------------------ fakes
class RelojFalso:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def avanzar(self, segundos):
        self.t += segundos


class PsutilFalso:
    """psutil de mentira con contadores de red movibles a mano."""

    def __init__(self, bateria=None):
        self.cpu = 37.4
        self.llamadas_cpu = 0
        self.bytes_recv = 1_000_000
        self.bytes_sent = 500_000
        self._bateria = bateria

    def cpu_percent(self, interval=None):
        self.llamadas_cpu += 1
        return self.cpu

    def virtual_memory(self):
        return SimpleNamespace(percent=62.6)

    def disk_usage(self, _ruta):
        return SimpleNamespace(total=1_000_000_000_000,
                               used=400_000_000_000,
                               free=600_000_000_000, percent=40.0)

    def net_io_counters(self):
        return SimpleNamespace(bytes_recv=self.bytes_recv,
                               bytes_sent=self.bytes_sent)

    def sensors_battery(self):
        return self._bateria


class RunnerGpuFalso:
    def __init__(self, salida='55, NVIDIA GeForce RTX 5060\n'):
        self.salida = salida
        self.llamadas = []

    def __call__(self, argv, timeout=None):
        self.llamadas.append((list(argv), timeout))
        if isinstance(self.salida, Exception):
            raise self.salida
        return self.salida


def telemetria(psutil=None, runner=None, reloj=None, **kw):
    return Telemetria(modulo_psutil=psutil if psutil is not None
                      else PsutilFalso(),
                      runner=runner or RunnerGpuFalso(),
                      reloj=reloj or RelojFalso(),
                      ruta_disco='/', **kw)


# -------------------------------------------------------------- telemetría
def test_foto_completa_con_gpu_real():
    runner = RunnerGpuFalso()
    foto = telemetria(runner=runner).foto()
    assert foto == {'cpu': 37, 'ram': 63, 'discoPct': 40,
                    'discoLibreGb': 600.0, 'redDownKbps': None,
                    'redUpKbps': None, 'gpuPct': 55,
                    'gpuNombre': 'NVIDIA GeForce RTX 5060',
                    'bateria': None}  # sobremesa: sin batería, no se inventa
    argv, timeout = runner.llamadas[0]
    assert argv[0] == 'nvidia-smi' and timeout is not None


def test_sin_gpu_no_se_inventa_ningun_numero():
    """Control negativo: sin nvidia-smi, gpuPct/gpuNombre son None."""
    runner = RunnerGpuFalso(FileNotFoundError('no existe nvidia-smi'))
    foto = telemetria(runner=runner).foto()
    assert foto['gpuPct'] is None and foto['gpuNombre'] is None
    assert foto['cpu'] == 37  # el resto sí se mide


@pytest.mark.parametrize('salida', [
    '', 'basura sin coma', '[N/A], NVIDIA GeForce RTX 5060',
    SimpleNamespace(stdout='', stderr='error', returncode=9),
])
def test_gpu_ilegible_es_none_no_un_numero(salida):
    foto = telemetria(runner=RunnerGpuFalso(salida)).foto()
    assert foto['gpuPct'] is None


def test_parsear_nvidia_smi():
    assert parsear_nvidia_smi('0, NVIDIA GeForce RTX 5060\n') == \
        (0, 'NVIDIA GeForce RTX 5060')
    assert parsear_nvidia_smi('') == (None, None)
    assert parsear_nvidia_smi(None) == (None, None)
    # Varias GPU: la primera línea.
    assert parsear_nvidia_smi('10, GPU A\n90, GPU B\n') == (10, 'GPU A')


def test_red_es_delta_entre_fotos_y_la_primera_es_none():
    psutil, reloj = PsutilFalso(), RelojFalso()
    tele = telemetria(psutil=psutil, reloj=reloj)
    primera = tele.foto()
    assert primera['redDownKbps'] is None
    assert primera['redUpKbps'] is None
    # 250 000 bytes en 2 s = 1000 Kbps de bajada; 25 000 = 100 de subida.
    psutil.bytes_recv += 250_000
    psutil.bytes_sent += 25_000
    reloj.avanzar(2.0)
    segunda = tele.foto()
    assert segunda['redDownKbps'] == 1000.0
    assert segunda['redUpKbps'] == 100.0


def test_red_con_contadores_que_retroceden_es_none():
    psutil, reloj = PsutilFalso(), RelojFalso()
    tele = telemetria(psutil=psutil, reloj=reloj)
    tele.foto()
    psutil.bytes_recv = 10  # interfaz reiniciada: delta sin sentido
    reloj.avanzar(2.0)
    assert tele.foto()['redDownKbps'] is None


def test_cache_de_foto_respeta_el_intervalo():
    psutil, reloj = PsutilFalso(), RelojFalso()
    tele = telemetria(psutil=psutil, reloj=reloj)
    tele.foto()
    llamadas = psutil.llamadas_cpu
    reloj.avanzar(0.9)
    foto = tele.foto()
    assert psutil.llamadas_cpu == llamadas  # servida de caché
    foto['cpu'] = 999  # mutar la copia no envenena la caché
    assert tele.foto()['cpu'] == 37
    reloj.avanzar(0.2)  # ya pasó 1 s desde la medición
    psutil.cpu = 80.0
    assert tele.foto()['cpu'] == 80
    assert psutil.llamadas_cpu > llamadas


def test_cache_gpu_dura_mas_que_la_de_foto():
    runner, reloj = RunnerGpuFalso(), RelojFalso()
    tele = telemetria(runner=runner, reloj=reloj)
    tele.foto()
    reloj.avanzar(1.5)  # foto nueva, pero GPU aún cacheada (~2 s)
    tele.foto()
    assert len(runner.llamadas) == 1
    reloj.avanzar(4.0)  # foto nueva y GPU ya fuera de su caché (5 s)
    tele.foto()
    assert len(runner.llamadas) == 2


def test_sin_psutil_solo_disco_y_gpu():
    """Sin psutil: disco por stdlib, GPU por nvidia-smi, resto None."""
    tele = Telemetria(modulo_psutil=None, runner=RunnerGpuFalso(),
                      reloj=RelojFalso(), ruta_disco='/')
    foto = tele.foto()
    assert foto['cpu'] is None and foto['ram'] is None
    assert foto['redDownKbps'] is None and foto['bateria'] is None
    assert foto['discoLibreGb'] is not None
    assert foto['discoPct'] is not None
    assert foto['gpuPct'] == 55


def test_bateria_cuando_existe():
    bateria = SimpleNamespace(percent=87.4, power_plugged=True)
    foto = telemetria(psutil=PsutilFalso(bateria=bateria)).foto()
    assert foto['bateria'] == 87


# ------------------------------------------------------------------- ojos
@pytest.mark.parametrize('texto,tipo', [
    ('qué ves', 'describe'),
    ('MATEO, qué ves en mi pantalla', 'describe'),
    ('qué hay en mi pantalla', 'describe'),
    ('qué hay en pantalla', 'describe'),
    ('qué se ve en la pantalla ahora mismo', 'describe'),
    ('describe mi pantalla', 'describe'),
    ('puedes describir mi pantalla', 'describe'),
    ('descríbeme lo que ves', 'describe'),
    ('mira mi pantalla', 'describe'),
    ('qué ventana tengo abierta', 'describe'),
    ('qué dice este error', 'error'),
    ('qué error me salió', 'error'),
    ('lee el error', 'error'),
    ('qué significa este error', 'error'),
    ('por qué me salió este error', 'error'),
    ('mira mi pantalla y dime qué dice este error', 'error'),
    ('lee la pantalla', 'lee'),
    ('léeme mi pantalla por favor', 'lee'),
    ('puedes leer la pantalla', 'lee'),
    ('qué dice en mi pantalla', 'lee'),
    ('lee lo que dice en la pantalla', 'lee'),
])
def test_pregunta_visual_positiva(texto, tipo):
    resultado = detectar_pregunta_visual(texto)
    assert resultado == {'tipo': tipo, 'pregunta': texto}


@pytest.mark.parametrize('texto', [
    '', 'qué ves en el futuro', 'qué ves en mí', 'no veo nada',
    'qué hora es', 'describe esta imagen', 'lee este libro',
    'puedes ver mi pantalla', 'qué hay en la nevera',
    'mira esto', 'qué error cometí ayer', 'abre Spotify',
    'qué ves en la tele', 'cuéntame un chiste',
])
def test_pregunta_visual_negativa_no_captura(texto):
    """Control negativo: ante la duda no se mira la pantalla."""
    assert detectar_pregunta_visual(texto) is None


def test_prompt_visual_por_tipo():
    for tipo in ('describe', 'error', 'lee'):
        prompt = prompt_visual(tipo, '¿Qué ves?')
        assert prompt['user'] == '¿Qué ves?'
        assert 'no inventes' in prompt['system']
        assert 'no se distingue' in prompt['system']
        assert 'español' in prompt['system']
        assert 'contraseña' in prompt['system']  # no leer secretos
    assert 'tal cual' in prompt_visual('error', 'x')['system']
    with pytest.raises(ValueError):
        prompt_visual('inventado', 'x')


def _downloader_falso(estado, entradas=None):
    return SimpleNamespace(
        VISION_LABEL='MATEO Visión Qwen2-VL 7B',
        vision_status=lambda: estado,
        vision_entries=lambda: entradas if entradas is not None else {
            'vision-qwen2-vl-7b': {'label': 'MATEO Visión Qwen2-VL 7B',
                                   'size_gb': 5.62}})


def test_estado_vision_lista_solo_con_los_dos_archivos():
    estado = estado_vision(_downloader_falso({
        'ready': True, 'label': 'MATEO Visión Qwen2-VL 7B',
        'model_installed': True, 'mmproj_installed': True}))
    assert estado['lista'] is True
    assert estado['modelo'] == 'MATEO Visión Qwen2-VL 7B'


def test_estado_vision_sin_modelo_no_esta_lista_y_lo_dice():
    estado = estado_vision(_downloader_falso({
        'ready': False, 'label': 'MATEO Visión Qwen2-VL 7B',
        'model_installed': False, 'mmproj_installed': False}))
    assert estado['lista'] is False and estado['modelo'] is None
    assert 'Todavía no puedo ver tu pantalla' in estado['mensaje']
    assert 'Modelos' in estado['mensaje']
    assert '5,62 GB' in estado['mensaje']


@pytest.mark.parametrize('estado_crudo', [
    # Modelo sin proyector: llama-server no acepta imágenes.
    {'ready': False, 'model_installed': True, 'mmproj_installed': False},
    # Aunque algo diga ready, sin mmproj confirmado no hay lista.
    {'ready': True, 'model_installed': True, 'mmproj_installed': False},
    {'ready': True, 'model_installed': False, 'mmproj_installed': True},
])
def test_estado_vision_a_medias_no_esta_lista(estado_crudo):
    estado_crudo.setdefault('label', 'MATEO Visión Qwen2-VL 7B')
    estado = estado_vision(_downloader_falso(estado_crudo))
    assert estado['lista'] is False and estado['modelo'] is None


def test_estado_vision_sin_catalogo_ni_comprobacion():
    sin_catalogo = estado_vision(_downloader_falso(
        {'ready': False, 'model_installed': False,
         'mmproj_installed': False}, entradas={}))
    assert sin_catalogo['lista'] is False
    assert 'catálogo' in sin_catalogo['mensaje']

    def explota():
        raise RuntimeError('disco roto')

    roto = SimpleNamespace(VISION_LABEL='X', vision_status=explota,
                           vision_entries=lambda: {})
    assert estado_vision(roto)['lista'] is False


class ExecutorCapturaFalso:
    """Interfaz del executor de control_pc, sin tocar la máquina."""

    def __init__(self, is_windows=True, contenido=PNG_MINIMO):
        self.is_windows = is_windows
        self.contenido = contenido
        self.destinos = []

    def screenshot(self, destino):
        self.destinos.append(destino)
        from pathlib import Path
        Path(destino).write_bytes(self.contenido)
        return 'capturada'


def test_capturar_temporal_en_data_y_borrar(tmp_path):
    executor = ExecutorCapturaFalso()
    ruta = capturar_temporal(directorio_datos=tmp_path,
                             executor=executor)
    assert ruta is not None and ruta.is_file()
    assert ruta.parent == tmp_path / 'jarvis-ojos'  # nunca Imágenes
    assert borrar_captura(ruta, directorio_datos=tmp_path) is True
    assert not ruta.exists()


def test_capturar_temporal_no_windows_devuelve_none(tmp_path):
    ruta = capturar_temporal(
        directorio_datos=tmp_path,
        executor=ExecutorCapturaFalso(is_windows=False))
    assert ruta is None
    assert list((tmp_path / 'jarvis-ojos').glob('*')) == []


def test_capturar_temporal_png_invalido_se_limpia(tmp_path):
    ruta = capturar_temporal(
        directorio_datos=tmp_path,
        executor=ExecutorCapturaFalso(contenido=b'esto no es un png'))
    assert ruta is None
    assert list((tmp_path / 'jarvis-ojos').glob('*')) == []


def test_borrar_captura_fuera_de_data_no_borra(tmp_path):
    """Control negativo: fuera de DATA/jarvis-ojos no se toca nada."""
    fuera = tmp_path / 'importante.txt'
    fuera.write_text('no borrar')
    assert borrar_captura(fuera, directorio_datos=tmp_path) is False
    assert fuera.exists()
    # Ni siquiera dentro de DATA pero fuera de jarvis-ojos.
    en_data = tmp_path / 'mateo.db'
    en_data.write_bytes(b'x')
    assert borrar_captura(en_data, directorio_datos=tmp_path) is False
    assert en_data.exists()
    assert borrar_captura(None, directorio_datos=tmp_path) is False
    assert borrar_captura(tmp_path / 'no-existe.png',
                          directorio_datos=tmp_path) is False


def test_borrar_captura_symlink_que_apunta_fuera_no_borra(tmp_path):
    carpeta = tmp_path / 'jarvis-ojos'
    carpeta.mkdir()
    objetivo = tmp_path / 'fuera.png'
    objetivo.write_bytes(PNG_MINIMO)
    enlace = carpeta / 'captura-enlace.png'
    enlace.symlink_to(objetivo)
    assert borrar_captura(enlace, directorio_datos=tmp_path) is False
    assert objetivo.exists()


def test_imagen_a_data_uri(tmp_path):
    png = tmp_path / 'captura.png'
    png.write_bytes(PNG_MINIMO)
    uri = imagen_a_data_uri(png)
    assert uri.startswith('data:image/png;base64,')
    jpg = tmp_path / 'foto.jpg'
    jpg.write_bytes(b'\xff\xd8\xff' + b'\x00' * 16)
    assert imagen_a_data_uri(jpg).startswith('data:image/jpeg;base64,')


def test_imagen_a_data_uri_rechaza_lo_que_no_debe(tmp_path):
    grande = tmp_path / 'grande.png'
    grande.write_bytes(PNG_MINIMO)
    with pytest.raises(ValueError):
        imagen_a_data_uri(grande, max_bytes=8)
    texto = tmp_path / 'nota.txt'
    texto.write_text('hola')
    with pytest.raises(ValueError):
        imagen_a_data_uri(texto)
    vacia = tmp_path / 'vacia.png'
    vacia.write_bytes(b'')
    with pytest.raises(ValueError):
        imagen_a_data_uri(vacia)


# -------------------------------------------------------------- multimedia
@pytest.mark.parametrize('texto,accion', [
    ('pausa la música', 'play_pause'),
    ('detén la música', 'play_pause'),
    ('para la canción', 'play_pause'),
    ('reanuda la música', 'play_pause'),
    ('sigue la canción', 'play_pause'),
    ('dale play', 'play_pause'),
    ('MATEO, pausa la música por favor', 'play_pause'),
    ('siguiente canción', 'siguiente'),
    ('pon la siguiente canción', 'siguiente'),
    ('pasa la canción', 'siguiente'),
    ('otra canción', 'siguiente'),
    ('canción anterior', 'anterior'),
    ('pon la canción anterior', 'anterior'),
    ('regresa la canción', 'anterior'),
])
def test_multimedia_positivo(texto, accion):
    resultado = detectar_multimedia(texto)
    assert resultado['accion'] == accion
    assert resultado['respuesta']


@pytest.mark.parametrize('texto', [
    '', 'pausa el temporizador', 'pausa', 'para', 'pon música',
    'sube el volumen', 'baja el volumen', 'silencia la música',
    'siguiente pregunta', 'abre Spotify', 'qué canción es esta',
    'pausa el recordatorio',
])
def test_multimedia_negativo(texto):
    """Control negativo: volumen/silencio son de control_pc, y lo
    ambiguo no envía teclas."""
    assert detectar_multimedia(texto) is None


def test_ejecutar_multimedia_envia_la_tecla_fija():
    scripts = []
    mensaje = ejecutar_multimedia(
        'play_pause', runner=scripts.append, es_windows=True)
    assert mensaje == 'Listo, Mateo: play/pausa.'
    assert len(scripts) == 1
    assert 'keybd_event' in scripts[0]
    assert str(TECLAS['play_pause']) in scripts[0]  # 0xB3, de la tabla
    for accion in ('siguiente', 'anterior'):
        scripts.clear()
        ejecutar_multimedia(accion, runner=scripts.append,
                            es_windows=True)
        assert str(TECLAS[accion]) in scripts[0]


def test_ejecutar_multimedia_no_windows_no_finge_exito():
    scripts = []
    mensaje = ejecutar_multimedia(
        'siguiente', runner=scripts.append, es_windows=False)
    assert scripts == []  # no se ejecutó nada
    assert 'solo funciona en Windows' in mensaje
    assert not mensaje.startswith('Siguiente')


def test_ejecutar_multimedia_accion_desconocida_y_fallo():
    scripts = []
    mensaje = ejecutar_multimedia(
        'subir_volumen; rm -rf', runner=scripts.append, es_windows=True)
    assert scripts == []
    assert 'No conozco' in mensaje

    def runner_roto(_script):
        raise RuntimeError('PowerShell no responde')

    mensaje = ejecutar_multimedia('anterior', runner=runner_roto,
                                  es_windows=True)
    assert mensaje.startswith('No pude enviar la tecla multimedia')
