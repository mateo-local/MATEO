from __future__ import annotations
from pathlib import Path
import json, os, shutil, sys
from . import proceso

APP_ROOT=Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[1]
# `MATEO_HOME` permite elegir otra carpeta de datos (instalación portable,
# pruebas automáticas, varios perfiles en el mismo equipo). Sin la variable se
# mantiene el comportamiento de siempre: %LOCALAPPDATA%\MATEO.
_home=os.getenv('MATEO_HOME')
if _home:
 USER_ROOT=Path(_home).expanduser()
elif os.name=='nt': USER_ROOT=Path(os.getenv('LOCALAPPDATA',str(Path.home()/'AppData'/'Local')))/'MATEO'
else: USER_ROOT=Path.home()/'.local'/'share'/'MATEO'
DATA=USER_ROOT/'data';WORK=USER_ROOT/'workspace';KNOW=USER_ROOT/'conocimiento';BACKUPS=USER_ROOT/'backups';MODELS=USER_ROOT/'models';USER_RUNTIME=USER_ROOT/'runtime';ROOT=APP_ROOT
for p in(DATA,WORK,KNOW,BACKUPS,MODELS,USER_RUNTIME):p.mkdir(parents=True,exist_ok=True)
# Migración silenciosa desde versiones portables anteriores.
legacy=APP_ROOT/'data'
if legacy.exists() and legacy.resolve()!=DATA.resolve():
 for source in legacy.iterdir():
  target=DATA/source.name
  if source.is_file() and not target.exists():
   try:shutil.copy2(source,target)
   except OSError:pass
DB=DATA/'mateo.db';SETTINGS=DATA/'settings.json';AUDIT=DATA/'audit.jsonl'

# DEFAULT es el contrato completo de ajustes. Antes faltaban `top_p`,
# `repeat_penalty` y `max_tokens`: la UI los leía con sus propios valores por
# defecto escritos a mano en JavaScript, así que cualquier cambio aquí no
# llegaba nunca a la interfaz y los dos sitios podían divergir sin aviso.
DEFAULT={
 'model':'',
 'temperature':.7,
 'top_p':.95,
 'repeat_penalty':1.1,
 'max_tokens':2048,
 'num_ctx':8192,
 'profile':'Programador',
 'theme':'oscuro',
 'bubble':'Azul iPhone',
 'terminal':False,
 'edition':'BETA',
 'autoname':True,
 'knowledge_enabled':True,
 'knowledge_sources':5,
 # El modelo puede pedir usar herramientas (buscar en el conocimiento, leer
 # archivos del proyecto, consultar la memoria…). Desactivarlo devuelve a
 # MATEO al comportamiento de solo conversación.
 'tools_enabled':True,
 # Búsqueda web (DuckDuckGo). Apagado por defecto: es la única herramienta
 # que sale a internet, a diferencia de todo lo demás en la app, que es 100 %
 # local. Con el interruptor apagado el modelo ni siquiera ve la herramienta.
 'websearch':False,
 # Voz de respuesta («Escuchar»): 'sapi' es la voz de Windows, que ya viene
 # instalada; 'piper' es la voz natural en español (Piper TTS local,
 # es_MX-claude-high), que se descarga una sola vez desde Ajustes. Si Piper
 # está elegida pero no instalada o falla, «Escuchar» cae a SAPI5.
 'tts_engine':'sapi',
 # Modo Jarvis (1.7.24): con True, la conversación por voz solo
 # responde a frases que empiezan por «MATEO» (activación sobre la
 # transcripción local de Whisper); con False responde a todo lo que
 # oye, como la conversación continua de siempre.
 'jarvis_wake':True,
 # [1.7.27] Briefing con clima (open-meteo, sin clave): apagado por
 # defecto; solo se consulta si Mateo activa red+ciudad. Ciudad por
 # defecto Aguascalientes, editable en Ajustes. Sin activar, Jarvis
 # dice que no tiene el clima y da el resto del briefing.
 'clima_enabled':False,
 'clima_ciudad':'Aguascalientes',
 # [1.7.27] Compañero iPhone por red local: apagado por defecto,
 # emparejamiento con código y sesiones revocables. Solo LAN.
 'lan_enabled':False,
 'lan_port':8765,
 # [1.7.27] Memoria larga local (hechos/preferencias borrables).
 'memoria_enabled':True,
 # [1.7.28] Diseño Jarvis: píldora flotante (presencia con waveform y
 # subtítulos mientras Jarvis está en marcha), click-through opcional
 # (los clics la atraviesan y ya no se puede pulsar para expandir),
 # tema del HUD (cian/dorado/rojo sobrios) y núcleo (esfera/aro, tecla
 # V). Solo diseño: wake «MATEO» y confirmación backend intactos.
 'jarvis_pildora':True,
 'jarvis_pildora_click_through':False,
 'jarvis_tema':'cian',
 'jarvis_nucleo':'esfera',
 # [1.7.29] Personalidades (jarvis/friday/compa), modo centinela
 # opt-in, gestos por webcam apagados por defecto y rutinas
 # aprendidas (solo sugieren, nunca ejecutan solas).
 'jarvis_personalidad':'jarvis',
 'jarvis_centinela':False,
 'jarvis_gestos':False,
 'jarvis_rutinas_aprendidas':True,
 # [1.7.30] Ventanas/escritorio por voz (reversible, sin matar
 # procesos), dictado en cualquier app opt-in con su atajo,
 # documentos personales opt-in solo en carpetas elegidas y modo
 # estudio. Todo apagado salvo lo reversible/inofensivo.
 'jarvis_ventanas':True,
 'dictado_enabled':False,
 'dictado_hotkey':'ctrl+alt+d',
 'documentos_enabled':False,
 'documentos_carpetas':[],
 'estudio_enabled':True,
 # [1.7.31] Jarvis de verdad: bandeja/siempre despierto opt-in,
 # arranque con Windows opcional, solo-mi-voz/cara opt-in, casa
 # inteligente LAN opt-in (token cifrado fuera de settings),
 # calendario local, correo opt-in (credenciales cifradas fuera de
 # settings), proactivo con silencio, salida de audio/bocina y
 # autorreparación segura opt-in. Todo apagado salvo calendario.
 'jarvis_bandeja':False,
 'jarvis_siempre_despierto':False,
 'jarvis_arranque_windows':False,
 'jarvis_solo_mi_voz':False,
 'jarvis_cara':False,
 'casa_enabled':False,
 'casa_url':'',
 'calendario_enabled':True,
 'correo_enabled':False,
 'proactivo_enabled':False,
 'proactivo_silencio_inicio':'22:30',
 'proactivo_silencio_fin':'07:30',
 'jarvis_salida_audio':'',
 'jarvis_modo_bocina':False,
 'jarvis_autorreparacion':False,
 # [1.7.41] Jarvis Iron Man: OBS local, clic por descripción,
 # piloto de navegador por pasos, presencia local y preparación
 # de PC por rutinas. Todo opt-in apagado por defecto; nada actúa
 # solo sin confirmación por el canal de origen. La contraseña de
 # OBS NO va en settings: se guarda cifrada fuera, como casa/correo.
 'jarvis_obs':False,
 'jarvis_obs_puerto':4455,
 'jarvis_clic_descripcion':False,
 'jarvis_piloto_navegador':False,
 'jarvis_presencia':False,
 'jarvis_preparar_pc':False,
 # [1.7.42] Mapa HUD offline + ojo que todo lo ve + MCP +
 # satélites LAN. Todo opt-in apagado; tiles solo con permiso;
 # la cámara nunca graba y lleva indicador visible.
 'jarvis_mapa':False,
 'jarvis_mapa_tiles':False,
 'jarvis_ojo_camara':False,
 'jarvis_mcp':False,
 'jarvis_satelites':False,
 'jarvis_ojo_mundo':False,
 'jarvis_ojo_mundo_internet':False,
 # [1.7.43] God's Eye View oficial (MIT) bajo demanda en la PC de
 # Mateo: commit fijado, hash, escaneo, localhost. Opt-in apagado.
 'jarvis_gods_eye':False,
 'jarvis_gods_eye_internet':False,
 'jarvis_gods_eye_sha256':'',
 # [1.7.53] Menú lateral escondido: Mateo pidió que no se vean
 # todas las opciones; nace escondido, se abre con el botón de la
 # cabecera y el estado se recuerda aquí (settings.json), porque
 # el localStorage de QtWebEngine por file:// no persiste.
 'menu_oculto':True,
 # [1.7.66] Tutorial de 3 pasos del primer arranque: se enseña una
 # vez (saltable) y se puede reabrir desde Ayuda o Ajustes.
 'tutorial_visto':False,
 # Publicar la API compatible con OpenAI en un puerto fijo para que otras
 # aplicaciones puedan usar el modelo. Apagado por defecto: mientras esté
 # activo, cualquier programa del equipo puede hablar con el modelo.
 'api_enabled':False,
 'api_port':8080,
 # Protección opcional de la API compatible con OpenAI. Si se publica la API
 # desde la interfaz y no existe una clave, webstudio genera una nueva.
 'api_key':'',
 # Atajo global de teclado (capacidad 1.6.0): muestra u oculta la ventana
 # desde cualquier aplicación. Solo funciona en Windows; en Linux la app
 # arranca igual y Ajustes explica que no está disponible.
 'hotkey_enabled':True,
 'hotkey':'ctrl+alt+m',
 # Bot de Discord/Telegram (1.6.2, N-06): el modo privado viene APAGADO
 # por defecto por decisión del proyecto (el bot avisa en el registro
 # cuando arranca en público). Las listas son IDs numéricos de usuario
 # separados por comas; `bot.py` ignora lo que no sea un entero.
 'bot_private':False,
 'bot_allowed_discord_ids':'',
 'bot_allowed_telegram_ids':'',
 # Límite por usuario del bot de Discord/Telegram (1.6.8, H-08): como
 # mucho `bot_rate_limit_max` respuestas cada
 # `bot_rate_limit_window_seconds` segundos por usuario; al pasarse, la
 # espera empieza en `bot_rate_limit_backoff_seconds` y se duplica hasta
 # `bot_rate_limit_backoff_max_seconds`. `bot_rate_limit_max` 0 = sin
 # límite. Son los mismos valores por defecto que `services/bot.py`
 # (BOT_RATE_LIMIT_*); antes no estaban aquí y `_sanitize` los borraba
 # de settings.json, así que la única vía que funcionaba era la variable
 # de entorno. (1.6.9, hallazgo P1) `bot_rate_limit_max_users` tope de
 # usuarios distintos con registro activo en la ventana (500 por
 # defecto): sin él, un bot público podía crecer en memoria sin freno
 # dentro de una ventana. (1.6.10, H-02) El tope NO se puede desactivar:
 # un 0 o negativo en settings.json vuelve al valor seguro por defecto
 # (500) en vez de quitar el límite; el máximo sigue siendo 10000.
 'bot_rate_limit_max':30,
 'bot_rate_limit_window_seconds':600,
 'bot_rate_limit_backoff_seconds':60,
 'bot_rate_limit_backoff_max_seconds':600,
 'bot_rate_limit_max_users':500,
}
PROFILES={'Programador':'Prioriza código seguro, correcto y comprobable.','Profesor':'Explica paso a paso con ejemplos.','Investigador':'Separa evidencia y suposiciones.','General':'Ayuda con claridad.','Rápido':'Responde con lo esencial.','Profundo':'Analiza alternativas y riesgos.','Roblox':'Escribe Luau para Roblox Studio, con cliente y servidor separados.'}

# Rangos válidos por parámetro numérico. Se usan al cargar para no arrancar
# con una configuración imposible (por ejemplo num_ctx=0) que haría fallar a
# llama-server con un error incomprensible para el usuario.
LIMITS={
 'temperature':(0.0,2.0),
 'top_p':(0.05,1.0),
 'repeat_penalty':(1.0,2.0),
 'max_tokens':(64,32768),
 'num_ctx':(512,131072),
 'knowledge_sources':(0,20),
 'api_port':(1024,65535),
 'lan_port':(1024,65535),
 'jarvis_obs_puerto':(1024,65535),
 # Límite por usuario del bot (1.6.8, H-08). `bot_rate_limit_max` 0 =
 # sin límite (por eso su mínimo es 0 y no 1); el resto tiene mínimo 1
 # porque una ventana o una espera de 0 segundos no tiene sentido.
 # (1.6.9) `bot_rate_limit_max_users` tenía mínimo 0 (sin tope); el
 # máximo 10000 acota la memoria aun con el tope subido a mano
 # (~16 MiB en el peor caso, 10.000 registros con la ventana llena).
 # (1.6.10, H-02) El tope ya no se puede desactivar: `_sanitize`
 # convierte un 0 o negativo en el valor seguro por defecto (500) en
 # vez de dejarlo en 0 o bajarlo al mínimo 1 (que expulsaría a casi
 # todo el mundo); el rango de `_clamp` se queda en (0, 10000) y la
 # conversión a 500 se hace justo después, con su propio comentario.
 'bot_rate_limit_max':(0,1000),
 'bot_rate_limit_window_seconds':(1,86400),
 'bot_rate_limit_backoff_seconds':(1,3600),
 'bot_rate_limit_backoff_max_seconds':(1,3600),
 'bot_rate_limit_max_users':(0,10000),
}


def _clamp(key, value):
    """Devuelve un valor numérico dentro de rango. Si el valor guardado no es
    un número (por ejemplo el literal 'caliente'), se cae al valor por defecto
    en vez de dejarlo pasar tal cual y romper la inferencia más adelante."""
    if key not in LIMITS:
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return DEFAULT[key]
    low, high = LIMITS[key]
    return min(high, max(low, value))


def _sanitize(value):
    """Aplica DEFAULT sobre lo guardado y corrige valores fuera de rango o de
    tipo equivocado. Un settings.json editado a mano ya no puede dejar la app
    en un estado que no arranca."""
    merged=dict(DEFAULT)
    if not isinstance(value,dict):
        return merged
    for key in DEFAULT:
        if key in value:
            merged[key]=value[key]
    for key in LIMITS:
        merged[key]=_clamp(key,merged[key])
    # (1.6.10, H-02) El tope de usuarios del bot no se puede desactivar:
    # un 0 o negativo en settings.json (que `_clamp` dejaría en 0)
    # vuelve al valor seguro por defecto (500), no al mínimo 1: un tope
    # de 1 expulsaría a casi todo el mundo y un 0 quitaría la
    # protección de memoria del limitador. `services/bot.py` aplica la
    # misma regla a constructor y variable de entorno, así que el tope
    # existe siempre, venga de donde venga la configuración.
    if merged['bot_rate_limit_max_users'] < 1:
        merged['bot_rate_limit_max_users']=DEFAULT['bot_rate_limit_max_users']
    if not isinstance(merged.get('model'),str):
        merged['model']=''
    if not isinstance(merged.get('api_key'), str):
        merged['api_key'] = ''
    merged['api_key'] = merged['api_key'].strip()[:128]
    if not isinstance(merged.get('profile'),str) or merged['profile'] not in PROFILES:
        merged['profile']=DEFAULT['profile']
    if merged.get('tts_engine') not in {'sapi', 'piper', 'kokoro'}:
        merged['tts_engine'] = 'sapi'
    # [1.7.28] Tema/núcleo Jarvis: valor inventado a mano vuelve al
    # defecto en vez de romper el HUD.
    if merged.get('jarvis_tema') not in {'cian', 'dorado', 'rojo'}:
        merged['jarvis_tema'] = 'cian'
    if merged.get('jarvis_nucleo') not in {'esfera', 'aro'}:
        merged['jarvis_nucleo'] = 'esfera'
    if merged.get('jarvis_personalidad') not in {'jarvis', 'friday', 'compa'}:
        merged['jarvis_personalidad'] = 'jarvis'
    for key in ('terminal','autoname','knowledge_enabled','tools_enabled','api_enabled','websearch','hotkey_enabled','bot_private','jarvis_wake','clima_enabled','lan_enabled','memoria_enabled','jarvis_pildora','jarvis_pildora_click_through','jarvis_centinela','jarvis_gestos','jarvis_rutinas_aprendidas','jarvis_ventanas','dictado_enabled','documentos_enabled','estudio_enabled','jarvis_bandeja','jarvis_siempre_despierto','jarvis_arranque_windows','jarvis_solo_mi_voz','jarvis_cara','casa_enabled','calendario_enabled','correo_enabled','proactivo_enabled','jarvis_modo_bocina','jarvis_autorreparacion','menu_oculto','tutorial_visto'):
        merged[key]=bool(merged.get(key))
    # [1.7.30] Atajo de dictado: solo opciones de Ajustes.
    try:
        from services.dictado import normalizar_atajo_dictado
        merged['dictado_hotkey']=normalizar_atajo_dictado(merged.get('dictado_hotkey'))
    except Exception:
        merged['dictado_hotkey']=DEFAULT['dictado_hotkey']
    # [1.7.30] Carpetas de documentos: lista de rutas texto, acotada.
    carpetas=merged.get('documentos_carpetas')
    if not isinstance(carpetas,list):
        carpetas=[]
    merged['documentos_carpetas']=[str(c).strip()[:500] for c in carpetas if isinstance(c,str) and str(c).strip()][:20]
    # (1.6.2, N-06) Las listas blancas del bot son texto ('123,456'): si
    # vienen como lista u otro tipo (settings.json editado a mano), se
    # vacían en vez de romper el arranque; `bot.py` ya ignora los valores
    # que no son enteros al leerlas.
    if not isinstance(merged.get('clima_ciudad'),str) or not merged['clima_ciudad'].strip():
        merged['clima_ciudad']=DEFAULT['clima_ciudad']
    merged['clima_ciudad']=merged['clima_ciudad'].strip()[:80]
    for key in ('bot_allowed_discord_ids','bot_allowed_telegram_ids'):
        if not isinstance(merged.get(key),str):
            merged[key]=''
        merged[key]=merged[key].strip()[:512]
    # [1.7.31] Textos acotados y horas HH:MM válidas.
    for key, limite in (('casa_url', 300), ('jarvis_salida_audio', 200)):
        if not isinstance(merged.get(key), str):
            merged[key] = ''
        merged[key] = merged[key].strip()[:limite]
    for key in ('proactivo_silencio_inicio', 'proactivo_silencio_fin'):
        valor = str(merged.get(key) or '').strip()
        partes = valor.split(':')
        valido = len(partes) == 2 and partes[0].isdigit() and partes[1].isdigit() and 0 <= int(partes[0]) <= 23 and 0 <= int(partes[1]) <= 59
        merged[key] = (f"{int(partes[0]):02d}:{int(partes[1]):02d}" if valido else DEFAULT[key])
    # El atajo solo admite las opciones de Ajustes; un valor inventado o
    # editado a mano vuelve al valor por defecto en vez de romper el registro.
    try:
        from core.hotkey import normalize_combination
        merged['hotkey']=normalize_combination(merged.get('hotkey'))
    except Exception:
        merged['hotkey']=DEFAULT['hotkey']
    return merged


def load_settings():
    try:
        raw=SETTINGS.read_text(encoding='utf-8')
    except FileNotFoundError:
        return dict(DEFAULT)
    except OSError:
        return dict(DEFAULT)
    try:
        value=json.loads(raw)
    except (json.JSONDecodeError,ValueError):
        # Un settings.json corrupto (por ejemplo, un corte de luz a mitad de
        # escritura) dejaba la app con los valores por defecto y el archivo
        # roto se quedaba ahí para siempre. Lo apartamos para poder revisarlo.
        try:
            shutil.copy2(SETTINGS,SETTINGS.with_suffix('.json.corrupto'))
        except OSError:
            pass
        return dict(DEFAULT)
    return _sanitize(value)


def _restringir_permisos(ruta):
    """Deja `ruta` legible solo por el usuario actual (1.7.17, C-M4).

    settings.json guarda la clave Bearer de la API y antes quedaba con los
    permisos por defecto (legible por cualquier proceso del usuario). En
    POSIX es 0o600; en Windows se quita la herencia y se concede acceso
    solo al usuario actual con icacls. Mejor esfuerzo: si falla, el
    guardado no se rompe (el archivo sigue ahi, solo sin restringir).
    """
    try:
        if os.name == 'nt':
            import subprocess
            usuario = os.environ.get('USERNAME') or ''
            if usuario:
                proceso.run(['icacls', str(ruta), '/inheritance:r',
                                '/grant:r', f'{usuario}:F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=10, check=False)
        else:
            os.chmod(ruta, 0o600)
    except Exception:
        pass


def save_settings(value):
    """Escritura atómica: se escribe a un temporal y se renombra. Un corte a
    mitad no deja nunca un settings.json a medias."""
    payload=_sanitize(value)
    temp=SETTINGS.with_suffix('.tmp')
    temp.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    _restringir_permisos(temp)
    os.replace(temp,SETTINGS)
    _restringir_permisos(SETTINGS)
    return payload
