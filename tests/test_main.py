"""Pruebas del punto de entrada y de la salida por consola."""
import main


def test_print_survives_missing_stdout(monkeypatch):
    # En una compilación --windowed de PyInstaller sys.stdout es None y un
    # print() normal lanza AttributeError. --version y --selftest fallaban
    # justo en el ejecutable que se distribuye.
    monkeypatch.setattr(main.sys, 'stdout', None)
    main._print('esto no debe lanzar')


def test_version_flag_prints_version(capsys, monkeypatch):
    monkeypatch.setattr(main.sys, 'argv', ['main.py', '--version'])
    from core.version import get_version
    assert main.main() == 0
    assert get_version() in capsys.readouterr().out


def test_selftest_runs_headless(capsys, monkeypatch):
    monkeypatch.setattr(main.sys, 'argv', ['main.py', '--selftest'])
    assert main.main() == 0
    output = capsys.readouterr().out
    assert 'autodiagnóstico' in output
    assert 'Configuración y carpetas' in output
    assert 'FALLO' not in output


def test_help_flag_prints_usage(capsys, monkeypatch):
    monkeypatch.setattr(main.sys, 'argv', ['main.py', '--help'])
    assert main.main() == 0
    assert '--selftest' in capsys.readouterr().out
