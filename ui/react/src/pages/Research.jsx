import { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { Icon } from '../components/Icon.jsx';
import { Button, Panel, subir } from '../components/ui.jsx';
import { Markdown } from '../lib/markdown.jsx';
import { bridge, on } from '../lib/bridge.js';
import { acciones } from '../lib/store.js';

/**
 * Investigar: pide un tema, busca en internet (DuckDuckGo), lee las
 * páginas encontradas y entrega un informe ordenado: resumen, puntos clave
 * y fuentes con su URL.
 *
 * Cómo se conecta: el botón llama al slot `investigate` de
 * `ui/webstudio.py`, que corre en un hilo y deja el informe en
 * `data.research` (lo pone `Backend.state()`); la página lo lee de ahí,
 * así el informe sobrevive al cambiar de página. Los botones de guardar
 * llaman a `exportResearch('md' | 'pdf' | 'docx')`: Python abre el diálogo
 * «Guardar como» y escribe el archivo con `services/export.py`.
 *
 * La búsqueda web tiene su propio interruptor en Ajustes (apagado por
 * defecto): si está apagada, la página lo dice claro y no se sale a
 * internet. Sin modelo instalado el informe es un resumen extractivo
 * (las frases de las fuentes más relacionadas con el tema); con modelo,
 * el modelo lo redacta con las fuentes como contexto.
 *
 * MODO DEMOSTRACIÓN: fuera de Qt (navegador normal, para diseñar) no hay
 * internet de verdad: se simula un informe corto etiquetado como tal.
 */
export function Research({ data }) {
  const [tema, setTema] = useState('');
  const [investigando, setInvestigando] = useState(false);
  const ultimoId = useRef(0);
  const websearch = Boolean(data?.settings?.websearch);
  const reporte = data?.research || null;

  // Cuando llega un informe nuevo (otro `id`), se acaba la espera. El `id`
  // es un contador del backend: sin él, investigar dos veces el mismo tema
  // en el mismo minuto no se notaría como cambio.
  useEffect(() => {
    if (reporte && reporte.id !== ultimoId.current) {
      ultimoId.current = reporte.id;
      setInvestigando(false);
    }
  }, [reporte]);

  // Si algo falla, el backend avisa por `failed` (el store ya lo muestra
  // como aviso): aquí solo hay que quitar la espera.
  useEffect(() => on('failed', () => setInvestigando(false)), []);

  function lanzar() {
    const limpio = tema.trim();
    if (!limpio || investigando || !websearch) return;
    setInvestigando(true);
    bridge.investigate(limpio);
  }

  return (
    <div className="page">
      <div className="page-inner" style={{ maxWidth: 860 }}>
        <motion.div className="pagehead" {...subir}>
          <div>
            <span className="kicker">Búsqueda web · DuckDuckGo</span>
            <h1>Investigar a fondo</h1>
            <p>Pide un tema y MATEO busca en internet, lee las fuentes y te entrega un informe con resumen, puntos clave y enlaces.</p>
          </div>
        </motion.div>

        {!websearch && (
          <Panel className="card" style={{ padding: 16, marginBottom: 12 }}>
            <div className="inline" style={{ justifyContent: 'space-between', gap: 12 }}>
              <div className="row-label">
                <b>La búsqueda web está apagada</b>
                <small>Investigar sale a internet, así que necesita su interruptor encendido.</small>
              </div>
              <Button onClick={() => acciones.setPage('settings')}>
                <Icon name="gear" size={14} /> Ir a Ajustes
              </Button>
            </div>
          </Panel>
        )}

        <Panel className="card" style={{ padding: 16, marginBottom: 12 }}>
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              className="field"
              style={{ flex: 1 }}
              value={tema}
              onChange={e => setTema(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') lanzar(); }}
              placeholder="¿Qué quieres investigar? Por ejemplo: café de especialidad en México"
              aria-label="Tema a investigar"
              disabled={investigando}
            />
            <Button
              variant="primary"
              onClick={lanzar}
              disabled={!tema.trim() || investigando || !websearch}
            >
              <Icon name="search" size={15} />
              {investigando ? 'Investigando…' : 'Investigar'}
            </Button>
          </div>
          {investigando && (
            <p style={{ margin: '10px 0 0', color: 'var(--muted)', fontSize: 13 }}>
              Buscando en internet y leyendo las fuentes… puede tardar unos segundos.
            </p>
          )}
        </Panel>

        {reporte && (
          <Panel className="card" style={{ padding: 18 }}>
            <div className="inline" style={{ justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
              <div className="row-label">
                <b>{reporte.tema}</b>
                <small>
                  {reporte.fecha}
                  {reporte.redactado_por === 'modelo'
                    ? ' · Redactado por el modelo local'
                    : ' · Resumen extractivo (sin modelo instalado)'}
                </small>
              </div>
              <div className="inline" style={{ gap: 6 }}>
                <Button size="sm" onClick={() => bridge.exportResearch('md')}>
                  <Icon name="download" size={13} /> Markdown
                </Button>
                <Button size="sm" onClick={() => bridge.exportResearch('pdf')}>
                  <Icon name="download" size={13} /> PDF
                </Button>
                <Button size="sm" onClick={() => bridge.exportResearch('docx')}>
                  <Icon name="download" size={13} /> Word
                </Button>
              </div>
            </div>
            <div style={{ marginTop: 12 }}>
              <Markdown texto={reporte.markdown} />
            </div>
            <p style={{ margin: '14px 0 0', color: 'var(--muted)', fontSize: 12 }}>
              El informe también quedó guardado como mensaje en el chat actual.
            </p>
          </Panel>
        )}

        {!reporte && !investigando && (
          <p style={{ color: 'var(--muted)', fontSize: 13, textAlign: 'center', marginTop: 24 }}>
            Todavía no hay ninguna investigación. Escribe un tema arriba y pulsa Investigar.
          </p>
        )}
      </div>
    </div>
  );
}
