# Lista para publicación

## Antes de empaquetar

- [ ] Confirmar que `VERSION`, `core/version.py` y `installer/MATEO.iss` declaran la misma versión. `tests/test_version.py` lo comprueba, así que basta con pasar la suite.
- [ ] Ejecutar la suite completa: `.venv\Scripts\python.exe -m pytest -q` (324 pruebas).
- [ ] Ejecutar las pruebas de integración con el motor real: `set MATEO_ENGINE_TESTS=1` y luego
      `pytest tests/test_integration_engine.py -q`. Arrancan llama-server de verdad y comprueban
      que el modelo llama a las herramientas y usa el resultado. Tardan poco pero necesitan motor
      y modelo instalados.
- [ ] **Verificar el catálogo contra HuggingFace**: `set MATEO_NETWORK_TESTS=1` y luego `pytest tests/test_downloader.py tests/test_huggingface.py -q`. Comprueba que cada URL responde 200 con el tamaño declarado. Es la prueba que evita publicar un catálogo con un nombre de archivo que ya no existe — el fallo que ya ocurrió una vez con `balanced-coder`.
- [ ] Ejecutar la comprobación del renderizador: `node tests\markdown_check.js .`
- [ ] Confirmar que `installer/MATEO.iss` y `VERSION` siguen coincidiendo (lo comprueba la suite).
- [ ] Confirmar que `installer/MATEO.iss` y `VERSION` siguen coincidiendo (lo comprueba la suite).
- [ ] Ejecutar el autodiagnóstico: `.venv\Scripts\python.exe main.py --selftest`.
- [ ] Comprobar que `models\` y `runtime\` solo contienen su `README.txt` (el script de compilación avisa si no es así).
- [ ] Revisar si alguna entrada del catálogo ha quedado obsoleta o si han aparecido modelos nuevos que merezca la pena destacar.

## Licencias y legal

- [ ] Revisar licencias de todos los modelos y dependencias (`THIRD_PARTY_NOTICES.md`).
- [ ] Verificar que PySide6 (LGPL-3.0) se distribuye cumpliendo la LGPL.
- [ ] Confirmar la licencia concreta de cada modelo del catálogo antes de redistribuirlo.
- [ ] Elegir marca, titular y política comercial.
- [ ] Completar política de privacidad, términos y canal de soporte.

## Pruebas en equipos reales

- [ ] Probar instalación en Windows 10 y 11 limpios.
- [ ] Probar equipos sin GPU, con NVIDIA y diferentes cantidades de RAM.
- [ ] Probar un equipo con 8 GB de RAM o menos (perfil Básico).
- [ ] Probar una descarga interrumpida a propósito (desconectar la red a mitad) y confirmar que reanuda.
- [ ] Probar un `settings.json` corrupto y confirmar que la aplicación arranca igualmente.
- [ ] Probar un chat largo (más de 50 mensajes) y comprobar que el desplazamiento no salta al escribir.
- [ ] Probar el modo Developer de principio a fin: plan, cambios, diff, aplicar y deshacer.
- [ ] Probar el conocimiento local con un PDF grande y comprobar que las respuestas citan el archivo.
- [ ] Probar la terminal restringida con un comando no permitido y confirmar el bloqueo.
- [ ] Probar la voz en un equipo sin voces SAPI5 instaladas.
- [ ] Probar la descarga de un modelo grande del catálogo (14B o superior) de principio a fin.
- [ ] Probar el buscador de HuggingFace con varios términos y confirmar que los tamaños mostrados coinciden con los reales.
- [ ] Probar la instalación de un modelo con licencia distinta (Llama o Gemma) desde el buscador y confirmar que el aviso de licencia se muestra.
- [ ] Probar el aviso de espacio en disco insuficiente.
- [ ] Probar el aviso de RAM insuficiente en un equipo con poca memoria.
- [ ] Probar el tool calling con cada modelo del catálogo y anotar cuáles lo hacen bien. Los
      modelos pequeños (1.5B, 3B) son irregulares llamando a herramientas; conviene saberlo para
      documentarlo.
- [ ] Probar la API local desde otra aplicación (VS Code, un script, curl) y confirmar que
      responde en el puerto configurado.
- [ ] Confirmar que la API NO queda escuchando cuando está desactivada en Ajustes.
- [ ] Revisar el contraste del tema claro y del oscuro en un proyector real, no solo en pantalla.
- [ ] Comprobar que la interfaz no anima nada con `prefers-reduced-motion` activado.
- [ ] Probar el tool calling con cada modelo del catálogo y anotar cuáles lo hacen bien. Los
      modelos pequeños (1.5B, 3B) son irregulares llamando a herramientas; conviene saberlo para
      documentarlo.
- [ ] Probar la API local desde otra aplicación (VS Code, un script, curl) y confirmar que
      responde en el puerto configurado.
- [ ] Confirmar que la API NO queda escuchando cuando está desactivada en Ajustes.
- [ ] Revisar el contraste del tema claro y del oscuro en un proyector real, no solo en pantalla.
- [ ] Comprobar que la interfaz no anima nada con `prefers-reduced-motion` activado.

## Seguridad

- [ ] Ejecutar auditoría de seguridad independiente.
- [ ] Revisar el archivo de auditoría (`%LOCALAPPDATA%\MATEO\data\audit.jsonl`) y confirmar que registra lo esperado.
- [ ] Revisar la allowlist de `core/security.py` y confirmar que no incluye nada que escriba o salga del proyecto.
- [ ] Revisar las rutas de escritura de `core/project_tools.py` (bloqueo de `..` y de rutas absolutas).
- [ ] Publicar hashes SHA-256 de cada versión.

## Integridad de las descargas

- [ ] Contrastar a mano los `.sha256` que genera el instalador junto a cada modelo y al runtime contra el hash publicado en HuggingFace/GitHub.
- [ ] Rellenar la clave `sha256` de cada entrada de `MODELS_CATALOG` en `services/downloader.py` con los hashes verificados. El mecanismo ya existe y aborta la instalación si no coinciden; hasta que se rellene, los hashes solo se registran para trazabilidad.

## Distribución

- [ ] Firmar ejecutables e instalador con certificado propio.
- [ ] Crear proceso de actualizaciones firmadas.
- [ ] Realizar beta cerrada antes del lanzamiento público.
- [ ] Preparar notas de versión para el usuario final.
