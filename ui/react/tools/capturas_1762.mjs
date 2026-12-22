// 1.7.62: chequeo visual reforzado (P2-02 auditoría ChatGPT de 1.7.61).
// Captura TODAS las pantallas arriba y abajo (scroll) a 1440x900 y las
// principales a 1280x720 y escala 125 %: 41 imágenes en total.
// FALLA ante: pageerror, desborde horizontal, elementos fuera de
// pantalla (salvo menú escondido), tema distinto de oscuro, texto de
// tema claro, TRASLAPE entre bloques de texto, texto CORTADO en
// vertical/horizontal, contenido oculto por overflow:hidden, clipping
// interno de párrafos/títulos y botones/campos con altura insuficiente
// para su texto. El recorte intencional con line-clamp/ellipsis se
// reporta aparte y no falla (es diseño, p. ej. descripción de modelo).
// Autoprueba: SEMILLA=1 inyecta un encimado, un corte y un botón
// aplastado; el script solo pasa si los atrapa los tres.
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
const base = new URL('../../web/index.html', import.meta.url).pathname;
const out = process.env.CAPTURAS_OUT
  || new URL('../../../../capturas-1762', import.meta.url).pathname;
const semilla = process.env.SEMILLA === '1';
if (!semilla) mkdirSync(out, { recursive: true });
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

// Chequeo profundo dentro de la página. Devuelve hallazgos por tipo.
async function chequeoProfundo() {
  return page.evaluate(() => {
    const hallazgos = [];
    const intencionales = [];
    const visible = el => {
      const cs = getComputedStyle(el);
      const b = el.getBoundingClientRect();
      return cs.display !== 'none' && cs.visibility !== 'hidden'
        && Number(cs.opacity) > 0.05 && b.width > 0 && b.height > 0;
    };
    const etiqueta = el => `${el.tagName.toLowerCase()}.${(el.className || '').toString().split(' ')[0]} "${(el.textContent || '').trim().slice(0, 36)}"`;
    const excluido = el => el.closest(
      '.sidebar, .topbar, .toast-host, .palette, .model-menu, .jarvis-topo, svg, canvas, [aria-hidden="true"]');
    // Con overlay a pantalla completa (bienvenida/paleta), el fondo
    // queda tapado: solo se revisa lo que el usuario ve encima.
    const overlay = document.querySelector('.onb-wrap, .overlay');
    const enAlcance = el => !overlay || overlay.contains(el);
    const textoPropio = el => [...el.childNodes]
      .some(n => n.nodeType === 3 && n.textContent.trim().length > 1);

    // --- Bloques de texto visibles (hojas con texto propio) ---
    const bloques = [...document.querySelectorAll(
      'h1,h2,h3,h4,h5,h6,p,li,label,td,th,small,b,strong,span,div')]
      .filter(el => visible(el) && !excluido(el) && enAlcance(el) && textoPropio(el)
        && !el.querySelector('h1,h2,h3,h4,p,li,button,input,select,textarea'));

    // 1) Traslape entre bloques de texto (sin relación ancestro/hijo).
    for (let i = 0; i < bloques.length; i++) {
      const a = bloques[i].getBoundingClientRect();
      for (let j = i + 1; j < bloques.length; j++) {
        if (bloques[i].contains(bloques[j]) || bloques[j].contains(bloques[i])) continue;
        const b = bloques[j].getBoundingClientRect();
        const ix = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const iy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (ix > 8 && iy > 8) {
          const menor = Math.min(a.width * a.height, b.width * b.height);
          if (ix * iy > menor * 0.25) {
            hallazgos.push(`traslape: ${etiqueta(bloques[i])} <-> ${etiqueta(bloques[j])} (${Math.round(ix)}x${Math.round(iy)}px)`);
          }
        }
      }
    }

    // 2) Texto cortado / clipping interno (vertical u horizontal).
    for (const el of bloques) {
      const cs = getComputedStyle(el);
      const clamp = cs.webkitLineClamp && cs.webkitLineClamp !== 'none';
      const ellipsis = cs.textOverflow === 'ellipsis' && cs.whiteSpace === 'nowrap';
      const cortaY = el.scrollHeight > el.clientHeight + 2
        && ['hidden', 'clip'].includes(cs.overflowY);
      const cortaX = el.scrollWidth > el.clientWidth + 2
        && ['hidden', 'clip'].includes(cs.overflowX);
      if (cortaY || cortaX) {
        if (clamp || ellipsis) intencionales.push(`recorte intencional: ${etiqueta(el)}`);
        else hallazgos.push(`texto cortado: ${etiqueta(el)} scroll ${el.scrollWidth}x${el.scrollHeight} vs caja ${el.clientWidth}x${el.clientHeight}`);
      }
    }

    // 3) Contenido oculto por un ancestro con overflow:hidden/clip.
    for (const el of bloques) {
      const b = el.getBoundingClientRect();
      let anc = el.parentElement;
      while (anc && anc !== document.body) {
        const cs = getComputedStyle(anc);
        // Si entre el texto y el ancestro que recorta hay un contenedor
        // con scroll, el contenido es alcanzable: no está oculto, está
        // bajo el pliegue de la página (caso normal de .page).
        if (['auto', 'scroll'].includes(cs.overflowY)
            || ['auto', 'scroll'].includes(cs.overflowX)) break;
        if (['hidden', 'clip'].includes(cs.overflowY)
            || ['hidden', 'clip'].includes(cs.overflowX)) {
          const ab = anc.getBoundingClientRect();
          const fueraY = ['hidden', 'clip'].includes(cs.overflowY)
            && (b.bottom > ab.bottom + 2 || b.top < ab.top - 2);
          const fueraX = ['hidden', 'clip'].includes(cs.overflowX)
            && (b.right > ab.right + 2 || b.left < ab.left - 2);
          if ((fueraY || fueraX) && !excluido(anc)) {
            const clamp = cs.webkitLineClamp && cs.webkitLineClamp !== 'none';
            if (!clamp) {
              hallazgos.push(`oculto por overflow: ${etiqueta(el)} dentro de ${etiqueta(anc)}`);
            }
            break;
          }
        }
        anc = anc.parentElement;
      }
    }

    // 4) Botones/campos: altura insuficiente o texto que no cabe.
    for (const el of document.querySelectorAll('button, input, select, textarea, .chip, .field')) {
      if (!visible(el) || excluido(el) || !enAlcance(el)) continue;
      if (['checkbox', 'radio', 'hidden', 'file', 'range'].includes(el.type)) continue;
      const b = el.getBoundingClientRect();
      const texto = (el.textContent || el.value || el.placeholder || '').trim();
      if (texto && b.height < 22) {
        hallazgos.push(`altura insuficiente: ${etiqueta(el)} alto ${Math.round(b.height)}px`);
      }
      if (el.scrollHeight > el.clientHeight + 2
          && ['hidden', 'clip'].includes(getComputedStyle(el).overflowY)) {
        hallazgos.push(`texto cortado en control: ${etiqueta(el)}`);
      }
    }

    // 5) Chequeos de 1.7.61: desborde, fuera de pantalla, tema.
    const desborde = document.documentElement.scrollWidth
      - document.documentElement.clientWidth;
    if (desborde > 2) hallazgos.push(`desborde horizontal: ${desborde}px`);
    for (const el of document.querySelectorAll('button, .chip, .field, h1, h2, h3')) {
      if (el.closest('.sidebar')) continue;
      const b = el.getBoundingClientRect();
      if (b.width && (b.right > innerWidth + 2 || b.left < -2)) {
        hallazgos.push(`fuera de pantalla: ${etiqueta(el)}`);
      }
    }
    if (document.documentElement.dataset.theme !== 'dark') {
      hallazgos.push(`tema no oscuro: ${document.documentElement.dataset.theme}`);
    }
    if (/Cambiar a claro|tema claro/i.test(document.body.innerText)) {
      hallazgos.push('texto de tema claro alcanzable');
    }
    return { hallazgos: [...new Set(hallazgos)].slice(0, 20),
             intencionales: [...new Set(intencionales)].slice(0, 6) };
  });
}

async function revisar(nombre) {
  const r = await chequeoProfundo();
  console.log('REVISION', nombre, JSON.stringify(r));
  if (r.hallazgos.length) errores.push(`revision ${nombre}: ${r.hallazgos.join(' | ')}`);
  return r;
}

if (semilla) {
  // Autoprueba P2-02: sembrar encimado + corte + botón aplastado.
  await page.setViewport({ width: 1440, height: 900 });
  await page.goto(`file://${base}?vacio=1`, { waitUntil: 'networkidle0' });
  await espera(1200);
  await page.evaluate(() => {
    const caja = document.createElement('div');
    caja.style.cssText = 'position:fixed;left:40px;top:40px;z-index:999;background:#000;padding:8px';
    caja.innerHTML = `
      <p style="position:absolute;left:0;top:0;width:260px;margin:0">Texto sembrado uno que se encima</p>
      <p style="position:absolute;left:10px;top:6px;width:260px;margin:0">Texto sembrado dos encima del uno</p>
      <div style="height:12px;overflow:hidden;width:260px;margin-top:70px">
        <p style="margin:0">Párrafo sembrado cortado en vertical con varias líneas de texto que no caben en doce píxeles de alto ni de broma.</p>
      </div>
      <button style="height:12px;overflow:hidden;margin-top:10px">Botón aplastado</button>`;
    document.body.appendChild(caja);
  });
  await espera(300);
  const r = await chequeoProfundo();
  console.log('SEMILLA hallazgos:', JSON.stringify(r.hallazgos, null, 1));
  const atrapa = ['traslape', 'cortado', 'altura insuficiente']
    .filter(t => r.hallazgos.some(h => h.includes(t)));
  await browser.close();
  if (atrapa.length === 3) { console.log('SEMILLA ATRAPADA: traslape + corte + altura'); process.exit(0); }
  console.log('SEMILLA NO ATRAPADA del todo:', atrapa);
  process.exit(1);
}

let total = 0;
for (const [nombre, query] of pantallas) {
  await page.setViewport({ width: 1440, height: 900 });
  await page.goto(`file://${base}${query}`, { waitUntil: 'networkidle0' });
  await espera(1400);
  await page.screenshot({ path: `${out}/${nombre}-1440-arriba.png` }); total++;
  await revisar(`${nombre}-arriba`);
  await page.evaluate(() => {
    document.querySelectorAll('.page, .thread, .side-scroll')
      .forEach(el => { el.scrollTop = el.scrollHeight; });
    window.scrollTo(0, document.body.scrollHeight);
  });
  await espera(500);
  await page.screenshot({ path: `${out}/${nombre}-1440-abajo.png` }); total++;
  await revisar(`${nombre}-abajo`);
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
    await page.screenshot({ path: `${out}/${nombre}-${sufijo}.png` }); total++;
    await revisar(`${nombre}-${sufijo}`);
  }
  console.log('CAPTURA-RESOLUCIONES', nombre);
}

await page.setViewport({ width: 1440, height: 900 });
await page.goto(`file://${base}?pagina=settings&tema=claro`, { waitUntil: 'networkidle0' });
await espera(1100);
await page.screenshot({ path: `${out}/ajustes-tema-claro-ignorado.png` }); total++;
await revisar('tema-claro-ignorado');

await browser.close();
console.log('TOTAL CAPTURAS', total);
if (total !== 41) { console.log('ERRORES total de capturas distinto de 41'); process.exit(1); }
if (errores.length) { console.log('ERRORES', errores); process.exit(1); }
console.log('OK sin pageerror, sin desborde, sin modo blanco, sin traslapes ni cortes');
