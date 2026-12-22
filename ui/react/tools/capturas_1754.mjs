// 1.7.54: bienvenida limpia sin tarjetas cortadas + revisión de toda
// la app. Mateo no tiene su PC: depende de estas capturas. Se captura
// cada página a 1280×720 (arriba y abajo) y la bienvenida también a
// 1920×1080, 1366×768 y 1024×768, comprobando de verdad que no
// quedan tarjetas de sugerencias ni desborde horizontal.
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
const base = new URL('../../web/index.html', import.meta.url).pathname;
const out = process.env.CAPTURAS_OUT || new URL('./capturas-1754', import.meta.url).pathname;
mkdirSync(out, { recursive: true });
const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH,
  headless: true,
  args: ['--no-sandbox', '--disable-gpu', '--allow-file-access-from-files'],
});
const page = await browser.newPage();
page.on('pageerror', e => console.log('PAGEERROR', e.message));
page.on('console', m => { if (m.type() === 'error') console.log('CONSOLE', m.text()); });
const espera = ms => new Promise(r => setTimeout(r, ms));

const revision = () => page.evaluate(() => {
  const bienvenida = document.querySelector('.welcome');
  const pildoras = document.querySelector('.quick-pills');
  const compositor = document.querySelector('.composer');
  const r = el => el ? Math.round(el.getBoundingClientRect().bottom) : null;
  return {
    tarjetasSugerencias: document.querySelectorAll('.suggests, .suggest').length,
    textoTarjetas: ['Crear algo', 'Entender'].some(t => document.body.innerText.includes(t)),
    desbordeHorizontal: document.documentElement.scrollWidth > window.innerWidth + 1,
    fondoPildoras: r(pildoras),
    fondoBienvenida: r(bienvenida),
    altoVentana: window.innerHeight,
    compositorVisible: !!compositor,
  };
});

// Bienvenida (chat vacío) en resoluciones comunes.
for (const [nombre, ancho, alto] of [
  ['bienvenida-1280x720', 1280, 720],
  ['bienvenida-1920x1080', 1920, 1080],
  ['bienvenida-1366x768', 1366, 768],
  ['bienvenida-1024x768', 1024, 768],
]) {
  await page.setViewport({ width: ancho, height: alto });
  await page.goto(`file://${base}?pagina=chat&vacio=1`, { waitUntil: 'networkidle0' });
  await espera(1400);
  console.log(nombre.toUpperCase(), JSON.stringify(await revision()));
  await page.screenshot({ path: `${out}/${nombre}.png` });
}

// Toda la app a 1280×720, arriba y abajo de cada página.
await page.setViewport({ width: 1280, height: 720 });
const paginas = ['chat', 'tools', 'voiceChat', 'research', 'models', 'images', 'developer', 'settings', 'trash'];
for (const p of paginas) {
  await page.goto(`file://${base}?pagina=${p}`, { waitUntil: 'networkidle0' });
  await espera(1400);
  const rev = await revision();
  console.log('PAGINA', p, JSON.stringify({ desbordeHorizontal: rev.desbordeHorizontal }));
  await page.screenshot({ path: `${out}/${p}.png` });
  await page.evaluate(() => {
    document.querySelectorAll('*').forEach(el => {
      if (el.scrollHeight > el.clientHeight + 40) el.scrollTop = el.scrollHeight;
    });
  });
  await espera(600);
  await page.screenshot({ path: `${out}/${p}-abajo.png` });
}

// HUD Jarvis completo.
await page.goto(`file://${base}?pagina=voiceChat`, { waitUntil: 'networkidle0' });
await espera(1400);
await page.evaluate(() => {
  [...document.querySelectorAll('button')].find(x => x.textContent.trim() === 'HUD')?.click();
});
await espera(1500);
await page.screenshot({ path: `${out}/jarvis-hud.png` });

await browser.close();
console.log('capturas en', out);
