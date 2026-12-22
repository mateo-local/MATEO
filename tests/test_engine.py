from pathlib import Path

from core.engine import (
    DEFAULT_OPTIONS, MAX_TOOL_CALLS, EngineError, LocalEngine,
    _friendly_startup_error,
)


def test_default_options_have_safe_values():
    # max_tokens acota la generación; top_p y repeat_penalty evitan repetición.
    assert DEFAULT_OPTIONS['max_tokens'] > 0
    assert 0 < DEFAULT_OPTIONS['top_p'] <= 1
    assert DEFAULT_OPTIONS['repeat_penalty'] >= 1
    assert DEFAULT_OPTIONS['temperature'] > 0
    assert MAX_TOOL_CALLS >= 4


def test_default_keys_are_serializable():
    # Todos deben poder ir al payload JSON de llama-server sin tipos raros.
    for v in DEFAULT_OPTIONS.values():
        assert isinstance(v, (int, float))


def test_payload_preserves_modern_sampling_options():
    engine = _engine()
    payload = engine._payload(
        'modelo',
        [{'role': 'user', 'content': 'hola'}],
        {
            'top_k': 40,
            'min_p': 0.05,
            'presence_penalty': 0.2,
            'frequency_penalty': 0.1,
            'seed': 123,
            'chat_template_kwargs': {'enable_thinking': False},
        },
    )
    assert payload['top_k'] == 40
    assert payload['min_p'] == 0.05
    assert payload['presence_penalty'] == 0.2
    assert payload['frequency_penalty'] == 0.1
    assert payload['seed'] == 123
    assert payload['chat_template_kwargs']['enable_thinking'] is False


def test_engine_error_is_a_runtime_error():
    # La interfaz captura RuntimeError; el tipo nuevo debe seguir siendo
    # compatible para no romper los `except Exception` existentes.
    assert issubclass(EngineError, RuntimeError)


# ------------------------------------------------------------------ mensajes
def test_friendly_error_empty_output():
    message = _friendly_startup_error('')
    assert 'inesperadamente' in message


def test_friendly_error_out_of_memory():
    message = _friendly_startup_error('ggml_cuda_host_malloc: failed to allocate 4096 MB\n'
                                      'llama_init_from_gpt_params: error: failed to allocate')
    assert 'memoria' in message.lower()
    assert 'contexto' in message.lower()


def test_friendly_error_unknown_architecture():
    message = _friendly_startup_error('error loading model: unknown model architecture: foobar')
    assert 'arquitectura' in message.lower()


def test_friendly_error_corrupt_model():
    message = _friendly_startup_error('llama_model_loader: failed to load model from x.gguf')
    assert 'dañado' in message or 'incompleto' in message


def test_friendly_error_port_in_use():
    message = _friendly_startup_error('couldn\'t bind to 127.0.0.1: server: address already in use')
    assert 'puerto' in message.lower()


def test_friendly_error_unknown_flag():
    message = _friendly_startup_error('error: unknown argument: --flash-attn')
    assert 'opciones' in message or 'Reinstálalo' in message


# ------------------------------------------------------------------ argumentos
class _StubManager:
    def runtime_path(self):
        return Path('C:/runtime/llama-server.exe')


def _engine(port=8123):
    """Instancia sin ejecutar __init__: así las pruebas no lanzan PowerShell
    para detectar hardware ni tocan el disco del usuario."""
    engine = LocalEngine.__new__(LocalEngine)
    engine.manager = _StubManager()
    engine.port = port
    return engine


PROFILE = {'ctx': 4096, 'gpu_layers': 999, 'threads': 8}
ITEM = {'path': 'C:/modelos/modelo.gguf'}


def test_launch_args_build_full_command_line():
    args = _engine()._launch_args(ITEM, PROFILE)
    assert args[0].endswith('llama-server.exe')
    assert args[args.index('--model') + 1] == 'C:/modelos/modelo.gguf'
    assert args[args.index('--port') + 1] == '8123'
    assert args[args.index('--ctx-size') + 1] == '4096'
    assert args[args.index('--flash-attn') + 1] == 'on'
    assert args[args.index('--gpu-layers') + 1] == '999'
    assert args[args.index('--threads') + 1] == '8'


def test_launch_args_skips_automatic_gpu_layers_and_threads():
    profile = {'ctx': 4096, 'gpu_layers': 'auto', 'threads': 'auto'}
    args = _engine()._launch_args(ITEM, profile)
    assert '--gpu-layers' not in args
    assert '--threads' not in args


def test_launch_args_can_disable_flash_attn():
    args = _engine()._launch_args(ITEM, PROFILE, flash_attn=False)
    assert '--flash-attn' not in args


def test_launch_args_adds_api_key_only_when_configured():
    engine = _engine()
    engine.api_key = 'local-test-key'
    args = engine._launch_args(ITEM, PROFILE)
    assert args[args.index('--api-key') + 1] == 'local-test-key'


def test_launch_args_keeps_model_named_on():
    # El reintento antiguo hacía `[a for a in args if a not in ('--flash-attn','on')]`,
    # que borraba CUALQUIER elemento igual a 'on'. Un modelo llamado 'on' (o una
    # ruta que contuviera ese token exacto) desaparecía de la línea de comandos.
    args = _engine()._launch_args({'path': 'on'}, PROFILE, flash_attn=False)
    assert 'on' in args
    assert '--flash-attn' not in args


def test_launch_args_honours_overrides():
    args = _engine()._launch_args(ITEM, PROFILE, flash_attn=False, ctx_override=2048, gpu_override=0)
    assert args[args.index('--ctx-size') + 1] == '2048'
    assert args[args.index('--gpu-layers') + 1] == '0'


def test_launch_args_uses_requested_port():
    args = _engine(port=9999)._launch_args(ITEM, PROFILE)
    assert args[args.index('--port') + 1] == '9999'
