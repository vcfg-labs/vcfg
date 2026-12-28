**Versión de prueba.** La versión estable sigue siendo la v2.37.

## IMPORTANTE: instálala a mano
**Esta actualización no llega sola. Si usas la 2.38-beta3, instala la beta4 ahora, por favor.**
1. Descarga `VCFG_v2.38-beta4.pkg` desde esta página y cópialo en una memoria USB.
2. En la PS4: GoldHEN > Debug Settings > Package Installer. Elige el archivo.
3. ¿La consola dice "already installed" (ya está instalado)? Elige **Sí**. Si eso no funciona: borra la app VCFG de la pantalla de inicio y vuelve a instalar el archivo. Tus ajustes se conservan.
4. **Abre la app VCFG una vez** y espera hasta que veas tus juegos. Listo. Ahora inicia tus juegos como siempre.

## Por qué hay una beta4
**El paquete de la beta3 no estaba completo: faltaban algunos archivos.** Si la beta3 fue tu primer VCFG, o si pulsaste TURN OFF o WIPE ALL antes de instalarla, la generación de fotogramas funcionaba peor: sin búsqueda de los vectores del juego y sin memoria adicional. En los primeros registros, esto pasaba en 11 de 17 consolas. Si simplemente instalaste la beta3 encima de la beta2, seguías teniendo los archivos.

## Corregido desde la 2.38-beta3
- **Los archivos que faltaban han vuelto**, y ahora VCFG los repone por sí mismo cuando desaparecen.
- **Algunos juegos se cerraban unos segundos después de empezar la generación de fotogramas.** Lo vimos en los registros de 43 juegos. Ahora VCFG reconoce esos juegos y deja la generación de fotogramas desactivada en ellos. El menú dice "not yet: this game would crash". El contador, el menú y los 120 Hz siguen funcionando. Estamos trabajando para que estos juegos sean compatibles de verdad.
- **`plugins.ini` estaba lleno de juegos que no tienes.** Ahora VCFG solo escribe los juegos que hay en tu consola. Las líneas antiguas desaparecen cuando abres la app VCFG. Las líneas de otros plugins se quedan.
- **PS4 Pro**: un cierre en los juegos que cambian entre un menú en 4K y la partida en 1080p. Esto todavía no lo hemos podido probar en una Pro.

## Conviene saberlo
- **¿Has instalado un juego nuevo? Abre la app VCFG una vez.** Hasta entonces no hay generación de fotogramas en ese juego. Lo mismo después de conectar un disco externo.
- Uncharted 4 se sigue cerrando con la generación de fotogramas activada. Hemos encontrado la causa, y el arreglo llega con la próxima beta. Hasta entonces, desactiva la generación de fotogramas solo en este juego: app VCFG, pestaña **01 GAMES**, pulsa X sobre el juego.
- Todo lo demás es igual que en la [2.38-beta3](https://github.com/vcfg-labs/vcfg/releases/tag/v2.38-beta3), con los mismos problemas conocidos.

## Si un juego se cierra
**Solo vuelve a iniciar el juego. No desactives FG** (única excepción: Uncharted 4), o perdemos el informe que muestra qué falló. Los registros nos ayudan: app VCFG, pestaña **06 BETA**. No pulses TURN OFF ni WIPE ALL antes de enviarlos: los dos borran los registros.

## Probado
En una PS4 Slim: este paquete se instaló encima de un VCFG más antiguo, los archivos que faltaban volvieron, y la generación de fotogramas y la búsqueda de los vectores del juego funcionaron. Cinco juegos funcionaron con este código, sin cierres.
