---
name: perfect-boxscore
description: Cómo trabajar en The Perfect Boxscore (app de escritorio PySide6 para anotar béisbol). Úsala al cambiar la interfaz, las jugadas, el scorecard, los PDF o los idiomas de este repo; al revisar cómo se ve un cambio (capturas sin pantalla); y cuando pidan "genera el ejecutable", "crea el .exe" o "arma el zip de Windows".
---

# The Perfect Boxscore

App de escritorio en Python + PySide6. El usuario la usa en español: respóndele en español y
escribe en español los comentarios, docstrings y mensajes de la app.

## Mapa rápido

| Qué | Dónde |
|---|---|
| Ventana principal: encabezado, pestañas, columna de captura | `boxscore/main_window.py` |
| Barra de datos del juego (equipos, C/H/E, botones OBS · PDF · Nuevo juego · vista) | `boxscore/widgets/line_score.py` (`LineScoreHeader`) |
| Scorecard de un equipo y su barra (Subir, Bajar, Sustituto, Quitar) | `boxscore/widgets/lineup_table.py` (`LineupTable`, `LineupPanel`) |
| Panel de captura de la jugada (Jugada, Anotación, Corrido, Impulsadas…) | `boxscore/widgets/play_editor.py` (`PlayEditor`) |
| Jugadas y sus grupos (`HITS`, `ON_BASE`, `OUTS`, `OTHER`, `OUTS_BY_RESULT`) | `boxscore/models.py` |
| Reglas del scorecard y estadísticas | `boxscore/scorecard.py` |
| PDF (Scorecard, Scoreboard, Glosario) | `boxscore/pdf_export.py` |
| Iconos (dibujados con QPainter, sin archivos) | `boxscore/widgets/icons.py` (`make_icon`) |
| Idiomas | `boxscore/i18n.py` |
| Menú Módulos: Jugadores, Equipos (con roster) y Calendario | `boxscore/widgets/players_window.py`, `teams_window.py`, `schedule_window.py`; la base es `crud_window.py` (`CrudWindow`). Usan las rutas web de EJPMX (`/api/players`, `/api/teams`, `/api/tournaments/*`), no `/api/boxscore/*` |

## Idiomas (i18n)

- Los textos se escriben en español y pasan por `i18n.tr()`; los widgets que se crean una vez se
  registran con `i18n.bind()` para que cambien solos con el idioma.
- Las jugadas y estadísticas se **guardan siempre con su código en inglés** (`GO`, `SB`, `RBI`…).
  Lo que se muestra sale de `i18n.code()` (un código) o `i18n.play_text()` (una anotación completa,
  p. ej. `SB2·3` → `BR2·3`). En español: GO→RO, SB→BR, RBI→CP, LOB→QB, FC→BO… En inglés: CE→PR,
  PC→TU. Nunca cambies los códigos guardados.
- Si agregas un texto nuevo a la interfaz, agrega su traducción en `EN_TEXTS`.

## Dos vistas: completa y compacta

El botón de vista (enseguida de «Nuevo juego») alterna entre las dos, y casi todo lo de la
interfaz depende de esto:

- **Completa:** el panel de captura (`PlayEditor`) y sus botones de jugada (`play_buttons`)
  viven en la columna derecha de `MainWindow` (`editor_stack` / `play_bar_stack`), fuera del
  scorecard. `_align_editor` los alinea con la barra y la tabla del equipo.
- **Compacta:** `LineupPanel.dock_editor()` los regresa al panel, a la derecha de la tabla.

Para mover un widget de un layout a otro basta con agregarlo al nuevo: Qt lo saca del anterior.
Si pruebas un cambio de interfaz, pruébalo **en las dos vistas**.

## Antes de dar algo por terminado

1. Pruebas (unos 60–90 s):

   ```bash
   .venv/Scripts/python -m pytest -q
   ```

   Agrega o ajusta una prueba en `tests/` por cada cambio de comportamiento. Las pruebas de
   interfaz usan el fixture `app` y el helper `press(editor, código)` de
   `tests/test_lineup_table.py`.
2. Revisión visual: genera capturas sin pantalla y míralas con Read (ver abajo).
3. No hagas commit si no te lo piden.

## Capturas sin pantalla

`scripts/captura.py` (en esta skill) abre la ventana principal con el estilo real, un partido
vacío y datos en una carpeta temporal (no toca el partido del usuario), y guarda PNG de la
vista completa y la compacta:

```bash
.venv/Scripts/python .claude/skills/perfect-boxscore/scripts/captura.py <carpeta_de_salida>
```

Deja `full.png` y `compact.png`. Para un PDF, genéralo y renderízalo con `QPdfDocument.render`
(también está en el script: `--glosario`).

## Generar el ejecutable de Windows

1. Revisa que la app no esté abierta: si el usuario tiene corriendo el `.exe` de `dist\windows`,
   Windows no deja reemplazarlo y el paso «Paquete» falla en silencio.

   ```powershell
   Get-Process ThePerfectBoxscore -ErrorAction SilentlyContinue
   ```

   Si está abierta, **no la cierres tú** (puede tener un partido en curso): pídele que la cierre.
2. Corre el script del proyecto (2–3 min) desde PowerShell, sin redirigir stderr (PyInstaller
   escribe su log ahí y PowerShell lo marca como error):

   ```powershell
   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
   ```

   Copia el código a `%TEMP%\perfect_boxscore_build`, arma un entorno aparte, corre PyInstaller,
   prueba que el `.exe` arranque 8 s sin pantalla y deja en `dist\windows\`
   `ThePerfectBoxscore.exe` (~48 MB) y `ThePerfectBoxscore-windows-x64.zip`.
3. Confirma con la fecha de los archivos que sí se reemplazaron:

   ```powershell
   Get-ChildItem dist\windows | Format-Table Name, LastWriteTime, Length
   ```

   Si el paquete falló pero el build sí terminó, el `.exe` nuevo está en
   `%TEMP%\perfect_boxscore_build\dist\`: basta copiarlo y volver a armar el zip con
   `Compress-Archive` (el `.exe` y `packaging\windows\LEEME.txt`).

El ejecutable se arma con el código tal como está, **incluidos los cambios sin commit**: díselo
al usuario.

## Trampas conocidas

- **PDF y medidas:** `QFontMetricsF` mide a la resolución de la pantalla, no a la del PDF
  (72 ppp), y da textos más grandes. Para medir en un PDF usa `painter.boundingRect(...)`
  después de `painter.setFont(...)`.
- **Filtros de eventos y «Nuevo juego»:** al empezar un juego nuevo se borran los paneles, pero
  el `PlayEditor` puede seguir vivo en la columna de la ventana. Un `eventFilter` en un panel
  debe empezar con `if not isValid(self): return False` (`shiboken6.isValid`).
- **Widgets recién creados:** tras «Nuevo juego» el encabezado nuevo no está visible hasta que
  corre el ciclo de eventos; en pruebas usa `isHidden()` o `app.processEvents()` antes de
  `isVisible()`.
- **`QSpacerItem` en un `QBoxLayout`:** el layout no pone espaciado junto a un spacer; cuenta un
  solo `spacing()` al calcular posiciones.
- **Texto de un PDF:** extraerlo con `QPdfDocument.getAllText` parte las palabras; en pruebas
  espía lo que se dibuja (`_text` / `QPainter.drawText`) en vez de comparar el texto extraído.
