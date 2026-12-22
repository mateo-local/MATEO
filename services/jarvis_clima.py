"""Clima para Jarvis — open-meteo, solo con permiso y ciudad (1.7.27).

Hasta la 1.7.25 Jarvis no decía el clima y lo decía claro: sin
ubicación guardada no se inventa el tiempo y sin red por defecto
tampoco se consulta (`services/jarvis_rutinas.py`). Este módulo es la
pieza que faltaba para cuando Mateo active las dos cosas en Ajustes —
clima encendido y ciudad guardada— y mantiene la misma regla de
honestidad:

  · Apagado o sin ciudad: no se toca la red y el mensaje lo dice.
  · Fallo de red, timeout o respuesta rara: None y un mensaje que lo
    dice. Nunca un número inventado ni un «hará sol» de relleno.
  · Ciudad desconocida sin coordenadas: None. No se geocodifica a
    ciegas ni se adivina dónde vive nadie; la ciudad configurable se
    pasa con coordenadas ({'nombre', 'latitud', 'longitud'}) o es una
    de las conocidas de `CIUDADES_CONOCIDAS`.

La fuente es open-meteo (https://open-meteo.com): gratis y sin clave
de API, que es lo que encaja con una app local sin cuentas. El
`fetcher` es inyectable —recibe (url, timeout) y devuelve el JSON ya
parseado como dict— para probar todo sin salir a internet; el de por
defecto usa `urllib` de la stdlib con timeout corto y tope de tamaño,
sin dependencias nuevas.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

URL_OPEN_METEO = 'https://api.open-meteo.com/v1/forecast'
TIMEOUT_SEGUNDOS = 5
MAX_RESPUESTA_BYTES = 256 * 1024
CIUDAD_DEFECTO = 'Aguascalientes'

# Coordenadas de ciudades conocidas (centro urbano, precisión de sobra
# para «qué tiempo hace»). La clave va normalizada en minúsculas sin
# acentos; el nombre bonito es el que se enseña.
CIUDADES_CONOCIDAS = {
    'aguascalientes': {'nombre': 'Aguascalientes',
                       'latitud': 21.8853, 'longitud': -102.2916},
    'ciudad de mexico': {'nombre': 'Ciudad de México',
                         'latitud': 19.4326, 'longitud': -99.1332},
    'guadalajara': {'nombre': 'Guadalajara',
                    'latitud': 20.6597, 'longitud': -103.3496},
    'monterrey': {'nombre': 'Monterrey',
                  'latitud': 25.6866, 'longitud': -100.3161},
}

# Códigos meteorológicos WMO que devuelve open-meteo, en español.
_CONDICIONES = {
    0: 'despejado', 1: 'casi despejado', 2: 'parcialmente nublado',
    3: 'nublado', 45: 'con niebla', 48: 'con niebla helada',
    51: 'con llovizna ligera', 53: 'con llovizna',
    55: 'con llovizna intensa', 56: 'con llovizna helada',
    57: 'con llovizna helada intensa', 61: 'con lluvia ligera',
    63: 'con lluvia', 65: 'con lluvia fuerte',
    66: 'con lluvia helada', 67: 'con lluvia helada fuerte',
    71: 'con nieve ligera', 73: 'con nieve', 75: 'con nieve fuerte',
    77: 'con granizo de nieve', 80: 'con chubascos ligeros',
    81: 'con chubascos', 82: 'con chubascos violentos',
    85: 'con chubascos de nieve', 86: 'con chubascos de nieve fuertes',
    95: 'con tormenta', 96: 'con tormenta y granizo',
    99: 'con tormenta y granizo fuerte',
}


def _clave_ciudad(nombre):
    import unicodedata
    limpio = unicodedata.normalize('NFKD', str(nombre or ''))
    limpio = ''.join(c for c in limpio if not unicodedata.combining(c))
    return ' '.join(limpio.lower().split())


def resolver_ciudad(ciudad):
    """{'nombre', 'latitud', 'longitud'} validado, o None.

    Acepta el nombre de una ciudad conocida («Aguascalientes», con o
    sin acentos/mayúsculas) o un dict configurable con coordenadas.
    Coordenadas fuera de rango o tipos raros: None, sin adivinar.
    """
    if isinstance(ciudad, dict):
        nombre = ' '.join(str(ciudad.get('nombre') or '').split())
        latitud = ciudad.get('latitud', ciudad.get('lat'))
        longitud = ciudad.get('longitud', ciudad.get('lon'))
        if not nombre or isinstance(latitud, bool) \
                or isinstance(longitud, bool) \
                or not isinstance(latitud, (int, float)) \
                or not isinstance(longitud, (int, float)) \
                or not -90 <= latitud <= 90 \
                or not -180 <= longitud <= 180:
            return None
        return {'nombre': nombre, 'latitud': float(latitud),
                'longitud': float(longitud)}
    if isinstance(ciudad, str) and ciudad.strip():
        conocida = CIUDADES_CONOCIDAS.get(_clave_ciudad(ciudad))
        return dict(conocida) if conocida else None
    return None


def _fetcher_urllib(url, timeout):
    """GET con timeout y tope de tamaño; devuelve el JSON parseado.
    Lanza en cualquier fallo: quien llama decide qué decir."""
    peticion = urllib.request.Request(
        url, headers={'User-Agent': 'MATEO/1.7.27 (clima local)'})
    with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
        cuerpo = respuesta.read(MAX_RESPUESTA_BYTES + 1)
    if len(cuerpo) > MAX_RESPUESTA_BYTES:
        raise ValueError('La respuesta de open-meteo es demasiado grande.')
    return json.loads(cuerpo.decode('utf-8'))


def _numero(valor):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


def obtener_clima(ciudad, habilitado, fetcher=None):
    """Clima actual de `ciudad`, o None si no se puede saber.

    None —sin tocar la red— si `habilitado` es falso, si no hay ciudad
    o si la ciudad no se resuelve a coordenadas. None también si la
    red falla o la respuesta no trae la forma esperada (validación
    completa antes de enseñar un solo número).

    Con datos: {'ciudad', 'temperatura', 'condicion', 'codigo',
    'minima', 'maxima', 'unidad', 'fuente'} en °C, con mínima/máxima
    del día. `fetcher(url, timeout) -> dict` inyectable para tests.
    """
    if not habilitado:
        return None
    destino = resolver_ciudad(ciudad)
    if destino is None:
        return None
    parametros = urllib.parse.urlencode({
        'latitude': destino['latitud'],
        'longitude': destino['longitud'],
        'current': 'temperature_2m,weather_code',
        'daily': 'temperature_2m_max,temperature_2m_min',
        'timezone': 'auto',
        'forecast_days': 1,
    })
    url = f'{URL_OPEN_METEO}?{parametros}'
    try:
        datos = (fetcher or _fetcher_urllib)(url, TIMEOUT_SEGUNDOS)
    except Exception:
        return None
    if not isinstance(datos, dict):
        return None
    actual = datos.get('current')
    diario = datos.get('daily')
    if not isinstance(actual, dict) or not isinstance(diario, dict):
        return None
    temperatura = _numero(actual.get('temperature_2m'))
    codigo = actual.get('weather_code')
    maximas = diario.get('temperature_2m_max')
    minimas = diario.get('temperature_2m_min')
    if temperatura is None or isinstance(codigo, bool) \
            or not isinstance(codigo, int) \
            or codigo not in _CONDICIONES \
            or not isinstance(maximas, list) or not maximas \
            or not isinstance(minimas, list) or not minimas:
        return None
    maxima = _numero(maximas[0])
    minima = _numero(minimas[0])
    if maxima is None or minima is None or minima > maxima:
        return None
    return {
        'ciudad': destino['nombre'],
        'temperatura': round(temperatura),
        'condicion': _CONDICIONES[codigo],
        'codigo': codigo,
        'minima': round(minima),
        'maxima': round(maxima),
        'unidad': '°C',
        'fuente': 'open-meteo',
    }


def mensaje_clima(clima=None, habilitado=True, ciudad=None):
    """Frase de Jarvis con el clima, o la explicación honesta de por
    qué no lo sabe. `clima` es lo que devolvió `obtener_clima` (o
    None); `habilitado`/`ciudad` son el ajuste, para distinguir
    «apagado» de «sin ciudad» de «falló la consulta»."""
    if isinstance(clima, dict) and clima.get('temperatura') is not None:
        return (f'En {clima["ciudad"]} hay {clima["temperatura"]} '
                f'{clima.get("unidad", "°C")}, {clima["condicion"]}; '
                f'hoy entre {clima["minima"]} y {clima["maxima"]} '
                f'{clima.get("unidad", "°C")}.')
    if not habilitado:
        return ('El clima está apagado, Mateo: no consulto internet '
                'para eso. Actívalo en Ajustes y te lo digo al momento.')
    destino = resolver_ciudad(ciudad)
    if destino is None:
        if ciudad:
            return (f'No tengo coordenadas para «{ciudad}», así que no '
                    'puedo consultar su clima sin inventarlo. Guarda '
                    'tu ciudad en Ajustes y lo vemos.')
        return ('No tengo tu ciudad guardada, Mateo, y sin ubicación '
                'no invento el clima. Guárdala en Ajustes y te lo '
                'digo cada mañana.')
    return (f'No pude consultar el clima de {destino["nombre"]} ahora '
            'mismo —sin conexión o el servicio no respondió— y no te '
            'invento un número. Pídemelo en un rato.')
