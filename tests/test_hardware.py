import types

import psutil
import pytest

import core.hardware as hw
from core.hardware import _gpu_vendor, recommend, summary


def test_gpu_vendor_detection():
    assert _gpu_vendor('NVIDIA GeForce RTX 4070') == 'NVIDIA'
    assert _gpu_vendor('AMD Radeon RX 7800 XT') == 'AMD'
    assert _gpu_vendor('Intel Arc A770') == 'Intel'
    assert _gpu_vendor('Microsoft Basic Display Adapter') == 'Desconocida'


def test_gpu_vendor_ignores_nvidia_smi_error_text():
    # nvidia-smi imprime sus errores en stdout. Antes ese texto se guardaba
    # como nombre de la GPU y aparecía en Ajustes como si fuera la tarjeta.
    assert _gpu_vendor('Failed to initialize NVML: Unknown Error') == 'Desconocida'


def test_recommend_extreme_profile():
    profile = recommend({'ram_gb': 64, 'vram_gb': 24, 'cores': 16})
    assert profile['name'] == 'Extremo'
    assert profile['ctx'] >= 8192


def test_recommend_advanced_profile():
    assert recommend({'ram_gb': 32, 'vram_gb': 12, 'cores': 8})['name'] == 'Avanzado'


def test_recommend_balanced_profile():
    profile = recommend({'ram_gb': 16, 'vram_gb': 0, 'cores': 8})
    assert profile['name'] == 'Equilibrado'
    assert profile['ctx'] == 4096


def test_recommend_basic_profile_uses_no_gpu():
    profile = recommend({'ram_gb': 8, 'vram_gb': 0, 'cores': 4})
    assert profile['name'] == 'Básico'
    assert profile['gpu_layers'] == 0


def test_threads_follow_physical_cores():
    # Antes se recomendaba siempre 8 hilos, sin mirar la CPU: en un equipo de
    # 4 núcleos el motor se peleaba consigo mismo.
    assert recommend({'ram_gb': 32, 'vram_gb': 0, 'cores': 4})['threads'] == 4
    assert recommend({'ram_gb': 32, 'vram_gb': 0, 'cores': 8})['threads'] == 8


def test_threads_are_capped_and_floored():
    assert recommend({'ram_gb': 32, 'vram_gb': 0, 'cores': 64})['threads'] == 16
    assert recommend({'ram_gb': 32, 'vram_gb': 0, 'cores': 1})['threads'] == 2


def test_recommend_handles_missing_data():
    profile = recommend({})
    assert profile['name'] == 'Básico'
    assert profile['threads'] >= 2


def test_summary_mentions_key_facts():
    text = summary({'cpu': 'Ryzen 7', 'ram_gb': 32, 'gpu': 'RTX 4070', 'vram_gb': 12,
                    'cuda': True, 'cores': 8,
                    'profile': {'name': 'Avanzado', 'model': '14B Q5_K_M'}})
    assert 'Ryzen 7' in text
    assert '32' in text
    assert 'RTX 4070' in text
    assert 'CUDA' in text
    assert 'Avanzado' in text


def test_summary_without_data_does_not_crash():
    assert summary(None)
    assert summary({})


# --------------------------------------------------------- RAM desde WMI
def _fake_windows(monkeypatch, wmi_ram):
    """Deja `detect()` en un Windows de mentira: psutil da 32 GB, WMI responde
    lo que le pidamos y no hay nvidia-smi (para no tocar la GPU real)."""
    monkeypatch.setattr(hw.platform, 'system', lambda: 'Windows')
    monkeypatch.setattr(psutil, 'virtual_memory',
                        lambda: types.SimpleNamespace(total=32 * 1024 ** 3))
    monkeypatch.setattr(hw.shutil, 'which', lambda name: None)

    def fake_run(args):
        if any('TotalPhysicalMemory' in str(arg) for arg in args):
            return wmi_ram
        return 'Intel UHD Graphics'

    monkeypatch.setattr(hw, '_run', fake_run)


def test_detect_keeps_psutil_ram_when_wmi_returns_zero(monkeypatch):
    # Regresión: un `Get-CimInstance` restringido devuelve 0 y antes pisaba el
    # dato bueno de psutil. El equipo acababa clasificado como «Básico» y se
    # recomendaba un 3B teniendo 32 GB de RAM.
    _fake_windows(monkeypatch, '0')
    info = hw.detect()
    assert info['ram_gb'] == pytest.approx(32.0, abs=0.2)
    assert info['profile']['name'] != 'Básico'


def test_detect_keeps_psutil_ram_when_wmi_returns_rubbish(monkeypatch):
    _fake_windows(monkeypatch, 'no disponible')
    assert hw.detect()['ram_gb'] == pytest.approx(32.0, abs=0.2)


def test_detect_uses_wmi_when_it_is_the_only_source(monkeypatch):
    # Sin psutil (import roto, por ejemplo) el valor de WMI sí debe servir.
    _fake_windows(monkeypatch, '64')
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: (_ for _ in ()).throw(RuntimeError('sin psutil')))
    assert hw.detect()['ram_gb'] == pytest.approx(64.0, abs=0.1)
