**Version de test.** La version stable reste la v2.37.

## Nouveautés depuis la 2.38-beta2
- **Plus besoin d'appuyer sur X dans le menu** : la fréquence de rafraîchissement et Render scale s'appliquent d'eux-mêmes environ une seconde après que vous vous êtes arrêté sur une valeur. Pour 100 et 120 Hz, VCFG demande toujours si vous voulez les garder, et la console revient à 60 Hz en l'absence de réponse.
- **Voie FG par jeu** : choisissez AUTO, NEW ou CLASSIC pour chaque jeu dans l'application VCFG, onglet **01 GAMES**.
- **Netteté et anticrénelage sans génération d'images** : application VCFG, **03 OVERLAY > With FG off > SHARPEN**.
- **Plus de jeux peuvent recevoir des images générées** : les jeux qui envoient de 24 à 192 tampons de commandes par image, et les jeux dont la seule mémoire utilisable se trouve derrière leurs propres tampons d'affichage.
- **Render scale sur PS4 Pro** n'utilise que des tailles acceptées par la console. Dans la beta2, cette fonction pouvait faire planter un jeu à son démarrage. Si la console refuse une taille, VCFG ne l'essaie plus.
- **100 et 120 Hz** ne restent actifs que si l'écran fonctionne vraiment à cette fréquence.
- **Mémoire** : la mémoire de travail peut être rendue au jeu pendant les longs chargements, un jeu PS4 Pro refusé à cause d'une réserve d'affichage trop petite en reçoit une plus grande au démarrage suivant, et quand la demande de mémoire du jeu est refusée, VCFG rend sa propre mémoire petit à petit, seulement autant que nécessaire.
- **Messages plus clairs** : Payload Server est appelé par son nom actuel dans GoldHEN, les conseils tiennent à l'écran, et un message vous prévient quand un autre plugin de génération d'images est actif dans le même jeu.
- **Autres plugins** : VCFG conserve le hook d'un autre plugin qui utilise un saut absolu (Grand Theft Auto V CUSA00419).
- **Application VCFG** : jusqu'à 1024 jeux dans la liste, des icônes plus petites dans les grandes bibliothèques.
- **Les boutons du menu** : deux appuis courts vous indiquent maintenant qu'il faut les maintenir.

## Merci de tester ces jeux
Avant, la génération d'images ne pouvait pas démarrer dans EA Sports FC 27 (CUSA57220), GRID Legends (CUSA28261), Assassin's Creed Mirage (CUSA33151), The Crew 2 (CUSA08600, CUSA09665), Watch Dogs 2 (CUSA04295, CUSA04294), Far Cry 4 (CUSA00496) et DRIVECLUB (CUSA00003), car ces jeux envoient trop de tampons de commandes. Maintenant, elle le peut. **Regardez s'il y a des scintillements, un HUD dédoublé ou des ralentissements, et envoyez un log et une photo, même quand tout va bien** : nos logs ne peuvent pas voir une image incorrecte. Pour désactiver seulement cette fonction, placez un fichier nommé `flip64` contenant `0` dans `/data/bb_probe/` et relancez le jeu.

## Si un jeu plante ou se fige
**Relancez simplement le jeu. Ne désactivez pas la FG dans le menu.** Au démarrage suivant, VCFG coupe les fonctions de test pour ce jeu. Si vous désactivez la FG à la main, nous perdons le rapport qui montre ce qui a cassé.

## Testé
- PS4 Slim (Sekiro: Shadows Die Twice CUSA13801, The Last of Us Part II CUSA10249, Elden Ring CUSA18723, Red Dead Redemption 2 CUSA08519) : 26 démarrages, aucun plantage. PS4 Pro (Sekiro: Shadows Die Twice CUSA13801, Bloodborne CUSA03173) : sessions courtes, aucun plantage.
- Latence : aucune différence mesurable avec la beta2.
- Nombreux tampons de commandes : seulement une version d'essai avec des tampons de commandes supplémentaires et vides, sur une PS4 Slim. Jusqu'à 192 tampons, chaque image a été générée ; au-dessus de 192, la génération d'images et le compteur à l'écran s'arrêtent, et la génération d'images revient quand le nombre baisse. **Nous n'avons pas fait tourner de vrai jeu de ce type.**
- Mémoire pendant le chargement : a fonctionné dans Sekiro: Shadows Die Twice (CUSA13801) sur une PS4 Slim. Le cas où le jeu garde cette mémoire ne s'est pas présenté.
- 100 et 120 Hz sur une PS4 Slim (Sekiro: Shadows Die Twice CUSA13801) : 7 sessions, aucun plantage.
- Render scale sur une PS4 Pro (Minecraft CUSA00265) : les quatre tailles ont fonctionné, un seul démarrage chacune, menu principal uniquement.
- Non exécuté sur console dans cette version : le FPS lock dans les jeux en 1440p, 100 et 120 Hz sur une PS4 Pro, une taille refusée par la console, un jeu dont la seule mémoire utilisable se trouve derrière ses tampons d'affichage, et la restitution de la mémoire petit à petit.

## Problèmes connus
- Uncharted 4 sur PS4 ou PS4 Slim (CUSA00341, CUSA00918) : dans la beta2, certains démarrages avec la génération d'images activée ont planté quelques secondes après la première image. Nous ne connaissons pas encore la cause et n'avons pas pu tester le jeu. Si cela vous arrive, merci d'envoyer le log.
- Les plantages dans Shadow of the Colossus (CUSA08809, CUSA08034) ne sont pas encore expliqués non plus.
- x3 / x4 ne tiennent pas dans la mémoire de tous les jeux.
- Render scale demande un redémarrage dans la plupart des jeux.
- Render scale sur PS4 Pro : les tailles du menu sont maintenant différentes pour les jeux en 1440p et 1800p. Merci de vérifier votre choix. La première fois que vous l'utilisez dans un jeu, jouez jusqu'à ce qu'une scène 3D soit à l'écran pour que VCFG puisse noter la taille du jeu, puis redémarrez le jeu encore une fois : la taille ne change qu'après cela.
- Dans les jeux en 1440p sur PS4 Pro, le FPS lock peut faire planter le jeu juste après son démarrage (vu dans The Last of Us Part II CUSA10249, cause non prouvée).
- Les jeux avec plus de 22 tampons de commandes par image n'ont pas de netteté, ni de génération d'images en même temps que la mise à l'échelle.
- La 4K avec L3 sur PS4 Pro n'est pas encore possible.
- Gardez un seul plugin VCFG ; ne le combinez pas avec d'autres plugins de fréquence d'images ou de mise à l'échelle.

## Installation
- Ceci a changé depuis la beta2 : si l'installateur affiche "Package already installed" (paquet déjà installé), supprimez l'application VCFG de l'écran d'accueil, puis installez le PKG et lancez VCFG une fois. Vos réglages sont enregistrés en dehors de l'application. Faites de même pour revenir à la 2.37.
- Activez Payload Server (BinLoader dans les anciennes versions) dans GoldHEN, Settings > GoldHEN > Server Settings : cela aide les jeux qui ont peu de mémoire libre.
- Les logs nous aident : application VCFG, onglet **06 BETA**.
