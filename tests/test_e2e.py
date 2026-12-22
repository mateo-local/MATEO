"""Prueba de extremo a extremo de la interfaz.

Abre la interfaz real en un navegador, recorre las ocho pantallas y comprueba
tres cosas que ningún test estático puede ver:

· que la aplicación **monta** (un error de JavaScript deja la ventana vacía);
· que no hay **errores ni avisos** en la consola (una `key` repetida o un
  `setState` durante el render no rompen la pantalla, pero se quedan ahí);
· que ningún control se queda **sin nombre accesible** (un botón de icono sin
  `aria-label` se anuncia como «botón» y nada más).

Se omite si no hay Node o si no se han instalado las dependencias del frontend,
que es lo que ocurre al descomprimir el ZIP en limpio.
"""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REACT = ROOT / 'ui' / 'react'
NODE = Path('C:/Users/USER/.workbuddy-ai/binaries/node/versions/22.22.2-6/node.exe')

pytestmark = pytest.mark.skipif(
    not NODE.exists() or not (REACT / 'node_modules' / 'puppeteer-core').exists(),
    reason='hace falta Node y puppeteer-core para abrir la interfaz de verdad',
)


def test_la_interfaz_arranca_limpia_en_todas_las_pantallas():
    pagina = (ROOT / 'ui' / 'web' / 'index.html').resolve().as_uri()
    resultado = subprocess.run(
        [str(NODE), 'tools/consola.js', pagina],
        cwd=REACT, capture_output=True, text=True, timeout=300,
    )
    assert resultado.returncode == 0, (
        'la interfaz tiene problemas en el navegador:\n'
        + (resultado.stderr or resultado.stdout)
    )
