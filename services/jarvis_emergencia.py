"""Modo emergencia de Jarvis — diagnóstico y autorreparación
segura (1.7.31).

Cuando algo de MATEO falla, esto dice qué pasa con datos
comprobables y, solo con confirmación explícita, arregla lo
reversible y propio. Nada más.

Qué se comprueba de verdad (sin inventar):

· Disco libre real (``shutil.disk_usage``) o el valor inyectado en
  ``comprobaciones['disco_libre_gb']`` para pruebas.
· El índice de documentos propio
  (``datos_dir/documentos-personales.db``, el de
  `documentos_personales`): si existe y no es un SQLite legible,
  es un problema; si es un symlink, se rechaza sin seguirlo.
· Temporales propios acumulados en ``datos_dir/tmp-jarvis``.
· Librerías opcionales, micrófono y modelo SOLO según
  ``comprobaciones`` inyectadas: sin inyección quedan en
  ``sin_comprobar``, nunca se afirma que funcionan ni que fallan.

Qué repara ``reparar_seguro(confirmar=True)`` — y nada más:

· Borra temporales SOLO dentro de ``datos_dir/tmp-jarvis``, sin
  seguir symlinks (un symlink dentro se deja intacto y se anota
  como rechazado; su destino ni se mira).
· Aparta el índice corrupto renombrándolo con fecha
  (``.corrupto-AAAAMMDD-HHMMSS``): no se borra, se puede recuperar.
· Recrea las carpetas propias que falten (``datos_dir`` y
  ``tmp-jarvis``).
· Nunca toca archivos ajenos ni nada fuera de ``datos_dir``; si
  ``datos_dir`` mismo es un symlink, se niega a reparar.
· Cada acción queda en un registro JSONL si se pasa ``registro``.

Sin confirmar no se toca ni se escribe nada: solo se propone.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

CARPETA_TMP = 'tmp-jarvis'
INDICE_DOCUMENTOS = 'documentos-personales.db'
DISCO_MIN_GB_DEFECTO = 10.0
_CABECERA_SQLITE = b'SQLite format 3\x00'


def _numero(valor):
    if isinstance(valor, bool) or valor is None:
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


def _disco_libre_gb(datos_dir, comprobaciones):
    inyectado = _numero((comprobaciones or {}).get('disco_libre_gb'))
    if inyectado is not None:
        return inyectado
    ruta = Path(datos_dir)
    while not ruta.exists() and ruta.parent != ruta:
        ruta = ruta.parent
    try:
        return shutil.disk_usage(ruta).free / (1024 ** 3)
    except OSError:
        return None


def _indice_corrupto(ruta):
    """True si existe, no es symlink y no es un SQLite legible.
    Un archivo de 0 bytes es una base vacía válida para SQLite
    (el índice la recrea), no corrupción."""
    try:
        if ruta.stat().st_size == 0:
            return False
        with ruta.open('rb') as archivo:
            if archivo.read(len(_CABECERA_SQLITE)) != _CABECERA_SQLITE:
                return True
        uri = ruta.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
            fila = db.execute('PRAGMA integrity_check').fetchone()
            return not fila or fila[0] != 'ok'
    except (OSError, sqlite3.Error):
        return True


def _inventario_tmp(carpeta_tmp):
    """(archivos, bytes, symlinks) dentro de tmp-jarvis sin seguir
    ningún symlink en ningún nivel."""
    archivos = 0
    total_bytes = 0
    symlinks = 0
    for raiz, carpetas, nombres in os.walk(carpeta_tmp,
                                           followlinks=False):
        for nombre in list(carpetas):
            if os.path.islink(os.path.join(raiz, nombre)):
                symlinks += 1
                carpetas.remove(nombre)
        for nombre in nombres:
            ruta = os.path.join(raiz, nombre)
            if os.path.islink(ruta):
                symlinks += 1
                continue
            archivos += 1
            try:
                total_bytes += os.path.getsize(ruta)
            except OSError:
                pass
    return archivos, total_bytes, symlinks


def diagnosticar(datos_dir, comprobaciones=None,
                 disco_min_gb=DISCO_MIN_GB_DEFECTO):
    """``{ok, problemas, resumen, sin_comprobar, disco_libre_gb}``.

    Cada problema: ``{tipo, detalle, reparable_seguro}``.
    ``comprobaciones`` inyecta lo que aquí no se puede medir sin
    hardware: ``microfono``/``modelo`` (True/False), librerías
    (``librerias_faltantes`` lista o ``librerias`` dict
    nombre->bool) y ``disco_libre_gb``/``disco_min_gb``.
    Lo no inyectado va a ``sin_comprobar``, no se inventa.
    """
    datos_dir = Path(datos_dir)
    comprobaciones = comprobaciones if isinstance(
        comprobaciones, dict) else {}
    problemas = []
    sin_comprobar = []

    def problema(tipo, detalle, reparable):
        problemas.append({'tipo': tipo, 'detalle': detalle,
                          'reparable_seguro': bool(reparable)})

    if datos_dir.is_symlink():
        problema('carpeta_datos_enlace',
                 'La carpeta de datos es un enlace simbólico; '
                 'no la sigo por seguridad.', False)
    elif datos_dir.exists() and not datos_dir.is_dir():
        problema('carpeta_datos_no_es_carpeta',
                 'La ruta de datos existe pero no es una carpeta.',
                 False)
    elif not datos_dir.exists():
        problema('carpeta_datos_faltante',
                 'Falta la carpeta de datos propia.', True)

    minimo = _numero(comprobaciones.get('disco_min_gb'))
    minimo = disco_min_gb if minimo is None else minimo
    libre = _disco_libre_gb(datos_dir, comprobaciones)
    if libre is None:
        sin_comprobar.append('disco')
    elif libre < minimo:
        problema('disco_bajo',
                 f'Quedan {libre:.1f} GB libres (mínimo '
                 f'{minimo:.0f} GB). No borro nada ajeno para '
                 'liberar espacio.', False)

    indice = datos_dir / INDICE_DOCUMENTOS
    if indice.is_symlink():
        problema('indice_documentos_enlace',
                 'El índice de documentos es un enlace simbólico; '
                 'no lo sigo ni lo toco.', False)
    elif indice.is_file() and _indice_corrupto(indice):
        problema('indice_documentos_corrupto',
                 'El índice de documentos existe pero no se puede '
                 'leer como SQLite. Se puede apartar renombrándolo '
                 'con fecha, sin borrarlo.', True)

    carpeta_tmp = datos_dir / CARPETA_TMP
    if carpeta_tmp.is_symlink():
        problema('tmp_enlace',
                 'La carpeta de temporales propios es un enlace '
                 'simbólico; no la sigo ni borro su destino.',
                 False)
    elif datos_dir.is_dir() and not carpeta_tmp.is_dir():
        problema('carpeta_tmp_faltante',
                 'Falta la carpeta de temporales propios '
                 f'({CARPETA_TMP}).', True)
    elif carpeta_tmp.is_dir():
        archivos, total_bytes, symlinks = _inventario_tmp(carpeta_tmp)
        if archivos:
            problema('temporales_acumulados',
                     f'{archivos} temporal(es) propio(s) en '
                     f'{CARPETA_TMP} ({total_bytes / 1048576:.1f} MB).',
                     True)
        if symlinks:
            problema('temporales_enlace',
                     f'{symlinks} enlace(s) simbólico(s) dentro de '
                     f'{CARPETA_TMP}: no se siguen ni se borra su '
                     'destino.', False)

    faltantes = comprobaciones.get('librerias_faltantes')
    librerias = comprobaciones.get('librerias')
    if isinstance(librerias, dict):
        faltantes = [nombre for nombre, presente in librerias.items()
                     if presente is False]
    if isinstance(faltantes, (list, tuple)) and faltantes:
        nombres = ', '.join(str(n) for n in faltantes[:10])
        problema('librerias_opcionales_faltantes',
                 f'Librerías opcionales no instaladas: {nombres}. '
                 'No descargo nada sin que lo pidas.', False)
    elif 'librerias_faltantes' not in comprobaciones \
            and not isinstance(librerias, dict):
        sin_comprobar.append('librerias_opcionales')

    for clave, etiqueta, tipo in (
            ('microfono', 'micrófono', 'microfono_no_disponible'),
            ('modelo', 'modelo local', 'modelo_no_disponible')):
        if clave not in comprobaciones \
                or comprobaciones[clave] is None:
            sin_comprobar.append(clave)
        elif comprobaciones[clave] is False:
            problema(tipo,
                     f'La comprobación inyectada dice que el '
                     f'{etiqueta} no está disponible.', False)

    if problemas:
        resumen = (f'Encontré {len(problemas)} problema(s): '
                   + '; '.join(p['detalle'] for p in problemas))
    else:
        resumen = 'Todo lo comprobado está bien.'
        if sin_comprobar:
            resumen += (' Sin comprobar: '
                        + ', '.join(sin_comprobar) + '.')
    return {'ok': not problemas, 'problemas': problemas,
            'resumen': resumen, 'sin_comprobar': sin_comprobar,
            'disco_libre_gb': libre}


def _dentro_de(ruta, carpeta):
    """True si `ruta` está dentro de `carpeta` por ruta absoluta
    (sin resolver symlinks: esos se rechazan aparte, nivel a
    nivel, para no dejarnos engañar por un enlace intermedio)."""
    ruta_abs = os.path.abspath(ruta)
    carpeta_abs = os.path.abspath(carpeta)
    return os.path.commonpath([ruta_abs, carpeta_abs]) == carpeta_abs \
        and ruta_abs != carpeta_abs


def _limpiar_tmp(carpeta_tmp, acciones, rechazados):
    """Borra archivos regulares SOLO dentro de tmp-jarvis. Los
    symlinks se dejan intactos y se anotan; las subcarpetas reales
    se retiran solo si quedan vacías."""
    borrados = 0
    for raiz, carpetas, nombres in os.walk(carpeta_tmp,
                                           topdown=False,
                                           followlinks=False):
        for nombre in nombres:
            ruta = Path(raiz) / nombre
            if ruta.is_symlink():
                rechazados.append(
                    {'ruta': str(ruta),
                     'motivo': 'enlace simbólico: no se sigue ni '
                               'se borra su destino'})
                continue
            if not _dentro_de(ruta, carpeta_tmp):
                rechazados.append({'ruta': str(ruta),
                                   'motivo': 'fuera de tmp-jarvis'})
                continue
            try:
                ruta.unlink()
                borrados += 1
            except OSError as error:
                rechazados.append({'ruta': str(ruta),
                                   'motivo': str(error)})
        for nombre in carpetas:
            ruta = Path(raiz) / nombre
            if ruta.is_symlink():
                rechazados.append(
                    {'ruta': str(ruta),
                     'motivo': 'carpeta enlace simbólico: no se '
                               'sigue ni se borra su destino'})
                continue
            if _dentro_de(ruta, carpeta_tmp):
                try:
                    ruta.rmdir()  # solo si quedó vacía
                except OSError:
                    pass
    if borrados:
        acciones.append(
            {'accion': 'borrar_temporales',
             'detalle': f'{borrados} temporal(es) propio(s) '
                        f'borrado(s) de {CARPETA_TMP}.'})
    return borrados


def _apartar_indice(indice, ahora, acciones, rechazados):
    marca = ahora.strftime('%Y%m%d-%H%M%S')
    destino = indice.with_name(f'{indice.name}.corrupto-{marca}')
    contador = 2
    while destino.exists() or destino.is_symlink():
        destino = indice.with_name(
            f'{indice.name}.corrupto-{marca}-{contador}')
        contador += 1
    try:
        indice.rename(destino)
        acciones.append(
            {'accion': 'apartar_indice_corrupto',
             'detalle': f'Índice corrupto apartado como '
                        f'{destino.name} (no se borró).'})
    except OSError as error:
        rechazados.append({'ruta': str(indice), 'motivo': str(error)})


def _escribir_registro(registro, ahora, entradas):
    if not registro or not entradas:
        return None
    ruta = Path(registro)
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with ruta.open('a', encoding='utf-8') as archivo:
            for entrada in entradas:
                archivo.write(json.dumps(
                    {'fecha': ahora.isoformat(timespec='seconds'),
                     **entrada}, ensure_ascii=False) + '\n')
        return None
    except OSError as error:
        return str(error)


def reparar_seguro(datos_dir, confirmar=False, registro=None,
                   comprobaciones=None, ahora=None):
    """Propone (sin confirmar) o repara lo seguro (con confirmar).

    Sin confirmar: ``{confirmado: False, propuestas, acciones: [],
    ...}`` y cero escrituras. Con confirmar ejecuta solo lo
    documentado en el módulo y devuelve ``acciones``,
    ``rechazados`` y ``problemas_restantes`` (re-diagnóstico real
    tras reparar; ``ok`` es que no quede ninguno).
    """
    datos_dir = Path(datos_dir)
    ahora = ahora if isinstance(ahora, datetime) else datetime.now()
    diagnostico = diagnosticar(datos_dir, comprobaciones)
    propuestas = [
        {'tipo': p['tipo'], 'detalle': p['detalle']}
        for p in diagnostico['problemas'] if p['reparable_seguro']]

    if not confirmar:
        return {'ok': diagnostico['ok'], 'confirmado': False,
                'acciones': [], 'propuestas': propuestas,
                'rechazados': [],
                'problemas': diagnostico['problemas'],
                'resumen': 'Sin confirmar no toqué nada. '
                           + diagnostico['resumen']}

    acciones = []
    rechazados = []
    if datos_dir.is_symlink() or (
            datos_dir.exists() and not datos_dir.is_dir()):
        rechazados.append(
            {'ruta': str(datos_dir),
             'motivo': 'la carpeta de datos no es una carpeta real; '
                       'no reparo a través de enlaces'})
    else:
        if not datos_dir.exists():
            datos_dir.mkdir(parents=True)
            acciones.append(
                {'accion': 'crear_carpeta_datos',
                 'detalle': 'Carpeta de datos propia recreada.'})
        carpeta_tmp = datos_dir / CARPETA_TMP
        if carpeta_tmp.is_symlink():
            rechazados.append(
                {'ruta': str(carpeta_tmp),
                 'motivo': 'tmp-jarvis es un enlace simbólico: no '
                           'se sigue ni se borra su destino'})
        elif not carpeta_tmp.is_dir():
            carpeta_tmp.mkdir()
            acciones.append(
                {'accion': 'crear_carpeta_tmp',
                 'detalle': f'Carpeta {CARPETA_TMP} recreada.'})
        else:
            _limpiar_tmp(carpeta_tmp, acciones, rechazados)

        indice = datos_dir / INDICE_DOCUMENTOS
        if indice.is_symlink():
            rechazados.append(
                {'ruta': str(indice),
                 'motivo': 'el índice es un enlace simbólico: no '
                           'se sigue ni se aparta'})
        elif indice.is_file() and _indice_corrupto(indice):
            _apartar_indice(indice, ahora, acciones, rechazados)

    error_registro = _escribir_registro(
        registro, ahora,
        [{'accion': a['accion'], 'detalle': a['detalle']}
         for a in acciones]
        + [{'accion': 'rechazado', 'detalle': r['motivo'],
            'ruta': r['ruta']} for r in rechazados])

    restantes = diagnosticar(datos_dir, comprobaciones)
    if acciones:
        resumen = 'Reparé: ' + ' '.join(a['detalle']
                                        for a in acciones)
    else:
        resumen = 'No había nada seguro que reparar.'
    if restantes['problemas']:
        resumen += (' Quedan: ' + '; '.join(
            p['detalle'] for p in restantes['problemas']))
    return {'ok': restantes['ok'], 'confirmado': True,
            'acciones': acciones, 'propuestas': propuestas,
            'rechazados': rechazados,
            'problemas_restantes': restantes['problemas'],
            'error_registro': error_registro,
            'resumen': resumen}


def explicacion_hablada(resultado):
    """Texto breve para hablar, de un diagnóstico o una reparación."""
    if not isinstance(resultado, dict):
        return 'No tengo un diagnóstico que explicar.'
    if resultado.get('confirmado') is False:
        propuestas = resultado.get('propuestas') or []
        if propuestas:
            return ('Encontré problemas reparables y no toqué nada '
                    'todavía. Puedo: '
                    + '; '.join(p['detalle'] for p in propuestas)
                    + ' ¿Lo reparo?')
        return resultado.get('resumen') or 'Sin confirmar no toqué nada.'
    if resultado.get('confirmado') is True:
        return resultado.get('resumen') or 'Reparación terminada.'
    problemas = resultado.get('problemas') or []
    if not problemas:
        texto = 'Revisé y todo lo comprobado está bien.'
        sin = resultado.get('sin_comprobar') or []
        if sin:
            texto += (' Queda sin comprobar: ' + ', '.join(sin)
                      + ', porque no tengo esa medición.')
        return texto
    reparables = [p for p in problemas if p.get('reparable_seguro')]
    texto = (f'Encontré {len(problemas)} problema(s): '
             + '; '.join(p['detalle'] for p in problemas))
    if reparables:
        texto += ' Puedo reparar lo seguro si me confirmas.'
    return texto
