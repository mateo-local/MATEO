/**
 * Valida la sintaxis del plugin de Roblox.
 *
 * Luau no está instalado en este equipo, pero el plugin se ha escrito sin
 * anotaciones de tipo ni `continue` a propósito, así que un parser de Lua 5.1
 * sirve para detectar errores de sintaxis: paréntesis sin cerrar, `end` de
 * más, comas que faltan. No comprueba la API de Roblox —eso solo lo puede
 * hacer Studio— pero atrapa lo que rompe el archivo entero.
 *
 * Uso: node tools/validar_lua.mjs <archivo.lua>
 */
import luaparse from 'luaparse';
import { readFileSync } from 'node:fs';

const archivo = process.argv[2];
const codigo = readFileSync(archivo, 'utf8');

try {
  const ast = luaparse.parse(codigo, { luaVersion: '5.1', comments: false });
  console.log(`sintaxis correcta · ${ast.body.length} sentencias de nivel raíz`);
} catch (error) {
  console.error(`ERROR de sintaxis en la línea ${error.line}: ${error.message}`);
  process.exit(1);
}
