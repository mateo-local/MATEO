"""Instala un modelo del catálogo sin abrir la ventana de MATEO.

Sirve para tres cosas concretas:

  · preparar un equipo antes de la primera clase o demo (descargar el modelo
    mientras se hace otra cosa),
  · recuperar la instalación cuando la interfaz no arranca,
  · bajar modelos «sin filtro» a propósito, sin depender de que alguien
    encuentre el botón correcto en la pestaña de Modelos.

Uso:

    python tools/instalar_modelo.py --listar
    python tools/instalar_modelo.py sin-filtro-14b
    python tools/instalar_modelo.py --listar --todos

Escribe en la misma carpeta que usa la aplicación
(%LOCALAPPDATA%\\MATEO\\models), así que el modelo aparece en el selector en
cuanto termina. Reanuda descargas cortadas: si hay un .part, sigue desde ahí.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.config import MODELS  # noqa: E402
from services.downloader import MODELS_CATALOG, Installer  # noqa: E402


def _gb(value):
    return f'{value:,.1f} GB'.replace(',', ' ')


def listar(solo_sin_filtro=False):
    print(f'Carpeta de modelos: {MODELS}')
    print('')
    print(f'{"id":<24} {"tamaño":>10}  {"RAM":>7}  etiqueta')
    print('-' * 78)
    for model_id, entry in MODELS_CATALOG.items():
        if solo_sin_filtro and not entry.get('uncensored'):
            continue
        marca = ' ·sin filtro' if entry.get('uncensored') else ''
        print(f'{model_id:<24} {_gb(entry["size_gb"]):>10}  '
              f'{entry["min_ram_gb"]:>5} GB  {entry["label"]}{marca}')
    print('')
    print('Instala uno con:  python tools/instalar_modelo.py <id>')


def main():
    parser = argparse.ArgumentParser(description='Instala un modelo del catálogo de MATEO.')
    parser.add_argument('modelo', nargs='?', help='id del catálogo (ver --listar)')
    parser.add_argument('--listar', action='store_true', help='muestra el catálogo y sale')
    parser.add_argument('--todos', action='store_true',
                        help='con --listar, incluye también los modelos con filtro')
    args = parser.parse_args()

    if args.listar or not args.modelo:
        listar(solo_sin_filtro=not args.todos)
        return 0 if args.listar else 1

    entry = MODELS_CATALOG.get(args.modelo)
    if not entry:
        print(f'No existe el modelo «{args.modelo}». Usa --listar para ver los ids.', file=sys.stderr)
        return 2

    destino = MODELS / entry['target']
    if destino.exists():
        print(f'Ya está instalado: {destino}')
        return 0

    ultimo = [-1]

    def progreso(label, done, total):
        if not total:
            return
        pct = int(done * 100 / total)
        # Una línea cada 2 %: suficiente para ver que avanza sin llenar la
        # consola de 300 líneas por minuto.
        if pct // 2 == ultimo[0] // 2 and pct != 100:
            return
        ultimo[0] = pct
        print(f'\r{label}: {pct:3d} %  ({_gb(done / 1024 ** 3)} de {_gb(total / 1024 ** 3)})',
              end='', flush=True)

    print(f'Instalando «{entry["label"]}» ({_gb(entry["size_gb"])}) en {MODELS}')
    if entry.get('uncensored'):
        print('Aviso: modelo sin filtro de contenido. Puede generar texto explícito.')
    print('')
    try:
        ruta = Installer(progreso).install_catalog(args.modelo)
    except KeyboardInterrupt:
        print('\nCancelado. La descarga queda a medias en un .part y se reanuda al repetir.')
        return 130
    except Exception as exc:
        print(f'\nError: {exc}', file=sys.stderr)
        return 1
    print(f'\nListo: {ruta}')
    print('Abre MATEO y elígelo en el selector de modelos.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
