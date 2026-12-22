"""1.7.27: entrenamiento/calibración honestos de la wake word «Mateo».

Controles negativos centrales: el silencio se rechaza, sin
dependencias `entrenar` no crea modelo ni finge éxito, y unos
negativos con puntuación alta obligan a subir el umbral.
"""
import io
import json
import math
import wave
from pathlib import Path

from services.wake_entrenamiento import (
    GestorMuestrasWake, calibrar_umbral, entrenar,
    estado_entrenamiento, generar_sinteticas, leer_calibracion,
    umbral_calibrado, validar_wav,
)


def _wav_bytes(duracion=0.8, rate=16000, canales=1, amplitud=0.5,
               frecuencia=220):
    n = int(duracion * rate)
    frames = bytearray()
    for i in range(n):
        valor = int(amplitud * 32767
                    * math.sin(2 * math.pi * frecuencia * i / rate))
        for _ in range(canales):
            frames += valor.to_bytes(2, 'little', signed=True)
    flujo = io.BytesIO()
    with wave.open(flujo, 'wb') as w:
        w.setnchannels(canales)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return flujo.getvalue()


def _sin_dependencias(modulo):
    raise ImportError(modulo)


def _con_dependencias(modulo):
    return object()


def _llenar_muestras(gestor, positivas=10, negativas=10):
    for i in range(positivas):
        r = gestor.guardar_positiva(_wav_bytes(frecuencia=200 + i * 5))
        assert r['ok'], r
    for i in range(negativas):
        r = gestor.guardar_negativa(_wav_bytes(frecuencia=90 + i * 3,
                                               amplitud=0.2))
        assert r['ok'], r


# --- Gestor de muestras ---------------------------------------------------
def test_guardar_positiva_y_negativa_con_metadatos(tmp_path):
    gestor = GestorMuestrasWake(tmp_path)
    pos = gestor.guardar_positiva(_wav_bytes())
    neg = gestor.guardar_negativa(_wav_bytes(amplitud=0.2,
                                             frecuencia=100))
    assert pos['ok'] and neg['ok']
    assert gestor.conteos() == {'positivas': 1, 'negativas': 1,
                                 'total': 2}
    meta = pos['muestra']
    for clave in ('fecha', 'duracion_s', 'rms', 'clipping',
                  'clipping_fraccion', 'pico', 'tipo', 'etiqueta'):
        assert clave in meta
    assert meta['tipo'] == 'positiva' and meta['etiqueta'] == 'Mateo'
    assert 0.3 <= meta['duracion_s'] <= 2.0 and meta['rms'] > 0.1
    assert meta['clipping'] is False
    # El JSON hermano existe y coincide.
    ruta_json = Path(pos['ruta']).with_suffix('.json')
    assert json.loads(ruta_json.read_text(encoding='utf-8'))['id'] \
        == meta['id']
    assert [m['tipo'] for m in gestor.listar()] == ['positiva',
                                                     'negativa']
    assert len(gestor.listar('negativa')) == 1


def test_muestra_silenciosa_rechazada_sin_escribir(tmp_path):
    gestor = GestorMuestrasWake(tmp_path)
    silencio = _wav_bytes(amplitud=0.0)
    assert validar_wav(silencio)['valido'] is False
    resultado = gestor.guardar_positiva(silencio)
    assert resultado['ok'] is False
    assert any('Silencio' in e for e in resultado['errores'])
    assert gestor.conteos()['total'] == 0
    assert list(tmp_path.rglob('*.wav')) == []


def test_validacion_duracion_y_no_wav(tmp_path):
    gestor = GestorMuestrasWake(tmp_path)
    corta = gestor.guardar_positiva(_wav_bytes(duracion=0.1))
    larga = gestor.guardar_positiva(_wav_bytes(duracion=2.5))
    basura = gestor.guardar_positiva(b'esto no es un wav')
    assert corta['ok'] is larga['ok'] is basura['ok'] is False
    assert gestor.conteos()['total'] == 0


def test_estereo_y_otro_rate_se_normalizan(tmp_path):
    gestor = GestorMuestrasWake(tmp_path)
    resultado = gestor.guardar_positiva(
        _wav_bytes(rate=22050, canales=2))
    assert resultado['ok'], resultado
    assert resultado['advertencias']  # avisa de la normalización
    assert resultado['muestra']['sample_rate'] == 16000
    assert resultado['muestra']['sample_rate_original'] == 22050
    with wave.open(resultado['ruta'], 'rb') as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1


def test_borrar_muestra_y_no_borrar_fuera(tmp_path):
    gestor = GestorMuestrasWake(tmp_path)
    guardada = gestor.guardar_positiva(_wav_bytes())
    fuera = tmp_path / 'importante.wav'
    fuera.write_bytes(_wav_bytes())
    rechazo = gestor.borrar_muestra(str(fuera))
    assert rechazo['ok'] is False and fuera.is_file()
    assert gestor.borrar_muestra(guardada['muestra']['id'])['ok']
    assert gestor.conteos()['total'] == 0
    assert not Path(guardada['ruta']).exists()
    assert gestor.borrar_muestra('no-existe')['ok'] is False


# --- Sintéticas -------------------------------------------------------------
def test_sinteticas_sin_sintetizador_error_honesto(tmp_path):
    resultado = generar_sinteticas(tmp_path, cantidad=5,
                                   sintetizador=None)
    assert resultado['ok'] is False
    assert resultado['generadas'] == 0 and resultado['rutas'] == []
    assert 'Sin sintetizador' in resultado['error']
    assert GestorMuestrasWake(tmp_path).conteos()['total'] == 0


def test_sinteticas_con_sintetizador_inyectado_varian(tmp_path):
    llamadas = []

    def sintetizador_falso(texto, destino):
        llamadas.append(texto)
        Path(destino).write_bytes(_wav_bytes())
        return destino

    gestor = GestorMuestrasWake(tmp_path)
    resultado = gestor.generar_sinteticas(
        texto='Mateo', cantidad=4, sintetizador=sintetizador_falso)
    assert resultado['ok'], resultado
    assert resultado['generadas'] == 4 and llamadas == ['Mateo'] * 4
    assert gestor.conteos()['positivas'] == 4
    muestras = gestor.listar('positiva')
    assert all(m['fuente'] == 'sintetica' for m in muestras)
    # Las variaciones cambian duración/nivel de verdad, no son copias.
    duraciones = {m['duracion_s'] for m in muestras}
    assert len(duraciones) > 1
    assert all(validar_wav(m['ruta'])['valido'] for m in muestras)


def test_sinteticas_sintetizador_que_devuelve_bytes(tmp_path):
    gestor = GestorMuestrasWake(tmp_path)
    resultado = gestor.generar_sinteticas(
        cantidad=2, sintetizador=lambda texto, destino: _wav_bytes())
    assert resultado['ok'] and resultado['generadas'] == 2


# --- Estado y entrenamiento -------------------------------------------------
def test_estado_sin_dependencias_no_listo_con_razones(tmp_path):
    estado = estado_entrenamiento(tmp_path,
                                  importador=_sin_dependencias)
    assert estado['listo_para_entrenar'] is False
    assert estado['dependencias_ok'] is False
    assert 'torch' in estado['dependencias_faltantes']
    assert 'openwakeword' in estado['dependencias_faltantes']
    assert estado['modelo_existe'] is False
    assert estado['muestras'] == {'positivas': 0, 'negativas': 0,
                                  'total': 0}
    assert estado['razones'] and estado['pasos']


def test_entrenar_sin_dependencias_no_crea_modelo_ni_finge(tmp_path):
    gestor = GestorMuestrasWake(tmp_path)
    _llenar_muestras(gestor)
    resultado = entrenar(tmp_path, importador=_sin_dependencias)
    assert resultado['ok'] is False
    assert resultado['modelo_creado'] is False
    assert 'torch' in resultado['faltantes']
    assert resultado['pasos']
    # Ni modelo ni metadatos de modelo: nada fingido en disco.
    assert not (tmp_path / 'jarvis-mateo.onnx').exists()
    assert not (tmp_path / 'jarvis-mateo.json').exists()
    assert list(tmp_path.rglob('*.onnx')) == []


def test_entrenar_con_dependencias_sin_config_no_finge(tmp_path):
    gestor = GestorMuestrasWake(tmp_path)
    _llenar_muestras(gestor)
    estado = estado_entrenamiento(tmp_path,
                                  importador=_con_dependencias)
    assert estado['dependencias_ok'] is True
    assert estado['muestras_ok'] is True
    assert estado['listo_para_entrenar'] is False  # falta la config
    resultado = entrenar(tmp_path, importador=_con_dependencias)
    assert resultado['ok'] is False
    assert not (tmp_path / 'jarvis-mateo.onnx').exists()


def test_entrenar_orquesta_entrenador_real_y_copia_modelo(tmp_path):
    """El ejecutor simula el proceso externo openwakeword.train; el
    .onnx de juguete vive solo en tmp y nunca se declara sin él."""
    gestor = GestorMuestrasWake(tmp_path)
    _llenar_muestras(gestor)
    carpeta = tmp_path / 'wake-entrenamiento'
    carpeta.mkdir(parents=True)
    (carpeta / 'custom_model.yml').write_text(
        'model_name: mateo_custom\noutput_dir: salida\n',
        encoding='utf-8')
    comandos = []

    def ejecutor(comando):
        comandos.append(comando)
        salida = carpeta / 'salida'
        salida.mkdir(exist_ok=True)
        (salida / 'mateo_custom.onnx').write_bytes(b'\x08' * 4096)
        return 0

    resultado = entrenar(tmp_path, importador=_con_dependencias,
                         ejecutor=ejecutor)
    assert resultado['ok'], resultado
    assert comandos and 'openwakeword.train' in comandos[0]
    assert (tmp_path / 'jarvis-mateo.onnx').is_file()
    # Umbral conservador en metadatos, por encima del 0.5 oficial.
    meta = json.loads((tmp_path / 'jarvis-mateo.json')
                      .read_text(encoding='utf-8'))
    assert meta['umbral'] == resultado['umbral'] >= 0.65


def test_entrenar_si_entrenador_falla_no_declara_modelo(tmp_path):
    gestor = GestorMuestrasWake(tmp_path)
    _llenar_muestras(gestor)
    carpeta = tmp_path / 'wake-entrenamiento'
    carpeta.mkdir(parents=True)
    (carpeta / 'custom_model.yml').write_text(
        'model_name: mateo_custom\n', encoding='utf-8')
    resultado = entrenar(tmp_path, importador=_con_dependencias,
                         ejecutor=lambda comando: 1)
    assert resultado['ok'] is False
    assert not (tmp_path / 'jarvis-mateo.onnx').exists()


# --- Calibración --------------------------------------------------------------
def test_calibracion_negativos_altos_sube_umbral():
    resultado = calibrar_umbral([0.95, 0.97, 0.99],
                                [0.85, 0.90, 0.92])
    assert resultado['ok']
    assert resultado['umbral'] > 0.92
    assert resultado['metricas']['falsos_positivos'] == 0
    assert resultado['metricas']['recall'] == 1.0


def test_calibracion_negativos_bajos_umbral_oficial():
    resultado = calibrar_umbral([0.8, 0.9], [0.1, 0.2])
    assert resultado['ok'] and resultado['umbral'] == 0.5
    assert resultado['metricas']['tasa_falsos_positivos'] == 0.0


def test_calibracion_prioriza_cero_falsos_positivos():
    # Solape: bajar el umbral ganaría recall pero dispararía con la
    # tele; el criterio conservador sacrifica recall.
    resultado = calibrar_umbral([0.6, 0.95], [0.9])
    assert resultado['umbral'] > 0.9
    assert resultado['metricas']['falsos_positivos'] == 0
    assert resultado['metricas']['recall'] == 0.5


def test_calibracion_invalida_y_guardar_leer(tmp_path):
    assert calibrar_umbral([], [0.1])['ok'] is False
    assert calibrar_umbral([1.5], [0.1])['ok'] is False
    assert leer_calibracion(tmp_path) is None
    assert umbral_calibrado(tmp_path) == 0.5
    resultado = calibrar_umbral([0.95, 0.97], [0.85, 0.9],
                                data_dir=tmp_path, guardar=True)
    assert resultado['ok']
    guardada = leer_calibracion(tmp_path)
    assert guardada['umbral'] == resultado['umbral'] > 0.9
    assert umbral_calibrado(tmp_path) == resultado['umbral']
