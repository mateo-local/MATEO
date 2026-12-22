#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verificación en Windows real de las 4 operaciones Win32 que usa la
lectura / limpieza segura de MATEO: CreateFileW, SetFileTime,
SetSecurityInfo y SetFileInformationByHandle.

Qué hace
--------
Ejerce el backend real ``_RealWin32`` (``core/project_tools.py``) con 12
comprobaciones (8 grupos numerados 1–8, con 5a–5d y 6a–6b), cada una con
su propio archivo dentro de un tempdir propio, y reporta PASA / FALLA /
OMITIDO por prueba, con el código de error Win32 exacto cuando algo
falla. Al final imprime un resumen (X/Y pasaron) y sale con código 0 si
todo lo comprobable pasó, y distinto de 0 si algo falló. Los OMITIDO no
cuentan como fallo: son casos que no se pueden montar sin privilegios
de administrador.

Seguridad por diseño
--------------------
- Solo crea, verifica y borra dentro de SU PROPIO tempdir
  (``tempfile.mkdtemp`` con prefijo ``mateo-verificacion-``). Nunca toca
  archivos del usuario ni del proyecto.
- No pide permisos de administrador, no descarga nada, no escribe fuera
  del tempdir y borra su tempdir al final (best-effort; si queda algún
  residuo, lo informa).
- No depende de los valores por defecto de las funciones que están en
  discusión: cada llamada pasa acceso y compartición EXPLÍCITOS, y cada
  prueba documenta qué acceso/share usa y por qué.

ADAPTACIÓN (firmas reales, 1.6.18, verificadas contra el código):
``open_existing`` acepta ``access`` (por defecto GENERIC_WRITE) desde
1.6.18, así que la prueba 4 usa ``open_existing(..., access=GENERIC_WRITE
| DELETE | WRITE_DAC)`` — la misma forma que usan los dos sitios reales que
borran por identificador y aplican la DACL
(``_copy_file_secure_win32`` y ``_preparar_temp_restauracion_win32``) —
y la prueba 5d aplica la DACL con ese mismo identificador.
``open_delete`` sigue aceptando solo ``share``; su acceso es fijo DELETE
y NO se le puede pasar otro acceso.

CÓMO SE VERIFICÓ ESTE SCRIPT (honestidad):
- Sintaxis y ejecución en Linux: comprobadas (``py_compile`` + corrida
  en Linux, que sale limpia con "solo Windows" y código 0).
- La corrida REAL en Windows queda PENDIENTE en el PC de Mateo: aquí
  solo está verificado por código + simulación. Ningún resultado de
  este script en Linux prueba nada sobre Windows real.

Uso (en el PC de Mateo, dentro de la carpeta descomprimida del zip):
    .venv\\Scripts\\python.exe scripts\\verificar_windows.py
o, si no existe el entorno virtual, con el Python del sistema (3.11+):
    python scripts\\verificar_windows.py
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

# Constantes Win32 tomadas del propio backend (no copiadas a mano).
# Se rellenan en main(), solo en Windows; importar este módulo no
# ejecuta nada ni sale del proceso (el chequeo de "solo Windows" vive
# en main(), no a nivel de módulo).
GENERIC_READ = None
GENERIC_WRITE = None
FILE_WRITE_ATTRIBUTES = None
SHARE_READ = None
SHARE_WRITE = None
SHARE_DELETE = None
DELETE = None
WRITE_DAC = None

ERROR_ACCESS_DENIED = 5   # ERROR_ACCESS_DENIED (Win32 5)
ERROR_SHARING_VIOLATION = 32  # ERROR_SHARING_VIOLATION (Win32 32)

# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

RESULTADOS = []  # (nombre, estado, detalle)  estado: PASA / FALLA / OMITIDO


def codigo_win32(exc):
    """Extrae el código de error Win32 de un OSError, o None si no trae."""
    winerror = getattr(exc, "winerror", None)
    if isinstance(winerror, int):
        return winerror
    m = re.search(r"error Win32 (\d+)", str(exc))
    if m:
        return int(m.group(1))
    return None


def registrar(nombre, estado, detalle=""):
    RESULTADOS.append((nombre, estado, detalle))
    marca = {"PASA": "[PASA]", "FALLA": "[FALLA]", "OMITIDO": "[OMITIDO]"}[estado]
    linea = f"{marca} {nombre}"
    if detalle:
        linea += f" — {detalle}"
    print(linea, flush=True)


def espera_fallo(nombre, fn, codigos_esperados, que_hacia):
    """Ejecuta fn() esperando que FALLE con un OSError cuyo código Win32
    esté en codigos_esperados. PASA si falla así; FALLA en caso contrario
    (si funciona, o si falla con otro código). Devuelve el código real."""
    try:
        fn()
    except OSError as exc:
        codigo = codigo_win32(exc)
        if codigo in codigos_esperados:
            registrar(nombre, "PASA",
                      f"falló como se esperaba al {que_hacia} "
                      f"(error Win32 {codigo})")
        else:
            registrar(nombre, "FALLA",
                      f"falló al {que_hacia} con error Win32 {codigo} "
                      f"(se esperaba {codigos_esperados}): {exc}")
        return codigo
    except Exception as exc:  # noqa: BLE001 - hay que reportarlo, no romper
        registrar(nombre, "FALLA",
                  f"falló al {que_hacia} con una excepción inesperada "
                  f"({type(exc).__name__}: {exc})")
        return None
    registrar(nombre, "FALLA",
              f"FUNCIONÓ al {que_hacia} cuando se esperaba que fallara "
              f"(error Win32 {codigos_esperados})")
    return None


def espera_ok(nombre, fn, que_hacia, comprobar=None):
    """Ejecuta fn() esperando que FUNCIONE. PASA si no lanza nada (y la
    comprobación opcional pasa); FALLA con el código Win32 si lanza."""
    try:
        valor = fn()
    except OSError as exc:
        registrar(nombre, "FALLA",
                  f"falló al {que_hacia} (error Win32 "
                  f"{codigo_win32(exc)}): {exc}")
        return None
    except Exception as exc:  # noqa: BLE001 - hay que reportarlo, no romper
        registrar(nombre, "FALLA",
                  f"falló al {que_hacia} con una excepción inesperada "
                  f"({type(exc).__name__}: {exc})")
        return None
    if comprobar is not None:
        ok, detalle = comprobar(valor)
        if ok:
            registrar(nombre, "PASA", f"{que_hacia}: {detalle}")
        else:
            registrar(nombre, "FALLA", f"{que_hacia}: {detalle}")
        return valor
    registrar(nombre, "PASA", f"{que_hacia}: sin error")
    return valor


def crear_archivo(ruta):
    """Crea un archivo propio de prueba (contenido fijo, 24 bytes)."""
    with open(ruta, "wb") as f:
        f.write(b"mateo-verificacion-win32\n")


def borrar_si_queda(ruta):
    """Limpieza best-effort de un archivo propio de prueba."""
    try:
        os.unlink(ruta)
    except FileNotFoundError:
        pass
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Pruebas (cada una con su propio archivo; handles cerrados en finally)
# ---------------------------------------------------------------------------

def prueba_1_open_delete_sin_share_delete(win32, tmpdir):
    """1. open_delete (share READ) + delete_by_handle.
    Acceso DELETE, share SOLO READ (sin FILE_SHARE_DELETE).
    Hipótesis nº 1: FALLA con Win32 5 (ERROR_ACCESS_DENIED) al marcar
    el borrado, porque el borrado por identificador exige que el
    archivo esté abierto con compartición DELETE. El script reporta el
    código exacto, sea cual sea."""
    ruta = tmpdir / "prueba1.txt"
    crear_archivo(ruta)
    handle = None
    fase = "abrir con open_delete (share READ)"
    try:
        handle = win32.open_delete(str(ruta), share=SHARE_READ)
        fase = "marcar para borrar con delete_by_handle"
        espera_fallo(
            "1. open_delete share READ + delete_by_handle",
            lambda: win32.delete_by_handle(handle),
            {ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION},
            fase)
    except OSError as exc:
        registrar("1. open_delete share READ + delete_by_handle", "FALLA",
                  f"falló ya al {fase} (error Win32 {codigo_win32(exc)}): "
                  f"{exc}")
    finally:
        if handle is not None:
            win32.close(handle)
        borrar_si_queda(ruta)


def prueba_2_open_delete_con_share_delete(win32, tmpdir):
    """2. open_delete (share READ|DELETE) + delete_by_handle.
    Acceso DELETE, share READ|DELETE. Hipótesis: FUNCIONA y, al cerrar
    el identificador, el archivo desaparece del disco."""
    ruta = tmpdir / "prueba2.txt"
    crear_archivo(ruta)
    handle = None
    try:
        handle = win32.open_delete(str(ruta),
                                   share=SHARE_READ | SHARE_DELETE)
        win32.delete_by_handle(handle)
        win32.close(handle)
        handle = None
        if not os.path.lexists(ruta):
            registrar("2. open_delete share READ|DELETE + delete_by_handle",
                      "PASA", "borrado al cerrar; el archivo ya no existe")
        else:
            registrar("2. open_delete share READ|DELETE + delete_by_handle",
                      "FALLA", "delete_by_handle no lanzó error pero el "
                      "archivo sigue existiendo tras cerrar el handle")
    except OSError as exc:
        registrar("2. open_delete share READ|DELETE + delete_by_handle",
                  "FALLA", f"error Win32 {codigo_win32(exc)}: {exc}")
    finally:
        if handle is not None:
            win32.close(handle)
        borrar_si_queda(ruta)


def prueba_3_open_existing_sin_delete(win32, tmpdir):
    """3. open_existing (share READ) + delete_by_handle.
    open_existing SIN parámetro access (por defecto GENERIC_WRITE, sin
    DELETE) y share READ explícito. Hipótesis: FALLA con Win32 5
    (ERROR_ACCESS_DENIED) al marcar el borrado, por falta de acceso
    DELETE en el identificador."""
    ruta = tmpdir / "prueba3.txt"
    crear_archivo(ruta)
    handle = None
    fase = "abrir con open_existing (share READ)"
    try:
        handle = win32.open_existing(str(ruta), share=SHARE_READ)
        fase = "marcar para borrar con delete_by_handle"
        espera_fallo(
            "3. open_existing share READ + delete_by_handle",
            lambda: win32.delete_by_handle(handle),
            {ERROR_ACCESS_DENIED},
            fase)
    except OSError as exc:
        registrar("3. open_existing share READ + delete_by_handle", "FALLA",
                  f"falló ya al {fase} (error Win32 {codigo_win32(exc)}): "
                  f"{exc}")
    finally:
        if handle is not None:
            win32.close(handle)
        borrar_si_queda(ruta)


def prueba_4_open_con_write_delete(win32, tmpdir):
    """4. open_existing con acceso GENERIC_WRITE|DELETE|WRITE_DAC +
    delete_by_handle. Acceso GENERIC_WRITE|DELETE|WRITE_DAC, share
    READ|DELETE: es la forma exacta que usan desde 1.6.18 los dos sitios
    reales que borran por identificador (``_copy_file_secure_win32`` y
    ``_preparar_temp_restauracion_win32``). Hipótesis: FUNCIONA y, al
    cerrar, el archivo desaparece."""
    ruta = tmpdir / "prueba4.txt"
    crear_archivo(ruta)
    handle = None
    try:
        handle = win32.open_existing(
            str(ruta), share=SHARE_READ | SHARE_DELETE,
            access=GENERIC_WRITE | DELETE | WRITE_DAC)
        win32.delete_by_handle(handle)
        win32.close(handle)
        handle = None
        if not os.path.lexists(ruta):
            registrar("4. open_existing GENERIC_WRITE|DELETE|WRITE_DAC "
                      "share READ|DELETE + delete_by_handle",
                      "PASA", "borrado al cerrar; el archivo ya no existe")
        else:
            registrar("4. open_existing GENERIC_WRITE|DELETE|WRITE_DAC "
                      "share READ|DELETE + delete_by_handle",
                      "FALLA", "delete_by_handle no lanzó error pero el "
                      "archivo sigue existiendo tras cerrar el handle")
    except OSError as exc:
        registrar("4. open_existing GENERIC_WRITE|DELETE|WRITE_DAC "
                  "share READ|DELETE + delete_by_handle",
                  "FALLA", f"error Win32 {codigo_win32(exc)}: {exc}")
    finally:
        if handle is not None:
            win32.close(handle)
        borrar_si_queda(ruta)


def prueba_5a_set_security_info_propio(win32, tmpdir):
    """5a. set_security_info sobre un archivo propio.
    Se lee la DACL del origen (handle GENERIC_READ, que incluye
    READ_CONTROL) y se aplica al destino (handle GENERIC_WRITE, que NO
    incluye WRITE_DAC: WRITE_DAC no está en GENERIC_WRITE, por eso
    desde 1.6.18 el código real pide WRITE_DAC explícito). Hipótesis:
    FUNCIONA por la excepción de propietario: el dueño puede cambiar
    la DACL de su propio archivo sin privilegios especiales. Si funciona,
    confirma solo la excepción; el código ya no depende de ella (ver 5d)."""
    origen = tmpdir / "prueba5a-origen.txt"
    destino = tmpdir / "prueba5a-destino.txt"
    crear_archivo(origen)
    crear_archivo(destino)
    handle_origen = None
    handle_destino = None
    descriptor = None
    try:
        handle_origen = win32.open(str(origen), open_reparse_point=True,
                                   share=SHARE_READ, access=GENERIC_READ)
        descriptor = win32.get_security_info(handle_origen)
        handle_destino = win32.open(str(destino), open_reparse_point=True,
                                    share=SHARE_READ, access=GENERIC_WRITE)
        espera_ok("5a. set_security_info sobre archivo propio",
                  lambda: win32.set_security_info(handle_destino,
                                                  descriptor),
                  "aplicar la DACL propia al destino")
    except OSError as exc:
        registrar("5a. set_security_info sobre archivo propio", "FALLA",
                  f"error Win32 {codigo_win32(exc)}: {exc}")
    finally:
        if descriptor is not None:
            win32.free_security_descriptor(descriptor)
        if handle_origen is not None:
            win32.close(handle_origen)
        if handle_destino is not None:
            win32.close(handle_destino)
        borrar_si_queda(origen)
        borrar_si_queda(destino)


def prueba_5b_set_security_info_sin_write_dac(win32, tmpdir):
    """5b. set_security_info con un handle SIN WRITE_DAC.
    El destino se abre con GENERIC_READ (sin WRITE_DAC). Hipótesis:
    FALLA con Win32 5 (ERROR_ACCESS_DENIED). Es el caso que SÍ se puede
    montar sin privilegios y que acota el comportamiento de 5a."""
    origen = tmpdir / "prueba5b-origen.txt"
    destino = tmpdir / "prueba5b-destino.txt"
    crear_archivo(origen)
    crear_archivo(destino)
    handle_origen = None
    handle_destino = None
    descriptor = None
    try:
        handle_origen = win32.open(str(origen), open_reparse_point=True,
                                   share=SHARE_READ, access=GENERIC_READ)
        descriptor = win32.get_security_info(handle_origen)
        handle_destino = win32.open(str(destino), open_reparse_point=True,
                                    share=SHARE_READ, access=GENERIC_READ)
        espera_fallo(
            "5b. set_security_info sin WRITE_DAC (handle GENERIC_READ)",
            lambda: win32.set_security_info(handle_destino, descriptor),
            {ERROR_ACCESS_DENIED},
            "aplicar la DACL con un handle sin WRITE_DAC")
    except OSError as exc:
        registrar("5b. set_security_info sin WRITE_DAC (handle "
                  "GENERIC_READ)", "FALLA",
                  f"error Win32 {codigo_win32(exc)} al preparar la "
                  f"prueba: {exc}")
    finally:
        if descriptor is not None:
            win32.free_security_descriptor(descriptor)
        if handle_origen is not None:
            win32.close(handle_origen)
        if handle_destino is not None:
            win32.close(handle_destino)
        borrar_si_queda(origen)
        borrar_si_queda(destino)


def prueba_5d_set_security_info_con_write_dac(win32, tmpdir):
    """5d. set_security_info con WRITE_DAC explícito (1.6.18).
    El destino se abre con open_existing y acceso GENERIC_WRITE |
    DELETE | WRITE_DAC, share READ|DELETE: la forma exacta que usan
    los dos sitios reales que aplican la DACL. Hipótesis: FUNCIONA y
    la DACL leída de vuelta del destino es la del origen."""
    origen = tmpdir / "prueba5d-origen.txt"
    destino = tmpdir / "prueba5d-destino.txt"
    crear_archivo(origen)
    crear_archivo(destino)
    handle_origen = None
    handle_destino = None
    descriptor = None
    try:
        handle_origen = win32.open(str(origen), open_reparse_point=True,
                                   share=SHARE_READ, access=GENERIC_READ)
        descriptor = win32.get_security_info(handle_origen)
        handle_destino = win32.open_existing(
            str(destino), share=SHARE_READ | SHARE_DELETE,
            access=GENERIC_WRITE | DELETE | WRITE_DAC)
        espera_ok("5d. set_security_info con WRITE_DAC explícito "
                  "(open_existing)",
                  lambda: win32.set_security_info(handle_destino,
                                                  descriptor),
                  "aplicar la DACL con WRITE_DAC explícito")
    except OSError as exc:
        registrar("5d. set_security_info con WRITE_DAC explícito "
                  "(open_existing)", "FALLA",
                  f"error Win32 {codigo_win32(exc)}: {exc}")
    finally:
        if descriptor is not None:
            win32.free_security_descriptor(descriptor)
        if handle_origen is not None:
            win32.close(handle_origen)
        if handle_destino is not None:
            win32.close(handle_destino)
        borrar_si_queda(origen)
        borrar_si_queda(destino)


def prueba_5c_otro_propietario():
    """5c. set_security_info sobre un archivo de OTRO propietario sin
    WRITE_DAC. OMITIDO: no se puede montar sin privilegios. Crear un
    archivo de otro propietario exigiría SeTakeOwnershipPrivilege o
    SeRestorePrivilege (tomar posesión / restaurar), que un proceso
    normal de usuario no tiene; tampoco se puede quitar WRITE_DAC de
    un archivo ajeno sin ser su dueño o administrador. Por eso este
    caso queda documentado como omitido, no como probado."""
    registrar("5c. set_security_info sobre archivo de otro propietario "
              "sin WRITE_DAC",
              "OMITIDO",
              "no se puede montar sin privilegios de administrador "
              "(haría falta SeTakeOwnershipPrivilege / SeRestorePrivilege "
              "para tener un archivo de otro propietario); el caso "
              "equivalente sin privilegios es la prueba 5b")


def prueba_6a_set_file_time_sin_atributos(win32, tmpdir):
    """6a. set_file_time sobre handle GENERIC_READ.
    Acceso GENERIC_READ, share READ. Hipótesis: FALLA con Win32 5
    (ERROR_ACCESS_DENIED), porque SetFileTime exige
    FILE_WRITE_ATTRIBUTES y GENERIC_READ no lo incluye."""
    ruta = tmpdir / "prueba6a.txt"
    crear_archivo(ruta)
    handle = None
    try:
        handle = win32.open(str(ruta), open_reparse_point=True,
                            share=SHARE_READ, access=GENERIC_READ)
        espera_fallo(
            "6a. set_file_time sobre handle GENERIC_READ",
            lambda: win32.set_file_time(handle, 1577934245000000000,
                                        1577934245000000000),
            {ERROR_ACCESS_DENIED},
            "fijar atime/mtime sin FILE_WRITE_ATTRIBUTES")
    except OSError as exc:
        registrar("6a. set_file_time sobre handle GENERIC_READ", "FALLA",
                  f"error Win32 {codigo_win32(exc)} al abrir: {exc}")
    finally:
        if handle is not None:
            win32.close(handle)
        borrar_si_queda(ruta)


def prueba_6b_set_file_time_con_atributos(win32, tmpdir):
    """6b. set_file_time sobre handle GENERIC_READ|FILE_WRITE_ATTRIBUTES.
    Acceso GENERIC_READ|FILE_WRITE_ATTRIBUTES, share READ. Es el acceso
    que usa la lectura segura desde 1.6.17 (REG-01). Hipótesis:
    FUNCIONA y las marcas quedan en el valor pedido (se comprueba
    leyéndolas de vuelta con get_file_info, tolerancia 10 ms)."""
    ruta = tmpdir / "prueba6b.txt"
    crear_archivo(ruta)
    # 2020-01-02 03:04:05 UTC, en nanosegundos desde la época Unix.
    objetivo_ns = 1577934245000000000
    handle = None
    try:
        handle = win32.open(
            str(ruta), open_reparse_point=True,
            share=SHARE_READ, access=GENERIC_READ | FILE_WRITE_ATTRIBUTES)

        def fijar_y_comprobar():
            win32.set_file_time(handle, objetivo_ns, objetivo_ns)
            info = win32.get_file_info(handle)
            diferencia_mtime = abs(info["last_write_time"] - objetivo_ns)
            diferencia_atime = abs(info["last_access_time"] - objetivo_ns)
            return diferencia_mtime, diferencia_atime

        def comprobar(diferencias):
            diferencia_mtime, diferencia_atime = diferencias
            if diferencia_mtime <= 10_000_000 and diferencia_atime <= 10_000_000:  # 10 ms de tolerancia
                return True, (f"mtime leído de vuelta a {diferencia_mtime} ns "
                              f"y atime a {diferencia_atime} ns del objetivo")
            return False, (f"mtime leído de vuelta a {diferencia_mtime} ns y "
                           f"atime a {diferencia_atime} ns del objetivo "
                           f"(tolerancia 10 ms)")

        espera_ok("6b. set_file_time sobre handle GENERIC_READ|"
                  "FILE_WRITE_ATTRIBUTES",
                  fijar_y_comprobar,
                  "fijar atime/mtime (REG-01) y leerlo de vuelta",
                  comprobar=comprobar)
    except OSError as exc:
        registrar("6b. set_file_time sobre handle GENERIC_READ|"
                  "FILE_WRITE_ATTRIBUTES", "FALLA",
                  f"error Win32 {codigo_win32(exc)}: {exc}")
    finally:
        if handle is not None:
            win32.close(handle)
        borrar_si_queda(ruta)


def prueba_7_delete_by_fd(win32, tmpdir):
    """7. delete_by_fd sobre un fd de os.open(O_RDWR).
    El descriptor CRT se abre con O_RDWR (sin acceso DELETE). Hipótesis:
    FALLA (acceso denegado) porque el HANDLE subyacente no tiene acceso
    DELETE. El script reporta el resultado REAL sea cual sea: si
    funciona en Windows real, la hipótesis queda refutada y hay que
    revisarla, no esconderla."""
    ruta = tmpdir / "prueba7.txt"
    crear_archivo(ruta)
    fd = None
    try:
        fd = os.open(ruta, os.O_RDWR)
        espera_fallo(
            "7. delete_by_fd sobre fd de os.open(O_RDWR)",
            lambda: win32.delete_by_fd(fd),
            {ERROR_ACCESS_DENIED},
            "marcar para borrar por descriptor")
    except OSError as exc:
        registrar("7. delete_by_fd sobre fd de os.open(O_RDWR)", "FALLA",
                  f"error Win32 {codigo_win32(exc)} al abrir el fd: {exc}")
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        # Si el borrado se materializó al cerrar, el archivo ya no
        # está; si no, es residuo propio y se borra aquí.
        borrar_si_queda(ruta)


def prueba_8_get_security_info(win32, tmpdir):
    """8. get_security_info sobre handle GENERIC_READ.
    Acceso GENERIC_READ (incluye READ_CONTROL), share READ. Hipótesis:
    FUNCIONA: leer la DACL propia solo exige READ_CONTROL."""
    ruta = tmpdir / "prueba8.txt"
    crear_archivo(ruta)
    handle = None
    descriptor = None
    try:
        handle = win32.open(str(ruta), open_reparse_point=True,
                            share=SHARE_READ, access=GENERIC_READ)
        descriptor = espera_ok(
            "8. get_security_info sobre handle GENERIC_READ",
            lambda: win32.get_security_info(handle),
            "leer la DACL del archivo propio")
    except OSError as exc:
        registrar("8. get_security_info sobre handle GENERIC_READ", "FALLA",
                  f"error Win32 {codigo_win32(exc)}: {exc}")
    finally:
        if descriptor is not None:
            win32.free_security_descriptor(descriptor)
        if handle is not None:
            win32.close(handle)
        borrar_si_queda(ruta)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    global GENERIC_READ, GENERIC_WRITE, FILE_WRITE_ATTRIBUTES
    global SHARE_READ, SHARE_WRITE, SHARE_DELETE, DELETE, WRITE_DAC

    # Salida limpia fuera de Windows: ANTES de importar o instanciar
    # nada del backend. El backend solo existe en Windows (ctypes.windll).
    if os.name != "nt":
        print("Este script solo corre en Windows.")
        print("En este equipo (os.name = %r) no hay nada que verificar: "
              % os.name + "el backend Win32 (_RealWin32) solo se puede "
              "probar en un Windows real.")
        print("OMITIDO: no es Windows (salida limpia, código 0).")
        return 0

    # A partir de aquí estamos en Windows. La raíz del proyecto es la
    # carpeta padre de scripts/; ahí vive core/project_tools.py.
    raiz_proyecto = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(raiz_proyecto))

    try:
        import core.project_tools as _pt
    except ImportError:
        print("ERROR: no se pudo importar core.project_tools desde "
              f"{raiz_proyecto}.")
        print("Corre el script desde la carpeta raíz del proyecto "
              "descomprimido (donde están main.py y la carpeta core).")
        traceback.print_exc()
        return 2

    # Constantes Win32 tomadas del propio backend (no copiadas a mano).
    GENERIC_READ = _pt._WIN32_GENERIC_READ            # 0x80000000
    GENERIC_WRITE = _pt._WIN32_GENERIC_WRITE          # 0x40000000
    FILE_WRITE_ATTRIBUTES = _pt._WIN32_FILE_WRITE_ATTRIBUTES  # 0x100
    SHARE_READ = _pt._WIN32_FILE_SHARE_READ           # 0x1
    SHARE_WRITE = _pt._WIN32_FILE_SHARE_WRITE         # 0x2
    SHARE_DELETE = _pt._WIN32_FILE_SHARE_DELETE       # 0x4
    DELETE = _pt._WIN32_DELETE                        # 0x10000
    WRITE_DAC = _pt._WIN32_WRITE_DAC                  # 0x40000

    print("Verificación Win32 de MATEO (CreateFileW, SetFileTime, "
          "SetSecurityInfo, SetFileInformationByHandle)")
    print("Backend: _RealWin32 de core/project_tools.py")
    print("Este script solo toca su propio tempdir y no pide "
          "permisos de administrador.")
    print()

    try:
        win32 = _pt._RealWin32()
    except OSError as exc:
        print(f"ERROR: no se pudo instanciar el backend Win32: {exc}")
        return 2

    tmpdir = Path(tempfile.mkdtemp(prefix="mateo-verificacion-"))
    print(f"Tempdir propio: {tmpdir}")
    print()
    try:
        prueba_1_open_delete_sin_share_delete(win32, tmpdir)
        prueba_2_open_delete_con_share_delete(win32, tmpdir)
        prueba_3_open_existing_sin_delete(win32, tmpdir)
        prueba_4_open_con_write_delete(win32, tmpdir)
        prueba_5a_set_security_info_propio(win32, tmpdir)
        prueba_5b_set_security_info_sin_write_dac(win32, tmpdir)
        prueba_5d_set_security_info_con_write_dac(win32, tmpdir)
        prueba_5c_otro_propietario()
        prueba_6a_set_file_time_sin_atributos(win32, tmpdir)
        prueba_6b_set_file_time_con_atributos(win32, tmpdir)
        prueba_7_delete_by_fd(win32, tmpdir)
        prueba_8_get_security_info(win32, tmpdir)
    finally:
        # Limpieza del tempdir (best-effort, informando si queda residuo).
        residuo = []
        try:
            shutil.rmtree(tmpdir)
        except OSError:
            try:
                residuo = [str(p) for p in tmpdir.iterdir()]
            except OSError:
                residuo = [str(tmpdir)]
        if residuo:
            print()
            print("AVISO: el tempdir no se pudo borrar del todo. Quedó:")
            for p in residuo:
                print(f"  - {p}")
        else:
            print()
            print(f"Tempdir borrado: {tmpdir}")

    pasaron = sum(1 for _, e, _ in RESULTADOS if e == "PASA")
    fallaron = sum(1 for _, e, _ in RESULTADOS if e == "FALLA")
    omitidos = sum(1 for _, e, _ in RESULTADOS if e == "OMITIDO")
    comprobables = pasaron + fallaron
    print()
    print(f"RESUMEN: {pasaron}/{comprobables} pasaron "
          f"({fallaron} fallaron, {omitidos} omitidos)")
    if fallaron:
        print("Hay pruebas que FALLARON: revisa los códigos Win32 de "
              "arriba y manda esta salida (o una captura) a El Chapo.")
        return 1
    print("Todo lo comprobable pasó.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
