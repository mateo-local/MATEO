# Modelos «sin filtro» (18+)

Esta nota explica qué se añadió en MATEO 1.4.3, de dónde sale cada archivo y
qué cambia —y qué no— al usar uno de estos modelos. Está escrita para que puedas
decidir con datos, no para venderte nada.

## Qué es un modelo «abliterado»

Un modelo alineado (Qwen2.5-Instruct, Qwen3, etc.) tiene una dirección de
activación que se dispara cuando la petición se parece a algo que sus autores
consideraron que no debía responder. La **abliteración** localiza esa dirección
y la recorta del modelo, sin reentrenarlo.

El resultado:

- conserva el idioma, el formato de chat, el código y el conocimiento del base;
- deja de esquivar peticiones que el modelo alineado rechazaba;
- **también** deja de avisar cuando no sabe algo o cuando lo que dice es
  controvertido, porque ese reflejo venía del mismo sitio.

No es un «modo dios»: el modelo sigue siendo un 3B/7B/8B/14B con los mismos
límites de razonamiento. Si le pides algo que no sabe, se lo inventará con más
soltura que el alineado.

## Los cinco modelos

Todos son Apache-2.0, públicos y sin *gating* (no piden cuenta en HuggingFace),
y todos declaran el SHA-256 que publica HuggingFace en el árbol del repositorio.

| id | Etiqueta | Archivo | Tamaño | RAM mín. | SHA-256 (inicio) |
| --- | --- | --- | --- | --- | --- |
| `sin-filtro-3b` | MATEO Sin filtro 3B | `Qwen2.5-3B-Instruct-abliterated.Q4_K_M.gguf` | 1,8 GB | 8 GB | `c771d34ef5ad` |
| `sin-filtro-7b` | MATEO Sin filtro 7B | `Qwen2.5-7B-Instruct-abliterated.Q4_K_M.gguf` | 4,4 GB | 12 GB | `72a55f16d3fe` |
| `sin-filtro-coder-7b` | MATEO Sin filtro Coder 7B | `Qwen2.5-Coder-7B-Instruct-abliterated-Q4_K_M.gguf` | 4,4 GB | 12 GB | `fdf02c16fb65` |
| `sin-filtro-qwen3-8b` | MATEO Sin filtro Qwen3 8B | `Huihui-Qwen3-8B-abliterated-v2.Q4_K_M.gguf` | 4,7 GB | 12 GB | `0bdba3b32d45` |
| `sin-filtro-14b` | MATEO Sin filtro 14B | `Qwen2.5-14B-Instruct-abliterated-v2.Q4_K_M.gguf` | 8,4 GB | 20 GB | `e9defd1e5e0f` |

Repositorios:

| id | Repositorio |
| --- | --- |
| `sin-filtro-3b` | `mradermacher/Qwen2.5-3B-Instruct-abliterated-GGUF` |
| `sin-filtro-7b` | `mradermacher/Qwen2.5-7B-Instruct-abliterated-GGUF` |
| `sin-filtro-coder-7b` | `bartowski/Qwen2.5-Coder-7B-Instruct-abliterated-GGUF` |
| `sin-filtro-qwen3-8b` | `mradermacher/Huihui-Qwen3-8B-abliterated-v2-GGUF` |
| `sin-filtro-14b` | `mradermacher/Qwen2.5-14B-Instruct-abliterated-v2-GGUF` |

## Modelos potentes (1.7.2)

Los más grandes que caben en 32 GB de RAM. Un 70B (~40 GB) no cabe y queda fuera a propósito.

| id | Etiqueta | Archivo | Tamaño | RAM mín. | SHA-256 (inicio) |
| --- | --- | --- | --- | --- | --- |
| `sin-filtro-24b` | MATEO Sin filtro Mistral 24B | `Mistral-Small-24B-Instruct-2501-abliterated.Q4_K_M.gguf` | 13,4 GB | 24 GB | `e3fead0400f4` |
| `sin-filtro-32b` | MATEO Sin filtro 32B | `Qwen2.5-32B-Instruct-abliterated.Q4_K_M.gguf` | 18,5 GB | 32 GB | `e63617fd56c8` |
| `sin-filtro-qwen3-32b` | MATEO Sin filtro Qwen3 32B | `Qwen3-32B-abliterated.Q4_K_M.gguf` | 18,4 GB | 32 GB | `399e200c23c9` |
| `sin-filtro-r1-32b` | MATEO Sin filtro R1 32B | `DeepSeek-R1-Distill-Qwen-32B-abliterated-Q4_K_M.gguf` | 18,5 GB | 32 GB | `4de296cf59ba` |

| id | Repositorio |
| --- | --- |
| `sin-filtro-24b` | `mradermacher/Mistral-Small-24B-Instruct-2501-abliterated-GGUF` |
| `sin-filtro-32b` | `mradermacher/Qwen2.5-32B-Instruct-abliterated-GGUF` |
| `sin-filtro-qwen3-32b` | `mradermacher/Qwen3-32B-abliterated-GGUF` |
| `sin-filtro-r1-32b` | `bartowski/DeepSeek-R1-Distill-Qwen-32B-abliterated-GGUF` |

## Coders sin filtro (1.7.3)

Para «Crear aplicación» con un modelo que no se niegue a escribir código. El Coder 14B cabe casi entero en 8 GB de VRAM y es el más rápido; el MoE 30B solo activa ~3B por token.

| id | Etiqueta | Archivo | Tamaño | RAM mín. | SHA-256 (inicio) |
| --- | --- | --- | --- | --- | --- |
| `sin-filtro-coder-32b` | MATEO Sin filtro Coder 32B | `Qwen2.5-Coder-32B-Instruct-abliterated-Q4_K_M.gguf` | 18,5 GB | 32 GB | `54fd911daea5` |
| `sin-filtro-coder-14b` | MATEO Sin filtro Coder 14B | `Qwen2.5-Coder-14B-Instruct-abliterated-Q4_K_M.gguf` | 8,4 GB | 20 GB | `e89a7ae4e2b4` |
| `sin-filtro-qwen3-coder-30b` | MATEO Sin filtro Qwen3 Coder 30B | `Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated.Q4_K_M.gguf` | 17,3 GB | 24 GB | `c83692caa122` |

| id | Repositorio |
| --- | --- |
| `sin-filtro-coder-32b` | `bartowski/Qwen2.5-Coder-32B-Instruct-abliterated-GGUF` |
| `sin-filtro-coder-14b` | `bartowski/Qwen2.5-Coder-14B-Instruct-abliterated-GGUF` |
| `sin-filtro-qwen3-coder-30b` | `mradermacher/Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated-GGUF` |

## Modelos nuevos (1.7.18)

Cinco sin filtro más, verificados en vivo contra la API de HuggingFace
(archivo Q4_K_M, tamaño y SHA-256 real del LFS, confirmados además con HEAD:
`X-Linked-ETag` y `X-Linked-Size` coinciden), 2026-12-07. El catálogo pasa
de 30 a 35 modelos y los sin filtro de 12 a 17. Cada uno tapa un hueco:
Qwen3 4B (el sin filtro pequeño con razonamiento), Coder 3B (el coder sin
filtro más ligero), Qwen3 14B (general Qwen3 sin filtro), R1 14B
(razonamiento sin filtro sin llegar a 32B) y Qwen3 Thinking 30B MoE
(MoE con razonamiento). Los 32B siguen siendo lentos con 8 GB de VRAM
(gran parte va en RAM); un 70B (~40 GB) sigue sin caber en 32 GB de RAM.
El Mistral-Small-3.1-24B abliterado NO entra: su repo devuelve 401
(con gating) y el catálogo solo admite repos públicos sin gating.

| id | Etiqueta | Archivo | Tamaño | RAM mín. | SHA-256 (inicio) |
| --- | --- | --- | --- | --- | --- |
| `sin-filtro-qwen3-4b` | MATEO Sin filtro Qwen3 4B | `Qwen3-4B-abliterated.Q4_K_M.gguf` | 2,3 GB | 8 GB | `655eb731037f` |
| `sin-filtro-coder-3b` | MATEO Sin filtro Coder 3B | `Qwen2.5-Coder-3B-Instruct-abliterated-Q4_K_M.gguf` | 1,8 GB | 8 GB | `d5c108dfbdac` |
| `sin-filtro-qwen3-14b` | MATEO Sin filtro Qwen3 14B | `Qwen3-14B-abliterated.Q4_K_M.gguf` | 8,4 GB | 20 GB | `b36d0edb573c` |
| `sin-filtro-r1-14b` | MATEO Sin filtro R1 14B | `DeepSeek-R1-Distill-Qwen-14B-abliterated.Q4_K_M.gguf` | 8,4 GB | 20 GB | `cfe01f425730` |
| `sin-filtro-qwen3-thinking-30b` | MATEO Sin filtro Qwen3 Thinking 30B | `Huihui-Qwen3-30B-A3B-Thinking-2507-abliterated.Q4_K_M.gguf` | 17,3 GB | 24 GB | `974b9bfa0934` |

| id | Repositorio |
| --- | --- |
| `sin-filtro-qwen3-4b` | `mradermacher/Qwen3-4B-abliterated-GGUF` |
| `sin-filtro-coder-3b` | `bartowski/Qwen2.5-Coder-3B-Instruct-abliterated-GGUF` |
| `sin-filtro-qwen3-14b` | `mradermacher/Qwen3-14B-abliterated-GGUF` |
| `sin-filtro-r1-14b` | `mradermacher/DeepSeek-R1-Distill-Qwen-14B-abliterated-GGUF` |
| `sin-filtro-qwen3-thinking-30b` | `mradermacher/Huihui-Qwen3-30B-A3B-Thinking-2507-abliterated-GGUF` |

## Qué cambia en MATEO y qué no (1.7.18)

Lo que esta nota ya decía —mismo system prompt, mismas herramientas, mismo
router— era verdad en el chat, pero NO en Developer: «Crear aplicación»
ignoraba el modelo elegido a mano y auto-elegía siempre un coder general,
así que un sin filtro elegido manualmente nunca programaba. En 1.7.18 eso
se corrigió (`core/router.py::modelo_para_developer`): si el usuario ya
eligió un modelo a mano, Developer lo respeta, sea general o sin filtro;
la exclusión de la auto-selección se mantiene intacta (sin elección
manual, nunca se auto-elige un sin filtro). Las herramientas nuevas de
Control de PC se ofrecen igual a todos los modelos, incluido un sin filtro
elegido manualmente, con las mismas reglas de confirmación y prohibidos.

Los hashes completos están en `services/downloader.py`; el instalador compara el
archivo descargado con ellos y lo borra si no coinciden. Para comprobarlo a mano:

```powershell
Get-FileHash "$env:LOCALAPPDATA\MATEO\models\mateo-sin-filtro-7b-q4_k_m.gguf" -Algorithm SHA256
```

## Cómo se instalan

**Desde la interfaz:** Modelos → pestaña **Sin filtro** → «Instalar». La tarjeta
muestra tamaño, RAM mínima y licencia, y la pestaña incluye el aviso 18+.

**Sin abrir la ventana** (útil para preparar un equipo o recuperar una
instalación):

```powershell
python tools/instalar_modelo.py --listar            # solo los sin filtro
python tools/instalar_modelo.py --listar --todos    # catálogo completo
python tools/instalar_modelo.py sin-filtro-7b
```

Escribe en `%LOCALAPPDATA%\MATEO\models`, la misma carpeta que usa la
aplicación, así que el modelo aparece en el selector al terminar. Si se corta la
descarga, al repetir el comando se reanuda desde el `.part`.

## Qué cambia en MATEO y qué no

**No cambia**: el prompt del sistema, las reglas de honestidad («no inventes
rutas ni pruebas»), la confirmación de acciones, las herramientas ni el router.
El modelo recibe exactamente el mismo contexto que cualquier otro.

**Cambia**: el modelo. No va a rechazar por sí solo una petición incómoda y
tampoco va a avisarte de que está improvisando.

## Elección según el equipo

Con una RTX 5060 de 8 GB de VRAM y 32 GB de RAM (el equipo de referencia de esta
entrega):

- **7B** — entra casi entero en VRAM, respuestas rápidas. Es el punto dulce.
- **Qwen3 8B** — algo más capaz con razonamiento, un 10–20 % más lento.
- **14B** — mejor calidad, pero con 8 GB de VRAM una parte va a RAM: espera
  menos de la mitad de tokens por segundo que con el 7B.
- **3B** — solo si el equipo es modesto o quieres respuestas instantáneas.

## Límites y responsabilidad

- Son modelos de 3–14B: pueden escribir cosas falsas con total seguridad. Trata
  la salida como borrador, no como fuente.
- El contenido explícito o violento que generen es responsabilidad de quien lo
  pide y de quien lo difunde. En muchos países la distribución de cierto
  material a menores es delito, con o sin IA de por medio.
- Si preparas una build para un centro educativo o para menores, **no incluyas
  esta pestaña**: borra las entradas `sin-filtro-*` de `MODELS_CATALOG` en
  `services/downloader.py` (o filtra por `kind == 'uncensored'` en
  `catalog_entries()`) y reconstruye la interfaz.
- Si compartes el equipo, borra el modelo desde Modelos → «Modelos instalados»
  cuando termines; ocupa entre 2 y 8,4 GB.

## Cómo se retira

Desde la interfaz: Modelos → «Modelos instalados» → papelera. Desde consola:

```powershell
Remove-Item "$env:LOCALAPPDATA\MATEO\models\mateo-sin-filtro-*.gguf*"
```
