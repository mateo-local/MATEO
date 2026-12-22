# Qué falta para publicar MATEO

Este documento separa tres cosas que suelen mezclarse: **lo que ya está hecho**,
**lo que solo puedes hacer tú** y **lo que yo podría seguir haciendo**. Está
ordenado por lo que bloquea a lo que no.

---

## 1. Lo que bloquea de verdad (y no es código)

### La licencia del código

**Sin licencia, legalmente nadie puede usar MATEO.** Ni siquiera copiarlo. Es lo
primero que hay que decidir y cuesta cinco minutos.

| Si quieres… | Licencia | Qué implica |
| --- | --- | --- |
| Que cualquiera lo use y lo mejore | MIT o Apache-2.0 | Cualquiera puede venderlo. Es lo habitual en proyectos abiertos. |
| Que se pueda usar pero no cerrar | GPL-3.0 | Quien lo modifique tiene que publicar sus cambios. |
| Mantener el control | Propietaria | Hay que escribirla; sin abogado, mejor no improvisar. |

Ojo con un detalle que ya está resuelto pero conviene saber: MATEO **no incluye
modelos ni binarios de terceros**, los descarga el usuario. Eso te evita tener que
redistribuir bajo la licencia de Qwen o de llama.cpp. Está explicado en
`THIRD_PARTY_NOTICES.md`.

### La política de privacidad

Si distribuyes software en España o la UE, es obligatoria (RGPD y LOPDGDD). La
paradoja es que MATEO es el caso fácil: **no recoge nada**. No hay cuentas, no hay
telemetría, no hay servidores. La política puede ser corta y honesta:

> MATEO no recoge, transmite ni almacena ningún dato personal. Todo se ejecuta en
> tu ordenador. Las descargas se hacen directamente desde HuggingFace y GitHub;
> esas conexiones están sujetas a sus propias políticas.

Eso hay que publicarlo, no solo saberlo.

### El certificado de firma de código

Cuesta entre **100 y 400 € al año**. Sin él, Windows muestra *«editor desconocido»*
al instalar y muchos usuarios abandonan ahí. No hay forma de evitarlo: desde 2023
los certificados exigen validación de identidad, y para empresas, constituirse como
tal. Es el gasto real de publicar software en Windows.

### Probar con desconocidos

**Esto es lo más importante de toda la lista.** He construido la bienvenida para
que nadie se pierda, pero no he visto a una persona real usarla. Antes de publicar
nada:

1. Busca **tres personas que no sepan nada del proyecto**.
2. Dales el zip y no les expliques nada.
3. **Cállate y mira.** No les ayudes aunque se atasquen.
4. Apunta dónde se han quedado parados.

Lo que se atasque en los primeros dos minutos es lo que hay que arreglar. Es
incómodo de hacer y vale más que cualquier función nueva.

---

## 2. Lo que ya está resuelto

No hace falta que te preocupes por esto:

| Aspecto | Estado |
| --- | --- |
| Licencias de terceros | Documentadas en `THIRD_PARTY_NOTICES.md`. Solo se descargan, no se redistribuyen. |
| Versión coherente | `VERSION`, el código y el instalador coinciden; una prueba lo impide. |
| Diagnóstico de fallos | Registro de trazas + informe exportable sin datos personales. |
| Primer arranque | Bienvenida que explica, detecta el equipo e instala. |
| Integridad de descargas | Firma GGUF validada; SHA-256 registrado y comparado si el catálogo declara hash. |
| Checklist de publicación | `PUBLIC_RELEASE_CHECKLIST.md`, ordenado por fases. |
| Pruebas | 324 automáticas + 4 contra el motor real. |

---

## 3. Lo que yo podría seguir haciendo

Ordenado por lo que más aportaría, no por lo que es más divertido de programar.

### Alta prioridad

**Búsqueda semántica.** Hoy el conocimiento local usa FTS5, que busca palabras
exactas: si preguntas por «el coche» no encuentra un documento que diga
«automóvil». Es la carencia que más se nota al usarlo de verdad. Necesita un
modelo de embeddings (uno pequeño, unos 100 MB) y un almacén vectorial. Es el
trabajo más grande de la lista y el que más cambia la experiencia.

**Que la respuesta llegue mientras se genera.** En un modelo pequeño la
generación va lenta y hoy el texto aparece a tirones. Con frases más cortas y
`repeat_penalty` bien ajustado se nota bastante.

### Prioridad media

**Generar archivos, no solo leerlos.** MATEO ya lee PDF, Word y Excel, y ya lleva
`openpyxl` y `python-docx` instalados. Producir un informe en Word o una hoja de
cálculo es un salto natural y reutiliza lo que ya hay.

**Autoactualización.** Sin ella, cada versión nueva obliga al usuario a
descomprimir un zip a mano. Para un público no técnico, eso solo ya es un
bloqueante.

**Voz de entrada.** Ahora solo lee en voz alta. Escuchar requiere un modelo de
reconocimiento (whisper.cpp) y otro par de cientos de MB.

### Prioridad baja (pero cambia el alcance)

**Inglés.** Toda la interfaz está en español. Traducirla multiplica el público
potencial, pero es trabajo mecánico y aburrido: hay que tocar cientos de cadenas
en el HTML, el JavaScript y los prompts.

**macOS y Linux.** MATEO es Windows-only por el motor y por las rutas. Portarlo es
un proyecto aparte, no una tarde.

---

## 4. El orden que yo seguiría

1. **Decide la licencia.** Cinco minutos. Desbloquea todo lo demás.
2. **Prueba con tres desconocidos.** Sin explicarles nada. Arregla lo que se atasque.
3. **Escribe la política de privacidad.** Corta, honesta y publicada.
4. **Beta cerrada con 10-20 personas.** Con el informe de diagnóstico ya pueden
   contarte qué falla.
5. **Búsqueda semántica.** Es la mejora que más se nota al usarlo a diario.
6. **Certificado de firma.** Cuando ya haya gente usándolo y sepas que merece la pena.
7. **Publicación.**

Los pasos 1 a 4 no dependen de mí y son los que de verdad deciden si sale bien.
Los pasos 5 y 6 sí puedo hacerlos.

---

## 5. Una advertencia sobre «la mejor IA»

MATEO corre un modelo de 7 a 14 mil millones de parámetros en tu ordenador. **No
va a ser la IA más lista.** Un modelo frontera en la nube tiene cientos de veces
más capacidad y siempre la tendrá. Si el objetivo es ganar en inteligencia, es una
carrera que no se puede ganar desde un portátil.

Lo que sí se puede ganar, y nadie más puede copiar sin dejar de ser quien es:

- **Tus datos no salen de tu equipo.** No es una promesa de marketing: es que no
  hay a dónde enviarlos.
- **Funciona sin internet, sin cuenta y sin pagar.**
- **No hay modelo que caduque ni servicio que cierre.** Si mañana Anthropic o
  OpenAI cambian sus precios o sus condiciones, a MATEO le da igual.
- **Se puede auditar.** El código está ahí y hay 324 pruebas que dicen qué hace.

Ese es el terreno donde MATEO puede ser el mejor. No compitiendo en listura,
compitiendo en control.
