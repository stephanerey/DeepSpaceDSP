# Premier parcours dans DeepSpaceDSP

Utiliser la [procédure Windows](../../README.md) et lancer `Simulation.cmd`. La fenêtre démarre sur des IQ synthétiques, sans ouvrir de pilote ni de socket. Les dossiers de travail sont `sessions` et `.local` à la racine du clone. Le démarrage suivant restaure les réglages. Choisir **Observation → Simulation** pour revenir au profil DSP de démonstration.

## Suivre un signal

1. A reçoit 20 000 paires par seconde en temps relatif. Au premier lancement, 24 secondes de données sont calculées d’avance. La porteuse part de +3 120 Hz et dérive de +2 Hz/s. B suit la loi, filtre et décime par 10. Chercher le trait de B à zéro. Les niveaux sont relatifs. Le ciel synthétique utilise un OL à 8 300 MHz et un centre SDR à 100 MHz.
2. Laisser **Inspecter** pour observer sans toucher à l’accord. Pour déplacer la bande, choisir **Ajuster B**, agir sur le centre ou les bords dans A, puis vérifier l’aperçu et appliquer. Dans **Détails DSP**, comparer une pente nulle à +2 Hz/s avec la même origine. Une nouvelle loi démarre un nouveau cumul. Les commandes **Figer** et **Vue** de chaque panneau ne touchent qu’au rendu. **Cumul B** affiche la moyenne des puissances au-dessus de l’historique par intervalle. Régler la vitesse du waterfall indépendamment de la résolution.
3. Dans le waterfall B, cliquer ou glisser en diagonale. Le marqueur dans A remonte à la fréquence du milieu de l’intervalle. La barre du bas affiche RF, temps et résidu. La sélection IQ tient compte du support du filtre. Deux points définissent une pente de départ. Le menu **Sessions** propose la pente, les extraits WAV et SigMF, la boucle et le saut temporel. Les annotations restent disponibles dans le journal. Une lacune, un tampon expiré ou l’absence de la voie A empêche la récupération d’IQ originaux.
4. **Enregistrer** puis conserver **A** et **B** cochés. Pour comparer le suivi à une extraction fixe, cocher aussi **F**. Activer les spectres pour conserver chaque intervalle et ses mesures, puis vérifier l’autonomie calculée. Attendre au moins 10 secondes pour disposer de plusieurs fenêtres. **Clore la capture** puis **Sessions → Dernière capture**. Le lecteur accepte différentes vitesses. Le menu **Outils → Affichage** ramène sur un écran les deux panneaux détachés. La fermeture attend la finalisation des files.
5. Ouvrir `session.json` avec **Ouvrir**. Sélectionner une série de lignes B et **Rejouer**. **Exporter** reprend le produit affiché. La flèche propose séparément la dernière FFT B et le cumul scientifique avec leurs paramètres, indices et fichiers CSV, JSON, NPZ et PNG. Une moyenne visuelle se conserve en PNG. L’export en direct crée une session dérivée avec les IQ A utiles. Dans une session locale close, chaque publication ajoute une analyse. Les ouvertures d’un fichier externe seul ne modifient pas l’original.

### Examiner les données conservées

- Dans **Relecture → Choisir la voie enregistrée**, ouvrir A pour refaire le traitement, F pour voir la porteuse dériver dans le canal filtré ou B pour revoir les IQ corrigés. Un changement de loi ne peut récupérer les fréquences éliminées en décimation. **Relire un spectre enregistré** contrôle l’empreinte des puissances avant affichage. **Consulter un journal sans les IQ** conserve l’accès aux annotations et aux résultats après suppression du signal.
- Dans les réglages de la vue B, choisir le repère RF ou le résidu. Sans date qualifiée, le temps reste relatif. **Sources → Horloge, phase et références** sépare la date IQ des états de référence de station. **Sources → Suivi Antrack et marge RF** sert au suivi renouvelé, qui attend deux dates valides sans prolonger une loi expirée.
- À 2 Méch/s, le profil testé se trouve sous **Affichage → Débit soutenu**. Il garde 90 lignes et enlève le remplissage des tracés. Le rendement sur 30 s est détaillé dans le [rapport](RECETTE.md). Pour reproduire cet essai depuis le projet, utiliser la commande `.\.venv\Scripts\python.exe -m tools.endurance` sans argument.

## Rechercher sans verrouillage

- **Analyses → Simulation DSN · deux heures** présente les quatre réductions et leurs courbes de convergence. Les tableaux viennent de `python -m deepspace.reference`. Aucun maximum instantané n’intervient dans la sélection.
- **Recherche** utilise une sélection continue ou les dernières secondes. Utiliser une FFT B paire, sans recouvrement ni remplissage de zéros. Garder la seconde moitié pour contrôler le couple obtenu sur la première. Les témoins utilisent les mêmes IQ de sélection avec extraction fixe et pente témoin. Les poids des tronçons modifient les trois spectres comparés. La carte porte sur la grille sans poids. Les IQ et la grille sont conservés dans le dossier du résultat. La carte exploratoire ne reçoit aucun seuil de la campagne AC07.
- Après réouverture de la session, **Analyses → Revoir une fiche liée** retrouve la carte, les témoins, le maximum par fenêtre, les courbes et le bouton de retour aux deux vues. **Résultats → Journal et mesures** affiche les événements et les résultats enregistrés.
- **Analyses → Intégrer ou reprendre la session** traite une session A close, homogène, placée dans `sessions`. Les contributions sont enregistrées par minute. La valeur `{}` conserve toutes les minutes et `{"1": 0}` exclut la deuxième. Relancer avec le même profil réutilise les états intègres et crée un nouveau résultat. Un changement de profil produit une autre série de points de reprise. Les calculs sur des segments RF différents doivent être séparés.
- Le seuil de 5,401098 concerne exclusivement les 330 hypothèses du chapitre 22. L’excès au point zéro de la simulation de deux heures n’a pas de signification globale étalonnée pour une recherche libre. Ni le bruit commun de l’injection ni un rejeu du même extrait ne constituent un témoin indépendant en station.

### Joindre des témoins indépendants

Dans **Recherche**, **Parcourir** permet de choisir le fichier de session d’un autre pointage OFF. Sa première plage A continue doit couvrir la durée de sélection ON dans les mêmes conditions d’acquisition. Laisser cochée la réservation de la deuxième moitié. Les onglets **Témoins**, **ON − OFF**, **RF et FI** et **Chronologie** aident à examiner une ambiguïté. Ouvrir la fiche pour contrôler les avertissements de provenance et les paramètres des fenêtres.

Pour simuler la récupération sur une copie de travail, ouvrir une capture close puis **Analyses → Injection et récupération sur copie**. Choisir le [plan D13](AC07.md) préparé pour cette session. Un dossier séparé dans sessions reçoit le seuil figé, les essais, le rapport et les courbes. Une déclaration de ciel froid suppose une provenance vérifiable.

## Références de mise en œuvre

Consulter [les vues](VUES.md), [le stockage](STOCKAGE.md), [les entrées et leurs versions](SOURCES.md), [l’intégration](INTEGRATION.md), [la recherche](RECHERCHE.md) et [la campagne AC07](AC07.md). La version exacte de l’environnement figure dans [requirements.txt](../../requirements.txt).

## Mesurer sur la voie large

Dans **Mesures**, ouvrir les trois simulations pour examiner les [transits](CONTINUUM.md), la [raie H I et les échos](SPECTRO.md) ou le [pulsar connu](PULSAR.md). Les vues de simulation sont indépendantes de la source active.

Pour traiter un extrait, sélectionner son intervalle dans le waterfall. Les outils récupèrent les IQ d’entrée de A. **Puissance A** permet de déplacer trois zones sur les plateaux ON, OFF et ON puis de publier la mesure. L’onglet de stabilité présente dispersion et écart-type d’Allan. **Ajuster des transits CSV** attend une ligne d’entêtes, puis par ligne l’angle croissant en degrés et une puissance linéaire par passage, avec virgule comme séparateur et point décimal.

Pour H I, mémoriser le plateau OFF, sélectionner le plateau ON distinct avec le même gain et le même accord puis choisir la demi-largeur de raie. Pour les pulsars, fournir une période apparente au site et une dispersion adaptées aux données. Les valeurs proposées initialement correspondent à l’injection pédagogique et ne constituent pas une éphéméride.

### Replier une série de puissances

1. Dans **Mesures**, utiliser la sélection IQ large bande de A ou un fichier SIGPROC. Pour conserver des puissances issues de A, utiliser **Exporter la sélection A en SIGPROC**. Garder ensemble les deux fichiers de puissances et de poids. Le produit filtré F ne remplace jamais la bande d’origine.
2. Pour une phase relative, indiquer la période apparente et la dispersion. Pour une prédiction au site, ouvrir **Catalogue**, choisir une [éphéméride](EPHEMERIDES.md) et indiquer le site réel de la capture. Confirmer le MJD uniquement si l’origine UTC du fichier externe est établie. Le modèle d’exemple est limité aux simulations.
3. Les masques de canaux et de lignes sont des listes JSON. Sur 256 canaux, [73] écarte le canal d’indice 73. Pour supprimer une seconde à 1 ms par ligne à partir de la ligne 1200, saisir [[1200,2200]]. La fin de l’intervalle est exclue.
4. En phase relative, un pas d’affinage positif définit cinq périodes. Seule la première moitié sert au choix. La seconde fournit un contrôle à période figée. Examiner les deux moitiés, les sous-bandes, les masques, la période témoin et la résolution temporelle. Le bouton d’enregistrement crée un nouveau dossier avec le profil NPZ, les paramètres JSON et une capture de l’onglet affiché.

### Examiner un écho

Dans **Mesures → Importer un journal Echo**, choisir les lignes de cycles WSJT-X et déclarer la date UTC. Sélectionner la plage IQ de A qui correspond au cycle avant de les associer. Consulter [la procédure Echo](SPECTRO.md) pour les unités et les références. Un décalage temporel de journal ne suffit pas pour conclure à un temps de propagation.
