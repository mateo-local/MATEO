/**
 * Revisa la consola y la accesibilidad básica en cada pantalla.
 *
 * Un `Warning: Each child in a list should have a unique key` no rompe la
 * interfaz: se queda en la consola y se convierte en un fallo difícil de
 * encontrar meses después. Y un botón con solo un icono y sin nombre accesible
 * se anuncia como «botón» y nada más.
 *
 * Uso: node tools/consola.js <url-base>
 * Sale con código 1 si encuentra algo.
 */
import puppeteer from 'puppeteer-core';

const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const base = process.argv[2];

const ESTADOS = [
  ['chat', ''],
  ['bienvenida', '?vacio=1'],
  ['modelos', '?pagina=models'],
  ['developer', '?pagina=developer'],
  ['ajustes', '?pagina=settings'],
  ['papelera', '?pagina=trash'],
  ['onboarding', '?onboarding=1'],
  ['claro', '?tema=claro&vacio=1'],
];

const esperar = ms => new Promise(r => setTimeout(r, ms));
const problemas = [];

const navegador = await puppeteer.launch({
  executablePath: EDGE,
  headless: true,
  args: ['--allow-file-access-from-files', '--disable-gpu'],
  defaultViewport: { width: 1180, height: 780 },
});

/* ------------------------------------------- 1. consola, montaje y desborde */
for (const [nombre, query] of ESTADOS) {
  const pagina = await navegador.newPage();

  pagina.on('console', mensaje => {
    const tipo = mensaje.type();
    if (tipo === 'error' || tipo === 'warning') {
      problemas.push(`[${nombre}] ${tipo}: ${mensaje.text()}`);
    }
  });
  pagina.on('pageerror', error => {
    problemas.push(`[${nombre}] excepción: ${error.message}`);
  });
  pagina.on('requestfailed', peticion => {
    // El script del canal no existe fuera de Qt: eso es el modo demostración.
    if (peticion.url().includes('qwebchannel')) return;
    problemas.push(`[${nombre}] no cargó: ${peticion.url()}`);
  });

  await pagina.goto(base + query, { waitUntil: 'load' });
  await esperar(2200);

  const estado = await pagina.evaluate(() => ({
    montada: Boolean(document.querySelector('.app')),
    desborde: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }));

  if (!estado.montada) problemas.push(`[${nombre}] la aplicación no montó`);
  if (estado.desborde > 1) problemas.push(`[${nombre}] desborda ${estado.desborde} px a lo ancho`);

  await pagina.close();
}

/* -------------------------------------------------------- 2. accesibilidad */
for (const [nombre, query] of ESTADOS) {
  const pagina = await navegador.newPage();
  await pagina.goto(base + query, { waitUntil: 'load' });
  await esperar(1800);

  const hallazgos = await pagina.evaluate(() => {
    const out = [];

    for (const b of document.querySelectorAll('button')) {
      const texto = (b.textContent || '').trim();
      const etiqueta = b.getAttribute('aria-label') || b.getAttribute('title') || '';
      if (!texto && !etiqueta) {
        out.push(`botón sin nombre: ${b.className || '(sin clase)'}`);
      }
    }

    for (const campo of document.querySelectorAll('input, textarea, select')) {
      const id = campo.id;
      const tieneLabel = id && document.querySelector(`label[for="${id}"]`);
      const etiqueta = campo.getAttribute('aria-label') || campo.getAttribute('placeholder');
      const envuelto = campo.closest('label');
      if (!tieneLabel && !etiqueta && !envuelto) {
        out.push(`campo sin etiqueta: ${campo.tagName} ${campo.className}`);
      }
    }

    return out;
  });

  for (const h of hallazgos) problemas.push(`[${nombre}] ${h}`);
  await pagina.close();
}

await navegador.close();

if (problemas.length) {
  console.error(`PROBLEMAS (${problemas.length}):`);
  for (const p of problemas) console.error('  ' + p);
  process.exit(1);
}

console.log(`consola y accesibilidad limpias en ${ESTADOS.length} pantallas`);
