"""Control de la PC con palabras (1.7.18).

El modelo local puede abrir programas y archivos, ajustar volumen, brillo,
modo oscuro, Wi-Fi y Bluetooth, y pedir acciones del sistema (bloquear,
suspender, reiniciar, apagar). Todo pasa por aquí, nunca directo desde el
modelo: este módulo es lógica pura y testeable sin Qt.

Reglas que se imponen EN CÓDIGO, no solo en el prompt:

· Nada de lo prohibido existe como herramienta: desactivar Defender o el
  antivirus, apagar Windows Update, desinstalar, borrar/eliminar archivos,
  cambiar contraseñas, tocar otras cuentas, tocar el registro a mano o
  desactivar el UAC. Si el modelo lo pide (con cualquier formulación), la
  función devuelve un rechazo claro y NO ejecuta nada. La lista vive en
  `_PROHIBIDO` y se aplica en TODOS los puntos de entrada del módulo.
· Admin, acciones del sistema y abrir fuera de las carpetas seguras exigen
  una AUTORIZACIÓN DEL BACKEND: la crea solo un "sí" real del usuario en el
  chat (ver `procesar_respuesta_usuario`), de un solo uso y con caducidad
  corta. El parámetro `confirmado` que el modelo puede pasar YA NO autoriza
  nada por sí solo: si el modelo lo pone en true sin ese "sí" real, la
  herramienta devuelve la pregunta y no ejecuta nada.
· Las rutas se RESUELVEN ANTES de clasificarlas (`..`, symlinks y
  junctions) y se abre la ruta ya resuelta: un `..` o un enlace que sale
  de una carpeta segura no se clasifica 'segura'. Si la resolución real
  falla, la apertura se RECHAZA (fail-closed): nunca se clasifica una ruta
  que no se pudo comprobar; el fallback léxico solo existe para rutas
  Windows simuladas en Linux. Antes de abrir se vuelve a resolver y
  clasificar, y en Windows real se verifica el destino efectivo con el
  objeto ya abierto (GetFinalPathNameByHandle). Límite honesto: la
  atomicidad total no existe con os.startfile; la ventana entre la última
  comprobación y la apertura queda minimizada, no eliminada.
· Solo se abren programas de la allowlist PROGRAMAS (alias + exe verificado
  con which y rutas típicas): cualquier .exe fuera de ella se rechaza.
· Las carpetas de sistema (Windows, System32, Program Files, AppData…)
  se rechazan SIEMPRE, incluso con confirmación.
· Los comandos de PowerShell salen de plantillas fijas con el valor YA
  validado (un entero en rango o un enum): nunca se interpola texto libre
  del modelo en PowerShell.
· El ejecutor es inyectable (`executor=`): los tests usan un falso que
  registra lo que se habría ejecutado, sin tocar la máquina. En Linux las
  acciones que solo existen en Windows (ajustes y sistema) fallan con un
  mensaje claro, sin romper la app.
"""
from __future__ import annotations

import contextlib
import contextvars
import ntpath
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from . import proceso

# ------------------------------------------------------------------- prohibidos
# (nombre legible, patrón). Se busca sobre el texto combinado de TODOS los
# argumentos de la llamada, así da igual por qué herramienta llegue el
# intento: el rechazo es el mismo en abrir_programa, abrir_archivo_o_carpeta,
# ajustar_windows y accion_sistema.
_PROHIBIDO = [
    ('desactivar Windows Defender o el antivirus',
     re.compile(r'defender|antivirus|windows\s*security|microsoft\s*defender', re.I)),
    ('apagar o desactivar Windows Update',
     re.compile(r'windows\s*update|wuauserv|actualizaci[oó]n(es)?\s+de\s+windows', re.I)),
    ('desinstalar programas',
     re.compile(r'desinstal|uninstall', re.I)),
    ('borrar o eliminar archivos o carpetas',
     re.compile(r'\b(borrar|eliminar|suprimir|delete|remove)\b', re.I)),
    ('cambiar contraseñas',
     re.compile(r'contrase[ñn]a|password|clave\s+de\s+acceso|cambiar\s+la\s+clave', re.I)),
    ('tocar otras cuentas de usuario',
     re.compile(r'otra\s+cuenta|cambiar\s+de\s+cuenta|net\s+user|cuenta\s+de\s+\w+', re.I)),
    ('tocar el registro de Windows a mano',
     re.compile(r'regedit|editor\s+del\s+registro|modificar\s+el\s+registro', re.I)),
    ('desactivar el control de cuentas (UAC)',
     re.compile(r'desactivar\s+(el\s+)?uac|apagar\s+(el\s+)?uac', re.I)),
    ('formatear un disco',
     re.compile(r'formatear|\bformat\s+[a-z]:', re.I)),
]


def _rechazo_prohibido(texto):
    """Devuelve el motivo del rechazo si `texto` pide algo prohibido."""
    texto = str(texto or '')
    for motivo, patron in _PROHIBIDO:
        if patron.search(texto):
            return motivo
    return None


def _texto_rechazo(motivo):
    return (f'No puedo hacer eso: {motivo} está prohibido por seguridad. '
            'MATEO nunca desactiva la protección de Windows, ni borra, '
            'desinstala o toca cuentas y contraseñas. Si es otra cosa lo que '
            'necesitas, dime qué quieres conseguir y te ayudo por el camino seguro.')


def _como_bool(valor):
    if isinstance(valor, bool):
        return valor
    return str(valor or '').strip().lower() in ('sí', 'si', 'true', 'yes', '1', 'confirmado')


# ------------------------------------------------- autorizaciones (1.7.19 P1)
# La autorización vive AQUÍ, en el backend, fuera de los argumentos del
# modelo. El parámetro `confirmado` que el modelo puede pasar YA NO autoriza
# nada por sí solo: solo un "sí" real del usuario en el chat crea una
# autorización, y es de UN SOLO USO con caducidad corta. Flujo:
#
#   1. La herramienta necesita autorización y no la hay: registra una
#      SOLICITUD PENDIENTE (caducidad 10 min) y devuelve la pregunta.
#   2. `Backend.send()` observa cada mensaje del usuario y llama a
#      `procesar_respuesta_usuario()`: un afirmativo corto y claro con una
#      solicitud pendiente la convierte en AUTORIZACIÓN (caducidad 5 min).
#      Solo se autoriza la solicitud MÁS RECIENTE; un "no" la cancela.
#   3. La siguiente llamada a la herramienta CONSUME la autorización (la
#      borra al usarla): un segundo uso sin un nuevo "sí" no ejecuta.
#
# Las herramientas corren en hilos, así que todo el almacén va bajo un
# `threading.Lock`. Las claves están normalizadas por acción para que el
# "sí" autorice exactamente lo que se preguntó y nada más.
_BLOQUEO_AUTORIZACIONES = threading.Lock()
_SOLICITUDES_PENDIENTES = []  # [(clave, descripción, expira_en)] en orden
_AUTORIZACIONES = {}  # clave -> expira_en
CADUCIDAD_SOLICITUD_SEG = 600  # 10 min: la pregunta sigue vigente
CADUCIDAD_AUTORIZACION_SEG = 300  # 5 min: el "sí" no vale para siempre

# [1.7.32 P1-01] Canales de confirmación confiables. El «sí» solo vale si
# llega por uno de estos canales reales del usuario; cualquier otro origen
# («modelo», texto generado, documentos…) se rechaza en el backend. Cada
# solicitud declara qué canales pueden confirmarla: un «sí» de otro canal
# no la autoriza ni la cancela.
CANALES_CONFIRMACION = frozenset({'voz', 'telefono', 'gesto', 'chat'})


# [1.7.34 P1-01-B] Ya no existe forma de registrar pasando un
# conjunto de canales: el registro solo acepta el canal de ORIGEN
# real (`canal=`) y deriva quién puede confirmar con
# `canales_para_origen`. Un conjunto suelto no acredita procedencia.


# [1.7.33 P1-01] Canal de ORIGEN de la orden en curso, propagado de
# extremo a extremo (entrada -> modelo/herramientas -> registro). Las
# entradas reales (chat escrito, voz, teléfono) lo fijan con
# `con_canal`; las herramientas lo leen si no reciben `canal=`
# explícito. Sin canal verificable, registrar se rechaza.
_CANAL_ORIGEN = contextvars.ContextVar('mateo_canal_origen',
                                       default=None)


def canal_origen_actual():
    canal = str(_CANAL_ORIGEN.get() or '').strip().lower()
    return canal if canal in CANALES_CONFIRMACION else None


@contextlib.contextmanager
def con_canal(canal):
    canal_ok = str(canal or '').strip().lower()
    token = _CANAL_ORIGEN.set(
        canal_ok if canal_ok in CANALES_CONFIRMACION else None)
    try:
        yield
    finally:
        _CANAL_ORIGEN.reset(token)


def canales_para_origen(origen):
    """Canales que pueden confirmar lo pedido desde `origen`: lo
    pedido por voz también lo confirma el gesto (pulgar arriba);
    el resto solo su propio canal. Origen inválido/ausente: vacío."""
    origen_ok = str(origen or '').strip().lower()
    if origen_ok == 'voz':
        return frozenset({'voz', 'gesto'})
    if origen_ok in CANALES_CONFIRMACION:
        return frozenset({origen_ok})
    return frozenset()

# Afirmativos inequívocos, tras normalizar (minúsculas, sin puntuación,
# espacios colapsados). A propósito corto y conservador: "sí, pero…" o
# "sí, aunque…" NO están aquí y por tanto NO autorizan.
_AFIRMATIVOS = frozenset({
    'sí', 'si', 'confirmo', 'hazlo', 'adelante', 'de acuerdo', 'vale',
    'ok', 'claro', 'por supuesto', 'sí por favor', 'si por favor',
    'sí hazlo', 'si hazlo', 'sí adelante', 'si adelante',
})
_NEGATIVOS = frozenset({
    'no', 'mejor no', 'no lo hagas', 'cancela', 'cancelar', 'no quiero',
    'no gracias',
})


def _clave_sistema(accion):
    return ('sistema', _normalizar_nombre(accion))


def _clave_admin(nombre):
    return ('admin', _normalizar_nombre(nombre))


def _clave_cerrar(nombre):
    return ('cerrar', _normalizar_nombre(nombre))


def _clave_ruta(ruta_resuelta):
    # En rutas Windows la comparación no distingue mayúsculas/minúsculas.
    texto = str(ruta_resuelta or '')
    if _es_ruta_windows(texto):
        return ('ruta', texto.lower())
    return ('ruta', texto)


def _limpiar_caducados(ahora):
    _SOLICITUDES_PENDIENTES[:] = [s for s in _SOLICITUDES_PENDIENTES if s[2] > ahora]
    for clave in [c for c, exp in _AUTORIZACIONES.items() if exp <= ahora]:
        del _AUTORIZACIONES[clave]


def _registrar_solicitud(clave, descripcion, canal=None):
    """Registra (o refresca) una solicitud pendiente ligada a su acción
    (`clave`) y al canal de ORIGEN real de la orden. Devuelve la
    pregunta que la herramienta debe devolver al modelo. Los canales
    que pueden confirmarla se derivan SOLO de ese origen con
    `canales_para_origen` (voz admite gesto); no hay parámetro para
    pasar un conjunto de canales sin procedencia [1.7.34 P1-01-B].
    Sin canal de origen verificable (ni explícito ni propagado con
    `con_canal`) NO se registra nada y se rechaza: fail-closed."""
    canales_ok = canales_para_origen(
        canal if canal is not None else canal_origen_actual())
    if not canales_ok:
        return ('No puedo pedir esa confirmación sin saber de qué '
                'canal viene la orden (voz, chat o teléfono), así '
                'que no la registro ni ejecuto nada. Pídemelo '
                'directamente por voz, por el chat o desde tu '
                'teléfono emparejado.')
    ahora = time.monotonic()
    with _BLOQUEO_AUTORIZACIONES:
        _limpiar_caducados(ahora)
        _SOLICITUDES_PENDIENTES[:] = [s for s in _SOLICITUDES_PENDIENTES if s[0] != clave]
        _SOLICITUDES_PENDIENTES.append(
            (clave, descripcion, ahora + CADUCIDAD_SOLICITUD_SEG,
             canales_ok))
    return descripcion


def registrar_solicitud_confirmacion(clave, descripcion, canal=None):
    """[1.7.32] API pública para agente de archivos y casa inteligente:
    registran su pendiente en la MISMA autorización backend de un solo
    uso, ligada a la acción y al canal de origen, en vez de fiarse de
    un afirmativo suelto. [1.7.34 P1-01-B] Solo acepta `canal=` (el
    origen real); pasar `canales=` es imposible (TypeError) y sin
    canal verificable no se registra nada."""
    return _registrar_solicitud(clave, descripcion, canal=canal)


def consumir_autorizacion(clave):
    """[1.7.32] Consume (un solo uso) la autorización de `clave`."""
    return _consumir_autorizacion(clave)


def cancelar_solicitud(clave):
    """Cancela la solicitud/autorización de `clave` si existía."""
    with _BLOQUEO_AUTORIZACIONES:
        _SOLICITUDES_PENDIENTES[:] = [
            s for s in _SOLICITUDES_PENDIENTES if s[0] != clave]
        _AUTORIZACIONES.pop(clave, None)


def _consumir_autorizacion(clave):
    """True si hay una autorización vigente para `clave`: la CONSUME (un
    solo uso). False si no hay o si caducó."""
    ahora = time.monotonic()
    with _BLOQUEO_AUTORIZACIONES:
        _limpiar_caducados(ahora)
        if clave in _AUTORIZACIONES:
            del _AUTORIZACIONES[clave]
            return True
    return False


def _normalizar_respuesta(texto):
    texto = str(texto or '').strip().lower()
    texto = re.sub(r'[.!¡¿?,"\'«»()]+', ' ', texto)
    return re.sub(r'\s+', ' ', texto).strip()


def procesar_respuesta_usuario(texto, canal='chat'):
    """Observa una respuesta REAL del usuario y la liga a su canal.

    [1.7.32 P1-01] `canal` tiene que ser uno de CANALES_CONFIRMACION
    ('voz', 'telefono', 'gesto', 'chat'); cualquier otro origen —en
    especial texto generado por el modelo— devuelve None sin tocar las
    solicitudes. Un afirmativo solo autoriza la solicitud pendiente más
    reciente que admita ESE canal; un negativo solo cancela una que lo
    admita. La autorización resultante es de un solo uso y caduca.
    """
    canal_ok = str(canal or '').strip().lower()
    if canal_ok not in CANALES_CONFIRMACION:
        return None
    normalizado = _normalizar_respuesta(texto)
    if not normalizado:
        return None
    ahora = time.monotonic()
    with _BLOQUEO_AUTORIZACIONES:
        _limpiar_caducados(ahora)
        if normalizado in _NEGATIVOS:
            for i in range(len(_SOLICITUDES_PENDIENTES) - 1, -1, -1):
                if canal_ok in _SOLICITUDES_PENDIENTES[i][3]:
                    del _SOLICITUDES_PENDIENTES[i]
                    break
            return None
        if normalizado in _AFIRMATIVOS:
            for i in range(len(_SOLICITUDES_PENDIENTES) - 1, -1, -1):
                clave, descripcion, _exp, canales = \
                    _SOLICITUDES_PENDIENTES[i]
                if canal_ok in canales:
                    del _SOLICITUDES_PENDIENTES[i]
                    _AUTORIZACIONES[clave] = (
                        ahora + CADUCIDAD_AUTORIZACION_SEG)
                    return descripcion
    return None


def hay_solicitud_pendiente(canal=None):
    """True si hay una confirmación esperando el «sí» del usuario
    (1.7.30: el pulgar arriba de gestos solo confirma entonces, y
    lo hace por `procesar_respuesta_usuario`, la misma autorización
    backend de un solo uso)."""
    with _BLOQUEO_AUTORIZACIONES:
        _limpiar_caducados(time.monotonic())
        if canal is None:
            return bool(_SOLICITUDES_PENDIENTES)
        canal_ok = str(canal or '').strip().lower()
        return any(canal_ok in s[3] for s in _SOLICITUDES_PENDIENTES)


def _limpiar_autorizaciones():
    """Vacía solicitudes y autorizaciones. Solo para tests."""
    with _BLOQUEO_AUTORIZACIONES:
        _SOLICITUDES_PENDIENTES.clear()
        _AUTORIZACIONES.clear()


# ------------------------------------------------------------------- ejecutor
class _SystemExecutor:
    """Ejecutor real: en Windows hace el trabajo, en Linux solo lo que
    tiene sentido (abrir programas/archivos) y el resto devuelve error
    claro a través de `run_powershell`/`run_command`."""

    is_windows = sys.platform == 'win32'

    def which(self, nombre):
        return shutil.which(nombre)

    def exists(self, ruta):
        return os.path.exists(ruta)

    def launch(self, objetivo, args=None, as_admin=False):
        args = list(args or [])
        if self.is_windows:
            if as_admin:
                script = ("Start-Process -FilePath '{}' -Verb RunAs"
                          .format(str(objetivo).replace("'", "''")))
                return self.run_powershell(script)
            proceso.Popen([str(objetivo)] + args, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, flags_extra=(subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP),
                             close_fds=True)
            return f'Abierto: {objetivo}'
        proceso.Popen([str(objetivo)] + args, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True,
                         close_fds=True)
        return f'Abierto: {objetivo}'

    def open_path(self, ruta):
        if self.is_windows:
            os.startfile(str(ruta))  # noqa: S606 - ruta ya validada por el llamador
            return f'Abierto: {ruta}'
        proceso.Popen(['xdg-open', str(ruta)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True,
                         close_fds=True)
        return f'Abierto: {ruta}'

    def ruta_final(self, ruta):
        """Ruta final del objeto en Windows real: abre un handle y lee su
        ruta final con GetFinalPathNameByHandleW, que resuelve los puntos
        de reanálisis (symlinks/junctions). Lanza RuntimeError si el
        destino no se puede comprobar. Solo Windows real (1.7.20 P2-02)."""
        if not self.is_windows:
            raise RuntimeError('la verificación del destino final solo existe en Windows')
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        GENERIC_READ = 0x80000000
        FILE_SHARE_READ = 0x00000001
        FILE_SHARE_WRITE = 0x00000002
        FILE_SHARE_DELETE = 0x00000004
        OPEN_EXISTING = 3
        FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
        CreateFileW = kernel32.CreateFileW
        CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                                wintypes.HANDLE]
        CreateFileW.restype = wintypes.HANDLE
        GetFinalPathNameByHandleW = kernel32.GetFinalPathNameByHandleW
        GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                              wintypes.DWORD, wintypes.DWORD]
        GetFinalPathNameByHandleW.restype = wintypes.DWORD
        CloseHandle = kernel32.CloseHandle
        CloseHandle.argtypes = [wintypes.HANDLE]
        CloseHandle.restype = wintypes.BOOL
        handle = CreateFileW(str(ruta), GENERIC_READ,
                             FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                             None, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, None)
        if handle in (None, INVALID_HANDLE_VALUE):
            raise RuntimeError(f'no pude abrir "{ruta}" para comprobar su destino final')
        try:
            buf = ctypes.create_unicode_buffer(32768)
            n = GetFinalPathNameByHandleW(handle, buf, len(buf), 0)
            if n == 0 or n >= len(buf):
                raise RuntimeError(f'no pude leer la ruta final de "{ruta}"')
            final = buf.value
            if final.startswith('\\\\?\\'):
                final = final[4:]
            return final
        finally:
            CloseHandle(handle)

    def close_program(self, exe_nombre):
        """Cierre SUAVE de un programa de la allowlist (1.7.25): pide a
        cada ventana que se cierre (CloseMainWindow), como pulsar la X,
        para que el programa pueda preguntar si guardar. Nunca mata el
        proceso (nada de Stop-Process -Force): si no se cierra solo, se
        dice y se deja en paz. `exe_nombre` sale de PROGRAMAS, nunca de
        texto libre del modelo."""
        proceso = exe_nombre[:-4] if exe_nombre.lower().endswith('.exe') \
            else exe_nombre
        script = (
            "$p = Get-Process -Name '" + proceso.replace("'", "''") +
            "' -ErrorAction SilentlyContinue; "
            "if (-not $p) { 'no-estaba-abierto' } else { "
            "$p | ForEach-Object { [void]$_.CloseMainWindow() }; "
            "Start-Sleep -Milliseconds 800; "
            "if (Get-Process -Name '" + proceso.replace("'", "''") +
            "' -ErrorAction SilentlyContinue) { 'sigue-abierto' } "
            "else { 'cerrado' } }")
        return self.run_powershell(script)

    def screenshot(self, destino):
        """Captura de pantalla a un PNG (1.7.25) con System.Drawing,
        sin instalar nada. `destino` lo genera el código (carpeta
        Imágenes del usuario + marca de tiempo), nunca el modelo."""
        script = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
            "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
            "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
            "$g = [System.Drawing.Graphics]::FromImage($bmp); "
            "$g.CopyFromScreen($b.X, $b.Y, 0, 0, $bmp.Size); "
            "$bmp.Save('" + str(destino).replace("'", "''") +
            "', [System.Drawing.Imaging.ImageFormat]::Png); "
            "$g.Dispose(); $bmp.Dispose(); 'capturada'")
        return self.run_powershell(script)

    def run_powershell(self, script):
        if not self.is_windows:
            raise RuntimeError('esta acción solo funciona en Windows')
        proc = proceso.run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
            capture_output=True, text=True, timeout=60)
        salida = (proc.stdout or '') + (proc.stderr or '')
        if proc.returncode != 0:
            raise RuntimeError(salida.strip() or f'PowerShell devolvió {proc.returncode}')
        return salida.strip() or 'Hecho.'

    def run_command(self, argv):
        if not self.is_windows:
            raise RuntimeError('esta acción solo funciona en Windows')
        proc = proceso.run(list(argv), capture_output=True, text=True, timeout=60)
        salida = (proc.stdout or '') + (proc.stderr or '')
        if proc.returncode != 0:
            raise RuntimeError(salida.strip() or f'el comando devolvió {proc.returncode}')
        return salida.strip() or 'Hecho.'


def _executor(executor):
    return executor if executor is not None else _SystemExecutor()


# ------------------------------------------------------------- abrir programas
# Alias en minúsculas → (exe, rutas típicas de instalación en Windows).
# Fortnite se abre con su lanzador (Epic Games): el cliente directo no
# arranca solo sin el lanzador.
PROGRAMAS = {
    'fortnite': ('EpicGamesLauncher.exe', [
        r'C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe',
        r'C:\Program Files\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe']),
    'epic games': ('EpicGamesLauncher.exe', [
        r'C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe',
        r'C:\Program Files\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe']),
    'chrome': ('chrome.exe', [
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe']),
    'firefox': ('firefox.exe', [
        r'C:\Program Files\Mozilla Firefox\firefox.exe',
        r'C:\Program Files (x86)\Mozilla Firefox\firefox.exe']),
    'edge': ('msedge.exe', [
        r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe']),
    'spotify': ('Spotify.exe', [
        os.path.expandvars(r'%APPDATA%\Spotify\Spotify.exe')]),
    'vs code': ('Code.exe', [
        r'C:\Program Files\Microsoft VS Code\Code.exe',
        os.path.expandvars(r'%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe')]),
    'code': ('Code.exe', [
        r'C:\Program Files\Microsoft VS Code\Code.exe',
        os.path.expandvars(r'%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe')]),
    'visual studio code': ('Code.exe', [
        r'C:\Program Files\Microsoft VS Code\Code.exe']),
    'bloc de notas': ('notepad.exe', []),
    'notepad': ('notepad.exe', []),
    'calculadora': ('calc.exe', []),
    'explorador': ('explorer.exe', []),
    'explorador de archivos': ('explorer.exe', []),
    'discord': ('Discord.exe', [
        os.path.expandvars(r'%LOCALAPPDATA%\Discord\app-1.0.0\Discord.exe')]),
    'steam': ('steam.exe', [
        r'C:\Program Files (x86)\Steam\steam.exe',
        r'C:\Program Files\Steam\steam.exe']),
    'obs': ('obs64.exe', [
        r'C:\Program Files\obs-studio\bin\64bit\obs64.exe']),
    'paint': ('mspaint.exe', []),
    'terminal': ('wt.exe', []),
    'cmd': ('cmd.exe', []),
    'powershell': ('powershell.exe', []),
    'word': ('WINWORD.EXE', []),
    'excel': ('EXCEL.EXE', []),
    'powerpoint': ('POWERPNT.EXE', []),
}


def _normalizar_nombre(nombre):
    return re.sub(r'\s+', ' ', str(nombre or '').strip().lower())


def _alias_conocidos():
    return ', '.join(sorted({alias.title() for alias in PROGRAMAS}))


def abrir_programa(nombre, como_admin=False, confirmado=False, executor=None,
                   canal=None):
    """Abre un programa conocido por su nombre. SOLO los alias de la
    allowlist PROGRAMAS: cualquier .exe fuera de ella se rechaza, nunca se
    busca el nombre crudo en el PATH (1.7.19 P2). Como admin exige una
    autorización del backend (ver `procesar_respuesta_usuario`): el
    parámetro `confirmado` del modelo YA NO autoriza nada por sí solo y se
    ignora (se conserva solo por compatibilidad)."""
    nombre_limpio = _normalizar_nombre(nombre)
    motivo = _rechazo_prohibido(nombre_limpio)
    if motivo:
        return _texto_rechazo(motivo)
    if not nombre_limpio:
        return 'Error: dime qué programa quieres abrir.'
    if _como_bool(como_admin):
        clave = _clave_admin(nombre_limpio)
        if not _consumir_autorizacion(clave):
            return _registrar_solicitud(
                clave,
                f'Para abrir "{nombre_limpio}" como administrador necesito que lo '
                'confirmes: es un permiso alto y no lo uso sin tu "sí" explícito. '
                '¿Lo abro como administrador?', canal=canal)
    exe = _executor(executor)
    intentado = []
    clave = PROGRAMAS.get(nombre_limpio)
    if not clave:
        return (f'No conozco el programa "{nombre_limpio}": solo puedo abrir '
                f'los de la lista ({_alias_conocidos()}). Si quieres abrir '
                'otro, dime cuál y lo añado a la lista; no abro ejecutables '
                'que no estén en ella.')
    exe_nombre, rutas_tipicas = clave
    ruta = exe.which(exe_nombre)
    intentado.append(f'buscar "{exe_nombre}" en el PATH')
    if ruta:
        return exe.launch(ruta, as_admin=_como_bool(como_admin))
    for ruta_tipica in rutas_tipicas:
        intentado.append(f'buscar "{ruta_tipica}"')
        if exe.exists(ruta_tipica):
            return exe.launch(ruta_tipica, as_admin=_como_bool(como_admin))
    return (f'No encontré el programa "{nombre_limpio}". Lo intenté así: '
            + '; '.join(intentado) + '. Si está instalado con otro nombre, '
            'dime el nombre exacto del ejecutable.')


# ------------------------------------------------------- abrir archivo/carpeta
CARPETAS_SEGURAS = ('documentos', 'documents', 'escritorio', 'desktop',
                    'descargas', 'downloads', 'imágenes', 'imagenes', 'pictures',
                    'música', 'musica', 'music', 'vídeos', 'videos')
CARPETAS_SISTEMA = ('windows', 'system32', 'syswow64', 'program files',
                    'program files (x86)', 'programdata', 'appdata',
                    'system volume information', '$recycle.bin', 'recycler',
                    'perflogs', 'recovery')


def _es_ruta_windows(ruta):
    """True si la ruta tiene forma Windows (unidad `C:\…`, UNC `\\…` o
    barras invertidas). En Linux los tests simulan Windows con rutas así."""
    texto = str(ruta or '')
    return bool(re.match(r'^[A-Za-z]:[\\/]', texto) or texto.startswith('\\\\')
                or '\\' in texto)


class ErrorResolucionRuta(Exception):
    """La ruta no pudo resolverse de forma comprobable: fail-closed, la
    apertura se rechaza en vez de clasificar a ciegas (1.7.20 P2-01)."""


def _resolver_ruta(ruta, resolver=None):
    """Resuelve una ruta ANTES de clasificarla: `..`, symlinks y junctions.

    Fail-closed (1.7.20 P2-01): si la resolución REAL falla, se lanza
    ErrorResolucionRuta y la apertura se rechaza; NUNCA se cae a una
    normalización léxica como sustituto de una comprobación de seguridad.
    El fallback léxico (`ntpath.normpath`) existe SOLO para rutas Windows
    simuladas en Linux (plataforma != 'win32'), que es como los tests
    simulan Windows: ahí no hay sistema de archivos Windows real que
    resolver. El `resolver` opcional solo existe para los tests: simula un
    symlink o junction sin tocar el sistema de archivos; si falla, también
    es error de resolución.
    """
    texto = str(ruta or '').strip()
    if resolver is not None:
        try:
            return str(resolver(texto))
        except ErrorResolucionRuta:
            raise
        except Exception as exc:
            raise ErrorResolucionRuta(
                f'no pude comprobar a dónde apunta "{texto}": {exc}') from exc
    if _es_ruta_windows(texto):
        if sys.platform == 'win32':
            try:
                return str(Path(texto).resolve())
            except Exception as exc:
                raise ErrorResolucionRuta(
                    f'no pude resolver "{texto}" en Windows ({exc}): sin '
                    'comprobar su destino real no la abro') from exc
        return ntpath.normpath(texto)
    try:
        return str(Path(texto).resolve())
    except Exception as exc:
        raise ErrorResolucionRuta(
            f'no pude resolver "{texto}" ({exc}): sin comprobar su destino '
            'real no la abro') from exc


def _partes_ruta(ruta):
    return [p for p in re.split(r'[\\/]+', str(ruta).strip().lower()) if p]


def _clasificar_ruta(ruta, home):
    """'sistema' (siempre rechazada), 'segura' (se abre) o 'externa'
    (exige autorización del backend). `ruta` y `home` deben venir YA
    RESUELTAS por `_resolver_ruta`: así un `..` o un enlace que sale de
    una carpeta segura no se clasifica 'segura' (1.7.19 P2)."""
    partes = _partes_ruta(ruta)
    if any(p in CARPETAS_SISTEMA for p in partes):
        return 'sistema'
    home_partes = _partes_ruta(home)
    if len(partes) > len(home_partes) and partes[:len(home_partes)] == home_partes:
        resto = partes[len(home_partes):]
        if resto and resto[0] in CARPETAS_SEGURAS:
            return 'segura'
    return 'externa'


def _mensaje_sistema(ruta_limpia):
    return (f'No puedo abrir "{ruta_limpia}": es una carpeta del sistema '
            'de Windows y MATEO no toca nunca esas carpetas, ni con '
            'confirmación. Si buscas algo concreto, dime qué archivo es '
            'y lo buscamos en tus carpetas.')


def _mensaje_fuera(ruta_limpia):
    return (f'"{ruta_limpia}" está fuera de tus carpetas habituales '
            '(Documentos, Escritorio, Descargas, Imágenes, Música, Vídeos). '
            '¿Confirmas que quieres abrirla? Respóndeme "sí" y la abro.')


def _resolver_clasificar_y_autorizar(ruta_limpia, casa_resuelta, resolver,
                                     clave_autorizada, canal=None):
    """Una pasada de validación: resuelve, clasifica y, si es externa,
    exige autorización del backend. Devuelve (ruta_resuelta, clave) en
    éxito, o (None, mensaje) si hay que rechazar o preguntar. Lanza
    ErrorResolucionRuta si la ruta no se puede resolver de forma
    comprobable. `clave_autorizada` es la clave ya autorizada en esta
    misma apertura (si la segunda pasada ve el mismo destino, no se
    consume otra autorización)."""
    ruta_resuelta = _resolver_ruta(ruta_limpia, resolver)
    clase = _clasificar_ruta(ruta_resuelta, casa_resuelta)
    if clase == 'sistema':
        return None, _mensaje_sistema(ruta_limpia)
    if clase == 'externa':
        clave = _clave_ruta(ruta_resuelta)
        if clave == clave_autorizada:
            return ruta_resuelta, clave
        if _consumir_autorizacion(clave):
            return ruta_resuelta, clave
        return None, _registrar_solicitud(clave, _mensaje_fuera(ruta_limpia),
                                          canal=canal)
    return ruta_resuelta, clave_autorizada


def _destino_efectivo(exe, ruta_resuelta, casa_resuelta, clave_autorizada,
                      canal=None):
    """Verificación del destino efectivo en Windows real (1.7.20 P2-02):
    abre un handle al objeto y lee su ruta final
    (GetFinalPathNameByHandle, vía `executor.ruta_final`), que resuelve
    los puntos de reanálisis. Devuelve (ruta_final, None) si todo sigue
    autorizado, o (None, mensaje) si hay que rechazar o preguntar. Si el
    ejecutor no tiene `ruta_final`, devuelve la ruta tal cual: la doble
    validación por resolución sigue aplicando. Si el destino no se puede
    comprobar, error (fail-closed)."""
    verificar = getattr(exe, 'ruta_final', None)
    if not exe.is_windows or verificar is None:
        return ruta_resuelta, None
    try:
        destino = str(verificar(ruta_resuelta))
    except Exception as exc:
        return None, (f'No pude comprobar el destino real de "{ruta_resuelta}" '
                      f'({exc}): por seguridad no lo abro.')
    clase = _clasificar_ruta(destino, casa_resuelta)
    if clase == 'sistema':
        return None, ('No puedo abrirlo: su destino real es una carpeta del '
                      'sistema de Windows y MATEO no toca nunca esas carpetas.')
    if clase == 'externa':
        clave = _clave_ruta(destino)
        if clave == clave_autorizada:
            return destino, None
        if _consumir_autorizacion(clave):
            return destino, None
        return None, _registrar_solicitud(
            clave,
            'Su destino real está fuera de tus carpetas habituales '
            '(Documentos, Escritorio, Descargas, Imágenes, Música, Vídeos). '
            '¿Confirmas que quieres abrirlo? Respóndeme "sí" y lo abro.',
            canal=canal)
    return destino, None


def abrir_archivo_o_carpeta(ruta, confirmado=False, executor=None, home=None,
                            resolver=None, canal=None):
    """Abre un archivo o una carpeta. Solo abre: nunca borra, mueve ni
    modifica nada. La ruta se RESUELVE antes de clasificar y se abre la
    ruta YA RESUELTA; si la resolución real falla, la apertura se RECHAZA
    (fail-closed, 1.7.20 P2-01): nunca se clasifica una ruta que no se
    pudo comprobar. Antes de abrir se vuelve a resolver y clasificar, y
    en Windows real se verifica el destino efectivo con el objeto ya
    abierto (GetFinalPathNameByHandle), para estrechar la ventana entre
    validación y apertura (1.7.20 P2-02). Límite honesto: la atomicidad
    total no existe con os.startfile — entre la última comprobación y la
    apertura queda una ventana de microsegundos en la que un proceso local
    con acceso de escritura a la carpeta podría, en teoría, sustituir el
    destino; la mitigación la reduce al mínimo y comprueba el destino
    efectivo justo antes de abrir, pero no la elimina por completo. Fuera
    de las carpetas seguras exige una autorización del backend (ver
    `procesar_respuesta_usuario`); el parámetro `confirmado` del modelo YA
    NO autoriza nada por sí solo y se ignora (se conserva solo por
    compatibilidad)."""
    ruta_limpia = str(ruta or '').strip()
    motivo = _rechazo_prohibido(ruta_limpia)
    if motivo:
        return _texto_rechazo(motivo)
    if not ruta_limpia:
        return 'Error: dime qué archivo o carpeta quieres abrir.'
    casa = str(home or Path.home())
    try:
        casa_resuelta = _resolver_ruta(casa, resolver)
    except ErrorResolucionRuta as exc:
        return (f'No pude comprobar tu carpeta de inicio: {exc}. '
                'Por seguridad no abro nada sin comprobar el destino real.')
    try:
        ruta_resuelta, clave = _resolver_clasificar_y_autorizar(
            ruta_limpia, casa_resuelta, resolver, None, canal=canal)
    except ErrorResolucionRuta as exc:
        return (f'No pude comprobar a dónde apunta "{ruta_limpia}": {exc}. '
                'Por seguridad no la abro sin comprobar su destino real.')
    if ruta_resuelta is None:
        return clave  # mensaje: rechazo de sistema o pregunta por externa
    exe = _executor(executor)
    # Segunda validación INMEDIATAMENTE antes de abrir (1.7.20 P2-02): se
    # vuelve a resolver y clasificar; si el destino cambió entre
    # validaciones, se aborta o se vuelve a pedir autorización.
    try:
        ruta_resuelta2, clave2 = _resolver_clasificar_y_autorizar(
            ruta_limpia, casa_resuelta, resolver, clave, canal=canal)
    except ErrorResolucionRuta as exc:
        return (f'No pude volver a comprobar a dónde apunta "{ruta_limpia}": '
                f'{exc}. Por seguridad no la abro.')
    if ruta_resuelta2 is None:
        return clave2
    if not exe.exists(ruta_resuelta2):
        return f'No existe "{ruta_resuelta2}": revisa la ruta y dime la correcta.'
    ruta_final, mensaje = _destino_efectivo(exe, ruta_resuelta2,
                                            casa_resuelta, clave2,
                                            canal=canal)
    if mensaje is not None:
        return mensaje
    return exe.open_path(ruta_final)

# ------------------------------------------------------------------ ajustes
# Plantillas fijas de PowerShell: el único hueco es `{valor}`, que se rellena
# solo después de validar (entero en rango o enum). Ningún texto del modelo
# llega nunca a PowerShell.
_PLANTILLA_VOLUMEN = (
    "Add-Type -TypeDefinition @'\n"
    "using System; using System.Runtime.InteropServices;\n"
    "[Guid(\"5CDF2C82-841E-4546-9722-0CF74078229A\"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
    "interface IAudioEndpointVolume { int SetMasterVolumeLevelScalar(float fLevel, Guid g); }\n"
    "[Guid(\"BCDE0395-E52F-467C-8E3D-C4579291692E\"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
    "interface IMMDeviceEnumerator { int GetDefaultAudioEndpoint(int f, int r, out IMMDevice d); }\n"
    "[Guid(\"D666063F-1587-4E43-81F1-B948E807363F\"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
    "interface IMMDevice { int Activate(ref Guid i, int c, IntPtr p, [MarshalAs(UnmanagedType.IUnknown)] out object o); }\n"
    "public class Vol { public static void Set(int pct) { var e = (IMMDeviceEnumerator)Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid(\"BCDE0395-E52F-467C-8E3D-C4579291692E\"))); IMMDevice d; e.GetDefaultAudioEndpoint(0, 0, out d); Guid iid = new Guid(\"5CDF2C82-841E-4546-9722-0CF74078229A\"); object v; d.Activate(ref iid, 23, IntPtr.Zero, out v); ((IAudioEndpointVolume)v).SetMasterVolumeLevelScalar(pct / 100f, Guid.Empty); } }\n"
    "'@; [Vol]::Set({valor})"
)
_PLANTILLA_BRILLO = ("(Get-WmiObject -Namespace root/WMI "
                     "-Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {valor})")
_PLANTILLA_MODO_OSCURO = (
    "Set-ItemProperty -Path 'HKCU:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize' "
    "-Name 'AppsUseLightTheme' -Value {valor}; "
    "Set-ItemProperty -Path 'HKCU:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize' "
    "-Name 'SystemUsesLightTheme' -Value {valor}")
_PLANTILLA_WIFI = "Get-NetAdapter -Name 'Wi-Fi*' | {accion}-NetAdapter -Confirm:$false"
_PLANTILLA_BLUETOOTH = "Get-PnpDevice -Class Bluetooth | {accion}-PnpDevice -Confirm:$false"

_AJUSTES = ('volumen', 'brillo', 'modo_oscuro', 'wifi', 'bluetooth')
_VALORES_ENCENDIDO = ('on', 'encendido', 'enciende', 'activar', 'activo', 'sí', 'si')
_VALORES_APAGADO = ('off', 'apagado', 'apaga', 'desactivar', 'inactivo', 'no')


def _entero_en_rango(valor, minimo=0, maximo=100):
    try:
        numero = int(str(valor).strip())
    except (TypeError, ValueError):
        return None
    if str(valor).strip() != str(numero):
        return None
    if minimo <= numero <= maximo:
        return numero
    return None


def ajustar_windows(ajuste, valor, executor=None):
    """Ajusta volumen (0-100), brillo (0-100), modo oscuro/claro, Wi-Fi o
    Bluetooth. Wi-Fi/Bluetooth pueden pedir elevación: si Windows lo exige,
    se devuelve el error tal cual, sin reintentar como admin."""
    texto = f'{ajuste} {valor}'
    motivo = _rechazo_prohibido(texto)
    if motivo:
        return _texto_rechazo(motivo)
    ajuste_limpio = _normalizar_nombre(ajuste)
    if ajuste_limpio not in _AJUSTES:
        return (f'No conozco el ajuste "{ajuste}". Puedo ajustar: volumen '
                '(0-100), brillo (0-100), modo oscuro/claro, Wi-Fi y Bluetooth.')
    exe = _executor(executor)
    if not exe.is_windows:
        return (f'El ajuste "{ajuste_limpio}" solo funciona en Windows: aquí '
                'estoy en Linux y no hay volumen, brillo ni Wi-Fi de Windows '
                'que ajustar.')
    valor_txt = str(valor or '').strip().lower()
    if ajuste_limpio in ('volumen', 'brillo'):
        numero = _entero_en_rango(valor)
        if numero is None:
            return (f'El {ajuste_limpio} va de 0 a 100 con un número entero: '
                    f'"{valor}" no vale. Dime un número, por ejemplo 50.')
        plantilla = _PLANTILLA_VOLUMEN if ajuste_limpio == 'volumen' else _PLANTILLA_BRILLO
        script = plantilla.replace('{valor}', str(numero))
        etiqueta = f'{ajuste_limpio} al {numero} %'
    elif ajuste_limpio == 'modo_oscuro':
        if valor_txt in ('oscuro', 'dark', 'on') or valor_txt in _VALORES_ENCENDIDO:
            numero, etiqueta = 0, 'modo oscuro activado'
        elif valor_txt in ('claro', 'light', 'off') or valor_txt in _VALORES_APAGADO:
            numero, etiqueta = 1, 'modo claro activado'
        else:
            return ('El modo va en "oscuro" o "claro". Dime cuál de los dos quieres.')
        script = _PLANTILLA_MODO_OSCURO.replace('{valor}', str(numero))
    else:
        if valor_txt in _VALORES_ENCENDIDO:
            accion, etiqueta = 'Enable', f'{ajuste_limpio} encendido'
        elif valor_txt in _VALORES_APAGADO:
            accion, etiqueta = 'Disable', f'{ajuste_limpio} apagado'
        else:
            return (f'Para {ajuste_limpio} dime "on" o "off".')
        plantilla = _PLANTILLA_WIFI if ajuste_limpio == 'wifi' else _PLANTILLA_BLUETOOTH
        script = plantilla.replace('{accion}', accion)
    try:
        exe.run_powershell(script)
    except Exception as exc:
        mensaje = str(exc)
        if 'elev' in mensaje.lower() or 'acceso denegado' in mensaje.lower() or 'access is denied' in mensaje.lower():
            return (f'Windows pide permisos de administrador para {etiqueta} '
                    'y no voy a elevarme solo. Si quieres, ábrelo tú como '
                    'administrador o confírmame que lo haga con elevación.')
        return f'No pude aplicar el ajuste ({etiqueta}): {mensaje}'
    return f'Listo: {etiqueta}.'


# ------------------------------------------------------------- acciones sistema
_ACCIONES_SISTEMA = {
    'bloquear': (['rundll32.exe', 'user32.dll,LockWorkStation'], 'equipo bloqueado'),
    'suspender': (['rundll32.exe', 'powrprof.dll,SetSuspendState', '0,1,0'], 'equipo en suspensión'),
    'reiniciar': (['shutdown', '/r', '/t', '5'], 'equipo reiniciándose en 5 segundos'),
    'apagar': (['shutdown', '/s', '/t', '5'], 'equipo apagándose en 5 segundos'),
}


def accion_sistema(accion, confirmado=False, executor=None, canal=None):
    """Bloquear, suspender, reiniciar o apagar. SIEMPRE exige una
    autorización del backend (ver `procesar_respuesta_usuario`): sin el
    "sí" real del usuario en el chat no se ejecuta nada. El parámetro
    `confirmado` del modelo YA NO autoriza nada por sí solo y se ignora
    (se conserva solo por compatibilidad)."""
    accion_limpia = _normalizar_nombre(accion)
    motivo = _rechazo_prohibido(accion_limpia)
    if motivo:
        return _texto_rechazo(motivo)
    if accion_limpia not in _ACCIONES_SISTEMA:
        return ('No conozco esa acción. Puedo: bloquear, suspender, reiniciar '
                'o apagar el equipo, siempre con tu confirmación antes.')
    clave = _clave_sistema(accion_limpia)
    if not _consumir_autorizacion(clave):
        verbo = {'bloquear': 'bloquear el equipo',
                 'suspender': 'poner el equipo en suspensión',
                 'reiniciar': 'reiniciar el equipo',
                 'apagar': 'apagar el equipo'}[accion_limpia]
        return _registrar_solicitud(
            clave,
            f'¿Confirmas que quieres {verbo}? Es una acción del sistema '
            'y no la ejecuto sin tu "sí" explícito. Respóndeme "sí" y la hago.',
            canal=canal)
    exe = _executor(executor)
    if not exe.is_windows:
        return (f'La acción "{accion_limpia}" solo funciona en Windows: aquí '
                'estoy en Linux y no puedo bloquear, suspender, reiniciar ni '
                'apagar el equipo.')
    argv, etiqueta = _ACCIONES_SISTEMA[accion_limpia]
    try:
        exe.run_command(argv)
    except Exception as exc:
        return f'No pude {accion_limpia} el equipo: {exc}'
    return f'Listo: {etiqueta}.'


# ------------------------------------------- cerrar / captura / buscar (1.7.25)
def cerrar_programa(nombre, executor=None, canal=None):
    """Cierra un programa de la allowlist, SIEMPRE con autorización del
    backend (1.7.25): cerrar puede perder trabajo sin guardar, así que
    se pregunta antes igual que apagar. El cierre es suave
    (CloseMainWindow): el programa puede preguntar si guardar y nunca
    se mata el proceso a la fuerza."""
    nombre_limpio = _normalizar_nombre(nombre)
    motivo = _rechazo_prohibido(nombre_limpio)
    if motivo:
        return _texto_rechazo(motivo)
    clave_programa = PROGRAMAS.get(nombre_limpio)
    if not clave_programa:
        return (f'No conozco el programa "{nombre_limpio}": solo puedo '
                f'cerrar los de la lista ({_alias_conocidos()}).')
    clave = _clave_cerrar(nombre_limpio)
    if not _consumir_autorizacion(clave):
        return _registrar_solicitud(
            clave,
            f'¿Confirmas que quieres cerrar "{nombre_limpio}"? Si tiene '
            'trabajo sin guardar podría perderse. Respóndeme "sí" y lo '
            'cierro con suavidad, sin matar el proceso.', canal=canal)
    exe = _executor(executor)
    if not exe.is_windows:
        return ('Cerrar programas solo funciona en Windows: aquí estoy '
                'en Linux.')
    try:
        resultado = exe.close_program(clave_programa[0])
    except Exception as exc:
        return f'No pude cerrar "{nombre_limpio}": {exc}'
    resultado = str(resultado or '').strip()
    if resultado == 'no-estaba-abierto':
        return f'"{nombre_limpio}" no estaba abierto, Mateo.'
    if resultado == 'sigue-abierto':
        return (f'Le pedí a "{nombre_limpio}" que se cerrara, pero sigue '
                'abierto: probablemente está esperando que guardes algo. '
                'No lo mato a la fuerza.')
    return f'Listo: "{nombre_limpio}" cerrado.'


def captura_pantalla(destino=None, executor=None, home=None):
    """Captura de pantalla guardada como PNG en Imágenes/Capturas MATEO
    (1.7.25). No necesita confirmación: no destruye nada y el archivo
    queda en una carpeta del usuario, con nombre por fecha y hora."""
    exe = _executor(executor)
    if not exe.is_windows:
        return ('La captura de pantalla solo funciona en Windows: aquí '
                'estoy en Linux.')
    if destino is None:
        import datetime as _dt
        carpeta = Path(home or Path.home()) / 'Pictures' / 'Capturas MATEO'
        carpeta.mkdir(parents=True, exist_ok=True)
        marca = _dt.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
        destino = carpeta / f'captura-{marca}.png'
    try:
        exe.screenshot(str(destino))
    except Exception as exc:
        return f'No pude hacer la captura: {exc}'
    return f'Captura guardada en {destino}.'


_CARPETAS_CONOCIDAS = {
    'descargas': ('Downloads', 'Descargas'),
    'documentos': ('Documents', 'Documentos'),
    'escritorio': ('Desktop', 'Escritorio'),
    'imagenes': ('Pictures', 'Imágenes', 'Imagenes'),
    'musica': ('Music', 'Música', 'Musica'),
    'videos': ('Videos', 'Vídeos'),
}


def abrir_carpeta_conocida(nombre, executor=None, home=None):
    """Abre Descargas/Documentos/Escritorio/Imágenes/Música/Vídeos por
    su nombre en español (1.7.25), resolviendo el nombre real de la
    carpeta en este equipo y reutilizando la validación de
    `abrir_archivo_o_carpeta` (carpetas seguras, sin confirmación)."""
    clave = _normalizar_nombre(nombre).replace('á', 'a').replace('í', 'i')
    candidatas = _CARPETAS_CONOCIDAS.get(clave)
    if not candidatas:
        return ('Solo conozco estas carpetas: Descargas, Documentos, '
                'Escritorio, Imágenes, Música y Vídeos.')
    casa = Path(home or Path.home())
    for candidata in candidatas:
        ruta = casa / candidata
        if ruta.is_dir():
            return abrir_archivo_o_carpeta(str(ruta), executor=executor,
                                           home=str(casa))
    return (f'No encontré la carpeta de {clave} en {casa}.')


def buscar_archivos(consulta, home=None, limite=10):
    """Busca por nombre en las carpetas habituales (1.7.25): solo lee
    nombres, no abre ni modifica nada, no sigue enlaces simbólicos y
    se detiene tras revisar un número acotado de entradas para no
    colgar la voz recorriendo un disco entero."""
    import unicodedata as _ud

    def sin_acentos(texto):
        return ''.join(ch for ch in _ud.normalize('NFKD', str(texto))
                       if not _ud.combining(ch)).lower()

    terminos = [t for t in sin_acentos(consulta).split() if t]
    if not terminos:
        return 'Dime qué archivo busco, por ejemplo: busca el archivo informe.'
    casa = Path(home or Path.home())
    raices = []
    for candidatas in _CARPETAS_CONOCIDAS.values():
        for candidata in candidatas:
            ruta = casa / candidata
            if ruta.is_dir():
                raices.append(ruta)
                break
    encontrados = []
    revisados = 0
    for raiz in raices:
        for actual, dirs, archivos in os.walk(raiz, followlinks=False):
            dirs[:] = [d for d in dirs
                       if not os.path.islink(os.path.join(actual, d))]
            for archivo in archivos:
                revisados += 1
                if revisados > 30000:
                    break
                nombre_norm = sin_acentos(archivo)
                if all(t in nombre_norm for t in terminos):
                    encontrados.append(str(Path(actual) / archivo))
                    if len(encontrados) >= limite:
                        break
            if len(encontrados) >= limite or revisados > 30000:
                break
        if len(encontrados) >= limite:
            break
    if not encontrados:
        return (f'No encontré ningún archivo con «{consulta}» en '
                'Documentos, Escritorio, Descargas, Imágenes, Música '
                'ni Vídeos.')
    if len(encontrados) == 1:
        return f'Encontré uno: {encontrados[0]}.'
    return (f'Encontré {len(encontrados)}: '
            + '; '.join(encontrados) + '.')
