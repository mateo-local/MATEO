"""Herramientas que el modelo puede pedir usar (tool calling).

Hasta RC12 MATEO solo hablaba: recibía texto y devolvía texto. Todo lo que sabía
hacer de verdad —buscar en el conocimiento local, leer archivos del proyecto,
ejecutar comandos de la lista blanca— lo decidía la interfaz, no el modelo.

Aquí se declaran esas capacidades en el formato de herramientas de OpenAI, que
es el que entiende `llama-server` con `--jinja`. El modelo decide cuándo
llamarlas, MATEO las ejecuta y le devuelve el resultado para que redacte la
respuesta final.

Notas de implementación aprendidas probando el motor real (build 11026):

· El `finish_reason` que devuelve es `tool_calls`, no `tool`.
· Con modelos pequeños el prompt de sistema tiene que empujar explícitamente a
  usar las herramientas; si no, el modelo pide los datos al usuario en lugar de
  buscarlos. Por eso las descripciones son imperativas y dicen cuándo usarlas.
· Los errores se devuelven como texto, no como excepción: así el modelo puede
  leer qué falló y corregir en la siguiente ronda.
"""
from __future__ import annotations

import json
from pathlib import Path

from core.knowledge_index import KnowledgeIndex
from core.security import execute as terminal_execute

# Tope de caracteres por resultado. Un resultado enorme desplazaría la
# conversación del contexto y el modelo perdería el hilo de lo que preguntó.
MAX_RESULT_CHARS = 6000

# Tope para leer un archivo entero: más allá de esto se devuelve el principio
# con un aviso, que es más útil que quedarse sin contexto.
MAX_FILE_CHARS = 8000


class Toolbox:
    """Conjunto de herramientas disponible para una petición concreta.

    Qué herramientas se ofrecen depende del contexto: si no hay proyecto
    abierto no tiene sentido ofrecer leer archivos, y si la terminal está
    desactivada en Ajustes, `ejecutar_comando` no se expone siquiera (mejor no
    ofrecer algo que luego se va a rechazar)."""

    def __init__(self, store, project=None, settings=None, audit=None,
                 canal=None):
        self.store = store
        self.project = Path(project).resolve() if project else None
        self.settings = settings or {}
        self._audit = audit or (lambda *a, **k: None)
        self.used = []  # historial de llamadas, para mostrarlo en la interfaz
        # [1.7.33 P1-01] Canal de origen real de esta petición
        # ('chat'/'voz'/'telefono'); las herramientas de PC lo pasan
        # al registro de confirmación. Sin canal, fail-closed.
        self.canal = canal

    # ------------------------------------------------------------ definiciones
    def definitions(self):
        tools = [
            {
                'type': 'function',
                'function': {
                    'name': 'buscar_en_conocimiento',
                    'description': (
                        'Busca en los documentos y apuntes locales del usuario (PDF, Word, Excel, '
                        'texto y código) y devuelve los fragmentos relevantes con el nombre del '
                        'archivo. Úsala SIEMPRE que pregunte por el contenido de sus documentos o '
                        'apuntes. NO le pidas los datos al usuario: búscalos tú.'
                    ),
                    'parameters': {
                        'type': 'object',
                        'properties': {
                            'consulta': {'type': 'string',
                                         'description': 'Palabras clave a buscar, sin frases largas.'},
                        },
                        'required': ['consulta'],
                    },
                },
            },
            {
                'type': 'function',
                'function': {
                    'name': 'buscar_en_conversaciones',
                    'description': (
                        'Busca en las conversaciones anteriores del usuario por título o contenido. '
                        'Úsala cuando pregunte por algo que ya hablasteis antes.'
                    ),
                    'parameters': {
                        'type': 'object',
                        'properties': {'consulta': {'type': 'string'}},
                        'required': ['consulta'],
                    },
                },
            },
            {
                'type': 'function',
                'function': {
                    'name': 'consultar_memoria',
                    'description': (
                        'Devuelve los datos que el usuario ha pedido que recuerdes de forma '
                        'permanente. Consúltala antes de responder a algo personal.'
                    ),
                    'parameters': {'type': 'object', 'properties': {}},
                },
            },
            {
                'type': 'function',
                'function': {
                    'name': 'guardar_memoria',
                    'description': (
                        'Guarda un dato duradero sobre el usuario para futuras conversaciones '
                        '(preferencias, cómo trabaja, datos que repite). Úsala solo con información '
                        'estable, no con detalles de esta conversación.'
                    ),
                    'parameters': {
                        'type': 'object',
                        'properties': {'texto': {'type': 'string'}},
                        'required': ['texto'],
                    },
                },
            },
            {
                'type': 'function',
                'function': {
                    'name': 'listar_tareas',
                    'description': 'Devuelve la lista de tareas pendientes del usuario.',
                    'parameters': {'type': 'object', 'properties': {}},
                },
            },
            {
                'type': 'function',
                'function': {
                    'name': 'crear_tarea',
                    'description': (
                        'Añade una tarea a la lista del usuario. Úsala cuando diga que tiene que '
                        'hacer algo y quiera apuntarlo.'
                    ),
                    'parameters': {
                        'type': 'object',
                        'properties': {'texto': {'type': 'string'}},
                        'required': ['texto'],
                    },
                },
            },
        ]

        if self.project:
            tools += [
                {
                    'type': 'function',
                    'function': {
                        'name': 'listar_proyecto',
                        'description': (
                            'Lista los archivos del proyecto abierto. Úsala cuando pregunte por la '
                            'estructura o por qué archivos hay.'
                        ),
                        'parameters': {'type': 'object', 'properties': {}},
                    },
                },
                {
                    'type': 'function',
                    'function': {
                        'name': 'leer_archivo',
                        'description': (
                            'Devuelve el contenido de un archivo del proyecto abierto. Úsala cuando '
                            'necesites ver el código real antes de opinar o proponer cambios.'
                        ),
                        'parameters': {
                            'type': 'object',
                            'properties': {
                                'ruta': {'type': 'string',
                                         'description': 'Ruta relativa al proyecto, como "src/main.py".'},
                            },
                            'required': ['ruta'],
                        },
                    },
                },
            ]

        if self.settings.get('terminal'):
            tools.append({
                'type': 'function',
                'function': {
                    'name': 'ejecutar_comando',
                    'description': (
                        'Ejecuta un comando de solo lectura de la lista permitida (git status, '
                        'git diff, git log, git branch, pip list, python --version…). Úsala cuando '
                        'necesites saber el estado real del repositorio. No puede modificar nada.'
                    ),
                    'parameters': {
                        'type': 'object',
                        'properties': {'orden': {'type': 'string'}},
                        'required': ['orden'],
                    },
                },
            })

        if self.settings.get('websearch'):
            tools.append({
                'type': 'function',
                'function': {
                    'name': 'buscar_web',
                    'description': (
                        'Busca en internet (DuckDuckGo) y devuelve los primeros resultados con '
                        'título, dirección y resumen. Úsala SIEMPRE que pregunte por algo actual '
                        'que el modelo no puede saber: noticias, precios, estrenos, resultados '
                        'deportivos, documentación nueva o cualquier dato posterior a tu '
                        'entrenamiento. NO inventes datos actuales: búscalos aquí primero y '
                        'cita la dirección de donde salió cada dato.'
                    ),
                    'parameters': {
                        'type': 'object',
                        'properties': {
                            'consulta': {'type': 'string',
                                         'description': 'Palabras clave a buscar, sin frases largas.'},
                        },
                        'required': ['consulta'],
                    },
                },
            })

        # [1.7.18 control de PC] Solo si las herramientas están activadas en
        # Ajustes: con `tools_enabled` apagado no se ofrecen, como el resto.
        if self.settings.get('tools_enabled', True):
            tools += [
                {
                    'type': 'function',
                    'function': {
                        'name': 'abrir_programa',
                        'description': (
                            'Abre un programa de la PC por su nombre (Fortnite, Chrome, Spotify, '
                            'VS Code, Bloc de notas, Calculadora, Explorador…). Úsala cuando el '
                            'usuario te pida abrir un programa. NUNCA la uses para desactivar '
                            'Defender, desinstalar ni borrar nada: esas acciones no existen. Si '
                            'pide abrirlo como administrador, pregúntale primero en el chat y '
                            'espera su respuesta: cuando te diga que sí, vuelve a llamar a la '
                            'herramienta. La confirmación la registra la app a partir del "sí" '
                            'real del usuario: tú NUNCA la inventes ni pases confirmado=true.'
                        ),
                        'parameters': {
                            'type': 'object',
                            'properties': {
                                'nombre': {'type': 'string',
                                           'description': 'Nombre del programa, como "Fortnite" o "Chrome".'},
                                'como_admin': {'type': 'boolean',
                                               'description': 'Abrir como administrador. Solo true tras confirmación explícita del usuario en el chat.'},
                            },
                            'required': ['nombre'],
                        },
                    },
                },
                {
                    'type': 'function',
                    'function': {
                        'name': 'abrir_archivo_o_carpeta',
                        'description': (
                            'Abre un archivo o una carpeta de la PC (solo abre: nunca borra, '
                            'mueve ni modifica nada). Úsala cuando el usuario te pida abrir algo '
                            'de Documentos, Escritorio, Descargas, Imágenes, Música o Vídeos. Si '
                            'la ruta está fuera de esas carpetas, pregúntale primero en el chat '
                            'y espera su respuesta: cuando te diga que sí, vuelve a llamar a la '
                            'herramienta. La confirmación la registra la app a partir del "sí" '
                            'real del usuario: tú NUNCA la inventes ni pases confirmado=true. Las '
                            'carpetas del sistema (Windows, System32, Program Files, AppData) '
                            'no se abren nunca.'
                        ),
                        'parameters': {
                            'type': 'object',
                            'properties': {
                                'ruta': {'type': 'string',
                                         'description': 'Ruta del archivo o carpeta, como "Documentos\\informe.pdf".'},
                            },
                            'required': ['ruta'],
                        },
                    },
                },
                {
                    'type': 'function',
                    'function': {
                        'name': 'ajustar_windows',
                        'description': (
                            'Ajusta la PC: volumen (0-100), brillo (0-100), modo oscuro o claro, '
                            'Wi-Fi (on/off) y Bluetooth (on/off). Úsala cuando el usuario te pida '
                            'cambiar uno de esos ajustes. NUNCA la uses para desactivar Defender, '
                            'Windows Update ni nada de seguridad: esas acciones no existen.'
                        ),
                        'parameters': {
                            'type': 'object',
                            'properties': {
                                'ajuste': {'type': 'string',
                                           'description': 'Uno de: volumen, brillo, modo_oscuro, wifi, bluetooth.'},
                                'valor': {'type': 'string',
                                          'description': 'Número 0-100 para volumen/brillo; "oscuro"/"claro" para modo_oscuro; "on"/"off" para wifi/bluetooth.'},
                            },
                            'required': ['ajuste', 'valor'],
                        },
                    },
                },
                {
                    'type': 'function',
                    'function': {
                        'name': 'accion_sistema',
                        'description': (
                            'Acción del sistema: bloquear, suspender, reiniciar o apagar el '
                            'equipo. Úsala SOLO cuando el usuario te lo pida directamente. '
                            'SIEMPRE pregúntale primero en el chat y espera su respuesta: '
                            'cuando te diga que sí, vuelve a llamar a la herramienta. La '
                            'confirmación la registra la app a partir del "sí" real del '
                            'usuario: tú NUNCA la inventes ni pases confirmado=true. Sin esa '
                            'confirmación la herramienta no ejecuta nada.'
                        ),
                        'parameters': {
                            'type': 'object',
                            'properties': {
                                'accion': {'type': 'string',
                                           'description': 'Una de: bloquear, suspender, reiniciar, apagar.'},
                            },
                            'required': ['accion'],
                        },
                    },
                },
                {
                    'type': 'function',
                    'function': {
                        'name': 'cerrar_programa',
                        'description': (
                            'Cierra un programa de la PC por su nombre, con suavidad (como pulsar '
                            'la X; nunca mata el proceso). SIEMPRE pregúntale primero al usuario y '
                            'espera su respuesta: cerrar puede perder trabajo sin guardar. Cuando '
                            'te diga que sí, vuelve a llamar a la herramienta. La confirmación la '
                            'registra la app a partir del "sí" real del usuario: tú NUNCA la '
                            'inventes ni pases confirmado=true.'
                        ),
                        'parameters': {
                            'type': 'object',
                            'properties': {
                                'nombre': {'type': 'string',
                                           'description': 'Nombre del programa, como "Spotify" o "Chrome".'},
                            },
                            'required': ['nombre'],
                        },
                    },
                },
                {
                    'type': 'function',
                    'function': {
                        'name': 'captura_pantalla',
                        'description': (
                            'Hace una captura de pantalla y la guarda como PNG en '
                            'Imágenes/Capturas MATEO. Úsala cuando el usuario pida una captura '
                            'o un pantallazo.'
                        ),
                        'parameters': {'type': 'object', 'properties': {}},
                    },
                },
                {
                    'type': 'function',
                    'function': {
                        'name': 'buscar_archivos',
                        'description': (
                            'Busca archivos por nombre en Documentos, Escritorio, Descargas, '
                            'Imágenes, Música y Vídeos. Solo lee nombres: no abre ni modifica '
                            'nada. Úsala cuando el usuario busque un archivo suyo.'
                        ),
                        'parameters': {
                            'type': 'object',
                            'properties': {
                                'consulta': {'type': 'string',
                                             'description': 'Palabras del nombre del archivo, como "informe".'},
                            },
                            'required': ['consulta'],
                        },
                    },
                },
            ]
        return tools

    # --------------------------------------------------------------- ejecución
    def execute(self, name, raw_arguments):
        """Ejecuta una herramienta. Devuelve siempre texto: si algo falla, el
        modelo recibe la explicación y puede reaccionar en la siguiente ronda."""
        try:
            args = json.loads(raw_arguments) if isinstance(raw_arguments, str) else (raw_arguments or {})
            if not isinstance(args, dict):
                args = {}
        except (json.JSONDecodeError, TypeError):
            return f'Error: los argumentos no eran JSON válido ({str(raw_arguments)[:120]}).'

        handler = getattr(self, f'_t_{name}', None)
        if handler is None:
            return f'Error: la herramienta "{name}" no existe.'
        try:
            result = handler(args)
        except Exception as exc:
            self._audit('tool_error', f'{name}: {exc}')
            return f'Error al ejecutar {name}: {exc}'
        self.used.append({'name': name, 'arguments': args})
        self._audit('tool_call', f'{name}({json.dumps(args, ensure_ascii=False)[:200]})')
        return self._clip(result)

    @staticmethod
    def _clip(text):
        text = str(text or '').strip() or '(sin resultados)'
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + f'\n\n… (resultado recortado, {len(text)} caracteres en total)'
        return text

    # ------------------------------------------------------------- herramientas
    def _t_buscar_en_conocimiento(self, args):
        query = str(args.get('consulta') or '').strip()
        if not query:
            return 'Error: falta el parámetro "consulta".'
        index = KnowledgeIndex.get()
        found = index.search(query, 6)
        if not found:
            stats = index.stats()
            if not stats.get('documents'):
                return ('No hay ningún documento indexado. Dile al usuario que añada documentos en '
                        'Ajustes → Conocimiento local.')
            return f'Ningún fragmento menciona "{query}" en los {stats["documents"]} documentos indexados.'
        parts = [f'{len(found)} fragmento(s) encontrados:']
        for item in found:
            parts.append(f"\n[{item['path']}]\n{item['content'][:1200]}")
        return '\n'.join(parts)

    def _t_buscar_en_conversaciones(self, args):
        query = str(args.get('consulta') or '').strip()
        if not query:
            return 'Error: falta el parámetro "consulta".'
        chats = self.store.chats(query)[:8]
        if not chats:
            return f'Ninguna conversación anterior menciona "{query}".'
        parts = [f'{len(chats)} conversación(es):']
        for chat in chats:
            messages = self.store.messages(chat['id'])
            hit = next((m['content'] for m in messages if query.lower() in (m['content'] or '').lower()), '')
            parts.append(f"\n· {chat['title']}" + (f"\n  …{hit[:400]}" if hit else ''))
        return '\n'.join(parts)

    def _t_consultar_memoria(self, _args):
        memories = self.store.memories()
        if not memories:
            return 'No hay ningún dato guardado en la memoria permanente.'
        return 'Datos guardados:\n' + '\n'.join(f"· {m['content']}" for m in memories)

    def _t_guardar_memoria(self, args):
        text = str(args.get('texto') or '').strip()
        if not text:
            return 'Error: falta el parámetro "texto".'
        self.store.add_memory(text)
        return f'Guardado en la memoria permanente: {text}'

    def _t_listar_tareas(self, _args):
        tasks = self.store.tasks()
        if not tasks:
            return 'La lista de tareas está vacía.'
        return 'Tareas:\n' + '\n'.join(
            f"{'✓' if t['done'] else '·'} {t['content']}" for t in tasks)

    def _t_crear_tarea(self, args):
        text = str(args.get('texto') or '').strip()
        if not text:
            return 'Error: falta el parámetro "texto".'
        self.store.add_task(text)
        return f'Tarea añadida: {text}'

    def _t_listar_proyecto(self, _args):
        if not self.project:
            return 'No hay ningún proyecto abierto.'
        from core.project_tools import ProjectIndex
        index = ProjectIndex(self.project)
        if not index.files:
            return f'El proyecto {self.project.name} no tiene archivos indexables.'
        listing = '\n'.join(str(p.relative_to(self.project)) for p in index.files[:200])
        return f'Proyecto {self.project.name} ({len(index.files)} archivos):\n{listing}'

    def _t_leer_archivo(self, args):
        if not self.project:
            return 'No hay ningún proyecto abierto.'
        raw = str(args.get('ruta') or '').strip()
        if not raw:
            return 'Error: falta el parámetro "ruta".'
        # Se reutiliza el bloqueo de rutas del modo Developer: nunca se sale de
        # la carpeta del proyecto, ni con ".." ni con rutas absolutas.
        # (1.7.17, C-B4) La lectura va por descriptor (_read_text_secure),
        # como Developer: leer por ruta dejaba una ventana TOCTOU de
        # intercambio de enlace simbolico entre resolver y leer.
        from core.project_tools import _read_text_secure, _safe_target
        target = _safe_target(self.project, raw)
        if not target.is_file():
            return f'No existe el archivo "{raw}" en el proyecto.'
        text = _read_text_secure(target, self.project)
        if len(text) > MAX_FILE_CHARS:
            text = text[:MAX_FILE_CHARS] + f'\n\n… (archivo recortado, {len(text)} caracteres en total)'
        return f'--- {raw} ---\n{text}'

    def _t_ejecutar_comando(self, args):
        if not self.settings.get('terminal'):
            return 'La terminal está desactivada en Ajustes, así que no puedo ejecutar comandos.'
        order = str(args.get('orden') or '').strip()
        if not order:
            return 'Error: falta el parámetro "orden".'
        result = terminal_execute(order, self.project or Path.cwd())
        state = 'OK' if result.get('ok') else 'FALLÓ'
        return f'$ {order}\n[{state}]\n{result.get("output", "")}'

    def _t_buscar_web(self, args):
        if not self.settings.get('websearch'):
            return ('La búsqueda web está desactivada en Ajustes, así que no puedo buscar '
                    'en internet. Es la única herramienta que sale de este equipo: '
                    'actívala en Ajustes → Búsqueda web si quieres usarla.')
        query = str(args.get('consulta') or '').strip()
        if not query:
            return 'Error: falta el parámetro "consulta".'
        from services.websearch import WebSearchError, buscar
        try:
            results = buscar(query)
        except WebSearchError as exc:
            return f'No se pudo buscar en internet: {exc}'
        if not results:
            return f'La búsqueda web no devolvió ningún resultado para "{query}".'
        parts = [f'{len(results)} resultado(s) web para "{query}":']
        for item in results:
            parts.append(f"\n· {item['titulo']}\n  {item['url']}"
                         + (f"\n  {item['resumen']}" if item['resumen'] else ''))
        return '\n'.join(parts)

    # ------------------------------------------- [1.7.18] control de la PC
    # [1.7.19 P1] Los handlers YA NO pasan el `confirmado` del modelo: la
    # autorización vive en el backend (core/control_pc.py) y solo la crea un
    # "sí" real del usuario en el chat. Un `confirmado=true` del modelo se
    # ignora sin más: si llega en los argumentos, no autoriza nada.
    def _t_abrir_programa(self, args):
        if not self.settings.get('tools_enabled', True):
            return 'Las herramientas están desactivadas en Ajustes.'
        from core.control_pc import abrir_programa
        return abrir_programa(str(args.get('nombre') or ''),
                              como_admin=args.get('como_admin', False),
                              canal=self.canal)

    def _t_abrir_archivo_o_carpeta(self, args):
        if not self.settings.get('tools_enabled', True):
            return 'Las herramientas están desactivadas en Ajustes.'
        from core.control_pc import abrir_archivo_o_carpeta
        return abrir_archivo_o_carpeta(str(args.get('ruta') or ''),
                                       canal=self.canal)

    def _t_ajustar_windows(self, args):
        if not self.settings.get('tools_enabled', True):
            return 'Las herramientas están desactivadas en Ajustes.'
        from core.control_pc import ajustar_windows
        return ajustar_windows(str(args.get('ajuste') or ''),
                               str(args.get('valor') or ''))

    def _t_accion_sistema(self, args):
        if not self.settings.get('tools_enabled', True):
            return 'Las herramientas están desactivadas en Ajustes.'
        from core.control_pc import accion_sistema
        return accion_sistema(str(args.get('accion') or ''),
                              canal=self.canal)

    # [1.7.25 Jarvis] Cerrar programa (confirmación del backend, como
    # el resto), captura de pantalla y búsqueda de archivos.
    def _t_cerrar_programa(self, args):
        if not self.settings.get('tools_enabled', True):
            return 'Las herramientas están desactivadas en Ajustes.'
        from core.control_pc import cerrar_programa
        return cerrar_programa(str(args.get('nombre') or ''),
                               canal=self.canal)

    def _t_captura_pantalla(self, args):
        if not self.settings.get('tools_enabled', True):
            return 'Las herramientas están desactivadas en Ajustes.'
        from core.control_pc import captura_pantalla
        return captura_pantalla()

    def _t_buscar_archivos(self, args):
        if not self.settings.get('tools_enabled', True):
            return 'Las herramientas están desactivadas en Ajustes.'
        from core.control_pc import buscar_archivos
        return buscar_archivos(str(args.get('consulta') or ''))
