# VCFG 2.38-beta2

**BIG UPDATE!!! Version de test.** La version stable reste la v2.37.

## Nouveautés depuis la 2.37-beta21
- **Sortie 120 Hz** : sur un écran qui accepte le 1080p à 120 Hz, un jeu de 30 à 60 fps reçoit une, deux ou trois images générées par image réelle (x2, x3, x4, Auto). Le 60 Hz fonctionne comme avant.
- **La voie neuronale (L3) est la norme** là où elle peut tourner. Les autres jeux utilisent d'eux-mêmes le moteur de la 2.37.
- **Render scale** : le jeu dessine une image plus petite, VCFG l'agrandit à la taille complète, et le GPU a de la marge pour plus d'images réelles.
- **Unlock FPS / FPS lock** : un jeu bloqué à 30 peut tourner sans limite, avec ou sans génération d'images.
- **La génération reste active** jusqu'à 25 images réelles, sauf si le jeu seul en affichait plus.
- **Moins de redémarrages** : la génération peut être activée en cours de jeu si elle y a déjà fonctionné.
- **Moins de CPU** : les threads du plugin demandent moins de temps processeur.
- **La génération revient d'elle-même** quand une image se perd sur le GPU.
- **Toutes les lignes du menu en jeu sont dans l'application VCFG**, pour chaque jeu.
- **Boutons** : notre menu ne prend plus d'appuis aux jeux qui lisent la manette par paquets.
- **Moins de latence à 60 Hz** dans les scènes régulières des jeux qui utilisent la voie classique.
- **Un écran noir après un changement de Render scale ou Unlock FPS** est remarqué et ne se répète pas.
- **PS4 Pro** : le nouveau moteur revient après la désactivation du HDR.

## Si un jeu plante ou se fige
**Relancez simplement le jeu. Ne désactivez pas la FG dans le menu.** Au démarrage suivant, VCFG coupe lui-même les fonctions de test pour ce jeu. Si vous désactivez la FG à la main, nous perdons le rapport qui montre ce qui a cassé.

## Testé
- PS4 Slim : Little Nightmares et Elden Ring à 120 Hz, Sekiro et Red Dead Redemption 2 à 60 Hz : aucune image manquée, aucun plantage.
- PS4 Pro : Cyberpunk 2077, UFC 3, Assassin's Creed III, God of War, Bloodborne, Gang Beasts : aucun plantage.

## Problèmes connus
- x3 / x4 ne tiennent pas dans la mémoire de tous les jeux.
- Render scale demande un redémarrage dans la plupart des jeux.
- Le tout premier mouvement rapide de caméra peut montrer une image double.
- La 4K avec L3 sur PS4 Pro n'est pas encore possible.
- Certains jeux ne laissent aucune mémoire libre et tournent toujours sans FG.
- Gardez un seul plugin VCFG. Ne le combinez pas avec d'autres plugins de fps ou de mise à l'échelle.

## Installation
- Installez le PKG par-dessus l'ancienne version, vos réglages restent. Pour revenir en arrière, installez le PKG 2.37.
- Activez BinLoader dans GoldHEN (Settings > GoldHEN > Server Settings) : cela aide les jeux qui ont peu de mémoire libre.
- Les logs nous aident : application VCFG, onglet **06 BETA**.

## Soutien
Nous payons nous-mêmes les abonnements et les serveurs de VCFG. Les dons sont ouverts, et ils sont volontaires : <https://boosty.to/melnikow/donate>. VCFG est gratuit et le restera pour tout le monde.
