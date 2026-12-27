# Poste d’observation · Recette du 27 décembre 2026

**Livraison locale pour validation par l’opérateur.** Branche `main`, état de départ `06608ca485f63575de728cd9f4abc0d76d2aa000`. Cette évolution regroupe les trois lots d’interface. Elle reste distincte de DSP-PASS-001. La qualification physique de la station et l’endurance de huit heures restent ouvertes.

[Guide et gestes de test](GUIDE_TEST.md) · [Lancement Windows](gui/windows.png) · [Récepteur à 200 MHz](gui/recepteur.png) · [Station à 8,4 GHz](gui/station-locale.png) · [Exercice Voyager](gui/voyager.png)

## Correctif SoapySDR à 137 MHz

Le [contrôle sur station](GUIDE_TEST.md#9-contrôler-le-flux-à-137-mhz) décrit l’essai court. La capture d’écran montre les deux centres à 137 MHz, 37 379 FFT de 1 ms dans A et 74 FFT de 500 ms cumulées dans B. Le bandeau inférieur affichait encore un temps inconnu et zéro seconde utile. Les IQ de cette observation ne sont pas disponibles ici.

- **Accord.** En exploration libre, un déplacement de A conserve la RF de B dans la limite de la bande utile. Si B ne tient plus dans A, l’accord part directement. Le premier bloc du nouvel accord détermine le recentrage de B après relecture du pilote. Avec une bande de 1,536 MHz, [A à 136,9 MHz et B à 137 MHz](gui/avant-recentrage.png) deviennent [A et B à 135,9 MHz](gui/accord137.png) après un cran de −1 MHz. Un second essai fait relire 135 900 000,25 Hz et vérifie que B suit cette valeur exacte. Le déport volontaire de 10 kHz à RF de B constante, les captures et les traitements protégés gardent leur validation.
- **Stabilité de la fenêtre.** Les [confirmations restantes](gui/bandeau-fixe.png) remplacent les commandes sur une ligne de 38 pixels logiques. La largeur des axes verticaux est commune au spectre et au waterfall. Le niveau conserve une décimale et la précision de l’heure dépend de la cadence nominale. Les tests comparent les rectangles des quatre tracés à chaque transition, y compris au passage de 9 à 11 secondes, sur des niveaux à trois chiffres, avec horloge masquée et en UTC. Les trois images proviennent d’un pilote simulé avec signal synthétique.
- **DLL.** La publication du répertoire de PothosSDR dans la recherche globale des DLL permettait de mélanger ses composants Qt avec ceux de PyQt5. Le chargement de SoapySDR utilise son chemin absolu. Le rafraîchissement des statistiques appelle directement le résumé de pointage sans importer le dialogue réseau. Les trois ordres de chargement en processus neufs vérifient que toutes les DLL Qt chargées proviennent du même répertoire. Aucun récepteur physique ouvert.
- **Waterfall.** Deux lignes plus sombres sont visibles vers 37,375 s. Le survol distingue la puissance d’une FFT présente d’une fenêtre absente du rendu. Le panneau de santé sépare les lacunes datées, les ruptures de durée inconnue, les files d’affichage, le DSP et l’écriture. Le test injecte un débordement SoapySDR et vérifie une rupture sans inventer un nombre de paires perdues.
- **Centre de B.** Le fond est voisin de −81 dBFS/Hz et le tracé atteint le bord à environ −95 dBFS/Hz. L’atténuation visible est d’au moins 14 dB. La protection de la cible interdit le retrait de moyenne dans DeepSpaceDSP à cet accord. Une réjection du zéro en amont reste à vérifier par déplacement de A seul, en conservant B en RF.

### Contrôles indépendants

Dans l’[enregistrement antérieur à 200 MHz](gui/comparaison137.json), les fenêtres de 1 ms sur la totalité des 2,68632 s révèlent 28 baisses de plus de 2 dB espacées de 96 ms, sans paire nulle. L’[analyseur intégré](gui/sante200.png) en retrouve 21 sur les deux dernières secondes. Cette session utilise une autre bande analogique et l’AGC. Les chiffres caractérisent uniquement cette session.

Sur ces mêmes IQ à 200 MHz, les cinq FFT de 0,5 s de B (décimation 1 000, décalage nul) ont été comparées à cinq FFT de 1 000 000 de points dans A, fenêtres de Hann alignées en tenant compte du retard du filtre. La différence est inférieure à 0,00016 dB entre −700 et +700 Hz, et à 0,000005 dB au zéro. Le contrôle écarte un creux systématique de ce filtre dans ces conditions.

Deux essais synthétiques de 30 s à 2 Méch/s, sans écriture de session, ont reçu chacun les 60 millions de paires attendues. Le [profil G10](gui/charge_post_correctif.json) utilise les FFT de la recette initiale. Le [profil de la capture](gui/charge137.json) utilise A à 1 kHz de RBW, B à 2 Hz, un écart nul et un gain déclaré de 30 dB. Le second contrôle affiche les 30 000 FFT A par lots et 59 FFT B complètes après le transitoire du filtre, sans saturation des files. Pour le reproduire, exécuter `python -B tools/check_gui_load.py --repo . --rx137 --out .local/refonte/controle-137.json` avec un nouveau nom de fichier. La simulation ne modélise ni les pertes USB ni une éventuelle correction interne du récepteur.

## Vérifier le problème d’accord signalé

L’ancien profil rétablissait une loi fixe à +122 055,02273694731 Hz avec D = 31 sur un générateur à 20 kéch/s. La limite de Nyquist vaut 10 kHz par côté, avant la marge du filtre. La branche B était donc suspendue, et le conseil de recentrage supposait un récepteur pilotable. A était en lecture seule en simulation.

1. Relancer **Simulation.cmd** avec cet ancien réglage. Vérifier le passage automatique à 2 Méch/s, la présence du pic au zéro de B et le compteur de FFT. Le [contrôle Windows](gui/windows.png) a utilisé un profil reproduit dans un dossier de test.
2. Pour un point de départ indépendant du profil, choisir **Observation → Simulation large bande · 2 Méch/s**. Cette commande place la porteuse à exactement +122 055,02 Hz. Avec l’OL de démonstration de 8,3 GHz, A affiche 8 400 000 000 Hz et B affiche 8 400 122 055,02 Hz.
3. Monter A d’un cran de 10 kHz. Avec **Garder B en RF**, la FI devient 100 010 000 Hz, le décalage tombe à +112 055,02 Hz et le cadran B garde sa RF. Monter ensuite B de 1 Hz et vérifier 8 400 122 056,02 Hz après un rafraîchissement. Seul le mélangeur numérique bouge.
4. **Observation → Simulation** remet le générateur à 20 kéch/s et sa pente pédagogique. Un déplacement B trop grand mais compatible avec la large bande propose de changer de simulation. Le changement exige une validation. Si un déplacement A écarte la cible de la bande, le poste recentre directement B au premier échantillon de la nouvelle FI et conserve la pente. La porteuse de test peut alors sortir du champ.

Le centre simulé, le centre effectivement relu sur une doublure SoapySDR et la FI d’une archive sont trois cas distincts. A reste en lecture seule sur SDRBridge, fichier et relecture. Le générateur local ne contacte aucun pilote. Aucun réglage d’OL saisi ne pilote une PLL.

## Recette fonctionnelle

| Cas | Contrôle effectué | Observation |
|---|---|---|
| G01 | Cadran par décade, clic, clavier, molette fractionnaire, reprise de saisie, pas et plages | 200 000 000 → 200 010 000 Hz, emprunt et retenue, saisie 200,125 MHz, pas de 10 GHz sur 8 400 000 120 Hz, télémétrie silencieuse |
| G02 | Doubles Python et DLL, capacités, AGC, gain par étage, options, refus, réponse tardive, commande en capture | Une commande finale après la rafale, accord effectif arrondi relu, transition datée au premier bloc retenu. Réouverture explicite pour débit et horloge |
| G03 | Démarrage, source et profils | Simulation sans connexion, commandes physiques refusées hors SoapySDR, capture protégée et relecture A/F/B |
| G04 | [2,68632 s synthétiques](gui/recepteur.png), 2 Méch/s et D = 31 | B à 200 122 055,02 Hz. Repère A à +128 kHz → B à +5 944,98 Hz. RBW 64,516129 Hz, ENBW 96,774194 Hz, T 15,5 ms. 173 fenêtres et 2,6815 s utiles. Le maximum discret est à +5 935,484 Hz dans B, au bin le plus proche |
| G05 | Sélections A, table, suivi Antrack simulé, gel, annulation et modification de A seule | Loi et cumul B conservés. Une transition par changement appliqué. À l’expiration, A continue et B indique l’indisponibilité du modèle |
| G06 | Simulation à +3 120 Hz et +2 Hz/s, puis [atelier Voyager](gui/voyager.png) sur copie | À 60 s, q = +3 240 Hz et maximum à 0 Hz dans B. Sur 137 fenêtres Voyager, maximum dans ±25 Hz à 0 Hz avec table, −17,39501953125 Hz en fixe, 0 Hz au retour. Rapport puissance au zéro sur fond 5,067 → 0,938 → 5,067. Changer la FFT de A seule conserve la table et le produit B |
| G07 | Trois sinusoïdes d’amplitude et de fréquence différentes, FFT Hann périodique calculée séparément avec NumPy | Concordance de la dernière FFT et de la moyenne linéaire avec leurs références respectives, durées 0,5 s et 1,5 s. Réouverture du NPZ, vue figée, refus sans A, capture PNG disponible. Relecture d’un cumul précédent vérifiée sur les IQ du tampon |
| G08 | [Six parcours](gui/g08.json), origines, plages, témoins, trous, SIGPROC, démonstrations | Calculs synthétiques et limites de qualification détaillés plus bas |
| G09 | Géométrie, navigation clavier, focus, détachement A/B, empilement, profils et restauration | Quatre tracés visibles à [1 390 × 840](gui/recepteur.png), [1 920 × 1 080](gui/recepteur-1920.png) et aux trois échelles compactes. [Contraste de la fenêtre Affichage](gui/affichage.png) |
| G10 | Comparaison du poste complet sur 30 s, 2 Méch/s | Débit de rendu, p95 et ressources ci-dessous |
| G11 | Grilles FFT A et B indépendantes, centièmes, clavier, crans rapides, annulation, gel, recouvrement | À 2 Méch/s, A Hann 2 000 → 4 000 points donne RBW 1 000 → 500 Hz, ENBW 1 500 → 750 Hz et T 1 → 2 ms. B à 2 kéch/s sur 2 000 points donne 1 Hz, ENBW 1,5 Hz et T 1 s. Avec remplissage ×4 et recouvrement 50 %, grille 0,25 Hz et pas 0,5 s |
| G12 | Ancre IQ, délai FIR, agrégation, ralentissement, pause, heure répétée et minuit | Le 27 décembre 2026, [16:11:37 UTC](gui/station-utc.png) donne [17:11:37 à Paris](gui/station-locale.png). Masquage [de A](gui/heure-a-masquee.png) et [de B](gui/heure-b-masquee.png) indépendant. Sans UTC, relatif ou heure PC indicative en direct |
| G13 | Accord numérique, suivi, biais et retour, arrondi du pilote, sortie de bande | Cran B de +1 Hz sans commande SDR. Déplacement A de +10 kHz à RF B constante. Injection haute à 8 500 MHz, FI 100 MHz, correction amont +30 Hz, q = −150 puis −151 Hz pour monter B de 1 Hz |
| G14 | [Éditeur de chaîne](gui/chaine.png), station, inversion, permutation, profils, export puis relecture | FI 1,3 GHz + OL 7,1 GHz → RF A 8,4 GHz et RF B 8 400 003 240 Hz avec q = +3 240 Hz. La demande 8 400 125 000 Hz donne une seule consigne FI 1 300 125 000 Hz. Correction PLL +12,34 Hz à FI inchangée → 8 400 000 012,34 Hz. OL haut de 9,7 GHz vérifié aussi |

### Mesures et portée des résultats

Les [données de recette](gui/console-100.json) comprennent la sélection, la grille et les valeurs Voyager. Les rapports de puissance sont descriptifs. Le dossier Voyager-exercice local déclare des données générées. Aucune nouvelle observation de Voyager 1, relecture ATA réelle ou acquisition physique du récepteur n’est revendiquée ici. La [marche historique à 200 MHz](../../proof/diagnostic_8c.json) concerne un autre essai.

| Parcours sur données de test | Résultat et provenance |
|---|---|
| [Exploration](gui/exploration.png) | Maximum à +3 160 Hz sur les dernières 8 s de A |
| [Sonde ou balise](gui/sonde.png) | Résidu 0 Hz, pente 0 Hz/s, 9,5 s utiles et 19 FFT de confirmation. [Témoins](gui/sonde-temoins.png), [fiche](gui/sonde-fiche.png). Le score local ne qualifie aucun seuil global |
| [Continuum](gui/continuum.png) | Rapport 1,260846 et excès 26,0846 % sur signal injecté |
| [Raie H I](gui/hi.png) | Largeur mesurée 746,295 Hz sur les plages ON et OFF synthétiques |
| [Écho EME](gui/echo.png) | Largeur 123,438 Hz. Retard indisponible sur cet exemple |
| [Pulsar connu](gui/pulsar.png) | 125 tours en phase relative. [Canaux](gui/pulsar-canaux.png). Aucune validation absolue sans UTC qualifiée |

### Tailles, lancement et réactivité

Les échelles sont testées sous Windows avec Qt hors écran. Le rapport donne les pixels logiques et la taille physique du PNG après arrondi de Qt. La géométrie des contrôles et les quatre vues ont aussi été testées avec la barre de relecture et le bandeau de confirmation ouverts. La perte d’écran est simulée. Aucun écran physique n’a été débranché.

| Échelle Qt | Fenêtre logique | Capture physique |
|---|---|---|
| 100 % | 1 366 × 768 | [1 366 × 768](gui/compact-100.png) |
| 125 % | 1 093 × 614 | [1 366 × 768](gui/compact-125.png) |
| 150 % | 911 × 512 | [1 367 × 768](gui/compact-150.png) |

Le [lancement natif](gui/lancement.txt) avec `main.py --simulation` a été effectué sans plate-forme hors écran, dans une copie isolée avec arrêt programmé. Le relevé suivant utilise la fenêtre complète à 1 390 × 840, le mode léger, 90 lignes, des blocs de 65 536 paires, D = 1 000 et une FFT B de 2 s. Les 30 commandes de palette sont chronométrées de l’émission hors du fil Qt au retour après peinture. Ce délai ne mesure pas celui d’une commande matérielle.

| Mesure sur 30 s | [Avant](gui/gui_avant.json) | [Après](gui/gui_final.json) |
|---|---:|---:|
| Paires IQ acceptées | 60 000 000 | 60 000 000 |
| Pertes IQ et DSP | 0 | 0 |
| Nouveaux tracés A/s sur le test entier | 9,10 | 9,97 |
| Cadence A entre premier et dernier tracé | 9,14 Hz | 10,00 Hz |
| Latence visuelle p95 | 11,12 ms | 10,30 ms |
| Pic mémoire RSS | 217,34 Mio | 225,53 Mio |
| Pic de file IQ | 0,5 Mio | 0,5 Mio |
| Retard DSP maximal échantillonné | 16 ms | 16 ms |

Les empreintes SHA-256 des entrées CS16 concordent. Les 14 nouveaux tracés B observés dans la fenêtre de mesure reflètent la durée FFT de 2 s. Cette comparaison de l’interface complète n’enregistre pas sur disque.

Le banc séparé `python -m tools.endurance` a été exécuté en mode court, 30 s, dans chacune des deux copies. Les fichiers de contrôle [avant](gui/charge_base.json) et [après](gui/charge_after.json) donnent 60 000 000 paires A et 59 931 paires B relues et vérifiées, sans perte, à 9,974 rafraîchissements/s. Les transitoires du décimateur expliquent le nombre utile de paires B. Le délai des interactions est mesuré sur le banc précédent avec le compteur haute résolution. La marge disque sur huit heures et l’endurance complète restent à qualifier. Un bloc transitoire est écarté après un réglage matériel effectif sur les doublures. Le délai de stabilisation, l’exactitude RF et le comportement de la PLL doivent encore être mesurés sur station.

## Reproduction et traçabilité

Le [prévol](gui/preflight-final.json) vérifie les politiques et les registres du projet, qui restent inchangés. La référence de travail pour la comparaison est le commit de départ indiqué en tête. L’interpréteur est celui du projet sous Windows 64 bits, Python 3.12.8, PyQt5 5.15.11. Les tests qui régénèrent des preuves ont tourné dans des copies de travail isolées. Les profils et sessions de l’opérateur sont restés à leur emplacement d’origine.

- Le poste et les commandes se trouvent dans `gui.py`, `console.py`, `dial.py`, `tuning_ui.py`, `station.py` et `simulator.py`. Les modules `views.py`, `appearance.py`, `axes.py`, `rbw.py` et `clocks.py` portent la présentation.
- Les commandes de réception sont dans `radio.py`, `radio_ui.py`, `adapters.py`, `live.py`, `sources_ui.py` et `soapy_native.py`. Les lois, les frontières de traitement et les données de mesure passent par `model.py`, `aim.py`, `candidate.py`, `tracking.py`, `dsp.py`, `pipeline.py` et `results.py`.
- Les parcours et leurs sorties passent par `modes.py`, `mode_analysis.py`, `mode_views.py`, `dialogs.py`, `research_ui.py` et `astro_ui.py`. Les essais sont dans `tests/rx`. Le README, le parcours A/B, les vues et le guide ont été actualisés.
- Les générateurs `tools/check_console.py` et `tools/check_modes_gui.py` produisent les captures en environnement temporaire. Le premier accepte `--scale 1.25`, `--scale 1.5` ou `--voyager sessions/Voyager-exercice` pour rejouer une copie de l’exercice synthétique. `tools/check_gui_load.py` prend `--repo` et un nouveau fichier `--out .local/refonte/mesure.json`.

| Suite avec l’interpréteur du projet | Résultat |
|---|---|
| [Avant refonte](gui/baseline.txt) | 300 réussites |
| [RX](gui/rx.txt) | 207 réussites |
| [DSN](gui/dsn.txt) | 77 réussites |
| [ASTRO](gui/astro.txt) | 72 réussites |
| [Parcours transversal](gui/test_pass.py.txt) | 5 réussites |
| [Suite complète de la refonte](gui/all.txt) | 361 réussites en 125,36 s |
| [Suite complète après correctif SoapySDR](gui/all_137.txt) | 376 réussites en 139,76 s |
| [Suite complète après recentrage et stabilisation des axes](gui/all_cadrans.txt) | 384 réussites en 150,18 s |

Huit essais supplémentaires couvrent l’accord effectif à la limite de bande, les fréquences exactes et arrondies, les deux tailles du bandeau et les graduations des deux vues. Les cinq essais de géométrie repassent à 125 % et à 150 % sous Qt hors écran. La relecture de la session A à 200 MHz conserve aussi les quatre rectangles de tracé et les commandes de lecture pendant la demande de changement de FFT de B et après annulation.

Les quatre groupes font partie des 361 tests de la refonte. Les 300 tests de départ ont été conservés. Le correctif ajoute 15 tests sur le chargement de Qt, le diagnostic des IQ, la représentation des lacunes et le pilotage à 137 MHz. Une première exécution a fait ressortir un délai de fermeture du simulateur. La fenêtre attend désormais la fin des trois fils de travail avant de se fermer, tout en laissant la boucle Qt traiter les événements.
