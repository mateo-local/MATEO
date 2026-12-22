"""Registro de instalación 1.6.7 — re-auditoría de ChatGPT sobre 1.6.6.

Hallazgos verificados contra el código real y arreglados en
`services/voice.py` (agente 2):

A-03 (ALTA, REAL, verificado contra `services/voice.py:778-783` de la
1.6.6): en Windows `_cargar_registro_instalacion()` solo comprobaba el
flag `acl_protected` guardado en el JSON; `_verificar_acl_restrictiva_
windows()` existía pero NADIE la invocaba al leer. Si alguien aflojaba
la ACL después del guardado, el registro seguía pareciendo confiable.
Arreglo: en cada lectura se relee la DACL real del archivo y del
directorio (`_proteccion_efectiva_registro()`), además del flag; si
alguna comprobación falla, `registry_trusted` es False. El
comportamiento POSIX (0600/0700 por `stat` en cada lectura) no cambia.
La rama Windows real (ctypes) no se puede probar en este Linux: lo que
se prueba es el cableado con la verificación simulada, igual que en
1.6.6.

A-01 (ALTA, REAL, verificado contra `services/voice.py:349-393` de la
1.6.6): el candado entre procesos se tomaba sin bloquear (LOCK_NB /
LK_NBLCK) y, si no se conseguía, la escritura seguía igualmente: dos
procesos simultáneos podían sobrescribir sus entradas. Arreglo: espera
limitada (5 s, reintentos con backoff) y cancelación segura: si el
candado no se consigue, se lanza `RegistroBloqueoError` y la operación
se cancela SIN ESCRIBIR (`registrar_instalacion` /
`_guardar_registro_instalacion` devuelven False). El test de
sensibilidad de 1.6.6 (8 guardados concurrentes) solo cubría hilos del
mismo proceso (el RLock); aquí se añaden 8 PROCESOS reales y el test
de sensibilidad que demuestra que sin candado se pierden entradas.

A-05 (MEDIA, REAL, verificado contra `services/voice.py:1244-1274` de
la 1.6.6): el instalador extraía el ZIP completo pero solo copiaba el
exe al staging y descartaba el resto; las builds actuales de
whisper.cpp para Windows usan DLL dinámicas junto al ejecutable.
Arreglo: se instala TODO lo extraído, conservando las rutas relativas
del ZIP; el exe sigue siendo obligatorio (si no está, error) y las DLL
(y otros ejecutables del paquete) se registran también en el registro
de integridad (`whisper-dll:<ruta>` / `whisper-exe:<ruta>`) y se
reflejan en `voice_status()` (`tamper_dlls`, `ready` y la nota).

A-06 (MEDIA, REAL, verificado contra `services/voice.py:1193-1208` de
la 1.6.6): el rollback silenciaba los errores de recuperación
(`except OSError: pass`) y no verificaba que lo restaurado coincidiera
con el respaldo. Arreglo: de cada respaldo se capturan tamaño y
SHA-256 ANTES de restaurarlo y después se comprueba que el archivo
restaurado existe y coincide; los respaldos que sigan existiendo se
conservan cuando el rollback no se puede confirmar; si alguna
restauración no se verifica, se lanza `RollbackParcialError`
("instalación parcialmente revertida") encadenado al error original.
Si el rollback sí se verifica, se relanza el error original (los
tests de rollback de 1.6.6 siguen pasando).

A-09 (MEDIA, REAL pero SIN CAMBIO DE CÓDIGO NECESARIO, verificado):
sin `digest` publicado por GitHub, el instalador de Whisper solo
comprueba origen exacto + tamaño — no acredita criptográficamente la
autenticidad. No se inventa ningún hash: la fuente real de hashes
(`digest` del asset en la API de GitHub) YA se consulta cuando viene
(`_verify_whisper_zip` + `Installer._download` con
`expected_sha256`, verificado en `services/downloader.py:918-919`) y
los tests de `tests/test_voice.py` lo cubren (digest correcto
aceptado, incorrecto rechazado, sin digest se usa el rango de tamaño).
La limitación ya estaba documentada con honestidad en el comentario de
`WHISPER_ZIP_*` de `services/voice.py` y en el README (nota S-02:
"Lo mismo vale para whisper.cpp y Piper"). Lo único que se añade aquí
es un test que deja constancia explícita del fallback: sin digest, la
instalación funciona pero el sidecar dice "sin digest publicado: solo
origen y tamaño". El README NO se toca (lo hace el fusionador): la
frase exacta que falta para que el caso Whisper-sin-digest quede
explícito en vez de implícito está en el informe del agente.
Verificación adicional (búsqueda web 2026-12-04): la API de releases
de GitHub publica `digest` por asset (ya consultado); no hay
`.sig`/`.asc` ni archivo de checksums de ggml-org/whisper.cpp; existe
un PR (ggml-org/whisper.cpp #3996, agosto 2026) que añade
attestations de artefactos, sin verificar si está fusionado ni
publicado para estas releases, y verificarlas exigiría la CLI `gh`:
queda como trabajo futuro, no como parte de este hallazgo.

Todo con mocks: no se descarga nada ni se ejecuta whisper.cpp. La
rama Windows de la ACL y de `msvcrt.locking` no se puede probar en
este Linux: lo que se prueba es el cableado fail-closed con las
funciones de verificación simuladas.
"""
import contextlib
import hashlib
import io
import json
import multiprocessing
import os
import shutil
import stat
import tempfile
import time
import zipfile
from pathlib import Path

import pytest

import services.voice as voice
from services.downloader import Installer
from services.voice import (
    VOICE_MODELS,
    RegistroBloqueoError,
    RollbackParcialError,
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
    for resto in voice.USER_RUNTIME.glob('*.dll'):
        resto.unlink(missing_ok=True)
    for resto in voice.USER_RUNTIME.glob('*.bak-*'):
        resto.unlink(missing_ok=True)
    for resto in voice.USER_RUNTIME.glob('whisper-stage-*'):
        shutil.rmtree(resto, ignore_errors=True)
    for resto in voice.USER_RUNTIME.glob('lib'):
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
    for resto in voice.USER_RUNTIME.glob('*.dll'):
        resto.unlink(missing_ok=True)
    for resto in voice.USER_RUNTIME.glob('*.bak-*'):
        resto.unlink(missing_ok=True)
    for resto in voice.USER_RUNTIME.glob('whisper-stage-*'):
        shutil.rmtree(resto, ignore_errors=True)
    for resto in voice.USER_RUNTIME.glob('lib'):
        shutil.rmtree(resto, ignore_errors=True)
    voice.INTEGRITY_REGISTRY_PATH.unlink(missing_ok=True)
    (voice.INTEGRITY_REGISTRY_DIR / 'install-records.lock').unlink(missing_ok=True)


def _fake_binary(name='whisper-cli.exe', content=b'MZ'):
    target = voice.USER_RUNTIME / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def _fake_model(monkeypatch, content=b'x' * 8):
    monkeypatch.setitem(VOICE_MODELS['tiny'], 'min_bytes', 4)
    target = voice.voice_model_path('tiny')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


# ============================================================ A-03
def test_lectura_windows_reverifica_la_dacl_real(monkeypatch):
    # El flag guardado ya no basta solo: aunque diga True, si la DACL
    # real del archivo o del directorio ya no es restrictiva, el
    # registro no es confiable. La verificación real no existe en
    # Linux, así que se simula (ver el encabezado del archivo).
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target)
    data = json.loads(voice.INTEGRITY_REGISTRY_PATH.read_text(encoding='utf-8'))
    assert data['acl_protected'] is True
    # El hash esperado se calcula ANTES de simular Windows: con
    # `os.name` en 'nt', construir un `Path` nuevo da un WindowsPath
    # que no puede abrir rutas de este Linux (ver el comentario del
    # bloque Windows en `test_voice_166_registro.py`).
    esperado = _sha256_file(target)
    monkeypatch.setattr(os, 'name', 'nt')

    # [1.6.9] La DACL se relee sobre el identificador abierto, así que
    # la simulación inyecta el `_FakeWin32` con la DACL marcada como no
    # restrictiva para la ruta que toca (en lugar de parchear la
    # verificación por ruta, que ya no está en el camino de lectura).
    # DACL del archivo aflojada después del guardado: no confiable.
    monkeypatch.setattr(
        voice, '_RealWin32',
        lambda: voice._FakeWin32(
            no_restrictivo={str(voice.INTEGRITY_REGISTRY_PATH)}))
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is False
    assert entries == {}

    # DACL del directorio aflojada: tampoco es confiable.
    monkeypatch.setattr(
        voice, '_RealWin32',
        lambda: voice._FakeWin32(
            no_restrictivo={str(voice.INTEGRITY_REGISTRY_DIR)}))
    assert voice._cargar_registro_instalacion()[1] is False

    # DACL restrictiva en ambos (flag True + DACL real verificada):
    # confiable, como antes.
    monkeypatch.setattr(voice, '_RealWin32', lambda: voice._FakeWin32())
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert entries['whisper-engine']['sha256'] == esperado


def test_lectura_windows_flag_true_sin_dacl_verificada_no_es_confiable(monkeypatch):
    # El caso exacto del hallazgo: flag True pero la DACL real ya no
    # verifica (alguien concedió escritura a otra cuenta después).
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target)
    monkeypatch.setattr(os, 'name', 'nt')
    # [1.6.9] La DACL se verifica sobre el identificador abierto: la
    # simulación inyecta el `_FakeWin32` con la DACL del archivo no
    # restrictiva, para que sea la relectura (y no un fallo de la API)
    # la que rechace.
    monkeypatch.setattr(
        voice, '_RealWin32',
        lambda: voice._FakeWin32(
            no_restrictivo={str(voice.INTEGRITY_REGISTRY_PATH)}))
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is False
    assert entries == {}
    # Y `voice_status` lo refleja: nada puede decir 'verified'.
    assert voice_status()['registry_trusted'] is False


# ============================================================ A-01
@pytest.mark.skipif(os.name == 'nt', reason='fcntl solo existe en POSIX')
def test_candado_contendido_espera_y_falla_con_error_claro():
    # El candado lo tiene otro proceso (aquí, otro descriptor del
    # mismo proceso: flock distingue descriptores y el segundo intento
    # con LOCK_NB falla aunque lo tenga el mismo proceso).
    voice.INTEGRITY_REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    candado = voice.INTEGRITY_REGISTRY_DIR / 'install-records.lock'
    import fcntl
    fd = os.open(candado, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        inicio = time.monotonic()
        with pytest.raises(RegistroBloqueoError, match='candado'):
            with voice._bloqueo_archivo_registro(timeout=0.3):
                pytest.fail('No debería entrar sin el candado')
        # Esperó de verdad (no falló al instante) y no esperó de más.
        assert 0.25 <= time.monotonic() - inicio < 2.0
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


@pytest.mark.skipif(os.name == 'nt', reason='fcntl solo existe en POSIX')
def test_registrar_con_candado_contendido_falla_sin_escribir(monkeypatch):
    # Con el candado en manos de otro proceso, `registrar_instalacion`
    # devuelve False y NO escribe nada: ni registro nuevo ni
    # modificación del que hubiera.
    voice.INTEGRITY_REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    candado = voice.INTEGRITY_REGISTRY_DIR / 'install-records.lock'
    import fcntl
    fd = os.open(candado, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        monkeypatch.setattr(voice, '_REGISTRY_LOCK_TIMEOUT_S', 0.3)
        target = _fake_binary()
        assert voice.registrar_instalacion('whisper-engine', target) is False
        assert not voice.INTEGRITY_REGISTRY_PATH.exists()
        assert voice._guardar_registro_instalacion({}) is False
        assert not voice.INTEGRITY_REGISTRY_PATH.exists()
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    # Al liberar el candado, el mismo registro sí se guarda.
    target = _fake_binary()
    assert voice.registrar_instalacion('whisper-engine', target) is True
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert 'whisper-engine' in entries


def _hijo_registra(i, ruta, cola):
    """Trabajador para los tests multiproceso: registra su entrada y
    devuelve el resultado por la cola. Sin asserts dentro: el padre
    es quien comprueba."""
    try:
        ok = voice.registrar_instalacion(f'clave-{i}', ruta)
    except Exception as exc:  # noqa: BLE001 - se recoge para el padre
        cola.put((i, False, repr(exc)))
    else:
        cola.put((i, bool(ok), ''))


def _hijo_registra_sin_candado(i, ruta, cola):
    """Igual que `_hijo_registra`, pero con la ventana de carrera del
    código anterior a la 1.6.7: sin candado entre procesos y con una
    pausa de 0,15 s entre la lectura del registro y su escritura, para
    que todos los procesos lean el mismo registro (casi vacío) antes de
    que ninguno escriba. Es la simulación del comportamiento de la
    1.6.6, donde el candado no se conseguía y se seguía escribiendo."""
    import time as _time
    real_cargar = voice._cargar_registro_instalacion

    def _cargar_lento():
        resultado = real_cargar()
        _time.sleep(0.15)
        return resultado

    voice._cargar_registro_instalacion = _cargar_lento
    _hijo_registra(i, ruta, cola)


def _correr_hijos(trabajador, n=8):
    ctx = multiprocessing.get_context('fork')
    cola = ctx.SimpleQueue()
    archivos = []
    for i in range(n):
        ruta = _fake_binary(f'concurrente-{i}.bin', bytes([65 + i]) * 16)
        archivos.append(ruta)
    procesos = [ctx.Process(target=trabajador, args=(i, ruta, cola))
                for i, ruta in enumerate(archivos)]
    for proceso in procesos:
        proceso.start()
    for proceso in procesos:
        proceso.join(timeout=60)
        assert proceso.exitcode == 0, f'hijo con exitcode {proceso.exitcode}'
    resultados = [cola.get() for _ in range(n)]
    return archivos, resultados


def test_registros_concurrentes_entre_procesos_no_pierden_entradas():
    # A-01 con el arreglo: 8 PROCESOS reales (no hilos) registrando a
    # la vez. El RLock de 1.6.6 no cubría esto: solo el candado de
    # archivo con espera lo hace.
    archivos, resultados = _correr_hijos(_hijo_registra)
    assert all(ok for _i, ok, _err in resultados), resultados
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert len(entries) == 8
    for i, ruta in enumerate(archivos):
        assert entries[f'clave-{i}']['sha256'] == _sha256_file(ruta)


def test_sin_candado_entre_procesos_se_pierden_entradas(monkeypatch):
    # Test de sensibilidad: con el comportamiento anterior (sin candado
    # entre procesos, se escribe igualmente), los 8 procesos leen el
    # mismo registro casi vacío y el último en escribir gana: se
    # pierden entradas. Si este test dejara de fallar, el candado ya no
    # sería necesario (o la simulación estaría rota).
    @contextlib.contextmanager
    def _sin_candado():
        yield

    monkeypatch.setattr(voice, '_bloqueo_archivo_registro', _sin_candado)
    _archivos, resultados = _correr_hijos(_hijo_registra_sin_candado)
    assert all(ok for _i, ok, _err in resultados), resultados
    entries, _confiable = voice._cargar_registro_instalacion()
    assert len(entries) < 8, (
        'Se esperaban entradas perdidas sin el candado; si este test '
        f'falla con {len(entries)} entradas, la simulación no reproduce '
        'la carrera o el candado sigue activo.')


# ============================================================ A-05
def _preparar_instalacion_falsa(monkeypatch, archivos, digest=True):
    """Mocks para `install_voice_binary`: el zip es real (zipfile) con
    los archivos dados (`{ruta en el zip: contenido}`); no se descarga
    nada. Si `digest` es False, el asset no trae `digest` (A-09)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        for nombre, contenido in archivos.items():
            z.writestr(nombre, contenido)
    datos = buffer.getvalue()
    sha = hashlib.sha256(datos).hexdigest()
    asset = {'name': 'whisper-bin-x64.zip',
             'browser_download_url': 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip',
             'size': len(datos)}
    if digest:
        asset['digest'] = 'sha256:' + sha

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
            return [{'assets': [asset]}]

    def descarga_falsa(self, url, target, label, expected_sha256=None):
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(datos)
        return Path(target)

    monkeypatch.setattr(voice.requests, 'get', lambda *a, **k: Respuesta())
    monkeypatch.setattr(Installer, '_download', descarga_falsa)
    return sha


def test_install_voice_binary_instala_zip_completo_con_dll(monkeypatch):
    archivos = {
        'whisper-cli.exe': b'MZ-exe',
        'ggml.dll': b'DLL-ggml',
        'whisper.dll': b'DLL-whisper',
        'whisper-server.exe': b'MZ-server',
        'lib/extra.dll': b'DLL-extra',
        'README.txt': b'notas del paquete',
    }
    _preparar_instalacion_falsa(monkeypatch, archivos)
    target = install_voice_binary()
    assert target == voice.USER_RUNTIME / 'whisper-cli.exe'
    # Todo instalado, conservando las rutas relativas del ZIP.
    for nombre, contenido in archivos.items():
        instalado = voice.USER_RUNTIME / nombre
        assert instalado.is_file(), f'falta {nombre}'
        assert instalado.read_bytes() == contenido
    # El exe y las DLL (y el otro exe) están registrados.
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert entries['whisper-engine']['sha256'] == _sha256_file(target)
    assert entries['whisper-dll:ggml.dll']['sha256'] == _sha256_file(
        voice.USER_RUNTIME / 'ggml.dll')
    assert entries['whisper-dll:whisper.dll']['sha256'] == _sha256_file(
        voice.USER_RUNTIME / 'whisper.dll')
    assert entries['whisper-dll:lib/extra.dll']['sha256'] == _sha256_file(
        voice.USER_RUNTIME / 'lib' / 'extra.dll')
    assert entries['whisper-exe:whisper-server.exe']['sha256'] == _sha256_file(
        voice.USER_RUNTIME / 'whisper-server.exe')
    # El README se instala pero no se registra: no es ejecutable.
    assert 'whisper-dll:README.txt' not in entries
    # Sin stagings ni respaldos abandonados.
    assert not list(voice.USER_RUNTIME.glob('whisper-stage-*'))
    assert not list(voice.USER_RUNTIME.glob('*.bak-*'))


def test_voice_status_detecta_dll_modificada_y_faltante(monkeypatch):
    _fake_model(monkeypatch)
    monkeypatch.setitem(VOICE_MODELS['tiny'], 'sha256',
                        _sha256_file(voice.voice_model_path('tiny')))
    _preparar_instalacion_falsa(monkeypatch, {
        'whisper-cli.exe': b'MZ-exe',
        'ggml.dll': b'DLL-ggml',
        'whisper.dll': b'DLL-whisper',
    })
    assert install_voice_binary()
    estado = voice_status()
    assert estado['tamper_dlls'] == {'ggml.dll': 'verified',
                                     'whisper.dll': 'verified'}
    assert estado['sha256_verified'] is True
    assert estado['ready'] is True
    # Una DLL modificada: mismatch, verificación del conjunto caída.
    (voice.USER_RUNTIME / 'ggml.dll').write_bytes(b'DLL-modificada')
    estado = voice_status()
    assert estado['tamper_dlls']['ggml.dll'] == 'mismatch'
    assert estado['tamper_dlls']['whisper.dll'] == 'verified'
    assert estado['sha256_verified'] is False
    assert 'DLL' in estado['integrity_note']
    # Una DLL borrada: missing y la voz ya no está lista. (Se restaura
    # primero la DLL modificada, para probar la rama "falta" sola y no
    # la de "cambió", que tiene prioridad en la nota.)
    (voice.USER_RUNTIME / 'ggml.dll').write_bytes(b'DLL-ggml')
    (voice.USER_RUNTIME / 'whisper.dll').unlink()
    estado = voice_status()
    assert estado['tamper_dlls']['whisper.dll'] == 'missing'
    assert estado['ready'] is False
    assert 'Falta una librería' in estado['integrity_note']


def test_install_voice_binary_sin_exe_falla_sin_instalar_nada(monkeypatch):
    _preparar_instalacion_falsa(monkeypatch, {'ggml.dll': b'DLL-sola'})
    with pytest.raises(RuntimeError, match='no contiene whisper-cli.exe'):
        install_voice_binary()
    assert not (voice.USER_RUNTIME / 'ggml.dll').exists()
    entries, _confiable = voice._cargar_registro_instalacion()
    assert 'whisper-engine' not in entries
    assert not any(k.startswith('whisper-dll:') for k in entries)


def test_voice_binary_path_encuentra_exe_en_subcarpeta():
    # Con las rutas relativas conservadas, el exe puede quedar en una
    # subcarpeta del runtime: `voice_binary_path()` tiene que
    # encontrarlo igual.
    assert voice.voice_binary_path() is None
    _fake_binary('sub/whisper-cli.exe', b'MZ-sub')
    assert voice.voice_binary_path() == voice.USER_RUNTIME / 'sub' / 'whisper-cli.exe'
    # La raíz sigue teniendo preferencia si hay dos.
    _fake_binary('whisper-cli.exe', b'MZ-raiz')
    assert voice.voice_binary_path() == voice.USER_RUNTIME / 'whisper-cli.exe'


# ============================================================ A-06
def _instalar_viejo():
    """Una instalación anterior: exe + sidecar + registro con su hash."""
    viejo = _fake_binary(content=b'MZ-viejo')
    sidecar = viejo.with_name('whisper-cli.exe.sha256')
    sidecar.write_text('hash-viejo-del-zip  whisper-bin-x64.zip\n',
                       encoding='utf-8')
    assert voice.registrar_instalacion('whisper-engine', viejo)
    return viejo, sidecar


def test_rollback_fallido_informa_reversion_parcial_y_conserva_respaldo(monkeypatch):
    viejo, _sidecar = _instalar_viejo()
    _preparar_instalacion_falsa(monkeypatch, {'whisper-cli.exe': b'MZ-nuevo'})
    real_replace = os.replace

    def _falla_instalar_y_restaurar(src, dst):
        # Falla el reemplazo del exe nuevo Y su restauración desde el
        # respaldo: el rollback no se puede completar.
        if (Path(src).name == 'whisper-cli.exe'
                and Path(src).parent.name.startswith('whisper-stage-')
                and Path(dst) == viejo):
            raise OSError('fallo simulado al instalar el exe')
        if Path(src).name.startswith('whisper-cli.exe.bak-'):
            raise OSError('fallo simulado al restaurar el respaldo')
        return real_replace(src, dst)

    monkeypatch.setattr(os, 'replace', _falla_instalar_y_restaurar)
    with pytest.raises(RollbackParcialError,
                       match='parcialmente revertida'):
        install_voice_binary()
    # El respaldo se conserva (no se borra cuando el rollback no se
    # pudo confirmar) y guarda el exe viejo intacto.
    respaldos = list(voice.USER_RUNTIME.glob('whisper-cli.exe.bak-*'))
    assert len(respaldos) == 1
    assert respaldos[0].read_bytes() == b'MZ-viejo'
    # El destino quedó sin exe: la restauración no se completó.
    assert not viejo.exists()


def test_rollback_verifica_la_restauracion(monkeypatch):
    # El reemplazo del exe nuevo falla y el respaldo se restaura, pero
    # el archivo restaurado NO coincide con el respaldo (simulado
    # falseando el hash del destino): el rollback no se puede dar por
    # bueno y tiene que decirlo explícitamente.
    viejo, _sidecar = _instalar_viejo()
    hash_viejo = _sha256_file(viejo)
    _preparar_instalacion_falsa(monkeypatch, {'whisper-cli.exe': b'MZ-nuevo'})
    real_replace = os.replace
    real_sha = voice._sha256_file

    def _falla_al_instalar(src, dst):
        if (Path(src).name == 'whisper-cli.exe'
                and Path(src).parent.name.startswith('whisper-stage-')
                and Path(dst) == viejo):
            raise OSError('fallo simulado al instalar el exe')
        return real_replace(src, dst)

    def _sha_falso(path):
        # Solo el destino restaurado miente: el respaldo y el resto
        # (zip, sidecar) se hashean de verdad.
        if Path(path) == viejo:
            return '0' * 64
        return real_sha(path)

    monkeypatch.setattr(os, 'replace', _falla_al_instalar)
    monkeypatch.setattr(voice, '_sha256_file', _sha_falso)
    with pytest.raises(RollbackParcialError) as excinfo:
        install_voice_binary()
    assert 'parcialmente revertida' in str(excinfo.value)
    assert 'whisper-cli.exe' in str(excinfo.value)
    # El archivo restaurado está en su sitio (el reemplazo funcionó),
    # pero su hash real es el viejo: el rollback no se pudo verificar.
    assert viejo.read_bytes() == b'MZ-viejo'
    assert _sha256_file(viejo) == hash_viejo


def test_rollback_verificado_sigue_lanzando_el_error_original(monkeypatch):
    # Contrapartida: si el rollback SÍ se verifica, el error que sale
    # es el original, no el de reversión parcial (comportamiento de
    # 1.6.6, que se conserva).
    viejo, _sidecar = _instalar_viejo()
    _preparar_instalacion_falsa(monkeypatch, {'whisper-cli.exe': b'MZ-nuevo'})
    real_replace = os.replace

    def _falla_solo_al_instalar(src, dst):
        if (Path(src).name == 'whisper-cli.exe'
                and Path(src).parent.name.startswith('whisper-stage-')
                and Path(dst) == viejo):
            raise OSError('fallo simulado al instalar el exe')
        return real_replace(src, dst)

    monkeypatch.setattr(os, 'replace', _falla_solo_al_instalar)
    with pytest.raises(OSError, match='fallo simulado'):
        install_voice_binary()
    assert viejo.read_bytes() == b'MZ-viejo'
    assert not list(voice.USER_RUNTIME.glob('whisper-cli.exe.bak-*'))


# ============================================================ A-09
def test_sin_digest_la_instalacion_deja_constancia_explicita(monkeypatch):
    # Sin `digest` publicado por GitHub, la instalación solo verifica
    # origen exacto + tamaño (no hay hash con el que comparar). No se
    # inventa un hash: el sidecar deja constancia explícita de que la
    # comprobación quedó en origen + tamaño, y `_verify_whisper_zip`
    # devuelve `verificado` False.
    sha_zip = _preparar_instalacion_falsa(
        monkeypatch, {'whisper-cli.exe': b'MZ-exe'}, digest=False)
    target = install_voice_binary()
    assert target.is_file()
    sidecar = target.with_name('whisper-cli.exe.sha256')
    texto = sidecar.read_text(encoding='utf-8')
    assert 'sin digest publicado: solo origen y tamaño' in texto
    # El SHA-256 real del zip sí queda guardado para contrastarlo a mano.
    assert texto.startswith(sha_zip)
    entries, confiable = voice._cargar_registro_instalacion()
    assert confiable is True
    assert entries['whisper-engine']['sha256'] == _sha256_file(target)
