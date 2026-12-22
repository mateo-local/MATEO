/**
 * Markdown mínimo a JSX.
 *
 * Devuelve elementos de React en vez de una cadena de HTML: React escapa el
 * texto por su cuenta, así que no hace falta inyectar HTML ni sanear nada, y
 * una respuesta del modelo no puede inyectar etiquetas.
 *
 * Cubre lo que un modelo local produce de verdad: párrafos, encabezados,
 * listas, código con y sin cercas, citas, tablas simples y énfasis en línea.
 */

import { Fragment } from 'react';

/* ------------------------------------------------------------- en línea */
const EN_LINEA = /(\*\*[^*]+\*\*|__[^_]+__|\*[^*\n]+\*|`[^`\n]+`|\[[^\]]+\]\([^)\s]+\))/g;

function enLinea(texto, clave) {
  const partes = texto.split(EN_LINEA).filter(p => p !== '' && p !== undefined);
  return partes.map((parte, i) => {
    const k = `${clave}-${i}`;
    if (/^\*\*[\s\S]+\*\*$/.test(parte) || /^__[\s\S]+__$/.test(parte)) {
      return <strong key={k}>{parte.slice(2, -2)}</strong>;
    }
    if (/^\*[^*]+\*$/.test(parte)) {
      return <em key={k}>{parte.slice(1, -1)}</em>;
    }
    if (/^`[^`]+`$/.test(parte)) {
      return <code key={k}>{parte.slice(1, -1)}</code>;
    }
    const enlace = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(parte);
    if (enlace) {
      // Solo se permiten http(s) y mailto: un `javascript:` no se convierte
      // en enlace, se deja como texto.
      const seguro = /^(https?:|mailto:)/i.test(enlace[2]);
      return seguro
        ? <a key={k} href={enlace[2]} target="_blank" rel="noreferrer">{enlace[1]}</a>
        : <Fragment key={k}>{parte}</Fragment>;
    }
    return <Fragment key={k}>{parte}</Fragment>;
  });
}

/* ------------------------------------------------------------ por bloques */
export function Markdown({ texto }) {
  if (!texto) return null;

  const lineas = String(texto).split('\n');
  const bloques = [];
  let i = 0;

  const suelta = (nodo) => bloques.push(<Fragment key={`b${bloques.length}`}>{nodo}</Fragment>);

  while (i < lineas.length) {
    const linea = lineas[i];

    // Cerca de código: ```lang ... ```
    if (/^```/.test(linea.trim())) {
      const cuerpo = [];
      i += 1;
      while (i < lineas.length && !/^```/.test(lineas[i].trim())) {
        cuerpo.push(lineas[i]);
        i += 1;
      }
      i += 1; // cierra la cerca
      suelta(<pre><code>{cuerpo.join('\n')}</code></pre>);
      continue;
    }

    // Encabezado
    const titulo = /^(#{1,4})\s+(.*)$/.exec(linea);
    if (titulo) {
      const nivel = Math.min(titulo[1].length + 2, 5); // h3..h5 dentro de la burbuja
      const Etiqueta = `h${nivel}`;
      suelta(<Etiqueta>{enLinea(titulo[2], `h${i}`)}</Etiqueta>);
      i += 1;
      continue;
    }

    // Lista con viñetas o numerada
    if (/^\s*([-*+]|\d+\.)\s+/.test(linea)) {
      const ordenada = /^\s*\d+\./.test(linea);
      const items = [];
      while (i < lineas.length && /^\s*([-*+]|\d+\.)\s+/.test(lineas[i])) {
        const contenido = lineas[i].replace(/^\s*([-*+]|\d+\.)\s+/, '');
        items.push(<li key={`li${i}`}>{enLinea(contenido, `li${i}`)}</li>);
        i += 1;
      }
      suelta(ordenada ? <ol>{items}</ol> : <ul>{items}</ul>);
      continue;
    }

    // Cita
    if (/^\s*>\s?/.test(linea)) {
      const cuerpo = [];
      while (i < lineas.length && /^\s*>\s?/.test(lineas[i])) {
        cuerpo.push(lineas[i].replace(/^\s*>\s?/, ''));
        i += 1;
      }
      suelta(<blockquote>{enLinea(cuerpo.join(' '), `q${i}`)}</blockquote>);
      continue;
    }

    // Tabla: una fila de guiones separa cabecera de cuerpo
    if (/\|/.test(linea) && /^\s*\|?[\s:-]+\|[\s:|-]*$/.test(lineas[i + 1] || '')) {
      const celdas = (fila) => fila.split('|').map(c => c.trim()).filter((c, idx, arr) =>
        !(c === '' && (idx === 0 || idx === arr.length - 1)));
      const cabecera = celdas(linea);
      i += 2;
      const filas = [];
      while (i < lineas.length && /\|/.test(lineas[i])) {
        filas.push(celdas(lineas[i]));
        i += 1;
      }
      suelta(
        <table>
          <thead><tr>{cabecera.map((c, k) => <th key={k}>{enLinea(c, `th${k}`)}</th>)}</tr></thead>
          <tbody>
            {filas.map((fila, k) => (
              <tr key={k}>{fila.map((c, j) => <td key={j}>{enLinea(c, `td${k}${j}`)}</td>)}</tr>
            ))}
          </tbody>
        </table>,
      );
      continue;
    }

    // Línea en blanco
    if (linea.trim() === '') {
      i += 1;
      continue;
    }

    // Párrafo: se acumula hasta una línea vacía o el principio de otro bloque
    const parrafo = [];
    while (
      i < lineas.length &&
      lineas[i].trim() !== '' &&
      !/^```/.test(lineas[i].trim()) &&
      !/^(#{1,4})\s+/.test(lineas[i]) &&
      !/^\s*([-*+]|\d+\.)\s+/.test(lineas[i]) &&
      !/^\s*>\s?/.test(lineas[i])
    ) {
      parrafo.push(lineas[i]);
      i += 1;
    }
    suelta(<p>{enLinea(parrafo.join(' '), `p${i}`)}</p>);
  }

  return <>{bloques}</>;
}
