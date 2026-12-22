/**
 * Puente con el backend de Python.
 *
 * En producción corre dentro de QtWebEngine: `qrc:///qtwebchannel/qwebchannel.js`
 * publica `QWebChannel` y `qt.webChannelTransport`, y el objeto expuesto se
 * llama `backend`. Fuera de Qt (un navegador normal, para diseñar) no existe
 * nada de eso, así que entra en modo demostración y responde con datos de
 * ejemplo. Así la interfaz se puede abrir y probar sin lanzar la aplicación.
 *
 * El contrato es el mismo que tenía `ui/web/app.js`: 58 métodos y 14 señales,
 * con los mismos nombres y los mismos argumentos. `tests/test_ui.py` comprueba
 * que cada llamada de aquí tiene su `@Slot` en `webstudio.py`.
 */

import { demoJarvis129, demoJarvis130, demoJarvis131, demoState } from './demoState.js';

let backend = null;
let modoDemo = false;

const oyentes = new Map();

/** Emite un evento a quien esté suscrito. */
function emitir(evento, ...args) {
  const lista = oyentes.get(evento);
  if (!lista) return;
  for (const fn of [...lista]) fn(...args);
}

/** Suscribe a una señal del backend. Devuelve la función para desuscribirse. */
export function on(evento, fn) {
  if (!oyentes.has(evento)) oyentes.set(evento, new Set());
  oyentes.get(evento).add(fn);
  return () => oyentes.get(evento)?.delete(fn);
}

/* [1.7.50] La app real NUNCA cae en demo en silencio. En la PC de
 * Mateo la 1.7.49 enseñó chats, alertas y versión «demo» porque
 * cualquier fallo del puente (transporte Qt aún no inyectado, una
 * señal ausente, un timeout) caía al mismo catch que el navegador
 * de diseño. Ahora: dentro de QtWebEngine se espera/reintenta el
 * puente y, si aun así no conecta, se devuelve un error visible
 * con botón de reintento. El modo demo solo existe fuera de Qt
 * (navegador normal, capturas de diseño). */
const esQtWebEngine = () => /QtWebEngine/i.test(navigator.userAgent || '')
  || Boolean(window.qt && window.qt.webChannelTransport);

const esperar = ms => new Promise(r => setTimeout(r, ms));

/** Espera a que Qt inyecte el transporte (puede tardar tras cargar). */
async function esperarTransporteQt(limiteMs = 15000) {
  const inicio = Date.now();
  while (Date.now() - inicio < limiteMs) {
    if (window.qt && window.qt.webChannelTransport) return true;
    await esperar(120);
  }
  return Boolean(window.qt && window.qt.webChannelTransport);
}

/** Carga el script del canal si estamos dentro de Qt. */
function cargarQWebChannel() {
  return new Promise((resolver, rechazar) => {
    if (typeof window.QWebChannel !== 'undefined') return resolver();
    if (!window.qt || !window.qt.webChannelTransport) return rechazar(new Error('sin Qt'));
    const script = document.createElement('script');
    script.src = 'qrc:///qtwebchannel/qwebchannel.js';
    script.onload = () => resolver();
    script.onerror = () => rechazar(new Error('no se pudo cargar qwebchannel'));
    document.head.appendChild(script);
  });
}

function abrirCanal() {
  return new Promise((resolver, rechazar) => {
    const espera = setTimeout(() => rechazar(new Error('timeout')), 8000);
    new window.QWebChannel(window.qt.webChannelTransport, canal => {
      clearTimeout(espera);
      if (!canal.objects.backend) {
        rechazar(new Error('sin objeto backend'));
        return;
      }
      backend = canal.objects.backend;
      resolver();
    });
  });
}

/** Conecta una señal si existe; una ausente no tumba todo el puente. */
function conectarSenal(nombre, fn) {
  try {
    if (backend[nombre] && typeof backend[nombre].connect === 'function') {
      backend[nombre].connect(fn);
    }
  } catch {
    // Señal no disponible en esta versión del backend: se sigue sin ella.
  }
}

/**
 * Arranca la conexión. Resuelve a `null` con el backend real, al
 * estado demo solo fuera de Qt, o a `{ errorPuente }` si la app
 * real no pudo conectar (nunca datos de ejemplo en uso real).
 */
export async function conectar() {
  if (!esQtWebEngine()) {
    modoDemo = true;
    return demoState;
  }
  let ultimoError = null;
  for (let intento = 0; intento < 3; intento += 1) {
    try {
      if (!await esperarTransporteQt(intento === 0 ? 15000 : 4000)) {
        throw new Error('Qt no inyectó el transporte del puente');
      }
      await cargarQWebChannel();
      await abrirCanal();
      // Señales. Se reemiten con nombre corto para que los componentes no
      // dependan de la forma exacta del canal.
      conectarSenal('stateChanged', json => emitir('state', JSON.parse(json)));
      conectarSenal('token', texto => emitir('token', texto));
      conectarSenal('streamReset', () => emitir('streamReset'));
      conectarSenal('finished', texto => emitir('finished', texto));
      conectarSenal('failed', texto => emitir('failed', texto));
      conectarSenal('notice', texto => emitir('notice', texto));
      conectarSenal('progress', json => emitir('progress', JSON.parse(json)));
      conectarSenal('hfResults', json => emitir('hfResults', JSON.parse(json)));
      conectarSenal('hfFiles', json => emitir('hfFiles', JSON.parse(json)));
      conectarSenal('imageGenerated', path => emitir('imageGenerated', path));
      conectarSenal('imagePicked', path => emitir('imagePicked', path));
      conectarSenal('toolUsed', json => emitir('toolUsed', JSON.parse(json)));
      conectarSenal('healthResult', json => emitir('health', JSON.parse(json)));
      conectarSenal('devToken', texto => emitir('devToken', texto));
      conectarSenal('devResult', texto => emitir('devResult', texto));
      conectarSenal('previewResult', json => emitir('previewResult', JSON.parse(json)));
      conectarSenal('compareToken', json => emitir('compareToken', JSON.parse(json)));
      conectarSenal('compareFinished', json => emitir('compareFinished', JSON.parse(json)));
      conectarSenal('voiceStopped', texto => emitir('voiceStopped', texto));
      conectarSenal('voiceTranscribed', texto => emitir('voiceTranscribed', texto));
      conectarSenal('voiceChatUpdate', json => emitir('voiceChat', JSON.parse(json)));
      backend.initialize();
      return null;
    } catch (error) {
      ultimoError = error;
      backend = null;
      await esperar(600);
    }
  }
  return {
    errorPuente: 'MATEO no pudo conectar la interfaz con el motor local. '
      + 'Cierra y vuelve a abrir la aplicación; si sigue así, mándale '
      + `una foto de esta pantalla a El Chapo. Detalle: ${ultimoError?.message || 'sin detalle'}.`,
  };
}

export const esDemo = () => modoDemo;

/** Llamada genérica. En modo demo delega en el simulador. */
function llamar(nombre, ...args) {
  if (modoDemo) return simular(nombre, ...args);
  if (!backend) return undefined;
  const fn = backend[nombre];
  if (typeof fn !== 'function') {
    console.warn(`[mateo] el backend no tiene el método ${nombre}`);
    return undefined;
  }
  return fn(...args);
}

/* ---------------------------------------------------------------- demostración */
/* Simula lo justo para poder ver la interfaz con vida: enviar un mensaje que
   se escribe solo, progreso de descarga y avisos. */
const RESPUESTA = [
  'Claro. Te propongo empezar por lo pequeño y crecer desde ahí.\n\n',
  '**Tres pasos concretos:**\n\n',
  '1. Define qué entra y qué no en el proyecto.\n',
  '2. Escribe la parte que no cambia: los datos y sus reglas.\n',
  '3. Deja la interfaz para el final, cuando ya sabes qué necesita.\n\n',
  '> Si algo no se puede explicar en una frase, todavía no está claro.\n\n',
  '```python\nclass Proyecto:\n    def __init__(self, nombre):\n        self.nombre = nombre\n```\n',
];

let temporizadores = [];

/** Foto del estado de la conversación por voz para el modo demo. */
function fotoConversacion(state, partial = '', history = []) {
  // [1.7.25 Jarvis] micLevel/reminders en la foto demo, como en el
  // backend real: el aro pulsa con el nivel mientras escucha.
  return {
    state, partial, history, error: '', missing: [], ttsEngine: 'sapi',
    wakeWord: true, awake: state !== 'esperando' && state !== 'parado',
    micLevel: state === 'escuchando' ? 0.72 : 0, speechHeard: state === 'escuchando',
    reminders: [{ texto: 'sacar la basura', tipo: 'recordatorio', segundos: 540 }],
    // [1.7.26 Jarvis] Demo sin telemetría inventada: null → «—».
    telemetry: null, visionReady: false, bargeIn: true, wakeInstant: false,
    // [1.7.28] Diseño: en demo el checklist se marca sin comprobar
    // (no hay PC real detrás) y no hay Media Bay que enseñar.
    tema: 'cian', nucleo: 'esfera', media: null,
    colorEstado: state === 'pensando' || state === 'transcribiendo'
      ? 'dorado' : state === 'parado' ? 'gris' : 'cian',
    checklist: [
      { id: 'microfono', etiqueta: 'Micrófono', estado: 'sin_comprobar', detalle: 'Modo demostración' },
      { id: 'modelo', etiqueta: 'Modelo local', estado: 'sin_comprobar', detalle: 'Modo demostración' },
      { id: 'voz', etiqueta: 'Voz de respuesta', estado: 'sin_comprobar', detalle: 'Modo demostración' },
      { id: 'memoria', etiqueta: 'Memoria larga', estado: 'sin_comprobar', detalle: 'Modo demostración' },
      { id: 'wake', etiqueta: 'Activación «MATEO»', estado: 'sin_comprobar', detalle: 'Modo demostración' },
    ],
    // [1.7.29] Mismos datos demo marcados que en `demoState` (galaxia,
    // centinela, gestos, sugerencia y despertar guiado de ejemplo).
    ...demoJarvis129,
    // [1.7.30] Dictado/documentos/estudio demo.
    ...demoJarvis130,
    // [1.7.31] Jarvis de verdad demo.
    ...demoJarvis131,
    // [1.7.44] Mapa/ojo/mundo demo no se pierden al iniciar Jarvis.
    mapa: demoState.voiceChat.mapa, ojo: demoState.voiceChat.ojo,
    mundo: demoState.voiceChat.mundo,
  };
}

/**
 * Copia mutable de las conversaciones de ejemplo.
 *
 * El simulador tiene que comportarse como el backend real y reflejar
 * renombrar, borrar, restaurar y crear: antes `renameChat`/`trashChat` no
 * emitían ningún estado y `newChat` emitía uno sin `chats`, así que en modo
 * demostración la barra lateral no se repintaba nunca tras esas acciones.
 * Se trabaja sobre copias para no tocar `demoState` (lo comparte `conectar`).
 */
let chatsDemo = null;
let memoriasDemo = null;
// [1.7.53] Ajustes demo mutables: guardar uno no revierte los demás
// (antes cada setSetting partía de demoState y deshacía el anterior).
let ajustesDemo = null;
let papeleraDemo = null;
let adjuntosDemo = null;
let contadorDemo = 0;
function estadoDemoChats() {
  if (!chatsDemo) {
    chatsDemo = demoState.chats.map(c => ({ ...c }));
    papeleraDemo = (demoState.trash || []).map(c => ({ ...c }));
  }
  return { chats: chatsDemo, trash: papeleraDemo };
}

function simular(nombre, ...args) {
  const limpiar = () => {
    temporizadores.forEach(clearTimeout);
    temporizadores = [];
  };

  switch (nombre) {
    case 'initialize':
    case 'refreshState':
      return undefined;

    case 'send':
    case 'editMessage':
    case 'regenerate': {
      limpiar();
      const texto = nombre === 'send' ? args[0] : RESPUESTA.join('');
      emitir('streamReset');
      if (nombre === 'send') {
        // El mensaje del usuario aparece al instante y luego llega la respuesta.
        emitir('state', { messages: [...demoState.messages, { role: 'user', content: texto }] });
      }
      let i = 0;
      const trozos = RESPUESTA.join('').match(/[\s\S]{1,7}/g) || [];
      const paso = () => {
        if (i >= trozos.length) {
          emitir('finished', RESPUESTA.join(''));
          return;
        }
        emitir('token', trozos[i++]);
        temporizadores.push(setTimeout(paso, 26));
      };
      temporizadores.push(setTimeout(paso, 420));
      return undefined;
    }

    case 'stop':
      limpiar();
      emitir('finished', '');
      return undefined;

    // [1.7.3 comparar] En modo demo no hay modelos reales que cargar: se
    // simulan dos respuestas distintas en secuencia (primero A y luego B,
    // como hace el backend real) para ver los dos paneles con vida.
    case 'compareModels': {
      limpiar();
      const a = String(args[0] || 'modelo A');
      const b = String(args[1] || 'modelo B');
      const respuestas = {
        a: 'Respuesta corta y directa: empieza por lo pequeño y crece desde ahí.\n\nTres pasos: define el alcance, escribe los datos y deja la interfaz para el final.',
        b: 'Respuesta más detallada, con contexto:\n\n1. Define qué entra y qué no en el proyecto.\n2. Escribe primero la parte que no cambia: los datos y sus reglas.\n3. Deja la interfaz para el final, cuando ya sabes qué necesita.\n\nSi algo no se puede explicar en una frase, todavía no está claro.',
      };
      const cola = [];
      for (const [lado, texto] of [['a', respuestas.a], ['b', respuestas.b]]) {
        for (const trozo of texto.match(/[\s\S]{1,7}/g) || []) cola.push([lado, trozo]);
      }
      let i = 0;
      const paso = () => {
        if (i >= cola.length) {
          emitir('compareFinished', {
            a: { modelo: a, texto: respuestas.a, segundos: 3.2, error: null },
            b: { modelo: b, texto: respuestas.b, segundos: 4.8, error: null },
          });
          return;
        }
        const [lado, trozo] = cola[i++];
        emitir('compareToken', { lado, texto: trozo });
        temporizadores.push(setTimeout(paso, 26));
      };
      temporizadores.push(setTimeout(paso, 420));
      return undefined;
    }

    case 'newChat': {
      const { chats, trash } = estadoDemoChats();
      // Contador además de la fecha: dos clics en el mismo milisegundo
      // generarían el mismo id y el `currentChat` no cambiaría.
      const id = `demo-${Date.now().toString(36)}-${++contadorDemo}`;
      chats.unshift({ id, title: 'Nueva sesión', favorite: false });
      emitir('state', { chats: [...chats], trash: [...trash], messages: [], currentChat: id });
      return undefined;
    }

    case 'renameChat': {
      const { chats, trash } = estadoDemoChats();
      const chat = chats.find(c => c.id === args[0]);
      const titulo = String(args[1] || '').trim().slice(0, 80);
      if (chat && titulo) chat.title = titulo;
      emitir('state', { chats: [...chats], trash: [...trash] });
      return undefined;
    }

    case 'favoriteChat': {
      const { chats, trash } = estadoDemoChats();
      const chat = chats.find(c => c.id === args[0]);
      if (chat) chat.favorite = !chat.favorite;
      emitir('state', { chats: [...chats], trash: [...trash] });
      return undefined;
    }

    case 'trashChat': {
      const { chats, trash } = estadoDemoChats();
      const i = chats.findIndex(c => c.id === args[0]);
      if (i >= 0) {
        const [c] = chats.splice(i, 1);
        trash.unshift({ id: c.id, title: c.title });
      }
      emitir('state', {
        chats: [...chats],
        trash: [...trash],
        currentChat: chats[0]?.id || null,
        messages: [],
      });
      return undefined;
    }

    case 'restoreChat': {
      const { chats, trash } = estadoDemoChats();
      const i = trash.findIndex(c => c.id === args[0]);
      if (i >= 0) {
        const [c] = trash.splice(i, 1);
        chats.unshift({ ...c, favorite: false });
      }
      emitir('state', { chats: [...chats], trash: [...trash] });
      return undefined;
    }

    case 'purgeChat': {
      const { chats, trash } = estadoDemoChats();
      const i = trash.findIndex(c => c.id === args[0]);
      if (i >= 0) trash.splice(i, 1);
      emitir('state', { chats: [...chats], trash: [...trash] });
      return undefined;
    }

    case 'openChat':
      emitir('state', { currentChat: args[0], messages: demoState.messages });
      return undefined;

    // [1.7.52] Memoria en demo: copia mutable de los ejemplos, para que
    // añadir, editar y borrar funcionen en la pantalla Herramientas.
    case 'addMemory': {
      if (!memoriasDemo) memoriasDemo = demoState.memories.map(m => ({ ...m }));
      const texto = String(args[0] || '').trim();
      if (texto) memoriasDemo.unshift({ id: `demo-mem-${Date.now().toString(36)}-${++contadorDemo}`, content: texto });
      emitir('state', { memories: [...memoriasDemo] });
      return undefined;
    }

    case 'deleteMemory': {
      if (!memoriasDemo) memoriasDemo = demoState.memories.map(m => ({ ...m }));
      memoriasDemo = memoriasDemo.filter(m => String(m.id) !== String(args[0]));
      emitir('state', { memories: [...memoriasDemo] });
      return undefined;
    }

    case 'editMemory': {
      if (!memoriasDemo) memoriasDemo = demoState.memories.map(m => ({ ...m }));
      const recuerdo = memoriasDemo.find(m => String(m.id) === String(args[0]));
      const texto = String(args[1] || '').trim();
      if (recuerdo && texto) recuerdo.content = texto;
      emitir('state', { memories: [...memoriasDemo] });
      return undefined;
    }

    case 'setModel':
      emitir('state', { currentModel: args[0] });
      return undefined;

    case 'setSetting': {
      // [1.6.0 atajo global] `hotkey` y `profile` son texto, no booleanos:
      // el modo demostración los convertía a `false` y el selector se rompía.
      // [1.6.2 bot privado (N-06)] Los IDs autorizados también son texto.
      const esTexto = ['hotkey', 'profile', 'bot_allowed_discord_ids', 'bot_allowed_telegram_ids', 'clima_ciudad', 'jarvis_tema', 'jarvis_nucleo', 'jarvis_personalidad', 'dictado_hotkey'].includes(args[0]);
      const valor = esTexto ? args[1] : args[1] === 'true';
      // [1.6.2 bot privado (N-06)] En la app real el aviso lo recalcula
      // `_bot_state` al guardar; en la demo hay que hacerlo aquí o el
      // interruptor cambiaría sin que el aviso se moviera.
      if (!ajustesDemo) ajustesDemo = { ...demoState.settings };
      ajustesDemo = { ...ajustesDemo, [args[0]]: valor };
      const parcial = { settings: { ...ajustesDemo } };
      if (args[0] === 'bot_private') {
        parcial.bot = {
          ...demoState.bot, private: valor, privateSource: 'settings',
          warning: valor ? null : demoState.bot.warning,
        };
      }
      emitir('state', parcial);
      return undefined;
    }

    case 'setToolMode':
      emitir('state', { toolMode: args[0] });
      return undefined;

    case 'installCatalog':
    case 'installRepoFile':
    case 'installImageModel': {
      const pasos = [12, 28, 47, 63, 78, 91, 100];
      pasos.forEach((pct, i) => {
        temporizadores.push(setTimeout(() => {
          emitir('progress', {
            percent: pct,
            label: pct === 100 ? 'Listo' : 'Descargando modelo',
            text: pct === 100 ? 'Instalado. Ya aparece en el selector.' : `${pct} % · 4,2 GB`,
          });
          if (pct === 100) emitir('notice', 'Modelo instalado');
        }, 260 * i));
      });
      return undefined;
    }

    // [1.6.0 investigar] En modo demo no hay internet de verdad: se simula
    // un informe corto, etiquetado como tal, para poder ver la página.
    case 'investigate': {
      const temaDemo = String(args[0] || 'tema de ejemplo');
      temporizadores.push(setTimeout(() => emitir('state', {
        research: {
          id: 1,
          tema: temaDemo,
          redactado_por: 'extractivo',
          fecha: 'demo',
          markdown: `# Investigación: ${temaDemo}\n\n_Informe simulado (modo demostración: sin internet ni modelo real)._\n\n## Resumen\n\nEste es un informe de ejemplo para ver la página. En la app real aquí va el resumen redactado con las fuentes leídas.\n\n## Puntos clave\n\n- Punto de ejemplo uno.\n- Punto de ejemplo dos.\n\n## Fuentes\n\n1. [Página de ejemplo](https://example.com/pagina)\n`,
        },
      }), 900));
      return undefined;
    }

    case 'exportResearch':
      emitir('notice', 'En modo demostración no se puede guardar: abre la app real.');
      return undefined;

    case 'speak':
      emitir('notice', 'Reproduciendo la respuesta');
      return undefined;

    // [1.5.0 vision] En modo demo no hay diálogo de archivos: se simula una
    // imagen adjunta y se avisa de que falta el modelo de visión (el demo
    // no lo tiene instalado).
    case 'attachImage':
      adjuntosDemo = [{ name: 'foto-ejemplo.png', size: 184320, preview: '' }];
      emitir('state', { attachments: [...adjuntosDemo] });
      emitir('notice', 'Sin modelo de visión instalado: instala MATEO Visión Qwen2-VL 7B (5,6 GB) desde la pestaña Modelos.');
      return undefined;
    // [/1.5.0 vision]

    // [fix151w2] Quitar un solo adjunto en modo demo (el backend real aún
    // no tiene el slot `removeAttachment`: ver reporte).
    case 'removeAttachment': {
      if (!adjuntosDemo) adjuntosDemo = [];
      adjuntosDemo = adjuntosDemo.filter(a => a.name !== args[0]);
      emitir('state', { attachments: [...adjuntosDemo] });
      return undefined;
    }

    // [1.5.0 voz] En modo demo no hay micrófono ni whisper.cpp: se simula
    // una transcripción para poder ver el flujo completo en la interfaz.
    case 'startVoiceRecording':
      emitir('notice', 'Grabando (demo). Pulsa otra vez para parar.');
      return undefined;

    case 'stopVoiceRecording':
      temporizadores.push(setTimeout(() => emitir('voiceTranscribed', 'Hola MATEO, ¿qué tal?'), 600));
      return undefined;

    case 'installVoiceModel': {
      const pasos = [25, 55, 80, 100];
      pasos.forEach((pct, i) => {
        temporizadores.push(setTimeout(() => {
          emitir('progress', {
            percent: pct,
            label: pct === 100 ? 'Listo' : 'Descargando modelo de voz',
            text: pct === 100 ? 'Instalado. Ya puedes dictar.' : `${pct} % · 74 MB`,
          });
          if (pct === 100) emitir('notice', 'Modelo de voz instalado');
        }, 260 * i));
      });
      return undefined;
    }

    // [1.6.0 voz] En modo demo no hay micrófono ni modelo: se simula un
    // turno completo (escuchar → transcribir → pensar → hablar → escuchar)
    // para ver la página con vida. Parar limpia los temporizadores.
    case 'startVoiceChat': {
      const turno = [
        { role: 'user', text: 'buenos días' },
        { role: 'assistant', text: 'Buenos días, Mateo. La PC va tranquila: procesador al 12 %, memoria al 43 %, 210 GB libres en disco.' },
      ];
      const pasos = [
        [300, fotoConversacion('esperando')],
        [900, fotoConversacion('escuchando')],
        [1300, fotoConversacion('transcribiendo')],
        [1900, fotoConversacion('pensando', 'buenos días')],
        [2600, fotoConversacion('hablando', 'buenos días', turno)],
        [4400, fotoConversacion('escuchando', 'buenos días', turno)],
      ];
      pasos.forEach(([ms, foto]) => {
        temporizadores.push(setTimeout(() => emitir('voiceChat', foto), ms));
      });
      return undefined;
    }

    case 'stopVoiceChat':
      limpiar();
      emitir('voiceChat', fotoConversacion('parado'));
      return undefined;

    case 'interruptVoiceChat':
      emitir('voiceChat', fotoConversacion('escuchando'));
      return undefined;

    // [1.7.28] Cerrar la Media Bay en demo: no hay nada que borrar.
    case 'closeJarvisMedia':
      return undefined;

    // [1.6.0 voz] En modo demo no hay Piper instalado: se simula la
    // descarga de la voz natural para ver el flujo en la interfaz.
    case 'installPiper': {
      const pasos = [25, 55, 80, 100];
      pasos.forEach((pct, i) => {
        temporizadores.push(setTimeout(() => {
          emitir('progress', {
            percent: pct,
            label: pct === 100 ? 'Listo' : 'Descargando voz natural (Piper)',
            text: pct === 100 ? 'Instalada. Ya suena en español natural.' : `${pct} % · 81 MB`,
          });
          if (pct === 100) emitir('notice', 'Voz natural instalada');
        }, 260 * i));
      });
      return undefined;
    }

    // [1.6.0 adjuntos] En modo demo no hay audios ni documentos reales que
    // transcribir o resumir: se avisa y no se simula un resultado falso.
    case 'transcribeAttachment':
      emitir('notice', 'En la demo no hay audios reales: adjunta un audio en la app para transcribirlo con Whisper local.');
      return undefined;

    case 'summarizeAttachment':
      emitir('notice', 'En la demo no hay documentos reales: adjunta un PDF, Word, Excel o TXT en la app para resumirlo.');
      return undefined;
    // [/1.6.0 adjuntos]

    // [1.7.66] En demo no hay modelo real que medir: se dice tal cual
    // y no se simula ninguna cifra de velocidad.
    case 'speedTest':
      emitir('notice', 'Modo demostración: la velocidad se mide en la app real con tu modelo instalado. Aquí no se inventan cifras.');
      return undefined;

    case 'runHealthCheck':
      temporizadores.push(setTimeout(() => emitir('health', [
        { name: 'Carpetas', ok: true, detail: 'datos, modelos, conocimiento' },
        { name: 'Base de datos', ok: true, detail: 'SQLite · 3 conversaciones' },
        { name: 'Motor', ok: true, detail: 'llama-server en 127.0.0.1' },
        { name: 'Modelos', ok: true, detail: '2 archivos válidos' },
        { name: 'Hardware', ok: true, detail: '32 GB de RAM · GPU 8 GB' },
      ]), 700));
      return undefined;

    // [1.7.3 vista previa] En modo demo no hay proyecto real ni servidor
    // local: se avisa y no se simula una app falsa dentro del iframe.
    case 'previewStart':
      emitir('previewResult', {
        ok: false,
        error: 'En modo demostración no hay vista previa real: abre la app para ver la app creada.',
      });
      return undefined;

    case 'runArtifact':
      emitir('previewResult', {
        ok: false, kind: 'artifact', tipo: 'python', categoria: 'ejecutable',
        comando: 'python main.py', salida: '', codigo: null, timeout: false,
        error: 'En modo demostración no se ejecuta código: abre la app para ejecutar la app creada.',
      });
      return undefined;

    default:
      // [1.7.44] Nada de botones mudos en demo: se avisa honesto.
      emitir('notice', 'Modo demostración: esa acción solo funciona en la app real.');
      return undefined;
  }
}

/* -------------------------------------------------------------------- métodos */
/* Se declaran uno a uno, no con un Proxy: así se puede leer el contrato de un
   vistazo y los tests estáticos lo encuentran. */

export const bridge = {
  newChat: () => llamar('newChat'),
  openChat: cid => llamar('openChat', cid),
  // Tras cada mutación de la lista se pide un estado fresco además del que
  // ya emite el backend: si esa única emisión se pierde, la barra lateral
  // seguiría mostrando el título viejo hasta navegar a otra página. Las
  // llamadas QWebChannel llegan en orden, así que el refresco lee la BD
  // después de la mutación. En modo demo `refreshState` no hace nada.
  renameChat: (cid, title) => { llamar('renameChat', cid, title); llamar('refreshState'); },
  favoriteChat: cid => { llamar('favoriteChat', cid); llamar('refreshState'); },
  trashChat: cid => { llamar('trashChat', cid); llamar('refreshState'); },
  restoreChat: cid => { llamar('restoreChat', cid); llamar('refreshState'); },
  purgeChat: cid => { llamar('purgeChat', cid); llamar('refreshState'); },
  exportChat: cid => llamar('exportChat', cid),
  // [1.5.0 exportar] Exportar el chat a PDF, Word o Excel (slots en webstudio.py).
  exportPdf: cid => llamar('exportPdf', cid),
  exportDocx: cid => llamar('exportDocx', cid),
  exportXlsx: cid => llamar('exportXlsx', cid),
  // [/1.5.0 exportar]
  // [1.6.0 investigar] Investigar un tema y guardar el informe
  // (slots `investigate` y `exportResearch` en webstudio.py).
  investigate: tema => llamar('investigate', tema),
  exportResearch: formato => llamar('exportResearch', formato),
  // [/1.6.0 investigar]

  setModel: name => llamar('setModel', name),
  saveAdvanced: (t, p, r, m, c) => llamar('saveAdvanced', t, p, r, m, c),
  setSetting: (key, value) => llamar('setSetting', key, value),
  copyApiKey: () => llamar('copyApiKey'),

  addDocuments: () => llamar('addDocuments'),
  reindexKnowledge: () => llamar('reindexKnowledge'),
  removeDocument: name => llamar('removeDocument', name),
  clearKnowledge: () => llamar('clearKnowledge'),

  addMemory: text => llamar('addMemory', text),
  deleteMemory: id => llamar('deleteMemory', id),
  editMemory: (id, text) => llamar('editMemory', id, text),
  lanGenerateCode: () => llamar('lanGenerateCode'),
  lanRevoke: id => llamar('lanRevoke', id),
  wakeGenerateSynthetic: () => llamar('wakeGenerateSynthetic'),
  wakeTrain: () => llamar('wakeTrain'),
  installKokoro: () => llamar('installKokoro'),
  // [1.7.30] Gestos/dictado/documentos/respaldo cifrado.
  installGestosLibs: () => llamar('installGestosLibs'),
  installCriptoLibs: () => llamar('installCriptoLibs'),
  documentosCarpeta: (ruta, activar) => llamar('documentosCarpeta', ruta, activar),
  documentosElegirCarpeta: () => llamar('documentosElegirCarpeta'),
  documentosIndexar: () => llamar('documentosIndexar'),
  documentosBorrarIndice: () => llamar('documentosBorrarIndice'),
  exportRespaldoCifrado: contrasena => llamar('exportRespaldoCifrado', contrasena),
  // [1.7.31] Jarvis de verdad: bandeja, identidad, casa, calendario,
  // correo, proactivo, bocina y emergencia.
  jarvisPausaTotal: () => llamar('jarvisPausaTotal'),
  identidadEntrenarVoz: () => llamar('identidadEntrenarVoz'),
  identidadBorrarVoz: () => llamar('identidadBorrarVoz'),
  identidadCapturarCara: () => llamar('identidadCapturarCara'),
  identidadBorrarCara: () => llamar('identidadBorrarCara'),
  casaGuardar: (url, token) => llamar('casaGuardar', url, token),
  casaDescubrir: () => llamar('casaDescubrir'),
  calendarioAgregar: (titulo, fecha, hora, tipo) =>
    llamar('calendarioAgregar', titulo, fecha, hora, tipo),
  calendarioBorrar: id => llamar('calendarioBorrar', id),
  correoGuardar: (host, usuario, contrasena) =>
    llamar('correoGuardar', host, usuario, contrasena),
  correoBorrar: () => llamar('correoBorrar'),
  emergenciaDiagnosticar: () => llamar('emergenciaDiagnosticar'),
  emergenciaReparar: () => llamar('emergenciaReparar'),
  jarvisProbarBocina: () => llamar('jarvisProbarBocina'),
  importRespaldoCifrado: contrasena => llamar('importRespaldoCifrado', contrasena),
  addTask: text => llamar('addTask', text),
  toggleTask: id => llamar('toggleTask', id),
  deleteTask: id => llamar('deleteTask', id),
  createBackup: () => llamar('createBackup'),
  openFolder: which => llamar('openFolder', which),

  runTerminal: command => llamar('runTerminal', command),
  attachFiles: () => llamar('attachFiles'),
  // [1.5.0 vision] Adjuntar solo imágenes para el modelo de visión.
  attachImage: () => llamar('attachImage'),
  // [/1.5.0 vision]
  clearAttachments: () => llamar('clearAttachments'),
  // [fix151w2] Quitar UN adjunto por nombre. El slot del backend aún no
  // existe (ver reporte): si el backend no lo expone, `llamar` avisa en
  // consola y no se quita nada — nunca se borran todos por error.
  removeAttachment: name => llamar('removeAttachment', name),
  // [1.6.0 adjuntos] Transcribir un audio adjunto y resumir un documento
  // adjunto (slots en `ui/webstudio.py`).
  transcribeAttachment: name => llamar('transcribeAttachment', name),
  summarizeAttachment: name => llamar('summarizeAttachment', name),
  // [/1.6.0 adjuntos]
  setToolMode: mode => llamar('setToolMode', mode),

  send: (text, selected) => llamar('send', text, selected),
  stop: () => llamar('stop'),
  // [1.7.3 comparar] Comparar dos modelos con la misma pregunta (slot
  // `compareModels` en `webstudio.py`; el streaming llega por las señales
  // `compareToken`/`compareFinished`). Para detenerla se reutiliza el
  // `stop` de siempre: comparte el mismo `stop_event` del backend, así
  // que no hace falta un `stopCompare` aparte.
  compareModels: (a, b, text) => llamar('compareModels', a, b, text),
  editMessage: (index, text, selected) => llamar('editMessage', index, text, selected),
  regenerate: selected => llamar('regenerate', selected),
  speak: text => llamar('speak', text),
  stopVoice: () => llamar('stopVoice'),
  // [1.5.0 voz] Entrada de voz (whisper.cpp local). Los slots están en
  // `Backend` (`ui/webstudio.py`); la señal `voiceTranscribed` trae el texto.
  startVoiceRecording: () => llamar('startVoiceRecording'),
  stopVoiceRecording: () => llamar('stopVoiceRecording'),
  installVoiceModel: id => llamar('installVoiceModel', id),
  // [1.6.0 voz] Conversación por voz continua. Los slots están en
  // `Backend` (`ui/webstudio.py`); la señal `voiceChatUpdate` trae el estado.
  startVoiceChat: () => llamar('startVoiceChat'),
  stopVoiceChat: () => llamar('stopVoiceChat'),
  interruptVoiceChat: () => llamar('interruptVoiceChat'),
  // [1.7.28] Cierra la Media Bay del HUD (olvida la miniatura).
  closeJarvisMedia: () => llamar('closeJarvisMedia'),
  // [1.6.0 voz] Voz natural en español (Piper TTS local). El slot está en
  // `Backend` (`ui/webstudio.py`); descarga el motor Piper + la voz
  // es_MX-claude-high una sola vez.
  installPiper: () => llamar('installPiper'),

  openProject: () => llamar('openProject'),
  closeProject: () => llamar('closeProject'),
  analyzeProject: () => llamar('analyzeProject'),
  developer: (task, mode) => llamar('developer', task, mode),
  createApp: (prompt, tipo, nombre) => llamar('createApp', prompt, tipo, nombre),
  previewChanges: () => llamar('previewChanges'),
  applyChanges: () => llamar('applyChanges'),
  repairTests: () => llamar('repairTests'),
  applyAndTestChanges: () => llamar('applyAndTestChanges'),
  undoChanges: () => llamar('undoChanges'),
  runTests: () => llamar('runTests'),
  // [1.7.3 vista previa] Ver la app creada sin salir de MATEO. Los slots
  // están en `Backend` (`ui/webstudio.py`); el resultado llega por la
  // señal `previewResult` (JSON) y lo escucha `Developer.jsx`.
  previewStart: () => llamar('previewStart'),
  previewStop: () => llamar('previewStop'),
  runArtifact: () => llamar('runArtifact'),
  openPreviewInBrowser: () => llamar('openPreviewInBrowser'),

  importModel: () => llamar('importModel'),
  importRuntime: () => llamar('importRuntime'),
  deleteModel: name => llamar('deleteModel', name),
  installCatalog: id => llamar('installCatalog', id),
  install: kind => llamar('install', kind),
  browseHuggingFace: query => llamar('browseHuggingFace', query),
  listRepoFiles: repo => llamar('listRepoFiles', repo),
  installRepoFile: (repo, file) => llamar('installRepoFile', repo, file),
  openModelPage: repo => llamar('openModelPage', repo),

  // Imágenes (modelo de difusión, opcional). La generación real llega por la
  // señal `imageGenerated` con la ruta del PNG; en modo demo la página
  // Imágenes simula el resultado con un placeholder etiquetado.
  installImageModel: id => llamar('installImageModel', id),
  generateImage: (prompt, negative, width, height, steps, guidance, seed) =>
    llamar('generateImage', prompt, negative, width, height, steps, guidance, seed),

  // [1.5.0 img2img] Editar una imagen existente (img2img) con el mismo
  // modelo SD 1.5. `pickImageToTransform` abre el diálogo del sistema y la
  // ruta elegida llega por la señal `imagePicked`; `transformImage` recibe
  // esa ruta, el prompt y la fuerza (0–1), y el resultado llega por
  // `imageGenerated`, igual que la generación desde cero.
  pickImageToTransform: () => llamar('pickImageToTransform'),
  transformImage: (path, prompt, negative, strength, steps, guidance, seed) =>
    llamar('transformImage', path, prompt, negative, strength, steps, guidance, seed),

  restartEngine: () => llamar('restartEngine'),
  stopEngine: () => llamar('stopEngine'),
  // [1.7.66] Prueba de velocidad medida en esta máquina (slot en
  // `webstudio.py`); el resultado llega dentro del estado.
  speedTest: () => llamar('speedTest'),
  runHealthCheck: () => llamar('runHealthCheck'),
  exportDiagnostics: () => llamar('exportDiagnostics'),
  refreshState: () => llamar('refreshState'),
};
