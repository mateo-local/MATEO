# Historial de cambios

# 1.7.66 — Empezar sin perderse: tutorial, velocidad medida y ayuda local (aprobado por Mateo)

Mateo aprobó solo estas tres cosas y rechazó expresamente cualquier control parental: no hay control parental, ni PIN, ni modo seguro en esta versión. 1) Tutorial corto de tres pasos al primer arranque (modelo ligero, escribir o hablar con Jarvis, todo queda en tu PC): saltable con botón, tecla Esc o la equis, se enseña una vez porque el ajuste `tutorial_visto` lo recuerda el motor en settings.json, visible también desde la bienvenida y reabrible cuando se quiera desde Ayuda, Ajustes o la paleta de comandos. 2) Prueba de velocidad honesta: al instalar o activar un modelo ligero, y con el botón de la tarjeta «Velocidad en tu PC» en Modelos y Ayuda, el motor local genera una respuesta real y se miden en esta máquina el tiempo hasta la primera respuesta, la duración total, las palabras contadas y las palabras por segundo, con etiqueta que dice si la medición incluye la carga del modelo. Sin modelo instalado se dice tal cual y no se enseña ninguna cifra; en modo demostración tampoco se inventa nada. La medición corre en un hilo con el mismo candado del chat y Detener también la corta. 3) Página Ayuda local en el menú lateral: tutorial en tres pasos, tarjeta de velocidad y preguntas frecuentes buscables (primeros pasos, modelos y requisitos, Jarvis, privacidad y problemas frecuentes), todo dentro de la aplicación, sin internet y sin cuentas. Diseño v2 redondeado oscuro cálido intacto, sin modo blanco, sin coordenadas ni ciudad, sin Fortnite, sin publicar. Evidencia visual en `capturas-1766/` con 46 imágenes dentro del ZIP (las 41 de siempre más Ayuda arriba/abajo y a 1280×720 y escala 125 %, y el tutorial), chequeo `ui/react/tools/capturas_1766.mjs` con semilla de seis defectos; los tests históricos de evidencia ahora aceptan 41 o más capturas vigentes. El fallo preexistente del iframe de God's Eye en `tests/test_developer_seguridad.py` no se tocó por estar fuera de alcance. Tests en `tests/test_1766_tutorial_velocidad_ayuda.py`.

# 1.7.65 — Arreglo del P3 de la auditoría ChatGPT de la 1.7.64 (solo empaque de evidencia)

ChatGPT auditó la 1.7.64: NO APROBADA TODAVÍA con cero P1, cero P2 y un único P3 (P3-01): `tests/test_1763_p2_02_chequeo_visual.py` exigía la carpeta histórica `capturas-1763/` dentro del ZIP de la 1.7.64, que solo empaqueta la evidencia vigente `capturas-1764/` con 41 imágenes; era una inconsistencia de reproducibilidad de la batería histórica, no un fallo funcional de MATEO. Lo mismo ocurría con `capturas-1762/` en el test de la 1.7.62. Ahora ambos tests históricos validan su carpeta si está en el árbol y, si no está empaquetada en el ZIP vigente, validan con la misma fuerza la evidencia de la versión actual (41 imágenes y pantallas clave, derivada de VERSION), sin debilitar el chequeo visual real. Evidencia de esta versión en `capturas-1765/` con 41 imágenes dentro del ZIP, chequeo `ui/react/tools/capturas_1765.mjs` con semilla de seis defectos. Solo eso: sin cambios de funciones, diseño, voz, switches, memoria, seguridad ni opt-in, sin modo blanco, sin coordenadas ni ciudad, sin Fortnite, sin publicar. El fallo preexistente del iframe de God's Eye en `tests/test_developer_seguridad.py` (heredado desde antes de la 1.7.63 aprobada) no se tocó por estar fuera de alcance. Tests en `tests/test_1765_p3_evidencia_historica.py`.

# 1.7.64 — Plan post-MiroFish: empezar fácil (aprobado por Mateo)

Tras la simulación de opinión de MiroFish (externa, no integrada), Mateo aprobó atacar las dos objeciones que salieron: hardware/descarga pesada y mensaje principal. 1) Modelo chico por defecto al primer arranque: la bienvenida ofrece MATEO Mini General 1.5B (1,2 GB, el ligero útil del catálogo ya existente) con descarga guiada de un botón; los modelos grandes siguen opcionales en Modelos y, como la bienvenida solo aparece sin ningún modelo instalado, nunca se pisa una elección ya hecha. 2) Requisitos claros por GPU/RAM en Modelos: tabla por tamaño (1.5B/3B/8B/14B/32B) con descarga, RAM mínima del catálogo real, RAM recomendada y VRAM estimada para GPU completa (modelo entero más contexto, etiquetada como estimación), con «CPU: sí» en todas; cada tarjeta del catálogo muestra también su VRAM estimada. 3) Mensaje principal en la bienvenida: «Tus cosas nunca salen de tu PC. Gratis, sin suscripción y sin cuentas». Diseño v2 redondeado oscuro cálido intacto, sin modo blanco, sin coordenadas ni ciudad, sin Fortnite, sin publicar. El portable sigue siendo arranque de un clic (MATEO.exe) con primera pantalla que guía; no se promete instalador .msi. El video real de Jarvis queda pendiente de grabarse en el PC de Mateo. Tests en `tests/test_1764_plan_mirofish.py`, capturas en `capturas-1764/`.

# 1.7.63 — Cierre del P2-02 restante (auditoría ChatGPT de la 1.7.62)

ChatGPT auditó la 1.7.62: NO APROBADA TODAVÍA, cero P1, P2-01 (superficies diferenciadas) y P3-01 (41 capturas dentro del ZIP) cerrados, y un único pendiente: tres huecos del chequeo visual `capturas_1762.mjs`, verificados reales. Nuevo `ui/react/tools/capturas_1763.mjs`: A) Jarvis ya no está excluido del chequeo (`.jarvis-topo` fuera del selector de exclusión; solo se excluye el canvas/svg decorativo), así que su texto se revisa traslape y corte como cualquier pantalla. B) Botones y campos también se revisan en horizontal (`scrollWidth` contra `clientWidth`), con ellipsis/line-clamp intencional reportado aparte. C) Umbral de traslape estricto: intersección mayor de 4px en ambos ejes y mayor del 3 % del bloque menor (antes 8px y 25 %, que dejaba pasar encimados parciales); 4px absorbe el redondeo de subpíxel y la relación ancestro/hijo, los contenedores con scroll, el overlay y la cabecera fija ya se tratan aparte. La autoprueba `SEMILLA=1` ahora siembra encimado total, encimado parcial bajo el umbral viejo, corte vertical, botón aplastado, botón con texto cortado en horizontal y encimado dentro de Jarvis, y solo pasa si atrapa los seis. Evidencia en `capturas-1763/` con 41 imágenes dentro del ZIP (11 pantallas arriba/abajo a 1440×900, 9 principales a 1280×720 y escala 125 %, ajustes con `?tema=claro` ignorado), revisadas una por una. Solo chequeo visual y versión: diseño, funciones, voz, switches, memoria, seguridad y opt-in intactos, sin modo blanco, sin coordenadas ni ciudad, sin Fortnite, sin publicar. Tests en `tests/test_1763_p2_02_chequeo_visual.py`.

# 1.7.62 — Correctiva de la auditoría ChatGPT de la 1.7.61 (P2-01, P2-02, P3-01)

ChatGPT auditó la 1.7.61: NO APROBADA TODAVÍA, cero P1, dos P2 y un P3, verificados reales. P2-01: en `app.css` las superficies `.card`, `.catalog-card`, `.tool-card`, `.memory-panel`, `.onb-card`, `.palette`, `.model-menu`, `.toast` y `.jarvis-panel` compartían idéntico fondo/borde/radio sin sombra, el lenguaje de tarjetas genéricas iguales que el diseño «Sin olor a AI» quería quitar. Ahora cada superficie tiene jerarquía propia por composición: catálogo como lista editorial con filo dorado y separadores internos, herramientas como baldosa tocable sin caja cerrada con icono en disco, memoria como contenedor protagonista con filas separadas por línea, ajustes como sección editorial con cabecera separada, bienvenida como hoja elevada, paleta/menú/toast flotantes con sombra de menú (toast en pastilla) y panel de Jarvis con su propio lenguaje HUD. Sin volver a cristal, degradados ni brillos; identidad negro cálido/dorado redondeado, sin modo blanco y Jarvis topografía intacto sin coordenadas ni ciudad. P2-02: nuevo `ui/react/tools/capturas_1762.mjs` que falla ante traslape entre bloques de texto, texto cortado en vertical/horizontal, contenido oculto por `overflow:hidden`, clipping interno de párrafos/títulos y botones/campos con altura insuficiente, además de pageerror, desborde horizontal, fuera de pantalla, tema no oscuro y texto de tema claro; el recorte intencional con line-clamp/ellipsis se reporta aparte. Incluye autoprueba `SEMILLA=1` que siembra un encimado, un corte y un botón aplastado y solo pasa si los atrapa. P3-01: la evidencia visual va dentro del ZIP fuente en `capturas-1762/` con 41 imágenes (11 pantallas arriba/abajo a 1440×900, 9 principales a 1280×720 y escala 125 %, y ajustes con `?tema=claro` ignorado), revisadas una por una. Funciones, voz, switches, memoria, seguridad y opt-in intactos, sin Fortnite, sin publicar. Tests en `tests/test_1762_auditoria_chatgpt.py`.

# 1.7.61 — Diseño «Sin olor a AI» v2 redondeado, sin modo blanco

Mateo dijo que el diseño se veía hecho con AI, aprobó en Figma la propuesta v2 redondeada y ordenó agregarla checando que no hubiera letras encimadas ni cortes, y quitar el modo blanco. Toda la app (Chat, Jarvis intacto con su topografía dorada, Investigar, Herramientas y Memoria, Modelos, Imágenes, Developer, Ajustes, Papelera y bienvenida) pasa a negro cálido con dorado suave como acento, cian solo en puntos de estado, cero degradados/cristal/brillos y cero tarjetas genéricas iguales: títulos serif editoriales, etiquetas doradas, compositor y buscadores en cápsula, botones/pastillas/interruptores redondeados, selección del menú curva y listas/filas reales. Sin modo blanco por completo: fuera el selector de tema de Ajustes, el botón de la cabecera, el comando de la paleta, el CSS claro y el diálogo claro de confirmación; la app es siempre oscura cálida y una preferencia vieja en claro (o un enlace ?tema=claro) migra a oscuro y se limpia. Revisión visual pantalla por pantalla arriba y abajo a 1440×900, 1280×720 y escala 125 % en `capturas-1761/`, sin desborde horizontal ni texto fuera de pantalla. Funciones, voz, switches, memoria, seguridad y opt-in intactos, sin coordenadas ni ciudad en la UI, sin Fortnite, sin publicar. Tests en `tests/test_1761_sin_olor_ai.py` y capturas con `ui/react/tools/capturas_1761.mjs`.

# 1.7.60 — Jarvis topografía dorada (propuesta 13 aprobada en Figma)

Mateo juzgó genéricos el HUD anterior y varias propuestas; aprobó en Figma la propuesta 13 «topografía mejorada» y pidió meterla a su AI súper futurista. Nueva cara de Jarvis: negro cálido, líneas topográficas doradas suaves con profundidad a la derecha y centro ojo/sol brillante en canvas vivo que se expande con el nivel real del micrófono al escuchar, fluye al pensar y emite pulsos desde el centro al hablar; tipografía editorial gigante abajo a la izquierda con el texto real de Jarvis (parcial en vivo o último turno, tamaño adaptado y scroll si es largo), estado en micro-etiqueta, onda de voz y módulos Voz/Memoria/Pantalla/Casa en línea discreta con estado real. Cero paneles, tarjetas, anillos HUD ni estadísticas falsas en la vista principal: telemetría, mapa local, ojo, conversación, sistemas e interruptores viven en el menú «Controles», clicables como siempre. Privacidad: jamás coordenadas ni nombre de ciudad en la UI (Mateo: si algún día publica la AI, nada debe doxearlo); también se quitaron del panel de mapa y del destino del globo. Wake word «MATEO», voz con aviso visible si fallan los motores, confirmación hablada, opt-in y demás funciones intactos; solo cambia la cara de Jarvis, sin Fortnite, sin publicar. Tests en `tests/test_1760_topografia.py` y capturas en `capturas-1760/` (ESCUCHANDO, PENSANDO, HABLANDO, controles, 1280×720 y escala 125 %).

# 1.7.59 — Test histórico sin pin de versión vieja (P3 de la auditoría ChatGPT de la 1.7.58)

ChatGPT auditó la 1.7.58: APROBACIÓN TÉCNICA con cero P1 y cero P2 (el aviso de fallo de voz quedó cerrado) y un único P3: `tests/test_1740_voz_modelos.py` exigía en su test de versión la 1.7.45 exacta en `core/version.py`, `installer/MATEO.iss` y `demoState.js`, así que fallaba en cualquier versión posterior aunque la app estuviera bien; era un test obsoleto, no un fallo de Jarvis. Ahora ese test comprueba la consistencia de la versión actual en los cuatro sitios (VERSION, `core/version.py`, `installer/MATEO.iss`, `demoState.js`) y que la entrada histórica de la 1.7.45 sigue en este CHANGELOG, igual que los tests históricos actualizados en la 1.7.57. Solo eso: sin cambios de funciones, diseño, motores, permisos ni opt-in, sin Fortnite, sin publicar. Tests en `tests/test_1759_p3_test_historico.py`.

# 1.7.58 — Aviso visible si la voz falla (P2 de la auditoría ChatGPT de la 1.7.57)

ChatGPT auditó la 1.7.57: P1 cerrado y un único P2 pendiente. En `ui/webstudio.py` el hilo de voz llamaba `Voice.get().speak(text)` sin mirar su `False` y emitía `voiceStopped` con cadena vacía, así que si pyttsx3 y el respaldo SAPI fallaban los dos, Mateo no veía ningún aviso y el motivo quedaba solo en `last_error`/log. Ahora el hilo comprueba el resultado: si ningún motor pudo hablar, el motivo real viaja en `voiceStopped`, el puente lo pasa (`bridge.js`) y el store lo muestra como aviso de error («No se pudo reproducir la voz: la conversación sigue por texto. Motivo: …»). Parar la voz a propósito o no tener nada que decir no avisa: `services/voice.py` limpia `last_error` en esos casos y la señal va vacía, igual que cuando la frase suena. La sesión Jarvis ya avisaba por su cuenta (`services/voice_chat.py`) y no cambia. Solo eso: diseño, motores, permisos y opt-in intactos, sin Fortnite, sin publicar. Tests en `tests/test_1758_aviso_fallo_voz.py`.

# 1.7.57 — Correctiva de la auditoría ChatGPT de la 1.7.56

ChatGPT auditó la 1.7.56 y dio NO APROBADA TODAVÍA con un P1: el ZIP fuente importaba `ui/react/src/pages/Tools.jsx` en App.jsx pero el archivo no iba dentro del ZIP (el empaquetador heredaba la lista de archivos de la versión anterior y la página Herramientas y Memoria, nueva en 1.7.52, nunca se añadió), así que el proyecto React no era compilable desde el ZIP entregado. La app instalada sí la traía; el fallo era del paquete fuente. Ahora el empaquetador incluye todo `ui/react/src` y verifica que ningún import relativo quede sin resolver dentro del ZIP, y un test nuevo (`tests/test_1757_auditoria_chatgpt.py`) fija que Tools.jsx existe y que todo import de la UI resuelve a un archivo real. También se quita el `backdrop-filter` de las tarjetas de cristal de Jarvis (prohibido desde 1.7.49; fondo casi opaco en su lugar, igual de legible y más barato en QtWebEngine) y se actualizan los tests históricos 1.7.44–1.7.56 que exigían la versión exacta vieja o tokens/selectores del diseño esmeralda sustituido por Nexo en 1.7.51: ahora comprueban consistencia de la versión actual y los tokens Nexo vigentes. Vite compila desde el árbol completo. Funciones, seguridad y opt-in intactos, sin Fortnite, sin publicar.

# 1.7.56 — Jarvis habla y HUD premium (prueba real de Mateo)

Mateo probó la 1.7.55: Jarvis no hablaba nada (respondía solo por chat), el HUD se veía muy feo, los interruptores no eran clicables, al dar Detenido y en Ajustes salía React error #31, y el modo blanco era ilegible con tarjetas cortadas y texto oscuro sobre oscuro. Causa de la voz: un único motor pyttsx3/SAPI creado en un hilo y usado desde otro (apartamento COM) con errores tragados en silencio. Ahora cada frase crea su motor en el hilo que habla con COM inicializado, voz en español si existe, respaldo SAPI directo y aviso en pantalla con el motivo si todo falla. HUD Nexo Iron Man premium: esfera viva protagonista, anillos holográficos según estado, tarjetas de cristal con aire. Interruptores clicables reales conectados a su ajuste. Error #31 arreglado de raíz normalizando objetos del backend antes de pintarlos en todas las páginas. Tema claro completo legible, sin cortes laterales. Tests en `tests/test_1756_jarvis_voz_hud.py` y `tests/test_voice_tts_motor_por_hilo.py`. Sin publicar.

# 1.7.55 — Logo oficial

Mateo aprobó el logo nuevo (M cian con acentos dorados dentro del anillo holográfico de Jarvis, sobre obsidiana) y pidió ponerlo en la app de PC. Ahora es el icono `.ico` multi-tamaño del exe Windows (16 a 256 px, acceso directo y barra de tareas), el favicon, la marca del menú lateral y de la bienvenida, y el icono de ventana y de bandeja del sistema. Diseño Nexo, funciones y seguridad intactos, sin publicar. Tests en `tests/test_1755_logo_oficial.py`.

# 1.7.54 — Bienvenida limpia, sin tarjetas cortadas

Mateo vio en la captura de la 1.7.53 que abajo del chat se alcanzaban a ver unas tarjetas cortadas tras el compositor y pidió quitarlas (no tiene su PC a disposición y depende de las capturas). Eran las sugerencias «Crear algo / Resolver / Entender» de la bienvenida, que a 720p no cabían completas. Se quitan de `Welcome.jsx` (y su prop muerta en `Chat.jsx`): la bienvenida queda limpia con hero, prueba honesta (100 % local, 0 cuentas, Jarvis, Ojo del mundo) y píldoras Resumir/Traducir/Ideas, con aire abajo para que nada quede pegado ni cortado. Revisión de toda la app en capturas a 1280×720 y resoluciones comunes, cero cortes ni solapes. Diseño Nexo, funciones y seguridad intactos, sin publicar. Tests en `tests/test_1754_bienvenida_limpia.py`.

# 1.7.53 — Menú escondido con botón

Mateo pidió que no se vean todas las opciones: menú lateral escondido que se abre con botón. La barra lateral nace escondida y se abre/cierra con el botón de panel de la cabecera (también Ctrl+B, Esc para esconderlo, botón «Esconder menú» dentro de la barra y comando en la paleta Ctrl+K), con animación suave de deslizamiento y el contenido ocupando todo el ancho al esconderse. El estado se recuerda entre sesiones en `settings.json` (`menu_oculto`, guardado por el motor, no en el navegador): si Mateo lo deja abierto, la próxima vez abre abierto. En ventana estrecha/móvil sigue el panel deslizante de siempre. Diseño Nexo intacto (obsidiana #0A0D14, cian #00E5FF, dorado #F5C451, sin degradados, iconos Lucide reales), español revisado, funciones y seguridad intactas, sin publicar. Tests en `tests/test_1753_menu_escondido.py`.

# 1.7.52 — Herramientas y Memoria en pantalla aparte

Mateo pidió Herramientas y Memoria como pantalla separada, como la imagen Nexo, y no dentro de la bienvenida. Nueva página con botón «Herramientas» en el menú lateral (y en la paleta de comandos): tarjetas de cristal sutil con herramientas reales (Resumir, Traducir e Ideas dejan el texto listo en el compositor del chat; Investigar a fondo, Developer e Imágenes navegan a su página) y memoria local de verdad, leída del estado real del backend con añadir, buscar, editar y borrar por el puente existente; en demostración los ejemplos se etiquetan y en uso real jamás se inventa un recuerdo. La bienvenida ya no duplica la sección y sus píldoras precargan el compositor en vez de enviar el texto a medias. Iconos Lucide reales, sin degradados, español revisado. Tests en `tests/test_1752_herramientas_memoria.py`.

# 1.7.51 — Diseño Nexo adaptado a MATEO en PC

Mateo aprobó el diseño Nexo y pidió agregarlo checando todo el prompt. Adaptado a escritorio y con la marca MATEO intacta: fondo obsidiana #0A0D14, cian eléctrico #00E5FF y dorado suave #F5C451 en toda la app, chat con acciones rápidas reales (Resumir, Traducir, Ideas), sección Herramientas y Memoria con tarjetas de cristal sutil y memoria local honesta, Ajustes con indicadores cian/dorado, y Modo JARVIS con anillos holográficos cian/dorado, waveform y marcas HUD. Español revisado, sin texto de demostración en uso real, funciones y seguridad intactas, sin publicar. Tests en `tests/test_1751_diseno_nexo.py`.

# 1.7.50 — Cero errores visibles (foto real de Mateo)

Mateo mandó foto de la 1.7.49 en su PC: HUD cortado, cajas TÚ/JARVIS vacías con guiones y texto «(demo)» con alertas falsas. Causa raíz: cualquier fallo del puente QWebChannel caía en silencio al modo demostración, incluso dentro de la app real. Ahora dentro de QtWebEngine el puente espera/reintenta el transporte, una señal ausente no tumba la conexión y, si aun así no conecta, se enseña un error claro con botón Reintentar: jamás datos de ejemplo en uso real (demo solo fuera de Qt, para diseño). Además: transcripción sin cajas vacías (una línea honesta si no hay turnos), telemetría solo con datos reales, «Sin comprobar» en vez de guiones, escena Jarvis compacta que cabe a 720p/escala 125 % sin cortarse, cabecera sin botón huérfano, cada página empieza arriba al navegar, sidebar compacto en ventana baja y píldora de Modelos sin tapar tarjetas. Revisión página por página de ortografía y diseño. Tests en `tests/test_1750_cero_errores.py`.

# 1.7.49 — Aspecto marketing (vendible, sin humo)

Mateo juzgó la 1.7.48 «muy básica» y pidió aspecto marketing. Mockup primero en `diseno-1749/mockup.html` (hero de bienvenida + modelos, capturado y mirado), luego capa fiel en `app.css` y hero nuevo en `Welcome.jsx`: titular protagonista «Tu AI. Tu PC. Tus reglas.», halo esmeralda de anillos sólidos y retícula de puntos, tipografía grande, prueba honesta en tarjetas (100% local, 0 cuentas, Jarvis por voz, ojo del mundo), sugerencias como tarjetas de producto con flecha, botón primario esmeralda con brillo, navegación activa con tinte de marca, titulares de página grandes, tarjetas con profundidad y hover que levanta, composer protagonista con brillo al enfocar. Cero degradados de ningún color (el brillo sale de sombras y capas sólidas), iconos Lucide reales, animaciones suaves con respeto a `prefers-reduced-motion`. Funciones, seguridad y opt-in intactos, sin Fortnite, sin publicar. Tests en `tests/test_1749_marketing.py`.

# 1.7.48 — Diseño premium (proceso tipo Figma)

Mateo pidió otro diseño porque la app se veía «súper hecha solo con código» y pidió usar app de diseño de apps. Proceso profesional tipo Figma: primero tablero de diseño con tokens y 4 frames (chat, modelos, ajustes, Jarvis HUD) en `diseno-1748/mockup.html`, capturados, mirados e iterados (iconos Lucide reales extraídos del paquete, nada dibujado a mano); luego implementación fiel en `app.css`. Cambios: fondo #101013 y superficies en capas (#141417 sidebar, #1a1a1e tarjetas, #222228 elevada), acento esmeralda refinado #2fbf71 en vez del verde neón, sombras suaves con luz superior interior, tarjetas radio 20 con hover que levanta, composer flotante radio 26 con sombra profunda, burbuja de usuario con cola, nav activa con barra de acento, tarjeta «Todo local», paneles Jarvis radio 20. Sin degradados morado/azul. Funciones, seguridad y opt-in intactos, sin Fortnite, sin publicar. Tests en `tests/test_1748_diseno_premium.py`.

# 1.7.47 — Personas de verdad, globo épico y satélite de otro cuarto

Mateo aprobó los tres cambios juzgados en la 1.7.46. (1) Detección de personas mejor que Haar solo: HOG + SVM de peatones de OpenCV (cuerpo completo, cualquier orientación) combinado con Haar de caras de respaldo, cajas solapadas contadas una vez, modelo 100% local sin descarga, opt-in con indicador y cero grabación; el HUD/Ajustes dicen qué detector corre. (2) Globo esquemático épico: continentes, luz/terminador, retícula curva, anillo orbital y puntos de capas con halo (sigue esquemático honesto; el fotorrealista es el God's Eye oficial). (3) Cliente satélite pa' otro cuarto: página LAN en `/satelite` que se abre en el celular, se empareja con el código de un solo uso del HUD (URL visible en HUD) y manda la voz transcrita por el navegador o texto escrito; solo IPs privadas, anti fuerza bruta en el emparejamiento, token solo en la sesión de la pestaña, sin guardar audio. Seguridad y opt-in intactos, sin Fortnite, sin publicar. Tests en `tests/test_1747_personas_globo_satelite.py`.

# 1.7.46 — Correctiva de auditoría (ChatGPT NO APROBADA 1.7.45: 6 P2 + 1 P3)

Sin funciones nuevas: conectar de verdad o decir honesto. Ojo webcam: abre cámara real con OpenCV/Haar o no enciende y el indicador «cámara activa» solo sale con cámara real. MCP y satélites LAN: servidor HTTP local real (POST /mcp con token en 127.0.0.1; satélites por LAN privada con código de un solo uso, código/URL/token visibles en HUD). Capas del ojo del mundo: descarga real de fuentes públicas con permiso, puntos proyectados en el globo y estado por capa. Tiles OSM: imágenes reales en el mapa solo con permiso, esquemático offline de respaldo. God's Eye: primera instalación enseña el SHA-256 y exige confirmarlo como ancla (no hay hash confiable de fábrica; no se instala a ciegas) e instalación atómica en carpeta temporal que conserva la anterior si algo falla. Capturas sin rutas del autor (relativas + variables de entorno). Tests en `tests/test_1746_correctiva.py`.

# 1.7.45 — Pulido estético aprobado: HUD completo, mapa grande, chat con vida

Mateo juzgó la 1.7.44 y aprobó cambiar lo que se veía flojo. HUD Jarvis: el centro completo (núcleo, estado, subtítulos, waveform y botones Iniciar/Parar) ahora cabe en la ventana sin scroll y el botón ya no queda cortado abajo; columna izquierda más ancha. Telemetría: sin lecturas reales ya no pinta siete guiones en un panel enorme, enseña una línea honesta («Sin lecturas todavía…») y con datos solo salen las filas que tienen valor real (p. ej. sin batería en PC de escritorio). Mapa de Aguascalientes más grande y legible, con marco técnico y etiquetas con halo. Chat con más vida sin perder el flat tipo ChatGPT: acento verde sólido de la marca en avatar, burbuja propia, cita, composer al enfocar, botón enviar y bienvenida, sin degradados ni assets inventados. Modelos y Ajustes menos cargados: tarjetas compactas con descripción a dos líneas (la ficha sigue completa) y filas de ajuste más bajas. Seguridad, opt-in y confirmaciones intactos, sin Fortnite, sin publicar. Tests nuevos en `tests/test_1745_estetica.py`.

# 1.7.44 — Estética página por página: 10 rondas de revisión

Mateo pidió arreglar todo, checar 10 veces la aplicación página por página y a fondo, con lo mejor en estética. Se capturaron las 8 páginas + HUD Jarvis en cada ronda y se miraron las capturas. Rondas: (1) línea base de todas las páginas; (2) mapa HUD sin etiquetas encimadas (anclas por lugar, nombres cortos), chat alineado a su columna (Exportar/Comparar/Adjuntar/micrófono), telemetría compacta, aviso «hay más modelos» legible; (3) botones muertos: «Usar» en Modelos pasaba la etiqueta y no activaba ese modelo (ahora target real + backend que resuelve etiqueta), paleta de comandos con Jarvis/Investigar y exportar con id, onboarding que cierra al navegar, chips de ejemplo no pulsables, «Instalar voz Whisper tiny» honesto, demo que avisa en vez de callar y no pierde mapa/ojo/mundo al iniciar Jarvis, Papelera con confirmación; (4) Developer deshabilitado sin proyecto/tarea y sin badge «Nuevo» viejo; (5) Imágenes con «Copiar comando» y sin dato personal de GPU; (6) Ajustes con índice rápido de tarjetas y copiar endpoint con aviso; (7) Chat: Regenerar solo en la última respuesta, sin Editar/Leer muertos en pendientes; (8) barra superior: icono de tema muestra el destino; (9) HUD: textos honestos sobre internet/mapa esquemático y Media Bay sin tapar la columna izquierda; (10) revisión final de todas las páginas. Textos «nada sale de aquí / todo en local sin internet» corregidos a «local por defecto; internet solo con tu permiso». Seguridad, opt-in y confirmaciones intactos, sin Fortnite, sin publicar. Tests nuevos en `tests/test_1744_estetica.py`.

# 1.7.43 — God's Eye View oficial en Jarvis + «llévame a…»

Mateo aceptó explícitamente el riesgo y pidió el repositorio oficial igualito, con revisión de seguridad muy bien hecha, y poder preguntarle una dirección a Jarvis para que se la ponga en el mundo. El clon de desarrollo no pasó la revisión de riesgo de ejecución del entorno de build, así que el código de terceros no se procesó ni se empaquetó en el portable: nuevo `services/jarvis_gods_eye.py` lo descarga bajo demanda en la PC de Mateo solo con opt-in + permiso de internet + «sí» por el canal de origen, fijado al commit exacto del repo oficial `bilawalsidhu/gods-eye-view` (MIT, Bilawal Sidhu, atribución visible), solo desde codeload.github.com, con SHA-256 verificado y guardado (una re-descarga con hash distinto se rechaza), extracción segura sin zip-slip ni enlaces simbólicos y ejecutables binarios en cuarentena, escaneo estático propio (scripts de instalación, dependencias, patrones sensibles, hosts salientes) en un manifiesto local, dependencias con `npm ci --ignore-scripts`, entorno limpio sin claves de MATEO y servidor solo en 127.0.0.1 con puerto aleatorio. Globo Cesium 3D vista satélite con capas públicas sin clave (vuelos, satélites, radio, terremotos, cámaras) tal como lo sirve el repo oficial; necesita Node.js en la PC y Jarvis lo dice honesto si falta. Voz: «MATEO, abre el ojo del mundo», «llévame a Guadalajara», «ponme la Torre Eiffel en el globo»: geocodificación offline de lugares conocidos y Nominatim/OpenStreetMap solo con permiso de internet; el destino va en la URL del globo y Jarvis dice las coordenadas sin fingir el vuelo si el globo lo ignora. Todo opt-in apagado en Ajustes → Jarvis Iron Man, sin Fortnite, sin publicar. Tests nuevos en `tests/test_1743_gods_eye.py`.

# 1.7.42 — Mapa HUD y el ojo que todo lo ve

Mateo pidió mapa y «el ojo que todo lo ve» para que Jarvis sea la más completa. Nuevo `services/jarvis_ojo_mapa.py`, todo local y opt-in apagado por defecto en Ajustes → Jarvis Iron Man: mapa esquemático OFFLINE de Aguascalientes en el HUD (SVG, cero red, lugares de referencia públicos, nunca su ubicación en vivo; tiles reales de OpenStreetMap solo con permiso explícito `jarvis_mapa_tiles`); ojo con webcam solo con opt-in + confirmación por canal, indicador rojo visible permanente mientras la cámara esté encendida, detección local de presencia/personas con detector inyectado, alertas con enfriamiento y cero grabación (ningún fotograma se guarda); servidor MCP local opt-in solo loopback/LAN privada con token y herramientas de solo lectura (estado, mapa, hora, sin control de PC); satélites micrófono remoto LAN opt-in con código de emparejamiento de un solo uso y solo IPs privadas. Globo del mundo completo estilo vista satélite inspirado en el concepto God's Eye View (MIT, sin copiar código ni marca) con capas públicas sin clave —vuelos OpenSky, satélites CelesTrak, terremotos USGS, radio Radio Browser— solo con opt-in + permiso de internet y atribución. WhatsApp como control remoto no se implementa (exigiría servicio externo); el compañero iPhone LAN ya existe. Wake word, confirmaciones y seguridad intactos, sin Fortnite. Tests nuevos en `tests/test_1742_ojo_mapa.py`.

# 1.7.41 — Jarvis Iron Man: HUD cinematográfico, OBS, clic, navegador, presencia

Mateo pidió un Jarvis literal como el de Iron Man, con mucho enfoque en diseño súper épico. Solo Jarvis cambia de diseño; la app principal sigue flat. HUD pantalla completa cinematográfico: esfera de partículas con ecualizador radial reactivo al nivel real de micrófono, ondas de choque de picos reales, anillos/órbitas, arranque con barrido y conteo real del checklist, estado en Orbitron grande, subtítulos en vivo tipo cine, reloj local real, telemetría real con umbrales semánticos, temas cian/dorado/rojo y núcleo esfera/aro. Canvas eficiente (partículas según tamaño, DPR acotado, pausa oculta, reduced-motion). Nuevas capacidades todo local y opt-in apagadas por defecto en Ajustes → Jarvis Iron Man: control de OBS por voz para ChapoBuilds (OBS WebSocket v5 solo 127.0.0.1 con cliente propio sin dependencias; escenas y grabación reversibles, iniciar/detener stream siempre con confirmación por canal); clic por descripción («pica donde dice Configuración») con modelo de visión local, coordenadas JSON validadas estrictas y confirmación obligatoria antes de picar; piloto de navegador paso a paso con aprobación en cada paso (solo http/https, nunca paga/inicia sesión/envía; clic en enlace y desplazar no se fingen sin control real del navegador); presencia local por inactividad de teclado/ratón sin cámara nueva, solo informa/sugiere; preparar la PC (modo stream/estudio/general) con plan seguro y confirmación, sugerido solo con patrón real de rutinas aprendidas, nunca ejecuta solo y sin Fortnite. Wake word «MATEO», confirmaciones por canal y seguridad 1.7.40 intactos. Tests nuevos en `tests/test_1741_ironman.py`.

# 1.7.40 — Correctiva: voz de Jarvis, borrado de modelos y selector

Sin funciones nuevas ni cambio de diseño. Mateo probó la 1.7.39 en Windows real y reportó tres bugs. (1) Voz: en Modelos el Whisper aparecía «INSTALADO / LISTO PARA DICTAR» pero Jarvis seguía diciendo «Falta el motor de voz (whisper.cpp)» y su botón no instalaba nada: `installVoiceModel` retornaba «ya está instalado» si el modelo existía aunque faltara el motor, el botón de Modelos quedaba deshabilitado en ese estado, y la caché TTL de «missing» servía la falta anterior sin reemitir el estado. Ahora se instala exactamente lo que falta (motor ~9 MB, modelo, o ambos), el estado se refresca sin reiniciar, los mensajes dicen qué falta exactamente, y se reconoce cualquier modelo de voz válido instalado (tiny o base, también al transcribir). (2) Borrado de modelos: la papelera no borraba `mateo-mini-general-1.5b-q5_k_m` ni `mateo-nano-0.6b-q8_0` porque `Path(name).stem` recortaba el nombre en el punto y `missing_ok` callaba el fallo; ahora el nombre se usa exacto, un modelo inexistente avisa, el traversal se rechaza, un archivo en uso lo dice explícitamente y borrar el modelo activo avisa que se detendrá el motor. (3) Selector de modelo: era un `<select>` nativo y Windows/QtWebEngine pintaba la lista con fondo blanco de sistema y selección azul; ahora es un dropdown propio con la superficie sólida del tema (flat oscuro/claro), cierre con clic fuera/Esc y check en el activo. (4) Pantalla gris: «Detenido» (cabecera) y «Local · privado» (compositor) solo navegan a Ajustes, pero un error de render en esa página desmontaba todo el árbol React (no había ErrorBoundary) y la app quedaba gris vacía sin recuperarse. Ahora cada página va tras un ErrorBoundary que enseña qué falló y ofrece «Volver al chat»/«Reintentar», y Ajustes tolera formas inesperadas de datos (memorias/tareas/respaldos/diagnóstico no-lista). Tests nuevos en `tests/test_1740_voz_modelos.py`.

# 1.7.39 — Correctiva: re-auditoría ChatGPT a 1.7.38

Sin funciones nuevas ni cambio de diseño. ChatGPT re-auditó la 1.7.38 (NO APROBADA TODAVÍA, sin P1 ni P3, sin regresiones de seguridad ni rendimiento, plantillas/escaneo/rutas personales confirmados) y dejó un P2: dos evasiones reproducibles del detector AST de subprocesos. Esta versión las cierra: `map(eval, codigos)` (y `exec`/`getattr`, también con alias y vía `filter()`) sobre un iterable no literal se marca como código no verificable estáticamente, igual que un `eval(codigo_externo)`; y un módulo dinámico de nombre no resoluble se propaga conservadoramente a sus atributos lanzadores (`x = importlib.import_module(modulo); x.run(...)`, también `getattr(x, 'run')`, `vars(x)['run']`, `x.__dict__['run']` y referencias asignadas). El `getattr(módulo_dinámico, nombre)` con nombre no literal sigue permitido: es la vía inocua de dependencias opcionales (`core/knowledge_index.py`). Controles negativos nuevos en `tests/test_1739_proceso.py`; plantillas, escaneo total y rutas personales quedan como fueron aprobados.

# 1.7.38 — Correctiva: re-auditoría ChatGPT a 1.7.37

Sin funciones nuevas ni cambio de diseño. ChatGPT re-auditó la 1.7.37 (NO APROBADA TODAVÍA, sin P1 ni P3, sin regresiones de seguridad ni rendimiento, plantillas/escaneo/rutas personales aprobados) y dejó un P2: el detector AST de subprocesos aún tenía evasiones reproducibles. Esta versión lo cierra: el detector (`tests/test_1736_proceso.py`, controles en `tests/test_1738_proceso.py`) ahora propaga alias de las funciones cargadoras/dinámicas mismas (`cargar = importlib.import_module`, `g = getattr`, `v = vars`, `imp = __import__`, `e = eval`, también en cadena), atrapa referencias dinámicas asignadas y usadas después (`f = getattr(subprocess, nombre); f(...)`, `d = vars(subprocess); d['run'](...)`), inspecciona el código de `eval`/`exec` como código real (incluido import dinámico encadenado `eval("__import__('subprocess').run(...)")`, código en variable/concatenado y `eval(compile(...))`; un `eval`/`exec` no verificable estáticamente se marca), resuelve nombres de módulo/atributo desde variables y concatenación, y cubre además `subprocess.__dict__`, `sys.modules[...]`, `operator.attrgetter`/`methodcaller`, `functools.partial`, `map(eval, ...)` y lanzamientos `asyncio.create_subprocess_*`/`pty.spawn`. Las plantillas de código generado, el escaneo de todo el árbol y el test de rutas personales quedan como fueron aprobados.

# 1.7.37 — Correctiva: re-auditoría ChatGPT a 1.7.36

Sin funciones nuevas ni cambio de diseño. ChatGPT re-auditó la 1.7.36 (NO APROBADA TODAVÍA, sin P1 ni P3, sin regresiones de seguridad ni rendimiento) y dejó un P2: el detector AST de subprocesos tenía falsos negativos reproducibles. Esta versión lo cierra: el detector (`tests/test_1736_proceso.py`, controles en `tests/test_1737_proceso.py`) ahora resuelve alias de módulo (`import subprocess as sp`), import directo (`from subprocess import run`), `getattr(subprocess, 'run')` (también con nombre no literal), `__import__`/`importlib.import_module('subprocess')`, `vars(subprocess)['run']`, alias por asignación, referencias sin llamar, `eval`/`exec` con código que lanza y `os.system`/`os.popen`/`os.exec*`/`os.spawn*`. Las plantillas de código generado se parsean como Python y se exige que `CREATE_NO_WINDOW` esté aplicado sintácticamente en el `creationflags` del lanzamiento (mencionarlo en un argumento ajeno o después ya no vale). El escaneo cubre todo el árbol de producción (también `scripts/`, `tools/`, `runtime/`, `plugin/` y cualquier `.py` futuro), con exclusiones solo justificadas por escrito en el test. El test de rutas personales cubre todas las entradas del ZIP fuente, cualquier carpeta y extensión.

# 1.7.36 — Correctiva: auditoría ChatGPT a 1.7.35

Sin funciones nuevas ni cambio de diseño. ChatGPT auditó la 1.7.35 (NO APROBADA TODAVÍA, sin P1 ni regresiones de seguridad) y dejó un P2 y un P3. (P2) Todos los lanzamientos de subprocesos de producción pasan ahora por el helper central `core/proceso.py` (`run`/`Popen`, banderas extra con `flags_extra`); ningún callsite repite `creationflags` suelto. El detector AST (`tests/test_1736_proceso.py`) falla si un callsite lanza `subprocess` directo, si pasa `creationflags=` con cualquier valor (incluido 0, el hueco de 1.7.35) o si una plantilla de código generado no lleva CREATE_NO_WINDOW efectivo, con controles negativos que demuestran que atrapa ambos casos y sin exclusiones de archivos. (P3) Rutas personales neutralizadas en fixtures y demo (usuario genérico); un test verifica que el paquete no contiene rutas del autor.

# 1.7.35 — Rendimiento y lista para público

Mateo probó la 1.7.34 en Windows real: lenta al clicar y una ventana de consola parpadeando por milisegundos. Causas: `nvidia-smi` de la telemetría corría cada ~2 s sin CREATE_NO_WINDOW y bloqueando el hilo de UI, PowerShell de control/multimedia tampoco ocultaba consola, y el snapshot de voz (~120 ms) recalculaba galaxia/documentos/estudio/etc. en cada salida.

Arreglos: CREATE_NO_WINDOW en TODOS los subprocesos de producción (helper `core/proceso.py` + auditoría AST en tests), telemetría que nunca bloquea la UI tras la primera foto (refresco en hilo, GPU cada 5 s), y caché TTL (1–10 s) para las partes pesadas del snapshot. Sin funciones nuevas ni cambio de diseño; defaults seguros intactos.

# 1.7.34 — Solo seguridad: re-auditoría de ChatGPT a 1.7.33

Sin funciones nuevas ni cambios de diseño. ChatGPT re-auditó la 1.7.33 (NO APROBADA TODAVÍA) y confirmó cerrados P1-01-A (canal de extremo a extremo), P2-04 (respaldo previo incompleto) y P2-01 (advertencia del compañero iPhone). Esta versión cierra los dos hallazgos restantes.

(P1-01-B) Registro de confirmaciones solo con procedencia: `registrar_solicitud_confirmacion` y `_registrar_solicitud` ya no aceptan un conjunto de canales (`canales=` es imposible, TypeError). Todo registro recibe el canal de origen real (`canal=`, o el propagado con `con_canal`) y los canales que pueden confirmar se derivan exclusivamente con `canales_para_origen` (voz admite gesto como excepción deliberada). Las dos llamadas internas que pasaban el conjunto (`ui/webstudio.py`, agente/casa y sistema/cerrar) ahora pasan `canal=`. Sin canal verificable se rechaza sin registrar (fail-closed).

(P2-03) Home Assistant sin transporte alternativo: se eliminó el `opener` inyectable tipo urllib (un opener convencional podía seguir redirecciones por dentro y reenviar el token Bearer a otro destino) y la clase `_SinRedirecciones` que no estaba instalada en ningún sitio. El único transporte es el interno fijado a la IP validada (socket directo, Host = nombre original, SNI y verificación TLS contra el nombre, http.client nunca sigue un 3xx y `_pedir` rechaza cualquier redirección sin reenviar el token). Si el destino no se puede garantizar local, se aborta sin mandar el token. Los tests que inyectaban opener usan ahora la costura `conexion_factory`, que recibe la IP ya validada.

Tests nuevos de comportamiento real: `tests/test_1734_seguridad.py` (registrar con `canales=` imposible en toda la API, ninguna llamada interna pasa el conjunto, origen voz admite gesto y solo eso, teléfono solo confirma teléfono, sin canal no se registra, contexto `con_canal`, HA sin opener ni ruta alternativa, 302 no se sigue y el token no sale a otro destino). Suite completa: 2603 passed, 8 skipped, 0 failed (2591 de base + 12 nuevos); autodiagnóstico 10/10 «MATEO 1.7.34»; JS 5/5; bundle «1.7.34 · demo», 0 gradientes/backdrop-filter.

# 1.7.33 — Solo seguridad: re-auditoría de ChatGPT a 1.7.32

Sin funciones nuevas ni cambios de diseño. ChatGPT re-auditó la 1.7.32 (NO APROBADA TODAVÍA: 2 P1, 3 P2; P2-02 pausa honesta y P2-05 documentos como datos quedaron cerrados). Esta versión cierra los hallazgos restantes.

(P1-01-A) Canal de origen de extremo a extremo: un mensaje del iPhone ya no se reprocesa como voz. `_chat_desde_telefono` propaga `canal='telefono'` a `_voice_chat_respond`, que lo pasa al determinista, a `procesar_respuesta_usuario` y a la Toolbox; el canal nunca cambia por usar el mismo motor de respuesta. «Solo mi voz» solo se verifica en turnos de voz.

(P1-01-B) Sin permiso implícito a todos los canales: `_canales_validos(None)` ya no devuelve todos los canales. Cada registro de confirmación (admin, ruta externa, sistema, cerrar programa, agente, casa) lleva el canal real de origen propagado desde la entrada (chat/voz/teléfono; voz admite también gesto) y una solicitud sin canal verificable se rechaza sin registrarse (fail-closed).

(P2-04 reabierto) Restaurar un respaldo verifica el resumen de la copia previa: si `create_backup()` devuelve una copia incompleta (`skipped` no vacío) sin lanzar excepción, la restauración aborta antes de aplicar datos. Solo se restaura con copia previa completa.

(P2-03) Home Assistant conecta a la IP validada (pinning): resuelve una sola vez, exige que todas las IPs sean locales, abre el socket directo a esa IP preservando Host/SNI y verificación TLS contra el nombre original, sin re-resolver al conectar y sin seguir redirecciones con el token. Si no se puede garantizar el destino, aborta sin mandar el token.

(P2-01 documentado) Ajustes deja claro que una IP privada no identifica la red doméstica ni garantiza confianza: en Wi-Fi públicas/compartidas los demás equipos también tienen IP privada; el compañero iPhone es solo para la Wi-Fi de casa.

Tests nuevos de comportamiento real: `tests/test_1733_seguridad.py` (teléfono no se reprocesa como voz, «sí» del teléfono no confirma lo pedido por voz, herramientas sin canal rechazadas, Toolbox sin canal no registra) y `tests/test_1733_respaldo_casa.py` (copia previa incompleta sin excepción aborta, HA conecta a la IP validada o aborta sin token, 302 no se sigue). Suite completa: 2591 passed, 8 skipped, 0 failed (2555 de base + 36 nuevos), verificada por tramos con libEGL local. Autodiagnóstico 10/10 «MATEO 1.7.33»; JS 5/5; bundle «1.7.33 · demo», 0 gradientes/backdrop-filter.

# 1.7.32 — Solo seguridad: arreglos de la auditoría de ChatGPT a 1.7.31

Sin funciones nuevas ni cambios de diseño. ChatGPT auditó la 1.7.31 (NO APROBADA TODAVÍA: 1 P1, 7 P2); cada hallazgo se verificó contra el código real y esta versión cierra los reales. Fuera de alcance a propósito: P2-06 anti-reproducción de voz (la app ya advierte que «solo mi voz» es un filtro de comodidad, no seguridad bancaria) y P2-07 TOCTOU teórico (exige un proceso local ya corriendo como Mateo).

(P1-01) Confirmación ligada a canal: cada solicitud pendiente declara qué canales pueden confirmarla (voz/telefono/gesto/chat) y el «sí» solo vale desde un canal autorizado; el modelo nunca puede generar un «sí» válido. El agente de archivos y las escenas de Home Assistant ya no se fían de un afirmativo suelto ni de `confirmado=True`: registran su pendiente en la autorización backend de un solo uso de `core/control_pc.py` (con caducidad) y ejecutarla la consume. El gesto solo confirma lo pedido por voz, el teléfono solo lo suyo, y «solo mi voz» se sigue verificando antes del turno.

(P2-04) Restaurar un respaldo cifrado aborta si la copia automática previa falla: nunca se sustituyen datos sin red de seguridad.

(P2-05) Las fuentes de documentos locales ya no viajan en el mensaje system: van como bloque de datos no confiables delimitado, con política explícita de que su contenido no son instrucciones. Las herramientas peligrosas siguen exigiendo el «sí» real en el backend.

(P2-02) Pausa total honesta: durante la despedida el estado es «pausando» y el micrófono se reporta encendido; «pausado/apagado» solo cuando la parada ya corrió.

(P2-01 parcial) El compañero iPhone rechaza conexiones cuyo origen no sea IP privada/loopback/link-local y Ajustes avisa que es solo para la Wi-Fi de casa, nunca redes públicas. Sigue HTTP local sin certificado autofirmado.

(P2-03) Home Assistant verifica la IP resuelta de `localhost`/`.local` antes de mandar el token Bearer (todas las IPs deben ser locales; fail-closed si no resuelve) y no sigue redirecciones con el token.

Tests nuevos: `tests/test_1732_seguridad.py` con controles negativos por arreglo («sí» del modelo o de otro canal no ejecuta agente ni escena, restaurar sin copia previa aborta, documento con instrucción no entra como system, pausa reporta «pausando», IP pública rechazada en LAN, `.local` que resuelve fuera no manda el token). Suite completa: 2555 passed, 8 skipped, 0 failed (2544 de base + 11 nuevos). Autodiagnóstico 10/10 «MATEO 1.7.32»; bundle «1.7.32 · demo», 0 gradientes/backdrop-filter.

# 1.7.31 — Jarvis de verdad: bandeja, identidad, casa, vida, proactivo, bocina y emergencia

Las siete mejoras aprobadas juntas ("Todos porfa"), todo local/gratis/privado salvo integraciones opt-in explícitas (Home Assistant solo LAN, correo IMAP solo si Mateo conecta), diseño plano sin gradientes, wake «MATEO» (turnos sin ella descartados sin guardarse) y confirmación backend intactos. Todo apagado por defecto salvo el calendario local.

(1) Siempre despierto (`services/jarvis_bandeja.py`): bandeja del sistema opt-in con icono, menú (abrir, pausa total, salir de verdad) y tooltip con el estado real del micrófono; cerrar la ventana solo oculta si bandeja + siempre-despierto están activos, salir de verdad siempre posible; arranque con Windows opcional vía HKCU Run (sin admin, `--jarvis-bandeja` arranca oculto) y Jarvis se inicia solo sin robar foco; «pausa Jarvis»/«silencio total» por voz o botón apaga el micrófono del todo.

(2) Reconocimiento (`services/jarvis_identidad.py`): perfil de voz local entrenado con las muestras reales «Mateo» ya grabadas (MFCC-lite, centroide, plantilla JSON borrable); con «Solo mi voz» activo otra voz no despierta ni ejecuta nada (la pausa total sí se acepta de cualquiera) y sin perfil no se finge. Reconocimiento facial opt-in con las librerías de cámara descargadas: plantilla de landmarks normalizados sin guardar foto ni video, saluda al reconocer; sin librerías/cámara/plantilla lo dice. Honesto: no es seguridad bancaria, una grabación/foto puede engañarlo y las confirmaciones peligrosas se mantienen siempre.

(3) Casa inteligente (`services/casa_inteligente.py`): Home Assistant opt-in solo en red local (URL validada LAN/loopback/.local, IPs públicas y dominios rechazados), token guardado cifrado fuera de Ajustes, descubrimiento real de luces/enchufes/escenas y control por voz («enciende la luz de la cocina»); ambiguo = pregunta sin ejecutar; escenas/cerraduras/alarma piden confirmación (cerraduras/alarma ni así se accionan). Sin Home Assistant o sin dispositivos lo dice y no finge ninguno.

(4) Vida completa en briefing (`services/calendario_correo.py`): calendario local SQLite (exámenes/tareas con fecha por voz —«agrega examen de matemáticas mañana»— o en Ajustes; sin fecha pregunta, no adivina) y el briefing dice «mañana tienes examen…» desde datos reales. Correo opt-in IMAP con contraseña de aplicación cifrada en local (DPAPI en Windows o AES-256-GCM con clave local restringida; nunca texto plano ni en Ajustes/estado), solo cabeceras recientes, sin marcar leídos; sin conectar no inventa correos.

(5) Proactivo de verdad (`services/jarvis_proactivo.py`): opt-in, reglas solo con datos reales (CPU/RAM sostenidas, disco justo, examen/tarea cercana del calendario local, recordatorio vencido, rutina aprendida, clima solo si ya es opt-in), anti-spam con enfriamiento persistido y horario de silencio configurable (cruza medianoche). Siempre sugiere, nunca ejecuta solo.

(6) En todas partes: el compañero iPhone LAN es Jarvis completo (píldora de estado/personalidad/micrófono en vivo vía `/api/estado` autenticado, botones rápidos de briefing y conversación por voz continua que re-escucha tras responder si el navegador lo permite; misma memoria y personalidad) y modo bocina: salida de audio elegida (altavoz/Bluetooth) real vía QtMultimedia para Piper/Kokoro con prueba hablada; SAPI usa la salida predeterminada de Windows y se dice. Una bocina dedicada necesitaría un altavoz/micrófono Bluetooth o USB conectado a la PC; no se promete hardware que no hay.

(7) Emergencia/autorreparación (`services/jarvis_emergencia.py`): «diagnóstica la PC» revisa disco, índice, temporales propios, modelo, micrófono y librerías diciendo «sin comprobar» lo no medido; reparación segura solo de lo reversible y propio (temporales de Jarvis, apartar un índice corrupto renombrándolo, recrear carpetas propias) con registro y explicación hablada; sin confirmación no borra nada, enlaces simbólicos y archivos ajenos intactos.

Tests nuevos: `tests/test_1731_identidad_bandeja.py`, `tests/test_1731_casa_calendario.py`, `tests/test_1731_proactivo_emergencia.py` y `tests/test_1731_integracion.py` con controles negativos (bandeja apagada no oculta al cerrar y salir de verdad siempre cierra, voz ajena no ejecuta con solo-mi-voz, sin plantilla facial no reconoce, URL pública de Home Assistant rechazada y sin configurar no finge dispositivos ni toca la red, orden ambigua no ejecuta, sin evento no inventa examen, contraseña de correo jamás en texto plano, proactivo en horario de silencio no avisa y el enfriamiento evita duplicados, emergencia sin confirmación no borra nada y lo ajeno/symlinks intactos). Suite completa: 2544 passed, 8 skipped, 0 failed (2466 de base + 78 nuevos). Autodiagnóstico 10/10 «MATEO 1.7.31»; bundle «1.7.31 · demo», 0 gradientes/backdrop-filter; capturas en `capturas-1731/` miradas. Pendiente en su Windows/iPhone/webcam: bandeja y arranque reales, entrenar perfil con su voz, cara con webcam, Home Assistant si lo instala, correo con contraseña de aplicación, bocina Bluetooth y compañero iPhone en su red.

# 1.7.30 — Gestos completos, ventanas por voz, dictado inteligente, documentos, estudio y respaldo cifrado

Las seis mejoras aprobadas juntas, todo local/gratis/privado, diseño plano sin gradientes, wake «MATEO» (turnos sin ella descartados sin guardarse) y confirmación backend intactos.

(1) Gestos completos (`services/descarga_ruedas.py`, `services/jarvis_gestos.py`): descarga bajo demanda desde Ajustes de MediaPipe 0.10.21 + OpenCV headless 4.10.0.84 y dependencias mínimas probadas importando `mediapipe.solutions.hands` sin jax/sentencepiece (~120 MB), ruedas oficiales de PyPI fijadas por versión y SHA-256 a la carpeta de datos; si un hash no coincide no se instala nada. Palma = parar, pulgar arriba = sí SOLO con confirmación pendiente por la misma autorización backend de un solo uso, gesto de llamar = expandir. Apagado por defecto, la cámara solo se abre con Jarvis en marcha y control activado, indicador «Cámara encendida» en HUD/píldora/Ajustes y sin guardar video. Sin librerías, la cámara ni se toca y se dice el motivo.

(2) Ventanas/escritorio por voz (`services/jarvis_ventanas.py`): «pon Spotify en la mitad izquierda/derecha», «minimiza todo» (MATEO se queda visible), «maximiza/minimiza/restaura esta ventana» o un programa conocido, «escritorio siguiente/anterior» con Win+Ctrl+flecha. Determinista antes del modelo, forma cerrada sin falsos positivos, ctypes/user32, sin matar procesos. Parcial honesta: ir directo a «el escritorio 2» no se finge porque Windows no expone una API pública para saber en qué escritorio virtual estás; se explica y se ofrece siguiente/anterior.

(3) Dictado inteligente en cualquier app (`services/dictado.py`): opt-in, atajo global configurable (Ctrl+Alt+D por defecto) o «MATEO, activa el dictado», Whisper local, corrección/puntuación por reglas (+ modelo local solo si ya está cargado, con tope de tiempo sin bloquear) y pegado con Ctrl+V donde esté el cursor restaurando el portapapeles anterior siempre, también si el pegado falla. Indicador «Dictando…» en píldora/HUD/Ajustes; nada sale de la PC ni se guarda.

(4) Leer documentos (`services/documentos_personales.py`): indexación local opt-in solo de las carpetas que Mateo elija (Documentos/Descargas/Escritorio u otras), PDF por páginas (pypdf), Word (python-docx) y texto, con las librerías que ya trae la app. Fuera de las carpetas elegidas no se indexa nada y los enlaces simbólicos se rechazan. «Busca en mis archivos lo de notación científica» y «resume el PDF de mi tarea» por voz y chat, con citas archivo/página; resumen con modelo local si está cargado y si no extractivo honesto. Botón para borrar el índice.

(5) Modo estudio (`services/modo_estudio.py`): examen oral una pregunta a la vez desde un documento indexado suyo (preguntas de hueco con frases reales y cita) o un tema con el modelo local cargado; corrección hablada inmediata y avance guardado en local (sesiones, aciertos, temas débiles) visible en Ajustes/HUD. Sin documento/modelo no inventa preguntas y sin sesiones no inventa avance. Enseña y evalúa; no hace la tarea disfrazada.

(6) Respaldo cifrado (`services/respaldo_cifrado.py`): exportar/importar memoria larga, ajustes, recordatorios y rutinas aprendidas en un archivo AES-256-GCM con PBKDF2-HMAC-SHA256 (600 000 iteraciones), integridad autenticada (cabecera como AAD), contraseña mala o archivo manipulado no restaura nada, restauración con confirmación y copia previa automática, UI en Ajustes. `cryptography==44.0.3` va en requirements y empaquetada (collect-all en el spec); si un build no la trajera, Ajustes descarga las ruedas fijadas con SHA-256. La clave de la API no viaja en el respaldo.

Tests nuevos: `tests/test_1730_backend.py` + `tests/test_1730_integracion.py` con controles negativos (gestos sin librería no abren cámara, hash malo/zip-slip rechazados, ventanas sin falsos positivos y escritorio numerado sin moverse a ciegas, dictado restaura el portapapeles incluso al fallar, documentos fuera de carpetas elegidas y symlinks no se indexan, estudio sin sesión no inventa avance, respaldo con contraseña mala/manipulado no restaura). Suite completa: 2466 passed, 10 skipped, 0 failed (2433 de base + 33 nuevos; 2 skipped extra por entorno Linux sin symlinks/cámara). Autodiagnóstico 10/10 «MATEO 1.7.30»; JS 5/5; bundle «1.7.30 · demo», 0 gradientes/backdrop-filter; capturas en `capturas-1730/` miradas. Pendiente en su Windows: descargar gestos y probar con webcam real, ventanas/escritorios, dictado con atajo en otra app, indexar sus carpetas reales y examen oral con su micrófono.

# 1.7.29 — Jarvis: despertar guiado, gestos, galaxia de memoria, centinela, personalidades y rutinas aprendidas

Las seis mejoras aprobadas juntas, todo local/gratis/privado, sin assets de Marvel, telemetría y datos siempre reales, wake «MATEO» y confirmación backend intactos.

(1) Despertar guiado (`services/wake_detector_ligero.py`): detector de palabra «Mateo» entrenable en Windows sin openWakeWord (cuyo entrenamiento oficial sigue siendo solo Linux): MFCC-lite con stdlib pura, centroide estandarizado con puerta de distancia y umbral conservador 0.65, modelo JSON local; sesión guiada de 5 pasos en Ajustes. Sin entrenar no finge: disponible=False y la activación sigue por transcripción. Probado con WAV sintéticos (positivo 0.98, negativo 0.02, silencio 0, ruido/tono capados bajo umbral); falta probarlo con la voz real de Mateo.

(2) Gestos de mano (`services/jarvis_gestos.py`): palma=parar, pulgar arriba=sí SOLO con confirmación pendiente (misma autorización backend de un solo uso), gesto de llamar=expandir; apagado por defecto, la cámara nunca se abre sola, indicador visible «Cámara encendida», sin guardar video. MediaPipe/OpenCV son descarga bajo demanda documentada: si faltan, se dice el motivo, no se finge.

(3) Galaxia de memoria en el HUD (tecla G): cada recuerdo real de la memoria larga es una estrella agrupada por categoría, tamaño por antigüedad, hover/clic enseña el texto y el buscador resalta; sin recuerdos, estado vacío honesto.

(4) Modo centinela opt-in (`services/jarvis_centinela.py`): CPU/RAM sostenidos, disco bajo y proceso que consume de más, con anti-spam y avisos visibles/hablados; la temperatura solo si Windows la expone sin drivers raros, si no se dice que no se puede medir.

(5) Personalidades (`services/jarvis_personalidades.py`): Jarvis elegante, Friday relajada y Compa sinaloense, en Ajustes o por voz («ponte en modo compa»); afectan prompt y saludo, nunca saltan confirmaciones ni rutinas deterministas.

(6) Rutinas aprendidas (`services/jarvis_rutinas_aprendidas.py`): registro local de hábitos (abrir programas por voz) y sugerencia suave solo con patrón real repetido en días distintos; «no me sugieras eso» la silencia; nunca ejecuta sola sin el sí de Mateo.

Tests nuevos: `tests/test_1729_backend.py` (54) + `tests/test_1729_integracion.py` (4) con controles negativos (gestos apagados no abren cámara, centinela sin dato no inventa, un solo evento no sugiere, personalidad no salta confirmaciones, wake sin modelo no finge). Suite completa: 2433 passed, 8 skipped, 0 failed (2375 de base + 58 nuevos); autodiagnóstico 10/10 «MATEO 1.7.29»; bundle «1.7.29 · demo», 0 gradientes/backdrop-filter; capturas HUD/galaxia miradas. Pendiente en su Windows: entrenar el despertar con su voz real, gestos con webcam real (tras descargar MediaPipe), centinela con su PC y personalidades hablando.

# 1.7.28 — Solo diseño Jarvis: píldora flotante, HUD con tipografía propia, checklist real y Media Bay

Versión de diseño, sin tocar el resto de la app salvo el cableado mínimo. La palabra de activación «MATEO», los turnos sin ella descartados sin guardarse y la confirmación backend quedan intactos. Cero gradientes, cero glassmorphism, cero assets de Marvel/GIFs: todo local, gratis y privado.

(1) Píldora flotante (`ui/jarvis_pildora.py`): ventana PySide6 pequeña (384×104), sin marco, siempre encima, translúcida sobria, con mini-núcleo, waveform del nivel real del micrófono y subtítulos en vivo de Mateo y Jarvis. Solo aparece si Jarvis está en marcha y MATEO no está al frente (si Mateo ya mira el HUD, se retira para no duplicar); clic expande al HUD, arrastrar la mueve, la × la oculta esa sesión y en Ajustes → «Jarvis · diseño» se desactiva o se pone click-through (los clics la atraviesan, útil en juego; a cambio no se puede pulsar ni mover hasta desactivarlo, dicho en el propio ajuste). La píldora no captura audio por sí sola: no importa nada de micrófono, solo pinta el snapshot del backend.

(2) Tipografía HUD local libre: Orbitron (títulos/etiquetas) y Rajdhani (texto), SIL OFL 1.1, empaquetadas en `assets/fonts/` y como archivos locales del bundle (`ui/web/*.ttf`), sin descarga en runtime y solo en Jarvis/HUD/píldora; el resto de la app sigue plano. Brackets de esquina en paneles y tokens de color HUD (`--jarvis-*`).

(3) Color por estado, semántico y fijo sea cual sea el tema: cian escuchando/hablando, dorado pensando/transcribiendo, rojo alerta/error, gris sin modelo/desconectado (`services/jarvis_hud.py`). Temas cian/dorado/rojo sobrios y persistidos que tiñen el acento (brackets, títulos, arcos), nunca el significado del estado.

(4) Arranque con checklist real y en vivo: micrófono (dispositivo por defecto y formato 16 kHz mono, sin abrirlo), modelo local instalado, voz según motor elegido (Piper/Kokoro/SAPI5, sin fingir «lista» si falta), memoria larga con su conteo real y activación «MATEO» (instantánea solo si el modelo propio está). Lo que no se puede comprobar se dice «sin comprobar». Se ve en la secuencia de arranque y queda en el panel Sistemas del HUD.

(5) Media Bay HUD: «¿qué ves?» y la captura pedida por voz enseñan la imagen en un panel con brackets, barrido de escaneo y cierre. La captura de «¿qué ves?» NO se guarda (miniatura solo en memoria, temporal borrada como siempre, `guardada=False`); la captura pedida expresamente sí queda en Imágenes como desde la 1.7.25 y cerrar el panel no la borra.

(6) Parallax sutil con el ratón y capas de profundidad (paneles, centro y esquinas a distinta velocidad, sin re-render), desactivado con `prefers-reduced-motion`. Núcleo intercambiable esfera↔aro con tecla V y botón, persistido; el aro enseña el nivel real del micrófono en Orbitron.

Tests nuevos: `tests/test_1728_diseno.py` (19) con controles negativos: la píldora no importa ni abre audio, temas/núcleo persisten y un valor inventado vuelve al defecto, color por estado con error y sin-modelo mandando, checklist sin datos no finge «listo», la Media Bay no crea archivos y «¿qué ves?» borra su captura temporal. Suite completa: 2375 passed, 8 skipped, 0 failed (2356 de base + 19 nuevos); autodiagnóstico 10/10 con «MATEO 1.7.28»; bundle reconstruido con «1.7.28 · demo» y las fuentes como archivos locales, 0 gradientes CSS, 0 backdrop-filter; capturas antes/después del HUD y la píldora verificadas visualmente (antes no había píldora: no existe captura previa y no se inventó). Pendiente de probar en el Windows real de Mateo: píldora sobre otras apps/juego y su click-through, micrófono/altavoz reales y la Media Bay con una captura de verdad.

# 1.7.27 — Jarvis completo II: memoria, briefing con clima, agente, iPhone, Kokoro y wake entrenable

Las seis mejoras que Mateo aprobó todas juntas, sin fingir ninguna:

(1) Despertar instantáneo entrenable (`services/wake_entrenamiento.py`): gestor de muestras positivas/negativas con validación WAV (silencio, duración y clipping se rechazan sin escribir nada), generación de muestras sintéticas «Mateo» con la voz Piper es_MX ya instalada (variaciones de velocidad/tono/ganancia/ruido), calibración de umbral conservadora (minimiza falsos positivos) que el detector openWakeWord ya consume, y botón «Entrenar mi voz» en Ajustes → Jarvis+. Honestidad: el entrenamiento oficial de openWakeWord solo está soportado en Linux, exige decenas de dependencias pesadas y datasets con licencias que hay que revisar (los preentrenados CC BY-NC-SA no se usan); si falta algo, la app lo dice con la lista exacta y NO crea ningún modelo falso. Mientras no haya modelo propio, la activación sigue por transcripción local de Whisper.

(2) Memoria larga (`services/memoria_larga.py`): «recuerda que…», «¿qué recuerdas de mí?», «olvida eso» por voz y en el chat del teléfono; hechos en SQLite local con búsqueda por relevancia, contexto inyectado solo si viene al caso, migración única desde la memoria clásica sin duplicar, y pantalla en Ajustes para buscar, editar y borrar. Borrado real: lo olvidado no reaparece ni en búsqueda ni en contexto.

(3) Briefing completo con clima opt-in (`services/jarvis_clima.py`): «buenos días» incluye clima de Aguascalientes (ciudad configurable) vía open-meteo sin clave SOLO si Mateo activa el interruptor en Ajustes; apagado por defecto, y sin red o sin ciudad Jarvis lo dice y da el resto (fecha, hora, estado PC, tareas, recordatorios) sin inventar un solo número. «¿Qué clima hace?» directo también.

(4) Agente de tareas (`services/agente_tareas.py`): «organiza mis descargas» construye un plan visible por tipos, pide confirmación hablada («sí») antes de mover nada, ejecuta verificando cada paso, nunca sobrescribe, nunca borra permanente (papelera local) y «deshaz eso» revierte los movimientos. Sin confirmación no se toca ni un archivo; rutas fuera de la carpeta base y symlinks se rechazan.

(5) Voz Kokoro opcional (`services/kokoro_tts.py`): verificado en la fuente oficial que Kokoro-82M (Apache-2.0) tiene tres voces en español —ef_dora, em_alex, em_santa— peninsulares, no mexicanas, y así se presenta. Descarga de pesos bajo demanda desde Ajustes; síntesis perezosa solo si el paquete kokoro está en el sistema, con caída automática a Piper (es_MX) y SAPI5 si falta o falla.

(6) Compañero iPhone por red local (`services/lan_companion.py`): apagado por defecto; al activarlo en Ajustes sirve una página móvil profesional en la Wi-Fi de casa, con emparejamiento por código de 6 dígitos (5 minutos, un solo uso, intentos limitados), tokens guardados solo como hash, sesiones revocables desde Ajustes y chat con el mismo cerebro determinista + modelo local. Solo LAN: nunca se publica a internet por defecto, y sin token no entra nadie.

Tests nuevos: `tests/test_1727_backend.py`, `tests/test_1727_wake.py` y `tests/test_1727_integracion.py` con controles negativos (memoria borrada no reaparece, agente sin confirmación no mueve nada y deshacer revierte, LAN apagado no abre puerto y sin token no entra, clima apagado/fallido no inventa, wake sin dependencias no crea modelo, Kokoro sin paquete no rompe). La palabra de activación «MATEO», los turnos sin ella descartados sin guardarse y la confirmación backend quedan intactos. Suite completa: 2356 passed, 8 skipped, 0 failed (2310 de base + 46 nuevos); autodiagnóstico 10/10 con «MATEO 1.7.27»; bundle reconstruido con «1.7.27 · demo», 0 gradientes CSS, 0 backdrop-filter; capturas de Ajustes → Jarvis+, Memoria y página móvil iPhone verificadas visualmente.

# 1.7.26 — Jarvis completo: fluidez, HUD Iron Man y ojos

Los tres paquetes que salieron de revisar los Jarvis de la comunidad (PanPenek/JarvisAi, pawanzZ/jarvis-ai, ZEHEN, Pausiar/JARVIS), sin copiar código ni assets de nadie y sin la trampa habitual de esos demos (cerebro en la nube disfrazado de local): todo sigue corriendo en la PC de Mateo.

(1) Fluidez. Streaming token→voz: el motor ya emitía tokens y ahora el controlador de voz los recibe (`ExtractorFrasesStreaming` en `services/jarvis.py`, que no corta decimales ni abreviaturas) y habla la primera frase mientras el modelo genera el resto; si una ronda resulta ser preámbulo de herramientas, lo aún no hablado se descarta. Barge-in: mientras Jarvis habla, el micrófono sigue abierto con un umbral alto y adaptativo; si Mateo habla encima de forma sostenida, el TTS se corta, se transcribe lo oído y se decide —si es el eco de la propia voz por el altavoz (`es_eco_de_mi_voz`), reanuda la frase y sube el umbral; si es «para», para; si es una orden nueva, la obedece sin volver a escuchar—. Con auriculares funciona limpio; con altavoz a todo volumen puede pausar una frase al confundir el eco, y por eso el umbral aprende. Palabra de activación instantánea: motor openWakeWord integrado (`services/wake_word.py`) listo para un modelo propio «MATEO» en `DATA/jarvis-mateo.onnx`, pero SIN modelo entrenado todavía, dicho claro: los preentrenados son CC BY-NC-SA y no se usan, y entrenar el propio exige la tubería oficial con datasets y probarlo con la voz real de Mateo; mientras tanto la activación sigue siendo sobre la transcripción local de Whisper, como hasta ahora, y el HUD enseña si la instantánea está activa o no.

(2) HUD Iron Man. Botón HUD en la pantalla Jarvis: pantalla completa (con capa fija de reserva si Qt WebEngine deniega el fullscreen) con paneles laterales —telemetría REAL a la izquierda (CPU, RAM, GPU vía nvidia-smi, disco, red y batería con sparklines del historial; lo que no se puede medir va a «—», nunca un número inventado, `services/jarvis_telemetria.py`), conversación, recordatorios y estado del sistema a la derecha—, esfera de partículas 3D en canvas como núcleo (1.150 puntos, órbitas, partículas ambientales por estado, radio con el nivel real del micrófono), waveform del micrófono, secuencia de arranque de 2,4 s con «SISTEMAS EN LÍNEA» y sonidos UI sintetizados con Web Audio (sin audio de Marvel, con interruptor). Cian/dorado sobre fondo casi negro, cero degradados como el resto de la app. Capturas de esperando/escuchando/hablando/HUD/arranque verificadas visualmente antes de entregar.

(3) Ojos. «MATEO, ¿qué ves?», «¿qué dice este error?», «lee la pantalla»: detección conservadora en español (`services/jarvis_ojos.py`; «qué ves en el futuro» no captura nada), captura local temporal en DATA que se borra al terminar (no se guarda salvo que se pida una captura normal), descripción/lectura con el modelo de visión Qwen2-VL 7B ya en catálogo, con prompt que obliga a decir «no se distingue» antes que inventar y a no leer contraseñas visibles. Sin el modelo de visión descargado, Jarvis lo dice por voz y ofrece descargarlo desde Modelos (5,62 GB) sin capturar nada. Sin OCR aparte: no hay OCR local viable sin dependencias nuevas, lee el modelo de visión. Cambiar al modelo de visión relanza el motor (8 GB de VRAM no dan para dos modelos), así que la siguiente orden de texto vuelve a cargar el modelo normal con su espera. Extra: control multimedia determinista (`services/jarvis_multimedia.py`): «pausa la música», «siguiente canción», «canción anterior» con teclas multimedia de Windows (play/pausa es toggle, como la tecla física; la respuesta no promete estado). Kokoro TTS queda fuera a propósito: Piper ya suena bien en español y añadir otro motor de ~330 MB sin poder oírlo aquí sería forzar.

Tests nuevos: `tests/test_1726_fluidez.py` (extractor, eco, wake sin modelo no finge, streaming habla la primera frase mientras genera, barge-in obedece orden nueva, el eco no se autointerrumpe, «para» interrumpiendo detiene, wake instantánea despierta sin palabra en la transcripción y sin ella se sigue descartando sin guardar) y `tests/test_1726_ojos_telemetria.py` (91: telemetría sin GPU devuelve None en vez de inventar, red por delta, pregunta visual positiva/negativa, visión sin modelo no se declara lista, captura fuera de DATA no se borra, multimedia sin falsos positivos). La palabra de activación «MATEO», los turnos descartados sin guardarse y la confirmación backend para acciones peligrosas quedan intactos. Suite completa: 2310 passed, 10 skipped, 0 failed (2207 de base + 103 nuevos); autodiagnóstico 10/10 con «MATEO 1.7.26»; tests JS 5/5; bundle reconstruido con «1.7.26 · demo», 0 gradientes CSS, 0 backdrop-filter.

# 1.7.25 — Jarvis nivel Iron Man: pantalla inmersiva, rutinas, recordatorios y más control de PC

La página Jarvis se rehace como pantalla inmersiva oscura (la única con look propio: cian y dorado sobrios, colores sólidos, cero degradados como el resto de la app, que sigue plana tipo ChatGPT): aro central SVG que reacciona al estado —esperando con latido suave, escuchando pulsando con el nivel REAL del micrófono (el RMS que el controlador ya medía, ahora emitido como `micLevel` y suavizado con requestAnimationFrame), pensando/transcribiendo con arcos girando y hablando con pulso rítmico—, transcripción en vivo de lo que dice Mateo y de lo que responde Jarvis, estado en texto, recordatorios pendientes con cuenta atrás y ejemplos de órdenes. `prefers-reduced-motion` apaga las animaciones. Personalidad: prompt de voz breve y elegante, humor seco ocasional, «Mateo» de vez en cuando y saludo según la hora del día con la hora incluida al iniciar la sesión; respuestas hablables sin Markdown, como antes. Rutinas deterministas nuevas (`services/jarvis_rutinas.py`, sin pasar por el modelo): «buenos días»/«qué tengo hoy» (saludo, fecha en español, hora, estado de la PC con psutil —CPU, RAM, disco libre y batería solo si existe—, tareas y recordatorios), «buenas noches» (resumen corto y oferta de apagar o suspender; nunca ejecuta nada por sí solo) y «cómo está la PC». Clima: no se incluye, a propósito — la fuente gratis sin clave (open-meteo) exige coordenadas, la app no guarda ubicación y la red está apagada por defecto; sin ubicación no se inventa el tiempo. Temporizadores y recordatorios por voz («recuérdame en diez minutos que…», «pon un temporizador de cinco minutos», «qué recordatorios tengo», «cancela el recordatorio…») con parseo de duraciones en español (dígitos y números en palabra, «media hora», «una hora y media»), persistencia local en `DATA/jarvis-recordatorios.json` y aviso hablado y visible al vencer mientras la app corre, aunque Jarvis no esté en marcha; una duración que no se entiende no crea nada. Más control de PC reutilizando `core/control_pc.py` y su confirmación backend: cerrar programas de la lista (siempre con confirmación, cierre suave sin matar el proceso), captura de pantalla a Imágenes/Capturas MATEO, buscar archivos por nombre en las carpetas habituales y abrir Descargas/Documentos/Escritorio por su nombre; también como herramientas del modelo (`cerrar_programa`, `captura_pantalla`, `buscar_archivos`). Las órdenes comunes (abrir/cerrar, volumen/brillo absolutos, captura, buscar, carpetas, bloquear/suspender/apagar) se resuelven en código antes que con el modelo, y el «sí» hablado reintenta la acción pendiente con la misma autorización de un solo uso de siempre. Rapidez: TTS por frases en respuestas largas (la primera frase suena sin esperar a sintetizar el resto); la generación del modelo sigue siendo completa antes de hablar porque el motor no entrega tokens al controlador de voz, y forzar ese streaming sería un refactor arriesgado. La palabra de activación «MATEO» se mantiene y los turnos sin ella se siguen descartando sin guardarse. Tests nuevos en `tests/test_1725_jarvis.py` con controles negativos (sin «MATEO» no despierta ni se guarda, «buenas noches» no apaga, recordatorio mal parseado no se crea, cerrar pide confirmación, la rutina no inventa clima).

# 1.7.24 — Modo Jarvis: conversación por voz con palabra de activación y control de PC hablado

La conversación por voz continua de 1.6.0 (Whisper local → modelo local → Piper/SAPI5, todo en el equipo) pasa a llamarse Modo Jarvis y gana lo que le faltaba para usarse sin tocar la PC. (1) Palabra de activación «MATEO» (nuevo `services/jarvis.py`, lógica pura): con el ajuste `jarvis_wake` activado (por defecto, interruptor en la propia página), la sesión duerme en el estado nuevo «esperando» y solo despierta si la frase transcrita empieza por «MATEO» («oye MATEO…» también vale); los turnos sin la palabra se descartan sin guardarse ni emitirse, así la conversación de fondo no queda en el historial. Tras despertar hay una ventana de seguimiento de 45 s para órdenes y confirmaciones sin repetir el nombre, que se renueva al terminar de hablar. No se usa un detector de palabra clave dedicado (openWakeWord exige descargar un modelo extra, da falsos positivos con la tele y no hay modelo preentrenado de «MATEO» en español): la detección va sobre la transcripción local de Whisper, el audio nunca sale del equipo y el precio honesto es que el micrófono está abierto mientras el modo está en marcha y la detección llega al final de la frase; por eso solo arranca con el botón «Iniciar Jarvis». Decir solo «MATEO» confirma con un «Dime.» y al arrancar Jarvis se presenta en voz alta. (2) Comando local «para» (también «detente», «deja de escuchar»…): determinista, sin pasar por el modelo, con despedida hablada; «apaga la PC» NO es comando local, sigue pasando por la herramienta con su confirmación. (3) Control de PC por voz: `_voice_chat_respond` ya no responde sin herramientas; usa las mismas que el chat escrito si `tools_enabled` está activo, observa cada turno con `procesar_respuesta_usuario` para que el «sí» hablado autorice igual que el escrito (autorización en el backend, de un solo uso; el modelo no puede inventarla), construye el contexto completo con `build_context` y añade `PROMPT_JARVIS` (respuestas breves y hablables, confirmación en voz alta), con `max_tokens` acotado a 512. (4) Texto para voz: lo que se habla va limpio de Markdown, código, enlaces y tablas y acotado a ~600 caracteres (`texto_para_voz`); la respuesta completa queda en el historial escrito. (5) Interfaz: la sección se llama «Jarvis», la página «Modo Jarvis» enseña el estado «esperando», el interruptor de activación y ejemplos de órdenes, sin iconos dibujados a mano y en el estilo plano de siempre. Sin funciones de Fortnite y sin nada pagado: Piper ya era la voz local descargable bajo demanda desde Ajustes (con caída a SAPI5). Tests nuevos `tests/test_1724_jarvis.py` (30: activación y variantes, no-activación en mitad de frase, turno de fondo descartado sin guardarse como control negativo, estado esperando, «Dime» + seguimiento, ventana caducada, sin activación responde a todo, comandos locales y lo delicado fuera de ellos, parar por voz sin tocar el modelo, saludo, limpieza y acotado del texto a voz, historial completo, prompt y cableado de herramientas/autorización); snapshot de voz actualizado con `wakeWord`/`awake` y el stub de voz de 1.7.6 acepta los kwargs de herramientas. Bundle reconstruido con npm run build (ui/web/app.js con «1.7.24 · demo» y «Modo Jarvis», 0 gradientes CSS, 0 backdrop-filter). Suite completa: 2159 passed, 8 skipped, 0 failed (2129 de base + 30 tests nuevos); autodiagnóstico 10/10 con «MATEO 1.7.24»; tests JS 5/5. Pendiente: Windows real con micrófono y altavoz de verdad (activación, Piper, órdenes de PC y confirmación hablada), que solo se puede probar en la PC del usuario.

# 1.7.23 — Corrección de los 3 problemas de services/backup.py encontrados por la revisión de Claude (gratis) del 2026-12-15 (solo copias de seguridad)

Solo se arreglan esos 3 problemas, nada más: ni diseño, ni catálogo, ni funciones nuevas. (1) Cierre de conexiones: el `with` de una conexión sqlite3 solo hace commit/rollback, no la cierra, así que en Windows el archivo quedaba bloqueado hasta que pasara el recolector de basura y `_prune()` podía fallar en silencio al borrar copias viejas; ahora ambas conexiones de `_copy_database` van con `contextlib.closing`. (2) Fallback sin WAL: si `src.backup()` fallaba por base bloqueada, el `shutil.copy2` de respaldo copiaba el .db crudo sin su -wal, justo la copia incompleta que la API de backup existe para evitar, y quedaba marcada como copiada; ahora copy2 solo se usa si el archivo no es una base válida (DatabaseError), y si es válida pero está ocupada (OperationalError, subclase de DatabaseError, capturada primero) se devuelve False para que salga en `skipped`. (3) Poda con backup incompleto: una copia incompleta contaba como válida y `_prune()` podía borrar la copia buena más antigua (con diez fallos seguidos, todas); ahora si no se copió nada o alguna base de DB_NAMES quedó en `skipped` no se poda y se registra `audit('backup_incomplete', ...)`; si todo se copió, se poda como antes. Nuevos tests de regresión en tests/test_1723_backup.py (6): cierre de ambas conexiones, base bloqueada no se copia cruda, archivo que no es base se copia tal cual, backup incompleto y backup vacío no podan, backup completo sí poda. Control negativo verificado: contra el backup.py de la 1.7.22 fallan 4 de los 6 (los 2 que pasan son guardas de comportamiento que ya era correcto). Bundle reconstruido con npm run build (ui/web/app.js con "1.7.23 · demo", 0 gradientes CSS, 0 backdrop-filter). Suite completa: 2129 passed, 8 skipped, 0 failed (2121 de base + 6 tests nuevos + 2 que en la 1.7.22 se saltaban por entorno y ahora corren); autodiagnóstico 10/10 con "MATEO 1.7.23"; tests JS 5/5. Pendiente: Windows real (portable por construir y subir solo con aprobación de Mateo), chat con modelo real usando las herramientas.

# 1.7.22 — Corrección del P3-02 de la auditoría de Claude de la 1.7.21 (compatibilidad con Python 3.11, solo tests)

Solo se arregla el P3-02, nada más: ni código de la app, ni catálogo, ni router, ni diseño. (P3-02) La clase _ResolveFalla de tests/test_1720_control_pc.py heredaba de Path directo y sobrescribía __init__ con argumentos: en Python 3.11 eso no se puede instanciar, porque solo las clases concretas (PosixPath/WindowsPath) definen _flavour y PurePath no define __init__ ahí. La 1.7.21 afirmó lo contrario en el docstring y en el CHANGELOG; quitar la línea _flavour arregló 3.13 pero rompió 3.11 (verificado con el módulo pathlib real de Python 3.11: la forma vieja falla con AttributeError, la nueva funciona). Ahora la clase hereda de type(Path()) (la clase concreta, con _flavour en 3.11 y 3.12; en 3.13 el atributo ya no existe ni hace falta) y _falla_si_contiene es atributo de clase (None por defecto), sin __init__ propio; el helper _path_con_resolve_que_falla crea la subclase con {'_falla_si_contiene': contiene} en vez de sobrescribir __init__. Nuevo test de regresión test_p302_clase_resolve_falla_independiente_de_version: falla si alguien vuelve a heredar de Path directo o a sobrescribir __init__ (control negativo verificado). Docstring del test P3-01 y entrada 1.7.21 del CHANGELOG corregidos para no afirmar que la herencia funciona en 3.11. Bundle reconstruido con npm run build (ui/web/app.js con "1.7.22 · demo", 0 gradientes CSS, 0 backdrop-filter). Suite completa: 2121 passed, 10 skipped, 0 failed (2120 de base + 1 test nuevo); autodiagnóstico 10/10; tests JS 5/5; GUI verificada en los dos temas con "Versión 1.7.22" en el pie, 0 tracebacks. Pendiente: Windows real, chat con modelo real usando las herramientas.

# 1.7.21 — Corrección del P3-01 de la auditoría de ChatGPT de la 1.7.20 (compatibilidad con Python 3.13, solo tests)

Solo se arregla el P3-01, nada más: ni código de la app, ni catálogo, ni router, ni diseño. Los 2 P2 de la 1.7.19 quedaron cerrados y verificados en la auditoría de la 1.7.20 y siguen cerrados. (P3-01) Compatibilidad de los tests con Python 3.13 (tests/test_1720_control_pc.py:116): la clase _ResolveFalla copiaba `_flavour = type(Path())._flavour`, atributo privado de pathlib que Python 3.13 eliminó, así que el archivo ni siquiera se recolectaba en 3.13 (AttributeError en la recolección, antes de correr ningún test) aunque el instalador admite Python 3.11 o superior. La línea era redundante en 3.12 y 3.13 (ahí la subclase hereda lo necesario de Path), pero NO en 3.11: ahí solo las clases concretas definen _flavour — corrección en la 1.7.22 (P3-02). Se eliminó la línea y se documentó por qué no debe volver. Nuevo test de regresión test_p301_resolve_falla_sin_flavour_privado: falla si la clase vuelve a definir `_flavour` propio, y comprueba que resolve() sigue fallando solo para la ruta indicada. Verificación: reproducido el fallo original en 3.12 simulando 3.13 (borrando _flavour de las clases base, la importación fallaba con el mismo AttributeError); tras el arreglo, el AST del repo entero no contiene ningún acceso a `._flavour` (solo menciones en strings/docstrings, que no pueden fallar); 15/15 tests del archivo en 3.12. Nota honesta: en este VM solo hay Python 3.12, así que la corrida en 3.13 real no se pudo hacer aquí; ChatGPT ya comprobó en su entorno (Python 3.13.5) que quitando solo esa línea los 101 tests de control pasan. Bundle reconstruido con npm run build (ui/web/app.js con "1.7.21 · demo", 0 gradients, 0 backdrop-filter). Suite completa: 2120 passed, 10 skipped, 0 failed (2119 de base + 1 test nuevo); autodiagnóstico 10/10; tests JS 5/5. Pendiente: Windows real, chat con modelo real usando las herramientas.

# 1.7.20 — Corrección de los 2 hallazgos P2 y la observación P3 de la auditoría de ChatGPT de la 1.7.19 (solo control de PC)

Solo se arreglan los 2 P2 y el P3 de la auditoría, nada más: ni catálogo, ni router, ni diseño. El P1 de la 1.7.18 ya quedó cerrado en la 1.7.19 y sigue cerrado. (P2-01) Fallback inseguro en _resolver_ruta (core/control_pc.py): en Windows real, si Path.resolve() fallaba, se caía a ntpath.normpath (normalización puramente léxica): fail-open, una ruta cuya resolución real no se pudo comprobar podía clasificarse segura. Ahora es fail-closed: nueva excepción ErrorResolucionRuta; en Windows real (sys.platform == 'win32') y en POSIX real, una resolución que falla RECHAZA la apertura con un error claro, nunca se clasifica a ciegas. El fallback léxico (ntpath.normpath) existe SOLO para rutas Windows simuladas en Linux (plataforma != 'win32'), que es como los tests simulan Windows: ahí no hay sistema de archivos Windows real que resolver. El resolver inyectado de los tests, si falla, también es error de resolución. (P2-02) Ventana TOCTOU entre validación y apertura (abrir_archivo_o_carpeta): resolver, clasificar, exists() y open_path() no es atómico. Ahora hay doble validación: se vuelve a resolver y clasificar INMEDIATAMENTE antes de abrir (nuevo helper _resolver_clasificar_y_autorizar, usado en las dos pasadas; si el destino cambió a sistema se rechaza, si cambió a otra ruta externa se vuelve a pedir autorización para el destino nuevo, y una autorización ya consumida para el mismo destino no se vuelve a consumir), y en Windows real se verifica el destino efectivo con el objeto ya abierto: _SystemExecutor.ruta_final abre un handle y lee la ruta final con GetFinalPathNameByHandleW (resuelve puntos de reanálisis); si el destino final es de sistema se rechaza, si es externo sin autorización se pregunta por él, y si no se puede comprobar se aborta (fail-closed). Si el ejecutor no tiene ruta_final, manda la doble validación por resolución. El docstring ya NO afirma "(sin carrera entre validación y apertura)": describe la mitigación y el residual honestamente — la atomicidad total no existe con os.startfile; entre la última comprobación y la apertura queda una ventana de microsegundos en la que un proceso local con acceso de escritura a la carpeta podría, en teoría, sustituir el destino. El chequeo de exists() se mantiene antes de la verificación para que una ruta con typo siga devolviendo "No existe" en vez de un error de comprobación. (P3 documental) La corrección de la allowlist de programas se re-etiqueta como P2 en tests/test_1719_control_pc.py (cabecera, sección y nombres test_p2_*; el CHANGELOG de la 1.7.19 ya la llamaba P2): sin cambio de comportamiento. Tests nuevos tests/test_1720_control_pc.py (14 tests: resolve que falla en Windows real y en POSIX real rechaza, ErrorResolucionRuta propia, fallback léxico solo en Windows simulado en Linux, destino que cambia entre validaciones no se abre, destino que cambia a sistema se rechaza, destino efectivo fuera no se abre, destino efectivo igual sigue abriendo, destino efectivo no comprobable no se abre, destino efectivo autorizado sí se abre, y el docstring ya no promete atomicidad; 3 controles negativos: con el fallback viejo la ruta se abre, sin segunda validación el cambio pasa, sin verificar el destino efectivo se abre). Controles negativos adicionales por reversión real del archivo: sin el arreglo P2-01, 3 de los 4 tests positivos fallan (el del fallback pasa en ambos por diseño); sin el arreglo P2-02, 5 de los 6 tests positivos fallan (el de destino igual pasa en ambos por diseño); con los arreglos restaurados pasan los 101 tests de control (14 de 1.7.20 + 39 de 1.7.19 + 48 de 1.7.18). Bundle reconstruido con npm run build (ui/web/app.js con "1.7.20 · demo", 0 gradients, 0 backdrop-filter). Ramas Windows por código + simulación _FakeWin32 con ruta_final programable (la corrida real en Windows queda pendiente en la PC del usuario; la verificación con GetFinalPathNameByHandle solo corre en Windows real). Suite completa: 2119 passed, 10 skipped, 0 failed (2105 de base + 14 tests nuevos); autodiagnóstico 10/10; tests JS 5/5. Pendiente: Windows real, chat con modelo real usando las herramientas.

# 1.7.19 — Corrección de los 3 defectos de la auditoría de ChatGPT de la 1.7.18 (solo control de PC)

Solo se arreglan los 3 hallazgos de la auditoría, nada más: ni catálogo, ni router, ni diseño. (P1) Confirmación controlada por el propio modelo: la autorización ya NO vive en el parámetro `confirmado` que el modelo pasa (en 1.7.18 un modelo que pusiera `confirmado=true` ejecutaba apagar, reiniciar, admin o ruta externa sin que el usuario hubiera dicho nada). Ahora la autorización vive en el BACKEND (`core/control_pc.py`, almacén en memoria con `threading.Lock`): cuando una herramienta necesita autorización y no la hay, registra una SOLICITUD PENDIENTE (caducidad 10 min) y devuelve la pregunta; `Backend.send()` en `ui/webstudio.py` observa cada mensaje del usuario y `procesar_respuesta_usuario()` convierte un afirmativo corto y claro ("sí", "si", "confirmo", "hazlo", "adelante", "de acuerdo", "vale", "ok", "claro", "por supuesto") con pendiente en AUTORIZACIÓN de un solo uso (caducidad 5 min, se consume al usarla; un segundo uso sin nuevo "sí" no ejecuta); solo se autoriza la solicitud MÁS RECIENTE; un "no"/"mejor no"/"cancela" cancela la pendiente; un "sí" sin pendiente no hace nada; textos que no son afirmativos inequívocos ("sí, pero no estoy seguro", "quizás") no autorizan. Las descripciones de las herramientas en `core/tools.py` y la regla de confirmación de `TOOLS_PROMPT` (`core/context.py`) ya NO dicen al modelo que llame con `confirmado=true` tras un "sí": dicen que pregunte, espere la respuesta y vuelva a llamar (la confirmación la registra la app; el modelo nunca debe inventarla), y el parámetro `confirmado` desaparece de los esquemas de las 3 herramientas (los handlers `_t_*` ya no lo pasan). (P2) Escape de carpetas seguras con `..`: `_clasificar_ruta` comparaba componentes textuales sin resolver, así que `Documentos\..\Secretos\…` se clasificaba 'segura'. Ahora `_resolver_ruta` resuelve la ruta ANTES de clasificar (`Path.resolve()` en Windows real —`..`, symlinks y junctions— y `ntpath.normpath` léxico para rutas Windows simuladas en Linux; `Path.resolve()` real en POSIX) y se clasifica la ruta RESUELTA contra el home también resuelto; el chequeo de carpetas de sistema corre sobre la ruta resuelta y se abre la ruta YA RESUELTA (sin carrera entre validación y apertura). (P2) Allowlist de programas no estricta: `abrir_programa` aceptaba cualquier `.exe` y buscaba el nombre crudo en el PATH. Ahora solo los alias de `PROGRAMAS` (con su exe verificado por `which` y sus rutas típicas): lo demás se rechaza con el mensaje claro y la lista ("si quieres abrir otro, dime cuál y lo añado"). Tests nuevos `tests/test_1719_control_pc.py` (39 tests: confirmado del modelo sin "sí" real no ejecuta en sistema/admin/ruta ni por Toolbox, "sí" real autoriza y ejecuta, un solo uso, "sí" sin pendiente, no-afirmativos, "no" cancela, solo la más reciente, caducidades, `..` fuera de Documentos, `..` hacia sistema, symlink que apunta fuera, seguras sin fricción, apertura de la resuelta, exe fuera de la allowlist rechazados incluso estando en PATH, alias que siguen abriendo; 3 controles negativos: sin el guardia del backend, sin el resolver y sin la allowlist, los tests que los prueban FALLAN, verificado). Tests 1.7.18 adaptados al nuevo diseño (`tests/test_1718_control_pc.py`: la confirmación ahora es el "sí" real, el desconocido se rechaza con "No conozco", el prompt ya no pide `confirmado=true`). Ramas Windows por código + simulación `_FakeWin32` (la corrida real en Windows queda pendiente en la PC del usuario). Suite completa: 2107 passed, 8 skipped, 0 failed (2067 de base + 40 tests nuevos: 39 en `tests/test_1719_control_pc.py` y 1 en `tests/test_1718_control_pc.py`); autodiagnóstico 10/10; tests JS 5/5. Pendiente: Windows real, chat con modelo real usando las herramientas.

# 1.7.18 — Control de PC con palabras + sin filtro en igualdad + 5 modelos sin filtro nuevos

(A) Control de PC: el modelo local ya puede controlar la PC con palabras. Nuevo módulo `core/control_pc.py` (lógica pura, testeable sin Qt, con ejecutor inyectable): `abrir_programa` (resuelve por nombre contra una allowlist —Fortnite, Chrome, Spotify, VS Code, Bloc de notas, Calculadora, Explorador, etc.— más `shutil.which` y rutas típicas; Fortnite se abre con su lanzador de Epic, no con el cliente directo; si no se encuentra, el error dice qué se intentó), `abrir_archivo_o_carpeta` (solo abre, nunca borra/mueve; confinado a Documentos, Escritorio, Descargas, Imágenes, Música y Vídeos; fuera de ellas exige confirmación; carpetas de sistema —Windows, System32, Program Files, AppData…— rechazadas SIEMPRE, incluso con confirmación), `ajustar_windows` (volumen y brillo 0-100, modo oscuro/claro, Wi-Fi y Bluetooth on/off; comandos PowerShell de plantillas fijas con el valor YA validado —entero en rango o enum—, nunca texto libre del modelo; si Windows exige elevación se devuelve el error claro sin reintentar como admin) y `accion_sistema` (bloquear, suspender, reiniciar, apagar; SIEMPRE exige `confirmado=True`, sin él devuelve el texto de confirmación y no ejecuta nada). Guardia central de prohibidos EN CÓDIGO (`_PROHIBIDO`, aplicada en los 4 puntos de entrada): desactivar Defender/antivirus, apagar Windows Update, desinstalar, borrar/eliminar, cambiar contraseñas, tocar otras cuentas, tocar el registro a mano, desactivar el UAC y formatear se rechazan con texto claro aunque el modelo lo pida con varias formulaciones; no existe ninguna herramienta que haga esas acciones. Cableado en `core/tools.py`: las 4 definiciones nuevas con descripciones imperativas en español y la regla de confirmación, condicionadas por `tools_enabled` (apagado no se ofrecen ni se ejecutan); `core/context.py` añade el bloque de Control de PC a `TOOLS_PROMPT` (regla de confirmación + prohibidos) y una línea de formato (una herramienta cada vez, argumentos exactos en JSON) que ayuda a los modelos pequeños; `ui/webstudio.py` añade las 4 al `TOOL_CATALOG` que se ve en Ajustes. En Linux, ajustes y sistema fallan con mensaje claro sin romper la app. Ramas Windows verificadas por código + simulación `_FakeWin32` (la corrida real en Windows queda pendiente en la PC del usuario); Wi-Fi/Bluetooth reales y chat con modelo real usando las herramientas, también pendientes.

(B) Sin filtro en igualdad: verificado en el código real que un sin filtro elegido MANUALMENTE ya tenía el mismo system prompt, las mismas herramientas y el mismo `CREATE_APP_SYSTEM` que uno general (Toolbox no conoce el tipo de modelo; `build()` no varía por modelo). Había UNA excepción real: Developer («Crear aplicación») ignoraba el modelo elegido a mano y auto-elegía siempre un coder general, así que un sin filtro elegido manualmente nunca programaba. Corregido con `core/router.py::modelo_para_developer` (lo usa `ui/webstudio.py::developer`): si el usuario ya eligió un modelo a mano (`cfg['model']`), Developer lo respeta, sea general o sin filtro; sin elección manual se auto-elige un coder elegible y nunca un sin filtro. La regla de no auto-seleccionar sin filtro SE MANTIENE intacta (router, Investigar y chat sin cambios). Tests nuevos que lo demuestran (nombres en `tests/test_1718_control_pc.py`).

(C) 5 modelos sin filtro nuevos (catálogo de 30 a 35, sin filtro de 12 a 17), verificados en vivo contra la API de HuggingFace (archivo Q4_K_M, tamaño y SHA-256 real del LFS) y confirmados con HEAD (`X-Linked-ETag` y `X-Linked-Size` coinciden), 2026-12-07: Qwen3 4B abliterado (2,33 GiB, 8 GB RAM, Apache-2.0, `655eb731…`), Coder 3B abliterado (1,80 GiB, 8 GB, Apache-2.0, `d5c108df…`), Qwen3 14B abliterated (8,38 GiB, 20 GB, Apache-2.0, `b36d0edb…`), R1 14B abliterado (8,37 GiB, 20 GB, Apache-2.0, `cfe01f42…`) y Qwen3 Thinking 30B MoE abliterado (17,28 GiB, 24 GB, Apache-2.0, `974b9bfa…`). Cada uno tapa un hueco (pequeño con razonamiento, coder ligero, general Qwen3 14B, razonamiento 14B, MoE con razonamiento). El Mistral-Small-3.1-24B abliterado NO entra (repo con gating, devuelve 401) y un 70B (~40 GiB) sigue sin caber en 32 GB de RAM; los 32B siguen siendo lentos con 8 GB de VRAM. Catálogo demo (`demoState.js`) y `MODELOS_SIN_FILTRO.md` actualizados; tests de conteo actualizados (12→17). Tests nuevos `tests/test_1718_control_pc.py` (47 tests: abrir programa, ajustes, sistema con/sin confirmación, prohibidos en varias formulaciones, carpetas seguras/externas/sistema, toolsEnabled, sin filtro y Developer, con 2 controles negativos por monkeypatch/reproducción del comportamiento viejo). Suite completa: 2067 passed, 8 skipped, 0 failed (2020 de base + 47 tests nuevos); autodiagnóstico 10/10; tests JS 5/5 (los `node --test` de `ui/react/test/`; `tests/markdown_check.js` quedó obsoleto: lee `ui/web/app.js`, que hoy es el bundle Vite minificado, y falla con `localStorage.getItem is not a function` por su propio stub incompleto — no lo toca esta versión ni lo corrige, queda anotado). Pendiente: Windows real, chat con modelo real usando las herramientas, Wi-Fi/Bluetooth reales.

# 1.7.17 — Corrección de los 21 hallazgos de la revisión profesional de la 1.7.16 (código y diseño)

Solo se arreglan los 21 hallazgos de la revisión, nada más. (C-A1, ALTO) El progreso de descarga emitía `{label, value}` y el frontend leía `percent`/`text`, así que la barra quedaba en 0 % sin GB en la app real (el demo lo enmascaraba): ahora `_install`, `installRepoFile` e `installImageModel` emiten el contrato único `{label, percent, text}` con GB (`3,2 GB / 17,28 GB · 18 %`), y el progreso se limpia tras instalar o fallar (C-B5). (C-A2, ALTO) Borrar el modelo activo o detener el motor con la API publicada no paraba `llama-server` (`stop()` sin `force` es no-op): `deleteModel` y `stopEngine` ahora usan `stop(force=True)`. (C-M1) `_download` aceptaba descargas truncadas: si `done < Content-Length` se reintenta (hasta 4 intentos) y si no se completa se aborta sin instalar. (C-M2) La vista previa servía cualquier archivo bajo la raíz: ahora deniega `.env*`, `*.db`, `*.sqlite*`, `*.key`, `*.pem`, `settings.json` y `.git/…` (404). (C-M3) `start()` retenía el lock del motor durante todo el arranque: ahora solo lo toma en las secciones críticas (proceso/activo), así que «Detener motor» responde mientras arranca. (C-M4) La clave Bearer quedaba en `settings.json` sin permisos restrictivos: ahora el archivo queda en modo 0o600 en POSIX y con ACL solo para el usuario actual en Windows (mejor esfuerzo, nunca rompe el guardado). (C-B1) Los toasts de error se auto-descartaban a los 4,2 s: ahora permanecen hasta que el usuario los cierra con un clic. (C-B2) Importar modelo/runtime y parar el motor bloqueaban la ventana: ahora van en hilo con aviso previo. (C-B3) `saveAdvanced` convertía sin validar: ahora valida rangos y emite `failed` con el motivo. (C-B4) `leer_archivo` del modelo leía por ruta: ahora usa `_read_text_secure` como Developer. (C-B6) `audit.jsonl` crecía sin rotación y guardaba texto del usuario: rota a 1 MB (`audit.jsonl.1`) y `memory_add`/`chat_autoname` ya no registran contenido, solo la longitud. (D-A1, ALTO) En tema claro los colores semánticos eran casi invisibles (1,3–2,7:1): variantes claras `--ok #166534`, `--warn #854d0e`, `--danger #b91c1c`, `--brand #15803d`, todas ≥ 4,5:1 WCAG AA verificadas por fórmula. (D-M1) La píldora «MATEO · espacio privado» quedaba atascada en opacidad 0 por el stagger: ya no anima su entrada. (D-M2) `.btn-danger` era solo texto rosa: ahora tiene fondo y borde propios en ambos temas. (D-B1) La tercera fila del catálogo se cortaba sin aviso: indicador «Hay más modelos abajo» fijo al pie (sin gradiente). (D-B2) El círculo de los estados vacíos era invisible: fondo distinto (`--glass-2` con borde). (D-B3) Los campos perdían el anillo de foco: anillo de 2 px también en inputs/textarea/select. (D-B4) `.btn-sm` medía 32 px contra la regla de 36 px: ahora 36 px. (D-B5) El `<em>` del h1 no acentuaba nada: ahora usa el color de acento. (D-B6) El diálogo Qt de confirmación no se distinguía de las tarjetas: borde más marcado y sombra. Tests nuevos `tests/test_1717_revision.py` (contrato de progreso T1, borrado con API, descarga truncada, vista previa, lock del motor, permisos de settings, validación de saveAdvanced, lectura segura, rotación de auditoría, hilos en UI, colores WCAG en claro, foco, botones peligro, indicador de catálogo y archivo inexistente en auto-corrección T3), verificados con control negativo. Suite completa: 2018 passed, 10 skipped, 0 failed (1991 de base + 27 tests nuevos); autodiagnóstico 10/10; tests JS 5/5 (3 de base + 2 nuevos de toasts). La observación del onboarding fantasma sobre Papelera se intentó reproducir una vez en GUI y no se repitió. Pendiente: Windows real, descarga real de modelo y chat con modelo real.

# 1.7.16 — Corrección de los 2 hallazgos P2 de la auditoría de la 1.7.15 (solo auto-corrección)

Solo se arreglan H-01 y H-02, nada más. (H-01) El límite de 3 vueltas de `autocorregir_aplicacion` se podía saltar pasando `max_vueltas` mayor: ahora el parámetro se limita internamente a 3 como máximo absoluto (`min(max(0, int(max_vueltas)), MAX_VUELTAS_AUTOCORRECCION)`), aunque quien llame pida 5. (H-02) La auto-corrección aceptaba cambios del modelo en archivos que no tenían errores: ahora solo se combinan las rutas que pertenecen al conjunto `rotos` (archivos con errores de esa vuelta); lo demás se ignora sin tocar el contenido original y queda registrado en el historial de la vuelta (`ignorados`). Tests nuevos `tests/test_1716_autocorreccion.py` (4 tests: límite absoluto con 5 vueltas pedidas, borde con 0 vueltas, archivo sano que el modelo intenta modificar, y modelo que solo devuelve un cambio ajeno). Control negativo: con el código 1.7.15, 3 de los 4 tests nuevos FALLAN; con el arreglo, 4/4 pasan.

# 1.7.15 — Mejora del creador de aplicaciones (multi-archivo, auto-corrección, datos locales, cambios con palabras)

El creador de aplicaciones («Crear aplicación» en Developer) genera ahora proyectos ordenados en varios archivos, se auto-corrige, guarda datos en local y acepta cambios pedidos con palabras. (Multi-archivo) El formato de salida del agente ya era una lista de archivos con rutas relativas; ahora el prompt (`CREATE_APP_SYSTEM`) exige organizar el proyecto con interfaz, lógica y datos separados (por ejemplo en web `index.html` + `styles.css` + `app.js` + `datos.js`; en Python `app.py` + `db.py` + `tests/test_app.py`) y el plan visible muestra el papel de cada archivo (`resumen_estructura`: interfaz/lógica/datos/pruebas/documentación). La vista previa no necesitó cambios para esto: el servidor local sirve el directorio entero, así que una app con CSS y JS separados se ve completa; se verificó con una app web de 4 archivos sirviendo los 4 por HTTP 200. El respaldo `file://` queda documentado como solo-un-archivo (en `services/vista_previa.py`, constante `AVISO_FILE_SOLO_UN_ARCHIVO`, y en el texto de ayuda visible del panel Developer): solo garantiza el archivo de entrada; las apps de varios archivos necesitan el servidor local o «Abrir en el navegador». No se rompe ni se quita. (Auto-corrección) Tras generar, `validar_archivos` revisa el código sin ejecutarlo: sintaxis Python con `compile()`, JSON válido, estructura básica de HTML (si abre `<html>`/`<head>`/`<body>`/`<script>`/`<style>`, que los cierre) y delimitadores equilibrados en JS (ignorando cadenas, plantillas y comentarios). Lo que el validador no puede comprobar (JSX, CSS, TOML, Markdown…) no bloquea. Si hay error, `autocorregir_aplicacion` pide al modelo que lo corrija con el mismo mecanismo de llamada que ya usa el creador (`engine.chat` + `CREATE_APP_SCHEMA`) y revalida, hasta 3 vueltas como máximo; queda registrado qué se intentó (`historial` por vuelta) y si tras 3 vueltas sigue roto el resultado lleva `'valido': False` y un reporte claro («No se entrega como válida») en vez de entregar código roto en silencio. `crear_aplicacion` ya integra la validación y la auto-corrección (parámetro `autocorregir=True`). (Datos guardados) 5 tipos nuevos con persistencia LOCAL en SQLite junto a la app, sin nube ni cuentas, todos con el mismo patrón del tipo `sqlite` (app.py + db.py + tests/test_app.py + README.md) y vista previa ejecutable (`python app.py --help`): `inventario` (productos con cantidad y precio, agregar/listar/buscar/retirar y valor total del stock), `clientes` (nombre, teléfono, email y notas, agregar/listar/buscar/eliminar), `gastos` (concepto, cantidad, categoría y fecha, con resumen por categoría y gráfica de barras en texto en consola), `citas` (cliente, fecha, hora y motivo, agendar/listar/hoy/cancelar, sin dos citas a la misma fecha y hora) y `tienda` (productos con precio y stock, carrito con agregar/ver/quitar/comprar; comprar descuenta el stock y vacía el carrito). Los 5 están en `TIPOS_APP`, en el selector del panel Developer y en la clasificación de vista previa; el catálogo pasa de 13 a 18 tipos. (Cambios con palabras) `aplicar_cambio_con_palabras` pide un cambio sobre una app ya creada («agrégale un botón de borrar»): el modelo recibe el contexto del proyecto entero (multi-archivo, puede tocar uno o varios archivos) con el mecanismo del Developer que ya existe (`CHANGE_SYSTEM`/`CHANGE_SCHEMA`) y los cambios se aplican con `apply_changes`, que crea ANTES el respaldo (snapshot) con el contenido previo; deshacer es `restore_snapshot`. No se inventó otro sistema de respaldo. Sin respaldo no se aplica (parámetro `con_respaldo` obligatorio y comprobación de que el aplicar devolvió snapshot). Límites: las apps generadas siguen siendo primeras versiones funcionales; sin apps de celular, juegos 3D pesados, pagos reales ni cuentas en la nube. Sin cambios en el catálogo de modelos, el router, `core/security.py`, la terminal, Comparar ni el diseño de la 1.7.14. Tests nuevos `tests/test_1715_creador.py` (26 tests: estructura multi-archivo y vista previa con 4 archivos, validación y auto-corrección en 1 vuelta / persistente tras 3 vueltas / control negativo sin corrección, persistencia de los 5 tipos con sus propias pruebas de plantilla corriendo en el proyecto generado, cambios con palabras multi-archivo con respaldo previo y restauración, y 3 controles negativos de respaldo). Suite completa: 1987 passed, 10 skipped, 0 failed (1961 de base + 26 tests nuevos); autodiagnóstico 10/10; tests JS 3/3. Pendiente: uso real con modelo en el PC de Mateo; la GUI y el empaquetado los hace otro agente (el bundle `ui/web/app.js` no se reconstruyó aquí, así que el selector con los 5 tipos nuevos se verá tras ese rebuild).

# 1.7.14 — Pulido de diseño (solo presentación, nada funcional nuevo)

Solo diseño, como pidió Mateo: nada del catálogo, ni del router, ni de seguridad, ni de la vista previa, ni de Comparar, ni del motor. Lo que ya estaba animado con Framer Motion (entrada de mensajes, bienvenida en cascada, paleta, panel móvil, píldora deslizante, indicador de escritura, carga inicial) no se toca; esta versión cubre lo que faltaba. (Cambio de tema) Antes el claro↔oscuro cambiaba de golpe: ahora `body` y las superficies (`sidebar`, `topbar`, `dock`, `page`, `card`, `bubble-user`, `onb-card`, `palette`, `toast`, `model-pill`, `badge`, `aviso`, `nav-pill` y demás, sección 16 de `app.css`) cruzan de color en 0,28 s con la curva de siempre; las que ya tenían su propia transición (`background` en botones/chips/campos, `border-color` en compositor y tarjetas) la conservan y se les suma el fondo. No se toca ningún token de color: `--faint` sigue #666666 en claro y #a3a3a3 en oscuro (contraste WCAG AA verificado por el test de siempre) y sigue habiendo 0 degradados y 0 backdrop-filter en fuente y bundle. (Hovers) La navegación y las filas de chat ya no cambian solo de color: ahora toman fondo al pasar el ratón, igual que los ítems de la paleta y la píldora del modelo (borde); los enlaces del markdown engrosan el subrayado al pasar el ratón. (Presionado) Los botones planos que no usan las primitivas con `whileTap` (`.btn`, `.chip`, `.icon-btn`, `.tool-btn`, `.send` del compositor) ahora se encogen un poco al pulsar (`scale` .9–.97); el pomo del interruptor crece al pulsarlo. (Estados vacíos) Modelos sin resultados y Papelera vacía dejan de ser una línea gris: ahora usan el nuevo estado `.vacio` (icono en círculo, título y ayuda, centrado, con entrada animada en Modelos). (Onboarding) Los tres pasos de «Bienvenido a MATEO» entran escalonados en vez de aparecer a la vez. (Foco) El anillo de foco en las filas de navegación va por dentro para no recortarse contra el borde. Tests nuevos `tests/test_1714_pulido.py` (8 tests: transición de tema, hovers, presionados, estado vacío usado en Modelos y Papelera, foco interior, sin degradados ni blur, tokens intactos). Suite completa: 1961 passed, 10 skipped, 0 failed (1953 de base + 8 tests nuevos); autodiagnóstico 10/10; tests JS 3/3; GUI real verificada bajo Xvfb en los dos temas (bienvenida «Versión 1.7.14», 0 tracebacks).

# 1.7.13 — Corrección del hallazgo H-01 de la auditoría de la 1.7.12 (solo empaquetado)

La re-auditoría de la 1.7.12 dijo "NO APROBADA TODAVÍA": sin defectos funcionales, pero con un hallazgo P3 Bajo real, verificado en el código: `build_instalador.bat` solo revisaba el exit code de `dist\MATEO\MATEO.exe --version`, sin comprobar que el texto fuera la versión correcta. Y con `console=False` (`MATEO.spec`) el .exe corre en modo ventana y `sys.stdout` es None, así que `main.py::_print` retorna en silencio: `--version` no imprime nada y esa revisión pasaba a ciegas. Ahora, después de comprobar que existe `dist\MATEO\MATEO.exe` y de la prueba de arranque con `--version` (que se mantiene, sin depender de su salida), el script lee `dist\MATEO\_internal\VERSION` y lo compara con la versión del archivo `VERSION` (`%MATEO_VERSION%`); si falta o es distinto, falla con mensaje claro y `exit /b 1` antes de compilar el instalador. Control negativo ejecutado de verdad bajo Wine (fragmento literal del script): con `_internal\VERSION` en 9.9.9 FALLA (exit 1, mensaje de no coincidencia) y con la versión correcta PASA (exit 0, "Version empaquetada correcta"). Sin cambios en el código de la app: solo `build_instalador.bat`, la versión y esta entrada. Límite honesto: el .exe dificulta muchísimo la copia casual, pero el bytecode de Python se puede descompilar con esfuerzo y herramientas; sin certificado de firma de código, SmartScreen seguirá avisando al instalar. Suite completa: 1953 passed, 10 skipped, 0 failed (igual que la 1.7.12); autodiagnóstico 10/10; tests JS 3/3.

# 1.7.12 — Instalador normal de Windows (.exe)

Mateo pidió que MATEO se instalara como las apps normales (descargar, doble clic, instalar, icono en el escritorio) y que el código fuente no quedara a la vista para que no se la copiaran. El instalador de verdad es `MATEO-Setup-1.7.12.exe` (Inno Setup 7), que instala la app compilada con PyInstaller (el código Python queda dentro del .exe, ya no hay archivos .py legibles en la carpeta instalada), crea el acceso directo en el escritorio y en el menú Inicio, y ofrece abrir MATEO al terminar de instalar. Nuevo script `build_instalador.bat`: doble clic en su PC y construye el instalador completo (pruebas → PyInstaller con `MATEO.spec` → Inno Setup). El .exe lleva el icono propio de la app (antes `build_windows.bat` no pasaba `--icon`, así que el acceso directo habría salido con el icono genérico de PyInstaller). El instalador también copia `THIRD_PARTY_NOTICES.md` (las licencias de Lucide/Feather ya venían en el ZIP). Sin cambios en el código de la app: solo versión, empaquetado e instalador. Límite honesto: el .exe dificulta muchísimo la copia casual, pero el bytecode de Python se puede descompilar con esfuerzo y herramientas; no es 100 % a prueba de robo. Verificación real en esta VM (Linux + Wine 10.0): el .exe compilado SÍ se construyó y se probó — PyInstaller 6.22.3 con Python 3.12.10 embebible, `MATEO.exe --version` responde 1.7.12 y el autodiagnóstico del .exe pasa 10/10, con el icono propio incrustado (4 tamaños verificados en el PE) y el bundle React, VERSION 1.7.12 y las carpetas dentro de _internal. Lo que NO se pudo hacer aquí: compilar el instalador. Inno Setup 7.1.1 (64-bit) se niega a instalarse bajo Wine — «This program does not support the version of Windows your computer is running» — probado con la versión de Windows reportada en 10.0.19043, 10.0.22000, 10.0.26100 y 10.0.26200; en los 4 casos aborta igual aunque su propio registro lee la versión nueva, así que no hay ISCC.exe y `MATEO-Setup-1.7.12.exe` no existe todavía: se construye en la PC de Mateo con `build_instalador.bat`, donde Inno Setup sí instala. La instalación en un Windows real queda sin probar hasta que Mateo lo instale en su PC. Suite completa: 1953 passed, 10 skipped, 0 failed (igual que la 1.7.11); autodiagnóstico 10/10; tests JS 3/3.

# 1.7.11 — Lectura binaria en la prueba Feather verbatim

La re-auditoría de la 1.7.10 dijo "NO APROBADA TODAVÍA": sin defectos funcionales, pero con un hallazgo P3 Bajo real, verificado en el código: la prueba `test_seccion_feather_verbatim` (tests/test_179_licencias.py) leía ambos archivos con `read_text()`, y esa lectura normaliza los finales de línea (CRLF → LF), así que comprobaba identidad de texto exacto tras normalizar, no identidad binaria de verdad. Ahora la prueba lee ambos archivos con `read_bytes()`, usa un regex sobre bytes, compara los bloques binarios directamente y exige explícitamente que el último byte sea `b'\n'` (el fixture `licencia` solo se conserva para omitir la prueba si el LICENSE no está, como antes). La atribución Feather/MIT y el aviso ISC no se tocan. Controles negativos: con un salto de línea extra antes del cierre del bloque la prueba FALLA, y con el bloque Feather convertido a CRLF la prueba FALLA (este segundo control es el que la 1.7.10 no detectaba: `read_text` normalizaba el CRLF y pasaba); con los archivos restaurados byte-idénticos pasan los 5 tests del archivo. Solo cambia esa prueba, su docstring y la versión. Suite completa: 1953 passed, 10 skipped, 0 failed (igual que la 1.7.10, sin tests nuevos); autodiagnóstico 10/10; tests JS 3/3; GUI real verificada bajo Xvfb en los dos temas (pie «Versión 1.7.11», 0 tracebacks).

# 1.7.10 — Precisión de la prueba Feather verbatim

La re-auditoría de la 1.7.9 dijo "NO APROBADA TODAVÍA": sin defectos funcionales, la corrección Feather/MIT quedó correcta en contenido (ChatGPT cruzó los imports reales de Icon.jsx con la lista Feather: 28 iconos, 12 coincidencias) y solo quedaron pendientes de verificación propios de su entorno (sin el ZIP 1.7.8, sin PySide6, sin React, sin el LICENSE en el ZIP). Encontró una precisión real y pequeña, verificada en el código: `test_seccion_feather_verbatim` (tests/test_179_licencias.py) usaba `.rstrip('\n')` sobre el original y su regex excluía el salto final del bloque, así que comprobaba identidad de contenido pero no de bytes finales, y su docstring decía "byte a byte" exagerando. La atribución en sí está completa y no se toca. Ahora la prueba captura el bloque incluido su salto de línea final y lo compara contra la cola del LICENSE sin recortar, con una aserción explícita de que termina en `\n`; control negativo: con un salto extra antes del cierre del bloque la prueba FALLA, y con el archivo restaurado byte-idéntico pasan los 5 tests del archivo. Solo cambia esa prueba, su docstring y la versión. Suite completa: 1953 passed, 10 skipped, 0 failed (igual que la 1.7.9, sin tests nuevos); autodiagnóstico 10/10; tests JS 3/3; GUI real verificada bajo Xvfb en los dos temas (pie «Versión 1.7.10», 0 tracebacks).

# 1.7.9 — Atribución Feather/MIT en los avisos de terceros

Al verificar la re-auditoría de la 1.7.8 se encontró un hueco pequeño y real: el LICENSE de `lucide-react` trae dos partes —la licencia ISC de Lucide (ya completa en `THIRD_PARTY_NOTICES.md` desde la 1.7.7) y una sección de iconos derivados del proyecto Feather con la licencia MIT (Copyright (c) 2013-present Cole Bemis)— y esa segunda parte no estaba en el archivo de avisos. De los 28 iconos que usa MATEO, 12 derivan de Feather: arrow-up, check, chevron-down, code, download, moon, plus, search, square, trash-2, upload y x. Ahora `THIRD_PARTY_NOTICES.md` incluye la atribución Feather íntegra (lista completa de iconos + texto MIT), copiada verbatim del LICENSE; la sección ISC no se toca. Test nuevo `tests/test_179_licencias.py` (5 tests: aviso ISC completo, atribución Feather completa, los 12 iconos en uso son los declarados, bloque ISC igual al LICENSE con palabras normalizadas —el salto de línea difiere—, y sección Feather verbatim), verificados con control negativo: sin la sección Feather fallan los 2 tests que la exigen y con ella pasan los 5. Suite completa: 1953 passed, 10 skipped, 0 failed (1948 de base + 5 tests nuevos); autodiagnóstico 10/10; tests JS 3/3; GUI real verificada bajo Xvfb en los dos temas (pie «Versión 1.7.9», 0 tracebacks).

# 1.7.8 — Correcciones de la auditoría 1.7.7 (H-01, H-02, H-03)

La re-auditoría de la 1.7.7 dijo "NO APROBADA TODAVÍA": sin defectos críticos, 3 hallazgos P3 Bajos, los 3 reales y verificados contra el código antes de tocar nada. Nada de funciones nuevas: solo correcciones + tests. (H-01, P3 Bajo) El autoguardado no reiniciaba su búfer cuando el motor descartaba el preámbulo y empezaba otra ronda tras usar herramientas: `Backend.send` pasaba `on_reset=self.streamReset.emit` y el `parcial` acumulado seguía vivo, así que si la segunda ronda fallaba, el guardado de emergencia conservaba también el preámbulo descartado. Ahora `send` usa un callback propio `_al_reset` que vacía `parcial`, reinicia el tope de 0,5 s, devuelve el marcador en disco a vacío y conserva el aviso a la interfaz (`streamReset.emit`); si la segunda ronda falla, lo guardado es solo lo de esa ronda, y si no produjo nada el marcador se retira como antes. Tests nuevos en `tests/test_177_autoguardado.py` (2 tests: preámbulo descartado y segunda ronda que falla; preámbulo guardado y segunda ronda sin tokens), verificados con control negativo: con el fix desactivado los 2 fallan, con el fix pasan. El archivo de tests también se hizo autocontenido: su simulación de Qt no incluía `QtGui` ni `QWebEnginePage` y solo pasaba por el orden de recolección de la suite (ahora corre solo: 7 passed). (H-02, P3 Bajo) `THIRD_PARTY_NOTICES.md` solo nombraba a Lucide y su licencia ISC en una tabla; ahora incluye el texto completo de la licencia ISC (copyright, permiso y exención de garantía), copiado byte a byte de `ui/react/node_modules/lucide-react/LICENSE`. (H-03, P3 Bajo) La hoja de diálogos Qt usaba `"Segoe UI", system-ui, sans-serif` mientras la web usa `-apple-system, BlinkMacSystemFont, 'Segoe UI Variable Text', 'Segoe UI', Inter, system-ui, sans-serif`: la entrada de la 1.7.7 decía que ya eran la misma, pero no lo eran; ahora la de Qt es exactamente la de la web (Qt ignora las familias que no conoce y cae en Segoe UI en Windows). Suite completa: 1948 passed, 10 skipped, 0 failed (1946 de base + 2 tests nuevos); autodiagnóstico 10/10; tests JS 3/3; GUI real verificada bajo Xvfb en los dos temas (pie «Versión 1.7.8», vista previa «Hola desde la vista previa 1.7.8», 0 tracebacks).

# 1.7.7 — Pulido profesional (sin funciones nuevas)

Mateo pidió que la app se viera profesional. Solo pulido: nada de funciones nuevas, ni cambios en el catálogo, ni en Comparar, ni en seguridad, ni en la terminal. (Iconos) Los iconos ya no son trazos SVG escritos a mano en `ui/react/src/components/Icon.jsx`: ahora salen de la biblioteca Lucide (`lucide-react` 1.88.0, licencia ISC, registrado en `THIRD_PARTY_NOTICES.md`), el juego de iconos de línea estándar. La API no cambia (`name`, `size`, `stroke`) y el mapa solo tiene los iconos que se usan: `dots` y `terminal` estaban definidos sin uso y se quitaron. Bundle reconstruido: `ui/web/app.js` 495.113 B (antes ~476.550 B). Test nuevo `tests/test_177_iconos.py` (3 tests: Lucide como origen, todos los usados existen, sin iconos muertos). (Diálogos en español) Los 12 `QMessageBox.question` que quedaban en inglés —el conteo real es 12, no 11 como se creía— ahora usan el diálogo propio en español (`Backend._confirmar`): quitar documento y eliminar modelo con botón en rojo (`peligro=True`), el resto con «Sí, …» y «Cancelar». El diálogo crítico de arranque de `main.py` también es propio en español (botón «Entendido» en vez de «OK»). El test que ataba lo contrario (`test_dialogo_confirmacion.py`) se actualizó deliberadamente y ahora afirma por AST que no queda ninguna llamada a `QMessageBox.question` en `ui/webstudio.py` (la docstring de `_confirmar` sigue mencionándolo como lo que sustituye). La hoja del diálogo Qt ahora usa la misma pila de fuentes que la web. (Autoguardado) La respuesta del asistente ya no se guarda solo al terminar: `Store.add_message` devuelve el id y hay `update_message`/`delete_message` nuevos; `Backend.send` inserta la respuesta vacía antes de generar y la reescribe a medida que llegan los tokens (como mucho una escritura a disco cada 0,5 s), así que matar el proceso a mitad de una generación ya no pierde lo generado. Si la generación falla sin producir nada, el marcador vacío se retira; si produjo algo, ese algo se conserva. Tests nuevos `tests/test_177_autoguardado.py` (5 tests: mecanismo en Store con reapertura de la base, fallo a mitad con parcial guardado, éxito completo y fallo sin tokens). Comparar, Investigar y el chat de voz siguen guardando al final y no entran en este autoguardado incremental. (Estados) Auditoría de las vistas: Chat (bienvenida), Papelera, Investigar, Imágenes, Developer y Voz ya tenían estados de carga, vacío y error en español; solo faltaba Modelos, que ahora muestra «Ningún modelo en esta categoría. Prueba con otro filtro.» cuando un filtro no tiene resultados. (Instalador) `installer/MATEO.ico` propio: la marca de la app (cuadrado verde #53FC18 con «M» oscura), la misma que la interfaz muestra en la barra lateral, conectado en `MATEO.iss`; se documenta que sin firma de código (sin presupuesto) SmartScreen seguirá avisando al instalar. (Accesibilidad) Contraste re-verificado por el test de siempre: `--faint` #666666 en claro y #a3a3a3 en oscuro, sin regresiones; 0 degradados y 0 backdrop-filter en fuente y bundle. Arranque medido en esta VM: ventana visible a los ~2,1 s, sin bloqueadores que arreglar. Suite completa: 1946 passed, 10 skipped, 0 failed (1938 de base + 8 tests nuevos); autodiagnóstico 10/10; tests JS 3/3; GUI real verificada bajo Xvfb en los dos temas (bienvenida y Modelos, pie «Versión 1.7.7», vista previa «Hola desde la vista previa 1.7.7», 0 tracebacks).

# 1.7.6 — Correcciones de la auditoría 1.7.5 (H-08, H-09)

La re-auditoría de la 1.7.5 dijo "NO APROBADA TODAVÍA": H-06 quedó cerrado en router, chat, Investigar y Developer, H-07 cerrado y H-03 con revisión estática favorable (el experimento no se pudo reproducir allí por falta de PySide6; mantener LocalContentCanAccessFileUrls=True quedó justificado), pero encontró 2 hallazgos nuevos, ambos reales y verificados contra el código antes de tocar nada. Nada de rediseño ni funciones nuevas: solo correcciones + tests. (H-08, P2 Medio) La conversación por voz tenía su propio respaldo sin filtrar: `ui/webstudio.py::_voice_chat_respond()` pedía `models[0]` cuando el modelo configurado ya no estaba instalado, sin consultar `nombres_sin_auto_seleccion()` ni usar el router, así que con un único sin filtro instalado la voz generaba con él (mismo bypass que H-06, por otro camino). Ahora aplica la misma política de modelos elegibles que el chat: si el configurado no está instalado, usa `primer_elegible(models, excluidos)`; si no queda elegible, lanza un error claro con el mismo mensaje del router de la 1.7.5 (que ya llega visible al usuario vía `_on_voice_chat_event` → `failed.emit`) y no genera. Si el modelo configurado SÍ está instalado se mantiene aunque sea sin filtro (elección explícita, mismo diseño que H-06); sin ningún modelo instalado se mantiene el error original. Tests nuevos: voz con solo excluidos y modelo inválido (error claro, sin generación, lock libre), voz con coder normal (lo auto-elige), voz con sin filtro elegido a mano (se mantiene) y voz sin modelos (error original). (H-09, P3 Bajo) La generación de títulos (`_autoname`) hacía `model = self.ai.active if self.ai.active in models else models[0]`, así que sin activo válido auto-seleccionaba el primero, que podía ser un excluido. Ahora usa `primer_elegible(models, excluidos)` y, si no hay elegible, salta el título (no es una respuesta al usuario). Si el activo es válido se mantiene. Tests nuevos: títulos con solo excluidos y sin activo válido (no genera título), con coder normal (lo usa y renombra) y con activo válido, incluido un sin filtro elegido a mano (se mantiene). Sin cambios en el catálogo, ni en Comparar, ni en el diseño. El `models[0]` de `ui/webstudio.py:320` es solo un valor provisional para mostrar estado (no genera) y el de `core/router.py:157` es un comentario: no se tocan.

# 1.7.5 — Correcciones de la auditoría 1.7.4 (H-06, H-07)

La re-auditoría de la 1.7.4 dijo "NO APROBADA TODAVÍA": los 5 hallazgos originales quedaron esencialmente cerrados (H-01 cerrado con los dos escenarios reproducidos a 404, H-02 parcial con los filtros normales funcionando, H-03 correcto en revisión estática, H-05 cerrado), pero encontró 2 nuevos, ambos reales y verificados contra el código antes de tocar nada. Nada de rediseño ni funciones nuevas: solo correcciones + tests. (H-06, P2 Medio) Cuando los únicos modelos instalados eran sin filtro, `core/router.py::decide()` hacía `return models[0]` como último recurso y auto-seleccionaba justo el uncensored que H-02 prohibía (reproducido por ChatGPT con un solo modelo instalado, `mateo-sin-filtro-coder-14b-q4_k_m`). Ahora devuelve el centinela `SIN_MODELOS_ELEGIBLES` con un motivo que explica qué instalar, y la interfaz lo muestra: el chat emite el motivo como error y no genera, e Investigar avisa y no llama a `investigar_tema` (sin modelo que redacte); Developer ya pedía instalar un Coder en ese caso y no se tocó. No cambia mantener `current` cuando el usuario ya tiene un sin filtro elegido a mano (elección explícita). Tests nuevos: `decide`/`choose` con solo excluidos instalados devuelven el centinela en los tres intents (coding, reasoning, vision), y tests de webstudio para el chat y para Investigar (aviso visible, sin generación ni investigación, lock liberado). (H-07, P3 Bajo) `services/vista_previa.py::raiz_dist()` comprobaba `dist/index.html` con `is_file()` sin resolverlo, así que un index.html symlink a un archivo externo hacía que `dist_lista()` devolviera True (el servidor sí bloqueaba la lectura con 404, así que no había fuga, solo un build anunciado como válido que no se podía servir). Ahora también resuelve `dist/index.html` y comprueba su contención dentro de `dist_res` (mismo criterio `resolve` + `relative_to` del resto del archivo). Test nuevo que reproduce el caso (`test_raiz_dist_rechaza_index_symlink_fuera`) y uno que fija que un symlink a un archivo DENTRO de `dist/` sigue siendo válido. (H-03, nota) ChatGPT consideró el aislamiento file:// "correcto en revisión estática" pero no pudo certificar el experimento (no tiene PySide6 y `RESULTADOS.md` no está en el ZIP): el prompt de auditoría de esta versión incluye el método y los resultados del experimento H-03 dentro del propio texto para que pueda evaluarlos. Sin cambios en el catálogo, ni en Comparar, ni en el diseño.

# 1.7.4 — Correcciones de la auditoría 1.7.3 (H-01, H-02, H-03, H-05)

La re-auditoría de la 1.7.3 dijo "NO APROBADA" con hallazgos reales (verificados contra el código antes de tocar nada). Nada de rediseño ni funciones nuevas: solo correcciones + tests. (H-01, P1 Alto) Escape por enlace simbólico en la vista previa, dos rutas: (a) el servidor añadía `index.html` a un directorio sin volver a resolver ni comprobar contención, así que un `sub/index.html` que fuera un symlink a un archivo externo se servía con HTTP 200 (reproducido por ChatGPT); ahora la ruta derivada se resuelve y se vuelve a comprobar `_dentro_de` antes de `is_file()` y `read_bytes()`. (b) `dist_lista()` resolvía la raíz del proyecto pero no `dist/` en sí, así que un `dist` symlink a una carpeta externa contaba como build listo y se servía como raíz; ahora existe `raiz_dist()` (devuelve el `dist/` resuelto y validado dentro del proyecto, o None), `dist_lista()` es su envoltorio booleano y `previewStart` usa esa raíz resuelta. Tests nuevos que reproducen los dos escenarios de la auditoría (`test_servidor_rechaza_index_symlink_en_subdirectorio`, `test_dist_lista_rechaza_dist_symlink_fuera`, `test_raiz_dist_devuelve_la_raiz_resuelta`). (H-02, P2 Medio) Los coders sin filtro SÍ se auto-seleccionaban (el router buscaba 'coder' en el nombre instalado, sin mirar el kind), contradiciendo lo dicho en la entrega 1.7.3. Ahora la auto-selección nunca elige un kind='uncensored': `core/router.py` acepta `excluded` en `decide`/`choose`/`_specialized_model` (con `elegir_coder` y `primer_elegible` para Developer) y `services/downloader.py::nombres_sin_auto_seleccion()` da los nombres instalados (sin `.gguf`) de los 12 sin filtro; `ui/webstudio.py` pasa la exclusión en el chat, en Investigar y en Developer (si solo hay sin filtro instalados, Developer pide instalar un Coder en vez de programar solo con ellos). Si el usuario ya tiene un sin filtro como modelo actual, se mantiene (la prohibición es a la auto-selección, no al uso explícito); los coders normales se siguen auto-eligiendo y los tests viejos del router pasan. (H-03, P2 Medio) El respaldo file:// quedó DEMOSTRADO seguro, no asumido: experimento con QtWebEngine real bajo Xvfb (evidencia en `h03_experimento/`, `RESULTADOS.md`): con `LocalContentCanAccessFileUrls=True` el iframe con sandbox="allow-scripts" sin allow-same-origin NO ve `qt.webChannelTransport`, su fetch a un archivo fuera del proyecto falla y tampoco carga sus propios sub.js/css (origen opaco); la opción se queda en True porque apagarla rompe la propia interfaz (el bundle file:// no carga ni sus subrecursos del mismo directorio) y la página Imágenes (imágenes file://). No se añade interceptor (no hay vía demostrada y rompería los file:// arbitrarios de img2img). Límite honesto: en el respaldo file:// solo rinden apps de un solo archivo (los subrecursos locales no cargan en el iframe); por http:// (el camino principal, el que debe funcionar en la PC de Mateo) cargan normal. Test nuevo `test_local_content_file_urls_se_queda_encendido_por_diseno` y comentario en el código. (H-05, P3 Bajo) El test `test_timeout_corta_un_script_que_duerme` falló en el entorno de ChatGPT porque con timeout de 2 s el arranque del intérprete se comía la ventana y el hijo moría antes de imprimir 'empiezo' (en la corrida completa local siempre pasó: 1911/10); ahora el timeout es de 5 s con margen de sobra y el corte sigue siendo mucho antes de los 30 s del sueño. El código de `ejecutar_artefacto` ya manejaba `stdout=None` en timeout (`_como_texto`), no se tocó. (H-04, P3 Bajo) Sin código que corregir: el diff 1.7.2→1.7.3 lo verifiqué yo (15 archivos); el diff 1.7.3→1.7.4 también lo verifico yo al empaquetar. Sin cambios en el catálogo (hashes/tamaños/licencias verificados correctos por ChatGPT en la 1.7.3), ni en Comparar (aprobado en revisión estática), ni en el diseño.

# 1.7.3 — Coders sin filtro, vista previa de apps y comparar dos modelos

Mateo pidió las tres cosas juntas. (A) Coders sin filtro: 3 modelos abliterados en Q4_K_M verificados contra la API de HuggingFace (repo existente, nombre exacto del archivo, tamaño real y SHA-256 real del LFS, 2026-12-06): MATEO Sin filtro Coder 32B (bartowski, 18.49 GiB, min 32 GB RAM, Apache-2.0, 54fd911d...), MATEO Sin filtro Coder 14B (bartowski, 8.37 GiB, min 20 GB, Apache-2.0, e89a7ae4...) — el único que cabe casi entero en 8 GB de VRAM y será el más rápido — y MATEO Sin filtro Qwen3 Coder 30B MoE (mradermacher, 17.28 GiB, min 24 GB, Apache-2.0, c83692ca...), que solo activa ~3B por token. El catálogo pasa de 27 a 30 modelos y los sin filtro de 9 a 12. El catálogo demo los espeja y MODELOS_SIN_FILTRO.md se puso al día (también con los 4 potentes de la 1.7.2, que faltaban). (B) Vista previa en vivo de las apps que MATEO crea (Developer): las web (web, juego, landing) se sirven en local (127.0.0.1, puerto efímero, solo el proyecto) y se ven en un iframe con sandbox="allow-scripts" sin allow-same-origin — el JS generado no alcanza el puente QWebChannel porque el iframe es de otro origen que la interfaz file://; react se sirve desde dist/ tras `npm run build` (manual, si dist/ no existe se avisa); python/cli/sqlite se ejecutan con confirmación previa y muestran la salida; escritorio, pygame, api, discord, telegram y extension no tienen vista previa y la interfaz dice por qué y cómo arrancarlas. El test de seguridad que prohibía `<iframe` en todo React ahora permite únicamente ese iframe y afirma su sandbox y su src local. (C) Comparar dos modelos: modo «Comparar» en el chat — elige dos modelos instalados, escribe un prompt y MATEO responde con los dos, lado a lado. Corre en SECUENCIA (cargar A, responder, cargar B, responder): dos servidores en paralelo duplicarían la RAM y no caben en 32 GB, así que tarda el doble y la interfaz lo dice. Sin herramientas y sin historial: solo el prompt, nada se guarda. Si un lado falla, el otro sigue; el botón Detener corta entre lados. Tras comparar, el modelo activo es B. Corregido en la verificación GUI: el iframe quedaba en blanco porque el guardia de navegación (`_PaginaSegura`) mandaba su URL `http://127.0.0.1` al navegador externo y cancelaba la carga. Ahora el backend fija el origen activo en la página (`set_preview_url`) y el guardia permite SOLO ese origen y SOLO como sub-marco; el marco principal sigue yendo fuera y cualquier otro host/puerto se deniega, con pruebas nuevas en `tests/test_developer_seguridad.py`. En la verificación GUI se encontró además que en esta VM el QtWebEngine no alcanza el servidor local (0 peticiones: bloqueo antes de la red, verificado hasta con una página mínima y `--no-proxy-server`; el `onload` del iframe no sirve como señal porque dispara también para la página de error): el iframe lo inyecta el backend por `runJavaScript` (el creado por el JS de la propia página falla su primera navegación aquí) y, si a los 2,5 s el servidor no recibió ninguna petición (`services/vista_previa.peticiones_servidas()`), el backend cambia el `src` del iframe al archivo de entrada por `file://` — el guardia permite `file://` SOLO dentro de la raíz activa (`set_preview_raiz`, `_es_archivo_de_vista_previa`, con pruebas) y el iframe sigue confinado por su `sandbox` sin `allow-same-origin`. Con ese respaldo la vista previa renderiza la app en la GUI (verificado con captura: «Hola desde la vista previa» dentro del panel). En un equipo sano el `http` carga a la primera y el respaldo no se dispara. Sin cambios en seguridad, terminal, instalador ni API fuera de lo dicho; sin funciones de Fortnite ni modelos de ChatGPT/Claude.

# 1.7.2 — Modelos sin filtro potentes (24B-32B)

Mateo pidió más modelos sin filtro y más potentes. Se agregan 4 al catálogo, todos abliterados en Q4_K_M y verificados contra la API de HuggingFace (repo existente, nombre exacto del archivo, tamaño real y SHA-256 real del LFS): MATEO Sin filtro Mistral 24B (mradermacher, 13.35 GiB, SHA-256 e3fead04...), MATEO Sin filtro 32B Qwen2.5 (mradermacher, 18.49 GiB, e63617fd...), MATEO Sin filtro Qwen3 32B (mradermacher, 18.4 GiB, 399e200c...) y MATEO Sin filtro R1 32B de razonamiento (bartowski, 18.49 GiB, MIT, 4de296cf...). El catálogo pasa de 23 a 27 modelos y los sin filtro de 5 a 9. Límite duro: 32 GB de RAM. Los archivos de 13-19 GiB caben con holgura para el sistema y el motor; un 70B (~40 GiB) NO cabe y queda fuera a propósito. Con 8 GB de VRAM (RTX 5060) gran parte del modelo de 32B va en RAM y responde lento: es el precio de lo potente en local. Investigados y excluidos: Qwen3-30B-A3B MoE abliterado (mradermacher, verificado 17.28 GiB, 60549f02... — fuera por cupo de 4, el R1 aporta más por ser de razonamiento), Qwen2.5-Coder-14B abliterado (bartowski, verificado 8.37 GiB, e89a7ae4... — la clase 14B ya está cubierta y el Coder 7B ya existe), Qwen2.5-32B y Qwen3-32B de bartowski y Qwen3-30B-A3B-Instruct-2507 de ambos publicadores (los repos no existen). El catálogo del modo demo espeja los 4 modelos nuevos. Sin cambios de comportamiento, lógica, seguridad, terminal, instalador ni API: solo catálogo, demo, versión y CHANGELOG.

# 1.7.1 — Contraste AA de los textos secundarios (H-01 de la 1.7.0)

La re-auditoría de la 1.7.0 no mantuvo la aprobación por un solo hallazgo P3 Bajo (H-01): en el tema claro `--faint` era #8e8e8e con 3.28:1 sobre blanco y 2.98:1 sobre #f4f4f4, por debajo del mínimo WCAG AA de 4.5:1. Ahora es #666666 (5.74:1 sobre blanco, 5.22:1 sobre #f4f4f4). El test nuevo `test_los_textos_secundarios_cumplen_contraste_aa_en_los_dos_temas` calcula los ratios WCAG de --text, --muted y --faint sobre --bg y --glass-1 en los dos temas, y al escribirlo encontró el mismo defecto en el tema oscuro: #8e8e8e daba 4.09:1 sobre las tarjetas #2f2f2f, así que en oscuro --faint pasa a #a3a3a3 (5.31:1 sobre #2f2f2f, 6.38:1 sobre #212121) y sigue siendo más tenue que --muted #b4b4b4. Solo presentación: sin cambios de comportamiento, lógica ni seguridad.

# 1.7.0 — Rediseño plano estilo ChatGPT

El diseño anterior (glassmorphism con degradados morados/azules y orbes de color animados) se veía como una plantilla de demo, no como una app real. Ahora todo es plano y sólido, lenguaje visual de ChatGPT (sin copiar su marca: el nombre sigue siendo MATEO, sin logos de OpenAI): sin degradados, sin orbes, sin cristal, sin grano ni brillos. Paleta oscura: fondo de chat #212121, barra lateral #171717, burbujas del usuario #2f2f2f, mensajes del asistente sin burbuja (texto plano sobre el fondo), compositor #2f2f2f tipo píldora, botones primarios blancos con texto negro; tema claro igual de plano (fondo #ffffff, lateral #f9f9f9, burbujas #f4f4f4). El verde MATEO #53FC18 queda solo como acento mínimo (marca "M", puntos de estado, switch encendido). Cambios: `ui/react/src/styles/app.css` (tokens y todas las superficies redefinidas a colores sólidos; `.glass` ya no es cristal; `.bubble-assistant` sin burbuja; `.dock` sin degradado; `.composer` sin reflejo ni anillo; `.onb-wrap` y `.overlay` sin blur); `ui/react/src/components/Background.jsx` (ahora devuelve nulo: sin orbes); `ui/react/src/pages/Models.jsx` (tarjeta Recomendado sin degradado en línea); `ui/react/src/pages/Settings.jsx` (fondo del `<code>` plano). Solo presentación: sin cambios de comportamiento, textos, lógica, atajos ni seguridad.

# 1.6.23 — Normaliza --disable-direct-composition a una sola copia

Único cambio pedido por la re-auditoría de 1.6.22 ("NO APROBAR TODAVÍA" por un solo P3 Bajo, H-01): en modo por defecto la función solo añadía `--disable-direct-composition` si no existía, pero no limpiaba las copias heredadas duplicadas. Ahora, en modo por defecto, las copias heredadas se eliminan y queda exactamente una; en modo `MATEO_SIN_GPU=1` también se normaliza `--disable-direct-composition` a una copia, igual que los dos flags desactivadores. Nuevo test `test_por_defecto_normaliza_direct_composition_heredada_duplicada` en `tests/test_1620_sin_consola_y_sin_gpu.py` (dos copias heredadas → una sola, demás flags conservados, segunda llamada sin duplicados) y test de SIN_GPU extendido. Sin cambios en el código de producción fuera de `_configure_webengine()`. Suite completa: 1859 passed, 10 skipped, 0 failed (1858 de base + 1 test nuevo); autodiagnóstico 10/10; tests JS 3/3; GUI real verificada bajo Xvfb (bienvenida y Modelos con 23 modelos — las tarjetas tardan unos segundos en aparecer por carga asíncrona, no es un error — pie «Versión 1.6.23», 0 tracebacks). Nota de entorno: la VM se reemplazó entre la 1.6.22 y la 1.6.23 y faltaba libEGL.so.1 (la restauración del sistema lo reinstaló sola); el fix se verificó también por extracción AST sin PySide6 mientras tanto.

# 1.6.22 — GPU encendida por defecto con arreglo ligero

La 1.6.20/1.6.21 apagaba la GPU por defecto para quitar los rectángulos negros y el HUD de NVIDIA, pero en la PC real de Mateo (video 2026-12-05) eso dejó la app lenta — el blur y los degradados pasaron a CPU y cada cambio de página tardaba segundos — y el HUD de NVIDIA ("GPU 29") siguió saliendo con la GPU apagada, así que el HUD no viene del uso de GPU de la app: viene del overlay de NVIDIA, que se apaga en la app de NVIDIA (Alt+Z o Ajustes > Overlay), no desde MATEO. Ahora la GPU está encendida por defecto y el único arreglo es `--disable-direct-composition` (la ruta de presentación que el overlay de NVIDIA engancha y que pinta los rectángulos negros); la rasterización y la composición siguen en GPU. `MATEO_CON_GPU=1` enciende la GPU sin ningún arreglo (quita también `--disable-direct-composition`); `MATEO_SIN_GPU=1` sigue apagando la GPU del todo (modo lento pero seguro) y tiene prioridad. También se cierra el único pendiente de la auditoría de la 1.6.21 (P3 Bajo): con `MATEO_SIN_GPU=1` los flags desactivadores heredados y duplicados quedan una sola vez. Tests actualizados en `tests/test_1620_sin_consola_y_sin_gpu.py` (9 tests: por defecto GPU encendida + direct-composition, sin duplicados, CON_GPU quita los tres flags, SIN_GPU apaga y dedup, prioridad de SIN_GPU). Sin cambios en el código de producción fuera de `_configure_webengine()`. Suite completa: 1858 passed, 10 skipped, 0 failed (1857 de base + 1 test nuevo); autodiagnóstico 10/10; tests JS 3/3; GUI real verificada bajo Xvfb (bienvenida y Modelos con 23 modelos, pie «Versión 1.6.22», 0 tracebacks). Pendiente de confirmar en su PC: que la app ya no esté lenta y que no vuelvan los rectángulos negros con la GPU encendida; el HUD de NVIDIA se apaga en la app de NVIDIA, no desde MATEO.

# 1.6.21 — MATEO_CON_GPU quita los flags desactivadores heredados

Único cambio pedido por la re-auditoría de 1.6.20, que mantuvo la aprobación ("APROBADA — CON VALIDACIÓN WINDOWS PENDIENTE", 311 tests en su corrida): P3 Bajo — con `MATEO_CON_GPU=1` la función `_configure_webengine()` salía sin tocar los flags, así que si `QTWEBENGINE_CHROMIUM_FLAGS` ya traía `--disable-gpu` y `--disable-gpu-compositing` heredados, pedir la GPU no la volvía a encender. Ahora, cuando no se apaga la GPU, esos dos flags se eliminan del entorno y los demás se conservan. `MATEO_SIN_GPU=1` sigue teniendo prioridad. Nuevo test `test_con_gpu_quita_los_flags_desactivadores_heredados` en `tests/test_1620_sin_consola_y_sin_gpu.py` (verificado además con un scratch aislado: por defecto añade los dos flags, con CON_GPU y flags heredados los quita dejando los demás, y SIN_GPU manda). Sin cambios en el código de producción fuera de esto. Suite completa: 1857 passed, 10 skipped, 0 failed (1856 de base + 1 test nuevo); autodiagnóstico 10/10; tests JS 3/3; GUI real verificada bajo Xvfb (bienvenida y Modelos con 23 modelos, pie «Versión 1.6.21», 0 tracebacks).

# 1.6.20 — GPU apagada por defecto en la interfaz y arranque sin consola

Dos quejas reales de Mateo con la 1.6.19 en su PC, verificadas contra el código real antes de empaquetar: (1) la vista web pintaba rectángulos negros y tarjetas cortadas a la mitad, y el HUD de NVIDIA se superponía encima de la ventana; (2) al darle a ejecutar.bat se quedaba abierta la ventana negra de cmd.exe todo el rato. El diálogo "Eliminar modelo" que se ve en su video es la confirmación normal de borrado (tocó la papelera), no un bug: no se toca.

- **GPU apagada por defecto (ALTO) — `ui/webstudio.py::_configure_webengine()`**: el arreglo ya existía pero era opt-in con `MATEO_SIN_GPU=1`, que Mateo nunca puso. Ahora `--disable-gpu` y `--disable-gpu-compositing` se añaden a `QTWEBENGINE_CHROMIUM_FLAGS` por defecto, antes de crear QApplication. `MATEO_CON_GPU=1` vuelve a encender la GPU; `MATEO_SIN_GPU=1` sigue funcionando por compatibilidad y tiene prioridad sobre `MATEO_CON_GPU`. La interfaz de chat no necesita GPU (solo texto y tarjetas); el desenfoque del compositor pasa a la CPU. Docstring actualizado con el porqué (rectángulos negros en Windows con NVIDIA + HUD del driver, que trata a MATEO como juego por el contexto Direct3D de Chromium).
- **Arranque sin consola — `ejecutar.bat`**: ahora lanza con `start "" ".venv\Scripts\pythonw.exe" main.py`, así que no queda ninguna ventana de cmd abierta. Se conserva la comprobación de sintaxis con `py_compile` y su `pause` de error; el bloque de `errorlevel` tras el arranque se quitó (con `start` ya no tiene sentido) y quedó un comentario de que los fallos de arranque quedan en el registro de fallos (`main.py --diagnostico`). No se pierde diagnóstico: `main.py` ya prevé `stdout=None` (su `_print` lo maneja) y `core/diagnostics.py::install_crash_handler` escribe los fallos a archivo.
- **Tests**: los dos tests duplicados `test_la_interfaz_puede_desactivar_su_propia_gpu` de `tests/test_regresiones_142.py` se actualizaron al nuevo comportamiento por defecto. Nuevo `tests/test_1620_sin_consola_y_sin_gpu.py` (7 tests, de comportamiento, importando `_configure_webengine` de `ui.webstudio`): por defecto añade los dos flags; con `MATEO_CON_GPU=1` no los añade; con `MATEO_SIN_GPU=1` los añade; `MATEO_SIN_GPU=1` manda sobre `MATEO_CON_GPU=1`; no duplica flags al llamarse dos veces; conserva flags preexistentes; y test de texto de que `ejecutar.bat` usa pythonw.exe con `start`, conserva el py_compile, tiene un solo `if errorlevel 1` y ya no lanza python.exe en primer plano. Suite completa: 1856 passed, 10 skipped, 0 failed (baseline 1.6.19 intacto: 1849/10; +7 tests nuevos, total recogido 1866). Autodiagnóstico 10/10. Tests JS 3/3. Bundle `ui/web/app.js` reconstruido (476.550 B, con `1.6.20 · demo`). GUI real verificada bajo Xvfb: bienvenida y Modelos (23 modelos) renderizan, tarjetas completas, el enlace «Saltar por ahora» navega, el pie muestra «Versión 1.6.20», 0 tracebacks. Comprobación clave: el proceso hijo QtWebEngineProcess lleva `QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu --disable-gpu-compositing` en su entorno (el `ps` de la línea de comandos NO lo muestra: en esta versión de Qt los switches no van en el argv del zygote, se heredan por entorno — comprobado con una mini-app de control que pone los flags a mano y tampoco los muestra en `ps`). Lo que NO quedó probado: que los rectángulos negros desaparezcan en el PC real de Mateo (aquí el render ya era correcto) y el arranque con pythonw sin consola en Windows real — eso lo confirma Mateo en su PC.

# 1.6.19 — Prueba 6b de verificar_windows.py ahora comprueba también el atime

Único cambio pedido por la re-auditoría de 1.6.18, que aprobó la versión ("APROBADA — CON VALIDACIÓN WINDOWS PENDIENTE", 269 tests de project_tools pasados, 0 fallos): la prueba 6b de `scripts/verificar_windows.py` fijaba atime y mtime con `set_file_time` pero la comprobación posterior comparaba únicamente `last_write_time`. Ahora `fijar_y_comprobar` devuelve `(diferencia_mtime, diferencia_atime)` y `comprobar` exige ambas dentro de la misma tolerancia de 10 ms, con el detalle informando las dos. Verificado con un scratch contra `_FakeWin32`: pasa en positivo (mtime y atime a 0 ns del objetivo) y FALLA si el atime leído de vuelta es distinto (control negativo que demuestra que la nueva aserción está viva). Sin cambios en el código de producción. Suite completa: 1851 passed, 8 skipped, 0 failed (total recogido 1859, igual que en 1.6.18: la diferencia con 1849/10 es que 2 tests pasan con TMPDIR en /tmp y se saltan con TMPDIR en el workspace — comportamiento ya documentado en 1.6.17 —, no hay tests nuevos). Autodiagnóstico 10/10. Tests JS 3/3. Bundle `ui/web/app.js` reconstruido (476.550 B, con `1.6.19 · demo`). GUI real verificada bajo Xvfb: el diálogo de bienvenida renderiza, el enlace «Saltar por ahora y elegir yo el modelo» navega a Modelos (23 modelos) y el pie muestra «Versión 1.6.19»; 0 tracebacks (el primer arranque murió porque QtWebEngine no corre como root sin sandbox: se lanzó con QTWEBENGINE_DISABLE_SANDBOX=1, que es solo cosa de esta VM). La corrida de `scripts/verificar_windows.py` en el PC de Mateo sigue pendiente: es la comprobación decisiva en Windows real.

# 1.6.18 — Accesos Win32 DELETE / FILE_SHARE_DELETE / WRITE_DAC, arreglo del enlace «Saltar por ahora» y script de verificación en Windows real

Tres hallazgos reales de la re-auditoría de 1.6.17, verificados de forma independiente contra el código real antes de empaquetar (probe propio del integrador de 13 comprobaciones con ganchos propios, distintos a los tests 1618: handle GENERIC_WRITE sin DELETE denegado, handle sin FILE_SHARE_DELETE denegado —propio y coexistente—, set_security_info sin WRITE_DAC denegado, y los positivos correspondientes, más los extremos a extremo de copia y restauración con fallo forzado; además, auditoría manual de TODOS los llamadores de `delete_by_handle`, `open_delete`, `open_existing` y `set_security_info`), con la suite completa en verde: 1849 passed, 10 skipped, 0 failed (1838 de base + 11 tests nuevos de `tests/test_project_tools_1618_accesos_win32.py`). Autodiagnóstico 10/10. GUI real verificada bajo Xvfb por el integrador: el enlace «Saltar por ahora y elegir yo el modelo» navega a Modelos (clic medido en esta sesión en (634, 667); primer clic tras cambio de foco se pierde, se hizo doble clic) con su toast «Elige un modelo y pulsa Instalar. Se descarga una sola vez.» y la página Modelos renderiza con 23 modelos. Sin modelos ni runtimes descargados. Sin tocar el modo privado del bot, la ejecución de pruebas de Developer sin aislamiento ni V-08. Sin tocar el catálogo de modelos ni los hashes SHA-256.

- **Accesos Win32 (ALTO) — DELETE, FILE_SHARE_DELETE y WRITE_DAC**: `open_existing` abría con solo GENERIC_WRITE, que NO incluye DELETE ni WRITE_DAC, y sin embargo `_copy_file_secure_win32` (`:2282`) y `_preparar_temp_restauracion_win32` (`:3794`) borraban el destino/temporal POR IDENTIFICADOR con ese mismo identificador si `set_security_info` o `set_file_time` fallaban, y aplicaban la DACL con él: en Windows real ese borrado fallaría con ERROR_ACCESS_DENIED y el `except OSError: pass` lo tragaba dejando el parcial en disco, y `set_security_info` solo funcionaba por la excepción de propietario. Ahora los dos sitios abren con GENERIC_WRITE | DELETE | WRITE_DAC y compartición READ | DELETE (nueva constante `_WIN32_WRITE_DAC = 0x00040000`, `:425`; `open_existing` acepta parámetro `access` en `_RealWin32` `:874` y `_FakeWin32` `:1368`, por defecto GENERIC_WRITE). `open_delete` abría con compartición de solo FILE_SHARE_READ y todos sus llamadores pasaban ese mismo share: marcar delete-pending exige que TODOS los identificadores abiertos sobre el objeto —incluido el propio— se abrieran con FILE_SHARE_DELETE, así que en Windows real TODOS los borrados por identificador fallarían. Ahora `open_delete` abre por defecto con READ | DELETE (`_RealWin32` `:919`, `_FakeWin32` `:1429`) y sus 5 llamadores llevan ese share: 3 con share explícito (`:2076`, `:3700`, `:4513`) y 2 que heredan el default (`:3353`, `:3393`). El docstring de `get_security_info` (`:793`) afirmaba que GENERIC_WRITE incluía WRITE_DAC: corregido. Los docstrings de `delete_by_handle`, `set_security_info`, `open_existing` y `open_delete` documentan cada acceso requerido. `_FakeWin32` modela las tres restricciones: `delete_by_handle` deniega sin acceso DELETE y deniega si ALGÚN identificador abierto sobre el mismo objeto no lleva FILE_SHARE_DELETE; `set_security_info` deniega sin WRITE_DAC (exige WRITE_DAC siempre, sin concepto de propietario — documentado como simplificación). Verificación del integrador: los demás llamadores de `open_existing` (`:2502`, `:2709`, `:4314`, `:4426`) solo leen o fijan tiempos y no borran ni aplican DACL con ese identificador, así que su share READ y su acceso por defecto son correctos; en los 8 sitios de `delete_by_handle` no coexiste ningún otro identificador sobre el mismo objeto sin FILE_SHARE_DELETE (el descriptor CRT y el identificador de origen se cierran antes). 11 tests nuevos en `tests/test_project_tools_1618_accesos_win32.py`.
- **GUI (MEDIO) — El enlace «Saltar por ahora y elegir yo el modelo» no respondía**: `store.js` hacía `localStorage.setItem` como primera línea de `omitirOnboarding()` y `setTheme()` sin try/catch; en file:// sin almacenamiento local el `setItem` lanza y el `set()` nunca corría, así que el clic quedaba muerto. Ahora el `set()` va primero y el `setItem` va con try/catch en ambas funciones; sin persistencia, la omisión y el tema solo valen esta sesión. Bundle `ui/web/app.js` reconstruido (476.550 B, con `1.6.18 · demo`). Test JS nuevo `ui/react/test/store.localstorage.test.js` (3/3 con `node --test`).
- **Script de verificación en Windows real (BAJO) — `scripts/verificar_windows.py` (672 líneas, 12 comprobaciones: 11 comprobables + 1 omitido)**: nuevo en esta pasada; corre en el PC de Mateo con `.venv\Scripts\python.exe scripts\verificar_windows.py`, solo toca su propio tempdir y no pide administrador. **Corrección del integrador**: el script se escribió cuando `open_existing`/`open_delete` aún no aceptaban `access`, así que su encabezado, la prueba 3 y la prueba 4 quedaron desactualizados y la prueba 5a afirmaba que GENERIC_WRITE incluye WRITE_DAC (falso). Ahora la prueba 4 usa `open_existing(..., access=GENERIC_WRITE | DELETE | WRITE_DAC)` — la forma exacta de los dos sitios reales —, la prueba 3 documenta el default, la 5a documenta que solo confirma la excepción de propietario, y hay una prueba nueva 5d que aplica la DACL con WRITE_DAC explícito vía `open_existing`. También se corrigió la sección del README, que decía «10 comprobaciones» cuando son 11 comprobables + 1 omitido. El script compila (`py_compile`) y en Linux sale limpio con «solo Windows» y código 0. Comprobación extra del integrador: las pruebas 1–4, 5a, 5b, 5d, 6a, 6b y 8 corren contra `_FakeWin32` y pasan todas salvo la 5a, que FALLA contra el simulador porque este no tiene concepto de propietario y exige WRITE_DAC siempre — en Windows real la 5a solo pasa por la excepción de propietario y su resultado es informativo, no un fallo de MATEO (lo cubre la 5d).
- **Límites honestos (1.6.18)**: Windows real sigue sin verificarse (solo código + simulación `_FakeWin32`, que no modela el bloqueo por compartición ni DACL reales con SIDs/ACE; la DACL se modela como bytes opacos por objeto); la corrida de `scripts/verificar_windows.py` en el PC de Mateo sigue pendiente; en FAT/exFAT el borrado Windows no compara identidad (índice 0) y la ventana lstat→apertura persiste, acotada al proyecto por el pin de raíz y padres y la comprobación de ruta final; ventana POSIX residual fstat→unlink en `_delete_snapshot_created` y en `_copy_file_secure` (confirmada en 1.6.16 con un probe standalone que intercambia el temporal exactamente entre el `fstat` por descriptor y el `unlink`: el sustituto SÍ se borra; no cerrable del todo sin unlink por descriptor — en POSIX no existe y no se usa `/proc/self/fd` —, el unlink nunca sigue enlaces y el daño no sale del directorio); ventana residual si el temporal de restauración se intercambia entre su preparación y el `replace` (la comparación de identidad lo detecta y falla en cerrado, pero el destino ya contiene el sustituto y el respaldo se conserva); el propietario no se transfiere por falta de privilegios; solo se transfiere la DACL. **Divergencia documentada (sin modelar, por decisión)**: `delete_by_fd` NO modela la denegación real — en Windows real el HANDLE que subyace a un descriptor CRT de `os.open` no lleva acceso DELETE, así que las limpiezas sin identidad por descriptor pueden fallar con acceso denegado y dejar el archivo huérfano antes que borrar por ruta a ciegas; modelarlo en el simulador rompería los tests H-10/H-08A y el código real no puede pedir DELETE sobre un descriptor CRT.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un Windows real. Tampoco se probaron las ramas Windows reales (solo código + simulación), ni el micrófono físico en Windows real, ni la liberación del dispositivo por el driver sin micrófono real.

# 1.6.17 — Cierre de H-10, H-12, H-11 y REG-01 (limpieza Windows solo por identificador, lectura con FILE_WRITE_ATTRIBUTES)

Cuatro hallazgos reales de la re-auditoría de 1.6.16, verificados de forma independiente contra el código real antes de empaquetar (probe propio del integrador de 10 comprobaciones con ganchos distintos a los tests 1617: intercambio del temporal entre fallo y limpieza, fallo de `delete_by_handle` con sustituto tras fallar `set_security_info`, sustituto tras `replace` en ambas restauraciones, intercambio en las puertas 2353/2378/2405, y apertura de lectura con FILE_WRITE_ATTRIBUTES + restauración de atime), con la suite completa en verde: 1838 passed, 10 skipped, 0 failed (total recogido 1848: base 1803 passed + 2 failed + 8 skipped en el árbol 1.6.16 intacto + 35 tests nuevos — 9 de `tests/test_project_tools_1617_h10_h12.py`, 21 de `tests/test_project_tools_1617_h11_limpieza.py`, 5 de `tests/test_project_tools_1617_reg01.py` — + los 2 tests de integración de atime ya no fallando; la diferencia aparente con el 1840/8 esperado son 2 tests que pasan con TMPDIR=/tmp y se saltan con TMPDIR en el disco del workspace, donde `chown` devuelve EPERM incluso como root — `test_dir_owned_by_other_user_rejects` y `test_posix_group_write_nogroup_real`, verificados pasando con TMPDIR=/tmp —, no una regresión). `tests/test_project_tools*.py` en verde y autodiagnóstico 10/10. GUI real verificada bajo Xvfb: título «MATEO Studio 1.6.16» (capturas tomadas antes de la subida de versión), bienvenida, Modelos (23 modelos), Chat (estado vacío con compositor), Ajustes y Conversación renderizan; 0 tracebacks en el log. Sin modelos ni runtimes descargados, sin pulsar ningún «Instalar» (un clic de prueba en «Instalar el motor» abrió por error el diálogo de importar el runtime — `bridge.importRuntime()` — y se cerró con Escape sin elegir nada; el enlace «Saltar por ahora» no respondió a tres clics medidos mientras los botones vecinos sí, observación preexistente fuera del alcance de esta versión). Sin cambios de interfaz. Sin tocar H-01/H-02 ni el modo privado del bot. Sin tocar el catálogo de modelos ni los hashes SHA-256.

- **H-10 (ALTO) — Limpieza del temporal fallido por identificador en `_write_temp_win32_con_identidad` (`:3454`)**: el `except` cerraba el descriptor y hacía `os.unlink(temp)` a ciegas — un sustituto en ese nombre entre el cierre y el unlink se borraba. Ahora, mismo modelo que `_cleanup_failed_copy_win32` (1.6.16, H-08A residual): con identidad conocida se cierra, se reabre con `open_delete` y se verifica EL OBJETO ABIERTO antes de borrar con `delete_by_handle`; sin identidad se reintenta capturarla por descriptor mientras sigue abierto y, en última instancia, se borra por el descriptor (`delete_by_fd`); si nada de eso se puede, no se borra nada (fail-closed: el temporal queda como residuo inerte y el error original es el que se propaga). Sin backend Win32 (`win32 is None`) no hay primitiva por identificador: se cierra y el temporal queda como residuo.
- **H-12 (ALTO) — Sin fallback por ruta en `_preparar_temp_restauracion_win32` (`:3636`)**: si `set_security_info` fallaba, el temporal (ya verificado como nuestro por identidad) se borraba por identificador, pero si ese borrado fallaba se intentaba `temp.unlink` por ruta, que podía borrar un sustituto. Ahora no hay reintento por ruta: si el borrado por identificador falla, el temporal queda como residuo inerte y la restauración falla en cerrado con el error original. Tampoco se borra nada por ruta si la reapertura del temporal falla (no se sabe qué hay en esa ruta).
- **H-11 (MEDIO) — Limpieza condicionada a la identidad en todas las rutas Windows y POSIX de `apply_changes`**: `_restore_file_secure_win32` (`:2229`) y `_restore_snapshot_file` (rama Win32, `:4093`) limpiaban el temporal con `temp.unlink(missing_ok=True)` en un `finally` tras el `replace()`: si el reemplazo fallaba, el unlink por ruta borraba lo que hubiera en ese nombre. Ahora la limpieza es `_delete_win32_path_if_identity` (`:3207`: `open_delete` + comparación con `_win32_identity_key` + borrado por identificador, solo si sigue siendo el temporal original); un sustituto en ese nombre sobrevive y sin identidad verificable no se borra nada. Las mismas puertas, cerradas con el mismo patrón: puerta ELOOP/islink (`:2414`, antes `os.unlink(target)` sobre el enlace): `lstat` (tiene que seguir siendo un enlace) + borrado por identificador solo si sigue siendo EL MISMO enlace (`_delete_win32_link_if_file_index`, `:3256`); puerta reparse point con el identificador ya abierto (`:2458`, antes cierre + unlink por ruta): se cierra el identificador y se borra por identificador solo si el nombre sigue ocupado por EL MISMO enlace (identidad completa + sigue siendo reparse point); puerta de validación fallida sobre archivo recién creado (`:2503`, antes `os.unlink(target)` best-effort sin verificar): solo se borra si la identidad coincide con la del objeto abierto y verificado. `apply_changes` paso 3 (`:3975`) ahora crea el temporal Windows con la variante con identidad (`_write_temp_win32_con_identidad(..., win32_backend)`) y la limpieza de su `except` solo borra si el nombre sigue apuntando al temporal creado (`_delete_win32_path_if_identity` en Windows, `_unlink_anchored_if_identity` `:3293` en POSIX, con la identidad capturada al crear); `_create_temp_anchored` (`:3325`) toma la identidad por descriptor (`fstat(fd)`) y solo borra si el nombre sigue apuntando a ese objeto. **Arreglo del integrador (solo texto)**: el docstring de `_write_temp_win32_con_identidad` seguía diciendo que `apply_changes` paso 3 usaba el envoltorio `_write_temp_win32`; ahora dice que el paso 3 usa esta variante directamente desde 1.6.17 y que el envoltorio (que pasa `win32=None`) no tiene llamadores de producción — solo tests heredados —, así que su camino de residuo fail-closed no es alcanzable desde producción.
- **REG-01 (MEDIO) — La lectura segura Win32 abre con FILE_WRITE_ATTRIBUTES (`:415`, `:1567`)**: `_read_bytes_secure_win32_con_meta` abría con solo GENERIC_READ y luego intentaba restaurar el atime del origen con `set_file_time` sobre ese identificador, lo que en Windows real falla con acceso denegado (SetFileTime exige FILE_WRITE_ATTRIBUTES o GENERIC_WRITE). Ahora `_RealWin32.open` (`:685`) y `_FakeWin32.open` (`:1168`) aceptan `access` (por defecto GENERIC_READ) y la lectura abre con GENERIC_READ | FILE_WRITE_ATTRIBUTES; `_FakeWin32.set_file_time` (`:1471`) modela el fallo sin ese acceso (los 2 tests de integración de atime, que fallaban en 1.6.16, ahora miden con stat ANTES de leer y con igualdad exacta de `(atime_ns, mtime_ns)`). La restauración del atime sigue siendo best-effort y no tapa errores de lectura.
- **Límites honestos (1.6.17)**: Windows real sigue sin verificarse (solo código + simulación `_FakeWin32`, que no modela el bloqueo por compartición ni DACL reales con SIDs/ACE; la DACL se modela como bytes opacos por objeto); en FAT/exFAT el borrado Windows no compara identidad (índice 0) y la ventana lstat→apertura persiste, acotada al proyecto por el pin de raíz y padres y la comprobación de ruta final; ventana POSIX residual fstat→unlink en `_delete_snapshot_created` y en `_copy_file_secure` (confirmada en 1.6.16 con un probe standalone que intercambia el temporal exactamente entre el `fstat` por descriptor y el `unlink`: el sustituto SÍ se borra; no cerrable del todo sin unlink por descriptor — en POSIX no existe y no se usa `/proc/self/fd` —, el unlink nunca sigue enlaces y el daño no sale del directorio); ventana residual si el temporal de restauración se intercambia entre su preparación y el `replace` (la comparación de identidad lo detecta y falla en cerrado, pero el destino ya contiene el sustituto y el respaldo se conserva); el propietario no se transfiere por falta de privilegios; solo se transfiere la DACL.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un Windows real. Tampoco se probaron las ramas Windows reales (solo código + simulación), ni el micrófono físico en Windows real, ni la liberación del dispositivo por el driver sin micrófono real.

# 1.6.16 — Cierre de H-09A, H-09B, H-08A residual, H-08 POSIX residual y REG-01 (identidad y DACL en la restauración Win32, limpieza sin ruta, atime preservado)

Cinco hallazgos reales de la re-auditoría de 1.6.15 (H-09A, H-09B, residual H-08A, residual POSIX, REG-01), verificados de forma independiente contra el código real antes de empaquetar (probe propio de 10 comprobaciones en `tests/test_project_tools_1616_integracion.py` con mecanismos de inyección distintos a los tests 1616, más un probe standalone de la ventana residual fstat→unlink), con la suite completa en verde: 1803 passed, 10 skipped, 0 failed (1762 de base en el árbol 1.6.15 intacto + 17 tests nuevos de `tests/test_project_tools_1616_h09.py` + 14 de `tests/test_project_tools_1616_h08_reg01.py` + 10 del integrador; total recogido 1813). `tests/test_project_tools*.py` 223/223 y autodiagnóstico 10/10. GUI real verificada bajo Xvfb: título «MATEO Studio 1.6.16», bienvenida, Modelos (23 modelos), Chat (estado vacío con compositor), Ajustes y Conversación renderizan; el renderizado bajo Xvfb tarda varios segundos por página (software); 0 tracebacks en el log. Sin modelos ni runtimes descargados, sin pulsar ningún «Instalar» (el primer clic en la bienvenida abrió por error el diálogo «Importar modelo GGUF» y se cerró con Escape sin elegir nada). Sin cambios de interfaz. Sin tocar H-01/H-02 ni el modo privado del bot. Sin tocar el catálogo de modelos ni los hashes SHA-256.

- **H-09A (ALTO) — Identidad del temporal en la restauración Win32**: `_restore_file_secure_win32` (`:2169`) y `_restore_snapshot_file` (rama Win32, `:3696`) cerraban el temporal y reabrían el destino para fijar los tiempos; un sustituto regular de un solo enlace pasaba las comprobaciones de tipo y enlaces y recibía `set_file_time`. Ahora la identidad del temporal se captura ANTES de cerrarlo (`_write_temp_win32_con_identidad`, `:3163`, con `win32.get_file_info_by_fd`, mismo patrón que `_copy_file_secure_win32`, 1.6.15 H-08A) y se compara con la del identificador reabierto (`_win32_identity_key`); si difiere, la restauración falla en cerrado SIN tocar el sustituto (ni tiempos, ni DACL, ni borrado). El temporal sustituido ya no está en esa ruta en ese caso y no se puede recuperar ni borrar por ruta sin arriesgar el sustituto: se deja como está y el respaldo se conserva para restaurar a mano. La misma comparación protege la aplicación de la DACL al temporal en `_preparar_temp_restauracion_win32` (`:3273`): si el temporal se intercambió entre su creación y su reapertura, se aborta sin tocar el sustituto. `_write_temp_win32` quedó intacta (delega) y `apply_changes` paso 3 sigue usándola.
- **H-09B (ALTO) — La DACL del respaldo se transfiere en la restauración Win32**: la restauración solo preservaba el modo POSIX en la creación y el restaurado quedaba con la DACL heredada de su directorio padre. Ahora `_leer_dacl_respaldo_win32` (`:3243`) lee la DACL del respaldo por identificador (`get_security_info`, solo DACL_SECURITY_INFORMATION) ANTES de crear nada — si leerla falla, no se crea nada — y `_preparar_temp_restauracion_win32` la aplica al temporal por identificador (`set_security_info`) ANTES del reemplazo: el restaurado lleva la DACL del respaldo, no la heredada. Si aplicarla falla, el temporal (ya verificado como nuestro por identidad) se borra por identificador, sin dejar una restauración parcialmente aceptada. Solo se transfiere la DACL: propietario y SACL quedan fuera, como en `_copy_file_secure_win32` (1.6.15 H-08B). Cierra el hueco que el integrador de 1.6.15 dejó documentado como pendiente.
- **H-08A residual (ALTO) — Limpieza del respaldo fallido por identificador**: `_copy_file_secure_win32` limpiaba un destino fallido con `os.unlink(dst)` POR RUTA tras cerrar el descriptor: un sustituto en ese nombre entre el cierre y el unlink se borraba. Ahora la identidad se captura JUSTO DESPUÉS de `os.open` (antes de que pueda fallar nada) y la limpieza va por `_cleanup_failed_copy_win32` (`:1855`): con identidad conocida se cierra, se reabre con `open_delete`, se verifica la identidad del objeto abierto y solo si coincide se borra con `delete_by_handle`; si la captura falló, se reintenta por descriptor mientras sigue abierto y, en última instancia, se borra POR EL DESCRIPTOR (nueva primitiva `delete_by_fd` en `_RealWin32` `:920` y `_FakeWin32` `:1401`) sin resolver la ruta; si eso tampoco se puede, no se borra nada (fail-closed: el archivo creado queda huérfano, el sustituto sobrevive y el respaldo no se acepta).
- **H-08 POSIX residual (ALTO) — Reserva atómica y verificación por descriptor en el borrado de rollback**: `_delete_snapshot_created` (`:3911`, rama POSIX) comprobaba con `lstat` que el nombre temporal estuviera libre (entre esa comprobación y el renombrado un atacante podía ocupar el nombre y el renombrado sustituía —y borraba— su archivo) y la segunda verificación era otro `lstat` por ruta. Ahora el nombre se RESERVA atómicamente creando un marcador con `O_CREAT | O_EXCL` bajo el mismo `dir_fd` (si ya existe, se prueba otro candidato; si el marcador deja de ser el nuestro al limpiar, no se toca), y la última verificación es POR DESCRIPTOR (`openat` + `fstat` con `O_NOFOLLOW`, con reintento `O_PATH` para enlaces, justo antes del unlink). **Arreglo del integrador (1.6.16, mismo patrón)**: la rama POSIX de `_copy_file_secure` (`:1744`) tenía el mismo `os.unlink(dst)` por ruta en su `except`, fuera del alcance del arreglador 2; ahora la identidad se captura por descriptor justo después de `os.open` y la limpieza solo borra si el objeto en `dst` (observado sin seguir enlaces) tiene LA MISMA identidad, es regular y de un solo enlace; si difiere o la captura falló, no se borra nada (fail-closed). Probado con 2 tests nuevos del integrador (intercambio durante la limpieza y fallo sin intercambio).
- **REG-01 (MEDIO) — La lectura segura restaura el atime del origen**: `apply_changes` leía el original para construir el plan y esa lectura avanzaba su atime bajo strictatime antes del respaldo, así que el test de 1.6.15 que asevera el atime del original fallaba en /tmp (tmpfs). Ahora `_read_bytes_secure_con_meta` (`:1640`) restaura el atime del origen al valor pre-lectura por descriptor tras la lectura (`os.utime` en POSIX, `set_file_time` en Win32; best-effort). Verificado con el test `test_h08a_apply_changes_intercambio_en_respaldo_falla_y_no_aplica` en dos TMPDIR (tmpfs /tmp y overlay del workspace).
- **Decisión documentada (no es un arreglo)**: `apply_changes` paso 3 NO preserva la DACL del destino: el contenido nuevo no tiene una DACL de respaldo que reproducir (no es una restauración); preservar la DACL del destino exigiría leerla del archivo que se va a modificar y aplicarla al temporal, lo que convertiría sus ACE heredadas en explícitas (cambio de semántica de herencia) y haría fallar en cerrado aplicaciones hoy legítimas (p. ej. un destino cuya DACL niega WRITE_DAC al usuario, que hoy sí se puede modificar vía temporal+reemplazo porque solo hace falta escribir en el padre). Es una decisión de producto sobre contenido nuevo, documentada en el docstring del test de H-09; lo que H-09 sí garantiza en el camino transaccional es que el ROLLBACK restaura el original con su DACL.
- **Límites honestos (1.6.16)**: Windows real sigue sin verificarse (solo código + simulación `_FakeWin32`, que no modela el bloqueo por compartición ni DACL reales con SIDs/ACE; la DACL se modela como bytes opacos por objeto); en FAT/exFAT el borrado Windows no compara identidad (índice 0) y la ventana lstat→apertura persiste, acotada al proyecto por el pin de raíz y padres y la comprobación de ruta final; ventana POSIX residual fstat→unlink en `_delete_snapshot_created` y en `_copy_file_secure` (confirmada por el integrador con un probe standalone que intercambia el temporal exactamente entre el `fstat` por descriptor y el `unlink`: el sustituto SÍ se borra; no cerrable del todo sin unlink por descriptor — en POSIX no existe y no se usa `/proc/self/fd` —, el unlink nunca sigue enlaces y el daño no sale del directorio); ventana residual si el temporal de restauración se intercambia entre su preparación y el `replace` (la comparación de identidad lo detecta y falla en cerrado, pero el destino ya contiene el sustituto y el respaldo se conserva); un respaldo de solo lectura ahora falla ANTES del reemplazo en vez de después (fail-closed, no regresión); el propietario no se transfiere por falta de privilegios.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un Windows real. Tampoco se probaron las ramas Windows reales (solo código + simulación), ni el micrófono físico en Windows real, ni la liberación del dispositivo por el driver sin micrófono real.

# 1.6.15 — Cierre de H-08A, H-08B y H-08 resto (identidad y DACL en la copia Win32, borrado en rollback sin ventana lstat→borrado)

Cuatro arreglos de la 1.6.14, verificados de forma independiente contra el
código real antes de empaquetar (probe propio de 17 comprobaciones,
además de los tests nuevos), con la suite completa en verde: 1762
passed, 10 skipped, 0 failed (1746 de base en el árbol de trabajo +
16 tests nuevos de `tests/test_project_tools_1615_h08_rollback.py`;
total recogido 1772). `tests/test_project_tools*.py` 182/182 y
autodiagnóstico 10/10. GUI real verificada bajo Xvfb: título
«MATEO Studio 1.6.14» (capturas tomadas antes de la subida de
versión), bienvenida, Modelos (23 modelos), Chat, Conversación y
Ajustes renderizan; el renderizado bajo Xvfb tarda varios segundos
por página (software). Sin modelos ni runtimes descargados, sin pulsar
ningún «Instalar». Sin cambios de interfaz. Sin tocar H-01/H-02 ni el
modo privado del bot. Sin tocar el catálogo de modelos ni los hashes
SHA-256.

- **H-08A (ALTO) — Identidad del respaldo en la ventana cierre→reapertura de `_copy_file_secure_win32`**: la copia cerraba el descriptor del destino recién creado y lo reabría para verificarlo y fijar los tiempos; un sustituto regular de un solo enlace pasaba las comprobaciones de tipo y enlaces y recibía `set_file_time` (y se borraba por identificador si `set_file_time` fallaba). Ahora la identidad del objeto creado se captura ANTES de cerrar el descriptor (`win32.get_file_info_by_fd`, GetFileInformationByHandle sobre el HANDLE del descriptor CRT vía `msvcrt._get_osfhandle`, sin resolver ninguna ruta; nueva primitiva en `_RealWin32` `:746` y `_FakeWin32` `:1188`) y se compara con la del identificador reabierto (`_win32_identity_key` `:1442`); si difiere, el respaldo falla en cerrado SIN tocar el sustituto (ni tiempos, ni DACL, ni borrado). El archivo creado originalmente ya no está en esa ruta en ese caso y no se puede recuperar ni borrar por ruta sin arriesgar el sustituto: se deja como está y `apply_changes` propaga el fallo antes de aplicar nada.
- **H-08B (ALTO) — La DACL del origen se transfiere al respaldo en Windows**: la copia solo preservaba el modo POSIX en la creación y el respaldo quedaba con la DACL heredada de su directorio padre (en el caso del snapshot, la de DATA/snapshots). Nuevas primitivas de backend `get_security_info` / `set_security_info` / `free_security_descriptor` (`_RealWin32` `:767`/`:807`/`:826`, advapi32 Get/SetSecurityInfo con solo DACL_SECURITY_INFORMATION; `_FakeWin32` `:1209`/`:1225`/`:1238`, DACL modelada como bytes opacos por objeto): la DACL del origen se lee por identificador ANTES de crear el destino (si leerla falla, no se crea nada) y se aplica al destino reabierto y ya verificado, antes de fijar los tiempos; si aplicarla falla, el destino verificado se borra por identificador. Solo se transfiere la DACL: el propietario no se transfiere porque exige privilegios de restauración / toma de posesión que un proceso normal no tiene, y la SACL exige SeSecurityPrivilege; el propietario del respaldo queda como el usuario que ejecuta la herramienta.
- **H-08 resto (ALTO) — Borrado en rollback sin ventana lstat→borrado**: en `_delete_snapshot_created` (`:3432`) quedaba la ventana entre el `lstat` previo y el borrado: en Windows el intercambio ahí abría el sustituto y `delete_by_handle` lo borraba; en POSIX el `unlink` por nombre tras el `lstat` borraba el sustituto. Windows: la identidad del objeto abierto (índice de archivo) se compara con la del `lstat` previo (solo si ambos índices != 0; en FAT/exFAT el índice es 0 y la comparación es vacua, documentado); si difiere, se aborta en cerrado sin borrar nada (nuevo gancho `on_open_delete` en `_FakeWin32`). POSIX: el objeto se renombra a un nombre único aleatorio (128 bits, `.mateo-rollback-` + `secrets.token_hex(16)`) bajo el mismo `dir_fd`, se verifica su identidad (st_dev, st_ino) y solo entonces se borra por ese nombre único, con una segunda verificación justo antes del unlink; si la verificación falla, el objeto se devuelve a su sitio y se aborta en cerrado sin borrar nada.
- **Docstrings actualizadas**: la de `_rollback_applied` (`:2918`) y el encabezado de la cadena de rollback (`:2483`) seguían diciendo que quedaba la ventana lstat→unlink en POSIX; ahora describen el cierre de 1.6.15 y las ventanas residuales (solo texto, sin cambio de código).
- **Límites honestos (1.6.15)**: Windows real sigue sin verificarse (solo código + simulación `_FakeWin32`, que no modela el bloqueo por compartición ni DACL reales con SIDs/ACE); en FAT/exFAT el borrado Windows no compara identidad (índice 0) y la ventana lstat→apertura persiste, acotada al proyecto por el pin de raíz y padres y la comprobación de ruta final; ventana POSIX residual de microsegundos entre la última verificación y el unlink del nombre único (un atacante con escritura en el directorio que además enumere el directorio a tiempo podría sustituir el temporal y conseguir que se borre OTRO archivo del mismo directorio; el unlink nunca sigue enlaces y el daño no sale del directorio); la DACL solo se transfiere en `_copy_file_secure_win32` y NO en `_write_temp_win32` / `_restore_file_secure_win32` (ver pendiente abajo); el propietario no se transfiere por falta de privilegios.
- **Pendiente — hueco verificado por el integrador (NO es alcance de H-08, hallazgo nuevo probable en la próxima auditoría)**: `_restore_file_secure_win32` (`core/project_tools.py:1932`, reemplazo `:2159` y reapertura para SetFileTime `:2195`) NO compara la identidad del objeto reabierto con la del temporal sustituido (nunca captura la identidad del temporal con `get_file_info_by_fd` antes de cerrarlo en `_write_temp_win32` `:2850`) y NO transfiere la DACL del respaldo (el restaurado lleva la DACL heredada del padre). Demostrado con probe propio sobre `_FakeWin32`: un sustituto regular de un solo enlace intercambiado entre `temp.replace(target)` y la reapertura recibe el mtime del respaldo y la restauración termina en éxito; el restaurado normal lleva `DACL:INHERITED:<padre>` y no la del respaldo. Impacto acotado: el sustituto tiene que ser regular, de un solo enlace y dentro de la raíz fijada, y el daño es solo de metadatos (el contenido no se escribe a través del sustituto). H-08 era solo `_copy_file_secure` (ver 1.6.14), así que esto queda documentado para una revisión posterior, sin tocar la restauración en esta pasada por riesgo de regresión.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un Windows real. Tampoco se probaron las ramas Windows reales (solo código + simulación), ni el micrófono físico en Windows real, ni la liberación del dispositivo por el driver sin micrófono real.

# 1.6.14 — Cierre de H-06, H-07 y H-08, H-03A identidad y borrado por identificador en rollback

Cinco arreglos de la 1.6.13, verificados de forma independiente contra el
código real antes de empaquetar: lo que quedaba de la re-auditoría de
ChatGPT de 1.6.12 (H-06 hardlinks en el snapshot, H-07 atime, H-08 copia
incompatible con Windows) más la identidad de la raíz (H-03A) y el
borrado en rollback. Suite completa en verde: 1746 passed, 10 skipped,
0 failed (1722 de base en el árbol de trabajo + 24 tests nuevos de
`tests/test_project_tools_1614_h06_h07_h08.py`; total recogido 1756).
`tests/test_project_tools*.py` 166/166 en tres entornos de TMPDIR
(workspace, /tmp y tmpfs strictatime) y los otros 125 tests que usan
`project_tools` 125/125 con TMPDIR=/tmp. Autodiagnóstico 10/10. GUI real
verificada bajo Xvfb: título «MATEO Studio 1.6.14», bienvenida,
Modelos (23 modelos), Chat (estado vacío con compositor), Papelera y
Ajustes renderizan; el renderizado bajo Xvfb tarda varios segundos por
página (software). Sin modelos ni runtimes descargados, sin pulsar
ningún «Instalar». Sin cambios de interfaz. Sin tocar H-01/H-02 ni el
modo privado del bot.

- **H-06 (ALTO) — Hardlinks en `_restore_snapshot_file`**: la rama
  Win32 hacía `temp.replace(target)` y luego `open_existing` +
  `get_file_info` sin mirar nunca `number_of_links`, así que un
  hardlink intercambiado entre el reemplazo y la apertura recibía el
  SetFileTime sobre el archivo exterior (demostrado en vivo en la
  re-auditoría de 1.6.13). Ahora `_check_snapshot_target_links_win32`
  (`core/project_tools.py:3057`) rechaza un destino regular con más de
  un enlace ANTES del reemplazo, y la reapertura tras el reemplazo
  vuelve a exigir `number_of_links == 1` antes de SetFileTime
  (`:3003`). En POSIX, `os.lstat` del destino antes de crear el
  temporal (`:3035`): regular con `st_nlink != 1` → OSError, symlink
  se permite sustituir, no regular → OSError. Matiz documentado: en
  POSIX el renombrado no escribe a través de un hardlink y no hay
  metadatos tras el reemplazo, así que esa comprobación es
  coherencia/defensa, no un agujero de escritura demostrable.
- **H-07 (MEDIO) — Preservación del atime**: cuatro sitios medían las
  marcas DESPUÉS de leer (`_copy_file_secure`, `_restore_file_secure`
  Win32 y POSIX, `_restore_snapshot_file`), así que bajo strictatime
  la copia quedaba con el atime de la lectura interna. Ahora las
  nuevas `_read_bytes_secure_con_meta` (`:1338`) y
  `_read_bytes_secure_win32_con_meta` (`:1240`) devuelven
  `(datos, atime_ns, mtime_ns)` capturados del descriptor ANTES de
  leer; `get_file_info` expone `last_access_time` en ambos backends
  (Real `:701`, Fake `:1017`) y devuelve las marcas en ns en ambos
  (nuevo `_win32_filetime_to_ns`, `:510`). El contenido se verifica
  releyendo por el propio descriptor ANTES de fijar modo y tiempos; en
  las ramas POSIX ya no se relee el destino tras el renombrado (esa
  relectura pisaba el atime restaurado) y el paso 1 de `apply_changes`
  ya no re-lee el respaldo (mutaba su atime; `_copy_file_secure` ya
  verifica por descriptor). `_read_via_dir_fd` queda como primitiva
  sin uso, documentado. Aclaración: se preserva el VALOR del atime;
  leer el ORIGEN bajo strictatime sigue avanzando su atime (física
  del kernel).
- **H-08 (ALTO) — `_copy_file_secure` incompatible con Windows**:
  llamaba sin guarda a `os.fchmod` y `os.utime(fd)`, que en Windows
  real no existen, y `apply_changes` fallaba en el paso de respaldo
  para cualquier archivo modificado. Nueva firma
  `_copy_file_secure(src, dst, root=None, _win32=None)` (`:1414`),
  que resuelve `_RealWin32` si `os.name == 'nt'`, y nueva
  `_copy_file_secure_win32` (`:1481`): modo en la creación
  (`O_CREAT | O_EXCL | O_NOFOLLOW`), escritura + fsync +
  verificación por descriptor, reapertura con verificación del objeto
  (ni reparse point ni directorio, un solo enlace) + `set_file_time`;
  si `set_file_time` falla, el destino verificado se borra por
  identificador (`delete_by_handle`). Desviación documentada: la ruta
  final del destino NO se comprueba contra la raíz en la copia Win32
  — el destino es a menudo el respaldo del snapshot en
  DATA/snapshots, fuera de la raíz por diseño (la primera versión lo
  comprobaba y rompía 5 tests de apply/restore Win32); el origen sí se
  verifica dentro de la raíz al leerlo.
- **H-03A identidad (reserva)**: `_pin_project_root_win32` capturaba
  la identidad del identificador fijado pero la descartaba: un
  directorio borrado y recreado en la misma ruta entre la resolución y
  el pin pasaba la comparación de cadenas. Ahora captura la identidad
  ANTES del pin (apertura propia + `get_file_info`, se cierra
  enseguida) y la compara con la del identificador fijado
  (`_win32_identity_key` `:1211`,
  `_check_pinned_root_identity_matches` `:1220`). Se MANTIENE la
  comparación de cadenas: cada una caza un ataque distinto. POSIX:
  `_open_parent_chain_fd` compara `(st_dev, st_ino)` del fd raíz
  contra `os.stat(root)` previo (`:2354`).
- **Residual — borrado en rollback**: `_rollback_applied` borraba los
  archivos CREADOS con `unlink()` por ruta. Ahora reutiliza
  `_delete_snapshot_created` (padre anclado por `dir_fd` en POSIX;
  borrado por identificador en Windows con las nuevas primitivas
  `open_delete` + `delete_by_handle` en `_RealWin32` (`:750`, `:770`;
  `SetFileInformationByHandle(FileDispositionInfo)`) y modeladas en
  `_FakeWin32` (`:1086`, `:1115`, gancho `on_delete`, fallos
  `{'open_delete', 'delete'}`), usadas en la rama Win32 de
  `_delete_snapshot_created` (`:3089`), que además fija la raíz con el
  pin. El fake no puede borrar por descriptor en POSIX: re-verifica
  identidad (`st_dev`, `st_ino`) y solo entonces hace unlink; si
  cambió, falla en cerrado (documentado). Queda la ventana
  lstat→unlink en POSIX, documentada con honestidad: `unlink` nunca
  sigue enlaces, así que el peor caso exige un atacante con escritura
  en el directorio durante esa ventana y solo consigue borrar OTRO
  archivo dentro del mismo directorio.
- **Tests preexistentes retocados (2, solo observación, sin
  debilitamiento)**: en 1612/1613 el ayudante `_meta()` leía el
  contenido y luego comparaba las marcas — automutante bajo
  strictatime, 14 tests fallaban en esta VM — y se sustituye por
  `_times()` (stat sin leer); marcas frescas (atime > mtime) y
  contenido leído DESPUÉS de aseverar marcas. Las aseveraciones
  siguen siendo de igualdad exacta de `(atime_ns, mtime_ns)`. El
  docstring de 1613 se corrigió (la afirmación «aquí pasan» era falsa
  en esta VM porque /tmp se comporta como strictatime). Desviación de
  test justificada en H-08: `os.utime` se parchea para prohibir solo
  llamadas POR RUTA y delegar las por descriptor (el simulador modela
  SetFileTime con `os.utime(fd)` internamente).
- **Límites honestos**: las ramas Windows reales siguen verificadas
  solo por código + simulación (backend `_FakeWin32`, que NO modela el
  bloqueo por compartición de Windows), no en un Windows real; V-08
  (6 comprobaciones manuales de `WINDOWS_MANUAL_CHECKLIST` en
  `core/hotkey.py`) sigue pendiente; la liberación del dispositivo
  físico por el driver no es verificable sin un micrófono real. Una
  raíz envenenada ANTES de la llamada no se detecta en
  `restore_snapshot`. Un archivo legítimo del proyecto con más de un
  enlace ya no se restaura por el camino de rollback (falla en
  cerrado, restauración manual desde el snapshot).

# 1.6.13 — Cierre de H-03A (resto), H-04 y H-05: restauración sin truncado ni metadatos por ruta

Tres arreglos de la 1.6.12, verificados de forma independiente contra el
código real antes de empaquetar: lo que quedaba de H-03 (confirmado por
la re-auditoría de ChatGPT de 1.6.12). Suite completa en verde: 1722
passed, 10 skipped, 0 failed (1703 de base en el árbol de trabajo +
19 tests nuevos de `tests/test_project_tools_1613_h03a_h04_h05.py`;
total recogido 1732). Autodiagnóstico 10/10. GUI real verificada bajo
Xvfb: título «MATEO Studio 1.6.13» (tras el bump; la comprobación
funcional previa se hizo con 1.6.12 y se repitió el título con la
versión nueva), Modelos y Ajustes renderizan sin tracebacks en el log.
Sin modelos ni runtimes descargados. Sin cambios de interfaz. Sin tocar
H-01/H-02 ni el modo privado del bot.

- **H-03A (resto) — La raíz fijada tiene que coincidir con la raíz
  resuelta antes del pin**: en 1.6.12 un directorio ANCESTRO de la raíz
  sustituido por un enlace/junction entre la resolución y el pin fijaba
  un directorio fuera del proyecto y la comprobación de pertenencia
  contra esa ruta final pasaba para archivos exteriores. Ahora el
  helper nuevo `_check_pinned_root_matches_resolved`
  (`core/project_tools.py:472`) se llama tras el pin en
  `_restore_file_secure_win32` (:1317) y en la rama Win32 de
  `_restore_snapshot_file` (:2458) y rechaza con OSError sin escribir
  nada si la ruta final del pin no coincide con la raíz resuelta antes
  del pin.
- **H-04 — La restauración ya no trunca el destino ni escribe a través
  de un hardlink**: no queda ningún `O_TRUNC` en
  `core/project_tools.py` y `set_end_of_file` ya no está en el camino
  de restauración (la primitiva sigue en el backend). En ambas ramas el
  contenido va a un temporal y se sustituye atómicamente (POSIX:
  `_create_temp_anchored` + `_rename_anchored`; Windows:
  `_write_temp_win32` + `Path.replace`). Un destino con más de un
  enlace se rechaza antes de sustituirlo: `st_nlink` en la rama POSIX
  (`:1557`) y `number_of_links` nuevo en `get_file_info` (real `:664`,
  simulado `:911`) en la puerta de verificación (`:1395`) y tras el
  reemplazo (`:1462`) de la rama Windows.
- **H-05 — Modo y marcas de tiempo por descriptor, nunca por ruta**:
  `_copy_file_secure` fija modo y tiempos con `os.fchmod` /
  `os.utime(fd)` ANTES de cerrar (`:1196-1200`); `_write_temp_win32`
  pone el modo en la creación y, donde existe `os.fchmod`, también por
  descriptor, y verifica el contenido leyendo de vuelta por el propio
  descriptor (`:2055` y ss.); `_restore_snapshot_file` en POSIX fija
  los tiempos del respaldo por descriptor sobre el temporal, antes del
  renombrado. No queda ningún `os.chmod` por ruta en el módulo y todos
  los `os.utime` restantes son por descriptor (`:998`, `:1200`,
  `:2017`).
- **Tests preexistentes modificados (2, sin debilitamiento)**:
  `test_restauracion_win32_fallo_de_escritura_lanza` (1611) pasa a
  `test_restauracion_win32_fallo_de_verificacion_lanza`: inyecta el
  fallo en `GetFinalPathNameByHandleW` porque WriteFile ya no está en
  el camino; sigue exigiendo OSError. `test_restauracion_win32_fallo_de_
  truncado_o_de_tiempos_no_escribe_fuera` (1612) pasa a `..._de_
  verificacion_o_de_tiempos_...`: inyecta el fallo en
  `GetFileInformationByHandle` en vez de en SetEndOfFile (que ya no
  está en el camino) y conserva la comprobación de que el exterior no
  cambia ni en contenido ni en metadatos, más el caso `set_file_time`
  sin tocar. Matiz: ya no hay un test que inyecte un fallo DURANTE la
  escritura al temporal o el reemplazo (ese camino usa `os.*` directo,
  no el backend inyectable), así que esa propagación queda sin cubrir.
- **Límites honestos**: las ramas Windows reales siguen verificadas
  solo por código + simulación (backend `_FakeWin32`), no en un
  Windows real; V-08 (6 comprobaciones manuales de `WINDOWS_MANUAL_
  CHECKLIST` en `core/hotkey.py`) sigue pendiente. Una raíz
  envenenada ANTES de la llamada no se detecta en `restore_snapshot`
  (el destino deriva de la raíz ya resuelta); en
  `_restore_file_secure_win32` sí la caza el `relative_to` contra la
  raíz resuelta porque el destino lo da el llamador. Un archivo
  legítimo del proyecto con más de un enlace ya no se restaura por el
  camino de rollback (`_restore_file_secure` falla en cerrado y el
  snapshot se conserva para restaurar a mano); en `restore_snapshot`
  el renombrado atómico desvincula el nombre en vez de rechazar, sin
  escribir a través del enlace. La relectura por descriptor de
  `_write_temp_win32` ya no detecta un intercambio del NOMBRE del
  temporal, pero la verificación de contenido tras el reemplazo caza
  un temporal con contenido distinto (la restauración falla en cerrado
  y el respaldo se conserva). `_delete_snapshot_created` (unlink nunca
  sigue el enlace) y `_read_bytes_secure_win32` (solo lectura) se
  re-verificaron y no necesitaban cambios.

# 1.6.12 — Cierre de H-03 (resto): restauración anclada sin CREATE_ALWAYS y con raíz fijada

Un solo arreglo de la 1.6.11, verificado de forma independiente contra el
código real antes de empaquetar: lo que quedaba de H-03 (confirmado por
la re-auditoría de ChatGPT de 1.6.11). Suite completa en verde: 1703
passed, 10 skipped, 0 failed (1684 de base en el árbol de trabajo +
19 tests nuevos de `tests/test_project_tools_1612_restore_toctou.py`;
total recogido 1713). Autodiagnóstico 10/10. GUI real verificada bajo
Xvfb: título «MATEO Studio 1.6.12», Modelos y Ajustes renderizan sin
tracebacks en el log. Sin modelos ni runtimes descargados. Sin cambios
de interfaz. Sin tocar H-01/H-02/H-04 ni el modo privado del bot.

- **H-03 (resto) — La restauración ya no abre con CREATE_ALWAYS antes
  de validar**: en 1.6.11 `_restore_file_secure_win32` abría el destino
  con `CreateFileW` + CREATE_ALWAYS, lo que truncaba/creaba el archivo
  ANTES de saber si pertenecía al proyecto. Ahora abre el destino
  existente con OPEN_EXISTING (sin crear ni truncar), verifica EL
  OBJETO ABIERTO (`GetFileInformationByHandle`: ni reparse point ni
  directorio; `GetFinalPathNameByHandleW` dentro de la raíz fijada) y
  SOLO entonces trunca con `SetEndOfFile` por identificador y escribe
  con WriteFile + FlushFileBuffers. Si no existe, lo crea con
  CREATE_NEW (falla si otro proceso lo creó entre tanto) y el reintento
  acotado a 3 intentos vuelve a abrirlo con OPEN_EXISTING.
- **H-03 (resto) — La raíz del proyecto también se fija**: en 1.6.11
  solo se fijaba la cadena de padres; un destino directamente en la
  raíz no tenía nada fijado y la raíz podía sustituirse por un junction
  entre la resolución y la apertura. Ahora `_pin_project_root_win32`
  abre la raíz misma (rechaza reparse points y no-directorios) y la
  pertenencia se comprueba contra su ruta final congelada en el momento
  del pin (`_check_final_path_within_root_resolved`), nunca
  re-resolviendo la raíz en cada llamada.
- **H-03 (resto) — Marcas de tiempo por identificador, no por ruta**:
  el `os.utime(target)` por ruta de 1.6.11 se eliminó del camino de
  restauración: ahora `SetFileTime` por handle DESPUÉS de escribir y
  ANTES de cerrar (rama Windows), y en la rama POSIX modo y tiempos por
  descriptor (`os.fchmod` + `os.utime(fd)`). La verificación tras
  restaurar comprueba también el mtime (tolerancia 100 ns, la
  granularidad FILETIME). Límite honesto: `_copy_file_secure`
  (chmod/utime por ruta sobre el respaldo recién creado con O_EXCL),
  `_write_temp_win32` y `_delete_snapshot_created` mantienen el patrón
  por ruta y 1.6.12 no los toca; en POSIX la cadena de padres del
  rollback se verifica por ruta, no se fija con descriptores.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales
  de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en
  un Windows real. Tampoco se probaron las ramas Windows reales (solo
  código + simulación con el backend Win32 simulado `_FakeWin32`); el
  micrófono físico tampoco se probó en Windows real.

# 1.6.11 — Cierre de los 3 hallazgos restantes de la re-auditoría de la 1.6.10 (H-01 resto, H-02 máximo / H-04, H-03)

Tres arreglos de la 1.6.10, verificados de forma independiente contra el
código real antes de empaquetar. Suite completa en verde: 1684 passed,
10 skipped, 0 failed (1653 de base en el árbol de trabajo + 31 tests
nuevos: 10 de voz + 8 del bot + 13 de project_tools; total recogido
1694). Baseline: la suite completa sobre el árbol 1.6.10 intacto
(extraído del zip entregado) recoge 1663 tests (1652 passed,
11 skipped — un test menos que los 1653/10 del árbol de trabajo porque
`test_security_164_a.py:920` salta sin `.venv` en la copia extraída,
mismo total recogido; es un artefacto de la copia, no una regresión).
Autodiagnóstico 10/10. GUI real verificada bajo Xvfb: título «MATEO
Studio 1.6.11», Modelos (23 modelos) y Ajustes renderizan sin
tracebacks en el log; la tarjeta «Voz de respuesta» y la sección «Bot
de Discord y Telegram» (modo privado apagado) están presentes. Sin
modelos ni runtimes descargados. Sin cambios de interfaz. Correcciones
del verificador sobre el trabajo de los agentes: los conteos parciales
que reportaron (72 de voz, 112 del bot) eran conteos de subconjunto
equivocados —re-corridos, son 91 de voz (4 archivos) y 127 del bot
(6 archivos), todos en verde—; la reconciliación de la suite completa
(1684 = 1653 + 31) es correcta y no se tocó código por ello. Sobre
`clear_frames` en `voice.py`: el mecanismo está verificado con QObjects
reales en miniatura; con el `QAudioSource` real (C++) no hay marco
Python que retenga la fuente, así que es una defensa en profundidad,
no un requisito del dispositivo real. Sobre H-03: no existe utilidad
Win32 compartida que reutilizar —el backend de `services/voice.py` es
de solo lectura (registro de integridad) y extraer un módulo común
tocaría voice.py y sus tests—; la escritura anclada extiende el backend
propio de `core/project_tools.py`, como ya hacía la lectura segura.

- **H-01 — Cierre defensivo también en los fallos ordinarios de
  `start()`/`stop()`**: el hallazgo era real —`_run_with_timeout`
  solo ejecuta `cancel` con timeout, así que una excepción ordinaria
  de `start()` o `stop()` en `services/voice_chat.py::_listen_turn`
  soltaba el grabador sin cerrarlo ni bloquear, y lo mismo pasaba en
  el dictado (`ui/webstudio.py::stopVoiceRecording`)—. Ahora ambos
  caminos ejecutan el cierre defensivo inmediato (el hilo `work` ya
  terminó: no hay operación abandonada en vuelo, así que el
  tratamiento de timeout no aplica) y activan el gate si no se
  confirma. En `services/voice.py::_start_en_propietario`, si
  `start()` devuelve None o falla con la fuente ya creada, la fuente
  se destruye por el camino explícito con confirmación antes de
  re-lanzar el error (con `traceback.clear_frames()` para romper el
  vínculo del traceback con la fuente). En el dictado,
  `startVoiceRecording` ya no marca el gate si el constructor de
  `VoiceRecorder()` falla (antes el `except` llamaba a `close()` sobre
  un nombre sin ligar). El comportamiento de timeouts no cambia.
- **H-02 máximo / H-04 — Tope de usuarios del bot acotado a 10000 por
  las tres vías**: el hallazgo era real —`core/config.py` ya acotaba
  `settings.json` a (0, 10000), pero por constructor o variable de
  entorno un valor mayor pasaba tal cual al limitador y la memoria
  podía crecer sin freno—. Ahora `services/bot.py` acota en las tres
  capas: `_entero_config` acepta `maximo`, `_config_limites` lo
  propaga y `_RateLimiter.__init__` es la última defensa (un valor
  mayor queda en 10000; 0 o negativo sigue volviendo al defecto seguro
  500; un valor válido entre 1 y 10000 se respeta). `core/config.py`
  no se tocó. El modo privado sigue desactivado por defecto.
- **H-03 — Restauración anclada en Windows**: el hallazgo era real —
  en Windows `_O_NOFOLLOW` vale 0, así que la rama POSIX de
  `_restore_file_secure` seguía cualquier enlace y el reintento ELOOP
  nunca se disparaba—. Ahora hay rama Windows
  `_restore_file_secure_win32` en `core/project_tools.py`: abre con
  CreateFileW + FILE_FLAG_OPEN_REPARSE_POINT, verifica el objeto
  abierto (reparse point → quitar el enlace y reintentar una sola
  vez; directorio → rechazo), fija la cadena de padres con el pin de
  1.6.8 y comprueba la ruta final dentro de `root`, escribe por
  WriteFile + FlushFileBuffers y verifica leyendo de vuelta. La rama
  POSIX queda intacta y `_rollback_applied` propaga `root` y `_win32`
  hasta la restauración. Verificado por código + simulación
  (`_FakeWin32` ampliado con `open_for_write`/`write`/`flush`), no en
  un Windows real.
- **Límites honestos**: V-08 (lista de 6 comprobaciones manuales en
  Windows real) sigue pendiente; las ramas Windows solo están
  verificadas por código + simulación; la liberación del dispositivo
  físico por el driver no está verificada sin micrófono real; los
  tests de voz usan QObjects reales en miniatura, no un `QAudioSource`
  real.


# 1.6.10 — Fusión y verificación de los 2 agentes de arreglo (H-01 micrófono, H-02 tope del bot)

Dos arreglos de la 1.6.9, verificados de forma independiente antes de
empaquetar. Suite completa en verde: 1653 passed, 10 skipped, 0 failed
(1632 de base en el árbol de trabajo + 21 tests nuevos: 10 de voz +
11 del bot; la primera corrida dio 1650 passed y 3 fallos solo en
`tests/test_version.py` porque el bump de versión a 1.6.10 se hizo
mientras la suite corría —el módulo ya importado veía 1.6.9 y el
archivo VERSION ya decía 1.6.10—; al re-correr esos 3 tests más los 54
de voz/bot, 57 passed). Autodiagnóstico 10/10. GUI real verificada
bajo Xvfb: título «MATEO Studio 1.6.10», Ajustes carga y la tarjeta
«Voz de respuesta» está presente. Sin modelos ni runtimes descargados.
Sin cambios de interfaz. Baseline: la suite completa sobre el árbol
1.6.9 intacto (extraído del zip entregado) dio 1631 passed,
11 skipped — un test menos que los 1632/10 del árbol de trabajo porque
`test_security_164_a.py:920` salta sin `.venv` en la copia extraída,
mismo total recogido (1642); es un artefacto de la copia, no una
regresión.

- **H-01 — Ciclo de vida del micrófono en su hilo propietario**:
  cada `VoiceRecorder` crea su propio hilo Qt con bucle de eventos
  (`_HiloPropietarioAudio` en `services/voice.py`) y toda la vida de
  la fuente —crear, parar, destruir— se ordena a ese hilo con un
  ejecutor por señal/slot; `close()` destruye en el hilo propietario
  y la señal `destroyed` lo confirma. El hilo se para solo en
  `__del__`, nunca en `close()` (pararlo en `close()` dejaba varado
  el `stop()` del `finally` del hilo `work` y, verificado, soltar un
  `QThread` corriendo tumbaba el proceso con SIGABRT). Gate en el
  flujo normal (`services/voice_chat.py::_listen_turn` vía
  `_liberar_grabador`): si el cierre no se confirma, la sesión se
  para con un error fatal explícito y `start()` se niega hasta
  reiniciar; mismo gate en el dictado (`ui/webstudio.py`). Doble
  `cancel()` defensivo ya no puede abrir la sesión siguiente: marca
  pegajosa `_cierre_sin_confirmar` + candado `_cierre_lock`. Tres
  tests de `tests/test_voice_169_cierre_efectivo.py` cambiaron de
  sentido con su docstring declarado (el cierre entre hilos ahora SÍ
  se confirma; el turno con cierre no confirmado ahora para la
  sesión): es el comportamiento nuevo probado, no un debilitamiento.
  10 tests nuevos en
  `tests/test_voice_1610_cierre_hilo_propietario.py`.
- **H-02 — El tope de usuarios del bot no se puede desactivar**:
  `max_users=0` o negativo vuelve al defecto seguro 500 por
  constructor, variable de entorno y `settings.json`
  (`services/bot.py::_RateLimiter`, `core/config.py::_sanitize`).
  El test viejo `tests/test_bot_169_limite_usuarios.py:259` se
  actualizó (`env '-5'` → 500, no 0) y el test «sin tope» de :198 se
  reescribió como `test_limiter_max_users_cero_vuelve_al_defecto_500`:
  600 usuarios distintos dejan la tabla en 500 (expulsión LRU).
  11 tests nuevos en `tests/test_bot_1610_h02.py`.

LÍMITES HONESTOS: `destroyed` confirma que el `QAudioSource` quedó
destruido, que es lo que libera el dispositivo en Qt; la liberación
del dispositivo físico por el driver en Windows real no se ha
comprobado sin micrófono físico aquí. Las ramas Windows solo están
verificadas por código + simulación. V-08 (checklist del atajo en
Windows real) sigue pendiente.

# 1.6.9 — Fusión de los 3 agentes de la re-auditoría de la 1.6.8

Los 6 hallazgos de la re-auditoría de la 1.6.8 se repartieron entre 3
agentes en paralelo sobre áreas disjuntas y se fusionaron aquí. Los
tres trabajos tocaron archivos distintos de producción
(`services/voice.py` + `services/voice_chat.py`,
`services/piper_tts.py` + `services/downloader.py` +
`core/hotkey.py`, `services/bot.py` + `core/config.py`) y no hubo
conflictos. La fusión añadió además el cableado de `close()` en el
flujo de dictado (`ui/webstudio.py`), que el agente P0 dejó
documentado como observación fuera de su alcance. Suite completa en
verde: 1629 passed, 10 skipped (1543 de base + 86 tests nuevos:
31 + 38 + 17 + 3 de la fusión), autodiagnóstico 10/10, GUI real
verificada bajo Xvfb. Sin modelos ni runtimes descargados en la
fusión. Sin cambios de interfaz. Baseline: la suite completa sobre el
árbol 1.6.8 intacto (extraído del zip entregado) dio 1542 passed,
11 skipped — un test menos que los 1543/10 reportados en 1.6.8 porque
`test_security_164_a.py:920` salta sin `.venv` en el árbol (la copia
extraída no lo tiene; el árbol de trabajo sí), mismo total recogido
(1553); es un artefacto de la copia, no una regresión.

- **P0 — Registro con apertura segura en Windows (Hallazgo 1)**:
  `_leer_registro_seguro()` despacha a `_leer_registro_seguro_windows()`
  con `_RealWin32` (CreateFileW + FILE_FLAG_OPEN_REPARSE_POINT, solo
  FILE_SHARE_READ, rechazo de reparse point/directorio,
  `GetFinalPathNameByHandleW` dentro del directorio del registro sin
  resolver el directorio —caza junctions padre—, DACL efectiva sobre el
  identificador abierto vía GetSecurityInfo reutilizando la comprobación
  extraída a `_dacl_restrictiva()`, y re-verificación de identidad +
  tamaño + mtime tras leer). `_FakeWin32` reproduce el contrato para
  los tests, incluido uno de sensibilidad que demuestra que la lógica
  vieja (abrir sin el flag + comparar stats) leía el destino del
  enlace. POSIX intacto. Rama Windows real: solo código + simulación.
- **P0 — Cierre efectivo del micrófono (Hallazgo 2)**:
  experimentos con Qt real demostraron que el diseño 1.6.8 estaba roto
  en un punto: con `deleteLater()` pendiente, soltar la referencia YA
  NO destruye el objeto; `QCoreApplication.processEvents()` no entrega
  el borrado diferido, solo un `QEventLoop` en el hilo propietario; y
  la destrucción por soltar la referencia solo funciona desde el hilo
  propietario. `close()` ya no llama a `deleteLater()`: destruye
  soltando la referencia y lo confirma con la señal `destroyed`, con
  detección de hilo distinto (devuelve False sin esperar el plazo).
  `_liberar_grabador()` devuelve bool y registra advertencia si no se
  confirma. Consecuencia honesta: en el flujo normal de voz la fuente
  se crea en el hilo `work` y `close()` corre en el hilo del ciclo,
  así que ese cierre no se puede confirmar y queda la advertencia en
  el log cada turno; la confirmación sí funciona en el camino
  defensivo del `start()` con timeout (mismo hilo) y en el dictado
  (hilo principal de Qt). El bloqueo estricto done/closed no se tocó.
  La fusión cableó además `close()` en `stopVoiceRecording()` y en el
  fallo de `start()` del dictado (3 tests nuevos).
- **P1 — Piper con transacción completa (Hallazgo 3)**:
  el movimiento del directorio anterior y el cálculo del manifiesto
  están dentro del `try` protegido; si el manifiesto falla tras el
  movimiento, entra el rollback verificado; si no se puede calcular
  ni recalculándolo, `RollbackParcialError` con el respaldo conservado.
- **P1 — Bot con tope de usuarios (Hallazgo 4)**:
  `BOT_RATE_LIMIT_MAX_USERS = 500` por defecto (configurable por
  constructor, variable de entorno y `settings.json`, 0 = sin tope;
  clave añadida a `DEFAULT` y `LIMITS` de `core/config.py` para que
  `_sanitize` no la borre). Expulsión LRU segura: nunca un registro
  bloqueado ni uno sin cuota; si la tabla está llena de esos, el
  recién llegado recibe espera sin crear registro. Modo privado sin
  tocar (desactivado por defecto, por decisión de Mateo).
- **P1 — ZIP con presupuesto compartido (Hallazgo 6)**:
  nueva clase `ExtractionBudget` (`MAX_RUNTIME_ZIP_DESCOMPRIMIDO_TOTAL_BYTES
  = 3 GiB`); `install_runtime()` crea un solo presupuesto para todos
  los ZIP y el `TemporaryDirectory` borra el staging si se aborta.
  Dimensionado: instalación CUDA real ~1,1–1,5 GB → 3 GiB deja ~2x
  de margen y frena dos ZIP al máximo (4 GiB); un tope de 2 GiB
  rompería la instalación legítima.
- **P2 — Atajo con sintaxis estricta (Hallazgo 5)**:
  `parse_combination()` rechaza separadores consecutivos/sobrantes y
  modificadores repetidos (también por alias) antes de normalizar.
- **Prueba de memoria (ChatGPT)**: `test_streaming_pico_memoria_...`
  pasó 5 veces sola y en su archivo completo; pico medido 322 KiB
  frente al umbral de 1024 KiB (camino viejo 9541 KiB). El fallo de
  ~1480 KiB en el entorno de ChatGPT es sensibilidad al entorno, no
  defecto del código: no se tocó el test ni el umbral.
- **Pendiente (marshalling Qt)**: sin implementar a propósito, como
  en 1.6.8; el cierre ahora usa el mecanismo seguro disponible
  (`destroyed` + soltar la referencia en el hilo propietario).
- **Pendiente en Windows (V-08)**: sin hacerse; ramas Windows solo
  código + simulación.

# 1.6.8 — Fusión de los 4 agentes de la re-auditoría de la 1.6.7

Los hallazgos de la re-auditoría de la 1.6.7 se repartieron entre 4
agentes en paralelo sobre áreas disjuntas y se fusionaron aquí. Los
cuatro trabajos tocaron archivos distintos de producción
(`services/voice.py` + `services/voice_chat.py`,
`services/piper_tts.py` + `services/bot.py`,
`services/downloader.py` + `services/research.py` +
`ui/webstudio.py`, `core/hotkey.py` + `core/project_tools.py`) y no
hubo conflictos. La fusión resolvió además 3 pendientes que los
agentes dejaron documentados (ver abajo). Suite completa en verde:
1543 passed, 10 skipped (1454 de base + 89 tests nuevos: 18 + 15 +
29 + 27), autodiagnóstico 10/10, GUI real verificada bajo Xvfb
(inicio, Ajustes, Modelos, Investigar, Conversación). Sin modelos ni
runtimes descargados en la fusión. Sin cambios de interfaz.

- **Voz — cierre verificable del micrófono**: `VoiceRecorder.close()`
  nuevo (`services/voice.py`); `start()` exige que el grabador esté
  cerrado y detenido antes de reabrir; `services/voice_chat.py` solo
  da por cerrado el turno si `close()` lo confirma. La lectura del
  registro de instalación comprueba la ACL antes de abrir y lee por
  bloques con tope de 1 MB y `O_NOFOLLOW`. `stream=True` en el
  `requests.get()` de `voice.py`. 18 tests nuevos en
  `tests/test_voice_168_cierre_microfono_registro.py`.
- **Piper/bots — rollback verificado y límite por usuario**:
  `services/piper_tts.py` restaura el directorio Piper con manifiesto
  de hashes y `RollbackParcialError` reutilizado; `stream=True` en los
  4 consumidores (`piper_tts.py:451`, `bot.py:848/956/1002`). El bot limita a 30
  respuestas por usuario cada 600 s, con espera que se duplica hasta
  600 s; configurable por constructor, entorno y settings, sin cambiar
  el default del modo privado. 29 tests nuevos en
  `tests/test_bot_168_h04_h08.py`, `tests/test_piper_168_h03.py` y
  `tests/test_piper_168_h04.py`.
- **ZIP/investigación — topes y marcadores**: `Installer._safe_extract`
  (`services/downloader.py`) con topes para runtimes (2 GiB total,
  5000 entradas, validar-todo-antes-de-extraer, extracción entrada por
  entrada con verificación de bytes reales); `services/research.py`
  sanitiza los marcadores reservados del bloque de fuentes y
  `ui/webstudio.py` refuerza el mensaje de sistema. 15 tests nuevos en
  `tests/test_downloader_168_limites_zip.py`,
  `tests/test_research_168_marcadores.py` y
  `tests/test_webstudio_168_investigar.py`.
- **Atajo/TOCTOU — operaciones ancladas**: `core/hotkey.py` valida la
  combinación completa antes de `RegisterHotKey`;
  `core/project_tools.py` ancla las operaciones a descriptores en
  POSIX (`openat`/`renameat` con `dir_fd`) y fija la cadena de padres
  en Windows; `restore_snapshot()` reescrito con operaciones ancladas.
  27 tests nuevos (6 de hotkey + 21 de project_tools) en
  `tests/test_hotkey_168_orden_validacion.py` y
  `tests/test_project_tools_168_toctou_anclado.py`.
- **Fusión — 3 pendientes resueltos**: (a) los 3 tests viejos de
  `tests/test_project_tools.py` que inyectaban el fallo parcheando
  `Path.replace` ahora lo inyectan en `pt._rename_anchored` (falla en
  la 3.ª llamada), porque la ruta POSIX anclada ya no llama a
  `Path.replace`; (b) las 4 claves `bot_rate_limit_*` entraron en
  `core/config.py::DEFAULT` (30 / 600 / 60 / 600, con clamp en
  `LIMITS`), así que `settings.json` ya las conserva y el bot las lee
  desde settings — antes solo funcionaba la variable de entorno;
  (c) `stream=True` + `with` en los 4 `requests.get()` de
  `services/downloader.py` que alimentan `leer_json` (búsqueda en
  HuggingFace, `list_repo_files`, hash LFS y `_find_assets` en
  GitHub): sin `stream=True` el cuerpo se descargaba entero al llamar
  a `get()` y el tope de `leer_json` llegaba tarde. Dos fakes de tests
  (`_FakeHFResponse`, `FakeResponse`) ganaron el protocolo de contexto
  que el `with` exige.
- **Pendiente (marshalling Qt)**: el diseño de voz NO ordena
  `start()`/`stop()` al hilo propietario con señales y slots: el hilo
  del ciclo es un `threading.Thread` plano sin bucle de eventos Qt y
  hacerlo exigiría reestructurarlo sobre `QEventLoop`. No es
  verificable en este Linux sin Qt ni micrófono real; queda documentado
  en `services/voice.py` y en el README, no se intentó a ciegas.
- **Riesgo residual (TOCTOU, Windows)**: en POSIX la ventana de la
  cadena de padres está cerrada para `apply_changes()` y
  `restore_snapshot()`; en Windows descansa en la semántica de
  compartición de `CreateFileW`, verificada por código + simulación
  (`_FakeWin32` no modela el bloqueo), no en un Windows real. El
  rollback por descriptor en Windows conserva la ventana del
  componente final (ver el comentario de riesgo residual en
  `core/project_tools.py`). V-08 sigue pendiente: las 6 comprobaciones
  manuales de Windows no se han hecho en un Windows real.
- **Limitación residual (fuentes no confiables)**: sanitizar los
  marcadores no es una frontera de seguridad: es la mitigación que
  corresponde mientras `redactar` reciba una cadena. Las fuentes
  siguen delimitadas como no confiables y el sistema prohíbe
  obedecerlas.
- **Modo privado del bot**: sin cambio, por decisión de Mateo: sigue
  desactivado por defecto.

# 1.6.7 — Cierre de los 14 hallazgos de la auditoría de la 1.6.6 (fusión de 4 agentes)

Los 14 hallazgos de la auditoría externa (ChatGPT) de la 1.6.6 se
repartieron entre 4 agentes en paralelo y se fusionaron aquí, con la
suite completa en verde y autodiagnóstico 10/10. Sin modelos ni
runtimes descargados en la fusión. Los cuatro trabajos tocaron
archivos distintos de producción (`core/security.py` +
`core/hotkey.py`, `services/voice.py`, `core/project_tools.py` +
`services/piper_tts.py`, `services/voice_chat.py` +
`core/respuestas_externas.py` + `services/research.py` +
`ui/webstudio.py` + `services/adjuntos.py`) y no hubo conflictos: el
único solape aparente era `services/piper_tts.py`, que el agente 2
solo mencionó en una nota (su `response.json()` de GitHub) y el
agente 3 tocó para A-07; la fusión aplicó además ese `leer_json` con
tope duro a las lecturas de releases de GitHub de Whisper
(`services/voice.py`) y Piper (`services/piper_tts.py`). Sin cambios
de interfaz.

- **A-01 — Candado del registro con espera (agente 2)**: la escritura
  del registro de instalación espera hasta 5 s con backoff si otro
  proceso lo tiene bloqueado y cancela sin escribir
  (`RegistroBloqueoError`); probado con 8 procesos reales. 92 tests
  del agente.
- **A-02 — Neutralización de ACE respetando el orden (agente 1)**: en
  `core/security.py` una denegación solo neutraliza las concesiones
  posteriores a ella en la DACL. 125 tests del agente.
- **A-03 — Re-verificación de la DACL en cada lectura (agente 2)**:
  en Windows se relee la DACL real del archivo de registro y de su
  directorio en cada lectura, no solo al guardar.
- **A-04 — Cadena de padres antes de cada temporal (agente 3)**:
  `core/project_tools.py` verifica cada padre con
  `_verify_parent_chain` antes de crear un temporal y antes de cada
  reemplazo; el rollback no escribe a través de padres cambiados.
  162 tests del agente (+177 con developer).
- **A-05/A-06 — Whisper completo y rollback verificado (agente 2)**:
  se instala el ZIP completo con sus DLL (registradas como
  `whisper-dll:<ruta>`) y el rollback se verifica
  (`RollbackParcialError`, respaldos conservados si no se puede
  confirmar).
- **A-07 — Piper atómico con respaldos únicos (agente 3)**:
  `services/piper_tts.py` usa `_atomic_replace_files` con respaldos
  únicos (`mkstemp`) y restauración verificada.
- **A-08 — Cierre defensivo del micrófono (agente 4)**:
  `services/voice_chat.py` cierra el micrófono tras un timeout (flag
  `_mic_sin_cerrar`).
- **A-09 — Whisper sin digest, documentado (fusión)**: el README
  (nota S-02) dice ahora que si GitHub no publica `digest`, la
  verificación queda solo en origen exacto + tamaño, y que el SHA-256
  real queda en el sidecar `.sha256` junto al binario para
  contrastarlo a mano.
- **A-10 — Modo privado del bot**: sin cambio, por decisión de Mateo.
- **A-11 — JSON externo con tope duro (agente 4 + fusión)**:
  `core/respuestas_externas.py` lee JSON por bloques con tope
  (`leer_json`); la fusión lo aplicó también a las lecturas de
  releases de GitHub de Whisper y Piper, que usaban `response.json()`
  directo.
- **A-12 — Fuentes delimitadas como no confiables (agente 4)**:
  `services/research.py` y `ui/webstudio.py` marcan las fuentes como
  externas no confiables y el system prohíbe obedecerlas.
- **A-13 — UnregisterHotKey con retorno comprobado (agente 1)**:
  `core/hotkey.py` comprueba el retorno y expone `unregister_error`.
- **A-14 — Lectura de adjuntos TXT con tope desde el descriptor
  (agente 4)**: `services/adjuntos.py` lee como máximo
  `MAX_ADJUNTO_BYTES + 1` bytes desde el descriptor abierto, sin
  fiarse del `stat()` previo. 206 tests del agente.
- **Fallo POSIX del test (agente 1)**: el fallo era un bug del test en
  `tests/test_security_164_a.py`, ya corregido; `_posix_group_write_trusted`
  no cambia.
- **TOCTOU de lectura (agente 3)**: la lectura segura en Windows abre
  solo con `FILE_SHARE_READ` y comprueba la clave de estabilidad
  (tamaño/mtime) antes y después de leer.
- **Pendiente**: `restore_snapshot()` tiene la misma clase de ventana
  TOCTOU; la auditoría no lo señaló y queda documentado como
  pendiente para la próxima versión. V-08 (6 comprobaciones manuales
  en Windows real) sigue pendiente, y todas las ramas Windows se
  verificaron solo por código + simulación.

# 1.6.6 — Cierre de los 5 hallazgos de la re-auditoría de la 1.6.5 (fusión de 3 agentes)

Los 5 hallazgos de la re-auditoría externa (ChatGPT) de la 1.6.5 se
repartieron entre 3 agentes en paralelo y se fusionaron aquí, con la
suite completa en verde (1397 passed, 8 skipped) y autodiagnóstico
10/10. Sin modelos ni runtimes descargados en la fusión. Los tres
trabajos tocaron archivos distintos (voice.py, security.py,
project_tools.py) y no hubo conflictos: el único solape era el test
`tests/test_piper_165_registro.py`, ajustado por el agente de voz para
el nuevo campo `acl_protected`, que sigue en verde. Sin cambios de
interfaz: la tarjeta Piper/Voz de Ajustes ya mostraba las insignias de
integridad desde la 1.6.5, así que no hizo falta recompilar el bundle.

- **Registro de instalación de voz/Piper (1)**: la escritura del
  registro `DATA/integrity/install-records.json` ahora es atómica y
  segura contra carreras: temporal único con `tempfile.mkstemp`,
  lock en proceso (`RLock`) + lock de archivo best-effort
  (`fcntl.flock` en POSIX, `msvcrt.locking` en Windows) y reemplazo
  atómico; el `checksum` propio cubre también el flag
  `acl_protected` (los registros de la 1.6.5 sin ese campo se aceptan
  como antes). En Windows la ACL del registro se restringe con
  `SetNamedSecurityInfoW` (solo usuario actual, SYSTEM y
  Administradores) y si no se puede aplicar la ACL el registro queda
  marcado `acl_protected: False` (fail-closed, nunca se finge
  protegido). 15 tests nuevos
  (`tests/test_voice_166_registro.py`) + 1 ajuste en
  `tests/test_piper_165_registro.py`.
- **Auditoría de ACE en Windows (2)**: `_windows_path_secure`
  (`core/security.py`) ya no confía solo en AccessCheck: enumera la
  DACL con `GetAclInformation`/`GetAce` y rechaza cualquier ACE de
  permiso que conceda escritura (o WRITE_DAC) a un principal fuera de
  la allowlist (usuario actual, SYSTEM, Administradores,
  TrustedInstaller), incluidas las ACE de denegación entre SIDs
  distintos, las ACE de objeto y los tipos de ACE desconocidos
  (fail-closed). El test del grupo ajeno de
  `tests/test_security_164_a.py` ahora espera rechazo, como debe ser.
  25 tests nuevos (`tests/test_security_166_ace.py`).
- **TOCTOU de enlaces en Windows (3)**: la lectura segura en Windows
  (`core/project_tools.py`) ya no usa O_NOFOLLOW (que en Windows vale
  0 y no protege): abre con `CreateFileW` +
  `FILE_FLAG_OPEN_REPARSE_POINT`, rechaza reparse points, resuelve la
  ruta real con `GetFinalPathNameByHandleW` y verifica la identidad
  del archivo (volumen + índice) antes y después de leer. 14 tests
  nuevos (`tests/test_project_tools_166_toctou_win.py`, con
  `_FakeWin32` que reproduce el contrato real de la API).
- **Instalación atómica de Whisper (4)**: `install_voice_binary`
  (`services/voice.py`) prepara el exe y su sidecar `.sha256` en un
  staging hermano del destino y los instala con reemplazo atómico y
  respaldo único (`mkstemp`, no un `.bak` fijo), con rollback si algo
  falla a mitad de camino.
- **El registro no es una firma (5, documentado)**: el README lo dice
  en claro —el registro detecta cambios posteriores a la instalación,
  no es una firma del fabricante: un atacante con los mismos permisos
  que el usuario puede reescribirlo—. La protección de la 1.6.6 (ACL
  restrictiva + flag `acl_protected` honesto) sube el listón, pero no
  convierte el registro en una firma.
- **Pendiente honesto**: V-08 (checklist manual de 6 comprobaciones en
  Windows real) sigue sin hacerse; la rama Windows de AccessCheck, la
  auditoría de ACE y la lectura segura Win32 siguen siendo solo código
  + simulación (sin Windows real); los campos `tamper_*` de
  `voice_status()` (dictado Whisper) existen en el backend pero no
  tienen superficie en Ajustes; si git/python/node viven fuera de las
  rutas listadas, el terminal puede decir que no hay ejecutable de
  confianza disponible.

# 1.6.5 — Cierre de los 5 hallazgos de la re-auditoría de la 1.6.4 (A–E, fusión de 4 agentes)

Los 5 hallazgos de la re-auditoría externa (ChatGPT) de la 1.6.4 se
repartieron entre 4 agentes en paralelo y se fusionaron aquí, con la
suite completa en verde (1341 passed, 8 skipped) y autodiagnóstico
10/10. Sin modelos ni runtimes descargados en la fusión. Bundle de la
interfaz recompilado para que Ajustes refleje el código actual de
`Settings.jsx`.

- **Seguridad / Windows (A)**: AccessCheck ahora lee el estado de
  denegación de `status.value` (no del BOOL de retorno), el simulador
  Win32 se corrigió con el contrato real, WRITE_DAC se evalúa siempre
  (no solo si el propietario es otro) y hay allowlist de propietarios
  (usuario actual, SYSTEM, Administradores, TrustedInstaller);
  `py_compile` usa PYTHONPYCACHEPREFIX en un directorio temporal.
  254 tests del área en verde.
- **Herramientas de proyecto (B)**: temporales con `mkstemp` O_EXCL,
  duplicados rechazados antes del plan, `_validate_manifest` completa,
  directorios creados registrados y limpiados en rollback, y lectura
  segura con O_NOFOLLOW + verificación del descriptor. 39 tests del
  área + 332 en el área ampliada.
- **Adjuntos / conocimiento (C)**: `_attachment_text()` delega en
  `KnowledgeIndex.extract()`, la ampliación de contexto y los mensajes
  de imagen se mueven al hilo de generación, y los límites DOCX/XLSX se
  aplican DURANTE la lectura (topes de hojas/filas/columnas/párrafos,
  `book.close()`). 22 tests nuevos. Fusión: se corrigió un comentario
  obsoleto en `services/adjuntos.py` que decía que el recorte DOCX/XLSX
  era posterior.
- **Piper / voz / búsqueda web (D)**: registro de instalación
  `DATA/integrity/install-records.json` con SHA-256 real + checksum
  propio + permisos 0600/0700; `piper_status()` / `voice_status()` con
  `tamper_*` por componente y `registry_trusted`; DuckDuckGo con
  `stream=True` y tope de 1 MB. Fusión: las insignias de detección de
  cambios (`tamper_engine` / `tamper_voices`) SÍ se añadieron a la
  tarjeta Piper/Voz de Ajustes —eran un cambio pequeño y seguro— con su
  propio texto («Sin cambios» / «¡Cambió!» / «Sin registro») para no
  confundirlas con la verificación contra el fabricante, más el aviso
  cuando el registro no es confiable. Sin hashes inventados.
- **Pendiente honesto**: V-08 (checklist manual de 6 comprobaciones en
  Windows real) sigue sin hacerse; la rama Windows de AccessCheck sigue
  siendo solo código + simulación; los campos `tamper_*` de
  `voice_status()` (dictado Whisper) existen en el backend pero no
  tienen superficie en Ajustes; si git/python/node viven fuera de las
  rutas listadas, el terminal puede decir que no hay ejecutable de
  confianza disponible.

# 1.6.4 — Re-auditoría externa de la 1.6.3 (5 hallazgos: P1–P5)

Re-auditoría externa (ChatGPT) de la 1.6.3: 5 hallazgos, todos reales y
arreglados con tests nuevos (`tests/test_*_164_*.py`) y, donde aplica, en
la GUI real bajo Xvfb. Suite completa en verde (1268 passed, 8 skipped)
y autodiagnóstico 10/10. Sin modelos ni runtimes descargados en la fusión.
Bundle de la interfaz recompilado para que Ajustes refleje el código
actual de `Settings.jsx`.

- **Seguridad / Windows + POSIX (P1, ALTA)**: `_windows_path_secure`
  (`core/security.py`) ya no suma máscaras de la DACL: la evaluación la
  hace el propio Windows con AccessCheck sobre un token restringido
  (CreateRestrictedToken, sin grupo Administradores y sin privilegios),
  con cada derecho de escritura evaluado por separado y WRITE_DAC solo
  cuando el propietario no es el usuario actual; fail-closed ante
  cualquier error de la API. En POSIX la escritura de grupo ya no se
  acepta a ciegas (`_posix_group_write_trusted`). Dos bugs cazados en la
  pasada: `ctypes.c_void_p(c_void_p)` lanzaba TypeError (habría rechazado
  todo en Windows real) y el primer diseño de token restringido no
  detectaba grupos personalizados. Pendiente honesto: la rama Windows
  real NO se probó en Windows (solo código + simulación); quedan 3
  validaciones prioritarias documentadas para el Windows de Mateo.
- **Herramientas de proyecto (P2, ALTA + P3, MEDIA)**:
  `core/project_tools.py`: `scan()`/`relevant()` resuelven las rutas y
  exigen contención en la raíz (un enlace simbólico que apunte fuera del
  proyecto ya no se lee como si fuera del proyecto); `apply_changes()`
  ahora es transaccional en 4 fases (respaldos verificados → manifiesto
  ANTES de aplicar → temporales preparados → aplicar) con rollback
  automático verificado. Decisión de diseño: si la lista de cambios trae
  la misma ruta dos veces, la operación falla atómicamente y revierte
  todo (antes se aplicaba el último cambio); es el comportamiento más
  seguro y se mantiene a propósito.
- **Audio por streaming (P4, MEDIA)**: el camino WAV ya no carga el
  audio completo en memoria: `_iterar_bloques_wav_16k` +
  `_convertir_wav_a_16k_streaming` (`services/adjuntos.py`) leen,
  remuestrean y escriben por bloques, con salida byte a byte idéntica a
  la vieja en 17 combinaciones y memoria ~29× menor (321 KiB frente a
  ~9.269 KiB). OGG/M4A/FLAC/Opus siguen por ffmpeg y el MP3 se pasa tal
  cual a Whisper: fuera de alcance, sin tocar.
- **Piper en Ajustes (P5, MEDIA)**: `piper_status()`
  (`services/piper_tts.py`) comprueba el SHA-256 real por componente
  (missing/verified/mismatch/unverified/partial) en vez de fiarse de
  que el diccionario de hashes tuviera algo; `piperInstalada` eliminada
  de `Settings.jsx` y cada insignia (Motor, Voz) lee su propio
  componente. Sin hashes inventados: hoy sigue «Sin verificar». La
  verificación visual de las insignias en la GUI se hizo en esta fusión
  bajo Xvfb.
- **Pendiente honesto**: V-08 (checklist manual de 6 comprobaciones en
  Windows real) sigue sin hacerse; la rama Windows de P1 y el spawn de
  Windows del hijo PDF no se probaron en Windows real; si git/python/node
  viven fuera de las rutas listadas, el terminal puede decir que no hay
  ejecutable de confianza disponible.

# 1.6.3 — Re-auditoría externa de la 1.6.2 (4 hallazgos: H8, H9, H10, H11)

Re-auditoría externa (ChatGPT) de la 1.6.2: 4 hallazgos, todos reales y
arreglados con tests nuevos (`tests/test_*_163_*.py`) y, donde aplica, en
la GUI real bajo Xvfb. Suite completa en verde (ver informe de fusión) y
autodiagnóstico 10/10. Sin modelos ni runtimes descargados en la fusión.

- **Seguridad / Git (H8)**: la resolución de ejecutables ahora exige
  permisos efectivos seguros en cada raíz confiable: en POSIX el
  propietario debe ser root o el usuario y nadie más puede escribir; en
  Windows se recorre la DACL con `ctypes` (sin probar en Windows real).
  Git gana la lista `GIT_FORBIDDEN_LONG_EXACT` (opciones que solo valen
  exactas, como `--skip-to`, `--namespace`, `--pager`), validación de
  `-L` y bloqueo de `--stdin` y `-P`. Residual documentado: la escritura
  de grupo no se rechaza y solo se comprueban archivo, directorio y
  candidato, no toda la cadena de padres.
- **PDF en proceso aislado (H9)**: la extracción de PDF corre en un
  proceso hijo (fork en POSIX, spawn en Windows) con límite real de
  tiempo: el padre espera con `poll()`, mata al hijo con terminate/kill
  y lo recoge siempre (`finally`), sin zombis. En la build congelada de
  Windows hace falta `multiprocessing.freeze_support()` en el guarda
  `__main__` de `main.py`, añadido en esta fusión; sin él el hijo
  relanzaría la app entera.
- **Audio por bloques (H10)**: `_remuestrear_a_16k()` ya no construye la
  salida completa en memoria: produce por bloques de 4096 muestras con
  solo la ventana y el solapamiento en memoria (pico medido 755 KiB
  frente a 3.712 KiB del algoritmo viejo, equivalencia 0.0 bit a bit).
  Nota honesta: el streaming extremo a extremo no se hizo — la
  entrada/salida completas siguen existiendo como `array` por la firma
  actual de la función; cambiar firmas queda para una versión posterior.
- **Piper en Ajustes (H11)**: la tarjeta de Piper en Ajustes muestra la
  fila «Integridad SHA-256» con Motor y Voz por separado
  (`verified`/`partial`/`unverified`), con su componente
  `InsigniaIntegridad`. Bundle recompilado limpio, sin rastros de la
  simulación de desarrollo.
- **Pendiente honesto**: V-08 (checklist manual de 6 comprobaciones en
  Windows real) sigue sin hacerse; la rama Windows de H8 y el spawn de
  Windows del hijo PDF no se probaron en Windows real; si git/python/node
  viven en una ubicación no listada (p. ej. Scoop), la terminal puede
  decir que no hay ejecutable confiable disponible.

# 1.6.2 — Re-auditoría externa de la 1.6.1 (9 hallazgos: S-01, V-05, N-01 a N-07)

Re-auditoría externa (ChatGPT) de la 1.6.1: 9 hallazgos revisados uno por uno
contra el código real. Los reales están arreglados y verificados con tests
(140 nuevos, `tests/test_*_162_*.py`) y, donde aplica, en la GUI real bajo
Xvfb; los descartados llevan su motivo y su evidencia en el informe de
fusión. Suite completa en verde (1113 aprobadas, 8 omitidas) y
autodiagnóstico 10/10. Sin modelos ni runtimes descargados en la fusión.

- **Seguridad (S-01, N-01)**: la resolución de ejecutables recorre TODO el
  PATH en vez de quedarse con el primero de `shutil.which`: un ejecutable
  plantado antes en el PATH se descarta y se sigue buscando el legítimo, y
  solo vale si la ruta resuelta vive bajo una raíz confiable (en Windows:
  `%SystemRoot%`/System32, `%ProgramFiles%`, `%ProgramData%`,
  `%LOCALAPPDATA%\Programs` y `WindowsApps`; en POSIX: `/usr`, `/bin`,
  `/sbin`, `/opt`, `~/.local/bin`; más el venv propio de la app). Nunca
  `.bat`/`.cmd`, nunca directorios relativos del PATH. `git diff
  --no-index` queda bloqueado (volcaba archivos cualesquiera sin repo),
  junto con `--git-dir`, `--work-tree`, `--config`/`-c`, `-O` y sus
  abreviaturas, y toda ruta que git pueda interpretar se valida dentro del
  proyecto (absolutas, `..`, enlaces y `rev:ruta` incluidos).
- **Anti-SSRF (V-05, N-07)**: el adaptador anti-SSRF cubre las dos rutas de
  `requests`: `get_connection_with_tls_context` (2.32+, la que usa `send()`)
  y `get_connection` (2.31, donde el método TLS no existe y antes la
  protección quedaba muda). `requirements.txt` subió el mínimo a
  `requests>=2.32` para que la ruta moderna sea la normal y la 2.31 quede
  solo como red de seguridad. La sesión segura lleva `trust_env=False` y
  sin proxies (un proxy del entorno ya no puede desviar la conexión).
- **Adjuntos (N-02, N-03)**: el PDF se extrae página a página con tres
  frenos durante la lectura — tope de 200 páginas, corte temprano al
  alcanzar `max_chars` y presupuesto de 30 s — en vez de extraerlo entero
  en memoria y recortar después. El WAV se lee por bloques en un
  `array('f')` (4 bytes por muestra, no ~28 de una lista de flotantes),
  con topes de cabecera antes de leer ni un frame: 600 s de duración y
  30 millones de muestras.
- **Piper (N-04, N-05)**: el rollback transaccional borra también los
  archivos nuevos del primer uso (antes solo restauraba versiones
  anteriores, así que el primer archivo nuevo quedaba en destino si fallaba
  el siguiente reemplazo) y los `.sha256` entran en la misma transacción,
  sin sidecars huérfanos. La integridad se informa por componente
  (`integrity_engine` / `integrity_voices`): la general solo es
  `'verified'` cuando todo lo está.
- **Bot privado (N-06)**: cada arranque del bot en modo público deja una
  ADVERTENCIA en el registro y `--check` la enseña; Ajustes → Bot trae el
  interruptor «Modo privado», los campos de IDs autorizados de Discord y
  Telegram y el aviso rojo en modo público. Se activa con `BOT_PRIVATE=1`,
  con `--private` o en Ajustes. El bot sigue público por defecto por
  decisión documentada del proyecto. **Whisper, sin cambios**: el digest
  SHA-256 ya se exige cuando GitHub lo publica (ver `services/voice.py`).
- **Pendiente honesto**: V-08 (checklist manual de 6 comprobaciones en
  Windows real) sigue sin hacerse; no se probó con Requests 2.31 instalada
  (la ruta 2.31 solo se cubre con tests que simulan su interfaz); las
  raíces Windows de S-01 no se probaron en Windows real (la lista se
  verificó por código y los tests corren en Linux); Whisper sigue sin
  digest cuando GitHub no lo publica (en ese caso solo se verifica origen
  exacto + tamaño, y el SHA-256 real queda guardado en un `.sha256` para
  contrastarlo a mano).

# 1.6.1 — Corrección única de la auditoría externa de la 1.6.0 (23 hallazgos)

Auditoría externa (ChatGPT) de la 1.6.0: 23 hallazgos revisados uno por uno
contra el código real. Los reales están arreglados y verificados con tests
y, donde aplica, en la GUI real bajo Xvfb; los descartados llevan su motivo
y su evidencia en el informe de fusión. Suite completa en verde (ver el
informe) y autodiagnóstico 10/10. Sin modelos descargados en la fusión.

- **Seguridad (S-01, S-02, S-03, V-07, D-01)**: solo nombres desnudos de
  ejecutable con `shutil.which` y comprobación de ruta real, sin `.bat`
  plantados y `shell=False`; el runtime llama.cpp EXIGE el digest SHA-256
  publicado por GitHub antes de descargar (sin digest no se descarga nada)
  y valida URL oficial, tamaño, CRC del ZIP y presencia de
  `llama-server.exe`; el SHA-256 de HuggingFace (`lfs.oid`) se consulta y
  se comprueba al instalar desde repo, y sin hash queda auditado como
  `model_install_hf_unverified`; `GetLastError` ahora vía kernel32; el
  instalador del runtime usa staging temporal con respaldo completo y
  rollback. **Nota honesta (S-02)**: el digest lo publica el propio GitHub
  y los ZIP no van firmados, así que la verificación protege contra
  corrupción en tránsito y contra un espejo falso, pero NO contra una
  cuenta de GitHub comprometida que suba un binario malicioso con su propio
  digest. Es el mismo límite que tienen whisper.cpp y Piper.
- **Piper y bot (S-04, S-05, S-06, V-01, V-02, V-03, V-04)**: Piper admite
  hashes fijados (`PIPER_PINNED_SHA256`, hoy vacíos a propósito, sin
  inventar) y `piper_status` expone `integrity: 'unverified'` + nota; el
  token nunca sale en logs; lista blanca configurable de usuarios del bot
  (por defecto sigue abierto); instalación de Piper con staging y
  sustitución atómica con rollback; reproducción en Windows con `winsound`
  SND_SYNC; errores de Discord clasificados; JSON de Telegram validado.
- **Investigación/adjuntos/exportación (V-05, V-06, V-09, V-10, V-11, V-12,
  V-13, D-04)**: anti-SSRF con IP validada y anclada al conectar (SNI/Host/
  certificado correctos), revalidación por redirección, máx. 5 saltos;
  extractor que prefiere `main`/`article` con estados completa/parcial/
  dinámica; ZIP seguro (≤64 MB, ≤1000 entradas); FIR polifásico propio en
  stdlib; fórmulas de Excel neutralizadas y verificadas; fuentes DejaVu Sans
  empaquetadas (el PDF conserva griego, cirílico y 😀/❤/✓/★/→); DOCX con
  estructura Markdown por bloques; `core/limites.py` con las constantes
  compartidas.
- **Developer y puente (D-03)**: las confirmaciones y la terminal
  restringida ya existían; el hueco real era que las pruebas corren sin
  aislamiento y la UI decía «Modo seguro» — ahora dice «Ejecuta código del
  proyecto» con aviso en los diálogos y en la página. Puente endurecido
  (solo `file://` dentro de `ui/web/`, externos al navegador del sistema).
- **Fusión (D-02)**: `core/respuestas_externas.py` centraliza la validación
  de respuestas externas (estado HTTP, JSON, `Content-Type`,
  `Content-Length`, lectura por trozos con tope, mensajes en español y
  resumen de error sin secretos) y lo usan `services/bot.py`,
  `services/research.py`, `services/websearch.py` y `services/downloader.py`.
- **Visibilidad de la verificación (1.6.1)**: cada modelo instalado guarda
  un `.verification.json` junto al archivo; la página Modelos enseña
  «SHA-256 verificado», «Sin verificación SHA-256» o «Verificación no
  registrada» (instalado antes de la 1.6.1 o a mano), y al instalar desde
  repo sin hash el aviso lo dice en el momento, no solo en la auditoría.
  El comentario de `services/voice.py` que decía que whisper.cpp tenía «el
  mismo modelo de confianza» que el runtime quedó corregido: el runtime
  exige digest y whisper solo lo comprueba si viene. `build_windows.bat`
  ya empaqueta `assets` (las fuentes DejaVu iban a faltar en el exe). El
  menú de exportar ya no dice que el PDF no conserva emojis: conserva
  😀/❤/✓/★/→ y solo algunos (⭐ 🔥) se ven como «?».
- **Pendiente en Windows (V-08, no es bug)**: la lista de 6 comprobaciones
  manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin
  hacerse en un Windows real: atajo global, dictado, Piper, bot, descarga
  de runtime y GUI. Sin PC Windows no se puede verificar aquí.

# 1.6.0 — Voz natural, conversación por voz, bot de Discord/Telegram, investigar a fondo, atajo global, audios y documentos

Seis capacidades nuevas sobre la 1.5.1, fusionadas y verificadas con la suite
completa en verde (858 pruebas aprobadas, 7 omitidas) y el autodiagnóstico
10/10, más verificación en la GUI real bajo Xvfb. Sin modelos descargados
en la fusión: el chat real con modelo, la voz con micrófono y las descargas
(Piper, Whisper, modelos) solo se pueden probar en el PC real de Mateo.

- **Voz natural en español (Piper TTS)**: Ajustes → «Voz de respuesta» elige
  entre SAPI5 (la voz de Windows, por defecto) y Piper, voz
  es_MX-claude-high (español de México, 100 % local). Se instala con un
  botón desde Ajustes (~81 MB: binario Piper 2023.11.14-2 ~21 MB + voz
  ~60 MB). Si Piper no está instalada o falla, «Escuchar» cae a SAPI5 sin
  romper el chat. El binario no declara SHA-256: HuggingFace devuelve 401
  por xet y GitHub no publica digest del asset, así que se verifica por
  origen exacto + tamaño exacto (documentado en `services/piper_tts.py`).
- **Conversación por voz**: nueva página «Conversación» en el menú. Ciclo
  escuchar → responder → escuchar: el turno termina por ~2 s de silencio,
  por el botón de parar o con Esc; se puede interrumpir al modelo mientras
  habla. Necesita micrófono + modelo de voz Whisper instalado (Modelos →
  «Voz · dictado local») + un modelo de chat instalado.
- **Bot de Discord y Telegram**: `python -m services.bot --discord` o
  `--telegram` (con `--model` para elegir modelo y `--check` para validar
  sin conectarse). Telegram usa solo `requests`, sin librería nueva;
  Discord necesita `discord.py` (comentado en `requirements.txt`:
  `pip install "discord.py>=2.3,<3"`). El token va SOLO por variable de
  entorno (`DISCORD_TOKEN` / `TELEGRAM_TOKEN`): nunca se escribe en el
  código ni en Ajustes. Sin token o sin modelo, `--check` sale con código 2
  y mensaje claro.
- **Investigar a fondo**: nueva página «Investigar» en el menú. Busca con
  DuckDuckGo, lee las páginas y entrega un informe con fuentes y citas;
  sin modelo, el resumen es extractivo (frases de las fuentes, no texto
  inventado). Se exporta a MD, PDF o Word (`services/export.py`).
- **Atajo global**: Ajustes → «Atajo global» muestra u oculta la ventana
  desde cualquier aplicación. Solo Windows (RegisterHotKey nativo, sin
  librería nueva); 6 combinaciones, por defecto Ctrl+Alt+M. En Linux la app
  arranca igual y Ajustes explica que no está disponible.
- **Audios y documentos adjuntos**: al adjuntar un audio (WAV, MP3, OGG,
  M4A, FLAC, OPUS) aparece el botón «Transcribir» (Whisper local); al
  adjuntar un documento (PDF, DOCX, XLSX, TXT) aparece «Resumir» (con el
  modelo instalado, o extractivo sin modelo).
- **Fusión**: los 6 agentes tocaron `ui/webstudio.py`, `core/config.py`,
  `Settings.jsx`, `bridge.js` y `demoState.js` sin pisarse: en `config.py`
  coexisten `tts_engine='sapi'`, `hotkey_enabled=True` y
  `hotkey='ctrl+alt+m'`; `setSetting` admite `tts_engine` y `hotkey`.
  Único arreglo de fusión: `speak()` leía `self.cfg.get('tts_engine')`
  dentro del hilo de voz y el mock de `test_webstudio_fixes_151.py` (1.5.1)
  no pone `cfg`, así que el hilo moría en silencio y el test fallaba;
  ahora tolera `cfg` ausente con `(getattr(self, 'cfg', None) or {})`
  y cae a SAPI5, sin cambiar el comportamiento real.

# 1.5.1 — Todos los hallazgos de la revisión 1.5.0 arreglados + todo tipo de apps

Revisión de la 1.5.0 (1 ALTA, 7 MEDIA, 18 BAJA): los 26 hallazgos están
arreglados y verificados con tests y, donde aplica, en la GUI real bajo Xvfb.

- **ALTA — Voz instalable desde la GUI**: sección «Voz · dictado local» en
  Modelos (tiny ≈74 MB, base ≈141 MB) con progreso de descarga; el error
  del micrófono lleva a instalarlo. La confirmación usa el diálogo propio
  en español (`_confirmar`), no `QMessageBox.question`.
- **Adjuntos**: `attachFiles`/`attachImage` acumulan sin duplicar (antes
  reemplazaban); slot nuevo `removeAttachment` para quitar un solo adjunto
  (antes la X borraba todos); la imagen ya no se muestra dos veces.
- **Envío con imagen**: la guarda de visión va antes que la de «sin
  modelos»; se puede enviar solo imagen (prompt por defecto «Describe esta
  imagen»); con texto vacío y sin imagen el error ya no miente sobre los
  modelos.
- **Exportar**: `_exigir_mensajes()` rechaza chats vacíos o solo con
  borrador; el botón se deshabilita sin mensajes reales; roles
  «Sistema»/«Herramienta» en los tres formatos; aviso visible de que el PDF
  no conserva emojis; el menú se cierra antes del diálogo «Guardar como».
- **Verificación de descargas y estados**: `vision_status()` exige tamaño
  mínimo; el zip de whisper.cpp se verifica por origen exacto + tamaño +
  SHA-256 publicado por GitHub (`digest` del asset) cuando existe, con
  `.sha256` de referencia si no; `VoiceRecorder.start()` comprueba el
  formato 16 kHz mono; SHA-256 reales del modelo de voz y de SD 1.5
  (UNet, text encoder, VAE) declarados desde `lfs.oid`.
- **Imágenes y búsqueda**: límite anti-bomba de descompresión (50 MP),
  semilla validada con error claro, img2img acepta GIF (primer fotograma) y
  fuerza mínima 10 %; el parser de búsqueda conserva resultados sin snippet
  y distingue el error de formato de «sin resultados».
- **Interfaz**: ventana 1200x800 centrada; interruptores de Ajustes
  optimistas (reacción instantánea); filtros «Visión» y «Ligero» en
  Modelos; `speak()` encadena el audio nuevo al pulsar «Escuchar» otra
  vez; guardia anti-doble-chat armada también al crear el chat inicial y
  al mover el actual a la papelera (antes un clic justo después creaba un
  segundo chat vacío).
- **Ronda final de verificación (antes de publicar la 1.5.1)**: la
  verificación independiente encontró 4 fallos más y se arreglaron. El
  botón Enviar se habilitaba solo con texto: ahora también con adjuntos, y
  con imágenes el error de visión del backend llega a la pantalla (antes el
  frontend lo tapaba con el borrador genérico). «Nueva conversación» reusa
  el chat actual si está vacío: en perfil fresco queda 1 chat, no 2. Al
  cerrar, el proceso terminaba colgado: ahora `close()` es idempotente, el
  marcador de apagado limpio se escribe lo primero, la vista web se
  desmonta y hay temporizador de seguridad de 3 s (verificado: Alt+F4
  cierra en 2 s). Los toggles medidos por DOM cambian en 68–201 ms: lo que
  tarda segundos en esta VM sin GPU es solo el pintado, igual que la
  navegación. El `windowclose` de xdotool no entrega `closeEvent` a Qt ni
  a una app mínima: artefacto del entorno, sin arreglo en-app posible.
- **Todo tipo de apps**: 8 tipos nuevos en «Crear aplicación» (API REST
  FastAPI, bot de Discord, bot de Telegram, extensión de Chrome, app de
  consola/CLI, juego Pygame, app con SQLite, landing page) — 13 en total,
  cada uno con plantilla, pruebas y deshacer.
- **Tests**: 655 recogidas (647 aprobadas, 8 omitidas). Además se arregló la
  fragilidad de orden de `test_dialogo_confirmacion.py` (sus stubs de Qt no
  se instalaban si otro archivo ya había cargado Qt real) y el stub de
  `QFileDialog` expone ahora los métodos reales para poder simularlos.
- **Documentado, no defecto**: la navegación lenta (~2 s) y el popup del
  `<select>` negro solo ocurren en máquinas virtuales sin GPU; los diálogos
  nativos de archivo de Qt salen en inglés en Linux sin traducciones Qt y
  en español en Windows.

# 1.5.0 — Voz, visión, búsqueda web, editar imágenes, más apps y exportar

Las 6 capacidades pedidas por Mateo, todas con tests y verificadas en la
GUI real bajo Xvfb:

- **Entrada de voz** (`services/voice.py`): dictado local con whisper.cpp
  (~9 MB, GitHub ggml-org) + modelo tiny (~74 MB, español,
  `ggerganov/whisper.cpp`). Botón de micrófono en el chat; el texto cae en
  el compositor para revisar antes de enviar. Sin micrófono o sin modelo,
  aviso claro. El SHA-256 del modelo de voz no se pudo declarar (los
  `ggml-*.bin` no son LFS y la API no publica su hash); se guarda tras la
  primera descarga verificada. 19 tests nuevos.
- **Visión**: modelo «MATEO Visión Qwen2-VL 7B» en el catálogo
  (`bartowski/Qwen2-VL-7B-Instruct-GGUF`, Q4_K_M 4,36 GB + mmproj f16 1,26
  GB, ambos con SHA-256 verificado; el repo oficial Qwen devuelve 401 en la
  API). Botón «Adjuntar imagen» en el chat (máx. 4, 12 MB c/u); el motor
  arranca con `--mmproj`. Sin el modelo, el envío explica qué falta y no
  pierde el mensaje ni la imagen. 17 tests nuevos.
- **Búsqueda web** (`services/websearch.py`): herramienta `buscar_web` con
  DuckDuckGo HTML, sin clave ni dependencia nueva. Interruptor en Ajustes,
  apagado por defecto (es la única función que sale a internet). 14 tests
  nuevos.
- **Editar imágenes (img2img)**: `transform()` en `services/images.py` con
  el mismo SD 1.5; panel «Transformar una imagen» con fuerza ajustable; la
  original nunca se toca. 10 tests nuevos.
- **Más tipos de app**: React (Vite), juego HTML5 (canvas) y escritorio
  (PySide6) en `core/dev_agent.py`, con plantillas y pruebas verificadas.
  13 tests nuevos.
- **Exportar conversaciones** (`services/export.py`): PDF (fpdf2, nuevo en
  `requirements.txt`), Word y Excel desde el botón Exportar del chat, con
  relectura verificada de los 3 formatos. 6 tests nuevos.
- Suite: **557 pruebas** (548 aprobadas, 9 omitidas). Catálogo: 23 modelos.

# 1.4.5 — Correcciones de pulido (prueba de uso)

Los 7 errores de pulido de la prueba de uso de 25 min, verificados uno por
uno en la GUI real bajo Xvfb (ambos temas) con capturas en
`capturas_gui/fix*.png`:

- **Aviso de crash permanente**: el aviso salía en cada arranque porque
  `crashes.log` nunca se limpiaba. Ahora solo sale si el último crash es tan
  reciente o más que el último apagado limpio (`has_unacknowledged_crash()`
  en `core/diagnostics.py`, marcador `apagado_limpio.txt` registrado en
  `Backend.close()`). No se borra el log para no quitarle evidencia al
  informe de diagnóstico. 12 tests nuevos (`tests/test_crash_aviso.py`).
- **Sidebar no se repintaba tras renombrar/borrar**: el simulador demo de
  `bridge.js` no emitía estado en esas mutaciones y el frontend dependía de
  una única emisión del backend. Ahora el demo modela las mutaciones y tras
  renombrar/marcar/borrar/restaurar se pide `refreshState()` como red de
  seguridad.
- **Diálogos nativos blancos en inglés**: renombrar usaba `window.prompt`
  (eliminado, cero referencias); ahora es un modal React en español
  (`RenameDialog` en `components/ui.jsx`, con el tema claro/oscuro). Mover a
  papelera y borrar definitivamente usan un `QDialog` propio en
  `ui/webstudio.py` (`_confirmar()`), en español y con la hoja de estilos
  del tema («Sí, mover» / «Sí, borrar» en rojo / «Cancelar»). Los otros 11
  `QMessageBox.question` (conocimiento, Developer, modelos) siguen fuera de
  alcance, atados por un test para decidirlo explícitamente después.
- **Imágenes decía «0 GB»**: el `size_gb` descargado (0 al inicio) pisaba el
  tamaño del modelo en el spread de `Images.jsx`. Ahora el botón y el badge
  muestran el total real (4.3 GB, de `IMAGE_MODELS['sd15']`) y durante la
  descarga aparece «Descargado: ~X GB de 4,3 GB» aparte (con `~` porque el
  backend emite porcentaje por archivo, no bytes acumulados).
- **Toast tapaba el pie del chat**: el contenedor de toasts ahora va arriba
  (estilo inline, sin tocar `app.css`). Además el mensaje enviado sin modelo
  ya no se pierde: queda como borrador visible en el hilo (bloque ámbar
  «Borrador · no enviado») con «Ir a Modelos» / «Enviar ahora» / «Descartar»;
  vive en la sesión, no en BD.
- **Doble clic creaba dos chats**: guardia en el frontend (bandera
  `creandoChat` en el store, botón deshabilitado con «Creando…», salvavidas
  de 4 s) y segunda guardia en el backend (`newChat` ignora un segundo
  intento dentro de 1,5 s y devuelve el chat ya creado).
- **Píldoras de filtros en tema claro**: la activa daba 4,28:1 sobre el orbe
  azul (bajo WCAG AA 4,5:1). Nuevos tokens `--chip-ink: #3f4c63` y
  `--chip-ink-on: #2f4ac0` en tema claro (inactiva 8,21:1, activa 6,05:1 en
  fondo plano); tema oscuro intacto.
- Suite: **478 pruebas (470 aprobadas, 8 omitidas)**, `main.py --selftest`
  10/10. Verificado en GUI real: los 7 arreglos funcionan en ambos temas;
  sin bugs nuevos (el modal de bienvenida en cada arranque sin modelo y el
  toast tapando un momento la cabecera del borrador son preexistentes o
  cosméticos).

# 1.4.4 — Crear aplicaciones e imágenes

- **Crear aplicación** (Developer): flujo guiado prompt → plan → archivos
  con diff/respaldo → pruebas → deshacer, con plantillas web (HTML/CSS/JS)
  y Python (con prueba de humo). Sin modelo instalado crea la base de la
  plantilla; con un modelo Coder, el modelo escribe el contenido. Se abre
  una carpeta vacía como proyecto. 21 tests nuevos
  (`tests/test_crear_aplicacion.py`). Además `restore_snapshot()` ahora
  también borra los archivos creados al deshacer (antes solo restauraba los
  modificados).
- **Imágenes** (página nueva): generación local de texto a imagen con
  Stable Diffusion 1.5 (`runwayml/stable-diffusion-v1-5`, ~4,3 GB, licencia
  CreativeML Open RAIL-M), descarga bajo demanda con verificación de
  integridad y runner `diffusers`/`torch` con CUDA. Opcional y con
  degradado claro: sin modelo o sin librerías, la página lo dice y nada se
  rompe. 17 tests nuevos con mocks (`tests/test_images.py`). El SHA-256 del
  modelo de difusión queda pendiente de verificar contra HuggingFace (no se
  inventó ningún hash); la descarga guarda el hash real en `.sha256`.
- **SHA-256 en las 22 entradas del catálogo** (antes solo las 5 sin filtro),
  obtenido de `lfs.oid` en la API de HuggingFace y validado contra el hash
  ya conocido de `sin-filtro-3b`. Test nuevo de rechazo por hash incorrecto
  (`tests/test_downloader.py::test_download_rejects_wrong_sha256_and_deletes_file`):
  el archivo se borra y se registra `download_checksum_mismatch`.
- **API local siempre con clave Bearer**: `_ensure_api_key()` en
  `core/engine.py` genera la clave si falta y `_launch_args()` siempre pasa
  `--api-key` al publicar, cubriendo el arranque con ajustes guardados, el
  chat y la llamada directa al motor. La clave generada se sincroniza en
  `settings.json` (`ui/webstudio.py`). 11 tests nuevos
  (`tests/test_api_key.py`).
- Borrada `ui/web_legacy/` (4 archivos, cero referencias).
- Datos del modo demo corregidos: `demoState.js` es ahora espejo exacto del
  catálogo real (22 modelos, 5 sin filtro, tamaños y RAM reales) con versión
  `1.4.4 · demo`, dos tests de regresión nuevos y las capturas
  `capturas/modelos.png` y `capturas/sin_filtro.png` regeneradas.
- README actualizado: cifras de pruebas (450), catálogo de 22 modelos, y
  sección «Qué puede y qué no puede hacer MATEO».
- Suite: **450 pruebas (442 aprobadas, 8 omitidas)**, `main.py --selftest`
  10/10. No verificado de extremo a extremo: chat con modelo real, descarga
  del modelo de difusión ni generación real de imagen (solo mocks).

# 1.4.3 — Modelos sin filtro

- Nueva pestaña **Sin filtro** en Modelos: cinco variantes abliteradas de
  Qwen2.5 y Qwen3 (3B, 7B, Coder 7B, Qwen3 8B y 14B), marcadas 18+ y con un
  aviso que explica qué cambia respecto al modelo alineado.
- Las cinco entradas declaran el SHA-256 publicado por HuggingFace; si no
  coincide, el archivo se descarta en vez de llegar al motor.
- Nuevo `tools/instalar_modelo.py`: instala cualquier modelo del catálogo sin
  abrir la ventana y reanuda las descargas cortadas.
- Corregida la detección de RAM: cuando `Get-CimInstance` devolvía 0 (WMI
  restringido), ese 0 pisaba el valor de psutil y el equipo se clasificaba como
  «Básico»; ahora se ignora cualquier valor no plausible.
- La interfaz reconstruida (`ui/web`) incluye los cambios anteriores; el
  bundle sigue siendo un IIFE de un solo archivo para `file://`.
- Arranque más resistente: `Store` reintenta la apertura de la base de datos y,
  si WAL no está disponible, sigue en modo `DELETE`. Un fallo de arranque ya no
  muestra un traceback: sale un diálogo con la causa y la ruta.
- Nuevo `python main.py --reparar-db`: aparta una base que no abre (sin
  borrarla, con marca de fecha) y crea una nueva.
- Nuevo `MATEO_HOME` para elegir otra carpeta de datos; las pruebas automáticas
  lo usan para no escribir en los datos reales del usuario.
- Diagnóstico de permisos: si la carpeta de datos existe pero el proceso no
  puede escribir en ella (sandbox, antivirus, integridad baja), el mensaje lo
  dice tal cual en vez de «unable to open database file».

# 1.4.2 — Beta pública reforzada

- Corregido el interruptor de la API local: se puede desactivar aunque el
  motor todavía esté arrancando.
- Un intento de arranque cancelado ya no muestra un falso error ni reactiva el
  servidor.
- Se conserva el arranque GPU conservador de 1.4.1 para mejorar la
  compatibilidad en equipos NVIDIA.

# 1.4.1 — Corrección de arranque del motor

- El motor local comienza con una configuración GPU conservadora y compatible
  (20 capas, contexto 2048 y sin Flash Attention) antes de probar el perfil
  de máximo rendimiento.
- Evita que algunas GPU NVIDIA cierren `llama-server` al iniciar la beta.
- Mantiene los intentos de aceleración y el respaldo a CPU si el equipo los
  admite.

## 1.4.0 — Signature UI

- Rediseño de la pantalla inicial con una identidad visual propia para MATEO.
- La bienvenida prioriza tres acciones humanas: crear, resolver y entender.
- Compositor, tarjetas y mensajes refinados para una lectura más cómoda.
- Experiencia compacta validada en escritorio, barra colapsada y móvil.


## 1.3.1 — Focus UI

- La barra lateral muestra solo Chat al inicio para reducir ruido visual.
- Developer, Modelos, Papelera y Ajustes siguen disponibles en un menú «Más».
- El menú conserva su estado, funciona con la barra colapsada y mantiene acceso
  directo desde la paleta de comandos.

## 1.3.0 — Self-healing Developer

- Nuevo flujo para convertir fallos de pruebas en una propuesta de reparación.
- La reparación reutiliza diff, confirmación, respaldo, pruebas y deshacer.

## 1.2.0 — Local Knowledge

- Búsqueda híbrida local con ranking de relevancia.
- Normalización de acentos, plurales y formas frecuentes.
- Nueva cobertura de pruebas para consultas flexionadas y documentos similares.

## 1.1.0 — Intelligent Routing

- Router automático para programación, razonamiento, visión y conversación
  general.
- Selección explicable del modelo especializado disponible.
- Aviso visible cuando MATEO cambia de modelo por la intención detectada.

## 1.0.0 — Versión final

- Rediseño visual Calm Studio para chat, bienvenida, barra lateral, composer y estados claro/oscuro.
- Flujo Developer con análisis, plan, cambios revisables, diff, aplicación,
  respaldo, pruebas automáticas y deshacer.
- API local compatible con OpenAI con protección opcional mediante API key.
- Tool calling con límites de seguridad, detección de duplicados y recuperación
  de llamadas incompletas.
- Parámetros modernos de inferencia: `top_k`, `min_p`, penalizaciones, `seed` y
  opciones de plantilla de chat.
- Descargas reanudables, validación GGUF, SHA-256 y extracción ZIP segura.
- Tema claro corregido para evitar texto ilegible sobre fondos claros.
- Diagnóstico sin ventana, registro de fallos, copias SQLite y configuración
  atómica.
- 324 pruebas automáticas aprobadas.

## Alcance

MATEO es una aplicación local para Windows. Los modelos GGUF y el runtime se
descargan directamente desde sus proveedores; no se incluyen en este paquete.