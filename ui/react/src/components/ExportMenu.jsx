import { useEffect, useRef, useState } from 'react';
import { bridge } from '../lib/bridge.js';
import { useStore } from '../lib/store.js';
import { Icon } from './Icon.jsx';
import { Button } from './ui.jsx';

/**
 * Menú para exportar el chat actual a PDF, Word o Excel.
 *
 * Cada botón llama a su slot del backend (`exportPdf`, `exportDocx` o
 * `exportXlsx`): Python abre el diálogo "Guardar como" y escribe el archivo
 * con `services/export.py`. El aviso de éxito o error llega por las señales
 * `notice` / `failed` que ya usa el resto de la app.
 *
 * Sin mensajes reales no hay nada que exportar: el borrador vive solo en
 * sesión (no en BD) y un chat vacío o con solo un borrador producía un
 * archivo con solo el título. Por eso el botón se desactiva cuando
 * `data.messages` (los mensajes guardados en BD) está vacío.
 *
 * El PDF usa DejaVu Sans empaquetada (ver `services/export.py`, V-12):
 * conserva acentos, griego, cirílico y símbolos comunes (✓ ★ → ❤ 😀); solo
 * los emojis que la fuente no trae (⭐ 🔥, CJK) se sustituyen por `?`. El
 * menú lo avisa tal cual antes de exportar.
 */
export function ExportMenu({ chatId, deshabilitado = false }) {
  const [abierto, setAbierto] = useState(false);
  const ref = useRef(null);
  const { data } = useStore();
  // Mensajes reales: los guardados en BD. El borrador no está aquí (vive en
  // sesión) y por eso no cuenta para exportar.
  const mensajesReales = data?.messages?.length || 0;
  const sinMensajes = mensajesReales === 0;

  useEffect(() => {
    if (!abierto) return;
    const cerrar = e => {
      if (ref.current && !ref.current.contains(e.target)) setAbierto(false);
    };
    document.addEventListener('mousedown', cerrar);
    return () => document.removeEventListener('mousedown', cerrar);
  }, [abierto]);

  const exportar = formato => {
    setAbierto(false);
    if (!chatId) return;
    // El diálogo "Guardar como" es nativo y bloquea el hilo: si se abre en
    // el mismo tick, React no llega a pintar el menú cerrado y el menú queda
    // detrás del diálogo. Se difiere la llamada al backend para que el menú
    // se cierre y se repinte antes de abrir el diálogo.
    setTimeout(() => {
      if (formato === 'pdf') bridge.exportPdf(chatId);
      else if (formato === 'docx') bridge.exportDocx(chatId);
      else bridge.exportXlsx(chatId);
    }, 50);
  };

  return (
    <div ref={ref} style={{ position: 'relative' }}>
      <Button
        variant="ghost"
        size="sm"
        onClick={() => setAbierto(v => !v)}
        disabled={deshabilitado || sinMensajes}
        title={sinMensajes ? 'No hay mensajes para exportar' : 'Exportar esta conversación a PDF, Word o Excel'}
        aria-label="Exportar conversación"
        aria-haspopup="true"
        aria-expanded={abierto}
      >
        <Icon name="download" size={15} />
        Exportar
      </Button>
      {abierto && (
        <div
          role="menu"
          style={{
            position: 'absolute',
            right: 0,
            bottom: 'calc(100% + 6px)',
            zIndex: 30,
            minWidth: 220,
            padding: 6,
            borderRadius: 'var(--r-md)',
            border: '1px solid var(--border)',
            background: 'var(--surface)',
            boxShadow: 'var(--shadow)',
          }}
        >
          <button className="chip" role="menuitem" style={{ display: 'block', width: '100%', textAlign: 'left', marginBottom: 4 }} onClick={() => exportar('pdf')}>
            PDF · documento para leer o imprimir
          </button>
          <button className="chip" role="menuitem" style={{ display: 'block', width: '100%', textAlign: 'left', marginBottom: 4 }} onClick={() => exportar('docx')}>
            Word · documento editable (.docx)
          </button>
          <button className="chip" role="menuitem" style={{ display: 'block', width: '100%', textAlign: 'left', marginBottom: 4 }} onClick={() => exportar('xlsx')}>
            Excel · tabla con un mensaje por fila (.xlsx)
          </button>
          <div style={{ padding: '6px 8px 2px', fontSize: 12, color: 'var(--muted)', lineHeight: 1.4 }}>
            El PDF conserva acentos, griego, cirílico y símbolos comunes (✓ ★ → ❤ 😀). Algunos emojis (⭐ 🔥) se muestran como «?». En Word y Excel se conserva todo.
          </div>
        </div>
      )}
    </div>
  );
}
