# Avisos de terceros

MATEO no incluye modelos ni binarios de terceros en su código fuente: los
descarga el usuario desde sus repositorios oficiales. Esta nota recoge qué se
descarga, con qué licencia y qué obligaciones implica si redistribuyes MATEO.

## Componentes incluidos en el código fuente

| Componente | Origen | Licencia |
| --- | --- | --- |
| DejaVu Sans y DejaVu Sans Bold (`assets/fonts/DejaVuSans*.ttf`) | https://dejavu-fonts.github.io/ (copias de las fuentes del sistema) | Bitstream Vera (ver `assets/fonts/LICENSE-DejaVu.txt`): redistribución permitida conservando el aviso de copyright. Se empaquetan para que el PDF exportado cubra Unicode (griego, cirílico, símbolos) sin depender de las fuentes del equipo. fpdf2 incrusta solo los glifos usados, así que el PDF no crece. |
| Orbitron (`assets/fonts/Orbitron.ttf`, también en `ui/web/Orbitron.ttf`) | https://github.com/google/fonts/tree/main/ofl/orbitron | SIL Open Font License 1.1 (ver `assets/fonts/OFL-Orbitron.txt`). Tipografía de títulos/etiquetas del HUD Jarvis (1.7.28), empaquetada local: no se descarga en runtime. |
| Rajdhani Regular/SemiBold/Bold (`assets/fonts/Rajdhani-*.ttf`, subconjunto latino, también en `ui/web/`) | https://github.com/google/fonts/tree/main/ofl/rajdhani | SIL Open Font License 1.1 (ver `assets/fonts/OFL-Rajdhani.txt`). Tipografía de texto del HUD Jarvis y la píldora flotante (1.7.28), empaquetada local. |
| Lucide (`lucide-react` 1.88.0, iconos de la interfaz, compilados dentro de `ui/web/app.js`) | https://lucide.dev | ISC |

### Texto completo de la licencia ISC (Lucide)

La licencia ISC exige que el aviso de copyright y el texto de permiso
aparezcan en todas las copias. Texto íntegro de
`ui/react/node_modules/lucide-react/LICENSE`:

```
ISC License

Copyright (c) 2026 Lucide Icons and Contributors

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```

### Iconos de Lucide derivados de Feather (licencia MIT)

De los 28 iconos de Lucide que usa MATEO, 12 derivan del proyecto Feather:
arrow-up, check, chevron-down, code, download, moon, plus, search, square,
trash-2, upload y x. El archivo `ui/react/node_modules/lucide-react/LICENSE`
incluye para ellos la siguiente atribución, reproducida íntegra:

```
The following Lucide icons are derived from the Feather project:

airplay, alert-circle, alert-octagon, alert-triangle, aperture, arrow-down-circle, arrow-down-left, arrow-down-right, arrow-down, arrow-left-circle, arrow-left, arrow-right-circle, arrow-right, arrow-up-circle, arrow-up-left, arrow-up-right, arrow-up, at-sign, calendar, cast, check, chevron-down, chevron-left, chevron-right, chevron-up, chevrons-down, chevrons-left, chevrons-right, chevrons-up, circle, clipboard, clock, code, columns, command, compass, corner-down-left, corner-down-right, corner-left-down, corner-left-up, corner-right-down, corner-right-up, corner-up-left, corner-up-right, crosshair, database, divide-circle, divide-square, dollar-sign, download, external-link, feather, frown, hash, headphones, help-circle, info, italic, key, layout, life-buoy, link-2, link, loader, lock, log-in, log-out, maximize, meh, minimize, minimize-2, minus-circle, minus-square, minus, monitor, moon, more-horizontal, more-vertical, move, music, navigation-2, navigation, octagon, pause-circle, percent, plus-circle, plus-square, plus, power, radio, rss, search, server, share, shopping-bag, sidebar, smartphone, smile, square, table-2, tablet, target, terminal, trash-2, trash, triangle, tv, type, upload, x-circle, x-octagon, x-square, x, zoom-in, zoom-out

The MIT License (MIT) (for the icons listed above)

Copyright (c) 2013-present Cole Bemis

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Componentes descargados por MATEO

| Componente | Origen | Licencia |
| --- | --- | --- |
| llama.cpp (`llama-server.exe`, `llama-gguf-split.exe` y sus DLL) | https://github.com/ggml-org/llama.cpp | MIT |
| CUDA Runtime (`cudart-*.zip`) | releases de llama.cpp | Sujeto a los términos de NVIDIA |

## Modelos del catálogo

Ninguno se redistribuye: MATEO solo apunta a ellos y los descarga el usuario. Todos son
repositorios públicos sin *gating* y con licencia Apache-2.0 o MIT.

| Modelo | Repositorio | Licencia |
| --- | --- | --- |
| Qwen3 0.6B / 1.7B / 4B / 8B / 14B / 30B-A3B / 32B | `Qwen/Qwen3-*-GGUF` | Apache-2.0 |
| Qwen2.5 Instruct 1.5B / 3B, Qwen2 7B Instruct | `Qwen/Qwen2*-*-GGUF` | Apache-2.0 |
| Qwen2.5 Coder 1.5B / 3B / 7B / 14B | `Qwen/Qwen2.5-Coder-*-GGUF` | Apache-2.0 |
| DeepSeek R1 0528 (destilado de Qwen3 8B) | `unsloth/DeepSeek-R1-0528-Qwen3-8B-GGUF` | MIT |
| DeepSeek R1 Distill Qwen 14B | `unsloth/DeepSeek-R1-Distill-Qwen-14B-GGUF` | Apache-2.0 |
| Mistral Nemo Instruct 2407 | `bartowski/Mistral-Nemo-Instruct-2407-GGUF` | Apache-2.0 |

### Modelos deliberadamente excluidos del catálogo

Se pueden instalar con el buscador de HuggingFace, pero no se recomiendan desde el catálogo
curado por estos motivos:

- **Llama 3.x** (licencia comunitaria de Meta): exige mostrar «Built with Meta Llama» y
  mantiene un límite de 700 millones de usuarios mensuales. Además, el repositorio oficial
  está *gated* y devuelve 401 sin cuenta.
- **Gemma** (Google): términos de uso propios con restricciones de uso aceptable, no una
  licencia de código abierto estándar.
- **GLM y Qwen3-Coder** (repositorios oficiales): *gated*, requieren iniciar sesión.
- **DeepSeek V3/R1 completos**: demasiado grandes para ejecutarse en un equipo de escritorio
  con llama.cpp en un tiempo razonable.

## Dependencias de Python

| Paquete | Licencia |
| --- | --- |
| PySide6 (Qt for Python) | LGPL-3.0 / comercial |
| requests | Apache-2.0 |
| psutil | BSD-3-Clause |
| pypdf | BSD-3-Clause |
| python-docx | MIT |
| openpyxl | MIT |
| pyttsx3 | MPL-2.0 |
| pytest (solo desarrollo) | MIT |
| PyInstaller (solo desarrollo) | GPL-2.0 con excepción para empaquetado |

## Notas para redistribución

- **PySide6 es LGPL-3.0.** Si distribuyes MATEO empaquetado con PyInstaller,
  asegúrate de cumplir la LGPL: no impidas que el usuario sustituya la
  biblioteca y acompaña el aviso de licencia correspondiente.
- **Los pesos de los modelos no son tuyos.** Revisa la licencia concreta del
  modelo antes de redistribuirlo junto a la aplicación. La mayoría de los
  modelos Qwen son Apache-2.0, pero conviene confirmarlo por versión.
- **El runtime CUDA** está sujeto a la licencia de NVIDIA y no puede
  redistribuirse libremente; por eso MATEO lo descarga en el equipo del usuario
  en lugar de incluirlo.
- **PyInstaller** tiene una excepción explícita que permite empaquetar
  programas con cualquier licencia; el ejecutable resultante no queda sujeto a
  la GPL por usarlo.

Este documento es informativo y no constituye asesoramiento legal. Antes de
publicar una release, verifica las licencias vigentes de cada componente.

## God's Eye View (descarga bajo demanda, 1.7.43)

- **God's Eye View** de Bilawal Sidhu (github.com/bilawalsidhu/gods-eye-view),
  licencia MIT. No viene empaquetado en MATEO: se descarga bajo demanda en el
  equipo del usuario, fijado a un commit exacto, solo con su opt-in, permiso
  de internet y confirmación. La marca God's Eye View es de su autor; MATEO
  solo lo integra con atribución. Los datos/capas de terceros que ese proyecto
  consume tienen sus propias licencias (ver su DATA_SOURCES.md).
