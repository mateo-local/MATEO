import { Icon } from './Icon.jsx';
import { Button, Panel } from './ui.jsx';
import { bridge } from '../lib/bridge.js';
import { acciones } from '../lib/store.js';

/**
 * [1.7.66] Prueba de velocidad honesta.
 *
 * La cifra sale de una generación real medida en esta máquina por el
 * motor local (`speedTest` en el backend): tiempo hasta la primera
 * respuesta, duración total, palabras contadas y palabras por
 * segundo. Sin modelo instalado se dice tal cual y no se enseña
 * ninguna cifra; en modo demostración tampoco se inventa nada.
 */

const numero = valor => String(valor ?? '').replace('.', ',');

export function SpeedTestCard({ data }) {
  const prueba = data?.speedTest || { estado: 'sin_medir', mensaje: '' };
  const midiendo = prueba.estado === 'midiendo';
  const sinModelo = prueba.estado === 'sin_modelo';

  return (
    <Panel className="card" style={{ marginBottom: 18 }}>
      <div className="card-head">
        <b>Velocidad en tu PC</b>
        <small>Medida real, sin cifras inventadas</small>
      </div>

      {prueba.estado === 'ok' ? (
        <div className="velocidad-grid">
          <div className="velocidad-dato">
            <b>{numero(prueba.palabras_por_segundo)}</b>
            <small>palabras por segundo</small>
          </div>
          <div className="velocidad-dato">
            <b>{numero(prueba.primera_respuesta_s)} s</b>
            <small>hasta la primera respuesta</small>
          </div>
          <div className="velocidad-dato">
            <b>{numero(prueba.duracion_s)} s</b>
            <small>duración total</small>
          </div>
          <div className="velocidad-dato">
            <b>{prueba.palabras}</b>
            <small>palabras generadas</small>
          </div>
        </div>
      ) : null}

      <p style={{ margin: '0 0 12px', fontSize: 13, color: 'var(--muted)', lineHeight: 1.55 }}>
        {prueba.mensaje
          || 'La prueba genera una respuesta real con tu modelo y cuenta el tiempo y las palabras en esta máquina.'}
        {prueba.estado === 'ok' && prueba.modelo
          ? ` Modelo medido: ${prueba.modelo}.`
          : ''}
      </p>

      <div className="inline" style={{ gap: 8 }}>
        {sinModelo ? (
          <Button variant="primary" onClick={() => acciones.setPage('models')}>
            <Icon name="cpu" size={15} /> Instalar el modelo ligero
          </Button>
        ) : (
          <Button
            variant="primary"
            disabled={midiendo}
            onClick={() => bridge.speedTest()}
          >
            <Icon name="gauge" size={15} />
            {midiendo ? 'Midiendo…' : prueba.estado === 'ok' ? 'Repetir la medición' : 'Medir la velocidad'}
          </Button>
        )}
      </div>
    </Panel>
  );
}
