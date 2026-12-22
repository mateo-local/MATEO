// 1.7.60: Jarvis topografía dorada. Captura los estados reales de
// la app (demo con ?jarvis=) ESCUCHANDO/PENSANDO/HABLANDO a
// 1440x900, el menú de controles abierto, 1280x720 y escala 125 %.
// Falla si hay pageerror o si la topografía no pinta.
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
const base = new URL('../../web/index.html', import.meta.url).pathname;
const out = process.env.CAPTURAS_OUT
  || new URL('../../../../capturas-1760', import.meta.url).pathname;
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

for (const [nombre, query, ancho, alto, escala] of [
  ['jarvis-escuchando', '?pagina=voiceChat&jarvis=escuchando', 1440, 900, 1],
  ['jarvis-pensando', '?pagina=voiceChat&jarvis=pensando', 1440, 900, 1],
  ['jarvis-hablando', '?pagina=voiceChat&jarvis=hablando', 1440, 900, 1],
  ['jarvis-1280x720', '?pagina=voiceChat&jarvis=hablando', 1280, 720, 1],
  ['jarvis-escala125', '?pagina=voiceChat&jarvis=escuchando', 1280, 720, 1.25],
]) {
  await page.setViewport({ width: ancho, height: alto, deviceScaleFactor: escala });
  await page.goto(`file://${base}${query}`, { waitUntil: 'networkidle0' });
  await espera(2600);
  await page.screenshot({ path: `${out}/${nombre}.png` });
  console.log('CAPTURA', nombre);
}

await page.setViewport({ width: 1440, height: 900 });
await page.goto(`file://${base}?pagina=voiceChat&jarvis=hablando`, { waitUntil: 'networkidle0' });
await espera(2200);
await page.evaluate(() => {
  const boton = [...document.querySelectorAll('button')]
    .find(b => b.textContent.trim() === 'Controles');
  if (boton) boton.click();
});
await espera(700);
await page.screenshot({ path: `${out}/jarvis-controles.png` });
console.log('CAPTURA jarvis-controles');

const ok = await page.evaluate(() => {
  const texto = document.body.innerText;
  return !!document.querySelector('.jarvis-topografia')
    && texto.includes('100% LOCAL')
    && !/aguascalientes/i.test(texto);
});
console.log('TOPOGRAFIA_OK', ok);
await browser.close();
if (!ok || errores.length) process.exit(1);
console.log('OK sin pageerror');
