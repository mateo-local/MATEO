import { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { Icon } from './Icon.jsx';
import { IconButton, spring } from './ui.jsx';

/**
 * Cabecera. Es una lámina de cristal pegada al borde superior; las acciones de
 * la conversación solo tienen sentido en la pantalla de chat, así que se
 * ocultan en las demás en vez de mostrarse desactivadas.
 */
export function Topbar({
  data,
  page,
  onMenu,
  menuOculto = true,
  movil = false,
  onModelo,
  onPalette,
  onFavorito,
  onRenombrar,
  onExportar,
  onBorrar,
  onEstadoMotor,
}) {
  const modelos = data?.models || [];
  const enChat = page === 'chat';
  // [1.7.40] Selector de modelo PROPIO, no select nativo: en
  // QtWebEngine/Windows la lista nativa se pintaba con fondo blanco de
  // sistema y la opción en azul claro, rompiendo el diseño flat oscuro.
  const [menuAbierto, setMenuAbierto] = useState(false);
  const menuRef = useRef(null);
  useEffect(() => {
    if (!menuAbierto) return undefined;
    const cerrar = e => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setMenuAbierto(false);
      }
    };
    const tecla = e => { if (e.key === 'Escape') setMenuAbierto(false); };
    document.addEventListener('mousedown', cerrar);
    document.addEventListener('keydown', tecla);
    return () => {
      document.removeEventListener('mousedown', cerrar);
      document.removeEventListener('keydown', tecla);
    };
  }, [menuAbierto]);

  return (
    <header className="topbar glass glass-dense">
      {/* [1.7.53] Botón del menú escondido: siempre visible, también
          en escritorio. En móvil abre el panel deslizante de siempre. */}
      <IconButton
        onClick={onMenu}
        className="menu-btn"
        activo={!movil && !menuOculto}
        aria-label={movil || menuOculto ? 'Abrir menú' : 'Esconder menú'}
        aria-expanded={movil ? undefined : !menuOculto}
        title={movil ? 'Abrir menú' : menuOculto ? 'Abrir menú (Ctrl+B)' : 'Esconder menú (Ctrl+B)'}
      >
        <Icon name="panel" size={17} />
      </IconButton>

      <div className="model-pill" ref={menuRef}>
        <span className="dot" />
        <button
          type="button"
          className="model-pill-btn"
          aria-label="Modelo activo"
          aria-haspopup="listbox"
          aria-expanded={menuAbierto}
          onClick={() => setMenuAbierto(v => !v)}
        >
          <span className="model-pill-nombre">
            {data?.currentModel || 'Sin modelos'}
          </span>
          <Icon name="chevron" size={14} />
        </button>
        {menuAbierto && (
          <div className="model-menu" role="listbox" aria-label="Modelos instalados">
            {modelos.length === 0 && (
              <div className="model-menu-vacio">Sin modelos instalados</div>
            )}
            {modelos.map(m => (
              <button
                key={m}
                type="button"
                role="option"
                aria-selected={m === data?.currentModel}
                className="model-menu-item"
                data-activo={m === data?.currentModel ? 'true' : 'false'}
                onClick={() => { setMenuAbierto(false); onModelo(m); }}
              >
                <span className="model-menu-nombre">{m}</span>
                {m === data?.currentModel && <Icon name="check" size={14} />}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="topbar-spacer" />

      {enChat && (
        <div className="inline acciones-chat" style={{ gap: 2 }}>
          <IconButton onClick={onFavorito} aria-label="Marcar como favorito" title="Favorito">
            <Icon name="star" size={16} />
          </IconButton>
          <IconButton onClick={onRenombrar} aria-label="Renombrar conversación" title="Renombrar">
            <Icon name="edit" size={16} />
          </IconButton>
          <IconButton onClick={onExportar} aria-label="Exportar conversación" title="Exportar">
            <Icon name="download" size={16} />
          </IconButton>
          <IconButton onClick={onBorrar} aria-label="Mover a la papelera" title="Mover a la papelera">
            <Icon name="trash" size={16} />
          </IconButton>
        </div>
      )}

      <motion.button
        className="chip"
        onClick={onEstadoMotor}
        whileTap={{ scale: .96 }}
        transition={spring}
        title="Estado del motor local"
      >
        <span
          style={{
            width: 7, height: 7, borderRadius: '50%',
            background: data?.engine?.online ? 'var(--ok)' : 'var(--faint)',
            boxShadow: data?.engine?.online ? '0 0 8px var(--ok)' : 'none',
          }}
        />
        <span className="hide-xs">{data?.engine?.online ? 'Local' : 'Detenido'}</span>
      </motion.button>

      <IconButton onClick={onPalette} aria-label="Abrir paleta de comandos" title="Comandos (Ctrl+K)">
        <Icon name="search" size={16} />
      </IconButton>


      <div className="avatar" title="MATEO, en tu equipo" aria-hidden="true">M</div>
    </header>
  );
}
