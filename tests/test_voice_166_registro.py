"""Registro de instalación endurecido + instalación transaccional de Whisper — [1.6.6 agente A].

Hallazgo 1 (MEDIA, REAL, verificado contra `services/voice.py:362-381`
de la 1.6.5): `_guardar_registro_instalacion()` usaba un temporal
predecible (`install-records.json.tmp`) —dos guardados simultáneos
compartían temporal y podían pisarse— y `_restringir_permisos()` usaba
`os.chmod()`, que en Windows no restringe como en POSIX. Tampoco había
ninguna sincronización: `registrar_instalacion()` hacía
lectura-modificación-escritura sin lock y dos instalaciones simultáneas
podían perder entradas (la última en guardar ganaba).

Arreglo: temporal único con `tempfile.mkstemp()` (nombre aleatorio,
O_EXCL, mismo directorio) + `os.replace`; `threading.RLock` global para
hilos del mismo proceso y candado de archivo best-effort
(`fcntl.flock` / `msvcrt.locking`, sin bloquear) para procesos
distintos; en Windows ACL restrictiva vía `ctypes` (solo usuario actual
+ SYSTEM + Administradores, DACL protegida sin herencia), verificada
releyendo la DACL, con fail-closed: si no se puede aplicar o verificar,
el registro queda marcado con `acl_protected` False y se lee como no
confiable. En POSIX se comprueban los permisos efectivos del archivo y
su directorio en cada lectura. El registro NO se presenta como
protegido frente a un atacante con los mismos privilegios que el
usuario (ver el encabezado de `services/voice.py` y el README).

Hallazgo 4 (observación C, REAL, verificado contra
`services/voice.py:680-706` de la 1.6.5): `install_voice_binary()`
copiaba el exe al destino con `shutil.copy2()` directamente, sin
staging ni rollback; Piper sí tenía sustitución transaccional.

Arreglo: el exe y su sidecar `.sha256` se preparan en un staging
hermano del destino (mismo volumen) y se mueven con
`_atomic_replace_files()` (mismo patrón que Piper, con respaldos de
nombre único); si el reemplazo falla, la versión anterior se restaura
y el registro NO se toca —solo se registra tras un reemplazo exitoso.

Hallazgo 5 (BAJA, VERIFICADO, sin arreglo): el registro no es una
firma criptográfica y nada lo presenta como tal. Revisado el 2026-12-03:
`ui/react/src/pages/Settings.jsx` —las insignias de integridad dicen
«Sin verificar» por defecto y las de cambios dicen «Sin cambios» /
«Sin registro» / «¡Cambió!», con el comentario expreso de que «Sin
cambios» NO es una verificación contra el fabricante—;
`ui/react/src/pages/Models.jsx` —la sección de voz no muestra ninguna
afirmación de integridad—; `services/piper_tts.py` y
`services/voice.py` —las notas dicen «Sin SHA-256 publicado por el
origen» y «solo se comprueba que no haya cambiado desde su
instalación»—; `README.md` —«registro de instalación con SHA-256 real
y detección de cambios», sin hablar de firma—. No se cambió ningún
texto de UI: ya estaba bien. (La única documentación añadida es la del
límite honesto en el encabezado de `services/voice.py` y una frase en
el README, ambas parte del hallazgo 1.)

Todo con mocks: no se descarga nada ni se ejecuta whisper.cpp. La rama
Windows de la ACL no se puede probar en este Linux: lo que se prueba
aquí es el cableado fail-closed (flag en el payload + lectura como no
confiable) con las funciones de ACL simuladas.
"""
import hashlib
import io
import json
import os
import shutil
import stat
import tempfile
import threading
import zipfile
from pathlib import Path

import pytest

import services.voice as voice
from services.downloader import Installer
from services.voice import (
    VOICE_MODELS,
    _sha256_file,
    install_voice_binary,
    voice_status,
)


@pytest.fixture(autouse=True)
def _limpiar_voz_y_registro():
    """Cada test empieza sin modelo ni binario ni registro: las pruebas
    comparten el `MATEO_HOME` temporal de `conftest.py`."""
    shutil.rmtree(voice.VOICE_DIR, ignore_errors=True)
    for name in voice.WHISPER_BIN_NAMES:
        (voice.USER_RUNTIME / name).unlink(missing_ok=True)
        (voice.USER_RUNTIME / (name + '.sha256')).unlink(missing_ok=True)
    for resto in voice.USER_RUNTIME.glob('concurrente-*.bin'):
        resto.unlink(missing_ok=True)
    for resto in voice.USER_RUNTIME.glob('whisper-cli.exe.bak-*'):
        resto.unlink(missing_ok=True)
    for resto in voice.USER_RUNTIME.glob('whisper-stage-*'):
        shutil.rmtree(resto, ignore_errors=True)
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)
    (voice.INTEGRITY_REGISTRY_DIR / 'install-records.lock').unlink(missing_ok=True)
    yield
    shutil.rmtree(voice.VOICE_DIR, ignore_errors=True)
    for name in voice.WHISPER_BIN_NAMES:
        (voice.USER_RUNTIME / name).unlink(missing_ok=True)
        (voice.USER_RUNTIME / (name + '.sha256')).unlink(missing_ok=True)
    for resto in voice.USER_RUNTIME.glob('concurrente-*.bin'):
        resto.unlink(missing_ok=True)
    for resto in voice.USER_RUNTIME.glob('whisper-cli.exe.bak-*'):
        resto.unlink(missing_ok=True)
    for resto in voice.USER_RUNTIME.glob('whisper-stage-*'):
        shutil.rmtree(resto, ignore_errors=True)
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)
    (voice.INTEGRITY_REGISTRY_DIR / 'install-records.lock').unlink(missing_ok=True)


def _fake_model(monkeypatch, content=b'x' * 8):
    monkeypatch.setitem(VOICE_MODELS['tiny'], 'min_bytes', 4)
    target = voice.voice_model_path('tiny')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def _fake_binary(name='whisper-cli.exe', content=b'MZ'):
    target = voice.USER_RUNTIME / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


# --------------------------------------- hallazgo 1: temporal único
def test_temporales_de_guardado_son_unicos_y_no_quedan_restros(monkeypatch):
    # Antes el temporal era siempre `install-records.json.tmp`: dos
    # guardados simultáneos compartían archivo y se pisaban.
    nombres = []
    real_mkstemp = tempfile.mkstemp

    def _registra_nombre(*args, **kwargs):
        fd, nombre = real_mkstemp(*args, **kwargs)
        nombres.append(nombre)
        return fd, nombre

    monkeypatch.setattr(tempfile, 'mkstemp', _registra_nombre)
    primero = _fake_binary('a.bin', b'a' * 4)
    segundo = _fake_binary('b.bin', b'b' * 4)
    assert voice.registrar_instalacion('clave-a', primero)
    assert voice.registrar_instalacion('clave-b', segundo)
    assert len(nombres) == 2
    assert len(set(nombres)) == 2
    assert not any(n.endswith('install-records.json.tmp') for n in nombres)
    # Ningún temporal abandonado en la carpeta del registro.
    assert not any(Path(n).exists() for n in nombres)
    assert not [p for p in voice.INTEGRITY_REGISTRY_DIR.iterdir()
                if p.suffix == '.tmp']
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert set(entries) == {'clave-a', 'clave-b'}


# --------------------------- hallazgo 1: guardados concurrentes
def test_guardados_concurrentes_no_pierden_entradas():
    # Regresión del hallazgo: sin lock, la lectura-modificación-
    # escritura de `registrar_instalacion` perdía entradas cuando dos
    # instalaciones corrían a la vez (la última en guardar ganaba).
    archivos = []
    for i in range(8):
        ruta = _fake_binary(f'concurrente-{i}.bin', bytes([65 + i]) * 16)
        archivos.append(ruta)
    errores = []

    def _registrar(i, ruta):
        try:
            assert voice.registrar_instalacion(f'clave-{i}', ruta)
        except Exception as exc:  # noqa: BLE001 - se recoge para el assert
            errores.append(exc)

    hilos = [threading.Thread(target=_registrar, args=(i, ruta))
             for i, ruta in enumerate(archivos)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert not errores
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert len(entries) == 8
    for i, ruta in enumerate(archivos):
        assert entries[f'clave-{i}']['sha256'] == _sha256_file(ruta)
    # Sin temporales abandonados: solo el registro y su candado.
    assert {p.name for p in voice.INTEGRITY_REGISTRY_DIR.iterdir()} == {
        'install-records.json', 'install-records.lock'}


# --------------------------- hallazgo 1: permisos efectivos (POSIX)
@pytest.mark.skipif(os.name == 'nt', reason='Los permisos POSIX no aplican en Windows')
def test_registro_con_permisos_restringidos_y_verificados_en_lectura():
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target)
    assert stat.S_IMODE(voice.INTEGRITY_REGISTRY_PATH.stat().st_mode) == 0o600
    assert stat.S_IMODE(voice.INTEGRITY_REGISTRY_DIR.stat().st_mode) == 0o700
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert 'whisper-engine' in entries


@pytest.mark.skipif(os.name == 'nt', reason='Los permisos POSIX no aplican en Windows')
def test_permisos_aflojados_despues_hacen_no_confiable_el_registro():
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target)
    assert voice._cargar_registro_instalacion()[1] is True
    # Alguien (o un backup, o un antivirus) afloja el archivo: el
    # registro deja de ser confiable aunque el checksum siga cuadrando.
    os.chmod(voice.INTEGRITY_REGISTRY_PATH, 0o644)
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is False
    assert entries == {}
    # Al restaurar los permisos vuelve a ser confiable: el contenido no
    # se tocó, solo sus permisos.
    os.chmod(voice.INTEGRITY_REGISTRY_PATH, 0o600)
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert 'whisper-engine' in entries
    # Lo mismo con el directorio.
    os.chmod(voice.INTEGRITY_REGISTRY_DIR, 0o755)
    assert voice._cargar_registro_instalacion()[1] is False
    os.chmod(voice.INTEGRITY_REGISTRY_DIR, 0o700)
    assert voice._cargar_registro_instalacion()[1] is True


def test_registro_legacy_1_6_5_sin_flag_sigue_valiendo_en_posix():
    # Compatibilidad hacia atrás: un registro escrito por la 1.6.5 (sin
    # `acl_protected`, checksum solo sobre version + entries) se sigue
    # aceptando en POSIX si sus permisos efectivos son restrictivos.
    if os.name == 'nt':
        pytest.skip('El registro legacy sin flag no es confiable en Windows')
    target = _fake_binary()
    entries = {'whisper-engine': {
        'path': str(target.resolve()),
        'sha256': _sha256_file(target),
        'size': target.stat().st_size,
        'recorded_at': '2026-12-03T00:00:00Z'}}
    payload = {'version': 1, 'entries': entries}
    data = dict(payload)
    data['checksum'] = voice._checksum_registro(payload)
    voice.INTEGRITY_REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    voice.INTEGRITY_REGISTRY_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
        encoding='utf-8')
    os.chmod(voice.INTEGRITY_REGISTRY_PATH, 0o600)
    os.chmod(voice.INTEGRITY_REGISTRY_DIR, 0o700)
    leidas, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert leidas['whisper-engine']['sha256'] == _sha256_file(target)


def test_flag_acl_con_tipo_invalido_no_es_confiable():
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target)
    data = json.loads(voice.INTEGRITY_REGISTRY_PATH.read_text(encoding='utf-8'))
    data['acl_protected'] = 'si'  # tiene que ser booleano, no texto
    data['checksum'] = voice._checksum_registro(
        {'version': 1, 'entries': data['entries'],
         'acl_protected': data['acl_protected']})
    voice.INTEGRITY_REGISTRY_PATH.write_text(json.dumps(data), encoding='utf-8')
    assert voice._cargar_registro_instalacion()[1] is False


# ----------------- hallazgo 1: fail-closed de la ACL (Windows simulado)
# La rama Windows de la ACL no se puede probar en este Linux: lo que se
# prueba aquí es el cableado fail-closed con las funciones de protección
# simuladas. `os.name` NO se simula para el guardado: en Linux, ponerlo
# en 'nt' hace que `pathlib.Path` construya rutas Windows y rompa hasta
# `mkstemp` (en un Windows real `Path` ya es Windows y todo es
# consistente). La puerta Windows del flag (`_cargar` con `os.name`
# 'nt') sí se prueba, solo alrededor de la llamada a `_cargar`, que no
# construye ningún `Path` nuevo.
def test_sin_proteccion_verificada_el_registro_queda_marcado_no_confiable(monkeypatch):
    # Si la protección no se puede aplicar ni verificar, el guardado
    # marca el registro con `acl_protected` False y devuelve False: el
    # registro queda, pero ningún lector debe fiarse de él.
    monkeypatch.setattr(voice, '_proteger_ruta_registro',
                        lambda ruta, modo: False)
    monkeypatch.setattr(voice, '_ruta_registro_protegida',
                        lambda archivo, directorio: False)
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target) is False
    data = json.loads(voice.INTEGRITY_REGISTRY_PATH.read_text(encoding='utf-8'))
    assert data['acl_protected'] is False
    # En Windows el flag manda: sin protección verificada, el registro
    # no es confiable (la puerta se prueba solo alrededor de `_cargar`,
    # que no construye `Path` nuevos; ver el comentario del bloque).
    # [1.6.9] La lectura en Windows va por `_RealWin32`: en este Linux
    # se inyecta el `_FakeWin32` (DACL simulada restrictiva) para que
    # la lectura llegue hasta la puerta del flag y sea ella la que
    # rechace, no un fallo de la API.
    monkeypatch.setattr(voice, '_RealWin32', lambda: voice._FakeWin32())
    monkeypatch.setattr(os, 'name', 'nt')
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is False
    assert entries == {}
    monkeypatch.undo()
    # En POSIX mandan los permisos efectivos por `stat`, no el flag: el
    # temporal de `mkstemp` queda a 0600 y el directorio ya estaba a
    # 0700, así que aquí el registro sí es confiable. El caso POSIX de
    # "permisos aflojados después" está en
    # `test_permisos_aflojados_despues_hacen_no_confiable_el_registro`.


def test_flag_falso_no_es_confiable_en_windows_aunque_en_posix_si(monkeypatch):
    # El flag registra si la protección se VERIFICÓ al guardar. Si el
    # archivo quedó sin verificar (p. ej. la ACL de Windows falló) pero
    # sus permisos efectivos son restrictivos, POSIX se fía del stat y
    # Windows no se fía del flag: en Windows solo vale `acl_protected`
    # True, porque allí no hay stat que comprobar.
    real_restringir = voice._restringir_permisos

    def _protege_sin_archivo(ruta, modo):
        # El directorio sí se protege de verdad; el temporal del archivo
        # no se verifica: el flag tiene que quedar en False aunque el
        # archivo (0600 por `mkstemp`) esté bien.
        if str(ruta).endswith('.tmp'):
            return False
        return real_restringir(ruta, modo)

    monkeypatch.setattr(voice, '_proteger_ruta_registro',
                        _protege_sin_archivo)
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target) is True
    data = json.loads(voice.INTEGRITY_REGISTRY_PATH.read_text(encoding='utf-8'))
    assert data['acl_protected'] is False
    # En POSIX los permisos efectivos mandan: el archivo está a 0600 y
    # el directorio a 0700, así que es confiable.
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert 'whisper-engine' in entries
    # En Windows manda el flag: sin ACL verificada, no es confiable.
    # [1.6.9] La lectura en Windows va por `_RealWin32`: se inyecta el
    # `_FakeWin32` para que la lectura llegue hasta la puerta del flag.
    monkeypatch.setattr(voice, '_RealWin32', lambda: voice._FakeWin32())
    monkeypatch.setattr(os, 'name', 'nt')
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is False
    assert entries == {}
    monkeypatch.undo()
    # Y con el flag en True, Windows sí confía (mismo archivo, flag
    # reescrito con su checksum recalculado, como haría un guardado
    # con la ACL verificada).
    data['acl_protected'] = True
    data['checksum'] = voice._checksum_registro(
        {'version': 1, 'entries': data['entries'], 'acl_protected': True})
    voice.INTEGRITY_REGISTRY_PATH.write_text(json.dumps(data), encoding='utf-8')
    # [1.6.7 agente 2, A-03] La lectura en Windows ya no mira solo el
    # flag: relee la DACL real del archivo y del directorio. [1.6.9]
    # Esa relectura ya no va por `_verificar_acl_restrictiva_windows`
    # (por ruta) sino sobre el identificador abierto, así que la
    # simulación inyecta el `_FakeWin32` (DACL simulada restrictiva)
    # en lugar del `_RealWin32`.
    monkeypatch.setattr(voice, '_RealWin32', lambda: voice._FakeWin32())
    monkeypatch.setattr(os, 'name', 'nt')
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert 'whisper-engine' in entries


def test_con_proteccion_verificada_el_flag_queda_en_true(monkeypatch):
    monkeypatch.setattr(voice, '_proteger_ruta_registro',
                        lambda ruta, modo: True)
    monkeypatch.setattr(voice, '_ruta_registro_protegida',
                        lambda archivo, directorio: True)
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target) is True
    data = json.loads(voice.INTEGRITY_REGISTRY_PATH.read_text(encoding='utf-8'))
    assert data['acl_protected'] is True
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert entries['whisper-engine']['sha256'] == _sha256_file(target)


# --------------------------------------- tamper sigue funcionando
def test_tamper_sigue_funcionando_tras_el_endurecimiento(monkeypatch):
    target = _fake_model(monkeypatch)
    monkeypatch.setitem(VOICE_MODELS['tiny'], 'sha256', _sha256_file(target))
    binary = _fake_binary()
    assert voice.registrar_instalacion('whisper-model-tiny', target)
    assert voice.registrar_instalacion('whisper-engine', binary)
    estado = voice_status()
    assert estado['tamper_model'] == 'verified'
    assert estado['tamper_binary'] == 'verified'
    assert estado['sha256_verified'] is True
    binary.write_bytes(b'MZ-modificado')
    estado = voice_status()
    assert estado['tamper_binary'] == 'mismatch'
    assert estado['sha256_verified'] is False
    assert 'cambió desde su instalación' in estado['integrity_note']


def test_registro_corrupto_sigue_siendo_no_confiable(monkeypatch):
    _fake_model(monkeypatch)
    binary = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', binary)
    voice.INTEGRITY_REGISTRY_PATH.write_text('{esto no es json', encoding='utf-8')
    estado = voice_status()
    assert estado['registry_trusted'] is False
    assert estado['tamper_binary'] == 'unverified'


# --------------------------------------- hallazgo 4: instalación de Whisper
def _preparar_instalacion_falsa(monkeypatch, contenido_exe=b'MZ-nuevo'):
    """Mocks para `install_voice_binary` (igual que en 1.6.5): el zip es
    real (zipfile) con el exe falso dentro; no se descarga nada."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('whisper-cli.exe', contenido_exe)
    datos = buffer.getvalue()
    digest = hashlib.sha256(datos).hexdigest()

    class Respuesta:
        # `requests.Response` es gestor de contexto: `_find_whisper_assets`
        # la abre con `with` (stream + cierre garantizado).
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def raise_for_status(self):
            return None

        headers = {}

        def iter_content(self, chunk_size=65536):
            import json as _json
            yield _json.dumps(self.json()).encode('utf-8')

        def json(self):
            return [{'assets': [{'name': 'whisper-bin-x64.zip',
                                 'browser_download_url': 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip',
                                 'size': len(datos),
                                 'digest': 'sha256:' + digest}]}]

    def descarga_falsa(self, url, target, label, expected_sha256=None):
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(datos)
        return Path(target)

    monkeypatch.setattr(voice.requests, 'get', lambda *a, **k: Respuesta())
    monkeypatch.setattr(Installer, '_download', descarga_falsa)
    return digest


def _instalar_viejo():
    """Una instalación anterior: exe + sidecar + registro con su hash."""
    viejo = _fake_binary(content=b'MZ-viejo')
    sidecar = viejo.with_name('whisper-cli.exe.sha256')
    sidecar.write_text('hash-viejo-del-zip  whisper-bin-x64.zip\n',
                       encoding='utf-8')
    assert voice.registrar_instalacion('whisper-engine', viejo)
    return viejo, sidecar


def test_install_voice_binary_sobre_anterior_actualiza_todo(monkeypatch):
    viejo, sidecar_viejo = _instalar_viejo()
    hash_viejo = _sha256_file(viejo)
    sidecar_viejo_txt = sidecar_viejo.read_text(encoding='utf-8')
    _preparar_instalacion_falsa(monkeypatch, contenido_exe=b'MZ-nuevo')
    target = install_voice_binary()
    assert target.is_file()
    assert target.read_bytes() == b'MZ-nuevo'
    # El sidecar es el nuevo (hash del zip nuevo), no el viejo: el
    # viejo se capturó ANTES de instalar, porque es la misma ruta.
    nuevo_sidecar = target.with_name('whisper-cli.exe.sha256')
    assert nuevo_sidecar.read_text(encoding='utf-8') != sidecar_viejo_txt
    assert 'whisper-bin-x64.zip' in nuevo_sidecar.read_text(encoding='utf-8')
    # El registro apunta al exe nuevo, no al viejo.
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert entries['whisper-engine']['sha256'] == _sha256_file(target)
    assert entries['whisper-engine']['sha256'] != hash_viejo
    assert voice_status()['tamper_binary'] == 'verified'
    # Sin respaldos ni stagings abandonados en el runtime.
    assert not list(voice.USER_RUNTIME.glob('whisper-cli.exe.bak-*'))
    assert not list(voice.USER_RUNTIME.glob('whisper-stage-*'))


def test_install_voice_binary_rollback_si_falla_el_reemplazo(monkeypatch):
    viejo, sidecar_viejo = _instalar_viejo()
    hash_viejo = _sha256_file(viejo)
    sidecar_viejo_txt = sidecar_viejo.read_text(encoding='utf-8')
    _preparar_instalacion_falsa(monkeypatch, contenido_exe=b'MZ-nuevo')
    real_replace = os.replace

    def _falla_al_instalar(src, dst):
        # Falla justo el reemplazo del exe en staging por el destino:
        # el respaldo ya se hizo y el rollback tiene que restaurar.
        if (Path(src).name == 'whisper-cli.exe'
                and Path(src).parent.name.startswith('whisper-stage-')
                and Path(dst) == viejo):
            raise OSError('fallo simulado al instalar el exe')
        return real_replace(src, dst)

    monkeypatch.setattr(os, 'replace', _falla_al_instalar)
    with pytest.raises(OSError, match='fallo simulado'):
        install_voice_binary()
    # La versión anterior sigue intacta: exe, sidecar y registro.
    assert viejo.read_bytes() == b'MZ-viejo'
    assert sidecar_viejo.read_text(encoding='utf-8') == sidecar_viejo_txt
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert entries['whisper-engine']['sha256'] == hash_viejo
    assert voice_status()['tamper_binary'] == 'verified'
    assert not list(voice.USER_RUNTIME.glob('whisper-cli.exe.bak-*'))
    assert not list(voice.USER_RUNTIME.glob('whisper-stage-*'))


def test_install_voice_binary_rollback_si_falla_el_respaldo(monkeypatch):
    viejo, _sidecar = _instalar_viejo()
    _preparar_instalacion_falsa(monkeypatch, contenido_exe=b'MZ-nuevo')
    real_replace = os.replace

    def _falla_al_respaldar(src, dst):
        if (Path(src) == viejo
                and Path(dst).name.startswith('whisper-cli.exe.bak-')):
            raise OSError('fallo simulado al respaldar el exe viejo')
        return real_replace(src, dst)

    monkeypatch.setattr(os, 'replace', _falla_al_respaldar)
    with pytest.raises(OSError, match='fallo simulado'):
        install_voice_binary()
    assert viejo.read_bytes() == b'MZ-viejo'
    entries, _confiable = voice._cargar_registro_instalacion()
    assert entries['whisper-engine']['sha256'] == _sha256_file(viejo)
    assert not list(voice.USER_RUNTIME.glob('whisper-cli.exe.bak-*'))


def test_install_voice_binary_sin_anterior_y_fallo_no_deja_nada(monkeypatch):
    _preparar_instalacion_falsa(monkeypatch, contenido_exe=b'MZ-nuevo')
    real_replace = os.replace

    def _falla_al_instalar(src, dst):
        if (Path(src).name == 'whisper-cli.exe'
                and Path(src).parent.name.startswith('whisper-stage-')):
            raise OSError('fallo simulado al instalar el exe')
        return real_replace(src, dst)

    monkeypatch.setattr(os, 'replace', _falla_al_instalar)
    with pytest.raises(OSError, match='fallo simulado'):
        install_voice_binary()
    # Sin versión anterior no hay nada que restaurar, pero tampoco debe
    # quedar un exe a medias ni un registro de algo que no se instaló.
    assert not (voice.USER_RUNTIME / 'whisper-cli.exe').exists()
    assert not (voice.USER_RUNTIME / 'whisper-cli.exe.sha256').exists()
    entries, _confiable = voice._cargar_registro_instalacion()
    assert 'whisper-engine' not in entries
    assert voice_status()['tamper_binary'] == 'missing'
