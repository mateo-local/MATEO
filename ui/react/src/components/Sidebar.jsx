import { AnimatePresence, motion } from 'framer-motion';
import { Icon } from './Icon.jsx';
import { spring } from './ui.jsx';
import logoMateo from '../assets/logo.png';

/**
 * Barra lateral.
 *
 * El detalle que define el movimiento: el fondo del elemento activo no es un
 * estilo que aparece y desaparece, es **un solo elemento** con `layoutId` que
 * Framer Motion traslada hasta su nueva posición. Se ve viajar.
 */

const SECCIONES = [
  { id: 'chat', icono: 'chat', texto: 'Chat' },
  { id: 'voiceChat', icono: 'mic', texto: 'Jarvis' },
  // [1.6.0 investigar] Entrada visible de «Investigar a fondo», justo
  // debajo del chat: es donde vive el informe con sus fuentes.
  { id: 'research', icono: 'search', texto: 'Investigar' },
  // [1.7.52] Herramientas y Memoria: pantalla propia, como la imagen Nexo.
  { id: 'tools', icono: 'wrench', texto: 'Herramientas' },
  { id: 'developer', icono: 'code', texto: 'Developer', badge: 'CODER' },
  { id: 'models', icono: 'cpu', texto: 'Modelos' },
  { id: 'images', icono: 'image', texto: 'Imágenes' },
  { id: 'trash', icono: 'trash', texto: 'Papelera' },
  // [1.7.66] Ayuda local con tutorial y preguntas frecuentes.
  { id: 'help', icono: 'help', texto: 'Ayuda' },
  { id: 'settings', icono: 'gear', texto: 'Ajustes' },
];

export function Sidebar({
  data,
  page,
  busqueda,
  onBusqueda,
  onPage,
  onNueva,
  creando,
  onAbrirChat,
  onCerrar,
  onEsconder,
  movil,
  oculto = false,
}) {
  const chats = (data?.chats || []).filter(c =>
    !busqueda || c.title.toLowerCase().includes(busqueda.toLowerCase()));

  return (
    <aside
      className="sidebar glass glass-dense"
      aria-hidden={oculto || undefined}
      inert={oculto || undefined}
    >
      <div className="brand">
        <img className="brand-mark brand-logo" src={logoMateo} alt="Logo de MATEO" />
        <div className="brand-text">
          <b>MATEO</b>
          <small>Estudio local de IA</small>
        </div>
        {movil ? (
          <button className="icon-btn" style={{ marginLeft: 'auto' }} onClick={onCerrar} aria-label="Cerrar menú">
            <Icon name="x" />
          </button>
        ) : (
          /* [1.7.53] Esconder el menú desde dentro; se reabre con el
             botón de la cabecera (o Ctrl+B). */
          <button
            className="icon-btn"
            style={{ marginLeft: 'auto' }}
            onClick={onEsconder}
            aria-label="Esconder menú"
            title="Esconder menú (Ctrl+B)"
          >
            <Icon name="panel" size={16} />
          </button>
        )}
      </div>

      <motion.button
        disabled={creando}
        className="btn btn-primary"
        onClick={onNueva}
        whileTap={{ scale: .97 }}
        whileHover={{ y: -1 }}
        transition={spring}
        style={{ width: '100%' }}
      >
        <Icon name="plus" size={16} />
        <span className="hide-xs">{creando ? 'Creando…' : 'Nueva conversación'}</span>
      </motion.button>

      <label className="side-search">
        <Icon name="search" size={15} />
        <input
          value={busqueda}
          onChange={e => onBusqueda(e.target.value)}
          placeholder="Buscar conversaciones"
          aria-label="Buscar conversaciones"
        />
      </label>

      <div className="side-scroll">
        <p className="side-label">Recientes</p>
        {chats.length === 0 && (
          <p className="side-label" style={{ textTransform: 'none', letterSpacing: 0 }}>
            {busqueda ? 'Sin resultados' : 'Todavía no hay conversaciones'}
          </p>
        )}
        {chats.map(chat => {
          const activo = chat.id === data?.currentChat && page === 'chat';
          return (
            <button
              key={chat.id}
              className="chat-row"
              data-active={activo ? 'true' : 'false'}
              onClick={() => onAbrirChat(chat.id)}
              title={chat.title}
            >
              {activo && <motion.div layoutId="pill-chat" className="nav-pill" transition={spring} />}
              <Icon name={chat.favorite ? 'star' : 'chat'} size={14} />
              <span>{chat.title}</span>
            </button>
          );
        })}
      </div>

      <nav style={{ display: 'grid', gap: 2, position: 'relative' }}>
        {SECCIONES.map(seccion => {
          const activo = page === seccion.id;
          return (
            <button
              key={seccion.id}
              className="nav"
              data-active={activo ? 'true' : 'false'}
              onClick={() => onPage(seccion.id)}
              aria-current={activo ? 'page' : undefined}
            >
              {activo && <motion.div layoutId="pill-nav" className="nav-pill" transition={spring} />}
              <Icon name={seccion.icono} size={16} />
              <span>{seccion.texto}</span>
              {seccion.badge && <i className="nav-badge">{seccion.badge}</i>}
              {seccion.id === 'trash' && (data?.trash?.length || 0) > 0 && (
                <i className="nav-badge">{data.trash.length}</i>
              )}
            </button>
          );
        })}
      </nav>

      <div className="side-foot">
        <b><span className="dot" />Todo en tu equipo</b>
        <small>Local por defecto; internet solo con tu permiso</small>
        {data?.version && <small style={{ marginTop: 6, opacity: .7 }}>Versión {data.version}</small>}
      </div>
    </aside>
  );
}

/** Envoltorio del panel deslizante para móvil. */
export function SidebarMovil({ abierto, children, onCerrar }) {
  return (
    <AnimatePresence>
      {abierto && (
        <>
          <motion.div
            className="scrim"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: .2 }}
            onClick={onCerrar}
          />
          <motion.div
            initial={{ x: '-100%' }}
            animate={{ x: 0 }}
            exit={{ x: '-100%' }}
            transition={{ type: 'spring', stiffness: 380, damping: 36 }}
            style={{ position: 'fixed', inset: 0, zIndex: 70, pointerEvents: 'none' }}
          >
            <div style={{ pointerEvents: 'auto', height: '100%' }}>{children}</div>
          </motion.div>
        </>
      )}
    </AnimatePresence>
  );
}
