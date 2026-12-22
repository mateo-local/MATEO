# MATEO Studio RC5

RC5 reemplaza la interfaz principal de CustomTkinter por una experiencia moderna construida con PySide6/Qt, conservando el backend local, los chats, los modelos y el flujo seguro de Developer de RC4.

## Diseño

- Barra lateral compacta con historial, búsqueda y navegación.
- Conversación centrada y composición flotante.
- Respuestas renderizadas como Markdown, incluidos bloques de código.
- Botón para copiar respuestas.
- Navegación reducida a Chat, Developer, Modelos y Ajustes.
- Tipografía Segoe UI Variable, superficies neutras y espaciado amplio.

## Funciones

- Motor llama.cpp local.
- Modelo General y MATEO Coder.
- Selección automática del modelo Coder en preguntas de programación.
- Streaming UTF-8.
- Historial compatible con RC3 y RC4.
- Análisis de proyectos, planes, cambios multiarhivo, diff, confirmación y restauración.
- Pruebas pytest o npm con confirmación y `shell=False`.

## Instalación

1. Ejecuta `instalar.bat` para instalar PySide6 y las demás dependencias.
2. Ejecuta `ejecutar.bat`.
3. Los datos y modelos existentes de RC4 permanecen en `%LOCALAPPDATA%\MATEO`.

## Estado

Esta es una versión candidata. La estructura, sintaxis y seguridad se validaron automáticamente, pero la presentación debe revisarse visualmente en Windows. No es una copia de otra marca: utiliza una identidad propia inspirada en interfaces de conversación modernas.
