/**
 * Captura fotogramas reales de la interfaz para montar un GIF.
 *
 * No se puede hacer con `--screenshot` y `--virtual-time-budget`: el tiempo
 * virtual adelanta los temporizadores, así que con un presupuesto pequeño la
 * aplicación todavía no ha montado y con uno grande las animaciones ya han
 * terminado. Aquí se controla el navegador y se dispara la captura en el
 * momento justo.
 *
 * Uso: node tools/grabar.js <url> <carpeta>
 */
import puppeteer from 'puppeteer-core';
import { mkdirSync } from 'node:fs';

const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const url = process.argv[2];
const salida = process.argv[3] || '_frames';

mkdirSync(salida, { recursive: true });

const esperar = ms => new Promise(r => setTimeout(r, ms));

const navegador = await puppeteer.launch({
  executablePath: EDGE,
  headless: true,
  args: ['--allow-file-access-from-files', '--disable-gpu', '--hide-scrollbars'],
  defaultViewport: { width: 1180, height: 780, deviceScaleFactor: 1 },
});

const pagina = await navegador.newPage();
let n = 0;

async function disparo() {
  await pagina.screenshot({ path: `${salida}/f${String(n++).padStart(3, '0')}.png` });
}

/**
 * Cámara lenta.
 *
 * Una transición de 340 ms no da tiempo a capturarla: cuando `screenshot`
 * devuelve el control, ya ha terminado. Framer Motion calcula el tiempo con
 * `performance.now()`, así que basta con que ese reloj avance más despacio
 * para que la animación dure lo que necesitamos, sin tocar la aplicación.
 */
await pagina.evaluateOnNewDocument(() => {
  const real = performance.now.bind(performance);
  const origen = real();
  const factor = 0.22;
  Object.defineProperty(performance, 'now', {
    value: () => origen + (real() - origen) * factor,
    writable: true,
    configurable: true,
  });
});

await pagina.goto(url, { waitUntil: 'load' });
await pagina.waitForSelector('.app', { timeout: 25000 });
await esperar(2500);

// Estado de reposo: unas cuantas tomas del mismo punto para que el GIF empiece
// sin saltos.
for (let i = 0; i < 2; i++) {
  await disparo();
  await esperar(40);
}

// Hover sobre una tarjeta de sugerencia: se eleva y cambia el borde.
const tarjeta = await pagina.$('.suggest');
if (tarjeta) {
  await tarjeta.hover();
  for (let i = 0; i < 4; i++) {
    await disparo();
    await esperar(45);
  }
  await pagina.mouse.move(500, 30);
  await esperar(200);
}

// Recorrido por las secciones: la píldora del menú viaja en cada cambio.
const secciones = ['Modelos', 'Developer', 'Ajustes', 'Chat'];
for (const nombre of secciones) {
  const boton = await pagina.evaluateHandle(texto => {
    const botones = [...document.querySelectorAll('nav button')];
    return botones.find(b => b.textContent.trim().startsWith(texto)) || null;
  }, nombre);

  const elemento = boton.asElement();
  if (!elemento) continue;
  await elemento.click();

  for (let i = 0; i < 6; i++) {
    await disparo();
    await esperar(35);
  }
  await esperar(300);
}

await navegador.close();
console.log('fotogramas:', n);
