"""Control multimedia de Jarvis — lógica pura y testeable.

«Pausa la música», «siguiente canción», «canción anterior»: se
resuelven en código, sin pasar por el modelo, enviando la tecla
multimedia de Windows (VK_MEDIA_PLAY_PAUSE y compañía) igual que si
Mateo pulsara la tecla de su teclado. Funciona con lo que esté
sonando —Spotify, el navegador, un reproductor— porque es el sistema
quien reparte la tecla a la sesión multimedia activa.

Solo play/pausa, siguiente y anterior. El volumen y el silencio NO
están aquí: ya los resuelve `core.control_pc.ajustar_windows` (con su
validación 0-100) a través de las rutinas de `jarvis_rutinas`, y
duplicarlo con teclas de volumen sería peor (sin nivel exacto y sin
saber cuánto se movió). «Sube el volumen» devuelve None aquí y lo
atiende esa ruta, como hasta ahora.

Límite honesto: play/pausa es un interruptor (toggle). Windows no
dice por esta vía si algo está sonando o en pausa, así que «pausa la
música» con la música ya pausada la reanuda, igual que pulsar la
tecla. Por eso la respuesta confirmada es neutra («play/pausa») y no
promete un estado que no se ha comprobado.

Seguridad, el mismo patrón que `core/control_pc`: el script de
PowerShell es una plantilla fija y el único hueco es el código de
tecla, un entero de la tabla cerrada de este módulo. Nunca se
interpola texto del usuario ni del modelo. Sin confirmación: es
reversible con otra tecla y no destruye nada. En no-Windows se dice
que no está disponible; no se finge éxito.
"""
from __future__ import annotations

import re
import subprocess
import sys

from services.jarvis import detectar_activacion, normalizar
from core import proceso

# Teclas multimedia virtuales de Windows (winuser.h). Tabla cerrada:
# ejecutar_multimedia solo acepta estas tres acciones.
TECLAS = {
    'play_pause': 0xB3,   # VK_MEDIA_PLAY_PAUSE
    'siguiente': 0xB0,    # VK_MEDIA_NEXT_TRACK
    'anterior': 0xB1,     # VK_MEDIA_PREV_TRACK
}

_RESPUESTAS = {
    'play_pause': 'Listo, Mateo: play/pausa.',
    'siguiente': 'Siguiente canción.',
    'anterior': 'Canción anterior.',
}

# Muletillas que pueden preceder a la orden sin cambiar su sentido.
_PREFIJOS = re.compile(
    r'^(?:oye|eh|hey|hola|por favor|puedes|podrias|quiero que|'
    r'necesito que) +')
_COLA = r'(?: por favor)?$'
# Lo que puede estar sonando. «Pausa el temporizador» NO casa: eso es
# de los recordatorios, no de la música.
_SONANDO = r'(?:musica|cancion|tema|reproduccion|video|spotify)'

_PATRONES = tuple(
    (accion, re.compile(patron))
    for accion, patrones in (
        ('siguiente', (
            # «siguiente canción», «pon la siguiente canción»
            r'^(?:pon |pasa a )?(?:la )?siguiente '
            r'(?:cancion|tema)' + _COLA,
            # «pasa la canción», «salta esta canción», «otra canción»
            r'^(?:pasa|salta|cambia)(?: a)? (?:la|esta|de) '
            r'(?:cancion|tema)' + _COLA,
            r'^otra (?:cancion|tema)' + _COLA,
            r'^cambia de (?:cancion|tema)' + _COLA,
        )),
        ('anterior', (
            # «canción anterior», «pon la canción anterior»
            r'^(?:pon )?(?:la )?(?:cancion|tema) anterior' + _COLA,
            r'^(?:pon )?la anterior (?:cancion|tema)' + _COLA,
            # «regresa la canción», «vuelve a la canción anterior»
            r'^(?:regresa|retrocede) (?:la|esta) (?:cancion|tema)' + _COLA,
            r'^vuelve a la (?:cancion|tema)(?: anterior| de antes)?' +
            _COLA,
            r'^(?:pon )?la (?:cancion|tema) de antes' + _COLA,
        )),
        ('play_pause', (
            # «pausa la música», «detén la canción», «para la música»
            r'^(?:pausa|pausar|deten|detener|para|parar) '
            r'(?:la|el|esta|este) ' + _SONANDO + _COLA,
            # «reanuda la música», «sigue la canción», «que siga…»
            r'^(?:reanuda|reanudar|continua|continuar|sigue|seguir) '
            r'(?:la|el|esta|este) ' + _SONANDO + _COLA,
            r'^que siga (?:la|el) ' + _SONANDO + _COLA,
            # «dale play», «pon play»
            r'^(?:dale|pon) play' + _COLA,
        )),
    )
    for patron in patrones)


def detectar_multimedia(texto):
    """Si la frase es una orden multimedia clara, {'accion',
    'respuesta'} con accion 'play_pause', 'siguiente' o 'anterior' y
    la confirmación breve para decir por voz SI `ejecutar_multimedia`
    la lleva a cabo; si no, None. Conservador: «pausa» a secas,
    «pausa el temporizador», «pon música» o «sube el volumen» (eso
    es de control_pc) devuelven None. Acepta la palabra de activación
    delante aunque lo normal es que ya venga quitada."""
    original = str(texto or '').strip()
    if not original:
        return None
    _activado, resto = detectar_activacion(original)
    norm = _PREFIJOS.sub('', normalizar(resto))
    for accion, patron in _PATRONES:
        if patron.match(norm):
            return {'accion': accion, 'respuesta': _RESPUESTAS[accion]}
    return None


# Plantilla fija de PowerShell, mismo patrón que las de control_pc:
# el único hueco es {codigo}, un entero de TECLAS. keybd_event con
# KEYEVENTF_EXTENDEDKEY (1) al bajar y EXTENDEDKEY|KEYUP (3) al
# subir, como hacen las teclas multimedia físicas.
_PLANTILLA_TECLA = (
    "Add-Type -TypeDefinition @'\n"
    "using System; using System.Runtime.InteropServices;\n"
    "public class TeclaMultimedia { "
    "[DllImport(\"user32.dll\")] public static extern void "
    "keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo); "
    "public static void Pulsar(byte codigo) { "
    "keybd_event(codigo, 0, 1, UIntPtr.Zero); "
    "keybd_event(codigo, 0, 3, UIntPtr.Zero); } }\n"
    "'@; [TeclaMultimedia]::Pulsar({codigo})"
)


def _runner_real(script):
    """PowerShell real, igual que `control_pc._SystemExecutor`:
    sin perfil, sin interacción, timeout y error si devuelve != 0."""
    proc = proceso.run(
        ['powershell', '-NoProfile', '-NonInteractive', '-Command',
         script],
        capture_output=True, text=True, timeout=15)
    if proc.returncode != 0:
        salida = ((proc.stdout or '') + (proc.stderr or '')).strip()
        raise RuntimeError(salida or f'PowerShell devolvió '
                           f'{proc.returncode}')
    return proc.stdout


def ejecutar_multimedia(accion, runner=None, es_windows=None):
    """Envía la tecla multimedia de `accion` y devuelve el mensaje
    para decir por voz. `runner(script)` es inyectable para tests
    (debe lanzar si falla); `es_windows` permite probar la ruta de
    Windows en Linux. Acción desconocida o no-Windows: mensaje
    honesto y no se ejecuta nada. Si el envío falla, se dice el
    error; nunca se finge que sonó."""
    if accion not in TECLAS:
        return ('No conozco esa acción multimedia. Puedo: play/pausa, '
                'siguiente canción y canción anterior.')
    if es_windows is None:
        es_windows = sys.platform == 'win32'
    if not es_windows:
        return ('El control multimedia solo funciona en Windows: aquí '
                'estoy en Linux y no hay tecla multimedia que enviar.')
    script = _PLANTILLA_TECLA.replace('{codigo}', str(TECLAS[accion]))
    try:
        (runner or _runner_real)(script)
    except Exception as exc:
        return f'No pude enviar la tecla multimedia: {exc}'
    return _RESPUESTAS[accion]
