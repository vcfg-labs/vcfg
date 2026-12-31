**Version de test.** La version stable reste la v2.37.

## IMPORTANT : installez-la à la main
**Cette mise à jour n'arrive pas toute seule.**
1. Téléchargez `VCFG_v2.38-beta5.pkg` depuis cette page et copiez-le sur une clé USB.
2. Sur la PS4 : GoldHEN > Debug Settings > Package Installer. Choisissez le fichier.
3. La console affiche "already installed" (déjà installé) ? Choisissez **Oui**. Si cela ne marche pas : supprimez l'application VCFG de l'écran d'accueil et installez de nouveau le fichier. Vos réglages sont conservés.
4. **Ouvrez l'application VCFG une fois** et attendez de voir vos jeux. Terminé. Maintenant, lancez vos jeux comme d'habitude.
5. **Activez BinLoader dans GoldHEN.** Les versions récentes l'appellent **Payload Server** : Settings > GoldHEN > Server Settings. VCFG obtient de la mémoire grâce à lui. S'il est désactivé, VCFG affiche maintenant une fenêtre. Elle s'affiche alors que l'option est activée ? Désactivez-la puis réactivez-la.

## Expérimental : la FG pour les jeux qui ne laissent pas de mémoire libre
Certains jeux prennent toute la mémoire vidéo au démarrage, si bien que la FG ne trouvait pas de place pour son image et restait désactivée. La beta5 essaie de nouvelles méthodes : dans la mémoire d'affichage du jeu lui-même, et dans de la mémoire que le jeu a réservée mais n'utilise pas. Après un plantage, elle se désactive d'elle-même pour ce jeu.

**Veuillez activer la FG dans ces jeux et nous envoyer le log, que cela marche ou non :**

Devraient très probablement marcher :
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

Probablement pas encore, mais nous voulons quand même les logs :
- CUSA08025 Borderlands 3
- CUSA12529 Star Wars Jedi: Fallen Order

L'image est cassée dans un de ces jeux ? Désactivez-y la FG.

## Image plus propre : les vecteurs de mouvement du jeu lui-même
- Nouveaux : The Crew 2, The Last of Us Part II, Uncharted 4, Resident Evil 2 et Resident Evil 4.
- Elden Ring : bien plus propre quand la caméra monte et descend. Sekiro : la même correction, plus propre aussi.
- Après la mise à jour, VCFG cherche encore une fois. Jouez simplement et tournez la caméra : cela prend en général des secondes, pas des minutes. Le message "vectors confirmed and saved" vous indique que c'est terminé.
- L'eau, la pluie ou le feu ne désactivent plus des vecteurs qui fonctionnent.

## Plus d'images
- **120 Hz : un jeu assez léger tourne maintenant à 120 FPS réels**, avec uniquement ses propres images, sans génération d'images. Il faut un écran 100 / 120 Hz : réglez 120 Hz et FPS lock 120. Si le jeu va trop vite, réglez sur 60.
- Force FG à 60 Hz : un jeu qui tourne entre 35 et 57 fps garde ses propres images, et VCFG comble les trous jusqu'à 60.
- Plusieurs cas où notre propre attente coûtait des images sont corrigés. Si un jeu tombe encore de 30 à 20 avec la FG activée, envoyez le log, s'il vous plaît.

## Moins de plantages, moins de fausses alertes
- Uncharted 4 tourne maintenant avec la génération d'images.
- Horizon Zero Dawn ne plante plus au démarrage d'une vidéo. Notre compteur prenait la dernière mémoire du jeu.
- PS4 Pro : plus de blocage ni d'écran noir juste après le démarrage quand il n'y avait pas de place pour notre image.
- Fermer un jeu tôt, ou un essai raté avec une taille de rendu plus petite, ne désactive plus la FG ni le 120 Hz pour ce jeu.

## Application et menu
- Nouveau compteur : les images du jeu lui-même, sa résolution et vers quoi elle est agrandie.
- Nouvel onglet **05 CHECK-UP** : comment s'est passé le dernier démarrage d'un jeu, et quoi changer.
- Les notifications peuvent être désactivées. TURN OFF conserve vos réglages.
- Nouveaux noms : "FG version" devient "FG mode" (L3 = Quality, 2.37 = Performance), "Render scale" devient "Upscaling".

## Problèmes connus
- The Last of Us Part II : dans les scènes les plus lourdes, certaines images générées sont omises, parce que le jeu remplit lui-même le GPU. "Upscaling" ne fonctionne pas dans ce jeu : laissez-le désactivé.
- The Crew 2 : les flèches d'itinéraire et les libellés apparaissent en double en roulant.
- La FG se repose là où le jeu lui-même passe sous 25 fps.
- Resident Evil 2 : là où il tourne de lui-même à plus d'environ 40 fps, la FG reste désactivée. Force FG l'active.
- Ghost of Tsushima : le jeu peut planter avec "Upscaling". Si c'est le cas, laissez "Upscaling" désactivé.
- Death Stranding : le jeu peut planter au bout d'un moment avec la génération d'images. Une correction est prévue pour la prochaine bêta.

## Testé
PS4 Slim, 25 démarrages de 18 jeux, et PS4 Pro, 3 jeux joués et 1 jusqu'à son menu : aucun plantage. 120 Hz seulement sur la Slim.
