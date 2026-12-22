// 1.7.55: logo oficial en bienvenida, menú lateral y Jarvis.
// Comprobación real: las imágenes del logo cargan (naturalWidth > 0)
// y el favicon está enlazado.
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
const base = new URL('../../web/index.html', import.meta.url).pathname;
const out = process.env.CAPTURAS_OUT || new URL('./capturas-1755', import.meta.url).pathname;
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
const logos = () => page.evaluate(() => ({
  favicon: document.querySelector('link[rel="icon"]')?.getAttribute('href'),
  hero: (() => { const i = document.querySelector('.hero-logo');
    return i ? { cargado: i.naturalWidth > 0, ancho: Math.round(i.getBoundingClientRect().width) } : null; })(),
  marca: (() => { const i = document.querySelector('.brand-logo');
    return i ? { cargado: i.naturalWidth > 0, ancho: Math.round(i.getBoundingClientRect().width) } : null; })(),
  desbordeHorizontal: document.documentElement.scrollWidth > window.innerWidth + 1,
}));

await page.goto(`file://${base}?pagina=chat&vacio=1`, { waitUntil: 'networkidle0' });
await espera(1400);
console.log('BIENVENIDA', JSON.stringify(await logos()));
await page.screenshot({ path: `${out}/bienvenida-logo.png` });

await page.click('.menu-btn');
await espera(700);
console.log('MENU_ABIERTO', JSON.stringify(await logos()));
await page.screenshot({ path: `${out}/menu-abierto-logo.png` });

await page.goto(`file://${base}?pagina=voiceChat`, { waitUntil: 'networkidle0' });
await espera(1400);
await page.screenshot({ path: `${out}/jarvis-logo.png` });

await browser.close();
console.log('capturas en', out);
