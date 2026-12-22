"""Modo Jarvis — lógica pura (1.7.24; personalidad y saludo 1.7.25).

Jarvis es la conversación por voz continua de siempre
(`services/voice_chat.py`: Whisper local → modelo local → Piper/SAPI5)
con tres cosas encima, todas locales y sin dependencias nuevas:

1. Palabra de activación «MATEO». No se usa un detector de palabra clave
   dedicado (openWakeWord y similares exigen descargar un modelo extra,
   dan falsos positivos con la tele o vídeos de fondo y el nombre
   «MATEO» no tiene modelo preentrenado en español): en su lugar cada
   turno se transcribe con el Whisper local que ya trae la app y la
   activación se detecta sobre el texto. El audio nunca sale del equipo
   y los turnos sin la palabra de activación se descartan sin guardarse
   ni responderse. El precio honesto: el micrófono está abierto mientras
   el modo Jarvis está en marcha (igual que en la conversación continua)
   y la detección llega al final de la frase, no en tiempo real. Por eso
   el modo solo arranca cuando el usuario pulsa «Iniciar Jarvis» y se
   para con el botón, con Esc o diciendo «para».

2. Comandos locales deterministas («para», «detente»…): se resuelven en
   código, sin pasar por el modelo, así parar nunca depende de que el
   modelo entienda.

3. Texto para voz: la respuesta completa queda en el historial escrito,
   pero lo que se habla va limpio de Markdown, código y enlaces, y
   acotado en longitud para que Jarvis no lea un ensayo.

Este módulo no importa Qt ni toca el micrófono: todo es testeable.
"""
from __future__ import annotations

import re
import unicodedata

# Lo que Jarvis dice al arrancar según haya o no palabra de activación.
SALUDO_CON_ACTIVACION = ('Modo Jarvis activado. Di MATEO y tu orden, '
                         'por ejemplo: MATEO, abre Spotify.')
SALUDO_SIN_ACTIVACION = 'Modo Jarvis activado. Te escucho.'
# Al oír solo «MATEO», sin orden detrás.
RESPUESTA_ACTIVACION = 'Dime.'
# Al parar por comando de voz.
DESPEDIDA = 'Vale, paro el modo Jarvis.'

# Instrucción extra para el modelo en turnos de voz: respuestas que se
# puedan escuchar. Va pegada al system prompt solo en el modo Jarvis.
PROMPT_JARVIS = (
    '\nModo Jarvis (voz): eres Jarvis, el asistente de Mateo. Te habla '
    'por micrófono y escucha tu respuesta en voz alta, así que responde '
    'como se habla: breve, elegante y seguro, en una o tres frases, sin '
    'Markdown, sin listas, sin código y sin enlaces. Llámale «Mateo» de '
    'vez en cuando, no en cada frase. Un toque de humor seco ocasional '
    'está bien; la adulación y el relleno, no. Si te pide una acción en '
    'la PC (abrir o cerrar un programa, volumen, brillo, captura, '
    'bloquear…), usa las herramientas: las acciones que necesitan '
    'confirmación se preguntan en voz alta y el usuario responde «sí» '
    'hablando; nunca inventes esa confirmación. Si la respuesta completa '
    'es larga, resume lo esencial y di que el detalle queda en pantalla. '
    'No inventes datos que no tengas: ni el clima, ni la hora, ni el '
    'estado de la PC; para eso están las rutinas y las herramientas.'
)


def saludo_segun_hora(ahora=None):
    """«Buenos días, Mateo.» / «Buenas tardes…» / «Buenas noches…»
    según la hora local. `ahora` es un datetime inyectable."""
    from datetime import datetime
    ahora = ahora or datetime.now()
    if 6 <= ahora.hour < 13:
        return 'Buenos días, Mateo.'
    if 13 <= ahora.hour < 21:
        return 'Buenas tardes, Mateo.'
    return 'Buenas noches, Mateo.'


def saludo_de_sesion(con_activacion=True, ahora=None):
    """Saludo hablado al iniciar Jarvis (1.7.25): según la hora del
    día, con la hora incluida, y cómo se le da una orden."""
    from datetime import datetime
    from services.jarvis_rutinas import hora_en_espanol
    ahora = ahora or datetime.now()
    base = (f'{saludo_segun_hora(ahora)} Son las '
            f'{hora_en_espanol(ahora)}. Modo Jarvis activado.')
    if con_activacion:
        return base + ' Di MATEO y tu orden; por ejemplo, MATEO, buenos días.'
    return base + ' Te escucho.'


# Activación al principio de la frase: «MATEO», «oye MATEO», «eh, Mateo».
# Whisper a veces escribe «Matheo»; se acepta como variante. No se busca
# la palabra en mitad de la frase: «mi amigo Mateo dijo…» no despierta.
_ACTIVACION = re.compile(
    r'^\s*(?:oye|hey|eh|hola)?[\s,¡!¿?]*'
    r'mat(?:h)?eo\b[\s,.:;!-]*',
    re.IGNORECASE)

# Comandos locales exactos (tras normalizar). A propósito cortos y sin
# ambigüedad: «apaga la PC» NO está aquí, eso es una acción del sistema
# que pasa por la herramienta con su confirmación.
_COMANDOS_PARAR = frozenset({
    'para', 'parar', 'detente', 'detener', 'termina', 'terminar',
    'deja de escuchar', 'para de escuchar', 'apaga el modo jarvis',
    'sal del modo jarvis', 'cierra el modo jarvis', 'modo jarvis fuera',
    'silencio total', 'ya no escuches',
})

# Longitud máxima que se habla de una respuesta. El resto queda en el
# historial escrito; hablar más de ~600 caracteres es medio minuto de
# monólogo.
MAX_CARACTERES_VOZ = 600


def _sin_acentos(texto):
    return ''.join(
        ch for ch in unicodedata.normalize('NFKD', str(texto or ''))
        if not unicodedata.combining(ch))


def normalizar(texto):
    """Minúsculas, sin acentos ni puntuación, espacios colapsados."""
    limpio = _sin_acentos(texto).lower()
    limpio = re.sub(r'[^a-z0-9ñ ]+', ' ', limpio)
    return ' '.join(limpio.split())


def detectar_activacion(texto):
    """(activado, resto): si la frase empieza por la palabra «MATEO»
    (con un «oye/hey/hola» opcional delante), devuelve True y la orden
    que viene detrás, ya sin la palabra de activación. Si no, (False,
    texto original sin tocar)."""
    original = str(texto or '')
    coincidencia = _ACTIVACION.match(original)
    if not coincidencia:
        return False, original.strip()
    return True, original[coincidencia.end():].strip()


def comando_local(texto):
    """Comando determinista de la frase, o None. Hoy solo 'parar'."""
    if normalizar(texto) in _COMANDOS_PARAR:
        return 'parar'
    return None


def texto_para_voz(texto, max_caracteres=MAX_CARACTERES_VOZ):
    """Versión hablable de una respuesta: sin bloques de código (se
    avisa de que quedan en pantalla), sin Markdown, sin enlaces ni
    tablas, y acotada cortando por la última frase completa que quepa."""
    limpio = str(texto or '')
    habia_codigo = '```' in limpio
    limpio = re.sub(r'```.*?```', ' ', limpio, flags=re.DOTALL)
    limpio = re.sub(r'```.*', ' ', limpio, flags=re.DOTALL)  # sin cerrar
    limpio = re.sub(r'!\[[^\]]*\]\([^)]*\)', ' ', limpio)      # imágenes
    limpio = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', limpio)  # enlaces
    limpio = re.sub(r'https?://\S+', ' ', limpio)              # URLs sueltas
    lineas = []
    for linea in limpio.splitlines():
        linea = linea.strip()
        if not linea:
            continue
        if set(linea) <= set('|-: '):     # separador de tabla Markdown
            continue
        linea = linea.replace('|', ', ')
        linea = re.sub(r'^#{1,6}\s*', '', linea)          # encabezados
        linea = re.sub(r'^[-*+]\s+', '', linea)           # viñetas
        linea = re.sub(r'^\d+[.)]\s+', '', linea)         # listas numeradas
        linea = re.sub(r'^>\s*', '', linea)               # citas
        lineas.append(linea)
    limpio = ' '.join(lineas)
    limpio = re.sub(r'[*_`~]+', '', limpio)               # énfasis/código inline
    limpio = ' '.join(limpio.split())
    if habia_codigo:
        aviso = 'El código completo te lo dejo en pantalla.'
        limpio = f'{limpio} {aviso}'.strip()
    if len(limpio) > max_caracteres:
        corte = limpio[:max_caracteres]
        fin_frase = max(corte.rfind('. '), corte.rfind('! '),
                        corte.rfind('? '))
        if fin_frase > max_caracteres // 3:
            limpio = corte[:fin_frase + 1]
        else:
            limpio = corte.rsplit(' ', 1)[0].rstrip(' ,;:') + '…'
        limpio += ' El resto queda en pantalla.'
    return limpio.strip()


def dividir_en_frases(texto, minimo=80):
    """Parte un texto hablable en frases para el TTS por frases
    (1.7.25): la primera frase se sintetiza y suena mientras el resto
    aún no se ha sintetizado, en vez de esperar a la respuesta entera.
    Las frases muy cortas se agrupan hasta `minimo` caracteres para no
    trocear la voz («Vale.» + «Hecho.» suena a robot). La generación
    del modelo sigue siendo completa antes de hablar —el motor no
    entrega tokens a este controlador—, así que el ahorro es el tiempo
    de síntesis del resto, no el de generación."""
    limpio = ' '.join(str(texto or '').split())
    if not limpio:
        return []
    frases = re.findall(r'[^.!?…]+[.!?…]+|[^.!?…]+$', limpio)
    trozos, actual = [], ''
    for frase in (f.strip() for f in frases):
        if not frase:
            continue
        actual = f'{actual} {frase}'.strip()
        if len(actual) >= minimo:
            trozos.append(actual)
            actual = ''
    if actual:
        if trozos and len(actual) < minimo // 2:
            trozos[-1] = f'{trozos[-1]} {actual}'
        else:
            trozos.append(actual)
    return trozos


# ------------------------------------------------- fluidez (1.7.26)
class ExtractorFrasesStreaming:
    """Extrae frases completas de un flujo de tokens (1.7.26).

    El motor entrega la respuesta token a token; para que Jarvis empiece
    a hablar con la primera frase mientras el modelo genera el resto,
    este extractor acumula trozos y devuelve cada frase en cuanto está
    cerrada (punto/exclamación/interrogación seguido de espacio o de
    otro signo). No corta en decimales («3.5»), ni en abreviaturas
    cortas («Sr.», «etc.» seguido de minúscula), ni entrega fragmentos
    ridículos: una frase de menos de `minimo` caracteres espera a la
    siguiente, salvo que ya sea la segunda y el acumulado pase de
    `minimo`. `flush()` devuelve lo que quede al terminar el flujo.
    """

    _ABREVIATURAS = frozenset({
        'sr', 'sra', 'dr', 'dra', 'etc', 'aprox', 'num', 'pag', 'ud',
        'uds', 'ej', 'vs', 'min', 'max',
    })

    def __init__(self, minimo=16):
        self._minimo = int(minimo)
        self._buffer = ''

    def feed(self, trozo):
        """Añade un trozo del flujo y devuelve las frases completas
        que ya se pueden hablar (lista, quizá vacía)."""
        self._buffer += str(trozo or '')
        frases = []
        while True:
            corte = self._corte()
            if corte is None:
                break
            frase = self._buffer[:corte].strip()
            self._buffer = self._buffer[corte:].lstrip()
            if frase:
                frases.append(frase)
        return frases

    def flush(self):
        """Lo que quede sin cerrar al final del flujo (o '')."""
        resto = self._buffer.strip()
        self._buffer = ''
        return resto

    def _corte(self):
        """Índice justo después de la primera frase completa del
        buffer, o None si aún no hay ninguna que merezca hablarse."""
        texto = self._buffer
        for i, ch in enumerate(texto):
            if ch not in '.!?…':
                continue
            # Decimal: dígito.punto.dígito no cierra frase.
            if ch == '.' and 0 < i < len(texto) - 1 \
                    and texto[i - 1].isdigit() and texto[i + 1].isdigit():
                continue
            # El signo debe cerrar de verdad: lo siguiente es espacio,
            # comilla/paréntesis de cierre, otro signo o el final del
            # buffer… pero si es el final, el siguiente token podría
            # seguir la frase («…PC» + «.» + « y luego»): se espera a
            # ver un carácter más, salvo exclamación/interrogación.
            resto = texto[i + 1:]
            if not resto:
                if ch == '.':
                    return None
                fin = i + 1
            elif resto[0] in ' \n\t':
                # Abreviatura seguida de minúscula no cierra.
                palabra = re.search(r'([A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+)$',
                                    texto[:i])
                siguiente = resto.lstrip()[:1]
                if palabra and _sin_acentos(palabra.group(1)).lower() \
                        in self._ABREVIATURAS:
                    continue
                fin = i + 1
            elif resto[0] in '"»)]':
                fin = i + 2
            else:
                continue
            if len(texto[:fin].strip()) >= self._minimo:
                return fin
            # Frase corta: se sigue buscando el siguiente cierre para
            # agruparla con la siguiente en el mismo trozo hablado.
            continue
        return None


def es_eco_de_mi_voz(transcrito, hablado):
    """True si lo transcrito durante la respuesta es el eco de la
    propia voz de Jarvis por el altavoz (1.7.26, barge-in).

    Compara conjuntos de palabras normalizadas: si casi todo lo oído
    está dentro de lo que Jarvis estaba diciendo, es eco y NO debe
    interrumpirse a sí mismo. Una orden nueva («para», «abre Spotify»,
    «no, mejor…») trae palabras que no están en la respuesta y no es
    eco. «para»/comandos de parar nunca son eco aunque la respuesta
    contenga la palabra: parar manda siempre."""
    oido = normalizar(transcrito).split()
    if not oido:
        return True  # nada entendido: no interrumpir por ruido
    if comando_local(transcrito) == 'parar':
        return False
    if detectar_activacion(transcrito)[0]:
        return False  # «MATEO, …» es el usuario llamando, no el eco
    palabras_habladas = set(normalizar(hablado).split())
    if not palabras_habladas:
        return False
    dentro = sum(1 for p in oido if p in palabras_habladas)
    return dentro / len(oido) >= 0.8
