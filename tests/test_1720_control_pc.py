"""Pruebas de MATEO 1.7.20: los 2 hallazgos P2 y la observación P3 de la
auditoría de ChatGPT de la 1.7.19.

P2-01 — Fallback inseguro en _resolver_ruta: en Windows real, si
Path.resolve() fallaba, se caía a ntpath.normpath (léxico): fail-open, una
ruta cuya resolución real no se pudo comprobar podía clasificarse segura.
Ahora es fail-closed: en Windows real (y en POSIX real) una resolución que
falla RECHAZA la apertura; el fallback léxico solo existe para rutas
Windows simuladas en Linux.
P2-02 — Ventana TOCTOU entre validación y apertura: resolver, clasificar,
exists() y open_path() no es atómico. Ahora se vuelve a resolver y
clasificar INMEDIATAMENTE antes de abrir, y en Windows real se verifica el
destino efectivo del objeto ya abierto (GetFinalPathNameByHandle, vía
executor.ruta_final): si el destino cambió, se aborta o se vuelve a pedir
autorización. Límite honesto: la atomicidad total no existe con
os.startfile; la ventana queda minimizada (re-validación + verificación
del destino efectivo justo antes de abrir), no eliminada.
P2 — (antes P3) Allowlist de programas: la corrección de la 1.7.19 se
re-etiqueta como P2 en tests/test_1719_control_pc.py, como la identifica la
especificación de auditoría. Sin cambio de comportamiento.

Cada arreglo tiene su control negativo: se revierte el arreglo con
monkeypatch y el test que lo prueba DEBE fallar (el control demuestra que
el test detecta la ausencia del arreglo, no solo que pasa con él).
"""
import ntpath
import os
import sys
from pathlib import Path

import pytest

import core.control_pc as control_pc
from core.control_pc import (
    ErrorResolucionRuta,
    abrir_archivo_o_carpeta,
    procesar_respuesta_usuario,
)

HOME = r'C:\Users\usuario'


class _FakeWin32:
    """Windows simulado, con ruta_final programable para probar la
    verificación del destino efectivo (1.7.20 P2-02)."""
    is_windows = True

    def __init__(self):
        self.launched = []
        self.opened = []
        self.scripts = []
        self.commands = []
        self.which_map = {
            'chrome.exe': r'C:\Program Files\Google\Chrome\Application\chrome.exe',
            'notepad.exe': r'C:\Windows\notepad.exe',
            'calc.exe': r'C:\Windows\System32\calc.exe',
        }
        self.existing = {
            HOME + r'\Documentos\informe.pdf',
            HOME + r'\Escritorio\foto.png',
            HOME + r'\Secretos\clave.txt',
            r'D:\cosas\nota.txt',
            r'D:\Secretos\foto.png',
        }
        # ruta_final: None = devuelve la ruta tal cual (sin reanálisis);
        # un dict mapea ruta resuelta -> destino efectivo; una excepción
        # simula que el destino no se puede comprobar.
        self.final_map = None
        self.final_error = None

    def which(self, nombre):
        return self.which_map.get(str(nombre).lower())

    def exists(self, ruta):
        return ruta in self.existing

    def launch(self, objetivo, args=None, as_admin=False):
        self.launched.append((str(objetivo), list(args or []), as_admin))
        return f'Abierto: {objetivo}'

    def open_path(self, ruta):
        self.opened.append(str(ruta))
        return f'Abierto: {ruta}'

    def ruta_final(self, ruta):
        if self.final_error is not None:
            raise self.final_error
        if self.final_map is not None:
            return self.final_map.get(str(ruta), str(ruta))
        return str(ruta)

    def run_powershell(self, script):
        self.scripts.append(script)
        return 'Hecho.'

    def run_command(self, argv):
        self.commands.append(list(argv))
        return 'Hecho.'


@pytest.fixture
def win():
    return _FakeWin32()


@pytest.fixture(autouse=True)
def _sin_autorizaciones():
    control_pc._limpiar_autorizaciones()
    # [1.7.33] Entrada real simulada: canal chat propagado.
    with control_pc.con_canal('chat'):
        yield
    control_pc._limpiar_autorizaciones()


class _ResolveFalla(type(Path())):
    """Path cuya resolve() falla solo para la ruta indicada: simula el
    error del sistema de archivos al resolver un enlace/junction.

    NOTA (1.7.22, P3-02 de la auditoría de Claude de la 1.7.21): la base
    es type(Path()) (la clase concreta PosixPath/WindowsPath), NO Path
    directo. En Python 3.11 solo las clases concretas definen _flavour;
    PurePath/Path no lo tienen, así que una subclase directa de Path ni
    siquiera se puede instanciar en 3.11 (AttributeError en _parse_args).
    La 1.7.21 afirmó lo contrario en este docstring y en el CHANGELOG:
    quitar la línea `_flavour = ...` arregló 3.13 pero rompió 3.11.
    La clase concreta tiene _flavour en 3.11 y 3.12, y en 3.13 el
    atributo ya no existe ni hace falta. _falla_si_contiene es atributo
    de clase (None por defecto) y NO se sobrescribe __init__: en 3.11
    PurePath no define __init__, así que un __init__ con argumentos
    también rompería ahí. No volver a usar `_flavour` ni a heredar de
    Path directo en esta clase.
    """

    _falla_si_contiene = None

    def resolve(self, strict=False):
        if self._falla_si_contiene and self._falla_si_contiene in str(self):
            raise OSError('error del sistema de archivos al resolver el enlace')
        # Sin normalizar: la prueba solo necesita el fallo en la ruta
        # indicada; las demás rutas se devuelven tal cual.
        return self


def _path_con_resolve_que_falla(monkeypatch, contiene):
    """Parchea control_pc.Path para que resolve() falle solo si la ruta
    contiene `contiene`. Devuelve la clase parcheada."""
    clase = type('_ResolveFallaLocal', (_ResolveFalla,),
                {'_falla_si_contiene': contiene})
    monkeypatch.setattr(control_pc, 'Path', clase)
    return clase


# ------------------------------------------------------------------- P2-01
def test_p201_resolve_que_falla_en_windows_real_rechaza(monkeypatch, win):
    """En Windows real, si Path.resolve() falla, la apertura se RECHAZA:
    nunca se cae a ntpath.normpath como sustituto de la comprobación."""
    monkeypatch.setattr(control_pc.sys, 'platform', 'win32')
    _path_con_resolve_que_falla(monkeypatch, 'informe.pdf')
    ruta = HOME + r'\Documentos\informe.pdf'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'comprobar' in resultado.lower()
    assert 'No puedo' in resultado or 'no la abro' in resultado
    assert win.opened == []


def test_p201_resolve_que_falla_en_posix_real_rechaza(monkeypatch, win):
    """Lo mismo en una ruta POSIX real: resolve que falla = rechazo."""
    _path_con_resolve_que_falla(monkeypatch, 'informe.pdf')
    resultado = abrir_archivo_o_carpeta('/home/usuario/informe.pdf',
                                        executor=win, home='/home/usuario')
    assert 'comprobar' in resultado.lower()
    assert win.opened == []


def test_p201_fallback_lexico_sigue_solo_en_windows_simulado_en_linux(win):
    """El fallback léxico (ntpath.normpath) sigue existiendo SOLO para
    rutas Windows simuladas en Linux: ahí no hay sistema de archivos
    Windows real que resolver, y las rutas seguras siguen abriendo."""
    ruta = HOME + r'\Documentos\informe.pdf'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'Abierto' in resultado
    assert win.opened == [ruta]


def test_p201_error_resolucion_es_excepcion_propia(monkeypatch, win):
    """_resolver_ruta lanza ErrorResolucionRuta, no devuelve una ruta
    normalizada a ciegas, cuando la resolución real falla."""
    monkeypatch.setattr(control_pc.sys, 'platform', 'win32')
    _path_con_resolve_que_falla(monkeypatch, 'informe.pdf')
    with pytest.raises(ErrorResolucionRuta):
        control_pc._resolver_ruta(HOME + r'\Documentos\informe.pdf')


def test_p201_control_negativo_con_el_fallback_viejo_la_ruta_se_abre(monkeypatch, win):
    """Control negativo: con el fallback inseguro de la 1.7.19 (resolve que
    falla -> ntpath.normpath), la ruta se clasifica 'segura' por sus
    componentes textuales y SE ABRE: el test de rechazo FALLA sin el
    arreglo."""
    monkeypatch.setattr(control_pc.sys, 'platform', 'win32')
    _path_con_resolve_que_falla(monkeypatch, 'informe.pdf')

    def _resolver_viejo(ruta, resolver=None):
        texto = str(ruta or '').strip()
        if resolver is not None:
            return str(resolver(texto))
        if control_pc._es_ruta_windows(texto):
            if sys.platform == 'win32':
                try:
                    # control_pc.Path está parcheado: resolve() falla.
                    return str(control_pc.Path(texto).resolve())
                except Exception:
                    return ntpath.normpath(texto)
            return ntpath.normpath(texto)
        try:
            return str(control_pc.Path(texto).resolve())
        except Exception:
            return os.path.normpath(texto)

    monkeypatch.setattr(control_pc, '_resolver_ruta', _resolver_viejo)
    ruta = HOME + r'\Documentos\informe.pdf'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'Abierto' in resultado
    assert win.opened == [ruta]


# ------------------------------------------------------------------- P2-02
def test_p202_destino_que_cambia_entre_validaciones_no_se_abre(win):
    """Un symlink que cambia entre la primera validación y la segunda: la
    primera resolución dice Documentos (segura) y la segunda dice fuera:
    la segunda validación lo detecta y NO se abre nada."""
    ruta = HOME + r'\Documentos\enlace\foto.png'
    llamadas = {'n': 0}

    def resolver_cambiante(texto):
        if texto == ruta:
            llamadas['n'] += 1
            if llamadas['n'] == 1:
                return HOME + r'\Documentos\informe.pdf'
            return r'D:\Secretos\foto.png'
        return texto

    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME,
                                        resolver=resolver_cambiante)
    assert 'fuera de tus carpetas' in resultado
    assert win.opened == []
    assert llamadas['n'] == 2  # se resolvió dos veces: antes y justo al abrir


def test_p202_destino_que_cambia_a_sistema_se_rechaza(win):
    """Si entre validaciones el destino pasa a ser del sistema, rechazo
    siempre, aunque la primera validación fuera segura."""
    ruta = HOME + r'\Documentos\enlace\foto.png'
    llamadas = {'n': 0}

    def resolver_cambiante(texto):
        if texto == ruta:
            llamadas['n'] += 1
            if llamadas['n'] == 1:
                return HOME + r'\Documentos\informe.pdf'
            return r'C:\Windows\System32\evil.exe'
        return texto

    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME,
                                        resolver=resolver_cambiante)
    assert 'sistema' in resultado.lower()
    assert win.opened == []


def test_p202_destino_efectivo_fuera_no_se_abre(win):
    """La verificación del destino efectivo (ruta_final) dice que el objeto
    abierto es en realidad D:\\Secretos: aunque la ruta resuelta era
    segura, NO se abre y se pide autorización para el destino real."""
    win.final_map = {HOME + r'\Documentos\informe.pdf': r'D:\Secretos\foto.png'}
    ruta = HOME + r'\Documentos\informe.pdf'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'fuera de tus carpetas' in resultado or 'destino real' in resultado
    assert win.opened == []


def test_p202_destino_efectivo_igual_sigue_abriendo(win):
    """Si la verificación confirma el mismo destino, la apertura normal no
    cambia: la ruta segura se abre."""
    ruta = HOME + r'\Documentos\informe.pdf'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'Abierto' in resultado
    assert win.opened == [ruta]


def test_p202_destino_efectivo_no_comprobable_no_se_abre(win):
    """Si no se puede comprobar el destino efectivo (el handle no se abre),
    fail-closed: no se abre nada."""
    win.final_error = OSError('no se pudo abrir el objeto')
    ruta = HOME + r'\Documentos\informe.pdf'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'comprobar' in resultado.lower()
    assert win.opened == []


def test_p202_destino_efectivo_autorizado_si_se_abre(win):
    """Si el destino efectivo es externo pero el usuario YA autorizó ese
    destino exacto, sí se abre por su ruta final."""
    destino = r'D:\Secretos\foto.png'
    win.final_map = {HOME + r'\Documentos\informe.pdf': destino}
    ruta = HOME + r'\Documentos\informe.pdf'
    # Primera llamada: pregunta por el destino efectivo.
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'fuera de tus carpetas' in resultado or 'destino real' in resultado
    assert procesar_respuesta_usuario('sí') is not None
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'Abierto' in resultado
    assert win.opened == [destino]


def test_p202_control_negativo_sin_segunda_validacion_el_cambio_pasa(monkeypatch, win):
    """Control negativo: si la segunda validación devuelve siempre el
    resultado de la primera (como hacía la 1.7.19, que solo validaba una
    vez), el destino cambiado SE ABRE: el test de no-apertura FALLA sin
    el arreglo."""
    ruta = HOME + r'\Documentos\enlace\foto.png'
    llamadas = {'n': 0}

    def resolver_cambiante(texto):
        if texto == ruta:
            llamadas['n'] += 1
            if llamadas['n'] == 1:
                return HOME + r'\Documentos\informe.pdf'
            return r'D:\Secretos\foto.png'
        return texto

    cache = {}
    original = control_pc._resolver_clasificar_y_autorizar

    def _validar_una_vez(ruta_limpia, casa_resuelta, resolver, clave, canal=None):
        if 'valor' not in cache:
            cache['valor'] = original(ruta_limpia, casa_resuelta, resolver, clave, canal=canal)
        return cache['valor']

    monkeypatch.setattr(control_pc, '_resolver_clasificar_y_autorizar',
                        _validar_una_vez)
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME,
                                        resolver=resolver_cambiante)
    assert 'Abierto' in resultado
    assert win.opened == [HOME + r'\Documentos\informe.pdf']


def test_p202_control_negativo_sin_verificar_destino_efectivo_se_abre(monkeypatch, win):
    """Control negativo: si la verificación del destino efectivo se salta
    (devuelve la ruta tal cual), el objeto cuyo destino real es externo SE
    ABRE: el test de no-apertura FALLA sin el arreglo."""
    win.final_map = {HOME + r'\Documentos\informe.pdf': r'D:\Secretos\foto.png'}
    monkeypatch.setattr(control_pc, '_destino_efectivo',
                        lambda exe, ruta, casa, clave, canal=None: (ruta, None))
    ruta = HOME + r'\Documentos\informe.pdf'
    resultado = abrir_archivo_o_carpeta(ruta, executor=win, home=HOME)
    assert 'Abierto' in resultado
    assert win.opened == [ruta]


def test_p202_docstring_no_promete_atomicidad():
    """El docstring de abrir_archivo_o_carpeta ya NO afirma que no hay
    carrera entre validación y apertura: describe la mitigación y el
    residual honestamente."""
    import inspect
    texto = inspect.getdoc(control_pc.abrir_archivo_o_carpeta)
    assert 'sin carrera entre validación y apertura' not in texto
    assert 'microsegundos' in texto or 'ventana' in texto
    assert 'GetFinalPathNameByHandle' in texto


def test_p301_resolve_falla_sin_flavour_privado():
    """Regresión P3-01 (auditoría de la 1.7.20): Python 3.13 eliminó el
    atributo privado `_flavour` de pathlib, así que la subclase
    _ResolveFalla NO debe copiarlo: en 3.13 el archivo ni se recolectaba.
    Este test falla si alguien vuelve a poner la línea."""
    assert '_flavour' not in _ResolveFalla.__dict__
    p = _ResolveFalla('/tmp/enlace-roto')
    p._falla_si_contiene = 'enlace-roto'
    with pytest.raises(OSError):
        p.resolve()
    q = _ResolveFalla('/tmp/normal')
    q._falla_si_contiene = 'enlace-roto'
    assert q.resolve() is q


def test_p302_clase_resolve_falla_independiente_de_version():
    """Regresión P3-02 (auditoría de Claude de la 1.7.21): _ResolveFalla
    debe poder instanciarse en Python 3.11, 3.12 y 3.13. En 3.11 solo
    las clases concretas (PosixPath/WindowsPath) definen _flavour, así
    que heredar de Path directo rompe la instanciación en 3.11; y
    sobrescribir __init__ con argumentos rompe en 3.11 porque PurePath
    no define __init__ ahí. Por eso la base es type(Path()) y
    _falla_si_contiene es atributo de clase, sin __init__ propio.
    Este test falla si alguien vuelve a heredar de Path directo o a
    sobrescribir __init__."""
    assert _ResolveFalla.__bases__ == (type(Path()),)
    assert '__init__' not in _ResolveFalla.__dict__
    assert '_flavour' not in _ResolveFalla.__dict__
    p = _ResolveFalla('/tmp/enlace-roto')
    assert p.resolve() is p
