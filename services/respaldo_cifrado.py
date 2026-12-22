"""Respaldo cifrado con contraseña de Mateo (1.7.30).

Exporta memoria larga, ajustes, recordatorios y rutinas aprendidas
a UN archivo cifrado con AES-256-GCM (autenticado: si alguien toca
un byte, no se restaura nada) y clave derivada con
PBKDF2-HMAC-SHA256, 600 000 iteraciones y sal aleatoria de 16 bytes.
La librería es `cryptography` (va en requirements.txt y empaquetada
en el portable; si un build no la trajera, Ajustes ofrece descargar
las ruedas fijadas con SHA-256 de `services/descarga_ruedas.py`).
Sin criptografía seria NO se finge un cifrado débil: se devuelve el
motivo exacto y no se escribe ningún archivo.

La contraseña nunca se guarda. La clave de la API local NO viaja en
el respaldo (se regenera en el equipo nuevo). Restaurar exige
confirmación de quien llama y antes hace un respaldo previo
automático del estado actual.
"""
from __future__ import annotations

import base64
import json
import os
from datetime import datetime
from pathlib import Path

MAGIA = 'MATEO-RESPALDO-CIFRADO'
VERSION_FORMATO = 1
ITERACIONES = 600_000
MIN_CONTRASENA = 8


class RespaldoError(Exception):
    """Motivo legible; nunca se restaura nada a medias."""


def cripto_disponible():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
        return True
    except Exception:
        return False


def _clave(contrasena, sal, iteraciones):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=sal,
                     iterations=iteraciones)
    return kdf.derive(contrasena.encode('utf-8'))


def cifrar(datos, contrasena):
    """dict → bytes del archivo. Contraseña corta: RespaldoError."""
    if not cripto_disponible():
        raise RespaldoError(
            'Falta la librería cryptography: sin cifrado serio no '
            'creo ningún respaldo disfrazado. Descárgala desde '
            'Ajustes → Respaldo cifrado.')
    if len(str(contrasena or '')) < MIN_CONTRASENA:
        raise RespaldoError(
            f'La contraseña necesita al menos {MIN_CONTRASENA} '
            'caracteres.')
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    sal = os.urandom(16)
    nonce = os.urandom(12)
    cabecera = {
        'magia': MAGIA, 'version': VERSION_FORMATO,
        'algoritmo': 'AES-256-GCM', 'kdf': 'PBKDF2-HMAC-SHA256',
        'iteraciones': ITERACIONES,
        'sal': base64.b64encode(sal).decode(),
        'nonce': base64.b64encode(nonce).decode(),
        'creado_en': datetime.now().isoformat(timespec='seconds'),
    }
    cabecera_bytes = json.dumps(cabecera, ensure_ascii=False,
                                sort_keys=True).encode('utf-8')
    claro = json.dumps(datos, ensure_ascii=False).encode('utf-8')
    cifrado = AESGCM(_clave(contrasena, sal, ITERACIONES)).encrypt(
        nonce, claro, cabecera_bytes)
    sobre = dict(cabecera)
    sobre['datos'] = base64.b64encode(cifrado).decode()
    return json.dumps(sobre, ensure_ascii=False,
                      indent=2).encode('utf-8')


def descifrar(contenido, contrasena):
    """bytes → dict. Contraseña mala o archivo manipulado:
    RespaldoError y no se devuelve nada parcial."""
    if not cripto_disponible():
        raise RespaldoError(
            'Falta la librería cryptography para abrir el respaldo.')
    try:
        sobre = json.loads(bytes(contenido).decode('utf-8'))
    except Exception:
        raise RespaldoError('Ese archivo no es un respaldo de MATEO.')
    if not isinstance(sobre, dict) or sobre.get('magia') != MAGIA \
            or sobre.get('version') != VERSION_FORMATO \
            or sobre.get('algoritmo') != 'AES-256-GCM':
        raise RespaldoError('Ese archivo no es un respaldo de MATEO '
                            'compatible.')
    try:
        sal = base64.b64decode(sobre['sal'], validate=True)
        nonce = base64.b64decode(sobre['nonce'], validate=True)
        cifrado = base64.b64decode(sobre['datos'], validate=True)
        iteraciones = int(sobre['iteraciones'])
    except Exception:
        raise RespaldoError('El respaldo está dañado.')
    if not (100_000 <= iteraciones <= 5_000_000) or len(sal) < 16 \
            or len(nonce) != 12:
        raise RespaldoError('El respaldo está dañado.')
    cabecera = {k: sobre[k] for k in
                ('magia', 'version', 'algoritmo', 'kdf',
                 'iteraciones', 'sal', 'nonce', 'creado_en')
                if k in sobre}
    cabecera_bytes = json.dumps(cabecera, ensure_ascii=False,
                                sort_keys=True).encode('utf-8')
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        claro = AESGCM(_clave(str(contrasena or ''), sal,
                              iteraciones)).decrypt(
            nonce, cifrado, cabecera_bytes)
    except InvalidTag:
        raise RespaldoError(
            'Contraseña incorrecta o archivo manipulado: no se '
            'restauró nada.')
    try:
        datos = json.loads(claro.decode('utf-8'))
    except Exception:
        raise RespaldoError('El respaldo está dañado por dentro.')
    if not isinstance(datos, dict):
        raise RespaldoError('El respaldo está dañado por dentro.')
    return datos


def recoger_datos(memoria, ajustes, recordatorios, rutinas):
    """Foto exportable. La clave API nunca viaja."""
    ajustes_limpios = dict(ajustes or {})
    ajustes_limpios.pop('api_key', None)
    return {
        'formato': VERSION_FORMATO,
        'memoria': memoria.exportar() if memoria else [],
        'ajustes': ajustes_limpios,
        'recordatorios': (recordatorios.exportar()
                          if recordatorios else []),
        'rutinas': rutinas.exportar() if rutinas else {},
    }


def aplicar_datos(datos, memoria, recordatorios, rutinas,
                  guardar_ajustes):
    """Aplica un respaldo ya descifrado y confirmado. Devuelve el
    resumen. `guardar_ajustes(dict)` debe sanear (save_settings)."""
    resumen = {}
    if memoria is not None:
        resumen['memoria'] = memoria.importar(datos.get('memoria'))
    if recordatorios is not None:
        resumen['recordatorios'] = recordatorios.importar(
            datos.get('recordatorios'))
    if rutinas is not None:
        resumen['rutinas'] = rutinas.importar(datos.get('rutinas'))
    ajustes = datos.get('ajustes')
    if isinstance(ajustes, dict) and guardar_ajustes is not None:
        ajustes = dict(ajustes)
        ajustes.pop('api_key', None)  # nunca se restaura una clave
        guardar_ajustes(ajustes)
        resumen['ajustes'] = True
    return resumen


def exportar_a_archivo(ruta, datos, contrasena):
    contenido = cifrar(datos, contrasena)
    ruta = Path(ruta)
    temporal = ruta.with_suffix(ruta.suffix + '.tmp')
    temporal.write_bytes(contenido)
    os.replace(temporal, ruta)
    return {'ruta': str(ruta), 'bytes': len(contenido)}


def leer_archivo(ruta, contrasena):
    return descifrar(Path(ruta).read_bytes(), contrasena)
