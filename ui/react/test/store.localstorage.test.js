/**
 * Test de `ui/react/src/lib/store.js`: el estado debe cambiar aunque
 * `localStorage.setItem` lance (1.6.18).
 *
 * La app se carga por file:// sin perfil persistente ni
 * LocalStorageEnabled: en ese entorno `setItem` puede lanzar y antes
 * era la primera línea de `omitirOnboarding()` / `setTheme()` sin
 * try/catch, así que el `set()` nunca corría y el clic quedaba
 * muerto. El arreglo pone el `set()` primero y el `setItem` con
 * try/catch.
 *
 * Se corre con el runner de Node, sin navegador:
 *   node --test test/store.localstorage.test.js   (desde ui/react)
 *
 * `store.js` se importa por ruta con query distinta en cada caso
 * para evitar la caché de módulos de Node (cada importación es una
 * instancia de la store con su propio estado).
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';

function localStorageQueLanza() {
  return {
    getItem: () => null,
    setItem: () => {
      throw new Error('SecurityError: localStorage no disponible');
    },
    removeItem: () => {},
  };
}

function localStorageQueFunciona() {
  const datos = new Map();
  return {
    getItem: (clave) => (datos.has(clave) ? datos.get(clave) : null),
    setItem: (clave, valor) => {
      datos.set(clave, String(valor));
    },
    removeItem: (clave) => {
      datos.delete(clave);
    },
    _datos: datos,
  };
}

test('omitirOnboarding cambia de página aunque setItem lance', async () => {
  globalThis.localStorage = localStorageQueLanza();
  const { acciones, getSnapshot } = await import(
    '../src/lib/store.js?caso=setItem-lanza'
  );
  assert.equal(getSnapshot().onboardingOmitido, false);
  assert.doesNotThrow(() => acciones.omitirOnboarding());
  assert.equal(getSnapshot().onboardingOmitido, true);
  assert.equal(getSnapshot().page, 'models');
});

test('omitirOnboarding persiste cuando setItem funciona', async () => {
  const almacenamiento = localStorageQueFunciona();
  globalThis.localStorage = almacenamiento;
  const { acciones, getSnapshot } = await import(
    '../src/lib/store.js?caso=setItem-funciona'
  );
  acciones.omitirOnboarding();
  assert.equal(getSnapshot().onboardingOmitido, true);
  assert.equal(getSnapshot().page, 'models');
  assert.equal(almacenamiento._datos.get('mateoOnboardingOmitido'), '1');
});

test('setTheme aplica el tema aunque setItem lance', async () => {
  globalThis.localStorage = localStorageQueLanza();
  globalThis.document = { documentElement: { dataset: {} } };
  const { acciones, getSnapshot } = await import(
    '../src/lib/store.js?caso=setTheme-lanza'
  );
  assert.doesNotThrow(() => acciones.setTheme('light'));
  assert.equal(getSnapshot().theme, 'light');
  assert.equal(globalThis.document.documentElement.dataset.theme, 'light');
});
