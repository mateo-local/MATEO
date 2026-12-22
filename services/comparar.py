"""Comparar dos modelos con la misma pregunta, en secuencia.

Por qué en secuencia y no en paralelo
--------------------------------------
MATEO carga UN modelo cada vez: `core/engine.py::LocalEngine.chat` llama a
`start(modelo)`, y `start` detiene el modelo anterior con `stop(force=True)`
antes de arrancar el nuevo. Dos servidores en paralelo duplicarían la RAM
(los modelos grandes rondan los 20 GB) y en 32 GB no caben dos a la vez. La
comparación es, por diseño honesto, secuencial: cargar A, responder, cargar
B, responder. Tarda el doble que una respuesta normal, y la interfaz lo dice
así. NO se inventa paralelismo aquí.

Por qué sin herramientas
-------------------------
La comparación es de redacción, no de herramientas: con tool calling, cada
modelo podría pedir herramientas distintas (buscar en documentos, leer
memoria…) y la diferencia entre las respuestas mediría qué herramientas
pidió cada uno, no cómo escribe cada uno. Por eso `comparar` llama a
`motor.chat(..., tools=None, toolbox=None)` siempre, y los tests lo
comprueban. El chat normal (`ui/webstudio.py::send`) sigue con herramientas.

Por qué sin historial
----------------------
Los mensajes son solo el prompt del usuario (`[{'role': 'user', ...}]`), sin
el hilo del chat: la comparación es de una pregunta suelta, no de la
conversación. Tampoco guarda nada en el historial: si el usuario quiere
guardar el resultado, que copie el texto (la interfaz ofrece «Copiar» por
lado). No se inventa persistencia nueva.

Modelo activo al terminar
--------------------------
Tras comparar, el motor deja cargado el modelo B (se cargó el último). El
puente (`ui/webstudio.py::compareModels`) guarda esa selección para que la
interfaz enseñe B como modelo actual; si B no llegó a arrancar (error o
parada antes del segundo lado), queda el modelo que sí quedó cargado.

El motor es inyectable: los tests usan un motor falso y nunca descargan ni
arrancan un modelo real.
"""
from __future__ import annotations

import threading
import time

from core.engine import EngineError

# Lados de la comparación, en el orden en que se ejecutan.
LADO_A = 'a'
LADO_B = 'b'


def validar(modelo_a, modelo_b, instalados, texto):
    """Valida una comparación antes de arrancar nada.

    Devuelve el mensaje de error en español, o None si todo está en orden:
    hay pregunta, los dos modelos son distintos y los dos están instalados.
    `instalados` es la lista de nombres que devuelve `LocalEngine.models()`.
    """
    texto = (texto or '').strip()
    modelo_a = (modelo_a or '').strip()
    modelo_b = (modelo_b or '').strip()
    if not texto:
        return 'Escribe una pregunta para comparar.'
    if not modelo_a or not modelo_b:
        return 'Elige dos modelos para comparar.'
    if modelo_a == modelo_b:
        return 'Elige dos modelos distintos para comparar.'
    instalados = list(instalados or [])
    if modelo_a not in instalados:
        return (f'El modelo «{modelo_a}» no está instalado. '
                'Instálalo desde la pestaña Modelos.')
    if modelo_b not in instalados:
        return (f'El modelo «{modelo_b}» no está instalado. '
                'Instálalo desde la pestaña Modelos.')
    return None


def comparar(motor, modelo_a, modelo_b, mensajes, options=None, stop=None,
             on_chunk=None):
    """Compara dos modelos con los mismos `mensajes`, en secuencia.

    `motor` es un `LocalEngine` (o un falso con su misma firma `chat`).
    `mensajes` es solo el prompt del usuario, sin historial de chat (ver el
    docstring del módulo). `options` son las opciones de muestreo (las mismas
    que usa el chat normal). `stop` es un `threading.Event`: si se pide
    detener entre lados, el segundo no arranca. `on_chunk(lado, texto)` emite
    el streaming por lado (`'a'` o `'b'`).

    Devuelve `{'a': {...}, 'b': {...}}`, con cada lado como
    `{'modelo', 'texto', 'segundos', 'error'}` (`error` es None cuando el
    lado respondió bien). Si un lado falla con `EngineError`, su error queda
    guardado y se SIGUE con el otro lado en vez de abortar: una comparación
    a medias con un lado visible vale más que ninguna. El texto parcial que
    llegó por streaming antes del fallo se conserva en ese lado.
    """
    modelo_a = (modelo_a or '').strip()
    modelo_b = (modelo_b or '').strip()
    if modelo_a == modelo_b:
        raise ValueError('Elige dos modelos distintos para comparar.')
    mensajes = list(mensajes or [])
    if not any(isinstance(m, dict) and str(m.get('content') or '').strip()
               for m in mensajes):
        raise ValueError('Escribe una pregunta para comparar.')
    if stop is None:
        stop = threading.Event()
    options = dict(options or {})

    resultado = {}
    for lado, modelo in ((LADO_A, modelo_a), (LADO_B, modelo_b)):
        # Parada entre lados (o antes de empezar): el segundo modelo no se
        # carga. El lado que ya respondió conserva su texto.
        if stop.is_set():
            if lado == LADO_A:
                error = 'Comparación detenida antes de empezar.'
            else:
                error = 'Comparación detenida antes de cargar el segundo modelo.'
            resultado[lado] = {'modelo': modelo, 'texto': '', 'segundos': 0.0,
                               'error': error}
            continue
        parcial = []

        def _emitir(trozo, _lado=lado, _parcial=parcial):
            _parcial.append(trozo)
            if on_chunk is not None:
                on_chunk(_lado, trozo)

        inicio = time.monotonic()
        try:
            # Sin herramientas: la comparación es de redacción (ver el
            # docstring del módulo). Se pasan explícitas para que ningún
            # motor las active por defecto.
            texto = motor.chat(modelo, mensajes, options, stop, _emitir,
                               tools=None, toolbox=None)
            resultado[lado] = {'modelo': modelo, 'texto': texto or '',
                               'segundos': round(time.monotonic() - inicio, 1),
                               'error': None}
        except EngineError as exc:
            resultado[lado] = {'modelo': modelo,
                               'texto': ''.join(parcial),
                               'segundos': round(time.monotonic() - inicio, 1),
                               'error': str(exc)}
    return resultado
