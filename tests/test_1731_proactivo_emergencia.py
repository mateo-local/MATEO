"""Backend 1.7.31: Jarvis proactivo y modo emergencia.

Controles negativos incluidos: proactivo apagado no avisa, en
silencio no avisa (ni disco crítico), cooldown evita duplicados
también entre arranques, sin datos no inventa lluvia/examen,
emergencia sin confirmar no borra ni escribe, reparar no toca
archivos fuera de tmp-jarvis ni sigue symlinks, y el índice
corrupto se aparta renombrado, no se borra.
"""
import json
import sqlite3
from datetime import datetime, timedelta

import pytest

AHORA = datetime(2026, 12, 17, 18, 0)  # jueves 18:00, fuera de silencio
MANANA = '2026-12-18'


def _contexto(**extra):
    contexto = {'activo': True}
    contexto.update(extra)
    return contexto


# ---------------------------------------------------------- silencio
def test_silencio_cruza_medianoche():
    from services.jarvis_proactivo import en_horario_silencio
    assert en_horario_silencio(datetime(2026, 12, 17, 23, 0))
    assert en_horario_silencio(datetime(2026, 12, 18, 3, 0))
    assert en_horario_silencio(datetime(2026, 12, 17, 22, 30))
    assert not en_horario_silencio(datetime(2026, 12, 18, 7, 30))
    assert not en_horario_silencio(AHORA)
    # Ventana sin cruce y ventana vacía / desactivada.
    assert en_horario_silencio('13:00', '12:00', '14:00')
    assert not en_horario_silencio('15:00', '12:00', '14:00')
    assert not en_horario_silencio('13:00', '12:00', '12:00')
    assert not en_horario_silencio('03:00', None, None)
    with pytest.raises(ValueError):
        en_horario_silencio('03:00', 'noche', '07:30')


# ---------------------------------------------------------- proactivo
def test_proactivo_apagado_no_avisa():
    from services.jarvis_proactivo import MotorProactivo
    motor = MotorProactivo()
    contexto = _contexto(activo=False, disco_libre_gb=1.0,
                         clima_manana='Lluvia fuerte mañana')
    assert motor.evaluar(contexto, AHORA) == []
    # Sin opt-in explícito tampoco (clave ausente o truthy no basta).
    assert motor.evaluar({'disco_libre_gb': 1.0}, AHORA) == []
    assert motor.evaluar({'activo': 1, 'disco_libre_gb': 1.0},
                         AHORA) == []
    assert motor.evaluar(None, AHORA) == []


def test_proactivo_en_silencio_no_avisa_ni_critico():
    from services.jarvis_proactivo import MotorProactivo
    motor = MotorProactivo()
    noche = datetime(2026, 12, 17, 23, 45)
    assert motor.evaluar(_contexto(disco_libre_gb=0.5), noche) == []
    madrugada = datetime(2026, 12, 18, 6, 0)
    assert motor.evaluar(_contexto(disco_libre_gb=0.5),
                         madrugada) == []
    # Ventana mal configurada: fail-closed, no despierta por un typo.
    assert motor.evaluar(
        _contexto(disco_libre_gb=0.5, silencio_inicio='noche'),
        AHORA) == []


def test_proactivo_sin_datos_no_inventa():
    from services.jarvis_proactivo import MotorProactivo
    motor = MotorProactivo()
    assert motor.evaluar(_contexto(), AHORA) == []
    # Sin clima real no hay lluvia; «sin lluvia» tampoco avisa.
    assert motor.evaluar(_contexto(clima_manana=None), AHORA) == []
    assert motor.evaluar(
        _contexto(clima_manana='Despejado, sin lluvia mañana'),
        AHORA) == []
    # Evento de otro día o sin tipo de examen/tarea no avisa.
    assert motor.evaluar(_contexto(eventos_proximos=[
        {'titulo': 'Examen de mates', 'fecha': '2026-12-25',
         'tipo': 'examen'}]), AHORA) == []
    assert motor.evaluar(_contexto(eventos_proximos=[
        {'titulo': 'Cumpleaños', 'fecha': MANANA,
         'tipo': 'fiesta'}]), AHORA) == []
    # Pico de CPU sin sostenido no es aviso.
    assert motor.evaluar(_contexto(cpu_pct=99.0), AHORA) == []
    assert motor.evaluar(
        _contexto(cpu_pct=99.0, muestras_cpu=[99.0, 40.0, 99.0]),
        AHORA) == []


def test_proactivo_avisos_reales_solo_sugerencia():
    from services.jarvis_proactivo import (MotorProactivo,
                                           mensaje_proactivo)
    motor = MotorProactivo()
    avisos = motor.evaluar(_contexto(
        cpu_pct=95.0, sostenido=True,
        disco_libre_gb=5.0,
        eventos_proximos=[{'titulo': 'Matemáticas', 'fecha': MANANA,
                           'tipo': 'examen'},
                          {'titulo': 'Ensayo de historia',
                           'fecha': MANANA, 'tipo': 'tarea'}],
        recordatorios_vencidos=[{'titulo': 'Pagar la luz'}],
        clima_manana='Lluvia moderada por la tarde',
        sugerencia_rutina={'accion': 'abrir Spotify'}), AHORA)
    tipos = {a['tipo'] for a in avisos}
    assert tipos == {'pc_saturada', 'disco_bajo', 'examen_manana',
                     'tarea_manana', 'recordatorio_vencido',
                     'lluvia_manana', 'rutina'}
    assert all(a['solo_sugerencia'] is True for a in avisos)
    assert all(a['mensaje'] for a in avisos)
    disco = next(a for a in avisos if a['tipo'] == 'disco_bajo')
    assert '5.0 GB' in disco['mensaje']
    mensaje = mensaje_proactivo(avisos)
    assert mensaje.startswith(f'Tengo {len(avisos)} avisos:')
    assert mensaje_proactivo([]) == ''


def test_proactivo_sostenido_por_muestras_y_disco_configurable():
    from services.jarvis_proactivo import MotorProactivo
    motor = MotorProactivo()
    avisos = motor.evaluar(_contexto(
        ram_pct=93.0, muestras=[{'ram_pct': 91.0}, {'ram_pct': 92.0},
                                {'ram_pct': 93.0}]), AHORA)
    assert [a['tipo'] for a in avisos] == ['pc_saturada']
    # Umbral de disco configurable por contexto.
    motor2 = MotorProactivo()
    assert motor2.evaluar(
        _contexto(disco_libre_gb=15.0, disco_min_gb=20.0),
        AHORA)[0]['severidad'] == 'aviso'
    assert MotorProactivo().evaluar(
        _contexto(disco_libre_gb=1.0), AHORA)[0]['severidad'] \
        == 'critica'


def test_proactivo_cooldown_evita_duplicados_entre_arranques(tmp_path):
    from services.jarvis_proactivo import MotorProactivo
    ruta = tmp_path / 'proactivo-estado.json'
    contexto = _contexto(disco_libre_gb=5.0)
    motor = MotorProactivo(ruta_estado=ruta, cooldown_segundos=3600)
    assert len(motor.evaluar(contexto, AHORA)) == 1
    assert motor.evaluar(contexto, AHORA) == []
    # Nuevo arranque (otra instancia, mismo JSON): sigue en cooldown.
    motor2 = MotorProactivo(ruta_estado=ruta, cooldown_segundos=3600)
    assert motor2.evaluar(contexto, AHORA + timedelta(minutes=30)) == []
    # Pasado el cooldown vuelve a avisar.
    assert len(motor2.evaluar(
        contexto, AHORA + timedelta(hours=2))) == 1
    estado = json.loads(ruta.read_text(encoding='utf-8'))
    assert 'disco_bajo' in estado['ultimos']


def test_proactivo_estado_corrupto_no_tumba(tmp_path):
    from services.jarvis_proactivo import MotorProactivo
    ruta = tmp_path / 'estado.json'
    ruta.write_text('esto no es json', encoding='utf-8')
    motor = MotorProactivo(ruta_estado=ruta)
    assert len(motor.evaluar(_contexto(disco_libre_gb=5.0),
                             AHORA)) == 1


# ---------------------------------------------------------- emergencia
def _datos(tmp_path, con_tmp=True):
    datos = tmp_path / 'datos'
    datos.mkdir(parents=True)
    if con_tmp:
        (datos / 'tmp-jarvis').mkdir()
    return datos


def test_diagnosticar_sin_inyeccion_no_inventa(tmp_path):
    from services.jarvis_emergencia import diagnosticar
    datos = _datos(tmp_path)
    resultado = diagnosticar(
        datos, comprobaciones={'disco_libre_gb': 100.0})
    assert resultado['ok'] and resultado['problemas'] == []
    # Micrófono/modelo/librerías: sin comprobar, no «funcionan».
    assert {'microfono', 'modelo', 'librerias_opcionales'} \
        <= set(resultado['sin_comprobar'])


def test_diagnosticar_problemas_reales(tmp_path):
    from services.jarvis_emergencia import diagnosticar
    datos = _datos(tmp_path)
    (datos / 'tmp-jarvis' / 'viejo.tmp').write_bytes(b'x' * 2048)
    (datos / 'documentos-personales.db').write_bytes(b'no es sqlite')
    resultado = diagnosticar(datos, comprobaciones={
        'disco_libre_gb': 3.0, 'microfono': False, 'modelo': True,
        'librerias_faltantes': ['mediapipe']})
    tipos = {p['tipo']: p for p in resultado['problemas']}
    assert not resultado['ok']
    assert tipos['disco_bajo']['reparable_seguro'] is False
    assert tipos['indice_documentos_corrupto']['reparable_seguro']
    assert tipos['temporales_acumulados']['reparable_seguro']
    assert tipos['microfono_no_disponible']['reparable_seguro'] \
        is False
    assert 'librerias_opcionales_faltantes' in tipos
    assert 'modelo_no_disponible' not in tipos
    # Índice SQLite válido no es problema.
    datos2 = _datos(tmp_path / 'otro')
    with sqlite3.connect(datos2 / 'documentos-personales.db') as db:
        db.execute('CREATE TABLE t (x INTEGER)')
    resultado2 = diagnosticar(
        datos2, comprobaciones={'disco_libre_gb': 100.0})
    assert resultado2['ok']


def test_emergencia_sin_confirmar_no_borra_ni_escribe(tmp_path):
    from services.jarvis_emergencia import reparar_seguro
    datos = _datos(tmp_path)
    temporal = datos / 'tmp-jarvis' / 'viejo.tmp'
    temporal.write_bytes(b'x')
    indice = datos / 'documentos-personales.db'
    indice.write_bytes(b'corrupto')
    registro = tmp_path / 'registro.jsonl'
    resultado = reparar_seguro(
        datos, confirmar=False, registro=registro,
        comprobaciones={'disco_libre_gb': 100.0})
    assert resultado['confirmado'] is False
    assert resultado['acciones'] == []
    assert {p['tipo'] for p in resultado['propuestas']} == {
        'temporales_acumulados', 'indice_documentos_corrupto'}
    assert temporal.exists() and indice.exists()
    assert not registro.exists()


def test_reparar_solo_tmp_propio_y_aparta_indice(tmp_path):
    from services.jarvis_emergencia import reparar_seguro
    datos = _datos(tmp_path)
    (datos / 'tmp-jarvis' / 'viejo.tmp').write_bytes(b'x')
    sub = datos / 'tmp-jarvis' / 'sub'
    sub.mkdir()
    (sub / 'otro.tmp').write_bytes(b'y')
    indice = datos / 'documentos-personales.db'
    indice.write_bytes(b'corrupto pero mio')
    # Archivos que NO se tocan: ajeno en datos y fuera de datos.
    ajeno = datos / 'conversaciones.db'
    ajeno.write_bytes(b'intacto')
    externo = tmp_path / 'externo.txt'
    externo.write_text('intacto', encoding='utf-8')
    registro = tmp_path / 'registro.jsonl'

    resultado = reparar_seguro(
        datos, confirmar=True, registro=registro,
        comprobaciones={'disco_libre_gb': 100.0},
        ahora=datetime(2026, 12, 17, 18, 0, 0))

    assert resultado['ok']
    assert not (datos / 'tmp-jarvis' / 'viejo.tmp').exists()
    assert not sub.exists()
    assert (datos / 'tmp-jarvis').is_dir()
    # El índice se apartó con fecha, no se borró: contenido intacto.
    assert not indice.exists()
    apartados = list(datos.glob('documentos-personales.db.corrupto-*'))
    assert len(apartados) == 1
    assert apartados[0].read_bytes() == b'corrupto pero mio'
    assert '20261217-180000' in apartados[0].name
    assert ajeno.read_bytes() == b'intacto'
    assert externo.read_text(encoding='utf-8') == 'intacto'
    acciones = {a['accion'] for a in resultado['acciones']}
    assert acciones == {'borrar_temporales',
                        'apartar_indice_corrupto'}
    lineas = [json.loads(l) for l in
              registro.read_text(encoding='utf-8').splitlines()]
    assert {l['accion'] for l in lineas} == acciones


def test_reparar_no_sigue_symlinks(tmp_path):
    from services.jarvis_emergencia import reparar_seguro
    datos = _datos(tmp_path)
    externo = tmp_path / 'externo'
    externo.mkdir()
    victima = externo / 'importante.txt'
    victima.write_text('no borrar', encoding='utf-8')
    (datos / 'tmp-jarvis' / 'enlace.txt').symlink_to(victima)
    (datos / 'tmp-jarvis' / 'enlace-carpeta').symlink_to(
        externo, target_is_directory=True)
    (datos / 'tmp-jarvis' / 'propio.tmp').write_bytes(b'x')

    resultado = reparar_seguro(
        datos, confirmar=True,
        comprobaciones={'disco_libre_gb': 100.0})

    assert victima.read_text(encoding='utf-8') == 'no borrar'
    assert not (datos / 'tmp-jarvis' / 'propio.tmp').exists()
    # Los symlinks quedan intactos y anotados como rechazados.
    assert (datos / 'tmp-jarvis' / 'enlace.txt').is_symlink()
    assert (datos / 'tmp-jarvis' / 'enlace-carpeta').is_symlink()
    assert len(resultado['rechazados']) == 2
    assert not resultado['ok']  # quedan los enlaces como problema
    assert {p['tipo'] for p in resultado['problemas_restantes']} \
        == {'temporales_enlace'}


def test_reparar_tmp_enlace_y_datos_enlace_se_rechazan(tmp_path):
    from services.jarvis_emergencia import reparar_seguro
    externo = tmp_path / 'externo'
    externo.mkdir()
    (externo / 'importante.txt').write_text('no borrar',
                                            encoding='utf-8')
    datos = tmp_path / 'datos'
    datos.mkdir()
    (datos / 'tmp-jarvis').symlink_to(externo, target_is_directory=True)
    resultado = reparar_seguro(
        datos, confirmar=True,
        comprobaciones={'disco_libre_gb': 100.0})
    assert (externo / 'importante.txt').exists()
    assert resultado['rechazados']

    enlace_datos = tmp_path / 'datos-enlace'
    enlace_datos.symlink_to(externo, target_is_directory=True)
    resultado2 = reparar_seguro(
        enlace_datos, confirmar=True,
        comprobaciones={'disco_libre_gb': 100.0})
    assert (externo / 'importante.txt').exists()
    assert resultado2['acciones'] == []
    assert resultado2['rechazados']


def test_reparar_recrea_carpetas_propias(tmp_path):
    from services.jarvis_emergencia import (diagnosticar,
                                            explicacion_hablada,
                                            reparar_seguro)
    datos = tmp_path / 'datos'  # no existe todavía
    diagnostico = diagnosticar(
        datos, comprobaciones={'disco_libre_gb': 100.0})
    assert {p['tipo'] for p in diagnostico['problemas']} == {
        'carpeta_datos_faltante'}
    resultado = reparar_seguro(
        datos, confirmar=True,
        comprobaciones={'disco_libre_gb': 100.0})
    assert resultado['ok']
    assert (datos / 'tmp-jarvis').is_dir()
    assert 'Reparé' in explicacion_hablada(resultado)
    assert 'sin comprobar' in explicacion_hablada(
        diagnosticar(datos, comprobaciones={
            'disco_libre_gb': 100.0})).lower()
