from __future__ import annotations
from pathlib import Path
import os, shutil
from .config import APP_ROOT, MODELS, USER_RUNTIME

GGUF_MAGIC = b'GGUF'
MIN_MODEL_BYTES = 1024


def _quick_metadata(path):
    """Lee solo lo imprescindible del GGUF (arquitectura y nombre oficial) para
    poder mostrarlo en la lista de modelos. Se cachea por ruta + tamaño +
    mtime, así que el coste real es un `open()` por modelo la primera vez."""
    cache = ModelManager._meta_cache
    key = str(path)
    try:
        stat = path.stat()
        signature = (stat.st_size, stat.st_mtime_ns)
    except OSError:
        return {}
    hit = cache.get(key)
    if hit and hit[0] == signature:
        return hit[1]
    from services.downloader import read_gguf_metadata
    meta = read_gguf_metadata(path)
    cache[key] = (signature, meta)
    return meta


class ModelManager:
    _meta_cache = {}

    def list(self):
        items = []
        for p in sorted(MODELS.glob('*.gguf')):
            try:
                if not p.is_file():
                    continue
                size = p.stat().st_size
            except OSError:
                continue
            meta = _quick_metadata(p) if size >= MIN_MODEL_BYTES else {}
            items.append({
                'name': p.stem,
                'path': str(p),
                'size_gb': round(size / 1024 ** 3, 2),
                'valid': bool(meta.get('valid')),
                'architecture': meta.get('architecture', ''),
                'official_name': meta.get('name', ''),
                'file': p.name,
            })
        return items

    def disk_usage_gb(self):
        total = 0
        for p in MODELS.glob('*'):
            try:
                if p.is_file():
                    total += p.stat().st_size
            except OSError:
                continue
        return round(total / 1024 ** 3, 2)

    def import_model(self, source):
        source = Path(source).resolve()
        if source.suffix.lower() != '.gguf' or not source.is_file():
            raise ValueError('Selecciona un archivo GGUF válido.')
        try:
            size = source.stat().st_size
        except OSError as exc:
            raise ValueError(f'No se pudo leer el archivo: {exc}')
        if size < MIN_MODEL_BYTES:
            raise ValueError('El archivo es demasiado pequeño para ser un modelo GGUF.')
        # Comprobamos la firma ANTES de copiar: copiar 5 GB para descubrir
        # después que el archivo no era un modelo es una pérdida de tiempo y de
        # disco. Antes solo se miraba la extensión.
        with open(source, 'rb') as handle:
            if handle.read(4) != GGUF_MAGIC:
                raise ValueError('El archivo no empieza por la firma GGUF; no parece un modelo válido.')
        MODELS.mkdir(parents=True, exist_ok=True)
        target = (MODELS / source.name).resolve()
        if target.parent != MODELS.resolve():
            raise ValueError('Nombre de modelo no válido.')
        if source != target:
            if target.exists():
                raise ValueError(f'Ya existe un modelo con ese nombre: {target.name}. '
                                 'Renómbralo o elimínalo antes de importar.')
            shutil.copy2(source, target)
        self._meta_cache.pop(str(target), None)
        return target

    def delete(self, name):
        # [1.7.40] Bug real: Path(name).stem recortaba los nombres con
        # punto («mateo-mini-general-1.5b-q5_k_m» → «mateo-mini-general-1»,
        # «mateo-nano-0.6b-q8_0» → «mateo-nano-0»), así que se intentaba
        # borrar un archivo inexistente y missing_ok lo callaba: la
        # papelera no hacía nada. El nombre se usa EXACTO (es el stem del
        # archivo .gguf tal como lo devuelve list()); solo se rechaza si
        # trae separadores de carpeta o es vacío/«.»/«..».
        nombre = str(name or '').strip()
        if (not nombre or nombre in ('.', '..')
                or '/' in nombre or '\\' in nombre
                or Path(nombre).name != nombre):
            raise ValueError('Nombre de modelo no válido.')
        target = (MODELS / (nombre + '.gguf')).resolve()
        if target.parent != MODELS.resolve():
            raise ValueError('Ruta no válida.')
        if not target.is_file():
            raise FileNotFoundError(
                f'No se encontró el modelo «{nombre}» en disco; '
                'quizá ya se había borrado.')
        try:
            target.unlink()
        except PermissionError as exc:
            raise PermissionError(
                f'No se pudo borrar «{nombre}»: el archivo está en uso '
                '(probablemente cargado por el motor). Detén el modelo '
                'o cierra MATEO y vuelve a intentarlo.') from exc
        # El sidecar con el SHA-256 se quedaba huérfano al borrar el modelo.
        target.with_name(target.name + '.sha256').unlink(missing_ok=True)
        self._meta_cache.pop(str(target), None)
        return target

    def runtime_path(self):
        names = ('llama-server.exe', 'llama-server')
        for folder in (USER_RUNTIME, APP_ROOT / 'runtime'):
            for name in names:
                p = folder / name
                try:
                    if p.is_file() and p.stat().st_size > 0:
                        return p
                except OSError:
                    continue
        return None

    def runtime_info(self):
        path = self.runtime_path()
        if not path:
            return {'installed': False, 'path': '', 'size_gb': 0, 'splitter': False}
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        return {
            'installed': True,
            'path': str(path),
            'size_gb': round(size / 1024 ** 3, 2),
            'splitter': (USER_RUNTIME / 'llama-gguf-split.exe').exists(),
        }

    def import_runtime(self, source):
        source = Path(source).resolve()
        if not source.is_file() or source.name.lower() not in ('llama-server.exe', 'llama-server'):
            raise ValueError('Selecciona llama-server.exe.')
        target = USER_RUNTIME / ('llama-server.exe' if os.name == 'nt' else 'llama-server')
        shutil.copy2(source, target)
        for dll in source.parent.glob('*.dll'):
            try:
                shutil.copy2(dll, USER_RUNTIME / dll.name)
            except OSError:
                pass
        if os.name != 'nt':
            target.chmod(0o755)
        return target
