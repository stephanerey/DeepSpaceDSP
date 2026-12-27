# DSP-PASS-001 · Rapport de recette locale

**27 décembre 2026 · PRD 1.0 · Validation partielle.** La [suite après contrôle SDR](../../proof/suite_sdr.txt) comporte 300 tests. Les douze critères AC01 à AC12 ont réussi dans l’environnement de simulation et sur les fichiers d’essai indiqués. Le [tableau des fonctions](../../proof/fonctions.csv) compte **56 réussites dans le domaine testé et 3 résultats partiels**. Les 14 fonctions réservées restent exclues. Une capture terrestre est disponible sur le SDR local. Aucune mesure à F6KAR ni détection de sonde n’est revendiquée.

**Complément de contrôle** · La [mesure à 200 MHz](../../proof/diagnostic_8c.json) porte sur 5 372 640 IQ réels, la [figure](../../proof/spectre_8c.png) compare les niveaux de part et d’autre du bord du canal DAB 8C. Les nouveaux contrôles portent aussi sur les boîtes de dialogue, la lecture SigMF ATA historique et l’[atelier de réglage](VOYAGER.md). Le tableau ci-dessous conserve la ventilation des [252 tests de la recette initiale](../../proof/suite.txt).

| Lot | Tests réussis | Fonctions réussies | Fonctions partielles |
|---|---:|---:|---:|
| [RX](../../proof/rx.txt) | 107 | 28 | 2 |
| [DSN](../../proof/dsn.txt) | 68 | 16 | 1 |
| [ASTRO](../../proof/astro.txt) | 72 | 12 | 0 |
| [Parcours commun](../../proof/commun.txt) | 5 | Transversal | Transversal |

Les trois fonctions encore partielles sont **A01** pour l’essai sur SDR physique, **D13** pour les injections sur copie de ciel froid et **E03** pour l’endurance de huit heures exclue de cette reprise. Les résultats des 56 autres fonctions portent sur les preuves locales décrites ligne par ligne. La qualification des versions et des conditions de station reste distincte.

## Conditions

Clone local `E:\Radio\DeepSpaceDSP`, base Git `02fc7aba8dd724f169ff02a31a754c583447d7ee`. Windows 11 x64 10.0.26300, Core i9-12900KF à 24 processeurs logiques, 68 519 780 352 octets de RAM. Python 3.12.8 64 bits, NumPy 2.1.3, SciPy 1.15.2, PyQt5 5.15.11, Qt 5.15.2, PyQtGraph 0.13.7 et pytest 8.4.2. Voir [versions épinglées](../../requirements.txt), [contrôle de référence](../../proof/preflight.json) et [empreintes de livraison](../../proof/livraison.sha256).

La comparaison initiale depuis la racine a donné 20/20 SHA-256 conformes. Après exécution les registres et l’état évoluent. Le [contrôle local](../../tools/preflight.py) exige la conservation des seuils, dépendances, arrêts, budgets de correction et identifiants. Le pack SR 4.1 complet et son validateur officiel ne sont pas présents dans le projet ou les outils identifiés. Le statut des registres reste partiel. La demande explicite est consignée dans [CURRENT_STATE](CURRENT_STATE.md). L’autonomie générale est restée désactivée.

## AC01 à AC12

Les lettres RX, DSN et ASTRO correspondent aux commandes pytest indiquées sous le tableau. La colonne « État » concerne les essais locaux. Les [résultats par environnement](../../proof/acceptation.csv) séparent simulation, IQ réels et station.

| Critère | État | Cas, oracle et cible | Mesure et preuve |
|---|---|---|---|
| AC01 RX | Réussi | Fichier unique et 100 parties, tailles de transport différentes. Indices, dates et fréquences identiques. L2 relatif ≤ 10⁻⁶, ondulation ≤ 0,1 dB, rejet ≥ 80 dB. | L2 nul en large bande sur 1 s et en voie étroite sur 7 200 s. 7 et 3 600 FFT. Retard 34 990 IQ, 0,000182 dB et 114,06 dB sur les tons injectés. Oracle FIR par convolution. [Journal et SHA-256](../../proof/rx.txt) |
| AC02 RX | Réussi | Injection 0, 2 000, 1 000, 1 000, 4 000, expiration et arrivée de 3 000. Trames de référence, redémarrage, gain et réaccord. | 4 000 IQ admis, 1 000 dupliqués, trou [3 000, 4 000[, un retard rejeté. Aucune fenêtre à travers le trou. [Chronologie](../../tests/rx/test_signal.py) et [protocoles simulés](../../tests/rx/test_adapters.py) |
| AC03 RX | Réussi | OL haut et bas, pentes ±0,02 Hz/s, amont 0 et 40 Hz, demi-bin naturel, perte de validité et reprise sur une autre cible. | Résidu zéro. A et F conservent 6 784 paires. B suspendue à 4 224, reprise à 5 632. Erreur maximale de phase sur IQ < 5,4 × 10⁻¹⁵, L2 de rejeu nul. [Suivi](../../proof/rx_tracking.json) et [références](SOURCES.md) |
| AC04 RX | Réussi | Gel, zoom, palette, sélection inverse, persistance, masques, résultats distincts et exports. Même tolérance qu’AC01. | Empreintes A et B et puissances identiques, pixels gelés identiques. Deux docks restaurés sur bureau simulé, axes RF et UTC, A/F/B, spectres et mesures relus. WAV et SigMF comparés à des bibliothèques tierces. [Vues](VUES.md), [formats](STOCKAGE.md) et [parcours](../../tests/test_pass.py) |
| AC05 DSN | Réussi | 14 400 000 IQ, PCG64 20261226. Z local de chaque cas à ±0,05, maximum à 0 Hz dans les deux moitiés. | Z = 10,2582 / 0,3923 / 0,0606 / 0,7946. Maximum à zéro sur les deux moitiés et le cumul. Rang initial 3 796, final 1. À un demi-bin, −3,9224 dB dans chaque bin voisin (FFT 4 000). Croisement des pistes contrôlé. [Mesures](../../proof/ac05.json) et [graphiques](../../proof/temoins.png) |
| AC06 DSN | Réussi | 1 000 FFT par série, trois fenêtres, recouvrements 0 et 50 %. Parseval à 10⁻⁶, puissance 1 ±1 %. | Écart maximal 1,09 × 10⁻¹⁵, puissance de 0,999869 à 1,000153. ENBW 0,500 / 0,750 / 0,863 Hz. [Mesures](../../proof/integration.json) et [variance](INTEGRATION.md) |
| AC07 DSN | Réussi | Grille du §22, quantile 99,5 % figé avant validation. Borne supérieure de Wilson 95 % ≤ 1 %. 1 000 injections par niveau. | Seuil 5,4010981957. 56/10 000, IC 0,432–0,726 %. Graines nouvelles 2026122701 et 2026122702, 40 et 32 dépassements, bornes supérieures 0,544 % et 0,451 %. Écart nul à la [référence](../verification/REFERENCE_AC07.json). [Données](../../proof/ac07.json) et [sensibilité](../../proof/ac07.svg) |
| AC08 DSN | Réussi | Coupure à 7 201 234, reprise à 7 200 000. Comparaison NumPy indépendante à 10⁻⁶. Exclusion d’une minute. | L2 spectre 1,12 × 10⁻¹¹ et convergence 5,96 × 10⁻¹². Après exclusion, 3 570 fenêtres et 7 140 s. Reprise FIR depuis un état antérieur après corruption. [Preuve](../../proof/integration.json) |
| AC09 ASTRO | Réussi | ON–OFF–ON idéal 1,02/1/1,02 à 10⁻⁶ et charges 300/100 K donnant 100 ±0,01 K. | Y = 1,02, excès 2 %, +0,086 dB. Y chaud/froid = 2, T = 100 K. L’incertitude simulée propagée est 0,50 K. Rejets de configuration et stabilité [contrôlés](../../tests/astro/test_continuum.py). |
| AC10 ASTRO | Réussi | Trois scans, centre +0,20° à ±0,01°, hauteur 0,02 et largeur 1° à ±2 %. | Idéal conforme, 50/50 points contaminés et aucun faux drapeau. Avec bruit, centre 0,20086 ±0,00171°, largeur 0,99810 ±0,00427°. 150 cellules non observées laissées vides. [Mesures](../../proof/continuum.json) et [transits](../../proof/continuum.png) |
| AC11 ASTRO | Réussi | H I à −10 kHz, demi-bin 50 Hz. Échos gaussiens de 10 et 40 Hz, intégrales à 1 %. | Erreur H I idéale nulle, vitesse radio topocentrique +2,11061 km/s. Écart relatif d’intégrale 1,08 × 10⁻⁸. Avec bruit, 1,00010 ±0,00258 et 1,00258 ±0,00254 sur 1 s. Retard absent sans émission qualifiée. [Mesures](../../proof/ac11.json) et [profil](../../proof/spectroscopy.png) |
| AC12 ASTRO | Réussi | 4 096 tours, 256 canaux, 256 phases, 1 ms, perte d’une seconde et parasite. Retard résiduel ≤ 1 ms, pics à une case, décalage d’environ 20,48 ms. | 15,8860 → 0,99623 ms. Canal 73 masqué. Pics 76/76 dans les moitiés et sous-bandes. +5 µs donne −20,504 ms. L2 nul contre la somme directe avec phase rationnelle, indépendante du moteur. [Mesures](../../proof/ac12.json), [contrôle visuel](../../proof/pulsar.png) et [référence](PULSAR.md) |

La [recherche à deux résolutions D11](../../proof/d11.json) inclut la sélection des traces et l’affinage dans le calcul du maximum. Elle a son propre seuil 5,617660 et donne 47 dépassements sur 10 000, IC 95 % de 0,354 à 0,624 %. Aucun de ces seuils ne s’applique à l’affichage libre, aux données masquées ou à deux heures de bruit réel. À −8 dB, la campagne AC07 courte ne récupère qu’un couple exact au-dessus du seuil sur 1 000 injections. Le score local AC05 n’identifie aucune sonde.

## Vérifications complémentaires du 27 décembre 2026

**Relecture de données existantes.** Le [WAV local](../../proof/interop.json) est compatible avec la convention SDR++ et fournit 68 060 000 paires à 500 kéch/s. Une [double réduction](../../proof/rejeu_wav.json) avec blocs de 65 536 puis 20 003 paires donne 68 fenêtres identiques, mêmes axes et dates, L2 nul et erreur de Parseval maximale de 5,29 × 10⁻¹⁶. Un second RIFF, trop long pour son format, a été écarté avant décodage. La provenance radio du premier fichier est inconnue. Les deux fichiers sont restés à leur emplacement d’origine.

**Témoins de porteuse.** Les [mesures ON et OFF](../../proof/dsn.txt) sur données distinctes donnent respectivement 0,07976504 et 7,87045 × 10⁻⁶ FS/Hz au couple fixé. Une raie présente aussi en OFF conserve une qualification ambiguë. La [vue des témoins](../../proof/off.png) et la [chronologie](../../proof/m03.json) séparent l’injection simulée des événements et des plages de calcul. Après reprise, les neuf tableaux et cinq événements sont identiques. Deux corrections de test ont été nécessaires, la portabilité du texte JSON et l’origine commune de l’affichage RF/FI. Le [premier contrôle de groupe](../../proof/dsn_controle_initial.txt) mettait en évidence un décalage de 0,125 Hz du témoin. Le contrôle final reconstruit chaque valeur absolue par sa référence affichée et exige l’égalité exacte.

**D13.** L’[essai de taille réduite](../../proof/d13/report.json) sur bruit coloré donne 10 dépassements sur 512 et reste non qualifié. La [campagne complète](../../proof/d13_complet/report.json), avec graines distinctes et seuil calibré sur 10 000 témoins puis figé à 8,750386, donne 49 dépassements sur 10 000 autres, IC 95 % de 0,371 à 0,647 %. Le [graphique de récupération](../../proof/d13_complet/recovery.svg) porte sur 1 000 injections par niveau. Ce calibrage vaut uniquement pour le modèle MA(1) simulé et la grille testée.

**Pulsars et échos.** Le [contrôle de la phase de site](../../proof/ps01.json) utilise une prédiction synthétique et une date UTC qualifiée dans la simulation. La [réduction tierce sigpyproc 2.0.0](../../proof/filterbank_control.json) traite les mêmes 749 228 544 valeurs de puissance que le cas AC12. L2 relatif du profil 7,19 × 10⁻¹⁰, maximum des écarts sur les cartes 9,37 × 10⁻⁹. Retards et couverture identiques, canal 73 masqué, deux moitiés et deux sous-bandes à la case 76. Les limites de cette comparaison sont décrites dans [PULSAR](PULSAR.md). L’[import WSJT-X](SPECTRO.md) sépare le journal, le [spectre des cycles](../../proof/echo_ui/spectre.png) et la datation. Les [résultats simulés](../../proof/echo_ui/report.json) retrouvent un écart relatif d’énergie de 1,519 × 10⁻⁸, avec un retard de 2,500 ± 0,005 s seulement quand les repères qualifiés sont fournis.

## Recette commune et reproduction

Dans PowerShell à la racine du clone, utiliser l’interpréteur du projet. Les tests de groupe ont été exécutés avec `--capture=tee-sys` pour enregistrer les mesures. La suite intégrale a aussi été exécutée en mode silencieux.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pytest -q tests/rx --capture=tee-sys
& $python -m pytest -q tests/dsn --capture=tee-sys
& $python -m pytest -q tests/astro --capture=tee-sys
& $python -m pytest -q tests/test_pass.py --capture=tee-sys --tb=short
& $python -m pytest -q
```

La [recette commune](../../tests/test_pass.py) pilote les vrais widgets Qt hors écran. Elle sélectionne A, enregistre pendant le gel des deux vues, relit la capture, retrouve en B les IQ [20 000, 220 671[ de A, exporte trois analyses, rouvre la fiche et ses témoins puis vérifie la persistance des profils. Elle injecte une rupture et une version de configuration invalide. Les tests de stockage et de files couvrent troncature, empreintes erronées, disque plein simulé et surcharge. Les onglets de mesure sont ouverts sur les réductions ASTRO et une mesure par plateaux est publiée depuis A. Les deux parcours ajoutés relisent les voies A, F, B et un spectre archivé, joignent une direction OFF indépendante puis ouvrent un fichier SIGPROC avec un catalogue de phase synthétique. Le masque du canal 10 est retrouvé dans la fiche exportée.

Pour recalculer les preuves graphiques et numériques, utiliser les commandes ci-dessous. Le test ASTRO ci-dessus produit notamment les fichiers AC12. L’application fonctionne en simulation sans ces campagnes de validation. Les fichiers de preuve joints sont nécessaires aux menus des simulations scientifiques préenregistrées.

```powershell
& $python -m deepspace.reference
& $python -m deepspace.qualification
& $python -m deepspace.search
& $python -m deepspace.continuum
& $python -m deepspace.spectroscopy
& $python -m tools.check_demo
& $python -m tools.check_views
& $python -m tools.check_research
& $python -m tools.check_astro
& $python -m tools.charge
& $python -m tools.endurance
& $python -m tools.check_recovery --complet --output sessions/d13-nouveau
.\Simulation.cmd --quitter-ms 3800 --capture-ecran proof\observation.png
```

Le dernier lancement a ouvert la fenêtre Windows, généré la [capture A/B](../../proof/observation.png) et terminé avec le code 0. Sans les arguments de contrôle, le lanceur laisse la fenêtre ouverte. Le lancement ordinaire a restauré la translation enregistrée d’environ 3 048 Hz à t = 0. Le [contrôle dans un profil temporaire](../../proof/demo.png) a déclenché le bouton Simulation et mesuré le pic de B à 0 Hz avec les réglages de démonstration. Voir [le guide opérateur](DEMO.md).

## Charge et limites d’exploitation

| Profil simulé | Résultat et domaine d’emploi |
|---|---|
| [Charge sans widgets, 10 s](../../proof/charge.json) | 20 000 000 paires A CS16, 19 931 B CF32, 159,21 Mio de mémoire résidente au maximum. |
| [Deux vues Qt remplies](../../proof/charge_qt_plein.json) | Échec de débit sur ce banc hors écran. Arrêt après 42,44 s pour un essai prévu de 30 s. Environ 2,62 rafraîchissements/s, réponse p95 de 407 ms au lieu de 250 ms maximum. Ce profil reste inadapté à 2 Méch/s sur le banc. |
| [Deux vues Qt sans remplissage](../../proof/charge_qt.json) | 90 lignes d’historique, 2 Méch/s vers 2 kéch/s. 30,078 s pour 60 000 000 paires A et 59 931 B. Six extraits relus, empreinte A identique, 240 479 448 octets écrits sans perte observée, 9,97 Hz, réponse p95 de 16 ms, pic de 211,50 Mio. [Journal à 10 s](../../proof/charge_qt.jsonl) et [capture](../../proof/charge_qt.png). |

Les deux profils de rendu emploient le même signal et le même moteur de mesure. Le réglage **Affichage → Débit soutenu** reproduit le tracé léger. Les observations courtes ne qualifient pas la stabilité à long terme. Sur consigne du demandeur, le banc de huit heures a été préparé et n’a pas été lancé. Le profil de référence à 8,016 Mo/s exige 230,8608 Go sur 8 h, soit 253,947 Go avec marge, hors métadonnées. A et B en CF32 demanderaient environ 507,39 Go. Les spectres et F augmentent ces volumes. Les budgets du §18 et les médianes de RAM après 15 minutes de chauffe restent à vérifier en endurance.

Les lecteurs WAV et SigMF et le DDC traitent les flux par blocs. Le décodage brut, la sélection interactive et les contributions de FFT d’une réduction peuvent occuper une mémoire proportionnelle au volume demandé. La reprise longue exige un gain, un débit et une époque compatibles. L’intégrité des sessions est contrôlée par lecture des fichiers complets à l’ouverture.

## Point de reprise

Rester sur **DSP-PASS-001**. Exécuter d’abord `python -m tools.preflight` puis `python -m tools.matrix` dans le venv. La validation formelle requiert encore le pack SR 4.1 complet.

1. Compléter A01. Le flux réel SoapySDR a été relu à 2 Méch/s, gain annoncé 30 dB et AGC actif. La date matérielle est inconnue. Vérifier les conversions, l’horodatage, la réaction aux erreurs et les refus d’option sur le matériel.
2. Comparer les trames et profils aux services déployés et les fichiers aux applications de station. Associer une balise connue puis un continuum ON/OFF à une chaîne et un pointage vérifiés. Pour D13, une acquisition de ciel froid documentée et des témoins disjoints sont indispensables. Les observations Voyager ATA et F6KAR restent non exécutées.
3. Réserver toute future endurance E03 à une demande distincte. La comparaison de la canalisation et de la dédispersion avec PRESTO ou DSPSR reste à effectuer. Le contrôle sigpyproc est indépendant de cette comparaison. Aucun résultat de station, commit, envoi distant ni ouverture d’une autre passe.
