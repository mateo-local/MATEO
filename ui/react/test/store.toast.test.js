/**
 * Test de `ui/react/src/lib/store.js`: los toasts de error no se
 * auto-descartan (1.7.17, C-B1).
 *
 * Antes todos los toasts se iban a los 4,2 s, incluido kind='error': un
 * PermissionError al borrar o un fallo de descarga desaparecia sin dejar
 * rastro. Ahora solo los toasts informativos programan su retirada; el
 * error queda hasta que el usuario lo cierra con un clic.
 *
 * Se corre con el runner de Node, sin navegador:
 *   node --test test/store.toast.test.js   (desde ui/react)
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';

test('el toast de error no programa su retirada', async () => {
  globalThis.localStorage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };
  const { acciones, getSnapshot } = await import('../src/lib/store.js?caso=toast-error');
  const programados = [];
  const original = globalThis.setTimeout;
  globalThis.setTimeout = (fn, ms) => {
    programados.push(ms);
    return 0;
  };
  try {
    acciones.toast('No se pudo borrar el modelo', 'error');
  } finally {
    globalThis.setTimeout = original;
  }
  assert.equal(getSnapshot().toasts.length, 1);
  assert.equal(getSnapshot().toasts[0].kind, 'error');
  assert.deepEqual(programados, []);
  acciones.quitarToast(getSnapshot().toasts[0].id);
  assert.equal(getSnapshot().toasts.length, 0);
});

test('el toast informativo sigue yendose solo a los 4,2 s', async () => {
  globalThis.localStorage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };
  const { acciones, getSnapshot } = await import('../src/lib/store.js?caso=toast-info');
  const programados = [];
  const original = globalThis.setTimeout;
  globalThis.setTimeout = (fn, ms) => {
    programados.push(ms);
    return 0;
  };
  try {
    acciones.toast('Modelo instalado', 'ok');
  } finally {
    globalThis.setTimeout = original;
  }
  assert.equal(getSnapshot().toasts.length, 1);
  assert.deepEqual(programados, [4200]);
});
