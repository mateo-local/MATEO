import { useEffect, useRef, useState } from 'react';
import { motion, useReducedMotion } from 'framer-motion';

/**
 * Primitivas compartidas.
 *
 * Todas las animaciones salen de aquí para que el movimiento sea coherente: un
 * solo muelle, una sola duración de entrada. Si cada componente inventara sus
 * tiempos, la interfaz se sentiría descosida aunque cada pieza por separado
 * estuviera bien.
 */

export const spring = { type: 'spring', stiffness: 420, damping: 34, mass: .9 };
export const springSoft = { type: 'spring', stiffness: 220, damping: 28 };

/** Entrada estándar: 8 px hacia arriba y opacidad. */
export const subir = {
  initial: { opacity: 0, y: 8 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: -6 },
  transition: { duration: .26, ease: [.32, .72, 0, 1] },
};

/** Contenedor que escalona a sus hijos. */
export const escalonar = {
  animate: { transition: { staggerChildren: .045, delayChildren: .04 } },
};

export const hijoEscalonado = {
  initial: { opacity: 0, y: 10 },
  animate: { opacity: 1, y: 0, transition: { duration: .38, ease: [.32, .72, 0, 1] } },
};

/* ------------------------------------------------------------------ botones */

/**
 * Botón con pulsación real. `whileTap` escala a .97 en vez de cambiar el color:
 * el dedo recibe respuesta incluso cuando la acción tarda en surtir efecto.
 */
export function Button({
  children,
  variant = 'default',
  size = 'md',
  className = '',
  ...resto
}) {
  const reducir = useReducedMotion();
  const clases = [
    'btn',
    variant === 'primary' ? 'btn-primary' : '',
    variant === 'ghost' ? 'btn-ghost' : '',
    variant === 'danger' ? 'btn-danger' : '',
    size === 'sm' ? 'btn-sm' : '',
    className,
  ].filter(Boolean).join(' ');

  return (
    <motion.button
      type="button"
      className={clases}
      whileTap={reducir ? undefined : { scale: .97 }}
      transition={spring}
      {...resto}
    >
      {children}
    </motion.button>
  );
}

export function IconButton({ children, activo = false, className = '', ...resto }) {
  const reducir = useReducedMotion();
  return (
    <motion.button
      type="button"
      className={`icon-btn ${className}`}
      data-on={activo ? 'true' : 'false'}
      whileTap={reducir ? undefined : { scale: .92 }}
      whileHover={reducir ? undefined : { scale: 1.05 }}
      transition={spring}
      {...resto}
    >
      {children}
    </motion.button>
  );
}

export function Chip({ children, activo = false, ...resto }) {
  const reducir = useReducedMotion();
  return (
    <motion.button
      type="button"
      className="chip"
      data-on={activo ? 'true' : 'false'}
      whileTap={reducir ? undefined : { scale: .96 }}
      transition={spring}
      {...resto}
    >
      {children}
    </motion.button>
  );
}

/* ------------------------------------------------------------------ paneles */

export function Panel({ children, className = '', denso = false, ...resto }) {
  return (
    <div className={`glass ${denso ? 'glass-dense' : ''} ${className}`} {...resto}>
      {children}
    </div>
  );
}

/* --------------------------------------------------------------- formularios */

export function Switch({ on, onChange, etiqueta }) {
  return (
    <motion.button
      type="button"
      className="switch"
      data-on={on ? 'true' : 'false'}
      role="switch"
      aria-checked={on}
      aria-label={etiqueta}
      onClick={() => onChange(!on)}
      whileTap={{ scale: .95 }}
      transition={spring}
    >
      <i />
    </motion.button>
  );
}

export function Field(props) {
  return <input className="field" {...props} />;
}


/* --------------------------------------------------------------- diálogos */

/**
 * Diálogo propio para renombrar una conversación.
 *
 * Sustituye al `window.prompt` nativo, que QtWebEngine muestra blanco y en
 * inglés. Reutiliza `.overlay`, `.glass`, `Button` y `Field`, así que sigue el
 * tema claro/oscuro como el resto de la app. Enter guarda, Esc o clic fuera
 * cancela. El título llega con el texto seleccionado para reescribirlo.
 */
export function RenameDialog({ titulo, onGuardar, onCancelar }) {
  const [valor, setValor] = useState(titulo);
  const entrada = useRef(null);
  const alCancelar = useRef(onCancelar);
  alCancelar.current = onCancelar;

  useEffect(() => {
    entrada.current?.focus();
    entrada.current?.select();
  }, []);

  useEffect(() => {
    function teclas(evento) {
      if (evento.key === 'Escape') { evento.preventDefault(); alCancelar.current(); }
    }
    window.addEventListener('keydown', teclas);
    return () => window.removeEventListener('keydown', teclas);
  }, []);

  function guardar() {
    const limpio = valor.trim();
    if (limpio) onGuardar(limpio);
  }

  const valido = valor.trim().length > 0;

  return (
    <motion.div
      className="overlay"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: .16 }}
      onClick={e => { if (e.target === e.currentTarget) onCancelar(); }}
      role="dialog"
      aria-modal="true"
      aria-label="Renombrar conversación"
    >
      <motion.div
        className="palette glass glass-dense"
        initial={{ opacity: 0, y: -12, scale: .98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: -8, scale: .99 }}
        transition={{ type: 'spring', stiffness: 400, damping: 32 }}
        style={{ width: 'min(420px, calc(100vw - 32px))', padding: 18 }}
      >
        <h2 style={{ margin: '0 0 4px', fontSize: 17, fontWeight: 650 }}>Renombrar conversación</h2>
        <p style={{ margin: '0 0 14px', fontSize: 13, color: 'var(--muted)' }}>
          El nuevo título aparece en la barra lateral.
        </p>
        <Field
          ref={entrada}
          value={valor}
          onChange={e => setValor(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); guardar(); } }}
          aria-label="Nuevo título"
          maxLength={80}
          placeholder="Título de la conversación"
        />
        <div className="inline" style={{ justifyContent: 'flex-end', gap: 8, marginTop: 16 }}>
          <Button variant="ghost" onClick={onCancelar}>Cancelar</Button>
          <Button variant="primary" onClick={guardar} disabled={!valido}>Guardar</Button>
        </div>
      </motion.div>
    </motion.div>
  );
}
