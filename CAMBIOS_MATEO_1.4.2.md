
---

## 19. Conexión con Roblox Studio

MATEO ya publicaba una API compatible con OpenAI; lo que faltaba era algo que
la usara desde dentro de Roblox Studio. Ahora hay un plugin.

**`plugin/MATEO.plugin.lua`** — panel acoplado a la derecha de Studio con:

- caja de pregunta y respuesta;
- **lee el script seleccionado** y lo manda como contexto (hasta 6.000
  caracteres), así que puede explicar o corregir tu código en vez de escribir
  un ejemplo genérico;
- botón **Insertar código**: escribe el bloque ```lua en el `Source` del script
  seleccionado, con `ChangeHistoryService` para que funcione Ctrl+Z;
- comprobación de conexión al abrir, y mensajes que dicen *qué* mirar cuando
  falla: sin conexión, token incorrecto o HTTP desactivado;
- puerto y token guardados con `plugin:SetSetting`, para no reescribirlos.

**`plugin/instalar_plugin_roblox.bat`** — copia el plugin a
`%LOCALAPPDATA%\Roblox\Plugins` y recuerda los pasos que faltan.

**Perfil «Roblox»** en `core/config.py` y un bloque de reglas en
`core/context.py`: `task.wait` en lugar de `wait`, separación cliente/servidor,
validación en el servidor, `game:GetService`, y la orden de no inventarse APIs.
Sin eso el modelo escribe Lua 5.1, que es lo que trae de fábrica.

**`ROBLOX.md`** — requisitos, instalación, uso y los cinco fallos típicos.

### Lo que hay que activar en Studio

`Game Settings → Security → Allow HTTP Requests`. Los plugins de Studio pueden
llamar a `127.0.0.1` con `HttpService:RequestAsync`; la propia documentación de
Roblox usa `localhost` en un ejemplo con un modelo local.

### Pruebas

`tests/test_roblox.py`, 13 pruebas: que el plugin use la ruta
`/v1/chat/completions`, que su puerto por defecto coincida con el del backend,
que compruebe las tres causas de fallo, que el perfil añada las reglas de Luau
solo cuando toca, y que el archivo tenga sintaxis válida (se valida con
`luaparse`, porque Luau no está instalado aquí).

**383 pruebas pasan, 6 omitidas.**
