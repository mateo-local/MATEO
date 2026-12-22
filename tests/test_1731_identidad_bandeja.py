"""Backend 1.7.31: bandeja siempre despierto e identidad local.

Controles negativos incluidos: bandeja apagada no oculta al
cerrar, la salida real siempre cierra, el arranque fuera de
Windows no finge, voz ajena y embedding lejano no coinciden, sin
perfil no coincide nadie, cara sin plantilla no coincide, borrar
elimina la plantilla y «solo mi voz» bloquea la voz ajena.
"""
import math
import struct
import wave

import pytest


# ------------------------------------------------------------- bandeja
class RegistroFalso:
    """Interfaz leer/escribir/borrar en memoria."""

    def __init__(self):
        self.valores = {}

    def leer(self, nombre):
        return self.valores.get(nombre)

    def escribir(self, nombre, valor):
        self.valores[nombre] = valor

    def borrar(self, nombre):
        return self.valores.pop(nombre, None) is not None


def test_comando_arranque_entrecomilla_rutas_con_espacios():
    from services.jarvis_bandeja import comando_arranque
    comando = comando_arranque(
        r'C:\Program Files\MATEO\MATEO.exe')
    assert comando == (r'"C:\Program Files\MATEO\MATEO.exe" '
                       '--jarvis-bandeja')
    # Sin espacios no hace falta entrecomillar.
    assert comando_arranque(r'C:\MATEO\MATEO.exe') == \
        r'C:\MATEO\MATEO.exe --jarvis-bandeja'
    # Argumento con espacios también va entrecomillado.
    assert '"--perfil mi voz"' in comando_arranque(
        'MATEO.exe', ('--perfil mi voz',))


def test_arranque_windows_escribe_y_borra_en_registro():
    from services.jarvis_bandeja import (NOMBRE_ENTRADA,
                                         aplicar_arranque_windows,
                                         estado_arranque_windows)
    registro = RegistroFalso()
    resultado = aplicar_arranque_windows(
        True, comando='"C:\\MATEO\\MATEO.exe" --jarvis-bandeja',
        registro=registro)
    assert resultado['ok'] and resultado['activo']
    assert registro.valores[NOMBRE_ENTRADA].endswith(
        '--jarvis-bandeja')
    estado = estado_arranque_windows(registro=registro)
    assert estado['ok'] and estado['activo'] and estado['comando']

    # Desactivar BORRA la entrada, no la deja puesta.
    resultado = aplicar_arranque_windows(False, registro=registro)
    assert resultado['ok'] and not resultado['activo']
    assert NOMBRE_ENTRADA not in registro.valores
    estado = estado_arranque_windows(registro=registro)
    assert estado['ok'] and not estado['activo']


def test_arranque_fuera_de_windows_no_finge(monkeypatch):
    import services.jarvis_bandeja as bandeja
    monkeypatch.setattr(bandeja, '_es_windows', lambda: False)
    resultado = bandeja.aplicar_arranque_windows(True)
    assert not resultado['ok'] and not resultado['activo']
    assert 'Windows' in resultado['motivo']
    estado = bandeja.estado_arranque_windows()
    assert not estado['ok'] and not estado['disponible']
    assert not estado['activo'] and estado['comando'] is None


def test_ocultar_al_cerrar_solo_con_bandeja_y_siempre_despierto():
    from services.jarvis_bandeja import debe_ocultar_al_cerrar
    todo = {'jarvis_bandeja': True, 'jarvis_siempre_despierto': True}
    assert debe_ocultar_al_cerrar(todo)
    # Controles negativos: falta cualquiera de los dos -> cierra.
    assert not debe_ocultar_al_cerrar(
        {'jarvis_bandeja': False, 'jarvis_siempre_despierto': True})
    assert not debe_ocultar_al_cerrar(
        {'jarvis_bandeja': True, 'jarvis_siempre_despierto': False})
    assert not debe_ocultar_al_cerrar({})
    assert not debe_ocultar_al_cerrar(None)
    # La salida real siempre cierra, aunque todo esté activo.
    assert not debe_ocultar_al_cerrar(todo, salida_real=True)


def test_tooltip_dice_el_microfono_en_claro():
    from services.jarvis_bandeja import tooltip_bandeja
    assert 'micrófono activo' in tooltip_bandeja('escuchando')
    assert 'micrófono pausado' in tooltip_bandeja('pausado')
    assert 'no está escuchando' in tooltip_bandeja('pausado')
    assert 'parado' in tooltip_bandeja('parado')
    # Estado desconocido: nunca dice que escucha.
    desconocido = tooltip_bandeja('lo-que-sea')
    assert 'activo' not in desconocido
    assert tooltip_bandeja('escuchando', 'friday').startswith('Friday')
    assert tooltip_bandeja('escuchando', 'compa').startswith('Compa')


def test_pausa_total_sin_falsos_positivos():
    from services.jarvis_bandeja import pausa_total_orden
    assert pausa_total_orden('Pausa Jarvis')
    assert pausa_total_orden('Mateo, silencio total')
    assert pausa_total_orden('silencio total por favor')
    assert pausa_total_orden('¡Jarvis, pausa total!')
    # Controles negativos: frases parecidas no pausan nada.
    assert not pausa_total_orden('pausa la música, Jarvis')
    assert not pausa_total_orden('Jarvis, pon pausa en el video')
    assert not pausa_total_orden('no pausa Jarvis')
    assert not pausa_total_orden('qué silencio hay hoy')
    assert not pausa_total_orden('')
    assert not pausa_total_orden(None)


# ------------------------------------------------------------ identidad
def _escribir_wav(ruta, frecuencia, segundos=0.9, rate=16000):
    """Voz sintética: armónicos con envolvente, como una vocal
    sostenida. Distinta frecuencia fundamental = otra «voz»."""
    muestras = []
    total = int(segundos * rate)
    for i in range(total):
        t = i / rate
        envolvente = min(1.0, i / (0.08 * rate),
                         (total - i) / (0.08 * rate))
        valor = (math.sin(2 * math.pi * frecuencia * t)
                 + 0.6 * math.sin(2 * math.pi * frecuencia * 2 * t)
                 + 0.35 * math.sin(2 * math.pi * frecuencia * 3 * t)
                 + 0.2 * math.sin(2 * math.pi * frecuencia * 5 * t))
        muestras.append(int(9000 * envolvente * valor))
    with wave.open(str(ruta), 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(struct.pack(f'<{len(muestras)}h', *muestras))
    return ruta


def test_voz_propia_coincide_y_ajena_no(tmp_path):
    from services.jarvis_identidad import PerfilVoz
    perfil = PerfilVoz(tmp_path / 'voz.json')
    # Sin perfil: nadie coincide, ni con audio válido.
    propia = _escribir_wav(tmp_path / 'propia.wav', 121)
    resultado = perfil.verificar_wav(propia)
    assert not resultado['coincide'] and resultado['motivo']

    entrenamiento = [_escribir_wav(tmp_path / f'e{i}.wav', f)
                     for i, f in enumerate((118, 122, 120))]
    resultado = perfil.entrenar_desde_wavs(entrenamiento)
    assert resultado['ok'], resultado
    assert perfil.estado()['entrenado']

    assert perfil.verificar_wav(propia)['coincide']
    # Control negativo: otra voz (fundamental muy distinta).
    ajena = _escribir_wav(tmp_path / 'ajena.wav', 265)
    resultado = perfil.verificar_wav(ajena)
    assert not resultado['coincide']
    assert resultado['distancia'] > resultado['umbral']
    # Audio inválido: False con motivo, nunca True.
    roto = tmp_path / 'roto.wav'
    roto.write_bytes(b'esto no es un wav')
    assert not perfil.verificar_wav(roto)['coincide']
    assert not perfil.verificar_wav(
        tmp_path / 'no-existe.wav')['coincide']


def test_voz_pocas_muestras_no_entrena(tmp_path):
    from services.jarvis_identidad import PerfilVoz
    perfil = PerfilVoz(tmp_path / 'voz.json')
    una = _escribir_wav(tmp_path / 'una.wav', 120)
    resultado = perfil.entrenar_desde_wavs([una, una])
    assert not resultado['ok']
    assert not (tmp_path / 'voz.json').exists()
    assert not perfil.estado()['entrenado']


def test_embeddings_propios_coinciden_y_lejanos_no(tmp_path):
    from services.jarvis_identidad import PerfilVoz
    perfil = PerfilVoz(tmp_path / 'voz.json')
    assert not perfil.verificar_embedding([1.0, 0.0, 0.0])['coincide']
    resultado = perfil.entrenar_desde_embeddings([
        [1.0, 0.02, -0.01], [0.98, -0.01, 0.02], [1.01, 0.0, 0.0]])
    assert resultado['ok'], resultado
    assert perfil.verificar_embedding([0.99, 0.01, 0.01])['coincide']
    # Control negativo: embedding lejano y dimensión distinta.
    assert not perfil.verificar_embedding(
        [0.0, 1.0, 0.0])['coincide']
    assert not perfil.verificar_embedding([1.0, 0.0])['coincide']
    assert not perfil.verificar_embedding(None)['coincide']
    # La plantilla persiste y se recarga en otra instancia.
    recargado = PerfilVoz(tmp_path / 'voz.json')
    assert recargado.estado()['entrenado']
    assert recargado.verificar_embedding(
        [1.0, 0.0, 0.0])['coincide']


def test_borrar_voz_elimina_plantilla(tmp_path):
    from services.jarvis_identidad import PerfilVoz
    ruta = tmp_path / 'voz.json'
    perfil = PerfilVoz(ruta)
    perfil.entrenar_desde_embeddings(
        [[1.0, 0.0], [1.01, 0.01], [0.99, -0.01]])
    assert ruta.exists()
    assert perfil.borrar()['ok']
    assert not ruta.exists()
    assert not perfil.estado()['entrenado']
    assert not perfil.verificar_embedding([1.0, 0.0])['coincide']


# Cara sintética: ojos, nariz, boca, contorno (10 puntos).
_CARA = [(0.35, 0.40), (0.65, 0.40), (0.50, 0.55), (0.40, 0.75),
         (0.60, 0.75), (0.50, 0.15), (0.50, 0.92), (0.22, 0.55),
         (0.78, 0.55), (0.50, 0.68)]
# Otra cara: ojos más juntos, boca más baja, contorno estrecho.
_OTRA_CARA = [(0.44, 0.42), (0.56, 0.42), (0.50, 0.58),
              (0.44, 0.84), (0.56, 0.84), (0.50, 0.10),
              (0.50, 0.97), (0.34, 0.55), (0.66, 0.55),
              (0.50, 0.72)]


def test_cara_propia_coincide_ajena_y_sin_plantilla_no(tmp_path):
    from services.jarvis_identidad import PerfilFacial
    perfil = PerfilFacial(tmp_path / 'cara.json')
    # Sin plantilla: ni la propia cara coincide.
    assert not perfil.verificar_landmarks(_CARA)['coincide']
    assert perfil.guardar_plantilla(_CARA)['ok']
    assert perfil.estado()['entrenado']
    # La misma cara trasladada, escalada y con ruido leve coincide
    # (la normalización quita centro y escala).
    movida = [(x * 1.7 + 0.3, y * 1.7 - 0.1) for x, y in _CARA]
    assert perfil.verificar_landmarks(movida)['coincide']
    # Controles negativos: otra cara y otro número de puntos.
    resultado = perfil.verificar_landmarks(_OTRA_CARA)
    assert not resultado['coincide']
    assert resultado['distancia'] > resultado['umbral']
    assert not perfil.verificar_landmarks(_CARA[:5])['coincide']
    assert not perfil.verificar_landmarks(None)['coincide']
    # Dicts {x, y} también valen (formato de la UI).
    dicts = [{'x': x, 'y': y} for x, y in _CARA]
    assert perfil.verificar_landmarks(dicts)['coincide']


def test_borrar_cara_elimina_plantilla(tmp_path):
    from services.jarvis_identidad import PerfilFacial
    ruta = tmp_path / 'cara.json'
    perfil = PerfilFacial(ruta)
    assert perfil.guardar_plantilla(_CARA)['ok']
    assert ruta.exists()
    assert perfil.borrar()['ok']
    assert not ruta.exists()
    assert not perfil.verificar_landmarks(_CARA)['coincide']
    # Landmarks degenerados no guardan plantilla falsa.
    assert not perfil.guardar_plantilla(
        [(0.5, 0.5)] * 10)['ok']
    assert not ruta.exists()


def test_extraer_landmarks_sin_libreria_ni_frame_no_finge():
    from services.jarvis_identidad import extraer_landmarks_faciales
    resultado = extraer_landmarks_faciales(None)
    assert not resultado['ok'] and resultado['landmarks'] is None

    class MediaPipeFalso:
        class solutions:
            class face_mesh:
                class FaceMesh:
                    def __init__(self, **kwargs):
                        pass

                    def process(self, frame):
                        class Punto:
                            def __init__(self, x, y):
                                self.x, self.y = x, y

                        class Cara:
                            landmark = [Punto(x, y)
                                        for x, y in _CARA]

                        class Resultado:
                            multi_face_landmarks = [Cara()]

                        return Resultado()

                    def close(self):
                        pass

    resultado = extraer_landmarks_faciales(
        object(), mediapipe_mod=MediaPipeFalso)
    assert resultado['ok']
    assert resultado['landmarks'] == _CARA


def test_solo_mi_voz_bloquea_ajena_y_permite_propia():
    from services.jarvis_identidad import puede_ejecutar_sensible
    encendido = {'jarvis_solo_mi_voz': True}
    propia = {'coincide': True}
    ajena = {'coincide': False}
    # Voz propia: permitido, pero la confirmación sigue haciendo
    # falta (la identidad no la sustituye).
    resultado = puede_ejecutar_sensible(encendido, propia)
    assert resultado['permitido']
    assert resultado['requiere_confirmacion']
    # Voz ajena: bloqueado aunque la cara coincida (la cara solo
    # suma, no desbloquea).
    resultado = puede_ejecutar_sensible(encendido, ajena, propia)
    assert not resultado['permitido']
    # Sin verificación de voz: bloqueado.
    assert not puede_ejecutar_sensible(encendido)['permitido']
    # Apagado: la identidad no bloquea, confirmación aparte.
    resultado = puede_ejecutar_sensible(
        {'jarvis_solo_mi_voz': False}, ajena)
    assert resultado['permitido']
    assert resultado['requiere_confirmacion']
    assert puede_ejecutar_sensible({}, ajena)['permitido']
