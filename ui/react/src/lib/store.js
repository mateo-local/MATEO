/**
 * Estado de la interfaz.
 *
 * Una store mínima sobre `useSyncExternalStore`: no hace falta Redux ni
 * Context para esto, y así ningún componente se re-renderiza si no ha cambiado
 * lo suyo. El texto que llega por streaming NO vive aquí: cambia decenas de
 * veces por segundo y solo lo necesita la burbuja en curso, así que lo guarda
 * el componente del chat.
 */

import { useSyncExternalStore } from 'react';
import { bridge, conectar, esDemo, on } from './bridge.js';
import { normalizarDatos, textoSeguro } from './normalizar.js';

const inicial = {
  data: null,
  listo: false,
  demo: false,
  errorPuente: null,
  page: 'chat',
  busy: false,
  toasts: [],
  palette: false,
  drawer: false,
  // [1.7.61] Sin modo blanco: la app es siempre oscura cálida.
  theme: 'dark',
  progress: null,
  hf: { results: [], files: [], status: '', repo: '' },
  health: [],
  dev: { output: '', status: 'Listo' },
  toolActivity: null,
  // [1.6.0 voz] Estado de la conversación por voz (llega por `voiceChat`).
  voiceChat: null,
  // [1.7.28] Clic en la píldora flotante: abrir página Jarvis + HUD.
  // Es un contador-pedido que VoiceChat consume al montar.
  jarvisHudPedido: 0,
  onboardingOmitido: localStorage.getItem('mateoOnboardingOmitido') === '1',
  // [1.7.66] Tutorial de 3 pasos: abierto a mano desde Ayuda, Ajustes
  // o la bienvenida. Al primer arranque lo abre App si
  // `settings.tutorial_visto` aún es false.
  tutorialAbierto: false,
  editando: null,
  // «Nueva conversación» en curso: mientras el backend no devuelve el chat
  // nuevo, otro clic crearía un segundo chat (ver `nuevaConversacion`).
  creandoChat: false,
  // Mensaje que no se pudo enviar porque no hay modelo local instalado. No
  // se guarda en BD: vive en la sesión y se muestra como borrador en el hilo.
  borrador: null,
  // [1.7.52] Texto que una herramienta (Resumir, Traducir, Ideas) deja
  // listo en el compositor del chat. Lleva nonce para que repetir la
  // misma herramienta vuelva a precargarlo.
  textoPendiente: null,
};

let estado = inicial;
const suscriptores = new Set();

export function getSnapshot() {
  return estado;
}

function emitir() {
  for (const fn of suscriptores) fn();
}

export function set(patch) {
  estado = { ...estado, ...patch };
  emitir();
}

export function suscribir(fn) {
  suscriptores.add(fn);
  return () => suscriptores.delete(fn);
}

/** Hook principal. */
export function useStore() {
  return useSyncExternalStore(suscribir, getSnapshot, getSnapshot);
}

/* ------------------------------------------------------------------ acciones */

export const acciones = {
  setPage(page) {
    set({ page, drawer: false, palette: false });
  },

  setTheme() {
    // [1.7.61] Modo blanco eliminado: cualquier intento (preferencia
    // guardada vieja, enlace ?tema=claro, código heredado) migra a
    // oscuro cálido y limpia la clave vieja.
    set({ theme: 'dark' });
    document.documentElement.dataset.theme = 'dark';
    try { localStorage.removeItem('mateoTema'); } catch { /* sin almacenamiento */ }
  },

  /**
   * Aplica un ajuste en el estado local al instante (optimista).
   *
   * Antes el interruptor solo se movía cuando el backend devolvía el estado
   * completo tras guardar (`setSetting` → `emit_state()` en `webstudio.py`):
   * en la VM sin GPU ese viaje de ida y vuelta con el estado entero se veía
   * como ~2 s con el interruptor todavía en OFF aunque `settings.json` ya
   * dijera `true`. Ahora el valor se pinta al momento del clic y la emisión
   * del backend solo lo confirma: si difiriera, el estado real manda.
   * `tools_enabled` y la API no viven en `settings`, sino en sus propias
   * claves del estado, por eso el mapa.
   */
  aplicarAjuste(clave, valor) {
    const data = estado.data;
    if (!data) return;
    if (clave === 'tools_enabled') {
      set({ data: { ...data, toolsEnabled: valor } });
      return;
    }
    if (clave === 'api_enabled' || clave === 'api_port') {
      const campo = clave === 'api_enabled' ? 'enabled' : 'port';
      set({ data: { ...data, api: { ...(data.api || {}), [campo]: valor } } });
      return;
    }
    set({ data: { ...data, settings: { ...(data.settings || {}), [clave]: valor } } });
  },

  toast(mensaje, kind = 'info') {
    const id = Math.random().toString(36).slice(2);
    set({ toasts: [...estado.toasts, { id, mensaje, kind }] });
    // (1.7.17, C-B1) Los errores NO se auto-descartan: un PermissionError
    // al borrar o un fallo de descarga desaparecia en 4,2 s sin dejar
    // rastro. El error queda visible hasta que el usuario lo cierra con
    // un clic (el componente Toasts ya lo permite). Los demas toasts
    // siguen yendose solos a los 4,2 s.
    if (kind !== 'error') {
      setTimeout(() => acciones.quitarToast(id), 4200);
    }
  },

  quitarToast(id) {
    set({ toasts: estado.toasts.filter(t => t.id !== id) });
  },

  setPalette(abierto) {
    set({ palette: abierto });
  },

  setDrawer(abierto) {
    set({ drawer: abierto });
  },

  omitirOnboarding() {
    // (1.6.18) El estado va PRIMERO y el setItem con try/catch: la
    // app se carga por file:// sin perfil persistente ni
    // LocalStorageEnabled, así que el setItem puede lanzar; antes era
    // la primera línea sin try/catch y si lanzaba el set() nunca
    // corría y el clic quedaba muerto. Sin persistencia la omisión
    // solo vale esta sesión y el onboarding reaparece al reabrir.
    set({ onboardingOmitido: true, page: 'models' });
    try {
      localStorage.setItem('mateoOnboardingOmitido', '1');
    } catch {
      // Sin almacenamiento local: no persiste entre sesiones.
    }
    acciones.toast('Elige un modelo y pulsa Instalar. Se descarga una sola vez.');
  },

  setEditando(indice) {
    set({ editando: indice });
  },

  /**
   * Nueva conversación con guardia contra el doble clic.
   *
   * El backend es asíncrono: el segundo clic llegaba antes de que el estado
   * volviera con el chat nuevo y se creaban dos chats. Mientras uno se está
   * creando, los demás intentos se ignoran y el botón queda desactivado.
   * La guardia se libera al llegar el `currentChat` nuevo (ver `on('state')`
   * en `arrancar`) o a los 4 s si el estado no llega.
   */
  nuevaConversacion() {
    if (estado.creandoChat) return;
    set({ creandoChat: true });
    bridge.newChat();
    setTimeout(() => { if (estado.creandoChat) set({ creandoChat: false }); }, 4000);
  },

  pedirHudJarvis() {
    set({ page: 'voiceChat', drawer: false,
          jarvisHudPedido: estado.jarvisHudPedido + 1 });
  },

  consumirHudJarvis() {
    if (estado.jarvisHudPedido) set({ jarvisHudPedido: 0 });
  },

  setBorrador(borrador) {
    set({ borrador });
  },

  limpiarBorrador() {
    set({ borrador: null });
  },

  /** [1.7.52] Herramienta de texto: va al chat y precarga el compositor. */
  usarHerramienta(texto) {
    set({
      page: 'chat', drawer: false, palette: false,
      textoPendiente: { texto, nonce: Date.now() },
    });
  },

  consumirTextoPendiente() {
    if (estado.textoPendiente) set({ textoPendiente: null });
  },

  /**
   * [1.7.53] Menú lateral escondido: Mateo pidió que no se vean todas
   * las opciones. Nace escondido, se abre con el botón de la cabecera
   * y el estado se recuerda en settings.json (lo guarda el motor; el
   * localStorage por file:// no persiste entre sesiones).
   */
  setMenuOculto(oculto) {
    acciones.aplicarAjuste('menu_oculto', oculto);
    bridge.setSetting('menu_oculto', String(oculto));
  },

  alternarMenu() {
    const oculto = estado.data?.settings?.menu_oculto ?? true;
    acciones.setMenuOculto(!oculto);
  },

  /** [1.7.66] Tutorial corto: reabrible desde Ayuda y Ajustes. */
  abrirTutorial() {
    set({ tutorialAbierto: true, palette: false, drawer: false });
  },

  cerrarTutorial() {
    // Saltarlo o terminarlo cuenta como visto: no vuelve a salir solo
    // al arrancar. El ajuste lo guarda el motor (settings.json).
    set({ tutorialAbierto: false });
    acciones.aplicarAjuste('tutorial_visto', true);
    bridge.setSetting('tutorial_visto', 'true');
  },
};

/* ------------------------------------------------------------------- arranque */

let arrancado = false;

export async function arrancar() {
  if (arrancado) return;
  arrancado = true;

  document.documentElement.dataset.theme = 'dark';
  try { localStorage.removeItem('mateoTema'); } catch { /* sin almacenamiento */ }

  on('state', parcial => {
    // El backend omite `messages` cuando no han cambiado (payload 99 % más
    // pequeño), así que se mezcla en vez de sustituir. La mezcla SÍ sustituye
    // `chats`/`trash` cuando vienen en el parcial: si la lista no se repinta
    // tras renombrar o borrar, es que el evento no llegó o no traía la lista
    // (ver `bridge.js`: tras cada mutación de chats se pide `refreshState`).
    const anterior = estado.data?.currentChat;
    const datos = { ...(estado.data || {}), ...normalizarDatos(parcial) };
    // Un `currentChat` distinto significa que el chat nuevo ya existe: se
    // libera el botón de «Nueva conversación».
    const creado = estado.creandoChat && parcial.currentChat !== undefined
      && parcial.currentChat !== anterior;
    set({ data: datos, listo: true, ...(creado ? { creandoChat: false } : {}) });
  });

  on('notice', texto => acciones.toast(textoSeguro(texto), 'ok'));
  // [1.7.58 P2] voiceStopped lleva el motivo si la voz falló de
  // verdad; cadena vacía = sonó o se paró a propósito, sin aviso.
  on('voiceStopped', texto => {
    if (texto) acciones.toast(textoSeguro(texto), 'error');
  });
  on('failed', texto => {
    // (1.7.17, C-B5) Tras un fallo el progreso no queda clavado en el
    // ultimo porcentaje: se limpia y el error queda en el toast.
    set({ busy: false, toolActivity: null, progress: null });
    acciones.toast(textoSeguro(texto), 'error');
  });
  on('finished', () => set({ busy: false, toolActivity: null }));
  on('progress', p => set({ progress: normalizarDatos(p) }));
  on('toolUsed', t => set({ toolActivity: normalizarDatos(t) }));
  // [1.6.0 voz] Estado de la conversación por voz continua.
  on('voiceChat', vc => set({ voiceChat: normalizarDatos(vc) }));
  on('health', lista => set({ health: normalizarDatos(lista) }));
  on('devToken', texto => set({ dev: { output: textoSeguro(texto), status: 'Generando…' } }));
  on('devResult', texto => set({ dev: { output: textoSeguro(texto), status: 'Completado' } }));
  on('hfResults', json => {
    const results = normalizarDatos(json.results || json || []);
    set({ hf: { ...estado.hf, results, status: `${results.length} resultados` } });
  });
  on('hfFiles', json => {
    const files = normalizarDatos(json.files || json || []);
    set({ hf: { ...estado.hf, files, repo: json.repo || estado.hf.repo } });
  });

  const demo = await conectar();
  if (demo?.errorPuente) {
    // [1.7.50] App real sin puente: error visible, jamás datos demo.
    set({ listo: true, errorPuente: demo.errorPuente });
    return;
  }
  if (demo) {
    // Parámetros de desarrollo, solo en modo demostración: permiten abrir la
    // interfaz en cada estado sin simularlo a mano.
    //   ?vacio=1 · ?onboarding=1 · ?tema=claro · ?pagina=models
    const params = new URLSearchParams(location.search);
    // [1.7.61] ?tema=claro ya no existe: siempre oscuro cálido.

    let inicialDemo = demo;
    if (params.get('onboarding') === '1') inicialDemo = { ...demo, firstRun: true };
    if (params.get('vacio') === '1') inicialDemo = { ...demo, messages: [], currentChat: null };
    // [1.7.25 Jarvis] ?jarvis=esperando|escuchando|pensando|hablando
    // abre la pantalla Jarvis en ese estado (capturas y revisión).
    const estadoJarvis = params.get('jarvis');
    if (estadoJarvis) {
      // [1.7.28] ?temaJarvis=dorado|rojo &nucleo=aro &media=1 para
      // capturas/revisión del diseño sin PC real detrás. La imagen
      // de la Media Bay demo es un SVG local de ejemplo, etiquetado.
      const temaJarvis = params.get('temaJarvis') || 'cian';
      const nucleoJarvis = params.get('nucleo') || 'esfera';
      const mediaDemo = params.get('media') === '1' ? {
        id: 1, tipo: 'captura', titulo: 'Tu pantalla',
        detalle: 'Ejemplo de demostración: aquí va lo que Jarvis vio, sin guardarse.',
        guardada: false,
        imagen: 'data:image/svg+xml;utf8,' + encodeURIComponent(
          '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="540">'
          + '<rect width="960" height="540" fill="#0c1219"/>'
          + '<rect x="60" y="60" width="520" height="340" fill="#101a24" stroke="#2a3d4d"/>'
          + '<rect x="620" y="60" width="280" height="200" fill="#0a0f16" stroke="#2a3d4d"/>'
          + '<text x="90" y="120" fill="#9db4c0" font-family="sans-serif" font-size="28">Ventana de ejemplo</text>'
          + '<text x="90" y="170" fill="#67e8f9" font-family="sans-serif" font-size="22">Media Bay · demo</text>'
          + '</svg>'),
      } : null;
      const turnoDemo = [
        { role: 'user', text: 'buenos días' },
        { role: 'assistant', text: 'Buenos días, Mateo. Hoy es jueves y la PC va tranquila: procesador al 12 %, memoria al 43 %, 210 GB libres en disco.' },
      ];
      inicialDemo = {
        ...inicialDemo,
        voiceChat: {
          state: estadoJarvis,
          partial: estadoJarvis === 'esperando' ? '' : 'buenos días',
          history: estadoJarvis === 'esperando' ? [] : turnoDemo,
          error: '', missing: [], ttsEngine: 'piper', wakeWord: true,
          awake: estadoJarvis !== 'esperando',
          micLevel: estadoJarvis === 'escuchando' ? 0.72 : 0,
          speechHeard: estadoJarvis === 'escuchando',
          reminders: [{ texto: 'sacar la basura', tipo: 'recordatorio', segundos: 540 }],
          tema: temaJarvis, nucleo: nucleoJarvis, media: mediaDemo,
          colorEstado: estadoJarvis === 'pensando'
            || estadoJarvis === 'transcribiendo' ? 'dorado'
            : estadoJarvis === 'parado' ? 'gris' : 'cian',
          checklist: [
            { id: 'microfono', etiqueta: 'Micrófono', estado: 'sin_comprobar', detalle: 'Modo demostración' },
            { id: 'modelo', etiqueta: 'Modelo local', estado: 'sin_comprobar', detalle: 'Modo demostración' },
            { id: 'voz', etiqueta: 'Voz de respuesta', estado: 'sin_comprobar', detalle: 'Modo demostración' },
            { id: 'memoria', etiqueta: 'Memoria larga', estado: 'sin_comprobar', detalle: 'Modo demostración' },
            { id: 'wake', etiqueta: 'Activación «MATEO»', estado: 'sin_comprobar', detalle: 'Modo demostración' },
          ],
        },
        settings: { ...(inicialDemo.settings || {}),
                    jarvis_tema: temaJarvis, jarvis_nucleo: nucleoJarvis },
      };
    }

    // `?mensajes=200` genera un historial largo para medir cómo se comporta el
    // hilo con uso real. Solo en modo demostración.
    const cuantos = Number(params.get('mensajes') || 0);
    if (cuantos > 0) {
      const generados = [];
      for (let i = 0; i < cuantos; i++) {
        generados.push({ role: 'user', content: `Pregunta ${i} sobre cómo organizar el proyecto` });
        generados.push({
          role: 'assistant',
          content: [
            'Te propongo empezar por lo pequeño.',
            '',
            '- **Datos**: acceso a SQLite',
            '- **Dominio**: las reglas',
            '- **Interfaz**: la ventana',
            '',
            '```python',
            'class Repositorio:',
            '    def guardar(self, nota):',
            '        ...',
            '```',
          ].join('\n'),
        });
      }
      inicialDemo = { ...inicialDemo, messages: generados };
    }

    // [1.7.56] ?objetos=1 — regresión del error #31: simula el backend
    // real mandando objetos donde la demo manda strings (error
    // {message}, modelo {label}, copia sin nombre, aviso {mensaje}…).
    // Tras normalizar, ninguna página debe caer.
    if (params.get('objetos') === '1') {
      const obj = texto => ({ message: texto });
      inicialDemo = {
        ...inicialDemo,
        currentModel: { label: inicialDemo.currentModel },
        models: (inicialDemo.models || []).map(m => ({ label: m })),
        profiles: (inicialDemo.profiles || []).map(p => ({ label: p })),
        hardwareText: obj('Equipo de prueba · 32 GB de RAM'),
        hotkey: { ...(inicialDemo.hotkey || {}), available: true,
                  error: obj('Esa combinación ya la usa otra aplicación.') },
        bot: { ...(inicialDemo.bot || {}), warning: obj('Aviso del bot de prueba.') },
        tts: { ...(inicialDemo.tts || {}),
               integrity_note: obj('Nota de integridad de prueba.') },
        memories: (inicialDemo.memories || []).map(m => ({ ...m, content: obj(m.content) })),
        tasks: (inicialDemo.tasks || []).map(t => ({ ...t, content: obj(t.content) })),
        backups: [{ size_mb: 12 }, { name: obj('copia-de-prueba.zip'), size_mb: 8 }],
        messages: (inicialDemo.messages || []).map(m => ({ ...m, content: obj(m.content) })),
        voiceChat: {
          ...(inicialDemo.voiceChat || {}),
          error: obj('Error de voz de prueba al detener.'),
          partial: obj('buenos días'),
          history: [{ role: 'user', text: obj('buenos días') },
                    { role: 'assistant', text: { texto: 'Buenos días, Mateo.' } }],
          missing: [{ code: 'sin_modelo', message: obj('Falta un modelo de prueba.') }],
        },
      };
    }

    set({
      data: normalizarDatos(inicialDemo),
      listo: true,
      demo: true,
      page: params.get('pagina') || 'chat',
      // [1.7.66] ?tutorial=1 abre el tutorial para capturas/revisión.
      tutorialAbierto: params.get('tutorial') === '1',
    });
  }
}

export { bridge, esDemo };
