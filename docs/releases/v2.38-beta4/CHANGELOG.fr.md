**Version de test.** La version stable reste la v2.37.

## IMPORTANT : installez-la à la main
**Cette mise à jour n'arrive pas toute seule. Si vous utilisez la 2.38-beta3, installez la beta4 maintenant, s'il vous plaît.**
1. Téléchargez `VCFG_v2.38-beta4.pkg` depuis cette page et copiez-le sur une clé USB.
2. Sur la PS4 : GoldHEN > Debug Settings > Package Installer. Choisissez le fichier.
3. La console affiche "already installed" (déjà installé) ? Choisissez **Oui**. Si cela ne marche pas : supprimez l'application VCFG de l'écran d'accueil et installez de nouveau le fichier. Vos réglages sont conservés.
4. **Ouvrez l'application VCFG une fois** et attendez de voir vos jeux. Terminé. Maintenant, lancez vos jeux comme d'habitude.

## Pourquoi la beta4
**Le paquet de la beta3 n'était pas complet : il manquait des fichiers.** Si la beta3 était votre premier VCFG, ou si vous aviez appuyé sur TURN OFF ou WIPE ALL avant d'installer la beta3, la génération d'images marchait moins bien : pas de recherche des vecteurs du jeu et pas de mémoire supplémentaire. Dans les premiers logs, c'était le cas sur 11 consoles sur 17. Si vous avez simplement installé la beta3 par-dessus la beta2, vous aviez toujours les fichiers.

## Corrigé depuis la 2.38-beta3
- **Les fichiers manquants sont de retour**, et VCFG les remet maintenant en place tout seul quand ils ont disparu.
- **Certains jeux plantaient quelques secondes après le début de la génération d'images.** Nous l'avons vu dans les logs de 43 jeux. VCFG reconnaît maintenant ces jeux et y laisse la génération d'images désactivée. Le menu affiche "not yet: this game would crash". Le compteur, le menu et le 120 Hz fonctionnent toujours. Nous travaillons sur une vraie prise en charge de ces jeux.
- **`plugins.ini` était rempli de jeux que vous n'avez pas.** VCFG n'y écrit maintenant que les jeux présents sur votre console. Les anciennes lignes disparaissent quand vous ouvrez l'application VCFG. Les lignes des autres plugins restent.
- **PS4 Pro** : un plantage dans les jeux qui alternent entre un menu en 4K et une partie en 1080p. Nous n'avons pas encore pu tester cette correction sur une Pro.

## Bon à savoir
- **Nouveau jeu installé ? Ouvrez l'application VCFG une fois.** Avant cela, il n'y a pas de génération d'images dans ce jeu. C'est pareil après avoir branché un disque externe.
- Uncharted 4 plante toujours avec la génération d'images activée. Nous avons trouvé la cause, et la correction arrive avec la prochaine beta. D'ici là, désactivez la génération d'images pour ce jeu seulement : application VCFG, onglet **01 GAMES**, appuyez sur X sur le jeu.
- Tout le reste est comme dans la [2.38-beta3](https://github.com/vcfg-labs/vcfg/releases/tag/v2.38-beta3), avec les mêmes problèmes connus.

## Si un jeu plante
**Relancez simplement le jeu. Ne désactivez pas la FG** (seule exception : Uncharted 4), sinon nous perdons le rapport qui montre ce qui a cassé. Les logs nous aident : application VCFG, onglet **06 BETA**. N'appuyez pas sur TURN OFF ni sur WIPE ALL avant de les envoyer : les deux effacent les logs.

## Testé
Sur une PS4 Slim : ce paquet a été installé par-dessus un VCFG plus ancien, les fichiers manquants sont revenus, et la génération d'images et la recherche des vecteurs du jeu ont fonctionné. Cinq jeux ont tourné avec ce code, sans plantage.
