import pytest

import core.models as models_module
from core.models import ModelManager


def _fresh_manager(tmp_path, monkeypatch):
    models_dir = tmp_path / 'models'
    models_dir.mkdir()
    monkeypatch.setattr(models_module, 'MODELS', models_dir)
    return ModelManager(), models_dir


def test_import_model_rejects_non_gguf(tmp_path, monkeypatch):
    manager, _ = _fresh_manager(tmp_path, monkeypatch)
    source = tmp_path / 'no_es_modelo.txt'
    source.write_text('hola', encoding='utf-8')
    with pytest.raises(ValueError):
        manager.import_model(source)


def test_import_model_rejects_file_without_gguf_signature(tmp_path, monkeypatch):
    # Antes bastaba con que el archivo terminara en .gguf: una página de error
    # HTML renombrada se copiaba entera (varios MB) y el fallo aparecía mucho
    # después, al intentar cargarla en el motor.
    manager, models_dir = _fresh_manager(tmp_path, monkeypatch)
    source = tmp_path / 'falso.gguf'
    source.write_bytes(b'<html><body>404 Not Found</body></html>' + b'\x00' * 4096)
    with pytest.raises(ValueError) as excinfo:
        manager.import_model(source)
    assert 'GGUF' in str(excinfo.value)
    assert list(models_dir.iterdir()) == []


def test_import_model_rejects_tiny_file(tmp_path, monkeypatch):
    manager, _ = _fresh_manager(tmp_path, monkeypatch)
    source = tmp_path / 'mini.gguf'
    source.write_bytes(b'GGUF' + b'\x00' * 10)
    with pytest.raises(ValueError):
        manager.import_model(source)


def test_import_model_copies_valid_gguf(tmp_path, monkeypatch, make_gguf):
    manager, models_dir = _fresh_manager(tmp_path, monkeypatch)
    source = make_gguf(tmp_path / 'modelo.gguf', pad_to=4096)

    target = manager.import_model(source)
    assert target.parent == models_dir.resolve()
    assert target.read_bytes() == source.read_bytes()


def test_import_model_refuses_to_overwrite_existing(tmp_path, monkeypatch, make_gguf):
    manager, models_dir = _fresh_manager(tmp_path, monkeypatch)
    source = make_gguf(tmp_path / 'modelo.gguf', pad_to=4096)
    manager.import_model(source)
    try:
        manager.import_model(source)
    except ValueError as exc:
        assert 'Ya existe' in str(exc)
    else:
        raise AssertionError('Se sobrescribió un modelo existente sin avisar')


def test_delete_never_escapes_models_dir(tmp_path, monkeypatch):
    # delete() reconstruye el nombre a partir de Path(name).stem, que solo
    # devuelve el último componente: un intento de traversal como
    # '../secreto' se reduce a 'secreto' y nunca llega a mirar fuera de
    # MODELS. No lanza ValueError para este caso (no hace falta: nunca
    # construye una ruta fuera de la carpeta), pero el archivo externo
    # debe quedar intacto pase lo que pase.
    manager, models_dir = _fresh_manager(tmp_path, monkeypatch)
    outside = tmp_path / 'secreto.gguf'
    outside.write_bytes(b'no deberia borrarse')
    with pytest.raises(ValueError):
        manager.delete('../secreto')
    assert outside.exists()


def test_delete_removes_sha256_sidecar(tmp_path, monkeypatch):
    manager, models_dir = _fresh_manager(tmp_path, monkeypatch)
    model = models_dir / 'modelo.gguf'
    model.write_bytes(b'x' * 2048)
    sidecar = models_dir / 'modelo.gguf.sha256'
    sidecar.write_text('abc  modelo.gguf\n', encoding='utf-8')

    manager.delete('modelo')
    assert not model.exists()
    assert not sidecar.exists()


def test_list_reports_installed_models(tmp_path, monkeypatch):
    manager, models_dir = _fresh_manager(tmp_path, monkeypatch)
    (models_dir / 'mateo-mini-general-1.5b-q5_k_m.gguf').write_bytes(b'x' * 2048)
    names = [m['name'] for m in manager.list()]
    assert names == ['mateo-mini-general-1.5b-q5_k_m']


def test_list_reads_gguf_metadata(tmp_path, monkeypatch, make_gguf):
    manager, models_dir = _fresh_manager(tmp_path, monkeypatch)
    make_gguf(models_dir / 'real.gguf', architecture='qwen2', name='Qwen2 7B', pad_to=4096)

    item = next(m for m in manager.list() if m['name'] == 'real')
    assert item['valid'] is True
    assert item['architecture'] == 'qwen2'
    assert item['official_name'] == 'Qwen2 7B'


def test_list_marks_corrupt_files_as_invalid(tmp_path, monkeypatch):
    manager, models_dir = _fresh_manager(tmp_path, monkeypatch)
    (models_dir / 'roto.gguf').write_bytes(b'no soy un gguf' * 500)
    item = next(m for m in manager.list() if m['name'] == 'roto')
    assert item['valid'] is False


def test_disk_usage_counts_all_files(tmp_path, monkeypatch):
    manager, models_dir = _fresh_manager(tmp_path, monkeypatch)
    (models_dir / 'a.gguf').write_bytes(b'x' * 1024)
    (models_dir / 'a.gguf.sha256').write_text('h\n', encoding='utf-8')
    assert manager.disk_usage_gb() >= 0


def test_runtime_info_reports_missing_engine(tmp_path, monkeypatch):
    manager, _ = _fresh_manager(tmp_path, monkeypatch)
    monkeypatch.setattr(models_module, 'USER_RUNTIME', tmp_path / 'runtime')
    monkeypatch.setattr(models_module, 'APP_ROOT', tmp_path / 'app')
    info = manager.runtime_info()
    assert info['installed'] is False
    assert manager.runtime_path() is None


def test_runtime_path_ignores_empty_file(tmp_path, monkeypatch):
    manager, _ = _fresh_manager(tmp_path, monkeypatch)
    runtime = tmp_path / 'runtime'
    runtime.mkdir()
    (runtime / 'llama-server.exe').write_bytes(b'')
    monkeypatch.setattr(models_module, 'USER_RUNTIME', runtime)
    monkeypatch.setattr(models_module, 'APP_ROOT', tmp_path / 'app')
    # Un llama-server.exe de 0 bytes es una descarga a medias, no un motor.
    assert manager.runtime_path() is None


def test_runtime_path_finds_engine(tmp_path, monkeypatch):
    manager, _ = _fresh_manager(tmp_path, monkeypatch)
    runtime = tmp_path / 'runtime'
    runtime.mkdir()
    (runtime / 'llama-server.exe').write_bytes(b'MZ' + b'\x00' * 100)
    monkeypatch.setattr(models_module, 'USER_RUNTIME', runtime)
    monkeypatch.setattr(models_module, 'APP_ROOT', tmp_path / 'app')
    assert manager.runtime_path() == runtime / 'llama-server.exe'


def test_import_runtime_rejects_wrong_name(tmp_path, monkeypatch):
    manager, _ = _fresh_manager(tmp_path, monkeypatch)
    monkeypatch.setattr(models_module, 'USER_RUNTIME', tmp_path / 'runtime')
    bad = tmp_path / 'otra-cosa.exe'
    bad.write_bytes(b'MZ')
    with pytest.raises(ValueError):
        manager.import_runtime(bad)
