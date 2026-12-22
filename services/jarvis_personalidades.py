"""Personalidades de Jarvis — tono intercambiable, seguridad intacta
(1.7.29).

Hasta 1.7.25 Jarvis tenía una sola voz: elegante y segura
(`services/jarvis.PROMPT_JARVIS`). Esto añade dos tonos más sin tocar
nada de lo que Jarvis puede o no puede hacer:

· ``jarvis``  — el de siempre: elegante, breve, humor seco.
· ``friday``  — relajada y cercana, como una compa de confianza que
  resuelve sin ceremonia.
· ``compa``   — sinaloense, slang norteño como habla Mateo: «qué
  onda, compa», «arre», «fierro», sin pasarse a caricatura.

Regla de la casa, igual en las tres: la personalidad es SOLO tono.
`prompt_personalidad()` lo dice explícito en la instrucción al
modelo —las confirmaciones de seguridad se mantienen siempre, nunca
se saltan ni se inventan por sonar más compa— y el cambio de
personalidad se detecta en código (`detectar_cambio_personalidad`),
determinista como el resto de Jarvis, no a criterio del modelo.

La detección es conservadora a propósito: exige una orden de cambio
(«ponte en modo compa», «modo friday», «vuelve a ser jarvis», «habla
como compa») y nada más en la frase salvo un «por favor». «Mi compa
Juan viene hoy» o «habla con mi compa» NO cambian nada: nombrar a un
compa no es pedir el modo compa.
"""
from __future__ import annotations

import re
from datetime import datetime

from services.jarvis import normalizar

CLAVE_DEFECTO = 'jarvis'

PERSONALIDADES = {
    'jarvis': {
        'nombre': 'Jarvis',
        'descripcion': 'Elegante y seguro, el de siempre.',
        'estilo': ('elegante, breve y seguro, con un toque de humor '
                   'seco ocasional; nada de adulación ni relleno'),
    },
    'friday': {
        'nombre': 'Friday',
        'descripcion': 'Relajada y cercana, sin ceremonia.',
        'estilo': ('relajado y cercano, como una amiga de confianza '
                   'que resuelve rápido y sin ceremonia; tutea, '
                   'suena natural y nada robótica'),
    },
    'compa': {
        'nombre': 'Compa',
        'descripcion': 'Sinaloense, slang norteño como Mateo.',
        'estilo': ('sinaloense y norteño, como un compa de Mateo: '
                   '«qué onda, compa», «arre», «fierro», «órale», '
                   '«no hay falla»; slang con medida, sin '
                   'caricatura y sin groserías gratuitas'),
    },
}

# Alias aceptados al guardar/leer la configuración. Lo desconocido cae
# a la clave por defecto: una config corrupta no deja a Jarvis mudo
# ni con una personalidad inventada.
_ALIAS = {
    'jarvis': 'jarvis',
    'friday': 'friday',
    'viernes': 'friday',
    'compa': 'compa',
    'sinaloense': 'compa',
    'norteno': 'compa',
    'norteño': 'compa',
}

# Frase que va en TODOS los prompts de personalidad. Es el candado:
# cambiar el tono nunca cambia las reglas.
_REGLA_SEGURIDAD = (
    'La personalidad es solo el tono: las confirmaciones de '
    'seguridad se mantienen siempre, igual que en cualquier otro '
    'modo. Nunca saltes una confirmación, nunca la inventes y nunca '
    'des por hecho un «sí» que Mateo no haya dicho, por muy compa '
    'que suene la conversación.'
)


def personalidad_valida(clave):
    """Clave segura de personalidad: la pedida si existe (o un alias
    conocido) y ``jarvis`` en cualquier otro caso (None, vacío,
    texto raro, tipos que no son str)."""
    if not isinstance(clave, str):
        return CLAVE_DEFECTO
    return _ALIAS.get(normalizar(clave), CLAVE_DEFECTO)


def prompt_personalidad(clave):
    """Instrucción de tono para pegar al system prompt en turnos de
    voz. Breve y hablable, como `PROMPT_JARVIS`, y con la regla de
    seguridad explícita en las tres personalidades."""
    clave = personalidad_valida(clave)
    datos = PERSONALIDADES[clave]
    return (
        f'\nPersonalidad activa: {datos["nombre"]}. Habla con un '
        f'tono {datos["estilo"]}. Responde como se habla: breve, en '
        'una o tres frases, sin Markdown, sin listas, sin código y '
        'sin enlaces. Llámale «Mateo» de vez en cuando, no en cada '
        f'frase. {_REGLA_SEGURIDAD} No inventes datos que no '
        'tengas: ni el clima, ni la hora, ni el estado de la PC; '
        'para eso están las rutinas y las herramientas.'
    )


def saludo_personalidad(clave, ahora=None):
    """Saludo hablado según la hora local y la personalidad activa.
    `ahora` es un datetime inyectable, como en
    `jarvis.saludo_segun_hora` (mismos cortes: 6-13, 13-21, resto)."""
    clave = personalidad_valida(clave)
    ahora = ahora or datetime.now()
    if 6 <= ahora.hour < 13:
        momento = 'dias'
    elif 13 <= ahora.hour < 21:
        momento = 'tardes'
    else:
        momento = 'noches'
    saludos = {
        'jarvis': {
            'dias': 'Buenos días, Mateo.',
            'tardes': 'Buenas tardes, Mateo.',
            'noches': 'Buenas noches, Mateo.',
        },
        'friday': {
            'dias': 'Buenos días, Mateo. ¿Qué traemos hoy?',
            'tardes': 'Buenas tardes, Mateo. ¿En qué andamos?',
            'noches': 'Buenas noches, Mateo. ¿Qué se ofrece?',
        },
        'compa': {
            'dias': 'Qué onda, compa, buenos días. ¿Qué traemos hoy?',
            'tardes': 'Qué onda, compa, buenas tardes. ¿En qué '
                      'andamos?',
            'noches': 'Qué onda, compa, buenas noches. ¿Qué se '
                      'ofrece?',
        },
    }
    return saludos[clave][momento]


# Orden de cambio de personalidad, sobre el texto normalizado y
# anclada a la frase entera (salvo «por favor»/«porfa» al final y un
# «oye/mateo» al principio, que ya quitó la activación o no). Anclar
# es lo que evita falsos positivos: «habla como compa» casa, «habla
# como mi compa Juan» no, porque sobra frase detrás.
_NOMBRES = r'(jarvis|friday|compa)'
_CAMBIO = re.compile(
    r'^(?:oye\s+|hey\s+|hola\s+)?(?:mateo\s+)?'
    r'(?:'
    # «ponte en modo compa», «pon el modo friday», «activa modo jarvis»
    r'(?:ponte|pon|ponme|activa|activame|cambia|cambiate|pasa|pasate)'
    r'(?:\s+(?:en|a|al|el|la|como))?\s+(?:modo\s+)?' + _NOMBRES +
    # «modo friday» a secas
    r'|modo\s+' + _NOMBRES +
    # «vuelve a ser jarvis», «regresa a ser friday», «se compa» no:
    # «sé» normalizado es «se» y casa con demasiadas frases.
    r'|(?:vuelve|regresa|vuelvete)\s+a\s+ser\s+' + _NOMBRES +
    # «habla como compa», «háblame como friday», «actúa como jarvis»
    r'|(?:habla|hablame|actua|comportate|responde)'
    r'\s+(?:como\s+|en\s+modo\s+)' + _NOMBRES +
    # «quiero que seas compa», «quiero que hables como friday»
    r'|quiero\s+que\s+(?:seas|hables\s+como|actues\s+como)\s+'
    + _NOMBRES +
    # «cambia tu personalidad a compa», «personalidad friday»
    r'|(?:cambia\s+(?:tu\s+)?personalidad\s+(?:a|en)\s+|'
    r'personalidad\s+)' + _NOMBRES +
    r')'
    r'(?:\s+(?:por\s+favor|porfa|ya|gracias))?$'
)


def detectar_cambio_personalidad(texto):
    """Clave de la personalidad pedida, o None si la frase no es una
    orden de cambio. Determinista y sin falsos positivos con
    menciones («mi compa Juan», «el modo avión», «habla con
    Friday»): solo casa la orden completa."""
    norm = normalizar(texto)
    if not norm:
        return None
    coincidencia = _CAMBIO.match(norm)
    if not coincidencia:
        return None
    for grupo in coincidencia.groups():
        if grupo:
            return grupo
    return None
