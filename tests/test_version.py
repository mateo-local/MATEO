"""La versión debe ser la misma en todas partes.

En RC11 había tres números distintos conviviendo: `VERSION` decía
`1.0.0-rc11`, el título de la ventana decía "MATEO Studio RC9" y
`installer/MATEO.iss` declaraba `1.0.0-rc9`. Estas pruebas impiden que vuelva
a pasar.
"""
from pathlib import Path

from core import version

ROOT = Path(__file__).resolve().parents[1]


def test_version_file_matches_constant():
    raw = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
    assert raw == version.__version__, 'VERSION y core/version.py se han desalineado'
    assert version.get_version() == raw


def test_installer_version_matches():
    iss = (ROOT / 'installer' / 'MATEO.iss').read_text(encoding='utf-8')
    assert f'#define MyAppVersion "{version.__version__}"' in iss


def test_window_title_contains_version():
    title = version.window_title()
    assert version.__version__ in title
    assert 'MATEO' in title


def test_version_is_single_token():
    assert version.__version__
    assert not any(ch.isspace() for ch in version.__version__)
    assert len(version.__version__) <= 32


def test_get_version_falls_back_when_file_missing(monkeypatch):
    monkeypatch.setattr(version, '_candidate_files', lambda: iter(()))
    assert version.get_version() == version.__version__
