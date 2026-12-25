# VCFG 2.38-beta2

**BIG UPDATE!!! Versión de prueba.** La versión estable sigue siendo la v2.37.

## Novedades desde la 2.37-beta21
- **Salida a 120 Hz**: en una pantalla que acepta 1080p a 120 Hz, un juego de 30 a 60 fps recibe uno, dos o tres fotogramas generados por cada fotograma real (x2, x3, x4, Auto). Los 60 Hz funcionan como antes.
- **La vía neuronal (L3) es la estándar** donde puede funcionar. Los demás juegos usan por sí solos el motor de la 2.37.
- **Render scale**: el juego dibuja una imagen más pequeña, VCFG la escala al tamaño completo y la GPU tiene margen para más fotogramas reales.
- **Unlock FPS / FPS lock**: un juego limitado a 30 puede ir sin límite, con o sin generación de fotogramas.
- **La generación sigue activa** hasta 25 fotogramas reales, salvo que el juego solo mostrara más.
- **Menos reinicios**: la generación se puede activar con el juego en marcha si ya funcionó en él.
- **Menos CPU**: los hilos del plugin necesitan menos tiempo de procesador.
- **La generación vuelve sola** cuando se pierde un fotograma en la GPU.
- **Todas las opciones del menú del juego están en la app VCFG**, para cada juego.
- **Botones**: nuestro menú ya no quita pulsaciones a los juegos que leen el mando por paquetes.
- **Menos retardo a 60 Hz** en escenas estables de los juegos que usan la vía clásica.
- **Una pantalla negra tras cambiar Render scale o Unlock FPS** se detecta y no se repite.
- **PS4 Pro**: el motor nuevo vuelve al desactivar el HDR.

## Si un juego se cierra o se congela
**Solo reinicia el juego. No desactives FG en el menú.** En el siguiente inicio VCFG apaga por sí solo las funciones de prueba para ese juego. Si desactivas FG a mano, perdemos el informe que muestra qué falló.

## Probado
- PS4 Slim: Little Nightmares y Elden Ring a 120 Hz, Sekiro y Red Dead Redemption 2 a 60 Hz: sin fotogramas perdidos y sin cierres.
- PS4 Pro: Cyberpunk 2077, UFC 3, Assassin's Creed III, God of War, Bloodborne, Gang Beasts: sin cierres.

## Problemas conocidos
- x3 / x4 no caben en la memoria de todos los juegos.
- Render scale necesita reiniciar la mayoría de los juegos.
- El primer giro rápido de cámara puede mostrar una imagen doble.
- 4K con L3 en PS4 Pro todavía no es posible.
- Algunos juegos no dejan memoria libre y siguen funcionando sin FG.
- Mantén un solo plugin VCFG. No lo combines con otros plugins de fps o de escalado.

## Instalación
- Instala el PKG sobre la versión anterior, los ajustes se conservan. Para volver, instala el PKG de la 2.37.
- Activa BinLoader en GoldHEN (Settings > GoldHEN > Server Settings): ayuda a los juegos con poca memoria libre.
- Los registros nos ayudan: app VCFG, pestaña **06 BETA**.

## Apoyo
Pagamos de nuestro bolsillo las suscripciones y los servidores de VCFG. Ahora se puede donar, de forma voluntaria: <https://boosty.to/melnikow/donate>. VCFG es gratis y seguirá siendo gratis para todos.
