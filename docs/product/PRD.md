# DeepSpaceDSP · Spécification produit

**PRD v1.0 · 26 décembre 2026 · F6KAR · Référence avant développement**

La question centrale est de savoir si une porteuse apparaît à la fréquence prédite après compensation et si la mesure tient sur des données indépendantes. Cette version décrit le parcours de l’opérateur, les contrats scientifiques, la recette et les limites de la première passe. Elle ne vaut ni validation expérimentale ni ordre de démarrage.

| Chapitres | Décisions à consulter |
|---|---|
| 01–06 | Objectifs, parcours, interfaces, modèle IQ, conventions RF et extraction |
| 07–10 | FFT, intégrations, statistiques et simulation de référence |
| 11–14 | Interface, enregistrement et reprise |
| 15–19 | Radioastronomie, pulsars, EME, architecture et échanges |
| 20–25 | Réalisation, critères AC01 à AC12, qualification et références |
| M1–M8 | Inventaire des 73 fonctions avec vérification par identifiant |

Le dossier complet fournit les [fiches détaillées](../specs/FONCTIONNALITES.md), la [matrice CSV](../verification/MATRICE.csv), les [exemples d’échanges](../examples/LECTURE.md), les références numériques de [détection](../verification/REFERENCE_DSN.json) et de [fausses alarmes](../verification/REFERENCE_AC07.json), les [logiciels étudiés](../reference/LOGICIELS.md) et le [registre SR](../codex/SR_PASSES.yaml).


## 01. Mission et périmètre

**Décision produit.** DeepSpaceDSP doit permettre à un opérateur de rechercher une porteuse sans pic visible, de retrouver les échantillons qui contribuent au résultat et de tester une explication concurrente sur les mêmes données. La priorité scientifique est la détection crédible d’une sonde. La tentative Voyager 1 ou 2 avec la parabole de 4,3 m de F6KAR en bande X reste une campagne d’observation dont l’issue dépend de la station et de la liaison.

### Trois résultats à livrer dans la même passe

| Lot | Résultat que l’opérateur doit pouvoir reproduire | Recette |
|---|---|---|
| DSP-RX-001 · 30 | Sélectionner une sous-bande, retrouver un événement de B dans A, enregistrer puis rejouer les IQ sans dépendance au récepteur. | AC01 à AC04 |
| DSP-DSN-002 · 17 | Extraire une porteuse après intégration, mesurer sa dérive, contester le résultat à l’aide de témoins et reprendre un calcul interrompu. | AC05 à AC08 |
| DSP-ASTRO-003 · 12 | Mesurer un excès ON/OFF, un transit, une raie H I ou un écho et replier les impulsions d’un pulsar connu. | AC09 à AC12 |

**Référence de périmètre.** Les 68 fonctions historiques et les 5 exigences pulsars forment un inventaire de 73 entrées. La passe DSP-PASS-001 en retient 59. Les 14 autres sont en réserve. La matrice en fin de document affecte chaque entrée à un seul lot ou à la réserve. Un essai peut couvrir plusieurs fonctions.

### Portée des décisions

- **Exigence** désigne un comportement vérifiable. Le texte et la matrice font foi ensemble. Tout écart doit être consigné et son impact explicité.
- **Défaut initial** désigne une valeur proposée pour démarrer. L’opérateur peut la modifier. Une analyse conserve toujours les valeurs effectivement appliquées.
- **Cible de recette** désigne un seuil à tester sur un profil défini. Seule une mesure documentée permet de le déclarer atteint.
- **À qualifier** identifie ce qui requiert un protocole, une donnée externe ou la station. L’absence de matériel laisse les essais indépendants disponibles.

### Limites du produit

Une voie IQ complexe à la fois, plusieurs produits dérivés. Hors passe, pilotage de moteurs, émission, décodeur de télémétrie complet, poursuite mécanique, serveur NTP, commande du GPSDO, calculateur EME complet, prédiction du flux solaire, recherche aveugle de pulsars, dédispersion cohérente, VLBI et formation de faisceau multi-antennes. CPU en première intention. Aucune carte SDR particulière n’est imposée.

## 02. Parcours de référence et états

**Première démonstration.** Sur un PC sans SDR, démarrer une simulation reproductible, voir le signal avant et après correction, sélectionner une zone dans le waterfall B, relire ses IQ, appliquer une pente différente et rouvrir les deux résultats après redémarrage.

### Préparer une observation de sonde

1. Choisir la source, le profil RF, le site et la cible. Afficher les données réellement disponibles, le centre effectif, la bande exploitable, la marge au bord et l’origine de l’heure.
2. Sélectionner une fréquence ou une plage dans A, même en l’absence de maximum. Choisir modèle, bande B, fenêtre, résolution, cadence, durée utile et politique d’enregistrement.
3. Vérifier la place disque, le débit demandé et la validité prévue du modèle. En mode direct, appliquer les réglages au périphérique puis relire leur valeur. En mode Bridge, présenter un accord conseillé.
4. Capturer, intégrer et annoter. Afficher simultanément temps écoulé, temps effectivement exploité, trous, exclusions, retard de calcul et durée de validité.
5. Conserver la première analyse. Rejouer sans compensation et avec une pente témoin. Figer l’hypothèse avant de consulter la portion de confirmation. Exporter le résultat, y compris si aucun signal n’est retenu.

### États indépendants

| Sous-système | Transitions et résultats visibles |
|---|---|
| Source | Déconnectée, prête, en flux, dégradée, terminée. Une reconnexion n’établit pas à elle seule une continuité. |
| Enregistreur | Inactif, armé, en écriture, finalisation, clos ou erreur. Après erreur, dernière plage fiable et raison visibles. |
| Analyse | Prête, active, en retard, suspendue, terminée ou invalide. Chaque reprise indique l’index de départ et les états restaurés. |
| Affichage | Direct, gelé, historique, retour au direct. Un gel immobilise les axes et les pixels. Les compteurs de santé restent actifs. |
| Lecteur | Pause, lecture à vitesse réelle ou accélérée, saut, boucle et fin. Un saut réinitialise ou restaure le calcul. Une boucle ne gonfle jamais le temps intégré d’une analyse. |

**Arrêt normal.** Arrêter l’admission de nouveaux blocs, vider les travaux acceptés, fermer chaque partie et écrire l’état final. Une fermeture forcée doit permettre de reconnaître une session incomplète. Les IQ originaux restent immuables.

## 03. Interfaces et partage des responsabilités

**Règle d’autorité.** Un seul propriétaire ouvre et règle le SDR. Le logiciel n’émet aucun ordre d’antenne. L’adaptateur conserve la version de son protocole, les valeurs manquantes et l’origine de chaque information.

| Interface | Comportement attendu | Limite et repli |
|---|---|---|
| SoapySDR direct | Énumérer appareil, canal, antenne, fréquences, débits, bande, gains, AGC, horloge et options exposées. Appliquer et relire. Remonter débordements et validité des timestamps. | Aucun accès simultané au même SDR via le Bridge. Un pilote absent désactive cette seule source. |
| SDRBridge | UDP SDBU v2, CS16 ou CF32. Écoute passive ou découverte et abonnement au profil par API native. Conserver centre effectif, débit, séquence, index et révision si publiés. | L’abonnement ne démarre pas la source. Ni retune ni modification de gain. Un désaccord de format produit un diagnostic, jamais une interprétation silencieuse. |
| Antrack | Client du Pointing Server v1, TCP/JSONL en lecture seule. Hôte et port configurables, 8877 proposé selon la référence historique. Dater cible, position prévue, consigne, retour, erreur, distance, vitesse radiale, facteur et visibilité. | Distinguer réel et simulation. Afficher âge, occultation et AOS/LOS si fournis. Après coupure, utiliser uniquement le domaine de validité enregistré. |
| GPSBridge | Import facultatif d’événements de référence, verrouillage, maintien autonome et incertitude. | Aucun réglage de la référence. Une référence stable ne date pas automatiquement les échantillons. |
| StationOps | Export de mesures avec paramètres de station, unités et incertitudes. StationOps calcule les prévisions. | Import de campagnes en réserve. Un plan reçu ne déclenche aucun mouvement. |
| Fichier ou simulateur | Fournir le même contrat IQ que le direct. Conserver les réglages et la télémétrie de l’époque. | Aucun service réseau requis. Interdire le remplacement implicite du suivi historique par la cible courante. |

### Vérifier avant de connecter

La documentation antérieure décrit des versions précises d’Antrack et SDRBridge. Lire les spécifications de la version déployée et obtenir une trame de référence avant de figer taille d’en-tête, alignement, champs, boutisme ou unité. Tester fragmentation TCP, plusieurs lignes par lecture, données malformées, tailles invalides et reconnexion. Sans preuve, afficher « simulation » ou « interface à qualifier ». Aucun format sur le fil n’est inventé par ce PRD.

## 04. Contrat IQ et chronologie

**Unité de référence.** Une position correspond à une paire complexe I + jQ. Toute plage utilise la convention semi-ouverte [début, fin[. Un bloc de transport, une fenêtre FFT, un tronçon de mesure et un fichier sont quatre découpages indépendants.

| Groupe de IQFrame | Champs et conventions internes |
|---|---|
| Identité | session_id, source_id, server_run_id si connu, stream_id, epoch, segment_id, channel, adapter_version. Ne jamais identifier un flux avec le seul numéro UDP. |
| Données | first_sample entier, count strictement positif, taux rationnel fs_num / fs_den en paires/s, format, ordre I/Q, boutisme, échelle, tampon immuable et longueur réellement vérifiée. |
| Chaîne RF | center_hz effectif, bande utile, rf_revision, conversion_revision, réglages demandés et relus, gains, AGC, polarisation, état de saturation. |
| Temps | sample_anchor, time_domain, time_anchor, uncertainty_s, clock_revision, méthode de datation et heure monotone de réception séparée. |
| Qualité | Pertes connues ou inconnues, motif de discontinuité, rejet, retard, provenance simulée, référence, qualité de pointage et calibration. |

Les champs existent dans le modèle interne. Utiliser `null` et une raison lorsque l’information manque. Une dimension indispensable au décodage doit être validée avant traitement. Les index et compteurs longs sont des entiers en mémoire, des chaînes décimales en JSON interne. Les formats externes conservent leurs types normalisés.

### Règles d’intégrité

- Si l’API native fournit un identifiant dans sa réponse hello, le rattacher à la session. En UDP passif, créer une génération locale. Un redémarrage ou une remise à zéro ambiguë ouvre un nouveau segment. N’exiger aucun champ supplémentaire du protocole.
- Comparer l’index reçu à l’index attendu. Éliminer les doublons. Sur recouvrement, ne conserver que les échantillons neufs dont l’identité est sûre. Signaler toute contradiction de contenu.
- **Défaut réseau.** Réordonner pendant au plus 100 ms ou 256 datagrammes, au premier terme atteint, sans dépasser le budget mémoire. Passé ce délai, journaliser le trou. Un paquet trop tardif ne peut modifier rétroactivement une mesure publiée.
- Une perte ferme les fenêtres touchées. Réinitialiser les états dépendants, exclure les transitoires et préserver la durée du trou si connue. Une simple rotation de fichier conserve tous les états. Un changement de gain ouvre une frontière de calibration.

## 05. Fréquences, temps et correction Doppler

### Transformer sans ambiguïté

Utiliser des Hz signés dans les calculs. Définir `g` comme la composition des conversions analogiques du ciel vers l’entrée du SDR. Pour chaque étage, `f_entrée = f_OL + s × f_sortie`, avec s égal à +1 ou −1. Appliquer les étages dans l’ordre physique. L’inversion numérique éventuelle du flux est σ, égal à +1 ou −1. Une translation amont positive u désigne une fréquence déjà soustraite dans les axes IQ livrés.

- `f_A = σ × (g(f_ciel) − f_centre_SDR) − u`. Une correction incorporée dans le centre effectif ne doit pas être soustraite une seconde fois.
- `f_B(t) = f_A(t) − q(t)`. La translation locale totale q inclut l’extraction fixe et la loi de suivi. Pour remonter vers le ciel, calculer `g⁻¹(f_centre_SDR + σ × (f_B + q + u))` au temps du curseur.
- Exemple synthétique en MHz. Un ciel à 8 400,000120 et un OL bas à 8 300 donnent 100,000120 en FI. Un OL haut à 8 500 donne 99,999880. Avec un centre de 100 MHz, σ = +1 et u = 0, A vaut +120 ou −120 Hz. Le bon q ramène les deux à 0 Hz.

### Définir une loi valide

En aller simple, appliquer le facteur total reçu à la fréquence nominale datée puis transformer vers A. Une vitesse radiale positive s’éloigne dans la convention interne. Vérifier le signe du fournisseur par injection. Une montée cohérente DSN, un retournement de transpondeur et un trajet EME exigent des modèles adaptés. À défaut, accepter une table datée, annoncer l’incertitude et autoriser la recherche résiduelle.

Dès le lot RX, proposer la désactivation du suivi, une translation fixe, une pente, le facteur Antrack ou une table UTC. Les dates doivent être strictement croissantes. Interpoler linéairement en fréquence et intégrer la phase. Enregistrer l’époque, l’unité, le repère, la validité et la provenance. Aucune extrapolation implicite. Signaler une donnée âgée de trois périodes attendues, ou de 5 s si la cadence est inconnue. Cette alerte ne prolonge jamais la validité.

**Accord initial.** Placer au centre de la bande utile l’enveloppe prédite sur la durée demandée. Décaler l’accord pour éviter la raie de continu si la marge le permet. Intégrer l’erreur des OL. Garder l’OL fixe tant que la cible reste exploitable. Un changement d’accord ouvre un nouveau segment.

### Qualifier le temps

Dans un segment, `t(i) = t₀ + (i − i₀) / fs`. Distinguer UTC matériel qualifié, temps périphérique relatif, estimation hôte, temps relatif au fichier et inconnu. À l’incertitude de datation δt correspond une erreur d’environ `abs(pente) × δt` en Hz. Afficher le budget en fraction de bin. Si l’époque nécessaire ou la validité manque, suspendre uniquement le cumul concerné et poursuivre la capture.

## 06. Extraction numérique du canal

**Deux branches issues des mêmes IQ.** A et les mesures large bande prennent les données validées avant tout filtrage propre aux sondes. B reçoit la sous-bande choisie. Une copie brute enregistrée reste antérieure aux corrections facultatives de gain, de déséquilibre I/Q et de continu.

### Oscillateur à phase continue

Pour une translation positive q, appliquer `y[n] = x[n] × exp(−j φ[n])` avec `φ(t) = φ₀ + 2π ∫ q(t) dt`. Pour une loi linéaire `q(t) = q₀ + a t`, utiliser `φ₀ + 2π(q₀ t + a t²/2)`. L’index absolu fixe l’origine. Travailler en précision double, réduire la phase modulo 2π et tester l’absence de saut aux changements de pente et aux limites des blocs.

L’extraction fixe et le suivi peuvent partager le même mélangeur. S’ils sont répartis sur plusieurs étages, conserver la somme de toutes les translations, leur fréquence d’échantillonnage et leur instant effectif. La cible doit rester dans la bande passante de chaque étage avant décimation.

### Profil initial de référence

| Paramètre | Valeur proposée | Validation |
|---|---|---|
| Entrée et sortie | A à 2 Méch/s, B à 2 kéch/s, facteur 1 000 | Vérifier le taux réellement fourni et le décompte absolu. |
| Filtrage | Trois décimations par 10 avec FIR polyphasés comme point de départ | Comparer au traitement de référence en double précision. Faciliter un autre rapport par conversion rationnelle. |
| Bande garantie à l’essai | ±800 Hz en B, transition vers ±1 000 Hz | Ondulation crête à crête ≤ 0,1 dB sur la bande utile. Test d’une grille incluant les bords. |
| Repliement | Cible de rejet ≥ 80 dB pour les tons tests hors bande qui se replient dans ±800 Hz | Injecter un ton à la fois sur les zones de repliement de chaque étage. Comparer les amplitudes au gain en bande, sans bruit ni saturation. |

**Indices.** Associer chaque sortie au temps d’entrée corrigé du retard de groupe, y compris sa partie fractionnaire. Conserver l’origine de la phase de décimation, les échantillons d’historique nécessaires et l’étendue des entrées contribuant à une sortie. Masquer l’établissement et la fin non valide des filtres. Un filtre appliqué dans les deux sens hors ligne constitue une autre analyse.

**Marge.** Afficher la plus petite distance entre les bords utiles et l’enveloppe prédite, incertitude et transition incluses. Alerter en avance sur sortie prévue, par défaut à 60 s lorsque la prédiction le permet. Marquer hors bande les données invalides. Conseiller un nouvel accord sans commander SDRBridge.

## 07. FFT, puissance et résolution utile

**Convention commune aux deux vues.** Le spectre complexe est bilatéral, centré, sans doublement des fréquences positives. Pour N données utiles, une fenêtre w et une transformée de taille K ≥ N, l’axe couvre [−fs/2, fs/2[ pour K pair. X est la FFT non normalisée de x multiplié par w, complétée par des zéros si nécessaire.

| Grandeur | Définition | Conséquence |
|---|---|---|
| Temps cohérent | T = N / fs | La durée doit rester compatible avec le modèle de phase. |
| Pas d’affichage | Δf = fs / K | Le remplissage par zéros interpole la grille. La largeur physique dépend de T et de w. |
| Densité spectrale | S[k] = abs(X[k])² / (fs × Σ w²) | L’intégrale Σ S[k] Δf donne la puissance pondérée du segment. |
| Bande équivalente | ENBW = fs × Σ w² / (Σ w)² | Renseigner l’ENBW effective en Hz et le gain cohérent Σ w / N. |
| Puissance de bande | P = Σ S[k] Δf sur les bins retenus | Conserver masque, limites, fraction de bins et estimateur du fond. |
| Porteuse centrée | P_ton = abs(X[k])² / (Σ w)², avant retrait du bruit | Hors centre, intégrer le lobe et documenter la correction de fuite. |

**Unités.** Avec des IQ normalisés, une sinusoïde complexe d’amplitude 1 représente 0 dBFS en puissance. Utiliser `10 log10(P/P_ref)`, préciser la pleine échelle et les unités par Hz. Une valeur nulle est représentée comme telle dans les données. Le plancher graphique ne remplace jamais une mesure.

### Profils de résolution à 2 kéch/s

| Fenêtre rectangulaire | Points utiles | ENBW | Fenêtres entières sur 2 h |
|---|---|---|---|
| 2 s · démonstration | 4 000 | 0,5 Hz | 3 600 |
| 10 s | 20 000 | 100 mHz | 720 |
| 100 s | 200 000 | 10 mHz | 72 |
| 1 000 s | 2 000 000 | 1 mHz | 7 |

Proposer rectangulaire, Hann et Blackman, en conservant la convention de génération. Hann périodique donne 1,5/T en ENBW. Prévenir si la dérive résiduelle prévue balaie plus d’un demi-bin naturel pendant T. À 1 000 s, ce critère donne 5 × 10⁻⁷ Hz/s. La résolution millihertz reste conditionnée par la stabilité et la loi de fréquence.

## 08. Moyennes, tronçons et recherche

**Chaîne de détection.** Corriger la phase selon une hypothèse physique, calculer une FFT cohérente par fenêtre, aligner les puissances puis chercher des candidats sur le cumul. Aucun pic visible, classement initial ou verrouillage n’est nécessaire. Une branche distincte suit les signaux visibles.

### Méthodes d’intégration

| Mode | Comportement et état conservé |
|---|---|
| Instantané et glissant | Dernière fenêtre ou N dernières puissances valides. Une fenêtre sortante est retirée exactement une fois. |
| Exponentiel | Constante τ en secondes. Pour un intervalle Δt, coefficient du nouveau terme 1 − exp(−Δt/τ). Documenter l’initialisation et le traitement des trous. |
| Cumulatif et pondéré | Par bin, conserver Σ aS, Σ a, Σ a² et masque, avec a ≥ 0. Le résultat est Σ aS / Σ a. Sans poids valide, état indisponible. |
| Par tronçon | Défaut 60 s, sans recouvrement entre tronçons. Qualité, bruit, saturation, pointage et calibration par intervalle. Conserver les contributions pour recalcul. |
| Vectoriel | D12 en réserve. La phase relative entre fenêtres doit être qualifiée avant toute moyenne complexe. La cohérence à l’intérieur d’une FFT reste indispensable dès la première passe. |

Chaque fenêtre a un identifiant et des indices. Même si elle dépasse les 60 s du tronçon ou si les tronçons se recouvrent, la compter une seule fois, à sa clôture. Le temps utile est la durée de l’union des intervalles effectivement utilisés par les fenêtres de poids positif. Afficher durée rejetée et fractions masquées par fréquence. Toute exclusion retire les fenêtres touchées.

### Recherche et corrélations

- Explorer les fréquences résiduelles et les pentes, zéro inclus. Conserver bornes, pas, résolutions, masques, coût estimé et durée. Pour une grille de traces linéaires alignées au début, proposer un pas de pente ≤ largeur d’un bin / durée observée. La pente la plus proche reste alors à un demi-bin au plus en fin d’observation.
- Cumuler les puissances sur les trajectoires du spectrogramme à plusieurs résolutions, puis reprendre les meilleures hypothèses sur les IQ. Inclure les deux étapes dans l’évaluation des fausses alarmes.
- **C01.** Corréler les IQ avec une réplique complexe de phase prédite. Une FFT après mélange teste simultanément plusieurs résidus. **C02.** Estimer le décalage entre spectres normalisés et masqués avec contrôle de la largeur du maximum et des ambiguïtés.
- Suivre un signal visible par prédiction, association et maintien d’identité. Exposer acquisition, suivi, ambiguïté et perte. Un nouveau pic plus intense ne reprend pas silencieusement l’identité d’une sonde.

## 09. Candidats et confiance statistique

**Décision à deux niveaux.** Une anomalie locale conduit à une fiche candidat. Pour parler de résultat compatible avec la source, il faut en plus une recherche quantifiée, une confirmation indépendante et des contrôles instrumentaux. L’identification certaine d’une sonde ne découle jamais d’un seul maximum.

### Mesurer sans créer de raie

1. Conserver un chemin brut. Détecter saturation, impulsions, parasites fixes et déséquilibre I/Q. Archiver les masques, paramètres et intervalles. Protéger la cible recentrée à 0 Hz du retrait de continu. Exclure les candidats et lobes voisins du calcul du fond.
2. Estimer la densité de bruit N₀ dans des bandes latérales comparables. Calibrer le biais de l’estimateur pour le nombre de moyennes utilisé. Si les témoins sont insuffisants, signaler une mesure non qualifiée.
3. Estimer la puissance nette C dans la bande et sa dispersion. Pour C positive et calibrée relativement au bruit, fournir C/N₀ en dB-Hz et le rapport S/B en dB dans une bande B explicitée, soit (C/N₀) en dB-Hz moins 10 log10(B en Hz). Une puissance nette négative reste signée en linéaire.
4. Pour des poids fixes et des spectres indépendants de variance égale, M_eff = (Σ a)² / Σ a². En présence de recouvrement, intégrer la covariance des puissances ou estimer la dispersion sur des témoins indépendants. Sans estimation fiable, ne pas annoncer un nombre fictif d’essais indépendants.

### Évaluer la recherche complète

Le test global porte sur le meilleur résultat de toute la procédure, y compris choix des fréquences, pentes, durées, fenêtres, largeurs, alignements adaptatifs et éventuels arrêts précoces. Reproduire cette sélection sur du bruit témoin. En cas de modèle modifié après examen, recommencer la qualification sur une portion réservée intacte.

| État de la fiche | Preuves à conserver |
|---|---|
| Candidat ou non-détection | Session, positions RF/FI, heure, largeur, dérive, C/N₀ si estimable, bruit, bande, statistiques locales et grille. Conserver aussi les recherches négatives. |
| Compatible | Modèle figé avant confirmation, données disjointes, critère global documenté, cohérence temporelle et contrôles sans correction, à pente témoin et OFF si disponibles. |
| Ambigu ou parasite | Causes possibles, lien avec une raie fixe en FI, un changement de gain, une coupure ou un artefact. Conserver les données de départ et les avis successifs. |

## 10. Cas de référence chiffré

**Expérience numérique indépendante.** Un récepteur idéal fournit une sous-bande B synthétique de deux heures. La porteuse monte de 120 à 264 Hz. Le point évalué est choisi à l’avance. La simulation a été rejouée pour préparer ce PRD. Elle ne constitue pas un essai du futur logiciel.

### Reproduire les données

- NumPy 2.1.3, PCG64, graine 20261226. À 2 000 éch/s, générer par lots de 160 000 points les tirages gaussiens standard en double précision, d’abord I puis Q. Diviser I + jQ par √2. Puissance moyenne du bruit complexe égale à 1 en espérance.
- Ajouter `A exp[j 2π(120 t + 0,01 t²)]`, avec t en secondes depuis le premier point, `A = √(10^(−8/10) / 4000)`, puis convertir en complexe 64 bits. Calcul en complexe 128 bits. FFT rectangulaires de 4 000 points sans recouvrement. S/B visé de −8 dB dans le bin corrigé.
- Comparer la loi exacte, la translation fixe de 120 Hz et une dérive de −0,02 Hz/s au même départ. Le témoin sans porteuse emploie le même bruit avant conversion et la loi exacte. Il contrôle l’effet de l’injection. Il ne constitue pas une confirmation indépendante.

### Score local au zéro corrigé

| Durée | Loi exacte | Accord fixe | Pente inversée | Bruit seul |
|---|---|---|---|---|
| 4 min | 3,93 | 1,65 | 1,06 | 1,71 |
| 20 min | 5,56 | 0,94 | −0,93 | 1,10 |
| 60 min | 6,84 | 1,09 | 0,07 | 0,31 |
| 120 min | 10,26 | 0,39 | 0,06 | 0,79 |

Le score Z vaut `(P_moy / P_bruit_attendu − 1) × √M` sur M fenêtres indépendantes au bin fixé. Ici P est le carré du module de la FFT divisé par 4 000. Avec une ENBW de 0,5 Hz, −8 dB par bin correspond à un C/N₀ de −11,01 dB-Hz. Le score moyen idéal vaut 6,72 à une heure et 9,51 à deux heures. Le tirage donne 10,26 à deux heures. Ce score local ne donne aucune probabilité de réception en station.

Le bin cible passe du rang 3 796 sur 4 000 à la première place. Les deux heures évaluées séparément culminent à 0 Hz. Avec 100 fragments en mémoire et 99 coupures internes à une FFT, l’écart L2 relatif est de 1,22 × 10⁻¹¹. Le fichier REFERENCE_DSN.json conserve la grille locale, les valeurs et les coupures. La décimation complète, les entrées/sorties fichiers et le matériel restent à éprouver.

## 11. Écran d’observation A/B

**Question à laquelle l’écran doit répondre.** Quel signal est réellement arrivé au récepteur, quelle transformation l’a fait apparaître et à quels échantillons correspond le curseur ?

### Organisation fonctionnelle

| Zone | Contenu visible et actions |
|---|---|
| Bandeau permanent | Source et mode réel, simulation ou relecture. Cible, UTC ou temps relatif, âge du suivi, accord matériel effectif, état de capture, durée utile et alarmes explicites. |
| Vue A · entrée | Spectre et waterfall avant corrections locales. Axe RF ou IQ, zéro du flux, bande utile, sous-bande glissable et redimensionnable, prédiction et enveloppe d’incertitude. |
| Vue B · traitement | Spectre fin et waterfall après extraction, après correction ou après cumul. Résidu ou RF reconstruite, pente, fenêtre, ENBW, durée et qualité. Calcul à partir des données du stade choisi. |
| Inspecteur | Paramètres de la sélection, fréquence ciel et FI, gain, puissance, mesure de bruit, durée, pointage et disponibilité des IQ. Accès au modèle et aux exclusions. |
| Barre temporelle | Fichiers, segments, lacunes, changements RF, marqueurs ON/OFF et données de confirmation. Déplacement et lecture de l’extrait avec contexte. |

Sur un bureau large, placer A à gauche et B à droite. Chaque colonne présente son spectre au-dessus du waterfall. Sur un seul petit écran, permettre l’empilement et la réduction de l’inspecteur. Fenêtres détachables sur deux moniteurs, géométrie mémorisée, retour sur un écran existant après débranchement.

### Contrat de navigation

- Un clic dans B renvoie vers l’heure et la fréquence dans A. Une ligne intégrée conserve ses limites temporelles et sa loi de translation. Proposer le milieu par défaut et la trajectoire sur l’intervalle. Si une FFT A ne résout pas la raie, montrer son bin et l’incertitude.
- Un rectangle dans un waterfall propose la relecture des IQ, une pente initiale à deux points, une annotation ou un export. Si les IQ n’existent plus, conserver l’annotation et désactiver les actions impossibles avec leur motif.
- Spectre B cumulatif possible depuis le début. Par défaut, une ligne du waterfall B représente uniquement la minute correspondante. Une évolution du signal doit rester visible.
- Zoom, palettes, lissage et rafraîchissement ne modifient pas les mesures. Les trous sont hachurés et horodatés. Les axes et curseurs peuvent être liés ou indépendants.

## 12. Commandes, profils et ergonomie

### Espaces de travail

| Espace | Opérations principales |
|---|---|
| Sources | Choisir le récepteur, le profil ou le fichier. Comparer les réglages demandés et effectifs. Afficher débit, taux de pertes, écrêtage et état des horloges. |
| Observation | Deux ensembles A/B, réglages DSP, suivi, position et journal d’événements. Démarrer ou arrêter séparément capture et analyse. |
| Recherche | Carte fréquence résiduelle × dérive, choix de la résolution, estimation de charge, comparaison à échelles identiques, fiche candidat avec retour aux IQ. |
| Relecture | Naviguer, rejouer en boucle, comparer deux modèles, pondérer ou exclure des tronçons, reprendre au dernier état cohérent. |
| Mesures | Séquences ON/OFF, radiométrie et transits, calibration, stabilité, raies, échos et pulsars. Chaque outil affiche ses prérequis. |
| Résultats | Retrouver la session et ses versions, exporter les mesures et leurs conditions. Épingler une référence et examiner les écarts. |

### Réglages vérifiables

- **Traces.** Instantané, moyenne, minimum et maximum mémorisés, décroissance, persistance, référence, différence, ligne de base et seuil. Largeur, couleur, grille, remplissage, dB/div et remise à zéro indépendants par vue.
- **Waterfalls.** Palettes éditables, histogramme, bornes manuelles ou automatiques, contraste, profondeur d’historique, secondes par ligne et mode d’agrégation. Indiquer moyenne ou maximum. Ne pas substituer un maximum à la puissance intégrée.
- **Curseurs.** Plusieurs marqueurs, écarts de temps et fréquence, pente en Hz/s, intégration de bande, bruit local et lecture de la prédiction. Saisie explicite en Hz, kHz, MHz ou GHz, conversion vers une unité interne unique.
- **Paramètres.** Profils distincts de réception, traitement et affichage, versionnés et restaurables. Chaque champ expose nom, unité, bornes, valeur initiale, dépendances, aide et effet d’un changement. Refuser les combinaisons incohérentes en indiquant la correction possible.

Le thème reprend les conventions d’Antrack et SDRBridge avec une icône originale. Utiliser libellés, formes et couleurs pour différencier une alerte, une simulation et une mesure qualifiée. Une modification visuelle est immédiate. Un nouveau modèle crée une autre analyse. Une commande RF susceptible d’interrompre la mesure est annoncée avant application.

## 13. Enregistrement et interopérabilité

**Choix de conservation.** Avant de lancer une capture, calculer le débit cumulé, l’espace nécessaire, la marge et la durée disponible pour chaque produit. Afficher ce qui pourra être retraité. Le débit brut vaut fs × octets par paire × nombre de voies. Les unités de stockage du tableau sont décimales.

| Produit type | Débit | 2 heures | 8 heures | Retraitement possible |
|---|---|---|---|---|
| A · CS16 à 2 Méch/s | 8 Mo/s | 57,6 Go | 230,4 Go | Nouvelle sous-bande, corrections et mesures large bande. |
| B · CF32 à 2 kéch/s | 16 ko/s | 115,2 Mo | 460,8 Mo | Nouveau traitement dans la bande préservée avec historique DDC. |
| 256 puissances float32 par ms | 1,024 Mo/s | 7,373 Go | 29,491 Go | Repliement et dédispersion incohérente. Phase complexe perdue. |
| PSD ou statistiques | Selon cadence | Calculé | Calculé | Nouvelle visualisation et calculs compatibles avec les colonnes conservées. |

Hors métadonnées et par polarisation. Pour deux heures sur sonde, proposer A et B si les ressources le permettent. Autoriser les IQ de B avant ou après correction, ou les deux avec leur loi respective. Une sortie demandée et impossible à tenir donne lieu à une alerte.

### Formats pris en charge

- **SigMF.** Profil de départ v1.2.6, une voie complexe, types ci16_le et cf32_le. Paires I puis Q. Conserver fréquence, sample_start, taux, datetime s’il est qualifié, captures et annotations. Distinguer les indices du jeu de données et les indices absolus de station. Valider le profil à la réouverture.
- **WAV IQ.** Lecture et écriture des variantes HDSDR et SDR++ documentées. Tester les paires stéréo, l’ordre, la profondeur, les blocs spécifiques et le centre. Scinder avant la limite RIFF du profil utilisé. Une variante non reconnue doit être signalée. Ne jamais deviner le centre ou la date d’un fichier dépourvu de ces données.
- **IQ bruts.** Exiger format, ordre I/Q, boutisme et débit. Autoriser axe relatif si centre ou UTC inconnu. Conserver la déclaration manuelle. Pour les pulsars, ajouter lecture et export SIGPROC filterbank avec dimensions, ordre des canaux et cadence.
- **Résultats.** CSV UTF-8 avec entêtes et unités stables, JSON versionné, tableaux numériques lisibles par Python sans objets exécutables, capture de vue et identifiants de provenance.

## 14. Manifeste de session et reprise

Une session prend un identifiant unique. Les analyses conservent leurs propres identifiants, l’analyse parente éventuelle et un instantané des paramètres. Les chemins des données restent relatifs à la session. Une session déplacée et rouverte hors réseau doit retrouver ses données sans dépendre d’un profil mutable.

| Élément | Information minimale à conserver |
|---|---|
| session.json | Version du schéma, identifiants, état, site, cible, sources, profils RF, horloges, segments, logiciels et limites de validité. |
| parts.jsonl | Produit A ou B, fichier, format, segment, plage source, index du produit, longueur, début temporel, empreinte SHA-256 et état de clôture. |
| events.jsonl | Événement daté, index associé, type, qualité, pertes, changements de gain et d’accord, suivi, référence, marqueurs, avertissements et exclusions. |
| analyses/{id} | Modèles, filtres, lois de translation, masque, poids, intervalles, référence des IQ originaux, éventuel parent et révision du moteur. |
| checkpoint | Sommes, poids et nombres effectifs, version, curseur de prochaine entrée, tampons, état du NCO, retard des filtres, phase de décimation, FFT partielle et identités déjà intégrées. |
| results/{id} | Résultats, incertitudes, limites, témoins, candidat, références aux paramètres et produits exportés. |

### Invariants en cas de panne

1. **Rotation.** Valeur initiale de 1 Gio par partie IQ, réglable en taille ou durée, arrondie à des paires entières. Ne jamais réinitialiser le calcul pour une rotation normale.
2. **Point de reprise.** Par défaut à chaque tronçon terminé et lors d’un arrêt propre. Écrire un état temporaire, synchroniser puis publier atomiquement sur le même volume. Conserver le dernier état valide. Une reconstruction par relecture depuis un point antérieur est admise si l’équivalence est prouvée.
3. **Réouverture.** Contrôler identité, tailles, empreintes et compatibilité avant de reprendre. Isoler la queue incomplète. Ne jamais compter deux fois une fenêtre. Une modification du modèle ou des exclusions crée un nouveau résultat.
4. **Disque indisponible.** Signaler la dernière paire durable. Suspendre l’écriture concernée, laisser l’analyse continuer si elle est saine, indiquer clairement que les nouveaux IQ ne seront pas rejouables. Ne jamais effacer d’anciennes données pour faire de la place.

## 15. Continuum, transits et étalonnage

**Objectif.** Mesurer une variation de bruit ou de flux avec une référence instrumentale exploitable. Applications initiales sur Soleil, Lune, ciel froid, radiogalaxies et quasars. La station de 4,3 m doit être qualifiée sur une source intense avant toute conclusion sur une source faible.

### Séquence ON–OFF–ON

- Fixer les gains et désactiver l’AGC lorsque possible. Conserver bande, masque, température disponible, élévation, position réelle et période de stabilisation. Marquage manuel disponible. Antenne et scans restent sous la responsabilité d’Antrack.
- Exclure mouvements, stabilisation, saturation et intervalles non qualifiés. Utiliser les mêmes canaux et la même échelle linéaire pour les trois plateaux. Si les deux ON encadrent OFF, interpoler les puissances au centre temporel de OFF ou justifier le poids retenu.
- Rendre `Y = P_ON / P_OFF`, l’excès relatif `Y − 1` et `10 log10(Y)`. Par exemple Y = 1,02 donne +2 % et +0,086 dB. Ne pas afficher un rapport si le dénominateur est invalide.
- Calculer la dispersion sur les sous-intervalles, estimer l’incertitude par propagation ou rééchantillonnage de blocs indépendants. Distinguer dispersion statistique et incertitude de calibration. Un changement de gain non calibré invalide le rapport mais préserve les données.

### Transit et cartographie

Ajuster un fond hors source, puis un profil de faisceau sur l’angle ou le temps. Défaut initial, fond affine et gaussienne. Fournir amplitude, centre, largeur à mi-hauteur, incertitude d’ajustement, résidus et exclusions. Superposer les scans en angle ou temps sidéral. Les cartes conservent couverture, temps utile et masque par cellule. Une cellule non observée est vide.

### Calibration et stabilité

Conserver la chaîne, plage fréquentielle, gains, bande, date et validité des mesures sur ciel, charges ou diode de bruit avec ENR connu. Pour deux charges idéales de températures effectives connues, `T_rx = (T_chaud − Y T_froid)/(Y − 1)`. Refuser la conversion si Y est trop proche de 1 au regard de son incertitude ou si le modèle est inapplicable.

N’afficher dBm, K ou Jy qu’avec les conversions requises et leur domaine. Tracer dispersion et variance d’Allan de la puissance relative, par paires de moyennes contiguës, sans franchir les trous. Comparer à l’évolution idéale en 1/√(Bτ) pour localiser la limite pratique d’intégration.

## 16. Spectroscopie H I et échos EME

### Raie de l’hydrogène neutre

Conserver les spectres ON et OFF, les corrections de bande et la référence. Définir les canaux exclus des deux côtés de la raie. Lorsque la référence est positive et compatible, proposer `(ON − OFF) / OFF` avec propagation du masque. Une référence nulle, saturée ou polluée rend les canaux correspondants invalides.

| Élément | Contrat |
|---|---|
| Fréquence | Fréquence de repos réglable et sourcée. Exemple de recette H I à 1 420 405 751,77 Hz. Conserver le repère spectral avant toute correction. |
| Vitesse | Convention radio par défaut, `v = c (1 − f / f_repos)`. Une baisse de fréquence donne une vitesse positive. Indiquer systématiquement convention et unité. |
| Référentiel | Topocentrique par défaut si la chaîne est connue. Transformation barycentrique ou LSRK seulement avec site, coordonnées, époque, temps et méthode valides. Conserver le modèle utilisé et la valeur initiale. |
| Mesures | Pic, centre, largeur, intégrale, incertitude et fond résiduel. Représenter les absences de données. Rapport relatif disponible sans calibration absolue. |

### Échos lunaires

Importer les résultats documentés de WSJT-X avec date, unité et convention Doppler. Associer les IQ si disponibles. Un simple journal de niveaux ne permet pas de reconstituer la phase ni le signal transmis.

- Afficher la fréquence prévue et mesurée, la largeur attendue et observée, la puissance de bande et le bruit des bandes témoins. Documenter la règle de largeur, par exemple la largeur à mi-hauteur après soustraction du fond.
- Comparer des échos dans une bande assez large pour couvrir leur étalement. Intégrer la densité de puissance nette. Deux échos de même énergie peuvent avoir des hauteurs très différentes.
- N’estimer le retard que si la forme émise, son instant d’émission et l’alignement des horloges sont fournis. Rapporter l’incertitude instrumentale. La corrélation générale à une forme connue reste en réserve C04.
- Séparer trajet aller simple, EME monostatique et bistatique. Le modèle d’écho doit nommer les sites et les conventions. Sans prédiction valide, conserver une mesure en fréquence observée.

## 17. Pulsars connus et repliement

**Premier cas envisagé.** B0329+54 en bande L, en commençant par une injection synthétique et une comparaison indépendante. Sa période indicative de 0,71452 s ne remplace jamais une éphéméride datée. Une erreur constante de 1 µs par tour décale le profil d’environ 10 ms en deux heures.

| Fonction | Traitement et contrôle opérateur |
|---|---|
| PS01 · Phase | Conserver coordonnées, époque, période, dérivée, dispersion, site et validité. Utiliser une prédiction topocentrique ou calculer la phase barycentrique selon un modèle documenté. Éviter la double correction du mouvement terrestre. |
| PS02 · Canaux | Prélever la voie large avant réduction DSN. Produire des puissances temps × fréquence avec centres de canaux et poids. Cadence indépendante du rendu. Import et export SIGPROC filterbank avec métadonnées et masques associés. |
| PS03 · Dispersion | Décaler les puissances des basses fréquences vers les temps plus précoces selon le retard relatif. Indiquer la référence, l’arrondi, la résolution et l’étalement résiduel dans un canal. Conserver la version non corrigée. |
| PS04 · Repliement | Accumuler puissance et poids par phase, sous-bande et sous-intégration. Autoriser une recherche locale de période avec un jeu de confirmation séparé. Afficher le nombre de tours utiles et la couverture par case. |
| PS05 · Contrôle | Profil moyen, phase × temps, phase × fréquence, résultat par sous-bande et période témoin. Exposer les masques de pertes, le profil à deux tours et les décalages de phase. |

### Convention de dispersion et profil de test

Pour les fréquences en MHz et DM en pc·cm⁻³, prendre `Δt_s = 4 148,808 × DM × (1/f² − 1/f_ref²)` avec f_ref au sommet de bande. Pour DM = 26 entre 1 300 et 1 500 MHz, le retard est proche de 15,886 ms. Cette injection pédagogique ne définit pas la DM d’une source réelle.

Le test part de 256 canaux de puissance espacés uniformément entre 1 300 et 1 500 MHz, d’un pas de 1 ms et de 256 cases de phase. Injecter ces puissances directement, sans exiger 200 MHz de bande du SDR. Ajuster le profil réel à la bande et à l’étalement intracanaux. Masquer les pertes. Sans datation, limiter le repliement au temps relatif. Justifier les écarts de canalisation et de dédispersion avec PRESTO ou DSPSR.

## 18. Architecture, charge et endurance

**Base technique.** Windows 64 bits, Python 3.12, NumPy et SciPy, interface PyQt5 et PyQtGraph. Point d’entrée utilisable dans PyCharm et démarrage en simulation sans périphérique. Les modules scientifiques s’exécutent et se testent sans Qt. Les pilotes matériels sont des dépendances optionnelles.

| Responsabilité | Contrat de conception |
|---|---|
| Adaptateurs | Simulateur, fichiers, UDP, SoapySDR et télémétrie. Chaque adaptateur transforme sa source vers un modèle commun et conserve les limitations d’origine. |
| Chronologie | Validation, dédoublonnage, réordonnancement borné, création de segments et publication des événements. Cette étape précède la distribution aux consommateurs. |
| Moteurs | DDC, FFT, spectres, radiométrie et détection. Traitement par blocs, état explicite et reproductible. Éviter les boucles Python par échantillon. |
| Persistance | Écrivain indépendant, rotation, journal, reprise et lecture indexée. Les producteurs partagent des tampons en lecture seule dont la durée de vie est maîtrisée. |
| Orchestration | Contrôle d’état, annulation et arrêt ordonné. Files bornées. QThread, signaux et slots pour le dialogue avec Qt. Seul le fil principal modifie les widgets. |
| Rendu | Instantanés réduits et dernière image utile. Si le rendu ralentit, coalescer les images et conserver la mesure. Ne jamais utiliser un tableau destiné à l’affichage comme entrée de calcul scientifique. |

### Budget initial à vérifier sur le PC de référence

Profil d’endurance à 2 Méch/s complexes CS16 vers B à 2 kéch/s, deux waterfalls, sauvegarde A et B. Prévoir au minimum 10 % de marge au-delà du volume calculé, soit environ 254 Go libres hors métadonnées. Viser 10 rafraîchissements/s, un temps de réponse local au 95e centile ≤ 250 ms pour les commandes visuelles, une mémoire résidente ≤ 2 Gio après stabilisation et un cumul de files IQ ≤ 256 Mio. Ramener le débit à une valeur mesurée si le profil échoue et afficher l’écart.

Alerte à 75 % de file. En surcharge prolongée, réduire le rendu, différer le DSP rejouable puis signaler toute plage réellement perdue. Préserver la capture dans la limite du stockage disponible. Mesurer débit, CPU, mémoire, taille des files, latence, pertes et espace libre. Toute perte imputable au logiciel invalide la qualification au débit testé.

Une accélération native ou GPU reste conditionnée à un profilage reproductible et à la comparaison avec le chemin CPU de référence.

## 19. Données de station et résultats

### Profils et catalogue

L’opérateur sélectionne un site, un équipement, une chaîne de conversion et une cible. Archiver les versions utilisées dans la session. Une modification ultérieure du catalogue ne doit jamais changer le résultat d’une relecture.

- **Sondes.** Identifiant, alias, bande, fréquence ou intervalle, date de validité, mode de transmission, polarisation, source et niveau de confiance. Toujours offrir une saisie manuelle historisée.
- **Radioastronomie.** Coordonnées, repère et époque, type de source, fréquence de repos ou modèle de flux si disponible. Un champ inconnu ne reçoit pas une valeur physique arbitraire.
- **Station.** Site, équipement, antenne, source RF, gains, bande, conversions, références de fréquence et de temps. La configuration déclarée pour F6KAR est une parabole de 4,3 m. Les références LBE-1421 envisagées à 10 et 24 MHz et les chemins IC-9700 ou RSPdx sont à qualifier individuellement. La chaîne bande X n’est pas présumée calibrée.

### Échanges locaux versionnés

| Objet | Contenu et politique |
|---|---|
| MeasurementResult | Identifiant, version, session et analyse, cible, bornes temporelles et indices, données exclues, réglages effectifs, bande, résultats avec unités, incertitude et nature de la preuve. Sortie vers StationOps. |
| ReferenceEvent | Référence, état, date physique et de réception, domaine temporel, incertitude, révision et source. Import d’un journal possible sans service GPSBridge actif. |
| ObservationPlan | Format futur en réserve E05. Fenêtre, profil, cible et étapes. L’aperçu d’un plan ne vaut ni commande ni autorisation de mouvement. |

Les exemples de fichiers décrivent le contrat de DeepSpaceDSP, sans présumer une API publiée dans un autre logiciel. Rejeter avec explication une version majeure incompatible, un champ essentiel absent, une borne incohérente ou un chemin externe inattendu. Signaler les métadonnées optionnelles ignorées.

**Traçabilité.** Chaque export distingue simulation, relecture réelle et mesure en station. Inclure version du logiciel, paramètres, hypothèses, type d’étalonnage et intervalle de confiance lorsqu’il est justifié. Joindre les témoins et la référence des données nécessaires à une reproduction.

## 20. Déroulement et responsabilités SR 4.1

**Une seule passe proposée.** La finalisation documentaire n’active ni la passe ni l’autonomie. Le lancement est une action distincte. Préparation et développement restent locaux, sans publication GitHub, sans modification des autres logiciels et sans opération RF implicite.

| Moment | Action et résultat attendu |
|---|---|
| Avant la passe | Vérifier le chemin du projet, le PRD 1.0, les registres, l’interpréteur, l’espace libre, les outils SR réellement installés et la méthode de validation. Relever les limites et les sources de protocole disponibles. |
| DSP-RX-001 | Première démonstration autonome puis réception. Livrer le moteur partagé, les deux vues, le stockage, le rejeu, la chronologie, les adaptateurs et leurs tests. Identifier les appareils non qualifiés. |
| DSP-DSN-002 | Sur la base RX, ajouter la recherche prédictive et la poursuite, les contrôles statistiques et la reprise. Comparer les résultats à un calcul indépendant, sans dépendre de l’apparition d’un premier pic. |
| DSP-ASTRO-003 | Après RX et DSN, exploiter la branche large bande, qualifier les mesures et la présentation des incertitudes. Garder les références et les exclusions. |
| Fin de passe | Regrouper les essais de bout en bout, relancer les non-régressions, fournir les commandes de démarrage et de test, la matrice des résultats et les limites en station. Aucune passe supplémentaire implicite. |

### Règles de réalisation

- Lire les interfaces et les consommateurs affectés avant modification. Si le dossier est initialement documentaire, noter l’absence de code et contrôler les premiers contrats créés. Ne déclarer que les sources réellement examinées.
- Consigner les choix réversibles et poursuivre sans validation de routine après lancement explicite. Appliquer les limites de la politique des lots, deux tentatives de correction par lot et arrêt sur contrôle critique en échec. Poursuivre les essais indépendants quand le matériel manque.
- Les commandes visées sont `python -m pytest -q tests/rx`, `python -m pytest -q tests/dsn` et `python -m pytest -q tests/astro`, puis la suite entière dans l’environnement du projet.
- Chaque exigence doit avoir une preuve ou une limite identifiée. Un lot n’est validé que si tous ses critères applicables sont satisfaits. Les contrôles formels SR absents et les essais matériels à faire restent explicitement ouverts. Documenter le point de reprise sans inventer d’approbation.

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

## 25. Sources et arbitrages de version

La version 1.0 réunit le PRD autonome du 12 décembre 2026, l’inventaire et la comparaison du 26 décembre, la proposition v0.4 et le scénario numérique indépendant. Elle constitue la base de revue avant développement. Les versions antérieures servent de provenance. Le registre de la première passe fixe l’affectation des fonctions.

### Ce que nous retenons des outils existants

| Source | Choix pour DeepSpaceDSP |
|---|---|
| [SDRProcessor](https://github.com/f5jwf/SDRProcessor) v0.1.7 | Conserver l’intérêt du panorama, de la sous-bande et de la poursuite. Ajouter la recherche sur cumul sans dépendre de la liste de pics d’une trame. |
| [SDR Console Analyser](https://www.sdr-radio.com/analyser) et [Linrad](https://www.sm5bsz.com/linuxdsp/run/widegr.htm) | Sélectionner une zone, naviguer dans l’historique et régler séparément résolution et vitesse de défilement. |
| [turboSETI](https://github.com/UCBerkeleySETI/turbo_seti) et [Daniel Estévez, Voyager 1 à l’ATA](https://destevez.net/2021/02/voyager-1-single-dish-detection-at-allen-telescope-array/) | Comparer les trajectoires résiduelles et vérifier sur de véritables enregistrements. La pente nulle reste recherchée après compensation. |
| [SDRangel Radio Astronomy](https://github.com/f4exb/sdrangel/blob/master/plugins/channelrx/radioastronomy/readme.md) et [WSJT-X Echo](https://wsjt.sourceforge.io/Echo_Mode_in_WSJT-X_2.6.0.pdf) | Séparer continuum, profils de raie, largeur d’écho et étalonnage instrumenté. |
| [DSPSR](https://dspsr.readthedocs.io/en/latest/manuals/dspsr.html) et [PSRCHIVE](https://psrchive.sourceforge.net/classes/psrchive/classPulsar_1_1DispersionDelay.shtml) | Contrôler la phase, les délais dispersifs et les sous-intégrations par une réduction indépendante. |

### Références de vérification

- **Intégration historique.** [Antrack Pointing v1](https://github.com/stephanerey/Antrack/blob/ef857b0c4b8c06182c6b30308db1fc7b450dd113/docs/POINTING_PROTOCOL.md) et [SDRbridge, API native](https://github.com/stephanerey/SDRbridge/blob/0bf84ae44db96e9e4a6a76f6ff4e16ab68f312f6/src/sdr_bridge/native_control.py). Révisions de référence du précédent audit à comparer aux versions installées.
- **Spectres et fichiers.** [SciPy, normalisation de Welch](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.welch.html) et [spécification SigMF](https://sigmf.org/).
- **Radioastronomie.** [NRAO, radiomètres](https://www.cv.nrao.edu/~sransom/web/Ch3.html), [raies spectrales](https://www.cv.nrao.edu/~sransom/web/Ch7.html) et [Astropy, convention radio](https://docs.astropy.org/en/stable/api/astropy.units.doppler_radio.html).
- **Probabilités.** [NIST, intervalles binomiaux](https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/agcoulci.htm). L’objectif global de 1 % concerne la grille de recette choisie par le projet.

Les méthodes citées servent de repères. Les choix d’interface, de seuils et d’architecture relèvent du projet. Les logiciels externes ne deviennent pas des dépendances obligatoires par leur seule présence dans ce document.

## M1. Acquisition et suivi

L’essai indiqué est le contrôle principal. Les fonctions différées ne conditionnent pas la passe.

| ID | Fonction | Lot | Essai | Vérification ou condition de reprise |
| --- | --- | --- | --- | --- |
| A01 | SoapySDR direct | RX | AC04 | Sur un SDR disponible, choisir antenne et débit. Relire le réglage effectif et signaler l’option refusée par le pilote. |
| A02 | SDRBridge par UDP | RX | AC02 | Décoder une trame de référence de chaque format. Vérifier l’abonnement, le numéro de profil et l’absence de retune. |
| A03 | Fichier ou simulation | RX | AC01 | Rejouer les mêmes IQ en direct simulé et sur fichier. Retrouver les mêmes spectres et les mêmes événements. |
| A04 | Santé du flux | RX | AC02 | Retrouver les compteurs d’une injection de trous, doublons et désordre. Ouvrir un segment après redémarrage. |
| A05 | Transport local | Réserve | Différé | Évaluer SDBR local seulement si un profilage montre un gain par rapport à UDP. |
| A06 | Client Antrack | RX | AC03 | Lire des lignes JSON complètes et fragmentées. Rapprocher position, consigne, cible, vitesse et distance des indices IQ. |
| A07 | Validité du suivi | RX | AC03 | Laisser expirer le modèle puis changer de cible. Préserver la capture et isoler les deux cumuls. |
| A08 | Catalogue | RX | AC03 | Choisir une fréquence datée, la remplacer manuellement et retrouver les deux valeurs et leur origine en relecture. |
| A09 | Références de station | RX | AC03 | Comparer deux sessions avec et sans journal de référence. Ni l’UTC ni la phase ne sont déduits d’un simple verrouillage. |
| A10 | Télémétrie GPSBridge | Réserve | Différé | Ajouter la télémétrie en direct quand le protocole GPSBridge sera stabilisé. L’import local reste dans A09. |

## M2. Fréquence et poursuite

| ID | Fonction | Lot | Essai | Vérification ou condition de reprise |
| --- | --- | --- | --- | --- |
| F01 | Plan de fréquences | RX | AC03 | Retrouver la RF d’une raie pour deux injections d’OL, plusieurs conversions et une translation déjà appliquée. |
| F02 | Accord initial et suivi | RX | AC03 | Déplacer la prédiction vers le bord. Afficher la marge et l’accord conseillé, sans ordre de fréquence au Bridge. |
| F03 | Correction au choix | RX | AC03 | Basculer entre arrêt, fréquence fixe, pente, facteur et table. Comparer les résidus et la phase avant et après découpage. |
| F04 | Recherche résiduelle | DSN | AC05 | Retrouver les injections à dérive nulle et non nulle sur la carte des fréquences et des pentes. Conserver toute la grille. |
| F05 | Modèles avancés | Réserve | Différé | Ajouter les modèles de courbure et de montée cohérente quand les époques et les rampes seront disponibles. |
| F06 | Étalonnage fréquentiel | Réserve | Différé | Estimer la dérive commune à partir d’un pilote après qualification de sa référence. |

## M3. Spectre et waterfall

| ID | Fonction | Lot | Essai | Vérification ou condition de reprise |
| --- | --- | --- | --- | --- |
| V01 | A · Entrée | RX | AC04 | Vérifier sur A le centre et la bande d’entrée, la zone de recherche, l’enveloppe prévue et le zéro IQ. |
| V02 | B · Traitement | RX | AC04 | Retrouver sur B la FFT calculée au stade choisi et le même événement dans A. Contrôler la présence de la raie à zéro. |
| V03 | Analyse spectrale | RX | AC04 | Modifier durée, fenêtre et remplissage par zéros. Vérifier séparément le pas de grille et l’ENBW affichés. |
| V04 | Traces du spectre | RX | AC04 | Tester moyenne, extrêmes, décroissance, référence et différence. Vérifier que les données source sont inchangées. |
| V05 | Waterfall | RX | AC04 | Changer palette, cadence et historique. Vérifier l’horodatage des lignes, la distinction des trous et l’effet d’un arrêt de signal. |
| V06 | Navigation et mesures | RX | AC04 | Déplacer la sélection, mesurer deux écarts et une pente. Geler une vue et vérifier la poursuite de l’enregistrement. |
| V07 | Comparaison contrôlée | DSN | AC05 | Comparer sans correction, avec correction et en différence à durée, axes, fenêtre et échelle identiques. |
| V08 | Analyse d’une sélection | RX | AC04 | Sélectionner un rectangle, retrouver ses IQ, annoter et exporter. Vérifier aussi le cas où les IQ ont été supprimés par l’opérateur. |
| V09 | Plusieurs sous-bandes | Réserve | Différé | Étudier des DDC indépendants après qualification des ressources de la première voie. |

## M4. Enregistrement et relecture

| ID | Fonction | Lot | Essai | Vérification ou condition de reprise |
| --- | --- | --- | --- | --- |
| I01 | Choisir les données à conserver | RX | AC04 | Choisir A, B ou les deux. Vérifier le volume estimé et l’avertissement sur les traitements devenus impossibles. |
| I02 | Interopérabilité | RX | AC04 | Relire les formats annoncés avec fixtures externes vérifiées. Tester une variante inconnue et des métadonnées manquantes. |
| I03 | Enregistrements longs | RX | AC01 | Forcer plusieurs rotations et un arrêt interrompu. Vérifier les bornes, la dernière partie récupérable et les empreintes. |
| I04 | Contexte de session | RX | AC04 | Modifier un profil courant puis rouvrir une session. Retrouver l’ancien profil RF, le suivi, l’heure et les états de référence. |
| I05 | Lecteur | RX | AC04 | Vérifier pause, saut, boucle et lecture accélérée sur une sélection traversant deux parties. Aucune durée artificielle. |
| I06 | Nouvelle analyse | DSN | AC08 | Recalculer avec une exclusion modifiée et retrouver le résultat original, les deux jeux de poids et leurs provenances. |
| I07 | Capture déclenchée | Réserve | Différé | Ajouter un tampon circulaire et des déclenchements quand le besoin de pré-événement sera chiffré. |
| I08 | Traitements par lots | Réserve | Différé | Automatiser les analyses multiples après stabilisation des paramètres et de la reprise. |

## M5. Chaîne numérique et moyennes

| ID | Fonction | Lot | Essai | Vérification ou condition de reprise |
| --- | --- | --- | --- | --- |
| D01 | Prétraitement | RX | AC03 | Injecter continu et écrêtage. Vérifier le diagnostic, le traitement brut et la protection d’une porteuse corrigée à zéro. |
| D02 | Extraction de canal | RX | AC01 | Mesurer réponse, repliement, délai et correspondance des indices sur le profil du chapitre 06. |
| D03 | Découpage en tronçons | RX | AC01 | Découper avant et après les frontières FFT et DDC. Comparer les états persistants, l’axe et la densité de puissance. |
| D04 | Qualité des intervalles | DSN | AC08 | Changer le poids d’un tronçon puis l’exclure. Vérifier l’union des temps, les valeurs recalculées et le retour à l’original. |
| D05 | Moyennes de puissance | DSN | AC06 | Comparer chaque moyenne à un calcul en puissances linéaires. Vérifier masques par bin, recouvrement et absence de poids. |
| D06 | Intégration longue | DSN | AC08 | Reprendre un cumul long à mi-parcours. Comparer spectre et courbe de convergence au calcul sans interruption. |
| D07 | Détection après intégration | DSN | AC05 | Désactiver le suivi instantané puis récupérer la raie sur le cumul. Conserver les résultats du bruit témoin. |

## M6. Recherche et corrélations

| ID | Fonction | Lot | Essai | Vérification ou condition de reprise |
| --- | --- | --- | --- | --- |
| D08 | Suivi d’un signal visible | DSN | AC05 | Suivre deux pics de rang variable jusqu’au croisement et à la perte de l’un d’eux. Exposer l’ambiguïté. |
| D09 | Mesures et seuils | DSN | AC07 | Comparer le score d’un point fixé à la distribution du maximum global et vérifier les unités du C/N₀ et du S/B. |
| D10 | Résistance aux parasites | DSN | AC07 | Injecter des impulsions et une raie fixe. Comparer masques activés et désactivés et conserver une copie non filtrée. |
| D11 | Recherche multi-résolution | DSN | AC07 | Analyser plusieurs durées de FFT et largeurs. Inclure ces essais dans le calcul global de fausses alarmes. |
| D12 | Moyenne vectorielle | Réserve | Différé | Moyenne complexe entre fenêtres uniquement après qualification de la référence et de la phase résiduelle. |
| D13 | Essais d’injection et de récupération | DSN | AC07 | Tracer la probabilité de détection par niveau. Refaire sur une copie d’IQ réels de ciel froid quand ils seront disponibles. |
| C01 | Corrélation avec une réplique | DSN | AC05 | Comparer la corrélation directe avec la valeur du bin de FFT après mélange, mêmes fenêtres et normalisation. |
| C02 | Corrélation entre spectres | DSN | AC05 | Introduire une translation connue entre deux spectres structurés. Vérifier le décalage et exposer les cas ambigus. |
| C03 | Autocorrélation temporelle complexe | Réserve | Différé | Explorer les périodicités par autocorrélation. Conserver la distinction avec le repliement d’un pulsar connu. |
| C04 | Corrélation avec un signal connu | Réserve | Différé | Généraliser le filtrage adapté lorsque la référence de forme et la synchronisation sont maîtrisées. |
| C05 | Interspectre de deux voies | Réserve | Différé | Mesurer l’interspectre de deux voies après qualification d’horloge et de phase. |

## M7. Candidats et mesures de station

| ID | Fonction | Lot | Essai | Vérification ou condition de reprise |
| --- | --- | --- | --- | --- |
| M01 | Fiche candidat | DSN | AC05 | Ouvrir une fiche, retrouver les témoins, l’intervalle IQ et les deux vues, puis exporter son état sans perte de provenance. |
| M02 | Contrôles de détection | DSN | AC07 | Vérifier le refus d’une confirmation sur les données ayant servi à sélectionner le modèle. Joindre les témoins. |
| M03 | Courbes de suivi | DSN | AC08 | Superposer fréquences, niveau, résidu et événements avant et après reprise. Retrouver les mêmes dates. |
| M04 | Puissance et ON/OFF | ASTRO | AC09 | Restituer puissance ON et OFF, Y et excès relatif sur la même bande. Repérer un réglage incompatible. |
| M05 | Étalonnage en niveau | ASTRO | AC09 | Changer le profil de gain. Vérifier le retour aux unités relatives tant que la calibration est hors domaine. |
| M06 | Stabilité radiométrique | ASTRO | AC09 | Comparer dispersion et variance d’Allan pour un bruit stationnaire et un gain dérivant. Isoler les lacunes. |
| M07 | Calibration de réception | ASTRO | AC09 | Reproduire le cas chaud/froid et refuser un rapport dégénéré. Conserver les états et températures de référence. |
| M08 | Spectroscopie | ASTRO | AC11 | Reconstituer la raie connue, vérifier les axes fréquence et vitesse et empêcher tout changement de repère sans données. |
| M09 | Échos EME | ASTRO | AC11 | Importer un écho documenté, comparer largeurs et intégrales. Vérifier l’indisponibilité du retard sans émission connue. |
| M10 | Cartographie | ASTRO | AC10 | Projeter mesures et positions sur une coupe et une carte. Contrôler couverture, incertitude et cellules non observées. |
| M11 | Deux voies et polarisation | Réserve | Différé | Comparer et combiner deux polarisations uniquement après étalonnage complexe relatif. |

## M8. Exploitation et pulsars

| ID | Fonction | Lot | Essai | Vérification ou condition de reprise |
| --- | --- | --- | --- | --- |
| E01 | Environnement familier | RX | AC04 | Détacher les deux ensembles, fermer puis restaurer sur un seul écran. Contrôler thème, icône et lisibilité des états. |
| E02 | Profils et réglages | RX | AC04 | Enregistrer trois profils indépendants. Distinguer visuellement un changement graphique d’une rupture RF. |
| E03 | Fonctionnement continu | RX | AC04 | Ralentir le rendu et simuler une file pleine. Vérifier compteurs, politique de surcharge, arrêt et récupérabilité. |
| E04 | Journal et résultats | RX | AC04 | Ouvrir le journal, exporter CSV, JSON, données numériques et capture. Reconstituer la provenance depuis la mesure. |
| E05 | Campagnes | Réserve | Différé | Ajouter l’import guidé de campagnes StationOps lorsque le format est stabilisé. |
| E06 | Exports scientifiques | Réserve | Différé | Ajouter FITS et rapports scientifiques après stabilisation des conventions de calibration. |
| PS01 | Catalogue et prédiction de phase | ASTRO | AC12 | Vérifier période et origine de phase sur le site. Détecter un modèle absent ou périmé et signaler une phase relative. |
| PS02 | Banc de canaux large bande | ASTRO | AC12 | Relire un filterbank à axe fréquentiel inversé. Vérifier temps, centres de canaux et restitution du masque associé. |
| PS03 | Dédispersion incohérente | ASTRO | AC12 | Aligner les canaux dans la tolérance d’un pas et vérifier la conservation du profil avant correction. |
| PS04 | Repliement synchrone | ASTRO | AC12 | Récupérer le profil dans chaque moitié et rendre visible la dérive du modèle de période erroné. |
| PS05 | Vue de contrôle | ASTRO | AC12 | Repérer le canal perturbé et la perte dans les vues de phase. Confirmer le pic sur deux sous-bandes disjointes. |
