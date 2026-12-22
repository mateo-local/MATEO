# Seguridad

MATEO corre 100% en tu PC: sin cuentas, sin telemetría y sin servidores.
La API local escucha solo en `127.0.0.1` y viene apagada por defecto.
Las funciones con red (descarga de modelos, buscador, God's Eye, Home
Assistant por LAN) son opcionales y piden tu confirmación.

## Reportar una vulnerabilidad

Si encuentras un problema de seguridad, **no abras un issue público**.
Repórtalo de forma privada al mantenedor mediante la pestaña
**Security → Report a vulnerability** de este repositorio en GitHub.

Incluye: versión afectada, pasos para reproducir e impacto estimado.
Nunca incluyas claves, contraseñas ni datos personales en el reporte.

## Alcance

- Ejecución de código no autorizada, escape del sandbox de herramientas,
  exposición de datos locales o de la API local fuera de `127.0.0.1`.
- Los modelos sin filtro son una función intencional con aviso 18+,
  no una vulnerabilidad.
