import { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import { Icon } from '../components/Icon.jsx';
import { Button, Chip, Panel, Switch, subir } from '../components/ui.jsx';
import { bridge } from '../lib/bridge.js';
import { acciones, useStore } from '../lib/store.js';

/**
 * Ajustes.
 *
 * Todo lo que hace la versión anterior, pero con la misma estructura visual:
 * una tarjeta por tema, filas con etiqueta a la izquierda y control a la
 * derecha. Los controles son los mismos componentes que en el resto de la app,
 * así que un interruptor se ve igual aquí que en el compositor.
 */

function Fila({ titulo, detalle, children }) {
  return (
    <div className="row">
      <div className="row-label">
        <b>{titulo}</b>
        {detalle && <small>{detalle}</small>}
      </div>
      <div className="inline" style={{ gap: 8 }}>{children}</div>
    </div>
  );
}

function Tarjeta({ titulo, nota, children, delay = 0 }) {
  const id = 'ajustes-' + titulo.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '-');
  return (
    <motion.div {...subir} transition={{ ...subir.transition, delay }} id={id} style={{ scrollMarginTop: 16 }}>
      <Panel className="card" style={{ padding: '6px 20px 14px' }}>
        <div className="card-head" style={{ paddingTop: 12 }}>
          <b>{titulo}</b>
          {nota && <small>{nota}</small>}
        </div>
        {children}
      </Panel>
    </motion.div>
  );
}

// [1.6.3 H11] Integridad SHA-256 de Piper, por componente. El backend
// (`piper_status` en `services/piper_tts.py`) calcula `integrity_engine`
// (motor) e `integrity_voices` (voz) y el puente (`_tts_state` en
// `webstudio.py`) los pasa tal cual en `data.tts`. Cada estado tiene su
// propio texto y su propio color —verde solo cuando está verificado, ámbar
// cuando es parcial y gris cuando no hay hash publicado— para que no se
// confunda una verificación parcial con una completa. Cualquier valor que
// no sea 'verified' ni 'partial' —incluido que el campo falte, como pasa
// en el estado de reserva de `_tts_state`— se muestra como «Sin
// verificar»: nada se presenta como verificado sin prueba.
// [1.6.4 P5] El backend ahora distingue además 'missing' (componente no
// instalado: «No instalado», gris) y 'mismatch' (el archivo instalado no
// coincide con su hash fijado: «No coincide», rojo). Un valor desconocido
// sigue cayendo a «Sin verificar», nunca a «Verificado».
// [1.6.5 agente D, fusión] Detección de CAMBIOS contra el registro de
// instalación (`tamper_engine` / `tamper_voices` en `piper_status`):
// compara el SHA-256 real de cada archivo con el que se guardó al
// instalarlo. Los valores usan el mismo vocabulario que la integridad,
// pero el texto es distinto a propósito: «Sin cambios» NO es una
// verificación contra el fabricante, solo dice que nada cambió desde la
// instalación. Un valor desconocido —incluido que el campo falte, como
// pasa en el estado de reserva de `_tts_state`— se muestra como «Sin
// registro», nunca como «Sin cambios».
function InsigniaTamper({ etiqueta, valor }) {
  const estado = valor === 'verified' ? 'verified'
    : valor === 'partial' ? 'partial'
    : valor === 'missing' ? 'missing'
    : valor === 'mismatch' ? 'mismatch' : 'unverified';
  const texto = estado === 'verified' ? 'Sin cambios'
    : estado === 'partial' ? 'Parcial'
    : estado === 'missing' ? 'No instalado'
    : estado === 'mismatch' ? '¡Cambió!' : 'Sin registro';
  const clase = estado === 'verified' ? 'badge badge-ok'
    : estado === 'partial' ? 'badge badge-warn' : 'badge badge-muted';
  const estilo = estado === 'mismatch'
    ? { color: 'var(--danger)', borderColor: 'rgba(251,113,133,.35)', background: 'rgba(251,113,133,.12)' }
    : undefined;
  return (
    <span className={clase} style={estilo}>
      {estado === 'verified' && <Icon name="check" size={10} />}
      {etiqueta} · {texto}
    </span>
  );
}
function InsigniaIntegridad({ etiqueta, valor }) {
  const estado = valor === 'verified' ? 'verified'
    : valor === 'partial' ? 'partial'
    : valor === 'missing' ? 'missing'
    : valor === 'mismatch' ? 'mismatch' : 'unverified';
  const texto = estado === 'verified' ? 'Verificado'
    : estado === 'partial' ? 'Parcial'
    : estado === 'missing' ? 'No instalado'
    : estado === 'mismatch' ? 'No coincide' : 'Sin verificar';
  const clase = estado === 'verified' ? 'badge badge-ok'
    : estado === 'partial' ? 'badge badge-warn' : 'badge badge-muted';
  const estilo = estado === 'mismatch'
    ? { color: 'var(--danger)', borderColor: 'rgba(251,113,133,.35)', background: 'rgba(251,113,133,.12)' }
    : undefined;
  return (
    <span className={clase} style={estilo}>
      {estado === 'verified' && <Icon name="check" size={10} />}
      {etiqueta} · {texto}
    </span>
  );
}

function Deslizador({ etiqueta, detalle, valor, min, max, paso, sufijo = '', onCommit }) {
  const [vivo, setVivo] = useState(valor);
  useEffect(() => setVivo(valor), [valor]);

  return (
    <div className="row">
      <div className="row-label">
        <b>{etiqueta}</b>
        <small>{detalle}</small>
      </div>
      <div className="inline" style={{ gap: 10, minWidth: 200, flex: 1, justifyContent: 'flex-end' }}>
        <input
          type="range"
          aria-label={etiqueta}
          min={min}
          max={max}
          step={paso}
          value={vivo}
          onChange={e => setVivo(Number(e.target.value))}
          onPointerUp={() => onCommit(Number(vivo))}
          onKeyUp={() => onCommit(Number(vivo))}
          style={{ flex: 1, maxWidth: 180, accentColor: 'var(--accent)' }}
        />
        <span className="mono" style={{ minWidth: 56, textAlign: 'right' }}>
          {Number(vivo).toFixed(paso < 1 ? 2 : 0)}{sufijo}
        </span>
      </div>
    </div>
  );
}

export function Settings({ data }) {
  const { health: healthCrudo } = useStore();
  const health = Array.isArray(healthCrudo) ? healthCrudo : [];
  const ajustes = data?.settings || {};
  const api = data?.api || {};
  const [memoria, setMemoria] = useState('');
  const [buscarMemoria, setBuscarMemoria] = useState('');
  const [editandoMemoria, setEditandoMemoria] = useState(null);
  const [tarea, setTarea] = useState('');
  const [puerto, setPuerto] = useState(api.port || 8080);
  // [1.6.2 bot privado (N-06)] Los IDs se editan en local y se guardan al
  // salir del campo: el backend los canoniza ('123,456') y si se guardara en
  // cada tecla la coma que separa dos IDs se comería al reescribir el campo
  // (mismo patrón que el puerto de la API).
  const [idsDiscord, setIdsDiscord] = useState(ajustes.bot_allowed_discord_ids || '');
  const [idsTelegram, setIdsTelegram] = useState(ajustes.bot_allowed_telegram_ids || '');

  useEffect(() => setPuerto(api.port || 8080), [api.port]);
  useEffect(() => setIdsDiscord(ajustes.bot_allowed_discord_ids || ''), [ajustes.bot_allowed_discord_ids]);
  useEffect(() => setIdsTelegram(ajustes.bot_allowed_telegram_ids || ''), [ajustes.bot_allowed_telegram_ids]);

  // [1.6.4 P5] Sin su propio componente instalado no hay nada que
  // verificar: cada insignia depende SOLO de su componente —el motor de
  // `binary_installed` y la voz de `installed`— y se fuerza a «No
  // instalado» si ese componente falta, aunque el otro sí esté. Antes
  // había una sola variable conjunta (`installed || binary_installed`)
  // para las dos insignias, así que un componente no instalado podía
  // heredar el estado del otro.
  const motorInstalado = Boolean(data?.tts?.binary_installed);
  const vozInstalada = Boolean(data?.tts?.installed);

  // Cada ajuste se aplica en local al instante (optimista) y además se
  // guarda en el backend: el interruptor ya no espera a que vuelva el
  // estado completo para moverse (ver `aplicarAjuste` en `lib/store.js`).
  const ajustar = (clave, valor) => {
    acciones.aplicarAjuste(clave, valor);
    bridge.setSetting(clave, String(valor));
  };

  /* [1.7.29] Snapshot de voz para centinela/gestos/despertar guiado:
     el estado real (disponible, motivo, pasos) lo manda el backend en
     `voiceChat`; sin snapshot se enseña «sin comprobar», no se inventa. */
  const centinelaSnap = data?.voiceChat?.centinela || null;
  const gestosSnap = data?.voiceChat?.gestos || null;
  /* [1.7.30] Gestos-libs, dictado, documentos, estudio y respaldo. */
  const gestosLibs = data?.gestosLibs || data?.voiceChat?.gestos_libs || null;
  const dictadoSnap = data?.dictado || data?.voiceChat?.dictado || null;
  const documentosSnap = data?.documentos || data?.voiceChat?.documentos || null;
  const estudioSnap = data?.estudio || data?.voiceChat?.estudio || null;
  const respaldoSnap = data?.respaldoCifrado || null;
  /* [1.7.31] Jarvis de verdad: bandeja, identidad, casa, calendario,
     correo, proactivo, bocina y emergencia. Estado real del backend. */
  const verdad = data?.jarvisVerdad || data?.voiceChat?.jarvis_verdad || null;
  const [casaUrl, setCasaUrl] = useState('');
  const [casaToken, setCasaToken] = useState('');
  const [eventoTitulo, setEventoTitulo] = useState('');
  const [eventoFecha, setEventoFecha] = useState('');
  const [correoHost, setCorreoHost] = useState('');
  const [correoUsuario, setCorreoUsuario] = useState('');
  const [correoClave, setCorreoClave] = useState('');
  const [contrasenaRespaldo, setContrasenaRespaldo] = useState('');
  const wakeGuiado = data?.voiceChat?.wake_guiado || data?.wake_guiado || null;

  const guardarAvanzado = (clave, valor) => {
    bridge.saveAdvanced(
      clave === 'temperature' ? valor : ajustes.temperature,
      clave === 'top_p' ? valor : ajustes.top_p,
      clave === 'repeat_penalty' ? valor : ajustes.repeat_penalty,
      clave === 'max_tokens' ? Math.round(valor) : ajustes.max_tokens,
      clave === 'num_ctx' ? Math.round(valor) : ajustes.num_ctx,
    );
  };

  return (
    <div className="page">
      <div className="page-inner" style={{ maxWidth: 880 }}>
        <motion.div className="pagehead" {...subir}>
          <div>
            <span className="kicker">Preferencias</span>
            <h1>Ajustes</h1>
            <p>Todo se guarda en este equipo.</p>
          </div>
        </motion.div>

        {/* [1.7.44] Índice rápido: Ajustes es largo, sin scroll eterno. */}
        <div className="inline ajustes-indice" style={{ gap: 6, flexWrap: 'wrap', margin: '0 0 16px' }}>
          {['Apariencia','Voz de respuesta','API local','Conocimiento local','Jarvis Iron Man','Memoria','Sistema'].map(t => (
            <Chip key={t} onClick={() => document.getElementById('ajustes-' + t.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '-'))?.scrollIntoView({ behavior: 'smooth', block: 'start' })}>{t}</Chip>
          ))}
        </div>

        <div className="stack">
          <Tarjeta titulo="Apariencia" nota="Estilo visual">
            <Fila titulo="Tema" detalle="Oscuro cálido, como Jarvis. Sin modo blanco">
              <span className="badge badge-ok"><Icon name="moon" size={10} /> Oscuro cálido</span>
            </Fila>
            <Fila titulo="Perfil de personalidad" detalle="Cómo enfoca MATEO sus respuestas">
              <select
                className="field"
                aria-label="Perfil de personalidad"
                style={{ width: 180 }}
                value={ajustes.profile || ''}
                onChange={e => ajustar('profile', e.target.value)}
              >
                {(data?.profiles || []).map(p => <option key={p} value={p}>{p}</option>)}
              </select>
            </Fila>
            <Fila titulo="Nombre automático de chats" detalle="Resume la primera pregunta como título">
              <Switch on={Boolean(ajustes.autoname)} etiqueta="Nombre automático" onChange={v => ajustar('autoname', v)} />
            </Fila>
            <Fila titulo="Ejecución segura" detalle="Los cambios requieren revisión y confirmación">
              <span className="badge badge-ok"><Icon name="check" size={10} /> Activada</span>
            </Fila>
            <Fila titulo="Terminal restringida" detalle="Lista blanca de comandos en Developer">
              <Switch on={Boolean(ajustes.terminal)} etiqueta="Terminal restringida" onChange={v => ajustar('terminal', v)} />
            </Fila>
            <Fila titulo="Herramientas del modelo" detalle="Busca en tus documentos y lee archivos sin pedírtelos">
              <Switch on={Boolean(data?.toolsEnabled)} etiqueta="Herramientas" onChange={v => ajustar('tools_enabled', v)} />
            </Fila>
            {/* // [1.5.0 busqueda] La búsqueda web es lo único que sale a internet: apagada por defecto. */}
            <Fila titulo="Búsqueda web" detalle="El modelo puede buscar en internet (DuckDuckGo). Lo demás es local salvo lo que actives (web, clima, mapa, ojo del mundo).">
              <Switch on={Boolean(ajustes.websearch)} etiqueta="Búsqueda web" onChange={v => ajustar('websearch', v)} />
            </Fila>
            {/* // [1.5.0 busqueda] */}
          </Tarjeta>

          {/* // [1.6.0 atajo global] Muestra u oculta MATEO desde cualquier app (solo Windows). */}
          <Tarjeta titulo="Atajo global" nota="Mostrar u ocultar MATEO" delay={.03}>
            <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
              Pulsa el atajo desde cualquier aplicación para traer MATEO al frente,
              o para ocultarlo si ya está visible. Solo funciona en Windows.
            </p>
            <Fila titulo="Atajo global" detalle="Mostrar u ocultar MATEO desde cualquier app">
              <Switch on={Boolean(ajustes.hotkey_enabled)} etiqueta="Atajo global" onChange={v => ajustar('hotkey_enabled', v)} />
            </Fila>
            <Fila titulo="Combinación" detalle="Teclas del atajo">
              <select
                className="field"
                aria-label="Combinación del atajo global"
                style={{ width: 220 }}
                value={ajustes.hotkey || 'ctrl+alt+m'}
                disabled={!ajustes.hotkey_enabled}
                onChange={e => ajustar('hotkey', e.target.value)}
              >
                {((data?.hotkey?.options) || [
                  { value: 'ctrl+alt+m', label: 'Ctrl + Alt + M' },
                  { value: 'ctrl+alt+n', label: 'Ctrl + Alt + N' },
                  { value: 'ctrl+alt+q', label: 'Ctrl + Alt + Q' },
                  { value: 'ctrl+shift+m', label: 'Ctrl + Mayús + M' },
                  { value: 'alt+shift+m', label: 'Alt + Mayús + M' },
                  { value: 'ctrl+alt+espacio', label: 'Ctrl + Alt + Espacio' },
                ]).map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </Fila>
            <Fila titulo="Estado" detalle={data?.hotkey?.available ? 'Atajo registrado en Windows' : 'No disponible en este sistema'}>
              {data?.hotkey?.available
                ? (data?.hotkey?.error
                  ? <span className="badge" style={{ color: 'var(--danger)', borderColor: 'rgba(251,113,133,.35)', background: 'rgba(251,113,133,.12)' }}>{data.hotkey.error}</span>
                  : <span className="badge badge-ok"><Icon name="check" size={10} /> {ajustes.hotkey_enabled ? 'Activo' : 'Desactivado'}</span>)
                : <span className="badge badge-muted">{data?.hotkey?.reason || 'El atajo global solo funciona en Windows.'}</span>}
            </Fila>
            {data?.hotkey?.available && data?.hotkey?.error && (
              <p style={{ margin: '4px 0 0', fontSize: 13, color: 'var(--danger)' }}>
                Esa combinación ya la usa otra aplicación. Elige otra de la lista.
              </p>
            )}
          </Tarjeta>
          {/* // [/1.6.0 atajo global] */}

          {/* // [1.6.2 bot privado (N-06)] El bot de Discord/Telegram es
              público por defecto: cualquiera que lo encuentre puede usar el
              modelo local. El interruptor y las listas llegan en
              `data.settings` y el aviso en `data.bot` (`_bot_state` en
              `webstudio.py`); el aviso es null cuando el modo privado está
              activo. Los campos de IDs se desactivan en modo público porque
              ahí no se usan, como la combinación del atajo global. */}
          <Tarjeta titulo="Bot de Discord y Telegram" nota={data?.bot?.private ? 'Modo privado' : 'Modo público'} delay={.03}>
            <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
              MATEO responde en Discord y Telegram con el modelo local. Por defecto
              el bot es público: responde a cualquiera que lo encuentre.
            </p>
            {data?.bot?.warning && (
              <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--danger)' }}>
                {data.bot.warning}
              </p>
            )}
            <Fila titulo="Modo privado" detalle="Solo responde a tus IDs autorizados">
              <Switch on={Boolean(ajustes.bot_private)} etiqueta="Modo privado" onChange={v => ajustar('bot_private', v)} />
            </Fila>
            {data?.bot?.privateSource === 'env' && (
              <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
                El modo privado lo impone la variable BOT_PRIVATE; el interruptor no aplica mientras esté definida.
              </p>
            )}
            <Fila titulo="IDs de Discord" detalle="Separados por comas">
              <input
                className="field mono"
                type="text"
                inputMode="numeric"
                aria-label="IDs de Discord autorizados"
                placeholder="123456789, 987654321"
                style={{ width: 260 }}
                value={idsDiscord}
                disabled={!ajustes.bot_private}
                onChange={e => setIdsDiscord(e.target.value)}
                onBlur={() => ajustar('bot_allowed_discord_ids', idsDiscord)}
              />
            </Fila>
            <Fila titulo="IDs de Telegram" detalle="Separados por comas">
              <input
                className="field mono"
                type="text"
                inputMode="numeric"
                aria-label="IDs de Telegram autorizados"
                placeholder="123456789, 987654321"
                style={{ width: 260 }}
                value={idsTelegram}
                disabled={!ajustes.bot_private}
                onChange={e => setIdsTelegram(e.target.value)}
                onBlur={() => ajustar('bot_allowed_telegram_ids', idsTelegram)}
              />
            </Fila>
            {ajustes.bot_private && !ajustes.bot_allowed_discord_ids && !ajustes.bot_allowed_telegram_ids && (
              <p style={{ margin: '4px 0 0', fontSize: 13, color: 'var(--muted)' }}>
                Sin IDs autorizados el bot no responderá a nadie: añade al menos el tuyo.
              </p>
            )}
          </Tarjeta>
          {/* // [/1.6.2 bot privado (N-06)] */}

          {/* [1.6.0 voz] Voz de respuesta («Escuchar»): SAPI5 es la voz de
              Windows, robótica; Piper es voz natural en español de México,
              100 % local. El estado llega en `data.tts` (`_tts_state` en
              `webstudio.py`). Si Piper está elegida pero no instalada, el
              botón «Escuchar» cae a SAPI5 sin romperse. */}
          <Tarjeta titulo="Voz de respuesta" nota="Cómo suena «Escuchar»" delay={.03}>
            <Fila titulo="Motor de voz" detalle="Piper suena natural en español de México; SAPI5 es la voz de Windows">
              <div className="inline" style={{ gap: 6 }}>
                <Chip activo={(data?.tts?.engine || 'sapi') === 'sapi'} onClick={() => ajustar('tts_engine', 'sapi')}>
                  Voz de Windows (SAPI5)
                </Chip>
                <Chip activo={data?.tts?.engine === 'piper'} onClick={() => ajustar('tts_engine', 'piper')}>
                  Piper · español natural
                </Chip>
                <Chip activo={data?.tts?.engine === 'kokoro'} onClick={() => ajustar('tts_engine', 'kokoro')}>
                  Kokoro · peninsular
                </Chip>
              </div>
            </Fila>
            <Fila
              titulo="Piper · es_MX-claude-high"
              detalle={data?.tts?.ready
                ? 'Instalada y lista. «Escuchar» ya suena en español natural.'
                : data?.tts?.installed || data?.tts?.binary_installed
                  ? 'Instalación incompleta: falta el motor o la voz.'
                  : 'No instalada. Motor Piper (~21 MB) + voz (~60 MB), una sola vez; después es 100 % local.'}
            >
              {data?.tts?.ready
                ? <span className="badge badge-ok"><Icon name="check" size={10} /> Instalada</span>
                : <Button size="sm" variant="primary" onClick={() => bridge.installPiper()}>Instalar Piper · ~81 MB</Button>}
            </Fila>
            {/* // [1.6.3 H11] Integridad por componente: motor y voz se
                muestran por separado, cada uno con su texto y su color, y
                nunca se presenta la voz como verificada cuando solo se
                comprobó el motor (ni nada como verificado sin Piper).
                [1.6.4 P5] Cada insignia depende solo de su propio
                componente (`motorInstalado` / `vozInstalada`): si falta
                el motor, su insignia dice «No instalado» aunque la voz
                sí esté, y al revés. */}
            <Fila
              titulo="Integridad SHA-256"
              detalle="Verificación por componente: el motor y la voz se comprueban por separado"
            >
              <div className="inline" style={{ gap: 6, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                <InsigniaIntegridad etiqueta="Motor" valor={motorInstalado ? data?.tts?.integrity_engine : 'missing'} />
                <InsigniaIntegridad etiqueta="Voz" valor={vozInstalada ? data?.tts?.integrity_voices : 'missing'} />
              </div>
            </Fila>
            {data?.tts?.integrity_note && (
              <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
                {data.tts.integrity_note}
              </p>
            )}
            {/* // [1.6.5 agente D, fusión] Detección de cambios: cada
                insignia depende solo de su propio componente, igual que
                las de integridad. Si el registro no es confiable
                (`registry_trusted` false) se avisa aparte: ningún
                «Sin cambios» vale sin un registro en el que fiarse. */}
            <Fila
              titulo="Sin cambios desde la instalación"
              detalle="Compara cada archivo con el registro guardado al instalar Piper"
            >
              <div className="inline" style={{ gap: 6, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                <InsigniaTamper etiqueta="Motor" valor={motorInstalado ? data?.tts?.tamper_engine : 'missing'} />
                <InsigniaTamper etiqueta="Voz" valor={vozInstalada ? data?.tts?.tamper_voices : 'missing'} />
              </div>
            </Fila>
            {data?.tts?.registry_trusted === false && (
              <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--warn)' }}>
                El registro de instalación no es confiable (alterado o corrupto): reinstala Piper para restablecer la comprobación de cambios.
              </p>
            )}
            <Fila
              titulo="Kokoro · ef_dora / em_alex / em_santa"
              detalle={data?.kokoro?.ready
                ? 'Lista. Voz más natural, acento peninsular.'
                : data?.kokoro?.model_downloaded
                  ? 'Pesos descargados; falta el paquete kokoro en el sistema. Mientras, cae a Piper/SAPI5.'
                  : 'Opcional, ~330 MB. Español peninsular (no mexicano); Piper sigue siendo la voz es_MX.'}
            >
              {data?.kokoro?.model_downloaded
                ? <span className="badge badge-ok"><Icon name="check" size={10} /> Pesos listos</span>
                : <Button size="sm" onClick={() => bridge.installKokoro()}>Descargar Kokoro</Button>}
            </Fila>
            {data?.tts?.engine === 'piper' && !data?.tts?.ready && (
              <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
                Piper está elegida pero aún no instalada: «Escuchar» usa la voz de Windows hasta que se instale.
              </p>
            )}
          </Tarjeta>
          {/* // [/1.6.0 voz] */}

          <Tarjeta titulo="Herramientas que puede usar" nota="Decide el modelo" delay={.03}>
            <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
              Cuando están activadas, el modelo elige cuándo usarlas. Todo queda en el archivo de auditoría.
            </p>
            <div style={{ display: 'grid', gap: 6 }}>
              {(Array.isArray(data?.toolCatalog) ? data.toolCatalog : []).map(t => (
                <div key={t.name} className="row" style={{ padding: '10px 2px' }}>
                  <div className="row-label">
                    <b className="mono" style={{ fontSize: 12 }}>{t.name}</b>
                    <small>{t.description}</small>
                  </div>
                  <span className="badge badge-muted">Disponible</span>
                </div>
              ))}
            </div>
          </Tarjeta>

          <Tarjeta titulo="API local" nota={api.live ? 'Publicada' : 'Detenida'} delay={.06}>
            <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
              El motor habla el mismo idioma que OpenAI. Al publicarlo, otros programas de
              este equipo pueden usar tu modelo. Está desactivada por defecto.
            </p>
            <Fila titulo="Publicar la API" detalle="Solo en este equipo">
              <Switch on={Boolean(api.enabled)} etiqueta="API local" onChange={v => ajustar('api_enabled', v)} />
            </Fila>
            <Fila titulo="Puerto" detalle="1024–65535">
              <input
                className="field mono"
                type="number"
                aria-label="Puerto de la API local"
                min={1024}
                max={65535}
                style={{ width: 110 }}
                value={puerto}
                onChange={e => setPuerto(e.target.value)}
                onBlur={() => ajustar('api_port', Number(puerto))}
              />
            </Fila>
            <Fila titulo="Clave API" detalle={api.keyConfigured ? 'Configurada' : 'Sin configurar'}>
              <Button size="sm" onClick={() => bridge.copyApiKey()}>
                <Icon name="copy" size={13} /> Copiar
              </Button>
            </Fila>
            <div className="inline" style={{ marginTop: 10 }}>
              <code className="mono" style={{ flex: 1, padding: '8px 10px', background: 'var(--glass-1)', borderRadius: 8 }}>
                {api.endpoint || 'http://127.0.0.1:8080/v1'}
              </code>
              <Button size="sm" onClick={() => navigator.clipboard?.writeText(api.endpoint || '').then(() => acciones.toast('Endpoint copiado')).catch(() => acciones.toast('No se pudo copiar', 'error'))}>Copiar</Button>
            </div>
          </Tarjeta>

          <Tarjeta titulo="Parámetros de inferencia" nota="Cómo responde el modelo" delay={.09}>
            <Deslizador
              etiqueta="Temperatura" detalle="creatividad"
              valor={ajustes.temperature ?? .7} min={0} max={1.5} paso={.05}
              onCommit={v => guardarAvanzado('temperature', v)}
            />
            <Deslizador
              etiqueta="Top P" detalle="diversidad"
              valor={ajustes.top_p ?? .95} min={.1} max={1} paso={.05}
              onCommit={v => guardarAvanzado('top_p', v)}
            />
            <Deslizador
              etiqueta="Penalización por repetición" detalle="evita bucles"
              valor={ajustes.repeat_penalty ?? 1.1} min={1} max={2} paso={.05}
              onCommit={v => guardarAvanzado('repeat_penalty', v)}
            />
            <Deslizador
              etiqueta="Máx. tokens" detalle="longitud de respuesta"
              valor={ajustes.max_tokens ?? 2048} min={256} max={8192} paso={256}
              onCommit={v => guardarAvanzado('max_tokens', v)}
            />
            <Deslizador
              etiqueta="Ventana de contexto" detalle="tokens"
              valor={ajustes.num_ctx ?? 8192} min={2048} max={32768} paso={1024}
              onCommit={v => guardarAvanzado('num_ctx', v)}
            />
          </Tarjeta>

          <Tarjeta titulo="Conocimiento local" nota={`${data?.knowledge?.stats?.documents || 0} documentos`} delay={.12}>
            <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
              MATEO busca en estos documentos antes de responder y cita el archivo que usa.
            </p>
            <Fila titulo="Usar conocimiento local" detalle="En cada respuesta">
              <Switch
                on={Boolean(ajustes.knowledge_enabled)}
                etiqueta="Conocimiento local"
                onChange={v => ajustar('knowledge_enabled', v)}
              />
            </Fila>
            <Fila titulo="Fuentes por respuesta" detalle={`${ajustes.knowledge_sources ?? 5} fragmentos`}>
              <span className="mono">{ajustes.knowledge_sources ?? 5}</span>
            </Fila>
            <div className="inline" style={{ marginTop: 10 }}>
              <Button size="sm" variant="primary" onClick={() => bridge.addDocuments()}>
                <Icon name="plus" size={13} /> Añadir documentos
              </Button>
              <Button size="sm" onClick={() => bridge.reindexKnowledge()}>Reindexar</Button>
              <Button size="sm" variant="danger" onClick={() => bridge.clearKnowledge()}>Vaciar</Button>
              <Button size="sm" variant="ghost" onClick={() => bridge.openFolder('knowledge')}>Abrir carpeta</Button>
            </div>
            <div style={{ display: 'grid', gap: 6, marginTop: 10 }}>
              {(Array.isArray(data?.knowledge?.documents) ? data.knowledge.documents : []).map(d => (
                <div key={d.path} className="row" style={{ padding: '9px 2px' }}>
                  <div className="row-label">
                    <b className="mono" style={{ fontSize: 12 }}>{d.path}</b>
                    <small>{d.chunks} fragmentos</small>
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`Quitar el documento ${d.path}`}
                    onClick={() => bridge.removeDocument(d.path)}
                  >
                    <Icon name="x" size={14} />
                  </Button>
                </div>
              ))}
            </div>
          </Tarjeta>


          {/* [1.7.27] Briefing con clima, compañero iPhone y wake word. */}
          <Tarjeta titulo="Jarvis+" nota="Clima, iPhone y despertar instantáneo" delay={.12}>
            <Fila titulo="Clima en el resumen del día" detalle="Open-Meteo, sin clave. Apagado por defecto; sin activarlo Jarvis no consulta internet.">
              <Switch on={Boolean(ajustes.clima_enabled)} etiqueta="Clima" onChange={v => ajustar('clima_enabled', v)} />
            </Fila>
            <Fila titulo="Ciudad" detalle="Para el clima de «buenos días»">
              <input
                className="field"
                style={{ width: 200 }}
                defaultValue={ajustes.clima_ciudad || 'Aguascalientes'}
                aria-label="Ciudad para el clima"
                onBlur={e => ajustar('clima_ciudad', e.target.value)}
              />
            </Fila>
            <Fila titulo="Compañero iPhone (solo red local)" detalle="Habla con MATEO desde tu cel en la misma Wi-Fi de casa. Apagado por defecto, con código de emparejamiento y rechazo de conexiones que no vengan de una IP privada. Ojo: una IP privada NO identifica tu red doméstica ni garantiza que sea de confianza — en una Wi-Fi pública, de hotel o compartida, los demás equipos también tienen IP privada y podrían intentar conectarse. Actívalo solo en tu Wi-Fi de casa, nunca en Wi-Fi públicas o compartidas.">
              <Switch on={Boolean(ajustes.lan_enabled)} etiqueta="Compañero iPhone" onChange={v => ajustar('lan_enabled', v)} />
            </Fila>
            {ajustes.lan_enabled && (
              <>
                <Fila titulo="Dirección en tu red" detalle="Ábrela en Safari en tu iPhone">
                  <span className="mono" style={{ fontSize: 12 }}>{data?.lan?.url || 'Arrancando…'}</span>
                  <Button size="sm" variant="primary" onClick={() => bridge.lanGenerateCode()}>Generar código</Button>
                </Fila>
                {data?.lan?.codigo && (
                  <p style={{ margin: '0 0 8px', fontSize: 15 }}>
                    Código de emparejamiento: <b className="mono">{data.lan.codigo}</b> (caduca en 5 minutos, un solo uso)
                  </p>
                )}
                {(data?.lan?.sesiones || []).map(sesion => (
                  <div key={sesion.id} className="row" style={{ padding: '9px 2px' }}>
                    <div className="row-label"><b style={{ fontWeight: 400 }}>{sesion.nombre}</b><small>sesión {sesion.id}</small></div>
                    <Button size="sm" variant="ghost" onClick={() => bridge.lanRevoke(sesion.id)}>Revocar</Button>
                  </div>
                ))}
              </>
            )}
            <Fila
              titulo="Despertar instantáneo «Mateo»"
              detalle={data?.wakeTrain?.modelo
                ? 'Modelo propio instalado: despierta al instante.'
                : `Muestras: ${data?.wakeTrain?.muestras?.positivas || 0} positivas · ${data?.wakeTrain?.muestras?.negativas || 0} negativas. Sin modelo, la activación sigue por transcripción.`}
            >
              <Button size="sm" onClick={() => bridge.wakeGenerateSynthetic()}>Generar muestras con Piper</Button>
              <Button size="sm" onClick={() => bridge.wakeTrain()}>Entrenar mi voz</Button>
            </Fila>
            {(data?.wakeTrain?.razones || []).length > 0 && !data?.wakeTrain?.modelo && (
              <p style={{ margin: '0 0 8px', fontSize: 12, color: 'var(--muted)' }}>
                Para entrenar falta: {data.wakeTrain.razones.join(' · ')}
              </p>
            )}
          </Tarjeta>

          {/* [1.7.28] Diseño Jarvis: píldora flotante, tema y núcleo. */}
          <Tarjeta titulo="Jarvis · diseño" nota="Píldora flotante, tema y núcleo" delay={.13}>
            <Fila
              titulo="Píldora flotante"
              detalle="Presencia pequeña siempre encima con waveform y subtítulos mientras Jarvis está en marcha y MATEO no está al frente. No captura audio por sí sola: solo pinta el estado. Clic para abrir el HUD; la × la oculta esa sesión."
            >
              <Switch
                on={ajustes.jarvis_pildora !== false}
                etiqueta="Píldora flotante de Jarvis"
                onChange={v => ajustar('jarvis_pildora', v)}
              />
            </Fila>
            <Fila
              titulo="Píldora click-through"
              detalle="Los clics atraviesan la píldora (útil en juego). A cambio ya no se puede pulsar para expandir ni moverla hasta desactivarlo aquí."
            >
              <Switch
                on={Boolean(ajustes.jarvis_pildora_click_through)}
                etiqueta="Píldora click-through"
                onChange={v => ajustar('jarvis_pildora_click_through', v)}
              />
            </Fila>
            <Fila titulo="Tema del HUD" detalle="Cian, dorado o rojo sobrios. El color de estado no cambia: cian escucha/habla, dorado procesa, rojo alerta, gris sin modelo.">
              <div className="inline" style={{ gap: 6 }}>
                {['cian', 'dorado', 'rojo'].map(t => (
                  <Chip
                    key={t}
                    activo={(ajustes.jarvis_tema || 'cian') === t}
                    onClick={() => ajustar('jarvis_tema', t)}
                  >
                    {t[0].toUpperCase() + t.slice(1)}
                  </Chip>
                ))}
              </div>
            </Fila>
            <Fila titulo="Núcleo" detalle="Esfera de partículas o aro con el nivel del micrófono. En el HUD también se alterna con la tecla V.">
              <div className="inline" style={{ gap: 6 }}>
                {['esfera', 'aro'].map(n => (
                  <Chip
                    key={n}
                    activo={(ajustes.jarvis_nucleo || 'esfera') === n}
                    onClick={() => ajustar('jarvis_nucleo', n)}
                  >
                    {n[0].toUpperCase() + n.slice(1)}
                  </Chip>
                ))}
              </div>
            </Fila>
          </Tarjeta>

          {/* [1.7.29] Personalidades Jarvis/Friday/Compa. */}
          <Tarjeta titulo="Jarvis · personalidad" nota="Cómo te habla por voz" delay={.135}>
            <div className="jarvis-ajustes-personalidades" role="radiogroup" aria-label="Personalidad de Jarvis">
              {[
                { clave: 'jarvis', nombre: 'Jarvis', detalle: 'Formal y preciso, mayordomo técnico: «A sus órdenes, Mateo».' },
                { clave: 'friday', nombre: 'Friday', detalle: 'Directa y operativa: frases cortas, al grano, foco en ejecutar.' },
                { clave: 'compa', nombre: 'Compa', detalle: 'Cercano, de compa a compa y con su estilo, sin perder claridad.' },
              ].map(p => (
                <button
                  key={p.clave}
                  type="button"
                  role="radio"
                  aria-checked={(ajustes.jarvis_personalidad || 'jarvis') === p.clave}
                  className="jarvis-ajustes-personalidad"
                  data-activo={(ajustes.jarvis_personalidad || 'jarvis') === p.clave ? 'true' : 'false'}
                  onClick={() => ajustar('jarvis_personalidad', p.clave)}
                >
                  <b>{p.nombre}</b>
                  <small>{p.detalle}</small>
                </button>
              ))}
            </div>
            <p style={{ margin: '10px 0 0', fontSize: 13, color: 'var(--muted)' }}>
              También se cambia por voz: di «MATEO, ponte en modo compa»
              (o «modo Friday» / «modo Jarvis») y queda guardado aquí.
            </p>
          </Tarjeta>

          {/* [1.7.29] Centinela, gestos y rutinas aprendidas. */}
          <Tarjeta titulo="Jarvis · centinela, gestos y rutinas" nota="Vigilancia y sugerencias, en local" delay={.14}>
            <Fila
              titulo="Centinela"
              detalle="Vigila procesador, memoria, disco, batería y red, y te avisa en el HUD si algo va mal. La temperatura solo se muestra si Windows la expone por su cuenta: sin drivers raros ni programas extra; si tu equipo no la expone, Jarvis lo dice tal cual en vez de inventar un número."
            >
              <Switch
                on={Boolean(ajustes.jarvis_centinela)}
                etiqueta="Centinela de Jarvis"
                onChange={v => ajustar('jarvis_centinela', v)}
              />
            </Fila>
            {centinelaSnap?.temp_motivo && (
              <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
                Temperatura: {centinelaSnap.temp_motivo}
              </p>
            )}
            <Fila
              titulo="Gestos por cámara"
              detalle="Apagado por defecto. Con Jarvis en marcha: palma abierta = parar, pulgar arriba = «sí» solo cuando hay una confirmación pendiente, y el gesto de llamar (pulgar y meñique) = expandir. Mientras la cámara esté encendida verás el aviso «Cámara encendida» en el HUD."
            >
              <Switch
                on={Boolean(ajustes.jarvis_gestos)}
                etiqueta="Gestos por cámara"
                onChange={v => ajustar('jarvis_gestos', v)}
              />
            </Fila>
            {gestosSnap && gestosSnap.disponible === false && gestosSnap.motivo && (
              <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
                Gestos no disponibles ahora: {gestosSnap.motivo}
              </p>
            )}
            {gestosSnap?.camara_encendida && (
              <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--danger)' }}>
                ● Cámara encendida ahora mismo (gestos activos).
              </p>
            )}
            <Fila
              titulo="Rutinas aprendidas"
              detalle="Aprende tus hábitos repetidos (por ejemplo, pedir el briefing a la misma hora) y te lo sugiere en el HUD. Solo sugiere: nunca ejecuta nada por su cuenta; si la quieres, la pides por voz, y si no, la descartas con «Ahora no»."
            >
              <Switch
                on={Boolean(ajustes.jarvis_rutinas_aprendidas)}
                etiqueta="Rutinas aprendidas"
                onChange={v => ajustar('jarvis_rutinas_aprendidas', v)}
              />
            </Fila>
          </Tarjeta>

          {/* [1.7.29] Despertar guiado: estado y pasos del backend. */}
          <Tarjeta titulo="Jarvis · despertar guiado" nota="Entrena tu «MATEO» con tu voz" delay={.145}>
            <Fila
              titulo="Sesión guiada"
              detalle={wakeGuiado
                ? (wakeGuiado.disponible
                  ? 'Disponible: Jarvis te guía paso a paso con tu micrófono.'
                  : (wakeGuiado.motivo || 'No disponible ahora mismo.'))
                : 'Sin datos todavía: arranca Jarvis una vez y aquí aparecerá si la sesión guiada está disponible en este equipo.'}
            >
              {wakeGuiado
                ? (wakeGuiado.disponible
                  ? <span className="badge badge-ok"><Icon name="check" size={10} /> Disponible</span>
                  : <span className="badge badge-muted">No disponible</span>)
                : <span className="badge badge-muted">Sin comprobar</span>}
            </Fila>
            {Array.isArray(wakeGuiado?.pasos) && wakeGuiado.pasos.length > 0 && (
              <ol className="jarvis-ajustes-pasos">
                {wakeGuiado.pasos.map((paso, i) => (
                  <li key={`${i}-${paso}`}>{paso}</li>
                ))}
              </ol>
            )}
            <p style={{ margin: '8px 0 0', fontSize: 13, color: 'var(--muted)' }}>
              El entrenamiento es en local, con tu voz. Sin modelo propio,
              la activación sigue funcionando por transcripción, como hasta ahora.
            </p>
          </Tarjeta>

          {/* [1.7.30] Gestos completos, ventanas, dictado, documentos, estudio y respaldo cifrado. */}
          <Tarjeta titulo="Jarvis · gestos, ventanas y dictado" nota="Cámara, escritorio y dictado en cualquier app" delay={.147}>
            <Fila
              titulo="Librerías de gestos (MediaPipe + OpenCV)"
              detalle={gestosLibs?.instaladas
                ? 'Descargadas y verificadas con SHA-256. Con «Gestos por cámara» activado y Jarvis en marcha: palma = parar, pulgar arriba = sí solo con confirmación pendiente, gesto de llamar = expandir. No se guarda video.'
                : (gestosLibs?.motivo || 'Sin comprobar todavía.')}
            >
              {gestosLibs?.instaladas
                ? <span className="badge badge-ok"><Icon name="check" size={10} /> Instaladas</span>
                : <Button size="sm" variant="primary" onClick={() => bridge.installGestosLibs()}>
                    Descargar (~{gestosLibs?.descarga_mb || 120} MB)
                  </Button>}
            </Fila>
            <Fila
              titulo="Ventanas y escritorio por voz"
              detalle="«Pon Spotify en la mitad izquierda», «minimiza todo», «maximiza esta ventana», «escritorio siguiente». No mata procesos; ir directo a un escritorio numerado no se finge (Windows no deja saber en cuál estás)."
            >
              <Switch
                on={ajustes.jarvis_ventanas !== false}
                etiqueta="Ventanas por voz"
                onChange={v => ajustar('jarvis_ventanas', v)}
              />
            </Fila>
            <Fila
              titulo="Dictado inteligente en cualquier app"
              detalle="Apagado por defecto. Atajo global o «MATEO, activa el dictado»: Whisper local, puntuación automática y pegado donde esté el cursor, restaurando tu portapapeles siempre. Nada sale de la PC ni se guarda."
            >
              <Switch
                on={Boolean(ajustes.dictado_enabled)}
                etiqueta="Dictado inteligente"
                onChange={v => ajustar('dictado_enabled', v)}
              />
            </Fila>
            <Fila titulo="Atajo del dictado" detalle={dictadoSnap?.error || 'Púlsalo para grabar y otra vez para pegar.'}>
              <select
                className="field"
                aria-label="Atajo del dictado"
                style={{ width: 200 }}
                value={ajustes.dictado_hotkey || 'ctrl+alt+d'}
                onChange={e => ajustar('dictado_hotkey', e.target.value)}
              >
                {(dictadoSnap?.options || [
                  { value: 'ctrl+alt+d', label: 'Ctrl + Alt + D' },
                  { value: 'ctrl+alt+v', label: 'Ctrl + Alt + V' },
                  { value: 'ctrl+shift+d', label: 'Ctrl + Mayús + D' },
                  { value: 'alt+shift+d', label: 'Alt + Mayús + D' },
                ]).map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
              {dictadoSnap?.estado === 'grabando' && (
                <span className="badge" style={{ color: 'var(--danger)' }}>● Dictando…</span>
              )}
            </Fila>
          </Tarjeta>

          <Tarjeta titulo="Documentos y estudio" nota="Solo tus carpetas elegidas, en local" delay={.148}>
            <Fila
              titulo="Leer mis documentos"
              detalle="Apagado por defecto. Solo se indexan las carpetas que marques aquí (PDF, Word y texto); fuera de ellas no se lee nada y los enlaces simbólicos se rechazan. Por voz o chat: «busca en mis archivos lo de notación científica», «resume el PDF de mi tarea»."
            >
              <Switch
                on={Boolean(ajustes.documentos_enabled)}
                etiqueta="Leer mis documentos"
                onChange={v => ajustar('documentos_enabled', v)}
              />
            </Fila>
            {(documentosSnap?.sugeridas || []).map(carpeta => (
              <Fila key={carpeta.clave} titulo={carpeta.etiqueta} detalle={carpeta.ruta}>
                <Switch
                  on={(documentosSnap?.carpetas || []).includes(carpeta.ruta)}
                  etiqueta={`Indexar ${carpeta.etiqueta}`}
                  onChange={v => bridge.documentosCarpeta(carpeta.ruta, v ? 'true' : 'false')}
                />
              </Fila>
            ))}
            {(documentosSnap?.carpetas || [])
              .filter(ruta => !(documentosSnap?.sugeridas || []).some(c => c.ruta === ruta))
              .map(ruta => (
                <Fila key={ruta} titulo="Carpeta elegida" detalle={ruta}>
                  <Button size="sm" variant="ghost" onClick={() => bridge.documentosCarpeta(ruta, 'false')}>
                    Quitar
                  </Button>
                </Fila>
              ))}
            <Fila
              titulo="Índice local"
              detalle={documentosSnap
                ? `${documentosSnap.archivos} archivo(s) · ${documentosSnap.fragmentos} fragmento(s)${documentosSnap.nombres?.length ? ` · ${documentosSnap.nombres.slice(0, 4).join(', ')}` : ''}`
                : 'Sin comprobar.'}
            >
              <Button size="sm" onClick={() => bridge.documentosElegirCarpeta()}>Otra carpeta…</Button>
              <Button size="sm" variant="primary" onClick={() => bridge.documentosIndexar()}>Indexar ahora</Button>
              <Button size="sm" variant="ghost" onClick={() => bridge.documentosBorrarIndice()}>Borrar índice</Button>
            </Fila>
            <Fila
              titulo="Modo estudio"
              detalle={estudioSnap && estudioSnap.preguntas > 0
                ? `Avance real: ${estudioSnap.aciertos} de ${estudioSnap.preguntas} (${estudioSnap.porcentaje} %) en ${estudioSnap.sesiones} sesión(es)${estudioSnap.temas_debiles?.length ? ` · a repasar: ${estudioSnap.temas_debiles.map(t => t.tema).join(', ')}` : ''}.`
                : 'Examen oral una pregunta a la vez, desde un documento tuyo o un tema: «hazme un examen de notación científica». Sin sesiones no hay avance inventado.'}
            >
              <Switch
                on={ajustes.estudio_enabled !== false}
                etiqueta="Modo estudio"
                onChange={v => ajustar('estudio_enabled', v)}
              />
            </Fila>
          </Tarjeta>

          <Tarjeta titulo="Respaldo cifrado" nota="AES-256-GCM con tu contraseña" delay={.149}>
            <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
              Exporta memoria larga, ajustes, recordatorios y rutinas aprendidas en un
              archivo cifrado (AES-256-GCM + PBKDF2). La clave de la API no viaja.
              Contraseña mala o archivo tocado = no se restaura nada. Al restaurar se
              hace antes una copia automática de tu estado actual.
            </p>
            {!respaldoSnap?.cripto && (
              <Fila
                titulo="Librería de cifrado"
                detalle="Falta cryptography en este build. Sin cifrado serio no se crea ningún respaldo disfrazado."
              >
                <Button size="sm" variant="primary" onClick={() => bridge.installCriptoLibs()}>
                  Descargar (~{respaldoSnap?.descarga_mb || 3.4} MB)
                </Button>
              </Fila>
            )}
            <div className="inline" style={{ flexWrap: 'nowrap' }}>
              <input
                className="field"
                type="password"
                value={contrasenaRespaldo}
                onChange={e => setContrasenaRespaldo(e.target.value)}
                placeholder="Contraseña del respaldo (mín. 8 caracteres)"
                aria-label="Contraseña del respaldo cifrado"
                autoComplete="off"
              />
              <Button
                variant="primary"
                onClick={() => { bridge.exportRespaldoCifrado(contrasenaRespaldo); setContrasenaRespaldo(''); }}
              >
                Exportar
              </Button>
              <Button
                onClick={() => { bridge.importRespaldoCifrado(contrasenaRespaldo); setContrasenaRespaldo(''); }}
              >
                Restaurar
              </Button>
            </div>
            <p style={{ margin: '8px 0 0', fontSize: 12, color: 'var(--muted)' }}>
              La contraseña no se guarda en ningún sitio: sin ella el respaldo no se puede abrir.
            </p>
          </Tarjeta>


          {/* [1.7.31] Jarvis de verdad: las siete piezas juntas. */}
          <Tarjeta titulo="Jarvis de verdad" nota="Bandeja, identidad, casa, vida, proactivo, bocina y emergencia" delay={.1495}>
            <Fila titulo="Bandeja del sistema" detalle="Cerrar la ventana lo deja vivo en la bandeja, junto al reloj. Salir de verdad sigue en el menú de la bandeja.">
              <Switch on={Boolean(ajustes.jarvis_bandeja)} etiqueta="Bandeja del sistema" onChange={v => ajustar('jarvis_bandeja', v)} />
            </Fila>
            <Fila titulo="Siempre despierto" detalle="Jarvis escucha en segundo plano con la píldora visible y el indicador de micrófono. «Pausa Jarvis» o el botón de abajo lo paran del todo.">
              <Switch on={Boolean(ajustes.jarvis_siempre_despierto)} etiqueta="Siempre despierto" onChange={v => ajustar('jarvis_siempre_despierto', v)} />
              <Button size="sm" variant="ghost" onClick={() => bridge.jarvisPausaTotal()}>Pausa total</Button>
            </Fila>
            <Fila titulo="Arrancar con Windows" detalle="MATEO arranca oculto en la bandeja al iniciar sesión. Solo Windows; sin bandeja activada no se aplica.">
              <Switch on={Boolean(ajustes.jarvis_arranque_windows)} etiqueta="Arrancar con Windows" onChange={v => ajustar('jarvis_arranque_windows', v)} />
            </Fila>
            <Fila titulo="Solo mi voz" detalle={verdad?.identidad?.voz?.entrenado
              ? 'Perfil de voz entrenado: otra voz no despierta ni ejecuta lo sensible. No es seguridad bancaria; las confirmaciones peligrosas se mantienen.'
              : 'Primero entrena tu perfil con tus muestras de «Mateo». Sin perfil no se finge reconocimiento.'}>
              <Switch on={Boolean(ajustes.jarvis_solo_mi_voz)} etiqueta="Solo mi voz" onChange={v => ajustar('jarvis_solo_mi_voz', v)} />
              <Button size="sm" onClick={() => bridge.identidadEntrenarVoz()}>Entrenar mi voz</Button>
              <Button size="sm" variant="ghost" onClick={() => bridge.identidadBorrarVoz()}>Borrar perfil</Button>
            </Fila>
            <Fila titulo="Reconocer mi cara" detalle={verdad?.identidad?.cara?.entrenado
              ? 'Plantilla facial local guardada (sin video). Te saluda si te ve; borrarla la elimina.'
              : 'Opt-in con webcam y librerías de gestos descargadas. Sin plantilla no se finge reconocimiento.'}>
              <Switch on={Boolean(ajustes.jarvis_cara)} etiqueta="Reconocer mi cara" onChange={v => ajustar('jarvis_cara', v)} />
              <Button size="sm" onClick={() => bridge.identidadCapturarCara()}>Capturar mi cara</Button>
              <Button size="sm" variant="ghost" onClick={() => bridge.identidadBorrarCara()}>Borrar plantilla</Button>
            </Fila>
            <Fila titulo="Casa inteligente (Home Assistant)" detalle={verdad?.casa?.configurada
              ? `Conectada en tu red local: ${(verdad.casa.dispositivos || []).length} dispositivo(s) descubiertos. Por voz: «enciende la luz de la cocina».`
              : 'Solo red local. Sin Home Assistant o sin dispositivos, Jarvis lo dice y no finge ninguno. El token se guarda cifrado, nunca en ajustes.'}>
              <Switch on={Boolean(ajustes.casa_enabled)} etiqueta="Casa inteligente" onChange={v => ajustar('casa_enabled', v)} />
              <Button size="sm" onClick={() => bridge.casaDescubrir()}>Descubrir dispositivos</Button>
            </Fila>
            <div className="inline" style={{ flexWrap: 'nowrap', marginBottom: 8 }}>
              <input className="field" value={casaUrl} onChange={e => setCasaUrl(e.target.value)}
                placeholder="http://192.168.1.50:8123" aria-label="Dirección local de Home Assistant" />
              <input className="field" type="password" value={casaToken} onChange={e => setCasaToken(e.target.value)}
                placeholder="Token de acceso largo" aria-label="Token de Home Assistant" autoComplete="off" />
              <Button variant="primary" onClick={() => { bridge.casaGuardar(casaUrl, casaToken); setCasaToken(''); }}>Guardar casa</Button>
            </div>
            {(verdad?.casa?.dispositivos || []).slice(0, 8).map(d => (
              <div key={d.entity_id} className="row" style={{ padding: '7px 2px' }}>
                <div className="row-label"><b style={{ fontWeight: 400 }}>{d.nombre || d.entity_id}</b><small>{d.entity_id} · {d.estado || ''}</small></div>
              </div>
            ))}
            <Fila titulo="Calendario local" detalle="Exámenes y tareas con fecha para el briefing: «agrega examen de matemáticas mañana», «qué tengo mañana». Todo en local.">
              <Switch on={ajustes.calendario_enabled !== false} etiqueta="Calendario local" onChange={v => ajustar('calendario_enabled', v)} />
            </Fila>
            <div className="inline" style={{ flexWrap: 'nowrap', marginBottom: 8 }}>
              <input className="field" value={eventoTitulo} onChange={e => setEventoTitulo(e.target.value)}
                placeholder="Ej.: Examen de matemáticas" aria-label="Título del evento" />
              <input className="field" type="date" value={eventoFecha} onChange={e => setEventoFecha(e.target.value)}
                aria-label="Fecha del evento" style={{ width: 170 }} />
              <Button variant="primary" onClick={() => { bridge.calendarioAgregar(eventoTitulo, eventoFecha, '', 'evento'); setEventoTitulo(''); }}>Añadir</Button>
            </div>
            {(verdad?.calendario?.proximos || []).slice(0, 6).map(ev => (
              <div key={ev.id} className="row" style={{ padding: '7px 2px' }}>
                <div className="row-label"><b style={{ fontWeight: 400 }}>{ev.titulo}</b><small>{ev.fecha}{ev.hora ? ` · ${ev.hora}` : ''} · {ev.tipo || 'evento'}</small></div>
                <Button size="sm" variant="ghost" onClick={() => bridge.calendarioBorrar(String(ev.id))}>Borrar</Button>
              </div>
            ))}
            <Fila titulo="Correo en el briefing" detalle={verdad?.correo?.conectado
              ? `Conectado como ${verdad.correo.usuario || 'tu cuenta'} (solo cabeceras recientes).`
              : 'Opt-in IMAP con contraseña de aplicación guardada cifrada local, nunca en texto plano. Sin conectar no se inventan correos.'}>
              <Switch on={Boolean(ajustes.correo_enabled)} etiqueta="Correo en el briefing" onChange={v => ajustar('correo_enabled', v)} />
              {verdad?.correo?.conectado && (
                <Button size="sm" variant="ghost" onClick={() => bridge.correoBorrar()}>Desconectar</Button>
              )}
            </Fila>
            <div className="inline" style={{ flexWrap: 'nowrap', marginBottom: 8 }}>
              <input className="field" value={correoHost} onChange={e => setCorreoHost(e.target.value)}
                placeholder="imap.gmail.com" aria-label="Servidor IMAP" />
              <input className="field" value={correoUsuario} onChange={e => setCorreoUsuario(e.target.value)}
                placeholder="tu correo" aria-label="Usuario de correo" autoComplete="off" />
              <input className="field" type="password" value={correoClave} onChange={e => setCorreoClave(e.target.value)}
                placeholder="Contraseña de aplicación" aria-label="Contraseña de aplicación" autoComplete="off" />
              <Button variant="primary" onClick={() => { bridge.correoGuardar(correoHost, correoUsuario, correoClave); setCorreoClave(''); }}>Conectar</Button>
            </div>
            <Fila titulo="Avisos proactivos" detalle="PC saturada, disco justo, examen mañana, recordatorios vencidos y lluvia si el clima está activo. Solo sugiere, nunca ejecuta solo, con anti-spam.">
              <Switch on={Boolean(ajustes.proactivo_enabled)} etiqueta="Avisos proactivos" onChange={v => ajustar('proactivo_enabled', v)} />
            </Fila>
            <Fila titulo="Horario de silencio" detalle="En estas horas no avisa nada proactivo.">
              <input className="field" type="time" style={{ width: 130 }} aria-label="Inicio del silencio"
                value={ajustes.proactivo_silencio_inicio || '22:30'}
                onChange={e => ajustar('proactivo_silencio_inicio', e.target.value)} />
              <span style={{ color: 'var(--muted)' }}>a</span>
              <input className="field" type="time" style={{ width: 130 }} aria-label="Fin del silencio"
                value={ajustes.proactivo_silencio_fin || '07:30'}
                onChange={e => ajustar('proactivo_silencio_fin', e.target.value)} />
            </Fila>
            {(verdad?.proactivo?.avisos || []).map((aviso, i) => (
              <p key={`${aviso.tipo}-${i}`} style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>
                Aviso: {aviso.mensaje}
              </p>
            ))}
            <Fila titulo="Modo bocina" detalle="Jarvis habla por la salida elegida (bocina o Bluetooth) con Piper/Kokoro. La voz SAPI de Windows usa siempre la salida predeterminada del sistema.">
              <Switch on={Boolean(ajustes.jarvis_modo_bocina)} etiqueta="Modo bocina" onChange={v => ajustar('jarvis_modo_bocina', v)} />
              <Button size="sm" onClick={() => bridge.jarvisProbarBocina()}>Probar bocina</Button>
            </Fila>
            <Fila titulo="Salida de audio" detalle="Vacía = predeterminada de Windows. Una bocina dedicada necesitaría un altavoz/micrófono Bluetooth o USB conectado a la PC.">
              <select className="field" aria-label="Salida de audio de Jarvis" style={{ width: 240 }}
                value={ajustes.jarvis_salida_audio || ''}
                onChange={e => ajustar('jarvis_salida_audio', e.target.value)}>
                <option value="">Predeterminada de Windows</option>
                {(verdad?.audio?.salidas || []).map(salida => (
                  <option key={salida.id || salida.nombre} value={salida.nombre}>
                    {salida.nombre}{salida.predeterminada ? ' (predeterminada)' : ''}
                  </option>
                ))}
              </select>
            </Fila>
            <Fila titulo="Autoreparación segura" detalle="Diagnostica modelo, micrófono, disco, librerías e índice; solo repara lo reversible y propio (temporales de Jarvis, índice apartado), con registro. Nada ajeno se toca.">
              <Switch on={Boolean(ajustes.jarvis_autorreparacion)} etiqueta="Autoreparación segura" onChange={v => ajustar('jarvis_autorreparacion', v)} />
              <Button size="sm" onClick={() => bridge.emergenciaDiagnosticar()}>Diagnosticar</Button>
              <Button size="sm" variant="ghost" onClick={() => bridge.emergenciaReparar()}>Reparar lo seguro</Button>
            </Fila>
            {verdad?.emergencia?.ultimo && (
              <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--muted)' }}>{verdad.emergencia.ultimo}</p>
            )}
          </Tarjeta>

          {/* [1.7.41] Jarvis Iron Man: todo opt-in, local, con
              confirmación por canal; nada actúa solo. */}
          <Tarjeta titulo="Jarvis Iron Man" nota="OBS, clic por descripción, navegador, presencia y preparación" delay={.1498}>
            <Fila titulo="Control de OBS por voz" detalle="Escenas, grabación y stream de ChapoBuilds por OBS WebSocket solo en esta PC (127.0.0.1). Iniciar stream siempre pide tu «sí». Activa el servidor WebSocket en OBS (Herramientas) y deja su contraseña guardada allí; Jarvis no la guarda en ajustes.">
              <Switch on={Boolean(ajustes.jarvis_obs)} etiqueta="Control de OBS por voz" onChange={v => ajustar('jarvis_obs', v)} />
            </Fila>
            <Fila titulo="Clic por descripción" detalle="«MATEO, pica donde dice Configuración»: mira la pantalla con el modelo de visión local, te dice dónde va a clicar y solo clica tras tu «sí» por el mismo canal. Sin modelo de visión no finge coordenadas.">
              <Switch on={Boolean(ajustes.jarvis_clic_descripcion)} etiqueta="Clic por descripción" onChange={v => ajustar('jarvis_clic_descripcion', v)} />
            </Fila>
            <Fila titulo="Piloto de navegador" detalle="Abre páginas y búsquedas paso a paso con tu aprobación en cada paso. Nunca paga, inicia sesión ni envía formularios por ti.">
              <Switch on={Boolean(ajustes.jarvis_piloto_navegador)} etiqueta="Piloto de navegador" onChange={v => ajustar('jarvis_piloto_navegador', v)} />
            </Fila>
            <Fila titulo="Presencia local" detalle="Estima si estás frente a la PC por el tiempo sin teclado/ratón, todo en local y sin cámara nueva. Solo informa y sugiere; nunca actúa sola.">
              <Switch on={Boolean(ajustes.jarvis_presencia)} etiqueta="Presencia local" onChange={v => ajustar('jarvis_presencia', v)} />
            </Fila>
            <Fila titulo="Preparar la PC por rutinas" detalle="Si detecta un patrón real de varios días, te sugiere preparar la PC (por ejemplo modo stream o estudio) y espera tu «sí». Sin patrón no inventa rutinas.">
              <Switch on={Boolean(ajustes.jarvis_preparar_pc)} etiqueta="Preparar la PC por rutinas" onChange={v => ajustar('jarvis_preparar_pc', v)} />
            </Fila>
            <Fila titulo="Mapa en el HUD" detalle="Mapa esquemático offline de Aguascalientes en el HUD de Jarvis, sin red y sin tu ubicación en vivo. «MATEO, muéstrame el mapa».">
              <Switch on={Boolean(ajustes.jarvis_mapa)} etiqueta="Mapa en el HUD" onChange={v => ajustar('jarvis_mapa', v)} />
            </Fila>
            <Fila titulo="Tiles reales del mapa" detalle="Solo con tu permiso: pide imágenes del mapa a OpenStreetMap por internet. Apagado = mapa offline, cero red.">
              <Switch on={Boolean(ajustes.jarvis_mapa_tiles)} etiqueta="Tiles reales del mapa" onChange={v => ajustar('jarvis_mapa_tiles', v)} />
            </Fila>
            <Fila titulo="Ojo que todo lo ve (cámara)" detalle="Webcam real solo con tu «sí» por voz e indicador rojo solo si la cámara abrió de verdad. Ocupa OpenCV (librerías de gestos); sin eso Jarvis lo dice y no finge. Detección local de personas de cuerpo completo (HOG) + caras, nunca graba.">
              <Switch on={Boolean(ajustes.jarvis_ojo_camara)} etiqueta="Ojo que todo lo ve" onChange={v => ajustar('jarvis_ojo_camara', v)} />
            </Fila>
            <Fila titulo="Servidor MCP local" detalle="Servidor HTTP real en 127.0.0.1 (POST /mcp) para que otras IA usen herramientas de solo lectura (estado, mapa, hora) con token. El HUD muestra la URL y el token. Sin control de PC.">
              <Switch on={Boolean(ajustes.jarvis_mcp)} etiqueta="Servidor MCP local" onChange={v => ajustar('jarvis_mcp', v)} />
            </Fila>
            <Fila titulo="Satélites en otros cuartos" detalle="Abre la URL del HUD en tu celular de otro cuarto, empareja con el código y háblale a Jarvis desde ahí. Solo tu red local; no se guarda audio.">
              <Switch on={Boolean(ajustes.jarvis_satelites)} etiqueta="Satélites LAN" onChange={v => ajustar('jarvis_satelites', v)} />
            </Fila>
            <Fila titulo="Ojo del mundo (globo en vivo)" detalle="Globo del mundo completo estilo vista satélite con capas públicas: vuelos (OpenSky), satélites (CelesTrak), terremotos (USGS) y radio mundial (Radio Browser), sin claves. Inspirado en el concepto God's Eye View (MIT), sin copiar código ni marca.">
              <Switch on={Boolean(ajustes.jarvis_ojo_mundo)} etiqueta="Ojo del mundo" onChange={v => ajustar('jarvis_ojo_mundo', v)} />
            </Fila>
            <Fila titulo="Permiso de internet para el ojo del mundo" detalle="Sin este permiso el globo funciona sin conexión y no se pide nada a internet. Con permiso, Jarvis pide las capas públicas en vivo.">
              <Switch on={Boolean(ajustes.jarvis_ojo_mundo_internet)} etiqueta="Internet ojo del mundo" onChange={v => ajustar('jarvis_ojo_mundo_internet', v)} />
            </Fila>
            <Fila titulo="God's Eye View oficial en Jarvis" detalle="El repositorio oficial de Bilawal Sidhu (MIT), igualito: globo Cesium 3D vista satélite con vuelos, satélites, radio, terremotos y cámaras públicas. Se descarga bajo demanda en tu PC con tu «sí»: commit fijado, SHA-256 enseñado y confirmado por ti como ancla en la primera instalación, instalación atómica, escaneo de seguridad, sin scripts de instalación, sin tus claves y solo en 127.0.0.1. Necesita Node.js. Di «MATEO, llévame a Guadalajara» y te pone ahí en el mundo.">
              <Switch on={Boolean(ajustes.jarvis_gods_eye)} etiqueta="God's Eye View oficial" onChange={v => ajustar('jarvis_gods_eye', v)} />
            </Fila>
            <Fila titulo="Permiso de internet para God's Eye View" detalle="Sin este permiso no se descarga el globo ni se buscan direcciones en OpenStreetMap. Con permiso, solo se descarga del repo oficial fijado y las capas públicas en vivo.">
              <Switch on={Boolean(ajustes.jarvis_gods_eye_internet)} etiqueta="Internet God's Eye View" onChange={v => ajustar('jarvis_gods_eye_internet', v)} />
            </Fila>
          </Tarjeta>

          <Tarjeta titulo="Memoria" nota="Se recuerda en todas las conversaciones" delay={.15}>
            <div className="inline" style={{ flexWrap: 'nowrap' }}>
              <input
                className="field"
                value={memoria}
                onChange={e => setMemoria(e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter' && memoria.trim()) { bridge.addMemory(memoria); setMemoria(''); } }}
                placeholder="Ej.: prefiero respuestas en español y código comentado"
              />
              <Button variant="primary" onClick={() => { if (memoria.trim()) { bridge.addMemory(memoria); setMemoria(''); } }}>
                Añadir
              </Button>
            </div>
            <input
              className="field"
              style={{ marginTop: 10 }}
              value={buscarMemoria}
              onChange={e => setBuscarMemoria(e.target.value)}
              placeholder="Buscar en tu memoria…"
              aria-label="Buscar en tu memoria"
            />
            <div style={{ display: 'grid', gap: 6, marginTop: 10 }}>
              {(Array.isArray(data?.memories) ? data.memories : [])
                .filter(m => !buscarMemoria.trim()
                  || String(m?.content ?? '').toLowerCase().includes(buscarMemoria.trim().toLowerCase()))
                .map(m => (
                <div key={m.id} className="row" style={{ padding: '9px 2px' }}>
                  {editandoMemoria?.id === m.id ? (
                    <>
                      <input
                        className="field"
                        value={editandoMemoria.texto}
                        onChange={e => setEditandoMemoria({ id: m.id, texto: e.target.value })}
                        aria-label="Editar memoria"
                      />
                      <Button size="sm" variant="primary" onClick={() => { bridge.editMemory(m.id, editandoMemoria.texto); setEditandoMemoria(null); }}>Guardar</Button>
                      <Button size="sm" variant="ghost" onClick={() => setEditandoMemoria(null)}>Cancelar</Button>
                    </>
                  ) : (
                    <>
                      <div className="row-label"><b style={{ fontWeight: 400 }}>{m.content}</b></div>
                      <Button size="sm" variant="ghost" aria-label={`Editar la memoria: ${m.content}`}
                        onClick={() => setEditandoMemoria({ id: m.id, texto: m.content })}>
                        Editar
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Borrar la memoria: ${m.content}`}
                        onClick={() => bridge.deleteMemory(m.id)}
                      >
                        <Icon name="x" size={14} />
                      </Button>
                    </>
                  )}
                </div>
              ))}
            </div>
            <p style={{ margin: '8px 0 0', fontSize: 12, color: 'var(--muted)' }}>
              También por voz: «recuerda que…», «¿qué recuerdas de mí?», «olvida eso». Todo local y borrable.
            </p>
          </Tarjeta>

          <Tarjeta titulo="Tareas" nota="Guardadas en local" delay={.18}>
            <div className="inline" style={{ flexWrap: 'nowrap' }}>
              <input
                className="field"
                value={tarea}
                onChange={e => setTarea(e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter' && tarea.trim()) { bridge.addTask(tarea); setTarea(''); } }}
                placeholder="Ej.: revisar el módulo de pagos"
              />
              <Button variant="primary" onClick={() => { if (tarea.trim()) { bridge.addTask(tarea); setTarea(''); } }}>
                Añadir
              </Button>
            </div>
            <div style={{ display: 'grid', gap: 6, marginTop: 10 }}>
              {(Array.isArray(data?.tasks) ? data.tasks : []).map(t => (
                <div key={t.id} className="row" style={{ padding: '9px 2px' }}>
                  <div className="inline" style={{ gap: 9 }}>
                    <button
                      className="chip"
                      data-on={t.done ? 'true' : 'false'}
                      onClick={() => bridge.toggleTask(t.id)}
                      aria-label={t.done ? 'Marcar pendiente' : 'Marcar hecha'}
                      style={{ width: 26, padding: 0, justifyContent: 'center' }}
                    >
                      {t.done ? <Icon name="check" size={13} /> : null}
                    </button>
                    <b style={{ fontWeight: 400, textDecoration: t.done ? 'line-through' : 'none', opacity: t.done ? .55 : 1 }}>
                      {t.content}
                    </b>
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`Borrar la tarea: ${t.content}`}
                    onClick={() => bridge.deleteTask(t.id)}
                  >
                    <Icon name="x" size={14} />
                  </Button>
                </div>
              ))}
            </div>
          </Tarjeta>

          <Tarjeta titulo="Copias de seguridad" nota="Se conservan las 10 más recientes" delay={.21}>
            <div className="inline">
              <Button size="sm" variant="primary" onClick={() => bridge.createBackup()}>Crear copia ahora</Button>
              <Button size="sm" variant="ghost" onClick={() => bridge.openFolder('backups')}>Abrir carpeta</Button>
            </div>
            <div style={{ display: 'grid', gap: 6, marginTop: 10 }}>
              {(Array.isArray(data?.backups) ? data.backups : []).length === 0 && <p className="mono">Sin copias todavía.</p>}
              {(Array.isArray(data?.backups) ? data.backups : []).map(b => (
                <div key={b.name || b} className="row" style={{ padding: '9px 2px' }}>
                  <div className="row-label">
                    <b className="mono" style={{ fontSize: 12 }}>{b.name || b}</b>
                    {b.size_mb && <small>{b.size_mb} MB</small>}
                  </div>
                </div>
              ))}
            </div>
          </Tarjeta>

          <Tarjeta titulo="Sistema" nota="Hardware y motor" delay={.24}>
            <pre className="output" style={{ marginBottom: 10 }}>{data?.hardwareText || 'Detectando…'}</pre>
            <div className="inline">
              <Button size="sm" onClick={() => bridge.restartEngine()}>Reiniciar motor</Button>
              <Button size="sm" variant="danger" onClick={() => bridge.stopEngine()}>Detener motor</Button>
              <Button size="sm" variant="ghost" onClick={() => bridge.openFolder('data')}>Abrir datos</Button>
            </div>
          </Tarjeta>

          {/* [1.7.66] Ayuda local y tutorial reabrible desde Ajustes. */}
          <Tarjeta titulo="Ayuda y tutorial" nota="Sin internet ni cuentas" delay={.255}>
            <Fila
              titulo="Tutorial de tres pasos"
              detalle="El del primer arranque: modelo ligero, escribir o hablar, y todo en tu PC. Se puede saltar y reabrir cuando quieras."
            >
              <Button size="sm" onClick={() => acciones.abrirTutorial()}>Ver el tutorial</Button>
            </Fila>
            <Fila
              titulo="Página de ayuda"
              detalle="Preguntas frecuentes buscables sobre primeros pasos, modelos, Jarvis y privacidad, dentro de la aplicación."
            >
              <Button size="sm" onClick={() => acciones.setPage('help')}>Abrir Ayuda</Button>
            </Fila>
          </Tarjeta>

          <Tarjeta titulo="Comprobar instalación" nota="Diagnóstico completo" delay={.27}>
            <div className="inline" style={{ marginBottom: 10 }}>
              <Button size="sm" variant="primary" onClick={() => bridge.runHealthCheck()}>Comprobar ahora</Button>
              <Button size="sm" onClick={() => bridge.exportDiagnostics()}>Generar informe</Button>
            </div>
            <div style={{ display: 'grid', gap: 6 }}>
              {health.length === 0 && <p className="mono">Sin comprobar.</p>}
              {health.map(h => (
                <div key={h.name} className="row" style={{ padding: '9px 2px' }}>
                  <div className="row-label">
                    <b>{h.name}</b>
                    <small>{h.detail}</small>
                  </div>
                  <span className={h.ok ? 'badge badge-ok' : 'badge'} style={!h.ok ? { color: 'var(--danger)', borderColor: 'rgba(251,113,133,.35)', background: 'rgba(251,113,133,.12)' } : undefined}>
                    {h.ok ? 'Correcto' : 'Revisar'}
                  </span>
                </div>
              ))}
            </div>
          </Tarjeta>
        </div>
      </div>
    </div>
  );
}
