import { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { Icon } from '../components/Icon.jsx';
import { Button, Panel, subir } from '../components/ui.jsx';
import { bridge, esDemo, on } from '../lib/bridge.js';
import { acciones, useStore } from '../lib/store.js';

/**
 * Imágenes: genera imágenes a partir de texto con un modelo de difusión local.
 *
 * Los modelos de texto (Qwen y compañía) NO pueden dibujar: hace falta el
 * modelo de difusión Stable Diffusion 1.5, que se instala aparte (~4,3 GB)
 * y se ejecuta con `diffusers` sobre la GPU. Todo es local y sin internet
 * durante la generación.
 *
 * Cómo se conecta: el estado del modelo llega en `data.images` (lo pone
 * `Backend.state()` en `ui/webstudio.py`), la descarga usa el progreso que
 * ya existe, y la imagen terminada llega por la señal `imageGenerated` con
 * la ruta del PNG. Los slots son `installImageModel` y `generateImage`, y
 * desde 1.5.0 también `pickImageToTransform` y `transformImage` (img2img:
 * la ruta elegida llega por la señal `imagePicked`).
 *
 * MODO DEMOSTRACIÓN: fuera de Qt (navegador normal, para diseñar) la página
 * simula la instalación y la generación con temporizadores. La imagen que se
 * muestra entonces es un PLACEHOLDER etiquetado como simulado, nunca una
 * imagen real: no hay modelo descargado aquí.
 */

const MODELO = {
  label: 'Stable Diffusion 1.5',
  size_gb: 4.3,
  min_vram_gb: 4,
  repo: 'runwayml/stable-diffusion-v1-5',
};

/** Placeholder visible solo en modo demostración, etiquetado como tal. */
function placeholderDemo() {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512">`
    + `<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">`
    + `<stop offset="0" stop-color="#1c2b1a"/><stop offset="1" stop-color="#0a0f0a"/>`
    + `</linearGradient></defs><rect width="512" height="512" fill="url(#g)"/>`
    + `<text x="256" y="240" fill="#53FC18" font-size="22" font-family="sans-serif" text-anchor="middle">Imagen simulada</text>`
    + `<text x="256" y="272" fill="#aaaaaa" font-size="14" font-family="sans-serif" text-anchor="middle">Modo demostración: sin modelo real</text>`
    + `</svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

export function Images({ data }) {
  const { progress } = useStore();
  // 'comprobando' | 'sin-modelo' | 'descargando' | 'generando' | 'listo' | 'error' | 'pendiente-backend'
  const [estado, setEstado] = useState('comprobando');
  const [info, setInfo] = useState(null);
  const [prompt, setPrompt] = useState('');
  const [negativo, setNegativo] = useState('borroso, deforme, texto, marca de agua');
  const [tamano, setTamano] = useState(512);
  const [pasos, setPasos] = useState(25);
  const [resultado, setResultado] = useState(null);
  const [error, setError] = useState('');
  // [1.5.0 img2img] Edición de una imagen existente: ruta en disco de la
  // imagen base, su vista previa, el prompt del cambio y la fuerza (10–100;
  // se divide entre 100 al llamar al backend: 0,1–1,0). El mínimo es 10 %:
  // con 0 % el resultado sería la misma imagen y no habría transformación.
  // `transformandoRef` distingue
  // el texto de espera de transformar del de generar.
  const [origen, setOrigen] = useState(null);
  const [origenSrc, setOrigenSrc] = useState(null);
  const [promptEditar, setPromptEditar] = useState('');
  const [fuerza, setFuerza] = useState(75);
  const transformandoRef = useRef(false);
  const temporizadores = useRef([]);
  const generandoRef = useRef(false);

  // El estado del modelo vive en data.images (backend) o se simula en demo.
  useEffect(() => {
    if (esDemo()) {
      temporizadores.current.push(setTimeout(() => {
        setInfo({ ...MODELO, installed: false, diffusers_available: false, ready: false });
        setEstado('sin-modelo');
      }, 400));
      return () => temporizadores.current.forEach(clearTimeout);
    }
    const imagenes = data?.images;
    if (!imagenes) {
      // Backend de una versión anterior, sin soporte de imágenes.
      setEstado('pendiente-backend');
      return undefined;
    }
    const catalogo = data?.imageCatalog?.[0];
    // `status()` trae `size_gb` = GB ya descargados en disco (0 al inicio)
    // y `expected_gb` = tamaño total del modelo, declarado en
    // services/images.py (IMAGE_MODELS['sd15']['size_gb'] = 4.3, suma de los
    // archivos del layout diffusers). El total es lo que se enseña en el
    // badge y en el botón; lo descargado solo aparece como progreso durante
    // la descarga, nunca como tamaño del modelo: antes el 0 del disco pisaba
    // el 4,3 y el botón decía «Instalar modelo de imágenes · 0 GB».
    setInfo({
      ...MODELO,
      ...(catalogo || {}),
      ...imagenes,
      size_gb: imagenes.expected_gb ?? catalogo?.size_gb ?? MODELO.size_gb,
    });
    setEstado(imagenes.ready ? 'listo' : 'sin-modelo');
    return undefined;
  }, [data?.images, data?.imageCatalog]);

  // La imagen terminada llega por señal con su ruta en disco.
  useEffect(() => {
    const quitarGenerada = on('imageGenerated', ruta => {
      generandoRef.current = false;
      setResultado({ src: `file://${ruta}`, ruta, simulada: false });
      setEstado('listo');
    });
    const quitarFallo = on('failed', texto => {
      if (!generandoRef.current) return;
      generandoRef.current = false;
      setError(texto);
      setEstado('error');
    });
    // [1.5.0 img2img] La ruta de la imagen elegida como base para transformar.
    const quitarElegida = on('imagePicked', ruta => {
      setOrigen(ruta);
      setOrigenSrc(`file://${ruta}`);
    });
    return () => { quitarGenerada(); quitarFallo(); quitarElegida(); };
  }, []);

  // El progreso de descarga llega por la misma señal que en Modelos.
  useEffect(() => {
    if (progress && progress.percent >= 100 && estado === 'descargando') {
      acciones.toast('Modelo de imágenes instalado');
      setInfo(i => (i ? { ...i, installed: true, ready: i.diffusers_available } : i));
      setEstado('sin-modelo');
    }
  }, [progress, estado]);

  useEffect(() => () => temporizadores.current.forEach(clearTimeout), []);

  function instalar() {
    setError('');
    if (esDemo()) {
      setEstado('descargando');
      const pasosDemo = [18, 41, 66, 88, 100];
      pasosDemo.forEach((pct, i) => {
        temporizadores.current.push(setTimeout(() => {
          if (pct === 100) {
            acciones.toast('Modelo de imágenes instalado (simulación)');
            setInfo(ii => ({ ...ii, installed: true, diffusers_available: true, ready: true }));
            setEstado('listo');
          }
        }, 500 * (i + 1)));
      });
      return;
    }
    setEstado('descargando');
    bridge.installImageModel('sd15');
  }

  function generar() {
    if (!prompt.trim()) {
      setError('Escribe qué quieres ver en la imagen.');
      return;
    }
    setError('');
    setResultado(null);
    transformandoRef.current = false;
    if (esDemo()) {
      setEstado('generando');
      temporizadores.current.push(setTimeout(() => {
        setResultado({ src: placeholderDemo(), ruta: '(simulación: no se guardó ningún archivo)', simulada: true });
        setEstado('listo');
      }, 2200));
      return;
    }
    setEstado('generando');
    generandoRef.current = true;
    bridge.generateImage(prompt.trim(), negativo, tamano, tamano, pasos, 7.5, -1);
  }

  // [1.5.0 img2img] Editar una imagen existente: se elige con el diálogo
  // del sistema (el backend emite `imagePicked` con la ruta) y se
  // transforma con el mismo modelo SD 1.5. El resultado llega por la señal
  // `imageGenerated`, igual que la generación desde cero.
  function elegirOrigen() {
    setError('');
    if (esDemo()) {
      setOrigen('(simulación: imagen de ejemplo)');
      setOrigenSrc(placeholderDemo());
      return;
    }
    bridge.pickImageToTransform();
  }

  function transformar() {
    if (!origen) {
      setError('Primero elige la imagen que quieres transformar.');
      return;
    }
    if (!promptEditar.trim()) {
      setError('Escribe qué cambio quieres en la imagen.');
      return;
    }
    setError('');
    setResultado(null);
    transformandoRef.current = true;
    if (esDemo()) {
      setEstado('generando');
      temporizadores.current.push(setTimeout(() => {
        transformandoRef.current = false;
        setResultado({ src: placeholderDemo(), ruta: '(simulación: no se guardó ningún archivo)', simulada: true });
        setEstado('listo');
      }, 2200));
      return;
    }
    setEstado('generando');
    generandoRef.current = true;
    bridge.transformImage(origen, promptEditar.trim(), negativo, fuerza / 100, pasos, 7.5, -1);
  }

  const listoParaGenerar = info?.ready || (esDemo() && info?.installed);

  // GB descargados, estimados a partir del porcentaje que emite el backend.
  // El backend solo reporta porcentaje por archivo (services/downloader.py:
  // Installer._report recibe done/total del archivo en curso), no los bytes
  // acumulados, así que la cifra lleva «~» y solo se enseña mientras hay
  // progreso. El tamaño total es info.size_gb y no cambia durante la
  // descarga. En modo demo no hay progreso y la línea no aparece.
  const descargadoGb = progress?.percent != null && info
    ? ((progress.percent / 100) * info.size_gb).toFixed(1)
    : null;

  return (
    <div className="page">
      <div className="page-inner">
        <motion.div className="pagehead" {...subir}>
          <div>
            <span className="kicker">Difusión local</span>
            <h1>Imágenes</h1>
            <p>Describe lo que quieres ver y MATEO lo dibuja en este equipo, sin internet.</p>
          </div>
        </motion.div>

        {estado === 'pendiente-backend' && (
          <Panel className="card" style={{ borderColor: 'var(--warn-line, #7a5b00)' }}>
            <div className="inline" style={{ gap: 8 }}>
              <Icon name="shield" size={16} />
              <div>
                <b>Esta versión del backend no trae el soporte de imágenes</b>
                <p style={{ margin: '4px 0 0', color: 'var(--muted)', fontSize: 13 }}>
                  La página necesita el campo <span className="mono">images</span> en el estado
                  y los slots <span className="mono">installImageModel</span> /{' '}
                  <span className="mono">generateImage</span> de <span className="mono">ui/webstudio.py</span>.
                  Los modelos de texto siguen funcionando igual.
                </p>
              </div>
            </div>
          </Panel>
        )}

        {estado === 'comprobando' && <p className="mono">Comprobando el modelo de imágenes…</p>}

        {(estado === 'sin-modelo' || estado === 'descargando') && info && (
          <Panel className="card" style={{ marginBottom: 18 }}>
            <div className="card-head">
              <b>{info.label}</b>
              <span className="badge badge-muted">{info.size_gb} GB · mín. {info.min_vram_gb} GB VRAM</span>
            </div>
            <p style={{ margin: '0 0 10px', fontSize: 13, color: 'var(--muted)' }}>
              El modelo de difusión que dibuja. Se descarga una sola vez desde HuggingFace
              (<span className="mono">{info.repo}</span>) y después genera sin internet.
              Los modelos de texto del catálogo no pueden hacer esto: son de lenguaje, no de imagen.
            </p>
            {estado === 'descargando' ? (
              <>
                <div className="progress" style={{ marginBottom: 8 }}>
                  <motion.i
                    animate={{ width: `${progress?.percent || 0}%` }}
                    transition={{ type: 'spring', stiffness: 120, damping: 22 }}
                    style={{ width: 0 }}
                  />
                </div>
                <span className="mono">{progress?.text || 'Descargando modelo de imágenes…'}</span>
                {descargadoGb !== null && (
                  <p className="mono" style={{ margin: '6px 0 0', fontSize: 12 }}>
                    Descargado: ~{descargadoGb} GB de {info.size_gb} GB
                  </p>
                )}
              </>
            ) : (
              <Button variant="primary" onClick={instalar}>
                <Icon name="download" size={15} /> Instalar modelo de imágenes · {info.size_gb} GB
              </Button>
            )}
            {!info.diffusers_available && estado !== 'descargando' && (
              <p style={{ margin: '10px 0 0', fontSize: 13, color: 'var(--muted)' }}>
                Además hace falta instalar las librerías de difusión (una sola vez):
                <br />
                <span className="mono">pip install diffusers torch --index-url https://download.pytorch.org/whl/cu121</span>{' '}
                <Button size="sm" variant="ghost" onClick={() => navigator.clipboard?.writeText('pip install diffusers torch --index-url https://download.pytorch.org/whl/cu121')}>
                  <Icon name="copy" size={13} /> Copiar comando
                </Button>
              </p>
            )}
          </Panel>
        )}

        {(estado === 'generando' || estado === 'listo' || estado === 'error' || listoParaGenerar) && (
          <Panel className="card" style={{ marginBottom: 18 }}>
            <div className="card-head">
              <b>Generar imagen</b>
              {info?.installed && <span className="badge badge-ok"><Icon name="check" size={10} /> Modelo instalado</span>}
            </div>
            <label className="side-label" style={{ marginBottom: 6 }}>Describe la imagen (en inglés funciona mejor)</label>
            <textarea
              className="field"
              rows={3}
              value={prompt}
              onChange={e => setPrompt(e.target.value)}
              placeholder="Ej.: a fox in a neon forest at night, detailed, cinematic light"
              disabled={estado === 'generando'}
              style={{ width: '100%', resize: 'vertical', marginBottom: 10 }}
            />
            <div className="inline" style={{ gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
              <label style={{ fontSize: 13, color: 'var(--muted)' }}>
                Tamaño{' '}
                <select className="field" value={tamano} onChange={e => setTamano(Number(e.target.value))} disabled={estado === 'generando'}>
                  <option value={256}>256 × 256</option>
                  <option value={512}>512 × 512</option>
                  <option value={768}>768 × 768</option>
                  <option value={1024}>1024 × 1024</option>
                </select>
              </label>
              <label style={{ fontSize: 13, color: 'var(--muted)' }}>
                Pasos{' '}
                <input className="field" type="number" min={1} max={50} value={pasos}
                  onChange={e => setPasos(Number(e.target.value))} disabled={estado === 'generando'}
                  style={{ width: 70 }} />
              </label>
            </div>
            <label className="side-label" style={{ marginBottom: 6 }}>Qué evitar (opcional)</label>
            <input
              className="field"
              value={negativo}
              onChange={e => setNegativo(e.target.value)}
              disabled={estado === 'generando'}
              style={{ width: '100%', marginBottom: 12 }}
            />
            <Button variant="primary" onClick={generar} disabled={estado === 'generando' || !listoParaGenerar}>
              <Icon name="image" size={15} /> {estado === 'generando' ? 'Generando…' : 'Generar imagen'}
            </Button>
            {estado === 'generando' && !transformandoRef.current && (
              <p className="mono" style={{ marginTop: 10 }}>Dibujando… en una GPU moderna tarda unos segundos a 512×512.</p>
            )}
            {error && <p style={{ color: 'var(--danger, #e5484d)', marginTop: 10, fontSize: 13 }}>{error}</p>}
          </Panel>
        )}

        {/* [1.5.0 img2img] Transformar una imagen que ya existe, con el
            mismo modelo SD 1.5. Solo se enseña cuando el modelo está listo;
            sin modelo o sin diffusers la página ya avisa arriba qué falta
            y este bloque ni aparece, así que nada se rompe. */}
        {(estado === 'generando' || estado === 'listo' || estado === 'error' || listoParaGenerar) && (
          <Panel className="card" style={{ marginBottom: 18 }}>
            <div className="card-head">
              <b>Transformar una imagen</b>
              {origen && <span className="badge badge-ok"><Icon name="check" size={10} /> Imagen elegida</span>}
            </div>
            <p style={{ margin: '0 0 10px', fontSize: 13, color: 'var(--muted)' }}>
              Sube una foto o una imagen generada y describe el cambio. La fuerza decide
              cuánto se aleja de la original: baja la retoca, alta la rehace casi por
              completo. Tu imagen original nunca se modifica: el resultado se guarda
              como un archivo nuevo.
            </p>
            <Button onClick={elegirOrigen} disabled={estado === 'generando'}>
              <Icon name="upload" size={15} /> {origen ? 'Cambiar imagen…' : 'Elegir imagen…'}
            </Button>
            {origenSrc && (
              <>
                <img
                  src={origenSrc}
                  alt="Imagen original para transformar"
                  style={{ width: '100%', maxWidth: 256, borderRadius: 12, display: 'block', marginTop: 12 }}
                />
                <p className="mono" style={{ marginTop: 8, overflowWrap: 'anywhere', fontSize: 12 }}>{origen}</p>
              </>
            )}
            <label className="side-label" style={{ marginTop: 12, marginBottom: 6 }}>Describe el cambio (en inglés funciona mejor)</label>
            <textarea
              className="field"
              rows={2}
              value={promptEditar}
              onChange={e => setPromptEditar(e.target.value)}
              placeholder="Ej.: turn it into a watercolor painting, warm sunset light"
              disabled={estado === 'generando'}
              style={{ width: '100%', resize: 'vertical', marginBottom: 10 }}
            />
            <label style={{ fontSize: 13, color: 'var(--muted)', display: 'block', marginBottom: 10 }}>
              Fuerza de la transformación: <b style={{ color: 'var(--text)' }}>{fuerza} %</b>
              <input
                type="range"
                min={10}
                max={100}
                value={fuerza}
                onChange={e => setFuerza(Number(e.target.value))}
                disabled={estado === 'generando'}
                style={{ width: '100%', accentColor: 'var(--accent)', marginTop: 4 }}
              />
              <span style={{ fontSize: 12 }}>10 % = casi igual a la original · 100 % = casi una imagen nueva</span>
            </label>
            <Button variant="primary" onClick={transformar} disabled={estado === 'generando' || !listoParaGenerar || !origen}>
              <Icon name="image" size={15} /> {estado === 'generando' && transformandoRef.current ? 'Transformando…' : 'Transformar imagen'}
            </Button>
            {estado === 'generando' && transformandoRef.current && (
              <p className="mono" style={{ marginTop: 10 }}>Transformando tu imagen… en una GPU moderna tarda unos segundos.</p>
            )}
            {error && transformandoRef.current && <p style={{ color: 'var(--danger, #e5484d)', marginTop: 10, fontSize: 13 }}>{error}</p>}
          </Panel>
        )}

        {resultado && (
          <Panel className="card">
            <div className="card-head">
              <b>Resultado</b>
              {resultado.simulada && <span className="badge badge-warn">Simulada (demo)</span>}
            </div>
            <img
              src={resultado.src}
              alt={promptEditar || prompt}
              style={{ width: '100%', maxWidth: 512, borderRadius: 12, display: 'block' }}
            />
            <p className="mono" style={{ marginTop: 10, overflowWrap: 'anywhere' }}>{resultado.ruta}</p>
            {resultado.simulada && (
              <p style={{ fontSize: 13, color: 'var(--muted)' }}>
                En modo demostración no hay modelo real: esto es solo una imagen de ejemplo para ver el diseño.
                Con el modelo instalado, aquí aparece la imagen generada.
              </p>
            )}
          </Panel>
        )}

        <Panel className="card" style={{ marginTop: 18 }}>
          <div className="card-head"><b>Qué puede y qué no puede hacer</b></div>
          <p style={{ margin: 0, fontSize: 13, color: 'var(--muted)' }}>
            Sí: crear imágenes nuevas a partir de una descripción, y transformar una
            imagen que ya tengas (describe el cambio y elige la fuerza), en local
            y sin subir nada a internet.
            No: generar video, ni rellenar una zona marcada de la imagen (inpainting).
          </p>
        </Panel>
      </div>
    </div>
  );
}
