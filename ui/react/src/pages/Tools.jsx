import { useState } from 'react';
import { motion } from 'framer-motion';
import { Icon } from '../components/Icon.jsx';
import { Button, subir } from '../components/ui.jsx';
import { bridge, esDemo } from '../lib/bridge.js';
import { acciones } from '../lib/store.js';

/**
 * Herramientas y Memoria (1.7.52): pantalla propia, como en la imagen
 * Nexo que aprobó Mateo, ya no dentro de la bienvenida.
 *
 * Todo es real: Resumir, Traducir e Ideas dejan el texto listo en el
 * compositor del chat para que Mateo pegue lo suyo y envíe; el resto
 * navega a su página. La memoria lee `data.memories` del estado real
 * del backend y usa el puente existente (addMemory, editMemory,
 * deleteMemory): en la app real jamás se inventa un recuerdo; en modo
 * demostración los ejemplos se etiquetan como tales.
 */

const HERRAMIENTAS = [
  {
    icono: 'book',
    titulo: 'Resumir',
    texto: 'Textos y documentos en puntos claros.',
    accion: () => acciones.usarHerramienta('Resume este texto en puntos claros: '),
  },
  {
    icono: 'languages',
    titulo: 'Traducir',
    texto: 'Traducción clara, sin salir de tu PC.',
    accion: () => acciones.usarHerramienta('Traduce este texto al español: '),
  },
  {
    icono: 'bulb',
    titulo: 'Ideas',
    texto: 'Ideas claras para empezar algo nuevo.',
    dorado: true,
    accion: () => acciones.usarHerramienta('Dame ideas claras para: '),
  },
  {
    icono: 'search',
    titulo: 'Investigar a fondo',
    texto: 'Informe con fuentes leídas, solo con tu permiso.',
    accion: () => acciones.setPage('research'),
  },
  {
    icono: 'code',
    titulo: 'Developer',
    texto: 'Crea y corrige aplicaciones completas en local.',
    accion: () => acciones.setPage('developer'),
  },
  {
    icono: 'image',
    titulo: 'Imágenes',
    texto: 'Genera y transforma imágenes en tu equipo.',
    accion: () => acciones.setPage('images'),
  },
];

export function Tools({ data }) {
  const [nueva, setNueva] = useState('');
  const [busqueda, setBusqueda] = useState('');
  const [editando, setEditando] = useState(null);
  const memorias = Array.isArray(data?.memories) ? data.memories : [];
  const visibles = memorias.filter(m => !busqueda.trim()
    || String(m?.content ?? '').toLowerCase().includes(busqueda.trim().toLowerCase()));
  const demo = esDemo();

  const anadir = () => {
    if (!nueva.trim()) return;
    bridge.addMemory(nueva.trim());
    setNueva('');
  };

  return (
    <div className="page">
      <div className="page-inner tools-page">
        <motion.div className="pagehead" {...subir}>
          <div>
            <span className="kicker">Todo en tu equipo</span>
            <h1>Herramientas <em className="tools-em">y Memoria</em></h1>
            <p>Todo funciona en tu computadora. Tus datos nunca salen de este equipo.</p>
          </div>
        </motion.div>

        <div className="tools-grid tools-grid--pagina" aria-label="Herramientas">
          {HERRAMIENTAS.map(h => (
            <button
              key={h.titulo}
              type="button"
              className="tool-card"
              data-gold={h.dorado ? 'true' : undefined}
              onClick={h.accion}
            >
              <span className="ico"><Icon name={h.icono} size={20} /></span>
              <b>{h.titulo}</b>
              <small>{h.texto}</small>
            </button>
          ))}
        </div>

        <section className="memory-panel" aria-label="Memoria local">
          <div className="memory-head">
            <span className="ico"><Icon name="brain" size={20} /></span>
            <div>
              <h2>Memoria local</h2>
              <p>
                {memorias.length === 1
                  ? '1 recuerdo guardado solo en tu equipo.'
                  : `${memorias.length} recuerdos guardados solo en tu equipo.`}
                {' '}Se recuerda en todas las conversaciones y puedes borrarlo cuando quieras.
              </p>
            </div>
            <span className="memory-badge">100 % local</span>
          </div>

          {demo && (
            <p className="memory-demo">
              Modo demostración: estos recuerdos son de ejemplo. En la app real aquí va tu memoria de verdad.
            </p>
          )}

          <div className="memory-form">
            <input
              className="field"
              value={nueva}
              onChange={e => setNueva(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') anadir(); }}
              placeholder="Ej.: prefiero respuestas en español y código comentado"
              aria-label="Nuevo recuerdo"
            />
            <Button variant="primary" onClick={anadir} disabled={!nueva.trim()}>
              <Icon name="plus" size={14} /> Añadir
            </Button>
          </div>

          {memorias.length > 0 && (
            <input
              className="field memory-search"
              value={busqueda}
              onChange={e => setBusqueda(e.target.value)}
              placeholder="Buscar en tu memoria…"
              aria-label="Buscar en tu memoria"
            />
          )}

          {memorias.length === 0 ? (
            <p className="memory-empty">
              Todavía no hay recuerdos guardados. Añade el primero arriba o dile a Jarvis: «recuerda que…».
            </p>
          ) : visibles.length === 0 ? (
            <p className="memory-empty">Sin resultados para esa búsqueda.</p>
          ) : (
            <div className="memory-list">
              {visibles.map(m => (
                <div key={m.id} className="memory-row">
                  {editando?.id === m.id ? (
                    <>
                      <input
                        className="field"
                        value={editando.texto}
                        onChange={e => setEditando({ id: m.id, texto: e.target.value })}
                        onKeyDown={e => {
                          if (e.key === 'Enter' && editando.texto.trim()) {
                            bridge.editMemory(m.id, editando.texto.trim());
                            setEditando(null);
                          }
                        }}
                        aria-label="Editar recuerdo"
                      />
                      <Button
                        size="sm"
                        variant="primary"
                        disabled={!editando.texto.trim()}
                        onClick={() => { bridge.editMemory(m.id, editando.texto.trim()); setEditando(null); }}
                      >
                        Guardar
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setEditando(null)}>
                        Cancelar
                      </Button>
                    </>
                  ) : (
                    <>
                      <span className="memory-text">{m.content}</span>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Editar el recuerdo: ${m.content}`}
                        onClick={() => setEditando({ id: m.id, texto: m.content })}
                      >
                        <Icon name="edit" size={13} /> Editar
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Borrar el recuerdo: ${m.content}`}
                        onClick={() => bridge.deleteMemory(m.id)}
                      >
                        <Icon name="trash" size={13} /> Borrar
                      </Button>
                    </>
                  )}
                </div>
              ))}
            </div>
          )}

          <p className="memory-note">
            <b>100 % local.</b> Sin nube, sin cuentas y sin esperas de servidor.
            También por voz: «recuerda que…», «¿qué recuerdas de mí?», «olvida eso».
          </p>
        </section>
      </div>
    </div>
  );
}
