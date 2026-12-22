import { Component } from 'react';

/**
 * [1.7.40] Red de seguridad de render: antes, cualquier error al pintar
 * una página (p. ej. Ajustes con un dato inesperado del backend) tumbaba
 * TODO el árbol React y la app quedaba en pantalla gris vacía, sin
 * mensaje ni forma de volver. Ahora la página que falla muestra qué
 * pasó y ofrece volver al chat o reintentar; el resto de la app
 * (barra lateral, cabecera) sigue viva.
 */
export class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error) {
    // Visible en la consola de QtWebEngine para diagnóstico; la UI ya
    // enseña el mensaje al usuario, no se traga en silencio.
    console.error('MATEO: error al pintar la página', error);
  }

  componentDidUpdate(prevProps) {
    // Al cambiar de página se limpia el error: volver a entrar reintenta.
    if (prevProps.clave !== this.props.clave && this.state.error) {
      this.setState({ error: null });
    }
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <div className="page">
        <div className="page-inner" style={{ maxWidth: 640 }}>
          <div className="card" style={{ padding: '24px 22px' }} role="alert">
            <h1 style={{ fontSize: 'var(--t-xl)', margin: '0 0 8px' }}>
              Algo falló al abrir esta pantalla
            </h1>
            <p style={{ color: 'var(--muted)', margin: '0 0 6px' }}>
              La app sigue funcionando; solo esta pantalla no se pudo pintar.
              Puedes volver al chat o reintentar.
            </p>
            <p className="mono" style={{ fontSize: 12, color: 'var(--danger)', margin: '0 0 16px' }}>
              {String(error?.message || error)}
            </p>
            <div className="inline" style={{ gap: 8 }}>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => { this.setState({ error: null }); this.props.onVolver?.(); }}
              >
                Volver al chat
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => this.setState({ error: null })}
              >
                Reintentar
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }
}
