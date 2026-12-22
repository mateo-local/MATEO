from __future__ import annotations
import hashlib, json, os, re, shutil, struct, subprocess, tempfile, time, zipfile
from pathlib import Path
import requests
from requests.exceptions import RequestException, Timeout, ConnectionError as ReqConnError
from core.config import MODELS, USER_RUNTIME
from core.respuestas_externas import (
    RespuestaExternaError,
    leer_json,
    mensaje_error_http,
)
from core.security import audit
from core import proceso

# Reintentos con backoff exponencial: los GGUF pesan 1–5 GB y HuggingFace o
# el ISP pueden cortar la conexión a mitad de archivo. Antes, un solo timeout
# abortaba toda la descarga y el usuario veía un error críptico ("404 Client
# Error: Not Found for url: ...") sin saber qué pasó. Ahora reintentamos hasta
# 4 veces esperando 2/4/8/16 s, y si el .part ya existe lo reanudamos.
MAX_RETRIES = 4
BACKOFF_BASE = 2  # segundos del primer reintento; dobla en cada intento

# Cabecera de un archivo GGUF válido. Comprobarla es gratis y detecta el caso
# más frustrante de todos: descargar una página de error HTML de 2 KB guardada
# como .gguf, que el motor luego rechaza con "failed to load model".
GGUF_MAGIC = b'GGUF'
MIN_GGUF_BYTES = 1_000_000

# Límites de descompresión para los ZIP de runtime (`Installer._safe_extract`).
# Misma ESTRUCTURA que `core/knowledge_index.py::_validar_zip_seguro`
# (total descomprimido, número de entradas, tamaño individual, validar
# todo ANTES de extraer nada), pero con valores dimensionados para
# runtimes, no para documentos: los topes de documentos (64 MB y 1.000
# entradas, `core/limites.py`) NO sirven aquí tal cual. El ZIP de CUDA de
# llama.cpp pesa ~320-390 MB comprimido — el de cudart, 391.443.627 bytes
# publicados por GitHub — y descomprime más de 1 GB entre sus DLL
# (cublas/cublasLt); aplicar 64 MB rechazaría el runtime CUDA legítimo y
# rompería la instalación del motor. 2 GiB por paquete deja margen de
# sobra para ese ZIP y para los que vengan, y sigue acotando lo que un
# ZIP bomba puede llegar a escribir en el staging temporal (antes no
# había ningún tope: un ZIP de pocos KB podía declarar gigabytes).
# 5.000 entradas frena los ZIP con decenas de miles de entradas diminutas
# y deja margen para el ZIP de Piper, que trae `espeak-ng-data` con
# cientos de archivos de datos pequeños. El tope de 2 GiB es POR PAQUETE:
# al instalar CUDA se extraen dos ZIP (motor + cudart) en el mismo staging,
# cada uno validado por separado; ambos ya pasaron antes la verificación
# de tamaño publicado + SHA-256 + CRC de su `_verify_*_zip`, así que a la
# extracción solo llega un paquete con origen y hash verificados.
#
# [1.6.9 hallazgo 6] Pero el tope por paquete no basta para una
# instalación COMPLETA: dos ZIP de 2 GiB cada uno sumarían 4 GiB en el
# mismo staging. Por eso `install_runtime` lleva además un presupuesto
# COMPARTIDO (`ExtractionBudget`, `MAX_RUNTIME_ZIP_DESCOMPRIMIDO_TOTAL_BYTES`):
# todos los ZIP de una misma instalación acumulan sus bytes reales
# extraídos en el mismo contador y si el total supera el tope compartido
# la instalación se aborta y el staging temporal se borra entero.
#
# Dimensionado con evidencia (números reales de 1.6.8):
#   · ZIP principal CUDA de llama.cpp: ~320-390 MB comprimido y MÁS DE
#     1 GB descomprimido (DLL cublas/cublasLt). Es el paquete grande.
#   · ZIP cudart: 391.443.627 bytes publicados por GitHub (~373 MB
#     comprimido); sus DLL descomprimen mucho menos que el principal.
#   · Una instalación CUDA real completa suma por tanto ~1,1-1,5 GB
#     descomprimidos. 3 GiB deja ~2x de margen sobre esa instalación real
#     (cabe un ZIP entero de 2 GiB más un segundo ZIP de hasta 1 GiB) y a
#     la vez frena la bomba: dos ZIP al máximo por paquete (4 GiB) ya no
#     caben. Un tope de 2 GiB compartido NO serviría: un solo ZIP legítimo
#     de CUDA ya roza ese tamaño y la instalación se rompería.
MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB
MAX_RUNTIME_ZIP_DESCOMPRIMIDO_TOTAL_BYTES = 3 * 1024 * 1024 * 1024  # 3 GiB
MAX_RUNTIME_ZIP_ENTRADAS = 5000


class ExtractionBudget:
    """Contador compartido de bytes descomprimidos para UNA instalación.

    Se crea al empezar la instalación y se pasa a cada `_safe_extract`:
    cada ZIP sigue cumpliendo además su tope por paquete (2 GiB), pero
    los bytes REALES extraídos de todos ellos se acumulan aquí. Si el
    total supera el tope compartido, la extracción en curso se aborta
    (sin dejar su archivo parcial) y quien llama —`install_runtime`—
    aborta la instalación y borra el staging temporal entero.

    El presupuesto NO se reutiliza tras un fallo: si una extracción
    aborta, la instalación entera se descarta, así que los bytes ya
    consumidos no se descuentan (el contador muere con la instalación).
    El tope por defecto se lee del global del módulo EN CADA CREACIÓN
    (no como valor por defecto de la firma, que quedaría fijado al
    definir la clase): así los tests pueden bajarlo con `monkeypatch`
    igual que los topes por paquete.
    """

    def __init__(self, limite=None):
        self.limite = (MAX_RUNTIME_ZIP_DESCOMPRIMIDO_TOTAL_BYTES
                       if limite is None else limite)
        self.total = 0

    def comprobar(self, nbytes):
        """Lanza si `total + nbytes` superaría el tope compartido."""
        if self.total + nbytes > self.limite:
            raise RuntimeError(
                'La instalación completa se expandiría a más de '
                f'{self.limite // (1024 * 1024)} MB descomprimidos '
                f'(ya van {self.total} bytes y este paquete aporta '
                f'{nbytes} más): se aborta la instalación.')

    def consumir(self, nbytes):
        """Suma `nbytes` reales extraídos, abortando si se pasa el tope."""
        self.comprobar(nbytes)
        self.total += nbytes

HUGGINGFACE_API = 'https://huggingface.co/api/models'
HUGGINGFACE_RESOLVE = 'https://huggingface.co/{repo}/resolve/main/{name}?download=true'
GITHUB_RELEASES = 'https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10'
HEADERS = {'User-Agent': 'MATEO-Windows/1.0', 'Accept': 'application/json'}

# Un id de repositorio de HuggingFace es "usuario/modelo". Se valida de forma
# estricta porque acaba dentro de una URL: sin esto, un valor como
# "../../evil" o "a?x=b" podría redirigir la descarga a otro sitio.
REPO_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$')
SAFE_FILENAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$')


def _escribir_verificacion(target, verificado, origen, sha256=None):
    """Guarda junto al modelo cómo quedó verificada su integridad (1.6.1).

    Es lo que la página Modelos lee para enseñar «SHA-256 verificado» o
    «Sin verificación SHA-256» (ver `estado_verificacion_modelo`): sin este
    registro, una instalación desde repo sin hash publicado era indistinguible
    de una verificada. Si no se puede escribir, no se aborta nada: el modelo
    ya está instalado y el estado queda como «desconocido».
    """
    target = Path(target)
    registro = {'verificado': bool(verificado), 'origen': str(origen),
                'sha256': str(sha256) if sha256 else None}
    try:
        target.with_name(target.name + '.verification.json').write_text(
            json.dumps(registro, ensure_ascii=False, indent=2), encoding='utf-8')
    except OSError:
        pass


def estado_verificacion_modelo(path):
    """Cómo quedó verificada la integridad de un modelo instalado.

    Devuelve `{'estado', 'origen', 'sha256'}` con `estado` en:
    · `verificado`: el SHA-256 se comprobó contra un hash publicado (registro
      de la 1.6.1, o modelo del catálogo cuyo `.sha256` guardado coincide con
      el hash declarado: `_download` lo comprueba en la instalación).
    · `sin_verificar`: se instaló sin hash publicado (repo de HuggingFace sin
      `lfs.oid`); solo se verificó la estructura GGUF y el hash calculado.
    · `desconocido`: instalado antes de la 1.6.1 sin registro, importado a
      mano o sin `.sha256` que lo respalde; no se puede afirmar nada.

    No vuelve a calcular el hash del archivo (son GB y `state()` se emite a
    menudo): «verificado» significa «verificado en la instalación», no una
    comprobación nueva del archivo actual. Si el archivo se sustituye a mano
    después, el registro deja de valer y solo lo delataría recalcular el hash.
    """
    path = Path(path)
    try:
        registro = json.loads(
            path.with_name(path.name + '.verification.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        registro = None
    if isinstance(registro, dict) and 'verificado' in registro:
        return {'estado': 'verificado' if registro['verificado'] else 'sin_verificar',
                'origen': str(registro.get('origen') or ''),
                'sha256': registro.get('sha256')}
    declarado = None
    for entry in MODELS_CATALOG.values():
        if entry.get('target') == path.name:
            hashes = entry.get('sha256') or {}
            declarado = next(iter(hashes.values()), None) if isinstance(hashes, dict) else hashes
        mmproj = entry.get('mmproj') or {}
        if mmproj.get('target') == path.name:
            declarado = mmproj.get('sha256')
    if declarado:
        try:
            calculado = path.with_name(path.name + '.sha256').read_text(
                encoding='utf-8').split()[0].strip().lower()
        except (OSError, IndexError):
            calculado = None
        if calculado and calculado == str(declarado).lower():
            return {'estado': 'verificado',
                    'origen': 'catálogo MATEO (SHA-256 declarado)',
                    'sha256': calculado}
    return {'estado': 'desconocido', 'origen': '', 'sha256': None}


def _http_message(exc):
    """Convierte un error de red/HTTP a un mensaje en español legible para el
    usuario final, en vez de propagar el críptico "404 Client Error: Not Found
    for url: https://huggingface.co/...". El toast de la UI lo muestra tal cual.

    (D-02) La traducción vive en `core/respuestas_externas.py`; aquí solo
    queda el envoltorio con el nombre del servicio, para que los tests y
    los llamadores que ya usan `_http_message` sigan funcionando igual."""
    return mensaje_error_http(exc, servicio='HuggingFace/GitHub')


# ============================================================================
# Catálogo curado
# ============================================================================
# Cada entrada se declara UNA vez, con datos verificados contra la API de
# HuggingFace (nombre exacto del archivo, tamaño real, licencia y repo). Antes
# esta información estaba repetida a mano en varias constantes sueltas, lo que
# permitió que se colara un typo en el nombre de archivo de "balanced-coder"
# (quedó "3b-coder" en vez de "coder-3b") y esa descarga devolvía 404.
#
# Solo se incluyen repositorios:
#   · públicos y sin *gating* (los que piden login devuelven 401 y romperían
#     la instalación para cualquier usuario),
#   · con licencia Apache-2.0 o MIT, que no imponen obligaciones de atribución
#     adicionales ni límites de uso.
# Por eso NO están Llama (licencia comunitaria de Meta, con requisitos de
# atribución y límite de 700 M de usuarios), Gemma (términos de uso propios)
# ni los repos oficiales de GLM y Qwen3-Coder (gated). Todos ellos se pueden
# instalar igualmente con el buscador de HuggingFace, que sí los encuentra.

QWEN2_GENERAL = 'https://huggingface.co/Qwen/Qwen2-7B-Instruct-GGUF/resolve/main/'
QWEN25_CODER_7B = 'https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/resolve/main/'
QWEN25_MINI_GENERAL = 'https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/'
QWEN25_MINI_CODER = 'https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF/resolve/main/'
QWEN25_BALANCED_GENERAL = 'https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/'
QWEN25_BALANCED_CODER = 'https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF/resolve/main/'
QWEN25_CODER_14B = 'https://huggingface.co/Qwen/Qwen2.5-Coder-14B-Instruct-GGUF/resolve/main/'
QWEN3_TINY = 'https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/main/'
QWEN3_SMALL = 'https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/main/'
QWEN3_4B = 'https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/main/'
QWEN3_8B = 'https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/main/'
QWEN3_14B = 'https://huggingface.co/Qwen/Qwen3-14B-GGUF/resolve/main/'
QWEN3_30B_A3B = 'https://huggingface.co/Qwen/Qwen3-30B-A3B-GGUF/resolve/main/'
QWEN3_32B = 'https://huggingface.co/Qwen/Qwen3-32B-GGUF/resolve/main/'
DS_R1_QWEN3_8B = 'https://huggingface.co/unsloth/DeepSeek-R1-0528-Qwen3-8B-GGUF/resolve/main/'
DS_R1_DISTILL_7B = 'https://huggingface.co/unsloth/DeepSeek-R1-Distill-Qwen-7B-GGUF/resolve/main/'
DS_R1_DISTILL_14B = 'https://huggingface.co/unsloth/DeepSeek-R1-Distill-Qwen-14B-GGUF/resolve/main/'
MISTRAL_NEMO_12B = 'https://huggingface.co/bartowski/Mistral-Nemo-Instruct-2407-GGUF/resolve/main/'
# «Abliterados»: el modelo base con la dirección de rechazo recortada de sus
# activaciones. Siguen siendo modelos Apache-2.0 de Qwen, sin *gating* y sin
# licencia adicional, así que cumplen las mismas reglas que el resto del
# catálogo. Se separan en su propio `kind` para que la interfaz los muestre en
# una pestaña aparte y nadie los instale sin saber qué son.
QWEN25_3B_ABLITERATED = 'https://huggingface.co/mradermacher/Qwen2.5-3B-Instruct-abliterated-GGUF/resolve/main/'
QWEN25_7B_ABLITERATED = 'https://huggingface.co/mradermacher/Qwen2.5-7B-Instruct-abliterated-GGUF/resolve/main/'
QWEN25_CODER_7B_ABLITERATED = 'https://huggingface.co/bartowski/Qwen2.5-Coder-7B-Instruct-abliterated-GGUF/resolve/main/'
QWEN3_8B_ABLITERATED = 'https://huggingface.co/mradermacher/Huihui-Qwen3-8B-abliterated-v2-GGUF/resolve/main/'
QWEN25_14B_ABLITERATED = 'https://huggingface.co/mradermacher/Qwen2.5-14B-Instruct-abliterated-v2-GGUF/resolve/main/'
# [1.7.2 modelos sin filtro potentes] 24B-32B en Q4_K_M: son los más grandes
# que caben en 32 GB de RAM con holgura (~13-19 GiB por archivo). Un 70B
# (~40 GiB) no cabe: queda fuera del catálogo a propósito.
QWEN25_32B_ABLITERATED = 'https://huggingface.co/mradermacher/Qwen2.5-32B-Instruct-abliterated-GGUF/resolve/main/'
QWEN3_32B_ABLITERATED = 'https://huggingface.co/mradermacher/Qwen3-32B-abliterated-GGUF/resolve/main/'
MISTRAL_24B_ABLITERATED = 'https://huggingface.co/mradermacher/Mistral-Small-24B-Instruct-2501-abliterated-GGUF/resolve/main/'
R1_32B_ABLITERATED = 'https://huggingface.co/bartowski/DeepSeek-R1-Distill-Qwen-32B-abliterated-GGUF/resolve/main/'
# [1.7.3 modelos sin filtro para programar] Coders abliterados en Q4_K_M,
# verificados contra la API de HuggingFace (archivo, tamaño y SHA-256 real
# del LFS, 2026-12-06). El Coder 14B (8.37 GiB) es el único que cabe casi
# entero en 8 GB de VRAM y será el más rápido; el MoE 30B-A3B solo activa
# ~3B por token, así que corre rápido para su tamaño.
QWEN25_CODER_32B_ABLITERATED = 'https://huggingface.co/bartowski/Qwen2.5-Coder-32B-Instruct-abliterated-GGUF/resolve/main/'
QWEN25_CODER_14B_ABLITERATED = 'https://huggingface.co/bartowski/Qwen2.5-Coder-14B-Instruct-abliterated-GGUF/resolve/main/'
QWEN3_CODER_30B_ABLITERATED = 'https://huggingface.co/mradermacher/Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated-GGUF/resolve/main/'
# [1.7.18 modelos sin filtro nuevos] Verificados en vivo contra la API de
# HuggingFace (archivo Q4_K_M, tamaño y SHA-256 real del LFS) y confirmados
# con HEAD (X-Linked-ETag y X-Linked-Size coinciden), 2026-12-07. Cada uno
# tapa un hueco: Qwen3 4B (el sin filtro pequeño con razonamiento), Coder 3B
# (el coder sin filtro más ligero), Qwen3 14B (general Qwen3 sin filtro),
# R1 14B (razonamiento sin filtro sin llegar a 32B) y Qwen3 30B MoE Thinking
# (MoE con razonamiento). El Mistral-Small-3.1-24B abliterado NO entra: su
# repo devuelve 401 (con gating) y el catálogo solo admite repos públicos
# sin gating. Un 70B (~40 GiB) sigue sin caber en 32 GB de RAM.
QWEN3_4B_ABLITERATED = 'https://huggingface.co/mradermacher/Qwen3-4B-abliterated-GGUF/resolve/main/'
QWEN25_CODER_3B_ABLITERATED = 'https://huggingface.co/bartowski/Qwen2.5-Coder-3B-Instruct-abliterated-GGUF/resolve/main/'
QWEN3_14B_ABLITERATED = 'https://huggingface.co/mradermacher/Qwen3-14B-abliterated-GGUF/resolve/main/'
R1_14B_ABLITERATED = 'https://huggingface.co/mradermacher/DeepSeek-R1-Distill-Qwen-14B-abliterated-GGUF/resolve/main/'
QWEN3_THINKING_30B_ABLITERATED = 'https://huggingface.co/mradermacher/Huihui-Qwen3-30B-A3B-Thinking-2507-abliterated-GGUF/resolve/main/'
# Visión: el repo oficial Qwen/Qwen2-VL-7B-Instruct-GGUF devuelve 401 (con
# gating o retirado; comprobado 2026-12-02 contra la API de HuggingFace), así
# que se usa la cuantización de bartowski: mismo modelo base, repo público,
# sin gating y licencia Apache-2.0, como el resto del catálogo.
QWEN2_VL_7B = 'https://huggingface.co/bartowski/Qwen2-VL-7B-Instruct-GGUF/resolve/main/'


def _entry(label, family, kind, target, url, size_gb, min_ram_gb, license_, repo, note,
           featured=False, uncensored=False, sha256='',
           vision=False, mmproj_url=None, mmproj_target=None, mmproj_sha256=None):
    return {
        'label': label,
        'family': family,
        'kind': kind,
        'target': target,
        'files': [url],
        # Hash publicado por HuggingFace (el `lfs.oid` del árbol del repo). El
        # instalador lo comprueba y descarta el archivo si no coincide. Todas
        # las entradas del catálogo lo declaran; si se añade una nueva, hay
        # que publicar su hash aquí antes de firmar la release.
        'sha256': {url: sha256} if sha256 else {},
        'size_gb': size_gb,
        'min_ram_gb': min_ram_gb,
        'license': license_,
        'repo': repo,
        'note': note,
        'featured': featured,
        # La interfaz pinta un distintivo y un aviso con esto. Es un dato, no
        # una decisión de seguridad: el catálogo no cambia el prompt del
        # sistema ni activa nada por su cuenta.
        'uncensored': uncensored,
        # Visión: el modelo necesita además el proyector (mmproj), un segundo
        # archivo GGUF que traduce la imagen a tokens. No va en `files` porque
        # no es una parte del modelo que haya que unir, sino un archivo
        # acompañante con su propio destino y su propio hash; `install_catalog`
        # lo descarga aparte y el motor lo pasa con `--mmproj`.
        'vision': vision,
        'mmproj': ({'url': mmproj_url, 'target': mmproj_target, 'sha256': mmproj_sha256}
                   if mmproj_url else None),
    }


MODELS_CATALOG = {
    # ---------------------------------------------------------------- ligeros
    'qwen3-0.6b': _entry(
        'MATEO Nano 0.6B', 'Qwen3', 'light', 'mateo-nano-0.6b-q8_0.gguf',
        QWEN3_TINY + 'Qwen3-0.6B-Q8_0.gguf', 0.6, 4, 'Apache-2.0', 'Qwen/Qwen3-0.6B-GGUF',
        'Ultraligero. Para equipos muy modestos o respuestas instantáneas.',
        sha256='9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031'),
    'mini-general': _entry(
        'MATEO Mini General 1.5B', 'Qwen2.5', 'light', 'mateo-mini-general-1.5b-q5_k_m.gguf',
        QWEN25_MINI_GENERAL + 'qwen2.5-1.5b-instruct-q5_k_m.gguf', 1.2, 4, 'Apache-2.0',
        'Qwen/Qwen2.5-1.5B-Instruct-GGUF', 'Conversación ligera y equipos modestos.',
        sha256='b46661073c18e5b56a41fa320975f866a00def1ff08feef4718e013258896f8c'),
    'mini-coder': _entry(
        'MATEO Mini Coder 1.5B', 'Qwen2.5', 'coder', 'mateo-mini-coder-1.5b-q5_k_m.gguf',
        QWEN25_MINI_CODER + 'qwen2.5-coder-1.5b-instruct-q5_k_m.gguf', 1.2, 4, 'Apache-2.0',
        'Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF', 'Autocompletado, scripts y consultas breves.',
        sha256='f15d02e8e51a5c6f9448b972819acfa66aee4d8bb7d881a8b8ba3d90da08ef09'),
    'qwen3-1.7b': _entry(
        'MATEO Qwen3 1.7B', 'Qwen3', 'light', 'mateo-qwen3-1.7b-q8_0.gguf',
        QWEN3_SMALL + 'Qwen3-1.7B-Q8_0.gguf', 1.71, 6, 'Apache-2.0', 'Qwen/Qwen3-1.7B-GGUF',
        'Generación Qwen3 en formato mínimo, con razonamiento.',
        sha256='061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a'),

    # -------------------------------------------------------------- equilibrados
    'balanced-general': _entry(
        'MATEO Balanced General 3B', 'Qwen2.5', 'general', 'mateo-balanced-general-3b-q5_k_m.gguf',
        QWEN25_BALANCED_GENERAL + 'qwen2.5-3b-instruct-q5_k_m.gguf', 2.27, 8, 'Apache-2.0',
        'Qwen/Qwen2.5-3B-Instruct-GGUF', 'Buena calidad manteniendo alta velocidad.',
        sha256='2c63dde5f2c9ab1fd64d47dee2d34dade6ba9ff62442d1d20b5342310c982081'),
    'balanced-coder': _entry(
        'MATEO Balanced Coder 3B', 'Qwen2.5', 'coder', 'mateo-balanced-coder-3b-q5_k_m.gguf',
        # Nombre real verificado en el repo oficial de Qwen (antes decía
        # "3b-coder-instruct", invertido, y la descarga fallaba con 404).
        QWEN25_BALANCED_CODER + 'qwen2.5-coder-3b-instruct-q5_k_m.gguf', 2.27, 8, 'Apache-2.0',
        'Qwen/Qwen2.5-Coder-3B-Instruct-GGUF', 'Programación más capaz sin llegar a 7B.',
        sha256='eb863f2a1a9b67e33bbf2dad98ea09c03b71c8052aeb4835171cf6f7a7a12db4'),
    'qwen3-4b': _entry(
        'MATEO Qwen3 4B', 'Qwen3', 'general', 'mateo-qwen3-4b-q4_k_m.gguf',
        QWEN3_4B + 'Qwen3-4B-Q4_K_M.gguf', 2.33, 8, 'Apache-2.0', 'Qwen/Qwen3-4B-GGUF',
        'Qwen3 compacto: buen razonamiento con consumo bajo.',
        sha256='7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5'),

    # -------------------------------------------------------------------- 7-8B
    'general-7b': _entry(
        'MATEO General 7B', 'Qwen2', 'general', 'mateo-general-7b-q5_k_m.gguf',
        QWEN2_GENERAL + 'qwen2-7b-instruct-q5_k_m.gguf', 5.07, 12, 'Apache-2.0',
        'Qwen/Qwen2-7B-Instruct-GGUF', 'Conversación, escritura y tareas cotidianas.',
        featured=True,
        sha256='7aeb11bb9b36d47625bd61514a3ac085826537144b375bb1d66b42738127e425'),
    'coder-7b': _entry(
        'MATEO Coder 7B', 'Qwen2.5', 'coder', 'mateo-coder-7b-q5_k_m.gguf',
        # Archivo ÚNICO. Antes se descargaban dos partes y había que unirlas
        # con llama-gguf-split.exe, así que la instalación fallaba si el
        # separador no estaba presente. Qwen publica también el archivo entero.
        QWEN25_CODER_7B + 'qwen2.5-coder-7b-instruct-q5_k_m.gguf', 5.07, 12, 'Apache-2.0',
        'Qwen/Qwen2.5-Coder-7B-Instruct-GGUF',
        'Especializado en programación y depuración.', featured=True,
        sha256='586844eac4d6d6321689f0192c8aa8e69cd8625974a5cc2d925b1a03366e4d16'),
    'qwen3-8b': _entry(
        'MATEO Qwen3 8B', 'Qwen3', 'general', 'mateo-qwen3-8b-q4_k_m.gguf',
        QWEN3_8B + 'Qwen3-8B-Q4_K_M.gguf', 4.68, 12, 'Apache-2.0', 'Qwen/Qwen3-8B-GGUF',
        'El mejor equilibrio entre calidad y requisitos de la gama Qwen3.',
        sha256='d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785'),
    'r1-qwen3-8b': _entry(
        'MATEO Razonador R1 8B', 'DeepSeek', 'reasoning', 'mateo-r1-8b-q4_k_m.gguf',
        DS_R1_QWEN3_8B + 'DeepSeek-R1-0528-Qwen3-8B-Q4_K_M.gguf', 4.68, 12, 'MIT',
        'unsloth/DeepSeek-R1-0528-Qwen3-8B-GGUF',
        'Razonamiento paso a paso. Útil en matemáticas y lógica; más lento.',
        sha256='a86349a4180c4e6bb43f874c29c404fa2be3f90b15509bd6d86f697dba724ec1'),

    # ------------------------------------------------------------------ 12-14B
    'mistral-nemo-12b': _entry(
        'MATEO Mistral Nemo 12B', 'Mistral', 'general', 'mateo-mistral-nemo-12b-q4_k_m.gguf',
        MISTRAL_NEMO_12B + 'Mistral-Nemo-Instruct-2407-Q4_K_M.gguf', 6.96, 16, 'Apache-2.0',
        'bartowski/Mistral-Nemo-Instruct-2407-GGUF',
        'Contexto muy amplio (128k) y buen multilingüe.',
        sha256='7c1a10d202d8788dbe5628dc962254d10654c853cae6aaeca0618f05490d4a46'),
    'qwen3-14b': _entry(
        'MATEO Qwen3 14B', 'Qwen3', 'general', 'mateo-qwen3-14b-q4_k_m.gguf',
        QWEN3_14B + 'Qwen3-14B-Q4_K_M.gguf', 8.38, 20, 'Apache-2.0', 'Qwen/Qwen3-14B-GGUF',
        'Salto claro de calidad respecto a 8B si tienes memoria.',
        sha256='500a8806e85ee9c83f3ae08420295592451379b4f8cf2d0f41c15dffeb6b81f0'),
    'coder-14b': _entry(
        'MATEO Coder 14B', 'Qwen2.5', 'coder', 'mateo-coder-14b-q4_k_m.gguf',
        QWEN25_CODER_14B + 'qwen2.5-coder-14b-instruct-q4_k_m.gguf', 8.37, 20, 'Apache-2.0',
        'Qwen/Qwen2.5-Coder-14B-Instruct-GGUF',
        'Programación de mayor nivel. Archivo único, sin partes que unir.',
        sha256='c1e659736d89ac1065fb495330fb824d94001974a4bfa78e7270e43476a8d940'),
    'r1-distill-14b': _entry(
        'MATEO Razonador R1 14B', 'DeepSeek', 'reasoning', 'mateo-r1-14b-q4_k_m.gguf',
        DS_R1_DISTILL_14B + 'DeepSeek-R1-Distill-Qwen-14B-Q4_K_M.gguf', 8.37, 20, 'Apache-2.0',
        'unsloth/DeepSeek-R1-Distill-Qwen-14B-GGUF',
        'Razonamiento profundo. Necesita paciencia en CPU.',
        sha256='67a7933cf2ad596a393c8e13b30bc4da2d50b283e250b78554aed18817eca31c'),

    # ------------------------------------------------------------------- visión
    # Qwen2-VL 7B: el único modelo del catálogo que ve imágenes. El tamaño
    # (5,62 GB) es la descarga TOTAL: 4,36 GB del modelo Q4_K_M + 1,26 GB del
    # proyector mmproj f16, que es obligatorio para que llama-server acepte
    # imágenes (sin él el modelo solo responde texto). Ambos hashes son el
    # `lfs.oid` publicado por HuggingFace (API tree/main, 2026-12-02).
    'vision-qwen2-vl-7b': _entry(
        'MATEO Visión Qwen2-VL 7B', 'Qwen2-VL', 'vision', 'mateo-vision-qwen2-vl-7b-q4_k_m.gguf',
        QWEN2_VL_7B + 'Qwen2-VL-7B-Instruct-Q4_K_M.gguf', 5.62, 12, 'Apache-2.0',
        'bartowski/Qwen2-VL-7B-Instruct-GGUF',
        'Describe imágenes y responde sobre ellas. Descarga 5,62 GB en total '
        '(modelo 4,36 GB + proyector de visión 1,26 GB).',
        vision=True,
        sha256='30f199c2192fce1db0fbbbd484c7b2aa69ccce883890853f9807e1c837405a80',
        mmproj_url=QWEN2_VL_7B + 'mmproj-Qwen2-VL-7B-Instruct-f16.gguf',
        mmproj_target='mmproj-qwen2-vl-7b-f16.gguf',
        mmproj_sha256='a8f920894800b821a31a76540f14fde9dc1671003721509fc256e285e055c25d'),

    # ------------------------------------------------------------------- 30B+
    'qwen3-30b-a3b': _entry(
        'MATEO Qwen3 30B MoE', 'Qwen3', 'general', 'mateo-qwen3-30b-a3b-q4_k_m.gguf',
        QWEN3_30B_A3B + 'Qwen3-30B-A3B-Q4_K_M.gguf', 17.28, 24, 'Apache-2.0',
        'Qwen/Qwen3-30B-A3B-GGUF',
        'Mezcla de expertos: 30B de calidad con solo 3B activos, así que corre '
        'bastante rápido para su tamaño.',
        sha256='0d003f6662faee786ed5da3e31b29c978de5ae5d275c8794c606a7f3c01aa8f5'),
    'qwen3-32b': _entry(
        'MATEO Qwen3 32B', 'Qwen3', 'general', 'mateo-qwen3-32b-q4_k_m.gguf',
        QWEN3_32B + 'Qwen3-32B-Q4_K_M.gguf', 18.4, 32, 'Apache-2.0', 'Qwen/Qwen3-32B-GGUF',
        'La mayor calidad del catálogo. Necesita mucha memoria y es lento en CPU.',
        sha256='efd971561896866f0e910cce52761ca77b1b138090c7f15fe284676d57d1f689'),

    # ---------------------------------------------------------------- sin filtro
    # La misma base Qwen2.5/Qwen3 del catálogo normal, abliterada: conserva el
    # castellano, el código y el formato de chat, pero no añade el rechazo
    # automático del modelo alineado. Se eligen cuantizaciones Q4_K_M porque
    # son las que mejor caben en 8–12 GB de VRAM sin degradar de forma visible.
    # Los tamaños están en GiB, como el resto del catálogo (lo que muestra el
    # Explorador de Windows y lo que usa el instalador para el progreso).
    'sin-filtro-3b': _entry(
        'MATEO Sin filtro 3B', 'Qwen2.5', 'uncensored', 'mateo-sin-filtro-3b-q4_k_m.gguf',
        QWEN25_3B_ABLITERATED + 'Qwen2.5-3B-Instruct-abliterated.Q4_K_M.gguf', 1.8, 8,
        'Apache-2.0', 'mradermacher/Qwen2.5-3B-Instruct-abliterated-GGUF',
        'Abliterado. Rápido y ligero, para equipos modestos o pruebas. Sin filtro de contenido.',
        uncensored=True,
        sha256='c771d34ef5ad81f3a2ffb44a747c61de35b7ea2cc1fa522d9613e872a6dfe9eb'),
    'sin-filtro-7b': _entry(
        'MATEO Sin filtro 7B', 'Qwen2.5', 'uncensored', 'mateo-sin-filtro-7b-q4_k_m.gguf',
        QWEN25_7B_ABLITERATED + 'Qwen2.5-7B-Instruct-abliterated.Q4_K_M.gguf', 4.36, 12,
        'Apache-2.0', 'mradermacher/Qwen2.5-7B-Instruct-abliterated-GGUF',
        'Abliterado. El equilibrio recomendado: cabe en 8 GB de VRAM y escribe con soltura. '
        'Sin filtro de contenido.', uncensored=True,
        sha256='72a55f16d3fe3647f5e4bd4a59bd3db000cc61f0e050f51993176e5bcbf0f93c'),
    'sin-filtro-coder-7b': _entry(
        'MATEO Sin filtro Coder 7B', 'Qwen2.5', 'uncensored', 'mateo-sin-filtro-coder-7b-q4_k_m.gguf',
        QWEN25_CODER_7B_ABLITERATED + 'Qwen2.5-Coder-7B-Instruct-abliterated-Q4_K_M.gguf',
        4.36, 12, 'Apache-2.0', 'bartowski/Qwen2.5-Coder-7B-Instruct-abliterated-GGUF',
        'Abliterado y especializado en código. Para auditorías, reversing y scripts que el '
        'modelo alineado se niega a escribir. Sin filtro de contenido.', uncensored=True,
        sha256='fdf02c16fb654ff60b2c30f1e91573ebc603a7084df3449df89120dca2b18170'),
    'sin-filtro-qwen3-8b': _entry(
        'MATEO Sin filtro Qwen3 8B', 'Qwen3', 'uncensored', 'mateo-sin-filtro-qwen3-8b-q4_k_m.gguf',
        QWEN3_8B_ABLITERATED + 'Huihui-Qwen3-8B-abliterated-v2.Q4_K_M.gguf', 4.68, 12,
        'Apache-2.0', 'mradermacher/Huihui-Qwen3-8B-abliterated-v2-GGUF',
        'Abliterado con razonamiento Qwen3. Más lento que el 7B y algo más capaz. '
        'Sin filtro de contenido.', uncensored=True,
        sha256='0bdba3b32d450374b3c404d9ad531703db139b33798149efc84e2bce45eedbb5'),
    'sin-filtro-14b': _entry(
        'MATEO Sin filtro 14B', 'Qwen2.5', 'uncensored', 'mateo-sin-filtro-14b-q4_k_m.gguf',
        QWEN25_14B_ABLITERATED + 'Qwen2.5-14B-Instruct-abliterated-v2.Q4_K_M.gguf', 8.37, 20,
        'Apache-2.0', 'mradermacher/Qwen2.5-14B-Instruct-abliterated-v2-GGUF',
        'Abliterado de 14B: la mejor calidad de la línea. Necesita 20 GB de memoria; con 8 GB '
        'de VRAM parte del modelo va en RAM y baja la velocidad. Sin filtro de contenido.',
        uncensored=True,
        sha256='e9defd1e5e0fe64203e1a1becc72a607629730ec6fdcb450394b608db3cdedaf'),
    # [1.7.2] Los potentes: 24B-32B abliterados en Q4_K_M, verificados contra
    # la API de HuggingFace (archivo, tamaño y SHA-256 real del LFS). Caben
    # en 32 GB de RAM con holgura; un 70B (~40 GiB) no cabe y queda fuera.
    'sin-filtro-24b': _entry(
        'MATEO Sin filtro Mistral 24B', 'Mistral', 'uncensored', 'mateo-sin-filtro-mistral-24b-q4_k_m.gguf',
        MISTRAL_24B_ABLITERATED + 'Mistral-Small-24B-Instruct-2501-abliterated.Q4_K_M.gguf', 13.35, 24,
        'Apache-2.0', 'mradermacher/Mistral-Small-24B-Instruct-2501-abliterated-GGUF',
        'Abliterado de 24B de Mistral: otra familia distinta a Qwen, muy capaz y más ligero que '
        'los 32B. Sin filtro de contenido.', uncensored=True,
        sha256='e3fead0400f403d72dc5b25f49bfb685e4d78914de5fafa69909b663ee172b48'),
    'sin-filtro-32b': _entry(
        'MATEO Sin filtro 32B', 'Qwen2.5', 'uncensored', 'mateo-sin-filtro-32b-q4_k_m.gguf',
        QWEN25_32B_ABLITERATED + 'Qwen2.5-32B-Instruct-abliterated.Q4_K_M.gguf', 18.49, 32,
        'Apache-2.0', 'mradermacher/Qwen2.5-32B-Instruct-abliterated-GGUF',
        'Abliterado de 32B: la mejor calidad Qwen2.5 sin filtro. Necesita 32 GB de memoria; '
        'con 8 GB de VRAM gran parte va en RAM y es lento. Sin filtro de contenido.',
        uncensored=True,
        sha256='e63617fd56c8585fe78fe05bcbb3b36e0b5ef3857e11233cdd1dc9ba56f38001'),
    'sin-filtro-qwen3-32b': _entry(
        'MATEO Sin filtro Qwen3 32B', 'Qwen3', 'uncensored', 'mateo-sin-filtro-qwen3-32b-q4_k_m.gguf',
        QWEN3_32B_ABLITERATED + 'Qwen3-32B-abliterated.Q4_K_M.gguf', 18.4, 32,
        'Apache-2.0', 'mradermacher/Qwen3-32B-abliterated-GGUF',
        'Abliterado de 32B con razonamiento Qwen3: el más capaz de la línea sin filtro. '
        'Necesita 32 GB de memoria. Sin filtro de contenido.', uncensored=True,
        sha256='399e200c23c9e9c94026acdc9034f00298e59c9164abd95ebff0532fc8c8349e'),
    'sin-filtro-r1-32b': _entry(
        'MATEO Sin filtro R1 32B', 'DeepSeek', 'uncensored', 'mateo-sin-filtro-r1-32b-q4_k_m.gguf',
        R1_32B_ABLITERATED + 'DeepSeek-R1-Distill-Qwen-32B-abliterated-Q4_K_M.gguf', 18.49, 32,
        'MIT', 'bartowski/DeepSeek-R1-Distill-Qwen-32B-abliterated-GGUF',
        'Abliterado de razonamiento: piensa paso a paso antes de responder, el mejor para '
        'problemas difíciles. Responde más lento porque razona mucho. Sin filtro de contenido.',
        uncensored=True,
        sha256='4de296cf59ba595f8695084cd4e0215784baa1c6b02ee9fc26a250be08b7b6a3'),
    # [1.7.3] Coders sin filtro: para «Crear aplicación» con un modelo que no
    # se niegue a escribir código. Verificados contra la API de HuggingFace
    # (archivo, tamaño y SHA-256 real del LFS, 2026-12-06).
    'sin-filtro-coder-32b': _entry(
        'MATEO Sin filtro Coder 32B', 'Qwen2.5', 'uncensored', 'mateo-sin-filtro-coder-32b-q4_k_m.gguf',
        QWEN25_CODER_32B_ABLITERATED + 'Qwen2.5-Coder-32B-Instruct-abliterated-Q4_K_M.gguf', 18.49, 32,
        'Apache-2.0', 'bartowski/Qwen2.5-Coder-32B-Instruct-abliterated-GGUF',
        'Abliterado de 32B especializado en código: el coder sin filtro más capaz. Necesita '
        '32 GB de memoria; con 8 GB de VRAM gran parte va en RAM y es lento. Sin filtro de contenido.',
        uncensored=True,
        sha256='54fd911daea5c940acd0f275fce19ce4f5bfd900ea03a7764ab33030f4d4122d'),
    'sin-filtro-coder-14b': _entry(
        'MATEO Sin filtro Coder 14B', 'Qwen2.5', 'uncensored', 'mateo-sin-filtro-coder-14b-q4_k_m.gguf',
        QWEN25_CODER_14B_ABLITERATED + 'Qwen2.5-Coder-14B-Instruct-abliterated-Q4_K_M.gguf', 8.37, 20,
        'Apache-2.0', 'bartowski/Qwen2.5-Coder-14B-Instruct-abliterated-GGUF',
        'Abliterado de 14B especializado en código: cabe casi entero en 8 GB de VRAM, así que '
        'es el coder sin filtro más rápido en esta PC. Sin filtro de contenido.',
        uncensored=True,
        sha256='e89a7ae4e2b456bf33c75cff35664751df20ff273e551d7cf7640aa9e84d3b79'),
    'sin-filtro-qwen3-coder-30b': _entry(
        'MATEO Sin filtro Qwen3 Coder 30B', 'Qwen3', 'uncensored', 'mateo-sin-filtro-qwen3-coder-30b-q4_k_m.gguf',
        QWEN3_CODER_30B_ABLITERATED + 'Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated.Q4_K_M.gguf', 17.28, 24,
        'Apache-2.0', 'mradermacher/Huihui-Qwen3-30B-A3B-Instruct-2507-abliterated-GGUF',
        'Abliterado MoE de 30B especializado en código: solo ~3B activos por token, así que '
        'corre rápido para su tamaño. Necesita 24 GB de memoria. Sin filtro de contenido.',
        uncensored=True,
        sha256='c83692caa1226fe5747cd6f81ccfc51e6e5fcd390a38c1ae010b6b472a829b40'),
    # [1.7.18] Cinco sin filtro nuevos, verificados en vivo contra la API de
    # HuggingFace (archivo, tamaño y SHA-256 real del LFS, 2026-12-07). La
    # licencia es la del modelo base (Apache-2.0 en los cinco: Qwen3/Qwen2.5
    # y el destilado R1 sobre Qwen; el README de Qwen3-14B abliterado la
    # declara explícita y el resto sigue el mismo precedente del catálogo).
    'sin-filtro-qwen3-4b': _entry(
        'MATEO Sin filtro Qwen3 4B', 'Qwen3', 'uncensored', 'mateo-sin-filtro-qwen3-4b-q4_k_m.gguf',
        QWEN3_4B_ABLITERATED + 'Qwen3-4B-abliterated.Q4_K_M.gguf', 2.33, 8,
        'Apache-2.0', 'mradermacher/Qwen3-4B-abliterated-GGUF',
        'Abliterado pequeño con razonamiento Qwen3: rápido, cabe entero en 8 GB de VRAM y '
        'razona mejor que el 3B. Sin filtro de contenido.', uncensored=True,
        sha256='655eb731037f42b66ada10ecc36681e1f46450f7010b32978ca4a9359a5e1302'),
    'sin-filtro-coder-3b': _entry(
        'MATEO Sin filtro Coder 3B', 'Qwen2.5', 'uncensored', 'mateo-sin-filtro-coder-3b-q4_k_m.gguf',
        QWEN25_CODER_3B_ABLITERATED + 'Qwen2.5-Coder-3B-Instruct-abliterated-Q4_K_M.gguf', 1.8, 8,
        'Apache-2.0', 'bartowski/Qwen2.5-Coder-3B-Instruct-abliterated-GGUF',
        'Abliterado de 3B especializado en código: el coder sin filtro más ligero y rápido. '
        'Sin filtro de contenido.', uncensored=True,
        sha256='d5c108dfbdac44c738e45a84d5624716cfb8522d1410f46a7108167ee4bd0cac'),
    'sin-filtro-qwen3-14b': _entry(
        'MATEO Sin filtro Qwen3 14B', 'Qwen3', 'uncensored', 'mateo-sin-filtro-qwen3-14b-q4_k_m.gguf',
        QWEN3_14B_ABLITERATED + 'Qwen3-14B-abliterated.Q4_K_M.gguf', 8.38, 20,
        'Apache-2.0', 'mradermacher/Qwen3-14B-abliterated-GGUF',
        'Abliterado de 14B con razonamiento Qwen3: el general sin filtro de gama media. '
        'Necesita 20 GB de memoria. Sin filtro de contenido.', uncensored=True,
        sha256='b36d0edb573c2562d8e45e839aa8e3f2c559640b42bf4eb5d2a562d2e3fa9401'),
    'sin-filtro-r1-14b': _entry(
        'MATEO Sin filtro R1 14B', 'DeepSeek', 'uncensored', 'mateo-sin-filtro-r1-14b-q4_k_m.gguf',
        R1_14B_ABLITERATED + 'DeepSeek-R1-Distill-Qwen-14B-abliterated.Q4_K_M.gguf', 8.37, 20,
        'Apache-2.0', 'mradermacher/DeepSeek-R1-Distill-Qwen-14B-abliterated-GGUF',
        'Abliterado de razonamiento: piensa paso a paso antes de responder, sin llegar a los '
        '32B. Necesita 20 GB de memoria. Sin filtro de contenido.', uncensored=True,
        sha256='cfe01f42573013081f402f4b129a3149e7518c2f7d942149bb1b4ea192b292b0'),
    'sin-filtro-qwen3-thinking-30b': _entry(
        'MATEO Sin filtro Qwen3 Thinking 30B', 'Qwen3', 'uncensored', 'mateo-sin-filtro-qwen3-thinking-30b-q4_k_m.gguf',
        QWEN3_THINKING_30B_ABLITERATED + 'Huihui-Qwen3-30B-A3B-Thinking-2507-abliterated.Q4_K_M.gguf', 17.28, 24,
        'Apache-2.0', 'mradermacher/Huihui-Qwen3-30B-A3B-Thinking-2507-abliterated-GGUF',
        'Abliterado MoE de 30B con razonamiento: solo ~3B activos por token y piensa antes de '
        'responder. Necesita 24 GB de memoria. Sin filtro de contenido.', uncensored=True,
        sha256='974b9bfa0934eee3676b9270e78023224145b0ba3a3b8b11afb6baba2ef8eaee'),
}

# Alias retro-compatible. Con el catálogo unificado ya no hay dos listas
# distintas (los "destacados" y el "catálogo"), así que apunta al mismo dict.
CATALOG = MODELS_CATALOG


# [1.7.64] Modelo chico por defecto al primer arranque (plan post-MiroFish
# aprobado por Mateo): el más ligero útil del catálogo ya existente, para
# que la primera descarga sea de 1,2 GB y no de 5-8 GB. Los modelos grandes
# siguen opcionales en la pestaña Modelos. Solo se ofrece cuando no hay
# ningún modelo instalado (firstRun): si ya hay modelo elegido, no se pisa.
DEFAULT_FIRST_MODEL_ID = 'mini-general'


def requisitos_modelo(entry):
    """Requisitos honestos derivados de los datos reales del catálogo.

    - RAM mínima: la ya declarada en el catálogo (`min_ram_gb`), que cubre
      el GGUF (`size_gb`) más sistema, contexto y motor.
    - RAM recomendada: el siguiente tamaño estándar de equipo por encima de
      1,5× la mínima (margen para usar el PC mientras responde).
    - VRAM para GPU completa: el GGUF entero más ~1 GB de contexto/cómputo;
      es una estimación y se etiqueta como tal en la interfaz.
    - CPU: cualquier modelo corre solo en CPU si la RAM alcanza la mínima;
      a más tamaño, más lento. Sin GPU no hay requisito de VRAM.
    """
    size = float(entry.get('size_gb') or 0)
    min_ram = int(entry.get('min_ram_gb') or 0)
    estandar = [8, 16, 24, 32, 48, 64, 96, 128]
    recomendada = next((n for n in estandar if n >= min_ram * 1.5), 128)
    return {
        'ram_min_gb': min_ram,
        'ram_recomendada_gb': recomendada,
        'vram_gpu_completa_gb': round(size + 1, 1),
        'corre_en_cpu': True,
    }


def tabla_requisitos():
    """Tabla por tamaño para la interfaz, con representantes reales del
    catálogo (sin cifras inventadas: salen de `requisitos_modelo`)."""
    representantes = ['mini-general', 'balanced-general', 'qwen3-8b',
                      'qwen3-14b', 'qwen3-32b']
    filas = []
    for model_id in representantes:
        entry = MODELS_CATALOG[model_id]
        fila = {'id': model_id, 'label': entry['label'],
                'size_gb': entry['size_gb']}
        fila.update(requisitos_modelo(entry))
        filas.append(fila)
    return filas


def catalog_entries():
    """Catálogo listo para enviar a la interfaz, ordenado por familia y tamaño."""
    order = {'light': 0, 'general': 1, 'coder': 2, 'reasoning': 3, 'vision': 4, 'uncensored': 5}
    items = []
    for model_id, entry in MODELS_CATALOG.items():
        item = dict(entry)
        item['id'] = model_id
        item.pop('files', None)  # la interfaz no necesita las URLs
        item['requisitos'] = requisitos_modelo(entry)
        item['default_first'] = model_id == DEFAULT_FIRST_MODEL_ID
        items.append(item)
    items.sort(key=lambda x: (x['family'], order.get(x['kind'], 9), x['size_gb']))
    return items


def nombres_sin_auto_seleccion():
    """Nombres instalados (sin `.gguf`) de los modelos que NUNCA se
    auto-seleccionan: los kind='uncensored'.

    [1.7.4 H-02] El router (`core/router.py`) trabaja con nombres
    instalados, que son el `target` del catálogo sin la extensión (ver
    `mmproj_path_for`, mismo convenio). Como el router elige por nombre
    y no por kind, esta correspondencia es lo que le permite excluir a
    los sin filtro de la auto-selección: un modelo sin filtro solo se
    usa cuando el usuario lo elige a mano. Si una entrada no termina en
    `.gguf` se ignora, para no inventar un nombre instalado."""
    return {
        entry['target'][:-len('.gguf')]
        for entry in MODELS_CATALOG.values()
        if entry.get('kind') == 'uncensored'
        and entry['target'].endswith('.gguf')
    }


# ============================================================ visión (1.5.0)
# Tamaños mínimos que demuestran que el modelo de visión y su proyector no
# llegaron truncados: un HTML de error pesa KB y un GGUF a medias pesa poco.
# Igual que `voice_status` exige `min_bytes` para el modelo de voz, aquí no
# basta con que el archivo exista. Valores reales (API de HuggingFace,
# 2026-12-02): modelo Q4_K_M 4,36 GB, mmproj f16 1,26 GB; los mínimos se
# dejan con margen por debajo para no rechazar una cuantización futura
# algo más pequeña del mismo modelo.
VISION_MODEL_MIN_BYTES = 3_000_000_000
VISION_MMPROJ_MIN_BYTES = 1_000_000_000
# Etiqueta que enseñan los mensajes de error cuando falta el modelo de
# visión. Es la misma que la entrada del catálogo, para no inventar nombres.
VISION_LABEL = 'MATEO Visión Qwen2-VL 7B'


def vision_entries():
    """Entradas del catálogo marcadas como modelo de visión."""
    return {model_id: entry for model_id, entry in MODELS_CATALOG.items()
            if entry.get('vision')}


def mmproj_path_for(model_name):
    """Ruta donde debe estar el proyector (mmproj) de un modelo de visión.

    Acepta el nombre del modelo con o sin `.gguf`. Devuelve None si el modelo
    no es de visión. No comprueba que el archivo exista: eso lo decide quien
    llama (el motor arranca sin `--mmproj` si falta; el envío con imagen lo
    rechaza antes)."""
    stem = str(model_name or '').strip()
    if stem.lower().endswith('.gguf'):
        stem = stem[:-5]
    for entry in MODELS_CATALOG.values():
        if not entry.get('vision') or not entry.get('mmproj'):
            continue
        if entry['target'][:-5] == stem or entry['target'] == stem:
            return MODELS / entry['mmproj']['target']
    return None


def vision_status():
    """Estado del modelo de visión para la interfaz y para el envío con imagen.

    `ready` solo es True cuando están los DOS archivos: el modelo y su
    proyector. Con el modelo solo, llama-server arranca pero no acepta
    imágenes, así que tratarlo como listo mentiría al usuario. Y no basta
    con que existan: un archivo truncado o casi vacío (una descarga cortada
    o una página de error guardada como .gguf) también cuenta como no
    instalado, igual que hace `voice_status` con `min_bytes`."""
    status = {'ready': False, 'model': '', 'label': VISION_LABEL,
              'model_installed': False, 'mmproj_installed': False}
    for entry in MODELS_CATALOG.values():
        if not entry.get('vision') or not entry.get('mmproj'):
            continue
        model_path = MODELS / entry['target']
        mmproj_path = MODELS / entry['mmproj']['target']
        model_ok = model_path.is_file() and model_path.stat().st_size >= VISION_MODEL_MIN_BYTES
        mmproj_ok = mmproj_path.is_file() and mmproj_path.stat().st_size >= VISION_MMPROJ_MIN_BYTES
        if model_ok and not status['model']:
            status['model'] = entry['target'][:-5]
        # Cada archivo se reporta por separado: un mmproj válido no deja de
        # estar instalado porque el modelo esté truncado, y viceversa.
        status['model_installed'] = status['model_installed'] or model_ok
        status['mmproj_installed'] = status['mmproj_installed'] or mmproj_ok
        if model_ok and mmproj_ok:
            status.update({'ready': True, 'model': entry['target'][:-5],
                           'model_installed': True, 'mmproj_installed': True})
            return status
    return status


# Qué modelo del catálogo encaja con cada perfil de hardware. El perfil ya
# tiene en cuenta la VRAM, y la VRAM es lo que determina la *velocidad*: sin
# GPU, un 32B Q4 cabe en 32 GB de RAM pero genera a 2-3 tokens/s, así que
# recomendarlo sería un mal consejo. Elegir por perfil y no solo por tamaño
# evita exactamente eso.
PROFILE_CHOICES = {
    'Básico': {'general': 'balanced-general', 'coder': 'balanced-coder', 'reasoning': 'balanced-general'},
    'Equilibrado': {'general': 'qwen3-8b', 'coder': 'coder-7b', 'reasoning': 'r1-qwen3-8b'},
    'Recomendado': {'general': 'qwen3-14b', 'coder': 'coder-14b', 'reasoning': 'r1-distill-14b'},
    'Avanzado': {'general': 'qwen3-14b', 'coder': 'coder-14b', 'reasoning': 'r1-distill-14b'},
    'Extremo': {'general': 'qwen3-32b', 'coder': 'coder-14b', 'reasoning': 'r1-distill-14b'},
}


def recommended_id(hardware, kind='general'):
    """Id del catálogo más adecuado para el hardware detectado.

    Primero se usa el perfil (que ya pondera RAM y VRAM, es decir, capacidad y
    velocidad). Si no hay perfil —por ejemplo al llamar desde una prueba o al
    instalar sin detección— se cae a una heurística por tamaño, exigiendo un
    margen sobre la memoria disponible: hay que dejar sitio al sistema, al
    contexto y al propio motor."""
    hardware = hardware or {}
    profile = hardware.get('profile')
    name = profile.get('name') if isinstance(profile, dict) else None
    table = PROFILE_CHOICES.get(name)
    if table:
        return table.get(kind) or table['general']

    candidates = [e for e in MODELS_CATALOG.values() if e['kind'] == kind] or list(MODELS_CATALOG.values())
    smallest = min(candidates, key=lambda e: e['size_gb'])
    available = max(float(hardware.get('ram_gb') or 0), float(hardware.get('vram_gb') or 0))
    if not available:
        return _id_of(smallest)
    budget = available * 0.7
    for entry in sorted(candidates, key=lambda e: e['size_gb'], reverse=True):
        if entry['size_gb'] <= budget:
            return _id_of(entry)
    return _id_of(smallest)


def _id_of(entry):
    return next(model_id for model_id, value in MODELS_CATALOG.items() if value is entry)


# ============================================================================
# Búsqueda en HuggingFace
# ============================================================================
def _clean_repo_id(repo_id):
    """Valida un id de repositorio. Se usa dentro de una URL, así que se exige
    la forma exacta "usuario/modelo" y se rechaza cualquier otra cosa."""
    value = str(repo_id or '').strip()
    if not REPO_ID_RE.match(value):
        raise ValueError('Identificador de repositorio no válido. Debe tener la forma "usuario/modelo".')
    if '..' in value:
        raise ValueError('Identificador de repositorio no válido.')
    return value


def _clean_filename(name):
    """Valida el nombre de archivo dentro de un repositorio. Se admiten
    subcarpetas (algunos repos organizan las cuantizaciones así) pero nunca
    rutas que se salgan del repositorio."""
    value = str(name or '').strip()
    if not SAFE_FILENAME_RE.match(value) or '..' in value or value.startswith('/'):
        raise ValueError('Nombre de archivo no válido.')
    if not value.lower().endswith('.gguf'):
        raise ValueError('Solo se pueden instalar archivos .gguf.')
    return value


def search_huggingface(query, limit=25):
    """Busca repositorios de modelos GGUF en HuggingFace.

    Esto es lo que hace que el catálogo no se quede obsoleto: en vez de
    depender de una lista escrita a mano que caduca cada pocos meses, el
    usuario busca y encuentra lo que haya publicado hoy."""
    query = str(query or '').strip()
    if not query:
        return []
    try:
        # (1.6.8) `stream=True` + `with`: sin él `requests` descarga el
        # cuerpo entero al llamar a `get()` y el tope de `leer_json` no
        # puede frenar un cuerpo gigante; con stream el cuerpo pasa por
        # `iter_content` con tope y la conexión se cierra seguro.
        with requests.get(HUGGINGFACE_API, timeout=25, headers=HEADERS, stream=True, params={
            'search': query, 'filter': 'gguf', 'sort': 'downloads',
            'direction': -1, 'limit': max(1, min(int(limit), 50)),
        }) as response:
            response.raise_for_status()
            # (D-02) El JSON se valida en el módulo compartido: tamaño declarado
            # y JSON válido. Sin `esperado=list` a propósito: si HuggingFace
            # devuelve otra forma (un dict de error con 200), se tolera y se
            # devuelve [] en vez de romper la búsqueda (ver el bucle de abajo).
            raw = leer_json(response, 'HuggingFace')
    except RequestException as exc:
        raise RuntimeError(_http_message(exc))
    except RespuestaExternaError as exc:
        raise RuntimeError(str(exc))
    results = []
    for item in raw if isinstance(raw, list) else []:
        repo_id = item.get('id')
        if not repo_id or not REPO_ID_RE.match(str(repo_id)):
            continue
        results.append({
            'id': str(repo_id),
            'downloads': int(item.get('downloads') or 0),
            'likes': int(item.get('likes') or 0),
            'gated': bool(item.get('gated')),
            'updated': str(item.get('lastModified') or '')[:10],
        })
    return results


def list_repo_files(repo_id, limit=200):
    """Lista los .gguf de un repositorio con su tamaño real, de menor a mayor."""
    repo = _clean_repo_id(repo_id)
    try:
        # (1.6.8) `stream=True` + `with`: ver el comentario en la búsqueda
        # de arriba; sin stream el tope de `leer_json` llega tarde.
        with requests.get(f'{HUGGINGFACE_API}/{repo}', timeout=25,
                          headers=HEADERS, stream=True, params={'blobs': 'true'}) as response:
            response.raise_for_status()
            # (D-02) JSON validado en el módulo compartido (tamaño, JSON válido,
            # forma de diccionario: después se usa `data.get('siblings')`).
            data = leer_json(response, 'HuggingFace', esperado=dict)
    except RequestException as exc:
        raise RuntimeError(_http_message(exc))
    except RespuestaExternaError as exc:
        raise RuntimeError(str(exc))
    files = []
    for sibling in data.get('siblings') or []:
        name = sibling.get('rfilename', '')
        if not name.lower().endswith('.gguf') or '..' in name:
            continue
        size = sibling.get('size')
        files.append({
            'name': name,
            'size_gb': round(size / 1024 ** 3, 2) if size else None,
            'bytes': size or 0,
            # SHA-256 publicado por HuggingFace (`lfs.oid`) o None si el
            # archivo no está en LFS: `install_from_repo` lo usa para
            # verificar la descarga (S-03).
            'sha256': _lfs_sha256(sibling),
            # El proyector de visión (mmproj) no es un modelo por sí solo.
            'vision_projector': 'mmproj' in name.lower(),
            'parts': bool(re.search(r'-\d{5}-of-\d{5}\.gguf$', name)),
        })
    files.sort(key=lambda x: x['bytes'] or 0)
    return {
        'id': repo,
        'license': str((data.get('cardData') or {}).get('license') or ''),
        'gated': bool(data.get('gated')),
        'files': files[:limit],
    }


# ============================================================================
# GGUF
# ============================================================================
# Tipos de valor de los metadatos GGUF (especificación oficial).
_GGUF_TYPES = {0: ('B', 1), 1: ('b', 1), 2: ('H', 2), 3: ('h', 2), 4: ('I', 4),
               5: ('i', 4), 6: ('f', 4), 7: ('?', 1), 10: ('Q', 8), 11: ('q', 8), 12: ('d', 8)}


def _read_string(handle):
    length = struct.unpack('<Q', handle.read(8))[0]
    if length > 1_000_000:
        raise ValueError('Cadena de metadatos demasiado larga.')
    return handle.read(length).decode('utf-8', errors='replace')


def _skip_value(handle, value_type):
    if value_type == 8:  # STRING
        return _read_string(handle)
    if value_type == 9:  # ARRAY
        item_type = struct.unpack('<I', handle.read(4))[0]
        count = struct.unpack('<Q', handle.read(8))[0]
        if count > 100_000:
            raise ValueError('Array de metadatos demasiado grande.')
        if item_type == 8:
            for _ in range(count):
                _read_string(handle)
        else:
            fmt, size = _GGUF_TYPES.get(item_type, ('B', 1))
            handle.read(size * count)
        return None
    fmt, size = _GGUF_TYPES.get(value_type, ('B', 1))
    raw = handle.read(size)
    if not raw:
        return None
    return struct.unpack('<' + fmt, raw)[0]


def read_gguf_metadata(path, max_keys=64):
    """Lee las primeras claves de un GGUF para saber qué modelo es realmente.

    Es la forma más barata de comprobar que una descarga de varios GB llegó
    bien: si el archivo no empieza por la firma `GGUF`, no es un modelo, y si
    lo es, aquí sacamos la arquitectura y el nombre oficial sin cargarlo en
    memoria (un GGUF de 5 GB se lee en unos milisegundos)."""
    meta = {'valid': False, 'architecture': '', 'name': '', 'quantization': '', 'version': None}
    try:
        with open(path, 'rb') as handle:
            if handle.read(4) != GGUF_MAGIC:
                return meta
            meta['valid'] = True
            meta['version'] = struct.unpack('<I', handle.read(4))[0]
            struct.unpack('<Q', handle.read(8))[0]  # tensor_count
            kv_count = struct.unpack('<Q', handle.read(8))[0]
            for _ in range(min(kv_count, max_keys)):
                key = _read_string(handle)
                value_type = struct.unpack('<I', handle.read(4))[0]
                if key == 'general.architecture':
                    meta['architecture'] = str(_skip_value(handle, value_type) or '')
                elif key == 'general.name':
                    meta['name'] = str(_skip_value(handle, value_type) or '')
                else:
                    _skip_value(handle, value_type)
                if meta['architecture'] and meta['name']:
                    break
    except Exception:
        return meta
    return meta


def verify_gguf(path):
    """Comprueba que un archivo descargado es un GGUF real y lo bastante
    grande. Lanza con un mensaje claro si no lo es."""
    path = Path(path)
    if not path.exists():
        raise RuntimeError(f'No se descargó {path.name}.')
    if path.stat().st_size < MIN_GGUF_BYTES:
        raise RuntimeError(f'{path.name} ocupa solo {path.stat().st_size} bytes: la descarga '
                           'llegó incompleta o el enlace devolvió una página de error. Inténtalo de nuevo.')
    with open(path, 'rb') as handle:
        if handle.read(4) != GGUF_MAGIC:
            raise RuntimeError(f'{path.name} no es un archivo GGUF válido (firma incorrecta). '
                               'El enlace puede haber cambiado; revisa el catálogo.')
    return True


# ============================================================================
# Elección del runtime CUDA
# ============================================================================
def _cuda_version(name):
    """(mayor, menor) de un nombre tipo `...-cuda-12.4-x64.zip`."""
    match = re.search(r'cuda-(\d+)\.(\d+)', str(name or ''))
    return (int(match.group(1)), int(match.group(2))) if match else (0, 0)


def _cuda_rank(item, compute_cap=0):
    """Ordena los builds CUDA: primero los compatibles con esta GPU y, entre
    ellos, el más moderno.

    Antes se prefería siempre 12.4 por ser «el más probado». Eso es justo lo
    que no hay que hacer con una RTX 50 (Blackwell, sm_120): los builds CUDA
    12.4 no traen kernels para esa arquitectura, así que el motor acaba en
    CPU o cierra al arrancar. Y al revés: CUDA 13 dejó de soportar Pascal,
    así que en una GTX 10xx hay que quedarse en la rama 12.
    """
    version = _cuda_version(item.get('name', ''))
    major, minor = version
    too_old = compute_cap >= 12.0 and version < (12, 8)
    too_new = 0 < compute_cap < 7.0 and major >= 13
    return (1 if (too_old or too_new) else 0, -major, -minor, item.get('name', ''))


def _sha256_file(path):
    """SHA-256 de un archivo, leyendo por bloques."""
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


# ============================================================================
# Verificación de paquetes de GitHub (S-02)
# ============================================================================
# Los releases de llama.cpp NO publican un archivo .sha256 ni firmas
# (.sig/.asc): comprobado 2026-12-03 contra la API de GitHub (3 releases
# recientes, 38 assets cada uno; ningún asset se llama *sha*, *sig* ni
# *sum*). Lo que SÍ publica la API es, por cada asset, el campo `digest`
# con el SHA-256 del archivo subido (``sha256:<64 hex>``, el mismo que la
# página de la release ofrece con el botón «copiar checksum»). Ese es el
# hash confiable que se exige aquí.
#
# Límite honesto, no oculto: el `digest` viene en la MISMA respuesta de la
# API que el enlace de descarga (api.github.com por TLS), así que protege
# contra corrupción en tránsito, descargas truncadas y espejos falsos,
# pero NO contra una cuenta de GitHub comprometida que suba un binario
# malicioso con su propio digest. No hay un segundo canal independiente
# que publicar para llama.cpp; la única verificación más fuerte sería
# fijar el hash en el código para una release concreta, lo que dejaría de
# instalar versiones nuevas. El mismo modelo de confianza lo documenta
# services/voice.py para whisper.cpp.
LLAMA_ZIP_URL_RE = re.compile(
    r'^https://github\.com/ggml-org/llama\.cpp/releases/download/[^/]+/[^/]+\.zip$')


def _asset_sha256(asset):
    """SHA-256 publicado por GitHub para un asset (`digest`), o None si no
    viene o no tiene forma válida. Sin un hash verificable, un ejecutable
    no se instala: ver `install_runtime`."""
    digest = str((asset or {}).get('digest') or '')
    if not digest.startswith('sha256:'):
        return None
    value = digest.split(':', 1)[1].strip().lower()
    return value if re.fullmatch(r'[0-9a-f]{64}', value) else None


def _verify_runtime_archive(archive, asset):
    """Comprueba un ZIP de llama.cpp ANTES de extraer nada de él: tamaño
    publicado por GitHub, CRC de cada entrada (`testzip`) y que contenga
    `llama-server.exe`. El SHA-256 ya lo comprobó `_download` contra el
    `digest` del asset; esto añade la integridad interna del ZIP (un ZIP
    con el hash correcto pero truncado no existe: el hash lo delataría,
    pero el CRC detecta además un ZIP mal formado antes de tocar disco)."""
    archive = Path(archive)
    expected_size = asset.get('size') if isinstance(asset, dict) else None
    if isinstance(expected_size, int) and expected_size > 0:
        size = archive.stat().st_size
        if size != expected_size:
            raise RuntimeError(
                f'El paquete {archive.name} ocupa {size} bytes y GitHub publicó '
                f'{expected_size}: la descarga llegó incompleta o manipulada. '
                'Inténtalo de nuevo.')
    with zipfile.ZipFile(archive) as z:
        bad = z.testzip()
        if bad is not None:
            raise RuntimeError(
                f'El paquete {archive.name} está corrupto (CRC de {bad}). '
                'Inténtalo de nuevo.')
        names = z.namelist()
    if not any(name.rsplit('/', 1)[-1].lower() == 'llama-server.exe' for name in names):
        raise RuntimeError('El paquete descargado no contiene llama-server.exe.')
    return True


def _lfs_sha256(sibling):
    """SHA-256 (`lfs.oid`) de un archivo de HuggingFace, o None si el repo
    no lo publica (archivos pequeños no guardados en LFS no tienen `oid`)."""
    lfs = (sibling or {}).get('lfs') or {}
    value = str(lfs.get('sha256') or '').lower()
    return value if re.fullmatch(r'[0-9a-f]{64}', value) else None


def hf_file_sha256(repo_id, filename):
    """SHA-256 publicado por HuggingFace para un archivo concreto de un
    repositorio, o None si no hay hash publicado o no se pudo consultar.

    Es el `lfs.oid` del árbol del repo (API `.../api/models/{repo}` con
    `blobs=true`): el mismo hash que el catálogo declara para sus modelos
    (comprobado: para Qwen/Qwen3-8B-GGUF el `lfs.oid` de
    `Qwen3-8B-Q4_K_M.gguf` es el hash del catálogo). Devuelve None —nunca
    lanza— cuando el archivo no está en LFS o la API no responde: quien
    llama decide entonces si instala sin verificación criptográfica (con
    aviso en auditoría) o aborta. No inventa hashes."""
    try:
        repo = _clean_repo_id(repo_id)
        name = _clean_filename(filename)
    except ValueError:
        return None
    try:
        # (1.6.8) `stream=True` + `with`: igual que en `list_repo_files`.
        with requests.get(f'{HUGGINGFACE_API}/{repo}', timeout=25,
                          headers=HEADERS, stream=True, params={'blobs': 'true'}) as response:
            response.raise_for_status()
            # (D-02) JSON validado en el módulo compartido; un JSON roto aquí
            # es «sin hash publicado», no un error: se devuelve None.
            data = leer_json(response, 'HuggingFace', esperado=dict)
    except (RequestException, RespuestaExternaError):
        return None
    for sibling in data.get('siblings') or []:
        if sibling.get('rfilename') == name:
            return _lfs_sha256(sibling)
    return None


class Installer:
    def __init__(self, progress=lambda *_: None):
        self.progress = progress
        self._last_emit = 0.0
        self._last_pct = -1

    def _report(self, label, done, total, force=False):
        """Emite progreso como mucho cada 250 ms o cuando cambia el porcentaje.
        Antes se emitía una señal de Qt por cada bloque de 1 MB: en un GGUF de
        5 GB eso son 5000 señales cruzando el puente web hasta JavaScript, que
        dejaban la interfaz a tirones justo mientras se descarga."""
        now = time.monotonic()
        pct = int(done * 100 / total) if total else -1
        if not force and now - self._last_emit < 0.25 and pct == self._last_pct:
            return
        self._last_emit = now
        self._last_pct = pct
        self.progress(label, done, total)

    def _download(self, url, target, label, expected_sha256=None):
        """Descarga con reanudación (Range) si ya existe un .part de un intento
        previo, y registra el SHA-256 del archivo final para trazabilidad.

        Si el catálogo declara un `expected_sha256`, se compara y se aborta la
        instalación cuando no coincide: sin esta comprobación, un archivo
        manipulado en tránsito pasaba directamente al motor. Cuando no hay hash
        publicado, el hash queda en un `.sha256` junto al archivo y en el log de
        auditoría para poder contrastarlo a mano antes de firmar una release
        (ver PUBLIC_RELEASE_CHECKLIST.md)."""
        target = Path(target)
        temp = target.with_suffix(target.suffix + '.part')
        target.parent.mkdir(parents=True, exist_ok=True)
        last_error = None
        for attempt in range(1, MAX_RETRIES + 1):
            resume_from = temp.stat().st_size if temp.exists() else 0
            headers = dict(HEADERS)
            mode = 'wb'
            if resume_from:
                headers['Range'] = f'bytes={resume_from}-'
                mode = 'ab'
            try:
                with requests.get(url, stream=True, timeout=(15, 300), headers=headers, allow_redirects=True) as response:
                    if resume_from and response.status_code != 206:
                        # El servidor no soporta reanudar: reiniciamos desde cero.
                        resume_from = 0
                        mode = 'wb'
                    response.raise_for_status()
                    total = resume_from + int(response.headers.get('content-length', 0) or 0)
                    done = resume_from
                    self._report(label, done, total, force=True)
                    with temp.open(mode) as output:
                        for chunk in response.iter_content(1024 * 1024):
                            if not chunk:
                                continue
                            output.write(chunk)
                            done += len(chunk)
                            self._report(label, done, total)
                    # (1.7.17, C-M1) Un corte limpio de conexion deja un
                    # archivo corto sin excepcion: iter_content termina y el
                    # archivo pasaba a os.replace. Si el servidor declaro
                    # Content-Length y no llego todo, es un fallo y se
                    # reintenta (el except de abajo) en vez de instalarlo.
                    if total > 0 and done < total:
                        raise RequestException(
                            f'La descarga quedo incompleta: se recibieron '
                            f'{done} de {total} bytes.')
                break
            except (Timeout, ReqConnError, RequestException) as exc:
                last_error = exc
                if attempt < MAX_RETRIES:
                    wait = BACKOFF_BASE * (2 ** (attempt - 1))
                    self._report(label, temp.stat().st_size if temp.exists() else 0, 0, force=True)
                    time.sleep(wait)
                    continue
        else:
            # (1.7.17, C-M1) El truncado merece su propio mensaje: el
            # generico de red («no se pudo completar la peticion») no dice
            # que la descarga quedo a medias tras varios intentos.
            if last_error is not None and 'incompleta' in str(last_error):
                raise RuntimeError(str(last_error))
            raise RuntimeError(_http_message(last_error) if last_error else 'La descarga falló tras varios intentos.')

        if not temp.exists() or temp.stat().st_size < 1024:
            temp.unlink(missing_ok=True)
            raise RuntimeError('La descarga no recibió datos suficientes. Verifica el enlace e inténtalo de nuevo.')
        os.replace(temp, target)

        digest = hashlib.sha256()
        with target.open('rb') as f:
            for block in iter(lambda: f.read(1024 * 1024), b''):
                digest.update(block)
        checksum = digest.hexdigest()
        if expected_sha256:
            if checksum.lower() != str(expected_sha256).lower():
                target.unlink(missing_ok=True)
                audit('download_checksum_mismatch', f'{target.name}:{checksum}')
                raise RuntimeError('La verificación de integridad falló: el archivo descargado no coincide '
                                   'con el hash publicado. Se ha descartado por seguridad.')
            audit('download_checksum_ok', target.name)
        target.with_name(target.name + '.sha256').write_text(f'{checksum}  {target.name}\n', encoding='utf-8')
        audit('download_sha256', f'{target.name}:{checksum}')
        self._report(label, 1, 1, force=True)
        return target

    def _safe_extract(self, archive, destination, budget=None):
        """Extrae un ZIP de runtime en `destination` con topes anti-bomba.

        `budget` es un `ExtractionBudget` compartido entre todos los ZIP
        de la misma instalación (ver `install_runtime`): si no se pasa,
        se crea uno nuevo para esta sola extracción. Además del tope por
        paquete, el total declarado se comprueba contra el presupuesto
        ANTES de extraer nada y los bytes reales escritos se van cargando
        en él entrada por entrada, así que dos paquetes que juntos
        superen el tope compartido se frenan aunque cada uno cumpla su
        máximo individual.

        Dos fases, sin `extractall()` (que usa el nombre crudo del ZIP y
        en Windows los `\\` vuelven a ser separadores):

        1. Validación COMPLETA antes de extraer nada, leyendo solo el
           directorio central: rutas que escapan del destino, separadores
           de Windows, enlaces simbólicos, nombres duplicados o vacíos, y
           los tres topes estructurales (`MAX_RUNTIME_ZIP_*`: total
           descomprimido, número de entradas y tamaño individual). Si el
           paquete supera cualquier tope, se rechaza entero y no se
           escribe ni un archivo.
        2. Extracción entrada por entrada, escribiendo a mano sobre la
           ruta ya validada y re-comprobando los topes con los bytes
           REALES escritos: la cabecera central de un ZIP fabricado a
           mano puede mentir sobre `file_size` (declarar poco y expandir
           mucho), así que el total declarado no basta por sí solo. Si un
           tope se supera a mitad, se aborta y se borra el archivo parcial.
        """
        destination = Path(destination).resolve()
        if budget is None:
            budget = ExtractionBudget()
        with zipfile.ZipFile(archive) as z:
            infos = z.infolist()
            if len(infos) > MAX_RUNTIME_ZIP_ENTRADAS:
                raise RuntimeError(
                    f'El paquete trae {len(infos)} entradas (máximo '
                    f'{MAX_RUNTIME_ZIP_ENTRADAS}): su estructura es anómala.')
            total_declarado = 0
            vistos = set()
            for item in infos:
                # zipfile.extractall() normaliza "..", pero no debe confiarse
                # en él para archivos con separadores Windows ni en entradas
                # que intenten crear enlaces simbólicos. Un paquete de runtime
                # es código ejecutable y cualquier escape del staging dir sería
                # una escritura arbitraria fuera del área temporal.
                name = item.filename.replace('\\', '/')
                if not name:
                    raise RuntimeError(
                        'El paquete trae una entrada sin nombre: su '
                        'estructura es anómala.')
                mode = (item.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise RuntimeError('El paquete contiene un enlace simbólico no permitido.')
                if name in vistos:
                    raise RuntimeError(
                        'El paquete trae entradas duplicadas: su estructura '
                        'es anómala.')
                vistos.add(name)
                target = (destination / name).resolve()
                try:
                    target.relative_to(destination)
                except ValueError:
                    raise RuntimeError('El paquete contiene una ruta insegura.')
                if item.file_size > MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES:
                    raise RuntimeError(
                        f'El paquete trae el archivo {name} con '
                        f'{item.file_size // (1024 * 1024)} MB descomprimidos '
                        f'(máximo {MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES // (1024 * 1024)} MB).')
                total_declarado += item.file_size
                if total_declarado > MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES:
                    raise RuntimeError(
                        'El paquete se expandiría a más de '
                        f'{MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES // (1024 * 1024)} MB '
                        'descomprimidos: demasiado grande para extraerlo con seguridad.')
            # [1.6.9 hallazgo 6] Tope COMPARTIDO: el total declarado de
            # este paquete, sumado a lo ya extraído en esta instalación,
            # no puede pasar del presupuesto. Se comprueba antes de
            # escribir nada: si salta aquí, el destino queda intacto.
            budget.comprobar(total_declarado)
            total_real = 0
            for item in infos:
                name = item.filename.replace('\\', '/')
                target = (destination / name).resolve()
                if name.endswith('/'):
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                escrito = 0
                try:
                    with z.open(item, 'r') as origen, target.open('wb') as salida:
                        while True:
                            bloque = origen.read(1024 * 1024)
                            if not bloque:
                                break
                            salida.write(bloque)
                            escrito += len(bloque)
                            total_real += len(bloque)
                            # [1.6.9 hallazgo 6] Los bytes REALES también
                            # cargan al presupuesto compartido: una cabecera
                            # que miente por lo bajo no puede colar bytes
                            # extra sumando paquetes.
                            budget.consumir(len(bloque))
                            if (escrito > MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES
                                    or total_real > MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES):
                                raise RuntimeError(
                                    'El paquete se expande más de lo declarado '
                                    '(máximo '
                                    f'{MAX_RUNTIME_ZIP_DESCOMPRIMIDO_BYTES // (1024 * 1024)} MB '
                                    'descomprimidos): se aborta la extracción.')
                except Exception:
                    # Cualquier fallo a mitad (tope superado, CRC roto...)
                    # no deja un archivo parcial en el staging.
                    target.unlink(missing_ok=True)
                    raise

    def _move_with_sidecar(self, source, target):
        """Sustitución atómica de un archivo ya validado (`os.replace`, mismo
        sistema de archivos) junto con su `.sha256`. El destino anterior,
        si lo había, queda sustituido de una vez: nunca queda un archivo a
        medias ni un hash que no corresponda al archivo."""
        source, target = Path(source), Path(target)
        os.replace(source, target)
        sidecar = Path(str(source) + '.sha256')
        if sidecar.exists():
            os.replace(sidecar, Path(str(target) + '.sha256'))

    def _find_assets(self, cuda, compute_cap=0):
        """Busca el paquete de llama.cpp para Windows en los releases de
        GitHub. Los nombres reales son del estilo:
          llama-b11026-bin-win-cuda-12.4-x64.zip
          llama-b11026-bin-win-cpu-x64.zip
          cudart-llama-bin-win-cuda-12.4-x64.zip
        Reintentamos la llamada a la API (rate-limit sin token = 60/hora) y
        si GitHub la bloquea, damos un mensaje claro en vez de "403 Client
        Error" críptico."""
        last_error = None
        releases = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                # (1.6.8) `stream=True` + `with`: sin él `requests`
                # descarga el cuerpo entero al llamar a `get()` y el tope
                # de `leer_json` no puede frenar un cuerpo gigante.
                with requests.get(GITHUB_RELEASES, timeout=25, headers=HEADERS, stream=True) as response:
                    response.raise_for_status()
                    # (D-02) JSON validado en el módulo compartido (tamaño, JSON
                    # válido, forma de lista).
                    releases = leer_json(response, 'GitHub', esperado=list)
                break
            except (Timeout, ReqConnError, RequestException, RespuestaExternaError) as exc:
                last_error = exc
                if attempt < MAX_RETRIES:
                    time.sleep(BACKOFF_BASE * (2 ** (attempt - 1)))
                    continue
        if releases is None:
            raise RuntimeError(_http_message(last_error) if last_error else 'No se pudo consultar la API de GitHub.')

        for release in releases:
            assets = release.get('assets', [])

            def matches(item, *terms):
                name = item.get('name', '').lower()
                return name.endswith('.zip') and all(term in name for term in terms)

            if cuda:
                # Priorizar CUDA 12.4 (el build estable más probado de llama.cpp).
                mains = [x for x in assets if matches(x, 'win', 'cuda', 'x64') and 'cudart' not in x.get('name', '').lower()]
                dlls = [x for x in assets if matches(x, 'win', 'cuda', 'x64') and 'cudart' in x.get('name', '').lower()]

                def _cuda_sort(item):
                    return _cuda_rank(item, compute_cap)
                mains.sort(key=_cuda_sort)
                dlls.sort(key=_cuda_sort)
                if mains:
                    return [mains[0]] + ([dlls[0]] if dlls else [])
            cpus = [x for x in assets if matches(x, 'win', 'x64')
                    and any(k in x.get('name', '').lower() for k in ('cpu', 'avx2'))
                    and 'cuda' not in x.get('name', '').lower()]
            if cpus:
                cpus.sort(key=lambda x: (0 if 'avx2' in x.get('name', '').lower() else 1, x.get('name', '')))
                return [cpus[0]]
        if cuda:
            # Sin build CUDA en ninguna release visible: caer a CPU en vez de
            # fallar. El usuario sin GPU puede seguir usándolo.
            return self._find_assets(False)
        raise RuntimeError('GitHub no publicó un paquete de llama.cpp compatible. Usa "Importar llama-server" como alternativa.')

    def install_runtime(self, cuda=True, compute_cap=0):
        """Instala el motor llama.cpp, con verificación y sin dejar el
        runtime a medias (D-01):

        1. Cada ZIP se descarga con su SHA-256 publicado por GitHub
           (`digest` del asset, S-02). Sin hash verificable, el paquete
           se rechaza ANTES de descargar nada: es código ejecutable.
        2. Antes de extraer, se comprueba el origen exacto (solo
           github.com/ggml-org/llama.cpp), el tamaño publicado y el CRC
           interno del ZIP.
        3. Se extrae a un staging temporal y se valida: tiene que haber
           `llama-server.exe`, al menos una DLL y ningún archivo vacío.
           Las DLL no tienen hash publicado propio: su garantía es venir
           dentro de un ZIP con digest verificado + CRC correcto, y su
           SHA-256 real queda registrado en `runtime.sha256` junto a los
           binarios para contrastarlo después. [1.6.9 hallazgo 6] Todos
           los ZIP de la instalación comparten un `ExtractionBudget`:
           sus bytes reales extraídos se acumulan y si el total supera
           los 3 GiB compartidos la instalación se aborta y el staging
           temporal (`TemporaryDirectory`) se borra entero, sin dejar
           parcial instalado.
        4. Solo entonces se sustituyen los archivos en USER_RUNTIME, uno
           a uno con `os.replace`. Si algo falla a mitad, se restauran
           las versiones anteriores y no queda una mezcla de viejos y
           nuevos. La versión anterior queda además en `runtime.bak`
           (una generación), recuperable con `restore_previous_runtime`.
        Los demás archivos de USER_RUNTIME (Piper, whisper.cpp) no se
        tocan: por eso no se sustituye la carpeta entera."""
        selected = self._find_assets(cuda, compute_cap)
        for item in selected:
            url = item.get('browser_download_url', '')
            if not LLAMA_ZIP_URL_RE.match(url):
                raise RuntimeError(
                    'El enlace del motor local no es el oficial de '
                    'ggml-org/llama.cpp. No se descarga nada de otro origen.')
            if _asset_sha256(item) is None:
                raise RuntimeError(
                    f'GitHub no publicó el SHA-256 de {item.get("name", "el paquete")} '
                    'y es código ejecutable: no se instala sin verificación. '
                    'Inténtalo de nuevo más tarde.')
        USER_RUNTIME.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=USER_RUNTIME.parent,
                                         prefix='.runtime-staging-') as td:
            stage = Path(td) / 'stage'
            stage.mkdir()
            # [1.6.9 hallazgo 6] Un solo presupuesto para TODA la
            # instalación: el tope por paquete (2 GiB) se aplica en cada
            # `_safe_extract`, pero los bytes de los dos ZIP (motor +
            # cudart en CUDA) se acumulan aquí y no pueden sumar más de
            # 3 GiB entre los dos. Si salta, la excepción sube, el
            # `TemporaryDirectory` borra el staging y no queda nada
            # instalado a medias.
            presupuesto = ExtractionBudget()
            for i, item in enumerate(selected):
                archive = self._download(
                    item['browser_download_url'], Path(td) / f'part{i}.zip',
                    'Motor local', expected_sha256=_asset_sha256(item))
                _verify_runtime_archive(archive, item)
                self._safe_extract(archive, stage, presupuesto)
            candidates = sorted(
                p for p in stage.rglob('*')
                if p.is_file() and p.suffix.lower() in {'.exe', '.dll'})
            names = [p.name for p in candidates]
            if len(names) != len(set(names)):
                raise RuntimeError(
                    'El paquete trae archivos con el mismo nombre en varias '
                    'carpetas; no se puede instalar sin ambigüedad.')
            if not any(n.lower() == 'llama-server.exe' for n in names):
                raise RuntimeError('El paquete descargado no contiene llama-server.exe.')
            if not any(n.lower().endswith('.dll') for n in names):
                raise RuntimeError(
                    'El paquete descargado no trae ninguna DLL: el motor no '
                    'arrancaría. Inténtalo de nuevo.')
            for path in candidates:
                if path.stat().st_size == 0:
                    raise RuntimeError(f'El paquete trae vacío el archivo {path.name}.')
            manifest = {p.name: _sha256_file(p) for p in candidates}
            self._install_runtime_files(candidates, manifest)
        audit('runtime_install',
              ('cuda' if cuda else 'cpu') + ' · sha256 verificado contra GitHub')
        return USER_RUNTIME / 'llama-server.exe'

    def _install_runtime_files(self, candidates, manifest):
        """Sustituye los archivos del runtime por los ya validados del
        staging. Guarda la versión anterior COMPLETA en `runtime.bak` (una
        generación): lo que lista el manifiesto actual más lo que se va a
        sustituir, para que `restore_previous_runtime` pueda devolver la
        versión entera, incluidos archivos que la nueva versión ya no trae.
        Si un reemplazo falla a mitad, se restauran las versiones
        anteriores y no queda mezcla de viejos y nuevos."""
        backup_dir = USER_RUNTIME.parent / (USER_RUNTIME.name + '.bak')
        if backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
        backup_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = USER_RUNTIME / 'runtime.sha256'
        previous = set()
        if manifest_path.is_file():
            for line in manifest_path.read_text(encoding='utf-8').splitlines():
                parts = line.split(None, 1)
                if len(parts) == 2:
                    previous.add(parts[1].strip())
        previous |= {p.name for p in candidates}
        replaced, added = [], []
        manifest_had_previous = manifest_path.is_file()
        try:
            for name in sorted(previous):
                source = USER_RUNTIME / name
                if source.is_file():
                    shutil.copy2(source, backup_dir / name)
            for path in candidates:
                dest = USER_RUNTIME / path.name
                if dest.is_file():
                    replaced.append(path.name)
                else:
                    added.append(path.name)
                os.replace(path, dest)
            if manifest_had_previous:
                shutil.copy2(manifest_path, backup_dir / 'runtime.sha256')
            manifest_path.write_text(
                ''.join(f'{digest}  {name}\n'
                        for name, digest in sorted(manifest.items())),
                encoding='utf-8')
        except Exception:
            # Restaurar lo que había: cada paso tolera fallos (un disco
            # lleno a mitad no debe enmascarar el error original). Se
            # COPIA desde el respaldo, no se mueve: la copia anterior
            # tiene que seguir en `runtime.bak` para poder restaurarla
            # después con `restore_previous_runtime`.
            for name in added:
                try:
                    (USER_RUNTIME / name).unlink(missing_ok=True)
                except OSError:
                    pass
            for name in replaced:
                backup = backup_dir / name
                if backup.is_file():
                    try:
                        shutil.copy2(backup, USER_RUNTIME / name)
                    except OSError:
                        pass
            if manifest_had_previous:
                backup = backup_dir / 'runtime.sha256'
                if backup.is_file():
                    try:
                        shutil.copy2(backup, manifest_path)
                    except OSError:
                        pass
            else:
                try:
                    manifest_path.unlink(missing_ok=True)
                except OSError:
                    pass
            audit('runtime_install_rollback',
                  'fallo al instalar el motor; versión anterior restaurada')
            raise

    def restore_previous_runtime(self):
        """Devuelve el runtime a la versión anterior guardada en
        `runtime.bak` por la última instalación (D-01). Es un intercambio:
        la versión actual queda guardada como copia anterior, así que se
        puede volver a restaurar para deshacer el cambio. Solo toca los
        archivos que instala `install_runtime` (los de `runtime.sha256`);
        Piper y whisper.cpp no se mueven. Lanza si no hay copia anterior
        o si no hay manifiesto que diga qué archivos son del motor."""
        backup_dir = USER_RUNTIME.parent / (USER_RUNTIME.name + '.bak')
        if not backup_dir.is_dir():
            raise RuntimeError(
                'No hay una versión anterior del motor guardada para restaurar.')
        manifest_path = USER_RUNTIME / 'runtime.sha256'
        if not manifest_path.is_file():
            raise RuntimeError(
                'No hay manifiesto del motor instalado (runtime.sha256): sin '
                'él no se puede saber qué archivos pertenecen al motor y la '
                'restauración podría borrar archivos de otros componentes.')
        current = [line.split(None, 1)[1].strip() for line in
                   manifest_path.read_text(encoding='utf-8').splitlines()
                   if line.strip()]
        sources = [p for p in backup_dir.iterdir()
                   if p.is_file() and p.suffix.lower() in {'.exe', '.dll'}]
        if not any(p.name.lower() == 'llama-server.exe' for p in sources):
            raise RuntimeError(
                'La copia anterior no contiene llama-server.exe.')
        backup_names = {p.name for p in sources}
        with tempfile.TemporaryDirectory(dir=USER_RUNTIME.parent,
                                         prefix='.runtime-restore-') as td:
            staged = []
            for source in sources:
                dest = Path(td) / source.name
                shutil.copy2(source, dest)
                staged.append(dest)
            manifest = {p.name: _sha256_file(p) for p in staged}
            self._install_runtime_files(staged, manifest)
        # Archivos que solo traía la versión sustituida (p. ej. una DLL
        # nueva) no pertenecen a la versión restaurada: se borran ahora,
        # cuando ya quedaron guardados en `runtime.bak` por el paso
        # anterior (si se borraran antes, el intercambio perdería archivos).
        for name in current:
            if name not in backup_names:
                (USER_RUNTIME / name).unlink(missing_ok=True)
        audit('runtime_restore', 'motor restaurado a la versión anterior')
        return USER_RUNTIME / 'llama-server.exe'

    def install_catalog(self, model_id):
        """Instala un modelo del catálogo de forma transaccional (D-01):
        se descarga a una carpeta temporal dentro de MODELS (mismo sistema
        de archivos), se verifica el SHA-256 del catálogo en `_download`
        y la estructura GGUF, y SOLO entonces se sustituye el destino con
        `os.replace`. Si la descarga o la verificación fallan, el modelo
        anterior —si lo había— sigue intacto; antes, la sustitución se
        hacía antes de verificar y un archivo malo destruía el bueno."""
        entry = MODELS_CATALOG.get(model_id)
        if not entry:
            raise ValueError('Modelo de catálogo no válido.')
        target = MODELS / entry['target']
        with tempfile.TemporaryDirectory(dir=MODELS,
                                         prefix='.' + target.name + '.') as td:
            stage = Path(td)
            parts = [self._download(url, stage / Path(url.split('?')[0]).name,
                                    entry['label'],
                                    entry.get('sha256', {}).get(url))
                     for url in entry['files']]
            if entry.get('merge') and len(parts) > 1:
                target = self._merge_parts(parts, target)
            else:
                single = parts[0]
                verify_gguf(single)
                self._move_with_sidecar(single, target)
            # [1.5.0 vision] El proyector de visión es un segundo archivo con su
            # propio destino y su propio hash verificado. Sin él, el modelo
            # arranca pero llama-server rechaza las imágenes.
            mmproj = entry.get('mmproj')
            if mmproj:
                mmproj_target = MODELS / mmproj['target']
                staged_mmproj = self._download(
                    mmproj['url'], stage / mmproj['target'],
                    entry['label'] + ' · proyector de visión',
                    mmproj.get('sha256'))
                verify_gguf(staged_mmproj)
                self._move_with_sidecar(staged_mmproj, mmproj_target)
                verify_gguf(mmproj_target)
                # (1.6.1) El proyector también queda registrado como verificado.
                _escribir_verificacion(mmproj_target, True,
                                       'catálogo MATEO (SHA-256 declarado)',
                                       mmproj.get('sha256'))
            verify_gguf(target)
            # (1.6.1) El modelo del catálogo se descargó con su SHA-256
            # declarado y `_download` lo comprobó: queda registrado para que
            # Modelos pueda enseñarlo.
            hashes = entry.get('sha256') or {}
            _escribir_verificacion(
                target, True, 'catálogo MATEO (SHA-256 declarado)',
                next(iter(hashes.values()), None) if isinstance(hashes, dict) else hashes)
        return target

    def _merge_parts(self, parts, target):
        """Une un modelo descargado en varias partes. Solo se usa si el catálogo
        declara `merge`; hoy ninguna entrada lo necesita, porque Qwen publica
        también el archivo completo y usar el archivo único evita depender de
        llama-gguf-split.exe.

        Transaccional (D-01): antes se borraba el destino ANTES de unir, así
        que un fallo dejaba sin modelo. Ahora se une a un temporal en la
        misma carpeta y solo se sustituye el destino con `os.replace` cuando
        la unión salió bien; el anterior sigue intacto si algo falla."""
        splitter = USER_RUNTIME / 'llama-gguf-split.exe'
        target = Path(target)
        if not splitter.exists():
            raise RuntimeError('Falta llama-gguf-split.exe. Reinstala el motor local antes de este modelo.')
        fd, tmp_name = tempfile.mkstemp(dir=target.parent,
                                        prefix='.' + target.name + '.',
                                        suffix='.staging')
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            result = proceso.run(
                [str(splitter), '--merge', str(parts[0]), str(tmp)],
                shell=False, capture_output=True, text=True, timeout=900
            )
            if result.returncode or not tmp.exists() or tmp.stat().st_size == 0:
                raise RuntimeError('No se pudo unir el modelo: ' + (result.stderr or result.stdout)[-500:])
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
        for part in parts:
            part.unlink(missing_ok=True)
            Path(str(part) + '.sha256').unlink(missing_ok=True)
        return target

    def install_from_repo(self, repo_id, filename):
        """Instala un archivo GGUF concreto de un repositorio de HuggingFace.

        Es la vía para cualquier modelo que no esté en el catálogo curado: el
        buscador de la interfaz lista los archivos del repo y el usuario elige.
        Tanto el id como el nombre de archivo se validan antes de construir la
        URL, porque acaban dentro de ella.

        Verificación (S-03): antes de descargar se consulta el SHA-256
        publicado por HuggingFace (`lfs.oid`, ver `hf_file_sha256`) y
        `_download` lo comprueba; si el archivo no tiene hash publicado
        (no está en LFS) o no se pudo consultar, se descarga igual pero
        queda registrado en auditoría como SIN verificación criptográfica
        (`model_install_hf_unverified`): solo se garantiza entonces la
        estructura GGUF (`verify_gguf`) y el hash calculado, que queda en
        el `.sha256` junto al archivo para contrastarlo a mano. No se
        inventa ningún hash.

        Transaccional (D-01): se descarga y verifica en una carpeta
        temporal dentro de MODELS y solo entonces se coloca en su destino
        con `os.replace`; como además se rechaza sobrescribir un modelo
        que ya existe, un fallo nunca destruye nada."""
        repo = _clean_repo_id(repo_id)
        name = _clean_filename(filename)
        url = HUGGINGFACE_RESOLVE.format(repo=repo, name=name)
        # Se conserva el nombre original (incluida la subcarpeta, si la hay)
        # porque es lo que identifica la cuantización: "Q4_K_M/model.gguf" se
        # guarda como "Q4_K_M-model.gguf" y no como "model.gguf", que perdería
        # la información más útil del archivo.
        stem = re.sub(r'[^A-Za-z0-9._-]+', '-', name.replace('/', '-'))[:120] or 'modelo.gguf'
        if not stem.lower().endswith('.gguf'):
            stem += '.gguf'
        target = MODELS / stem
        if target.exists():
            raise RuntimeError(f'Ya existe un modelo con ese nombre: {stem}. '
                               'Elimínalo desde la lista de instalados antes de volver a descargarlo.')
        expected_sha256 = hf_file_sha256(repo, name)
        with tempfile.TemporaryDirectory(dir=MODELS,
                                         prefix='.' + stem + '.') as td:
            staged = Path(td) / stem
            self._download(url, staged, f'{repo} · {Path(name).name}',
                           expected_sha256=expected_sha256)
            verify_gguf(staged)
            if expected_sha256:
                audit('model_install_hf', f'{repo}/{name}')
            else:
                audit('model_install_hf_unverified',
                      f'{repo}/{name}: HuggingFace no publicó hash SHA-256 '
                      '(lfs.oid) para este archivo; integridad criptográfica '
                      'NO verificada, solo estructura GGUF y hash calculado.')
            self._move_with_sidecar(staged, target)
            # (1.6.1) El resultado de la verificación queda registrado junto
            # al modelo para que la página Modelos lo enseñe (ver
            # `estado_verificacion_modelo`): verificado solo cuando
            # HuggingFace publicó el hash y `_download` lo comprobó.
            _escribir_verificacion(
                target, bool(expected_sha256),
                'HuggingFace (lfs.oid publicado)' if expected_sha256 else
                'HuggingFace (sin hash publicado: solo estructura GGUF)',
                expected_sha256)
        return target

    def install_model(self, hardware=None):
        """Instala el mejor modelo general que quepa en el equipo."""
        return self.install_catalog(recommended_id(hardware or {}, 'general'))

    def install_coder_model(self, hardware=None):
        """Instala el mejor modelo de programación que quepa en el equipo."""
        return self.install_catalog(recommended_id(hardware or {}, 'coder'))

    def install_recommended(self, cuda=True, hardware=None):
        hardware = hardware or {}
        runtime = self.install_runtime(cuda, float(hardware.get('compute_cap') or 0))
        model = self.install_model(hardware)
        return runtime, model
