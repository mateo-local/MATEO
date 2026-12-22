"""Compañero iPhone por LAN — Jarvis completo en el cel (1.7.32).

[1.7.32 P2-01] Solo red local de verdad: además de escuchar en la LAN,
cada conexión se comprueba por IP de origen y se rechaza si no es
privada/loopback/link-local. Es HTTP sin cifrar (sin certificado
autofirmado que Safari rechace): úsalo solo en tu Wi-Fi de casa, nunca
en una red pública.

La idea: Mateo abre una página en Safari en su iPhone, conectado al
mismo Wi-Fi de casa, y habla con MATEO (que corre en su PC) por texto
o dictado. Sin nube, sin cuentas y sin abrir nada a internet: el
servidor escucha solo en la red local y SOLO cuando Mateo lo enciende.

Seguridad, que aquí manda:

  · Apagado por defecto y nunca arranca solo: `CompanionLAN()` nace
    con `activo=False`, `iniciar()` sin activar no abre ningún puerto
    y ningún código se genera con el compañero apagado.
  · Emparejamiento con código corto temporal (6 dígitos, 5 minutos,
    un solo uso, intentos limitados) que Mateo lee en su PC y teclea
    en el teléfono. Sin código válido no hay token; sin token, la API
    de chat responde 401 y no llama a ningún callback.
  · Los tokens de sesión son aleatorios largos (`secrets`) y en disco
    se guardan SOLO como hash SHA-256: si alguien lee el JSON de
    estado, no puede hacerse pasar por el teléfono. Revocar un token
    lo mata al instante.
  · Cuerpos con tope de tamaño, JSON validado campo a campo y
    respuestas sin detalle interno en los errores.
  · El bind es 0.0.0.0 porque el teléfono es otro equipo de la LAN;
    por eso mismo el emparejamiento no es opcional. Quien no tenga el
    código solo ve la pantalla de emparejar.

La página es autocontenida (HTML+CSS+JS en un solo documento, sin
fuentes ni scripts externos): oscuro sobrio con acento cian, sin
gradientes, pensada para el iPhone (viewport, safe-area, teclado).
El botón de hablar usa la Web Speech API del navegador
(`SpeechRecognition`/`webkitSpeechRecognition`) si existe; si Safari
no la ofrece, el botón se desactiva y queda el texto, sin fingir que
escucha. La respuesta puede leerse en voz alta con `speechSynthesis`
del propio teléfono si Mateo activa el interruptor.

Este módulo no importa Qt ni el backend de chat: quien lo integra le
pasa `callback_chat(mensaje) -> str` y decide cuándo encenderlo.
"""
from __future__ import annotations

import hashlib
import ipaddress
import hmac
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CODIGO_DIGITOS = 6
CODIGO_VIGENCIA_SEGUNDOS = 300
CODIGO_MAX_INTENTOS = 5
MAX_BODY_BYTES = 64 * 1024
MAX_MENSAJE = 4000
MAX_NOMBRE_DISPOSITIVO = 60

# [1.7.32 P2-01] Orígenes aceptados: solo redes locales de casa.
_REDES_LOCALES = tuple(ipaddress.ip_network(r) for r in (
    '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16',
    '127.0.0.0/8', '169.254.0.0/16',
    '::1/128', 'fe80::/10', 'fc00::/7',
))


def ip_origen_local(direccion):
    """True solo si la IP de origen es privada/loopback/link-local.

    Fail-closed: lo que no se puede interpretar como IP local se
    rechaza. Así, aunque el servidor escuche en 0.0.0.0 (necesario
    para no depender de una IP LAN concreta), una conexión que llegue
    por una interfaz pública o una VPN no autorizada no pasa ni a la
    página de emparejamiento."""
    try:
        ip = ipaddress.ip_address(str(direccion or '').strip())
    except ValueError:
        return False
    # IPv4 mapeada en IPv6 (::ffff:192.168.1.5): se juzga la IPv4.
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in red for red in _REDES_LOCALES)


def _hash(valor):
    return hashlib.sha256(str(valor).encode('utf-8')).hexdigest()


class CompanionLAN:
    """Servidor LAN del compañero móvil. Ver cabecera del módulo.

    `activo` es el interruptor de Mateo: sin él no hay código, no hay
    emparejamiento y `iniciar()` no abre puerto. `ruta_estado`, si se
    pasa, persiste las sesiones (solo hashes) en JSON para que el
    teléfono no tenga que re-emparejarse en cada arranque.
    """

    def __init__(self, activo=False, callback_chat=None,
                 ruta_estado=None, reloj=None, callback_estado=None):
        self.activo = bool(activo)
        self._callback_chat = callback_chat
        # [1.7.31] Estado Jarvis para la píldora móvil (personalidad,
        # estado, micrófono): solo lectura, tras emparejar.
        self._callback_estado = callback_estado
        self._ruta_estado = Path(ruta_estado) if ruta_estado else None
        self._reloj = reloj or time.time
        self._lock = threading.Lock()
        self._codigo = None  # {'hash', 'vence_en', 'intentos'}
        self._sesiones = {}  # hash_token -> {nombre, creado_en, ultimo_uso}
        self._servidor = None
        self._hilo = None
        self._cargar_estado()

    # ------------------------------------------------------- persistencia
    def _cargar_estado(self):
        if self._ruta_estado is None:
            return
        try:
            datos = json.loads(
                self._ruta_estado.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return  # sin estado o corrupto: se empieza sin sesiones
        sesiones = datos.get('sesiones') if isinstance(datos, dict) \
            else None
        if not isinstance(sesiones, dict):
            return
        for hash_token, sesion in sesiones.items():
            if isinstance(hash_token, str) and len(hash_token) == 64 \
                    and isinstance(sesion, dict):
                self._sesiones[hash_token] = {
                    'nombre': str(sesion.get('nombre') or 'Dispositivo')
                    [:MAX_NOMBRE_DISPOSITIVO],
                    'creado_en': sesion.get('creado_en'),
                    'ultimo_uso': sesion.get('ultimo_uso'),
                }

    def _guardar_estado(self):
        if self._ruta_estado is None:
            return
        self._ruta_estado.parent.mkdir(parents=True, exist_ok=True)
        temporal = self._ruta_estado.with_suffix(
            self._ruta_estado.suffix + '.tmp')
        temporal.write_text(
            json.dumps({'sesiones': self._sesiones},
                       ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temporal, self._ruta_estado)

    # ---------------------------------------------------- emparejamiento
    def generar_codigo_emparejamiento(self):
        """Código de 6 dígitos para teclear en el teléfono, o None si
        el compañero está apagado. Generar uno nuevo invalida el
        anterior; caduca a los 5 minutos y sirve una sola vez."""
        if not self.activo:
            return None
        codigo = ''.join(secrets.choice('0123456789')
                         for _ in range(CODIGO_DIGITOS))
        with self._lock:
            self._codigo = {
                'hash': _hash(codigo),
                'vence_en': self._reloj() + CODIGO_VIGENCIA_SEGUNDOS,
                'intentos': 0,
            }
        return codigo

    def emparejar(self, codigo, nombre_dispositivo='iPhone'):
        """Token de sesión si el código es el vigente, o None. El
        código se consume al acertar y se quema tras demasiados
        fallos: probar códigos a lo bruto no sale a cuenta."""
        if not self.activo or not isinstance(codigo, str):
            return None
        nombre = ' '.join(str(nombre_dispositivo or '').split()) \
            [:MAX_NOMBRE_DISPOSITIVO] or 'Dispositivo'
        with self._lock:
            vigente = self._codigo
            if vigente is None \
                    or self._reloj() > vigente['vence_en']:
                self._codigo = None
                return None
            if not hmac.compare_digest(_hash(codigo.strip()),
                                       vigente['hash']):
                vigente['intentos'] += 1
                if vigente['intentos'] >= CODIGO_MAX_INTENTOS:
                    self._codigo = None
                return None
            self._codigo = None  # un solo uso
            token = secrets.token_urlsafe(32)
            ahora = self._reloj()
            self._sesiones[_hash(token)] = {
                'nombre': nombre, 'creado_en': ahora,
                'ultimo_uso': ahora}
            self._guardar_estado()
            return token

    def validar_token(self, token):
        """True si el token es de una sesión viva (y marca su uso)."""
        if not self.activo or not isinstance(token, str) or not token:
            return False
        with self._lock:
            sesion = self._sesiones.get(_hash(token))
            if sesion is None:
                return False
            sesion['ultimo_uso'] = self._reloj()
            self._guardar_estado()
            return True

    def revocar(self, token):
        """Mata una sesión al instante. True si existía."""
        if not isinstance(token, str) or not token:
            return False
        with self._lock:
            if self._sesiones.pop(_hash(token), None) is None:
                return False
            self._guardar_estado()
            return True

    def listar_sesiones(self):
        """Sesiones emparejadas, sin hashes completos ni tokens: lo
        justo para que Mateo reconozca su teléfono en Ajustes."""
        with self._lock:
            return [{'id': hash_token[:8],
                     'nombre': sesion['nombre'],
                     'creado_en': sesion['creado_en'],
                     'ultimo_uso': sesion['ultimo_uso']}
                    for hash_token, sesion in self._sesiones.items()]

    def estado(self):
        return {'activo': self.activo,
                'escuchando': self._servidor is not None,
                'puerto': self._servidor.server_address[1]
                if self._servidor is not None else None,
                'sesiones': len(self._sesiones)}

    # ------------------------------------------------------------ servidor
    def iniciar(self, puerto=0):
        """Arranca el servidor LAN y devuelve el puerto real, o None
        si el compañero está apagado (no se abre ningún puerto).
        `puerto=0` deja que el sistema elija uno libre."""
        if not self.activo:
            return None
        with self._lock:
            if self._servidor is not None:
                return self._servidor.server_address[1]
            companion = self

            class Manejador(_ManejadorCompanion):
                pass
            Manejador.companion = companion
            servidor = ThreadingHTTPServer(('0.0.0.0', int(puerto)),
                                           Manejador)
            servidor.daemon_threads = True
            self._servidor = servidor
            self._hilo = threading.Thread(
                target=servidor.serve_forever, daemon=True,
                name='mateo-companion-lan')
            self._hilo.start()
            return servidor.server_address[1]

    def detener(self):
        """Para el servidor si estaba en marcha. Las sesiones quedan
        guardadas (hashes) para el próximo encendido."""
        with self._lock:
            servidor, self._servidor = self._servidor, None
            hilo, self._hilo = self._hilo, None
        if servidor is not None:
            servidor.shutdown()
            servidor.server_close()
        if hilo is not None:
            hilo.join(timeout=5)


class _ManejadorCompanion(BaseHTTPRequestHandler):
    companion = None
    server_version = 'MATEO-Companion'
    sys_version = ''

    # Sin logs a stderr: la consola de la app no es un registro web.
    def log_message(self, *args):
        pass

    def _responder(self, codigo, cuerpo, tipo='application/json'):
        datos = cuerpo if isinstance(cuerpo, bytes) \
            else cuerpo.encode('utf-8')
        self.send_response(codigo)
        self.send_header('Content-Type', tipo)
        self.send_header('Content-Length', str(len(datos)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(datos)

    def _json(self, codigo, objeto):
        self._responder(codigo, json.dumps(objeto, ensure_ascii=False))

    def _leer_json(self):
        """Dict del cuerpo, o None si falta, sobra o no es JSON
        objeto. El tope de tamaño se aplica antes de leer."""
        try:
            longitud = int(self.headers.get('Content-Length') or '')
        except ValueError:
            return None
        if longitud <= 0 or longitud > MAX_BODY_BYTES:
            return None
        try:
            datos = json.loads(self.rfile.read(longitud)
                               .decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return None
        return datos if isinstance(datos, dict) else None

    def _token(self, datos):
        cabecera = self.headers.get('Authorization') or ''
        if cabecera.lower().startswith('bearer '):
            return cabecera[7:].strip()
        return self.headers.get('X-Mateo-Token') \
            or (datos or {}).get('token')

    def _origen_local(self):
        origen = self.client_address[0] if self.client_address else ''
        return ip_origen_local(origen)

    def do_GET(self):
        if not self._origen_local():
            self._json(403, {'error': 'Solo red local.'})
            return
        if self.path.split('?')[0] == '/':
            self._responder(200, PAGINA_MOVIL,
                            'text/html; charset=utf-8')
        else:
            self._json(404, {'error': 'No existe.'})

    def do_POST(self):
        if not self._origen_local():
            self._json(403, {'error': 'Solo red local.'})
            return
        ruta = self.path.split('?')[0]
        companion = self.companion
        datos = self._leer_json()
        if datos is None:
            self._json(400, {'error': 'Cuerpo no válido.'})
            return
        if ruta == '/api/emparejar':
            codigo = datos.get('codigo')
            nombre = datos.get('nombre') or 'iPhone'
            token = companion.emparejar(
                codigo if isinstance(codigo, str) else '',
                nombre if isinstance(nombre, str) else 'iPhone')
            if token is None:
                self._json(401, {'error': 'Código no válido o '
                                          'caducado.'})
            else:
                self._json(200, {'token': token})
            return
        if ruta == '/api/chat':
            if not companion.validar_token(self._token(datos)):
                self._json(401, {'error': 'Empareja el teléfono '
                                          'primero.'})
                return
            mensaje = datos.get('mensaje')
            if not isinstance(mensaje, str) \
                    or not mensaje.strip() \
                    or len(mensaje) > MAX_MENSAJE:
                self._json(400, {'error': 'Mensaje no válido.'})
                return
            if companion._callback_chat is None:
                self._json(503, {'error': 'MATEO no está listo para '
                                          'responder ahora mismo.'})
                return
            try:
                respuesta = companion._callback_chat(mensaje.strip())
            except Exception:
                self._json(500, {'error': 'Algo falló en la PC al '
                                          'responder.'})
                return
            self._json(200, {'respuesta': str(respuesta)})
            return
        if ruta == '/api/estado':  # [1.7.31] píldora Jarvis móvil
            if not companion.validar_token(self._token(datos)):
                self._json(401, {'error': 'Sesión no válida.'})
                return
            estado = {}
            if companion._callback_estado is not None:
                try:
                    estado = companion._callback_estado() or {}
                except Exception:
                    estado = {}
            self._json(200, {'estado': estado})
            return
        if ruta == '/api/revocar':
            token = self._token(datos)
            if not companion.validar_token(token):
                self._json(401, {'error': 'Sesión no válida.'})
                return
            companion.revocar(token)
            self._json(200, {'revocado': True})
            return
        self._json(404, {'error': 'No existe.'})


# Página móvil autocontenida: sin recursos externos, oscuro sobrio con
# acento cian y sin gradientes. El token vive en localStorage del
# teléfono; el código de emparejamiento nunca se guarda.
PAGINA_MOVIL = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark">
<title>MATEO · Compañero</title>
<style>
  :root { --fondo:#0b0f14; --panel:#121922; --borde:#223041;
          --texto:#e8eef4; --suave:#93a5b5; --cian:#22d3ee;
          --cian-texto:#06222b; }
  * { box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
  body { margin:0; background:var(--fondo); color:var(--texto);
         font-family:-apple-system, BlinkMacSystemFont, "Segoe UI",
                     Roboto, Helvetica, Arial, sans-serif;
         display:flex; flex-direction:column; height:100dvh; }
  header { padding:calc(14px + env(safe-area-inset-top)) 18px 12px;
           border-bottom:1px solid var(--borde); background:var(--panel);
           display:flex; align-items:center; gap:12px; }
  .marca { width:36px; height:36px; border:2px solid var(--cian);
           border-radius:50%; display:flex; align-items:center;
           justify-content:center; color:var(--cian); font-weight:700;
           font-size:17px; flex:none; }
  header h1 { font-size:17px; margin:0; letter-spacing:.04em; }
  header p { margin:2px 0 0; font-size:12.5px; color:var(--suave); }
  #salir { margin-left:auto; background:none; border:1px solid var(--borde);
           color:var(--suave); border-radius:999px; padding:7px 13px;
           font-size:13px; display:none; }
  main { flex:1; overflow-y:auto; padding:18px 14px; }
  .burbuja { max-width:84%; padding:11px 14px; border-radius:18px;
             margin:0 0 10px; line-height:1.45; font-size:15.5px;
             white-space:pre-wrap; word-wrap:break-word; }
  .mia { background:var(--cian); color:var(--cian-texto);
         margin-left:auto; border-bottom-right-radius:6px; }
  .suya { background:var(--panel); border:1px solid var(--borde);
          border-bottom-left-radius:6px; }
  .aviso { text-align:center; color:var(--suave); font-size:13px;
           margin:14px 8px; line-height:1.5; }
  #emparejar { max-width:340px; margin:8vh auto 0; text-align:center;
               padding:0 8px; }
  #emparejar h2 { font-size:20px; margin:0 0 8px; }
  #emparejar p { color:var(--suave); font-size:14.5px; line-height:1.55; }
  #codigo { width:100%; font-size:30px; letter-spacing:.45em;
            text-align:center; padding:14px 8px 14px 20px;
            background:var(--panel); color:var(--texto);
            border:1px solid var(--borde); border-radius:14px;
            margin:16px 0 12px; }
  #codigo:focus { outline:2px solid var(--cian); border-color:transparent; }
  .primario { width:100%; background:var(--cian); color:var(--cian-texto);
              border:none; border-radius:14px; padding:15px;
              font-size:16px; font-weight:600; }
  .primario:disabled { opacity:.45; }
  #error { color:#f28b82; font-size:14px; min-height:20px; margin-top:10px; }
  footer { border-top:1px solid var(--borde); background:var(--panel);
           padding:10px 12px calc(10px + env(safe-area-inset-bottom));
           display:none; }
  .fila { display:flex; gap:9px; align-items:flex-end; }
  #texto { flex:1; resize:none; background:var(--fondo); color:var(--texto);
           border:1px solid var(--borde); border-radius:20px;
           padding:11px 15px; font-size:16px; font-family:inherit;
           max-height:120px; }
  #texto:focus { outline:2px solid var(--cian); border-color:transparent; }
  .redondo { width:44px; height:44px; border-radius:50%; border:none;
             flex:none; display:flex; align-items:center;
             justify-content:center; }
  #hablar { background:var(--fondo); border:1px solid var(--borde);
            color:var(--cian); }
  #hablar.escuchando { background:var(--cian); color:var(--cian-texto); }
  #hablar:disabled { color:var(--suave); opacity:.5; }
  #enviar { background:var(--cian); color:var(--cian-texto); }
  #enviar:disabled { opacity:.45; }
  .opciones { display:flex; align-items:center; gap:8px;
              padding:9px 4px 2px; font-size:13.5px; color:var(--suave); }
  .opciones input { accent-color:var(--cian); width:17px; height:17px; }
  #pildora { display:none; align-items:center; gap:8px; margin:0 14px;
             padding:9px 13px; border:1px solid var(--borde);
             border-radius:999px; background:var(--panel);
             font-size:13px; color:var(--suave); }
  #pildora .punto { width:9px; height:9px; border-radius:50%;
                    background:var(--cian); flex:none; }
  #pildora.escuchando .punto { background:#f87171; }
  .rapidas { display:none; gap:8px; padding:10px 14px 0;
             overflow-x:auto; }
  .rapida { flex:none; background:var(--panel); color:var(--texto);
            border:1px solid var(--borde); border-radius:999px;
            padding:8px 13px; font-size:13.5px; }
</style>
</head>
<body>
<header>
  <div class="marca">M</div>
  <div>
    <h1>MATEO</h1>
    <p id="estado">Compañero en tu red de casa</p>
  </div>
  <button id="salir" type="button">Desemparejar</button>
</header>

<div id="pildora"><span class="punto"></span><span id="pildora-texto">Jarvis en tu PC</span></div>
<div class="rapidas" id="rapidas">
  <button class="rapida" type="button" data-orden="buenos días">Buenos días</button>
  <button class="rapida" type="button" data-orden="qué tengo hoy">Qué tengo hoy</button>
  <button class="rapida" type="button" data-orden="cómo está la PC">Cómo está la PC</button>
  <button class="rapida" type="button" data-orden="qué recuerdas de mí">Qué recuerdas</button>
</div>
<main id="principal">
  <section id="emparejar">
    <h2>Empareja tu teléfono</h2>
    <p>En tu PC, abre MATEO y genera el código del compañero.
       Teclea aquí los 6 dígitos. Solo hace falta una vez.</p>
    <input id="codigo" inputmode="numeric" autocomplete="one-time-code"
           maxlength="6" placeholder="······" aria-label="Código de emparejamiento">
    <button id="btn-emparejar" class="primario" type="button">Emparejar</button>
    <div id="error" role="alert"></div>
  </section>
  <section id="chat" hidden></section>
</main>

<footer id="pie">
  <div class="fila">
    <button id="hablar" class="redondo" type="button" aria-label="Hablar">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none"
           stroke="currentColor" stroke-width="2" stroke-linecap="round">
        <rect x="9" y="2" width="6" height="12" rx="3"></rect>
        <path d="M5 10a7 7 0 0 0 14 0"></path>
        <path d="M12 19v3"></path>
      </svg>
    </button>
    <textarea id="texto" rows="1" placeholder="Escribe o habla con MATEO…"
              aria-label="Mensaje"></textarea>
    <button id="enviar" class="redondo" type="button" aria-label="Enviar">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
        <path d="M3 11.5 21 3l-6.5 18-2.7-7.3L3 11.5z"></path>
      </svg>
    </button>
  </div>
  <label class="opciones">
    <input id="leer" type="checkbox"> Leer las respuestas en voz alta
  </label>
  <label class="opciones">
    <input id="continua" type="checkbox"> Conversación de voz continua
  </label>
</footer>

<script>
"use strict";
var token = localStorage.getItem("mateo-companion-token") || "";
var $ = function (id) { return document.getElementById(id); };

function mostrarChat() {
  $("emparejar").hidden = true;
  $("chat").hidden = false;
  $("pildora").style.display = "flex";
  $("rapidas").style.display = "flex";
  refrescarEstado();
  $("pie").style.display = "block";
  $("salir").style.display = "block";
  $("estado").textContent = "Conectado a tu PC por Wi-Fi";
}
function mostrarEmparejar(mensaje) {
  token = "";
  localStorage.removeItem("mateo-companion-token");
  $("chat").hidden = true;
  $("pildora").style.display = "none";
  $("rapidas").style.display = "none";
  $("chat").innerHTML = "";
  $("emparejar").hidden = false;
  $("pie").style.display = "none";
  $("salir").style.display = "none";
  $("estado").textContent = "Compañero en tu red de casa";
  $("error").textContent = mensaje || "";
}
function burbuja(texto, clase) {
  var div = document.createElement("div");
  div.className = "burbuja " + clase;
  div.textContent = texto;
  $("chat").appendChild(div);
  $("principal").scrollTop = $("principal").scrollHeight;
  return div;
}
function aviso(texto) {
  var div = document.createElement("div");
  div.className = "aviso";
  div.textContent = texto;
  $("chat").appendChild(div);
  $("principal").scrollTop = $("principal").scrollHeight;
}

$("btn-emparejar").addEventListener("click", function () {
  var codigo = $("codigo").value.replace(/\\D/g, "");
  if (codigo.length !== 6) {
    $("error").textContent = "El código son 6 dígitos.";
    return;
  }
  $("btn-emparejar").disabled = true;
  fetch("/api/emparejar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ codigo: codigo, nombre: "iPhone" })
  }).then(function (r) {
    return r.json().then(function (datos) { return [r.status, datos]; });
  }).then(function (par) {
    if (par[0] === 200 && par[1].token) {
      token = par[1].token;
      localStorage.setItem("mateo-companion-token", token);
      $("codigo").value = "";
      mostrarChat();
      burbuja("Listo, Mateo. Ya estamos emparejados: escríbeme o " +
              "pulsa el micrófono y háblame.", "suya");
    } else {
      $("error").textContent =
        "Ese código no vale o ya caducó. Genera uno nuevo en la PC.";
    }
  }).catch(function () {
    $("error").textContent =
      "No llegué a tu PC. Revisa que estés en el mismo Wi-Fi.";
  }).finally(function () { $("btn-emparejar").disabled = false; });
});

function enviar() {
  var texto = $("texto").value.trim();
  if (!texto) { return; }
  $("texto").value = "";
  $("texto").style.height = "auto";
  burbuja(texto, "mia");
  var espera = burbuja("…", "suya");
  $("enviar").disabled = true;
  fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json",
               "Authorization": "Bearer " + token },
    body: JSON.stringify({ mensaje: texto })
  }).then(function (r) {
    return r.json().then(function (datos) { return [r.status, datos]; });
  }).then(function (par) {
    if (par[0] === 401) {
      mostrarEmparejar("La sesión se revocó o caducó. Empareja de nuevo.");
      return;
    }
    var respuesta = par[1].respuesta || par[1].error ||
                    "Sin respuesta de la PC.";
    espera.textContent = respuesta;
    if ($("leer").checked && "speechSynthesis" in window) {
      var voz = new SpeechSynthesisUtterance(respuesta);
      voz.lang = "es-MX";
      voz.onend = function () { seguirEscuchando(); };
      speechSynthesis.cancel();
      speechSynthesis.speak(voz);
    } else {
      seguirEscuchando();
    }
    refrescarEstado();
  }).catch(function () {
    espera.textContent =
      "Se cortó la conexión con tu PC. Revisa el Wi-Fi y reintenta.";
  }).finally(function () {
    $("enviar").disabled = false;
    $("principal").scrollTop = $("principal").scrollHeight;
  });
}
$("enviar").addEventListener("click", enviar);
$("texto").addEventListener("keydown", function (e) {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); enviar(); }
});
$("texto").addEventListener("input", function () {
  this.style.height = "auto";
  this.style.height = Math.min(this.scrollHeight, 120) + "px";
});

function refrescarEstado() {
  if (!token) { return; }
  fetch("/api/estado", {
    method: "POST",
    headers: { "Content-Type": "application/json",
               "Authorization": "Bearer " + token },
    body: "{}"
  }).then(function (r) { return r.json(); }).then(function (datos) {
    var e = datos.estado || {};
    var texto = "Jarvis · " + (e.personalidad || "jarvis") +
      " · " + (e.estado || "en tu PC") +
      (e.microfono ? " · micrófono activo" : "");
    $("pildora-texto").textContent = texto;
    $("pildora").className = e.microfono ? "escuchando" : "";
    $("pildora").id = "pildora";
  }).catch(function () { /* la píldora conserva el último estado */ });
}
setInterval(refrescarEstado, 15000);
Array.prototype.forEach.call(document.querySelectorAll(".rapida"),
  function (boton) {
    boton.addEventListener("click", function () {
      $("texto").value = boton.getAttribute("data-orden");
      enviar();
    });
  });

$("salir").addEventListener("click", function () {
  fetch("/api/revocar", {
    method: "POST",
    headers: { "Content-Type": "application/json",
               "Authorization": "Bearer " + token },
    body: "{}"
  }).finally(function () { mostrarEmparejar("Teléfono desemparejado."); });
});

// Dictado con la Web Speech API del navegador, si existe. Si Safari no
// la ofrece en este equipo, el botón se apaga y se dice: nada de fingir
// que escucha.
function seguirEscuchando() {
  if ($("continua").checked && window.__mateoEscuchar) {
    setTimeout(window.__mateoEscuchar, 350);
  }
}
var Reconocedor = window.SpeechRecognition || window.webkitSpeechRecognition;
if (Reconocedor) {
  var reconocedor = new Reconocedor();
  reconocedor.lang = "es-MX";
  reconocedor.interimResults = false;
  reconocedor.onresult = function (e) {
    $("texto").value = e.results[0][0].transcript;
    enviar();
  };
  reconocedor.onend = function () {
    $("hablar").classList.remove("escuchando");
  };
  reconocedor.onerror = function () {
    $("hablar").classList.remove("escuchando");
    aviso("No pude oírte bien. Prueba otra vez o escribe.");
  };
  window.__mateoEscuchar = function () {
    try {
      $("hablar").classList.add("escuchando");
      reconocedor.start();
    } catch (e) { /* ya estaba escuchando */ }
  };
  $("hablar").addEventListener("click", window.__mateoEscuchar);
} else {
  $("hablar").disabled = true;
  $("hablar").title = "Este navegador no ofrece dictado por voz";
}

if (token) {
  mostrarChat();
  aviso("Sesión recordada en este teléfono. Escríbele a MATEO.");
}
</script>
</body>
</html>
"""
