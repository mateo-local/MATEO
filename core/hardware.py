from __future__ import annotations
import os, platform, shutil, subprocess
from . import proceso

_GPU_HINTS = (
    ('nvidia', 'NVIDIA'), ('geforce', 'NVIDIA'), ('quadro', 'NVIDIA'), ('rtx', 'NVIDIA'),
    ('radeon', 'AMD'), ('amd ', 'AMD'), ('rx ', 'AMD'),
    ('intel', 'Intel'), ('arc ', 'Intel'), ('iris', 'Intel'), ('uhd', 'Intel'),
)


def _run(args):
    try:
        return proceso.run(args, shell=False, capture_output=True, text=True, timeout=8,
                              errors='replace').stdout.strip()
    except Exception:
        return ''


def _cpu_name():
    name = platform.processor() or ''
    if platform.system() == 'Windows':
        # El registro es más fiable que Win32_Processor vía PowerShell (que
        # tarda ~1 s y a veces devuelve una cadena vacía en equipos con
        # varios grupos de procesadores).
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
                value = winreg.QueryValueEx(key, 'ProcessorNameString')[0]
                if value:
                    return value.strip()
        except Exception:
            pass
        wmi = _run(['powershell', '-NoProfile', '-Command', '(Get-CimInstance Win32_Processor).Name'])
        if wmi:
            return wmi.splitlines()[0].strip()
    return name or 'Desconocido'


def _cores():
    """Núcleos físicos y lógicos. Antes se recomendaba un número fijo de hilos
    (8) para cualquier CPU; en un equipo de 4 núcleos eso hacía que el motor se
    peleara consigo mismo y en uno de 32 desaprovechaba la mitad."""
    physical = logical = None
    try:
        import psutil
        physical = psutil.cpu_count(logical=False)
        logical = psutil.cpu_count(logical=True)
    except Exception:
        pass
    if not logical:
        logical = os.cpu_count()
    if not physical:
        physical = logical
    return physical, logical


def _gpu_vendor(name):
    low = (name or '').lower()
    for needle, vendor in _GPU_HINTS:
        if needle in low:
            return vendor
    return 'Desconocida'


def detect():
    info = {'os': platform.platform(), 'cpu': _cpu_name(), 'ram_gb': 0, 'gpu': 'No detectada',
            'gpu_vendor': 'Desconocida', 'vram_gb': 0, 'cuda': False, 'cores': 0, 'threads': 0,
            # Capacidad de cómputo de la GPU (8.9 Ada, 12.0 Blackwell…). Sirve
            # para no instalar un runtime CUDA demasiado antiguo para el chip:
            # las RTX 50 necesitan CUDA 12.8 o superior.
            'compute_cap': 0.0}
    physical, logical = _cores()
    info['cores'] = physical or 0
    info['threads'] = logical or 0
    try:
        import psutil
        info['ram_gb'] = round(psutil.virtual_memory().total / 1024 ** 3, 1)
    except Exception:
        pass
    if platform.system() == 'Windows':
        gpu = _run(['powershell', '-NoProfile', '-Command',
                    '(Get-CimInstance Win32_VideoController | Select-Object -First 1).Name'])
        ram = _run(['powershell', '-NoProfile', '-Command',
                    '[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)'])
        if gpu:
            info['gpu'] = gpu.splitlines()[0].strip()
        # `Get-CimInstance` devuelve 0 o una cadena vacía cuando WMI está
        # restringido (servicios, algunas políticas de empresa, equipos
        # virtualizados). Antes ese 0 se escribía encima del valor de psutil y
        # el equipo quedaba clasificado como «Básico»: se recomendaba un 3B a
        # una máquina de 32 GB con GPU. Solo se acepta el dato de WMI cuando es
        # plausible y mejora lo que ya sabemos.
        try:
            ram_wmi = float(ram.replace(',', '.'))
        except (TypeError, ValueError):
            ram_wmi = 0.0
        if 1.0 <= ram_wmi <= 4096 and ram_wmi > (info['ram_gb'] or 0):
            info['ram_gb'] = ram_wmi
    smi = shutil.which('nvidia-smi')
    if smi:
        out = _run([smi, '--query-gpu=name,memory.total,compute_cap', '--format=csv,noheader,nounits'])
        # nvidia-smi también imprime errores en stdout (por ejemplo
        # "Failed to initialize NVML: Unknown Error" cuando el controlador no
        # responde). Antes ese texto se guardaba como nombre de la GPU y
        # aparecía en Ajustes como si fuera el modelo de tarjeta.
        parts = out.splitlines()[0].split(',') if out else []
        if len(parts) < 2:
            # Controladores antiguos no conocen `compute_cap` y la consulta
            # entera falla. En ese caso se pregunta solo lo imprescindible,
            # que es lo que funcionaba antes.
            out = _run([smi, '--query-gpu=name,memory.total', '--format=csv,noheader,nounits'])
            parts = out.splitlines()[0].split(',') if out else []
        if len(parts) >= 2:
            try:
                vram = round(float(parts[1].strip()) / 1024, 1)
            except ValueError:
                vram = None
            if vram and vram > 0:
                info['gpu'] = parts[0].strip()
                info['vram_gb'] = vram
            if len(parts) >= 3:
                try:
                    info['compute_cap'] = float(parts[2].strip())
                except ValueError:
                    pass
    info['gpu_vendor'] = _gpu_vendor(info['gpu'])
    # Solo NVIDIA expone CUDA. Antes bastaba con que el nombre contuviera
    # "nvidia" para activar CUDA aunque no hubiera nvidia-smi ni VRAM
    # detectable, y se descargaba la build CUDA para un equipo que quizá no
    # podía usarla.
    info['cuda'] = info['gpu_vendor'] == 'NVIDIA' and bool(smi) and info['vram_gb'] > 0
    info['profile'] = recommend(info)
    return info


def recommend(info):
    """Perfil de ejecución a partir del hardware. `threads` se calcula sobre
    los núcleos físicos (los lógicos aportan poco en inferencia y compiten por
    la misma caché)."""
    ram = info.get('ram_gb', 0) or 0
    vram = info.get('vram_gb', 0) or 0
    cores = info.get('cores') or info.get('threads') or 4
    threads = max(2, min(int(cores), 16))
    if vram >= 20 and ram >= 48:
        return {'name': 'Extremo', 'model': '32B Q4_K_M', 'ctx': 16384, 'gpu_layers': 999, 'threads': threads}
    if vram >= 12 and ram >= 32:
        return {'name': 'Avanzado', 'model': '14B Q5_K_M', 'ctx': 8192, 'gpu_layers': 999, 'threads': threads}
    if vram >= 7 and ram >= 24:
        return {'name': 'Recomendado', 'model': '7B/8B Q5_K_M', 'ctx': 8192, 'gpu_layers': 999, 'threads': threads}
    if ram >= 16:
        return {'name': 'Equilibrado', 'model': '7B Q4_K_M', 'ctx': 4096, 'gpu_layers': 'auto', 'threads': threads}
    return {'name': 'Básico', 'model': '3B Q4_K_M', 'ctx': 4096, 'gpu_layers': 0, 'threads': threads}


def summary(info):
    """Texto corto para mostrar en Ajustes, en lugar de obligar al usuario a
    leer el JSON crudo."""
    info = info or {}
    gpu = info.get('gpu', 'No detectada')
    vram = info.get('vram_gb') or 0
    gpu_line = f'{gpu}' + (f' · {vram} GB VRAM' if vram else '')
    accelerator = 'CUDA' if info.get('cuda') else 'CPU'
    return (f"CPU: {info.get('cpu', 'Desconocida')} ({info.get('cores', '?')} núcleos)\n"
            f"RAM: {info.get('ram_gb', 0)} GB\n"
            f"GPU: {gpu_line}\n"
            f"Aceleración: {accelerator}\n"
            f"Perfil recomendado: {info.get('profile', {}).get('name', '—')} "
            f"({info.get('profile', {}).get('model', '—')})")
