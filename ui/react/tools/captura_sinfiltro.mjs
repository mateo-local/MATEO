// Captura la pestaña «Sin filtro» del catálogo en modo demo.
// Uso: node tools/captura_sinfiltro.mjs
import puppeteer from 'puppeteer-core';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const page = resolve(here, '..', '..', 'web', 'index.html').replaceAll('\\', '/');
const out = resolve(here, '..', '..', '..', '.tmp', 'sinfiltro.png');
const edge = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';

const browser = await puppeteer.launch({
  executablePath: edge,
  headless: true,
  args: ['--allow-file-access-from-files', '--disable-gpu'],
});
const tab = await browser.newPage();
await tab.setViewport({ width: 1500, height: 1100 });
await tab.goto(`file:///${page}?pagina=models`, { waitUntil: 'networkidle0' });
await tab.evaluate(() => {
  const chip = [...document.querySelectorAll('.chip')].find(b => b.textContent.includes('Sin filtro'));
  if (chip) chip.click();
});
await new Promise(r => setTimeout(r, 900));
await tab.screenshot({ path: out });
await browser.close();
console.log('captura:', out);
