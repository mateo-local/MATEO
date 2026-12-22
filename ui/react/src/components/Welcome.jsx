import { motion } from 'framer-motion';
import { Icon } from './Icon.jsx';
import { hijoEscalonado } from './ui.jsx';
import { acciones } from '../lib/store.js';
import logoMateo from '../assets/logo.png';

/**
 * Pantalla de bienvenida.
 *
 * Entra en cascada: el contenedor escalona a sus hijos con 45 ms entre cada
 * uno. Es la única animación de la app con más de tres elementos, y dura menos
 * de medio segundo en total, así que se percibe como una entrada y no como una
 * espera.
 */

export function Welcome() {

  const contenedor = {
    animate: { transition: { staggerChildren: .05, delayChildren: .05 } },
  };

  return (
    <motion.div
      className="welcome"
      variants={contenedor}
      initial="initial"
      animate="animate"
    >
      {/* (1.7.17, D-M1) Sin animacion de entrada: como primer hijo del
          stagger de framer-motion, esta pildora quedaba atascada en
          opacidad 0 bajo QtWebEngine (ni en claro ni en oscuro se veia,
          solo el hueco). El resto de hijos sigue animando igual. */}
      <div className="eyebrow">
        <span className="dot" />
        MATEO · espacio privado
      </div>

      <motion.img variants={hijoEscalonado} className="hero-mark hero-logo" src={logoMateo} alt="Logo de MATEO" />

      {/* 1.7.49 · Hero marketing: titular de producto y prueba honesta.
          Nada inventado: local, sin cuentas, Jarvis por voz y ojo del
          mundo son funciones reales de la app. */}
      <motion.h1 variants={hijoEscalonado}>
        Tu IA. Tu PC.<br />
        <em>Tus reglas.</em>
      </motion.h1>

      <motion.p variants={hijoEscalonado} className="lead">
        Piensa en voz alta. MATEO convierte la idea en algo que puedes usar,
        sin que nada salga de tu computadora.
      </motion.p>

      <motion.div variants={hijoEscalonado} className="hero-stats">
        <span className="hero-stat"><b>100 % local</b><small>Sin nube</small></span>
        <span className="hero-stat"><b>0 cuentas</b><small>Sin registro</small></span>
        <span className="hero-stat"><b>Jarvis</b><small>Por voz</small></span>
        <span className="hero-stat"><b>Ojo del mundo</b><small>Globo en vivo</small></span>
      </motion.div>

      {/* 1.7.52 · Acciones rápidas: precargan el compositor, no envían a medias.
          Herramientas y Memoria vive en su propia pantalla (menú lateral). */}
      <motion.div variants={hijoEscalonado} className="quick-pills" aria-label="Acciones rápidas">
        <button className="quick-pill" onClick={() => acciones.usarHerramienta('Resume este texto en puntos claros: ')}>
          <span className="ico"><Icon name="book" size={15} /></span>Resumir
        </button>
        <button className="quick-pill" onClick={() => acciones.usarHerramienta('Traduce este texto al español: ')}>
          <span className="ico"><Icon name="chat" size={15} /></span>Traducir
        </button>
        <button className="quick-pill" data-gold="true" onClick={() => acciones.usarHerramienta('Dame ideas claras para: ')}>
          <span className="ico"><Icon name="spark" size={15} /></span>Ideas
        </button>
      </motion.div>

      {/* 1.7.54 · Sin tarjetas de sugerencias: Mateo vio que asomaban
          cortadas tras el compositor a 720p y pidió quitarlas. La
          bienvenida queda limpia: hero, prueba honesta y píldoras. */}

    </motion.div>
  );
}
