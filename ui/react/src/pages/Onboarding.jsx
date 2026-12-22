import { motion } from 'framer-motion';
import { Icon } from '../components/Icon.jsx';
import { Button, Panel, hijoEscalonado, spring } from '../components/ui.jsx';
import { bridge } from '../lib/bridge.js';
import { acciones, useStore } from '../lib/store.js';

/**
 * Primer arranque.
 *
 * Sin modelo, MATEO no puede responder a nada. Esta pantalla existe para que
 * eso no se confunda con «está rota»: dice qué falta, cuánto pesa y cuánto
 * tarda. Y siempre hay salida, porque obligar a descargar 5 GB para ver la
 * aplicación es la forma más rápida de que alguien la cierre.
 */
export function Onboarding({ data }) {
  const { progress } = useStore();
  const catalogo = data?.catalog || [];

  // [1.7.64] Modelo chico por defecto: la primera descarga es ligera
  // (1,2 GB) para que MATEO responda en minutos incluso en un PC modesto.
  // Los modelos grandes siguen opcionales en la pestaña Modelos. Esta
  // pantalla solo aparece sin ningún modelo instalado, así que nunca pisa
  // una elección ya hecha.
  const elegido = catalogo.find(c => c.id === data?.defaultFirstModel)
    || catalogo.find(c => c.default_first)
    || catalogo.filter(c => c.kind === 'light').sort((a, b) => a.size_gb - b.size_gb)[0]
    || catalogo[0];

  const ocupado = Boolean(progress && progress.percent < 100);

  return (
    <div className="onb-wrap">
      <motion.div
        initial={{ opacity: 0, y: 18, scale: .985 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={spring}
      >
        <Panel className="onb-card" denso>
          <div className="inline" style={{ gap: 14, marginBottom: 6 }}>
            <div className="brand-mark" style={{ width: 46, height: 46, borderRadius: 14, fontSize: 20 }}>M</div>
            <div className="row-label">
              <b style={{ fontSize: 19, letterSpacing: '-.02em' }}>Bienvenido a MATEO</b>
              <small>Tus cosas nunca salen de tu PC. Gratis, sin suscripción y sin cuentas.</small>
            </div>
          </div>

          <motion.div
            className="onb-steps"
            variants={{ animate: { transition: { staggerChildren: .07, delayChildren: .15 } } }}
            initial="initial"
            animate="animate"
          >
            <motion.div className="onb-step" variants={hijoEscalonado}>
              <span className="num">1</span>
              <div>
                <b>El motor</b>
                <small>
                  {data?.runtime?.installed
                    ? data.runtime.size_gb ? `Instalado · ${String(data.runtime.size_gb).replace('.', ',')} GB` : 'Instalado'
                    : 'Falta llama-server. Son unos 200 MB y se descarga una sola vez.'}
                </small>
              </div>
            </motion.div>
            <motion.div className="onb-step" variants={hijoEscalonado}>
              <span className="num">2</span>
              <div>
                <b>Un modelo</b>
                <small>
                  {elegido
                    ? `${elegido.label} · ${String(elegido.size_gb).replace('.', ',')} GB. El ligero por defecto: descarga corta y corre hasta en un PC modesto. Los grandes son opcionales, en Modelos.`
                    : 'Elige uno en la pestaña Modelos.'}
                </small>
              </div>
            </motion.div>
            <motion.div className="onb-step" variants={hijoEscalonado}>
              <span className="num">3</span>
              <div>
                <b>Listo</b>
                <small>Todo se ejecuta aquí. Tus conversaciones y archivos nunca salen de este equipo.</small>
              </div>
            </motion.div>
          </motion.div>

          {progress && (
            <div style={{ margin: '6px 0 14px' }}>
              <div className="inline" style={{ justifyContent: 'space-between', marginBottom: 6 }}>
                <small style={{ color: 'var(--muted)' }}>{progress.label || 'Descargando'}</small>
                <span className="mono">{progress.text || `${progress.percent || 0} %`}</span>
              </div>
              <div className="progress">
                <motion.i
                  animate={{ width: `${progress.percent || 0}%` }}
                  transition={{ type: 'spring', stiffness: 120, damping: 22 }}
                  style={{ width: 0 }}
                />
              </div>
            </div>
          )}

          <Button
            variant="primary"
            style={{ width: '100%', minHeight: 46, marginTop: 6 }}
            disabled={ocupado}
            onClick={() => {
              if (!data?.runtime?.installed) return bridge.importRuntime();
              if (elegido) return bridge.installCatalog(elegido.id);
              return acciones.setPage('models');
            }}
          >
            {ocupado ? 'Descargando…' : data?.runtime?.installed ? 'Descargar el modelo ligero y empezar' : 'Instalar el motor'}
          </Button>

          <div className="inline" style={{ justifyContent: 'center', gap: 8, marginTop: 12 }}>
            <Button size="sm" variant="ghost" onClick={() => { acciones.omitirOnboarding(); acciones.setPage('models'); }}>
              Ver todos los modelos
            </Button>
            <Button size="sm" variant="ghost" onClick={() => { acciones.omitirOnboarding(); bridge.importModel(); }}>
              <Icon name="upload" size={13} /> Ya tengo un GGUF
            </Button>
          </div>

          <button
            className="btn btn-ghost btn-sm"
            style={{ width: '100%', marginTop: 8, color: 'var(--faint)', textDecoration: 'underline' }}
            onClick={() => acciones.omitirOnboarding()}
          >
            Saltar por ahora y elegir yo el modelo
          </button>

          {/* [1.7.66] Tutorial corto, visible también en la bienvenida. */}
          <button
            className="btn btn-ghost btn-sm"
            style={{ width: '100%', marginTop: 4 }}
            onClick={() => acciones.abrirTutorial()}
          >
            <Icon name="book" size={13} /> ¿Primera vez? Ver el tutorial de tres pasos
          </button>
        </Panel>
      </motion.div>
    </div>
  );
}
