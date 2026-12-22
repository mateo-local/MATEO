"""Seguridad 1.6.6 (agente 2): auditoría conservadora de las ACE.

Hallazgo 2 (MEDIA): el token restringido de `_windows_path_secure` solo
demuestra que el usuario actual no puede escribir en una ubicación, no
que ningún otro usuario estándar de Windows pueda hacerlo. Una carpeta
podía ser segura para la cuenta actual pero modificable por otra cuenta
estándar, que podría sustituir un ejecutable que MATEO usará después.

El arreglo complementa AccessCheck con una auditoría de la DACL: se
enumeran las ACE con GetAclInformation/GetAce y se rechaza cualquier
concesión de escritura a un principal fuera de la allowlist (usuario
actual, SYSTEM, Administradores, TrustedInstaller, SID de la sesión).
AccessCheck se mantiene tal cual para el usuario actual (orden de ACE,
denegaciones, pertenencia a grupos).

Como esta VM es Linux, la rama Windows real no se puede ejecutar: estos
tests usan el mismo `_FakeWin32` de tests/test_security_164_a.py, que
simula GetAclInformation/GetAce además de AccessCheck. Lo que NO prueban:
que las firmas ctypes coincidan con la API real ni que Windows enumere
igual que la simulación; eso queda pendiente de probar en el Windows de
Mateo. La rama POSIX no cambia: `_posix_path_secure` (dueño + permisos
efectivos) no se toca, y el último test lo comprueba.

1.6.7 (agente 1): A-02 — la auditoría trataba una denegación como
prevalente fuera cual fuera su posición en la DACL, así que una DACL no
canónica (concesión antes de denegación) se daba por segura aunque en
Windows real la concesión ya hubiera concedido el acceso. Ahora solo
neutraliza la concesión una denegación ANTERIOR a ella que cubra todos
sus derechos; los tests de denegación explícita se dividen por orden
(ver `test_ace_grant_before_deny_is_insecure` y
`test_ace_explicit_deny_before_grant_neutralizes`).
"""
import os

import pytest

import core.security as sec
from core.security import _posix_path_secure, _windows_path_secure
from tests.test_security_164_a import (
    FILE_ALL_ACCESS,
    FILE_APPEND_DATA,
    FILE_DELETE_CHILD,
    FILE_GENERIC_EXECUTE,
    FILE_GENERIC_READ,
    FILE_WRITE_ATTRIBUTES,
    FILE_WRITE_DATA,
    GENERIC_ALL,
    GENERIC_WRITE,
    WRITE_DAC,
    WRITE_OWNER,
    _FakeWin32,
    _allow,
    _deny,
)


@pytest.fixture
def win(monkeypatch):
    """Instala el Win32 simulado y lo devuelve para configurar DACLs."""
    fake = _FakeWin32()
    monkeypatch.setattr(sec, '_windows_security_api', lambda: (fake.advapi32, fake.kernel32))
    return fake


# ------------------------------------------------- concesión a otro usuario
def test_ace_grant_to_other_user_is_insecure(win):
    # Otro usuario concreto con escritura: podría sustituir el ejecutable.
    win.descriptor_dacl = [_allow(win.OTRO, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_generic_write_to_other_user_is_insecure(win):
    # GENERIC_WRITE a otro usuario: el generic mapping lo traduce a
    # escritura de datos; la auditoría expande los genéricos igual que
    # AccessCheck.
    win.descriptor_dacl = [_allow(win.OTRO, GENERIC_WRITE)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_generic_all_to_other_user_is_insecure(win):
    win.descriptor_dacl = [_allow(win.OTRO, GENERIC_ALL)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_read_only_grant_to_other_user_is_ok(win):
    # Solo lectura y ejecución a otro usuario: ningún derecho de
    # escritura, la auditoría no tiene nada que rechazar.
    win.descriptor_dacl = [_allow(win.OTRO, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


# --------------------------------------- concesión a grupo no verificable
def test_ace_grant_to_unverifiable_custom_group_is_insecure(win):
    # Grupo personalizado del que el usuario NO es miembro: no se puede
    # verificar quién pertenece a él, así que se rechaza de forma
    # conservadora (cambio de semántica de 1.6.6; ver el test renombrado
    # en tests/test_security_164_a.py).
    win.descriptor_dacl = [_allow(win.GRUPO_DEV, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_grant_to_users_group_is_insecure(win):
    # Users es un grupo conocido de no administradores, no un principal
    # confiable: AccessCheck ya lo rechazaba y la auditoría también.
    win.descriptor_dacl = [_allow(win.USERS, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_write_dac_to_other_user_is_insecure(win):
    # WRITE_DAC a otro usuario: podría cambiar la DACL y después
    # introducir escritura.
    win.descriptor_dacl = [_allow(win.OTRO, WRITE_DAC)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_write_owner_to_custom_group_is_insecure(win):
    # WRITE_OWNER a un grupo personalizado: un miembro podría quedarse
    # con la propiedad y cambiar la DACL.
    win.descriptor_dacl = [_allow(win.GRUPO_DEV, WRITE_OWNER)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_delete_child_to_other_user_is_insecure(win):
    # FILE_DELETE_CHILD a otro usuario sobre un directorio: permite
    # borrar o sustituir hijos (el ejecutable que hay dentro).
    win.descriptor_dacl = [_allow(win.OTRO, FILE_DELETE_CHILD)]
    assert _windows_path_secure('C:\\Program Files\\git\\bin') is False


def test_ace_object_ace_grant_to_other_user_is_insecure(win):
    # ACE de objeto que concede escritura a otro usuario: se evalúa igual
    # que una ACE normal.
    win.descriptor_dacl = [_allow(win.OTRO, FILE_WRITE_DATA, object_ace=True)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_object_ace_with_guids_reads_sid_at_right_offset(win):
    # ACE de objeto con los dos GUIDs presentes (flags 0x03): el SID va
    # a +44, no a +12. Si el código leyera el SID en el offset
    # equivocado, `_sid_string` fallaría y la ubicación se rechazaría
    # (fail-closed): que el caso confiable pase demuestra que el SID se
    # lee donde toca.
    win.descriptor_owner = win.SYSTEM
    ace = _allow(win.SYSTEM, FILE_WRITE_DATA, object_ace=True)
    ace['object_flags'] = 0x03  # tipo de objeto + tipo heredado
    win.descriptor_dacl = [ace]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True
    ace = _allow(win.OTRO, FILE_WRITE_DATA, object_ace=True)
    ace['object_flags'] = 0x03
    win.descriptor_dacl = [ace]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


# --------------------------------- principales confiables: no hay rechazo
def test_ace_grant_to_system_is_not_rejected(win):
    win.descriptor_owner = win.SYSTEM
    win.descriptor_dacl = [_allow(win.SYSTEM, FILE_ALL_ACCESS)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_ace_grant_to_administrators_is_not_rejected(win):
    win.descriptor_dacl = [_allow(win.ADMINS, FILE_ALL_ACCESS),
                           _allow(win.USERS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_ace_grant_to_trusted_installer_is_not_rejected(win):
    win.descriptor_owner = win.TRUSTED_INSTALLER
    win.descriptor_dacl = [_allow(win.TRUSTED_INSTALLER, FILE_ALL_ACCESS),
                           _allow(win.ADMINS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_ace_grant_to_current_user_is_not_rejected(win):
    win.descriptor_owner = win.MATEO
    win.descriptor_dacl = [_allow(win.MATEO, FILE_ALL_ACCESS),
                           _allow(win.USERS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    assert _windows_path_secure('C:\\Users\\usuario\\AppData\\Local\\Programs\\python.exe') is True


def test_ace_grant_to_logon_sid_is_not_rejected(win):
    # El SID de la sesión equivale al propio usuario: nadie más puede
    # ejercerlo (mismo criterio que en 1.6.4/1.6.5).
    win.descriptor_dacl = [_allow(win.LOGON, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_ace_trusted_grant_beside_untrusted_grant_is_insecure(win):
    # Una concesión confiable no tapa una no confiable en la misma DACL.
    win.descriptor_dacl = [_allow(win.SYSTEM, FILE_ALL_ACCESS),
                           _allow(win.OTRO, FILE_WRITE_ATTRIBUTES)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


# ---------------------------------------------- denegación explícita
def test_ace_explicit_deny_before_grant_neutralizes(win):
    # Denegación ANTES de la concesión: Windows evalúa la denegación
    # primero y la concesión posterior no concede nada.
    win.descriptor_dacl = [_deny(win.OTRO, FILE_WRITE_DATA),
                           _allow(win.OTRO, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_ace_grant_before_deny_is_insecure(win):
    # A-02 (1.6.7): concesión ANTES de la denegación. En Windows la
    # primera ACE aplicable decide: la concesión ya concedió el acceso
    # antes de que se examine la denegación, así que la ubicación se
    # rechaza aunque la denegación cubra el mismo derecho. Antes este
    # orden se daba por seguro (la auditoría juntaba todas las
    # denegaciones sin mirar su posición) y el test esperaba True en
    # los dos órdenes.
    win.descriptor_dacl = [_allow(win.OTRO, FILE_WRITE_DATA),
                           _deny(win.OTRO, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_explicit_deny_to_everyone_before_grant_prevails(win):
    # Una denegación a Everyone ANTES de la concesión cubre a cualquier
    # principal, incluido otro usuario concreto.
    win.descriptor_dacl = [_deny(win.EVERYONE, FILE_WRITE_DATA),
                           _allow(win.OTRO, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_ace_grant_before_deny_to_everyone_is_insecure(win):
    # A-02 (1.6.7): igual que con la denegación al mismo principal: una
    # denegación a Everyone DESPUÉS de la concesión no la neutraliza.
    win.descriptor_dacl = [_allow(win.OTRO, FILE_WRITE_DATA),
                           _deny(win.EVERYONE, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_partial_deny_does_not_neutralize(win):
    # La denegación cubre solo uno de los dos derechos concedidos: el
    # otro sigue concedido, así que la ubicación se rechaza. (Aquí la
    # denegación va después, así que tampoco neutralizaría por orden;
    # ver el test siguiente para la denegación parcial PREVIA.)
    win.descriptor_dacl = [_allow(win.OTRO, FILE_WRITE_DATA | FILE_APPEND_DATA),
                           _deny(win.OTRO, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_partial_deny_before_grant_does_not_neutralize(win):
    # Denegación PREVIA pero parcial: cubre WRITE_DATA, no APPEND_DATA,
    # así que la concesión posterior sigue concediendo APPEND_DATA.
    win.descriptor_dacl = [_deny(win.OTRO, FILE_WRITE_DATA),
                           _allow(win.OTRO, FILE_WRITE_DATA | FILE_APPEND_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_earlier_grant_survives_later_full_deny(win):
    # A-02 (1.6.7): orden entrelazado. La primera concesión (APPEND_DATA)
    # va ANTES de la denegación total, así que ya concedió ese derecho
    # aunque la denegación cubra la segunda concesión (WRITE_DATA).
    win.descriptor_dacl = [_allow(win.OTRO, FILE_APPEND_DATA),
                           _deny(win.OTRO, FILE_WRITE_DATA | FILE_APPEND_DATA),
                           _allow(win.OTRO, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_deny_before_grant_neutralizes_each_grant(win):
    # La denegación va ANTES de las dos concesiones y cubre todos sus
    # derechos: las dos quedan neutralizadas.
    win.descriptor_dacl = [_deny(win.OTRO, FILE_WRITE_DATA | FILE_APPEND_DATA),
                           _allow(win.OTRO, FILE_WRITE_DATA),
                           _allow(win.OTRO, FILE_APPEND_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_ace_deny_to_users_does_not_neutralize_other_user(win):
    # Denegación a Users cuando la concesión es a otro usuario concreto:
    # NO neutraliza. No se puede verificar si ese usuario pertenece a
    # Users, así que la auditoría es conservadora y rechaza.
    win.descriptor_dacl = [_allow(win.OTRO, FILE_WRITE_DATA),
                           _deny(win.USERS, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_ace_deny_to_custom_group_does_not_neutralize_other_user(win):
    win.descriptor_dacl = [_allow(win.OTRO, FILE_WRITE_DATA),
                           _deny(win.GRUPO_DEV, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


# ------------------------------------------------------- fail-closed
@pytest.mark.parametrize('failing', ['GetAclInformation', 'GetAce'])
def test_ace_enumeration_failure_is_fail_closed(win, failing):
    # Con una DACL segura, que la enumeración falle rechaza la ubicación.
    win.descriptor_dacl = [_allow(win.USERS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    win.fail.add(failing)
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


# ------------------------------------------------------- POSIX sin cambios
def test_posix_branch_unchanged(tmp_path):
    # La auditoría de ACE es solo Windows: en POSIX sigue el
    # comportamiento actual (dueño + permisos efectivos) y
    # `_posix_path_secure` no se tocó en 1.6.6.
    carpeta = tmp_path / 'segura'
    carpeta.mkdir()
    os.chmod(carpeta, 0o755)
    assert _posix_path_secure(carpeta) is True
    os.chmod(carpeta, 0o777)
    assert _posix_path_secure(carpeta) is False
