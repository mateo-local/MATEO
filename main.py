"""Punto de entrada de MATEO.

Además de la interfaz gráfica ofrece modos sin ventana, que son los que hacen
falta cuando algo va mal y la aplicación no arranca (una dependencia que falta,
una carpeta de datos inaccesible, un modelo corrupto…):

    python main.py --version        Muestra la versión y sale.
    python main.py --selftest       Comprueba configuración, base de datos,
                                    motor, modelos, hardware, herramientas y
                                    conocimiento. No abre ninguna ventana.
    python main.py --diagnostico    Escribe un informe técnico en un archivo,
                                    para enviarlo cuando algo falla.
    python main.py --reparar-db     Aparta una base de datos que no abre (sin
                                    borrarla) y crea una nueva.
    python main.py --help           Muestra esta ayuda.
    python main.py --jarvis-bandeja Arranca oculto en la bandeja (1.7.31).

Las comprobaciones viven en `core/diagnostics.py` y son las mismas que usa el
botón «Comprobar instalación» de Ajustes: una sola fuente de verdad. Antes
estaban escritas dentro de este archivo y la interfaz no podía usarlas.
"""
from __future__ import annotations
import sys


def _print(*parts):
    """Escribe en la consola si existe. En una compilación `--windowed` de
    PyInstaller `sys.stdout` es None y un print() normal lanzaría
    AttributeError, así que `--version` y `--selftest` fallarían justo en el
    ejecutable que se distribuye."""
    stream = getattr(sys, 'stdout', None)
    if stream is None:
        return
    try:
        print(*parts)
    except Exception:
        pass


def _selftest():
    from core.diagnostics import health_line, run_checks
    from core.version import get_version

    results = run_checks()
    _print(f'MATEO {get_version()} — autodiagnóstico\n')
    for result in results:
        _print(f'  {"OK  " if result["ok"] else "FALLO"} {result["name"]}: {result["detail"]}')
    resumen = health_line(results)
    _print()
    _print(resumen['text'] + '.')
    if not resumen['ok']:
        _print('Ejecuta `python main.py --diagnostico` y envía el archivo que genera.')
    return 0 if resumen['ok'] else 1


def _diagnostico():
    from core.diagnostics import write_report
    try:
        path = write_report()
    except Exception as exc:
        _print(f'No se pudo generar el informe: {exc}')
        return 1
    _print(f'Informe escrito en:\n  {path}')
    _print('')
    _print('No contiene conversaciones, títulos, memorias ni tareas: solo datos')
    _print('técnicos para poder reproducir un problema.')
    return 0


def _reparar_db():
    """Último recurso cuando la base de datos no abre.

    Primero comprueba si la base está sana: si lo está, no se toca nada y se
    explica que el problema es otro. Si no abre o no pasa `integrity_check`, se
    aparta junto a sus archivos WAL (no se borra: se renombra con la fecha) y se
    crea una nueva. Así el usuario recupera la aplicación sin perder el archivo
    original, que puede intentar recuperar después."""
    import shutil
    import sqlite3
    import time as _time

    from core.config import DB
    from core.storage import Store, StorageError

    _print(f'Base de datos: {DB}')
    healthy = False
    if DB.exists():
        # La conexión se cierra explícitamente: `with sqlite3.connect(...)` solo
        # hace commit, no cierra, y el archivo seguía bloqueado por nosotros
        # mismos al intentar moverlo (WinError 32).
        connection = None
        try:
            connection = sqlite3.connect(DB, timeout=5)
            healthy = connection.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        except sqlite3.Error:
            healthy = False
        finally:
            if connection is not None:
                try:
                    connection.close()
                except sqlite3.Error:
                    pass
    if healthy:
        _print('La base de datos abre y pasa la comprobación de integridad.')
        _print('No se ha modificado nada. Si MATEO no arranca, ejecuta')
        _print('`python main.py --diagnostico` y revisa el informe.')
        return 0

    stamp = _time.strftime('%Y%m%d_%H%M%S')
    moved = []
    for candidate in (DB, DB.with_name(DB.name + '-wal'), DB.with_name(DB.name + '-shm')):
        if candidate.exists():
            target = candidate.with_name(candidate.name + f'.corrupto-{stamp}')
            try:
                shutil.move(str(candidate), str(target))
                moved.append(target.name)
            except OSError as exc:
                _print(f'No se pudo apartar {candidate.name}: {exc}')
                return 1
    _print('Se han apartado: ' + (', '.join(moved) if moved else '(no había archivos)'))
    try:
        Store().close()
    except StorageError as exc:
        _print(str(exc))
        return 1
    _print('Base nueva creada. Las conversaciones anteriores siguen en los archivos')
    _print('`.corrupto-*` de la misma carpeta, por si quieres intentar recuperarlas.')
    return 0


def _fatal(exc):
    """Muestra un error de arranque legible en vez de un traceback en consola.

    En una compilación `--windowed` la consola no existe, así que sin esto el
    usuario vería la ventana cerrarse sin explicación. Es un diálogo propio
    en español: el `QMessageBox.critical` nativo muestra el botón «OK» en
    inglés y una ventana blanca que desentona."""
    import traceback
    traceback.print_exc()
    try:
        from PySide6.QtWidgets import (QApplication, QDialog, QLabel,
                                       QPushButton, QVBoxLayout)
        app = QApplication.instance() or QApplication([])
        dialogo = QDialog()
        dialogo.setWindowTitle('MATEO no pudo iniciar')
        dialogo.setModal(True)
        etiqueta = QLabel(str(exc))
        etiqueta.setWordWrap(True)
        boton = QPushButton('Entendido', dialogo)
        boton.clicked.connect(dialogo.accept)
        disposicion = QVBoxLayout(dialogo)
        disposicion.addWidget(etiqueta)
        disposicion.addWidget(boton)
        dialogo.exec()
    except Exception:
        pass


def main():
    args = sys.argv[1:]
    if '--version' in args or '-V' in args:
        from core.version import get_version
        _print(get_version())
        return 0
    if '--selftest' in args:
        return _selftest()
    if '--diagnostico' in args or '--diagnostic' in args:
        return _diagnostico()
    if '--reparar-db' in args or '--repair-db' in args:
        return _reparar_db()
    if '--help' in args or '-h' in args:
        _print(__doc__)
        return 0

    # A partir de aquí se abre la interfaz. El capturador de fallos se instala
    # antes que nada: si la aplicación se cae al arrancar, queremos el motivo
    # escrito, no un cierre silencioso.
    from core.diagnostics import install_crash_handler
    install_crash_handler()

    from ui.webstudio import run
    try:
        run(iniciar_oculto='--jarvis-bandeja' in args)
    except Exception as exc:
        # Sin esto, un fallo de arranque (base de datos bloqueada, permiso
        # denegado, Qt sin inicializar) se veía como un traceback y la ventana
        # desaparecía. Ahora queda el diálogo y el registro.
        _fatal(exc)
        return 1
    return 0


if __name__ == '__main__':
    # [1.6.3 H9] En la build congelada de Windows (PyInstaller) el método
    # de arranque de multiprocessing es 'spawn': sin esta llamada el hijo
    # de extracción de PDF relanzaría la aplicación entera en vez de
    # ejecutar solo la función trabajadora. En Linux no cambia nada
    # (fork), pero se deja aquí para que la misma línea cubra ambas.
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
