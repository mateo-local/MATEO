# Política de privacidad de MATEO

## Resumen

MATEO funciona localmente en el ordenador del usuario. La aplicación no crea
cuentas, no incluye telemetría y no envía conversaciones, documentos, memorias,
tareas ni proyectos a servidores de MATEO.

## Datos locales

MATEO puede guardar en el equipo:

- conversaciones y mensajes;
- memorias y tareas creadas por el usuario;
- documentos indexados y el índice local;
- configuraciones, copias de seguridad y registros técnicos;
- modelos y archivos del runtime descargados por el usuario.

Estos datos se almacenan en la carpeta local de datos de MATEO y pueden
eliminarse manualmente desde el sistema operativo.

## Conexiones de red

Internet solo se utiliza cuando el usuario solicita descargar el runtime, un
modelo o consultar el buscador de Hugging Face. Esas conexiones van
directamente al proveedor correspondiente y están sujetas a sus propias
políticas.

La API local compatible con OpenAI está desactivada por defecto y, cuando se
activa, escucha únicamente en `127.0.0.1`. El usuario puede protegerla con una
API key.

## Responsabilidad del usuario

El usuario debe revisar las licencias de los modelos que instale y no debe
introducir secretos en proyectos o documentos que vaya a compartir.