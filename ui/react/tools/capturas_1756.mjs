// 1.7.56: HUD de Jarvis premium + interruptores reales + parar sin
// error #31. Verifica con clics reales (puppeteer): activación,
// interruptores rápidos, sonido, tema, núcleo, personalidad y los de
// Sistemas en el HUD cambian de estado al instante; iniciar →
// hablando → Parar vuelve a «Parado» sin pageerror. Capturas a
// 1280x720 y 1920x1080 en capturas-1756/.
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
const base = new URL('../../web/index.html', import.meta.url).pathname;
const out = process.env.CAPTURAS_OUT
  || new URL('../../../../capturas-1756', import.meta.url).pathname;
mkdirSync(out, { recursive: true });
const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH
    || `${process.env.HOME}/.cache/puppeteer/chrome/linux-160.0.8195.19/chrome-linux64/chrome`,
  headless: true,
  args: ['--no-sandbox', '--disable-gpu', '--allow-file-access-from-files'],
});
const page = await browser.newPage();
const errores = [];
page.on('pageerror', e => { errores.push(e.message); console.log('PAGEERROR', e.message); });
page.on('console', m => { if (m.type() === 'error') console.log('CONSOLE', m.text()); });
const espera = ms => new Promise(r => setTimeout(r, ms));
const resultados = {};
const comprobar = (nombre, antes, despues) => {
  resultados[nombre] = { antes, despues, cambia: antes !== despues };
  console.log('TOGGLE', nombre, JSON.stringify(resultados[nombre]));
};

await page.setViewport({ width: 1280, height: 720 });
await page.goto(`file://${base}?pagina=voiceChat`, { waitUntil: 'networkidle0' });
await espera(1500);
await page.screenshot({ path: `${out}/jarvis-pagina-1280.png` });

// Interruptores de la pantalla normal: activación + rápidos + sonido.
const leerSwitch = etiqueta => page.evaluate(et => {
  const el = [...document.querySelectorAll(`button[role="switch"][aria-label="${et}"]`)]
    .find(e => e.offsetParent !== null);
  return el ? el.getAttribute('aria-checked') : 'no-encontrado';
}, etiqueta);
const clicSwitch = async etiqueta => {
  await page.evaluate(et => {
    [...document.querySelectorAll(`button[role="switch"][aria-label="${et}"]`)]
      .find(e => e.offsetParent !== null)
      ?.scrollIntoView({ block: 'center' });
  }, etiqueta);
  await espera(250);
  const caja = await page.evaluate(et => {
    const r = [...document.querySelectorAll(`button[role="switch"][aria-label="${et}"]`)]
      .find(e => e.offsetParent !== null).getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  }, etiqueta);
  await page.mouse.click(caja.x, caja.y);
  await espera(350);
};
for (const etiqueta of ['Activación por voz', 'Centinela', 'Gestos por cámara',
  'Solo mi voz', 'Avisos proactivos', 'Modo bocina', 'Sonidos de interfaz']) {
  const antes = await leerSwitch(etiqueta);
  await clicSwitch(etiqueta);
  comprobar(etiqueta, antes, await leerSwitch(etiqueta));
  await clicSwitch(etiqueta); // devolver a como estaba
}
await page.evaluate(() => window.scrollTo(0, 0));
await espera(400);
await page.screenshot({ path: `${out}/jarvis-interruptores-1280.png` });

// HUD a pantalla completa (capa): parado, sistemas e interruptores.
await page.evaluate(() => window.scrollTo(0, 0));
const clicTexto = async texto => {
  const caja = await page.evaluate(t => {
    const el = [...document.querySelectorAll('button')]
      .find(b => b.textContent.trim().startsWith(t));
    if (!el) return null;
    el.scrollIntoView({ block: 'center' });
    const r = el.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  }, texto);
  if (!caja) throw new Error(`botón no encontrado: ${texto}`);
  await page.mouse.click(caja.x, caja.y);
  await espera(600);
};
await clicTexto('HUD');
await espera(900);
await page.screenshot({ path: `${out}/jarvis-hud-parado-1280.png` });
const desborde = await page.evaluate(() => ({
  horizontal: document.documentElement.scrollWidth > window.innerWidth + 1,
  escena: (() => { const e = document.querySelector('.jarvis-escena');
    return e ? { ancho: e.scrollWidth, visible: e.clientWidth } : null; })(),
}));
console.log('DESBORDE', JSON.stringify(desborde));

// Tema, núcleo y personalidad desde la cabecera del HUD.
const temaAntes = await page.evaluate(() =>
  document.querySelector('.jarvis-escena').dataset.tema);
await page.click('button[aria-label="Tema dorado"]'); await espera(400);
comprobar('Tema dorado', temaAntes, await page.evaluate(() =>
  document.querySelector('.jarvis-escena').dataset.tema));
await page.click('button[aria-label="Tema cian"]'); await espera(400);
const nucleoAntes = await page.evaluate(() =>
  document.querySelector('.jarvis-escena').dataset.nucleo);
await clicTexto('Núcleo:');
comprobar('Núcleo', nucleoAntes, await page.evaluate(() =>
  document.querySelector('.jarvis-escena').dataset.nucleo));
await clicTexto('Núcleo:');
const modoAntes = await page.evaluate(() =>
  document.querySelector('.jarvis-personalidad-btn')?.textContent.trim());
await clicTexto('Modo ·');
comprobar('Personalidad', modoAntes, await page.evaluate(() =>
  document.querySelector('.jarvis-personalidad-btn')?.textContent.trim()));

// Iniciar (demo): escuchando → hablando → Parar sin error #31.
await clicTexto('Iniciar Jarvis');
await espera(1600);
await page.screenshot({ path: `${out}/jarvis-hud-escuchando-1280.png` });
await espera(2200);
const estadoHablando = await page.evaluate(() =>
  document.querySelector('.jarvis-estado-grande')?.textContent.trim());
console.log('ESTADO_HABLANDO', estadoHablando);
await page.screenshot({ path: `${out}/jarvis-hud-hablando-1280.png` });
await clicTexto('Parar');
await espera(900);
const estadoParado = await page.evaluate(() =>
  document.querySelector('.jarvis-estado-grande')?.textContent.trim());
console.log('ESTADO_TRAS_PARAR', estadoParado, 'ERRORES', JSON.stringify(errores));
await page.screenshot({ path: `${out}/jarvis-hud-detenido-1280.png` });

// 1920x1080 parado.
await page.setViewport({ width: 1920, height: 1080 });
await espera(1100);
await page.screenshot({ path: `${out}/jarvis-hud-parado-1920.png` });

// Interruptores de Sistemas dentro del HUD (visibles solo en HUD).
for (const etiqueta of ['Centinela', 'Gestos por cámara']) {
  const antes = await leerSwitch(etiqueta);
  await clicSwitch(etiqueta);
  comprobar(`HUD ${etiqueta}`, antes, await leerSwitch(etiqueta));
  await clicSwitch(etiqueta);
}

// Error #31 sistémico: datos tipo backend real (objetos) en cada página.
for (const pagina of ['chat', 'settings', 'voiceChat', 'models', 'tools']) {
  await page.goto(`file://${base}?pagina=${pagina}&objetos=1`,
    { waitUntil: 'networkidle0' });
  await espera(1300);
  const texto = await page.evaluate(() => document.body.innerText.slice(0, 4000));
  console.log('OBJETOS', pagina, 'errores:', errores.length,
    'objectObject:', texto.includes('[object Object]'));
  await page.screenshot({ path: `${out}/objetos-${pagina}.png` });
}

// Tema claro legible a 1280x720.
await page.setViewport({ width: 1280, height: 720 });
for (const [nombre, q] of [['bienvenida', 'pagina=chat&vacio=1'],
  ['chat', 'pagina=chat'], ['ajustes', 'pagina=settings'],
  ['jarvis', 'pagina=voiceChat']]) {
  await page.goto(`file://${base}?${q}&tema=claro`, { waitUntil: 'networkidle0' });
  await espera(1300);
  console.log('CLARO', nombre, JSON.stringify(await page.evaluate(() => ({
    desborde: document.documentElement.scrollWidth > window.innerWidth + 1,
  }))));
  await page.screenshot({ path: `${out}/claro-${nombre}-1280.png` });
}

const fallos = Object.entries(resultados).filter(([, r]) => !r.cambia);
console.log('RESUMEN toggles:', Object.keys(resultados).length,
  'sin_cambio:', fallos.map(([n]) => n), 'pageerrors:', errores.length);
await browser.close();
console.log('capturas en', out);
if (fallos.length || errores.length) process.exitCode = 1;
