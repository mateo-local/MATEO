import { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Background } from './components/Background.jsx';
import { Sidebar, SidebarMovil } from './components/Sidebar.jsx';
import { Topbar } from './components/Topbar.jsx';
import { ErrorBoundary } from './components/ErrorBoundary.jsx';
import { RenameDialog } from './components/ui.jsx';
import { Chat } from './components/Chat.jsx';
import { CommandPalette, Toasts } from './components/CommandPalette.jsx';
import { Models } from './pages/Models.jsx';
import { VoiceChat } from './pages/VoiceChat.jsx';
import { Images } from './pages/Images.jsx';
import { Developer } from './pages/Developer.jsx';
// [1.6.0 investigar] Pagina propia para investigar a fondo.
import { Research } from './pages/Research.jsx';
// [1.7.52] Herramientas y Memoria en pantalla aparte.
import { Tools } from './pages/Tools.jsx';
import { Settings } from './pages/Settings.jsx';
import { Trash } from './pages/Trash.jsx';
// [1.7.66] Ayuda local y tutorial de tres pasos.
import { Help } from './pages/Help.jsx';
import { Tutorial } from './components/Tutorial.jsx';
import { Onboarding } from './pages/Onboarding.jsx';
import { bridge } from './lib/bridge.js';
import { acciones, arrancar, useStore } from './lib/store.js';

/** Observa un media query. Devuelve true mientras se cumpla. */
function useMediaQuery(consulta) {
  const [cumple, setCumple] = useState(() => window.matchMedia(consulta).matches);
  useEffect(() => {
    const mq = window.matchMedia(consulta);
    const alCambiar = e => setCumple(e.matches);
    mq.addEventListener('change', alCambiar);
    return () => mq.removeEventListener('change', alCambiar);
  }, [consulta]);
  return cumple;
}



export default function App() {
  const { data, listo, page, drawer, palette, toasts, onboardingOmitido, tutorialAbierto, editando, creandoChat, voiceChat, errorPuente } = useStore();
  const [ocupado, setOcupado] = useState(false);
  const [busqueda, setBusqueda] = useState('');
  const [renombrando, setRenombrando] = useState(null);
  const movil = useMediaQuery('(max-width: 760px)');

  useEffect(() => { arrancar(); }, []);

  // [1.7.50] Cada página empieza arriba: al cambiar de página el
  // scroll anterior dejaba la escena Jarvis cortada por arriba.
  useEffect(() => {
    document.querySelectorAll('.page').forEach(el => { el.scrollTop = 0; });
  }, [page]);

  // [1.7.28] Clic en la píldora flotante de Jarvis (ventana Qt):
  // trae la página Jarvis y pide abrir el HUD.
  useEffect(() => {
    const abrir = () => acciones.pedirHudJarvis();
    window.addEventListener('mateo:abrir-jarvis', abrir);
    return () => window.removeEventListener('mateo:abrir-jarvis', abrir);
  }, []);

  // Al volver a la ventana se refresca el estado: el motor puede haber
  // cambiado por fuera (una descarga, un modelo borrado a mano).
  useEffect(() => {
    const alVolver = () => bridge.refreshState();
    window.addEventListener('focus', alVolver);
    return () => window.removeEventListener('focus', alVolver);
  }, []);

  // Al volver a la ventana se refresca el estado: el motor puede haber
  // cambiado por fuera (una descarga, un modelo borrado a mano).
  useEffect(() => {
    const alVolver = () => bridge.refreshState();
    window.addEventListener('focus', alVolver);
    return () => window.removeEventListener('focus', alVolver);
  }, []);

  // Atajos globales. Se registran una vez y no dependen del foco.
  useEffect(() => {
    function teclas(evento) {
      const meta = evento.ctrlKey || evento.metaKey;
      if (meta && evento.key.toLowerCase() === 'k') {
        evento.preventDefault();
        acciones.setPalette(!palette);
      }
      if (meta && evento.key.toLowerCase() === 'n') {
        evento.preventDefault();
        acciones.nuevaConversacion();
      }
      // [1.7.53] Ctrl+B abre/esconde el menú lateral.
      if (meta && evento.key.toLowerCase() === 'b') {
        evento.preventDefault();
        acciones.alternarMenu();
      }
      if (evento.key === 'Escape') {
        // [1.7.66] Esc salta el tutorial (cuenta como visto).
        if (tutorialAbierto) acciones.cerrarTutorial();
        else if (palette) acciones.setPalette(false);
        else if (drawer) acciones.setDrawer(false);
        else if (editando !== null) acciones.setEditando(null);
        // [1.6.0 voz] Esc para la conversación por voz: es la forma
        // rápida de pararla sin buscar el botón. Va después de
        // paleta/menú/edición, que son gestos más locales.
        else if (voiceChat && voiceChat.state !== 'parado') bridge.stopVoiceChat();
        // [1.7.53] Esc también esconde el menú abierto (después de la
        // voz: parar a Jarvis manda sobre esconder el menú).
        else if (!movil && data?.settings?.menu_oculto === false) acciones.setMenuOculto(true);
      }
    }
    window.addEventListener('keydown', teclas);
    return () => window.removeEventListener('keydown', teclas);
  }, [palette, drawer, editando, voiceChat, movil, tutorialAbierto, data?.settings?.menu_oculto]);

  // [1.7.50] Si el puente real no conecta, se dice claro y se
  // reintenta; nunca se enseñan datos de demostración como reales.
  if (errorPuente) {
    return (
      <>
        <Background />
        <div style={{ position: 'relative', display: 'grid', placeItems: 'center', height: '100dvh', padding: 24 }}>
          <div className="card" style={{ maxWidth: 520, padding: 28, textAlign: 'center' }}>
            <div className="brand-mark" style={{ margin: '0 auto 16px' }}>M</div>
            <h1 style={{ fontSize: 22, margin: '0 0 10px' }}>No se pudo conectar con el motor local</h1>
            <p style={{ color: 'var(--muted)', lineHeight: 1.6, margin: '0 0 20px' }}>{errorPuente}</p>
            <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>
              Reintentar
            </button>
          </div>
        </div>
      </>
    );
  }

  if (!listo || !data) {
    return (
      <>
        <Background />
        <div style={{ position: 'relative', display: 'grid', placeItems: 'center', height: '100dvh' }}>
          <motion.div
            className="brand-mark"
            animate={{ scale: [1, 1.06, 1], opacity: [.7, 1, .7] }}
            transition={{ duration: 1.6, repeat: Infinity, ease: 'easeInOut' }}
          >
            M
          </motion.div>
        </div>
      </>
    );
  }

  const primeraVez = Boolean(data.firstRun) && !onboardingOmitido;

  // [1.7.66] Tutorial del primer arranque: sale una vez, cuando la
  // bienvenida ya no tapa la pantalla (modelo instalado u omitida).
  // Saltarlo o terminarlo lo marca como visto en el motor.
  const mostrarTutorial = tutorialAbierto
    || (data.settings?.tutorial_visto === false && !primeraVez);

  const sidebar = (
    <Sidebar
      data={data}
      page={page}
      busqueda={busqueda}
      onBusqueda={setBusqueda}
      onPage={acciones.setPage}
      onNueva={() => acciones.nuevaConversacion()}
      creando={creandoChat}
      onAbrirChat={id => { bridge.openChat(id); acciones.setPage('chat'); }}
      onCerrar={() => acciones.setDrawer(false)}
      onEsconder={() => {
        acciones.setMenuOculto(true);
        // El foco no puede quedarse dentro de un menú escondido.
        requestAnimationFrame(() => document.querySelector('.menu-btn')?.focus());
      }}
      movil={movil}
      oculto={!movil && (data.settings?.menu_oculto ?? true)}
    />
  );

  // [1.7.53] Menú escondido por defecto (pedido de Mateo): la barra
  // lateral no se ve hasta pulsar el botón de la cabecera, y el
  // estado se recuerda en settings.json.
  const menuOculto = !movil && (data.settings?.menu_oculto ?? true);

  return (
    <>
      <Background />

      {primeraVez && <Onboarding data={data} />}

      {mostrarTutorial && <Tutorial />}

      <div className="app" data-menu={menuOculto ? 'oculto' : 'visible'}>
        {movil ? (
          <SidebarMovil abierto={drawer} onCerrar={() => acciones.setDrawer(false)}>
            {sidebar}
          </SidebarMovil>
        ) : sidebar}

        <div className="main">
          <Topbar
            data={data}
            page={page}
            menuOculto={menuOculto}
            movil={movil}
            onMenu={() => (movil ? acciones.setDrawer(true) : acciones.alternarMenu())}
            onModelo={m => bridge.setModel(m)}
            onPalette={() => acciones.setPalette(true)}
            onFavorito={() => bridge.favoriteChat(data.currentChat)}
            onRenombrar={() => {
              if (!data.currentChat) return;
              const chat = data.chats?.find(c => c.id === data.currentChat);
              setRenombrando({ id: data.currentChat, titulo: chat?.title || '' });
            }}
            onExportar={() => bridge.exportChat(data.currentChat)}
            onBorrar={() => bridge.trashChat(data.currentChat)}
            onEstadoMotor={() => acciones.setPage('settings')}
          />

          <div className="page-host">
            <AnimatePresence mode="wait" initial={false}>
              <motion.div
                key={page}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: .18, ease: [.32, .72, 0, 1] }}
                style={{ minHeight: 0, display: 'grid' }}
              >
                {/* [1.7.40] Sin esto, un error de render en cualquier
                    página dejaba la app en pantalla gris vacía. */}
                <ErrorBoundary clave={page} onVolver={() => acciones.setPage('chat')}>
                  {page === 'chat' && <Chat data={data} ocupado={ocupado} setOcupado={setOcupado} />}
                  {page === 'voiceChat' && <VoiceChat data={data} />}
                  {page === 'research' && <Research data={data} />}
                  {page === 'tools' && <Tools data={data} />}
                  {page === 'models' && <Models data={data} />}
                  {page === 'images' && <Images data={data} />}
                  {page === 'developer' && <Developer data={data} />}
                  {page === 'settings' && <Settings data={data} />}
                  {page === 'help' && <Help data={data} />}
                  {page === 'trash' && <Trash data={data} />}
                </ErrorBoundary>
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
      </div>

      <CommandPalette abierto={palette} onCerrar={() => acciones.setPalette(false)} />
      <AnimatePresence>
        {renombrando && (
          <RenameDialog
            titulo={renombrando.titulo}
            onGuardar={titulo => { bridge.renameChat(renombrando.id, titulo); setRenombrando(null); }}
            onCancelar={() => setRenombrando(null)}
          />
        )}
      </AnimatePresence>
      <Toasts lista={toasts} onQuitar={acciones.quitarToast} />
    </>
  );
}
