**Versión de prueba.** La versión estable sigue siendo la v2.37.

## Novedades desde la 2.38-beta2
- **Ya no hace falta pulsar X en el menú**: la frecuencia de actualización y Render scale se aplican solos más o menos un segundo después de que te detengas en un valor. Con 100 y 120 Hz se sigue preguntando si quieres conservarlos, y la consola vuelve a 60 Hz si no respondes.
- **Vía de FG para cada juego**: elige AUTO, NEW o CLASSIC para cada juego en la app VCFG, pestaña **01 GAMES**.
- **Nitidez y suavizado de bordes sin generación de fotogramas**: app VCFG, **03 OVERLAY > With FG off > SHARPEN**.
- **Más juegos pueden recibir fotogramas generados**: los que envían de 24 a 192 búferes de comandos por fotograma y aquellos cuya única memoria utilizable está detrás de sus propios búferes de pantalla.
- **Render scale en PS4 Pro** solo usa tamaños que la consola acepta. En la beta2 podía hacer que un juego se cerrara al arrancar. Si la consola rechaza un tamaño, VCFG no lo vuelve a intentar.
- **100 y 120 Hz** solo siguen activos cuando la pantalla funciona de verdad a esa frecuencia.
- **Memoria**: la memoria de trabajo puede volver al juego durante las cargas largas; un juego de PS4 Pro que fue rechazado por una reserva de pantalla demasiado pequeña recibe una mayor en el siguiente inicio; y cuando se rechaza la petición de memoria del juego, VCFG devuelve su propia memoria paso a paso, solo la necesaria.
- **Avisos más claros**: Payload Server aparece con su nombre actual en GoldHEN, el consejo cabe en la pantalla y un aviso te indica cuándo hay otro plugin de generación de fotogramas activo en el mismo juego.
- **Otros plugins**: VCFG conserva el hook (enganche) de otro plugin que usa un salto absoluto (Grand Theft Auto V CUSA00419).
- **App VCFG**: hasta 1024 juegos en la lista, iconos más pequeños en las bibliotecas grandes.
- **Los botones del menú**: con dos pulsaciones cortas, ahora se te avisa de que hay que mantenerlos pulsados.

## Prueba estos juegos, por favor
Antes la generación de fotogramas no podía arrancar en EA Sports FC 27 (CUSA57220), GRID Legends (CUSA28261), Assassin's Creed Mirage (CUSA33151), The Crew 2 (CUSA08600, CUSA09665), Watch Dogs 2 (CUSA04295, CUSA04294), Far Cry 4 (CUSA00496) y DRIVECLUB (CUSA00003), porque envían demasiados búferes de comandos. Ahora sí puede. **Fíjate en si hay parpadeos, un HUD doble o ralentizaciones, y envía un registro y una foto, también cuando todo va bien**: nuestros registros no pueden ver una imagen incorrecta. Para desactivar solo esto, pon un archivo llamado `flip64` con `0` dentro en `/data/bb_probe/` y reinicia el juego.

## Si un juego se cierra o se congela
**Solo reinicia el juego. No desactives FG en el menú.** En el siguiente inicio VCFG apaga las funciones de prueba para ese juego. Si desactivas FG a mano, perdemos el informe que muestra qué falló.

## Probado
- PS4 Slim (Sekiro: Shadows Die Twice CUSA13801, The Last of Us Part II CUSA10249, Elden Ring CUSA18723, Red Dead Redemption 2 CUSA08519): 26 inicios, sin cierres. PS4 Pro (Sekiro: Shadows Die Twice CUSA13801, Bloodborne CUSA03173): sesiones cortas, sin cierres.
- Retardo: ninguna diferencia medible respecto a la beta2.
- Muchos búferes de comandos: solo una versión de prueba con búferes de comandos adicionales y vacíos en una PS4 Slim. Hasta 192 búferes se generó en todos los fotogramas; por encima de 192 se detienen la generación de fotogramas y el contador en pantalla, y la generación vuelve cuando baja el número. **No hemos ejecutado ningún juego real de este tipo.**
- Memoria durante la carga: funcionó en Sekiro: Shadows Die Twice (CUSA13801) en una PS4 Slim. El caso en que el juego se queda con esa memoria no se presentó.
- 100 y 120 Hz en una PS4 Slim (Sekiro: Shadows Die Twice CUSA13801): 7 sesiones, sin cierres.
- Render scale en una PS4 Pro (Minecraft CUSA00265): los cuatro tamaños funcionaron, un inicio con cada uno, solo el menú principal.
- No se ha probado en una consola con esta versión: el FPS lock en juegos a 1440p, 100 y 120 Hz en PS4 Pro, un tamaño rechazado por la consola, un juego cuya única memoria utilizable está detrás de sus búferes de pantalla y la devolución de memoria paso a paso.

## Problemas conocidos
- Uncharted 4 en PS4 o PS4 Slim (CUSA00341, CUSA00918): en la beta2, algunos inicios con la generación de fotogramas activada acabaron en un cierre unos segundos después de la primera imagen. Todavía no sabemos la causa y no pudimos probar el juego. Si te ocurre, envía el registro, por favor.
- Los cierres en Shadow of the Colossus (CUSA08809, CUSA08034) tampoco tienen explicación todavía.
- x3 / x4 no caben en la memoria de todos los juegos.
- Render scale necesita reiniciar la mayoría de los juegos.
- Render scale en PS4 Pro: los tamaños del menú ahora son distintos para los juegos a 1440p y 1800p. Comprueba tu elección, por favor. La primera vez que lo uses en un juego, juega hasta que haya una escena 3D en pantalla para que VCFG pueda anotar el tamaño del juego, y luego reinicia el juego una vez más: el tamaño solo cambia después de eso.
- En juegos a 1440p en PS4 Pro, el FPS lock puede hacer que el juego se cierre justo después de arrancar (visto en The Last of Us Part II CUSA10249, causa no demostrada).
- Los juegos con más de 22 búferes de comandos por fotograma no tienen nitidez, ni generación de fotogramas junto con el escalado.
- 4K con L3 en PS4 Pro todavía no es posible.
- Mantén un solo plugin VCFG; no lo combines con otros plugins de fps o de escalado.

## Instalación
- Esto ha cambiado desde la beta2: si el instalador dice "Package already installed" (el paquete ya está instalado), borra la app VCFG de la pantalla de inicio, luego instala el PKG y abre VCFG una vez. Tus ajustes se guardan fuera de la app. Haz lo mismo para volver a la 2.37.
- Activa Payload Server (BinLoader en versiones anteriores) en GoldHEN, Settings > GoldHEN > Server Settings: ayuda a los juegos con poca memoria libre.
- Los registros nos ayudan: app VCFG, pestaña **06 BETA**.
