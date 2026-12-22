/* Prueba del renderizador markdown de app.js fuera de QtWebEngine.
   Comprueba dos cosas: que no se rompe con entradas raras y que no deja pasar
   HTML ni URLs ejecutables (la interfaz renderiza la salida del modelo). */
const fs = require('fs');
const path = require('path');

const root = process.argv[2] || '.';
const src = fs.readFileSync(path.join(root, 'ui/web/app.js'), 'utf8');

const noop = () => { };
const fakeEl = {
  classList: { add: noop, remove: noop, toggle: noop, contains: () => false },
  style: {}, value: '', innerHTML: '', textContent: '',
  appendChild: noop, remove: noop, select: noop, focus: noop,
  querySelector: () => null, querySelectorAll: () => [], addEventListener: noop,
  closest: () => null, dataset: {}, options: { length: 0 },
};
global.document = {
  getElementById: () => fakeEl, querySelector: () => fakeEl, querySelectorAll: () => [],
  createElement: () => Object.assign({}, fakeEl), addEventListener: noop,
  body: { classList: { add: noop, contains: () => false } },
};
global.window = {};
global.localStorage = { theme: 'dark', getItem: () => null, setItem: () => {} };
global.navigator = {};
global.QWebChannel = undefined;
global.setTimeout = () => 0;
global.clearTimeout = noop;
global.requestAnimationFrame = fn => fn();

eval(src + '\n;globalThis.__md = markdown;');

const md = globalThis.__md;

const cases = [
  ['codigo', 'Mira:\n```python\nprint("hola")\n```\nFin.'],
  ['lista', '- uno\n- dos\n- tres'],
  ['lista ordenada', '1. primero\n2. segundo'],
  ['tabla', '| a | b |\n| --- | --- |\n| 1 | 2 |'],
  ['titulos y negrita', '# Titulo\n\n**negrita** y *cursiva*'],
  ['cita', '> una cita'],
  ['enlace seguro', 'Visita [Google](https://google.com)'],
  ['enlace javascript', 'Pincha [aqui](javascript:alert(1))'],
  ['enlace data uri', '[x](data:text/html;base64,PHNjcmlwdD4=)'],
  ['html inyectado', '<img src=x onerror=alert(1)>'],
  ['script inyectado', '<script>alert(1)</script>'],
  ['codigo con html', '```html\n<img src=x onerror=alert(1)>\n```'],
  ['regla horizontal', 'antes\n\n---\n\ndespues'],
  ['vacio', ''],
  ['solo texto', 'Hola, que tal?'],
  ['codigo inline', 'usa `npm install` para empezar'],
  ['mixto', 'Texto **fuerte**\n\n- punto con `codigo`\n- otro\n\n> cita\n\n```js\nconst x = 1;\n```\n\nFin.'],
];

let failures = 0;
// Busca etiquetas o URLs realmente ejecutables, no texto escapado que solo
// menciona "onerror=" o "javascript:".
const UNSAFE = [
  /<script/i,
  /<[^>]+\son\w+\s*=/i,
  /<[^>]+(?:href|src)\s*=\s*["']?\s*(?:javascript|data:text\/html)/i,
];

for (const [name, input] of cases) {
  let out;
  try {
    out = md(input);
  } catch (error) {
    out = 'ERROR: ' + error.message;
    failures++;
  }
  const unsafe = UNSAFE.some(pattern => pattern.test(out));
  if (unsafe) failures++;
  const status = unsafe ? 'FALLA' : ' ok  ';
  console.log('[' + status + '] ' + name.padEnd(18) + ' -> ' + out.replace(/\n/g, ' ').slice(0, 130));
}

// Comprobaciones de estructura concretas.
const checks = [
  ['el codigo no se interpreta como markdown',
    !md('# no es titulo\n```\n# tampoco\n```').includes('<h1>tampoco</h1>') &&
    md('# no es titulo\n```\n# tampoco\n```').includes('<code># tampoco</code>')],
  ['la lista se envuelve en <ul>', md('- a\n- b').includes('<ul><li>a</li><li>b</li></ul>')],
  ['la lista ordenada se envuelve en <ol>', md('1. a\n2. b').includes('<ol><li>a</li><li>b</li></ol>')],
  ['la tabla genera thead y tbody', md('| a |\n| --- |\n| 1 |').includes('<thead>') && md('| a |\n| --- |\n| 1 |').includes('<tbody>')],
  ['la cita genera blockquote', md('> una cita').includes('<blockquote>una cita</blockquote>')],
  ['el enlace seguro se conserva', md('[x](https://x.com)').includes('href="https://x.com"')],
  ['el enlace javascript se bloquea', !md('[x](javascript:alert(1))').includes('href')],
  ['el html del modelo se escapa', md('<b>hola</b>').includes('&lt;b&gt;')],
  ['el texto vacio no rompe', md('') === '<p></p>'],
];

console.log('');
for (const [name, ok] of checks) {
  if (!ok) failures++;
  console.log('[' + (ok ? ' ok  ' : 'FALLA') + '] ' + name);
}

console.log('\nFallos: ' + failures);
process.exit(failures ? 1 : 0);
