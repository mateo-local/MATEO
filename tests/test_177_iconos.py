"""Iconos de la interfaz (MATEO 1.7.7).

Los iconos salen de la biblioteca Lucide (`lucide-react`), no de trazos
SVG escritos a mano. Este test ata dos cosas:

1. `Icon.jsx` importa de `lucide-react` (si alguien vuelve a dibujar un
   icono a mano, el test lo caza).
2. Cada nombre de icono que usa la interfaz —en JSX (`<Icon name="…">`
   y `<Icon name={…}>`) y en datos (`icono: '…'`)— existe en el mapa
   `ICONOS`. Un nombre que no existe renderiza `null` en silencio: el
   botón queda sin icono y nadie se entera hasta ver la pantalla.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'ui' / 'react' / 'src'
ICONO = SRC / 'components' / 'Icon.jsx'


def _nombres_en_uso():
    """Todos los nombres de icono referenciados en la interfaz."""
    usados = set()
    for ruta in list(SRC.rglob('*.jsx')) + list(SRC.rglob('*.js')):
        texto = ruta.read_text(encoding='utf-8')
        usados.update(re.findall(r'<Icon\s+name="([a-z]+)"', texto))
        usados.update(re.findall(r"icono:\s*'([a-z]+)'", texto))
        # Expresiones dinámicas (`name={tema === 'dark' ? 'moon' : 'sun'}`):
        # solo las ramas del ternario son nombres de icono; el resto de
        # literales ('dark', 'error'…) son condiciones y no cuentan.
        for expr in re.findall(r'<Icon\s+name=\{([^}]+)\}', texto):
            for a, b in re.findall(r"\?\s*'([a-z]+)'\s*:\s*'([a-z]+)'", expr):
                usados.update((a, b))
    return usados


def _nombres_en_mapa():
    texto = ICONO.read_text(encoding='utf-8')
    bloque = re.search(r'const ICONOS = \{(.*?)\n\};', texto, re.S).group(1)
    return set(re.findall(r'^\s*([a-z]+):', bloque, re.M))


def test_iconos_vienen_de_lucide():
    texto = ICONO.read_text(encoding='utf-8')
    assert "from 'lucide-react'" in texto
    assert 'const TRAZOS' not in texto, 'vuelven los trazos dibujados a mano'
    assert '<path d={' not in texto


def test_todos_los_iconos_usados_existen_en_el_mapa():
    usados = _nombres_en_uso()
    assert usados, 'no se encontró ningún uso de <Icon>: ¿cambió la API?'
    mapa = _nombres_en_mapa()
    faltan = sorted(usados - mapa)
    assert faltan == [], f'iconos usados pero no definidos: {faltan}'


def test_el_mapa_no_tiene_iconos_muertos():
    """Un icono definido y sin uso es peso muerto en el bundle: si sobra,
    se quita del mapa (o se usa)."""
    usados = _nombres_en_uso()
    mapa = _nombres_en_mapa()
    sobran = sorted(mapa - usados)
    assert sobran == [], f'iconos definidos pero sin uso: {sobran}'
