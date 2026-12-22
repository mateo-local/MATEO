import { useEffect, useRef, useState } from 'react';
import { Icon } from '../components/Icon.jsx';
import { Button, Chip, Panel, Switch } from '../components/ui.jsx';
import { bridge } from '../lib/bridge.js';
import { acciones, useStore } from '../lib/store.js';

/**
 * Modo Jarvis — HUD inmersivo sobre la conversación por voz continua
 * [1.6.0] y la activación «MATEO» [1.7.24]; pantalla [1.7.25], HUD
 * con esfera de partículas + telemetría real [1.7.26] y diseño
 * 1.7.28: tipografía local Orbitron/Rajdhani, brackets en paneles,
 * color semántico por estado (cian escucha/habla, dorado procesa,
 * rojo alerta, gris sin modelo), temas cian/dorado/rojo y núcleo
 * aro↔esfera (tecla V) persistidos, checklist de arranque con datos
 * reales, Media Bay en memoria (captura de «¿qué ves?» sin
 * guardarse; la pedida por voz sí, como siempre) y parallax sutil
 * que respeta prefers-reduced-motion. La píldora flotante vive en
 * ui/jarvis_pildora.py y no captura audio.
 *
 * El núcleo es una esfera de partículas en canvas (Fibonacci, proyección
 * simple) dentro de los anillos SVG de siempre. Todo lo que se mueve
 * sale de datos reales: el pulso al escuchar/esperar usa `micLevel`
 * (RMS medido en el backend), la telemetría pinta `vc.telemetry` tal
 * cual llega (null = «—», jamás se inventa un número) y los indicadores
 * de sistema leen `wakeInstant` / `bargeIn` / `visionReady` de forma
 * defensiva (si el campo aún no llega, «—»). Sin degradados, sin GIFs,
 * sin assets de terceros; los sonidos de interfaz se sintetizan con
 * Web Audio. `prefers-reduced-motion` deja la esfera estática y apaga
 * las animaciones CSS vía la regla global de app.css.
 *
 * [1.7.41] HUD cinematográfico: fondo de retícula/anillos sólidos con
 * parallax, esfera reactiva al nivel real (ecualizador radial, ondas
 * de choque al pico de micrófono, tinte semántico por estado),
 * tipografía de estado grande, subtítulos en vivo (parcial real o
 * último turno), reloj local real, arranque con barrido y progreso
 * del checklist real, y paneles con umbrales semánticos. Canvas
 * eficiente: partículas según tamaño, objetos reutilizados sin
 * asignar por fotograma, pausa con la pestaña oculta y DPR acotado.
 *
 * [1.7.60] Topografía dorada, identidad propia de MATEO aprobada por
 * Mateo en Figma (propuesta 13): negro cálido, líneas topográficas
 * suaves con profundidad a la derecha y centro ojo/sol brillante,
 * tipografía editorial gigante abajo a la izquierda con el texto
 * real de Jarvis, estado en micro-etiqueta, onda de voz y módulos
 * en línea discreta. Cero paneles, tarjetas, anillos HUD ni
 * estadísticas en la vista principal: telemetría, mapa, sistemas e
 * interruptores viven en el menú «Controles». Jamás coordenadas ni
 * nombre de ciudad en la UI (privacidad: si Mateo publica la AI,
 * nada debe doxearlo). La topografía es canvas vivo: se expande con
 * el nivel real del micrófono y cambia de movimiento por estado.
 */

const ETIQUETAS_ESTADO = {
  parado: 'Parado',
  esperando: 'Esperando «MATEO»…',
  escuchando: 'Escuchando…',
  transcribiendo: 'Transcribiendo…',
  pensando: 'Pensando…',
  hablando: 'Hablando…',
  pausando: 'Pausando…',
};

const SUBTITULO_ESTADO = {
  parado: 'Pulsa «Iniciar Jarvis» y habla sin tocar la PC.',
  esperando: 'Di «MATEO» y tu orden. Lo demás se descarta sin guardarse.',
  escuchando: 'Te escucho, Mateo.',
  transcribiendo: 'Pasando tu voz a texto, en local.',
  pensando: 'Un momento…',
  hablando: 'Puedes interrumpirme hablando o diciendo «para».',
  pausando: 'Apagando el micrófono…',
};

/* [1.7.60] Paleta topografía: dorados cálidos sobre negro. */
const DORADO = '231, 194, 122';
const DORADO_CLARO = '240, 210, 154';
const DORADO_OSCURO = '185, 138, 76';

const EJEMPLOS = [
  'MATEO, buenos días',
  'MATEO, ¿qué clima hace?',
  'MATEO, recuerda que mi cumpleaños es el 22 de noviembre',
  'MATEO, ¿qué recuerdas de mí?',
  'MATEO, organiza mis descargas',
  'MATEO, ¿qué ves?',
  'MATEO, recuérdame en diez minutos que saque la basura',
  'MATEO, abre Spotify',
  'MATEO, pausa la música',
  'MATEO, buenas noches',
  'MATEO, ponte en modo compa',
];

function formatoCuenta(segundos) {
  const s = Math.max(0, Math.round(segundos || 0));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s`;
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}

/* [1.7.56] Ningún dato del puente se pinta crudo: si el backend manda
   un objeto donde se espera texto (p. ej. un error {message: ...} al
   parar Jarvis), React revienta con el error #31 («Objects are not
   valid as a React child») y la pantalla entera cae. textoSeguro
   extrae el campo legible (.message/.mensaje/.text/.texto/…) o
   devuelve '' — el error real se sigue enseñando, nunca se oculta. */
function textoSeguro(valor) {
  if (valor == null || valor === false) return '';
  if (typeof valor === 'string') return valor;
  if (typeof valor === 'number' || typeof valor === 'boolean') return String(valor);
  if (Array.isArray(valor)) return valor.map(textoSeguro).filter(Boolean).join(' ');
  if (typeof valor === 'object') {
    for (const clave of ['message', 'mensaje', 'text', 'texto', 'detail',
      'detalle', 'title', 'titulo', 'name', 'nombre', 'error', 'motivo']) {
      const dentro = textoSeguro(valor[clave]);
      if (dentro) return dentro;
    }
    return '';
  }
  return '';
}

const esNumero = v => typeof v === 'number' && Number.isFinite(v);
const fmtPct = v => (esNumero(v) ? `${Math.round(v)} %` : 'sin dato');
const fmtGb = v => (esNumero(v) ? `${v >= 100 ? Math.round(v) : v.toFixed(1)} GB libres` : 'sin dato');
function fmtRed(kbps) {
  if (!esNumero(kbps)) return 'sin dato';
  if (kbps >= 1000) return `${(kbps / 1000).toFixed(1)} Mbps`;
  return `${Math.round(kbps)} kbps`;
}
/* [1.7.50] Etiquetas legibles: nunca valores crudos en pantalla. */
const ETIQUETAS_CAPA = { satelites: 'Satélites', terremotos: 'Terremotos', vuelos: 'Vuelos', radio: 'Radio' };
const ETIQUETAS_TIPO = { disco: 'Disco', ram: 'RAM', aviso: 'Aviso', examen: 'Examen', evento: 'Evento', recordatorio: 'Recordatorio', temporizador: 'Temporizador' };
const etiquetaLegible = (mapa, valor) => mapa[valor] || (valor ? valor.charAt(0).toUpperCase() + valor.slice(1) : 'Aviso');
const fmtSiNo = v => (v === true ? 'Sí' : v === false ? 'No' : 'Sin comprobar');

/* ------------------------------------------------- sonidos de interfaz
   Sintetizados con Web Audio, sin archivos: un barrido de encendido al
   iniciar y un chime corto cuando despierta a «escuchando». Volumen
   bajo y con interruptor en la escena. El AudioContext solo se crea
   tras un gesto del usuario (el clic en «Iniciar Jarvis» o en el
   interruptor de sonido); si Jarvis arranca por atajo global y no hay
   contexto, simplemente no suena nada. */
function asegurarAudio(ref) {
  try {
    if (!ref.current) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      ref.current = new AC();
    }
    if (ref.current.state === 'suspended') ref.current.resume();
    return ref.current;
  } catch {
    return null;
  }
}

function tono(ctx, { desde, hasta, inicio = 0, duracion, volumen }) {
  const t0 = ctx.currentTime + inicio;
  const osc = ctx.createOscillator();
  const gan = ctx.createGain();
  osc.type = 'sine';
  osc.frequency.setValueAtTime(desde, t0);
  osc.frequency.exponentialRampToValueAtTime(Math.max(30, hasta), t0 + duracion);
  gan.gain.setValueAtTime(0.0001, t0);
  gan.gain.exponentialRampToValueAtTime(volumen, t0 + 0.06);
  gan.gain.exponentialRampToValueAtTime(0.0001, t0 + duracion);
  osc.connect(gan).connect(ctx.destination);
  osc.start(t0);
  osc.stop(t0 + duracion + 0.05);
}

function sonidoEncendido(ctx) {
  if (!ctx) return;
  tono(ctx, { desde: 170, hasta: 880, duracion: 0.95, volumen: 0.045 });
  tono(ctx, { desde: 340, hasta: 1760, duracion: 0.95, volumen: 0.014 });
  tono(ctx, { desde: 1318, hasta: 1318, inicio: 0.82, duracion: 0.5, volumen: 0.03 });
}

function sonidoDespertar(ctx) {
  if (!ctx) return;
  tono(ctx, { desde: 880, hasta: 880, duracion: 0.28, volumen: 0.035 });
  tono(ctx, { desde: 1318, hasta: 1318, inicio: 0.11, duracion: 0.38, volumen: 0.03 });
}

/* ------------------------------------------- topografía dorada viva
   [1.7.60] Canvas eficiente: 34 líneas de nivel suaves precalculadas
   (sin asignaciones por fotograma), DPR acotado, pausa con la
   pestaña oculta y fotograma estático con movimiento reducido.
   Movimiento por estado, siempre desde datos reales:
   - escuchando/esperando: las líneas se expanden con `micLevel`.
   - pensando/transcribiendo: las líneas fluyen (la fase avanza y la
     forma se deforma despacio, como un mapa que se redibuja).
   - hablando: pulsos que nacen en el centro ojo/sol y viajan hacia
     fuera entre las líneas.
   - parado: casi quieta y atenuada. Error: tinte rojo honesto. */
function TopografiaJarvis({ estado, nivel, arrancando, error }) {
  const lienzoRef = useRef(null);
  const estadoRef = useRef(estado);
  const nivelRef = useRef(0);
  const errorRef = useRef(false);
  estadoRef.current = estado;
  nivelRef.current = Math.min(1, Math.max(0, nivel || 0));
  errorRef.current = Boolean(error);

  useEffect(() => {
    const lienzo = lienzoRef.current;
    if (!lienzo) return undefined;
    const ctx = lienzo.getContext('2d');
    if (!ctx) return undefined;

    // Grano de estrellas determinista (semilla fija, sin parpadeo).
    let semilla = 987654;
    const azar = () => {
      semilla = (semilla * 1103515245 + 12345) % 2147483648;
      return semilla / 2147483648;
    };
    const grano = Array.from({ length: 90 }, () => ({
      x: azar(), y: azar(), r: 0.6 + azar(), a: 0.04 + azar() * 0.09,
    }));

    let ancho = 0;
    let alto = 0;
    const ajustar = () => {
      const caja = lienzo.getBoundingClientRect();
      ancho = Math.max(1, caja.width);
      alto = Math.max(1, caja.height);
      const dpr = Math.min(1.5, window.devicePixelRatio || 1);
      lienzo.width = Math.round(ancho * dpr);
      lienzo.height = Math.round(alto * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    ajustar();
    const observador = new ResizeObserver(ajustar);
    observador.observe(lienzo);

    const reducido = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let raf = 0;
    let fase = 0;
    let nivelSuave = 0;
    let ultimo = performance.now();
    const pulsos = [];
    let ultimoPulso = 0;

    const dibujar = (ahora) => {
      const dt = Math.min(0.05, (ahora - ultimo) / 1000);
      ultimo = ahora;
      const est = estadoRef.current;
      const t = ahora / 1000;
      nivelSuave += (nivelRef.current - nivelSuave) * 0.18;

      // Ritmo de flujo por estado.
      const ritmo = est === 'pensando' || est === 'transcribiendo' ? 0.55
        : est === 'hablando' ? 0.3
          : est === 'escuchando' ? 0.16 + nivelSuave * 0.35
            : est === 'esperando' ? 0.1 : 0.035;
      fase += ritmo * dt * (arrancando ? 2.2 : 1);

      // Centro ojo/sol a la derecha, como la propuesta aprobada; en
      // pantallas estrechas se centra más para no tapar el texto.
      const estrecho = ancho < 760;
      const cx = ancho * (estrecho ? 0.62 : 0.67);
      const cy = alto * (estrecho ? 0.34 : 0.39);
      const escala = Math.min(ancho, alto) / 900;

      // Expansión: respiración + nivel real de micrófono al escuchar.
      let expansion = 1 + Math.sin(t * (est === 'parado' ? 0.5 : 1.15)) * 0.012;
      if (est === 'escuchando' || est === 'esperando') {
        expansion += nivelSuave * 0.16;
      } else if (est === 'hablando') {
        expansion += 0.03 + Math.sin(t * 4.6) * 0.018;
      } else if (est === 'pensando' || est === 'transcribiendo') {
        expansion += Math.sin(t * 2.1) * 0.02;
      }
      const atenuacion = est === 'parado' ? 0.55 : 1;
      const rojo = errorRef.current;
      const colLinea = rojo ? '224, 101, 95' : DORADO_OSCURO;
      const colMayor = rojo ? '240, 150, 140' : DORADO_CLARO;

      ctx.clearRect(0, 0, ancho, alto);

      // Profundidad: capas sólidas cálidas tras las líneas.
      for (const [radio, alfa] of [[430, 0.5], [320, 0.34], [210, 0.26]]) {
        ctx.beginPath();
        ctx.ellipse(cx, cy, radio * escala * 1.18, radio * escala * 0.92, 0, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(58, 36, 8, ${alfa * atenuacion})`;
        ctx.fill();
      }

      // Grano.
      for (const g of grano) {
        ctx.beginPath();
        ctx.arc(g.x * ancho, g.y * alto, g.r, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(245, 231, 206, ${g.a * atenuacion})`;
        ctx.fill();
      }

      // Ejes finos de mapa (sin coordenadas: solo referencia visual).
      ctx.strokeStyle = `rgba(${DORADO}, ${0.13 * atenuacion})`;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(cx - 560 * escala, cy);
      ctx.lineTo(cx + 560 * escala, cy);
      ctx.moveTo(cx, cy - 330 * escala);
      ctx.lineTo(cx, cy + 330 * escala);
      ctx.stroke();

      // Pulsos al hablar: nacen en el centro y viajan hacia fuera.
      if (est === 'hablando' && ahora - ultimoPulso > 780 && pulsos.length < 4) {
        pulsos.push({ nacimiento: ahora });
        ultimoPulso = ahora;
      }
      for (let i = pulsos.length - 1; i >= 0; i -= 1) {
        const avance = (ahora - pulsos[i].nacimiento) / 1900;
        if (avance >= 1) { pulsos.splice(i, 1); continue; }
        const r = (30 + avance * 470) * escala * expansion;
        ctx.beginPath();
        ctx.ellipse(cx, cy, r * 1.22, r * 0.78, 0, 0, Math.PI * 2);
        ctx.strokeStyle = `rgba(${colMayor}, ${(1 - avance) * 0.5 * atenuacion})`;
        ctx.lineWidth = 1.8;
        ctx.stroke();
      }

      // Líneas de nivel: forma orgánica suave, deformada por la fase.
      const LINEAS = 34;
      const PUNTOS = 72;
      ctx.lineJoin = 'round';
      for (let k = 0; k < LINEAS; k += 1) {
        const base = (26 + k * 13.5) * escala * expansion;
        const mayor = k % 6 === 0;
        ctx.beginPath();
        for (let i = 0; i <= PUNTOS; i += 1) {
          const a = (i / PUNTOS) * Math.PI * 2;
          const rr = base * (1
            + 0.14 * Math.sin(3 * a + k * 0.32 + fase)
            + 0.085 * Math.sin(5 * a - k * 0.18 - fase * 0.7)
            + 0.045 * Math.cos(7 * a + k * 0.1 + fase * 0.45));
          const x = cx + rr * 1.22 * Math.cos(a);
          const y = cy + rr * 0.78 * Math.sin(a);
          if (i === 0) ctx.moveTo(x, y);
          else {
            const aPrev = ((i - 0.5) / PUNTOS) * Math.PI * 2;
            const rrPrev = base * (1
              + 0.14 * Math.sin(3 * aPrev + k * 0.32 + fase)
              + 0.085 * Math.sin(5 * aPrev - k * 0.18 - fase * 0.7)
              + 0.045 * Math.cos(7 * aPrev + k * 0.1 + fase * 0.45));
            ctx.quadraticCurveTo(
              cx + rrPrev * 1.22 * Math.cos(aPrev),
              cy + rrPrev * 0.78 * Math.sin(aPrev), x, y);
          }
        }
        ctx.closePath();
        const alfa = (0.92 - 0.62 * (k / LINEAS)) * atenuacion;
        ctx.strokeStyle = `rgba(${mayor ? colMayor : colLinea}, ${alfa})`;
        ctx.lineWidth = mayor ? 2 : 1.1;
        ctx.stroke();
      }

      // Centro ojo/sol brillante.
      const brillo = est === 'parado' ? 0.55
        : 0.85 + nivelSuave * 0.15 + (est === 'hablando' ? Math.sin(t * 4.6) * 0.08 : 0);
      ctx.beginPath();
      ctx.arc(cx, cy, 34 * escala, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(${colMayor}, ${0.75 * atenuacion})`;
      ctx.lineWidth = 1.4;
      ctx.setLineDash([2, 8]);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.arc(cx, cy, 24 * escala, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(255, 246, 222, ${0.8 * atenuacion})`;
      ctx.lineWidth = 1.4;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(cx, cy, Math.max(6, 15 * escala * brillo), 0, Math.PI * 2);
      ctx.fillStyle = `rgba(255, 246, 222, ${atenuacion})`;
      ctx.fill();

      // Horizonte inferior, como en la propuesta.
      ctx.lineWidth = 2;
      for (const [dy, alfa] of [[0.8, 0.5], [0.845, 0.3]]) {
        ctx.beginPath();
        for (let i = 0; i <= 48; i += 1) {
          const fx = i / 48;
          const x = fx * ancho;
          const y = alto * dy + Math.sin(fx * 5.4 + fase * 0.6) * alto * 0.016;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = `rgba(92, 69, 38, ${alfa * atenuacion})`;
        ctx.stroke();
      }
    };

    if (reducido) {
      dibujar(performance.now());
      const redibujar = () => dibujar(performance.now());
      const obs2 = new ResizeObserver(redibujar);
      obs2.observe(lienzo);
      return () => { observador.disconnect(); obs2.disconnect(); };
    }
    const paso = (ahora) => {
      if (!document.hidden) dibujar(ahora);
      raf = requestAnimationFrame(paso);
    };
    raf = requestAnimationFrame(paso);
    return () => { cancelAnimationFrame(raf); observador.disconnect(); };
  }, [arrancando]);

  return <canvas ref={lienzoRef} className="jarvis-topografia" aria-hidden="true" />;
}

function Waveform({ nivel, estado, color }) {
  const [barras, setBarras] = useState(() => Array(56).fill(0));
  const nivelRef = useRef(0);
  nivelRef.current = Math.min(1, Math.max(0, nivel || 0));
  useEffect(() => {
    const id = setInterval(() => {
      if (document.hidden) return;
      setBarras(prev => [...prev.slice(1), nivelRef.current]);
    }, 80);
    return () => clearInterval(id);
  }, []);
  return (
    <div className="jarvis-waveform" aria-hidden="true">
      <span className="jarvis-waveform-etiqueta">Micrófono</span>
      <div className="jarvis-waveform-barras" data-estado={estado} data-color={color}>
        {barras.map((v, i) => (
          <span
            key={i}
            style={{
              height: `${Math.round(10 + v * 90)}%`,
              opacity: 0.25 + v * 0.75,
            }}
          />
        ))}
      </div>
      <span className="jarvis-waveform-valor">
        {Math.round(Math.min(1, Math.max(0, nivel || 0)) * 100)}%
      </span>
    </div>
  );
}

/** Sparkline SVG de una serie acumulada en memoria (nulls se saltan). */
function Sparkline({ serie, maximo }) {
  const valores = serie.filter(esNumero);
  if (valores.length < 2) {
    return (
      <svg className="jarvis-spark" viewBox="0 0 96 26" preserveAspectRatio="none" aria-hidden="true">
        <line x1="0" y1="24" x2="96" y2="24" className="jarvis-spark-base" />
        {valores.length === 1 && (
          <circle cx="92" cy={24 - Math.min(1, valores[0] / maximo) * 20} r="2" className="jarvis-spark-punto" />
        )}
      </svg>
    );
  }
  const max = Math.max(maximo || 0, ...valores, 1);
  const puntos = serie
    .map((v, i) => (esNumero(v)
      ? `${((i / Math.max(1, serie.length - 1)) * 94 + 1).toFixed(1)},${(24 - Math.min(1, v / max) * 21).toFixed(1)}`
      : null))
    .filter(Boolean)
    .join(' ');
  const ultimo = valores[valores.length - 1];
  return (
    <svg className="jarvis-spark" viewBox="0 0 96 26" preserveAspectRatio="none" aria-hidden="true">
      <line x1="0" y1="24" x2="96" y2="24" className="jarvis-spark-base" />
      <polyline points={puntos} className="jarvis-spark-linea" />
      <circle cx="95" cy={24 - Math.min(1, ultimo / max) * 21} r="2" className="jarvis-spark-punto" />
    </svg>
  );
}

function FilaTelemetria({ etiqueta, valor, detalle, serie, maximo, porcentaje, invertido = false }) {
  // Umbral semántico sobre el valor real: dorado si va cargado,
  // rojo si va al límite. Sin dato, sin color inventado.
  const carga = invertido && esNumero(porcentaje) ? 100 - porcentaje : porcentaje;
  const nivel = esNumero(carga)
    ? (carga >= 88 ? 'critico' : carga >= 68 ? 'alto' : 'normal')
    : 'sin-dato';
  return (
    <div className="jarvis-tele-fila" data-nivel={nivel}>
      <div className="jarvis-tele-cabecera">
        <span className="jarvis-tele-etiqueta">{etiqueta}</span>
        <span className="jarvis-tele-valor">{valor}</span>
      </div>
      {detalle && <p className="jarvis-tele-detalle">{detalle}</p>}
      <div className="jarvis-tele-grafica">
        <Sparkline serie={serie} maximo={maximo} />
        {esNumero(porcentaje) && (
          <span className="jarvis-tele-barra" aria-hidden="true">
            <span style={{ width: `${Math.min(100, Math.max(0, porcentaje))}%` }} />
          </span>
        )}
      </div>
    </div>
  );
}

/** Panel de telemetría: solo valores reales de `vc.telemetry`. */
function PanelTelemetria({ telemetria, historial }) {
  const t = telemetria || {};
  const serie = clave => historial.map(h => (esNumero(h[clave]) ? h[clave] : null));
  // [1.7.45] Sin datos reales no se pinta una columna de guiones:
  // panel compacto honesto y el mapa gana el espacio.
  const hayDatos = ['cpu', 'ram', 'gpuPct', 'discoPct', 'redDownKbps', 'redUpKbps', 'bateria']
    .some(clave => esNumero(t[clave]));
  if (!hayDatos) {
    return (
      <aside className="jarvis-panel jarvis-panel-izq jarvis-tele-vacia" aria-label="Telemetría del equipo">
        <div className="jarvis-panel-titulo">
          <span>Telemetría</span>
          <span className="jarvis-panel-linea" />
          <span className="jarvis-panel-sub">equipo local</span>
        </div>
        <p className="jarvis-mapa-nota">Sin lecturas todavía. Al iniciar Jarvis aquí salen CPU, RAM, GPU y red reales de tu PC.</p>
      </aside>
    );
  }
  return (
    <aside className="jarvis-panel jarvis-panel-izq" aria-label="Telemetría del equipo">
      <div className="jarvis-panel-titulo">
        <span>Telemetría</span>
        <span className="jarvis-panel-linea" />
        <span className="jarvis-panel-sub">equipo local</span>
      </div>
      {esNumero(t.cpu) && (
      <FilaTelemetria etiqueta="CPU" valor={fmtPct(t.cpu)} serie={serie('cpu')} maximo={100} porcentaje={t.cpu} />
      )}
      {esNumero(t.ram) && (
      <FilaTelemetria etiqueta="Memoria RAM" valor={fmtPct(t.ram)} serie={serie('ram')} maximo={100} porcentaje={t.ram} />
      )}
      {esNumero(t.gpuPct) && (
      <FilaTelemetria
        etiqueta="GPU"
        valor={fmtPct(t.gpuPct)}
        detalle={textoSeguro(t.gpuNombre) || null}
        serie={serie('gpuPct')}
        maximo={100}
        porcentaje={t.gpuPct}
      />
      )}
      {esNumero(t.discoPct) && (
      <FilaTelemetria
        etiqueta="Disco"
        valor={fmtPct(t.discoPct)}
        detalle={esNumero(t.discoLibreGb) ? fmtGb(t.discoLibreGb) : null}
        serie={serie('discoPct')}
        maximo={100}
        porcentaje={t.discoPct}
      />
      )}
      {esNumero(t.redDownKbps) && (
      <FilaTelemetria
        etiqueta="Red · bajada"
        valor={fmtRed(t.redDownKbps)}
        serie={serie('redDownKbps')}
        maximo={0}
      />
      )}
      {esNumero(t.redUpKbps) && (
      <FilaTelemetria
        etiqueta="Red · subida"
        valor={fmtRed(t.redUpKbps)}
        serie={serie('redUpKbps')}
        maximo={0}
      />
      )}
      {esNumero(t.bateria) && (
      <FilaTelemetria
        etiqueta="Batería"
        valor={fmtPct(t.bateria)}
        serie={serie('bateria')}
        maximo={100}
        porcentaje={t.bateria}
        invertido
      />
      )}
    </aside>
  );
}


/** [1.7.42] Mapa esquemático offline local + ojo que
 * todo lo ve. Sin red: el SVG se dibuja con los lugares que manda
 * el backend; el indicador del ojo es permanente si la cámara
 * está encendida y nunca se graba nada. */
function PanelMapaOjo({ mapa, ojo, mundo, servidor }) {
  const godsEye = mundo?.gods_eye;
  if (!mapa && !ojo?.activo && !mundo?.activo && !godsEye?.activo && !servidor?.corriendo) return null;
  const lugares = Array.isArray(mapa?.lugares) ? mapa.lugares : [];
  return (
    <aside className="jarvis-panel jarvis-panel-izq jarvis-mapa-ojo" aria-label="Mapa y ojo">
      <div className="jarvis-panel-titulo">
        <span>Mapa local</span>
        <span className="jarvis-panel-linea" />
        <span className="jarvis-panel-sub">{mapa?.tiles?.length ? 'OpenStreetMap' : 'offline'}</span>
      </div>
      {mapa && (
        <svg viewBox="0 0 1000 1000" className="jarvis-mapa-svg" role="img" aria-label="Mapa local">
          {/* [1.7.46] Tiles reales OSM solo con permiso; si fallan,
              queda el esquemático offline de abajo. */}
          {Array.isArray(mapa.tiles) && mapa.tiles.map(t => (
            <image key={t.url} href={t.url} x={t.col * (1000 / t.columnas)} y={t.fila * (1000 / t.columnas)}
              width={1000 / t.columnas} height={1000 / t.columnas} opacity="0.55"
              onError={e => { e.currentTarget.style.display = 'none'; }} />
          ))}
          {[200, 400, 600, 800].map(v => (
            <g key={v} stroke="currentColor" strokeOpacity="0.14">
              <line x1={v} y1="0" x2={v} y2="1000" />
              <line x1="0" y1={v} x2="1000" y2={v} />
            </g>
          ))}
          <circle cx="500" cy="500" r="180" fill="none" stroke="currentColor" strokeOpacity="0.25" />
          <circle cx="500" cy="500" r="340" fill="none" stroke="currentColor" strokeOpacity="0.15" />
          {lugares.map(l => {
            // [1.7.44] Etiquetas sin encimar: cada lugar conocido lleva
            // su lado y desplazamiento; el resto se ancla según su x
            // y se recorta dentro del lienzo.
            const ajustes = {
              'Centro / Plaza Patria': { dx: -34, dy: 118, ancla: 'end', nombre: 'Centro' },
              'Parque Rodolfo Landeros': { dx: 34, dy: 34, ancla: 'start', nombre: 'P. Landeros' },
              'Isla San Marcos': { dx: -26, dy: 150, ancla: 'end' },
              'San Francisco de los Romo': { dx: -34, dy: 10, ancla: 'end', nombre: 'San Fco. de los Romo' },
              'Pabellón de Arteaga': { dx: 26, dy: 118, ancla: 'start', nombre: 'Pabellón' },
              'Calvillo': { dx: 26, dy: -46, ancla: 'start' },
              'Aeropuerto AGU': { dx: 26, dy: 10, ancla: 'start' },
              'Jesús María': { dx: 26, dy: 10, ancla: 'start' },
            };
            const a = ajustes[l.nombre] || { dx: l.x > 620 ? -26 : 26, dy: 10, ancla: l.x > 620 ? 'end' : 'start' };
            const tx = Math.min(985, Math.max(15, l.x + a.dx));
            const ty = Math.min(975, Math.max(45, l.y + a.dy));
            return (
              <g key={l.nombre}>
                <line x1="500" y1="500" x2={l.x} y2={l.y} stroke="currentColor" strokeOpacity="0.18" />
                <circle cx={Math.min(975, Math.max(25, l.x))} cy={Math.min(975, Math.max(25, l.y))} r="17" fill="currentColor" />
                <text x={tx} y={ty} fontSize="46" fill="currentColor" textAnchor={a.ancla}>{a.nombre || l.nombre}</text>
              </g>
            );
          })}
          <circle cx="500" cy="500" r="20" fill="#f5c542" />
          <text x="500" y="452" fontSize="54" fill="#f5c542" textAnchor="middle">Centro</text>
        </svg>
      )}
      {textoSeguro(mapa?.nota) && <p className="jarvis-mapa-nota">{textoSeguro(mapa.nota)}</p>}
      {mundo?.activo && (
        <div className="jarvis-mundo">
          <svg viewBox="0 0 1000 500" className="jarvis-mapa-svg jarvis-globo-svg" role="img" aria-label="Globo del mundo, vista satélite esquemática">
            {/* [1.7.47] Globo épico: continentes esquemáticos,
                terminador, anillos orbitales y puntos con halo.
                Sigue siendo esquemático honesto; el fotorrealista
                es el God's Eye oficial de abajo. */}
            <defs>
              <radialGradient id="globoLuz" cx="38%" cy="34%" r="80%">
                <stop offset="0%" stopColor="#164e6b" />
                <stop offset="55%" stopColor="#0a2e44" />
                <stop offset="100%" stopColor="#04141f" />
              </radialGradient>
              <clipPath id="globoClip">
                <ellipse cx="500" cy="250" rx="470" ry="228" />
              </clipPath>
            </defs>
            <ellipse cx="500" cy="250" rx="492" ry="242" fill="none" stroke="#f5c542" strokeOpacity="0.35" strokeDasharray="3 14" />
            <ellipse cx="500" cy="250" rx="470" ry="228" fill="url(#globoLuz)" stroke="#7ee2ff" strokeOpacity="0.8" strokeWidth="2" />
            <g clipPath="url(#globoClip)">
              {/* Continentes (polígonos esquemáticos equirectangulares) */}
              <g fill="#1d7a8c" fillOpacity="0.85" stroke="#7ee2ff" strokeOpacity="0.55">
                <path d="M60,120 L150,70 L260,55 L330,90 L320,150 L270,175 L250,215 L215,205 L200,250 L230,300 L265,360 L300,420 L285,455 L250,400 L215,330 L185,285 L150,260 L120,300 L95,240 L70,190 Z" />
                <path d="M430,95 L500,60 L620,55 L760,70 L860,110 L900,160 L830,190 L780,175 L740,230 L700,300 L660,250 L600,270 L560,220 L520,260 L480,210 L440,180 L415,140 Z" />
                <path d="M455,215 L540,200 L590,245 L575,340 L530,420 L495,430 L470,340 L445,270 Z" />
                <path d="M790,330 L900,315 L945,365 L900,420 L810,410 L775,370 Z" />
              </g>
              {[-300, -180, -60, 60, 180, 300].map(dx => (
                <ellipse key={dx} cx={500 + dx / 2.6} cy="250" rx={Math.max(26, 470 - Math.abs(dx) * 1.25)} ry="228" fill="none" stroke="#7ee2ff" strokeOpacity="0.16" />
              ))}
              {[-150, -75, 0, 75, 150].map(dy => (
                <ellipse key={dy} cx="500" cy={250 + dy} rx={470 - Math.abs(dy) * 1.15} ry={Math.max(14, 60 - Math.abs(dy) * 0.22)} fill="none" stroke="#7ee2ff" strokeOpacity="0.14" />
              ))}
              <ellipse cx="720" cy="250" rx="330" ry="228" fill="#000" fillOpacity="0.28" />
              {Object.entries(mundo.capas_datos || {}).flatMap(([capa, datos]) =>
                (datos?.puntos || []).filter(p => p.x != null).slice(0, 120).map((p, i) => (
                  <g key={`${capa}-${i}`}>
                    <circle cx={p.x} cy={p.y} r={capa === 'terremotos' ? 13 : 8}
                      fill={{ terremotos: '#ff6b5e', vuelos: '#7ee2ff', radio: '#b6ff7e', satelites: '#e2b6ff' }[capa] || '#fff'} opacity="0.22" />
                    <circle cx={p.x} cy={p.y} r={capa === 'terremotos' ? 6 : 3.5}
                      fill={{ terremotos: '#ff6b5e', vuelos: '#7ee2ff', radio: '#b6ff7e', satelites: '#e2b6ff' }[capa] || '#fff'} opacity="0.95" />
                  </g>
                )))}
              <circle cx="215" cy="205" r="16" fill="#f5c542" opacity="0.25" />
              <circle cx="215" cy="205" r="8" fill="#f5c542" />
              <text x="215" y="168" fontSize="26" fill="#f5c542" textAnchor="middle">Centro</text>
            </g>
            <ellipse cx="500" cy="250" rx="470" ry="228" fill="none" stroke="#7ee2ff" strokeOpacity="0.35" transform="rotate(-14 500 250)" strokeDasharray="26 18" />
            <text x="500" y="66" fontSize="24" fill="#7ee2ff" textAnchor="middle" letterSpacing="6">OJO DEL MUNDO</text>
          </svg>
          <p className="jarvis-mapa-nota">
            Ojo del mundo: {Object.entries(mundo.capas_datos || {}).map(([capa, d]) =>
              `${etiquetaLegible(ETIQUETAS_CAPA, capa)} ${d?.estado === 'disponible' ? `(${(d.puntos || []).length})` : `(${d?.estado || 'sin pedir'})`}`).join(' · ') || 'sin capas'}.
            Fuentes: OpenSky, CelesTrak, USGS, Radio Browser.
          </p>
        </div>
      )}
      {godsEye?.activo && (
        <div className="jarvis-gods-eye">
          <div className="jarvis-panel-titulo">
            <span>Ojo del mundo · God's Eye View</span>
            <span className="jarvis-panel-linea" />
            <span className="jarvis-panel-sub">{godsEye.corriendo ? 'En vivo en tu equipo' : etiquetaLegible({}, godsEye.fase)}</span>
          </div>
          {godsEye.url ? (
            <iframe key={godsEye.url} className="jarvis-gods-eye-frame" src={godsEye.url} title="God's Eye View — globo del mundo" />
          ) : (
            <p className="jarvis-mapa-nota">
              {godsEye.instalado
                ? 'Di «MATEO, abre el ojo del mundo» o «llévame a Guadalajara».'
                : 'Di «MATEO, abre el ojo del mundo» y, con tu «sí», descargo el globo oficial en tu PC (commit fijado + hash + escaneo).'}
              {textoSeguro(godsEye.mensaje) ? ` ${textoSeguro(godsEye.mensaje)}` : ''}
            </p>
          )}
          {godsEye.destino && (
            <p className="jarvis-gods-eye-destino">
              Destino: {textoSeguro(godsEye.destino.nombre)}
            </p>
          )}
          <p className="jarvis-mapa-nota">{textoSeguro(godsEye.atribucion)}</p>
        </div>
      )}
      <div className={`jarvis-ojo-indicador${ojo?.activo ? ' activo' : ''}`} role="status">
        <span className="jarvis-ojo-punto" aria-hidden="true" />
        {ojo?.activo && ojo?.camara_real
          ? 'OJO ENCENDIDO · cámara activa · nunca graba'
          : textoSeguro(ojo?.motivo) || 'Ojo apagado · cámara sin usar'}
      </div>
      {servidor?.corriendo && (
        <p className="jarvis-mapa-nota">
          {servidor.mcp ? `MCP local en ${servidor.mcp_url} (token en Ajustes/HUD: ${String(servidor.mcp_token || '').slice(0, 8)}…). ` : ''}
          {servidor.satelites ? `Satélites LAN: abre ${servidor.satelite_url || ''} en tu celular y empareja con el código que enseña el HUD.` : ''}
        </p>
      )}
      {Array.isArray(ojo?.alertas) && ojo.alertas.length > 0 && (
        <p className="jarvis-mapa-nota">{textoSeguro(ojo.alertas[ojo.alertas.length - 1])}</p>
      )}
    </aside>
  );
}

/* [1.7.56] Fila con interruptor REAL: mismo ajuste que Ajustes,
   respuesta visual al instante (optimista) y guardado por el puente.
   Antes las filas de Sistemas parecían interruptores pero no se
   podían tocar, y el de activación ni se movía al clic. */
function FilaInterruptor({ etiqueta, encendido, onCambiar }) {
  return (
    <div className="jarvis-sistema-fila jarvis-sistema-interruptor">
      <span className={`jarvis-sistema-punto ${encendido ? 'si' : 'no'}`} aria-hidden="true" />
      <span className="jarvis-sistema-etiqueta">{etiqueta}</span>
      <Switch on={Boolean(encendido)} etiqueta={etiqueta} onChange={onCambiar} />
    </div>
  );
}

function FilaSistema({ etiqueta, valor }) {
  const clase = valor === true ? 'si' : valor === false ? 'no' : 'sin-dato';
  return (
    <div className="jarvis-sistema-fila">
      <span className={`jarvis-sistema-punto ${clase}`} aria-hidden="true" />
      <span className="jarvis-sistema-etiqueta">{etiqueta}</span>
      <span className="jarvis-sistema-valor">{fmtSiNo(valor)}</span>
    </div>
  );
}


/** [1.7.28] Checklist de arranque: ítems reales del backend
 * (micrófono, modelo, voz Piper/Kokoro/SAPI, memoria, wake). Lo que
 * no se pudo comprobar se enseña como tal, nunca como listo. */
const MARCA_CHECK = { ok: '✓', falta: '!', apagado: '–', sin_comprobar: '?' };

function ChecklistArranque({ items, compacto = false }) {
  if (!items || items.length === 0) return null;
  return (
    <ul className={`jarvis-checklist${compacto ? ' jarvis-checklist-compacto' : ''}`}>
      {items.map((item, i) => (
        <li
          key={item.id}
          className="jarvis-check-item"
          data-estado={item.estado}
          style={{ '--i': i }}
        >
          <span className="jarvis-check-marca" aria-hidden="true">
            {MARCA_CHECK[item.estado] || '?'}
          </span>
          <span className="jarvis-check-etiqueta">{textoSeguro(item.etiqueta)}</span>
          <span className="jarvis-check-detalle">{textoSeguro(item.detalle)}</span>
        </li>
      ))}
    </ul>
  );
}

/** [1.7.28] Media Bay: captura/imagen/resultado en panel animado.
 * La miniatura vive solo en memoria (backend); `guardada` solo es
 * cierto si Mateo pidió la captura por voz y ya está en Imágenes.
 * Cerrar olvida la miniatura, no borra archivos. */
function MediaBay({ media, onCerrar }) {
  if (!media) return null;
  return (
    <aside className="jarvis-media" aria-label="Media Bay">
      <span className="jarvis-media-esquina jarvis-media-esquina-tl" aria-hidden="true" />
      <span className="jarvis-media-esquina jarvis-media-esquina-tr" aria-hidden="true" />
      <span className="jarvis-media-esquina jarvis-media-esquina-bl" aria-hidden="true" />
      <span className="jarvis-media-esquina jarvis-media-esquina-br" aria-hidden="true" />
      <div className="jarvis-media-cabecera">
        <span className="jarvis-media-kicker">Media Bay</span>
        <span className="jarvis-media-titulo">{textoSeguro(media.titulo) || 'Resultado'}</span>
        <button
          type="button"
          className="jarvis-media-cerrar"
          onClick={onCerrar}
          aria-label="Cerrar Media Bay"
          title="Cerrar (olvida la miniatura; no borra archivos)"
        >
          ×
        </button>
      </div>
      {media.imagen ? (
        <div className="jarvis-media-imagen">
          <img src={media.imagen} alt={textoSeguro(media.titulo) || 'Captura de pantalla'} />
          <span className="jarvis-media-scan" aria-hidden="true" />
        </div>
      ) : (
        <p className="jarvis-media-sinvista">Sin vista previa en este equipo.</p>
      )}
      {textoSeguro(media.detalle) && <p className="jarvis-media-detalle">{textoSeguro(media.detalle)}</p>}
      <p className="jarvis-media-nota">
        {media.guardada
          ? 'Guardada en Imágenes porque la pediste por voz.'
          : 'Solo en memoria · no se guarda en disco.'}
      </p>
    </aside>
  );
}

/* ------------------------------------------------ [1.7.29] personalidades
   Jarvis / Friday / Compa: el backend manda `personalidad` en el
   snapshot de voz y `jarvis_personalidad` en settings. El HUD solo
   enseña cuál está activa; se cambia en Ajustes o por voz. */
const PERSONALIDADES = {
  jarvis: { nombre: 'Jarvis', detalle: 'Formal y preciso, mayordomo técnico.' },
  friday: { nombre: 'Friday', detalle: 'Directa y operativa, frases cortas.' },
  compa: { nombre: 'Compa', detalle: 'Cercano, de compa a compa, sin perder claridad.' },
};
const personalidadDe = clave => PERSONALIDADES[clave] || PERSONALIDADES.jarvis;

/* Severidad del centinela → color semántico (mismo lenguaje que el
   estado: cian informa, dorado avisa, rojo alerta, gris menor). */
function claseSeveridad(severidad) {
  const s = String(severidad || '').toLowerCase();
  if (['critica', 'crítica', 'alta', 'grave', 'error'].includes(s)) return 'critica';
  if (['aviso', 'advertencia', 'media', 'warn', 'warning'].includes(s)) return 'aviso';
  if (['baja', 'menor'].includes(s)) return 'baja';
  return 'info';
}

/* ------------------------------------------ [1.7.29] galaxia de memoria
   Cada recuerdo real es una estrella: agrupadas por categoría (color
   sobrio sólido, sin degradados), tamaño por antigüedad (más grande =
   más antiguo, ya consolidado) y rotación 3D suave en canvas ligero.
   Hover/clic enseña el texto; el buscador resalta coincidencias y
   atenúa el resto. Sin recuerdos, estado vacío honesto: no se inventa
   ni una estrella. `prefers-reduced-motion` deja la galaxia quieta. */
const COLORES_CATEGORIA = [
  { hex: '#67e8f9', rgb: '103, 232, 249' },
  { hex: '#d4af6a', rgb: '212, 175, 106' },
  { hex: '#8fbc94', rgb: '143, 188, 148' },
  { hex: '#9db4c0', rgb: '157, 180, 192' },
  { hex: '#e0655f', rgb: '224, 101, 95' },
  { hex: '#e8f4f8', rgb: '232, 244, 248' },
  { hex: '#c98f4e', rgb: '201, 143, 78' },
  { hex: '#5fb4a5', rgb: '95, 180, 165' },
];

function hashTexto(texto) {
  let h = 2166136261;
  const s = String(texto || '');
  for (let i = 0; i < s.length; i += 1) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0) / 4294967295;
}

function fechaRecuerdo(valor) {
  if (valor == null || valor === '') return null;
  const n = typeof valor === 'number' ? valor : Number(valor);
  const fecha = Number.isFinite(n) && String(valor).trim() !== '' && !String(valor).includes('-')
    ? new Date(n < 1e12 ? n * 1000 : n)
    : new Date(valor);
  return Number.isNaN(fecha.getTime()) ? null : fecha;
}

function GalaxiaMemoria({ recuerdos, esDemo, busqueda, onBusqueda, seleccionadoId, onSeleccionar }) {
  const lienzoRef = useRef(null);
  const proyectadasRef = useRef([]);
  const anguloRef = useRef(0.5);

  const categorias = [...new Set(recuerdos.map(r => r.categoria || 'general'))].sort();
  const colorDe = categoria => COLORES_CATEGORIA[
    Math.max(0, categorias.indexOf(categoria || 'general')) % COLORES_CATEGORIA.length
  ];
  const termino = busqueda.trim().toLowerCase();
  const coincide = r => !termino
    || String(r.texto || '').toLowerCase().includes(termino)
    || String(r.categoria || '').toLowerCase().includes(termino);
  const coincidencias = recuerdos.filter(coincide);
  const seleccionado = recuerdos.find(r => String(r.id) === String(seleccionadoId))
    || (termino ? coincidencias[0] : null) || null;

  /* Posiciones 3D deterministas: centro por categoría sobre una esfera
     y desplazamiento por hash del id/texto. La misma memoria cae
     siempre en el mismo sitio; nada salta entre aperturas. */
  const estrellas = recuerdos.map((r) => {
    const indiceCat = Math.max(0, categorias.indexOf(r.categoria || 'general'));
    const totalCat = Math.max(1, categorias.length);
    const angCat = (indiceCat / totalCat) * Math.PI * 2;
    const centro = {
      x: Math.cos(angCat) * 0.58,
      y: Math.sin(angCat * 2 + 0.7) * 0.3,
      z: Math.sin(angCat) * 0.58,
    };
    const h1 = hashTexto(`${r.id}-${r.texto}`);
    const h2 = hashTexto(`${r.texto}-${r.id}-b`);
    const h3 = hashTexto(`${r.id}-c-${r.categoria}`);
    const fecha = fechaRecuerdo(r.creado_en);
    const dias = fecha ? Math.max(0, (Date.now() - fecha.getTime()) / 86400000) : null;
    return {
      recuerdo: r,
      x: centro.x + (h1 - 0.5) * 0.62,
      y: centro.y + (h2 - 0.5) * 0.62,
      z: centro.z + (h3 - 0.5) * 0.62,
      centro,
      // Más antiguo = estrella más grande (memoria consolidada).
      radio: dias == null ? 3.6 : 2.8 + Math.min(1, dias / 180) * 3.4,
      color: colorDe(r.categoria),
      coincide: coincide(r),
      seleccionada: seleccionado && String(r.id) === String(seleccionado.id),
    };
  });
  const estrellasRef = useRef(estrellas);
  estrellasRef.current = estrellas;

  useEffect(() => {
    const lienzo = lienzoRef.current;
    if (!lienzo || recuerdos.length === 0) return undefined;
    const ctx = lienzo.getContext('2d');
    if (!ctx) return undefined;
    let ancho = 0;
    let alto = 0;
    const ajustar = () => {
      const caja = lienzo.getBoundingClientRect();
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      ancho = Math.max(1, caja.width);
      alto = Math.max(1, caja.height);
      lienzo.width = Math.round(ancho * dpr);
      lienzo.height = Math.round(alto * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    ajustar();

    const dibujar = () => {
      const lista = estrellasRef.current;
      const cx = ancho / 2;
      const cy = alto / 2;
      const escala = Math.min(ancho, alto) * 0.66;
      const cosY = Math.cos(anguloRef.current);
      const sinY = Math.sin(anguloRef.current);
      const inclinacion = 0.42;
      const cosX = Math.cos(inclinacion);
      const sinX = Math.sin(inclinacion);
      const proyectar = (p) => {
        const x1 = p.x * cosY + p.z * sinY;
        const z1 = -p.x * sinY + p.z * cosY;
        const y2 = p.y * cosX - z1 * sinX;
        const z2 = p.y * sinX + z1 * cosX;
        const perspectiva = 1 / (1.7 - z2 * 0.45);
        return { sx: cx + x1 * escala * perspectiva * 1.35, sy: cy + y2 * escala * perspectiva * 1.35, z: z2, perspectiva };
      };
      ctx.clearRect(0, 0, ancho, alto);
      // Órbitas tenues de referencia (sólidas, sin degradado).
      for (const factor of [0.55, 0.85, 1.12]) {
        ctx.beginPath();
        ctx.ellipse(cx, cy, escala * factor * 1.18, escala * factor * 0.52, -0.18, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(157, 180, 192, 0.18)';
        ctx.lineWidth = 1;
        ctx.stroke();
      }
      const puntos = lista.map(e => ({ ...e, ...proyectar(e), centroP: proyectar(e.centro) }));
      // Hilos tenues estrella → centro de su categoría.
      for (const p of puntos) {
        ctx.beginPath();
        ctx.moveTo(p.centroP.sx, p.centroP.sy);
        ctx.lineTo(p.sx, p.sy);
        ctx.strokeStyle = `rgba(${p.color.rgb}, ${p.coincide ? 0.28 : 0.05})`;
        ctx.lineWidth = 1;
        ctx.stroke();
      }
      puntos.sort((a, b) => a.z - b.z);
      proyectadasRef.current = puntos;
      for (const p of puntos) {
        const profundidad = 0.45 + ((p.z + 1) / 2) * 0.55;
        const alfa = (p.coincide ? 0.95 : 0.16) * profundidad;
        const radio = p.radio * p.perspectiva * 1.5 * (p.seleccionada ? 1.35 : 1);
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, radio * 2.6, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(${p.color.rgb}, ${alfa * 0.14})`;
        ctx.fill();
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, radio, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(${p.color.rgb}, ${alfa})`;
        ctx.fill();
        if (p.seleccionada || (termino && p.coincide)) {
          const lado = radio + 7;
          ctx.strokeStyle = `rgba(${p.color.rgb}, ${p.seleccionada ? 0.95 : 0.55})`;
          ctx.lineWidth = 1.4;
          for (const [dx, dy] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
            ctx.beginPath();
            ctx.moveTo(p.sx + dx * lado, p.sy + dy * lado - dy * 6);
            ctx.lineTo(p.sx + dx * lado, p.sy + dy * lado);
            ctx.lineTo(p.sx + dx * lado - dx * 6, p.sy + dy * lado);
            ctx.stroke();
          }
        }
      }
    };

    const reducido = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const observador = new ResizeObserver(() => { ajustar(); dibujar(); });
    observador.observe(lienzo);
    if (reducido) {
      dibujar();
      return () => observador.disconnect();
    }
    let raf = 0;
    let ultimo = performance.now();
    const paso = (ahora) => {
      const dt = Math.min(0.05, (ahora - ultimo) / 1000);
      ultimo = ahora;
      anguloRef.current += dt * 0.07;
      dibujar();
      raf = requestAnimationFrame(paso);
    };
    raf = requestAnimationFrame(paso);
    return () => { cancelAnimationFrame(raf); observador.disconnect(); };
  }, [recuerdos.length, termino, seleccionadoId]);

  const estrellaEn = (evento) => {
    const caja = lienzoRef.current?.getBoundingClientRect();
    if (!caja) return null;
    const x = evento.clientX - caja.left;
    const y = evento.clientY - caja.top;
    let mejor = null;
    let mejorDistancia = 22;
    for (const p of proyectadasRef.current) {
      const d = Math.hypot(p.sx - x, p.sy - y);
      if (d < mejorDistancia) { mejorDistancia = d; mejor = p; }
    }
    return mejor;
  };

  if (recuerdos.length === 0) {
    return (
      <div className="jarvis-galaxia jarvis-galaxia-vacia">
        <p className="jarvis-galaxia-kicker">Galaxia de memoria</p>
        <p className="jarvis-galaxia-vacio-titulo">Aún no recuerdo nada de ti</p>
        <p className="jarvis-galaxia-vacio-detalle">
          Cuando me digas «MATEO, recuerda que…», cada recuerdo aparecerá
          aquí como una estrella. Sin recuerdos no invento ninguna.
        </p>
      </div>
    );
  }

  const fechaSel = seleccionado ? fechaRecuerdo(seleccionado.creado_en) : null;
  return (
    <div className="jarvis-galaxia">
      <div className="jarvis-galaxia-cabecera">
        <div>
          <p className="jarvis-galaxia-kicker">Galaxia de memoria</p>
          <p className="jarvis-galaxia-resumen">
            {recuerdos.length} {recuerdos.length === 1 ? 'recuerdo' : 'recuerdos'}
            {' · '}color por categoría{' · '}más grande = más antiguo
            {esDemo && <span className="jarvis-demo-sello">Datos de demostración</span>}
          </p>
        </div>
        <input
          className="jarvis-galaxia-buscador"
          type="search"
          value={busqueda}
          onChange={e => onBusqueda(e.target.value)}
          placeholder="Buscar en tu memoria…"
          aria-label="Buscar en la galaxia de memoria"
        />
      </div>
      {termino && (
        <p className="jarvis-galaxia-coincidencias" role="status">
          {coincidencias.length === 0
            ? `Sin coincidencias para «${busqueda.trim()}».`
            : `${coincidencias.length} ${coincidencias.length === 1 ? 'coincidencia' : 'coincidencias'} resaltada${coincidencias.length === 1 ? '' : 's'}.`}
        </p>
      )}
      <div className="jarvis-galaxia-cuerpo">
        <div className="jarvis-galaxia-lienzo-marco">
          <span className="jarvis-media-esquina jarvis-media-esquina-tl" aria-hidden="true" />
          <span className="jarvis-media-esquina jarvis-media-esquina-tr" aria-hidden="true" />
          <span className="jarvis-media-esquina jarvis-media-esquina-bl" aria-hidden="true" />
          <span className="jarvis-media-esquina jarvis-media-esquina-br" aria-hidden="true" />
          <canvas
            ref={lienzoRef}
            className="jarvis-galaxia-lienzo"
            role="img"
            aria-label={`Galaxia con ${recuerdos.length} recuerdos agrupados por categoría`}
            onPointerMove={e => { const p = estrellaEn(e); if (p) onSeleccionar(p.recuerdo.id); }}
            onClick={e => { const p = estrellaEn(e); if (p) onSeleccionar(p.recuerdo.id); }}
          />
          <div className="jarvis-galaxia-leyenda">
            {categorias.map(cat => (
              <span key={cat}>
                <span className="jarvis-galaxia-punto" style={{ background: colorDe(cat).hex }} aria-hidden="true" />
                {etiquetaLegible({ pc: 'PC' }, cat)} · {recuerdos.filter(r => (r.categoria || 'general') === cat).length}
              </span>
            ))}
          </div>
        </div>
        <aside className="jarvis-galaxia-detalle" aria-live="polite">
          {seleccionado ? (
            <>
              <p className="jarvis-galaxia-detalle-kicker">
                <span
                  className="jarvis-galaxia-punto"
                  style={{ background: colorDe(seleccionado.categoria).hex }}
                  aria-hidden="true"
                />
                {etiquetaLegible({ pc: 'PC' }, seleccionado.categoria || 'general')}
                {' · '}
                {fechaSel
                  ? fechaSel.toLocaleDateString('es-MX', { day: 'numeric', month: 'long', year: 'numeric' })
                  : 'sin fecha'}
              </p>
              <p className="jarvis-galaxia-detalle-texto">{textoSeguro(seleccionado.texto)}</p>
            </>
          ) : (
            <p className="jarvis-galaxia-detalle-vacio">
              Pasa el mouse sobre una estrella o elige un recuerdo de la
              lista para ver su texto.
            </p>
          )}
          <div className="jarvis-galaxia-lista" role="list" aria-label="Recuerdos">
            {recuerdos.map(r => (
              <button
                key={r.id}
                type="button"
                role="listitem"
                className="jarvis-galaxia-item"
                data-activo={seleccionado && String(r.id) === String(seleccionado.id) ? 'true' : 'false'}
                data-coincide={coincide(r) ? 'true' : 'false'}
                aria-pressed={Boolean(seleccionado && String(r.id) === String(seleccionado.id))}
                onClick={() => onSeleccionar(r.id)}
              >
                <span className="jarvis-galaxia-punto" style={{ background: colorDe(r.categoria).hex }} aria-hidden="true" />
                <span>{textoSeguro(r.texto)}</span>
              </button>
            ))}
          </div>
        </aside>
      </div>
    </div>
  );
}

/** [1.7.29] Alertas del centinela: solo las que manda el backend,
 * con severidad semántica. `temp_motivo` se enseña tal cual: si
 * Windows no expone la temperatura, se dice, no se inventa. */
function PanelCentinela({ centinela }) {
  const alertas = Array.isArray(centinela?.alertas) ? centinela.alertas : [];
  if (!centinela?.activo && alertas.length === 0) return null;
  return (
    <div className="jarvis-centinela" aria-label="Centinela">
      <div className="jarvis-panel-titulo">
        <span>Centinela</span>
        <span className="jarvis-panel-linea" />
        <span className="jarvis-panel-sub">
          {alertas.length === 0 ? 'sin alertas' : `${alertas.length} ${alertas.length === 1 ? 'alerta' : 'alertas'}`}
        </span>
      </div>
      {alertas.length === 0 ? (
        <p className="jarvis-centinela-ok">Todo tranquilo por ahora.</p>
      ) : (
        <ul className="jarvis-centinela-lista">
          {alertas.map((alerta, i) => (
            <li
              key={`${i}-${alerta.tipo || 'alerta'}`}
              className="jarvis-centinela-alerta"
              data-severidad={claseSeveridad(alerta.severidad)}
            >
              <span className="jarvis-centinela-tipo">{etiquetaLegible(ETIQUETAS_TIPO, alerta.tipo)}</span>
              <span>{textoSeguro(alerta.mensaje)}</span>
            </li>
          ))}
        </ul>
      )}
      {centinela?.temp_motivo && (
        <p className="jarvis-centinela-temp">{textoSeguro(centinela.temp_motivo)}</p>
      )}
    </div>
  );
}

/** [1.7.29] Sugerencia de rutina aprendida: solo sugiere. No hay botón
 * de ejecutar a propósito: si Mateo la quiere, la pide por voz. */
function TarjetaSugerencia({ sugerencia, onDescartar }) {
  if (!textoSeguro(sugerencia?.mensaje)) return null;
  return (
    <div className="jarvis-sugerencia" role="status">
      <span className="jarvis-media-esquina jarvis-media-esquina-tl" aria-hidden="true" />
      <span className="jarvis-media-esquina jarvis-media-esquina-br" aria-hidden="true" />
      <p className="jarvis-sugerencia-kicker">Rutina aprendida · sugerencia</p>
      <p className="jarvis-sugerencia-texto">{textoSeguro(sugerencia.mensaje)}</p>
      <p className="jarvis-sugerencia-nota">
        Solo sugiere, nunca ejecuta nada por su cuenta. Si la quieres, pídela por voz.
      </p>
      <button type="button" className="jarvis-btn-hud" onClick={onDescartar}>
        Ahora no
      </button>
    </div>
  );
}

/** [1.7.41] Reloj local real del HUD. Estado propio: solo este nodo
 * se repinta cada segundo, no toda la escena. */
function RelojHud() {
  const [ahora, setAhora] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setAhora(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  const hora = ahora.toLocaleTimeString('es-MX', {
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  });
  const fecha = ahora.toLocaleDateString('es-MX', {
    weekday: 'short', day: 'numeric', month: 'short',
  });
  return (
    <span className="jarvis-reloj" aria-label={`Hora local ${hora}`}>
      <span className="jarvis-reloj-hora">{hora}</span>
      <span className="jarvis-reloj-fecha">{fecha} · local</span>
    </span>
  );
}

/** [1.7.41] Subtítulos en vivo: el parcial real mientras escucha o
 * transcribe; si no, el último turno real. Visual (la transcripción
 * del panel ya anuncia por aria-live, no se duplica el anuncio). */
function Subtitulos({ estado, parcial, ultimoUsuario, ultimoJarvis }) {
  const enVivo = (estado === 'escuchando' || estado === 'transcribiendo')
    && parcial;
  const quien = enVivo ? 'Tú · en vivo'
    : estado === 'hablando' && ultimoJarvis ? 'Jarvis'
      : ultimoUsuario ? 'Tú' : ultimoJarvis ? 'Jarvis' : null;
  const texto = enVivo ? parcial
    : estado === 'hablando' && ultimoJarvis ? ultimoJarvis
      : ultimoUsuario || ultimoJarvis;
  if (!texto || !quien) return null;
  return (
    <div className="jarvis-subtitulos" aria-hidden="true">
      <span className="jarvis-subtitulos-quien" data-vivo={enVivo ? 'true' : 'false'}>
        {quien}
      </span>
      <p key={texto} className="jarvis-subtitulos-texto">
        {quien.startsWith('Tú') ? `«${texto}»` : texto}
        {enVivo && <span className="jarvis-subtitulos-cursor" />}
      </p>
    </div>
  );
}

export function VoiceChat({ data }) {
  const { voiceChat, jarvisHudPedido } = useStore();
  const vc = voiceChat || data?.voiceChat || {
    state: 'parado', partial: '', history: [], error: '', missing: [],
  };
  const estado = textoSeguro(vc.state) || 'parado';
  const activo = estado !== 'parado';
  const hablando = estado === 'hablando';
  const faltas = vc.missing || [];
  const historial = (vc.history || []).slice(-6);
  const ultimoUsuario = textoSeguro([...(vc.history || [])].reverse()
    .find(t => t.role === 'user')?.text) || textoSeguro(vc.partial);
  const ultimoJarvis = textoSeguro([...(vc.history || [])].reverse()
    .find(t => t.role === 'assistant')?.text);
  const recordatorios = vc.reminders || [];
  const vozRespuesta = vc.ttsEngine === 'piper'
    ? 'Piper · voz natural en español'
    : 'Voz de Windows (SAPI5)';
  const ajustes = data?.settings || {};
  const activacion = ajustes.jarvis_wake !== undefined
    ? ajustes.jarvis_wake !== false : data?.jarvisWake !== false;
  const telemetria = vc.telemetry && typeof vc.telemetry === 'object'
    ? vc.telemetry : null;
  // [1.7.28] Tema/núcleo persistidos (backend manda; settings es el
  // respaldo optimista al pulsar) y color semántico por estado.
  const tema = data?.settings?.jarvis_tema || vc.tema || 'cian';
  const nucleo = data?.settings?.jarvis_nucleo || vc.nucleo || 'esfera';
  const colorEstado = vc.colorEstado
    || (vc.error ? 'rojo'
      : estado === 'pensando' || estado === 'transcribiendo' ? 'dorado'
        : estado === 'parado' ? 'gris' : 'cian');
  const checklist = vc.checklist || [];
  const [mediaOcultaId, setMediaOcultaId] = useState(null);
  const media = vc.media && vc.media.id !== mediaOcultaId ? vc.media : null;
  /* [1.7.29] Personalidad, centinela, gestos, galaxia y rutinas.
     Todo defensivo: si el backend aún no manda un bloque, la UI lo
     trata como apagado/vacío y no inventa datos. Settings manda para
     la personalidad (optimista al cambiarla en Ajustes); el snapshot
     de voz es el respaldo y la fuente del resto. */
  const personalidad = personalidadDe(
    data?.settings?.jarvis_personalidad || vc.personalidad || 'jarvis');
  const centinela = vc.centinela && typeof vc.centinela === 'object'
    ? vc.centinela
    : (data?.settings?.jarvis_centinela ? { activo: true, alertas: [] } : null);
  const gestos = vc.gestos && typeof vc.gestos === 'object'
    ? vc.gestos
    : (data?.settings?.jarvis_gestos ? { activo: true } : null);
  const recuerdosGalaxia = Array.isArray(vc.galaxia?.recuerdos)
    ? vc.galaxia.recuerdos
    : (Array.isArray(vc.galaxia) ? vc.galaxia : []);
  const [vistaGalaxia, setVistaGalaxia] = useState(false);
  const [busquedaGalaxia, setBusquedaGalaxia] = useState('');
  const [recuerdoSelId, setRecuerdoSelId] = useState(null);
  const [sugerenciaOculta, setSugerenciaOculta] = useState('');
  /* [1.7.30] Dictado/documentos/estudio desde el snapshot real. */
  const dictado = vc.dictado && typeof vc.dictado === 'object' ? vc.dictado : null;
  const documentosSnap = vc.documentos && typeof vc.documentos === 'object' ? vc.documentos : null;
  const estudioSnap = vc.estudio && typeof vc.estudio === 'object' ? vc.estudio : null;
  /* [1.7.31] Jarvis de verdad desde el snapshot real. */
  const verdad = vc.jarvis_verdad && typeof vc.jarvis_verdad === 'object'
    ? vc.jarvis_verdad : null;
  const sugerencia = vc.sugerencia_rutina
    && `${vc.sugerencia_rutina.accion || ''}|${vc.sugerencia_rutina.mensaje || ''}` !== sugerenciaOculta
    ? vc.sugerencia_rutina : null;

  const escenaRef = useRef(null);
  const audioRef = useRef(null);
  const [sonido, setSonido] = useState(() => {
    try { return localStorage.getItem('mateoJarvisSonido') !== 'no'; }
    catch { return true; }
  });
  const sonidoRef = useRef(true);
  sonidoRef.current = sonido;
  const [hud, setHud] = useState(false);
  const [controles, setControles] = useState(false);
  const [arrancando, setArrancando] = useState(false);

  /* Historial de telemetría para las sparklines: se acumula en memoria
     desde lo que manda el backend, sin inventar muestras. */
  const [historialTele, setHistorialTele] = useState([]);
  const ultimaMuestra = useRef({ cuando: 0, firma: '' });
  useEffect(() => {
    if (!telemetria) return;
    const firma = JSON.stringify(telemetria);
    const ahora = Date.now();
    if (firma === ultimaMuestra.current.firma
      && ahora - ultimaMuestra.current.cuando < 4000) return;
    ultimaMuestra.current = { cuando: ahora, firma };
    setHistorialTele(prev => [...prev.slice(-39), { ...telemetria }]);
  }, [telemetria]);

  /* Arranque: al pasar de parado a activo, secuencia con los anillos
     resolviéndose y el checklist real entrando por filas. El chime
     suena al despertar a escuchando. */
  const estadoPrevio = useRef(estado);
  const arranqueTimer = useRef(null);
  useEffect(() => () => {
    if (arranqueTimer.current) clearTimeout(arranqueTimer.current);
  }, []);
  useEffect(() => {
    const previo = estadoPrevio.current;
    estadoPrevio.current = estado;
    if (previo === 'parado' && estado !== 'parado') {
      const reducido = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      setArrancando(true);
      // El temporizador vive en un ref: si el estado cambia a mitad
      // (esperando → escuchando), la secuencia no se cancela ni se
      // queda el overlay invisible para siempre.
      if (arranqueTimer.current) clearTimeout(arranqueTimer.current);
      arranqueTimer.current = setTimeout(
        () => setArrancando(false), reducido ? 1600 : 3400);
    }
    if (previo === 'esperando' && estado === 'escuchando' && sonidoRef.current) {
      sonidoDespertar(audioRef.current);
    }
    return undefined;
  }, [estado]);

  /* HUD a pantalla completa sobre la escena. Si el contenedor (Qt
     WebEngine) deniega el fullscreen real, el HUD se queda como capa
     fija a pantalla completa: misma vista, salida con Esc o botón. */
  useEffect(() => {
    const alCambiar = () => {
      if (!document.fullscreenElement) {
        setHud(prev => (prev === 'completo' ? false : prev));
      }
    };
    document.addEventListener('fullscreenchange', alCambiar);
    return () => document.removeEventListener('fullscreenchange', alCambiar);
  }, []);

  useEffect(() => {
    if (hud !== 'capa') return undefined;
    const teclas = (evento) => {
      if (evento.key === 'Escape') {
        // Esc sale del HUD sin parar a Jarvis (la parada con Esc de
        // App.jsx sigue valiendo fuera del HUD).
        evento.stopPropagation();
        evento.preventDefault();
        setHud(false);
      }
    };
    window.addEventListener('keydown', teclas, true);
    return () => window.removeEventListener('keydown', teclas, true);
  }, [hud]);

  const alternarHud = async () => {
    if (hud === 'completo') {
      try { await document.exitFullscreen(); } catch { /* ya salió */ }
      setHud(false);
      return;
    }
    if (hud === 'capa') {
      setHud(false);
      return;
    }
    const escena = escenaRef.current;
    if (escena && escena.requestFullscreen) {
      try {
        await escena.requestFullscreen();
        setHud('completo');
        return;
      } catch {
        /* sin fullscreen real: capa fija */
      }
    }
    setHud('capa');
  };

  const iniciar = () => {
    if (sonido) sonidoEncendido(asegurarAudio(audioRef));
    bridge.startVoiceChat();
  };

  /* [1.7.28] Tema y núcleo: optimista en local + persistido en el
     backend (settings.json). La tecla V alterna aro↔esfera. */
  const cambiarTema = (nuevo) => ajustarJarvis('jarvis_tema', nuevo);
  const cambiarNucleo = (nuevo) => ajustarJarvis('jarvis_nucleo', nuevo);
  const alternarNucleo = () => cambiarNucleo(nucleo === 'aro' ? 'esfera' : 'aro');

  useEffect(() => {
    const teclas = (evento) => {
      if (evento.metaKey || evento.ctrlKey || evento.altKey) return;
      const tecla = evento.key.toLowerCase();
      if (tecla !== 'v' && tecla !== 'g') return;
      const destino = evento.target;
      if (destino && (destino.tagName === 'INPUT'
        || destino.tagName === 'TEXTAREA'
        || destino.tagName === 'SELECT'
        || destino.isContentEditable)) return;
      if (tecla === 'g') setVistaGalaxia(prev => !prev);
      else alternarNucleo();
    };
    window.addEventListener('keydown', teclas);
    return () => window.removeEventListener('keydown', teclas);
  });

  /* [1.7.28] Parallax sutil: capas a distinta profundidad según el
     ratón, vía variables CSS (sin re-render). Con movimiento
     reducido no se mueve nada. */
  const parallax = (evento) => {
    const escena = escenaRef.current;
    if (!escena) return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const caja = escena.getBoundingClientRect();
    const nx = ((evento.clientX - caja.left) / caja.width - 0.5) * 2;
    const ny = ((evento.clientY - caja.top) / caja.height - 0.5) * 2;
    escena.style.setProperty('--px', nx.toFixed(3));
    escena.style.setProperty('--py', ny.toFixed(3));
  };
  const parallaxFuera = () => {
    const escena = escenaRef.current;
    if (!escena) return;
    escena.style.setProperty('--px', '0');
    escena.style.setProperty('--py', '0');
  };

  const alternarSonido = () => {
    const siguiente = !sonido;
    setSonido(siguiente);
    try { localStorage.setItem('mateoJarvisSonido', siguiente ? 'si' : 'no'); } catch { /* sin almacenamiento */ }
    if (siguiente) sonidoDespertar(asegurarAudio(audioRef));
  };

  /* [1.7.56] Todo interruptor de esta pantalla guarda su ajuste real
     igual que Ajustes: optimista al instante + puente. */
  const ajustarJarvis = (clave, valor) => {
    acciones.aplicarAjuste(clave, valor);
    bridge.setSetting(clave, String(valor));
  };
  const valorAjuste = (clave, respaldo) => (
    ajustes[clave] !== undefined ? Boolean(ajustes[clave]) : Boolean(respaldo));
  const ciclarPersonalidad = () => {
    const orden = ['jarvis', 'friday', 'compa'];
    const actual = ajustes.jarvis_personalidad || vc.personalidad || 'jarvis';
    ajustarJarvis('jarvis_personalidad', orden[(orden.indexOf(actual) + 1) % orden.length]);
  };

  const enHud = Boolean(hud);

  /* [1.7.28] Clic en la píldora flotante: App pidió abrir el HUD. */
  useEffect(() => {
    if (!jarvisHudPedido) return;
    acciones.consumirHudJarvis();
    if (!hud) alternarHud();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jarvisHudPedido]);

  /* [1.7.60] Texto editorial principal: siempre real (parcial en
     vivo, último turno o la frase de estado), jamás inventado. */
  const parcialReal = textoSeguro(vc.partial);
  const textoPrincipal = estado === 'hablando' && ultimoJarvis ? ultimoJarvis
    : (estado === 'escuchando' || estado === 'transcribiendo') && parcialReal
      ? `«${parcialReal}»`
      : estado === 'pensando' || estado === 'transcribiendo' ? 'Estoy en eso.'
        : estado === 'escuchando' ? 'Te escucho, Mateo.'
          : estado === 'esperando' ? 'Di «MATEO».'
            : estado === 'parado' ? 'Jarvis detenido.'
              : estado === 'pausando' ? 'Pausando…'
                : ultimoJarvis || 'Te escucho, Mateo.';
  const claseTextoPrincipal = textoPrincipal.length > 150 ? 'jarvis-titular jarvis-titular-largo'
    : textoPrincipal.length > 55 ? 'jarvis-titular jarvis-titular-medio' : 'jarvis-titular';
  const etiquetaMicro = {
    parado: 'DETENIDO', esperando: 'ESPERANDO «MATEO»',
    escuchando: 'ESCUCHANDO', transcribiendo: 'TRANSCRIBIENDO',
    pensando: 'PENSANDO', hablando: 'HABLANDO', pausando: 'PAUSANDO',
  }[estado] || estado.toUpperCase();
  /* Módulos en línea discreta: solo estado real, nada anunciado sin
     conectar. null = sin comprobar (punto hueco). */
  const modulosLinea = [
    ['Voz', activo ? true : false],
    ['Memoria', recuerdosGalaxia.length > 0 ? true
      : documentosSnap ? documentosSnap.fragmentos > 0 : null],
    ['Pantalla', vc.visionReady === true ? true
      : vc.visionReady === false ? false : null],
    ['Casa', verdad ? Boolean(verdad.casa?.configurada) : null],
  ];

  return (
    <div className="page">
      <div className="page-inner">
        <section
          ref={escenaRef}
          className={`jarvis-escena jarvis-topo${enHud ? ' jarvis-hud' : ''}${hud === 'capa' ? ' jarvis-hud-capa' : ''}${controles ? ' jarvis-controles-abiertos' : ''}`}
          data-estado={estado}
          data-tema={tema}
          data-color={colorEstado}
          data-nucleo={nucleo}
          onPointerMove={parallax}
          onPointerLeave={parallaxFuera}
        >
          <TopografiaJarvis estado={estado} nivel={vc.micLevel} arrancando={arrancando} error={textoSeguro(vc.error)} />
          <div className="jarvis-cabecera">
            <p className="jarvis-marca">MATEO — JARVIS</p>
            <div className="jarvis-cabecera-acciones">
              {gestos?.camara_encendida && (
                <span className="jarvis-camara" role="status">
                  <span className="jarvis-camara-punto" aria-hidden="true" />
                  Cámara encendida
                </span>
              )}
              {dictado?.estado === 'grabando' && (
                <span className="jarvis-camara" role="status">
                  <span className="jarvis-camara-punto" aria-hidden="true" />
                  Dictando…
                </span>
              )}
              {verdad?.bandeja?.microfono && (
                <span className="jarvis-camara" role="status">
                  <span className="jarvis-camara-punto" aria-hidden="true" />
                  Micrófono activo · bandeja
                </span>
              )}
              {verdad?.identidad?.solo_mi_voz && (
                <span className="jarvis-personalidad" role="status">Solo tu voz</span>
              )}
              <RelojHud />
              <span className="jarvis-local">100% LOCAL</span>
              <button
                type="button"
                className="jarvis-btn-hud"
                onClick={() => setControles(prev => !prev)}
                aria-pressed={controles}
                aria-expanded={controles}
              >
                {controles ? 'Cerrar controles' : 'Controles'}
              </button>
              <button
                type="button"
                className="jarvis-btn-hud jarvis-btn-hud-principal"
                onClick={alternarHud}
                aria-pressed={enHud}
              >
                {enHud ? 'Salir del HUD' : 'HUD'}
              </button>
            </div>
          </div>

          {vistaGalaxia ? (
            <GalaxiaMemoria
              recuerdos={recuerdosGalaxia}
              esDemo={Boolean(vc.galaxia?.demo)}
              busqueda={busquedaGalaxia}
              onBusqueda={setBusquedaGalaxia}
              seleccionadoId={recuerdoSelId}
              onSeleccionar={setRecuerdoSelId}
            />
          ) : (
          <div className="jarvis-cuerpo">
            <div className="jarvis-col-izq">
              <div className="jarvis-ajustes-menu" aria-label="Ajustes de Jarvis">
                <span className="jarvis-temas" role="group" aria-label="Tema del HUD">
                  {['cian', 'dorado', 'rojo'].map(t => (
                    <button
                      key={t}
                      type="button"
                      className="jarvis-tema-punto"
                      data-tema={t}
                      data-activo={tema === t ? 'true' : 'false'}
                      onClick={() => cambiarTema(t)}
                      aria-pressed={tema === t}
                      aria-label={`Tema ${t}`}
                      title={`Tema ${t}`}
                    />
                  ))}
                </span>
                <button type="button" className="jarvis-btn-hud" onClick={alternarNucleo}
                  title="Alternar núcleo aro/esfera (tecla V)">
                  Núcleo: {nucleo === 'aro' ? 'Aro' : 'Esfera'}
                </button>
                <button type="button" className="jarvis-btn-hud jarvis-sonido-btn"
                  onClick={alternarSonido} role="switch" aria-checked={sonido}
                  aria-label="Sonidos de interfaz" title="Sonidos de interfaz sintetizados">
                  Sonido
                  <span className="jarvis-mini-switch" data-on={sonido ? 'true' : 'false'} aria-hidden="true"><i /></span>
                </button>
                <button type="button" className="jarvis-btn-hud jarvis-personalidad-btn"
                  onClick={ciclarPersonalidad}
                  title={`${personalidad.detalle} Pulsa para cambiar de modo (también en Ajustes o por voz: «ponte en modo compa»).`}>
                  Modo · {personalidad.nombre}
                </button>
                <button type="button" className="jarvis-btn-hud"
                  onClick={() => setVistaGalaxia(prev => !prev)} aria-pressed={vistaGalaxia}
                  title="Galaxia de memoria (tecla G)">
                  {vistaGalaxia ? 'Núcleo' : 'Galaxia'}
                </button>
                {verdad?.casa?.configurada && (
                  <span className="jarvis-personalidad" role="status">
                    Casa · {(verdad.casa.dispositivos || []).length} dispositivo(s)
                  </span>
                )}
                {estudioSnap?.en_curso && (
                  <span className="jarvis-personalidad" role="status">
                    Examen · {textoSeguro(estudioSnap.tema_en_curso)}
                  </span>
                )}
              </div>
              <PanelTelemetria telemetria={telemetria} historial={historialTele} />
              <PanelMapaOjo mapa={vc.mapa} ojo={vc.ojo} mundo={vc.mundo} servidor={vc.servidor_local} />
            </div>

            <div className="jarvis-centro">
              <p className="jarvis-micro-estado" role="status">
                <span className="jarvis-punto" aria-hidden="true" />
                {etiquetaMicro}
              </p>
              <h1 key={textoPrincipal} className={claseTextoPrincipal}>{textoPrincipal}</h1>
              <span className="jarvis-titular-linea" aria-hidden="true" />
              <p className="jarvis-subtitulo">{SUBTITULO_ESTADO[estado]}</p>
              {textoSeguro(vc.error) && (
                <p className="jarvis-error-visible" role="alert">{textoSeguro(vc.error)}</p>
              )}

              <Subtitulos
                estado={estado}
                parcial={textoSeguro(vc.partial)}
                ultimoUsuario={ultimoUsuario}
                ultimoJarvis={ultimoJarvis}
              />

              <Waveform nivel={vc.micLevel} estado={estado} color={colorEstado} />
              <p className="jarvis-modulos-linea" aria-label="Estado de módulos">
                {modulosLinea.map(([nombre, encendido]) => (
                  <span key={nombre} className="jarvis-modulo"
                    data-estado={encendido === true ? 'si' : encendido === false ? 'no' : 'sin-comprobar'}
                    title={encendido === true ? `${nombre}: listo`
                      : encendido === false ? `${nombre}: apagado o no listo`
                        : `${nombre}: sin comprobar`}>
                    <i aria-hidden="true" />{nombre}
                  </span>
                ))}
              </p>

              {telemetria && [telemetria.cpu, telemetria.ram, telemetria.gpuPct,
                telemetria.discoPct, telemetria.redDownKbps, telemetria.bateria]
                .some(esNumero) && (
                <div className="jarvis-tele-tira" aria-label="Telemetría resumida">
                  {esNumero(telemetria.cpu) && <span>CPU <b>{fmtPct(telemetria.cpu)}</b></span>}
                  {esNumero(telemetria.ram) && <span>RAM <b>{fmtPct(telemetria.ram)}</b></span>}
                  {esNumero(telemetria.gpuPct) && <span>GPU <b>{fmtPct(telemetria.gpuPct)}</b></span>}
                  {esNumero(telemetria.discoPct) && <span>Disco <b>{fmtPct(telemetria.discoPct)}</b></span>}
                  {(esNumero(telemetria.redDownKbps) || esNumero(telemetria.redUpKbps)) && (
                    <span>Red <b>↓ {fmtRed(telemetria.redDownKbps)} · ↑ {fmtRed(telemetria.redUpKbps)}</b></span>
                  )}
                  {esNumero(telemetria.bateria) && <span>Batería <b>{fmtPct(telemetria.bateria)}</b></span>}
                </div>
              )}

              <div className="jarvis-controles">
                <Button
                  variant="primary"
                  disabled={activo || faltas.length > 0}
                  onClick={iniciar}
                >
                  <Icon name="mic" size={15} />
                  Iniciar Jarvis
                </Button>
                <Button
                  variant="danger"
                  disabled={!activo}
                  onClick={() => bridge.stopVoiceChat()}
                >
                  <Icon name="stop" size={15} />
                  Parar
                </Button>
                {hablando && (
                  <Button onClick={() => bridge.interruptVoiceChat()}>
                    Saltar respuesta
                  </Button>
                )}
              </div>
              <TarjetaSugerencia
                sugerencia={sugerencia}
                onDescartar={() => setSugerenciaOculta(
                  `${vc.sugerencia_rutina?.accion || ''}|${vc.sugerencia_rutina?.mensaje || ''}`)}
              />
              <p className="jarvis-nota">
                Puedes interrumpirme hablando o diciendo «para» ·{' '}
                {enHud ? 'Esc sale del HUD · ' : 'Parar también con Esc · '}
                {vozRespuesta} · Local; internet solo con tu permiso
              </p>
            </div>

            <aside className="jarvis-panel jarvis-panel-der" aria-label="Transcripción y estado">
              <div className="jarvis-panel-titulo jarvis-solo-hud">
                <span>Conversación</span>
                <span className="jarvis-panel-linea" />
                <span className="jarvis-panel-sub">en local</span>
              </div>
              {(ultimoUsuario || ultimoJarvis) ? (
                <div className="jarvis-transcripcion" aria-live="polite">
                  {ultimoUsuario && (
                    <p>
                      <span>Tú</span>
                      {`«${ultimoUsuario}»`}
                    </p>
                  )}
                  {ultimoJarvis && (
                    <p>
                      <span>Jarvis</span>
                      {ultimoJarvis}
                    </p>
                  )}
                </div>
              ) : (
                <p className="jarvis-centinela-ok">
                  Sin turnos todavía. Pulsa «Iniciar Jarvis» y di «MATEO» seguido de tu orden.
                </p>
              )}

              <PanelCentinela centinela={centinela} />
              {(verdad?.proactivo?.avisos || []).length > 0 && (
                <div className="jarvis-centinela" aria-label="Avisos proactivos">
                  <div className="jarvis-centinela-cabecera">
                    <span>Proactivo</span>
                    <span className="jarvis-centinela-estado">solo sugiere</span>
                  </div>
                  <ul className="jarvis-centinela-lista">
                    {verdad.proactivo.avisos.map((aviso, i) => (
                      <li key={`${aviso.tipo}-${i}`} className="jarvis-centinela-alerta">
                        <span className="jarvis-centinela-tipo">{etiquetaLegible(ETIQUETAS_TIPO, aviso.tipo)}</span>
                        <span>{textoSeguro(aviso.mensaje)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {(verdad?.calendario?.proximos || []).length > 0 && (
                <div className="jarvis-recordatorios" aria-label="Calendario próximo">
                  {verdad.calendario.proximos.slice(0, 4).map(ev => (
                    <span key={ev.id} className="jarvis-recordatorio">
                      {etiquetaLegible(ETIQUETAS_TIPO, textoSeguro(ev.tipo))} · {textoSeguro(ev.titulo)} · {textoSeguro(ev.fecha)}
                    </span>
                  ))}
                </div>
              )}

              {recordatorios.length > 0 && (
                <div className="jarvis-recordatorios">
                  {recordatorios.map((rec, i) => (
                    <span key={`${i}-${rec.texto}`} className="jarvis-recordatorio">
                      {rec.tipo === 'temporizador' ? 'Temporizador' : 'Recordatorio'}
                      {textoSeguro(rec.texto) && textoSeguro(rec.texto) !== 'temporizador' ? `: ${textoSeguro(rec.texto)}` : ''}
                      {' · '}{formatoCuenta(rec.segundos)}
                    </span>
                  ))}
                </div>
              )}

              <div className="jarvis-sistema jarvis-solo-hud">
                <div className="jarvis-panel-titulo">
                  <span>Sistemas</span>
                  <span className="jarvis-panel-linea" />
                  <span className="jarvis-panel-sub">comprobados</span>
                </div>
                <ChecklistArranque items={checklist} />
                <FilaSistema etiqueta="Interrupción por voz" valor={vc.bargeIn} />
                <FilaSistema etiqueta="Visión lista" valor={vc.visionReady} />
                <FilaInterruptor
                  etiqueta="Centinela"
                  encendido={valorAjuste('jarvis_centinela', centinela?.activo)}
                  onCambiar={v => ajustarJarvis('jarvis_centinela', v)}
                />
                <FilaInterruptor
                  etiqueta="Gestos por cámara"
                  encendido={valorAjuste('jarvis_gestos', gestos?.activo)}
                  onCambiar={v => ajustarJarvis('jarvis_gestos', v)}
                />
                {gestos?.activo && (
                  <FilaSistema etiqueta="Cámara encendida" valor={Boolean(gestos.camara_encendida)} />
                )}
                {gestos && gestos.disponible === false && gestos.motivo && (
                  <p className="jarvis-gestos-motivo">{textoSeguro(gestos.motivo)}</p>
                )}
                {/* [1.7.30] Dictado, documentos y estudio: datos reales. */}
                <FilaInterruptor
                  etiqueta="Dictado en cualquier app"
                  encendido={valorAjuste('dictado_enabled', dictado?.enabled)}
                  onCambiar={v => ajustarJarvis('dictado_enabled', v)}
                />
                <FilaSistema
                  etiqueta="Documentos indexados"
                  valor={documentosSnap ? documentosSnap.fragmentos > 0 : undefined}
                />
                {documentosSnap?.enabled && (
                  <p className="jarvis-gestos-motivo">
                    {documentosSnap.archivos} archivo(s) · {documentosSnap.fragmentos} fragmento(s), solo de tus carpetas elegidas.
                  </p>
                )}
                {/* [1.7.31] Sistemas de Jarvis de verdad. */}
                <FilaSistema etiqueta="Bandeja / siempre despierto"
                  valor={verdad ? Boolean(verdad.bandeja?.siempre) : undefined} />
                <FilaInterruptor etiqueta="Solo mi voz"
                  encendido={valorAjuste('jarvis_solo_mi_voz', verdad?.identidad?.solo_mi_voz)}
                  onCambiar={v => ajustarJarvis('jarvis_solo_mi_voz', v)} />
                <FilaSistema etiqueta="Casa inteligente"
                  valor={verdad ? Boolean(verdad.casa?.configurada) : undefined} />
                <FilaInterruptor etiqueta="Avisos proactivos"
                  encendido={valorAjuste('proactivo_enabled', verdad?.proactivo?.enabled)}
                  onCambiar={v => ajustarJarvis('proactivo_enabled', v)} />
                <FilaInterruptor etiqueta="Modo bocina"
                  encendido={valorAjuste('jarvis_modo_bocina', verdad?.audio?.modo_bocina)}
                  onCambiar={v => ajustarJarvis('jarvis_modo_bocina', v)} />
                {estudioSnap && estudioSnap.preguntas > 0 && (
                  <p className="jarvis-gestos-motivo">
                    Estudio: {estudioSnap.aciertos} de {estudioSnap.preguntas} ({estudioSnap.porcentaje} %)
                    {estudioSnap.temas_debiles?.length > 0
                      ? ` · a repasar: ${estudioSnap.temas_debiles.map(t => t.tema).join(', ')}`
                      : ''}
                  </p>
                )}
              </div>
            </aside>
          </div>
          )}

          <MediaBay
            media={media}
            onCerrar={() => {
              setMediaOcultaId(media?.id ?? null);
              bridge.closeJarvisMedia();
            }}
          />

          {arrancando && (
            <div className="jarvis-arranque" role="status" aria-label="Jarvis arrancando">
              <span className="jarvis-arranque-anillo jarvis-arranque-anillo-a" aria-hidden="true" />
              <span className="jarvis-arranque-anillo jarvis-arranque-anillo-b" aria-hidden="true" />
              <span className="jarvis-arranque-anillo jarvis-arranque-anillo-c" aria-hidden="true" />
              <span className="jarvis-arranque-barrido" aria-hidden="true" />
              <p className="jarvis-arranque-kicker">MATEO · JARVIS</p>
              <p className="jarvis-arranque-titulo">Sistemas en línea</p>
              <p className="jarvis-arranque-detalle">
                Voz en el equipo · local
                {checklist.length > 0 && (
                  <>
                    {' · '}
                    {checklist.filter(i => i.estado === 'ok').length} de{' '}
                    {checklist.length} sistemas comprobados
                  </>
                )}
              </p>
              <span className="jarvis-arranque-progreso" aria-hidden="true">
                <span />
              </span>
              <ChecklistArranque items={checklist} compacto />
            </div>
          )}
        </section>

        {faltas.length > 0 && (
          <Panel>
            <b>Falta algo para conversar</b>
            {faltas.map(falta => (
              <p key={textoSeguro(falta.code) || textoSeguro(falta.message)} style={{ margin: '6px 0' }}>{textoSeguro(falta.message)}</p>
            ))}
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 8 }}>
              {faltas.some(f => f.installable) && (
                <Button onClick={() => bridge.installVoiceModel('tiny')}>
                  <Icon name="download" size={14} />
                  Instalar voz Whisper tiny
                </Button>
              )}
              <Button onClick={() => acciones.setPage('models')}>
                Ir a Modelos
              </Button>
            </div>
          </Panel>
        )}

        {textoSeguro(vc.error) && (
          <p style={{ color: 'var(--danger)', margin: '12px 0' }}>{textoSeguro(vc.error)}</p>
        )}

        <Panel>
          <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
            <Switch
              on={activacion}
              etiqueta="Activación por voz"
              onChange={v => ajustarJarvis('jarvis_wake', v)}
            />
            <span style={{ fontSize: 13 }}>
              <b>Activación por voz:</b>{' '}
              {activacion
                ? 'solo responde si la frase empieza por «MATEO». Lo demás se descarta sin guardarse.'
                : 'responde a todo lo que oye, sin decir «MATEO».'}
            </span>
          </div>

          <div className="jarvis-rapidos" aria-label="Interruptores rápidos de Jarvis">
            {[
              ['Centinela', 'jarvis_centinela', centinela?.activo],
              ['Gestos por cámara', 'jarvis_gestos', gestos?.activo],
              ['Solo mi voz', 'jarvis_solo_mi_voz', verdad?.identidad?.solo_mi_voz],
              ['Avisos proactivos', 'proactivo_enabled', verdad?.proactivo?.enabled],
              ['Modo bocina', 'jarvis_modo_bocina', verdad?.audio?.modo_bocina],
            ].map(([etiqueta, clave, respaldo]) => (
              <span key={clave} className="jarvis-rapido">
                <Switch
                  on={valorAjuste(clave, respaldo)}
                  etiqueta={etiqueta}
                  onChange={v => ajustarJarvis(clave, v)}
                />
                <span>{etiqueta}</span>
              </span>
            ))}
            <span className="jarvis-rapido">
              <Switch on={sonido} etiqueta="Sonidos de interfaz" onChange={() => alternarSonido()} />
              <span>Sonidos</span>
            </span>
          </div>

          <div style={{ marginTop: 16 }}>
            <small style={{ color: 'var(--muted)' }}>Puedes decir</small>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 6 }}>
              {EJEMPLOS.map(ejemplo => (
                <span key={ejemplo} className="chip chip-ejemplo">{ejemplo}</span>
              ))}
            </div>
            <p style={{ fontSize: 12, color: 'var(--muted)', margin: '8px 0 0' }}>
              Rutinas, recordatorios y órdenes comunes se resuelven al
              instante, sin esperar al modelo. Las acciones delicadas
              (cerrar un programa, apagar, suspender) te piden
              confirmación en voz alta: responde «sí» hablando. Puedes
              interrumpirme hablando o diciendo «para».
            </p>
          </div>
        </Panel>

        <Panel>
          <b>Conversación</b>
          {historial.length === 0 && (
            <p style={{ color: 'var(--muted)', margin: '8px 0 0' }}>
              Todavía no hay turnos. Pulsa «Iniciar Jarvis» y di «MATEO» seguido de tu orden.
            </p>
          )}
          {historial.map((turno, i) => (
            <p key={`${i}-${turno.role}`} style={{ margin: '8px 0 0' }}>
              <b style={{ color: turno.role === 'user' ? 'var(--accent)' : 'var(--text)' }}>
                {turno.role === 'user' ? 'Tú: ' : 'Jarvis: '}
              </b>
              {textoSeguro(turno.text)}
            </p>
          ))}
          {vc.history && vc.history.length > historial.length && (
            <small style={{ color: 'var(--muted)' }}>
              Mostrando los últimos {historial.length} mensajes de {vc.history.length} guardados.
            </small>
          )}
        </Panel>
      </div>
    </div>
  );
}
