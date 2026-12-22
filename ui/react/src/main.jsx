import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import './styles/app.css';

/**
 * Sin `StrictMode` a propósito: monta los efectos dos veces en desarrollo y
 * aquí hay un puente con estado (QWebChannel) y suscripciones a señales. Dos
 * conexiones al mismo canal duplicarían los tokens del streaming.
 */
createRoot(document.getElementById('root')).render(<App />);
