// 1.7.58: aviso visible si la voz falla (P2 auditoría 1.7.57). Captura Herramientas y
// Memoria (la página del P1, Tools.jsx), el HUD de Jarvis sin
// desenfoque de fondo y Ajustes en tema claro, a 1280x720, y falla
// si hay pageerror o si Herramientas no pinta su título.
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
const base = new URL('../../web/index.html', import.meta.url).pathname;
const out = process.env.CAPTURAS_OUT
  || new URL('../../../../capturas-1758', import.meta.url).pathname;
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
await page.setViewport({ width: 1280, height: 720 });

for (const [nombre, query] of [
  ['herramientas-memoria-1280', '?pagina=tools'],
  ['jarvis-1280', '?pagina=voiceChat'],
  ['claro-ajustes-1280', '?pagina=settings&tema=claro'],
  ['bienvenida-1280', ''],
]) {
  await page.goto(`file://${base}${query}`, { waitUntil: 'networkidle0' });
  await espera(1500);
  await page.screenshot({ path: `${out}/${nombre}.png` });
  console.log('CAPTURA', nombre);
}
await page.goto(`file://${base}?pagina=tools`, { waitUntil: 'networkidle0' });
await espera(1200);
const titulo = await page.evaluate(() => document.body.innerText.includes('Herramientas y Memoria'));
console.log('TOOLS_TITULO', titulo);
await browser.close();
if (!titulo || errores.length) process.exit(1);
console.log('OK sin pageerror');
