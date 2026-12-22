// 1.7.53: capturas del menú lateral escondido (cerrado por defecto,
// abierto con el botón de la cabecera, cerrado otra vez) y comprobación
// de verdad: el ancho de la columna, aria-expanded y Ctrl+B.
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
const base = new URL('../../web/index.html', import.meta.url).pathname;
const out = process.env.CAPTURAS_OUT || new URL('./capturas-1753', import.meta.url).pathname;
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
const estadoMenu = () => page.evaluate(() => {
  const app = document.querySelector('.app');
  const sidebar = document.querySelector('.sidebar');
  const boton = document.querySelector('.menu-btn');
  return {
    menu: app?.dataset.menu,
    anchoSidebar: Math.round(sidebar?.getBoundingClientRect().width || 0),
    xSidebar: Math.round(sidebar?.getBoundingClientRect().x || 0),
    expandido: boton?.getAttribute('aria-expanded'),
    etiqueta: boton?.getAttribute('aria-label'),
    inert: sidebar?.hasAttribute('inert'),
  };
});

// Nace escondido: no se ven todas las opciones.
await page.goto(`file://${base}?pagina=chat&vacio=1`, { waitUntil: 'networkidle0' });
await espera(1400);
console.log('CERRADO_DEFECTO', JSON.stringify(await estadoMenu()));
await page.screenshot({ path: `${out}/menu-cerrado.png` });

// Abrir con el botón de la cabecera.
await page.click('.menu-btn');
await espera(700);
console.log('ABIERTO_BOTON', JSON.stringify(await estadoMenu()));
await page.screenshot({ path: `${out}/menu-abierto.png` });

// Esconder desde dentro de la barra.
await page.evaluate(() => {
  [...document.querySelectorAll('.sidebar .icon-btn')]
    .find(x => x.getAttribute('aria-label') === 'Esconder menú')?.click();
});
await espera(700);
console.log('CERRADO_DESDE_DENTRO', JSON.stringify(await estadoMenu()));

// Ctrl+B abre y cierra.
await page.keyboard.down('Control');
await page.keyboard.press('b');
await page.keyboard.up('Control');
await espera(700);
console.log('ABIERTO_CTRL_B', JSON.stringify(await estadoMenu()));

// Herramientas y Memoria con el menú abierto, y chat con conversación.
await page.evaluate(() => {
  [...document.querySelectorAll('.sidebar .nav')]
    .find(x => x.textContent.includes('Herramientas'))?.click();
});
await espera(900);
await page.screenshot({ path: `${out}/herramientas-menu-abierto.png` });
await page.click('.menu-btn');
await espera(700);
console.log('CERRADO_OTRA_VEZ', JSON.stringify(await estadoMenu()));
await page.screenshot({ path: `${out}/herramientas-menu-cerrado.png` });

await browser.close();
console.log('capturas en', out);
