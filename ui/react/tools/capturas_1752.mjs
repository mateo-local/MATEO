// 1.7.52: capturas de Herramientas y Memoria (pantalla aparte),
// bienvenida sin la sección duplicada y chat. También comprueba de
// verdad: Resumir precarga el compositor y la memoria demo se edita.
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
const base = new URL('../../web/index.html', import.meta.url).pathname;
const out = process.env.CAPTURAS_OUT || new URL('./capturas-1752', import.meta.url).pathname;
mkdirSync(out, { recursive: true });
const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH,
  headless: true,
  args: ['--no-sandbox', '--disable-gpu', '--allow-file-access-from-files'],
});
const page = await browser.newPage();
page.on('pageerror', e => console.log('PAGEERROR', e.message));
page.on('console', m => { if (m.type() === 'error') console.log('CONSOLE', m.text()); });
await page.setViewport({ width: 1280, height: 720 });
const espera = ms => new Promise(r => setTimeout(r, ms));

// Pantalla nueva: Herramientas y Memoria (arriba y abajo).
await page.goto(`file://${base}?pagina=tools`, { waitUntil: 'networkidle0' });
await espera(1400);
await page.screenshot({ path: `${out}/herramientas-memoria.png` });
await page.evaluate(() => { document.querySelectorAll('*').forEach(el => { if (el.scrollHeight > el.clientHeight + 40) el.scrollTop = el.scrollHeight; }); });
await espera(600);
await page.screenshot({ path: `${out}/herramientas-memoria-abajo.png` });

// Memoria demo: añadir un recuerdo y verlo en la lista.
await page.evaluate(() => { document.querySelectorAll('*').forEach(el => { el.scrollTop = 0; }); });
await page.type('input[aria-label="Nuevo recuerdo"]', 'Recuerdo de prueba 1752');
await page.evaluate(() => { [...document.querySelectorAll('button')].find(x => x.textContent.includes('Añadir'))?.click(); });
await espera(600);
const memoriaOk = await page.evaluate(() => document.body.textContent.includes('Recuerdo de prueba 1752'));
console.log('MEMORIA_DEMO_ANADIR', memoriaOk ? 'OK' : 'FALLO');
await page.screenshot({ path: `${out}/herramientas-memoria-editada.png` });

// Resumir precarga el compositor del chat (no envía a medias).
await page.evaluate(() => { [...document.querySelectorAll('.tool-card')].find(x => x.textContent.includes('Resumir'))?.click(); });
await espera(900);
const precargado = await page.evaluate(() => document.querySelector('textarea')?.value || '');
console.log('RESUMIR_PRECARGA', JSON.stringify(precargado));
await page.screenshot({ path: `${out}/chat-precargado.png` });

// Bienvenida (chat vacío) y chat con conversación.
await page.goto(`file://${base}?pagina=chat&vacio=1`, { waitUntil: 'networkidle0' });
await espera(1400);
await page.screenshot({ path: `${out}/bienvenida.png` });
await page.goto(`file://${base}?pagina=chat`, { waitUntil: 'networkidle0' });
await espera(1400);
await page.screenshot({ path: `${out}/chat.png` });

await browser.close();
console.log('capturas en', out);
