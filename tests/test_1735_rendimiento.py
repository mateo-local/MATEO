"""1.7.35: sin ventanas de consola y snapshot sin trabajo repetido."""
import pathlib, time
ROOT = pathlib.Path(__file__).resolve().parents[1]

def test_telemetria_no_bloquea_tras_primera_foto():
    from services.jarvis_telemetria import Telemetria
    llamadas={'n':0}
    def runner(argv, timeout):
        llamadas['n']+=1; time.sleep(0.3); return '10, GPU'
    t=Telemetria(modulo_psutil=None, runner=runner, intervalo_cache=0.0, intervalo_gpu=0.0)
    t.foto()
    inicio=time.monotonic(); t.foto(); t.foto()
    assert time.monotonic()-inicio < 0.15, "foto() bloqueó la UI esperando nvidia-smi"

def test_helper_proceso():
    from core.proceso import kwargs_sin_ventana
    kw=kwargs_sin_ventana({'timeout':1})
    assert kw['timeout']==1
