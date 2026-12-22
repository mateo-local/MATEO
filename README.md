<div align="center">

<img src="assets/logo.png" alt="MATEO" width="120" />

# MATEO

### Tu AI vive en tu PC. Tus cosas nunca salen de tu PC.

**Gratis, sin suscripción y sin cuentas.** Inteligencia artificial local para Windows:
chat, voz estilo Jarvis, memoria, documentos y control de tu PC — todo sin nube.

[![Versión](https://img.shields.io/badge/versi%C3%B3n-1.7.66-c9a227?style=flat-square)](CHANGELOG.md)
[![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-2b2b2b?style=flat-square)](#requisitos)
[![100% local](https://img.shields.io/badge/100%25-local-1a7f37?style=flat-square)](#privacidad)
[![Sin suscripción](https://img.shields.io/badge/sin-suscripci%C3%B3n-1a7f37?style=flat-square)](#privacidad)
[![Licencia MIT](https://img.shields.io/badge/licencia-MIT-blue?style=flat-square)](LICENSE)

[Instalación](#instalación) · [Jarvis](#jarvis-por-voz) · [Modelos](#modelos) · [Requisitos](#requisitos) · [Privacidad](#privacidad) · [FAQ](#preguntas-frecuentes)

<img src="docs/capturas/jarvis-1440-arriba.png" alt="Jarvis de MATEO: topografía dorada que reacciona a tu voz" width="900" />

</div>

---

## ¿Qué es MATEO?

MATEO corre modelos de lenguaje **directamente en tu computadora** con llama.cpp.
Sin cuenta, sin suscripción y sin nube: tus conversaciones, archivos y memoria
**nunca salen de tu PC**.

Al primer arranque descargas un modelo ligero de **1.2 GB** con un solo botón y
empiezas en minutos. Si tu PC es potente, sube a modelos grandes cuando quieras.

<img src="docs/capturas/bienvenida-primera-vez-1440-arriba.png" alt="Bienvenida con modelo ligero por defecto" width="900" />

## Características

- 🗣️ **Jarvis por voz** — Di «MATEO» y conversa de forma continua. La topografía
  dorada reacciona a tu voz. Controla tu PC por voz, siempre con tu confirmación.
- 🧠 **Memoria local a largo plazo**, guardada solo en tu disco.
- 📁 **Agente de archivos** y documentos locales.
- 👁️ **Visión de pantalla** cuando tú se lo pides.
- 🎙️ **Dictado local** con Whisper, sin enviar tu voz a ningún servidor.
- 📄 **Documentos y estudio** offline (PDF y textos).
- 🔐 **Copia de seguridad cifrada**.
- 📱 **Compañero en tu teléfono** por red local (LAN), sin nube.
- ✋ **Gestos con la mano**, reconocimiento de voz y rostro, locales.
- 🏠 **Home Assistant** por LAN (opcional, apagado por defecto).
- 🧩 **MCP local** y API compatible con OpenAI en `127.0.0.1` (apagada por defecto).
- 🌍 **Globo God's Eye** opcional, descarga verificada y con tu confirmación.
- 🎓 **Tutorial de 3 pasos** y **ayuda local** sin internet.
- ⚡ **Prueba de velocidad honesta**: mide tu PC real, sin cifras inventadas.

Todo lo opcional viene **apagado por defecto**.

## Jarvis por voz

Una topografía dorada viva que escucha, piensa y habla contigo. Los turnos sin
la palabra «MATEO» se descartan y no se guardan. Antes de actuar en tu PC,
Jarvis pide confirmación en voz alta.

## Modelos

Catálogo de **35 modelos** desde Hugging Face, con tamaño, licencia y requisitos
verificados en cada tarjeta. Incluye opciones **sin filtro** (*abliterated* reales,
aviso 18+, nunca por defecto): tú decides qué corre en tu máquina.

<img src="docs/capturas/modelos-1440-arriba.png" alt="Catálogo de modelos y requisitos" width="900" />

## Requisitos

| Modelo | Descarga | RAM mínima | RAM recomendada | VRAM estimada | CPU |
|---|---|---|---|---|---|
| 1.5B (ligero, por defecto) | 1.2 GB | 4 GB | 8 GB | ≈2.2 GB | Sí |
| 3B | 2.27 GB | 8 GB | 16 GB | ≈3.3 GB | Sí |
| 8B | 4.68 GB | 12 GB | 24 GB | ≈5.7 GB | Sí |
| 14B | 8.38 GB | 20 GB | 32 GB | ≈9.4 GB | Sí |
| 32B | 18.4 GB | 32 GB | 48 GB | ≈19.4 GB | Sí |

VRAM estimada (modelo + contexto), no garantía de rendimiento. Sin GPU dedicada
corre en CPU. Windows 10/11 64 bits; ~300 MB la app + el modelo que elijas.

## Instalación

### Portable (recomendada)

1. Descarga **[MATEO_1.7.66_Portable.zip](https://drive.google.com/file/d/1bbTVvz1AEDqdQUqdvDdCfzmkKuQxH4-I/view?usp=drivesdk)** (285 MB).
2. Descomprímelo donde quieras.
3. Ejecuta **`MATEO.exe`**. Sin instalar nada.
4. Pulsa **«Descargar el modelo ligero y empezar»**.

### Desde el código fuente

```bat
git clone https://github.com/mateo-local/MATEO.git
cd MATEO
instalar.bat
ejecutar.bat
```

Requiere Python 3.12 (`requirements.txt`).

## Privacidad

- **Sin cuentas, sin telemetría, sin nube.** MATEO no tiene servidores.
- Chats, memoria y documentos solo en tu PC (SQLite local).
- Internet solo para descargas que tú pides (Hugging Face) y funciones
  opcionales que tú activas.
- API local solo en `127.0.0.1`, apagada por defecto.
- Detalle en [PRIVACY.md](PRIVACY.md).

## Ayuda integrada

<img src="docs/capturas/ayuda-1440-arriba.png" alt="Ayuda local de MATEO" width="900" />

## Preguntas frecuentes

**¿De verdad es gratis?** Sí: sin suscripción, sin cuentas, sin pagos en la app.

**¿Necesito GPU potente?** No para empezar: el ligero de 1.2 GB corre en CPU
con 8 GB de RAM.

**¿Mis datos salen de mi PC?** No. Solo las descargas que tú pides.

**¿Reemplaza a ChatGPT?** Otra filosofía: privacidad total y costo cero en tu
hardware. Para datos sensibles, Jarvis y offline, imbatible.

**¿Modelos sin filtro?** *Abliterated* con aviso 18+, nunca activados solos.

## Roadmap honesto

- ✅ Modelo ligero por defecto y un clic (1.7.64)
- ✅ Tutorial, velocidad honesta y ayuda local (1.7.66)
- 🔜 Video real de Jarvis en acción
- 🔜 Instalador firmado para Windows
- 🔜 Más modelos verificados

## Desarrollo

```bat
pip install -r requirements-dev.txt
pytest tests/test_17*.py
```

Interfaz React en `ui/react/`; backend Python en `core/` y `services/`.
Ver [CONTRIBUTING.md](CONTRIBUTING.md) y [SECURITY.md](SECURITY.md).

## Licencia

[MIT](LICENSE). Terceros (llama.cpp, fuentes, modelos) conservan sus licencias:
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

<div align="center">

**MATEO — Tus cosas nunca salen de tu PC.** · Hecho en México 🇲🇽

</div>
