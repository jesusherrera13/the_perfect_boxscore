# The Perfect Boxscore

Aplicación de escritorio para anotar partidos de béisbol jugada por jugada. Lleva el scorecard de los dos equipos, calcula las estadísticas en vivo, muestra el marcador en ventanas listas para capturar en OBS y exporta el partido a PDF. Se conecta con [eljuegoperfecto.com](https://www.eljuegoperfecto.com) para descargar torneos y rosters y para sincronizar las jugadas.

Está hecha en Python con PySide6 (Qt 6) y corre en Windows y Linux.

## Qué hace

- **Scorecard por equipo.** Lineup con titulares y sustitutos, y una casilla por entrada con el diamante de corrido y la jugada. Las reglas viven en [`boxscore/scorecard.py`](boxscore/scorecard.py):
  - orden al bat por entrada;
  - outs, incluidos dobles plays, bola ocupada y outs en base;
  - cierre de la entrada y LOB;
  - corredor emergente;
  - vuelta al orden, que sigue en otra columna, por ejemplo «6 (2)»;
  - fin del juego sin la baja de la 9ª: si el visitante cierra la alta de la 9ª y el local ya va ganando, el partido queda en *Final*, los turnos del local en la 9ª se bloquean y en su 9ª entrada se pone una X (en el marcador para OBS, en los totales del scorecard y en el PDF). Si se corrige la alta y el local ya no va ganando, vuelve a batear. La regla no se aplica si ya hay jugadas capturadas en la baja de la 9ª.
- **Panel de captura.** Al seleccionar una casilla se elige la jugada (hit, embasado, out u otra) y el panel muestra solo los apartados que esa jugada puede tener. Sin jugada no aparece ninguno.

  | Apartado | Aparece en |
  |---|---|
  | Anotación | hits, RO, F, L, DP, BO, E, FS y TS |
  | Corrido | hits menos el HR, BB, BBI, GP, K+, ꓘ+, BO y E |
  | Impulsadas | hits, BB, BBI, GP, RO, BO, E, FS y TS |

  Al cambiar a una jugada que no admite anotación o carreras producidas, esos datos se borran para que no sigan contando sin verse. Las abreviaturas de la tabla son las de español.
- **Estadísticas al momento.** Por bateador: AB, R, H, RBI, SB… y AVG, con totales del equipo. Por lanzador: abridor y relevistas, cada uno con lo que recibió.
- **Extra innings.** Los botones *+ Extra* y *− Extra*, junto a *Quitar*, agregan o quitan una entrada en los dos equipos. Sólo se puede agregar si todas las entradas están completas y el marcador está empatado. Al quitarla, la app avisa que se borra lo capturado en ella (jugadas, carreras y relevistas que entraron ahí) y no se puede deshacer.
- **Terminar.** El botón junto al partido (con sesión iniciada) deja el juego en *Final* con las entradas jugadas, por ejemplo si se pactó a 7 o se acabó el tiempo. Las entradas que faltan se bloquean y no salen en el PDF. Con *Reanudar* se vuelve a abrir.
- **Marcador para transmisión.** Ventana compacta para capturar en OBS, en tres modos: *Linescore*, *Score* y *Slim*. Arriba muestra al pitcher y a los bateadores en turno, en espera y en dugout (también se ven en la ventana principal). Muestra la entrada, las bases ocupadas y el conteo de bolas, strikes y outs. Al abrir la app aparece el marcador *Default*, siempre encima.
- **Game Stats.** Ventana que sigue al bateador en turno. Tiene dos vistas: *Juego*, con foto de perfil y números del partido, y *Temporada*, con una tarjeta de estadísticas del torneo.
- **PDF.** Una página por equipo en tamaño carta horizontal. *PDF Scorecard* lleva las casillas por entrada; *PDF Scoreboard* sólo lleva jugadores y estadísticas. Incluye vista previa.
- **Idiomas.** La interfaz está en español o en inglés. El idioma se elige en el selector de la barra superior, se aplica al momento y se guarda con el partido. Las abreviaturas siguen la nomenclatura de cada idioma: en español se usan las de los box scores de las ligas mexicanas (RO, BR, CP, QB, BO, GP, FS, TS…) y en inglés las de MLB (GO, SB, RBI, LOB, FC, HBP, SF, SH…). En el partido guardado y en lo que se envía a eljuegoperfecto.com siempre van los códigos en inglés, así que cambiar de idioma no altera los datos.
- **Glosario de jugadas.** El botón de glosario, junto a los de PDF, abre la vista previa de un PDF tamaño carta con todas las abreviaturas, desde la que se puede guardar. Viene agrupado en hits, embasado, outs, otras jugadas, notación de la casilla (6-3, F8, DP, PK…) y posiciones. Las abreviaturas salen en el idioma elegido y las descripciones siempre en español. El archivo se llama `glosario_jugadas_es.pdf` o `glosario_jugadas_en.pdf`.
- **Inicio de sesión.** Al abrir la app aparece el login (con *Cancelar* se trabaja sin sesión). Si se marca *Recordar*, la siguiente vez entra sola y vuelve al último torneo y partido. Se guarda el token, nunca la contraseña, y en Windows va cifrado. *Archivo > Cerrar sesión* borra la sesión guardada.
- **El Juego Perfecto.** Con sesión iniciada (*Archivo > Login…*):
  - se eligen el torneo y el partido;
  - los rosters se descargan y quedan disponibles sin internet;
  - en la pestaña *Roster* de cada equipo se ve su roster en el torneo: con doble clic se edita al jugador (nombre, CURP, fecha de nacimiento y posición) y con la cruz se quita del roster. Si el torneo ya tiene partidos, la app avisa que el jugador será dado de baja y la baja queda registrada en el sitio;
  - cada cambio se envía al sitio, junto con las fotos de los jugadores;
  - aparece el menú *Módulos*, con *Jugadores*, *Equipos* y *Calendario*, que tienen las mismas acciones que el panel de administración del sitio (botón *Acciones* y menú ⋮ en cada renglón; el doble clic edita):

    | Menú | Qué se puede hacer |
    |---|---|
    | Jugadores | agregar, editar (con foto), eliminar y cargar desde la plantilla de Excel |
    | Equipos | lo mismo con los equipos y, en *Roster*, agregar jugadores al equipo en un torneo o darlos de baja |
    | Calendario | ver los partidos del torneo por jornada y cambiar equipos, fecha, hora y estado |

    Cada usuario ve sólo lo suyo; un administrador del sitio ve lo de todos. Si se cambian los equipos del partido que está abierto en el scorecard, la app avisa y lo vuelve a cargar desde el sitio.

  Abajo a la derecha se ve si el partido quedó sincronizado o qué error devolvió el sitio.
- **Guardado automático.** El partido se guarda en un JSON con cada cambio y se restaura tal como se dejó al volver a abrir la app.

## Requisitos

- Python 3.10 o más nuevo
- PySide6 6.10 o más nuevo

## Ejecutar desde el código

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

En Linux o macOS se activa el entorno con `source .venv/bin/activate`.

### Servidor de la API

La app usa `https://www.eljuegoperfecto.com/api` por omisión. Para apuntarla a otro backend, por ejemplo uno local, define `PBS_API_URL`:

```powershell
$env:PBS_API_URL = "http://127.0.0.1:8000/api"; python main.py
```

## Pruebas

```powershell
python -m pytest
```

Las pruebas están en [`tests/`](tests).

## Dónde se guardan los datos

| Modo | Archivo |
|---|---|
| Windows | `%APPDATA%\PerfectBoxscore\partido.json` |
| Linux | `~/.local/share/PerfectBoxscore/partido.json` |
| macOS | `~/Library/Application Support/PerfectBoxscore/partido.json` |
| Portable | junto a la aplicación |

Para usar el modo portable, crea un archivo vacío llamado `portable` (sin extensión) junto al ejecutable. Si está corriendo desde el código, va junto a `main.py`. Los rosters descargados se guardan en `rosters.json`, en la misma carpeta que el partido.

## Generar los ejecutables

Los ejecutables se arman con PyInstaller y no hace falta instalar Python para usarlos. Quedan en `dist/`, que no se sube al repositorio.

| Plataforma | Comando | Resultado |
|---|---|---|
| Windows x64 | `powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1` | `dist\windows\ThePerfectBoxscore-windows-x64.zip` |
| Linux x86_64, desde Windows (Docker Desktop) | `powershell -ExecutionPolicy Bypass -File packaging\linux\build.ps1` | `dist\linux\ThePerfectBoxscore-linux-x86_64.tar.gz` |
| Linux x86_64, desde Linux, macOS o WSL (Docker) | `bash packaging/linux/build.sh` | igual |

Las instrucciones para el usuario final están en los `LEEME.txt` de cada carpeta de [`packaging/`](packaging). Explican cómo ejecutar, qué hacer con SmartScreen y las bibliotecas que pide Linux.

## Estructura

```
main.py                 punto de entrada
boxscore/
  models.py             jugadas, bateadores, lanzadores y partido
  scorecard.py          reglas del scorecard y estadísticas
  storage.py            guardado del partido en JSON (normal / portable)
  rosters.py            rosters descargados
  session_store.py      sesión recordada y último torneo y partido
  ejp_api.py            cliente de la API de eljuegoperfecto.com
  ejp_sync.py           sincronización de jugadas y fotos
  photos.py             recorte de las fotos que se suben
  i18n.py               idiomas (español / inglés) y abreviaturas de cada uno
  pdf_export.py         exportación a PDF (scorecard, scoreboard y glosario)
  main_window.py        ventana principal
  widgets/              scorecard, editor de jugada, marcador, Game Stats, login,
                        Jugadores, Equipos, Calendario…
  style.qss, fonts/, icons/
packaging/              scripts para generar los ejecutables de Windows y Linux
tests/                  pruebas con pytest
```
