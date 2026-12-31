**Versión de prueba.** La versión estable sigue siendo la v2.37.

## IMPORTANTE: instálala a mano
**Esta actualización no llega sola.**
1. Descarga `VCFG_v2.38-beta5.pkg` desde esta página y cópialo en una memoria USB.
2. En la PS4: GoldHEN > Debug Settings > Package Installer. Elige el archivo.
3. ¿La consola dice "already installed" (ya está instalado)? Elige **Sí**. Si eso no funciona: borra la app VCFG de la pantalla de inicio y vuelve a instalar el archivo. Tus ajustes se conservan.
4. **Abre la app VCFG una vez** y espera hasta que veas tus juegos. Listo. Ahora inicia tus juegos como siempre.
5. **Activa BinLoader en GoldHEN.** Las versiones nuevas lo llaman **Payload Server**: Settings > GoldHEN > Server Settings. VCFG obtiene memoria a través de él. Si está apagado, VCFG ahora muestra una ventana. ¿Dice que está apagado, pero el interruptor está activado? Apágalo y vuelve a encenderlo.

## Experimental: FG para juegos que no dejan memoria libre
Algunos juegos ocupan toda la memoria de vídeo al arrancar, así que FG no encontraba sitio para su imagen y se quedaba desactivada. La beta5 prueba formas nuevas: dentro de la propia memoria de pantalla del juego, y en memoria que el juego reservó pero no usa. Después de un cierre, se desactiva sola en ese juego.

**Por favor, activa FG en estos juegos y envíanos el registro, funcione o no:**

Lo más probable es que funcione:
- CUSA07022 Fortnite
- CUSA08308 Detroit: Become Human
- CUSA12779 Little Nightmares II
- CUSA12824 Hogwarts Legacy
- CUSA13055 Little Nightmares II
- CUSA13152 The Sinking City
- CUSA14650 The Ascent (PS4 Pro)
- CUSA14655 Dragon Ball Z: Kakarot
- CUSA14835 Dragon Ball Z: Kakarot
- CUSA14925 Bus Simulator 21
- CUSA18886 Sackboy: A Big Adventure (PS4 Pro)
- CUSA19608 Police Simulator: Patrol Officers
- CUSA23978 Life is Strange Remastered
- CUSA24853 Kena: Bridge of Spirits
- CUSA24899 Stray
- CUSA26613 Grand Theft Auto III - The Definitive Edition
- CUSA26615 Grand Theft Auto: Vice City - The Definitive Edition
- CUSA26619 Grand Theft Auto: San Andreas - The Definitive Edition
- CUSA27090 Observer: System Redux
- CUSA30959 Fobia - St. Dinfna Hotel
- CUSA33346 Stray Souls
- CUSA35016 Sonic Racing: CrossWorlds
- CUSA36847 Lies of P
- CUSA37321 Atomic Heart
- CUSA37522 Persona 3 Reload

Probablemente todavía no, pero queremos los registros igualmente:
- CUSA08025 Borderlands 3
- CUSA12529 Star Wars Jedi: Fallen Order

¿La imagen se ve rota en alguno de estos juegos? Desactiva FG en él.

## Imagen más limpia: los vectores de movimiento del propio juego
- Nuevos: The Crew 2, The Last of Us Part II, Uncharted 4, Resident Evil 2 y Resident Evil 4.
- Elden Ring: mucho más limpio cuando la cámara se mueve arriba y abajo. Sekiro: el mismo arreglo, también más limpio.
- Después de la actualización, VCFG vuelve a buscar. Solo juega y gira la cámara: normalmente tarda segundos, no minutos. El mensaje "vectors confirmed and saved" te avisa cuando ha terminado.
- El agua, la lluvia o el fuego ya no desactivan los vectores que funcionan.

## Más fotogramas
- **120 Hz: un juego lo bastante ligero ahora va a 120 FPS reales**, con todos los fotogramas propios, sin generación de fotogramas. Hace falta una pantalla de 100 / 120 Hz: pon 120 Hz y FPS lock 120. Si el juego va demasiado rápido, pon 60.
- Force FG a 60 Hz: un juego que va de 35 a 57 fps conserva sus propios fotogramas, y VCFG rellena los huecos hasta 60.
- Se han corregido varios casos en los que nuestra propia espera costaba fotogramas. Si un juego todavía cae de 30 a 20 con FG activada, envía el registro, por favor.

## Menos cierres, menos falsas alarmas
- Uncharted 4 ahora funciona con generación de fotogramas.
- Horizon Zero Dawn ya no se cierra cuando empieza un vídeo. Nuestro contador se quedaba con la última memoria del juego.
- PS4 Pro: se acabaron los bloqueos o la pantalla negra justo después del arranque cuando no había sitio para nuestra imagen.
- Cerrar un juego pronto, o un intento fallido con un tamaño de renderizado menor, ya no desactiva FG ni los 120 Hz en ese juego.

## App y menú
- Nuevo contador: los fotogramas propios del juego, su resolución y a cuál se amplía.
- Nueva pestaña **05 CHECK-UP**: cómo fue el último arranque de un juego, y qué cambiar.
- Las notificaciones se pueden desactivar. TURN OFF conserva tus ajustes.
- Nombres nuevos: "FG version" ahora es "FG mode" (L3 = Quality, 2.37 = Performance), "Render scale" es "Upscaling".

## Problemas conocidos
- The Last of Us Part II: en las escenas más pesadas se omiten algunos fotogramas generados, porque el propio juego llena la GPU. "Upscaling" no funciona en este juego: déjalo desactivado.
- The Crew 2: las flechas de ruta y las etiquetas se ven dobles al conducir.
- FG descansa donde el propio juego baja de 25 fps.
- Resident Evil 2: donde va por sí solo a más de unos 40 fps, FG se queda desactivada. Force FG la activa.
- Ghost of Tsushima: el juego puede cerrarse con "Upscaling". Si pasa, deja "Upscaling" desactivado.
- Death Stranding: el juego puede cerrarse después de un rato con generación de fotogramas. Hay un arreglo previsto para la próxima beta.

## Probado
PS4 Slim, 25 arranques de 18 juegos, y PS4 Pro, 3 juegos jugados y 1 hasta su menú: sin cierres. 120 Hz solo en la Slim.
