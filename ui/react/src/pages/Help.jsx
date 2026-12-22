import { useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import { Icon } from '../components/Icon.jsx';
import { Button, Panel, subir } from '../components/ui.jsx';
import { PASOS_TUTORIAL } from '../components/Tutorial.jsx';
import { SpeedTestCard } from '../components/SpeedTestCard.jsx';
import { acciones } from '../lib/store.js';

/**
 * [1.7.66] Ayuda local.
 *
 * Todo el contenido vive dentro de la aplicación: sin internet, sin
 * cuentas y sin salir de este equipo. El buscador filtra las
 * preguntas por palabras, con o sin acentos.
 */

const PREGUNTAS = [
  {
    grupo: 'Primeros pasos',
    pregunta: '¿Qué necesito para empezar?',
    respuesta: 'Solo dos cosas: el motor local (llama-server, unos 200 MB) y un modelo. '
      + 'Al primer arranque MATEO te ofrece el modelo ligero de 1,2 GB con un botón: '
      + 'se descarga una sola vez y después todo responde sin internet.',
  },
  {
    grupo: 'Primeros pasos',
    pregunta: '¿Cuánto tarda la primera descarga?',
    respuesta: 'Depende de tu conexión. El modelo ligero pesa 1,2 GB; con una conexión '
      + 'normal son unos minutos. La barra de progreso enseña el porcentaje real y, '
      + 'al terminar, MATEO activa el modelo y mide su velocidad en tu PC.',
  },
  {
    grupo: 'Primeros pasos',
    pregunta: '¿Puedo volver a ver el tutorial?',
    respuesta: 'Sí. El tutorial de tres pasos se puede reabrir cuando quieras desde '
      + 'esta página o desde Ajustes. Saltarlo una vez basta para que no vuelva a '
      + 'salir solo al arrancar.',
  },
  {
    grupo: 'Modelos y requisitos',
    pregunta: '¿Qué modelo me conviene?',
    respuesta: 'Empieza por el ligero: responde rápido y corre hasta en un PC modesto. '
      + 'Si tu equipo tiene memoria de sobra, los modelos de 7B u 8B escriben mejor, '
      + 'y los de 14B en adelante son para equipos con mucha RAM. En Modelos, cada '
      + 'tarjeta dice su tamaño y la memoria que pide.',
  },
  {
    grupo: 'Modelos y requisitos',
    pregunta: '¿Necesito tarjeta gráfica?',
    respuesta: 'No. Todos los modelos del catálogo corren en CPU, solo que más lento. '
      + 'Con tarjeta gráfica van más rápido si el modelo cabe en su memoria; si no '
      + 'cabe entero, MATEO reparte el trabajo entre la tarjeta y la RAM.',
  },
  {
    grupo: 'Modelos y requisitos',
    pregunta: '¿Cómo sé qué tan rápido responde mi PC?',
    respuesta: 'Con la prueba de velocidad de esta página y de Modelos: genera una '
      + 'respuesta real con tu modelo y mide el tiempo hasta la primera palabra, '
      + 'la duración total y las palabras por segundo. Sin modelo instalado no hay '
      + 'cifra: se mide cuando haya uno, nunca se inventa.',
  },
  {
    grupo: 'Modelos y requisitos',
    pregunta: '¿Puedo borrar un modelo que ya no uso?',
    respuesta: 'Sí, en Modelos, en la lista de modelos instalados. Borrarlo libera '
      + 'su espacio en disco y no toca tus conversaciones. Si era el modelo activo, '
      + 'elige otro con el botón «Usar».',
  },
  {
    grupo: 'Jarvis',
    pregunta: '¿Cómo hablo con Jarvis?',
    respuesta: 'Entra en la página Jarvis y di «MATEO» para despertarlo; después '
      + 'habla normal. Te responde en voz alta y la conversación sigue hasta que '
      + 'lo detienes. La primera vez puede pedirte descargar el modelo de voz, '
      + 'que también es local.',
  },
  {
    grupo: 'Jarvis',
    pregunta: '¿Jarvis puede tocar mi PC sin mi permiso?',
    respuesta: 'No. Las funciones que actúan sobre tu equipo nacen apagadas y se '
      + 'activan una a una en Ajustes. Además, antes de ejecutar una acción, '
      + 'Jarvis te pide confirmación en voz alta.',
  },
  {
    grupo: 'Jarvis',
    pregunta: '¿Jarvis escucha todo el tiempo?',
    respuesta: 'Solo si tú lo activas. La palabra de activación «MATEO» se detecta '
      + 'en tu propio equipo y los turnos sin la palabra se descartan sin '
      + 'guardarse. Puedes pausarlo todo desde sus controles.',
  },
  {
    grupo: 'Privacidad',
    pregunta: '¿Mis conversaciones salen de mi PC?',
    respuesta: 'No. El modelo corre en tu equipo y tus conversaciones, memoria y '
      + 'archivos se guardan en tu disco. Tus cosas nunca salen de tu PC: gratis, '
      + 'sin suscripción y sin cuentas.',
  },
  {
    grupo: 'Privacidad',
    pregunta: '¿Cuándo usa internet MATEO?',
    respuesta: 'Solo cuando tú lo pides: descargar un modelo o el motor, buscar en '
      + 'Hugging Face, o las funciones opcionales que actives en Ajustes y que lo '
      + 'dicen claramente. Sin eso, funciona sin conexión.',
  },
  {
    grupo: 'Problemas frecuentes',
    pregunta: 'MATEO no responde, ¿qué reviso?',
    respuesta: 'Primero, que haya un modelo instalado y activo en Modelos. Después, '
      + 'en Ajustes, «Comprobar instalación» revisa carpetas, base de datos, motor '
      + 'y modelos, y te dice qué falla con palabras claras.',
  },
  {
    grupo: 'Problemas frecuentes',
    pregunta: 'La primera respuesta tarda mucho, ¿es normal?',
    respuesta: 'Sí: la primera vez el modelo se carga en memoria y eso lleva su '
      + 'tiempo, sobre todo con modelos grandes o en CPU. Las siguientes respuestas '
      + 'empiezan mucho antes. La prueba de velocidad lo dice en su etiqueta cuando '
      + 'la medición incluye la carga.',
  },
  {
    grupo: 'Problemas frecuentes',
    pregunta: 'El modelo responde raro o se equivoca, ¿por qué?',
    respuesta: 'Los modelos locales pequeños son rápidos y privados, pero saben '
      + 'menos que los grandes de internet y a veces inventan datos. Para temas '
      + 'importantes, contrasta la respuesta; un modelo más grande, si tu PC lo '
      + 'aguanta, suele acertar más.',
  },
];

const sinAcentos = texto => texto
  .toLowerCase()
  .normalize('NFD')
  .replace(/[\u0300-\u036f]/g, '');

export function Help({ data }) {
  const [busqueda, setBusqueda] = useState('');
  const [abierta, setAbierta] = useState(null);

  const visibles = useMemo(() => {
    const aguja = sinAcentos(busqueda.trim());
    if (!aguja) return PREGUNTAS;
    return PREGUNTAS.filter(p => sinAcentos(
      `${p.grupo} ${p.pregunta} ${p.respuesta}`).includes(aguja));
  }, [busqueda]);

  const grupos = useMemo(() => {
    const orden = [];
    for (const p of visibles) {
      if (!orden.includes(p.grupo)) orden.push(p.grupo);
    }
    return orden;
  }, [visibles]);

  const buscando = busqueda.trim().length > 0;

  return (
    <div className="page">
      <div className="page-inner">
        <motion.div className="pagehead" {...subir}>
          <div>
            <span className="kicker">Sin internet ni cuentas</span>
            <h1>Ayuda</h1>
            <p>Todo lo necesario para empezar, explicado dentro de la aplicación.</p>
          </div>
          <div className="pagehead-actions">
            <Button variant="primary" onClick={() => acciones.abrirTutorial()}>
              <Icon name="book" size={15} /> Ver el tutorial
            </Button>
          </div>
        </motion.div>

        <Panel className="card" style={{ marginBottom: 18 }}>
          <div className="card-head">
            <b>Empieza en tres pasos</b>
            <small>El tutorial del primer arranque</small>
          </div>
          <div className="onb-steps" style={{ margin: 0 }}>
            {PASOS_TUTORIAL.map((paso, i) => (
              <div key={paso.titulo} className="onb-step">
                <span className="num">{i + 1}</span>
                <div>
                  <b>{paso.titulo}</b>
                  <small>{paso.texto}</small>
                </div>
              </div>
            ))}
          </div>
        </Panel>

        <SpeedTestCard data={data} />

        <label className="side-search ayuda-buscar">
          <Icon name="search" size={15} />
          <input
            value={busqueda}
            onChange={e => setBusqueda(e.target.value)}
            placeholder="Buscar en la ayuda: modelo, Jarvis, privacidad…"
            aria-label="Buscar en la ayuda"
          />
        </label>

        {visibles.length === 0 && (
          <div className="vacio">
            <span className="vacio-ico"><Icon name="search" size={22} /></span>
            <b>Sin resultados para «{busqueda.trim()}»</b>
            <p>Prueba con otra palabra, por ejemplo «modelo», «voz» o «internet».</p>
          </div>
        )}

        {grupos.map(grupo => (
          <Panel key={grupo} className="card" style={{ marginBottom: 18 }}>
            <div className="card-head">
              <b>{grupo}</b>
              <small>{visibles.filter(p => p.grupo === grupo).length} preguntas</small>
            </div>
            <div className="faq-lista">
              {visibles.filter(p => p.grupo === grupo).map(p => {
                const expandida = buscando || abierta === p.pregunta;
                return (
                  <div key={p.pregunta} className="faq-item">
                    <button
                      type="button"
                      className="faq-pregunta"
                      aria-expanded={expandida}
                      onClick={() => setAbierta(expandida && !buscando ? null : p.pregunta)}
                    >
                      <span>{p.pregunta}</span>
                      <span className="faq-chevron" data-on={expandida ? 'true' : 'false'}>
                        <Icon name="chevron" size={15} />
                      </span>
                    </button>
                    {expandida && <p className="faq-respuesta">{p.respuesta}</p>}
                  </div>
                );
              })}
            </div>
          </Panel>
        ))}
      </div>
    </div>
  );
}
