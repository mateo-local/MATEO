import { useEffect, useRef, useState } from 'react';
import { bridge, on } from '../lib/bridge.js';
import { acciones } from '../lib/store.js';
import { Icon } from './Icon.jsx';

/**
 * Botón de micrófono (entrada de voz) — [1.5.0 voz].
 *
 * Flujo: pulsar → el backend graba del micrófono con QAudioSource;
 * pulsar otra vez → para, transcribe en local con whisper.cpp y el texto
 * llega por la señal `voiceTranscribed`. Sin micrófono, sin binario o sin
 * modelo, el backend emite `failed` y el store ya lo muestra como aviso:
 * aquí solo se vuelve al estado inicial, nada se rompe.
 *
 * El texto transcrito se inserta en el compositor desde aquí porque el
 * `textarea` es estado local de `Composer.jsx`: se escribe con el setter
 * nativo y se dispara un evento `input` para que React lo recoja como si
 * lo hubiera tecleado el usuario. Así `Chat.jsx` solo añade el import y
 * esta etiqueta, sin tocar el compositor.
 */

function insertarEnCompositor(texto) {
  const area = document.querySelector('textarea[aria-label="Mensaje"]');
  const limpio = String(texto || '').trim();
  if (!area || !limpio) return;
  const actual = area.value || '';
  const nuevo = actual.trim() ? `${actual.trimEnd()} ${limpio}` : limpio;
  const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
  setter?.call(area, nuevo);
  area.dispatchEvent(new Event('input', { bubbles: true }));
  area.focus();
  area.setSelectionRange(nuevo.length, nuevo.length);
}

export function MicButton() {
  // idle | recording | transcribing
  const [estado, setEstado] = useState('idle');
  // Error del último intento de dictado: { texto, instalable }. Solo se
  // enseña cuando falló grabar o transcribir; en reposo no hay nada que
  // explicar.
  const [errorVoz, setErrorVoz] = useState(null);
  const estadoRef = useRef('idle');
  useEffect(() => { estadoRef.current = estado; }, [estado]);
  // Se marca en la misma pulsación, antes de llamar al backend: si `failed`
  // llega en ese mismo turno (antes de que React repinte y sincronice
  // `estadoRef`), el error no se pierde.
  const esperandoRef = useRef(false);

  useEffect(() => {
    const quitarTexto = on('voiceTranscribed', texto => {
      esperandoRef.current = false;
      setEstado('idle');
      setErrorVoz(null);
      insertarEnCompositor(texto);
    });
    // Un `failed` mientras se graba o transcribe (sin micrófono, sin
    // modelo, grabación vacía…) devuelve el botón a reposo. El aviso
    // concreto ya lo muestra el store, pero aquí además se deja el camino a
    // la instalación: antes el único gesto posible era pulsar otra vez el
    // micrófono y volver a fallar igual. Si falta el modelo o el motor, el
    // botón instala el modelo tiny (~74 MB) directamente; si es otra cosa
    // (sin micrófono, grabación vacía), solo se enseña el error.
    const quitarFallo = on('failed', texto => {
      if (estadoRef.current === 'idle' && !esperandoRef.current) return;
      esperandoRef.current = false;
      setEstado('idle');
      const msg = String(texto || '');
      const instalable = /modelo de voz|motor de voz|whisper|no est. instalad/i.test(msg);
      setErrorVoz({ texto: msg, instalable });
    });
    return () => { quitarTexto(); quitarFallo(); };
  }, []);

  function pulsar() {
    if (estado === 'idle') {
      setErrorVoz(null);
      esperandoRef.current = true;
      setEstado('recording');
      bridge.startVoiceRecording();
    } else if (estado === 'recording') {
      esperandoRef.current = true;
      setEstado('transcribing');
      bridge.stopVoiceRecording();
    }
  }

  const grabando = estado === 'recording';
  const transcribiendo = estado === 'transcribing';
  const etiqueta = grabando
    ? 'Grabando… pulsa para parar y transcribir'
    : transcribiendo
      ? 'Transcribiendo…'
      : 'Dictar por voz';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 6, padding: '0 2px 6px' }}>
      {errorVoz && (
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 6, maxWidth: 340 }}>
          <span style={{ fontSize: 12, color: 'var(--danger)', textAlign: 'right' }}>{errorVoz.texto}</span>
          <span style={{ display: 'flex', gap: 6 }}>
            {errorVoz.instalable && (
              <button
                className="chip"
                onClick={() => { setErrorVoz(null); bridge.installVoiceModel('tiny'); }}
                title="Descargar el modelo de voz tiny (~74 MB) y el motor whisper.cpp"
              >
                <Icon name="download" size={13} />
                Instalar modelo de voz · ≈74 MB
              </button>
            )}
            <button className="chip" onClick={() => acciones.setPage('models')} title="Ver los modelos de voz en la pestaña Modelos">
              Ver en Modelos
            </button>
          </span>
        </div>
      )}
      <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: 8 }}>
      {(grabando || transcribiendo) && (
        <span style={{ fontSize: 12, color: grabando ? 'var(--danger)' : 'var(--muted)' }}>{etiqueta}</span>
      )}
      <button
        className="icon-btn"
        data-on={grabando ? 'true' : 'false'}
        onClick={pulsar}
        title={etiqueta}
        aria-label={etiqueta}
        disabled={transcribiendo}
        style={grabando ? { color: 'var(--danger)' } : undefined}
      >
        <Icon name={grabando ? 'stop' : 'mic'} size={16} />
      </button>
      </div>
    </div>
  );
}
