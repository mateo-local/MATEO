"""Agente de tareas de archivos — planes seguros y reversibles (1.7.27).

Jarvis puede organizar carpetas, pero nunca a lo loco: primero se
construye un PLAN (qué se crearía, qué se movería y a dónde, en texto
que Mateo puede leer), y nada se toca hasta que llega la confirmación
explícita —el mismo patrón que las acciones de PC de
`core/control_pc.py`, donde la autorización vive fuera del modelo—.
Sin `confirmado=True`, `ejecutar_plan` no crea ni mueve ni borra un
solo archivo.

Reglas que no se negocian:

  · Todo ocurre DENTRO de la carpeta base del plan. Cada ruta se
    valida resuelta contra la base (anti path traversal: un plan con
    `../fuera` se rechaza paso a paso, sin ejecutar ese paso) y los
    enlaces simbólicos no se siguen ni se mueven: un symlink dentro de
    Descargas que apunta fuera no es una puerta trasera.
  · Nunca se sobrescribe. Si el destino ya existe, el archivo llega
    con nombre nuevo («informe (1).pdf») y el resultado dice el
    nombre final real.
  · Cada paso se verifica después de hacerlo (el origen ya no está,
    el destino sí) y el resultado se informa paso a paso: un fallo a
    mitad no se disfraza de éxito.
  · Todo movimiento queda en un registro JSON para `deshacer_plan`,
    que revierte en orden inverso y retira las carpetas creadas si
    quedaron vacías.
  · «Borrar» aquí significa mover a la papelera local del plan
    (`.papelera-mateo` dentro de la base), nunca borrado permanente.
    Vaciar esa papelera es decisión de Mateo en el Explorador, no de
    este módulo.

Un plan es un dict serializable: {'tipo', 'base', 'pasos', 'omitidos',
'resumen'}. Cada paso: {'accion', 'origen', 'destino', 'descripcion'}
con accion en 'crear_carpeta' | 'mover' | 'papelera'.
"""
from __future__ import annotations

import fnmatch
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

PAPELERA = '.papelera-mateo'

# Extensión (minúsculas, con punto) -> subcarpeta de destino.
CATEGORIAS = {
    'Documentos': {'.pdf', '.doc', '.docx', '.odt', '.rtf', '.txt',
                   '.md', '.xls', '.xlsx', '.ods', '.csv', '.ppt',
                   '.pptx', '.odp', '.epub'},
    'Imágenes': {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp',
                 '.svg', '.ico', '.tif', '.tiff', '.heic', '.avif'},
    'Videos': {'.mp4', '.mkv', '.avi', '.mov', '.webm', '.wmv',
               '.m4v', '.mpg', '.mpeg'},
    'Audio': {'.mp3', '.wav', '.flac', '.ogg', '.m4a', '.aac', '.wma',
              '.opus'},
    'Comprimidos': {'.zip', '.rar', '.7z', '.tar', '.gz', '.bz2',
                    '.xz', '.iso'},
    'Programas': {'.exe', '.msi', '.bat', '.cmd', '.ps1', '.apk',
                  '.dmg', '.pkg', '.deb', '.appimage'},
    'Código': {'.py', '.js', '.ts', '.html', '.css', '.json', '.xml',
               '.java', '.c', '.cpp', '.h', '.cs', '.go', '.rs',
               '.php', '.rb', '.lua', '.sh', '.yml', '.yaml', '.toml'},
}
_EXTENSION_A_CATEGORIA = {ext: categoria
                          for categoria, exts in CATEGORIAS.items()
                          for ext in exts}
OTROS = 'Otros'


def _base_valida(carpeta):
    """Carpeta base resuelta y existente, o ValueError. La base sí
    puede ser un symlink (Mateo puede apuntar a su carpeta real); lo
    que se vigila es que ningún paso salga de ella una vez resuelta."""
    base = Path(carpeta).expanduser().resolve()
    if not base.is_dir():
        raise ValueError(f'La carpeta no existe o no es carpeta: {carpeta}')
    return base


def _dentro(base, ruta):
    """True si `ruta` resuelta queda dentro de `base` (o es la base)."""
    try:
        resuelta = Path(ruta).resolve()
    except (OSError, RuntimeError):
        return False
    return resuelta == base or base in resuelta.parents


def _sin_symlinks(base, ruta):
    """True si ningún componente de `ruta` entre la base y el final es
    un enlace simbólico. `resolve()` ya delata la salida de la base,
    pero un symlink que apunta a OTRO sitio dentro de la base también
    se rechaza: el plan dice una ruta y se ejecuta esa ruta, no la que
    un enlace decida."""
    ruta = Path(ruta)
    try:
        relativa = ruta.resolve().relative_to(base)
    except (OSError, RuntimeError, ValueError):
        # Aún no existe (destino por crear): se revisa la cadena tal
        # cual cuelga de la base sin resolver el tramo final.
        try:
            relativa = ruta.absolute().relative_to(base)
        except ValueError:
            return False
    actual = base
    for parte in relativa.parts:
        actual = actual / parte
        if actual.is_symlink():
            return False
    return True


def _nombre_valido(nombre):
    """Un nombre de carpeta/archivo suelto: sin separadores, sin `..`,
    sin rutas absolutas ni caracteres que Windows prohíbe."""
    nombre = str(nombre or '').strip()
    if not nombre or nombre in ('.', '..') or nombre == PAPELERA:
        return None
    if any(c in nombre for c in '/\\<>:"|?*') or nombre.endswith(('.', ' ')):
        return None
    return nombre


def _paso(accion, origen, destino, descripcion):
    return {'accion': accion,
            'origen': str(origen) if origen is not None else None,
            'destino': str(destino),
            'descripcion': descripcion}


def _plan(tipo, base, pasos, omitidos, resumen):
    return {'tipo': tipo, 'base': str(base), 'pasos': pasos,
            'omitidos': omitidos, 'resumen': resumen}


# ------------------------------------------------------------- planes
def plan_organizar_por_tipo(carpeta):
    """Plan para ordenar los archivos DIRECTOS de `carpeta` en
    subcarpetas por tipo (Documentos, Imágenes, Videos, Audio,
    Comprimidos, Programas, Código, Otros). No entra en subcarpetas
    que ya existan ni toca enlaces simbólicos ni archivos ocultos;
    lo que se salta queda en `omitidos` con su motivo. No toca nada:
    solo construye el plan."""
    base = _base_valida(carpeta)
    pasos, omitidos = [], []
    carpetas_por_crear = []
    for entrada in sorted(base.iterdir(), key=lambda p: p.name.lower()):
        if entrada.name == PAPELERA:
            omitidos.append({'nombre': entrada.name,
                             'motivo': 'es la papelera local de MATEO'})
            continue
        if entrada.is_symlink():
            omitidos.append({'nombre': entrada.name,
                             'motivo': 'es un enlace simbólico'})
            continue
        if entrada.is_dir():
            omitidos.append({'nombre': entrada.name,
                             'motivo': 'ya es una carpeta'})
            continue
        if entrada.name.startswith('.'):
            omitidos.append({'nombre': entrada.name,
                             'motivo': 'archivo oculto'})
            continue
        categoria = _EXTENSION_A_CATEGORIA.get(
            entrada.suffix.lower(), OTROS)
        if categoria not in carpetas_por_crear \
                and not (base / categoria).is_dir():
            carpetas_por_crear.append(categoria)
        pasos.append(_paso(
            'mover', entrada, base / categoria / entrada.name,
            f'Mover «{entrada.name}» a {categoria}'))
    crear = [_paso('crear_carpeta', None, base / categoria,
                   f'Crear la carpeta {categoria}')
             for categoria in sorted(carpetas_por_crear)]
    pasos = crear + pasos
    movimientos = len(pasos) - len(crear)
    resumen = (f'Organizar {base}: {movimientos} archivo(s) a sus '
               f'carpetas por tipo'
               + (f', creando {len(crear)} carpeta(s) nueva(s)'
                  if crear else '')
               + f'; {len(omitidos)} elemento(s) sin tocar.')
    return _plan('organizar_por_tipo', base, pasos, omitidos, resumen)


def plan_crear_carpeta_y_mover(carpeta_base, nombre, patron_o_archivos):
    """Plan para crear `nombre` dentro de la base y mover ahí los
    archivos directos que casen con un patrón glob («*.pdf») o la
    lista de nombres dada. Los nombres con ruta (`../x`, `sub/x`) se
    rechazan en `omitidos`: solo archivos directos de la base."""
    base = _base_valida(carpeta_base)
    nombre = _nombre_valido(nombre)
    if nombre is None:
        raise ValueError('Nombre de carpeta no válido: debe ser un '
                         'nombre suelto, sin rutas ni caracteres '
                         'prohibidos.')
    destino_dir = base / nombre
    if destino_dir.exists() and not destino_dir.is_dir():
        raise ValueError(f'Ya existe un archivo llamado «{nombre}» en '
                         'la carpeta base.')
    omitidos = []
    if isinstance(patron_o_archivos, str):
        patron = patron_o_archivos
        candidatos = [e.name for e in sorted(
            base.iterdir(), key=lambda p: p.name.lower())
            if fnmatch.fnmatch(e.name.lower(), patron.lower())]
    else:
        candidatos = [str(a) for a in (patron_o_archivos or [])]
    pasos = []
    if not destino_dir.is_dir():
        pasos.append(_paso('crear_carpeta', None, destino_dir,
                           f'Crear la carpeta {nombre}'))
    for candidato in candidatos:
        limpio = _nombre_valido(Path(candidato).name) \
            if candidato == Path(candidato).name else None
        if limpio is None:
            omitidos.append({'nombre': candidato,
                             'motivo': 'no es un nombre de archivo '
                                       'directo de la carpeta base'})
            continue
        origen = base / limpio
        if origen.is_symlink():
            omitidos.append({'nombre': limpio,
                             'motivo': 'es un enlace simbólico'})
            continue
        if not origen.is_file():
            omitidos.append({'nombre': limpio,
                             'motivo': 'no existe o no es un archivo'})
            continue
        pasos.append(_paso('mover', origen, destino_dir / limpio,
                           f'Mover «{limpio}» a {nombre}'))
    movimientos = sum(1 for p in pasos if p['accion'] == 'mover')
    resumen = (f'Crear «{nombre}» en {base} y mover ahí '
               f'{movimientos} archivo(s); {len(omitidos)} sin tocar.')
    return _plan('crear_carpeta_y_mover', base, pasos, omitidos, resumen)


def plan_enviar_a_papelera(carpeta_base, archivos):
    """Plan para «borrar» archivos directos de la base moviéndolos a
    la papelera local `.papelera-mateo`. Nunca borrado permanente:
    deshacer el plan los devuelve a su sitio."""
    base = _base_valida(carpeta_base)
    papelera = base / PAPELERA
    pasos, omitidos = [], []
    if not papelera.is_dir():
        pasos.append(_paso('crear_carpeta', None, papelera,
                           'Crear la papelera local de MATEO'))
    for candidato in archivos or []:
        candidato = str(candidato)
        limpio = _nombre_valido(Path(candidato).name) \
            if candidato == Path(candidato).name else None
        if limpio is None:
            omitidos.append({'nombre': candidato,
                             'motivo': 'no es un nombre de archivo '
                                       'directo de la carpeta base'})
            continue
        origen = base / limpio
        if origen.is_symlink() or not origen.is_file():
            omitidos.append({'nombre': limpio,
                             'motivo': 'no existe, no es un archivo o '
                                       'es un enlace simbólico'})
            continue
        pasos.append(_paso('papelera', origen, papelera / limpio,
                           f'Enviar «{limpio}» a la papelera local'))
    enviados = sum(1 for p in pasos if p['accion'] == 'papelera')
    resumen = (f'Enviar {enviados} archivo(s) de {base} a la papelera '
               f'local (sin borrado permanente); {len(omitidos)} sin '
               'tocar.')
    return _plan('papelera', base, pasos, omitidos, resumen)


# ----------------------------------------------------------- ejecución
def _destino_libre(destino):
    """`destino` si está libre; si no, «nombre (1).ext», «(2)»… Nunca
    se sobrescribe un archivo existente."""
    if not os.path.lexists(destino):
        return destino
    for numero in range(1, 10000):
        candidato = destino.with_name(
            f'{destino.stem} ({numero}){destino.suffix}')
        if not os.path.lexists(candidato):
            return candidato
    raise OSError(f'No hay nombre libre para {destino.name}')


def _guardar_registro(ruta, registro):
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(ruta.suffix + '.tmp')
    temporal.write_text(json.dumps(registro, ensure_ascii=False,
                                   indent=2), encoding='utf-8')
    os.replace(temporal, ruta)


def ejecutar_plan(plan, confirmado=False, registro_deshacer=None):
    """Ejecuta un plan SOLO con `confirmado=True`.

    Sin confirmación no se toca nada —ni archivos ni registro— y el
    resultado lo dice. Con confirmación, cada paso se valida contra
    la base (dentro, sin symlinks), se ejecuta sin sobrescribir y se
    verifica; el resultado trae el detalle por paso y el `registro`
    para `deshacer_plan` (que además se escribe como JSON en
    `registro_deshacer` si se pasa una ruta).
    """
    if not isinstance(plan, dict) or not isinstance(
            plan.get('pasos'), list) or not plan.get('base'):
        raise ValueError('Plan no válido: falta base o pasos.')
    base = Path(plan['base']).expanduser().resolve()
    if not confirmado:
        return {'ejecutado': False, 'resultados': [], 'registro': None,
                'mensaje': 'Sin confirmación no toqué nada. '
                           + str(plan.get('resumen') or '')}
    if not base.is_dir():
        raise ValueError(f'La carpeta base ya no existe: {base}')

    resultados = []
    registro = {'version': 1, 'tipo': plan.get('tipo'), 'base': str(base),
                'creado_en': datetime.now().isoformat(timespec='seconds'),
                'movimientos': [], 'carpetas_creadas': []}
    for indice, paso in enumerate(plan['pasos']):
        accion = paso.get('accion')
        origen = Path(paso['origen']) if paso.get('origen') else None
        destino = Path(paso['destino']) if paso.get('destino') else None
        resultado = {'paso': indice, 'accion': accion,
                     'origen': str(origen) if origen else None,
                     'destino': str(destino) if destino else None,
                     'destino_final': None, 'ok': False, 'detalle': ''}
        resultados.append(resultado)
        # Validación dura antes de tocar: todo dentro de la base y
        # sin enlaces simbólicos en el camino.
        rutas = [r for r in (origen, destino) if r is not None]
        if destino is None or accion not in (
                'crear_carpeta', 'mover', 'papelera') \
                or (accion != 'crear_carpeta' and origen is None):
            resultado['detalle'] = 'Paso mal formado; no se ejecutó.'
            continue
        if not all(_dentro(base, r) and _sin_symlinks(base, r)
                   for r in rutas):
            resultado['detalle'] = ('Ruta fuera de la carpeta base o '
                                    'con enlace simbólico; paso '
                                    'rechazado sin tocar nada.')
            continue
        try:
            if accion == 'crear_carpeta':
                ya_existia = destino.is_dir()
                destino.mkdir(parents=True, exist_ok=True)
                if not destino.is_dir() or destino.is_symlink():
                    raise OSError('la carpeta no quedó creada')
                if not ya_existia:
                    registro['carpetas_creadas'].append(str(destino))
                resultado.update(ok=True, destino_final=str(destino),
                                 detalle='Carpeta lista.'
                                 if not ya_existia else
                                 'La carpeta ya existía.')
            else:
                if origen.is_symlink() or not origen.is_file():
                    resultado['detalle'] = ('El origen ya no existe, no '
                                            'es un archivo o es un '
                                            'enlace simbólico.')
                    continue
                destino.parent.mkdir(parents=True, exist_ok=True)
                if destino.parent.is_symlink() \
                        or not _dentro(base, destino.parent):
                    resultado['detalle'] = ('La carpeta destino no es '
                                            'segura; paso rechazado.')
                    continue
                final = _destino_libre(destino)
                shutil.move(str(origen), str(final))
                if not final.is_file() or os.path.lexists(origen):
                    raise OSError('el movimiento no se pudo verificar')
                registro['movimientos'].append(
                    {'origen': str(origen), 'destino': str(final)})
                resultado.update(
                    ok=True, destino_final=str(final),
                    detalle='Movido.' if final == destino else
                    f'Ya existía «{destino.name}»; quedó como '
                    f'«{final.name}» sin sobrescribir.')
        except OSError as exc:
            resultado['detalle'] = f'Falló: {exc}'
    if registro_deshacer is not None:
        _guardar_registro(registro_deshacer, registro)
    hechos = sum(1 for r in resultados if r['ok'])
    return {'ejecutado': True, 'resultados': resultados,
            'registro': registro,
            'registro_ruta': str(registro_deshacer)
            if registro_deshacer is not None else None,
            'mensaje': f'Plan ejecutado: {hechos} de '
                       f'{len(resultados)} paso(s) bien.'}


def deshacer_plan(registro):
    """Revierte un plan ejecutado desde su registro (dict o ruta al
    JSON que escribió `ejecutar_plan`).

    Los movimientos vuelven en orden inverso, sin sobrescribir: si el
    sitio original está ocupado por otro archivo, ese paso se informa
    como fallido y el archivo se queda donde está (nada se pisa). Las
    carpetas creadas se retiran solo si quedaron vacías. Todo se
    valida contra la base del registro, igual que al ejecutar.
    """
    if isinstance(registro, (str, Path)):
        registro = json.loads(
            Path(registro).read_text(encoding='utf-8'))
    if not isinstance(registro, dict) or not registro.get('base'):
        raise ValueError('Registro no válido: falta la carpeta base.')
    base = Path(registro['base']).expanduser().resolve()
    resultados = []
    for movimiento in reversed(registro.get('movimientos') or []):
        origen = Path(movimiento.get('origen') or '')
        destino = Path(movimiento.get('destino') or '')
        resultado = {'accion': 'deshacer', 'origen': str(destino),
                     'destino': str(origen), 'ok': False, 'detalle': ''}
        resultados.append(resultado)
        if not (_dentro(base, origen) and _dentro(base, destino)
                and _sin_symlinks(base, destino)):
            resultado['detalle'] = ('Ruta fuera de la carpeta base o '
                                    'con enlace simbólico; no se tocó.')
            continue
        if destino.is_symlink() or not destino.is_file():
            resultado['detalle'] = 'El archivo ya no está donde quedó.'
            continue
        if os.path.lexists(origen):
            resultado['detalle'] = ('El sitio original está ocupado; '
                                    'no sobrescribo nada.')
            continue
        try:
            origen.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(destino), str(origen))
            if not origen.is_file() or os.path.lexists(destino):
                raise OSError('la vuelta no se pudo verificar')
            resultado.update(ok=True, detalle='Devuelto a su sitio.')
        except OSError as exc:
            resultado['detalle'] = f'Falló: {exc}'
    for carpeta in reversed(registro.get('carpetas_creadas') or []):
        ruta = Path(carpeta)
        if _dentro(base, ruta) and ruta != base and ruta.is_dir() \
                and not ruta.is_symlink():
            try:
                ruta.rmdir()  # solo si está vacía; si no, se queda
            except OSError:
                pass
    hechos = sum(1 for r in resultados if r['ok'])
    return {'resultados': resultados,
            'mensaje': f'Deshacer: {hechos} de {len(resultados)} '
                       'archivo(s) de vuelta en su sitio.'}
