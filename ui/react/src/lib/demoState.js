/**
 * Estado de ejemplo para abrir la interfaz fuera de Qt.
 *
 * Tiene la misma forma que `Backend.state()` de `webstudio.py`, así que los
 * componentes no saben si están hablando con Python o con esto.
 *
 * DEMO: estos datos son de ejemplo, pero el catálogo tiene que ser un espejo
 * exacto de `MODELS_CATALOG` en `services/downloader.py` (mismos ids,
 * tamaños, RAM mínima, licencias y repos). Las capturas de `capturas/` y los
 * `PREVIEW_*.png` se generan desde este modo demo, así que cualquier número
 * inventado aquí acaba en una captura que miente sobre el catálogo real.
 * `tests/test_ui.py::test_el_catalogo_demo_espeja_el_catalogo_real` lo
 * comprueba. Si cambia el catálogo real, hay que actualizar este archivo y
 * reconstruir el bundle (`npm run build` en `ui/react`).
 */

/**
 * [1.7.29] Datos demo de Jarvis (galaxia, centinela, gestos, rutinas,
 * despertar guiado). Son EJEMPLO y van marcados como demo en cada texto:
 * la galaxia enseña `demo: true` y el HUD lo rotula. Nada de esto es
 * telemetría ni memoria real; en la app real manda el snapshot del backend.
 */
export const demoJarvis129 = {
  personalidad: 'jarvis',
  centinela: {
    activo: true,
    alertas: [
      { tipo: 'disco', mensaje: '(demo) El disco C: va justo de espacio libre.', severidad: 'aviso' },
      { tipo: 'ram', mensaje: '(demo) La memoria RAM está alta desde hace un rato.', severidad: 'info' },
    ],
    temp_motivo: '(demo) Windows no expone la temperatura en este equipo de ejemplo.',
  },
  gestos: {
    activo: false, camara_encendida: false, disponible: false,
    motivo: '(demo) Sin cámara en el modo demostración: los gestos no se pueden probar aquí.',
  },
  galaxia: {
    demo: true,
    recuerdos: [
      { id: 'demo-1', texto: '(demo) Prefiere respuestas en español, directas y sin rodeos.', categoria: 'gustos', creado_en: '2026-09-14T18:20:00' },
      { id: 'demo-2', texto: '(demo) Su cumpleaños es el 22 de noviembre.', categoria: 'familia', creado_en: '2026-10-02T09:05:00' },
      { id: 'demo-3', texto: '(demo) Juega Fortnite competitivo y cuida los FPS estables.', categoria: 'pc', creado_en: '2026-10-19T21:40:00' },
      { id: 'demo-4', texto: '(demo) Nada de overclock en la tarjeta gráfica.', categoria: 'pc', creado_en: '2026-11-01T12:15:00' },
      { id: 'demo-5', texto: '(demo) Escucha regional mexicano y corridos a diario.', categoria: 'gustos', creado_en: '2026-11-08T17:30:00' },
      { id: 'demo-6', texto: '(demo) Suele pedir el briefing al despertar, entre semana.', categoria: 'rutina', creado_en: '2026-11-20T07:45:00' },
      { id: 'demo-7', texto: '(demo) La tarea de tecnología se entrega los viernes.', categoria: 'escuela', creado_en: '2026-11-27T16:10:00' },
      { id: 'demo-8', texto: '(demo) Quiere todo en local, sin pagar herramientas.', categoria: 'general', creado_en: '2026-12-05T19:55:00' },
      { id: 'demo-9', texto: '(demo) El teclado nuevo es rápido; aún se está acostumbrando.', categoria: 'pc', creado_en: '2026-12-11T20:25:00' },
    ],
  },
  sugerencia_rutina: {
    accion: 'briefing',
    mensaje: '(demo) A esta hora sueles pedir el briefing. ¿Lo preparo? Solo es una sugerencia: no ejecuto nada.',
  },
  wake_guiado: {
    disponible: false,
    motivo: '(demo) La sesión guiada necesita tu micrófono real: ábrela en la app, no en la demostración.',
    pasos: [
      'Di «MATEO» con tu voz normal, unas diez veces, con pausas entre cada una.',
      'Di frases parecidas que NO sean la palabra de activación (ejemplos negativos).',
      'Repite «MATEO» desde tu sitio habitual, con el ruido normal de tu cuarto.',
      'MATEO entrena tu modelo de despertar en local y te dice si quedó listo.',
    ],
  },
};

/** [1.7.30] Dictado/documentos/estudio/gestos-libs de ejemplo,
 * marcados como demo en cada texto. En la app real manda el backend. */
export const demoJarvis130 = {
  gestos_libs: {
    instaladas: false, descarga_mb: 120, plataforma_ok: true,
    motivo: '(demo) MediaPipe + OpenCV se descargan desde Ajustes en la app real.',
  },
  dictado: {
    enabled: true, hotkey: 'ctrl+alt+d', estado: 'parado',
    registered: true, error: '',
    options: [
      { value: 'ctrl+alt+d', label: 'Ctrl + Alt + D' },
      { value: 'ctrl+alt+v', label: 'Ctrl + Alt + V' },
      { value: 'ctrl+shift+d', label: 'Ctrl + Mayús + D' },
      { value: 'alt+shift+d', label: 'Alt + Mayús + D' },
    ],
  },
  documentos: {
    enabled: true, archivos: 2, fragmentos: 14,
    nombres: ['(demo) tarea-notacion.pdf', '(demo) apuntes.docx'],
    carpetas: ['C:\\Users\\usuario\\Documents'],
    sugeridas: [
      { clave: 'documentos', etiqueta: 'Documentos', ruta: 'C:\\Users\\usuario\\Documents' },
      { clave: 'descargas', etiqueta: 'Descargas', ruta: 'C:\\Users\\usuario\\Downloads' },
      { clave: 'escritorio', etiqueta: 'Escritorio', ruta: 'C:\\Users\\usuario\\Desktop' },
    ],
  },
  estudio: {
    enabled: true, sesiones: 2, preguntas: 10, aciertos: 7,
    porcentaje: 70, en_curso: false, tema_en_curso: '',
    temas_debiles: [{ tema: '(demo) notación científica', fallos: 2 }],
    ultimas: [],
  },
};

/** [1.7.31] Jarvis de verdad de ejemplo, marcado demo: en la app
 * real manda el backend (bandeja, identidad, casa, calendario,
 * correo, proactivo, bocina y emergencia). */
export const demoJarvis131 = {
  jarvis_verdad: {
    bandeja: { activo: false, siempre: false, arranque: false, microfono: false, pausado: false },
    identidad: {
      voz: { entrenado: false, muestras: 0, motivo: '(demo) Sin perfil de voz en la demostración.' },
      cara: { entrenado: false, camara: false, motivo: '(demo) Sin cámara en la demostración.' },
      solo_mi_voz: false,
    },
    casa: { enabled: false, configurada: false, url: '', dispositivos: [],
            motivo: '(demo) Sin Home Assistant en la demostración: no se fingen dispositivos.' },
    calendario: { enabled: true, proximos: [
      { id: 'demo-ev-1', titulo: '(demo) Examen de matemáticas', fecha: '2026-12-18', hora: '', tipo: 'examen' },
    ] },
    correo: { enabled: false, conectado: false, usuario: '',
              motivo: '(demo) Correo no conectado en la demostración.' },
    proactivo: { enabled: false, avisos: [], silencio_inicio: '22:30', silencio_fin: '07:30' },
    audio: { salida: '', modo_bocina: false, salidas: [] },
    emergencia: { autorreparacion: false, ultimo: '' },
  },
};

export const demoState = {
  version: '1.7.66 · demo',
  chats: [
    { id: '1', title: 'Diseñar una aplicación moderna', favorite: true },
    { id: '2', title: 'Corregir el inicio de sesión', favorite: false },
    { id: '3', title: 'Explicar un proyecto de Python', favorite: false },
  ],
  trash: [{ id: '4', title: 'Conversación de prueba' }],
  messages: [
    { role: 'user', content: '¿Cómo estructuro un proyecto que va a crecer?' },
    {
      role: 'assistant',
      content:
        'Te propongo tres capas y una regla.\n\n' +
        '**Las capas:**\n\n' +
        '- **Datos**: acceso a SQLite, sin reglas de negocio.\n' +
        '- **Dominio**: lo que el programa sabe hacer, sin saber de pantallas.\n' +
        '- **Interfaz**: la ventana, que solo llama al dominio.\n\n' +
        '**La regla:** si una función necesita abrir la ventana para hacer su trabajo, ' +
        'está en la capa equivocada.\n\n' +
        '```python\nclass Repositorio:\n    def __init__(self, ruta):\n        self.ruta = ruta\n\n    def guardar(self, nota):\n        ...\n```\n\n' +
        '> Empieza por el dominio y deja la interfaz para el final: es la parte que más cambia.',
    },
  ],
  models: ['mateo-coder-7b-q5_k_m', 'mateo-general-7b-q5_k_m'],
  modelDetails: [
    { name: 'mateo-coder-7b-q5_k_m', file: 'mateo-coder-7b-q5_k_m.gguf', size_gb: 5.07, valid: true, architecture: 'qwen2' },
    { name: 'mateo-general-7b-q5_k_m', file: 'mateo-general-7b-q5_k_m.gguf', size_gb: 5.07, valid: true, architecture: 'qwen2' },
  ],
  // [1.6.1 verificación] Cómo quedó verificada cada modelo instalado.
  modelVerification: {
    'mateo-coder-7b-q5_k_m.gguf': { estado: 'verificado', origen: 'catálogo MATEO (SHA-256 declarado)', sha256: null },
    'mateo-general-7b-q5_k_m.gguf': { estado: 'desconocido', origen: '', sha256: null },
  },
  catalog: [
    {
      id: 'qwen3-0.6b', requisitos: {"ram_min_gb": 4, "ram_recomendada_gb": 8, "vram_gpu_completa_gb": 1.6, "corre_en_cpu": true}, default_first: false, label: 'MATEO Nano 0.6B', family: 'Qwen3', kind: 'light',
      size_gb: 0.6, min_ram_gb: 4, license: 'Apache-2.0', repo: 'Qwen/Qwen3-0.6B-GGUF',
      note: 'Ultraligero. Para equipos muy modestos o respuestas instantáneas.', featured: false,
    },
    {
      id: 'mini-general', requisitos: {"ram_min_gb": 4, "ram_recomendada_gb": 8, "vram_gpu_completa_gb": 2.2, "corre_en_cpu": true}, default_first: true, label: 'MATEO Mini General 1.5B', family: 'Qwen2.5', kind: 'light',
      size_gb: 1.2, min_ram_gb: 4, license: 'Apache-2.0', repo: 'Qwen/Qwen2.5-1.5B-Instruct-GGUF',
      note: 'Conversación ligera y equipos modestos.', featured: false,
    },
    {
      id: 'qwen3-1.7b', requisitos: {"ram_min_gb": 6, "ram_recomendada_gb": 16, "vram_gpu_completa_gb": 2.7, "corre_en_cpu": true}, default_first: false, label: 'MATEO Qwen3 1.7B', family: 'Qwen3', kind: 'light',
      size_gb: 1.71, min_ram_gb: 6, license: 'Apache-2.0', repo: 'Qwen/Qwen3-1.7B-GGUF',
      note: 'Generación Qwen3 en formato mínimo, con razonamiento.', featured: false,
    },
    {
      id: 'balanced-general', requisitos: {"ram_min_gb": 8, "ram_recomendada_gb": 16, "vram_gpu_completa_gb": 3.3, "corre_en_cpu": true}, default_first: false, label: 'MATEO Balanced General 3B', family: 'Qwen2.5', kind: 'general',
      size_gb: 2.27, min_ram_gb: 8, license: 'Apache-2.0', repo: 'Qwen/Qwen2.5-3B-Instruct-GGUF',
      note: 'Buena calidad manteniendo alta velocidad.', featured: false,
    },
    {
      id: 'qwen3-4b', requisitos: {"ram_min_gb": 8, "ram_recomendada_gb": 16, "vram_gpu_completa_gb": 3.3, "corre_en_cpu": true}, default_first: false, label: 'MATEO Qwen3 4B', family: 'Qwen3', kind: 'general',
      size_gb: 2.33, min_ram_gb: 8, license: 'Apache-2.0', repo: 'Qwen/Qwen3-4B-GGUF',
      note: 'Qwen3 compacto: buen razonamiento con consumo bajo.', featured: false,
    },
    {
      id: 'qwen3-8b', requisitos: {"ram_min_gb": 12, "ram_recomendada_gb": 24, "vram_gpu_completa_gb": 5.7, "corre_en_cpu": true}, default_first: false, label: 'MATEO Qwen3 8B', family: 'Qwen3', kind: 'general',
      size_gb: 4.68, min_ram_gb: 12, license: 'Apache-2.0', repo: 'Qwen/Qwen3-8B-GGUF',
      note: 'El mejor equilibrio entre calidad y requisitos de la gama Qwen3.', featured: false,
    },
    {
      id: 'general-7b', requisitos: {"ram_min_gb": 12, "ram_recomendada_gb": 24, "vram_gpu_completa_gb": 6.1, "corre_en_cpu": true}, default_first: false, label: 'MATEO General 7B', family: 'Qwen2', kind: 'general',
      size_gb: 5.07, min_ram_gb: 12, license: 'Apache-2.0', repo: 'Qwen/Qwen2-7B-Instruct-GGUF',
      note: 'Conversación, escritura y tareas cotidianas.', featured: true,
    },
    {
      id: 'mistral-nemo-12b', requisitos: {"ram_min_gb": 16, "ram_recomendada_gb": 24, "vram_gpu_completa_gb": 8.0, "corre_en_cpu": true}, default_first: false, label: 'MATEO Mistral Nemo 12B', family: 'Mistral', kind: 'general',
      size_gb: 6.96, min_ram_gb: 16, license: 'Apache-2.0', repo: 'bartowski/Mistral-Nemo-Instruct-2407-GGUF',
      note: 'Contexto muy amplio (128k) y buen multilingüe.', featured: false,
    },
    {
      id: 'qwen3-14b', requisitos: {"ram_min_gb": 20, "ram_recomendada_gb": 32, "vram_gpu_completa_gb": 9.4, "corre_en_cpu": true}, default_first: false, label: 'MATEO Qwen3 14B', family: 'Qwen3', kind: 'general',
      size_gb: 8.38, min_ram_gb: 20, license: 'Apache-2.0', repo: 'Qwen/Qwen3-14B-GGUF',
      note: 'Salto claro de calidad respecto a 8B si tienes memoria.', featured: false,
    },
    {
      id: 'qwen3-30b-a3b', requisitos: {"ram_min_gb": 24, "ram_recomendada_gb": 48, "vram_gpu_completa_gb": 18.3, "corre_en_cpu": true}, default_first: false, label: 'MATEO Qwen3 30B MoE', family: 'Qwen3', kind: 'general',
      size_gb: 17.28, min_ram_gb: 24, license: 'Apache-2.0', repo: 'Qwen/Qwen3-30B-A3B-GGUF',
      note: 'Mezcla de expertos: 30B de calidad con solo 3B activos, así que corre bastante rápido para su tamaño.', featured: false,
    },
    {
      id: 'qwen3-32b', requisitos: {"ram_min_gb": 32, "ram_recomendada_gb": 48, "vram_gpu_completa_gb": 19.4, "corre_en_cpu": true}, default_first: false, label: 'MATEO Qwen3 32B', family: 'Qwen3', kind: 'general',
      size_gb: 18.4, min_ram_gb: 32, license: 'Apache-2.0', repo: 'Qwen/Qwen3-32B-GGUF',
      note: 'La mayor calidad del catálogo. Necesita mucha memoria y es lento en CPU.', featured: false,
    },
    {
      id: 'mini-coder', requisitos: {"ram_min_gb": 4, "ram_recomendada_gb": 8, "vram_gpu_completa_gb": 2.2, "corre_en_cpu": true}, default_first: false, label: 'MATEO Mini Coder 1.5B', family: 'Qwen2.5', kind: 'coder',
      size_gb: 1.2, min_ram_gb: 4, license: 'Apache-2.0', repo: 'Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF',
      note: 'Autocompletado, scripts y consultas breves.', featured: false,
    },
    {
      id: 'balanced-coder', requisitos: {"ram_min_gb": 8, "ram_recomendada_gb": 16, "vram_gpu_completa_gb": 3.3, "corre_en_cpu": true}, default_first: false, label: 'MATEO Balanced Coder 3B', family: 'Qwen2.5', kind: 'coder',
      size_gb: 2.27, min_ram_gb: 8, license: 'Apache-2.0', repo: 'Qwen/Qwen2.5-Coder-3B-Instruct-GGUF',
      note: 'Programación más capaz sin llegar a 7B.', featured: false,
    },
    {
      id: 'coder-7b', requisitos: {"ram_min_gb": 12, "ram_recomendada_gb": 24, "vram_gpu_completa_gb": 6.1, "corre_en_cpu": true}, default_first: false, label: 'MATEO Coder 7B', family: 'Qwen2.5', kind: 'coder',
      size_gb: 5.07, min_ram_gb: 12, license: 'Apache-2.0', repo: 'Qwen/Qwen2.5-Coder-7B-Instruct-GGUF',
      note: 'Especializado en programación y depuración.', featured: true,
    },
    {
      id: 'coder-14b', requisitos: {"ram_min_gb": 20, "ram_recomendada_gb": 32, "vram_gpu_completa_gb": 9.4, "corre_en_cpu": true}, default_first: false, label: 'MATEO Coder 14B', family: 'Qwen2.5', kind: 'coder',
      size_gb: 8.37, min_ram_gb: 20, license: 'Apache-2.0', repo: 'Qwen/Qwen2.5-Coder-14B-Instruct-GGUF',
      note: 'Programación de mayor nivel. Archivo único, sin partes que unir.', featured: false,
    },
    {
      id: 'r1-qwen3-8b', requisitos: {"ram_min_gb": 12, "ram_recomendada_gb": 24, "vram_gpu_completa_gb": 5.7, "corre_en_cpu": true}, default_first: false, label: 'MATEO Razonador R1 8B', family: 'DeepSeek', kind: 'reasoning',
      size_gb: 4.68, min_ram_gb: 12, license: 'MIT', repo: 'unsloth/DeepSeek-R1-0528-Qwen3-8B-GGUF',
      note: 'Razonamiento paso a paso. Útil en matemáticas y lógica; más lento.', featured: false,
    },
    {
      id: 'r1-distill-14b', requisitos: {"ram_min_gb": 20, "ram_recomendada_gb": 32, "vram_gpu_completa_gb": 9.4, "corre_en_cpu": true}, default_first: false, label: 'MATEO Razonador R1 14B', family: 'DeepSeek', kind: 'reasoning',
      size_gb: 8.37, min_ram_gb: 20, license: 'Apache-2.0', repo: 'unsloth/DeepSeek-R1-Distill-Qwen-14B-GGUF',
      note: 'Razonamiento profundo. Necesita paciencia en CPU.', featured: false,
    },
    {
      id: 'vision-qwen2-vl-7b', requisitos: {"ram_min_gb": 12, "ram_recomendada_gb": 24, "vram_gpu_completa_gb": 6.6, "corre_en_cpu": true}, default_first: false, label: 'MATEO Visión Qwen2-VL 7B', family: 'Qwen2-VL', kind: 'vision',
      size_gb: 5.62, min_ram_gb: 12, license: 'Apache-2.0', repo: 'bartowski/Qwen2-VL-7B-Instruct-GGUF',
      note: 'Describe imágenes y responde sobre ellas. Descarga 5,62 GB en total (modelo 4,36 GB + proyector de visión 1,26 GB).', featured: false,
    },
    {
      id: 'sin-filtro-3b', requisitos: {"ram_min_gb": 8, "ram_recomendada_gb": 16, "vram_gpu_completa_gb": 2.8, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro 3B', family: 'Qwen2.5', kind: 'uncensored',
      size_gb: 1.8, min_ram_gb: 8, license: 'Apache-2.0', repo: 'mradermacher/Qwen2.5-3B-Instruct-abliterated-GGUF',
      note: 'Abliterado. Rápido y ligero, para equipos modestos o pruebas. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-7b', requisitos: {"ram_min_gb": 12, "ram_recomendada_gb": 24, "vram_gpu_completa_gb": 5.4, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro 7B', family: 'Qwen2.5', kind: 'uncensored',
      size_gb: 4.36, min_ram_gb: 12, license: 'Apache-2.0', repo: 'mradermacher/Qwen2.5-7B-Instruct-abliterated-GGUF',
      note: 'Abliterado. El equilibrio recomendado: cabe en 8 GB de VRAM y escribe con soltura. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-coder-7b', requisitos: {"ram_min_gb": 12, "ram_recomendada_gb": 24, "vram_gpu_completa_gb": 5.4, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro Coder 7B', family: 'Qwen2.5', kind: 'uncensored',
      size_gb: 4.36, min_ram_gb: 12, license: 'Apache-2.0', repo: 'bartowski/Qwen2.5-Coder-7B-Instruct-abliterated-GGUF',
      note: 'Abliterado y especializado en código. Para auditorías, reversing y scripts que el modelo alineado se niega a escribir. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-qwen3-8b', requisitos: {"ram_min_gb": 12, "ram_recomendada_gb": 24, "vram_gpu_completa_gb": 5.7, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro Qwen3 8B', family: 'Qwen3', kind: 'uncensored',
      size_gb: 4.68, min_ram_gb: 12, license: 'Apache-2.0', repo: 'mradermacher/Huihui-Qwen3-8B-abliterated-v2-GGUF',
      note: 'Abliterado con razonamiento Qwen3. Más lento que el 7B y algo más capaz. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-14b', requisitos: {"ram_min_gb": 20, "ram_recomendada_gb": 32, "vram_gpu_completa_gb": 9.4, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro 14B', family: 'Qwen2.5', kind: 'uncensored',
      size_gb: 8.37, min_ram_gb: 20, license: 'Apache-2.0', repo: 'mradermacher/Qwen2.5-14B-Instruct-abliterated-v2-GGUF',
      note: 'Abliterado de 14B: la mejor calidad de la línea. Necesita 20 GB de memoria; con 8 GB de VRAM parte del modelo va en RAM y baja la velocidad. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-24b', requisitos: {"ram_min_gb": 24, "ram_recomendada_gb": 48, "vram_gpu_completa_gb": 14.3, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro Mistral 24B', family: 'Mistral', kind: 'uncensored',
      size_gb: 13.35, min_ram_gb: 24, license: 'Apache-2.0', repo: 'mradermacher/Mistral-Small-24B-Instruct-2501-abliterated-GGUF',
      note: 'Abliterado de 24B de Mistral: otra familia distinta a Qwen, muy capaz y más ligero que los 32B. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-32b', requisitos: {"ram_min_gb": 32, "ram_recomendada_gb": 48, "vram_gpu_completa_gb": 19.5, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro 32B', family: 'Qwen2.5', kind: 'uncensored',
      size_gb: 18.49, min_ram_gb: 32, license: 'Apache-2.0', repo: 'mradermacher/Qwen2.5-32B-Instruct-abliterated-GGUF',
      note: 'Abliterado de 32B: la mejor calidad Qwen2.5 sin filtro. Necesita 32 GB de memoria; con 8 GB de VRAM gran parte va en RAM y es lento. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-qwen3-32b', requisitos: {"ram_min_gb": 32, "ram_recomendada_gb": 48, "vram_gpu_completa_gb": 19.4, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro Qwen3 32B', family: 'Qwen3', kind: 'uncensored',
      size_gb: 18.4, min_ram_gb: 32, license: 'Apache-2.0', repo: 'mradermacher/Qwen3-32B-abliterated-GGUF',
      note: 'Abliterado de 32B con razonamiento Qwen3: el más capaz de la línea sin filtro. Necesita 32 GB de memoria. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-r1-32b', requisitos: {"ram_min_gb": 32, "ram_recomendada_gb": 48, "vram_gpu_completa_gb": 19.5, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro R1 32B', family: 'DeepSeek', kind: 'uncensored',
      size_gb: 18.49, min_ram_gb: 32, license: 'MIT', repo: 'bartowski/DeepSeek-R1-Distill-Qwen-32B-abliterated-GGUF',
      note: 'Abliterado de razonamiento: piensa paso a paso antes de responder, el mejor para problemas difíciles. Responde más lento porque razona mucho. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-coder-32b', requisitos: {"ram_min_gb": 32, "ram_recomendada_gb": 48, "vram_gpu_completa_gb": 19.5, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro Coder 32B', family: 'Qwen2.5', kind: 'uncensored',
      size_gb: 18.49, min_ram_gb: 32, license: 'Apache-2.0', repo: 'bartowski/Qwen2.5-Coder-32B-Instruct-abliterated-GGUF',
      note: 'Abliterado de 32B especializado en código: el coder sin filtro más capaz. Necesita 32 GB de memoria; con 8 GB de VRAM gran parte va en RAM y es lento. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-coder-14b', requisitos: {"ram_min_gb": 20, "ram_recomendada_gb": 32, "vram_gpu_completa_gb": 9.4, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro Coder 14B', family: 'Qwen2.5', kind: 'uncensored',
      size_gb: 8.37, min_ram_gb: 20, license: 'Apache-2.0', repo: 'bartowski/Qwen2.5-Coder-14B-Instruct-abliterated-GGUF',
      note: 'Abliterado de 14B especializado en código: cabe casi entero en 8 GB de VRAM, así que es el coder sin filtro más rápido en esta PC. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-qwen3-coder-30b', requisitos: {"ram_min_gb": 24, "ram_recomendada_gb": 48, "vram_gpu_completa_gb": 18.3, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro Qwen3 Coder 30B', family: 'Qwen3', kind: 'uncensored',
      size_gb: 17.28, min_ram_gb: 24, license: 'Apache-2.0', repo: 'mradermacher/Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated-GGUF',
      note: 'Abliterado MoE de 30B especializado en código: solo ~3B activos por token, así que corre rápido para su tamaño. Necesita 24 GB de memoria. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-qwen3-4b', requisitos: {"ram_min_gb": 8, "ram_recomendada_gb": 16, "vram_gpu_completa_gb": 3.3, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro Qwen3 4B', family: 'Qwen3', kind: 'uncensored',
      size_gb: 2.33, min_ram_gb: 8, license: 'Apache-2.0', repo: 'mradermacher/Qwen3-4B-abliterated-GGUF',
      note: 'Abliterado pequeño con razonamiento Qwen3: rápido, cabe entero en 8 GB de VRAM y razona mejor que el 3B. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-coder-3b', requisitos: {"ram_min_gb": 8, "ram_recomendada_gb": 16, "vram_gpu_completa_gb": 2.8, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro Coder 3B', family: 'Qwen2.5', kind: 'uncensored',
      size_gb: 1.8, min_ram_gb: 8, license: 'Apache-2.0', repo: 'bartowski/Qwen2.5-Coder-3B-Instruct-abliterated-GGUF',
      note: 'Abliterado de 3B especializado en código: el coder sin filtro más ligero y rápido. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-qwen3-14b', requisitos: {"ram_min_gb": 20, "ram_recomendada_gb": 32, "vram_gpu_completa_gb": 9.4, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro Qwen3 14B', family: 'Qwen3', kind: 'uncensored',
      size_gb: 8.38, min_ram_gb: 20, license: 'Apache-2.0', repo: 'mradermacher/Qwen3-14B-abliterated-GGUF',
      note: 'Abliterado de 14B con razonamiento Qwen3: el general sin filtro de gama media. Necesita 20 GB de memoria. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-r1-14b', requisitos: {"ram_min_gb": 20, "ram_recomendada_gb": 32, "vram_gpu_completa_gb": 9.4, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro R1 14B', family: 'DeepSeek', kind: 'uncensored',
      size_gb: 8.37, min_ram_gb: 20, license: 'Apache-2.0', repo: 'mradermacher/DeepSeek-R1-Distill-Qwen-14B-abliterated-GGUF',
      note: 'Abliterado de razonamiento: piensa paso a paso antes de responder, sin llegar a los 32B. Necesita 20 GB de memoria. Sin filtro de contenido.', featured: false, uncensored: true,
    },
    {
      id: 'sin-filtro-qwen3-thinking-30b', requisitos: {"ram_min_gb": 24, "ram_recomendada_gb": 48, "vram_gpu_completa_gb": 18.3, "corre_en_cpu": true}, default_first: false, label: 'MATEO Sin filtro Qwen3 Thinking 30B', family: 'Qwen3', kind: 'uncensored',
      size_gb: 17.28, min_ram_gb: 24, license: 'Apache-2.0', repo: 'mradermacher/Huihui-Qwen3-30B-A3B-Thinking-2507-abliterated-GGUF',
      note: 'Abliterado MoE de 30B con razonamiento: solo ~3B activos por token y piensa antes de responder. Necesita 24 GB de memoria. Sin filtro de contenido.', featured: false, uncensored: true,
    },
  ],
  installedCatalog: ['coder-7b'],
  // Imágenes: espejo de `services/images.py` (mismo id, tamaño, VRAM
  // mínima, licencia y repo). En demo el modelo no está instalado.
  images: {
    id: 'sd15', label: 'Stable Diffusion 1.5', installed: false,
    diffusers_available: false, cuda_available: false, ready: false,
    path: '', size_gb: 0, expected_gb: 4.3, min_vram_gb: 4, sha256_verified: false,
  },
  // [1.5.0 voz] Voz: en demo el modelo no está instalado.
  voice: {
    id: 'tiny', label: 'Whisper tiny (voz)', installed: false,
    binary_installed: false, ready: false, binary_path: '', path: '',
    size_gb: 0, expected_gb: 0.07, sha256_verified: false,
    models: { tiny: { installed: false }, base: { installed: false } },
    installed_model: null,
  },
  // [/1.5.0 voz]
  // [1.6.0 voz] Conversación por voz: en demo está parada y falta todo.
  voiceChat: {
    state: 'parado', partial: '', history: [], error: '', missing: [],
    ttsEngine: 'sapi', wakeWord: true, awake: false,
    micLevel: 0, speechHeard: false, reminders: [],
    // [1.7.26 Jarvis] En demo no hay telemetría real que enseñar:
    // null y el HUD muestra «—», nunca números inventados.
    telemetry: null, visionReady: false, bargeIn: true,
    wakeInstant: false,
    // [1.7.28] Diseño Jarvis en demo: tema/núcleo por defecto,
    // checklist sin comprobar (no hay PC real) y Media Bay vacía.
    tema: 'cian', nucleo: 'esfera', colorEstado: 'gris', media: null,
    checklist: [
      { id: 'microfono', etiqueta: 'Micrófono', estado: 'sin_comprobar', detalle: 'Modo demostración' },
      { id: 'modelo', etiqueta: 'Modelo local', estado: 'sin_comprobar', detalle: 'Modo demostración' },
      { id: 'voz', etiqueta: 'Voz de respuesta', estado: 'sin_comprobar', detalle: 'Modo demostración' },
      { id: 'memoria', etiqueta: 'Memoria larga', estado: 'sin_comprobar', detalle: 'Modo demostración' },
      { id: 'wake', etiqueta: 'Activación «MATEO»', estado: 'sin_comprobar', detalle: 'Modo demostración' },
    ],
    // [1.7.29] Galaxia/centinela/gestos/rutinas/despertar guiado de
    // ejemplo, marcados como demo (ver `demoJarvis129` arriba).
    ...demoJarvis129,
    // [1.7.30] Dictado/documentos/estudio de ejemplo.
    ...demoJarvis130,
    // [1.7.31] Jarvis de verdad de ejemplo.
    ...demoJarvis131,
    // [1.7.44] Mapa offline + ojo + mundo de ejemplo (demo).
    mapa: {"centro": {"nombre": "Aguascalientes", "lat": 21.8853, "lon": -102.2916, "x": 500.0, "y": 500.0}, "lugares": [{"nombre": "Centro / Plaza Patria", "lat": 21.8819, "lon": -102.2947, "tipo": "centro", "x": 492.5, "y": 508.8, "distancia_km": 0.5}, {"nombre": "Jesús María", "lat": 21.962, "lon": -102.3436, "tipo": "municipio", "x": 374.5, "y": 300.6, "distancia_km": 10.1}, {"nombre": "San Francisco de los Romo", "lat": 22.0722, "lon": -102.2722, "tipo": "municipio", "x": 546.8, "y": 14.1, "distancia_km": 20.9}, {"nombre": "Pabellón de Arteaga", "lat": 22.1494, "lon": -102.2764, "tipo": "municipio", "x": 536.7, "y": 0.0, "distancia_km": 29.4}, {"nombre": "Calvillo", "lat": 21.8469, "lon": -102.7186, "tipo": "municipio", "x": 0.0, "y": 599.8, "distancia_km": 44.3}, {"nombre": "Aeropuerto AGU", "lat": 21.7056, "lon": -102.3178, "tipo": "aeropuerto", "x": 436.8, "y": 967.2, "distancia_km": 20.2}, {"nombre": "Parque Rodolfo Landeros", "lat": 21.8836, "lon": -102.2669, "tipo": "parque", "x": 559.6, "y": 504.4, "distancia_km": 2.6}, {"nombre": "Isla San Marcos", "lat": 21.8625, "lon": -102.3242, "tipo": "parque", "x": 421.3, "y": 559.3, "distancia_km": 4.2}], "destino": null, "modo": "offline", "tiles_url": null, "nota": "Mapa esquemático offline; no es tu ubicación en vivo."},
    ojo: { activo: false, camara_real: false, indicador_visible: false, grabando: false, opt_in: false, motivo: 'Ojo apagado · cámara sin usar', alertas: [] },
    mundo: { activo: true, internet_permitido: false, capas: ['terremotos', 'vuelos', 'satelites', 'radio'], gods_eye: { activo: true, internet_permitido: false, instalado: false, corriendo: false, fase: 'apagado', url: null, destino: { nombre: 'Aguascalientes', lat: 21.8853, lon: -102.2916 }, atribucion: "God's Eye View de Bilawal Sidhu (MIT)" } },
  },
  jarvisWake: true,
  // [1.5.0 vision] Visión: en demo el modelo no está instalado.
  vision: {
    ready: false, model: '', label: 'MATEO Visión Qwen2-VL 7B',
    model_installed: false, mmproj_installed: false,
  },
  // [/1.5.0 vision]
  imageCatalog: [
    {
      id: 'sd15', label: 'Stable Diffusion 1.5', kind: 'image',
      repo: 'runwayml/stable-diffusion-v1-5', license: 'CreativeML Open RAIL-M',
      size_gb: 4.3, min_vram_gb: 4, recommended_vram_gb: 8,
      note: 'Genera imágenes a partir de texto, en local y sin internet. '
        + 'El modelo de difusión más documentado; 512x512 por defecto.',
      files: ['model_index.json', 'scheduler/scheduler_config.json',
        'text_encoder/config.json', 'text_encoder/model.safetensors',
        'tokenizer/merges.txt', 'tokenizer/special_tokens_map.json',
        'tokenizer/tokenizer_config.json', 'tokenizer/vocab.json',
        'unet/config.json', 'unet/diffusion_pytorch_model.safetensors',
        'vae/config.json', 'vae/diffusion_pytorch_model.safetensors'],
      sha256_verified: false,
    },
  ],
  recommended: { general: 'qwen3-14b', coder: 'coder-14b' },
  defaultFirstModel: 'mini-general',
  // [1.7.66] En demo no se mide velocidad: sin modelo real no hay
  // cifra honesta que enseñar.
  speedTest: {
    estado: 'demo', modelo: '',
    mensaje: 'Modo demostración: la velocidad se mide en la app real, '
      + 'con tu modelo instalado y en tu PC. Aquí no se inventan cifras.',
  },
  tablaRequisitos: [{"id": "mini-general", "label": "MATEO Mini General 1.5B", "size_gb": 1.2, "ram_min_gb": 4, "ram_recomendada_gb": 8, "vram_gpu_completa_gb": 2.2, "corre_en_cpu": true}, {"id": "balanced-general", "label": "MATEO Balanced General 3B", "size_gb": 2.27, "ram_min_gb": 8, "ram_recomendada_gb": 16, "vram_gpu_completa_gb": 3.3, "corre_en_cpu": true}, {"id": "qwen3-8b", "label": "MATEO Qwen3 8B", "size_gb": 4.68, "ram_min_gb": 12, "ram_recomendada_gb": 24, "vram_gpu_completa_gb": 5.7, "corre_en_cpu": true}, {"id": "qwen3-14b", "label": "MATEO Qwen3 14B", "size_gb": 8.38, "ram_min_gb": 20, "ram_recomendada_gb": 32, "vram_gpu_completa_gb": 9.4, "corre_en_cpu": true}, {"id": "qwen3-32b", "label": "MATEO Qwen3 32B", "size_gb": 18.4, "ram_min_gb": 32, "ram_recomendada_gb": 48, "vram_gpu_completa_gb": 19.4, "corre_en_cpu": true}],
  currentModel: 'mateo-coder-7b-q5_k_m',
  currentChat: '1',
  engine: { running: true, online: true, model: 'mateo-coder-7b-q5_k_m' },
  runtime: { installed: true, size_gb: 0.2, splitter: true },
  hardware: { ram_gb: 32, vram_gb: 8 },
  hardwareText:
    'CPU: AMD Ryzen 7 5700 (8 núcleos / 16 hilos)\n' +
    'RAM: 32 GB\nGPU: NVIDIA RTX 5060 · 8 GB VRAM\n' +
    'Perfil recomendado: Recomendado (7B/8B Q5_K_M)',
  stats: { chats: 3, messages: 24, memories: 2, tasks: 1 },
  knowledge: {
    stats: { chunks: 128, documents: 4, chars: 210000 },
    documents: [{ path: 'manual.pdf', chunks: 64, chars: 120000 }],
  },
  clima: { enabled: false, ciudad: 'Aguascalientes' },
  lan: { enabled: false, port: 8765, listening: false, codigo: '', sesiones: [], url: '' },
  wakeTrain: { muestras: { positivas: 0, negativas: 0, total: 0 }, modelo: false, listo: false, razones: [], umbral: 0.5 },
  kokoro: { ready: false, installed: false, model_downloaded: false, voices: ['ef_dora', 'em_alex', 'em_santa'], note: 'Español peninsular, Apache-2.0.' },
  memoriaLarga: { enabled: true, count: 2 },
  // [1.7.30] Estados de ejemplo para Ajustes (marcados demo).
  gestosLibs: demoJarvis130.gestos_libs,
  dictado: demoJarvis130.dictado,
  documentos: demoJarvis130.documentos,
  estudio: demoJarvis130.estudio,
  respaldoCifrado: { cripto: true, descarga_mb: 3.4 },
  // [1.7.31] Jarvis de verdad (demo marcado).
  jarvisVerdad: demoJarvis131.jarvis_verdad,
  memories: [
    { id: 'm1', content: 'Prefiere respuestas en español' },
    { id: 'm2', content: 'Código siempre comentado' },
  ],
  tasks: [
    { id: 't1', content: 'Revisar el módulo de pagos', done: 0 },
    { id: 't2', content: 'Escribir las pruebas del almacén', done: 1 },
  ],
  backups: [],
  snapshots: [],
  settings: {
    temperature: 0.7, top_p: 0.95, repeat_penalty: 1.1, max_tokens: 2048, num_ctx: 8192,
    profile: 'Programador', autoname: true, knowledge_enabled: true, knowledge_sources: 5,
    terminal: false, keyConfigured: true, websearch: false, // [1.5.0 busqueda]
    hotkey: 'ctrl+alt+m', hotkey_enabled: true, // [1.6.0 atajo global]
    bot_private: false, bot_allowed_discord_ids: '', bot_allowed_telegram_ids: '', // [1.6.2 bot privado (N-06)]
    clima_enabled: false, clima_ciudad: 'Aguascalientes',
    lan_enabled: false, lan_port: 8765, memoria_enabled: true,
    // [1.7.28] Diseño Jarvis (espejo de core/config.py).
    jarvis_pildora: true, jarvis_pildora_click_through: false,
    jarvis_tema: 'cian', jarvis_nucleo: 'esfera',
    // [1.7.29] Personalidad y módulos Jarvis. Gestos apagado por
    // defecto (cámara); centinela/rutinas encendidos solo para que la
    // demo enseñe sus paneles con datos marcados como demo.
    jarvis_personalidad: 'jarvis', jarvis_centinela: true,
    jarvis_gestos: false, jarvis_rutinas_aprendidas: true,
    // [1.7.30] Ventanas/dictado/documentos/estudio (demo encendidos
    // solo para enseñar las tarjetas; en real dictado y documentos
    // nacen apagados).
    jarvis_ventanas: true, dictado_enabled: true,
    dictado_hotkey: 'ctrl+alt+d', documentos_enabled: true,
    documentos_carpetas: ['C:\\Users\\usuario\\Documents'],
    estudio_enabled: true,
    // [1.7.31] Jarvis de verdad: todo apagado salvo calendario.
    jarvis_bandeja: false, jarvis_siempre_despierto: false,
    jarvis_arranque_windows: false, jarvis_solo_mi_voz: false,
    jarvis_cara: false, casa_enabled: false, casa_url: '',
    calendario_enabled: true, correo_enabled: false,
    proactivo_enabled: false, proactivo_silencio_inicio: '22:30',
    proactivo_silencio_fin: '07:30', jarvis_salida_audio: '',
    jarvis_modo_bocina: false, jarvis_autorreparacion: false,
    // [1.7.44] Jarvis Iron Man: opt-in apagado por defecto.
    jarvis_obs: false, jarvis_obs_puerto: 4455,
    jarvis_clic_descripcion: false, jarvis_piloto_navegador: false,
    jarvis_presencia: false, jarvis_preparar_pc: false,
    jarvis_mapa: false, jarvis_mapa_tiles: false,
    jarvis_ojo_camara: false, jarvis_mcp: false,
    jarvis_satelites: false, jarvis_ojo_mundo: false,
    jarvis_ojo_mundo_internet: false,
    jarvis_gods_eye: false, jarvis_gods_eye_internet: false,
    // [1.7.53] Menú lateral escondido por defecto, como en la app real.
    menu_oculto: true,
    // [1.7.66] En demo el tutorial no sale solo (?tutorial=1 lo abre).
    tutorial_visto: true,
  },
  // [1.6.2 bot privado (N-06)] Estado del bot en el modo demostración:
  // público por defecto, con el mismo aviso que `PUBLIC_MODE_WARNING` en
  // `services/bot.py` para que la tarjeta se vea como en la app real.
  bot: {
    private: false, privateSource: 'off', discordIds: [], telegramIds: [],
    warning: 'ADVERTENCIA: el bot está en modo público. Cualquiera que encuentre tu bot puede usar tu modelo local (consume CPU/GPU y RAM de tu PC). Activa el modo privado con BOT_PRIVATE=1, con --private o en Ajustes → Bot, y autoriza solo tus IDs de usuario.',
  },
  // [1.6.0 atajo global] Estado del atajo en el modo demostración.
  hotkey: {
    available: true, enabled: true, registered: true, combination: 'ctrl+alt+m',
    error: '', platform: 'win32', reason: '',
    options: [
      { value: 'ctrl+alt+m', label: 'Ctrl + Alt + M' },
      { value: 'ctrl+alt+n', label: 'Ctrl + Alt + N' },
      { value: 'ctrl+alt+q', label: 'Ctrl + Alt + Q' },
      { value: 'ctrl+shift+m', label: 'Ctrl + Mayús + M' },
      { value: 'alt+shift+m', label: 'Alt + Mayús + M' },
      { value: 'ctrl+alt+espacio', label: 'Ctrl + Alt + Espacio' },
    ],
    default: 'ctrl+alt+m',
  },
  terminalExamples: [
    { command: 'git status', description: 'Estado del repositorio' },
    { command: 'pytest -q', description: 'Ejecutar las pruebas' },
  ],
  terminalOutput: 'Sin salida todavía.',
  features: [],
  profiles: ['Programador', 'Profesor', 'Investigador', 'General', 'Rápido', 'Profundo', 'Roblox'],
  paths: { knowledge: '~/MATEO/conocimiento', backups: '~/MATEO/copias', models: '~/MATEO/modelos', data: '~/MATEO/datos' },
  toolCatalog: [
    { name: 'buscar_conocimiento', description: 'Busca en tus documentos indexados' },
    { name: 'leer_archivo', description: 'Lee un archivo del proyecto abierto' },
    { name: 'listar_archivos', description: 'Enumera los archivos de una carpeta' },
  ],
  toolsEnabled: true,
  api: { enabled: false, port: 8080, keyConfigured: true, endpoint: 'http://127.0.0.1:8080/v1', live: false },
  project: { path: '', name: '', files: 0 },
  attachments: [],
  toolMode: 'auto',
  lastRoute: 'general',
};
