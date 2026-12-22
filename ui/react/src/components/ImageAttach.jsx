import { Icon } from './Icon.jsx';

/**
 * Adjunto de imagen para el modelo de visión.
 *
 * Botón propio (el clip genérico de archivos sigue en el Composer) con vista
 * previa de las imágenes adjuntas: miniatura cuando el backend la genera,
 * icono + nombre + tamaño cuando no. Si no hay modelo de visión instalado,
 * el botón sigue activo pero explica qué falta: el rechazo con el nombre del
 * modelo llega al enviar (el backend lo emite por `failed`).
 *
 * Las imágenes llegan por `data.attachments` (el estado del backend): este
 * componente no lee archivos por su cuenta, porque en producción corre dentro
 * de QtWebEngine y el diálogo de archivos lo abre el backend.
 */

const ES_IMAGEN = /\.(png|jpe?g|webp|gif|bmp)$/i;

function tamano(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(n / 1024))} KB`;
}

export function ImageAttach({ attachments = [], vision, onAttach, onRemove }) {
  const imagenes = (attachments || []).filter(a => ES_IMAGEN.test(a.name || ''));
  const listo = Boolean(vision?.ready);
  const etiqueta = vision?.label || 'MATEO Visión Qwen2-VL 7B';

  return (
    <div style={{ display: 'grid', gap: 8, marginBottom: 8 }}>
      <div className="inline" style={{ gap: 8, alignItems: 'center' }}>
        <button
          className="chip"
          onClick={onAttach}
          title="Adjuntar una imagen para que MATEO la describa"
        >
          <Icon name="image" size={13} />
          Adjuntar imagen
        </button>
        {!listo && (
          <small style={{ color: 'var(--muted)', fontSize: 12 }}>
            Sin modelo de visión: instala {etiqueta} (5,6 GB) en Modelos para que MATEO vea imágenes.
          </small>
        )}
      </div>

      {imagenes.length > 0 && (
        <div className="inline" style={{ gap: 8, flexWrap: 'wrap' }}>
          {imagenes.map(a => (
            <span
              key={a.name}
              className="chip"
              style={{ display: 'inline-flex', alignItems: 'center', gap: 8, padding: 4, paddingRight: 6 }}
              title={`${a.name} · ${tamano(a.size)}`}
            >
              {a.preview ? (
                <img
                  src={a.preview}
                  alt={a.name}
                  style={{ width: 48, height: 48, objectFit: 'cover', borderRadius: 6, display: 'block' }}
                />
              ) : (
                <Icon name="image" size={20} />
              )}
              <span style={{ display: 'grid', gap: 1, textAlign: 'left' }}>
                <b style={{ fontSize: 12, fontWeight: 550, maxWidth: 160, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{a.name}</b>
                <small style={{ margin: 0, color: 'var(--faint)', fontSize: 11 }}>{tamano(a.size)}</small>
              </span>
              <button
                className="btn btn-ghost btn-sm"
                onClick={() => onRemove(a.name)}
                title="Quitar imagen adjunta"
                aria-label={`Quitar ${a.name}`}
                style={{ padding: 2 }}
              >
                <Icon name="x" size={11} />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
