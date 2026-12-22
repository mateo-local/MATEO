// 1.7.61: diseño «Sin olor a AI» v2 redondeado, sin modo blanco.
// Captura TODAS las pantallas arriba y abajo (scroll) a 1440x900,
// y las principales a 1280x720 y escala 125 %. Falla si hay
// pageerror, desborde horizontal o tema claro alcanzable.
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
const base = new URL('../../web/index.html', import.meta.url).pathname;
const out = process.env.CAPTURAS_OUT
  || new URL('../../../../capturas-1761', import.meta.url).pathname;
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
const espera = ms => new Promise(r => setTimeout(r, ms));

const pantallas = [
  ['chat-bienvenida', '?vacio=1'],
  ['chat-conversacion', '?pagina=chat'],
  ['jarvis', '?pagina=voiceChat&jarvis=hablando'],
  ['investigar', '?pagina=research'],
  ['herramientas-memoria', '?pagina=tools'],
  ['modelos', '?pagina=models'],
  ['imagenes', '?pagina=images'],
  ['developer', '?pagina=developer'],
  ['ajustes', '?pagina=settings'],
  ['papelera', '?pagina=trash'],
  ['bienvenida-primera-vez', '?onboarding=1'],
];

async function revisar(nombre) {
  const r = await page.evaluate(() => {
    const desborde = document.documentElement.scrollWidth
      - document.documentElement.clientWidth;
    const fuera = [];
    for (const el of document.querySelectorAll('button, .chip, .field, h1, h2, h3')) {
      if (el.closest('.sidebar')) continue; // menú escondido a propósito
      const b = el.getBoundingClientRect();
      if (b.width && (b.right > innerWidth + 2 || b.left < -2)) {
        fuera.push(`${el.tagName}.${el.className} "${(el.textContent || '').trim().slice(0, 40)}"`);
      }
    }
    return {
      desborde, fuera: fuera.slice(0, 6),
      tema: document.documentElement.dataset.theme,
      fondo: getComputedStyle(document.body).backgroundColor,
      textoClaro: /Cambiar a claro|tema claro/i.test(document.body.innerText),
    };
  });
  console.log('REVISION', nombre, JSON.stringify(r));
  if (r.desborde > 2 || r.fuera.length || r.tema !== 'dark' || r.textoClaro) {
    errores.push(`revision ${nombre}: ${JSON.stringify(r)}`);
  }
}

for (const [nombre, query] of pantallas) {
  await page.setViewport({ width: 1440, height: 900 });
  await page.goto(`file://${base}${query}`, { waitUntil: 'networkidle0' });
  await espera(1400);
  await page.screenshot({ path: `${out}/${nombre}-1440-arriba.png` });
  await page.evaluate(() => {
    document.querySelectorAll('.page, .thread, .side-scroll')
      .forEach(el => { el.scrollTop = el.scrollHeight; });
    window.scrollTo(0, document.body.scrollHeight);
  });
  await espera(500);
  await page.screenshot({ path: `${out}/${nombre}-1440-abajo.png` });
  await revisar(nombre);
  console.log('CAPTURA', nombre);
}

for (const [nombre, query] of pantallas.slice(0, 9)) {
  for (const [sufijo, ancho, alto, escala] of [
    ['1280x720', 1280, 720, 1],
    ['escala125', 1280, 720, 1.25],
  ]) {
    await page.setViewport({ width: ancho, height: alto, deviceScaleFactor: escala });
    await page.goto(`file://${base}${query}`, { waitUntil: 'networkidle0' });
    await espera(1100);
    await page.screenshot({ path: `${out}/${nombre}-${sufijo}.png` });
    await revisar(`${nombre}-${sufijo}`);
  }
  console.log('CAPTURA-RESOLUCIONES', nombre);
}

// ?tema=claro ya no debe dar modo blanco.
await page.setViewport({ width: 1440, height: 900 });
await page.goto(`file://${base}?pagina=settings&tema=claro`, { waitUntil: 'networkidle0' });
await espera(1100);
await page.screenshot({ path: `${out}/ajustes-tema-claro-ignorado.png` });
await revisar('tema-claro-ignorado');

await browser.close();
if (errores.length) { console.log('ERRORES', errores); process.exit(1); }
console.log('OK sin pageerror, sin desborde, sin modo blanco');
