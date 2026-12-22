"""Avisos de licencia de los iconos (MATEO 1.7.9).

`lucide-react` trae en su LICENSE dos partes: (1) la licencia ISC de
Lucide y (2) una sección de iconos derivados del proyecto Feather con la
licencia MIT (Copyright (c) 2013-present Cole Bemis). La 1.7.7 añadió
solo la parte ISC; la parte Feather faltaba aunque 12 de los 28 iconos
que usa MATEO derivan de Feather. Este test ata la atribución completa:
si mañana se importa otro icono derivado de Feather, el test exige que
su nombre esté en el archivo de avisos.

Nota: la comparación del bloque ISC se hace con palabras normalizadas,
NO byte a byte: el LICENSE original envuelve los párrafos en líneas
largas y el aviso los reenvuelve a ~80 columnas. Las palabras son las
mismas; los saltos de línea, no. La sección Feather sí se compara
verbatim, porque se copió tal cual del LICENSE — desde la 1.7.10
incluido el salto de línea final (antes el regex lo excluía y el
original se limpiaba con rstrip, así que solo era identidad de
contenido, no de bytes finales) y desde la 1.7.11 con lectura
binaria (read_bytes en ambos archivos: read_text normaliza CRLF
a LF y eso impedía afirmar identidad binaria de verdad).
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AVISOS = ROOT / 'THIRD_PARTY_NOTICES.md'
ICONO = ROOT / 'ui' / 'react' / 'src' / 'components' / 'Icon.jsx'
LICENCIA = ROOT / 'ui' / 'react' / 'node_modules' / 'lucide-react' / 'LICENSE'

# Iconos que usa MATEO y que la LICENSE marca como derivados de Feather
# (nombres en kebab-case, como aparecen en la lista de Feather).
ESPERADOS_FEATHER = [
    'arrow-up', 'check', 'chevron-down', 'code', 'download', 'moon',
    'plus', 'search', 'square', 'trash-2', 'upload', 'x',
]


def _kebab(pascal):
    """PascalCase de lucide-react a kebab-case de la lista Feather."""
    s = re.sub(r'(.)([A-Z][a-z]+)', r'\1-\2', pascal)
    s = re.sub(r'([a-z0-9])([A-Z])', r'\1-\2', s)
    s = re.sub(r'([a-zA-Z])(\d)', r'\1-\2', s)  # Trash2 -> trash-2
    return s.lower()


def _importados():
    texto = ICONO.read_text(encoding='utf-8')
    bloque = re.search(r"import\s*\{([^}]+)\}\s*from\s*'lucide-react'",
                       texto).group(1)
    return [n.strip() for n in bloque.split(',') if n.strip()]


def _lista_feather(licencia):
    parte = licencia.split('derived from the Feather project:')[1]
    parte = parte.split('The MIT License')[0]
    return {x.strip() for x in parte.replace('\n', ',').split(',') if x.strip()}


@pytest.fixture()
def licencia():
    if not LICENCIA.exists():
        pytest.skip('LICENSE de lucide-react no presente (no va en el ZIP)')
    return LICENCIA.read_text(encoding='utf-8')


def test_aviso_isc_completo():
    avisos = AVISOS.read_text(encoding='utf-8')
    assert 'Copyright (c) 2026 Lucide Icons and Contributors' in avisos
    assert 'Permission to use, copy, modify, and/or distribute' in avisos


def test_atribucion_feather_completa():
    avisos = AVISOS.read_text(encoding='utf-8')
    assert 'The following Lucide icons are derived from the Feather project:' in avisos
    assert 'Copyright (c) 2013-present Cole Bemis' in avisos
    assert 'Permission is hereby granted, free of charge, to any person obtaining a copy' in avisos
    assert 'De los 28 iconos de Lucide que usa MATEO, 12 derivan del proyecto Feather:' in avisos
    for nombre in ESPERADOS_FEATHER:
        assert nombre in avisos, f'icono derivado de Feather sin atribuir: {nombre}'


def test_los_iconos_feather_en_uso_son_los_declarados(licencia):
    """La lista de 12 no se inventa: sale de cruzar los imports de Icon.jsx
    con la lista Feather del LICENSE."""
    usados = {_kebab(n) for n in _importados()}
    derivados = usados & _lista_feather(licencia)
    assert sorted(derivados) == sorted(ESPERADOS_FEATHER), (
        f'cambió el conjunto de iconos derivados de Feather en uso: {sorted(derivados)}'
    )


def test_bloque_isc_igual_al_license_normalizado(licencia):
    """El bloque ISC del aviso contiene las mismas palabras que la parte
    ISC del LICENSE (comparación normalizada: el salto de línea difiere)."""
    avisos = AVISOS.read_text(encoding='utf-8')
    m = re.search(
        r'### Texto completo de la licencia ISC \(Lucide\)\n.*?```\n(.*?)```',
        avisos, re.S)
    assert m, 'falta el bloque ISC en THIRD_PARTY_NOTICES.md'
    bloque = m.group(1)
    parte_isc = licencia.split('The following Lucide icons are derived')[0]
    # El LICENSE separa sus dos partes con una línea `---`: no forma parte
    # de la licencia ISC y el aviso no la reproduce.
    parte_isc = re.sub(r'\n---\s*$', '', parte_isc)
    normalizar = lambda s: ' '.join(s.split())
    assert normalizar(bloque) == normalizar(parte_isc), (
        'el bloque ISC del aviso difiere del LICENSE original'
    )


def test_seccion_feather_verbatim(licencia):
    """La sección Feather del aviso es byte a byte la del LICENSE.

    Lectura binaria (1.7.11): read_text() normaliza los finales de
    línea (CRLF -> LF), así que la comparación de la 1.7.10 era de
    texto exacto tras normalizar, no de bytes. Aquí se leen ambos
    archivos con read_bytes() y se comparan los bytes tal cual.
    El fixture `licencia` solo garantiza que el LICENSE existe (si
    no, la prueba se omite); la comparación usa bytes, no el texto
    del fixture."""
    avisos = AVISOS.read_bytes()
    m = re.search(
        rb'```\n(The following Lucide icons are derived.*?\n)```',
        avisos, re.S)
    assert m, 'falta la sección Feather en THIRD_PARTY_NOTICES.md'
    bloque = m.group(1)
    assert bloque.endswith(b'\n'), (
        'la sección Feather debe terminar con un salto de línea'
    )
    original_bytes = LICENCIA.read_bytes()
    original = original_bytes[original_bytes.find(
        b'The following Lucide icons are derived from the Feather project:'):]
    assert bloque == original, (
        'la sección Feather difiere del LICENSE original (byte a byte)'
    )
