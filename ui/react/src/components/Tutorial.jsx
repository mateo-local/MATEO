import { useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Icon } from './Icon.jsx';
import { Button, Panel, spring } from './ui.jsx';
import { acciones } from '../lib/store.js';

/**
 * [1.7.66] Tutorial corto del primer arranque: tres pasos, saltable.
 *
 * Se enseña una vez (el ajuste `tutorial_visto` lo recuerda el motor)
 * y se puede reabrir cuando se quiera desde Ayuda, Ajustes o la
 * bienvenida. Saltarlo cuenta como visto: nunca vuelve a salir solo.
 * Los pasos se exportan para que Ayuda enseñe el mismo texto.
 */

export const PASOS_TUTORIAL = [
  {
    titulo: 'Descarga el modelo ligero',
    texto: 'Al primer arranque, MATEO te ofrece el modelo ligero de 1,2 GB. '
      + 'Se descarga una sola vez y después responde sin internet. '
      + 'Los modelos grandes son opcionales y viven en la página Modelos.',
  },
  {
    titulo: 'Escribe o habla',
    texto: 'Escribe en el Chat como en cualquier asistente. Para hablar, '
      + 'entra en Jarvis y di «MATEO»: te escucha, te responde en voz '
      + 'alta y te pide confirmación antes de tocar tu PC.',
  },
  {
    titulo: 'Todo queda en tu PC',
    texto: 'Tus conversaciones y archivos nunca salen de este equipo. '
      + 'Gratis, sin suscripción y sin cuentas. Si algo no se entiende, '
      + 'la página Ayuda lo explica sin internet.',
  },
];

export function Tutorial() {
  const [paso, setPaso] = useState(0);
  const actual = PASOS_TUTORIAL[paso];
  const ultimo = paso === PASOS_TUTORIAL.length - 1;

  return (
    <div className="tutorial-wrap" role="dialog" aria-modal="true" aria-label="Tutorial de MATEO">
      <motion.div
        initial={{ opacity: 0, y: 18, scale: .985 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={spring}
      >
        <Panel className="onb-card tutorial-card" denso>
          <div className="inline" style={{ justifyContent: 'space-between', marginBottom: 6 }}>
            <span className="kicker-tutorial">Tutorial · paso {paso + 1} de {PASOS_TUTORIAL.length}</span>
            <button
              type="button"
              className="icon-btn"
              onClick={() => acciones.cerrarTutorial()}
              aria-label="Cerrar el tutorial"
            >
              <Icon name="x" size={16} />
            </button>
          </div>

          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={paso}
              initial={{ opacity: 0, x: 14 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: -10 }}
              transition={{ duration: .18, ease: [.32, .72, 0, 1] }}
            >
              <div className="onb-step tutorial-step">
                <span className="num">{paso + 1}</span>
                <div>
                  <b>{actual.titulo}</b>
                  <small>{actual.texto}</small>
                </div>
              </div>
            </motion.div>
          </AnimatePresence>

          <div className="tutorial-puntos" aria-hidden="true">
            {PASOS_TUTORIAL.map((p, i) => (
              <i key={p.titulo} data-on={i === paso ? 'true' : 'false'} />
            ))}
          </div>

          <div className="inline" style={{ justifyContent: 'space-between', gap: 8, marginTop: 14 }}>
            <Button size="sm" variant="ghost" onClick={() => acciones.cerrarTutorial()}>
              Saltar el tutorial
            </Button>
            <div className="inline" style={{ gap: 8 }}>
              {paso > 0 && (
                <Button size="sm" onClick={() => setPaso(paso - 1)}>
                  Anterior
                </Button>
              )}
              {ultimo ? (
                <Button size="sm" variant="primary" onClick={() => acciones.cerrarTutorial()}>
                  Terminar
                </Button>
              ) : (
                <Button size="sm" variant="primary" onClick={() => setPaso(paso + 1)}>
                  Siguiente
                </Button>
              )}
            </div>
          </div>
        </Panel>
      </motion.div>
    </div>
  );
}
