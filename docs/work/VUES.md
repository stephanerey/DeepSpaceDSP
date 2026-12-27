# Vues A et B · Contrôle RX

Les deux vues consomment les FFT d’intervalle du moteur. La vue A utilise les IQ d’entrée et la vue B le canal extrait. Les courbes et le waterfall partagent leur zoom horizontal. Les bornes de chaque ligne restent en secondes relatives et en indices IQ absolus. La colonne en bas indique si le waterfall affiche une moyenne ou un maximum. Les pics et les couleurs ne constituent pas une décision de détection.

## Utilisation

- Dans A, la zone bleue délimite la sous-bande. Activer **Ajuster B**, puis glisser le centre ou un bord pour la déplacer ou la redimensionner. Le pointillé vertical repère le zéro IQ. La ligne ambre indique la prédiction, avec une enveloppe si le programme lui fournit une incertitude non nulle. À faible zoom, le repère peut recouvrir un pic étroit. Utiliser la molette puis **Cadrer** pour revenir à la vue initiale.
- Pour retenir un repère dans le waterfall, utiliser **Maj + clic** dans A ou un **clic simple** dans B. Deux repères ou un glissement donnent Δf et Δt entre les milieux des lignes et leur pente. Le survol du bandeau de mesure indique la puissance de la dernière FFT dans la bande entre les deux repères, par bins entiers, et la densité moyenne brute des bandes adjacentes. Ce fond rapide peut contenir des parasites. La mesure d’une ancienne fenêtre demande de rejouer ses IQ.
- Sur le spectre ou le waterfall, **cliquer dans A** ou **double-cliquer dans B** pour [accorder le récepteur virtuel](GUIDE_TEST.md#accorder-b-directement-sur-un-signal). Le centre matériel et la largeur du canal restent fixes.
- Une sélection glissée transmet les fréquences dans l’ordre du temps, le début de la première ligne et la fin de la dernière. Le programme peut ainsi remonter de B à A. Les lignes hachurées signalent une rupture ou des FFT indisponibles pour le rendu. Le journal de la chronologie distingue la perte IQ du retard de la vue. Une sélection ne peut traverser une ligne hachurée. La hauteur d’une telle ligne est symbolique.
- **Vue → Épingler la dernière FFT** épingle la dernière FFT. **Écart (dB)** calcule le rapport de puissances avec cette référence. **Vue → Effacer la trace** efface les traces mémorisées, les marqueurs et la comparaison. Les modes minimum, maximum, moyenne, décroissance et persistance traitent les FFT reçues par la vue. Ils restent indépendants du cumul scientifique.
- **Figer** suspend le rendu du couple spectre et waterfall. Les nouvelles lignes restent dans une mémoire bornée. Un second clic rétablit le direct. Les réglages visuels ne modifient pas les IQ ou le calcul. Un changement de durée ou d’agrégation repart avec un historique vide pour éviter de juxtaposer des méthodes différentes.
- **Réglages** donne accès à l’épaisseur, la couleur, le remplissage, la grille, l’échelle, la ligne de base et au seuil visuel. L’onglet **Waterfall** permet de choisir la durée par ligne, le nombre de lignes, l’agrégation, la palette, les niveaux et le contraste. Le dégradé est éditable. Le graphique résume l’histogramme au moment de l’ouverture. Une durée nulle signifie une ligne par FFT.
- La classe de vue B propose 60 s par ligne. La démonstration courte de la fenêtre principale utilise une ligne par FFT. Au-delà de 2 048 bins par ligne ou 16 384 bins par trace visuelle, le rendu retient les maxima par groupe de bins. Les calculs de bande utilisent la dernière PSD complète. Utiliser les données numériques pour une analyse fine.

## Graduations et bureau · complément RX

**Réglages** puis **Spectre** permet de choisir **Axe RF ciel reconstituée** sur A ou B. La graduation native reste en Hz IQ dans A et en Hz résiduels dans B. En mode RF, les chiffres en MHz suivent la chaîne de conversion, son signe, la translation amont et le centre d’entrée mémorisé par la FFT. Une inversion spectrale retourne les deux graphiques pour que la RF croisse vers la droite. Sans centre connu, le bandeau signale **RF inconnue** et garde la graduation native.

La RF du spectre et du cumul se lit à la date centrale de la dernière FFT affichée. Dans le waterfall B, chaque ligne se réfère au milieu de son propre intervalle. Sa position s’obtient en ajoutant au résidu la différence entre les translations à ces deux dates. Le déplacement fractionnaire interpole uniquement la puissance linéaire de la copie d’affichage. Les bords sans données restent vides et ne sont pas sélectionnables. Le clic transmet au poste le résidu d’origine et les bornes temporelles de la ligne. Les deux marqueurs indiquent leur écart RF dans ce mode. La courbe de cumul continue d’intégrer dans le repère corrigé. Une ligne agrégée ne restitue pas les variations internes d’une minute. Pour suivre un changement rapide, choisir une ligne par FFT.

**Réglages** puis **Waterfall** permet d’activer **Axe UTC si horloge qualifiée**. La date de la dernière ligne est au-dessus du graphe, les graduations indiquent l’heure au milieu de chaque ligne. Survoler une ligne puis consulter l’infobulle du bandeau inférieur pour ses deux dates complètes, le segment et l’incertitude si disponible. Un horodatage de fichier, une horloge hôte ou un temps Unix non qualifié restent relatifs avec la mention **UTC non qualifiée**. Le calcul exige le domaine `utc_qualified`, une date avec fuseau et un indice d’ancrage entier. L’écart d’indices se calcule avant le passage au flottant, en tenant compte de la décimation.

Une rupture de segment, de continuité ou d’horloge ferme l’agrégation en cours et laisse une hachure datée. Le survol indique la reprise et la dernière fin connue si l’intervalle manquant est mesurable. Un changement d’accord ou de grille et un redémarrage du compteur ou de l’époque ouvrent un historique neuf avec séparateur. Les lignes d’une ancienne époque ne peuvent plus être confondues avec les nouveaux indices. Un ajout de point au suivi continu de la même cible conserve l’historique. Une agrégation se termine lorsque la table de suivi ne couvre plus le début de la ligne.

Les préférences d’axes et la géométrie des écrans accompagnent le profil d’affichage. Le [contrôle du bureau](../../deepspace/displays.py) rappelle les deux vues si un écran a disparu depuis la sauvegarde, si une fenêtre est inaccessible ou si Qt signale le retrait d’un écran en cours d’utilisation. Le poste privilégie l’empilement sur un bureau étroit d’au moins 700 pixels de haut. Les commandes de rapatriement et d’empilement restent disponibles dans **Affichage**.

### Contrôle complémentaire hors écran

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m pytest -q tests/rx/test_axes.py tests/rx/test_views.py
```

[Douze cas complémentaires](../../tests/rx/test_axes.py) et [trois contrôles initiaux](../../tests/rx/test_views.py) réussis en 2,14 s avec Segoe UI. Les [coordonnées de chaque fenêtre](../../deepspace/axes.py) sont vérifiées avec des indices au-delà de 2⁵³, une date franchissant minuit, un décalage d’ancrage de 50 ms, un mélangeur inverseur et une correction amont de 40 Hz. La sélection sous dérive retrouve le même bin résiduel. Les tests couvrent aussi la perte de données, la révision d’horloge, l’époque réinitialisée pendant un gel, les dates invalides et une table de suivi évolutive.

Le bureau simulé comprend deux surfaces de 1 440 × 860. Les deux docks Qt flottants sont sauvegardés puis fermés. Une autre fenêtre rappelle cette disposition sur une seule surface. Le test vérifie les profils, les états affichés, les fenêtres visibles sans recouvrement, le thème Fusion et l’icône. Il simule également le retrait à chaud d’une surface placée à gauche du principal. Les captures temporaires du test ont été examinées avec la police chargée. La réception du signal de retrait par le pilote Windows et le débranchement physique restent à contrôler sur station.

## Preuves et limites du contrôle initial

Le contrôle local porte sur les widgets PyQt5 et PyQtGraph de [views.py](../../deepspace/views.py) et [appearance.py](../../deepspace/appearance.py). Interfaces examinées avant intégration dans le rendu, [model.py](../../deepspace/model.py) et [dsp.py](../../deepspace/dsp.py). Les commandes suivantes s’exécutent à la racine du clone.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/rx/test_views.py
.\.venv\Scripts\python.exe -m tools.check_views
```

[Tests](../../tests/rx/test_views.py) · Trois tests réussis en 1,07 s hors écran. Ils contrôlent notamment le renvoi aux indices au-delà de 2⁵³, la sélection signée, le gel identique pixel par pixel, les ruptures, la séparation entre cumul et waterfall, les traces, les profils et le retour de deux fenêtres détachées sur un écran virtuel. Lors du développement, le premier regroupement de corrections a placé la couleur de fond après la création du composant PyQtGraph 0.13.7. Le second a stabilisé la largeur du bouton de gel et synchronisé les axes indépendamment du redimensionnement du dock. Aucune tolérance modifiée.

[Capture isolée](../../proof/vues.png) · [Mesures et configuration](../../proof/vues.json) · [Scénario](../../tools/check_views.py). Sur Windows 11, Python 3.12.8 64 bits, Qt 5.15.2 hors écran et PyQtGraph 0.13.7, une injection de 24 s à 20 kéch/s contient une raie dérivante à +3 120 Hz et +2 Hz/s, un parasite fixe à −3 970 Hz et un trou de 100 ms à 8 s. Le test vérifie l’absence de ligne disponible dans le trou et le maximum corrigé à 0 Hz. Les hachures apparaissent sur les deux vues. La graine, l’empreinte des IQ et les 100 durées figurent dans le JSON.

L’alternance de palettes dans les deux vues avec traitement des événements Qt et capture synchrone a pris **97,72 ms au 95ᵉ centile** sur 100 commandes. La mémoire résidente finale de ce processus était de **142,96 Mio**. Ce test des widgets isolés s’exécute après génération de l’extrait, sans acquisition simultanée. Il ne valide ni le profil de station à 2 Méch/s, ni l’endurance, ni le débranchement physique d’un second moniteur. Les tests de capture, d’export et de lecture des IQ relèvent des contrôles d’intégration de la fenêtre principale.
