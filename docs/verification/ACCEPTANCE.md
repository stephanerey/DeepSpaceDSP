# DeepSpaceDSP · Protocole de recette 1.0

**26 décembre 2026 · Essais produit non exécutés.** Extrait du [PRD, chapitres 21 à 24](../product/PRD.md). Utiliser la [matrice fonctionnelle](MATRICE.csv), les [exemples locaux](../examples/LECTURE.md) et les références numériques [DSN](REFERENCE_DSN.json) et [AC07](REFERENCE_AC07.json).

Une ligne de rapport par critère et par environnement. Indiquer le cas, la version, les entrées, la commande, la valeur attendue, la valeur observée, la tolérance, le statut, l’écart et le chemin de la preuve. La simulation indépendante du chapitre 10 ne clôture aucun cas produit.

## 21. Recette RX · intégrité et relecture

**Règle commune.** Pour chaque cas, consigner version, machine, profil, entrées et empreintes, graine éventuelle, oracle indépendant, commande, résultat mesuré, tolérance et statut. Les seuils de la v1.0 sont des critères de conception à éprouver, sans revendication d’essai produit déjà exécuté.

### AC01 · Indépendance du découpage

Produire exactement les mêmes IQ en un fichier et en 100 parties, dont des coupures à l’intérieur des filtres, fenêtres et cycles de décimation. Varier aussi la taille des blocs de transport. Inclure le chemin 2 Méch/s vers 2 kéch/s sur un extrait borné et contrôler la pleine durée sur la voie étroite.

Exiger mêmes indices utiles, nombre de fenêtres, axes et dates. Pour une référence non nulle, `norme₂(PSD_test − PSD_ref) / norme₂(PSD_ref) ≤ 10⁻⁶`. Tester le silence séparément, sans valeur non finie dans les puissances linéaires. Vérifier la phase sur une porteuse connue, les transitoires, l’ondulation et le rejet du profil du chapitre 06.

### AC02 · Pertes et changement d’époque

Injecter des blocs de 1 000 IQ identifiés par leurs premiers indices, dans l’ordre 0, 2 000, 1 000, 1 000, 4 000. Le premier retard est dans la fenêtre de réordonnancement. Laisser expirer le délai avant de livrer 3 000. Attendre 4 000 points admis, un doublon de 1 000, un trou [3 000, 4 000[ et un bloc tardif rejeté. Aucun double comptage ni fenêtre traversant le trou.

Rejouer avec redémarrage, index réutilisé, perte de longueur inconnue, changement de taux, retune puis gain. Vérifier les ruptures et la séparation des calibrations. Tester les deux formats UDP, les longueurs invalides et le cas passif sans identité de serveur.

### AC03 · Fréquence et télémétrie

Croiser conversion directe et inversée avec deux pentes de signes contraires, puis avec translation amont connue. Dans le cas idéal, résidu et retour vers A à un demi-bin naturel près dans la vue concernée. La cible à zéro est conservée. Tester une heure relative non qualifiée, le changement de cible, le retard, la coupure Antrack, la fin de validité et la reprise avec un nouveau modèle. Conserver les IQ pendant la suspension et vérifier l’absence de commande RF au Bridge.

### AC04 · Interface et formats

Comparer acquisition avec GUI normale puis gelée, zoom et changement de palette. Mêmes données et mesures à la tolérance AC01. Vérifier simultanéité des vues, sélection inverse, réglages restaurés, lecture SigMF et WAV IQ, mode hors ligne, masques et export. Une modification de loi conserve deux résultats distincts.

## 22. Recette DSN · détection et témoins

### AC05 · Retrouver la porteuse sans verrouillage

Reproduire le chapitre 10 avec le suivi de pic désactivé. Rechercher une raie à 0 Hz et pente résiduelle nulle. Sur cette donnée déterministe, exiger un maximum à 0 Hz dans chaque moitié et sur l’ensemble corrigé. Comparer les quatre scores locaux de fin à la référence à ±0,05, avec les mêmes tirages et la même normalisation. Tester une porteuse décalée d’un demi-bin et documenter la fuite. Ajouter deux pistes qui se croisent puis disparaissent. Une ambiguïté doit être visible.

### AC06 · PSD, fenêtres et incertitude

Sur 1 000 fenêtres de bruit complexe unitaire de 4 000 points, vérifier rectangulaire, Hann et Blackman, recouvrements 0 et 50 %. Contrôler Parseval avec les poids effectifs à 10⁻⁶ relatif. Sur ce profil, viser une puissance moyenne intégrée à ±1 % de 1 et comparer ENBW et variance aux prédictions. Mesurer l’effet du recouvrement sur M_eff. Vérifier qu’augmenter K seul ne réduit pas l’ENBW.

### AC07 · Fausses alarmes globales

**Campagne initiale reproductible.** À 64 éch/s, FFT 128, tester 33 bins de −8 à +8 Hz par 0,5 Hz, cinq pentes résiduelles de −0,02 à +0,02 Hz/s par 0,01 Hz/s, sur les 16 puis les 32 premières fenêtres de 2 s. Prendre le bruit et le score du chapitre 10 avec N = 128. Compenser chaque pente en phase dès t = 0, sans masque. Conserver un seul maximum sur les 330 scores. Figer le seuil avant validation.

- Simuler 10 000 réalisations de calibration puis 10 000 de validation disjointes sous bruit seul. Objectif initial de 1 % par recherche complète. Calibrer sur le maximum à un quantile prudent, par exemple 99,5 %. Consigner les graines, le nombre de dépassements et l’intervalle de Wilson bilatéral à 95 %. Critère proposé, borne supérieure ≤ 1 %. En cas d’échec, conserver le constat et revalider sur des tirages neufs après correction.
- Pour r = −12, −8, −4 et 0 dB par bin, injecter 1 000 signaux indépendants par niveau, amplitude √(10^(r/10) / 128). Tirer uniformément un des 165 couples. Rapporter taux de dépassement et taux de dépassement avec couple exact, chacun avec son intervalle. Requalifier le seuil si la grille ou le bruit change.

**Calcul indépendant pour ce profil.** Le quantile 99,5 % des maxima vaut 5,4011. Sur 10 000 recherches de validation, 56 le dépassent, soit 0,56 % [0,43 % à 0,73 %]. À −8 dB, sur 1 000 injections courtes, 10 dépassent le seuil et une seule retrouve aussi le couple exact. La maîtrise des fausses alarmes ne garantit donc pas la sensibilité. Voir REFERENCE_AC07.json pour les graines, effectifs et intervalles. Ce seuil ne s’applique pas au cas de deux heures.

### AC08 · Reprise et exclusions

Interrompre à l’intérieur d’une fenêtre, restaurer le dernier état valide et rejouer les données nécessaires. Exiger les mêmes indices, poids et résultat à la tolérance AC01. Exclure une minute centrée sur des frontières de fenêtres non recouvrantes. Sur deux heures continues sans transitoires, attendre 7 140 s utiles et 3 570 fenêtres de 2 s. Une reprise incompatible crée une nouvelle analyse.

## 23. Recette ASTRO · mesures et pulsars

### AC09 · ON/OFF et calibration

Générer trois plateaux idéaux de puissance 1,02, 1,00 et 1,02 à gain fixe avec une phase de mouvement exclue. Attendre Y = 1,02 à 10⁻⁶ près et 2 % d’excès. Introduire une commutation de gain, un écrêtage et un changement de bande. Signaler les incompatibilités et ne pas afficher de niveau absolu sans étalonnage.

Avec des charges synthétiques à 300 K et 100 K et un récepteur à 100 K, vérifier Y = 2 puis T_rx = 100 K à ±0,01 K. Vérifier le refus d’une référence dégénérée. Comparer la stabilité d’un bruit stationnaire et celle d’un gain dérivant sur des durées identiques.

### AC10 · Transit et carte

Injecter trois passages d’une gaussienne de hauteur 0,02 sur un fond de 1 à pente connue, centre +0,20° et largeur à mi-hauteur 1°. Échantillonner de −3° à +3° par 0,01°. Contaminer une plage connue d’un passage et conserver le masque. Vérifier séparément la détection et l’application des exclusions.

Sur le cas idéal masqué, tolérances de départ ±0,01° au centre, ±2 % sur hauteur et largeur. Répéter avec bruit, documenter l’incertitude et les résidus. Comparer les deux passages propres au cumul. Contrôler sur une carte que la cellule sans donnée reste vide et que la chronologie de pointage est respectée.

### AC11 · Raie et largeur des échos

Rejouer une raie synthétique à fréquence connue sur une réponse inclinée avec OFF associé. Centre retrouvé à un demi-bin près après correction. À fréquence de repos, vitesse radio nulle. Un décalage de −10 kHz autour de la référence du chapitre 16 donne environ +2,11 km/s. Vérifier la convention, le référentiel et l’impossibilité d’appliquer une transformation sans données suffisantes.

Former deux échos gaussiens de largeurs à mi-hauteur 10 et 40 Hz, de même intégrale, pas de 0,5 Hz, bande de ±150 Hz. Accord des énergies à 1 % sur le cas idéal malgré les hauteurs différentes. Refaire avec bruit et incertitudes. Aucun retard sans référence d’émission.

### AC12 · Dédispersion et repliement

Simuler 4 096 tours à 0,71452 s avec impulsion de largeur 6 ms, profil du chapitre 17, perte de 1 s et parasite sur un canal. Repliement sans puis avec correction. Retard résiduel intercanal ≤ un pas de temps sur l’injection idéale. Pic des deux moitiés cohérent à une case de phase près. Une erreur de période de +5 µs doit produire une dérive d’environ 20,48 ms sur la séquence. Vérifier les sous-bandes et comparer à une seconde réduction indépendante.

## 24. Qualification et sortie de passe

### Essais communs

| Épreuve | Preuve attendue |
|---|---|
| Parcours autonome | Machine sans SDR. Lancer la GUI, passer par la simulation, sélectionner A, corriger en B, enregistrer, rouvrir, retrouver les IQ d’un candidat et exporter la fiche et ses témoins. |
| Défaillances | Déconnexion, saturation de file, fichier tronqué, empreinte erronée, disque plein et configuration invalide. Journal cohérent, données préservées, reprise vérifiable et commande d’arrêt accessible. |
| Endurance de 8 h | Figer le PC, les pilotes, le débit, les budgets et la marge disque avant l’essai. Journal toutes les 10 s. Après 15 min de chauffe, respecter les budgets du chapitre 18 et comparer les médianes de RAM de la première et de la dernière heure stabilisées, écart positif ≤ 128 Mio. Relire début, milieu et fin. Répéter par source revendiquée. |
| Rejeu Voyager | À partir des données ATA de 2020, archiver provenance, identifiant du jeu, scan, polarisation, fréquences et modèle. Comparer sans correction et avec correction au notebook de référence. Inclure les scans négatifs et éviter d’ajuster sur le jeu de confirmation. |
| Station F6KAR | D’abord balise connue et vérification des signes puis mesure de continuum ON/OFF. Qualifier horloge, conversion bande X, pointage et bruit. Ensuite seulement, campagne sonde ou pulsar. |

### Conditions de clôture

Pour chaque fonction retenue et chaque AC, indiquer **réussi**, **échoué**, **partiel**, **non exécuté** ou **bloqué**, avec preuve et environnement. Séparer validation sur simulateur, lecture d’IQ réels et mesure sur station. Une exécution partielle ne valide ni une fonction matérielle ni la passe entière.

**Livrables de la future implémentation.** Sources et dépendances, commande de démarrage vérifiée sous Windows, procédure de reprise PyCharm, scénarios reproductibles, captures des vues, limites matérielles et rapport de recette. Documenter les performances mesurées au lieu d’en déduire une garantie pour d’autres récepteurs.

### Paramètres qui dépendent encore de la station

Le profil de PC et les débits soutenus, les timestamps des pilotes, les exemples de protocoles déployés, les OL et inversions réelles, les modèles datés des sondes, les calibrations et la bande L exploitable exigent des mesures ou des données externes. Le profil de simulation ferme les choix nécessaires au démarrage hors ligne. Chacune de ces qualifications ne concerne que l’usage qui en dépend.
