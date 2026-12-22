import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Icon } from './Icon.jsx';
import { Chip, spring } from './ui.jsx';

/**
 * Compositor.
 *
 * Tres detalles que se notan al usarlo:
 * · El reflejo del vidrio sigue al puntero (`--mx`/`--my`), así que la
 *   superficie parece una lámina y no una imagen fija.
 * · El botón de enviar cambia a «detener» mientras el modelo escribe, sin
 *   mover nada de sitio.
 * · En modo edición el borde pasa a ámbar y el texto de ayuda cambia: es
 *   imposible confundir «pregunta nueva» con «reescribir».
 */

const HERRAMIENTAS = [
  { id: 'auto', titulo: 'Automático', texto: 'MATEO elige el modo' },
  { id: 'programmer', titulo: 'Programador', texto: 'Código y pruebas' },
  { id: 'deep', titulo: 'Respuesta profunda', texto: 'Análisis detallado' },
  { id: 'file', titulo: 'Analizar archivos', texto: 'Prioriza los adjuntos' },
  { id: 'project', titulo: 'Usar proyecto', texto: 'Contexto del repositorio' },
];

// Una imagen ya se enseña con su miniatura en `ImageAttach.jsx` (arriba del
// compositor): aquí solo se listan los archivos que NO son imagen, para que
// cada adjunto tenga una sola representación visible.
const ES_IMAGEN = /\.(png|jpe?g|webp|gif|bmp)$/i;
// [1.6.0 adjuntos] Qué adjunto enseña cada botón: se usa `kind` cuando el
// backend lo manda y la extensión como respaldo (en la demo no hay `kind`).
const ES_AUDIO = /\.(wav|mp3|ogg|m4a|flac|opus)$/i;
const ES_DOCUMENTO = /\.(pdf|docx|xlsx|txt|md|markdown)$/i;
// [/1.6.0 adjuntos]

export function Composer({
  enviar,
  detener,
  ocupado,
  editando,
  textoEditando,
  onCancelarEdicion,
  onAdjuntar,
  modoHerramienta,
  onModo,
  adjuntos,
  onQuitarAdjunto,
  // [1.6.0 adjuntos] Acciones propias de cada adjunto (las da Chat.jsx).
  onTranscribirAdjunto,
  onResumirAdjunto,
  // [/1.6.0 adjuntos]
  onEstado,
  // [1.7.52] Texto precargado por una herramienta (Resumir, Traducir, Ideas).
  textoPendiente,
  onConsumirTextoPendiente,
  children,
}) {
  const [texto, setTexto] = useState('');
  const [menu, setMenu] = useState(false);
  const area = useRef(null);
  const caja = useRef(null);

  // Al entrar en modo edición, el texto del mensaje va al compositor.
  useEffect(() => {
    if (editando !== null && textoEditando !== undefined) {
      setTexto(textoEditando);
      requestAnimationFrame(() => {
        area.current?.focus();
        const fin = area.current?.value.length ?? 0;
        area.current?.setSelectionRange(fin, fin);
      });
    }
  }, [editando, textoEditando]);

  // [1.7.52] Una herramienta deja su texto listo y el cursor al final,
  // para pegar lo que sigue y enviar. Se consume una sola vez.
  useEffect(() => {
    if (!textoPendiente) return;
    setTexto(textoPendiente.texto);
    onConsumirTextoPendiente?.();
    requestAnimationFrame(() => {
      area.current?.focus();
      const fin = area.current?.value.length ?? 0;
      area.current?.setSelectionRange(fin, fin);
    });
    // Solo al llegar un pedido nuevo (nonce), no en cada render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [textoPendiente?.nonce]);

  // Altura automática entre 28 y 200 px.
  useEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [texto]);

  // [fix151b E] Solo-imagen: con adjuntos se puede enviar aunque el texto
  // esté vacío (el backend pone el prompt por defecto «Describe esta
  // imagen» en `send()`). En modo edición no: reescribir a vacío no tiene
  // sentido y el backend lo ignora en silencio (`editMessage` descarta el
  // texto vacío), así que ahí sigue exigiendo texto.
  const hayAdjuntos = editando === null && (adjuntos?.length || 0) > 0;

  function enviarTexto() {
    const limpio = texto.trim();
    if ((!limpio && !hayAdjuntos) || ocupado) return;
    // `enviar` devuelve false cuando el envío se rechaza de forma segura
    // (error de visión sin modelo de visión): en ese caso el texto se
    // conserva en el compositor para reenviar tras instalar el modelo.
    if (enviar(limpio) === false) return;
    setTexto('');
  }

  function teclas(evento) {
    if (evento.key === 'Enter' && !evento.shiftKey) {
      evento.preventDefault();
      enviarTexto();
    }
    if (evento.key === 'Escape' && ocupado) {
      evento.preventDefault();
      detener();
    }
  }

  function moverLuz(evento) {
    const el = caja.current;
    if (!el) return;
    const caja_ = el.getBoundingClientRect();
    el.style.setProperty('--mx', `${evento.clientX - caja_.left}px`);
    el.style.setProperty('--my', `${evento.clientY - caja_.top}px`);
  }

  const herramienta = HERRAMIENTAS.find(h => h.id === modoHerramienta) || HERRAMIENTAS[0];

  return (
    <div className="dock">
      <div className="chat-columna dock-hijos">{children}</div>

      <motion.div
        ref={caja}
        className="composer glass"
        data-editing={editando !== null ? 'true' : 'false'}
        onPointerMove={moverLuz}
        layout
        transition={spring}
      >
        <AnimatePresence>
          {editando !== null && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              style={{ overflow: 'hidden' }}
            >
              <div
                className="inline"
                style={{ justifyContent: 'space-between', paddingBottom: 8, fontSize: 12, color: 'var(--warn)' }}
              >
                <span>Reescribiendo un mensaje. Lo posterior se descartará.</span>
                <button className="btn btn-ghost btn-sm" onClick={onCancelarEdicion}>Cancelar</button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {adjuntos.filter(a => !ES_IMAGEN.test(a.name || '')).length > 0 && (
          <div className="inline" style={{ paddingBottom: 8, flexWrap: 'wrap' }}>
            {adjuntos.filter(a => !ES_IMAGEN.test(a.name || '')).map(a => {
              // [1.6.0 adjuntos] Cada adjunto enseña su acción: «Transcribir»
              // en audios, «Resumir» en documentos. Los botones van FUERA del
              // Chip: dentro, el clic quitaría el adjunto (el Chip entero es
              // el botón de quitar).
              const esAudio = a.kind === 'audio' || ES_AUDIO.test(a.name || '');
              const esDocumento = a.kind === 'documento' || a.kind === 'texto' || ES_DOCUMENTO.test(a.name || '');
              return (
                <span key={a.name} className="inline" style={{ gap: 6 }}>
                  <Chip onClick={() => onQuitarAdjunto(a.name)} title="Quitar adjunto">
                    <Icon name="paperclip" size={12} />
                    {a.name}
                    <Icon name="x" size={11} />
                  </Chip>
                  {esAudio && onTranscribirAdjunto && (
                    <button type="button" className="btn btn-ghost btn-sm"
                      onClick={() => onTranscribirAdjunto(a.name)}
                      title="Transcribir el audio a texto con Whisper local">
                      Transcribir
                    </button>
                  )}
                  {!esAudio && esDocumento && onResumirAdjunto && (
                    <button type="button" className="btn btn-ghost btn-sm"
                      onClick={() => onResumirAdjunto(a.name)}
                      title="Resumir el documento">
                      Resumir
                    </button>
                  )}
                </span>
              );
            })}
          </div>
        )}

        <textarea
          ref={area}
          rows={1}
          value={texto}
          onChange={e => setTexto(e.target.value)}
          onKeyDown={teclas}
          placeholder={editando !== null ? 'Reescribe el mensaje y presiona Enter' : 'Escribe un mensaje a MATEO'}
          aria-label="Mensaje"
        />

        <div className="composer-row">
          <motion.button
            className="icon-btn"
            onClick={onAdjuntar}
            title="Adjuntar archivos o imágenes"
            whileTap={{ scale: .9 }}
            transition={spring}
          >
            <Icon name="paperclip" size={16} />
          </motion.button>

          <div style={{ position: 'relative' }}>
            <motion.button
              className="chip"
              onClick={() => setMenu(v => !v)}
              data-on={menu ? 'true' : 'false'}
              whileTap={{ scale: .96 }}
              transition={spring}
              aria-expanded={menu}
            >
              <Icon name="spark" size={13} />
              {herramienta.titulo}
              <Icon name="chevron" size={12} />
            </motion.button>

            <AnimatePresence>
              {menu && (
                <motion.div
                  className="glass glass-dense"
                  initial={{ opacity: 0, y: 6, scale: .98 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: 4, scale: .99 }}
                  transition={{ duration: .18, ease: [.32, .72, 0, 1] }}
                  style={{
                    position: 'absolute', bottom: 'calc(100% + 8px)', left: 0,
                    width: 240, padding: 6, borderRadius: 'var(--r-md)', zIndex: 30,
                    transformOrigin: 'bottom left',
                  }}
                >
                  {HERRAMIENTAS.map(h => (
                    <button
                      key={h.id}
                      className="palette-item"
                      data-sel={h.id === herramienta.id ? 'true' : 'false'}
                      onClick={() => { onModo(h.id); setMenu(false); }}
                    >
                      <span style={{ display: 'grid', gap: 1, textAlign: 'left' }}>
                        <b style={{ fontSize: 13, fontWeight: 550 }}>{h.titulo}</b>
                        <small style={{ margin: 0, color: 'var(--faint)', fontSize: 11 }}>{h.texto}</small>
                      </span>
                      {h.id === herramienta.id && <Icon name="check" size={14} />}
                    </button>
                  ))}
                </motion.div>
              )}
            </AnimatePresence>
          </div>

          <button className="chip" onClick={onEstado} title="Estado del motor local">
            <span style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--ok)' }} />
            <span className="hide-xs">Local · privado</span>
          </button>

          <motion.button
            className="send"
            data-stop={ocupado ? 'true' : 'false'}
            onClick={ocupado ? detener : enviarTexto}
            whileTap={{ scale: .9 }}
            whileHover={{ scale: 1.04 }}
            transition={spring}
            aria-label={ocupado ? 'Detener' : 'Enviar'}
            disabled={!ocupado && !texto.trim() && !hayAdjuntos}
          >
            <Icon name={ocupado ? 'stop' : 'up'} size={17} stroke={2} />
          </motion.button>
        </div>
      </motion.div>

      <p className="dock-note">
        MATEO puede equivocarse. Revisa el código y los cambios importantes.
        <span className="hide-xs"> · <kbd>Enter</kbd> envía · <kbd>Esc</kbd> detiene</span>
      </p>
    </div>
  );
}
