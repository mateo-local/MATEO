"""Pruebas de la integración de imágenes (services/images.py).

Todo con mocks: no se descarga ningún modelo real (4,3 GB) ni se instala
`diffusers`/`torch`. Lo que se comprueba es el contrato: catálogo honesto,
descarga con verificación de hash delegada en `downloader`, mensaje claro
cuando falta el modelo o la librería, y generación y edición (img2img) con
el runner mockeado.
"""
from pathlib import Path

import pytest

import services.images as images
from services.downloader import Installer
from services.images import (
    IMAGE_MODELS, ImageModelNotInstalled, _verify_model_dir, catalog_entries,
    generate, install, model_dir, status, transform,
)


# ------------------------------------------------------------------ catálogo
def test_catalog_tiene_un_modelo_de_difusion_real():
    assert 'sd15' in IMAGE_MODELS
    entry = IMAGE_MODELS['sd15']
    for field in ('label', 'kind', 'repo', 'license', 'size_gb', 'min_vram_gb', 'note', 'files'):
        assert field in entry, f'sd15 no declara {field}'
    assert entry['repo'] == 'runwayml/stable-diffusion-v1-5'
    assert entry['kind'] == 'image'
    # Tamaño verificado contra la ficha de HuggingFace (el checkpoint
    # emaonly son 4,27 GB; los componentes diffusers suman ~4,3 GB).
    assert 4.0 <= entry['size_gb'] <= 5.0
    # Cabe en la RTX 5060 de 8 GB de Mateo con margen.
    assert entry['min_vram_gb'] <= 8
    assert entry['files'], 'el catálogo no lista archivos'
    for rel_path, size, _sha in entry['files']:
        assert '..' not in rel_path and not rel_path.startswith('/')
        assert size > 0
        assert rel_path.endswith(('.json', '.txt', '.safetensors'))


def test_catalog_declara_los_sha256_publicados_de_los_archivos_grandes():
    # Los 3 .safetensors grandes son LFS y HuggingFace publica su `lfs.oid`
    # (API tree/main del repo, 2026-12-02). Los 9 JSON/txt pequeños NO son
    # LFS: la API solo publica su `oid` de git (SHA-1 del blob), no hay
    # SHA-256 fiable que declarar, así que quedan en None a propósito, sin
    # inventar nada.
    import re
    entry = IMAGE_MODELS['sd15']
    por_ruta = {rel: sha for rel, _s, sha in entry['files']}
    assert por_ruta['text_encoder/model.safetensors'] == 'd008943c017f0092921106440254dbbe00b6a285f7883ec8ba160c3faad88334'
    assert por_ruta['unet/diffusion_pytorch_model.safetensors'] == '19da7aaa4b880e59d56843f1fcb4dd9b599c28a1d9d9af7c1143057c8ffae9f1'
    assert por_ruta['vae/diffusion_pytorch_model.safetensors'] == 'a2b5134f4dbc140d9c11f11cba3233099e00af40f262f136c691fb7d38d2194c'
    assert all(re.fullmatch(r'[0-9a-f]{64}', sha) for sha in por_ruta.values() if sha)
    pequenos = [rel for rel, sha in por_ruta.items() if sha is None]
    assert len(pequenos) == 9
    assert all(rel.endswith(('.json', '.txt')) for rel in pequenos)
    # `sha256_verified` significa "todos los archivos tienen hash": sigue
    # en False porque los 9 pequeños no publican ninguno.
    assert catalog_entries()[0]['sha256_verified'] is False


def test_catalog_entries_es_serializable_para_la_ui():
    items = catalog_entries()
    assert items[0]['id'] == 'sd15'
    assert isinstance(items[0]['files'], list)
    assert all(isinstance(f, str) for f in items[0]['files'])


# ------------------------------------------------------- verificación en disco
def _fake_model_dir(monkeypatch, unet_bytes=200):
    """Crea una carpeta de modelo falsa pero estructuralmente completa."""
    monkeypatch.setattr(images, 'MIN_UNET_BYTES', 100)
    folder = model_dir('sd15')
    for rel_path, _size, _sha in IMAGE_MODELS['sd15']['files']:
        target = folder / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        content = b'x' * unet_bytes if 'unet/diffusion' in rel_path else b'{}'
        target.write_bytes(content)
    return folder


def test_verify_model_dir_acepta_una_carpeta_completa(monkeypatch):
    folder = _fake_model_dir(monkeypatch)
    assert _verify_model_dir(folder) is True


def test_verify_model_dir_rechaza_si_falta_la_unet(monkeypatch):
    folder = _fake_model_dir(monkeypatch)
    (folder / 'unet/diffusion_pytorch_model.safetensors').unlink()
    with pytest.raises(RuntimeError, match='Falta'):
        _verify_model_dir(folder)


def test_verify_model_dir_rechaza_una_unet_truncada(monkeypatch):
    folder = _fake_model_dir(monkeypatch)
    (folder / 'unet/diffusion_pytorch_model.safetensors').write_bytes(b'x' * 10)
    with pytest.raises(RuntimeError, match='incompleta'):
        _verify_model_dir(folder)


def test_status_sin_instalar_no_miente(monkeypatch):
    info = status('sd15')
    assert info['installed'] is False
    assert info['ready'] is False
    # En este entorno no hay diffusers instalado: el estado debe decirlo.
    assert info['diffusers_available'] is False
    assert info['cuda_available'] is False


def test_status_instalado_detecta_la_carpeta(monkeypatch):
    _fake_model_dir(monkeypatch)
    info = status('sd15')
    assert info['installed'] is True
    assert info['ready'] is False  # instalado, pero sin diffusers no está listo


def test_status_con_id_invalido():
    with pytest.raises(ValueError):
        status('no-existe')


# ------------------------------------------------------------------- descarga
def test_install_descarga_todos_los_archivos_del_catalogo(monkeypatch):
    monkeypatch.setattr(images, 'MIN_UNET_BYTES', 100)
    llamadas = []

    def falso_download(self, url, target, label, expected_sha256=None):
        llamadas.append((url, str(target), expected_sha256))
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b'x' * 200 if 'unet/diffusion' in str(target) else b'{}')
        return target

    monkeypatch.setattr(Installer, '_download', falso_download)
    target_dir = install('sd15')
    assert target_dir == model_dir('sd15')
    assert len(llamadas) == len(IMAGE_MODELS['sd15']['files'])
    for url, _target, sha in llamadas:
        assert url.startswith('https://huggingface.co/runwayml/stable-diffusion-v1-5/resolve/main/')
        # El hash declarado se pasa tal cual al helper: los 3 .safetensors
        # grandes con su lfs.oid real, los JSON/txt pequeños en None.
        rel = url.split('/resolve/main/', 1)[1].split('?')[0]
        esperado = next(s for r, _t, s in IMAGE_MODELS['sd15']['files'] if r == rel)
        assert sha == esperado
    assert len([sha for _u, _t, sha in llamadas if sha is not None]) == 3
    assert _verify_model_dir(target_dir) is True


def test_install_propaga_el_fallo_de_verificacion_de_hash(monkeypatch):
    def falso_download(self, url, target, label, expected_sha256=None):
        raise RuntimeError('La verificación de integridad falló: el archivo descargado '
                           'no coincide con el hash publicado. Se ha descartado por seguridad.')

    monkeypatch.setattr(Installer, '_download', falso_download)
    with pytest.raises(RuntimeError, match='verificación de integridad falló'):
        install('sd15')
    # Y el modelo no queda marcado como instalado.
    assert status('sd15')['installed'] is False


# ------------------------------------------------------------------- generación
def test_generate_sin_diffusers_da_mensaje_claro(monkeypatch):
    _fake_model_dir(monkeypatch)
    with pytest.raises(ImageModelNotInstalled) as excinfo:
        generate('un zorro en un bosque')
    mensaje = str(excinfo.value)
    assert 'diffusers' in mensaje.lower() or 'no está instalado' in mensaje.lower()
    assert 'pip install diffusers' in mensaje


def test_generate_sin_modelo_da_mensaje_claro():
    with pytest.raises(ImageModelNotInstalled) as excinfo:
        generate('un zorro en un bosque')
    assert 'no está instalado' in str(excinfo.value).lower()


class _ImagenFalsa:
    def save(self, path):
        Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' + b'\x00' * 10)


class _PipeFalso:
    device = 'cpu'

    def __call__(self, **kwargs):
        assert kwargs['prompt'] == 'un zorro en un bosque'
        assert kwargs['width'] == 512 and kwargs['height'] == 512
        return type('Resultado', (), {'images': [_ImagenFalsa()]})()


def test_generate_con_runner_mockeado_guarda_el_png(monkeypatch):
    _fake_model_dir(monkeypatch)
    monkeypatch.setattr(images, '_load_pipeline', lambda model_id='sd15': (_PipeFalso(), 'cpu'))
    ruta = generate('un zorro en un bosque', seed=42)
    assert ruta.suffix == '.png'
    assert ruta.exists()
    assert ruta.stat().st_size > 0


def test_generate_rechaza_prompt_vacio():
    with pytest.raises(ValueError, match='vacío'):
        generate('   ')


def test_generate_rechaza_tamano_no_multiplo_de_8():
    with pytest.raises(ValueError, match='múltiplo de 8'):
        generate('un zorro', width=500)


def test_generate_rechaza_pasos_fuera_de_rango():
    with pytest.raises(ValueError, match='pasos'):
        generate('un zorro', steps=0)
    with pytest.raises(ValueError, match='pasos'):
        generate('un zorro', steps=99)


# ------------------------------------------------------------------ [1.5.0 img2img]
# Edición de una imagen existente con el mismo modelo SD 1.5. Todo con
# mocks: Pillow no está instalado en este entorno (viene con `diffusers`),
# así que se inyecta un módulo PIL falso en sys.modules, y el pipeline
# img2img se sustituye por uno falso que registra con qué se le llamó.


class _ImagenEntradaFalsa:
    """Pillow falsa: solo lo que usa `_open_input_image`."""

    def __init__(self, size=(512, 512)):
        self.size = size
        self.resize_calls = []

    def load(self):
        return None

    def convert(self, mode):
        assert mode == 'RGB'
        return self

    def resize(self, size, resample=None):
        self.resize_calls.append(size)
        nueva = _ImagenEntradaFalsa(size)
        nueva.resize_calls = self.resize_calls
        return nueva


def _instalar_pil_falsa(monkeypatch, size=(512, 512)):
    """Inyecta un módulo PIL falso en sys.modules y devuelve la imagen
    falsa que `Image.open` entregará (para inspeccionar qué se le hizo)."""
    import sys
    import types

    imagen = _ImagenEntradaFalsa(size)
    modulo_image = types.ModuleType('PIL.Image')
    modulo_image.LANCZOS = 1
    modulo_image.open = lambda _path: imagen
    pil = types.ModuleType('PIL')
    pil.Image = modulo_image
    monkeypatch.setitem(sys.modules, 'PIL', pil)
    monkeypatch.setitem(sys.modules, 'PIL.Image', modulo_image)
    return imagen


class _PipeImg2ImgFalso:
    device = 'cpu'

    def __init__(self):
        self.llamadas = []

    def __call__(self, **kwargs):
        self.llamadas.append(kwargs)
        return type('Resultado', (), {'images': [_ImagenFalsa()]})()


def _origen_png(tmp_path, nombre='foto.png'):
    origen = tmp_path / nombre
    origen.write_bytes(b'\x89PNG\r\n\x1a\n' + b'\x00' * 10)
    return origen


def test_transform_con_runner_mockeado_guarda_el_png(monkeypatch, tmp_path):
    _fake_model_dir(monkeypatch)
    entrada = _instalar_pil_falsa(monkeypatch)
    pipe = _PipeImg2ImgFalso()
    monkeypatch.setattr(images, '_load_img2img_pipeline', lambda model_id='sd15': (pipe, 'cpu'))
    origen = _origen_png(tmp_path)
    antes = origen.read_bytes()
    ruta = transform(str(origen), 'turn it into a watercolor painting', strength=0.6, seed=7)
    assert ruta.name.startswith('editada-')
    assert ruta.suffix == '.png'
    assert ruta.exists()
    assert ruta.stat().st_size > 0
    # La imagen de entrada nunca se toca.
    assert origen.read_bytes() == antes
    assert len(pipe.llamadas) == 1
    llamada = pipe.llamadas[0]
    assert llamada['prompt'] == 'turn it into a watercolor painting'
    assert llamada['image'] is entrada
    assert llamada['strength'] == 0.6
    assert llamada['num_inference_steps'] == 25
    assert llamada['guidance_scale'] == 7.5


def test_transform_sin_modelo_da_mensaje_claro(monkeypatch, tmp_path):
    _instalar_pil_falsa(monkeypatch)
    origen = _origen_png(tmp_path)
    with pytest.raises(ImageModelNotInstalled) as excinfo:
        transform(str(origen), 'un zorro en un bosque')
    assert 'no está instalado' in str(excinfo.value).lower()


def test_transform_sin_diffusers_da_mensaje_claro(monkeypatch, tmp_path):
    _fake_model_dir(monkeypatch)
    _instalar_pil_falsa(monkeypatch)
    origen = _origen_png(tmp_path)
    with pytest.raises(ImageModelNotInstalled) as excinfo:
        transform(str(origen), 'un zorro en un bosque')
    mensaje = str(excinfo.value)
    assert 'diffusers' in mensaje.lower() or 'no está instalado' in mensaje.lower()
    assert 'pip install diffusers' in mensaje


def test_transform_sin_pillow_da_mensaje_claro(monkeypatch, tmp_path):
    import sys
    _fake_model_dir(monkeypatch)
    # Simular que Pillow no está: con None en sys.modules el import falla
    # igual que si la librería no existiera (aquí no está instalada, pero
    # el test tiene que valer también en un equipo que sí la tenga).
    monkeypatch.setitem(sys.modules, 'PIL', None)
    monkeypatch.setitem(sys.modules, 'PIL.Image', None)
    origen = _origen_png(tmp_path)
    with pytest.raises(ImageModelNotInstalled) as excinfo:
        transform(str(origen), 'un zorro en un bosque')
    assert 'pillow' in str(excinfo.value).lower()


def test_transform_rechaza_fuerza_fuera_de_rango():
    with pytest.raises(ValueError, match='fuerza'):
        transform('foto.png', 'un zorro', strength=-0.1)
    with pytest.raises(ValueError, match='fuerza'):
        transform('foto.png', 'un zorro', strength=1.5)
    with pytest.raises(ValueError, match='fuerza'):
        transform('foto.png', 'un zorro', strength='mucha')


def test_transform_rechaza_imagen_inexistente():
    with pytest.raises(ValueError, match='no existe'):
        transform('/no/existe/foto.png', 'un zorro')


def test_transform_rechaza_extension_no_admitida(tmp_path):
    texto = tmp_path / 'nota.txt'
    texto.write_text('hola')
    with pytest.raises(ValueError, match='Formato no admitido'):
        transform(str(texto), 'un zorro')


def test_transform_rechaza_prompt_vacio(monkeypatch, tmp_path):
    _instalar_pil_falsa(monkeypatch)
    origen = _origen_png(tmp_path)
    with pytest.raises(ValueError, match='vacío'):
        transform(str(origen), '   ')


def test_transform_ajusta_la_entrada_a_multiplo_de_8(monkeypatch, tmp_path):
    _fake_model_dir(monkeypatch)
    entrada = _instalar_pil_falsa(monkeypatch, size=(1000, 777))
    pipe = _PipeImg2ImgFalso()
    monkeypatch.setattr(images, '_load_img2img_pipeline', lambda model_id='sd15': (pipe, 'cpu'))
    origen = _origen_png(tmp_path)
    transform(str(origen), 'un zorro')
    # 777 no es múltiplo de 8: se redondea hacia abajo a 776.
    assert entrada.resize_calls == [(1000, 776)]
    assert pipe.llamadas[0]['image'].size == (1000, 776)


def test_transform_reduce_una_entrada_muy_grande(monkeypatch, tmp_path):
    _fake_model_dir(monkeypatch)
    entrada = _instalar_pil_falsa(monkeypatch, size=(2048, 1536))
    pipe = _PipeImg2ImgFalso()
    monkeypatch.setattr(images, '_load_img2img_pipeline', lambda model_id='sd15': (pipe, 'cpu'))
    origen = _origen_png(tmp_path)
    transform(str(origen), 'un zorro')
    # El lado mayor se acota a 1024 px antes de entrar al pipeline.
    assert entrada.resize_calls == [(1024, 768)]
    assert pipe.llamadas[0]['image'].size == (1024, 768)


# ------------------------------------------------- semilla y bomba de descompresión
def test_generate_rechaza_semilla_no_numerica_antes_de_cargar_el_modelo():
    # Antes `int(seed)` rompía con un ValueError crudo de Python, y además
    # después de cargar el pipeline. El error tiene que ser claro y salir
    # antes de la carga: aquí ni siquiera hay modelo instalado.
    with pytest.raises(ValueError, match='semilla'):
        generate('un zorro', seed='no-numero')


def test_transform_rechaza_semilla_no_numerica(monkeypatch, tmp_path):
    _instalar_pil_falsa(monkeypatch)
    origen = _origen_png(tmp_path)
    with pytest.raises(ValueError, match='semilla'):
        transform(str(origen), 'un zorro', seed='abc')


def test_transform_rechaza_imagen_gigante_antes_de_decodificarla(monkeypatch, tmp_path):
    # 10000x6000 = 60 MP > 50 MP: se rechaza por la cabecera, sin decodificar
    # nada. Con la PIL falsa basta el tamaño declarado; la prueba con Pillow
    # real está más abajo.
    _instalar_pil_falsa(monkeypatch, size=(10000, 6000))
    origen = _origen_png(tmp_path)
    with pytest.raises(ValueError, match='demasiado grande'):
        transform(str(origen), 'un zorro')


def test_transform_acepta_gif_con_la_pil_falsa(monkeypatch, tmp_path):
    # GIF unificado con la visión (ui/webstudio.py ya lo aceptaba): entra
    # como los demás formatos y se edita su primer fotograma.
    _fake_model_dir(monkeypatch)
    _instalar_pil_falsa(monkeypatch)
    pipe = _PipeImg2ImgFalso()
    monkeypatch.setattr(images, '_load_img2img_pipeline', lambda model_id='sd15': (pipe, 'cpu'))
    origen = tmp_path / 'anim.gif'
    origen.write_bytes(b'GIF89a' + b'\x00' * 10)
    ruta = transform(str(origen), 'un zorro')
    assert ruta.exists()
    assert len(pipe.llamadas) == 1


def _png_solo_cabecera(ruta, width, height):
    """PNG con solo la cabecera IHDR: declara el tamaño sin píxeles.

    Sirve para probar el tope de píxeles con Pillow real sin reservar
    cientos de MB: si el código intentara decodificarlo, fallaría con un
    error de PNG truncado, no con "demasiado grande"."""
    import struct
    import zlib

    def chunk(tipo, datos):
        cuerpo = struct.pack('>I', len(datos)) + tipo + datos
        return cuerpo + struct.pack('>I', zlib.crc32(tipo + datos) & 0xFFFFFFFF)

    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    ruta.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IEND', b''))


def test_open_input_image_rechaza_png_gigante_con_pillow_real(tmp_path):
    pytest.importorskip('PIL')
    from services.images import _open_input_image
    ruta = tmp_path / 'gigante.png'
    _png_solo_cabecera(ruta, 10000, 6000)
    with pytest.raises(ValueError, match='demasiado grande'):
        _open_input_image(ruta)


def test_open_input_image_acepta_gif_real_y_toma_el_primer_fotograma(tmp_path):
    pytest.importorskip('PIL')
    from PIL import Image
    from services.images import _open_input_image
    ruta = tmp_path / 'anim.gif'
    rojo = Image.new('RGB', (16, 16), (255, 0, 0))
    azul = Image.new('RGB', (16, 16), (0, 0, 255))
    rojo.save(ruta, save_all=True, append_images=[azul], duration=100, loop=0)
    imagen = _open_input_image(ruta)
    assert imagen.mode == 'RGB'
    assert imagen.size == (16, 16)
    assert imagen.getpixel((0, 0)) == (255, 0, 0), 'se edita el primer fotograma'
