# DeepSpaceDSP · Développement local de DSP-PASS-001

Travaille à la racine de la copie locale du dépôt DeepSpaceDSP. Réalise la première passe du PRD v1.0 sur Windows, en suivant les trois lots SR 4.1 dans leur ordre. Je veux une application lançable, des mesures reproductibles et des tests exécutés. Passe de la conception à l’implémentation dans la même mission. Ne t’arrête pas à un plan.

## Cadre de la mission

Vérifie que docs/product/PRD.md est la version 1.0. Sur une copie initiale, contrôle les empreintes des fichiers avec docs/verification/SHA256SUMS.txt depuis la racine du dépôt. Si des travaux existent, compare les écarts à la version de référence et préserve toute modification locale. Distingue les mises à jour normales des registres des conflits sur les exigences. Identifie les fichiers affectés et établis la référence avant toute réalisation.

- Travaille localement. Préserve l’existant. Aucun commit, push, dépôt distant ou publication. L’absence de Git ne bloque pas la réalisation locale. Ne change ni les paramètres globaux du PC ni les autres projets radio.
- Commence par lire `docs/START_HERE.md`, `docs/work/CURRENT_STATE.md`, `docs/codex/SR_PASSES.yaml` et `docs/codex/SR_LOTS.yaml`. Consulte `docs/product/PRD.md`, `docs/verification/ACCEPTANCE.md` puis les rubriques du lot dans `docs/specs/FONCTIONNALITES.md`. `docs/reference/LOGICIELS.md` fournit des références. Développe une solution originale.
- Vérifie le dossier actif, les droits d’écriture, les fichiers déjà présents, les dépendances Python et les outils SR réellement installés. Reprends le travail existant s’il y en a. Si le projet démarre sans code, consigne ce constat puis relis les interfaces créées avant leurs consommateurs. Ne déclare jamais un fichier lu ou un contrôle exécuté sans preuve.
- La lecture du fichier seule ne déclenche rien. Seule une demande explicite de démarrage par l’utilisateur autorise l’exécution locale de cette seule passe. Les registres peuvent être au stade de proposition et l’autonomie désactivée. Applique la procédure SR 4.1 du projet si disponible, vérifie les conditions de démarrage et trace les transitions réelles. Préserve les règles de contrôle. Si le pack complet manque, utilise les registres et tests disponibles pour le travail indépendant, indique les contrôles SR indisponibles et garde la validation formelle en attente.
- Couvre les 59 exigences réparties dans les trois lots. Les 14 fonctions en réserve restent hors passe. Reprends les preuves fonctionnelles de la matrice, les seuils, les budgets et les profils du PRD 1.0. Respecte les dépendances, les conditions d’arrêt et la limite de deux tentatives de correction par lot. Regroupe la recette de bout en bout en fin de passe. Ne sollicite aucune validation intermédiaire pour un choix réversible. Documente les hypothèses, les écarts et les blocages réels. N’ouvre aucune autre passe.

## Choix de départ

Utilise Python 3.12 64 bits, NumPy, SciPy, PyQt5, PyQtGraph et pytest. Vérifie les imports avant installation. Utilise un environnement de projet, fournis les dépendances reproductibles, un point d’entrée pour PyCharm et une commande Windows de lancement en simulation. Isole les composants optionnels comme SoapySDR. Aucun matériel requis au démarrage.

Sépare acquisition, chronologie, traitement numérique, stockage et GUI. Le même moteur doit fonctionner sur simulateur, fichier et flux direct. Utilise des files bornées et les signaux Qt pour le rendu. Une pause graphique ou une vue lente ne doit modifier ni les échantillons enregistrés ni les mesures. Rends visibles les pertes et saturations de files. Mesure la charge avant d’envisager du code natif ou un GPU.

Avant le premier traitement, traduis en types et tests le contrat de session IQ des chapitres 04 à 06 et 13 à 14. Reprends le cas de docs/examples/LECTURE.md et ajoute des tests de variantes invalides. Il doit couvrir les points suivants.

1. Identité du flux, époque, indice absolu entier du premier échantillon, nombre de points complexes, débit, format, ordre I/Q, centre réel, gains, origine et incertitude du temps, validité et événements. Une inconnue reste explicitement inconnue.
2. Passage réversible entre fréquence au ciel, conversions et inversions, centre SDR, correction amont, fréquence de la vue A et résidu en B à un instant donné. Définis le signe du mélangeur et vérifie-le par injection. Une correction ne s’applique qu’une fois.
3. Manifeste de session versionné, fichiers IQ et résultats liés aux indices sources, paramètres, lois Doppler, exclusions et versions. Distingue rotation de fichier, perte d’échantillons, changement d’accord et changement de calibration. Conserve phase du NCO, état des filtres, phase de décimation et fenêtres incomplètes sur les frontières continues. Aucune fenêtre cohérente ne franchit une perte réelle.

## DSP-RX-001 · Réception et relecture

Construis d’abord une démonstration hors ligne. Génère des IQ reproductibles avec bruit et porteuse dérivante. Affiche deux couples spectre et waterfall simultanés. A présente l’entrée. Une sélection dans A alimente B par translation à phase continue, filtrage antirepliement, décimation et correction Doppler. La sélection inverse dans B retrouve l’instant, la fréquence et les IQ sources dans A. Préserve une voie large bande avant la décimation destinée aux sondes.

Enregistre et rejoue la même session, y compris les métadonnées historiques. Commence par SigMF puis couvre les formats du lot, dont WAV IQ. Vérifie un fichier contre 100 fragments continus dont plusieurs coupent une FFT. Exige les mêmes indices et axes de fréquence, avec un écart relatif en norme L2 des densités spectrales de puissance inférieur ou égal à 10⁻⁶. Teste aussi les deux sens de conversion, les deux signes de dérive, les trous, le désordre, les doublons et le gel de la GUI.

Complète les exigences du lot, notamment la présentation configurable et détachable inspirée du thème Antrack et SDRBridge. SoapySDR en direct possède le récepteur. En mode SDRBridge, reçois SDBU v2 sur UDP en CS16 ou CF32 sans envoyer d’ordre RF. Antrack fournit le pointage et le Doppler en TCP/JSONL en lecture seule. À expiration du modèle, poursuis la capture et suspends le cumul corrigé affecté. Vérifie les formats réels sur des sources locales ou trames documentées. Si elles manquent, garde des adaptateurs simulés explicitement signalés. N’invente aucun protocole.

Exécute AC01 à AC04 et `python -m pytest -q tests/rx` avec l’interpréteur du projet. Distingue le premier parcours démontrable de l’achèvement complet du lot.

## DSP-DSN-002 · Détection après intégration

Permets de démarrer sur une prédiction sans pic détectable. Intègre de façon cohérente dans chaque fenêtre puis cumule les puissances linéaires avant détection. Préserve le résidu 0 Hz et la pente 0 Hz/s. Sépare la poursuite d’une porteuse visible. Couvre les masques, la pondération, les corrélations C01 et C02, la recherche multi-résolution, les témoins, l’ENBW, le temps utile, les incertitudes et la reprise de calcul sans double comptage. Le waterfall par intervalle reste distinct du spectre cumulé.

Reproduis aussi ce scénario sur la voie étroite. Bruit blanc complexe circulaire de puissance moyenne 1, graine NumPy 20261226, 2 000 échantillons complexes/s, durée 7 200 s, phase injectée 2π(120t + 0,01t²) en radians avec t en secondes. FFT rectangulaires de 4 000 points sans recouvrement, amplitude de porteuse égale à la racine carrée de 10^(-8/10) divisée par la racine carrée de 4 000. Le S/B après compensation vaut ainsi −8 dB par bin en espérance sur une fenêtre. Compare les mêmes IQ sous correction exacte, décalage fixe seul et pente erronée. Ajoute un témoin sans signal. Vérifie les deux moitiés séparément. N’utilise aucune valeur observée sur cette réalisation comme seuil universel.

Pour AC07, reprends la grille, les effectifs et les critères du chapitre 22. Compare ta réduction à docs/verification/REFERENCE_AC07.json. Effectue une validation supplémentaire avec des graines inédites et un seuil figé. Toute extension du domaine de recherche nécessite une qualification distincte. Sépare sélection et confirmation. Donne les intervalles de confiance. Exécute AC05 à AC08 et `python -m pytest -q tests/dsn`.

## DSP-ASTRO-003 · Radioastronomie et EME

Traite la voie large bande. Couvre les mesures ON–OFF–ON à gain fixe, les transits et leur fond, la stabilité et la calibration, les cartes, la raie H I avec convention de vitesse et référentiel, et la puissance intégrée d’échos de largeurs différentes. Conserve les mesures relatives lorsqu’une calibration manque.

Pour les pulsars connus, réalise PS01 à PS05 avec données simulées, séries de puissance par canal, dédispersion incohérente, repliement, sous-intégrations et contrôles en phase, temps et fréquence. Vérifie l’effet d’une période erronée et d’interférences. Identifie la référence indépendante utilisée et les comparaisons restant à faire. Exécute AC09 à AC12 et `python -m pytest -q tests/astro`.

## Résultat attendu

À chaque lot, mets à jour l’état courant avec les fonctions réellement couvertes, fichiers concernés, commandes exécutées, mesures, échecs et limites. Si une dépendance matérielle manque, poursuis les travaux indépendants. Distingue les résultats simulés, les relectures de captures réelles et les essais en station.

En fin de passe, lance la suite complète, vérifie le démarrage effectif de la GUI et la recette commune. Estime les ressources avant l’endurance de huit heures. N’annonce aucun essai effectué sur Voyager, sur matériel ou en endurance sans preuve. Fournis une commande de démarrage testée, un guide court de reproduction de la démonstration A/B, un tableau AC01 à AC12 et les limites restantes. Indique précisément le point de reprise en cas de blocage. Ne modifie jamais les seuils pour faire passer un test.
