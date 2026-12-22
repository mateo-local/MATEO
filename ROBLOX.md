# MATEO en Roblox Studio

Un plugin que conecta Roblox Studio con MATEO. Preguntas desde un panel dentro
de Studio y la respuesta la genera tu modelo, en tu equipo. No pasa por
internet y no hace falta cuenta.

---

## 1. Qué hace

- **Preguntar desde Studio.** Panel acoplado a la derecha, con su caja de texto.
- **Leer el script que tengas seleccionado.** Si seleccionas un `Script` o un
  `LocalScript`, MATEO recibe su código como contexto: puede explicártelo,
  corregirlo o ampliarlo sin que se lo pegues.
- **Insertar el código.** El bloque ```lua de la respuesta se escribe en el
  script seleccionado, con **Ctrl+Z** para deshacer.
- **Comprobar la conexión** al abrir el panel: dice si MATEO responde, si falta
  el token o si HTTP está desactivado en el proyecto.

---

## 2. Requisitos

1. **MATEO abierto** con un modelo cargado. Sin modelo no hay nada que responder.
2. **La API local publicada.** En MATEO: `Ajustes → API local → Publicar la API`.
   Anota el puerto (8080 por defecto).
3. **Peticiones HTTP permitidas en Studio.** `Game Settings → Security →
   Allow HTTP Requests`. En un proyecto sin publicar también vale, desde la
   barra de comandos:
   ```lua
   game:GetService("HttpService").HttpEnabled = true
   ```

---

## 3. Instalación

**Opción A — el instalador.**

Doble clic en `plugin/instalar_plugin_roblox.bat`. Copia el plugin a
`%LOCALAPPDATA%\Roblox\Plugins` y te dice los pasos que faltan.

**Opción B — a mano.**

Copia `plugin/MATEO.plugin.lua` a:

```
%LOCALAPPDATA%\Roblox\Plugins
```

Reinicia Studio. El plugin aparece en la pestaña **Plugins** con el nombre
**MATEO**.

> Si el panel no sale, mira en `View → Explorer → PluginDebugService`: ahí
> aparecen los plugins locales cargados. Si no está, el archivo no llegó a la
> carpeta correcta.

---

## 4. Uso

1. Pulsa **MATEO** en la pestaña Plugins. Se abre el panel a la derecha y
   comprueba la conexión sola.
2. Si el estado dice «sin conexión», abre **Conexión** y revisa el puerto y el
   token (el token se copia de `Ajustes → API local → Copiar clave`).
3. Escribe la pregunta y pulsa **Preguntar** (o `Ctrl+Enter`).
4. Si la respuesta trae código, aparece **Insertar código**. Selecciona antes
   el script de destino en el Explorer y pulsa el botón.

**Truco:** selecciona un script roto y pregunta «¿por qué falla esto?». MATEO lo
lee y responde sobre tu código, no sobre un ejemplo genérico.

---

## 5. Problemas frecuentes

| Lo que ves | Qué pasa |
|---|---|
| «sin conexión» | MATEO cerrado, o la API local sin publicar, o el puerto no coincide |
| «token» | La clave del panel no es la de MATEO. Cópiala otra vez |
| «HTTP off» | Falta activar `Allow HTTP Requests` en Game Settings |
| «no se pudo escribir en el script» | El script está abierto en otro editor o es de solo lectura |
| Responde en Lua 5.1 (`wait()` en vez de `task.wait`) | Cambia el perfil a **Roblox** en Ajustes: añade las reglas de Luau al prompt |

---

## 6. Cómo funciona por dentro

El plugin no habla con Python: habla con la **API compatible con OpenAI** que
MATEO ya publica. Es la misma que usa cualquier otro programa del equipo.

```
POST http://127.0.0.1:8080/v1/chat/completions
Authorization: Bearer <token>
Content-Type: application/json
```

```json
{
  "model": "mateo",
  "messages": [
    { "role": "system", "content": "…reglas de Luau…" },
    { "role": "system", "content": "…código del script seleccionado…" },
    { "role": "user", "content": "haz que esta parte gire al tocarla" }
  ],
  "temperature": 0.25,
  "max_tokens": 1400
}
```

El plugin envía `temperature` baja a propósito: para código conviene que el
modelo no improvise. Y el guion del sistema repite las reglas de Luau que
también están en el perfil «Roblox» de la aplicación, porque el plugin llama a
la API directamente y no pasa por el perfil.

**Sobre la seguridad:** el servidor escucha solo en `127.0.0.1`, así que no es
alcanzable desde la red. Mientras la API esté publicada, cualquier programa de
este equipo puede hablar con el modelo; por eso está apagada por defecto y por
eso existe la clave.

---

## 7. Lo que no hace

- **No ejecuta código en tu juego.** Solo escribe en el `Source` de un script;
  tú decides cuándo ejecutar y qué aceptar.
- **No sube nada a Roblox.** No publica, no toca la nube.
- **No funciona en el cliente de Roblox**, solo en Studio: los plugins viven en
  Studio y `HttpService` no está disponible en un `LocalScript`.
