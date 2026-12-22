import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';

const base = new URL('../../web/index.html', import.meta.url).pathname;
const out = process.env.CAPTURAS_OUT || new URL('./capturas', import.meta.url).pathname;
mkdirSync(out, { recursive: true });

const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH,
  headless: true,
  args: ['--no-sandbox', '--disable-gpu', '--allow-file-access-from-files'],
});
const page = await browser.newPage();
await page.setViewport({ width: 1280, height: 900 });

// Ajustes: tarjetas 1.7.30 (gestos/ventanas/dictado)
await page.goto(`file://${base}?pagina=settings`, { waitUntil: 'networkidle0' });
await new Promise(r => setTimeout(r, 1200));
await page.evaluate(() => {
  const el = [...document.querySelectorAll('b')].find(b => b.textContent.includes('gestos, ventanas y dictado'));
  el?.scrollIntoView({ block: 'start' });
  window.scrollBy(0, -20);
});
await new Promise(r => setTimeout(r, 700));
await page.screenshot({ path: `${out}/ajustes-gestos-dictado.png` });

// Ajustes: documentos/estudio/respaldo
await page.evaluate(() => {
  const el = [...document.querySelectorAll('b')].find(b => b.textContent.includes('Documentos y estudio'));
  el?.scrollIntoView({ block: 'start' });
  window.scrollBy(0, -20);
});
await new Promise(r => setTimeout(r, 700));
await page.screenshot({ path: `${out}/ajustes-documentos-estudio.png` });

await page.evaluate(() => {
  const el = [...document.querySelectorAll('b')].find(b => b.textContent.includes('Respaldo cifrado'));
  el?.scrollIntoView({ block: 'start' });
  window.scrollBy(0, -20);
});
await new Promise(r => setTimeout(r, 700));
await page.screenshot({ path: `${out}/ajustes-respaldo.png` });

// Jarvis HUD con snapshot demo 1.7.30
await page.goto(`file://${base}?pagina=voiceChat`, { waitUntil: 'networkidle0' });
await new Promise(r => setTimeout(r, 1500));
await page.screenshot({ path: `${out}/jarvis-1730.png` });

await browser.close();
console.log('capturas en', out);
