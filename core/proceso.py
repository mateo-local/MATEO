"""Subprocesos sin ventana de consola (1.7.35, centralizado 1.7.36).

En Windows, una app GUI que lanza un programa de consola sin
CREATE_NO_WINDOW hace parpadear una ventana negra por milisegundos
y roba el foco. Todo subproceso de producción de MATEO pasa por
aquí: ningún callsite lanza subprocess directamente ni repite
creationflags suelto. Las banderas extra que un callsite necesite
(p. ej. DETACHED_PROCESS) se piden con flags_extra y este helper
siempre suma CREATE_NO_WINDOW en Windows.
"""
import subprocess, sys

def flags_sin_ventana():
    return getattr(subprocess, 'CREATE_NO_WINDOW', 0) if sys.platform=='win32' else 0

def kwargs_sin_ventana(extra=None):
    kw=dict(extra or {})
    flags_extra=kw.pop('flags_extra', 0) or 0
    if sys.platform=='win32':
        kw['creationflags']=kw.get('creationflags',0)|flags_extra|flags_sin_ventana()
    elif flags_extra:
        kw['creationflags']=kw.get('creationflags',0)|flags_extra
    return kw

def run(*args, **kwargs):
    return subprocess.run(*args, **kwargs_sin_ventana(kwargs))

def Popen(*args, **kwargs):
    return subprocess.Popen(*args, **kwargs_sin_ventana(kwargs))

# Alias históricos
run_sin_ventana=run
popen_sin_ventana=Popen
