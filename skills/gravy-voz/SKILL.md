---
name: gravy-voz
description: Controla GravyVoz, el lector de voz de Antigravity (Piper TTS local y Edge TTS neural). Úsala cuando el usuario pida abrir el panel de GravyVoz, cambiar entre motor local Piper o Edge TTS, pausar, reanudar, silenciar, detener, repetir, activar, desactivar, ver el estado o cambiar la velocidad o la voz de lectura del chat.
---

# Control de GravyVoz

GravyVoz lee automáticamente en voz alta las respuestas de Antigravity usando **Piper TTS** (100% local offline) o **Edge TTS** (voces neuronales en español en línea, con respaldo automático a Piper si no hay conexión) e incluye un panel visual nativo dentro de Antigravity.

## Abrir el reproductor en Antigravity

- Llama a la herramienta MCP `open_gravyvoz` para abrir o enfocar el reproductor interactivo de **GravyVoz** en el panel lateral de Antigravity (con selector de motor Piper / Edge TTS, botones de Reproducir, Pausar, Reanudar, Detener, Anterior/Siguiente oración, velocidad, voces e historial de respuestas del chat).

## Control rápido por CLI (`scripts/cli.py`)

```powershell
$pluginRoot = if ($env:PLUGIN_ROOT) { $env:PLUGIN_ROOT } else { "$env:USERPROFILE\.gemini\config\plugins\gravy-voz" }
$py = Join-Path $pluginRoot ".venv\Scripts\python.exe"
$cli = Join-Path $pluginRoot "scripts\cli.py"
```

- **Pausar / reanudar / detener ahora mismo**:
  `& $py $cli pause` / `& $py $cli resume` / `& $py $cli stop`
- **Mostrar, ocultar o alternar el botón flotante en pantalla**:
  `& $py $cli widget show` / `& $py $cli widget hide` / `& $py $cli widget toggle`
- **Activar o desactivar lectura automática**:
  `& $py $cli on` / `& $py $cli off`
- **Repetir último mensaje**:
  `& $py $cli replay`
- **Ver estado y configuración**:
  `& $py $cli status`
- **Cambiar motor (`piper` o `edge`), voz, velocidad, volumen o modos**:
  `& $py $cli config --engine edge --edge-voice es-MX-DaliaNeural --edge-voice-en en-US-AndrewNeural`
  `& $py $cli config --engine piper --voice es_MX-claude-high`
  `& $py $cli config --speed 1.25 --volume 100`
  `& $py $cli config --brief true --auto-lang true --pronunciation true --hotkeys true --chime true --only-active-chat true`
  `& $py $cli config --max-chars 3500 --interrupt true --announce-code true`
- **Listar voces (Piper locales o Edge TTS español/inglés)**:
  `& $py $cli voices`
  `& $py $cli voices --engine edge`
  `& $py $cli voices --engine edge-en`
  `& $py $cli voices --download es_ES-davefx-medium`
- **Leer un texto puntual en voz alta**:
  `& $py $cli speak "Texto de prueba"`

Confirma brevemente al usuario la acción realizada.
