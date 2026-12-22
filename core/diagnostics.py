"""Diagnóstico de MATEO: comprobaciones, informe exportable y registro de fallos.

Todo esto existe por un motivo concreto y poco glamuroso: cuando MATEO lo usa
otra persona, **quien sufre el problema no sabe explicarlo y quien puede
arreglarlo no ve la máquina**. Estas tres piezas acortan esa distancia:

· `run_checks()`            — dice si la instalación está sana, en lenguaje llano.
· `build_report()`          — genera un informe que el usuario puede enviar.
                              NO contiene datos personales: ni conversaciones,
                              ni títulos, ni memorias, ni tareas. Solo versiones,
                              hardware, recuentos y resultados.
· `install_crash_handler()` — si MATEO se cierra solo, deja el motivo escrito.

`main.py --selftest` y el botón «Comprobar instalación» de Ajustes llaman a las
MISMAS comprobaciones: una sola fuente de verdad. Antes estaban dentro de
main.py y la interfaz no podía usarlas.
"""
from __future__ import annotations

import platform
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path


# ----------------------------------------------------------------- comprobaciones
def _check_config():
    from core.config import BACKUPS, DATA, DB, KNOW, MODELS, SETTINGS, load_settings
    settings = load_settings()
    return (f'{len(settings)} ajustes · datos en {DATA} · base de datos '
            f'{"creada" if DB.exists() else "nueva"} · conocimiento en {KNOW} · '
            f'copias en {BACKUPS} · modelos en {MODELS}')


def _check_storage():
    from core.storage import Store
    store = Store()
    try:
        stats = store.stats()
    finally:
        store.close()
    return (f'{stats["chats"]} conversaciones · {stats["messages"]} mensajes · '
            f'{stats["memories"]} memorias · {stats["tasks"]} tareas pendientes')


def _check_models():
    from core.models import ModelManager
    manager = ModelManager()
    models = manager.list()
    runtime = manager.runtime_info()
    if not runtime['installed']:
        return ('Sin motor instalado. Se descargará al instalar el primer modelo. · '
                f'{len(models)} modelo(s)')
    names = ', '.join(m['name'] for m in models[:3]) or 'ninguno'
    extra = f' y {len(models) - 3} más' if len(models) > 3 else ''
    return f'Motor instalado · {len(models)} modelo(s): {names}{extra}'


def _check_knowledge():
    from core.knowledge_index import KnowledgeIndex
    stats = KnowledgeIndex.get().stats()
    if not stats['documents']:
        return 'Sin documentos indexados. Se pueden añadir en Ajustes.'
    return f'{stats["documents"]} documento(s) · {stats["chunks"]} fragmento(s)'


def _check_hardware():
    from core.hardware import detect
    info = detect()
    aceleracion = 'GPU (CUDA)' if info['cuda'] else 'CPU'
    return (f'{info["cpu"]} · {info["ram_gb"]} GB de RAM · GPU: {info["gpu"]} · '
            f'aceleración por {aceleracion} · perfil «{info["profile"]["name"]}»')


def _check_context():
    from core.context import build
    messages = build({'profile': 'General', 'num_ctx': 8192}, [], [], 'hola')
    return f'Se construyen {len(messages)} mensajes de contexto correctamente'


def _check_router():
    from core.router import choose
    elegido = choose('corrige este bug de python', ['general', 'coder'], 'general')
    return f'Con una petición de código elige «{elegido}»'


def _check_security():
    from core.security import parse_command
    permite = parse_command('git status') is not None
    bloquea = parse_command('rm -rf /') is None
    if not (permite and bloquea):
        raise RuntimeError(f'lista blanca mal configurada (permite={permite}, bloquea={bloquea})')
    return 'La lista blanca permite «git status» y bloquea «rm -rf /»'


def _check_tools():
    """Comprueba que el juego de herramientas se puede construir. Es lo que
    usa el modelo para buscar en los documentos o leer archivos."""
    from core.storage import Store
    from core.tools import Toolbox
    store = Store()
    try:
        caja = Toolbox(store, project=None, settings={'terminal': False})
        definiciones = caja.definitions()
    finally:
        store.close()
    nombres = ', '.join(t['function']['name'] for t in definiciones)
    return f'{len(definiciones)} herramientas disponibles: {nombres}'


def _check_api():
    from core.config import load_settings
    settings = load_settings()
    if not settings.get('api_enabled'):
        return 'API local desactivada (es lo predeterminado)'
    import requests
    port = settings.get('api_port', 8080)
    try:
        response = requests.get(f'http://127.0.0.1:{port}/health', timeout=3)
        estado = 'responde' if response.ok else f'responde {response.status_code}'
    except Exception:
        estado = 'activada pero el motor no está en marcha'
    return f'API local activada en el puerto {port}: {estado}'


CHECKS = [
    ('Configuración y carpetas', _check_config),
    ('Base de datos', _check_storage),
    ('Modelos y motor', _check_models),
    ('Conocimiento local', _check_knowledge),
    ('Hardware', _check_hardware),
    ('Contexto', _check_context),
    ('Enrutador de modelos', _check_router),
    ('Terminal segura', _check_security),
    ('Herramientas del modelo', _check_tools),
    ('API local', _check_api),
]


def run_checks():
    """Ejecuta todas las comprobaciones.

    Nunca lanza: cada fallo se convierte en un resultado con `ok=False` y el
    motivo. Un diagnóstico que se rompe al diagnosticar no sirve de nada."""
    results = []
    for name, fn in CHECKS:
        try:
            results.append({'ok': True, 'name': name, 'detail': str(fn())})
        except Exception as exc:
            results.append({'ok': False, 'name': name,
                            'detail': f'{type(exc).__name__}: {exc}'})
    return results


def health_line(results=None):
    """Resumen de una línea, para enseñarlo junto al botón."""
    results = results if results is not None else run_checks()
    fallos = [r['name'] for r in results if not r['ok']]
    if not fallos:
        return {'ok': True, 'text': f'Las {len(results)} comprobaciones han pasado'}
    return {'ok': False, 'text': f'{len(fallos)} de {len(results)} han fallado: ' + ', '.join(fallos)}


# ---------------------------------------------------------------------- informe
def _mask_home(path):
    """Sustituye la carpeta personal por %USERPROFILE%.

    El informe promete no llevar nada que identifique a quien lo envía, pero
    las rutas de Windows incluyen el nombre de usuario
    (`C:\\Users\\usuario\\AppData\\...`). Con esto se cumple lo que dice."""
    text = str(path)
    try:
        home = str(Path.home())
    except Exception:
        return text
    if home and text.lower().startswith(home.lower()):
        return '%USERPROFILE%' + text[len(home):]
    return text


def build_report():
    """Informe de diagnóstico para enviar cuando algo va mal.

    Deliberadamente NO incluye nada personal: ni conversaciones, ni títulos de
    chat, ni memorias, ni tareas, ni rutas del usuario más allá de la carpeta de
    datos. Solo lo que hace falta para reproducir un problema."""
    from core.config import DATA, USER_ROOT, load_settings
    from core.version import get_version

    settings = load_settings()
    # Solo los ajustes que afectan al comportamiento técnico. Se excluye
    # cualquier cosa que pueda identificar al usuario.
    ajustes_seguros = {k: v for k, v in settings.items()
                       if k in {'temperature', 'top_p', 'repeat_penalty', 'max_tokens',
                                'num_ctx', 'profile', 'tools_enabled', 'api_enabled',
                                'api_port', 'knowledge_enabled', 'knowledge_sources',
                                'terminal', 'autoname'}}

    recuentos = {}
    try:
        from core.storage import Store
        store = Store()
        try:
            stats = store.stats()
            recuentos = {'conversaciones': stats['chats'], 'mensajes': stats['messages'],
                         'memorias': stats['memories'], 'tareas_pendientes': stats['tasks']}
        finally:
            store.close()
    except Exception as exc:
        recuentos = {'error': str(exc)}

    hardware = {}
    try:
        from core.hardware import detect
        info = detect()
        hardware = {k: info[k] for k in ('cpu', 'cores', 'ram_gb', 'gpu', 'vram_gb', 'cuda')
                    if k in info}
        hardware['perfil'] = info['profile']['name']
    except Exception as exc:
        hardware = {'error': str(exc)}

    motor = {}
    try:
        from core.engine import LocalEngine
        # No se instancia LocalEngine (lanzaría PowerShell); se leen los datos
        # del motor desde el gestor de modelos, que es lo que hace falta.
        from core.models import ModelManager
        manager = ModelManager()
        motor = {'runtime': manager.runtime_info()['installed'],
                 'modelos': [{'nombre': m['name'], 'gb': m['size_gb'], 'valido': m['valid']}
                             for m in manager.list()]}
    except Exception as exc:
        motor = {'error': str(exc)}

    return {
        'generado': datetime.now().isoformat(timespec='seconds'),
        'version': get_version(),
        'sistema': {
            'os': platform.platform(),
            'python': platform.python_version(),
            'arquitectura': platform.machine(),
            'ejecutable_empaquetado': bool(getattr(sys, 'frozen', False)),
        },
        'carpeta_datos': _mask_home(DATA),
        'carpeta_usuario': _mask_home(USER_ROOT),
        'hardware': hardware,
        'motor': motor,
        'ajustes': ajustes_seguros,
        'recuentos': recuentos,
        'comprobaciones': run_checks(),
        'fallos_recientes': read_crashes(limit=3),
        'nota': ('Este informe no contiene conversaciones, títulos, memorias ni tareas. '
                 'Solo datos técnicos para poder reproducir un problema.'),
    }


def write_report(destination=None):
    """Guarda el informe en un archivo y devuelve la ruta."""
    import json
    from core.config import DATA
    if destination is None:
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        destination = DATA / f'diagnostico_{stamp}.json'
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(build_report(), ensure_ascii=False, indent=2),
                           encoding='utf-8')
    return destination


# ----------------------------------------------------------------- fallos
def crash_log_path():
    from core.config import DATA
    return DATA / 'crashes.log'


def read_crashes(limit=5):
    """Últimas entradas del registro de fallos, ya recortadas."""
    path = crash_log_path()
    if not path.exists():
        return []
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return []
    bloques = [b.strip() for b in text.split('---') if b.strip()]
    return bloques[-limit:]


# ------------------------------------------------------- apagado limpio
def clean_shutdown_path():
    from core.config import DATA
    return DATA / 'apagado_limpio.txt'


def record_clean_shutdown():
    """Registra que MATEO se cerró bien (ventana cerrada, no un fallo).

    Nunca lanza: si no se puede escribir, el próximo arranque mostrará el
    aviso de crash aunque no hiciera falta, que es el lado seguro. Lo llama
    `Backend.close()` desde `Window.closeEvent`; un cierre forzado o un
    crash no pasa por ahí, así que no deja marca.
    """
    try:
        path = clean_shutdown_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(datetime.now().isoformat(timespec='seconds'), encoding='utf-8')
    except Exception:
        pass


def last_crash_time():
    """Fecha del último fallo registrado, o None si no hay ninguno legible.

    La cabecera que escribe `_write_crash` es `--- <ISO> · MATEO <versión>
    · hilo: <nombre>`. Si la entrada no trae fecha legible (registro tocado
    a mano, por ejemplo), se ignora: no se puede saber si es reciente.
    """
    bloques = read_crashes(limit=1)
    if not bloques:
        return None
    lineas = bloques[0].splitlines()
    if not lineas:
        return None
    try:
        marca = lineas[0].lstrip('- ').split(' · ')[0].strip()
        return datetime.fromisoformat(marca)
    except ValueError:
        return None


def has_unacknowledged_crash():
    """¿Hay un fallo que el usuario aún no ha visto reconocido?

    Es lo que decide si el aviso de crash sale al arrancar. Antes se
    mostraba siempre que `crashes.log` tuviera algo, y nada lo limpiaba
    jamás: un `ImportError: libEGL.so.1` ya resuelto salía en cada arranque
    para siempre.

    Se eligió esta opción —avisar solo si el último crash es tan reciente
    como el último apagado limpio, o más— en vez de borrar `crashes.log` tras un
    arranque limpio, porque el propio aviso invita a generar un informe de
    diagnóstico y ese informe incluye los fallos recientes: borrar el
    registro antes de que el usuario pueda adjuntarlo le quitaría la
    evidencia. Con el marcador, el aviso sale una sola vez por crash: tras
    el primer apagado limpio posterior ya no vuelve a salir, y el registro
    sigue intacto para el informe.
    """
    ultimo = last_crash_time()
    if ultimo is None:
        return False
    try:
        texto = clean_shutdown_path().read_text(encoding='utf-8').strip()
        apagado = datetime.fromisoformat(texto)
    except (OSError, ValueError):
        # Sin marca de apagado limpio (o ilegible): no se puede descartar
        # que el crash sea de la sesión anterior. Se avisa.
        return True
    # `>=` y no `>`: la cabecera del crash tiene precisión de segundos, así
    # que un fallo y un apagado limpio en el mismo segundo comparan iguales.
    # Ante la duda se avisa una vez más; al revés, el crash se perdería.
    return ultimo >= apagado


def _write_crash(exc_type, exc_value, tb, where='principal'):
    """Escribe el fallo en el registro. Si esto falla, no puede tumbar la
    aplicación: es lo último que queda cuando algo ya ha ido mal."""
    try:
        from core.version import get_version
        cabecera = (f'--- {datetime.now().isoformat(timespec="seconds")} · '
                    f'MATEO {get_version()} · hilo: {where}\n')
        cuerpo = ''.join(traceback.format_exception(exc_type, exc_value, tb))
        with crash_log_path().open('a', encoding='utf-8') as handle:
            handle.write(cabecera + cuerpo + '\n')
    except Exception:
        pass


def install_crash_handler():
    """Captura las excepciones no controladas y las deja escritas.

    Sin esto, cuando MATEO se cierra solo no queda ningún rastro y el usuario
    solo puede decir «se ha cerrado». Con esto hay una traza que se puede leer
    y adjuntar al informe de diagnóstico."""
    original = sys.excepthook

    def hook(exc_type, exc_value, tb):
        _write_crash(exc_type, exc_value, tb, 'principal')
        try:
            original(exc_type, exc_value, tb)
        except Exception:
            pass

    sys.excepthook = hook

    # Los hilos también se pueden caer, y por defecto su excepción no pasa por
    # sys.excepthook: se imprime y el hilo muere en silencio.
    if hasattr(threading, 'excepthook'):
        original_hilo = threading.excepthook

        def hook_hilo(args):
            _write_crash(args.exc_type, args.exc_value, args.exc_traceback,
                         where=getattr(args.thread, 'name', 'secundario'))
            try:
                original_hilo(args)
            except Exception:
                pass

        threading.excepthook = hook_hilo
