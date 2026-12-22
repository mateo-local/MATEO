import { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { Icon } from '../components/Icon.jsx';
import { Button, Panel, subir } from '../components/ui.jsx';
import { bridge, on } from '../lib/bridge.js';
import { useStore } from '../lib/store.js';

/**
 * Espacio de trabajo para código.
 *
 * Dos columnas: a la izquierda lo que se pide, a la derecha lo que devuelve.
 * La terminal va debajo porque es una herramienta de consulta, no el centro de
 * la pantalla.
 */
export function Developer({ data }) {
  const { dev } = useStore();
  const [tarea, setTarea] = useState('');
  const [comando, setComando] = useState('');
  const [appPrompt, setAppPrompt] = useState('');
  const [appTipo, setAppTipo] = useState('web');
  const [appNombre, setAppNombre] = useState('');
  // [1.7.3 vista previa] Último resultado de la vista previa (JSON que
  // emite el backend por la señal `previewResult`): null hasta pulsar
  // «Ver vista previa» o «Ejecutar». `stopped` limpia la vista.
  const [preview, setPreview] = useState(null);
  const [ejecutando, setEjecutando] = useState(false);
  // [1.7.3] El iframe lo inyecta el backend dentro de este contenedor
  // (ver `_inyectar_iframe_vista_previa` en ui/webstudio.py): en este
  // QtWebEngine la primera navegación de un iframe creado por el JS de la
  // propia página falla (página de error de red aunque el servidor ya
  // escucha y el guardia lo permite), mientras que el mismo iframe creado
  // por runJavaScript carga a la primera (verificado en la GUI 1.7.3).
  // React solo renderiza el contenedor vacío con este id estable.
  const contenedorRef = useRef(null);
  useEffect(() => on('previewResult', p => {
    if (p?.stopped) { setPreview(null); return; }
    setPreview(p || null);
    setEjecutando(false);
  }), []);

  const proyecto = data?.project || {};
  const hayProyecto = Boolean(proyecto.path || proyecto.name);
  const hayTarea = tarea.trim().length > 0;

  return (
    <div className="page">
      <div className="page-inner">
        <motion.div className="pagehead" {...subir}>
          <div>
            <span className="kicker">Espacio de trabajo</span>
            <h1>Developer</h1>
            <p>Analiza un repositorio, propone cambios y los aplica con revisión.</p>
          </div>
          <div className="pagehead-actions">
            <Button disabled={!hayProyecto} onClick={() => bridge.closeProject()}>Cerrar proyecto</Button>
            <Button variant="primary" onClick={() => bridge.openProject()}>
              <Icon name="folder" size={15} /> Abrir proyecto
            </Button>
          </div>
        </motion.div>

        <motion.div {...subir} transition={{ ...subir.transition, delay: .04 }}>
          <Panel className="card" style={{ marginBottom: 16 }}>
            <div className="inline" style={{ justifyContent: 'space-between' }}>
              <div className="inline" style={{ gap: 12 }}>
                <span
                  style={{
                    display: 'grid', placeItems: 'center', width: 40, height: 40,
                    borderRadius: 'var(--r-sm)', background: 'var(--accent-soft)', color: 'var(--accent)',
                  }}
                >
                  <Icon name="folder" size={18} />
                </span>
                <div className="row-label">
                  <b>{proyecto.name || 'Ningún proyecto abierto'}</b>
                  <small className="mono">{proyecto.path || 'Selecciona una carpeta para empezar'}</small>
                </div>
              </div>
              <div className="inline" style={{ gap: 10 }}>
                <span className="mono">{proyecto.files ? `${proyecto.files} archivos` : 'Sin proyecto'}</span>
                <span className="badge badge-warn" title="Las pruebas ejecutan el código del propio proyecto con tus permisos, sin sandbox. Solo para proyectos en los que confíes.">
                  <Icon name="shield" size={10} /> Ejecuta código del proyecto
                </span>
              </div>
            </div>
          </Panel>
        </motion.div>

        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))',
            gap: 16,
          }}
        >
          <motion.div {...subir} transition={{ ...subir.transition, delay: .08 }}>
            <Panel className="card" style={{ height: '100%' }}>
              <div className="card-head">
                <b>Describe la tarea</b>
                <span className="badge">MATEO Coder</span>
              </div>
              <textarea
                className="field"
                style={{ minHeight: 130, resize: 'vertical', lineHeight: 1.6 }}
                value={tarea}
                onChange={e => setTarea(e.target.value)}
                placeholder="Ejemplo: corrige el inicio de sesión, agrega pruebas y explica cada cambio…"
              />
              <div className="card-actions">
                <Button size="sm" disabled={!hayProyecto} onClick={() => bridge.analyzeProject()}>Analizar</Button>
                <Button size="sm" disabled={!hayProyecto || !hayTarea} onClick={() => bridge.developer(tarea, 'plan')}>Crear plan</Button>
                <Button size="sm" variant="primary" disabled={!hayProyecto || !hayTarea} onClick={() => bridge.developer(tarea, 'changes')}>
                  Generar cambios
                </Button>
                <Button size="sm" variant="ghost" onClick={() => bridge.stop()}>Detener</Button>
              </div>
            </Panel>
          </motion.div>

          <motion.div {...subir} transition={{ ...subir.transition, delay: .12 }}>
            <Panel className="card" style={{ height: '100%', display: 'grid', gap: 10 }}>
              <div className="card-head" style={{ marginBottom: 0 }}>
                <b>Actividad</b>
                <small>{dev.status}</small>
              </div>
              <pre className="output" style={{ minHeight: 130, maxHeight: 320 }}>
                {dev.output || 'Abre un proyecto y describe lo que quieres construir.'}
              </pre>
              <div className="card-actions">
                <Button size="sm" disabled={!hayProyecto} onClick={() => bridge.previewChanges()}>Ver diff</Button>
                <Button size="sm" disabled={!hayProyecto} onClick={() => bridge.runTests()}>Pruebas</Button>
                <Button size="sm" disabled={!hayProyecto} onClick={() => bridge.repairTests()}>Corregir fallos</Button>
                <Button size="sm" disabled={!hayProyecto} onClick={() => bridge.undoChanges()}>Deshacer</Button>
                <Button size="sm" variant="primary" disabled={!hayProyecto} onClick={() => bridge.applyAndTestChanges()}>
                  Aplicar y probar
                </Button>
              </div>
              <p style={{ margin: 0, fontSize: 12, color: 'var(--muted)' }}>
                «Pruebas» y «Aplicar y probar» ejecutan el código del propio proyecto
                (sus tests, su conftest.py, los scripts de package.json…) con tus
                permisos y con acceso a la red, sin aislamiento: MATEO no usa
                contenedores ni sandbox en Windows. Solo para proyectos en los que
                confíes; revisa el diff antes de aplicar. Nada se ejecuta solo por
                abrir un proyecto.
              </p>
            </Panel>
          </motion.div>
        </div>

        <motion.div {...subir} transition={{ ...subir.transition, delay: .16 }} style={{ marginTop: 16 }}>
          <Panel className="card">
            <div className="card-head">
              <b>Crear aplicación</b>
              <span className="badge">Varios archivos</span>
            </div>
            <p style={{ margin: '0 0 10px', fontSize: 13, color: 'var(--muted)' }}>
              Describe la app que quieres y MATEO muestra el plan, crea los archivos
              con respaldo y ejecuta sus pruebas. Abre primero una carpeta vacía como
              proyecto: la aplicación se crea dentro de esa carpeta. Después usa
              Ver diff, Aplicar y probar y Deshacer en Actividad. Las apps se crean
              en varios archivos (interfaz, lógica y datos separados) y, si el
              código sale con errores, MATEO lo corrige solo hasta 3 veces antes
              de entregarlo. Sobre una app ya creada puedes pedir cambios con
              palabras en el chat de Developer («agrégale un botón de borrar»).
            </p>
            <div className="inline" style={{ flexWrap: 'wrap', gap: 10, marginBottom: 10 }}>
              <input
                className="field"
                style={{ flex: '1 1 200px' }}
                value={appNombre}
                onChange={e => setAppNombre(e.target.value)}
                placeholder="Nombre (opcional: se deduce de la descripción)"
              />
              <select
                className="field"
                style={{ flex: '0 0 220px' }}
                value={appTipo}
                onChange={e => setAppTipo(e.target.value)}
              >
                <option value="web">App web (HTML/CSS/JS)</option>
                <option value="python">Script Python</option>
                {/* [1.5.0 tipos-app] */}
                <option value="react">App React (Vite)</option>
                <option value="juego">Juego HTML5 (canvas)</option>
                <option value="escritorio">App de escritorio (PySide6)</option>
                {/* [/1.5.0 tipos-app] */}
                {/* [1.7.15 creador] Tipos con persistencia local (SQLite, sin nube) */}
                <option value="inventario">Inventario (SQLite local)</option>
                <option value="clientes">Lista de clientes (SQLite local)</option>
                <option value="gastos">Control de gastos (SQLite local)</option>
                <option value="citas">Sistema de citas (SQLite local)</option>
                <option value="tienda">Tienda con carrito (SQLite local)</option>
              </select>
            </div>
            <textarea
              className="field"
              style={{ minHeight: 90, resize: 'vertical', lineHeight: 1.6 }}
              value={appPrompt}
              onChange={e => setAppPrompt(e.target.value)}
              placeholder="Ejemplo: una lista de tareas con agregar, tachar y borrar, que guarde en el navegador…"
            />
            <div className="card-actions">
              <Button
                size="sm"
                variant="primary"
                disabled={!hayProyecto || !appPrompt.trim()} onClick={() => bridge.createApp(appPrompt, appTipo, appNombre)}
              >
                <Icon name="spark" size={15} /> Crear aplicación
              </Button>
              <Button size="sm" variant="ghost" onClick={() => bridge.stop()}>Detener</Button>
            </div>
          </Panel>
        </motion.div>

        {/* [1.7.3 vista previa] Ver la app creada sin salir de MATEO.
            El iframe apunta a http://127.0.0.1:puerto, un origen distinto
            del file:// de la interfaz, así que el JS generado no alcanza
            el puente QWebChannel del padre; `sandbox="allow-scripts"` sin
            `allow-same-origin` es la capa extra. */}
        <motion.div {...subir} transition={{ ...subir.transition, delay: .18 }} style={{ marginTop: 16 }}>
          <Panel className="card">
            <div className="card-head">
              <b>Vista previa</b>
              {preview?.etiqueta && <span className="badge">{preview.etiqueta}</span>}
            </div>
            {!preview && (
              <p style={{ margin: '0 0 10px', fontSize: 13, color: 'var(--muted)' }}>
                Crea una aplicación arriba y aplícala: aquí la verás en vivo
                sin salir de MATEO. Las apps web y los juegos se muestran
                dentro de este panel; los scripts de Python se ejecutan y se
                ve su salida; otros tipos (escritorio, bots, API…) no caben
                en una vista previa y te dirán cómo arrancarlos.
              </p>
            )}
            {preview?.error && (
              <p style={{ margin: '0 0 10px', fontSize: 13, color: 'var(--danger)' }}>
                {preview.error}
              </p>
            )}
            {preview && !preview.error && preview.categoria === 'no_disponible' && (
              <div style={{ fontSize: 13, color: 'var(--muted)', lineHeight: 1.6 }}>
                <p style={{ margin: '0 0 8px' }}>{preview.motivo}</p>
                <p style={{ margin: 0 }}>Para arrancarla: {preview.arranque}</p>
              </div>
            )}
            {preview && !preview.error && (preview.categoria === 'web' || preview.categoria === 'web-build') && preview.url && (
              <>
                <p style={{ margin: '0 0 10px', fontSize: 13, color: 'var(--muted)' }}>
                  Sirviendo <span className="mono">{preview.entrada}</span> en local
                  (solo en este equipo). El servidor se apaga al detener la
                  vista previa, cerrar el proyecto o cerrar MATEO. Sirve la
                  app completa con sus archivos separados (CSS y JS). Si el
                  servidor local no responde, la vista previa usa el archivo
                  de entrada por file://, y ese respaldo es solo-un-archivo:
                  las apps de varios archivos necesitan el servidor local o
                  «Abrir en el navegador» para verse completas.
                </p>
                <div id="contenedor-vista-previa" ref={contenedorRef} />
              </>
            )}
            {preview && !preview.error && preview.categoria === 'ejecutable' && (
              <>
                <p style={{ margin: '0 0 10px', fontSize: 13, color: 'var(--muted)' }}>
                  Esta app se ejecuta en consola: {preview.arranque} «Ejecutar»
                  la corre dentro del proyecto, con tu confirmación, y muestra
                  la salida aquí.
                </p>
                {preview.salida && (
                  <pre className="output" style={{ maxHeight: 320 }}>
                    {preview.salida || ''}
                    {preview.codigo !== null && preview.codigo !== undefined
                      ? `\n\n[código de salida: ${preview.codigo}]` : ''}
                    {preview.timeout ? '\n\n[se canceló por tardar demasiado]' : ''}
                  </pre>
                )}
              </>
            )}
            <div className="card-actions">
              {(preview?.categoria === 'web' || preview?.categoria === 'web-build') && preview?.url ? (
                <>
                  <Button size="sm" variant="primary" onClick={() => bridge.openPreviewInBrowser()}>
                    Abrir en el navegador
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => bridge.previewStop()}>
                    Detener
                  </Button>
                </>
              ) : preview?.categoria === 'ejecutable' ? (
                <Button
                  size="sm"
                  variant="primary"
                  disabled={ejecutando}
                  onClick={() => { setEjecutando(true); bridge.runArtifact(); }}
                >
                  {ejecutando ? 'Ejecutando…' : 'Ejecutar'}
                </Button>
              ) : (
                <Button size="sm" variant="primary" onClick={() => bridge.previewStart()}>
                  Ver vista previa
                </Button>
              )}
            </div>
          </Panel>
        </motion.div>

        <motion.div {...subir} transition={{ ...subir.transition, delay: .16 }} style={{ marginTop: 16 }}>
          <Panel className="card">
            <div className="card-head">
              <b>Terminal restringida</b>
              <small>Lista blanca · sin shell</small>
            </div>
            <p style={{ margin: '0 0 10px', fontSize: 13, color: 'var(--muted)' }}>
              Solo se ejecutan órdenes de una lista blanca, sin encadenar ni redirigir.
              Todo queda registrado en el archivo de auditoría.
            </p>
            <div className="inline" style={{ flexWrap: 'nowrap' }}>
              <input
                className="field mono"
                value={comando}
                onChange={e => setComando(e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter') bridge.runTerminal(comando); }}
                placeholder="git status"
              />
              <Button variant="primary" onClick={() => bridge.runTerminal(comando)}>Ejecutar</Button>
            </div>
            <div className="inline" style={{ marginTop: 8 }}>
              {(data?.terminalExamples || []).map(e => (
                <button
                  key={e.command}
                  className="chip"
                  onClick={() => setComando(e.command)}
                  title={e.description}
                >
                  {e.command}
                </button>
              ))}
            </div>
            <pre className="output" style={{ marginTop: 10 }}>
              {data?.terminalOutput || 'Sin salida todavía.'}
            </pre>
          </Panel>
        </motion.div>
      </div>
    </div>
  );
}
