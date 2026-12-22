# MATEO Developer RC4

Versión candidata enfocada en programación local y privada para Windows.

## Novedades

- Instalación guiada de Qwen2.5-Coder-7B-Instruct Q5_K_M desde el repositorio oficial de Qwen.
- Enrutamiento automático: las consultas de programación usan el modelo Coder cuando está instalado.
- Nueva pestaña **Developer** para abrir y analizar repositorios.
- Recuperación de archivos relevantes según la tarea.
- Generación de planes técnicos y cambios multiarhivo en JSON estricto.
- Vista previa unificada antes de escribir.
- Confirmación obligatoria y punto de restauración antes de aplicar cambios.
- Escritura atómica y bloqueo de rutas absolutas o con `..`.
- Detección y ejecución confirmada de pytest o npm test con `shell=False`.
- Preserva chats, modelos y configuración en `%LOCALAPPDATA%\MATEO`.

## Primer uso

1. Ejecuta `instalar.bat` y después `ejecutar.bat`.
2. Abre **Modelos** y pulsa **Instalar Coder**.
3. Abre **Developer**, selecciona la carpeta de un proyecto y describe la tarea.
4. Usa **Crear plan** antes de **Generar cambios**.
5. Revisa **Ver diff**. Solo después pulsa **Aplicar**.
6. Ejecuta las pruebas desde el botón correspondiente.

## Seguridad

El modelo nunca aplica cambios directamente. La aplicación valida rutas, muestra diferencias, solicita confirmación y conserva una copia de los archivos existentes. Aun así, RC4 es una versión candidata: usa control de versiones y revisa cada diff antes de aplicar.

## Límites

La interfaz no se probó visualmente en Windows dentro del entorno de construcción. El instalador del modelo requiere internet durante la descarga y espacio libre suficiente. Los resultados del modelo pueden contener errores y siempre deben revisarse.
