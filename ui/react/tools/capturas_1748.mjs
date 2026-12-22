import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
const base = new URL('../../web/index.html', import.meta.url).pathname;
const ronda = process.argv[2] || 'final';
const out = process.env.CAPTURAS_OUT || new URL('./capturas', import.meta.url).pathname;
mkdirSync(out, { recursive: true });
const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH,
  headless: true,
  args: ['--no-sandbox', '--disable-gpu', '--allow-file-access-from-files'],
});
const page = await browser.newPage();
page.on('pageerror', e => console.log('PAGEERROR', e.message));
page.on('console', m => { if (m.type() === 'error') console.log('CONSOLE', m.text()); });
await page.setViewport({ width: 1600, height: 1000 });
const paginas = ['chat','voiceChat','research','models','images','developer','settings','trash'];
for (const p of paginas) {
  await page.goto(`file://${base}?pagina=${p}`, { waitUntil: 'networkidle0' });
  await new Promise(r => setTimeout(r, 1400));
  await page.screenshot({ path: `${out}/${p}.png` });
  // scroll abajo para páginas largas
  await page.evaluate(() => { document.querySelectorAll('*').forEach(el => { if (el.scrollHeight > el.clientHeight + 40) el.scrollTop = el.scrollHeight; }); });
  await new Promise(r => setTimeout(r, 600));
  await page.screenshot({ path: `${out}/${p}-abajo.png` });
}
// HUD Jarvis completo
await page.goto(`file://${base}?pagina=voiceChat`, { waitUntil: 'networkidle0' });
await new Promise(r => setTimeout(r, 1400));
await page.evaluate(() => { [...document.querySelectorAll('button')].find(x => x.textContent.trim() === 'HUD')?.click(); });
await new Promise(r => setTimeout(r, 1500));
await page.screenshot({ path: `${out}/jarvis-hud.png` });
await page.evaluate(() => { document.querySelector('.jarvis-gods-eye')?.scrollIntoView({ block: 'center' }); });
await new Promise(r => setTimeout(r, 700));
await page.screenshot({ path: `${out}/jarvis-hud-ojo.png` });
await browser.close();
console.log('capturas en', out);
