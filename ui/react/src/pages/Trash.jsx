import { AnimatePresence, motion } from 'framer-motion';
import { Icon } from '../components/Icon.jsx';
import { Button, Panel, subir } from '../components/ui.jsx';
import { bridge } from '../lib/bridge.js';

/**
 * Papelera. Borrar aquí sí es definitivo, así que el botón es rojo y no hay
 * confirmación intermedia: el paso previo ya fue mover a la papelera.
 */
export function Trash({ data }) {
  const lista = data?.trash || [];

  return (
    <div className="page">
      <div className="page-inner" style={{ maxWidth: 760 }}>
        <motion.div className="pagehead" {...subir}>
          <div>
            <span className="kicker">Gestión de datos</span>
            <h1>Papelera</h1>
            <p>Restaura lo que quieras recuperar. Lo demás se puede borrar del todo.</p>
          </div>
        </motion.div>

        {lista.length === 0 ? (
          <Panel className="card vacio">
            <span className="vacio-ico"><Icon name="trash" size={22} /></span>
            <b>Papelera vacía</b>
            <p>Las conversaciones que borres aparecerán aquí.</p>
          </Panel>
        ) : (
          <div style={{ display: 'grid', gap: 8 }}>
            <AnimatePresence mode="popLayout">
              {lista.map(chat => (
                <motion.div
                  key={chat.id}
                  layout
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, x: -20 }}
                  transition={{ duration: .22 }}
                >
                  <Panel className="card" style={{ padding: 14 }}>
                    <div className="inline" style={{ justifyContent: 'space-between' }}>
                      <div className="row-label">
                        <b>{chat.title}</b>
                        <small>En la papelera</small>
                      </div>
                      <div className="inline" style={{ gap: 6 }}>
                        <Button size="sm" onClick={() => bridge.restoreChat(chat.id)}>
                          <Icon name="refresh" size={13} /> Restaurar
                        </Button>
                        <Button size="sm" variant="danger" onClick={() => { if (window.confirm(`¿Borrar «${chat.title}» para siempre? No se puede deshacer.`)) bridge.purgeChat(chat.id); }}>
                          <Icon name="trash" size={13} /> Borrar
                        </Button>
                      </div>
                    </div>
                  </Panel>
                </motion.div>
              ))}
            </AnimatePresence>
          </div>
        )}
      </div>
    </div>
  );
}
