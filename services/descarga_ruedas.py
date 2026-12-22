"""Descarga bajo demanda de ruedas (wheels) fijadas con SHA-256 (1.7.30).

El portable de MATEO es un ejecutable PyInstaller: no hay `pip` ni un
Python del sistema al que pedirle paquetes. Para las funciones
opcionales pesadas (gestos con MediaPipe/OpenCV, cifrado con
`cryptography` si no vino empaquetado) la vía real es descargar las
ruedas oficiales de PyPI —versión fijada y SHA-256 fijado, comprobado
contra el JSON de PyPI al publicar esta versión—, verificar el hash
ANTES de descomprimir nada y extraerlas en una carpeta de datos de
Mateo (`DATA/<nombre>-libs`), que se añade a `sys.path`.

Reglas:
· Nada se descarga solo: quien llama pide confirmación antes y enseña
  tamaño y origen.
· Si el hash no coincide, la rueda se borra y no se instala nada.
· La extracción rechaza rutas que salgan de la carpeta destino
  (zip-slip) y enlaces simbólicos dentro de la rueda.
· Las ruedas son para CPython 3.12 Windows x64 (el Python del
  portable). En otro Python/plataforma se dice tal cual y no se
  descarga nada que no vaya a cargar.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path

# (paquete, versión, archivo, bytes, sha256, url) — PyPI, verificado
# el 2026-12-17 contra https://pypi.org/pypi/<paquete>/<versión>/json.
# Gestos: conjunto MÍNIMO probado importando `mediapipe.solutions.hands`
# en un venv limpio (sin jax/jaxlib/sentencepiece/sounddevice ni
# opencv-contrib, que MediaPipe declara pero `solutions.hands` no
# importa; matplotlib sí hace falta porque `drawing_utils` lo importa
# al cargar `solutions`, aunque MATEO no dibuje nada).
RUEDAS_GESTOS = (
    ('mediapipe', '0.10.21',
     'mediapipe-0.10.21-cp312-cp312-win_amd64.whl', 50967082,
     'd07b5e69308411161286ea4e48be2ea3e9ab62745143fcb0cb4acced0517e341',
     'https://files.pythonhosted.org/packages/b7/79/b77808f8195f229ef0c15875540dfdd36724748a4b3de53d993f23336839/mediapipe-0.10.21-cp312-cp312-win_amd64.whl'),
    ('opencv-python-headless', '4.10.0.84',
     'opencv_python_headless-4.10.0.84-cp37-abi3-win_amd64.whl', 38754031,
     'afcf28bd1209dd58810d33defb622b325d3cbe49dcd7a43a902982c33e5fad05',
     'https://files.pythonhosted.org/packages/26/d0/22f68eb23eea053a31655960f133c0be9726c6a881547e6e9e7e2a946c4f/opencv_python_headless-4.10.0.84-cp37-abi3-win_amd64.whl'),
    ('numpy', '1.26.4',
     'numpy-1.26.4-cp312-cp312-win_amd64.whl', 15517754,
     '08beddf13648eb95f8d867350f6a018a4be2e5ad54c8d8caed89ebca558b2818',
     'https://files.pythonhosted.org/packages/16/2e/86f24451c2d530c88daf997cb8d6ac622c1d40d19f5a031ed68a4b73a374/numpy-1.26.4-cp312-cp312-win_amd64.whl'),
    ('matplotlib', '3.11.2',
     'matplotlib-3.11.2-cp312-cp312-win_amd64.whl', 9349409,
     'c5c1c68ee401fc98271263410f0e5ce88285abacf7627132914e8adf3d70ff43',
     'https://files.pythonhosted.org/packages/04/93/0d239bde12b308262265c2d98909b2f0ecad2b5deeae96241642e822e9c7/matplotlib-3.11.2-cp312-cp312-win_amd64.whl'),
    ('pillow', '13.0.0',
     'pillow-13.0.0-cp312-cp312-win_amd64.whl', 7272166,
     'ff3fe9eb621fbb9db4c4be33ab946f6bac5f98ab50ca8d3260503653656c961b',
     'https://files.pythonhosted.org/packages/ff/cd/73a79ecdc822076002eb24b5e1e4a530b0bb5310fcb6d239abbec877110b/pillow-13.0.0-cp312-cp312-win_amd64.whl'),
    ('fonttools', '4.69.1',
     'fonttools-4.69.1-cp312-cp312-win_amd64.whl', 2969315,
     'fc373eed76df520e33cdc37709f0e86c2b519a54faa0e84e7d9f772ce88d063a',
     'https://files.pythonhosted.org/packages/37/a4/c64ac8a6259a43b00e1690898d25df897cc6ccdd61b3336c49048ed7e5bc/fonttools-4.69.1-cp312-cp312-win_amd64.whl'),
    ('protobuf', '4.25.9',
     'protobuf-4.25.9-cp310-abi3-win_amd64.whl', 413900,
     '3683c05154252206f7cb2d371626514b3708199d9bcf683b503dabf3a2e38e06',
     'https://files.pythonhosted.org/packages/f3/16/42a5c7f1001783d2b5bfcecde10127f09010f78982c86ae409122ce3ece6/protobuf-4.25.9-cp310-abi3-win_amd64.whl'),
    ('contourpy', '1.4.0',
     'contourpy-1.4.0-cp312-cp312-win_amd64.whl', 234083,
     '6e697d94e69f499ff6bebb899cae97a58d5d14f0e1fe9568b43a0248d2f9af8c',
     'https://files.pythonhosted.org/packages/50/a9/dab08786bb4d77ef9a046b3c1be923be4e73c5d07d91f5a54e8ea9b09e41/contourpy-1.4.0-cp312-cp312-win_amd64.whl'),
    ('absl-py', '2.5.1', 'absl_py-2.5.1-py3-none-any.whl', 137673,
     '721200f2f0e9960f2ca9dc3a2a706b201f5f75d812c158f059cbbe29eeafbdb8',
     'https://files.pythonhosted.org/packages/b3/7d/01e62f59e4166af1be6238d9f2b7f3453630c51b8044b412d05b5606532a/absl_py-2.5.1-py3-none-any.whl'),
    ('packaging', '26.4', 'packaging-26.4-py3-none-any.whl', 140049,
     '81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2',
     'https://files.pythonhosted.org/packages/ba/7b/5504f91c9c2733f693d7759e50ede5d27119d4da7e5836c46d3b5ff81d56/packaging-26.4-py3-none-any.whl'),
    ('pyparsing', '3.3.4', 'pyparsing-3.3.4-py3-none-any.whl', 124815,
     '908d480b884e4c8418067f47abf4c4a90ac920b2b4e9436d6ca18080337b2dac',
     'https://files.pythonhosted.org/packages/ec/8b/ce4d6756098c77d74e9a6d7c9c3f705d72c66f9e05f4af7a0305c6a2dbb3/pyparsing-3.3.4-py3-none-any.whl'),
    ('python-dateutil', '4.0.0',
     'python_dateutil-4.0.0-py3-none-any.whl', 92853,
     'a5e246f79eb80475e691bf93862cead98decd8a498cf53ba0516fcdc0f50dc1c',
     'https://files.pythonhosted.org/packages/2f/a9/52b89563d154433d79b51ed1eb4842bf7334cb2696891a7fe135618853d7/python_dateutil-4.0.0-py3-none-any.whl'),
    ('kiwisolver', '1.5.1',
     'kiwisolver-1.5.1-cp312-cp312-win_amd64.whl', 70748,
     '06a6917674de9e0fe3f66f5430787f59a9f2ddb64af9b714eaec547e29ef5c19',
     'https://files.pythonhosted.org/packages/6e/7c/7b210498f9f92e1cd7855f260fa69ef056881087b199ee20c208f0e4189a/kiwisolver-1.5.1-cp312-cp312-win_amd64.whl'),
    ('attrs', '26.1.0', 'attrs-26.1.0-py3-none-any.whl', 67548,
     'c647aa4a12dfbad9333ca4e71fe62ddc36f4e63b2d260a37a8b83d2f043ac309',
     'https://files.pythonhosted.org/packages/64/b4/17d4b0b2a2dc85a6df63d1157e028ed19f90d4cd97c36717afef2bc2f395/attrs-26.1.0-py3-none-any.whl'),
    ('flatbuffers', '26.12.11',
     'flatbuffers-26.12.11-py3-none-any.whl', 30962,
     'd66fbef33012bcb895eed8254f91ced8c3d5ef4ed6019ae3fe96195edd53e6b3',
     'https://files.pythonhosted.org/packages/e6/7f/bcc7654037a71c703a330be75a85a76b0b548c8d0edbfe092a662d268724/flatbuffers-26.12.11-py3-none-any.whl'),
    ('cycler', '0.12.1', 'cycler-0.12.1-py3-none-any.whl', 8321,
     '85cef7cff222d8644161529808465972e51340599459b8ac3ccbac5a854e0d30',
     'https://files.pythonhosted.org/packages/e7/05/c19819d5e3d95294a6f5947fb9b9629efb316b96de511b418c53d245aae6/cycler-0.12.1-py3-none-any.whl'),
    ('six', '1.17.0', 'six-1.17.0-py2.py3-none-any.whl', 11050,
     '4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274',
     'https://files.pythonhosted.org/packages/b7/ce/149a00dd41f10bc29e5921b496af8b574d8413afcd5e30dfa0ed46c2cc5e/six-1.17.0-py2.py3-none-any.whl'),
)

# Cifrado serio para el respaldo (1.7.30): `cryptography` va en
# requirements.txt y el portable lo empaqueta; estas ruedas son el
# plan B real si un build no lo trajera, no un cifrado casero.
RUEDAS_CRIPTO = (
    ('cryptography', '44.0.3',
     'cryptography-44.0.3-cp37-abi3-win_amd64.whl', 3209737,
     '3883076d5c4cc56dbef0b898a74eb6992fdac29a7b9013870b34efe4ddb39a0d',
     'https://files.pythonhosted.org/packages/b9/0d/c4b1657c39ead18d76bbd122da86bd95bdc4095413460d09544000a17d56/cryptography-44.0.3-cp37-abi3-win_amd64.whl'),
    ('cffi', '1.17.1', 'cffi-1.17.1-cp312-cp312-win_amd64.whl', 181976,
     '51392eae71afec0d0c8fb1a53b204dbb3bcabcb3c9b807eedf3e1e6ccf2de903',
     'https://files.pythonhosted.org/packages/50/b9/db34c4755a7bd1cb2d1603ac3863f22bcecbd1ba29e5ee841a4bc510b294/cffi-1.17.1-cp312-cp312-win_amd64.whl'),
    ('pycparser', '2.22', 'pycparser-2.22-py3-none-any.whl', 117552,
     'c3702b6d3dd8c7abc1afa565d7e63d53a1d0bd86cdc24edd75470f4de499cfcc',
     'https://files.pythonhosted.org/packages/13/a3/a812df4e2dd5696d1f351d58b8fe16a405b234ad2886a0dab9183fb78109/pycparser-2.22-py3-none-any.whl'),
)


def tamano_total(ruedas):
    return sum(r[3] for r in ruedas)


def plataforma_compatible():
    """(ok, motivo): las ruedas fijadas son cp312/abi3 win_amd64."""
    if os.name != 'nt':
        return False, ('Las librerías opcionales fijadas son para '
                       'Windows x64; en este sistema no se descargan.')
    if sys.version_info[:2] != (3, 12):
        return False, (f'Las librerías fijadas son para Python 3.12 y '
                       f'esta app corre con '
                       f'{sys.version_info.major}.{sys.version_info.minor}; '
                       'no se descarga nada que no vaya a cargar.')
    return True, ''


def carpeta_libs(base, nombre):
    return Path(base) / f'{nombre}-libs'


def instaladas(base, nombre, ruedas):
    """True si el marcador de instalación casa con las ruedas fijadas
    (mismas versiones y hashes). No importa nada ni toca la cámara."""
    marcador = carpeta_libs(base, nombre) / 'mateo-ruedas.json'
    try:
        datos = json.loads(marcador.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    esperado = {r[0]: [r[1], r[4]] for r in ruedas}
    return datos.get('ruedas') == esperado


def activar(base, nombre):
    """Añade la carpeta de librerías a sys.path (idempotente)."""
    ruta = str(carpeta_libs(base, nombre))
    if ruta not in sys.path:
        sys.path.insert(0, ruta)
    return ruta


def _extraer_seguro(rueda_path, destino):
    """Extrae una rueda rechazando zip-slip y symlinks."""
    destino = Path(destino).resolve()
    with zipfile.ZipFile(rueda_path) as z:
        for info in z.infolist():
            nombre = info.filename
            if not nombre or nombre.endswith('/'):
                continue
            # Symlink en el zip: modo unix con tipo enlace.
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(f'Enlace simbólico en la rueda: {nombre}')
            objetivo = (destino / nombre).resolve()
            if destino != objetivo and destino not in objetivo.parents:
                raise ValueError(f'Ruta fuera de destino: {nombre}')
            objetivo.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as origen, open(objetivo, 'wb') as salida:
                shutil.copyfileobj(origen, salida)


def _descargar(url, destino, descargador=None):
    if descargador is not None:
        descargador(url, destino)
        return
    import requests
    with requests.get(url, stream=True, timeout=(15, 600)) as r:
        r.raise_for_status()
        with open(destino, 'wb') as salida:
            for trozo in r.iter_content(1024 * 1024):
                salida.write(trozo)


def instalar(base, nombre, ruedas, descargador=None, progreso=None):
    """Descarga, verifica SHA-256 y extrae las ruedas fijadas.

    Devuelve {ok, motivo, carpeta}. Ante cualquier fallo no queda
    una instalación a medias marcada como buena: se trabaja en una
    carpeta temporal y solo se renombra al final, con marcador.
    `descargador(url, destino)` es inyectable para tests.
    """
    ok, motivo = plataforma_compatible()
    if not ok and descargador is None:
        return {'ok': False, 'motivo': motivo, 'carpeta': ''}
    destino = carpeta_libs(base, nombre)
    if instaladas(base, nombre, ruedas):
        activar(base, nombre)
        return {'ok': True, 'motivo': 'Ya estaba instalado.',
                'carpeta': str(destino)}
    temporal = destino.with_name(destino.name + '.tmp')
    if temporal.exists():
        shutil.rmtree(temporal, ignore_errors=True)
    temporal.mkdir(parents=True, exist_ok=True)
    try:
        for indice, (paquete, version, archivo, _bytes, sha, url) \
                in enumerate(ruedas):
            if progreso is not None:
                progreso(paquete, indice, len(ruedas))
            rueda_path = temporal / archivo
            _descargar(url, rueda_path, descargador)
            digest = hashlib.sha256()
            with open(rueda_path, 'rb') as f:
                for trozo in iter(lambda: f.read(1024 * 1024), b''):
                    digest.update(trozo)
            if digest.hexdigest() != sha:
                rueda_path.unlink(missing_ok=True)
                return {'ok': False,
                        'motivo': (f'El SHA-256 de {paquete} {version} '
                                   'no coincide con el fijado: se '
                                   'descartó y no se instaló nada.'),
                        'carpeta': ''}
            _extraer_seguro(rueda_path, temporal)
            rueda_path.unlink(missing_ok=True)
        (temporal / 'mateo-ruedas.json').write_text(json.dumps(
            {'ruedas': {r[0]: [r[1], r[4]] for r in ruedas}},
            ensure_ascii=False, indent=2), encoding='utf-8')
        if destino.exists():
            shutil.rmtree(destino, ignore_errors=True)
        os.replace(temporal, destino)
    except Exception as exc:
        shutil.rmtree(temporal, ignore_errors=True)
        return {'ok': False,
                'motivo': f'No se pudo instalar ({type(exc).__name__}: {exc}).',
                'carpeta': ''}
    activar(base, nombre)
    return {'ok': True, 'motivo': 'Instalado y verificado (SHA-256).',
            'carpeta': str(destino)}
