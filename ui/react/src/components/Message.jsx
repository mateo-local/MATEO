import { motion, useReducedMotion } from 'framer-motion';
import { Icon } from './Icon.jsx';
import { Markdown } from '../lib/markdown.jsx';
import { spring } from './ui.jsx';

/**
 * Un mensaje.
 *
 * Los del asistente entran con un desplazamiento corto; los del usuario, con
 * un muelle. La diferencia no es capricho: el usuario acaba de escribir y
 * espera que su mensaje aparezca ya, mientras que el del asistente llega desde
 * fuera y un poco de recorrido ayuda a seguir la conversación.
 */

export function Message({ mensaje, indice, streaming = false, onEditar, onCopiar, onRegenerar, onHablar }) {
  const reducir = useReducedMotion();
  const esUsuario = mensaje.role === 'user';

  if (esUsuario) {
    return (
      <motion.div
        className="msg msg-user"
        initial={reducir ? false : { opacity: 0, y: 10, scale: .98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={spring}
        layout={reducir ? false : 'position'}
      >
        <div className="msg-body" style={{ display: 'grid', justifyItems: 'end' }}>
          <div className="bubble bubble-user">
            <Markdown texto={mensaje.content} />
          </div>
          <div className="msg-tools">
            {onEditar && (
            <button className="tool-btn" onClick={() => onEditar(indice)} title="Reescribir y continuar desde aquí">
              <Icon name="edit" size={13} /> Editar
            </button>)}
            <button className="tool-btn" onClick={() => onCopiar(mensaje.content)} title="Copiar">
              <Icon name="copy" size={13} />
            </button>
          </div>
        </div>
      </motion.div>
    );
  }

  return (
    <motion.div
      className="msg"
      initial={reducir ? false : { opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: .34, ease: [.32, .72, 0, 1] }}
      layout={reducir ? false : 'position'}
    >
      <div className="msg-avatar">M</div>
      <div className="msg-body">
        <div className="msg-name">MATEO</div>
        <div className="bubble bubble-assistant">
          {mensaje.content
            ? <Markdown texto={mensaje.content} />
            : !streaming && <span className="thinking"><i /><i /><i /></span>}
          {streaming && <span className="caret" />}
        </div>
        {!streaming && mensaje.content && (
          <div className="msg-tools">
            <button className="tool-btn" onClick={() => onCopiar(mensaje.content)} title="Copiar respuesta">
              <Icon name="copy" size={13} /> Copiar
            </button>
            {onRegenerar && (
            <button className="tool-btn" onClick={onRegenerar} title="Regenerar la última respuesta">
              <Icon name="refresh" size={13} /> Regenerar
            </button>)}
            {onHablar && (
            <button className="tool-btn" onClick={() => onHablar(mensaje.content)} title="Leer en voz alta">
              <Icon name="spark" size={13} /> Leer
            </button>)}
          </div>
        )}
      </div>
    </motion.div>
  );
}
