// 1.7.66 (mismo chequeo reforzado de la 1.7.63/1.7.64/1.7.65): tutorial,
// velocidad medida y ayuda local. Se añaden la pantalla Ayuda (arriba/abajo
// a 1440, 1280x720 y escala 125 %) y el tutorial abierto: 46 imágenes.
// A) Jarvis (.jarvis-topo) YA NO está excluido: su texto se revisa como
//    el de cualquier pantalla; solo se excluye el canvas/svg decorativo.
// B) Botones/campos: además de altura y corte vertical, corte
//    HORIZONTAL (scrollWidth vs clientWidth), con ellipsis/line-clamp
//    intencional reportado aparte.
// C) Umbral de traslape estricto: intersección >4px en ambos ejes y
//    >3% del bloque menor (antes >8px y >25%, dejaba pasar encimados
//    parciales). 4px absorbe redondeo de subpíxel/antialias y 3%
//    descarta contactos de borde; la relación ancestro/hijo, los
//    contenedores con scroll, el overlay y la cabecera fija ya se
//    tratan aparte, así que un cruce mayor es encimado real.
// Captura TODAS las pantallas arriba y abajo (scroll) a 1440x900 y las
// principales a 1280x720 y escala 125 %: 46 imágenes en total.
// FALLA ante: pageerror, desborde horizontal, elementos fuera de
// pantalla (salvo menú escondido), tema distinto de oscuro, texto de
// tema claro, TRASLAPE entre bloques de texto, texto CORTADO en
// vertical/horizontal, contenido oculto por overflow:hidden, clipping
// interno de párrafos/títulos y botones/campos con altura insuficiente
// para su texto. El recorte intencional con line-clamp/ellipsis se
// reporta aparte y no falla (es diseño, p. ej. descripción de modelo).
// Autoprueba: SEMILLA=1 siembra encimado total, encimado PARCIAL bajo
// el umbral viejo del 25%, corte vertical, botón aplastado, botón con
// texto cortado en horizontal y encimado dentro de Jarvis; el script
// solo pasa si los atrapa todos.
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';
const base = new URL('../../web/index.html', import.meta.url).pathname;
const out = process.env.CAPTURAS_OUT
  || new URL('../../../../capturas-1766', import.meta.url).pathname;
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
  // [1.7.66] Ayuda local con tutorial, velocidad y preguntas frecuentes.
  ['ayuda', '?pagina=help'],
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
      '.sidebar, .topbar, .toast-host, .palette, .model-menu, svg, canvas, [aria-hidden="true"]');
    // Con overlay a pantalla completa (bienvenida/paleta), el fondo
    // queda tapado: solo se revisa lo que el usuario ve encima.
    const overlay = document.querySelector('.onb-wrap, .overlay, .tutorial-wrap');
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
        if (ix > 4 && iy > 4) {
          const menor = Math.min(a.width * a.height, b.width * b.height);
          if (ix * iy > menor * 0.03) {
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
      const cs = getComputedStyle(el);
      const clamp = cs.webkitLineClamp && cs.webkitLineClamp !== 'none';
      const ellipsis = cs.textOverflow === 'ellipsis' && cs.whiteSpace === 'nowrap';
      if (el.scrollHeight > el.clientHeight + 2
          && ['hidden', 'clip'].includes(cs.overflowY)) {
        if (clamp || ellipsis) intencionales.push(`recorte intencional en control: ${etiqueta(el)}`);
        else hallazgos.push(`texto cortado en control: ${etiqueta(el)}`);
      }
      // Corte horizontal: texto que no cabe a lo ancho del control.
      if (el.scrollWidth > el.clientWidth + 2
          && ['hidden', 'clip'].includes(cs.overflowX)) {
        if (clamp || ellipsis) intencionales.push(`recorte intencional horizontal en control: ${etiqueta(el)}`);
        else hallazgos.push(`texto cortado horizontal en control: ${etiqueta(el)} scroll ${el.scrollWidth} vs caja ${el.clientWidth}`);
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
  // Autoprueba P2-02 (1.7.64): encimado total + parcial + corte
  // vertical + botón aplastado + corte horizontal + encimado en Jarvis.
  await page.setViewport({ width: 1440, height: 900 });
  await page.goto(`file://${base}?vacio=1`, { waitUntil: 'networkidle0' });
  await espera(1200);
  await page.evaluate(() => {
    const caja = document.createElement('div');
    caja.style.cssText = 'position:fixed;left:40px;top:40px;z-index:999;background:#000;padding:8px';
    caja.innerHTML = `
      <p style="position:absolute;left:0;top:0;width:260px;margin:0">SEMILLA-TOTAL-UNO texto que se encima</p>
      <p style="position:absolute;left:10px;top:6px;width:260px;margin:0">SEMILLA-TOTAL-DOS encima del uno</p>
      <p style="position:absolute;left:0;top:90px;width:260px;height:20px;margin:0">SEMILLA-PARCIAL-UNO bloque ancho</p>
      <p style="position:absolute;left:230px;top:100px;width:260px;height:20px;margin:0">SEMILLA-PARCIAL-DOS cruce chico</p>
      <div style="height:12px;overflow:hidden;width:260px;margin-top:160px">
        <p style="margin:0">Párrafo sembrado cortado en vertical con varias líneas de texto que no caben en doce píxeles de alto ni de broma.</p>
      </div>
      <button style="height:12px;overflow:hidden;margin-top:10px">Botón aplastado</button>
      <button style="display:block;width:70px;height:30px;overflow:hidden;white-space:nowrap;margin-top:10px">SEMILLA-HORIZONTAL texto larguísimo que no cabe</button>`;
    document.body.appendChild(caja);
  });
  await espera(300);
  const r1 = await chequeoProfundo();
  console.log('SEMILLA hallazgos:', JSON.stringify(r1.hallazgos, null, 1));
  // Encimado dentro de Jarvis: su texto ya no está excluido (A).
  await page.goto(`file://${base}?pagina=voiceChat&jarvis=hablando`, { waitUntil: 'networkidle0' });
  await espera(1400);
  await page.evaluate(() => {
    const escena = document.querySelector('.jarvis-topo') || document.body;
    const caja = document.createElement('div');
    caja.style.cssText = 'position:absolute;left:60px;top:120px;z-index:999';
    caja.innerHTML = `
      <p style="position:absolute;left:0;top:0;width:300px;margin:0">SEMILLA-JARVIS-UNO texto de Jarvis</p>
      <p style="position:absolute;left:12px;top:7px;width:300px;margin:0">SEMILLA-JARVIS-DOS encima en Jarvis</p>`;
    escena.appendChild(caja);
  });
  await espera(300);
  const r2 = await chequeoProfundo();
  console.log('SEMILLA-JARVIS hallazgos:', JSON.stringify(r2.hallazgos, null, 1));
  const todos = [...r1.hallazgos, ...r2.hallazgos];
  const atrapa = {
    'traslape total': todos.some(h => h.includes('traslape') && h.includes('SEMILLA-TOTAL')),
    'traslape parcial': todos.some(h => h.includes('traslape') && h.includes('SEMILLA-PARCIAL')),
    'corte vertical': todos.some(h => h.includes('cortado') && !h.includes('horizontal') && !h.includes('SEMILLA')),
    'altura insuficiente': todos.some(h => h.includes('altura insuficiente')),
    'corte horizontal': todos.some(h => h.includes('horizontal') && h.includes('SEMILLA-HORIZONTAL')),
    'traslape en Jarvis': todos.some(h => h.includes('traslape') && h.includes('SEMILLA-JARVIS')),
  };
  console.log('SEMILLA detalle:', JSON.stringify(atrapa));
  await browser.close();
  if (Object.values(atrapa).every(Boolean)) {
    console.log('SEMILLA ATRAPADA: total + parcial + corte vertical + altura + horizontal + Jarvis');
    process.exit(0);
  }
  console.log('SEMILLA NO ATRAPADA del todo');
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

// [1.7.66] Ayuda también a 1280x720 y escala 125 %, y el tutorial abierto.
for (const [sufijo, ancho, alto, escala] of [
  ['1280x720', 1280, 720, 1],
  ['escala125', 1280, 720, 1.25],
]) {
  await page.setViewport({ width: ancho, height: alto, deviceScaleFactor: escala });
  await page.goto(`file://${base}?pagina=help`, { waitUntil: 'networkidle0' });
  await espera(1100);
  await page.screenshot({ path: `${out}/ayuda-${sufijo}.png` }); total++;
  await revisar(`ayuda-${sufijo}`);
}
console.log('CAPTURA-RESOLUCIONES ayuda');

await page.setViewport({ width: 1440, height: 900 });
await page.goto(`file://${base}?tutorial=1`, { waitUntil: 'networkidle0' });
await espera(1100);
await page.screenshot({ path: `${out}/tutorial-1440.png` }); total++;
await revisar('tutorial');
console.log('CAPTURA tutorial');

await page.setViewport({ width: 1440, height: 900 });
await page.goto(`file://${base}?pagina=settings&tema=claro`, { waitUntil: 'networkidle0' });
await espera(1100);
await page.screenshot({ path: `${out}/ajustes-tema-claro-ignorado.png` }); total++;
await revisar('tema-claro-ignorado');

await browser.close();
console.log('TOTAL CAPTURAS', total);
if (total !== 46) { console.log('ERRORES total de capturas distinto de 46'); process.exit(1); }
if (errores.length) { console.log('ERRORES', errores); process.exit(1); }
console.log('OK sin pageerror, sin desborde, sin modo blanco, sin traslapes ni cortes');
