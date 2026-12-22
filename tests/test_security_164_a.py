"""Seguridad 1.6.4 (agente A): P1 — la DACL de Windows se evaluaba mal.

El chequeo anterior (1.6.3, `core/security.py:631-653`) recorría la DACL
sumando máscaras permitidas por SID y restando las denegadas: no resolvía
la pertenencia efectiva del usuario a grupos (una concesión a un grupo
personalizado del que el usuario es miembro pasaba desapercibida),
ignoraba las ACE de objeto (que pueden conceder escritura) y no evaluaba
el orden de las ACE ni las denegaciones entre SIDs distintos. Ahora la
evaluación la hace Windows con AccessCheck sobre un token restringido que
representa a un usuario no administrador (ver `_windows_path_secure`).

Como esta VM es Linux, la rama Windows real no se puede ejecutar: estos
tests simulan la API Win32 (`_FakeWin32`) y verifican la lógica que sí
corre aquí — qué derechos se piden, con qué token, cómo se interpreta cada
respuesta y que cualquier error de la API rechaza (fail-closed). Lo que NO
prueban: que las firmas ctypes coincidan con la API real ni que Windows
evalúe igual que la simulación; eso queda pendiente de probar en el
Windows de Mateo.

También se cierra la limitación POSIX de 1.6.3 (no se comprobaba la
escritura de grupo): ahora se rechaza la escritura de grupo cuando el
grupo tiene un usuario humano distinto del actual o de root; las cuentas
de sistema (uid bajo, `nobody`) no cuentan, porque el propio venv de la
app llega con escritura de grupo de `nogroup`.

1.6.5 (agente A): el simulador reproducía MAL el contrato de AccessCheck
—devolvía False cuando el acceso estaba denegado y True cuando estaba
permitido—, que es justo el error que tenía el código real: en Win32 el
BOOL que devuelve AccessCheck solo dice si la llamada se ejecutó bien y
es AccessStatus quien dice si el acceso está permitido (TRUE = concedido,
FALSE = denegado, con GetLastError = ERROR_ACCESS_DENIED). El simulador
ahora reproduce fielmente ese contrato: devuelve True tanto si se concede
como si se deniega (escribiendo AccessStatus y GrantedAccess), y solo
devuelve False ante un error real de la API. Con el simulador viejo las
pruebas pasaban sin detectar el defecto real; con el nuevo, el código
viejo fallaría. Verificado contra la documentación de Microsoft
(AccessCheck) y la implementación de ReactOS.

1.6.6 (agente 2): el chequeo anterior no veía concesiones de escritura a
otro usuario concreto ni a un grupo personalizado del que el usuario
actual NO es miembro (residual documentado: el token restringido solo
representa al usuario actual y a sus grupos). Ahora `_windows_path_secure`
enumera además la DACL con GetAclInformation/GetAce y rechaza cualquier
permiso de escritura a un principal fuera de la allowlist (usuario
actual, SYSTEM, Administradores, TrustedInstaller, SID de sesión). El
simulador implementa esas dos funciones con la misma semántica: devuelve
la lista de ACE del descriptor, con su tipo (permiso/denegación, normal
o de objeto) y su SID. CAMBIO DE SEMÁNTICA: el test
`test_windows_grant_to_group_user_is_not_member_is_residual` esperaba
True (seguro) para una concesión a un grupo no miembro; ahora se llama
`test_windows_grant_to_group_user_is_not_member_is_insecure` y espera
False. Lo que NO prueban estos tests: que las firmas ctypes de
GetAclInformation/GetAce coincidan con la API real ni que Windows
enumere igual que la simulación; eso queda pendiente en el Windows de
Mateo.

1.6.7 (agente 1): el test del miembro primario
(`test_posix_group_write_with_other_primary_member_is_insecure`) fallaba
en el entorno de ChatGPT porque el grupo simulado llevaba `gid=0`
mientras el directorio tenía otro gid real y el código —correctamente—
filtraba al miembro por `pw_gid`. El arreglo está en el test (pasa el
gid real del directorio); `_posix_group_write_trusted` no cambia. El
test de `os.chown` a `nogroup` fallaba allí solo por permisos (no era
root); aquí corre como root y pasa.
"""
import ctypes
import os
import struct
import types
from ctypes import wintypes
from pathlib import Path

import pytest

import core.security as sec
from core.security import (
    _location_permissions_secure,
    _posix_path_secure,
    _resolve_executable,
    _windows_path_secure,
)

# Derechos de acceso (winnt.h).
FILE_WRITE_DATA = 0x00000002
FILE_APPEND_DATA = 0x00000004
FILE_WRITE_EA = 0x00000010
FILE_DELETE_CHILD = 0x00000040
FILE_WRITE_ATTRIBUTES = 0x00000100
DELETE = 0x00010000
WRITE_DAC = 0x00040000
WRITE_OWNER = 0x00080000
FILE_GENERIC_READ = 0x120089
FILE_GENERIC_WRITE = 0x120116
FILE_GENERIC_EXECUTE = 0x1200A0
FILE_ALL_ACCESS = 0x1F01FF
GENERIC_WRITE = 0x40000000
GENERIC_ALL = 0x10000000


def _allow(sid, mask, object_ace=False):
    """Una ACE de permiso. `object_ace` es informativa: el motor real de
    Windows evalúa las ACE de objeto igual que las normales (el chequeo
    anterior las ignoraba)."""
    return {'type': 'allow', 'sid': sid, 'mask': mask, 'object': object_ace}


def _deny(sid, mask, object_ace=False):
    return {'type': 'deny', 'sid': sid, 'mask': mask, 'object': object_ace}


# ------------------------------------------------------------- Fake Win32
class _FakeSidAndAttributes(ctypes.Structure):
    _fields_ = [('Sid', wintypes.LPVOID), ('Attributes', wintypes.DWORD)]


class _FakeTokenUser(ctypes.Structure):
    _fields_ = [('User', _FakeSidAndAttributes)]


class _FakeTokenGroups(ctypes.Structure):
    _fields_ = [('GroupCount', wintypes.DWORD),
                ('Groups', _FakeSidAndAttributes * 64)]


class _FakeAclSizeInformation(ctypes.Structure):
    _fields_ = [('AceCount', wintypes.DWORD),
                ('AclBytesInUse', wintypes.DWORD),
                ('AclBytesFree', wintypes.DWORD)]


def _out_dword(ptr, value):
    ctypes.cast(ptr, ctypes.POINTER(wintypes.DWORD)).contents.value = value


def _out_bool(ptr, value):
    ctypes.cast(ptr, ctypes.POINTER(wintypes.BOOL)).contents.value = value


def _out_voidp(ptr, value):
    ctypes.cast(ptr, ctypes.POINTER(wintypes.LPVOID)).contents.value = value


def _out_handle(ptr, value):
    ctypes.cast(ptr, ctypes.POINTER(wintypes.HANDLE)).contents.value = value


class _FakeWin32:
    """Simulación mínima de la parte de Win32 que usa `_windows_path_secure`.

    Simula tokens, SIDs, descriptores de seguridad y la evaluación de
    AccessCheck (orden de ACE, denegaciones, ACE de objeto, pertenencia a
    grupos y token restringido en dos fases). Las funciones son funciones
    planas de Python: el código bajo prueba les pone `.argtypes` igual que
    a las reales, y los parámetros de salida se escriben con
    `ctypes.cast` sobre el `byref` recibido. Las cadenas que se devuelven
    (ConvertSidToStringSidW) se guardan en `_kept` para que el búfer no se
    libere antes de que el código lo lea.
    """

    EVERYONE = 'S-1-1-0'
    AUTH_USERS = 'S-1-5-11'
    USERS = 'S-1-5-32-545'
    INTERACTIVE = 'S-1-5-4'
    ADMINS = 'S-1-5-32-544'
    SYSTEM = 'S-1-5-18'
    TRUSTED_INSTALLER = 'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464'
    MATEO = 'S-1-5-21-1111-2222-3333-1001'   # el usuario actual
    OTRO = 'S-1-5-21-1111-2222-3333-1002'    # otro usuario concreto
    GRUPO_DEV = 'S-1-5-21-1111-2222-3333-2001'  # grupo personalizado
    LOGON = 'S-1-5-5-0-12345'  # SID de la sesión actual

    def __init__(self, admin=False):
        self.last_error = 0
        self.fail = set()  # funciones que devuelven error
        self.accesscheck_fail_error = 87  # GetLastError si AccessCheck falla
        self._next = 0x10000
        self._kept = []  # búferes de cadena que no se deben liberar
        self._sid_addresses = {}  # dirección -> SID
        self._tokens = {}  # handle -> dict
        self._descriptors = {}  # dirección -> {'owner': sid, 'dacl': [...]|None}
        self.user_groups = {self.EVERYONE, self.AUTH_USERS, self.USERS, self.INTERACTIVE,
                            self.LOGON}
        if admin:
            self.user_groups.add(self.ADMINS)
        self.descriptor_owner = self.ADMINS
        self.descriptor_dacl = []
        self.descriptor_no_dacl = False
        fake = self

        def GetCurrentProcess():
            return 0x1234

        def OpenProcessToken(h_process, desired, out_token):
            if 'OpenProcessToken' in fake.fail:
                fake.last_error = 6  # ERROR_INVALID_HANDLE
                return False
            handle = fake._new_handle()
            fake._tokens[handle] = {'user': fake.MATEO, 'groups': set(fake.user_groups),
                                    'disabled': set(), 'restricted': None}
            _out_handle(out_token, handle)
            return True

        def GetTokenInformation(h_token, info_class, buffer, length, return_len):
            if 'GetTokenInformation' in fake.fail or info_class not in (1, 2):
                fake.last_error = 87  # ERROR_INVALID_PARAMETER
                return False
            token = fake._tokens.get(h_token if isinstance(h_token, int) else h_token.value)
            if token is None:
                fake.last_error = 87
                return False
            length_value = length.value if hasattr(length, 'value') else length
            if info_class == 1:
                needed = ctypes.sizeof(_FakeTokenUser)
                if buffer is None or length_value < needed:
                    _out_dword(return_len, needed)
                    fake.last_error = 122  # ERROR_INSUFFICIENT_BUFFER
                    return False
                user = ctypes.cast(buffer, ctypes.POINTER(_FakeTokenUser)).contents
                user.User.Sid = fake._sid_address(token['user'])
                user.User.Attributes = 0
                _out_dword(return_len, needed)
                return True
            needed = ctypes.sizeof(_FakeTokenGroups)
            if buffer is None or length_value < needed:
                _out_dword(return_len, needed)
                fake.last_error = 122  # ERROR_INSUFFICIENT_BUFFER
                return False
            groups = sorted(token['groups'])
            token_groups = ctypes.cast(buffer, ctypes.POINTER(_FakeTokenGroups)).contents
            token_groups.GroupCount = len(groups)
            for i, sid in enumerate(groups):
                token_groups.Groups[i].Sid = fake._sid_address(sid)
                token_groups.Groups[i].Attributes = 4  # SE_GROUP_ENABLED
            _out_dword(return_len, needed)
            return True

        def ConvertSidToStringSidW(sid, out_text):
            if 'ConvertSidToStringSidW' in fake.fail:
                fake.last_error = 87
                return False
            address = sid.value if isinstance(sid, ctypes.c_void_p) else sid
            text = fake._sid_addresses.get(address)
            if text is None:
                fake.last_error = 87
                return False
            buf = ctypes.create_unicode_buffer(text)
            fake._kept.append(buf)
            ctypes.cast(out_text, ctypes.POINTER(wintypes.LPWSTR)).contents.value = ctypes.addressof(buf)
            return True

        def ConvertStringSidToSidW(text, out_sid):
            if 'ConvertStringSidToSidW' in fake.fail:
                fake.last_error = 87
                return False
            _out_voidp(out_sid, fake._sid_address(text))
            return True

        def CreateRestrictedToken(h_token, flags, disable_count, disable_sids,
                                  delete_count, privileges, restrict_count,
                                  restrict_sids, new_token):
            if 'CreateRestrictedToken' in fake.fail:
                fake.last_error = 87
                return False
            token = fake._tokens.get(h_token if isinstance(h_token, int) else h_token.value)
            if token is None:
                fake.last_error = 87
                return False
            disabled = set()
            for i in range(disable_count):
                # Un campo LPVOID de una Structure se lee como int plano.
                sid_addr = disable_sids[i].Sid
                if not isinstance(sid_addr, int):
                    sid_addr = sid_addr.value
                sid = fake._sid_addresses.get(sid_addr)
                if sid is not None:
                    disabled.add(sid)
            restricted = set()
            for i in range(restrict_count):
                sid_addr = restrict_sids[i].Sid
                if not isinstance(sid_addr, int):
                    sid_addr = sid_addr.value
                sid = fake._sid_addresses.get(sid_addr)
                if sid is not None:
                    restricted.add(sid)
            handle = fake._new_handle()
            fake._tokens[handle] = {'user': token['user'], 'groups': set(token['groups']),
                                    'disabled': disabled, 'restricted': restricted}
            _out_handle(new_token, handle)
            return True

        def GetNamedSecurityInfoW(path, obj_type, sec_info, owner, group, dacl, sacl, descriptor):
            if 'GetNamedSecurityInfoW' in fake.fail:
                return 2  # ERROR_FILE_NOT_FOUND
            address = fake._new_address()
            fake._descriptors[address] = {
                'owner': fake.descriptor_owner,
                'dacl': None if fake.descriptor_no_dacl else list(fake.descriptor_dacl),
            }
            _out_voidp(owner, fake._sid_address(fake.descriptor_owner))
            _out_voidp(group, fake._sid_address(fake.ADMINS))
            _out_voidp(dacl, 0 if fake.descriptor_no_dacl else 1)
            _out_voidp(sacl, 0)
            _out_voidp(descriptor, address)
            return 0

        def GetAclInformation(acl, buffer, length, info_class):
            # 1.6.6: la auditoría de ACE enumera la DACL. Solo se soporta
            # AclSizeInformation (clase 2); el resto es un error de la API.
            if 'GetAclInformation' in fake.fail:
                fake.last_error = 87
                return False
            if info_class != 2:
                fake.last_error = 87
                return False
            length_value = length.value if hasattr(length, 'value') else length
            needed = ctypes.sizeof(_FakeAclSizeInformation)
            if buffer is None or length_value < needed:
                fake.last_error = 122  # ERROR_INSUFFICIENT_BUFFER
                return False
            info = ctypes.cast(buffer, ctypes.POINTER(_FakeAclSizeInformation)).contents
            aces = [] if fake.descriptor_no_dacl else fake.descriptor_dacl
            info.AceCount = len(aces)
            info.AclBytesInUse = 0
            info.AclBytesFree = 0
            return True

        def GetAce(acl, index, out_ace):
            # 1.6.6: devuelve un búfer con la ACE pedida (cabecera +
            # máscara + SID). El código bajo prueba lee el tipo y la
            # máscara del búfer y el SID de la dirección búfer+8 (ACE
            # normal) o búfer+12 con GUIDs (ACE de objeto: el simulador
            # no genera GUIDs, así que el flags es 0 y el SID va a +12;
            # ver tests/test_security_166_ace.py).
            if 'GetAce' in fake.fail:
                fake.last_error = 87
                return False
            idx = index.value if hasattr(index, 'value') else index
            aces = [] if fake.descriptor_no_dacl else fake.descriptor_dacl
            if idx < 0 or idx >= len(aces):
                fake.last_error = 87
                return False
            ace = aces[idx]
            if ace['type'] == 'allow':
                ace_type = 0x05 if ace.get('object') else 0x00
            else:
                ace_type = 0x06 if ace.get('object') else 0x01
            if ace.get('object'):
                # ACE de objeto: flags (DWORD) a +8 y, según ellos, los
                # GUIDs de tipo de objeto (0x01) y tipo heredado (0x02),
                # de 16 bytes cada uno; el SID va después. `object_flags`
                # permite probar el cálculo del desplazamiento del SID.
                object_flags = ace.get('object_flags', 0)
                extra = b'\x00' * (16 * bool(object_flags & 0x01)
                                   + 16 * bool(object_flags & 0x02))
                sid_offset = 12 + len(extra)
                buf = ctypes.create_string_buffer(sid_offset + 8)
                struct.pack_into('<BBHII', buf, 0, ace_type, 0, sid_offset,
                                 ace['mask'], object_flags)
            else:
                buf = ctypes.create_string_buffer(16)
                struct.pack_into('<BBHI', buf, 0, ace_type, 0, 8, ace['mask'])
                sid_offset = 8
            address = ctypes.addressof(buf)
            fake._sid_addresses[address + sid_offset] = ace['sid']
            fake._kept.append(buf)
            _out_voidp(out_ace, address)
            return True

        def AccessCheck(sd, h_token, desired, mapping, priv_set, priv_len, granted, status):
            # Contrato fiel de Win32 (1.6.5): el BOOL que se devuelve solo
            # dice si la llamada se ejecutó bien; AccessStatus dice si el
            # acceso está permitido. Una denegación NO es un fallo de la
            # llamada: se devuelve True, AccessStatus FALSE, GrantedAccess
            # 0 y GetLastError ERROR_ACCESS_DENIED (5). Solo un error real
            # de la API devuelve False. El simulador viejo hacía lo
            # contrario (False al denegar, True al conceder) y por eso las
            # pruebas pasaban con el código viejo, que interpretaba el
            # BOOL al revés.
            if 'AccessCheck' in fake.fail:
                fake.last_error = fake.accesscheck_fail_error
                return False
            address = sd.value if isinstance(sd, ctypes.c_void_p) else sd
            desc = fake._descriptors.get(address)
            token = fake._tokens.get(h_token if isinstance(h_token, int) else h_token.value)
            if desc is None or token is None:
                fake.last_error = 87
                return False
            if desc['dacl'] is None:
                _out_dword(granted, desired)  # sin DACL: acceso total
                _out_bool(status, True)
                return True
            subject = {token['user']} | (token['groups'] - token['disabled'])
            if not fake._eval(desc['dacl'], subject, desired, desc['owner'], token['user']):
                _out_dword(granted, 0)
                _out_bool(status, False)
                fake.last_error = 5  # ERROR_ACCESS_DENIED: denegación, no error
                return True
            if token['restricted'] is not None:
                if not fake._eval(desc['dacl'], set(token['restricted']), desired,
                                  desc['owner'], None):
                    _out_dword(granted, 0)
                    _out_bool(status, False)
                    fake.last_error = 5
                    return True
            _out_dword(granted, desired)
            _out_bool(status, True)
            return True

        def GetLastError():
            return fake.last_error

        def CloseHandle(handle):
            return True

        def LocalFree(mem):
            return 0

        self.advapi32 = types.SimpleNamespace(
            GetCurrentProcess=GetCurrentProcess,
            OpenProcessToken=OpenProcessToken,
            GetTokenInformation=GetTokenInformation,
            ConvertSidToStringSidW=ConvertSidToStringSidW,
            ConvertStringSidToSidW=ConvertStringSidToSidW,
            CreateRestrictedToken=CreateRestrictedToken,
            GetNamedSecurityInfoW=GetNamedSecurityInfoW,
            GetAclInformation=GetAclInformation,
            GetAce=GetAce,
            AccessCheck=AccessCheck,
        )
        self.kernel32 = types.SimpleNamespace(
            GetCurrentProcess=GetCurrentProcess,
            GetLastError=GetLastError,
            CloseHandle=CloseHandle,
            LocalFree=LocalFree,
        )

    def _new_handle(self):
        self._next += 1
        return self._next

    def _new_address(self):
        self._next += 1
        return self._next

    def _sid_address(self, sid):
        for address, text in self._sid_addresses.items():
            if text == sid:
                return address
        address = self._new_address()
        self._sid_addresses[address] = sid
        return address

    @staticmethod
    def _expand(mask):
        """Traduce derechos genéricos a específicos (generic mapping de archivo)."""
        expanded = mask & ~(0x80000000 | 0x40000000 | 0x20000000 | 0x10000000)
        if mask & 0x80000000:
            expanded |= FILE_GENERIC_READ
        if mask & 0x40000000:
            expanded |= FILE_GENERIC_WRITE
        if mask & 0x20000000:
            expanded |= FILE_GENERIC_EXECUTE
        if mask & 0x10000000:
            expanded |= FILE_ALL_ACCESS
        return expanded

    def _eval(self, aces, subject, desired, owner_sid, user_sid):
        """¿Concede la DACL `desired` al conjunto `subject`?

        El propietario siempre tiene READ_CONTROL y WRITE_DAC implícitos
        (solo cuando `user_sid` es el usuario evaluado). Una denegación
        gana a un permiso del mismo derecho, sea cual sea el orden."""
        allowed = 0
        denied = 0
        if user_sid is not None and user_sid == owner_sid:
            allowed |= 0x00020000 | WRITE_DAC  # READ_CONTROL | WRITE_DAC
        for ace in aces:
            if ace['sid'] not in subject:
                continue
            mask = self._expand(ace['mask'])
            if ace['type'] == 'allow':
                allowed |= mask
            else:
                denied |= mask
        return (allowed & ~denied) & desired == desired


@pytest.fixture
def win(monkeypatch):
    """Instala el Win32 simulado y lo devuelve para configurar DACLs."""
    fake = _FakeWin32()
    monkeypatch.setattr(sec, '_windows_security_api', lambda: (fake.advapi32, fake.kernel32))
    return fake


@pytest.fixture
def win_admin(monkeypatch):
    """Igual, pero con un token que incluye el grupo Administradores
    (MATEO ejecutado elevado)."""
    fake = _FakeWin32(admin=True)
    monkeypatch.setattr(sec, '_windows_security_api', lambda: (fake.advapi32, fake.kernel32))
    return fake


# ------------------------------------------------------- P1: AccessCheck
def test_windows_grant_to_users_is_insecure(win):
    win.descriptor_dacl = [_allow(win.USERS, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_grant_to_custom_group_of_user_is_insecure(win):
    # P1 (el falso negativo del chequeo anterior): la DACL concede escritura
    # a un grupo personalizado del que el usuario ES miembro. El chequeo de
    # 1.6.3 lo ignoraba porque ese SID no estaba en _WINDOWS_UNTRUSTED_SIDS
    # y devolvía True (seguro). AccessCheck resuelve la pertenencia al grupo.
    win.user_groups.add(win.GRUPO_DEV)
    win.descriptor_dacl = [_allow(win.GRUPO_DEV, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_grant_to_logon_sid_is_not_counted(win):
    # El SID de la sesión (S-1-5-5-*) equivale al propio usuario: una
    # concesión a la sesión actual no la puede ejercer otro usuario, así que
    # no cuenta como escritura de no administrador (y no entra en los SIDs
    # restringidos).
    win.descriptor_dacl = [_allow(win.LOGON, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_windows_object_ace_grant_is_insecure(win):
    # P1: una ACE de objeto que concede escritura a Users. El chequeo de
    # 1.6.3 saltaba las ACE de objeto (tipos 0x5/0x6/0xB/0xC) y devolvía
    # True (seguro). AccessCheck las evalúa.
    win.descriptor_dacl = [_allow(win.USERS, FILE_WRITE_DATA, object_ace=True)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_deny_before_allow_is_secure(win):
    # Denegación a Users ANTES de la concesión: ni el usuario actual
    # (AccessCheck) ni ningún otro miembro de Users (auditoría de ACE:
    # la denegación previa neutraliza la concesión) puede escribir.
    win.descriptor_dacl = [_deny(win.USERS, FILE_WRITE_DATA),
                           _allow(win.USERS, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_windows_allow_before_deny_is_insecure(win):
    # A-02 (1.6.7): concesión a Users ANTES de la denegación. Para el
    # usuario actual AccessCheck la denegaría, pero la auditoría de ACE
    # rechaza antes: otro miembro de Users ya recibió el permiso con la
    # primera ACE y la denegación posterior no se lo quita. Antes este
    # orden se daba por seguro y el test esperaba True en los dos
    # órdenes (ver `test_windows_deny_overrides_allow`, ahora dividido).
    win.descriptor_dacl = [_allow(win.USERS, FILE_WRITE_DATA),
                           _deny(win.USERS, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_read_only_dacl_is_secure(win):
    # Solo lectura y ejecución para Users: ningún derecho de escritura.
    win.descriptor_dacl = [_allow(win.USERS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_windows_per_user_install_is_secure(win):
    # La guarda contra falsos positivos: instalación por usuario. El
    # propietario (el usuario actual) tiene control total y Users solo lee
    # y ejecuta. Con el token sin restringir AccessCheck diría que se puede
    # escribir; con el token restringido a los grupos de no administrador,
    # no.
    win.descriptor_owner = win.MATEO
    win.descriptor_dacl = [_allow(win.MATEO, FILE_ALL_ACCESS),
                           _allow(win.USERS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    assert _windows_path_secure('C:\\Users\\usuario\\AppData\\Local\\Programs\\python.exe') is True


def test_windows_admin_only_location_is_secure_when_elevated(win_admin):
    # MATEO corre elevado: el token incluye Administradores, pero el token
    # restringido lo desactiva, así que una ubicación solo de
    # administradores sigue siendo segura.
    win_admin.descriptor_dacl = [_allow(win_admin.ADMINS, FILE_ALL_ACCESS),
                                 _allow(win_admin.SYSTEM, FILE_ALL_ACCESS)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_windows_write_dac_grant_to_users_is_insecure(win):
    # WRITE_DAC a Users sobre un archivo que no es del usuario actual:
    # cualquier usuario podría cambiar la DACL y plantar.
    win.descriptor_dacl = [_allow(win.USERS, WRITE_DAC)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_write_dac_to_users_on_user_owned_file_is_insecure(win):
    # 1.6.5: WRITE_DAC ya se evalúa siempre. Una DACL que conceda SOLO
    # WRITE_DAC a Users sobre un archivo del propio usuario SÍ se detecta
    # ahora: Users podría cambiar la DACL y después introducir escritura.
    # Antes este caso se dejaba pasar (residual documentado) y el test
    # esperaba True; con el arreglo espera False.
    win.descriptor_owner = win.MATEO
    win.descriptor_dacl = [_allow(win.USERS, WRITE_DAC)]
    assert _windows_path_secure('C:\\Users\\usuario\\AppData\\Local\\Programs\\python.exe') is False


def test_windows_write_dac_only_from_owner_is_secure(win):
    # La otra cara: WRITE_DAC concedido solo al propio propietario (o
    # implícito por serlo) NO es escritura de otros. El segundo chequeo
    # del token restringido usa solo los SIDs restringidos, sin el SID del
    # usuario, así que el derecho implícito del propietario no da un falso
    # positivo: la instalación por usuario sigue pasando.
    win.descriptor_owner = win.MATEO
    win.descriptor_dacl = [_allow(win.MATEO, WRITE_DAC)]
    assert _windows_path_secure('C:\\Users\\usuario\\AppData\\Local\\Programs\\python.exe') is True


def test_windows_write_dac_to_custom_group_of_user_is_insecure(win):
    # WRITE_DAC concedido a un grupo personalizado del que el usuario ES
    # miembro: cualquier miembro del grupo podría cambiar la DACL.
    win.user_groups.add(win.GRUPO_DEV)
    win.descriptor_dacl = [_allow(win.GRUPO_DEV, WRITE_DAC)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_accesscheck_api_failure_with_access_denied_is_fail_closed(win):
    # 1.6.5: que AccessCheck devuelva False con GetLastError =
    # ERROR_ACCESS_DENIED (5) es un ERROR de la API, no una denegación.
    # La denegación real es BOOL True + AccessStatus FALSE. El código
    # viejo trataba este False como "denegado = seguro" y aceptaba la
    # ubicación; el arreglo la rechaza (fail-closed).
    win.descriptor_dacl = [_allow(win.USERS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    win.fail.add('AccessCheck')
    win.accesscheck_fail_error = 5  # ERROR_ACCESS_DENIED como fallo de llamada
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_accesscheck_contract_grant_vs_deny(win):
    # El contrato que el simulador ahora reproduce: con la misma DACL de
    # solo lectura el chequeo es seguro (AccessCheck tiene éxito con
    # AccessStatus FALSE en cada derecho) y con una concesión a Users es
    # inseguro (AccessStatus TRUE). Si el código volviera a leer el BOOL
    # al revés, el primer caso daría False y el segundo también.
    win.descriptor_dacl = [_allow(win.USERS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True
    win.descriptor_dacl = [_allow(win.USERS, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


# ------------------------------------------- 1.6.5: allowlist de propietarios
def test_windows_owner_other_user_is_insecure(win):
    # 1.6.5: el propietario es OTRA cuenta de usuario concreta. Antes
    # pasaba: solo se rechazaban algunos SIDs conocidos (Everyone, Users,
    # ...). El propietario puede cambiar la DACL, así que es inseguro
    # aunque la DACL solo conceda a Administradores.
    win.descriptor_owner = win.OTRO
    win.descriptor_dacl = [_allow(win.ADMINS, FILE_ALL_ACCESS)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_owner_custom_group_is_insecure(win):
    # El propietario es un grupo personalizado: cualquier miembro del
    # grupo podría cambiar la DACL.
    win.descriptor_owner = win.GRUPO_DEV
    win.descriptor_dacl = [_allow(win.ADMINS, FILE_ALL_ACCESS)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_owner_everyone_is_insecure(win):
    win.descriptor_owner = win.EVERYONE
    win.descriptor_dacl = [_allow(win.ADMINS, FILE_ALL_ACCESS)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_owner_system_is_secure(win):
    win.descriptor_owner = win.SYSTEM
    win.descriptor_dacl = [_allow(win.ADMINS, FILE_ALL_ACCESS),
                           _allow(win.SYSTEM, FILE_ALL_ACCESS)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_windows_owner_trusted_installer_is_secure(win):
    # TrustedInstaller posee los archivos de %SystemRoot% y %ProgramFiles%.
    win.descriptor_owner = win.TRUSTED_INSTALLER
    win.descriptor_dacl = [_allow(win.TRUSTED_INSTALLER, FILE_ALL_ACCESS),
                           _allow(win.ADMINS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is True


def test_windows_owner_current_user_is_secure(win):
    win.descriptor_owner = win.MATEO
    win.descriptor_dacl = [_allow(win.MATEO, FILE_ALL_ACCESS),
                           _allow(win.USERS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    assert _windows_path_secure('C:\\Users\\usuario\\AppData\\Local\\Programs\\python.exe') is True


def test_windows_no_dacl_is_insecure(win):
    win.descriptor_no_dacl = True
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_untrusted_owner_is_insecure(win):
    # El propietario es el grupo Users: el propietario puede cambiar la DACL.
    win.descriptor_owner = win.USERS
    win.descriptor_dacl = [_allow(win.ADMINS, FILE_ALL_ACCESS)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_generic_write_ace_is_insecure(win):
    # GENERIC_WRITE a Users: el generic mapping de archivo lo traduce a
    # escritura de datos al evaluar AccessCheck.
    win.descriptor_dacl = [_allow(win.USERS, GENERIC_WRITE)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_delete_child_on_directory_is_insecure(win):
    # FILE_DELETE_CHILD a Users sobre un directorio: permite borrar o
    # sustituir hijos (el ejecutable que hay dentro).
    win.descriptor_dacl = [_allow(win.USERS, FILE_DELETE_CHILD)]
    assert _windows_path_secure('C:\\Program Files\\git\\bin') is False


def test_windows_write_owner_grant_is_insecure(win):
    win.descriptor_dacl = [_allow(win.USERS, WRITE_OWNER)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_grant_to_group_user_is_not_member_is_insecure(win):
    # 1.6.6 — CAMBIO DE SEMÁNTICA (antes
    # `test_windows_grant_to_group_user_is_not_member_is_residual`,
    # esperaba True): una concesión de escritura a un grupo personalizado
    # del que el usuario actual NO es miembro ya no se deja pasar. El
    # token restringido no la ve, pero la auditoría de ACE sí: cualquier
    # concesión a un principal no confiable que no pueda verificarse se
    # rechaza de forma conservadora, porque otro miembro del grupo podría
    # sustituir el ejecutable que MATEO usará después.
    win.descriptor_dacl = [_allow(win.GRUPO_DEV, FILE_WRITE_DATA)]
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


@pytest.mark.parametrize('failing', [
    'OpenProcessToken',
    'GetTokenInformation',
    'ConvertSidToStringSidW',
    'ConvertStringSidToSidW',
    'CreateRestrictedToken',
    'GetNamedSecurityInfoW',
    'GetAclInformation',
    'GetAce',
    'AccessCheck',
])
def test_windows_api_failure_is_fail_closed(win, failing):
    # Con una DACL segura, cualquier error de la API rechaza la ubicación.
    # Desde 1.6.5, que AccessCheck devuelva False es un error de la API
    # sea cual sea GetLastError (antes solo se rechazaba si era distinto
    # de ACCESS_DENIED); la denegación es BOOL True + AccessStatus FALSE.
    win.descriptor_dacl = [_allow(win.USERS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    win.fail.add(failing)
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_windows_path_secure_without_win32_is_fail_closed():
    # Sin Win32 (Linux, sin el fake instalado) no se puede demostrar nada:
    # se rechaza. Es lo que hace `_windows_security_api` al no existir
    # ctypes.windll.
    assert _windows_path_secure('C:\\Program Files\\git.exe') is False


def test_location_permissions_secure_dispatches_to_windows_branch(win, monkeypatch):
    # El despacho por plataforma usa la rama Windows cuando os.name es nt.
    win.descriptor_dacl = [_allow(win.USERS, FILE_GENERIC_READ | FILE_GENERIC_EXECUTE)]
    monkeypatch.setattr(os, 'name', 'nt')
    assert _location_permissions_secure('C:\\Program Files\\git.exe') is True


# ------------------------------------------------- POSIX: escritura de grupo
class _FakeGroup:
    def __init__(self, members):
        self.gr_mem = list(members)


class _FakePasswd:
    def __init__(self, name, uid, gid):
        self.pw_name = name
        self.pw_uid = uid
        self.pw_gid = gid


def _patch_group(monkeypatch, members, primary=(), gid=0):
    """Simula un grupo: `members` es {nombre: uid} de miembros explícitos y
    `primary` la lista de usuarios cuyo grupo primario es este (`gid`, el
    gid real del directorio probado — tiene que ser ese: el código real
    solo cuenta como miembro primario a quien tiene `pw_gid == gid` del
    directorio, así que un `gid` distinto del real filtra al usuario y el
    test pasa por accidente)."""
    import grp
    import pwd
    all_users = dict(members)
    for name, uid in primary:
        all_users[name] = uid
    monkeypatch.setattr(grp, 'getgrgid', lambda g: _FakeGroup(list(members)))
    monkeypatch.setattr(pwd, 'getpwall',
                        lambda: [_FakePasswd(name, uid, gid) for name, uid in primary])
    monkeypatch.setattr(pwd, 'getpwnam',
                        lambda name: _FakePasswd(name, all_users[name], gid))


def test_posix_group_write_only_current_user_is_ok(tmp_path, monkeypatch):
    carpeta = tmp_path / 'solo-yo'
    carpeta.mkdir()
    os.chmod(carpeta, 0o770)
    _patch_group(monkeypatch, {})
    assert _posix_path_secure(carpeta) is True


def test_posix_group_write_with_other_human_member_is_insecure(tmp_path, monkeypatch):
    carpeta = tmp_path / 'compartida'
    carpeta.mkdir()
    os.chmod(carpeta, 0o770)
    _patch_group(monkeypatch, {'otro_usuario': 1001})
    assert _posix_path_secure(carpeta) is False


def test_posix_group_write_with_other_primary_member_is_insecure(tmp_path, monkeypatch):
    # El otro usuario no está en gr_mem, pero su grupo primario es este.
    # 1.6.7: el `gid` del grupo simulado tiene que ser el gid REAL del
    # directorio. El código (`_posix_group_write_trusted`) solo cuenta
    # como miembro primario a quien tiene `pw_gid == gid` del directorio;
    # el helper antes dejaba `gid=0` y el test solo pasaba cuando el gid
    # del tmp era 0 (corriendo como root). En el entorno de ChatGPT el
    # tmp tenía otro gid, el miembro primario se filtraba y la función
    # devolvía True: el fallo estaba en el test, no en el código.
    carpeta = tmp_path / 'primario'
    carpeta.mkdir()
    os.chmod(carpeta, 0o770)
    _patch_group(monkeypatch, {}, primary=[('otro_usuario', 1001)],
                 gid=os.stat(carpeta).st_gid)
    assert _posix_path_secure(carpeta) is False


def test_posix_group_write_with_system_account_members_is_ok(tmp_path, monkeypatch):
    # El caso del venv: `nogroup` solo tiene cuentas de sistema
    # (sync/_apt/nobody/dhcpcd), sin login. La escritura de grupo no la
    # puede ejercer ningún usuario humano.
    carpeta = tmp_path / 'venv'
    carpeta.mkdir()
    os.chmod(carpeta, 0o2770)
    _patch_group(monkeypatch, {'sync': 4, '_apt': 100, 'nobody': 65534, 'dhcpcd': 101})
    assert _posix_path_secure(carpeta) is True


def test_posix_group_write_enumeration_failure_is_fail_closed(tmp_path, monkeypatch):
    import grp
    carpeta = tmp_path / 'sin-grupo'
    carpeta.mkdir()
    os.chmod(carpeta, 0o770)
    monkeypatch.setattr(grp, 'getgrgid', lambda gid: (_ for _ in ()).throw(KeyError(gid)))
    assert _posix_path_secure(carpeta) is False


def test_posix_group_write_stale_member_is_fail_closed(tmp_path, monkeypatch):
    import pwd
    carpeta = tmp_path / 'miembro-fantasma'
    carpeta.mkdir()
    os.chmod(carpeta, 0o770)
    _patch_group(monkeypatch, {'fantasma': 1001})
    monkeypatch.setattr(pwd, 'getpwnam', lambda name: (_ for _ in ()).throw(KeyError(name)))
    assert _posix_path_secure(carpeta) is False


def test_posix_group_write_nogroup_real(tmp_path):
    # Chequeo con el sistema real: en esta VM `nogroup` (65534) solo tiene
    # cuentas de sistema como miembros por grupo primario. Si en otro
    # sistema tuviera un usuario humano, el test se salta en vez de fallar.
    import grp
    import pwd
    try:
        members = set(grp.getgrgid(65534).gr_mem)
        for entry in pwd.getpwall():
            if entry.pw_gid == 65534:
                members.add(entry.pw_name)
        for name in members:
            uid = pwd.getpwnam(name).pw_uid
            if uid >= 1000 and uid != 65534:
                pytest.skip('nogroup tiene un usuario humano en este sistema')
    except (KeyError, OSError):
        pytest.skip('no se puede enumerar nogroup en este sistema')
    carpeta = tmp_path / 'nogroup'
    carpeta.mkdir()
    try:
        os.chown(carpeta, -1, 65534)
    except PermissionError:
        # [1.6.7 fusión] En este entorno el sistema de archivos del
        # workspace no permite chown (EPERM incluso como root); sin poder
        # cambiar el grupo, el chequeo real no se puede hacer.
        pytest.skip('el sistema de archivos no permite chown en este entorno')
    os.chmod(carpeta, 0o2770)
    assert _posix_path_secure(carpeta) is True


def test_posix_resolve_skips_group_writable_dir_with_human_member(tmp_path, monkeypatch):
    # Extremo a extremo: un git plantado en un directorio 0770 cuyo grupo
    # tiene un usuario humano no se resuelve, aunque sea la única opción.
    from tests.test_security_163_a import _only_root, _plant
    proyecto = tmp_path / 'proyecto'
    proyecto.mkdir()
    raiz = tmp_path / 'raiz'
    raiz.mkdir()
    _plant(raiz, 'git', tmp_path / 'pwned.marca')
    os.chmod(raiz, 0o770)
    _only_root(monkeypatch, raiz)
    _patch_group(monkeypatch, {'otro_usuario': 1001})
    assert _resolve_executable('git', proyecto) is None
    assert not (tmp_path / 'pwned.marca').exists()


def test_posix_venv_bin_dir_still_secure(tmp_path):
    # El directorio del venv de esta VM (2770 root:nogroup) sigue siendo
    # seguro con el cierre de grupo: sus únicos miembros son cuentas de
    # sistema. Es lo que permite que `python`/`pip` del venv resuelvan.
    venv_bin = Path(__file__).resolve().parent.parent / '.venv' / 'bin'
    if not venv_bin.is_dir():
        pytest.skip('sin venv en este árbol')
    assert _posix_path_secure(venv_bin) is True


# --------------------------------------- 1.6.5: py_compile no escribe en el proyecto
def test_py_compile_writes_nothing_into_project(tmp_path):
    # Antes del arreglo, `python -m py_compile main.py` creaba
    # `__pycache__/main.cpython-312.pyc` dentro del proyecto, aunque la
    # terminal promete órdenes de solo lectura (comprobado ejecutando
    # `execute()` antes del arreglo). Ahora `run()` redirige la caché a
    # un directorio temporal fuera del proyecto (PYTHONPYCACHEPREFIX) y
    # lo borra al terminar: la compilación sigue funcionando (código 0)
    # y en el proyecto no aparece nada.
    from core.security import execute
    (tmp_path / 'main.py').write_text('print(1)\n', encoding='utf-8')
    result = execute('python -m py_compile main.py', root=tmp_path)
    assert result['allowed'] is True
    assert result['ok'] is True
    assert result['code'] == 0
    assert not (tmp_path / '__pycache__').exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ['main.py']


def test_py_compile_syntax_error_still_reported_and_writes_nothing(tmp_path):
    # El error de sintaxis se sigue reportando igual; la redirección de
    # la caché no se traga el diagnóstico ni escribe en el proyecto.
    from core.security import execute
    (tmp_path / 'main.py').write_text('def f(:\n', encoding='utf-8')
    result = execute('python -m py_compile main.py', root=tmp_path)
    assert result['allowed'] is True
    assert result['ok'] is False
    assert result['code'] != 0
    assert 'SyntaxError' in result['output']
    assert not (tmp_path / '__pycache__').exists()
