/**
 * [1.7.56] Normalización de datos del puente — raíz del React error #31.
 *
 * Mateo lo vio en Jarvis al parar y en Ajustes: «Objects are not valid
 * as a React child». En demo todos los campos de texto son strings y
 * las capturas no lo cazaban, pero el backend real puede mandar un
 * objeto donde la UI espera texto (un error `{message: …}`, una copia
 * `{name: …}` sin nombre, un modelo `{label: …}`, un aviso
 * `{mensaje: …}`…). Pintado directo como hijo, React tumba la página
 * entera (ErrorBoundary).
 *
 * La corrección vive en la ENTRADA (store.js): todo payload del puente
 * pasa por `normalizarDatos` antes de guardarse. Los campos conocidos
 * de texto se convierten a string extrayendo su campo legible
 * (.message/.mensaje/.text/.texto/.label/.name/.nombre/…); las listas
 * de strings convierten cada elemento objeto igual. El error real se
 * sigue enseñando con su mensaje: nada se oculta, solo se extrae.
 */

const CLAVES_TEXTO = new Set([
  'error', 'message', 'mensaje', 'warning', 'reason', 'motivo', 'detail',
  'detalle', 'label', 'etiqueta', 'title', 'titulo', 'name', 'nombre',
  'text', 'texto', 'content', 'contenido', 'nota', 'note', 'integrity_note',
  'hardwareText', 'currentModel', 'version', 'ciudad', 'url', 'codigo',
  'state', 'partial', 'tema_en_curso', 'ultimo', 'atribucion',
  'gpuNombre', 'profile', 'hotkey', 'dictado_hotkey', 'clima_ciudad',
  'casa_url', 'jarvis_salida_audio', 'proactivo_silencio_inicio',
  'proactivo_silencio_fin', 'bot_allowed_discord_ids',
  'bot_allowed_telegram_ids', 'terminalOutput', 'lastRoute',
  'ruta', 'file', 'archivo', 'license', 'licencia', 'description',
  'descripcion', 'command', 'comando', 'categoria', 'tipo', 'fecha',
  'role', 'code', 'endpoint', 'repo',
  'usuario', 'combination',
  'ttsEngine', 'personalidad', 'tema', 'nucleo', 'colorEstado', 'kind',
  'preview', 'imagen', 'mcp_url', 'satelite_url', 'mcp_token',
]);

const CLAVES_LISTA_TEXTO = new Set([
  'models', 'profiles', 'razones', 'documentos_carpetas', 'discordIds',
  'telegramIds', 'installedCatalog',
]);

/** Extrae el texto legible de cualquier valor del puente. */
export function textoSeguro(valor) {
  if (valor == null || valor === false) return '';
  if (typeof valor === 'string') return valor;
  if (typeof valor === 'number' || typeof valor === 'boolean') return String(valor);
  if (Array.isArray(valor)) return valor.map(textoSeguro).filter(Boolean).join(' ');
  if (typeof valor === 'object') {
    for (const clave of ['message', 'mensaje', 'text', 'texto', 'content',
      'contenido', 'label', 'etiqueta', 'title', 'titulo', 'name', 'nombre',
      'detail', 'detalle', 'error', 'warning', 'reason', 'motivo', 'value',
      'valor', 'id', 'code']) {
      const dentro = textoSeguro(valor[clave]);
      if (dentro) return dentro;
    }
    return '';
  }
  return '';
}

/**
 * Copia normalizada del payload: campos de texto siempre string,
 * listas de texto siempre strings, el resto intacto (números,
 * booleanos y estructuras se respetan tal cual).
 */
export function normalizarDatos(valor, clave = '') {
  if (Array.isArray(valor)) {
    if (CLAVES_LISTA_TEXTO.has(clave)) {
      return valor.map(v => (v != null && typeof v === 'object'
        ? textoSeguro(v) : v));
    }
    // [1.7.56] Culpable exacto cazado con ?objetos=1: una copia
    // {size_mb} sin `name` se pintaba como {b.name || b} en Ajustes
    // → error #31 con keys {size_mb}. Nombre siempre string.
    if (clave === 'backups' || clave === 'snapshots') {
      return valor.map(v => (v != null && typeof v === 'object'
        ? { ...normalizarDatos(v, ''),
            name: textoSeguro(v.name) || 'Copia de seguridad' }
        : { name: textoSeguro(v) || 'Copia de seguridad' }));
    }
    return valor.map(v => normalizarDatos(v, ''));
  }
  if (valor != null && typeof valor === 'object') {
    const salida = {};
    for (const [k, v] of Object.entries(valor)) {
      salida[k] = CLAVES_TEXTO.has(k) && v != null && typeof v === 'object'
        ? textoSeguro(v)
        : normalizarDatos(v, k);
    }
    return salida;
  }
  return valor;
}
