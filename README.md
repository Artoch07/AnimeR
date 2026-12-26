# AnimeR

Reproductor nativo (PyQt6 + libVLC) para contenido . No renderiza HTML ni ejecuta JavaScript.

## Estructura

```
zeroweb_player/
├── app.py            # GUI, reproductor VLC, atajos, reanudar
├── sources.py        # webs con buscador + canales oficiales de YouTube (yt-dlp, solo metadatos) + allowlist
├── descargas_yt.py   # «Descargar vídeos»: vídeo o MP3 con un yt-dlp aparte, que se instala si aceptas
├── config.py         # settings.json / resume.json en ~/.zeroweb_player/
├── test_sources.py   # autocomprobación de la allowlist (sin red)
└── requirements.txt
```

## Por qué es seguro (Zero-Web)

- La app **no renderiza HTML ni ejecuta JavaScript**: las páginas del sitio se leen con un parser de texto (`html.parser`) que solo extrae enlaces, la tabla de descargas y el JSON-LD de los resultados. Sin motor web no hay anuncios, pop-ups ni rastreadores; los `<iframe>`/`<video>` de otros hosts se ignoran.
- Cada página se lee con **tope de 2 MB**; los enlaces a otros episodios/series deben ser del mismo host.
- **Allowlist + HTTPS obligatorio** en cada petición, **cada redirección**, el embed, el flujo final (se resuelve y revalida antes de dárselo a VLC) y los subtítulos. Las entradas que son sufijos públicos (`com`, `co.uk`) se ignoran y el diálogo de Ajustes las rechaza.
- **DNS**: un dominio que resuelve a una IP privada/local se bloquea (las IP literales solo si están en la allowlist). Límite: requests vuelve a resolver al conectar, una carrera de rebinding sigue siendo teóricamente posible.
- **Todo el tráfico pasa por un filtro** (`proxy.py`):
  - *Proxy local* (127.0.0.1, clave aleatoria, solo `CONNECT`/HTTPS): `requests` y yt-dlp salen por él. Valida cada conexión contra la allowlist (también las redirecciones y lo que siga el extractor genérico de yt-dlp), solo puerto 443 o el que la app haya validado, y **fija el DNS**: resuelve él, rechaza IPs no públicas y conecta a la IP comprobada (cierra el DNS rebinding). Máx. 48 conexiones, cabeceras ≤ 8 KB. Las conexiones bloqueadas se cuentan en 🛡 de la barra de estado (con el detalle en el tooltip).
  - *Pasarela de medios*: VLC **nunca abre conexiones a internet**; solo lee `http://127.0.0.1/…` (clave aleatoria) y la pasarela pide el vídeo/subtítulo con `fetch` (allowlist, DNS, `Referer` del embed, redirecciones revalidadas, `Range` para saltar). Su opción `--http-proxy` no cubre HTTPS, por eso no se usa.
- **Descargas**: extensión permitida, firma, **verificación con ffprobe** (demuxer forzado, sin protocolos de red, con flujo de vídeo y duración), tope por archivo (**4 GB**) y total (**15 GB**), ambos subibles en Ajustes o al saltar el aviso, 4 h por descarga y espacio libre. La app avisa al llegar al 80 % del tope y antes de descargar si se superaría. Los archivos llevan la **marca de origen de Windows** (`Zone.Identifier`). Se guardan en `Vídeos/AnimeR_animes/ (en Mac: ~/Vídeos/AnimeR_animes/)<serie>/` con su **SHA-256** en `downloads.json` y se **reverifican antes de reproducir**; el índice solo vale para rutas dentro de esa carpeta.
- Descarga por adelantado (opcional): episodio actual + siguientes (1–10); borrado al terminar el episodio / la serie. Manual: botón **⬇ Descargar…** o clic derecho: uno, serie entera, o un diálogo para elegir cuántos desde el episodio actual o cuáles marcar. Pestaña **Descargas** para verlas sin conexión.
- `settings.json`, `history.json`, `resume.json` se validan al leerlos. Se guardan en un temporal y se sustituyen al final (un apagón deja el anterior); uno dañado se aparta como `<nombre>.roto-<fecha>.json`, se avisa y la app sigue. VLC arranca con `--no-lua` y sin autodetectar subtítulos del disco, y avisa si es anterior a 3.0.21.
- **«Descargar vídeos» no pasa por el filtro**: admite cualquier web, así que usa otro programa (el `yt-dlp` oficial, en `~/.zeroweb_player/yt-dlp/`) que solo abre los enlaces que pegas. Se baja de las Releases de `yt-dlp/yt-dlp` por HTTPS y se comprueba con el SHA-256 de esa misma versión; «Actualizar» usa su propio `-U`. Se ejecuta sin archivos de configuración ni plugins, con el enlace reconstruido y los nombres de archivo limpios. Si hay proxy externo en Ajustes, lo usa.
- Dependencias **fijadas** (`requirements.txt`); el `.exe` se publica con su `.sha256`.
- "Modo efímero" borra historial, resume, índice y los archivos descargados por la app al cerrar. `requests` ignora proxies del entorno.
- **Saltar intro**: en episodios de animeav1 se consulta a AniSkip (`api.aniskip.com`) cuándo es el opening; solo se le envían el id de MyAnimeList de la serie y el número de episodio. El botón solo aparece si hay tiempos medidos sobre un vídeo de la misma duración. Con los mismos datos aparece «Saltar resumen», y «Siguiente episodio» al empezar los créditos finales.
- **La pasarela de VLC solo entrega vídeo o subtítulos**: si lo que manda el servidor no empieza como un mp4/mkv/webm/avi/ogv (o un SRT/VTT), se corta. Así una lista HLS o DASH disfrazada no puede hacer que VLC se conecte por su cuenta, por fuera del filtro.
- **Búsqueda y registro**: si la web tiene buscador (formulario GET) aparece a la derecha; "Recientes" guarda sitio > serie > episodio en `history.json` (marcar visto, eliminar). Texto sin URL busca en la última web usada (AnimeAV1 al empezar); `yt:nombre`, en los canales oficiales de YouTube. En el buscador de la web también se prueban los otros nombres de la serie (romaji/inglés) que da AniList (`graphql.anilist.co`, se le envía el texto buscado): «leveling» encuentra «Ore dake Level Up na Ken». También se le pregunta, una vez por serie, por el nombre de cada serie del historial, para juntar en «Recientes» y en la portada el mismo anime visto con otro nombre o en otra web («Overgeared» = «Tempal»).

## Descarga y actualizaciones

Descarga la última versión desde **Releases**: `AnimeR-windows.exe` o `AnimeR-macos.zip` (Apple Silicon). Las dos necesitan [VLC](https://www.videolan.org/). La de Mac ya trae ffmpeg dentro (el de Homebrew, GPL, fuentes en https://ffmpeg.org); en Windows, si no lo tienes, la app se ofrece a instalarlo la primera vez que descargas (el de [BtbN](https://github.com/BtbN/FFmpeg-Builds), LGPL, ~80 MB, con SHA-256 fijado). En Mac, la primera vez, clic derecho → Abrir porque no está firmada con Apple).

- Al arrancar, AnimeR consulta el repo y avisa si hay versión nueva (desactivable en Ajustes). El botón **🔄** de la barra la busca a mano; **⬆ x.y.z** significa que hay una pendiente.
- Se descarga solo de las Releases de este repo, se **verifica el SHA-256** y se reemplaza el programa y se reinicia (en macOS, la `.app`). Desde código fuente hace `git pull`.
- **Publicar una versión** (desarrollador): `release.bat 1.1.0` sube el número, etiqueta y empuja; GitHub Actions pasa los tests, compila Windows y macOS y crea la Release.

## Instalación (desde código)

1. Python 3.10+ y **VLC** (misma arquitectura que Python, 64 bits normalmente):
   - Windows: https://www.videolan.org/vlc/ (o `winget install VideoLAN.VLC`)
   - Linux: `sudo apt install vlc` · macOS: `brew install --cask vlc`
2. `pip install -r requirements.txt`
3. `python app.py`

- Límites conocidos
- **Proxy externo**: HTTP o SOCKS4/5 en Ajustes; el proxy local encadena por él (también para VLC). El encadenado SOCKS5 está probado con un servidor SOCKS de prueba, no con uno real.
- El proxy filtra por **host y puerto**, no ve el contenido (TLS de extremo a extremo). Un host permitido sigue pudiendo servir contenido malicioso: por eso las descargas se verifican con ffprobe.
- YouTube cambia a menudo: si deja de reproducir, casi siempre basta con subir la versión de `yt-dlp` en `requirements.txt` y recompilar. Sin un motor de JavaScript (deno) yt-dlp avisa de que algún día pueden faltar formatos.

## Marcadores

Pestaña **Marcadores**: carpetas y subcarpetas (por defecto *Guardados* y *Vistos*) con **series** (solo título, enlace y URL de portada; nunca episodios) en `bookmarks.json`. Clic derecho en una serie (resultado de búsqueda, serie abierta o serie en *Recientes*) → *Marcadores: añadir / mover a…*; en la pestaña puedes mover, quitar, crear, renombrar y eliminar carpetas. Una serie vive en una sola carpeta. La miniatura de la portada solo se descarga si el host de la imagen está en la allowlist. En un resultado de búsqueda, clic derecho → *Descargar serie…*.

## Interfaz

- **Portada**: las series en emisión muestran «+N nuevos» cuando hay episodios sin ver (se pregunta a AniList, una vez por sesión). Clic derecho en una tarjeta: seguir viendo, marcadores o quitarla de la portada.
- **Teclado**: el tabulador recorre botones y listas, las flechas se mueven por las tarjetas e Intro abre; Ctrl + 1…5 van a las pestañas del panel. Los episodios sueltos de YouTube de una misma serie comparten tarjeta en la portada; en *Recientes* sigue cada uno.
- **Catálogo**: en la pantalla de inicio, al lado de *Seguir viendo*, para explorar animes por género, orden o nombre.
- **Descargas de reserva**: si ningún servidor de vídeo responde, se usa Mega (el enlace de la página) y después el HLS de AnimeAV1. También se pueden elegir en *Calidad* (descargan y luego reproducen).
- **Ficha**: al pulsar un anime (catálogo, resultado de búsqueda, marcador, horario) sale su ficha sin reproducir nada: portada, año, estado, nota, géneros, resumen, *Ver / Continuar*, *Añadir a la lista* (Marcadores) y los episodios con los vistos. Los datos salen de la propia página de AnimeAV1; en YouTube, de AniList si nombre, temporada y año cuadran (resumen en inglés). *Volver* (o Esc) deja la página, la búsqueda y la posición como estaban. Van directos: *Seguir viendo*, *Recientes*, los vídeos sueltos y las direcciones pegadas.
- **YouTube oficial** (botón de la portada): lo último de los canales oficiales, lo más nuevo arriba; un clic lo reproduce. Media hora de caché. Solo sale lo que se puede ver en tu país, sin avances ni clips (< 2,5 min) ni doblajes al portugués. *Ver series* (o `yt:nombre` en el buscador) enseña sus listas: solo los canales de `YT_CHANNELS` (sources.py), cada lista es una serie, en orden, con minuto guardado y vistos. Vídeo y audio llegan separados y VLC los junta; hasta 1080p. Con subtítulos en español suena la voz original; sin ellos, el doblaje español si lo hay. Aquí solo se ve; para guardar un episodio, el botón de descargar manda su enlace a «Descargar vídeos». Sin cuentas ni cookies, y lo que el canal no ofrece en tu país no se abre.
- **Descargar vídeos** (se consigue en Ajustes; una vez descargado sale en la portada): vídeo o MP3 de YouTube y otras webs, pegando sus enlaces. Varios a la vez, listas, un trozo, subtítulos y calidad; dice por qué falla cada uno. Es opcional: Ajustes explica qué es y pregunta antes de bajar **yt-dlp** (24 MB, 38 en Mac), y desde ahí se borra (con doble confirmación). Guarda en `Videos/AnimeR_YouTube`, fuera del tope y del borrado automático de los animes; el modo efímero tampoco lo borra.
- **Archive.org** ya no es una fuente. Lo descargado de ahí se sigue viendo; un marcador o pendiente antiguo lo avisa.
- Borrar episodios descargados pide confirmación (no van a la papelera). Si una búsqueda falla, el aviso se queda bajo el buscador hasta la siguiente.
- **Descargas a medias**: si se cierra AnimeR o falla la conexión, al volver a abrir pregunta si continuar desde donde se quedó o borrarlo.
- **Horario y avisos**: la pestaña *Horario* muestra por días las series en emisión de AnimeAV1 (★ = las que estás viendo). Con AnimeR abierto, avisa en Windows cuando suben un episodio nuevo de las tuyas (se mira cada 30 minutos).
- Al elegir un episodio se **abre al momento y queda en pausa** en el primer fotograma: barra de tiempo, calidad y volumen ya se pueden usar (⏯ para empezar).
- Un episodio a medias sigue en su minuto también al pulsarlo en la lista. Clic derecho en un episodio → *Marcar como vistos hasta aquí*.
- La barra de controles se reorganiza al cambiar el tamaño de la ventana (nada desaparece); el panel lateral se oculta con el botón ◧.
- Barra de tiempo ancha con tiempo al pasar el ratón, ±10 s, velocidad 0.75×–2×, resolución real en el selector de calidad.
- Clic en el vídeo = pausa, doble clic = pantalla completa. Atajos (`F1` los muestra): `Espacio`, `←/→` ±10 s, `I` salta la intro, `↑/↓` volumen, `M` silencio, `N`/`P` episodio, `G` ir a un episodio, `+`/`-` velocidad, `F` pantalla completa, `V` minireproductor, `Ctrl+L` buscador. En pantalla completa y en el minireproductor, al pasar el ratón sale el botón «Vista normal».
- Al acabar el último episodio, si hay continuación (según AniList) en la misma web, sale «Siguiente temporada»; con la reproducción automática pasa sola.
- Un episodio descargado suena desde tu PC, pero en «Calidad» siguen los demás reproductores. Al descargar puedes elegir el «Motor de descarga»; si ya lo tenías, se sustituye cuando el nuevo termina.
- **Minireproductor** (`V` o su botón): solo el vídeo, sin bordes y siempre encima. Arrástralo para moverlo y tira de los bordes para cambiar el tamaño; clic = pausa; doble clic o `Esc` para volver.
- **Nieve navideña**: del 1 de diciembre al 15 de enero nieva sobre la portada y el catálogo, con cualquier color. Se quita en Ajustes.
- **Tema Luca** (Ajustes → Color): tonos hielo con Ayaka de fondo.
- **Tema Cris** (Ajustes → Color): rosa Barbie con su logo, corazones y destellos; al cerrar Ajustes después de *Aplicar* suena un *ah hell nah*.
- **Accesibilidad**: los controles tienen nombre para lectores de pantalla; en Ajustes, «Voces más claras».
- Se recuerdan el tamaño de la ventana, el volumen y la última opción idioma · servidor elegida (se aplica a los siguientes episodios si la tienen).
