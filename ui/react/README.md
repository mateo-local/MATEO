# Interfaz de MATEO

React 19 + Framer Motion, compilado a un bundle estático que QtWebEngine carga
desde `ui/web/`.

## Compilar

```bash
npm install
npm run build
```

Escribe en `../web/`: `index.html`, `app.js` y `style.css`. Son los tres únicos
archivos que necesita la aplicación; no hace falta servidor.

## Ver sin abrir Qt

El bundle entra en **modo demostración** con datos de ejemplo si no encuentra el
puente. Basta con abrir `../web/index.html` en un navegador. Parámetros útiles:

| Parámetro | Qué muestra |
|---|---|
| `?vacio=1` | bienvenida, sin conversación |
| `?onboarding=1` | primer arranque |
| `?tema=claro` | tema claro |
| `?pagina=models` | catálogo (`developer`, `settings`, `trash`) |

## Desarrollo con recarga

```bash
npm run dev
```

Sirve en `http://localhost:5173`. En ese modo no hay puente, así que también
arranca en modo demostración.

## Dos cosas que no se pueden tocar sin romper la aplicación

1. **El build tiene que ser IIFE y sin `type="module"`.** QtWebEngine abre la
   interfaz por `file://`, y en ese esquema los módulos ES se bloquean por
   origen opaco: la ventana queda en blanco sin ningún error. El plugin
   `htmlClasico` de `vite.config.js` se encarga de reescribir la etiqueta.

2. **El contrato con Python.** Los métodos y las señales de `src/lib/bridge.js`
   tienen que coincidir exactamente con los `@Slot` y `Signal` de
   `ui/webstudio.py`. `tests/test_ui.py` lo comprueba en los dos sentidos.

## Estructura

```
src/
  App.jsx              composición, atajos y responsive
  lib/bridge.js        puente QWebChannel + modo demostración
  lib/store.js         estado con useSyncExternalStore
  lib/markdown.jsx     markdown a JSX (sin innerHTML)
  styles/app.css       tokens, cristal, componentes, layout, breakpoints
  components/          barra lateral, cabecera, chat, compositor, paleta
  pages/               modelos, developer, ajustes, papelera, onboarding
tools/grabar.js        captura fotogramas para el GIF de animaciones
```
