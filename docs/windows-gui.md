# Freefall para Windows: ventana, voz y atajo global

Freefall para Windows es una ventana sencilla: dices o escribes lo que quieres y
Freefall mira la pantalla, mueve el ratón, hace clic y escribe por ti, como
Skydive. Esc dos veces lo detiene siempre.

## Instalar

1. Descarga `Freefall-Setup-<versión>-x64.exe` de la página de releases
   (o del artefacto **Freefall-Windows-Setup** de la acción *Windows GUI installer*).
2. Ábrelo. Aún no está firmado, así que Windows SmartScreen avisa: pulsa
   **Más información > Ejecutar de todas formas**.
3. No pide permisos de administrador: se instala para tu usuario en
   `%LOCALAPPDATA%\Programs\Freefall`, con acceso en el menú Inicio y, si quieres,
   en el escritorio y al iniciar Windows. Se desinstala desde
   **Configuración > Aplicaciones**.

Requisitos: Windows 10 (1809) o posterior, 64 bits, y un micrófono para la voz.

## Primer uso

Al abrirse por primera vez, Freefall muestra **Ajustes**:

1. **Modelo**: elige el proveedor y pega su clave (el botón *Conseguir clave* abre
   la página donde se crea). OpenRouter es el recomendado. *Ollama* usa un modelo
   en tu equipo sin internet, y *Demostración* no necesita clave (solo simula).
2. **Voz**: elige cómo se reconoce tu voz y en qué idioma hablas.
   - *En este equipo*: pulsa **Descargar** (unos 670 MB, una sola vez). Tu voz no
     sale del equipo.
   - *OpenAI* o *Gemini*: necesitan la clave de ese proveedor.
   - *Automático*: usa la voz local si está descargada; si no, OpenAI o Gemini
     si tienes su clave.
3. **Guardar**.

Las claves se guardan cifradas para tu usuario de Windows (DPAPI) en
`%APPDATA%\Freefall\keys.dat` y solo se envían al proveedor correspondiente.

## Usar

- **Modo Simulación** (por defecto): Freefall planea los pasos y te enseña en
  *Actividad* qué haría, sin tocar nada. Úsalo para probar.
- **Modo Real**: Freefall actúa de verdad. Al activarlo pide confirmación una vez.
  Mientras trabaja, la ventana se minimiza y arriba aparece una pastilla con
  **Detener** (esa pastilla y la ventana no salen en las capturas que ve el modelo).

Para darle una orden:

- **Con la voz**: pulsa el micrófono, habla y vuelve a pulsar. O usa el atajo
  global **Ctrl+Alt+Espacio** desde cualquier programa (pulsar para empezar,
  pulsar otra vez para terminar). Freefall escribe lo que entendió y lo ejecuta.
- **Escribiendo**: escribe en *¿Qué quieres que haga?* y pulsa Enter o
  **Ejecutar**. Shift+Enter añade una línea.

Ejemplos: «abre el Bloc de notas y escribe hola», «busca vuelos a Madrid en el
navegador», «sube el volumen».

## Seguridad

- **Esc dos veces** detiene todo. Si mueves el ratón o tocas el teclado mientras
  actúa, se pausa.
- Antes de **enviar, borrar, pagar o escribir contraseñas** aparece un cuadro
  *Freefall pide permiso*. Sin respuesta en 60 s se cancela. Puedes desactivarlo
  en Ajustes > Seguridad (no recomendado).
- El control de riesgo de cada paso usa el comprobador local (no envía nada) o,
  si guardas una clave de OpenAI, un modelo rápido de OpenAI.
- Lo que se envía: capturas de tu pantalla y el texto de la tarea, al proveedor
  del modelo que elegiste; tu voz, al servicio de voz que elegiste (nada si usas
  la voz local). No hay telemetría.

## Construir el instalador

En Windows, con Python 3.12 de python.org e Inno Setup 6
(`winget install JRSoftware.InnoSetup`):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows-gui\build.ps1
```

El resultado es `dist\Freefall-Setup-<versión>-x64.exe`. Con `-NoLocalSpeech` se
omite el motor de voz local (unos 150 MB menos).

En GitHub, la acción **Windows GUI installer** (`.github/workflows/windows-gui.yml`)
hace lo mismo en cada push a `main`, en cada pull request que toca la ventana y
a mano desde *Actions > Run workflow*; deja el instalador como artefacto. Una
etiqueta `gui-v*` (por ejemplo `gui-v0.3.0`) además publica una release.

Desde el código fuente, sin instalador:

```powershell
py -3.12 -m pip install -e ".[voice,local-stt]"
freefall-gui
```

## Cómo está hecho

| Archivo | Qué hace |
|---|---|
| `src/freefall/gui/app.py` | La ventana (tkinter): micrófono, texto, modos, Ajustes, pastilla flotante, confirmaciones |
| `src/freefall/gui/settings.py` | Ajustes y cómo se convierten en `freefall run ...` (probado sin ventana) |
| `src/freefall/gui/worker.py` | Proceso trabajador: ejecuta `freefall run`, transcribe audio, recibe `stop` y respuestas de confirmación por stdin |
| `src/freefall/gui/process.py` | Lanza y controla el trabajador desde la ventana |
| `src/freefall/gui/recorder.py` | Graba el micrófono a 16 kHz (pulsar y hablar) |
| `src/freefall/gui/winsys.py` | Atajo global (RegisterHotKey), ocultar ventanas en capturas, DPI |
| `src/freefall/gui/secrets.py` | Claves cifradas con DPAPI |
| `packaging/windows-gui/` | PyInstaller (`Freefall.exe` + `freefall-cli.exe`), Inno Setup y `build.ps1` |

El agente que actúa es el mismo `freefall run --live` del proyecto (captura con
`mss`, ratón y teclado con `SendInput`, ganchos de Esc dos veces), así que sigue
las mismas reglas de seguridad que la línea de comandos.
