import { useCallback, useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Message } from './Message.jsx';
import { Welcome } from './Welcome.jsx';
import { Composer } from './Composer.jsx';
// [1.5.0 voz]
import { MicButton } from './MicButton.jsx';
// [1.5.0 vision]
import { ImageAttach } from './ImageAttach.jsx';
// [/1.5.0 vision]
import { bridge, esDemo, on } from '../lib/bridge.js';
import { Markdown } from '../lib/markdown.jsx';
import { Button } from './ui.jsx';
import { acciones, getSnapshot, useStore } from '../lib/store.js';
// [1.5.0 exportar] Menú de exportación a PDF / Word / Excel del chat actual.
import { ExportMenu } from './ExportMenu.jsx';
// [/1.5.0 exportar]

/**
 * Pantalla de chat.
 *
 * El texto que llega por streaming vive aquí y no en la store global: cambia
 * decenas de veces por segundo y solo lo necesita la burbuja en curso. Si
 * pasara por el estado compartido, cada token re-renderizaría la barra lateral,
 * la cabecera y el catálogo entero.
 */
export function Chat({ data, ocupado, setOcupado }) {
  const { editando, borrador, textoPendiente } = useStore();
  const [streaming, setStreaming] = useState('');
  const [pendientes, setPendientes] = useState([]);
  // [1.7.3 comparar] Comparar dos modelos con la misma pregunta, en
  // secuencia (ver `services/comparar.py`): el interruptor cambia el envío
  // a `bridge.compareModels` y el resultado vive en `comparacion`, lado a
  // lado, SIN guardarse en el historial del chat (es una pregunta suelta;
  // si se quiere guardar, se copia el texto con «Copiar» por lado).
  // Cada lado es {modelo, texto, segundos, error}; `terminado` marca que
  // ya llegó `compareFinished` (o un `failed` que congeló lo parcial).
  const [modoComparar, setModoComparar] = useState(false);
  const [modeloA, setModeloA] = useState('');
  const [modeloB, setModeloB] = useState('');
  const [comparacion, setComparacion] = useState(null);
  // Ref espejo de `comparacion`: el manejador de `failed` lo lee para
  // congelar una comparación en curso sin depender de un cierre obsoleto.
  const comparacionRef = useRef(null);
  useEffect(() => { comparacionRef.current = comparacion; }, [comparacion]);
  // Cuántos mensajes se pintan. Medido: con 300 mensajes el hilo llegaba a
  // 10.801 nodos y el montaje pasaba de 191 a 308 ms, porque React tiene que
  // crearlos todos. Nadie lee 300 mensajes de golpe: se muestran los últimos y
  // el resto se pide.
  const [tope, setTope] = useState(40);
  // Ref espejo de `pendientes`: el manejador de `failed` lo lee para
  // convertir el mensaje en borrador sin depender de un cierre obsoleto.
  const pendientesRef = useRef([]);
  useEffect(() => { pendientesRef.current = pendientes; }, [pendientes]);
  const hilo = useRef(null);
  const seguir = useRef(true);

  const mensajes = data?.messages || [];
  const desde = Math.max(0, mensajes.length - tope);
  const visibles = mensajes.slice(desde);
  // Sin modelo local no hay a quién preguntar: `currentModel` es
  // 'Sin modelos' cuando `models` viene vacío del backend.
  const sinModelo = !data?.models?.length || data?.currentModel === 'Sin modelos';
  // [fix151b E] Hay imagen adjunta: el backend distingue el error de visión
  // («falta el modelo MATEO Visión Qwen2-VL 7B») del de falta de modelo de
  // texto, y su guarda de visión va primero en `send()` — pero solo si la
  // llamada llega. Sin imágenes se mantiene el borrador genérico.
  const ES_IMAGEN = /\.(png|jpe?g|webp|gif|bmp)$/i;
  const hayImagenes = (data?.attachments || []).some(a => ES_IMAGEN.test(a.name || ''));
  // Modelo de visión listo (modelo + mmproj instalados). Sin él, el backend
  // rechaza cualquier envío con imágenes con el error de visión.
  const visionLista = Boolean(data?.vision?.ready);
  const hayBorrador = Boolean(borrador && borrador.chatId === data?.currentChat);
  const hayConversacion = mensajes.length > 0 || pendientes.length > 0 || hayBorrador;

  // [1.7.3 comparar] Modelos instalados para los dos selectores. La
  // etiqueta es la del catálogo cuando se conoce (`target` sin `.gguf` es
  // el nombre del archivo instalado), si no el nombre oficial del GGUF y
  // si no el nombre del archivo. Con menos de 2 instalados el modo no deja
  // enviar (ver `enviar`).
  const modelos = data?.models || [];
  const puedeComparar = modelos.length >= 2;
  const etiquetaModelo = nombre => {
    const delCatalogo = (data?.catalog || []).find(c => (c.target || '').replace(/\.gguf$/, '') === nombre);
    if (delCatalogo?.label) return delCatalogo.label;
    const detalle = (data?.modelDetails || []).find(m => m.name === nombre);
    if (detalle?.official_name) return detalle.official_name;
    return nombre;
  };
  // Por defecto se comparan los dos primeros instalados; la elección del
  // usuario se respeta mientras siga instalada y sea distinta en cada lado.
  useEffect(() => {
    if (modelos.length < 2) return;
    if (!modelos.includes(modeloA)) setModeloA(modelos[0]);
    const aEfectivo = modelos.includes(modeloA) ? modeloA : modelos[0];
    if (!modelos.includes(modeloB) || modeloB === aEfectivo) {
      setModeloB(modelos.find(m => m !== aEfectivo) || modelos[1]);
    }
  }, [modelos, modeloA, modeloB]);

  /* --------------------------------------------------------------- streaming */
  useEffect(() => {
    const quitarToken = on('token', trozo => {
      setStreaming(previo => previo + trozo);
    });
    const quitarReset = on('streamReset', () => setStreaming(''));
    const quitarFin = on('finished', () => {
      setStreaming('');
      setPendientes([]);
      setOcupado(false);
    });
    const quitarFallo = on('failed', texto => {
      setStreaming('');
      setOcupado(false);
      const prev = pendientesRef.current;
      setPendientes([]);
      // [1.7.3 comparar] Si falló una comparación en curso, se congela
      // con lo que llegó (el error ya sale como toast): no se borra el
      // lado que sí respondió.
      if (comparacionRef.current && !comparacionRef.current.terminado) {
        setComparacion(previo => (previo ? { ...previo, terminado: true } : previo));
      }
      // El backend descarta el mensaje cuando no hay modelo (BD: 0 mensajes).
      // En vez de perder lo escrito, queda como borrador visible en el hilo.
      if (prev.length && typeof texto === 'string' && texto.startsWith('Instala primero un modelo')) {
        acciones.setBorrador({ chatId: getSnapshot().data?.currentChat, content: prev[prev.length - 1].content });
      }
    });
    // [1.7.3 comparar] Streaming por lado y resultado final de la
    // comparación (ver `bridge.js`: `compareToken`/`compareFinished`).
    // El `finished` del chat normal no toca estos paneles.
    const quitarCompareToken = on('compareToken', ({ lado, texto }) => {
      setComparacion(previo => {
        if (!previo || !previo[lado]) return previo;
        return { ...previo, [lado]: { ...previo[lado], texto: previo[lado].texto + texto } };
      });
    });
    const quitarCompareFin = on('compareFinished', resultado => {
      setComparacion(previo => {
        const base = previo || {
          pregunta: '',
          a: { modelo: resultado.a?.modelo || '', texto: '', segundos: null, error: null },
          b: { modelo: resultado.b?.modelo || '', texto: '', segundos: null, error: null },
        };
        return {
          ...base,
          a: { ...base.a, ...(resultado.a || {}) },
          b: { ...base.b, ...(resultado.b || {}) },
          terminado: true,
        };
      });
      setOcupado(false);
    });
    return () => { quitarToken(); quitarReset(); quitarFin(); quitarFallo(); quitarCompareToken(); quitarCompareFin(); };
  }, [setOcupado]);

  // Cuando el estado real ya contiene lo que habíamos pintado de forma
  // optimista, se descarta la copia local para no duplicar burbujas.
  useEffect(() => {
    if (!pendientes.length) return;
    const ultimoLocal = pendientes[pendientes.length - 1];
    const ultimoReal = mensajes[mensajes.length - 1];
    if (ultimoReal && ultimoReal.role === ultimoLocal.role && ultimoReal.content === ultimoLocal.content) {
      setPendientes([]);
    }
  }, [mensajes, pendientes]);

  /* -------------------------------------------------------------- autoscroll */
  const alFondo = useCallback((suave = false) => {
    const el = hilo.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: suave ? 'smooth' : 'auto' });
  }, []);

  // Solo se sigue el hilo si el usuario ya estaba abajo. Si subió a leer, no
  // se le mueve la vista: es la diferencia entre «cómodo» y «desesperante».
  useEffect(() => {
    const el = hilo.current;
    if (!el) return;
    const cerca = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
    seguir.current = cerca;
  }, [streaming]);

  useEffect(() => {
    if (seguir.current) alFondo();
  }, [mensajes.length, pendientes.length, streaming, hayBorrador, alFondo]);

  // [1.7.51] La bienvenida empieza arriba: hero y píldoras visibles,
  // Herramientas y Memoria debajo con scroll. Antes se abría al fondo
  // y el titular quedaba cortado fuera de pantalla.
  useEffect(() => {
    if (!hayConversacion) hilo.current?.scrollTo({ top: 0, behavior: 'auto' });
  }, [hayConversacion]);

  /* ------------------------------------------------------------------ acciones */
  function enviar(texto) {
    // Sin modelo no hay a quién preguntar: no se llama al backend (que
    // descartaba el mensaje) y el texto queda como borrador visible en el
    // hilo, con el aviso de que no se envió ni se guardó en BD.
    // [fix151b E] EXCEPTO con imágenes adjuntas: ahí NO se intercepta con
    // el borrador genérico, porque el error que toca es el de visión del
    // backend («No se puede enviar la imagen: falta el modelo…»), que llega
    // por `failed` y se enseña como toast. Decisión: dejar pasar la llamada
    // en vez de duplicar el mensaje de visión en el frontend, porque el
    // backend ya distingue los dos casos (modelo instalado sin mmproj vs.
    // modelo ausente) y conserva los adjuntos para reenviar tras instalar.
    // [1.7.3 comparar] EXCEPTO en modo Comparar: ahí no hay borrador que
    // guardar (la comparación no guarda en el historial) y el aviso que
    // toca es el del propio modo («Necesitas dos modelos instalados»),
    // que pone la rama de comparar de abajo.
    if (sinModelo && !hayImagenes && !modoComparar) {
      acciones.setEditando(null); // si se estaba reescribiendo, se sale del modo edición
      acciones.setBorrador({ chatId: data?.currentChat, content: texto });
      acciones.toast('Instala primero un modelo local desde la pestaña Modelos. Tu mensaje quedó guardado como borrador en este chat.', 'error');
      // true: el texto ya queda preservado en el borrador, el compositor
      // se limpia como antes (no como en el rechazo de visión, donde no
      // hay borrador y el texto debe quedarse en el compositor).
      return true;
    }
    if (editando !== null) {
      if (!texto.trim()) return false; // reescribir a vacío no tiene sentido
      const indice = editando;
      acciones.setEditando(null);
      setOcupado(true);
      setStreaming('');
      setPendientes([]);
      bridge.editMessage(indice, texto, data?.currentModel);
      return true;
    }
    // [1.7.3 comparar] En modo Comparar el envío NO va al chat normal:
    // llama a `bridge.compareModels` y el resultado se enseña en los dos
    // paneles, sin guardar nada en el historial. La edición de un mensaje
    // (rama de arriba) no compara: reescribir es continuar el hilo.
    if (modoComparar) {
      if (!texto.trim()) return false;
      if (!puedeComparar) {
        acciones.toast('Necesitas dos modelos instalados para comparar. Instala otro modelo en la pestaña Modelos.', 'error');
        return false;
      }
      if (modeloA === modeloB) {
        acciones.toast('Elige dos modelos distintos para comparar.', 'error');
        return false;
      }
      setOcupado(true);
      seguir.current = true;
      setComparacion({
        pregunta: texto.trim(),
        a: { modelo: modeloA, texto: '', segundos: null, error: null },
        b: { modelo: modeloB, texto: '', segundos: null, error: null },
        terminado: false,
      });
      bridge.compareModels(modeloA, modeloB, texto.trim());
      return true;
    }
    // [fix151b E] Rechazo de visión seguro: con imágenes y sin modelo de
    // visión (fuera de demo, donde no hay backend real que rechace), el
    // backend va a emitir el error de visión. La llamada se hace igual
    // para que ese error salga, pero se devuelve false para que el
    // compositor conserve el texto: la imagen sigue adjunta y el usuario
    // puede instalar el modelo y reenviar sin reescribir la pregunta.
    const rechazoVision = hayImagenes && !visionLista && !esDemo();
    setOcupado(true);
    setStreaming('');
    // Solo-imagen: el backend guarda «Describe esta imagen» como mensaje
    // del usuario, así que el pendiente optimista enseña ese mismo texto
    // (si no, quedaría una burbuja vacía y no casaría con el mensaje real).
    setPendientes([{ role: 'user', content: texto.trim() || (hayImagenes ? 'Describe esta imagen' : texto) }]);
    seguir.current = true;
    bridge.send(texto, data?.currentModel);
    return !rechazoVision;
  }

  function enviarBorrador() {
    if (!borrador) return;
    const texto = borrador.content;
    acciones.limpiarBorrador();
    enviar(texto);
  }

  function detener() {
    bridge.stop();
    setOcupado(false);
  }

  function editar(indice) {
    acciones.setEditando(indice);
  }

  function copiar(texto) {
    navigator.clipboard?.writeText(texto).then(
      () => acciones.toast('Copiado al portapapeles', 'ok'),
      () => acciones.toast('No se pudo copiar', 'error'),
    );
  }

  const textoEditando = editando !== null ? mensajes[editando]?.content : undefined;

  return (
    <div className="chat">
      <div
        className="thread"
        ref={hilo}
        onScroll={() => {
          const el = hilo.current;
          if (!el) return;
          seguir.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
        }}
      >
        <div className="thread-inner">
          {!hayConversacion ? (
            <Welcome />
          ) : (
            <>
              {desde > 0 && (
                <div style={{ display: 'grid', placeItems: 'center', padding: '6px 0 2px' }}>
                  <button
                    className="chip"
                    onClick={() => setTope(t => t + 40)}
                    title="Cargar los mensajes anteriores de esta conversación"
                  >
                    Mostrar 40 anteriores · {desde} ocultos
                  </button>
                </div>
              )}

              {visibles.map((m, i) => (
                <Message
                  key={`${desde + i}-${m.role}`}
                  mensaje={m}
                  indice={desde + i}
                  onEditar={editar}
                  onCopiar={copiar}
                  onRegenerar={desde + i === mensajes.length - 1 ? () => {
                    setOcupado(true);
                    setStreaming('');
                    bridge.regenerate(data?.currentModel);
                  } : null}
                  onHablar={texto => bridge.speak(texto)}
                />
              ))}

              {pendientes.map((m, i) => (
                <Message
                  key={`p-${i}`}
                  mensaje={m}
                  indice={mensajes.length + i}
                  onEditar={null}
                  onCopiar={copiar}
                  onRegenerar={null}
                  onHablar={null}
                />
              ))}

              {/* Borrador: mensaje que no se envió porque no hay modelo.
                  No está en BD; vive en la sesión hasta enviarse o descartarse. */}
              {hayBorrador && (
                <div
                  style={{
                    border: '1px dashed rgba(251, 191, 36, .55)',
                    borderRadius: 'var(--r-md)',
                    padding: '12px 14px',
                    marginTop: 10,
                    background: 'rgba(251, 191, 36, .06)',
                  }}
                >
                  <div className="inline" style={{ justifyContent: 'space-between', marginBottom: 6 }}>
                    <b style={{ fontSize: 12, color: 'var(--warn)' }}>Borrador · no enviado</b>
                    <span style={{ fontSize: 12, color: 'var(--muted)' }}>Sin modelo local instalado</span>
                  </div>
                  <Markdown texto={borrador.content} />
                  <div className="inline" style={{ gap: 8, marginTop: 10 }}>
                    {sinModelo ? (
                      <Button variant="primary" size="sm" onClick={() => acciones.setPage('models')}>Ir a Modelos</Button>
                    ) : (
                      <Button variant="primary" size="sm" onClick={enviarBorrador}>Enviar ahora</Button>
                    )}
                    <Button variant="ghost" size="sm" onClick={() => acciones.limpiarBorrador()}>Descartar</Button>
                  </div>
                </div>
              )}

              <AnimatePresence>
                {(streaming || (ocupado && !streaming)) && (
                  <motion.div
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: .25 }}
                  >
                    <Message
                      mensaje={{ role: 'assistant', content: streaming }}
                      indice={-1}
                      streaming={Boolean(streaming)}
                      onEditar={null}
                      onCopiar={copiar}
                      onRegenerar={null}
                      onHablar={null}
                    />
                  </motion.div>
                )}
              </AnimatePresence>
            </>
          )}
        </div>
      </div>

      {/* [1.5.0 exportar] Botones para exportar el chat a PDF, Word o Excel. */}
      {hayConversacion && (
        <div className="chat-columna" style={{ display: 'flex', justifyContent: 'flex-end', paddingTop: 6 }}>
          <ExportMenu chatId={data?.currentChat} deshabilitado={ocupado} />
        </div>
      )}
      {/* [/1.5.0 exportar] */}
      {/* [1.7.3 comparar] Interruptor del modo Comparar, junto al
          Composer: dos selectores con los modelos instalados (con su
          etiqueta) y el aviso honesto de que la comparación corre en
          secuencia y tarda el doble. Con menos de 2 instalados el modo
          enseña qué falta y no deja enviar. */}
      <div className="chat-columna">
        <div className="inline" style={{ gap: 8, flexWrap: 'wrap', padding: '6px 0' }}>
          <label className="inline" style={{ gap: 6, fontSize: 13, cursor: ocupado ? 'default' : 'pointer' }}>
            <input
              type="checkbox"
              checked={modoComparar}
              onChange={e => setModoComparar(e.target.checked)}
              disabled={ocupado}
              aria-label="Comparar dos modelos"
            />
            Comparar dos modelos
          </label>
          {modoComparar && puedeComparar && (
            <>
              <select
                value={modeloA}
                onChange={e => setModeloA(e.target.value)}
                disabled={ocupado}
                aria-label="Primer modelo a comparar"
                className="field"
                style={{ maxWidth: 220 }}
              >
                {modelos.map(m => <option key={m} value={m}>{etiquetaModelo(m)}</option>)}
              </select>
              <span style={{ color: 'var(--muted)', fontSize: 13 }}>contra</span>
              <select
                value={modeloB}
                onChange={e => setModeloB(e.target.value)}
                disabled={ocupado}
                aria-label="Segundo modelo a comparar"
                className="field"
                style={{ maxWidth: 220 }}
              >
                {modelos.map(m => <option key={m} value={m}>{etiquetaModelo(m)}</option>)}
              </select>
            </>
          )}
          {modoComparar && !puedeComparar && (
            <span style={{ fontSize: 13, color: 'var(--muted)' }}>
              Necesitas dos modelos instalados para comparar.{' '}
              <button className="chip" onClick={() => acciones.setPage('models')}>Ir a Modelos</button>
            </span>
          )}
        </div>
        {modoComparar && (
          <p style={{ margin: '0 0 6px', fontSize: 12, color: 'var(--muted)' }}>
            La comparación corre en secuencia: primero un modelo y luego el otro, así que tarda el doble. Necesitas dos modelos instalados.
          </p>
        )}
      </div>
      {/* [1.7.3 comparar] Resultados lado a lado, con el nombre del modelo,
          el texto en streaming (Markdown como los mensajes normales) y, al
          terminar, los segundos de cada lado. No se guarda en el historial:
          es una pregunta suelta; cada panel tiene su «Copiar». */}
      {comparacion && (
        <div style={{ padding: '0 12px 8px' }}>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
            {['a', 'b'].map(lado => {
              const panel = comparacion[lado];
              return (
                <div key={lado} className="glass" style={{ padding: '10px 12px', borderRadius: 'var(--r-md)', minWidth: 0 }}>
                  <div className="inline" style={{ justifyContent: 'space-between', gap: 8, marginBottom: 6 }}>
                    <b style={{ fontSize: 12, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={panel.modelo}>{etiquetaModelo(panel.modelo)}</b>
                    <button className="btn btn-ghost btn-sm" onClick={() => copiar(panel.texto)} disabled={!panel.texto}>Copiar</button>
                  </div>
                  {panel.texto ? (
                    <Markdown texto={panel.texto} />
                  ) : (
                    <p style={{ margin: 0, fontSize: 13, color: 'var(--muted)' }}>
                      {comparacion.terminado ? 'Sin respuesta.' : 'Generando…'}
                    </p>
                  )}
                  {panel.error && (
                    <p style={{ margin: '8px 0 0', fontSize: 12, color: 'var(--warn)' }}>{panel.error}</p>
                  )}
                  {comparacion.terminado && panel.segundos !== null && panel.segundos !== undefined && !panel.error && (
                    <p style={{ margin: '8px 0 0', fontSize: 12, color: 'var(--muted)' }}>{panel.segundos} s</p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
      <Composer
        enviar={enviar}
        detener={detener}
        ocupado={ocupado}
        editando={editando}
        textoEditando={textoEditando}
        onCancelarEdicion={() => acciones.setEditando(null)}
        onAdjuntar={() => bridge.attachFiles()}
        modoHerramienta={data?.toolMode || 'auto'}
        onModo={modo => bridge.setToolMode(modo)}
        adjuntos={data?.attachments || []}
        onQuitarAdjunto={nombre => bridge.removeAttachment(nombre)}
        // [1.6.0 adjuntos] Botones «Transcribir» / «Resumir» de cada adjunto.
        onTranscribirAdjunto={nombre => bridge.transcribeAttachment(nombre)}
        onResumirAdjunto={nombre => bridge.summarizeAttachment(nombre)}
        // [/1.6.0 adjuntos]
        onEstado={() => acciones.setPage('settings')}
        textoPendiente={textoPendiente}
        onConsumirTextoPendiente={() => acciones.consumirTextoPendiente()}
      >
        {/* [1.5.0 voz] Entrada de voz: el botón vive en MicButton.jsx; el
            texto transcrito llega por la señal `voiceTranscribed` y se
            inserta en el compositor desde ese componente. */}
        <MicButton />
        {/* [1.5.0 vision] Adjunto de imagen: el botón y la vista previa viven
            en ImageAttach.jsx; la imagen se manda al motor con el mensaje. */}
        <ImageAttach
          attachments={data?.attachments || []}
          vision={data?.vision}
          onAttach={() => bridge.attachImage()}
          onRemove={nombre => bridge.removeAttachment(nombre)}
        />
        {/* [/1.5.0 vision] */}
      </Composer>
    </div>
  );
}