# MATEO Studio RC6

RC6 sustituye los widgets visuales clásicos por una interfaz web local renderizada dentro de Qt WebEngine. El backend continúa siendo Python + llama.cpp y conserva los datos, modelos y protecciones de RC5.

## Diseño

- Interfaz oscura moderna con modo claro opcional.
- Barra lateral compacta, buscador e historial.
- Conversación centrada, pantalla inicial y accesos rápidos.
- Compositor flotante y streaming.
- Markdown y bloques de código con formato.
- Espacios separados para Chat, Developer, Modelos y Ajustes.
- Diseño adaptable para ventanas pequeñas.

## Privacidad y seguridad

- HTML, CSS y JavaScript incluidos localmente; no utiliza CDN.
- El contenido local no puede acceder a direcciones remotas desde Qt WebEngine.
- Comunicación con Python mediante Qt WebChannel.
- Cambios de archivos con validación de rutas, diff, confirmación y respaldo.
- Pruebas ejecutadas con listas de argumentos y `shell=False`.

## Instalación

1. Ejecuta `instalar.bat`.
2. Ejecuta `ejecutar.bat`.
3. Los chats y modelos previos permanecen en `%LOCALAPPDATA%\MATEO`.

## Estado

La capa web se renderizó y revisó visualmente en Chromium a 1440×900. La integración Python pasó validación estática y pruebas del backend. La ventana final de Qt WebEngine todavía debe comprobarse en Windows.
