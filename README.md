<div align="center">

<img src="assets/banner.svg" alt="GravyVoz — Escucha tus chats de Antigravity en tiempo real" width="100%" />

<br />
<br />

**Plugin nativo de lectura en voz alta para [Antigravity](https://antigravity.google).**  
Escucha los avances y respuestas de tus chats con **Piper TTS 100% local** o **Edge TTS neural**, panel integrado y botón flotante siempre visible.

<p>
  <img src="https://img.shields.io/badge/Antigravity-Plugin_v0.4.0-4F46E5?style=for-the-badge" alt="Antigravity Plugin v0.4.0" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/Piper_TTS-100%25_Local-16A34A?style=for-the-badge" alt="Piper TTS Local" />
  <img src="https://img.shields.io/badge/Edge_TTS-Neural-0284C7?style=for-the-badge" alt="Edge TTS Neural" />
  <img src="https://img.shields.io/badge/Windows-10_%2F_11-0078D6?style=for-the-badge&logo=windows&logoColor=white" alt="Windows" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/Licencia-MIT-F59E0B?style=for-the-badge" alt="Licencia MIT" /></a>
</p>

<p>
  <a href="#-características-principales">Características</a> •
  <a href="#-botón-flotante-de-control">Botón Flotante</a> •
  <a href="#-instalación-rápida-windows">Instalación</a> •
  <a href="#-motores-y-voces-en-español">Voces</a> •
  <a href="#-arquitectura">Arquitectura</a> •
  <a href="#-uso-desde-el-chat-y-cli">CLI</a>
</p>

</div>

---

## ✨ Características principales

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>🎙️ Lectura en vivo durante tareas largas</h3>
      Usa los hooks <code>PostInvocation</code> y <code>Stop</code> de Antigravity para ir narrando avances intermedios conforme el agente trabaja, sin esperar a que termine toda la ejecución.
    </td>
    <td width="50%" valign="top">
      <h3>🪟 Panel nativo dentro de Antigravity</h3>
      Incluye una <strong>MCP App</strong> propia en el panel lateral y barra izquierda con barra de progreso, velocidad (<code>0.7x</code>–<code>2.0x</code>), descarga de voces e historial del chat.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>⚡ Doble motor con respaldo automático</h3>
      Alterna al instante entre <strong>Piper TTS</strong> (100% offline en tu CPU) y <strong>Edge TTS</strong> (voces neuronales en español). Si Edge pierde conexión, cambia solo a Piper local.
    </td>
    <td width="50%" valign="top">
      <h3>🧹 Limpieza inteligente para voz</h3>
      Convierte Markdown a español natural: omite URLs, rutas largas, emojis y etiquetas HTML; resume tablas cortas y anuncia bloques de código como <em>"Hay un bloque de código en Python"</em>.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>🎛️ Pausa y reanudación en &lt; 50 ms</h3>
      Motor de streaming en memoria con <code>sounddevice</code> que pausa en la posición exacta, salta entre oraciones y hace prefetch de la siguiente frase para evitar cortes.
    </td>
    <td width="50%" valign="top">
      <h3>🔀 Aislado por conversación</h3>
      Si tienes varios chats paralelos abiertos, los prompts de otros chats no interrumpen el audio que estás escuchando actualmente.
    </td>
  </tr>
</table>

---

## 🎚️ Botón flotante de control

Una píldora compacta, semitransparente y arrastrable (`always-on-top`) flota sobre Antigravity para que siempre sepas si **GravyVoz** está hablando y puedas controlarlo con un clic:

```text
┌────────────────────────────────────────────────────────────────────┐
│  ⋮⋮ ●  [ ⏸ Pausar ] [ ⏹ ] [ Auto ON ] [ ⚡ / 🌐 ] [ 🔉 ]   [ × ]  │
│  § Verificación · 2/5                                              │
│  Todas las [pruebas] unitarias pasaron sin errores en local...     │
│  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░  │
└────────────────────────────────────────────────────────────────────┘
```

- **Guía de lectura en vivo**: muestra la sección actual (`§ Título · X/Y`), resalta la palabra en curso y avanza una línea de progreso de 2 px.
- **Volumen en tiempo real (`🔉`)**: haz clic para desplegar el deslizador (`0%`–`150%`) o usa la **rueda del ratón** sobre el ícono para subir/bajar de 10% en 10% sin cortar la voz.

| Indicador | Significado | Acción rápida |
| :---: | :--- | :--- |
| 🟢 | **Hablando en vivo** (parpadea) | Pulsa **`⏸ Pausar`** o **`⏹`** para silenciar |
| 🟡 | **En pausa** | Pulsa **`▶ Seguir`** para retomar donde quedó |
| ⚪ | **En reposo / Listo** | Pulsa **`▶ Leer`** para escuchar la última respuesta |
| 🔴 | **Auto-lectura desactivada** | Pulsa **`Auto OFF`** para reactivar |

> [!TIP]
> El botón flotante **aparece automáticamente solo cuando Antigravity está en primer plano** y se oculta al cambiar a otra aplicación (puedes desactivar esta opción en el panel si prefieres verlo siempre). Arrástralo desde **`⋮⋮ ●`** para moverlo; **GravyVoz** recordará la posición automáticamente.

---

## 🚀 Instalación rápida (Windows)

### Requisitos
- **Windows 10 / 11** con **Python 3.10+** en el `PATH`.
- **Antigravity** instalado.
- *(Opcional)* **Node.js 20+** solo si deseas modificar y recompilar la interfaz en `ui/`.

### 1. Clona e instala en un comando

```powershell
git clone https://github.com/JesusACD/gravyVoz.git
cd gravyVoz
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

El instalador crea el entorno virtual `.venv`, instala las dependencias (`piper-tts`, `edge-tts`, `miniaudio`, `sounddevice`, `mcp`), descarga la voz local predeterminada (`es_MX-claude-high`) y registra el plugin en `%USERPROFILE%\.gemini\config\plugins\gravy-voz`.

### 2. Ábrelo dentro de Antigravity

1. Abre **MCP Servers** en Antigravity (o reinicia Antigravity) para iniciar el servidor `gravy-voz_gravyvoz` — el botón flotante aparecerá automáticamente.
2. Para abrir el **panel visual completo**:
   - Haz clic en **`+`** en el panel auxiliar derecho → **GravyVoz**,
   - Selecciónalo en la barra lateral izquierda (**GravyVoz**), o
   - Escribe en el chat: *"Abre el panel de GravyVoz"*.

---

## 🗣️ Motores y voces en español

### ⚡ Piper TTS (100% Local y Offline)

| Modelo | Región / Estilo | Descarga rápida |
| :--- | :--- | :--- |
| `es_MX-claude-high` *(predeterminada)* | Español México (Alta calidad) | Incluida con `install.ps1` |
| `es_MX-ald-medium` | Español México (Media) | Desde el panel o CLI |
| `es_ES-davefx-medium` | Español España (Media) | Desde el panel o CLI |
| `es_ES-sharvard-medium` | Español España (Media) | Desde el panel o CLI |
| `es_AR-daniela-high` | Español Argentina (Alta calidad) | Desde el panel o CLI |

### 🌐 Edge TTS (Voces Neuronales en Línea)

| Voz | Región | Género |
| :--- | :--- | :--- |
| `es-MX-DaliaNeural` *(predeterminada)* | México | Femenina |
| `es-MX-JorgeNeural` | México | Masculina |
| `es-CO-SalomeNeural` / `es-CO-GonzaloNeural` | Colombia | Femenina / Masculina |
| `es-ES-ElviraNeural` / `es-ES-AlvaroNeural` | España | Femenina / Masculina |
| `es-AR-ElenaNeural` / `es-AR-TomasNeural` | Argentina | Femenina / Masculina |
| `es-US-PalomaNeural` / `es-US-AlonsoNeural` | EE.UU. | Femenina / Masculina |

---

## 🧠 Arquitectura

```mermaid
flowchart LR
    AG["Antigravity (PreInvocation / PostInvocation / Stop)"] -->|stdin JSON| HK["hook.py + cleaner.py"]
    HK -->|IPC inbox.json| MCP["mcp_server.py (MCP App + stdio)"]
    HK -.->|Respaldo offline| SP["speaker.py (winsound)"]
    MCP --> ENG["audio_engine.py (Streaming + Prefetch)"]
    ENG -->|Local ONNX| PIP["Piper TTS"]
    ENG -->|Neural MP3 + miniaudio| EDG["Edge TTS"]
    ENG -->|Audio float32| SD["sounddevice OutputStream"]
    MCP <-->|JSON-RPC postMessage| UI["Panel Lateral MCP App (ui/dist/app.html)"]
    ENG -->|live_state.json| FLT["floating_widget.py (Botón Flotante)"]
    FLT -->|IPC inbox.json| MCP
```

---

## 💬 Uso desde el chat y CLI

Desde cualquier conversación puedes pedirle directamente al asistente (gracias a la skill [SKILL.md](skills/gravy-voz/SKILL.md)):
- *"Abre el panel de control de GravyVoz"*
- *"Pausa / reanuda / detén la voz de GravyVoz"*
- *"Cambia a Edge TTS con voz de Colombia"* o *"Vuelve a Piper local"*
- *"Cambia la velocidad a 1.25x"*

<details>
<summary><strong>Ver comandos CLI, atajos y opciones de desarrollo</strong></summary>

```powershell
# Ver estado actual (motor, voz, MCP server y botón flotante)
.\.venv\Scripts\python.exe .\scripts\cli.py status

# Control de reproducción
.\.venv\Scripts\python.exe .\scripts\cli.py pause
.\.venv\Scripts\python.exe .\scripts\cli.py resume
.\.venv\Scripts\python.exe .\scripts\cli.py stop
.\.venv\Scripts\python.exe .\scripts\cli.py replay

# Activar / desactivar auto-lectura
.\.venv\Scripts\python.exe .\scripts\cli.py on
.\.venv\Scripts\python.exe .\scripts\cli.py off

# Cambiar motor, voz, velocidad y opciones
.\.venv\Scripts\python.exe .\scripts\cli.py config --engine edge --edge-voice es-CO-SalomeNeural --speed 1.15
.\.venv\Scripts\python.exe .\scripts\cli.py config --engine piper --voice es_MX-claude-high
.\.venv\Scripts\python.exe .\scripts\cli.py config --progress-updates true --floating-widget true

# Botón flotante y scripts directos
.\.venv\Scripts\python.exe .\scripts\cli.py widget show
.\.venv\Scripts\python.exe .\scripts\cli.py widget hide
.\boton_flotante.bat
.\stop_voz.bat

# Recompilar UI, sincronizar cambios y correr pruebas unitarias
cd ui; npm run build; cd ..
powershell -ExecutionPolicy Bypass -File .\sync_plugin.ps1
$env:GRAVYVOZ_NO_WIDGET = "1"; .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

</details>

---

## 📁 Estructura del proyecto

```text
gravyVoz/
├── assets/
│   ├── banner.svg               # Banner principal del repositorio
│   └── logo.svg                 # Ícono del plugin para Antigravity
├── scripts/
│   ├── audio_engine.py          # Streaming Piper + Edge TTS, cola y pausa instantánea
│   ├── cleaner.py               # Limpiador de Markdown y código a español hablado
│   ├── cli.py                   # CLI de control y configuración
│   ├── config.py                # Carga y guardado atómico de configuración/estado
│   ├── edge_tts_synth.py        # Síntesis Edge TTS y decodificación MP3 en memoria
│   ├── floating_widget.py       # Botón flotante siempre visible (tkinter)
│   ├── hook.py                  # Hooks PreInvocation, PostInvocation y Stop
│   ├── mcp_server.py            # Servidor MCP y endpoints de la MCP App
│   ├── paths.py                 # Resolución de rutas PLUGIN_ROOT / PLUGIN_DATA
│   ├── process_ctl.py           # Control de procesos desacoplados e IPC
│   ├── speaker.py               # Reproductor independiente de respaldo
│   └── transcript.py            # Lectura de respuestas desde transcript_full.jsonl
├── skills/gravy-voz/SKILL.md    # Skill para controlar GravyVoz desde el chat
├── tests/                       # Pruebas unitarias (cleaner, transcript, audio_engine)
├── ui/                          # Frontend MCP App (@modelcontextprotocol/ext-apps + esbuild)
├── plugin.json                  # Manifiesto del plugin Antigravity
├── hooks.json                   # Definición de hooks de ciclo de vida
├── mcp_config.json              # Plantilla de configuración MCP
├── install.ps1                  # Instalador portátil en un comando
├── sync_plugin.ps1              # Sincronización al directorio global de Antigravity
├── boton_flotante.bat           # Lanzador directo del botón flotante
├── stop_voz.bat                 # Silencio instantáneo (ideal para atajo de teclado)
└── LICENSE                      # Licencia MIT
```

---

<div align="center">
  Distribuido bajo la <a href="LICENSE"><strong>Licencia MIT</strong></a> • Creado por <a href="https://github.com/JesusACD">JesusACD</a>
</div>
