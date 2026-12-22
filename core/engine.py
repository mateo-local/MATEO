from __future__ import annotations
import atexit, collections, hashlib, json, os, secrets, socket, subprocess, threading, time
import requests
from .config import DATA
from .models import ModelManager
from .hardware import detect
from .security import audit
from . import proceso

# Dónde se recuerda qué configuración de arranque funcionó con cada modelo.
# Es lo que evita pagar el coste de descubrirlo en cada arranque: el primer
# intento puede tardar, los siguientes van directos al que ya sabemos que va.
PROFILE_MEMORY = DATA / 'engine_profile.json'

# Parámetros de inferencia por defecto. Antes el payload solo enviaba
# `temperature` y `stream`: el modelo podía generar indefinidamente o entrar
# en bucles de repetición. Estos valores dan respuestas más enfocadas y
# acotan el coste de cada petición.
DEFAULT_OPTIONS = {
    'temperature': 0.7,
    'top_p': 0.95,        # nucleus sampling: más coherente que temperature sola
    'repeat_penalty': 1.1,  # reduce repeticiones (típico de modelos pequeños)
    'max_tokens': 2048,    # tope de generación; evita respuestas infinitas
}

# Parámetros que llama-server acepta además de los controles básicos. Se
# mantienen fuera de DEFAULT_OPTIONS para no cambiar el comportamiento de
# instalaciones existentes, pero sí permiten aprovechar modelos recientes
# (por ejemplo, Qwen3) desde integraciones que ya envían estas opciones.
SAMPLING_OPTIONS = (
    'top_k', 'min_p', 'presence_penalty', 'frequency_penalty', 'seed',
)

# Tiempo máximo que esperamos a que llama-server responda /health. Los modelos
# grandes en CPU con contexto amplio tardan en cargar; 90 s se quedaba corto.
START_TIMEOUT = 150

# Cuántas líneas de stderr del motor guardamos para diagnóstico. Antes iban a
# DEVNULL, así que cuando el arranque fallaba el usuario solo veía
# "llama-server terminó inesperadamente al iniciar" sin ninguna pista.
STDERR_LINES = 80

# Un modelo puede pedir la misma herramienta indefinidamente cuando no
# entiende el resultado. El límite por rondas ya evita un bucle infinito, pero
# este límite más estricto reduce coste, latencia y escrituras repetidas en
# memoria/tareas.
MAX_TOOL_CALLS = 8


def _friendly_startup_error(stderr_tail):
    """Traduce la salida de error de llama.cpp a algo que el usuario pueda
    accionar. Sin esto, un fallo de memoria se veía como un mensaje genérico."""
    low = (stderr_tail or '').lower()
    if not low:
        return 'llama-server terminó inesperadamente al iniciar.'
    if 'out of memory' in low or 'failed to allocate' in low or 'cuda_error_out_of_memory' in low or 'cudamalloc' in low:
        return ('No hay memoria suficiente en la GPU para el modelo con este contexto. '
                'Cierra otras aplicaciones, elige un modelo más pequeño o baja la ventana de contexto en Ajustes.')
    if 'unknown model architecture' in low or 'unsupported model' in low:
        return ('Esta versión del motor no reconoce la arquitectura del modelo. '
                'Actualiza el motor local desde Modelos e inténtalo de nuevo.')
    if 'failed to load model' in low or 'invalid magic' in low or 'not a valid gguf' in low:
        return 'El archivo del modelo está incompleto o dañado. Vuelve a descargarlo o importarlo desde Modelos.'
    if 'address already in use' in low or 'bind' in low and 'in use' in low:
        return 'El puerto local del motor está ocupado por otro programa. Cierra otras instancias de MATEO e inténtalo de nuevo.'
    if 'unknown argument' in low or 'invalid argument' in low:
        return 'El motor instalado no admite una de las opciones solicitadas. Reinstálalo desde Modelos para actualizarlo.'
    if 'no such file' in low or 'cannot find' in low:
        return 'Falta un archivo del motor local. Reinstálalo desde la pestaña Modelos.'
    return 'llama-server terminó inesperadamente al iniciar.'


class EngineError(RuntimeError):
    """Error de arranque del motor con la salida real de llama.cpp adjunta."""


class LocalEngine:
    def __init__(self):
        self.manager = ModelManager()
        self.process = None
        self.active = None
        self.port = 8091
        self.lock = threading.RLock()
        self.hardware = detect()
        self._stderr = collections.deque(maxlen=STDERR_LINES)
        self._stderr_thread = None
        self.last_error = ''
        self.profile_used = None
        # Qué intento de arranque quedó activo ('completa', 'sin flash-attn'…).
        # Antes la interfaz informaba siempre del perfil teórico del hardware
        # aunque el motor estuviera corriendo con 20 capas y contexto 2048.
        self.attempt_used = ''
        # Contexto que pide el usuario en Ajustes. Si es None se usa el del
        # perfil de hardware. Sin esto, mover el control de «ventana de
        # contexto» no cambiaba nada en llama-server: solo recortaba el prompt
        # que se le enviaba, así que el motor truncaba por su cuenta.
        self.requested_ctx = None
        # Publicar la API compatible con OpenAI que llama-server ya expone, en
        # un puerto fijo, para que otras aplicaciones puedan usar el modelo.
        self.api_enabled = False
        self.api_port = 8080
        self.api_key = ''
        # Cómo se fuerza el JSON. Se decide la primera vez que hace falta y se
        # recuerda: 'schema' (json_schema) → 'object' (json_object) → 'none'.
        # Las builds antiguas de llama-server no aceptan las dos primeras y
        # devuelven 400, así que se baja un escalón en vez de fallar.
        self.json_mode = 'auto'
        _ENGINES.append(self)

    # ------------------------------------------------------------------ estado
    def models(self):
        return [m['name'] for m in self.manager.list()]

    def online(self):
        try:
            return requests.get(f'http://127.0.0.1:{self.port}/health', timeout=1).ok
        except Exception:
            return False

    def stderr_tail(self):
        return '\n'.join(self._stderr)

    def status(self):
        running = bool(self.process and self.process.poll() is None)
        return {
            'running': running,
            'online': self.online() if running else False,
            'model': self.active or '',
            'port': self.port,
            'profile': (self.profile_used or {}).get('name', ''),
            # Lo que de verdad está usando el motor, no lo que recomienda el
            # hardware. Si no coinciden, el usuario tiene derecho a saberlo.
            'attempt': self.attempt_used,
            'ctx': (self.profile_used or {}).get('ctx', 0),
            'hardware': self.hardware,
            'lastError': self.last_error,
        }

    def set_context_limit(self, value):
        """Fija la ventana de contexto que se pedirá a llama-server.

        Devuelve True si el valor cambió, para que quien llame pueda decidir
        si merece la pena reiniciar el motor."""
        try:
            value = int(value)
        except (TypeError, ValueError):
            return False
        value = max(512, min(131072, value))
        if value == self.requested_ctx:
            return False
        self.requested_ctx = value
        return True

    # ------------------------------------------------- memoria del arranque
    def _load_choice(self, model):
        """Configuración que ya funcionó con este modelo, si se recuerda."""
        try:
            data = json.loads(PROFILE_MEMORY.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return ''
        if not isinstance(data, dict):
            return ''
        value = data.get(model)
        return value if isinstance(value, str) else ''

    def _save_choice(self, model, label):
        """Anota qué intento arrancó bien. Escritura atómica: un corte a mitad
        no puede dejar el archivo corrupto y condenar todos los arranques
        siguientes a empezar por el intento lento."""
        data = {}
        try:
            loaded = json.loads(PROFILE_MEMORY.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, ValueError):
            pass
        if data.get(model) == label:
            return
        data[model] = label
        try:
            temp = PROFILE_MEMORY.with_suffix('.tmp')
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(temp, PROFILE_MEMORY)
        except OSError:
            pass

    def _mmproj_for(self, model):
        """Proyector de visión instalado para este modelo, o None.

        Se resuelve por catálogo (el `target` del modelo), no por el nombre
        del archivo en disco: un modelo importado a mano con otro nombre no
        tiene proyector conocido y arranca como modelo de texto. Si el
        proyector no está descargado, se devuelve None y el motor arranca sin
        él: el envío con imagen ya se rechazó antes con un mensaje claro."""
        try:
            from services.downloader import mmproj_path_for
        except Exception:
            return None
        path = mmproj_path_for(model)
        return path if path is not None and path.exists() else None

    def _free_port(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            return s.getsockname()[1]

    def _wait_port_released(self, timeout=6):
        """Espera a que el puerto quede libre antes de relanzar. Sin esto, el
        segundo intento de arranque podía chocar con el socket del proceso
        anterior que Windows todavía no había cerrado y fallar por un motivo
        que no era el real."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            with socket.socket() as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind(('127.0.0.1', self.port))
                    return True
                except OSError:
                    time.sleep(0.25)
        return False

    # ---------------------------------------------------------------- arranque
    def _launch_args(self, item, profile, flash_attn=True, ctx_override=None, gpu_override=None, jinja=True,
                     mmproj=None):
        """Construye la línea de comandos. Antes el reintento sin flash-attn
        hacía `[a for a in args if a not in ('--flash-attn','on')]`, que
        eliminaba cualquier elemento igual a 'on' — incluido el nombre de un
        modelo llamado 'on'. Ahora los flags se arman de forma declarativa.

        `--jinja` es obligatorio para el tool calling: sin él, llama-server no
        aplica la plantilla de chat del modelo y las herramientas se ignoran en
        silencio (el modelo responde como si no existieran).

        `mmproj` es la ruta del proyector de visión de un modelo multimodal
        (Qwen2-VL, LLaVA…): sin `--mmproj`, llama-server carga el modelo pero
        rechaza cualquier mensaje con `image_url`. Solo se pasa cuando el
        archivo existe de verdad."""
        args = [str(self.manager.runtime_path()),
                '--model', item['path'],
                '--host', '127.0.0.1',
                '--port', str(self.port),
                '--ctx-size', str(ctx_override or profile['ctx'])]
        if mmproj:
            args += ['--mmproj', str(mmproj)]
        if jinja:
            args.append('--jinja')
        # Última línea de defensa: si la API está publicada, los argumentos
        # siempre llevan --api-key, aunque alguien construya la línea de
        # comandos sin pasar por start() ni por set_api(). Con la API
        # apagada no se genera nada y el comportamiento no cambia.
        self._ensure_api_key()
        if getattr(self, 'api_key', ''):
            args += ['--api-key', self.api_key]
        if flash_attn:
            args += ['--flash-attn', 'on']
        gpu_layers = profile['gpu_layers'] if gpu_override is None else gpu_override
        if gpu_layers != 'auto':
            args += ['--gpu-layers', str(gpu_layers)]
        if isinstance(profile['threads'], int):
            args += ['--threads', str(profile['threads'])]
        return args

    def _try_start(self, args, model, timeout=START_TIMEOUT):
        """Arranca llama-server y espera a que responda /health.
        Devuelve True si quedó en línea, False si el proceso murió antes.

        (1.7.17, C-M3) El lock solo cubre la asignación de proceso/activo;
        la espera de /health corre fuera, para que `stop()` pueda entrar
        mientras tanto. El sondeo usa el proceso local, no `self.process`:
        si otro hilo lo sustituye, este intento no confunde los dos.
        """
        self._stderr.clear()
        process = proceso.Popen(
            args, shell=False, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE)
        with self.lock:
            self.process = process
            self.active = model
        self._pump_stderr()
        audit('runtime_start', model)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if process.poll() is not None:
                return False  # el proceso cayó al arrancar
            if self.online():
                return True
            time.sleep(0.35)
        return False

    def _pump_stderr(self):
        """Lee el stderr del motor en un hilo y guarda las últimas líneas.
        Necesario porque si el proceso llena el buffer del pipe y nadie lo lee,
        llama-server se queda bloqueado escribiendo y nunca arranca."""
        pipe = getattr(self.process, 'stderr', None)
        if pipe is None:
            return

        def reader():
            try:
                for raw in iter(pipe.readline, b''):
                    if not raw:
                        break
                    self._stderr.append(raw.decode('utf-8', errors='replace').rstrip())
            except Exception:
                pass
            finally:
                try:
                    pipe.close()
                except Exception:
                    pass

        self._stderr_thread = threading.Thread(target=reader, daemon=True)
        self._stderr_thread.start()

    def _attempt_plan(self, profile, ctx):
        """Escalones de arranque, del mejor al más conservador.

        La 1.4.1 puso delante la configuración «GPU segura» (20 capas,
        contexto 2048) para que algunas NVIDIA no cerraran llama-server al
        iniciar. El remedio funcionó, pero se quedó puesto: como ese primer
        intento casi siempre arranca, el motor se quedaba para siempre en 20
        capas y 2048 de contexto, y la configuración de máximo rendimiento no
        se probaba nunca. Aquí se invierte el orden y se baja un escalón solo
        cuando el anterior falla de verdad.
        """
        gpu = profile['gpu_layers']
        plan = []
        if gpu != 0:
            plan.append(('completa', dict(flash_attn=True, ctx_override=ctx, gpu_override=None)))
            plan.append(('sin flash-attn', dict(flash_attn=False, ctx_override=ctx, gpu_override=None)))
            plan.append(('GPU reducida', dict(flash_attn=False, ctx_override=min(ctx, 4096),
                                              gpu_override=20)))
        if ctx > 2048:
            plan.append(('contexto reducido', dict(flash_attn=False,
                                                   ctx_override=max(2048, ctx // 2),
                                                   gpu_override=None)))
        if gpu != 0:
            plan.append(('solo CPU', dict(flash_attn=False, ctx_override=max(2048, min(ctx, 4096)),
                                          gpu_override=0)))
        # Último recurso para builds de llama-server anteriores a --jinja.
        # Sin ese flag se pierde el tool calling, pero el chat funciona.
        plan.append(('sin --jinja', dict(flash_attn=False, ctx_override=max(2048, min(ctx, 4096)),
                                         gpu_override=0 if gpu != 0 else None, jinja=False)))
        return plan

    def start(self, model):
        # (1.7.17, C-M3) Antes todo el metodo iba dentro de `with self.lock:`:
        # el bucle de intentos espera hasta 150 s por intento (hasta 6
        # escalones) y `stop()` tambien toma el lock, asi que «Detener motor»
        # o un cambio de modelo quedaban bloqueados varios minutos sin poder
        # cancelar. Ahora el lock solo cubre las secciones criticas
        # (proceso/activo y la resolucion del plan); la espera de /health
        # corre fuera del lock y `stop()` responde en cualquier momento.
        with self.lock:
            en_linea = (self.active == model and self.process
                        and self.process.poll() is None)
        if en_linea and self.online():
            return
        # force=True porque cambiar de modelo sí debe reiniciar el motor,
        # aunque la API esté publicada en un puerto fijo. Fuera del lock:
        # stop() espera hasta 9 s a que el proceso muera y esa espera no
        # debe retener el lock (stop() solo lo toma para el intercambio).
        self.stop(force=True)
        with self.lock:
            runtime = self.manager.runtime_path()
            item = next((x for x in self.manager.list() if x['name'] == model), None)
            if not runtime:
                raise EngineError('Falta runtime/llama-server.exe. Impórtalo desde Modelos.')
            if not item:
                raise EngineError('Modelo GGUF no encontrado. Instálalo o impórtalo desde Modelos.')
            # Con la API publicada el puerto debe ser fijo y conocido: es lo que
            # permite que otras aplicaciones apunten a MATEO. Sin ella se usa un
            # puerto libre cualquiera, que además evita choques.
            # Punto más bajo de la garantía: si la API está publicada y no hay
            # clave (ajustes editados a mano, activación directa del motor sin
            # pasar por la interfaz…), se genera una antes de arrancar. Sin
            # esto, llama-server quedaba escuchando en el puerto fijo sin
            # --api-key y cualquier programa del equipo podía usar el modelo.
            self._ensure_api_key()
            self.port = self.api_port if self.api_enabled else self._free_port()
            profile = self.hardware['profile']
            self.profile_used = dict(profile)
            self.attempt_used = ''
            # El contexto que pide el usuario manda sobre el del perfil: es lo
            # que la interfaz promete al mover el control de Ajustes.
            ctx = int(self.requested_ctx or profile['ctx'])

            attempts = self._attempt_plan(profile, ctx)
            # Si ya sabemos qué configuración funcionó con este modelo, se
            # prueba la primera: el descubrimiento se paga una sola vez.
            remembered = self._load_choice(model)
            if remembered:
                attempts.sort(key=lambda pair: 0 if pair[0] == remembered else 1)
            mmproj = self._mmproj_for(model)

        for index, (label, options) in enumerate(attempts):
            if index:
                self._wait_port_released()
                audit('runtime_retry', f'{model}:{label}')
            # [1.5.0 vision] El proyector se resuelve una vez por arranque:
            # es el mismo en todos los escalones del plan.
            args = self._launch_args(item, profile, mmproj=mmproj, **options)
            if self._try_start(args, model):
                if index:
                    self.last_error = ''
                with self.lock:
                    self.attempt_used = label
                    used_ctx = int(options.get('ctx_override') or ctx)
                    self.profile_used = dict(profile, ctx=used_ctx)
                self._save_choice(model, label)
                if index:
                    audit('runtime_start_fallback', f'{model}:{label}:{used_ctx}')
                return
            # force=True: con la API publicada, stop() sin force no hace
            # nada y el proceso fallido se quedaba vivo ocupando el puerto.
            self.stop(force=True)
        self.last_error = _friendly_startup_error(self.stderr_tail())
        raise EngineError(self.last_error)

    def stop(self, force=False):
        """Detiene el motor.

        Si la API está publicada en un puerto fijo y no se fuerza, no hace
        nada: el servidor debe seguir vivo para las otras aplicaciones que
        estén apuntando a él. Cambiar de modelo o cerrar la aplicación sí
        fuerzan la parada."""
        if self.api_enabled and not force:
            return
        with self.lock:
            process, self.process = self.process, None
            self.active = None
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=6)
            except Exception:
                process.kill()
                try:
                    process.wait(timeout=3)
                except Exception:
                    pass

    def _ensure_api_key(self):
        """Genera y guarda una clave Bearer si la API está publicada y no
        hay ninguna.

        Es el punto más bajo de la garantía: todos los caminos que publican
        la API (interfaz, ajustes guardados, llamada directa al motor) pasan
        por `start()` o por `_launch_args()` antes de arrancar llama-server,
        así que el servidor nunca escucha en el puerto fijo sin `--api-key`.
        Con la API apagada no se genera nada: sigue apagada por defecto."""
        if getattr(self, 'api_enabled', False) and not getattr(self, 'api_key', ''):
            self.api_key = secrets.token_urlsafe(32)
        return getattr(self, 'api_key', '')

    def set_api(self, enabled, port=None, api_key=None):
        """Activa o desactiva la publicación de la API. Devuelve True si hace
        falta reiniciar el motor para que el cambio surta efecto (cambia el
        puerto o hay que soltarlo)."""
        enabled = bool(enabled)
        old_api_key = getattr(self, 'api_key', '')
        old_port = getattr(self, 'api_port', 8080)
        new_port = int(port) if port else old_port
        if api_key is not None:
            self.api_key = str(api_key).strip()[:128]
        if enabled and not getattr(self, 'api_key', ''):
            # Publicar sin clave dejaría el endpoint abierto a cualquier
            # programa del equipo: se genera una antes de activar. No vale
            # llamar aquí a _ensure_api_key: self.api_enabled todavía tiene
            # el valor viejo y el helper no generaría nada. Quien llama debe
            # guardarla si quiere mostrarla o copiarla (la interfaz lo hace
            # en _sync_generated_api_key).
            self.api_key = secrets.token_urlsafe(32)
        changed = enabled != self.api_enabled
        # La clave generada también cuenta como cambio: un servidor que ya
        # estaba publicado sin clave debe reiniciarse para empezar a exigirla.
        key_changed = getattr(self, 'api_key', '') != old_api_key
        # Cambiar el puerto con la API ya publicada no reiniciaba nada: el
        # proceso seguía escuchando en el puerto viejo mientras api_endpoint()
        # devolvía el nuevo. La interfaz mostraba un endpoint muerto.
        port_changed = new_port != old_port
        self.api_port = new_port
        if not (changed or key_changed or port_changed):
            return False
        self.api_enabled = enabled
        # Al desactivar hay que parar de verdad, o el servidor se quedaría
        # escuchando en el puerto fijo aunque la interfaz diga que está apagado.
        self.stop(force=True)
        return True

    def api_endpoint(self):
        """URL base que deben usar otras aplicaciones."""
        return f'http://127.0.0.1:{self.api_port}/v1'

    def shutdown(self):
        """Cierre de la aplicación. Aquí no vale el «no pares si la API está
        publicada»: al salir, el proceso hijo tiene que morir o se queda
        ocupando VRAM y el puerto hasta que alguien lo mate a mano."""
        try:
            self.stop(force=True)
        except Exception:
            pass

    # -------------------------------------------------------------------- chat
    def _payload(self, model, messages, options, tools=None, stream=True):
        opts = dict(DEFAULT_OPTIONS)
        for k in ('temperature', 'top_p', 'repeat_penalty', 'max_tokens',
                  *SAMPLING_OPTIONS, 'stop'):
            if k in options and options[k] is not None:
                opts[k] = options[k]
        payload = {
            'model': model, 'messages': messages, 'stream': stream,
            'temperature': float(opts['temperature']),
            'top_p': float(opts['top_p']),
            'repeat_penalty': float(opts['repeat_penalty']),
            'max_tokens': int(opts['max_tokens']),
        }
        # No todos los builds antiguos de llama-server conocen los
        # parámetros nuevos; solo los incluimos cuando el llamador los pide.
        # Así una instalación actual puede usar muestreo moderno sin romper
        # la compatibilidad con builds anteriores.
        for key in SAMPLING_OPTIONS:
            if key not in opts:
                continue
            value = opts[key]
            payload[key] = int(value) if key in {'top_k', 'seed'} else float(value)
        if opts.get('stop'):
            payload['stop'] = opts['stop']
        # La plantilla de chat de Qwen3 permite desactivar el razonamiento
        # interno sin cambiar de modelo. Se pasa tal cual porque llama.cpp
        # valida las claves soportadas por la plantilla.
        if options.get('chat_template_kwargs'):
            payload['chat_template_kwargs'] = options['chat_template_kwargs']
        if tools:
            payload['tools'] = tools
            payload['tool_choice'] = 'auto'
        schema = options.get('json_schema')
        if schema and self.json_mode != 'none':
            if self.json_mode == 'object':
                payload['response_format'] = {'type': 'json_object'}
            else:
                payload['response_format'] = {
                    'type': 'json_schema',
                    'json_schema': {'name': 'respuesta', 'schema': schema},
                }
        return payload

    def _consume_stream(self, payload, stop, on_chunk):
        """Envía una petición y consume el streaming.

        Devuelve (texto, tool_calls). Los tool_calls llegan troceados en los
        deltas y hay que concatenarlos por su `index`: el nombre viene en el
        primer trozo y los argumentos van llegando en pedazos que solo tienen
        sentido una vez unidos."""
        text = ''
        calls = {}
        headers = {}
        if getattr(self, 'api_key', ''):
            headers['Authorization'] = f'Bearer {self.api_key}'
        with requests.post(f'http://127.0.0.1:{self.port}/v1/chat/completions',
                           json=payload, headers=headers or None,
                           stream=True, timeout=(10, 300)) as r:
            r.raise_for_status()
            for raw_line in r.iter_lines():
                if stop.is_set():
                    r.close()
                    break
                if not raw_line:
                    continue
                try:
                    line = raw_line.decode('utf-8') if isinstance(raw_line, bytes) else raw_line
                except UnicodeDecodeError:
                    line = raw_line.decode('utf-8', errors='replace')
                if not line.startswith('data:'):
                    continue
                data = line[5:].strip()
                if data == '[DONE]':
                    break
                try:
                    delta = json.loads(data)['choices'][0]['delta']
                except Exception:
                    continue
                piece = delta.get('content')
                if piece:
                    text += piece
                    if on_chunk:
                        on_chunk(piece)
                for partial in delta.get('tool_calls') or []:
                    slot = calls.setdefault(int(partial.get('index', 0)),
                                            {'id': '', 'name': '', 'arguments': ''})
                    if partial.get('id'):
                        slot['id'] = partial['id']
                    function = partial.get('function') or {}
                    if function.get('name'):
                        slot['name'] = function['name']
                    if function.get('arguments'):
                        slot['arguments'] += function['arguments']
        ordered = [calls[k] for k in sorted(calls)]
        return text, [c for c in ordered if c['name']]

    def _stream_round(self, model, messages, options, stop, on_chunk, tools=None):
        """Una ronda de generación, con reintento si la build del motor no
        acepta la forma en que le pedimos el JSON."""
        schema = options.get('json_schema')
        while True:
            payload = self._payload(model, messages, options, tools, stream=True)
            try:
                return self._consume_stream(payload, stop, on_chunk)
            except requests.exceptions.HTTPError as exc:
                detail = ''
                try:
                    detail = (exc.response.text or '')[:300].strip()
                except Exception:
                    pass
                code = getattr(getattr(exc, 'response', None), 'status_code', None)
                if code == 400 and schema and self.json_mode != 'none':
                    # La build no soporta este response_format: se baja un
                    # escalón (esquema → objeto → sin forzar) y se reintenta.
                    self.json_mode = 'object' if self.json_mode in ('auto', 'schema') else 'none'
                    audit('json_mode_downgrade', self.json_mode)
                    continue
                raise EngineError(f'El motor rechazó la petición. {detail}'.strip())
            except requests.exceptions.RequestException as exc:
                raise EngineError('Se perdió la conexión con el motor local. '
                                  'Comprueba que el modelo sigue cargado e inténtalo de nuevo.')

    def chat(self, model, messages, options, stop, on_chunk,
             tools=None, toolbox=None, on_tool=None, max_rounds=4, on_reset=None):
        """Genera una respuesta, usando herramientas si hacen falta.

        El bucle funciona así: se pide una respuesta con las herramientas
        disponibles; si el modelo pide alguna, se ejecuta, se le devuelve el
        resultado y se vuelve a preguntar. Cuando responde sin pedir nada, esa
        es la respuesta final.

        El texto se emite en streaming desde la primera ronda. Antes solo se
        emitía en la ronda final, y como con las herramientas activadas la
        primera ronda nunca es final, la respuesta aparecía de golpe tras
        toda la generación. Si al terminar una ronda resulta que el modelo
        había pedido herramientas, ese texto era un preámbulo: se avisa con
        `on_reset` para que la interfaz lo descarte y se continúa."""
        self.start(model)
        conversation = list(messages)
        rounds = 0
        last_text = ''
        tool_calls_seen = set()
        tool_call_count = 0
        while True:
            # En la última ronda se retiran las herramientas: así el modelo se
            # ve obligado a responder con lo que ya tiene en lugar de seguir
            # pidiendo cosas indefinidamente.
            final = not tools or rounds >= max_rounds
            text, calls = self._stream_round(
                model, conversation, options, stop, on_chunk,
                None if final else tools)

            if not calls or toolbox is None:
                return text or last_text
            if on_reset:
                on_reset()
            last_text = text or last_text

            normalized_calls = []
            for call in calls:
                # El id puede faltar en respuestas defectuosas o simuladas.
                # Siempre damos al servidor un identificador estable para que
                # el historial siga siendo válido según el formato OpenAI.
                call_id = call.get('id') or hashlib.sha1(
                    f'{call["name"]}:{call["arguments"]}'.encode('utf-8', 'replace')
                ).hexdigest()[:16]
                normalized_calls.append((call, call_id))
            conversation.append({
                'role': 'assistant',
                'content': text or '',
                'tool_calls': [
                    {'id': call_id, 'type': 'function',
                     'function': {'name': call['name'], 'arguments': call['arguments']}}
                    for call, call_id in normalized_calls
                ],
            })
            for call, call_id in normalized_calls:
                # El modelo puede repetir llamadas: se bloquean abajo por
                # fingerprint antes de tocar memoria, tareas o archivos.
                fingerprint = hashlib.sha256(
                    f'{call["name"]}\0{call["arguments"]}'.encode('utf-8', 'replace')
                ).hexdigest()
                if fingerprint in tool_calls_seen:
                    result = (
                        'La misma herramienta con los mismos argumentos ya se '
                        'ejecutó. Usa ese resultado y redacta la respuesta final.'
                    )
                    audit('tool_duplicate_blocked', call['name'])
                    conversation.append({
                        'role': 'tool', 'tool_call_id': call_id, 'content': result,
                    })
                    continue
                if tool_call_count >= MAX_TOOL_CALLS:
                    result = (
                        'Se alcanzó el límite de seguridad de herramientas para '
                        'esta petición. Responde con la información disponible.'
                    )
                    audit('tool_limit_blocked', call['name'])
                    conversation.append({
                        'role': 'tool', 'tool_call_id': call_id, 'content': result,
                    })
                    continue
                tool_calls_seen.add(fingerprint)
                tool_call_count += 1
                if on_tool:
                    on_tool(call['name'], call['arguments'])
                result = toolbox.execute(call['name'], call['arguments'])
                conversation.append({'role': 'tool', 'tool_call_id': call_id, 'content': result})
            rounds += 1
            if stop.is_set():
                return last_text


# [1.7.66] Prueba de velocidad honesta: se mide una generación real con
# el motor local y se cuentan las palabras que de verdad salieron. Nada
# de cifras de catálogo ni estimaciones presentadas como medición: si
# no hay modelo, quien llama lo dice y no se mide nada.
PROMPT_PRUEBA_VELOCIDAD = (
    'Escribe un párrafo breve, de unas sesenta palabras, sobre por qué '
    'el cielo se ve azul durante el día. Solo el párrafo, sin título.')


def medir_velocidad_modelo(engine, modelo, stop=None, reloj=time.monotonic):
    """Mide una respuesta real de `modelo` con el motor local.

    Devuelve un dict con los tiempos medidos en esta máquina:
    `primera_respuesta_s` (hasta el primer trozo de texto; incluye la
    carga del modelo si no estaba en memoria), `duracion_s` (total),
    `palabras` contadas sobre el texto recibido y
    `palabras_por_segundo` de generación (desde la primera palabra;
    si todo llegó en un solo trozo se usa la duración total, que es la
    cifra conservadora). `cargado_antes` dice si el modelo ya estaba
    en memoria, para etiquetar la medición sin engañar.

    `reloj` es inyectable para poder probar la medición sin esperar.
    Si el modelo no responde texto, levanta EngineError: sin texto no
    hay velocidad que enseñar.
    """
    stop = stop if stop is not None else threading.Event()
    cargado_antes = bool(
        getattr(engine, 'active', None) == modelo
        and getattr(engine, 'process', None) is not None
        and engine.process.poll() is None)
    trozos = []
    primera = []

    def on_chunk(trozo):
        if trozo and not primera:
            primera.append(reloj())
        if trozo:
            trozos.append(trozo)

    inicio = reloj()
    texto = engine.chat(
        modelo,
        [{'role': 'user', 'content': PROMPT_PRUEBA_VELOCIDAD}],
        {'temperature': 0.2, 'max_tokens': 160},
        stop, on_chunk)
    fin = reloj()
    texto = ''.join(trozos) or (texto or '')
    palabras = len(texto.split())
    if not palabras or not primera:
        raise EngineError(
            'El modelo no devolvió texto en la prueba de velocidad; '
            'no hay medición que enseñar.')
    duracion = max(fin - inicio, 0.0)
    primera_s = max(primera[0] - inicio, 0.0)
    generacion = fin - primera[0]
    base = generacion if generacion >= 0.05 else duracion
    return {
        'modelo': modelo,
        'cargado_antes': cargado_antes,
        'primera_respuesta_s': round(primera_s, 2),
        'duracion_s': round(duracion, 2),
        'palabras': palabras,
        'palabras_por_segundo': round(palabras / base, 1) if base > 0 else 0.0,
    }


# Red de seguridad: si la app termina por una excepción no controlada, el
# proceso hijo de llama-server no debe quedarse vivo ocupando RAM/VRAM.
_ENGINES = []


def _shutdown_all():
    for engine in list(_ENGINES):
        engine.shutdown()


atexit.register(_shutdown_all)
