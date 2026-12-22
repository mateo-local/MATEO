"""Generación local de imágenes (texto a imagen) con un modelo de difusión.

Por qué existe este módulo
---------------------------
Los modelos de texto del catálogo (Qwen, Mistral, DeepSeek) son modelos de
lenguaje: entienden y escriben texto, pero NO pueden generar imágenes. Para
dibujar hace falta un modelo de difusión aparte, que se descarga y se ejecuta
con la librería `diffusers` sobre la GPU.

Esta integración es opcional y honesta:
  · El modelo de imágenes se descarga solo si el usuario lo pide (nunca se
    instala junto con los modelos de texto).
  · La descarga reutiliza `services.downloader.Installer._download`, con sus
    reintentos y su verificación SHA-256 cuando el catálogo declara el hash.
  · La inferencia es 100 % local y sin internet: `diffusers` carga el modelo
    desde disco (`local_files_only=True`).
  · Si `diffusers` (o PyTorch) no está instalado, o el modelo no está
    descargado, `generate()` falla con un mensaje claro en español que dice
    qué falta y cómo instalarlo. Nada se rompe por no tenerlo.

Lo que NO hace esta integración (a propósito, no es un olvido):
  · No genera vídeo.
  · No hace inpainting (rellenar una zona marcada de la imagen).
  · No genera imágenes con los modelos Qwen del catálogo: son de texto.

Editar una imagen existente sí se puede desde 1.5.0: `transform()` hace
img2img con el mismo modelo SD 1.5 (la imagen de entrada + un prompt +
una fuerza de 0 a 1).
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from core.config import MODELS, WORK
from services.downloader import HUGGINGFACE_RESOLVE, Installer, _clean_repo_id

# Carpeta donde vive el modelo de difusión, dentro de la carpeta de modelos.
IMAGES_DIR = MODELS / 'images'

# La UNet fp16 de SD 1.5 ocupa ~3,44 GB. Si el archivo descargado es mucho
# menor, la descarga llegó incompleta (o el servidor devolvió otra cosa).
# Se comprueba por tamaño además de por existencia porque `diffusers` no da
# un error claro cuando un .safetensors está truncado: simplemente falla al
# cargar los pesos a mitad de generación.
MIN_UNET_BYTES = 3_000_000_000

# Límites de los parámetros de generación. El tamaño debe ser múltiplo de 8
# (la UNet reduce la imagen 8 veces) y se limita a 1024 px: en 8 GB de VRAM
# un 1024x1024 fp16 con attention slicing cabe, pero más grande ya no.
MAX_PROMPT_CHARS = 500
MIN_SIZE_PX = 256
MAX_SIZE_PX = 1024
MIN_STEPS = 1
MAX_STEPS = 50

# [1.5.0 img2img] Límites de la edición (transformación) de imágenes.
# La fuerza 0 deja la imagen casi igual que la original y 1 la rehace casi
# por completo; es el `strength` de `StableDiffusionImg2ImgPipeline`.
MIN_STRENGTH = 0.0
MAX_STRENGTH = 1.0
# Lado mayor máximo de la imagen de entrada (igual que el tope de
# generación): más grande no cabe cómodo en 8 GB de VRAM y se reduce.
MAX_INPUT_PX = 1024
# Tope de píxeles de la imagen de entrada (50 MP). Pillow decodifica la
# imagen COMPLETA en memoria antes de redimensionarla: sin este tope, una
# imagen gigante (o una bomba de descompresión: pocos KB en disco que al
# descomprimir son gigapíxeles) agota la RAM antes de que el redimensionado
# a 1024 px pueda hacer nada. Se comprueba con el tamaño declarado en la
# cabecera, ANTES de `load()`, para no decodificar nada. 50 MP está muy por
# encima de cualquier foto normal (una foto de 12 MP son ~4000x3000) y muy
# por debajo de lo que tumbaría el equipo. No se toca `Image.MAX_IMAGE_PIXELS`
# global: Pillow lo convertiría en un error genérico de apertura y aquí se
# quiere un mensaje claro que diga el límite.
MAX_INPUT_PIXELS = 50_000_000
# Formatos que Pillow abre seguro para img2img. GIF SÍ se admite (igual que
# la visión en `ui/webstudio.py`, que acepta .gif): Pillow abre el PRIMER
# fotograma y lo convierte a RGB; un GIF animado se edita como imagen fija
# con ese primer fotograma, y eso es lo que se le dice al usuario si
# pregunta. Antes se excluía por miedo a que esperara otra cosa; el criterio
# unificado es aceptar .gif y documentar que solo se usa el primer fotograma.
IMAGE_INPUT_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'}

# Mensaje que recibe el usuario cuando falta algo para generar. Se devuelve
# tal cual en la excepción para que la interfaz lo muestre sin traducirlo.
INSTALL_HELP = (
    'El modelo de imágenes no está instalado.\n\n'
    'Para generarlo en este equipo hace falta:\n'
    '1. Instalar el modelo "Stable Diffusion 1.5" (~4,3 GB) desde la página Imágenes.\n'
    '2. Instalar las librerías de difusión en Python (una sola vez):\n'
    '   pip install diffusers torch --index-url https://download.pytorch.org/whl/cu121\n'
    '   (en Windows, desde la consola del entorno de MATEO; hace falta internet\n'
    '   solo para esa instalación, la generación después es 100 % local).\n\n'
    'Sin eso, MATEO sigue funcionando igual para texto y código: las imágenes\n'
    'son una capacidad opcional.'
)


class ImageModelNotInstalled(RuntimeError):
    """Falta el modelo de difusión o la librería `diffusers`.

    Se usa una excepción propia (y no un RuntimeError genérico) para que la
    interfaz pueda distinguir "no instalado" de "falló generando" y enseñar
    el botón de instalar en vez de un error genérico.
    """


# ============================================================================
# Catálogo de modelos de difusión
# ============================================================================
# UN solo modelo, elegido a propósito. Añadir más es fácil (otra entrada en
# este dict), pero cada modelo de difusión son varios GB y otra superficie de
# pruebas; la integración mínima empieza con el más documentado.
#
# Elegido: Stable Diffusion 1.5 (runwayml/stable-diffusion-v1-5)
#   · Por qué este y no SDXL-Turbo: SDXL-Turbo pesa ~6,9 GB y su UNet fp16
#     (~2,6 GB) más el resto de componentes pide cómodamente 8 GB de VRAM o
#     más; en una RTX 5060 de 8 GB va justo y con 512x512 no gana calidad
#     frente a SD 1.5. SD 1.5 es el modelo de difusión más usado y
#     documentado que existe: hay tutoriales, pesos y ejemplos por todas
#     partes, y su licencia (CreativeML Open RAIL-M) permite uso personal.
#   · Tamaño verificado: la ficha de HuggingFace lista
#     `v1-5-pruned-emaonly.safetensors` en 4,27 GB y el repositorio completo
#     en 34,9 GB (eso incluye los .ckpt de 7,7 GB y variantes que NO se
#     descargan). Los componentes que usa `diffusers` (UNet fp16 ~3,44 GB +
#     text encoder + VAE + tokenizer + configs) suman ~4,3 GB en disco.
#   · VRAM: en fp16 a 512x512 con attention slicing corre en GPUs de 4 GB;
#     en la RTX 5060 de 8 GB de Mateo va cómodo y deja VRAM libre para el
#     resto del sistema. A 1024x1024 también cabe, pero más lento.
#   · Licencia: CreativeML Open RAIL-M (no es Apache-2.0/MIT como el
#     catálogo de texto; es la licencia con la que Stability AI publicó
#     este modelo y permite uso personal y comercial con sus condiciones).
#
# SHA-256: VERIFICADO donde se puede. Los 3 archivos grandes son LFS y
# HuggingFace publica su hash (el `lfs.oid` del árbol del repo, API
# tree/main, 2026-12-02): UNet 19da7aaa4b880e59d56843f1fcb4dd9b599c28a1d9d9a
# f7c1143057c8ffae9f1, text encoder d008943c017f0092921106440254dbbe00b6a285f
# 7883ec8ba160c3faad88334, VAE a2b5134f4dbc140d9c11f11cba3233099e00af40f262f1
# 36c691fb7d38d2194c; los tamaños de la API (3.438.167.540, 492.265.874 y
# 334.643.276 B) coinciden con los aproximados de abajo. Los 9 archivos
# pequeños (JSON de config y tokenizer) NO son LFS: la API solo publica su
# `oid` de git (SHA-1 del blob), no un SHA-256, así que NO hay hash fiable
# que declarar para ellos y quedan en None a propósito, sin inventar nada.
# Esos archivos se verifican por tamaño aproximado en la descarga y por
# existir en `_verify_model_dir`; el riesgo de manipular un JSON de config
# sin tocar los pesos es mínimo y `diffusers` fallaría al cargarlo.
IMAGE_MODELS = {
    'sd15': {
        'id': 'sd15',
        'label': 'Stable Diffusion 1.5',
        'kind': 'image',
        'repo': 'runwayml/stable-diffusion-v1-5',
        'license': 'CreativeML Open RAIL-M',
        # Suma aproximada de los archivos de abajo, en GB (lo que ocupa en
        # disco y lo que usa la interfaz para el progreso y el aviso de
        # espacio). NO es el tamaño del repo completo (34,9 GB).
        'size_gb': 4.3,
        'min_vram_gb': 4,
        'recommended_vram_gb': 8,
        'note': ('Genera imágenes a partir de texto, en local y sin internet. '
                 'El modelo de difusión más documentado; 512x512 por defecto.'),
        # Archivos del layout `diffusers` (los que carga
        # `StableDiffusionPipeline.from_pretrained`). NO se descarga el
        # safety_checker: MATEO no lo necesita para generar y ahorra ~1,2 GB.
        # Cada entrada: (ruta dentro del repo, tamaño aproximado en bytes,
        # SHA-256 publicado o None si no lo hay: solo los 3 .safetensors
        # grandes son LFS y publican hash; los JSON/txt pequeños no).
        'files': [
            ('model_index.json', 543, None),
            ('scheduler/scheduler_config.json', 400, None),
            ('text_encoder/config.json', 600, None),
            ('text_encoder/model.safetensors', 492_000_000, 'd008943c017f0092921106440254dbbe00b6a285f7883ec8ba160c3faad88334'),
            ('tokenizer/merges.txt', 525_000, None),
            ('tokenizer/special_tokens_map.json', 600, None),
            ('tokenizer/tokenizer_config.json', 2_500, None),
            ('tokenizer/vocab.json', 1_060_000, None),
            ('unet/config.json', 1_100, None),
            ('unet/diffusion_pytorch_model.safetensors', 3_440_000_000, '19da7aaa4b880e59d56843f1fcb4dd9b599c28a1d9d9af7c1143057c8ffae9f1'),
            ('vae/config.json', 700, None),
            ('vae/diffusion_pytorch_model.safetensors', 335_000_000, 'a2b5134f4dbc140d9c11f11cba3233099e00af40f262f136c691fb7d38d2194c'),
        ],
    },
}

# Archivos sin los cuales `diffusers` no puede cargar el pipeline. El resto
# son configs y tokenizer; si falta alguno, `from_pretrained` ya avisa.
REQUIRED_FILES = ('model_index.json', 'unet/diffusion_pytorch_model.safetensors',
                  'text_encoder/model.safetensors', 'vae/diffusion_pytorch_model.safetensors')


def catalog_entries():
    """Catálogo de difusión listo para enviar a la interfaz."""
    items = []
    for model_id, entry in IMAGE_MODELS.items():
        item = dict(entry)
        item['id'] = model_id
        item['files'] = [path for path, _size, _sha in entry['files']]
        item['sha256_verified'] = all(sha for _p, _s, sha in entry['files'])
        items.append(item)
    return items


def model_dir(model_id='sd15'):
    """Carpeta local donde se instala el modelo de difusión."""
    return IMAGES_DIR / model_id


def _verify_model_dir(path):
    """Comprueba que una carpeta contiene un modelo de difusión utilizable.

    No basta con que exista la carpeta: una descarga interrumpida deja
    archivos a medias. Se exige cada archivo imprescindible y un tamaño
    mínimo en la UNet (el archivo grande, ~3,44 GB)."""
    path = Path(path)
    for rel in REQUIRED_FILES:
        target = path / rel
        if not target.is_file():
            raise RuntimeError(f'Falta {rel} en el modelo de imágenes. La descarga está incompleta.')
    unet = path / 'unet/diffusion_pytorch_model.safetensors'
    if unet.stat().st_size < MIN_UNET_BYTES:
        raise RuntimeError(f'La UNet ocupa solo {unet.stat().st_size} bytes: la descarga '
                           'llegó incompleta. Vuelve a instalar el modelo.')
    return True


def status(model_id='sd15'):
    """Estado de la capacidad de imágenes, para que la interfaz sepa qué
    enseñar: si falta el modelo, si falta `diffusers`, o si todo está listo."""
    entry = IMAGE_MODELS.get(model_id)
    if not entry:
        raise ValueError('Modelo de imágenes no válido.')
    folder = model_dir(model_id)
    try:
        installed = bool(_verify_model_dir(folder))
    except (RuntimeError, OSError):
        installed = False
    try:
        import diffusers  # noqa: F401
        diffusers_available = True
    except ImportError:
        diffusers_available = False
    try:
        import torch
        cuda_available = bool(torch.cuda.is_available())
    except ImportError:
        cuda_available = False
    size_gb = 0
    if folder.exists():
        size_gb = round(sum(p.stat().st_size for p in folder.rglob('*') if p.is_file()) / 1024 ** 3, 2)
    return {
        'id': model_id,
        'label': entry['label'],
        'installed': installed,
        'diffusers_available': diffusers_available,
        'cuda_available': cuda_available,
        'ready': installed and diffusers_available,
        'path': str(folder),
        'size_gb': size_gb,
        'expected_gb': entry['size_gb'],
        'min_vram_gb': entry['min_vram_gb'],
        'sha256_verified': all(sha for _p, _s, sha in entry['files']),
    }


def install(model_id='sd15', progress=None):
    """Descarga el modelo de difusión con los helpers de `downloader`.

    Reutiliza `Installer._download` (reanudación con Range, reintentos con
    backoff y verificación SHA-256 cuando el catálogo declara el hash), así
    que una descarga de 4,3 GB que se corta a mitad no empieza de cero.
    Al final se verifica la carpeta con `_verify_model_dir`."""
    entry = IMAGE_MODELS.get(model_id)
    if not entry:
        raise ValueError('Modelo de imágenes no válido.')
    repo = _clean_repo_id(entry['repo'])
    target_dir = model_dir(model_id)
    installer = Installer(progress=progress or (lambda *_: None))
    for rel_path, _size, expected_sha256 in entry['files']:
        url = HUGGINGFACE_RESOLVE.format(repo=repo, name=rel_path)
        installer._download(url, target_dir / rel_path, f"{entry['label']} · {Path(rel_path).name}",
                            expected_sha256=expected_sha256)
    _verify_model_dir(target_dir)
    return target_dir


def _check_prompt(prompt):
    text = str(prompt or '').strip()
    if not text:
        raise ValueError('Escribe qué quieres ver en la imagen (el prompt no puede estar vacío).')
    if len(text) > MAX_PROMPT_CHARS:
        raise ValueError(f'El prompt no puede pasar de {MAX_PROMPT_CHARS} caracteres.')
    return text


def _check_seed(seed):
    """Valida la semilla: tiene que ser un número entero o None.

    Antes se hacía `int(seed)` directamente donde se usaba, así que una
    semilla no numérica (p. ej. texto pegado por el usuario) rompía con un
    ValueError crudo de Python. Aquí el error es claro y en español, y se
    valida ANTES de cargar el pipeline (que tarda segundos)."""
    if seed is None:
        return None
    try:
        return int(seed)
    except (TypeError, ValueError):
        raise ValueError('La semilla (seed) debe ser un número entero.')


def _check_size(value, name):
    try:
        size = int(value)
    except (TypeError, ValueError):
        raise ValueError(f'El tamaño {name} debe ser un número entero de píxeles.')
    if size < MIN_SIZE_PX or size > MAX_SIZE_PX:
        raise ValueError(f'El tamaño {name} debe estar entre {MIN_SIZE_PX} y {MAX_SIZE_PX} px.')
    if size % 8:
        raise ValueError(f'El tamaño {name} debe ser múltiplo de 8 (prueba {size // 8 * 8} o {size // 8 * 8 + 8}).')
    return size


def _load_diffusers_pipeline(pipeline_class, model_id='sd15'):
    """Carga un pipeline de `diffusers` desde disco, sin internet.

    Se importa `diffusers` y `torch` aquí (perezoso) y no arriba: sin esto,
    importar este módulo en un equipo sin esas librerías rompería toda la
    app, y las imágenes son opcionales.
    """
    entry = IMAGE_MODELS[model_id]
    folder = model_dir(model_id)
    try:
        _verify_model_dir(folder)
    except (RuntimeError, OSError) as exc:
        raise ImageModelNotInstalled(
            'El modelo de imágenes no está instalado o está incompleto.\n\n' + INSTALL_HELP) from exc
    try:
        import torch
        import diffusers
        pipe_class = getattr(diffusers, pipeline_class)
    except (ImportError, AttributeError) as exc:
        raise ImageModelNotInstalled(
            'Falta la librería de difusión (diffusers/torch).\n\n' + INSTALL_HELP) from exc
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    pipe = pipe_class.from_pretrained(
        str(folder), torch_dtype=torch.float16,
        safety_checker=None, requires_safety_checker=False,
        local_files_only=True)
    pipe = pipe.to(device)
    # En 8 GB de VRAM el slicing evita picos de memoria en la atención y en
    # el VAE; cuesta algo de velocidad a cambio de no quedarse sin VRAM.
    pipe.enable_attention_slicing()
    try:
        pipe.enable_vae_slicing()
    except Exception:
        pass
    return pipe, device


def _load_pipeline(model_id='sd15'):
    """Carga el pipeline de texto a imagen (`StableDiffusionPipeline`)."""
    return _load_diffusers_pipeline('StableDiffusionPipeline', model_id)


# [1.5.0 img2img]
def _load_img2img_pipeline(model_id='sd15'):
    """Carga el pipeline de imagen a imagen (`StableDiffusionImg2ImgPipeline`).

    Usa los mismos pesos SD 1.5 ya descargados que la generación: no hace
    falta descargar otro modelo. La única diferencia con `_load_pipeline`
    es la clase del pipeline.
    """
    return _load_diffusers_pipeline('StableDiffusionImg2ImgPipeline', model_id)


def generate(prompt, model_id='sd15', negative_prompt='', width=512, height=512,
             steps=25, guidance_scale=7.5, seed=None):
    """Genera una imagen a partir de texto y la guarda en disco.

    Devuelve la ruta del PNG generado. La imagen queda en
    `<MATEO_HOME>/workspace/images/` con nombre por fecha y hora, así que
    generar varias no sobrescribe nada.
    """
    text = _check_prompt(prompt)
    width = _check_size(width, 'ancho')
    height = _check_size(height, 'alto')
    try:
        steps = int(steps)
    except (TypeError, ValueError):
        raise ValueError('Los pasos deben ser un número entero.')
    if steps < MIN_STEPS or steps > MAX_STEPS:
        raise ValueError(f'Los pasos deben estar entre {MIN_STEPS} y {MAX_STEPS}.')
    try:
        guidance_scale = float(guidance_scale)
    except (TypeError, ValueError):
        raise ValueError('La guía (guidance) debe ser un número.')
    if not 1.0 <= guidance_scale <= 20.0:
        raise ValueError('La guía debe estar entre 1 y 20.')
    seed = _check_seed(seed)

    pipe, _device = _load_pipeline(model_id)
    kwargs = {}
    if seed is not None:
        # En el camino real `_load_pipeline` ya garantiza que torch existe
        # (si no, habría lanzado ImageModelNotInstalled). El `try` solo
        # existe para que el pipeline mockeado de las pruebas no necesite
        # torch instalado: sin torch, la semilla simplemente no se aplica.
        try:
            import torch
        except ImportError:
            torch = None
        if torch is not None:
            kwargs['generator'] = torch.Generator(device=pipe.device).manual_seed(seed)
    image = pipe(prompt=text, negative_prompt=str(negative_prompt or ''),
                 width=width, height=height, num_inference_steps=steps,
                 guidance_scale=guidance_scale, **kwargs).images[0]

    out_dir = WORK / 'images'
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    # El nombre no lleva nada del prompt: un prompt con "/" o ".." no puede
    # salirse nunca de la carpeta de imágenes.
    target = out_dir / f'imagen-{stamp}.png'
    counter = 1
    while target.exists():
        counter += 1
        target = out_dir / f'imagen-{stamp}-{counter}.png'
    image.save(str(target))
    return target


# ============================================================================
# [1.5.0 img2img] Edición de una imagen existente (imagen a imagen)
# ============================================================================
# Reutiliza todo lo que ya existe: el mismo modelo SD 1.5 descargado por
# `install()`, la misma verificación de carpeta (`_verify_model_dir`), el
# mismo manejo de errores (`ImageModelNotInstalled` + INSTALL_HELP) y la
# misma carpeta de salida (`<MATEO_HOME>/workspace/images/`). Lo único
# nuevo es la clase del pipeline (`StableDiffusionImg2ImgPipeline`) y la
# lectura de la imagen de entrada con Pillow (que viene con `diffusers`,
# así que no es una dependencia nueva para el usuario).


def _check_strength(value):
    """Valida la fuerza de la transformación: 0 deja la imagen casi igual,
    1 la rehace casi por completo."""
    try:
        strength = float(value)
    except (TypeError, ValueError):
        raise ValueError('La fuerza debe ser un número entre 0 y 1.')
    if not MIN_STRENGTH <= strength <= MAX_STRENGTH:
        raise ValueError(f'La fuerza debe estar entre {MIN_STRENGTH} y {MAX_STRENGTH}.')
    return strength


def _open_input_image(input_path):
    """Abre y prepara la imagen de entrada para img2img.

    Devuelve una imagen Pillow en RGB con el lado mayor acotado a
    `MAX_INPUT_PX` y ambos lados múltiplos de 8 (la UNet reduce la imagen
    8 veces; un lado que no sea múltiplo de 8 rompe el pipeline con un
    error críptico de formas). La imagen original nunca se toca: se trabaja
    sobre la copia en memoria.
    """
    path = Path(input_path) if input_path else Path('')
    if not path.is_file():
        raise ValueError(f'La imagen de entrada no existe: {input_path}. Elige una imagen con el botón de subir.')
    if path.suffix.lower() not in IMAGE_INPUT_SUFFIXES:
        raise ValueError(
            f'Formato no admitido: {path.suffix or "(sin extensión)"}. '
            'Usa una imagen PNG, JPG, JPEG, WebP, GIF o BMP.')
    try:
        from PIL import Image
    except ImportError as exc:
        raise ImageModelNotInstalled(
            'Falta la librería de imágenes (Pillow).\n\n'
            'Pillow se instala junto con las librerías de difusión:\n' + INSTALL_HELP) from exc
    try:
        image = Image.open(path)
    except Exception as exc:
        raise ValueError(
            f'No se pudo abrir la imagen {path.name}: el archivo no es una imagen válida.') from exc
    # Bomba de descompresión: el tamaño se lee de la cabecera ANTES de
    # decodificar nada. `load()` reserva la imagen completa en memoria, así
    # que comprobar después ya sería tarde. Un GIF animado llega aquí con
    # el tamaño de su primer fotograma, que es el que se edita.
    pixels = image.size[0] * image.size[1]
    if pixels > MAX_INPUT_PIXELS:
        raise ValueError(
            f'La imagen es demasiado grande ({pixels / 1_000_000:.1f} MP; '
            f'máximo {MAX_INPUT_PIXELS // 1_000_000} MP). Reduce su tamaño '
            'antes de editarla.')
    try:
        image.load()
    except Exception as exc:
        raise ValueError(
            f'No se pudo abrir la imagen {path.name}: el archivo no es una imagen válida.') from exc
    # Un GIF animado se edita como imagen fija con su primer fotograma:
    # `load()` ya dejó ese fotograma cargado y `convert('RGB')` lo deja
    # listo para el pipeline (un GIF con transparencia o paleta no es RGB).
    image = image.convert('RGB')
    width, height = image.size
    # Primero se acota el lado mayor, luego se redondea cada lado hacia
    # abajo al múltiplo de 8 más cercano (nunca por debajo de 8 px).
    if max(width, height) > MAX_INPUT_PX:
        factor = MAX_INPUT_PX / max(width, height)
        width, height = int(width * factor), int(height * factor)
    width = max(8, (width // 8) * 8)
    height = max(8, (height // 8) * 8)
    if (width, height) != image.size:
        image = image.resize((width, height), Image.LANCZOS)
    return image


def transform(input_path, prompt, model_id='sd15', negative_prompt='',
              strength=0.75, steps=25, guidance_scale=7.5, seed=None):
    """Transforma una imagen existente a partir de un prompt (img2img).

    La fuerza (`strength`, 0–1) decide cuánto se aleja el resultado de la
    original: 0 la deja casi igual, 1 la rehace casi por completo. Devuelve
    la ruta del PNG transformado, guardado en `<MATEO_HOME>/workspace/images/`
    con el prefijo `editada-` para no confundirlo con las generadas desde
    cero (`imagen-`). La imagen de entrada nunca se modifica ni se
    sobrescribe.
    """
    text = _check_prompt(prompt)
    strength = _check_strength(strength)
    try:
        steps = int(steps)
    except (TypeError, ValueError):
        raise ValueError('Los pasos deben ser un número entero.')
    if steps < MIN_STEPS or steps > MAX_STEPS:
        raise ValueError(f'Los pasos deben estar entre {MIN_STEPS} y {MAX_STEPS}.')
    try:
        guidance_scale = float(guidance_scale)
    except (TypeError, ValueError):
        raise ValueError('La guía (guidance) debe ser un número.')
    if not 1.0 <= guidance_scale <= 20.0:
        raise ValueError('La guía debe estar entre 1 y 20.')
    seed = _check_seed(seed)

    image = _open_input_image(input_path)
    pipe, _device = _load_img2img_pipeline(model_id)
    kwargs = {}
    if seed is not None:
        # Igual que en `generate()`: el `try` solo existe para que el
        # pipeline mockeado de las pruebas no necesite torch instalado.
        try:
            import torch
        except ImportError:
            torch = None
        if torch is not None:
            kwargs['generator'] = torch.Generator(device=pipe.device).manual_seed(seed)
    result = pipe(prompt=text, image=image, strength=strength,
                  negative_prompt=str(negative_prompt or ''),
                  num_inference_steps=steps, guidance_scale=guidance_scale,
                  **kwargs).images[0]

    out_dir = WORK / 'images'
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    target = out_dir / f'editada-{stamp}.png'
    counter = 1
    while target.exists():
        counter += 1
        target = out_dir / f'editada-{stamp}-{counter}.png'
    result.save(str(target))
    return target
