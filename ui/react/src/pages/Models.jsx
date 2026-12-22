import { useMemo, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { Icon } from '../components/Icon.jsx';
import { Button, Chip, Panel, spring, subir } from '../components/ui.jsx';
// [1.7.66] Tarjeta de velocidad medida en esta máquina.
import { SpeedTestCard } from '../components/SpeedTestCard.jsx';
import { bridge } from '../lib/bridge.js';
import { acciones, useStore } from '../lib/store.js';

/**
 * Catálogo de modelos.
 *
 * La tarjeta no dice «Instalar» cuando ya está descargada: dice «Instalado».
 * Es la diferencia entre una interfaz que informa y una que obliga a recordar
 * qué hiciste la última vez.
 */

const FILTROS = [
  { id: 'todos', texto: 'Todos' },
  { id: 'light', texto: 'Ligero' },
  { id: 'general', texto: 'General' },
  { id: 'coder', texto: 'Código' },
  { id: 'reasoning', texto: 'Razonamiento' },
  { id: 'vision', texto: 'Visión' },
  { id: 'uncensored', texto: 'Sin filtro' },
];

// Modelos de voz (whisper.cpp local). El estado solo trae el estado de
// `tiny` (`data.voice`, de `services/voice.py:voice_status`); de `base` se
// conocen tamaño y descripción fijos, y el backend avisa si ya está
// instalado cuando se pulsa Instalar.
const MODELOS_VOZ = [
  { id: 'tiny', etiqueta: 'Whisper tiny (voz)', tamano: '≈74 MB', nota: 'Dictado en español, local y sin internet. El más ligero.' },
  { id: 'base', etiqueta: 'Whisper base (voz)', tamano: '≈141 MB', nota: 'Entiende mejor con ruido de fondo. El doble de descarga.' },
];

/**
 * Aviso que solo aparece en la pestaña «Sin filtro». No bloquea la instalación
 * —el usuario ha pedido explícitamente esta categoría—, pero deja escrito qué
 * es un modelo abliterado, porque la diferencia con el resto del catálogo no
 * se ve en la tarjeta: mismo tamaño, misma licencia, mismo botón.
 */
function AvisoSinFiltro() {
  return (
    <div className="aviso">
      <Icon name="shield" size={16} />
      <div>
        <b>Modelos sin filtro de contenido (18+)</b>
        Son las mismas bases Qwen2.5 y Qwen3 del catálogo, «abliteradas»: se les ha
        quitado la dirección de rechazo del modelo alineado. Responden a peticiones que
        el modelo normal esquiva y pueden producir texto explícito, vulgar o
        simplemente incorrecto sin avisar.
        <small>
          MATEO no cambia por esto su prompt ni sus herramientas: el modelo sigue
          recibiendo las mismas reglas. Úsalos bajo tu responsabilidad y no los dejes
          instalados en un equipo compartido con menores.
        </small>
      </div>
    </div>
  );
}

export function Models({ data }) {
  const { progress, hf } = useStore();
  const [filtro, setFiltro] = useState('todos');
  const [busqueda, setBusqueda] = useState('');
  const [repo, setRepo] = useState('');

  const catalogo = data?.catalog || [];
  const instalados = new Set(data?.installedCatalog || []);
  // RAM real del equipo, en GB. Si el backend no la manda (modo demo antiguo)
  // se queda en 0 y simplemente no se pinta el aviso: mejor no avisar que
  // avisar mal.
  const ram = Number(data?.hardware?.ram_gb) || 0;

  /** 'no' si el modelo no entra ni en RAM, 'justo' si entra al límite. */
  function ajuste(modelo) {
    if (!ram) return '';
    if (modelo.min_ram_gb > ram) return 'no';
    if (modelo.min_ram_gb > ram * .85) return 'justo';
    return '';
  }

  const visibles = useMemo(() => {
    return catalogo.filter(c => filtro === 'todos' || c.kind === filtro);
  }, [catalogo, filtro]);

  const recomendado = catalogo.find(c => c.id === data?.recommended?.general);

  /**
   * Insignia de verificación de integridad de un modelo instalado (1.6.1).
   * `data.modelVerification` viene del backend por nombre de archivo:
   * «verificado» (SHA-256 comprobado contra un hash publicado), «sin
   * verificar» (HuggingFace no publicó hash: solo estructura GGUF) o nada
   * (desconocido: instalado antes de la 1.6.1 o importado a mano).
   */
  function insigniaVerificacion(archivo) {
    const v = data?.modelVerification?.[archivo];
    if (!v) return null;
    if (v.estado === 'verificado') {
      return <span className="badge badge-ok"><Icon name="check" size={10} /> SHA-256 verificado</span>;
    }
    if (v.estado === 'sin_verificar') {
      return <span className="badge badge-warn">Sin verificación SHA-256</span>;
    }
    return <small style={{ color: 'var(--muted)' }}>Verificación no registrada</small>;
  }

  return (
    <div className="page">
      <div className="page-inner">
        <motion.div className="pagehead" {...subir}>
          <div>
            <span className="kicker">Motor local</span>
            <h1>Modelos</h1>
            <p>Elige qué inteligencia se ejecuta en este equipo. Solo salen las descargas que tú pidas.</p>
          </div>
          <div className="pagehead-actions">
            <Button onClick={() => bridge.importRuntime()}>
              <Icon name="download" size={15} /> Importar llama-server
            </Button>
            <Button variant="primary" onClick={() => bridge.importModel()}>
              <Icon name="plus" size={15} /> Importar GGUF
            </Button>
          </div>
        </motion.div>

        {recomendado && (
          <motion.div {...subir} transition={{ ...subir.transition, delay: .04 }}>
            <Panel
              className="card"
              style={{
                marginBottom: 18,
                borderColor: 'var(--accent-line)',
              }}
            >
              <div className="inline" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
                <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 4 }}>
                  <span className="badge">Recomendado para tu equipo</span>
                  <b style={{ fontSize: 17, marginTop: 4 }}>{recomendado.label}</b>
                  <small style={{ color: 'var(--muted)', fontSize: 13 }}>{recomendado.note}</small>
                </div>
                <Button
                  variant={instalados.has(recomendado.id) ? 'default' : 'primary'}
                  onClick={() => {
                    if (instalados.has(recomendado.id)) {
                      bridge.setModel(String(recomendado.target || recomendado.label).replace(/\.gguf$/, ''));
                      acciones.toast('Modelo activado');
                    } else {
                      bridge.installCatalog(recomendado.id);
                    }
                  }}
                >
                  {instalados.has(recomendado.id) ? 'Usar' : `Instalar · ${recomendado.size_gb} GB`}
                </Button>
              </div>
            </Panel>
          </motion.div>
        )}

        {(data?.tablaRequisitos || []).length > 0 && (
          <Panel className="card" style={{ marginBottom: 18 }}>
            <div className="card-head">
              <b>Qué necesita tu PC según el tamaño del modelo</b>
              <small>Sin GPU también corre: en CPU, más lento</small>
            </div>
            <div style={{ display: 'grid', gap: 8 }}>
              {data.tablaRequisitos.map(f => (
                <div key={f.id} className="row" style={{ padding: '10px 2px' }}>
                  <div className="row-label">
                    <b>{f.label}</b>
                    <small>
                      {String(f.size_gb).replace('.', ',')} GB de descarga · RAM mínima {f.ram_min_gb} GB ·
                      recomendada {f.ram_recomendada_gb} GB · GPU completa ≈{String(f.vram_gpu_completa_gb).replace('.', ',')} GB de VRAM
                    </small>
                  </div>
                  <span className="badge badge-muted">CPU: sí</span>
                </div>
              ))}
            </div>
            <p style={{ margin: '10px 0 0', fontSize: 13, color: 'var(--muted)' }}>
              La RAM mínima sale del catálogo real de MATEO. La VRAM de GPU completa es una
              estimación: el modelo entero más el contexto. Si tu tarjeta tiene menos, MATEO
              reparte el trabajo entre GPU y CPU; no hace falta cambiar de PC para empezar.
            </p>
          </Panel>
        )}

        <SpeedTestCard data={data} />

        <div className="inline" style={{ justifyContent: 'space-between', margin: '4px 0 14px' }}>
          <div className="inline" style={{ gap: 6 }}>
            {FILTROS.map(f => (
              <Chip key={f.id} activo={filtro === f.id} onClick={() => setFiltro(f.id)}>
                {f.texto}
              </Chip>
            ))}
          </div>
          <span className="mono">{visibles.length} modelos</span>
        </div>

        {filtro === 'uncensored' && <AvisoSinFiltro />}

        <div className="grid-cards">
          <AnimatePresence mode="popLayout">
            {visibles.map((modelo, i) => {
              const yaEsta = instalados.has(modelo.id);
              return (
                <motion.div
                  key={modelo.id}
                  layout
                  initial={{ opacity: 0, y: 12 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, scale: .97 }}
                  transition={{ ...spring, delay: Math.min(i * .03, .18) }}
                  whileHover={{ y: -3 }}
                >
                  <div className="catalog-card glass" style={{ height: '100%' }}>
                    <div className="inline" style={{ justifyContent: 'space-between' }}>
                      <div className="inline" style={{ gap: 6 }}>
                        <span className="badge badge-muted">{modelo.family}</span>
                        {modelo.uncensored && <span className="badge badge-warn">18+</span>}
                        {modelo.default_first && <span className="badge badge-ok">Ligero por defecto</span>}
                      </div>
                      <div className="inline" style={{ gap: 6 }}>
                        {ajuste(modelo) === 'no' && <span className="badge badge-warn">No cabe</span>}
                        {ajuste(modelo) === 'justo' && <span className="badge badge-muted">Va justo</span>}
                        {yaEsta && <span className="badge badge-ok"><Icon name="check" size={10} /> Instalado</span>}
                      </div>
                    </div>
                    <h3>{modelo.label}</h3>
                    <p>{modelo.note}</p>
                    <div className="meta-row">
                      <span>{modelo.size_gb} GB</span>
                      <span className="sep">·</span>
                      <span>mín. {modelo.min_ram_gb} GB RAM</span>
                      {modelo.requisitos && (<>
                        <span className="sep">·</span>
                        <span>GPU ≈{String(modelo.requisitos.vram_gpu_completa_gb).replace('.', ',')} GB VRAM</span>
                        <span className="sep">·</span>
                        <span>CPU: sí</span>
                      </>)}
                      <span className="sep">·</span>
                      <span>{modelo.license}</span>
                    </div>
                    <div className="card-actions">
                      <Button
                        size="sm"
                        variant={yaEsta ? 'default' : 'primary'}
                        onClick={() => (yaEsta ? bridge.setModel(String(modelo.target || modelo.label).replace(/\.gguf$/, '')) : bridge.installCatalog(modelo.id))}
                      >
                        {yaEsta ? 'Usar este' : 'Instalar'}
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => bridge.openModelPage(modelo.repo)}>
                        Ficha
                      </Button>
                    </div>
                  </div>
                </motion.div>
              );
            })}
          </AnimatePresence>
        </div>

        {/* (1.7.17, D-B1) La tercera fila del catalogo se cortaba a mitad
            de frame sin ninguna senal de que hubiera mas abajo (solo la
            barra de desplazamiento). Este aviso es fijo al pie mientras
            se esta en la zona del catalogo y se va al llegar al final;
            es texto plano sobre fondo solido, sin degradado. */}
        {visibles.length > 6 && (
          <div className="mas-abajo" aria-hidden="true">
            <Icon name="chevron" size={13} />
            Hay más modelos abajo
          </div>
        )}

        {visibles.length === 0 && (
          <motion.div className="vacio" {...subir}>
            <span className="vacio-ico"><Icon name="search" size={22} /></span>
            <b>Sin resultados en esta categoría</b>
            <p>Ningún modelo en esta categoría. Prueba con otro filtro.</p>
          </motion.div>
        )}

        <AnimatePresence>
          {progress && (
            <motion.div
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              style={{ marginTop: 18 }}
            >
              <Panel className="card">
                <div className="inline" style={{ justifyContent: 'space-between', marginBottom: 8 }}>
                  <b style={{ fontSize: 13 }}>{progress.label || 'Descargando'}</b>
                  <span className="mono">{progress.text || ''}</span>
                </div>
                <div className="progress">
                  <motion.i
                    animate={{ width: `${progress.percent || 0}%` }}
                    transition={{ type: 'spring', stiffness: 120, damping: 22 }}
                    style={{ width: 0 }}
                  />
                </div>
              </Panel>
            </motion.div>
          )}
        </AnimatePresence>

        <Panel className="card" style={{ marginTop: 18 }}>
          <div className="card-head">
            <b>Modelos instalados</b>
            <small>{data?.models?.length || 0} en disco</small>
          </div>
          <div style={{ display: 'grid', gap: 8 }}>
            {(data?.modelDetails || []).length === 0 && (
              <p className="mono">Todavía no hay ninguno. Instala uno del catálogo.</p>
            )}
            {(data?.modelDetails || []).map(m => (
              <div key={m.name} className="row" style={{ padding: '10px 2px' }}>
                <div className="row-label">
                  <b className="mono" style={{ fontSize: 12 }}>{m.name}</b>
                  <small>{m.size_gb} GB · {m.architecture || 'gguf'} · {m.valid ? 'válido' : 'incompleto'}</small>
                  {insigniaVerificacion(m.file)}
                </div>
                <div className="inline" style={{ gap: 6 }}>
                  <Button size="sm" onClick={() => bridge.setModel(m.name)}>Usar</Button>
                  <Button
                    size="sm"
                    variant="danger"
                    aria-label={`Borrar el modelo ${m.name}`}
                    title={`Borrar ${m.name}`}
                    onClick={() => bridge.deleteModel(m.name)}
                  >
                    <Icon name="trash" size={14} />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        </Panel>

        {/* [1.5.0 voz] Modelos de voz (dictado local con whisper.cpp).
            Antes `bridge.installVoiceModel` existía pero ningún componente lo
            llamaba y la página no tenía sección de voz: la única forma de
            instalarlo era que el micrófono fallara. El estado llega en
            `data.voice` (`_voice_state` en `webstudio.py`). */}
        <Panel className="card" style={{ marginTop: 18 }}>
          <div className="card-head">
            <b>Voz · dictado local</b>
            {data?.voice?.ready
              ? <span className="badge badge-ok"><Icon name="check" size={10} /> Listo para dictar</span>
              : <small>whisper.cpp · 100 % local</small>}
          </div>
          <p style={{ margin: '0 0 10px', fontSize: 13, color: 'var(--muted)' }}>
            Para dictar con el micrófono hace falta el motor whisper.cpp (~9 MB) y un
            modelo de voz. Se descarga una sola vez; después la transcripción es
            local y sin internet. Sin modelo instalado, el micrófono avisa y te
            trae aquí.
          </p>
          {!data?.voice?.ready && (
            <p style={{ margin: '0 0 10px', fontSize: 13, color: 'var(--muted)' }}>
              {data?.voice?.installed && !data?.voice?.binary_installed
                ? 'El modelo tiny ya está descargado, pero falta el motor whisper.cpp: se instala solo al pulsar Instalar.'
                : 'Todavía no hay ningún modelo de voz instalado.'}
            </p>
          )}
          <div style={{ display: 'grid', gap: 8 }}>
            {MODELOS_VOZ.map(m => {
              // [1.7.40] Cada fila mira SU modelo (tiny o base), no solo tiny.
              const yaEsta = Boolean(data?.voice?.models?.[m.id]?.installed)
                || (m.id === 'tiny' && Boolean(data?.voice?.installed));
              const faltaMotor = yaEsta && !data?.voice?.binary_installed;
              return (
                <div key={m.id} className="row" style={{ padding: '10px 2px' }}>
                  <div className="row-label">
                    <b>{m.etiqueta}</b>
                    <small>{m.nota}</small>
                  </div>
                  <div className="inline" style={{ gap: 6 }}>
                    {yaEsta && <span className="badge badge-ok"><Icon name="check" size={10} /> Instalado</span>}
                    <Button
                      size="sm"
                      variant={yaEsta && !faltaMotor ? 'default' : 'primary'}
                      disabled={yaEsta && !faltaMotor}
                      onClick={() => bridge.installVoiceModel(m.id)}
                    >
                      {faltaMotor ? 'Instalar motor · ≈9 MB'
                        : yaEsta ? 'Instalado' : `Instalar · ${m.tamano}`}
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        </Panel>

        <Panel className="card" style={{ marginTop: 18 }}>
          <div className="card-head">
            <b>Buscar en Hugging Face</b>
            <small>Catálogo abierto</small>
          </div>
          <p style={{ margin: '0 0 10px', fontSize: 13, color: 'var(--muted)' }}>
            Cualquier modelo GGUF publicado, también los que salgan después de esta versión.
            MATEO muestra el tamaño y la licencia antes de descargar nada.
          </p>
          <div className="inline" style={{ flexWrap: 'nowrap' }}>
            <input
              className="field"
              value={busqueda}
              onChange={e => setBusqueda(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') bridge.browseHuggingFace(busqueda); }}
              placeholder="Ej.: Qwen3, Mistral, Gemma, DeepSeek…"
            />
            <Button variant="primary" onClick={() => bridge.browseHuggingFace(busqueda)}>Buscar</Button>
          </div>
          {hf.status && <p className="mono" style={{ marginTop: 10 }}>{hf.status}</p>}

          {hf.results.length > 0 && (
            <div style={{ display: 'grid', gap: 6, marginTop: 10 }}>
              {hf.results.slice(0, 12).map(r => (
                <div key={r.id || r.repo} className="row" style={{ padding: '9px 2px' }}>
                  <div className="row-label">
                    <b className="mono" style={{ fontSize: 12 }}>{r.id || r.repo}</b>
                    <small>{r.downloads ? `${r.downloads} descargas` : r.license || ''}</small>
                  </div>
                  <Button
                    size="sm"
                    onClick={() => {
                      setRepo(r.id || r.repo);
                      bridge.listRepoFiles(r.id || r.repo);
                    }}
                  >
                    Ver archivos
                  </Button>
                </div>
              ))}
            </div>
          )}

          {hf.files.length > 0 && (
            <div style={{ marginTop: 12 }}>
              <p className="mono" style={{ marginBottom: 6 }}>{repo || hf.repo}</p>
              <div style={{ display: 'grid', gap: 6 }}>
                {hf.files.slice(0, 10).map(f => (
                  <div key={f.name || f} className="row" style={{ padding: '8px 2px' }}>
                    <div className="row-label">
                      <b className="mono" style={{ fontSize: 12 }}>{f.name || f}</b>
                      {f.size_gb && <small>{f.size_gb} GB</small>}
                    </div>
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() => bridge.installRepoFile(repo || hf.repo, f.name || f)}
                    >
                      Instalar
                    </Button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}
