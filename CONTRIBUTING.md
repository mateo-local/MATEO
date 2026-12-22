# Contribuir a MATEO

¡Gracias por tu interés! MATEO es una AI 100% local para Windows: tus cosas
nunca salen de tu PC. Toda contribución debe respetar eso.

## Reglas de oro

1. **Local primero.** Nada de telemetría, cuentas obligatorias ni nube por defecto.
   Lo opcional viene apagado y pide confirmación.
2. **Sin datos inventados.** Requisitos, velocidades y cifras deben medirse o
   derivarse de datos reales del catálogo.
3. **Ortografía y diseño cuidados.** Interfaz en español correcto, tema oscuro
   cálido, sin modo blanco.
4. **Tests antes que promesas.** Todo cambio trae su test.

## Cómo trabajar

```bat
git clone https://github.com/TU-USUARIO/MATEO.git
cd MATEO
instalar.bat
pip install -r requirements-dev.txt
pytest tests/test_17*.py
```

- Backend Python: `core/` y `services/`
- Interfaz React: `ui/react/` (compila a `ui/web/`)
- Capturas de verificación: `capturas-1766/`

## Pull requests

- Un cambio por PR, con descripción clara de qué y por qué.
- Si tocas la interfaz, incluye capturas antes/después.
- Si tocas modelos o requisitos, cita la fuente (Hugging Face, medición real).

## Reportar errores

Abre un *issue* con: versión de MATEO, modelo usado, RAM/GPU, pasos para
reproducir y captura si aplica. Nunca pegues claves ni datos personales.
