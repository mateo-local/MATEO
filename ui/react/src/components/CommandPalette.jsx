import { useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Icon } from './Icon.jsx';
import { bridge } from '../lib/bridge.js';
import { acciones, useStore } from '../lib/store.js';

/**
 * Paleta de comandos (Ctrl+K).
 *
 * Es la forma rápida de moverse sin tocar el ratón. Se filtra por texto y se
 * navega con flechas; Enter ejecuta, Esc cierra. El foco vuelve al elemento
 * anterior al cerrar, que es lo que la gente espera y casi nadie implementa.
 */
export function CommandPalette({ abierto, onCerrar }) {
  const { data } = useStore();
  const [texto, setTexto] = useState('');
  const [seleccion, setSeleccion] = useState(0);
  const entrada = useRef(null);
  const previo = useRef(null);

  const comandos = useMemo(() => [
    { id: 'nueva', texto: 'Nueva conversación', grupo: 'Chat', icono: 'plus', run: () => acciones.nuevaConversacion() },
    { id: 'chat', texto: 'Ir a Chat', grupo: 'Navegar', icono: 'chat', run: () => acciones.setPage('chat') },
    { id: 'jarvis', texto: 'Ir a Jarvis', grupo: 'Navegar', icono: 'mic', run: () => acciones.setPage('voiceChat') },
    { id: 'research', texto: 'Ir a Investigar', grupo: 'Navegar', icono: 'search', run: () => acciones.setPage('research') },
    { id: 'tools', texto: 'Ir a Herramientas y Memoria', grupo: 'Navegar', icono: 'wrench', run: () => acciones.setPage('tools') },
    { id: 'models', texto: 'Ir a Modelos', grupo: 'Navegar', icono: 'cpu', run: () => acciones.setPage('models') },
    { id: 'images', texto: 'Ir a Imágenes', grupo: 'Navegar', icono: 'image', run: () => acciones.setPage('images') },
    { id: 'developer', texto: 'Ir a Developer', grupo: 'Navegar', icono: 'code', run: () => acciones.setPage('developer') },
    { id: 'trash', texto: 'Ir a Papelera', grupo: 'Navegar', icono: 'trash', run: () => acciones.setPage('trash') },
    // [1.7.66] Ayuda local y tutorial reabrible.
    { id: 'help', texto: 'Ir a Ayuda', grupo: 'Navegar', icono: 'help', run: () => acciones.setPage('help') },
    { id: 'tutorial', texto: 'Ver el tutorial de tres pasos', grupo: 'Ayuda', icono: 'book', run: () => acciones.abrirTutorial() },
    { id: 'settings', texto: 'Ir a Ajustes', grupo: 'Navegar', icono: 'gear', run: () => acciones.setPage('settings') },
    {
      // [1.7.53] Menú lateral escondido, también desde la paleta.
      id: 'menu',
      texto: data?.settings?.menu_oculto === false ? 'Esconder el menú lateral' : 'Mostrar el menú lateral',
      grupo: 'Apariencia', icono: 'panel',
      run: () => acciones.alternarMenu(),
    },
    { id: 'salud', texto: 'Comprobar la instalación', grupo: 'Sistema', icono: 'shield', run: () => bridge.runHealthCheck() },
    { id: 'exportar', texto: 'Exportar esta conversación', grupo: 'Chat', icono: 'download', run: () => (data?.currentChat ? bridge.exportChat(data.currentChat) : acciones.toast('No hay conversación para exportar')) },
    { id: 'backup', texto: 'Crear una copia de seguridad', grupo: 'Sistema', icono: 'download', run: () => bridge.createBackup() },
  ] , [data?.currentChat, data?.settings?.menu_oculto]);

  const filtrados = useMemo(() => {
    const q = texto.trim().toLowerCase();
    if (!q) return comandos;
    return comandos.filter(c => c.texto.toLowerCase().includes(q) || c.grupo.toLowerCase().includes(q));
  }, [comandos, texto]);

  useEffect(() => {
    if (abierto) {
      previo.current = document.activeElement;
      setTexto('');
      setSeleccion(0);
      requestAnimationFrame(() => entrada.current?.focus());
    } else if (previo.current) {
      previo.current.focus?.();
      previo.current = null;
    }
  }, [abierto]);

  useEffect(() => setSeleccion(0), [texto]);

  function ejecutar(cmd) {
    if (!cmd) return;
    onCerrar();
    // Se deja cerrar el overlay antes de lanzar la acción, para que el cambio
    // de página no ocurra debajo de una capa que todavía se está desvaneciendo.
    setTimeout(() => cmd.run(), 60);
  }

  function teclas(evento) {
    if (evento.key === 'Escape') { evento.preventDefault(); onCerrar(); return; }
    if (evento.key === 'ArrowDown') {
      evento.preventDefault();
      setSeleccion(s => Math.min(s + 1, filtrados.length - 1));
    }
    if (evento.key === 'ArrowUp') {
      evento.preventDefault();
      setSeleccion(s => Math.max(s - 1, 0));
    }
    if (evento.key === 'Enter') {
      evento.preventDefault();
      ejecutar(filtrados[seleccion]);
    }
  }

  return (
    <AnimatePresence>
      {abierto && (
        <motion.div
          className="overlay"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: .16 }}
          onClick={e => { if (e.target === e.currentTarget) onCerrar(); }}
          role="dialog"
          aria-modal="true"
          aria-label="Paleta de comandos"
        >
          <motion.div
            className="palette glass glass-dense"
            initial={{ opacity: 0, y: -12, scale: .98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -8, scale: .99 }}
            transition={{ type: 'spring', stiffness: 400, damping: 32 }}
          >
            <input
              ref={entrada}
              value={texto}
              onChange={e => setTexto(e.target.value)}
              onKeyDown={teclas}
              placeholder="Buscar una acción…"
              aria-label="Buscar una acción"
            />
            <div className="palette-list">
              {filtrados.length === 0 && (
                <p style={{ padding: '14px 12px', margin: 0, color: 'var(--faint)', fontSize: 13 }}>
                  Nada coincide con «{texto}».
                </p>
              )}
              {filtrados.map((cmd, i) => (
                <button
                  key={cmd.id}
                  className="palette-item"
                  data-sel={i === seleccion ? 'true' : 'false'}
                  onMouseEnter={() => setSeleccion(i)}
                  onClick={() => ejecutar(cmd)}
                >
                  <Icon name={cmd.icono} size={15} />
                  {cmd.texto}
                  <small>{cmd.grupo}</small>
                </button>
              ))}
            </div>
            <div
              className="inline"
              style={{ justifyContent: 'flex-end', gap: 6, padding: '8px 12px', borderTop: '1px solid var(--glass-line)' }}
            >
              <kbd>↑</kbd><kbd>↓</kbd>
              <span style={{ fontSize: 11, color: 'var(--faint)' }}>elegir</span>
              <kbd>Enter</kbd>
              <span style={{ fontSize: 11, color: 'var(--faint)' }}>abrir</span>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

/** Avisos flotantes. Entran desde abajo; los de error se quedan hasta
    que se cierran con un clic (1.7.17, C-B1), los demas se van solos. */
export function Toasts({ lista, onQuitar }) {
  return (
    <div
      className="toast-host"
      aria-live="polite"
      // Arriba, bajo la cabecera: abajo tapaba el hint «Enter envía · Esc
      // detiene» del compositor. Solo estilo inline: app.css no se toca.
      style={{ top: 76, bottom: 'auto' }}
    >
      <AnimatePresence>
        {lista.map(t => (
          <motion.div
            key={t.id}
            className="toast glass glass-dense"
            data-kind={t.kind}
            initial={{ opacity: 0, y: -16, scale: .96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -8, scale: .97 }}
            transition={{ type: 'spring', stiffness: 400, damping: 30 }}
            onClick={() => onQuitar(t.id)}
          >
            <Icon name={t.kind === 'error' ? 'x' : 'check'} size={14} />
            {t.mensaje}
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}