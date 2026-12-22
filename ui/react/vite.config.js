import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * La interfaz se carga desde QtWebEngine con `QUrl.fromLocalFile(...)`, es
 * decir, por `file://`. En ese esquema los módulos ES no cargan: el navegador
 * los trata como origen opaco y los bloquea. Por eso el build sale como IIFE
 * clásico en un único archivo.
 *
 * Vite marca el script como `type="module"` por defecto aunque el bundle sea
 * IIFE, así que hay que reescribir la etiqueta. Es el único punto de todo el
 * proyecto que depende del esquema `file://`, y por eso está aislado aquí.
 */
function htmlClasico() {
  return {
    name: 'mateo-html-clasico',
    enforce: 'post',
    transformIndexHtml(html) {
      return html
        .replace(/<script type="module" crossorigin src=/, '<script defer src=')
        .replace(/<link rel="stylesheet" crossorigin href=/, '<link rel="stylesheet" href=');
    },
  };
}

export default defineConfig({
  plugins: [react(), htmlClasico()],
  base: './',
  build: {
    outDir: '../web',
    emptyOutDir: true,
    target: 'chrome108',
    cssCodeSplit: false,
    // [1.7.28] Las fuentes HUD (Orbitron/Rajdhani, OFL) van como
    // archivos locales junto al bundle, no en base64 dentro del CSS:
    // se cargan por file:// sin descargar nada de internet.
    assetsInlineLimit: (ruta) => (ruta.endsWith('.ttf') ? false : true),
    modulePreload: false,
    sourcemap: false,
    rollupOptions: {
      output: {
        format: 'iife',
        inlineDynamicImports: true,
        entryFileNames: 'app.js',
        assetFileNames: '[name][extname]',
      },
    },
  },
  server: { port: 5173, strictPort: true },
});
