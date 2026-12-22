/**
 * Mide el coste real de la interfaz.
 *
 * Lo que se mide y por qué:
 * · **Tiempo de montaje**: desde que arranca el documento hasta que existe
 *   `.app`. Es lo que espera el usuario con la ventana en blanco.
 * · **Nodos en el DOM**: con 300 mensajes, si cada burbuja son 20 nodos, el
 *   hilo tiene 6.000 y cualquier repintado los recorre. Es el dato que decide
 *   si hace falta virtualizar.
 * · **Coste de un scroll completo**: forzar el desplazamiento y leer
 *   `offsetHeight` obliga al navegador a recalcular el layout, que es la parte
 *   cara.
 *
 * No se mide FPS: en modo headless no hay GPU y el resultado sería pesimista y
 * engañoso. Lo que sí es objetivo es cuánto trabajo hay que hacer.
 *
 * Uso: node tools/rendimiento.js <url-base>
 */
import puppeteer from 'puppeteer-core';

const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const base = process.argv[2];

const CASOS = [
  ['sin conversación', '?vacio=1'],
  ['2 mensajes', ''],
  ['100 mensajes', '?mensajes=100'],
  ['300 mensajes', '?mensajes=300'],
];

const esperar = ms => new Promise(r => setTimeout(r, ms));

const navegador = await puppeteer.launch({
  executablePath: EDGE,
  headless: true,
  args: ['--allow-file-access-from-files'],
  defaultViewport: { width: 1180, height: 780 },
});

console.log('caso                 montaje   nodos   en el hilo   scroll');
console.log('----------------------------------------------------------------');

for (const [nombre, query] of CASOS) {
  const pagina = await navegador.newPage();

  // El reloj se toma en Node, alrededor de la navegación: incluye la carga del
  // bundle y el montaje, que es justo lo que percibe el usuario. Medirlo
  // dentro de la página daba 0 porque el observador se disparaba antes de que
  // el documento existiera.
  const t0 = Date.now();
  await pagina.goto(base + query, { waitUntil: 'load' });
  await pagina.waitForFunction(() => Boolean(document.querySelector('.app')), { timeout: 20000 });
  const montaje = Date.now() - t0;
  await esperar(600);

  const datos = await pagina.evaluate(() => {
    const hilo = document.querySelector('.thread');
    const nodosTotales = document.getElementsByTagName('*').length;
    const nodosHilo = hilo ? hilo.getElementsByTagName('*').length : 0;

    // Scroll completo + lectura de layout: obliga a recalcular.
    const t0 = performance.now();
    if (hilo) {
      hilo.scrollTop = hilo.scrollHeight;
      void hilo.offsetHeight;
      hilo.scrollTop = 0;
      void hilo.offsetHeight;
    }
    const costeScroll = performance.now() - t0;

    return {
      montaje: 0,
      nodosTotales,
      nodosHilo,
      costeScroll: Math.round(costeScroll * 10) / 10,
    };
  });

  console.log(
    nombre.padEnd(20) +
    String(montaje + ' ms').padStart(8) +
    String(datos.nodosTotales).padStart(8) +
    String(datos.nodosHilo).padStart(13) +
    String(datos.costeScroll + ' ms').padStart(9),
  );

  await pagina.close();
}

await navegador.close();
