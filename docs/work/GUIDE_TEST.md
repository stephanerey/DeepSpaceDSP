# DeepSpaceDSP · Guide d’observation

Pour un premier essai sans récepteur, lancez **Simulation.cmd**. Vérifiez la mention **Simulation** en haut de la fenêtre et le débit indiqué dans A. Les deux simulations utilisent un générateur local, sans connexion ni commande au SDR.

- **Observation → Simulation** rétablit le débit de **20 kéch/s** et la loi pédagogique à +3 120 Hz et +2 Hz/s. Choisissez cette entrée pour l’essai de dix minutes.
- **Observation → Simulation large bande · 2 Méch/s** place le signal de test à **+122 055,02 Hz** dans A. La décimation par 31 donne environ 64,516 kéch/s dans B. Choisissez cette entrée pour essayer les deux cadrans sur une large bande.

Au lancement, le poste vérifie l’accord manuel mémorisé. Il reprend le débit large bande s’il a été enregistré et reste compatible. Si B déborde à 20 kéch/s mais tient à 2 Méch/s, la simulation démarre automatiquement en large bande. Si l’accord est incompatible avec les deux débits, le poste revient à la démonstration pédagogique. Pour revoir les IQ d’une capture, ouvrez la session depuis **Sessions**. L’aide reste accessible par **Outils → Guide de test**.

- **A · Récepteur** montre les IQ reçus. Le cadran cyan indique le centre du SDR. Pendant un changement d’accord, il conserve la demande, puis affiche la valeur relue. En présence d’un convertisseur, lisez aussi la fréquence intermédiaire (FI) à l’entrée du SDR.
- **B · RX virtuel** montre le canal extrait et corrigé. Le cadran vert donne la fréquence du résidu zéro. L’écart IQ situe B dans A. En l’absence de centre absolu, utilisez le décalage IQ signé.
- Le **spectre** indique une densité en dBFS/Hz. Dans le **waterfall**, la ligne récente est en haut. Les hachures signalent une discontinuité. Le journal permet de distinguer une perte d’IQ d’un retard d’affichage.
- Sous les tracés, vérifiez la sélection, la plage d’IQ disponible, l’état du suivi et celui de la capture. **Santé du flux** détaille les pertes, les files et les ressources. **Arrêter** agit sur la source. **Clore la capture** termine l’enregistrement.

En réception directe, consultez aussi [le test à 137 MHz](#9-contrôler-le-flux-à-137-mhz) pour vérifier les cadrans, une ligne sombre ou le creux au milieu de B.

## 1. Essai de dix minutes en simulation

1. Choisissez **Exploration libre**, puis **Cumul B** dans le sélecteur au-dessus du spectre B. Le signal part à +3 120 Hz dans A et monte de 2 Hz par seconde. Le démarrage précalcule 24 s. À 60 s de signal, attendez **+3 240 Hz dans A** et **0 Hz dans B**. La FFT B dure 0,5 s et sa RBW vaut 2 Hz.
2. Laissez **Inspecter** actif. Cliquez sur le signal dans le waterfall B, puis tracez un rectangle dans A. Comparez les repères à la date de la ligne. La loi et le cumul restent actifs. Deux repères permettent de lire l’écart de fréquence, le temps et la pente. Une sélection ne peut traverser les hachures.
3. Utilisez la molette **sur le graphe** pour zoomer, puis glissez le spectre pour déplacer la fenêtre. **Cadrer** rétablit toute la bande. Vérifiez que les cadrans gardent leur accord. **Figer** suspend les deux tracés de la vue choisie. Le traitement continue. Un second clic revient au direct.
4. Cliquez sur la flèche gauche de la **RBW A**. À 20 kéch/s, le passage de 10 à 5 Hz double la durée de 100 à 200 ms. Vérifiez la continuité du cumul B. La flèche droite revient à 10 Hz.
5. Avec **Cumul B** à l’écran, affinez la **RBW B** de 2 à 1 Hz. Le cumul redémarre automatiquement. Attendez la première FFT complète de 1 s pour voir le nouveau spectre et la première ligne du waterfall. Consultez **Résultats → Cumuls précédents** pour exporter le produit antérieur ou rejouer sa plage avec ses paramètres. Le tampon A ou une session A close doit encore contenir ses IQ. En direct, terminez d’abord la réception pour rejouer. Choisissez maintenant **Instantané**, zoomez sur le signal puis rétablissez 2 Hz. Vérifiez le changement direct et le maintien du zoom.
6. Cliquez sur **Pente +2 Hz/s** pour ouvrir **Doppler**. Choisissez **Fixe** et saisissez 3 120 Hz de décalage initial. La saisie prend effet à **Entrée** ou en quittant le champ. Dans **Canal B**, le signal se déplace vers les fréquences positives. Revenez dans **Doppler**, choisissez **Pente**, saisissez 3 120 Hz et +2 Hz/s. Le maximum revient près de zéro.
7. Passez à **Sonde ou balise**, cible **Test Doppler**. Ouvrez **Rechercher…**, choisissez **Derniers IQ A** et 20 s. Vérifiez la disponibilité, gardez la seconde moitié pour la confirmation et cliquez sur **Rechercher**. Consultez **Résultat**, puis **Canal B**. Une cible suggère des paramètres. Son choix seul ne modifie aucun accord.

## 2. Régler les deux cadrans

Survolez un chiffre pour lire le pas. La molette ou un clic dans sa moitié haute ou basse change sa valeur. Au clavier, utilisez les flèches gauche et droite pour choisir la décade, haut et bas pour agir. Le verrou est propre à chaque cadran.

Double-cliquez ou appuyez sur **Entrée** pour saisir une valeur complète. Exemples valides dans la plage autorisée, `200,125 MHz`, `200.125 MHz` ou `200 125 000 Hz`. Les points du cadran groupent les chiffres. À la saisie, un seul point ou une seule virgule sépare les décimales. **Échap** annule la saisie.

- **A** commande le SDR en réception directe ou le générateur en simulation. Dans tous les modes, l’accord de A peut atteindre toute fréquence admise par le pilote, même par un saut entre deux plages distinctes. La largeur des IQ reçus limite le canal numérique B. Elle ne limite pas le déplacement de A.
- **Garder B en RF** conserve la fréquence de B tant que le canal tient dans la bande utile. Sinon, B se recentre sur la FI réellement relue au premier bloc du nouvel accord et le cumul redémarre. En **Exploration libre**, décochez cette option dans **Plus** pour conserver l’écart IQ. En suivi Antrack continu, la prédiction reste liée à la cible astronomique. A peut changer de fréquence même si la cible de B devient temporairement indisponible.
- **En relecture**, la FI de A provient de la session. **En réception directe SoapySDR**, A peut commander le matériel si le pilote le permet. Comparez la FI demandée et celle que le pilote renvoie. Les crans suivants tiennent compte du pas matériel si la lecture est fractionnaire. Sous SDRBridge, l’accord physique reste piloté par SDRBridge.
- **B** agit exclusivement sur le canal numérique. Un cran de 1 Hz conserve les centièmes. En suivi, le décalage s’ajoute à la prédiction. Le bouton de retour à la **Prédiction** retire le biais. Une correction de 1 Hz en RF peut demander −1 Hz en IQ si le spectre est inversé.
- **Ajuster B** active les poignées de la bande dans A. Glissez le centre pour conserver la largeur ou un bord pour la modifier. Relâchez pour régler B et vérifiez le débit, la bande utile, la durée de FFT et la RBW. **Échap** quitte le réglage de la bande. Revenez à **Inspecter** pour prendre des repères.

### Vérifier les deux accords sans matériel

1. Dans la simulation à 20 kéch/s, un décalage de +122 055,02 Hz dépasse la bande reçue. En simulation, sans enregistrement ni table active, un déplacement de B vers cette fréquence élargit automatiquement la bande à **2 Méch/s**. Le centre de A reste inchangé. Le logiciel n’envoie aucune commande au SDR.
2. Choisissez **Observation → Simulation large bande · 2 Méch/s**, puis **Exploration libre**. La conversion de démonstration utilise une FI de 100 MHz et un OL de 8,3 GHz. Vérifiez **8 400 000 000 Hz** dans A et **8 400 122 055,02 Hz** dans B. Montez B d’un cran de 1 Hz. B passe à **8 400 122 056,02 Hz**. A garde son accord.
3. Laissez **Garder B en RF** coché et montez A de 10 kHz. Vérifiez qu’A passe à **8 400 010 000 Hz**, que B reste à **8 400 122 056,02 Hz** et que l’écart IQ devient **+112 056,02 Hz**. Pour revenir au signal pédagogique à dérive connue, choisissez **Observation → Simulation**.

### Cas de station avec convertisseur à 7,1 GHz

Pour un essai sans matériel, revenez à **Observation → Simulation**. Décochez **Plus → Garder B en RF** pour déplacer le signal de test avec A. Utilisez **Plus → Permuter RF et FI** pour afficher la FI dans A et saisissez `1,3 GHz`. Une fois l’accord appliqué, recochez **Garder B en RF**. Contrôlez la FI de **1 300 000 000 Hz** avant de choisir le profil de PLL. Si vous travaillez en relecture, ouvrez directement une session A enregistrée à cette FI.

1. Dans A, ouvrez **Convertisseur** ou **Plus → Chaîne RF**. Choisissez **Bande X · PLL 7,1 GHz** et l’injection **Basse · OL + FI**. Lisez l’aperçu. Avec une correction nulle, la RF de A vaut **8 400 000 000 Hz**. À +3 240 Hz dans A, B vaut **8 400 003 240 Hz**, soit une FI équivalente de **1 300 003 240 Hz**.
2. Dans **RF visée pour l’aperçu**, saisissez `8 400 125 000 Hz`. La FI à demander vaut **1 300 125 000 Hz**. Une correction d’OL de +12,34 Hz donne **8 400 000 012,34 Hz** au centre initial. La correction est l’OL réel moins le nominal. Renseignez l’incertitude et l’origine de l’étalonnage si elles sont connues.
3. Vérifiez le sens du spectre. En injection haute, la RF vaut OL − FI. Avec plusieurs étages, rangez-les du ciel vers le SDR. Gardez séparées inversion I/Q, translation déjà soustraite, correction du SDR et correction d’OL. Si la source fournit déjà la RF au ciel, évitez de refaire la conversion.
4. La chaîne RF se met à jour dès que les valeurs sont valides. La FI reste inchangée. Le champ **RF visée** sert à vérifier la conversion. **Plus → Permuter RF et FI** échange les indications. Le logiciel ne pilote ni la PLL ni l’antenne. L’aperçu ne prouve aucun verrouillage physique.

### Accorder B directement sur un signal

Dans **A**, un **clic gauche** sur le spectre ou le waterfall accorde le récepteur virtuel B à la fréquence pointée. Dans **B**, utilisez un **double-clic gauche**. Pour viser finement, zoomez d’abord à la molette. Le SDR reste en place, la largeur du canal et les deux RBW sont conservées.

Pour poser un repère sans déplacer B, utilisez **Maj + clic** dans A ou un clic simple dans B. Glissez dans le waterfall pour sélectionner une zone.

Dans A, visez la porteuse. Dans B, visez son résidu pour le ramener à zéro. En suivi Doppler, le décalage se calcule à la date de la ligne du waterfall ou de la dernière FFT du spectre. La pente ou la table reste active. **Prédiction** permet de retirer le biais. Un nouvel accord lance un nouveau cumul B. Une hachure, un point hors bande ou le verrou de B empêchent l’accord.

Vérifiez la version et le dossier de lancement dans la barre de titre. Changez un chiffre de A. La consigne et sa fréquence convertie restent affichées pendant la réponse du pilote, sans changement de libellé. Le bandeau inférieur signale l’attente. Un arrondi peut modifier les derniers chiffres. Le traitement bascule à réception des nouveaux IQ. En cas de refus ou d’annulation, le cadran reprend la valeur précédente.

## 3. Lire une résolution et une date

Les graduations verticales ont une largeur fixe sur les deux vues. Le niveau affiche toujours une décimale. Le temps conserve le même nombre de décimales pour une cadence donnée, même pendant le remplissage du waterfall. Pour voir les dates complètes, survolez la ligne. Les commandes **Inspecter** et **Ajuster B** restent en place lors des changements de résolution.

**RBW** se règle avec les flèches de la commande, la molette ou les touches gauche et droite. À gauche, la résolution s’affine et la fenêtre s’allonge. Cliquez sur la valeur pour une liste par décennies, ou choisissez **Autre valeur…** et saisissez par exemple `500 mHz`, `1 Hz` ou `0,5 kHz`. **FFT…** donne accès à N, au temps, à la fenêtre, au recouvrement et au remplissage par zéros. Vérifiez la valeur réalisable, arrondie au nombre entier d’échantillons le plus proche en résolution.

Pour un débit de branche Fs, **RBW native = Fs/N = 1/T**. La durée utile d’une fenêtre est T. Le pas de la grille vaut Fs/K, avec K = N × facteur de remplissage. L’ENBW, bande équivalente de bruit, vaut Fs × somme(w²) / somme(w)² pour les coefficients w. Elle dépend de la fenêtre. Le pas entre fenêtres vaut (N − recouvrement) / Fs. Ne comptez qu’une fois les portions communes dans le temps utile.

- **A à 2 Méch/s** avec Hann et N = 2 000 donne T = 1 ms, RBW 1 kHz et ENBW 1,5 kHz. À 500 Hz, N = 4 000, T = 2 ms et ENBW 750 Hz.
- **B après décimation par 31** de la même entrée donne environ 64,516 kéch/s. À N = K = 1 000, T = 15,5 ms, RBW 64,516 Hz et ENBW 96,774 Hz.
- **B à 2 kéch/s**, N = 2 000 et Hann donnent T = 1 s, RBW 1 Hz et ENBW 1,5 Hz. Avec K/N = 4, le pas devient 0,25 Hz. À 1 000 points de recouvrement, une nouvelle fenêtre commence toutes les 0,5 s.

Dans tous les modes, la RBW de A et celle de B se règlent directement, y compris pendant une capture ou l’affichage du cumul. Les gestes rapprochés sont regroupés sur 150 ms. Une modification de la seule FFT de A préserve le cumul B. Une nouvelle grille de B démarre un nouveau cumul et conserve le précédent dans **Résultats → Cumuls précédents**. Les IQ déjà enregistrés restent disponibles. Le spectre et le waterfall attendent la première FFT complète sur la nouvelle grille.

Pour contrôler une résolution fine, passez de **2 Hz à 50 mHz** à 2 kéch/s. La FFT passe de 1 000 à 40 000 points. La première ligne attend **20 s de signal continu**, puis le waterfall avance de 20 s par FFT sans recouvrement. Le temps restant est indiqué près de la RBW. Une coupure des IQ peut faire repartir ce décompte. Le spectre et le waterfall B conservent leur zoom et repartent sur une grille neuve. La vue A reste indépendante.

Le zoom et le nombre de pixels laissent la RBW inchangée. Dans B, survolez le résumé à droite du sélecteur de trace pour lire la largeur par pixel et le conseil de zoom. Avec 560 pixels et une RBW de 50 mHz, zoomez sur 28 Hz pour avoir un pixel par intervalle de RBW. Au survol du spectre, le repère de largeur apparaît si la RBW peut être tracée à l’échelle. La bande analogique, la largeur utile du canal et le pas FFT décrivent des grandeurs différentes.

**Vitesse** règle la durée par ligne ou le nombre de FFT par ligne. **Vue → Affichage → Waterfall** ouvre l’agrégation, la palette, le contraste et l’historique. Une nouvelle agrégation démarre un historique visuel distinct. Le sélecteur de trace propose la dernière FFT instantanée, des traitements visuels et, dans B, le cumul de puissance scientifique. Le waterfall montre les intervalles successifs. **Vue → Effacer la trace** efface les repères et la mémoire visuelle.

**Horloge**. Cliquez sur l’icône à gauche du waterfall pour masquer ou rétablir les graduations de cette vue. La flèche choisit **Heure locale**, **UTC** ou **Relatif** pour les deux vues. Survolez la ligne pour consulter le milieu de l’intervalle, ses bornes, le fuseau, la source et l’incertitude. À Paris, 16 h 11 min 37 s UTC le 27 décembre 2026 donne 17 h 11 min 37 s. Le 27 juillet, cette même heure UTC donne 18 h 11 min 37 s.

Le libellé **PC ≈** indique une estimation de réception en direct. Elle ne qualifie aucune mesure UTC. Sans date exploitable, utilisez le temps relatif au flux. La lecture accélérée et la pause ne changent jamais l’instant des IQ.

## 4. Enregistrer, rejouer et exporter

1. Pour ce test court, revenez à **Observation → Simulation** à 20 kéch/s, puis cliquez sur **Enregistrer**. Cochez **A** pour refaire les calculs, **B** pour conserver les IQ corrigés, éventuellement **F** pour la voie filtrée à accord fixe et **S** pour les spectres. L’horizon estime la place disque. Il ne programme aucun arrêt.
2. Après 15 s, cliquez sur **Clore la capture**. Attendez la clôture, puis choisissez **Sessions → Dernière capture**. Essayez **Pause lecture**, **×1**, **×10**, **Aller au temps…**, puis **Rejouer** sur un rectangle et **Boucle**. Contrôlez l’heure d’une même ligne avant et après. Comparez avec **Sessions → Choisir la voie enregistrée A, F ou B…**. Une voie B seule ne permet pas de retrouver tout le spectre A.
3. Comparez **Instantané** et **Cumul B**. Ouvrez la flèche d’**Exporter** et vérifiez le produit proposé, **Dernière FFT B**, **Cumul scientifique B**, **Résultat de la méthode** ou **Sélection IQ A**. Contrôlez le nombre de fenêtres, le segment, la durée utile et les unités. Une trace visuelle peut être conservée par **Outils → Affichage → Capture PNG**. Pour extraire les IQ encore disponibles, utilisez aussi **Sessions → Exporter la sélection** au format WAV IQ ou SigMF.
4. Vérifiez les pertes, doublons et écrêtages. En cas d’anomalie, conservez la session et le **Journal**. Essayez **Outils → Affichage → Débit soutenu**. Évitez tout cumul cohérent à travers une rupture. Une session interrompue peut être examinée via **Observation → Récupérer une session interrompue…**.

**Disponibilité des IQ**. Le tampon temporaire est borné à 48 Mio ou 12 000 blocs, soit au plus 3,145728 s à 2 Méch/s en CF32. Une ligne visible peut être plus ancienne. Pour une requête de 20 s refusée, choisissez **Prendre la plage disponible** ou ouvrez une **Session A** assez longue. Une sélection correspond à l’intervalle [début, fin[ des indices IQ. La date de départ peut précéder le premier échantillon enregistré.

## 5. Choisir la mesure à droite

Sélectionnez le mode, la cible puis l’**Origine** de la mesure. L’action avec points de suspension ouvre les paramètres. Vérifiez la durée et les indices avant de lancer. Les choix **Derniers IQ A**, **Sélection A** et **Session A** distinguent le tampon, le rectangle et l’archive. **Démonstration séparée** ouvre un exemple synthétique indépendant du flux actuel. Le libellé **B hors mesure** précise que la voie numérique ne fournit pas les données du calcul.

- **Exploration libre → Mesurer**. Choisissez le centre et la demi-bande dans A, ou **Reprendre le repère A**. Vérifiez fréquence du maximum, puissance et fond. **Annoter** ou **Extraire les IQ** conserve une trace de l’essai.
- **Sonde ou balise → Rechercher**. Dans **Doppler**, indiquez la RF nominale et sa provenance, son époque et son incertitude, ou chargez une entrée de catalogue. Comparez accord fixe, pente, table UTC ou Antrack figé ou continu. Une table requiert une date IQ qualifiée. Une loi expirée suspend le traitement concerné. Surveillez la marge et la fraîcheur du pointage.
- **Continuum et transits → Mesurer**. Utilisez A à gain stable. Sur le résultat d’une mesure IQ, ajustez les trois zones ON, OFF et ON pour exclure les mouvements, puis **Mesurer les zones**. Vérifiez excès et incertitude. Les boutons **Charges…** et **Transit CSV…** donnent accès à la calibration et aux ajustements. Conservez les unités relatives tant que la calibration est inconnue.
- **Raie H I → Comparer**. Choisissez une plage de ciel de référence et cliquez sur **Mémoriser les IQ A comme OFF**. Choisissez ensuite une plage ON distincte. Vérifiez fréquence de repos, masque, vitesse radio topocentrique et intégrale. Un changement de gain, de grille A ou de chaîne RF peut invalider OFF. Désactivez l’AGC pour l’acquisition des deux plages.
- **Écho EME → Analyser**. Choisissez les IQ A, un **Journal WSJT-X seul** ou **Cycle + IQ A sélectionnés**. Avec un journal, indiquez la date UTC et le cycle. Sur IQ, ajustez les bandes de signal et de bruit. Le journal seul ne fournit aucun spectre IQ. Le retard exige une référence d’émission qualifiée.
- **Pulsar connu → Replier**. Choisissez A avant décimation ou un **Fichier SIGPROC**. Saisissez période apparente et mesure de dispersion (DM). Vérifiez canaux, résolution temporelle, profils, deux moitiés et période témoin. Pour une prédiction datée au site, utilisez **Éphémérides et recherche locale…**. Une période barycentrique ne peut être employée directement comme période apparente.

**Résultat** permet de détacher ou d’exporter la mesure. **Canal B** revient aux tracés. Les outils experts restent sous **Outils → Analyses** et **Outils → Mesures**.

### Contrôler une recherche de sonde

La recherche recalcule B à partir d’une copie des IQ A. Vérifiez le plan annoncé, avec N pair, K = N, recouvrement nul et onze pentes dont zéro. Une prédiction suffit pour commencer même si aucune raie ne se détache. Gardez pour confirmation la seconde moitié de l’extrait. Dans **Témoins**, comparez la correction, l’accord fixe et une pente témoin sur les mêmes IQ. Ajoutez si possible une session OFF prise sur un autre pointage.

Un maximum local exige une vérification indépendante et un seuil adapté à toute la recherche. Pour une intégration longue, ouvrez une session A close et compatible du dossier `sessions`, puis **Témoins → Intégrer ou reprendre…**. Relisez les durées, poids et exclusions par tronçon. **Outils → Analyses → Simulation DSN · deux heures** donne les témoins numériques.

## 6. Revoir la marche de niveau à 200 MHz

Si le fichier local est présent, ouvrez **Sessions → Ouvrir…** et sélectionnez `sessions/20261227-145223-ae315f/session.json`. Cette capture réelle de 2,68632 s contient A seule. La simulation large bande permet de vérifier les accords et les résolutions avec une porteuse synthétique. Pour observer la marche du bloc 8C, utilisez les IQ enregistrés. La relecture est rapide. Dans A, choisissez **Moyenne visuelle**, puis **Cadrer** et **Vue → Axe RF au ciel**. Le début enregistré est à environ 336 s de l’origine du flux. Ici, RF = 200 MHz + fréquence IQ.

- Les deux bandes, de +30 à +120 kHz et de +140 à +230 kHz, donnent **−79,04 et −84,46 dBFS/Hz**, soit une baisse de 5,42 dB. La plus forte chute entre bins se situe de +128 à +129 kHz. Aucune composante n’atteint la pleine échelle. L’AGC était actif. Pour comparer des niveaux entre acquisitions, préférez le gain fixe.
- Le bloc **DAB 8C** est centré à 199,360 MHz. Son bord supérieur vaut 199,360 + 0,768 = **200,128 MHz**. Son bord inférieur est hors écran. Les 27 périodes de 96 ms et les 76 intervalles de garde attendus par trame sont compatibles avec le mode I du DAB. L’émetteur et le codec restent inconnus. [Repère de l’Arcom](https://www.arcom.fr/radio-et-audio-numerique/radio-fm-dab/multiplex/bordeaux-33000) · [Paramètres du mode I, ETSI EN 300 401, tableau 43](https://www.etsi.org/deliver/etsi_en/300400_300499/300401/01.03.02_60/en_300401v010302p.pdf#page=169).
- Pour vérifier la correspondance A/B, utilisez une extraction à décalage fixe de +122 055,02 Hz dans A et à décimation 31. Le zéro de B vaut 200 122 055,02 Hz et le repère de +128 kHz tombe à **+5 944,98 Hz** dans B.

[Voir la mesure agrandie](../../proof/spectre_8c.png) · [Consulter les chiffres](../../proof/diagnostic_8c.json). Sur le contrôle de référence, Welch recalculé et la moyenne affichée concordaient à mieux que 5 × 10⁻¹⁴ dB.

## 7. Rejouer l’atelier Voyager 1

**Voyager1.cmd** ouvre un exercice de cinq minutes **simulées** en une dizaine de secondes, sans SDR ni téléchargement. Le profil de l’atelier est séparé. La porteuse injectée est volontairement plus facile à retrouver que celle de l’observation publique.

1. Laissez **Suivre la table** et **Cumul B** actifs jusqu’à la fin. Le zoom B montre ±25 Hz. Attendez environ **299,28 s utiles** pour 137 FFT complètes. Le maximum local est à **0 Hz**. La puissance de ce bin vaut environ **5,07 fois** la moyenne du fond.
2. Cliquez sur **Accord fixe**. Les mêmes IQ défilent à nouveau sans correction de dérive. La puissance au zéro descend à **0,94 fois** le fond. Le maximum se déplace. Cliquez sur **Suivre la table** pour recommencer.
3. Dans **FFT…** de B, changez uniquement N de 4 096 à 2 048. Le pas passe de 0,458 à 0,916 Hz. Vérifiez que la table reste active. **Suivre la table** restaure le réglage de départ.
4. Avec de vraies données, comparez aussi **Témoin RHCP** à la polarisation LHCP. Examinez deux intervalles séparés et la cohérence du résidu. La polarisation opposée provient du même pointage et ne remplace pas un témoin de ciel indépendant.

**VoyagerATA.cmd** permet de choisir explicitement un extrait réel du premier scan de Daniel Estévez. Le choix de 10 s teste l’import avec 76,8 Mo de transfert. Le choix de 300 s demande 2,304 Go pour les deux voies. Les sessions compactes sont réutilisées aux démarrages suivants. Ne saisissez pas la fréquence d’émission de la sonde comme fréquence d’accord du SDR. Les réglages, transformations et limites sont précisés dans la [fiche de l’atelier](VOYAGER.md).

## 8. Préparer le poste et les essais sur station

**Disposition**. Le bouton de détachement en tête de chaque voie emporte son cadran et ses tracés. Sous **Outils → Affichage**, essayez **Empiler les vues**, puis **Rapatrier les vues côte à côte**. Enregistrez les profils pour retrouver la disposition et les horloges. Les réglages de la station et les références d’une ancienne session sont distincts.

**SDRBridge**. Utilisez **Observation → Récepteur, Bridge et Antrack…**. A reste piloté par SDRBridge. **Plus → Copier l’accord FI conseillé** permet de reporter une proposition dans le logiciel propriétaire. B reste numérique. Antrack est consulté en lecture seule.

**SoapySDR direct**. L’inventaire démarre en arrière-plan au lancement interactif, y compris en simulation. Ouvrez **Réglages SDR** ou **Observation → Récepteur, Bridge et Antrack…**. Les deux fenêtres partagent la liste. Les SDR figurent avant les interfaces audio. Si seules des entrées audio apparaissent, vérifiez le pilote et la disponibilité du récepteur. Si la détection est encore en cours, la liste se remplit automatiquement. **Actualiser** relance la détection, par exemple après un branchement. Le sélecteur et le canal déjà choisis restent en place. Aucun flux ne démarre pendant la détection.

Vérifiez qu’un seul logiciel utilise le SDR. Choisissez le périphérique et le canal, consultez **Capacités** puis vérifiez débit, bande, antenne, horloge, AGC, gains et options disponibles avant **Démarrer SoapySDR**. En réception, les commandes compatibles avec le réglage à chaud partent directement au pilote. Comparez consigne et valeur relue. Utilisez **Relire les valeurs** et **Diagnostic** en cas de refus. Si le pilote exige une réouverture, terminez la capture avant **Redémarrer SoapySDR**.

Contrôle facultatif du bord 8C sur station, à débit, bande et gain identiques. À **200,100 MHz**, recherchez la même marche vers **+28 kHz**. Si elle reste à +128 kHz, contrôlez la fréquence relue et la chaîne FI. Revenez ensuite à l’accord souhaité. Ce second accord reste à vérifier sur matériel.

Les essais de simulation et de relecture laissent la qualification physique ouverte. Le [parcours de démonstration](DEMO.md) et la [recette initiale](RECETTE.md) décrivent les références et leurs limites.

## 9. Contrôler le flux à 137 MHz

Si une erreur de chargement de **QtNetwork** est apparue, terminez toute capture, fermez complètement DeepSpaceDSP, puis relancez **Simulation.cmd** et sélectionnez **SoapySDR**. Un arrêt suivi d’un redémarrage du flux dans la même fenêtre laisse les DLL déjà chargées en mémoire. Vérifiez que le temps, le tampon A et la marge se mettent à jour.

### Accorder A et B

Reprenez les conditions de l’essai en **Exploration libre**, sans convertisseur. A et B sont à **137 MHz**, A reçoit **2 Méch/s**, B traite **2 kéch/s** en accord fixe. Cochez **A → Plus → Garder B en RF**. La marge de départ vaut **999 kHz** de chaque côté, soit la demi-bande de A diminuée de la demi-bande de B. Même avec une bande analogique de 8 MHz, le flux numérique de A couvre ici 2 MHz.

1. Sur A, choisissez le chiffre des **10 kHz**, puis montez d’un cran. A doit indiquer **137,010 MHz** après relecture du pilote. B reste à **137,000 MHz**, avec un écart IQ de **−10 kHz**. Redescendez A d’un cran.
2. Montez A de **1 MHz**. Les deux centres passent à **138 MHz** dès la relecture du pilote. Vérifiez **Écart IQ +0 Hz**, le redémarrage du cumul et l’absence de bandeau de confirmation. Avec une bande de 1,536 MHz, vous pouvez également partir de **A à 136,9 MHz** et **B à 137 MHz**, puis descendre A de **1 MHz**. Les deux cadrans indiquent alors **135,9 MHz** si le pilote applique exactement la consigne. [Voir le résultat sur pilote simulé](gui/accord137.png).
3. Pour déplacer seulement B, choisissez un chiffre à droite, par exemple **1 Hz**, puis montez d’un cran. A doit rester fixe. Le pas est indiqué au-dessus du cadran. Un pas de **100 GHz** est hors de portée dans cette bande. Vous pouvez aussi double-cliquer et saisir une fréquence complète.
4. En mode **Sonde ou balise**, réglez A et B à **137 MHz**. Si votre SDR couvre les deux fréquences, saisissez **437 MHz** dans A. Contrôlez le passage à la nouvelle fréquence sans demande de retour à 137 MHz. Faites le même essai en **Cumul B**. Le cumul de l’ancien segment doit rester dans **Résultats → Cumuls précédents**.

### Examiner une ligne sombre

- Dans A, avec une RBW de 1 kHz et une FFT de 1 ms sans recouvrement, deux lignes occupent 2 ms. Cliquez sur **Figer** et survolez la ligne. **FFT présente** donne sa puissance et, si possible, la différence avec les lignes voisines. Les hachures roses marquent une discontinuité de la vue. L’infobulle précise son origine connue. Un changement volontaire d’accord crée aussi une séparation entre segments.
- Ouvrez **Santé du flux**. Notez les compteurs avant et après le phénomène. **IQ manquants** indique le nombre de positions absentes lorsqu’il est connu. Une **rupture de durée inconnue** peut correspondre à un débordement SoapySDR. **FFT non affichées** concerne la file d’affichage. Consultez séparément **IQ non traités** et **IQ A non écrits**.
- Cliquez sur **Analyser le tampon IQ A** dès que possible. Le diagnostic utilise les dernières données contiguës, jusqu’à 2 s et 4 millions de paires, avant correction et décimation. **Figer** ne fige pas ce tampon. Vérifiez les heures de l’extrait, les suites de paires nulles, les baisses de 2 dB ou plus et leur espacement. Des compteurs à zéro seuls ne garantissent pas la continuité du matériel.
- Pour une vue moins sensible aux baisses brèves, essayez **Vitesse → Nombre de FFT par ligne → 15 FFT**. Ce réglage porte ici la ligne à 15 ms. Il modifie seulement la représentation. [Exemple réel à 200 MHz](gui/sante200.png) sur les deux dernières secondes de la session du § 6.

### Localiser le creux au milieu de B

1. Revenez à **137 MHz** sur les deux cadrans et gardez le même gain manuel, la même bande et la même RBW. Comparez des cumuls B de durée semblable, par exemple 30 s. Relevez plusieurs fois l’écart à **0 Hz** sur les IQ A dans **Santé du flux**. Avec 2 s d’IQ à 2 Méch/s, la mesure compare quatre FFT de 0,5 s aux deux bandes de 100 à 700 Hz de part et d’autre du centre. Le résultat varie avec le bruit et les raies voisines.
2. Hors capture, choisissez **A → Plus → Décaler A de 10 kHz et garder B en RF…**. Vérifiez **137,010 MHz** sur A, **137,000 MHz** sur B et **−10 kHz** d’écart. Le zéro matériel se trouve alors à **+10 kHz** du centre de B, hors de la vue de ±1 kHz. Attendez le nouveau cumul. Recommencez le diagnostic sur les IQ A.
3. Si le creux disparaît de B et persiste au zéro des IQ A, vérifiez en priorité la correction de composante continue du récepteur ou du pilote. S’il reste dans B, comparez les deux extraits IQ à la même fréquence radio. Une atténuation liée à cette fréquence ou au traitement de B reste possible. Revenez au centre initial et vérifiez que le phénomène se reproduit.

Pour conserver une trace, enregistrez **A** quelques secondes à chaque accord et clôturez chaque capture avant le changement. Conservez aussi les valeurs relues et les compteurs. Cela permet de confronter les IQ reçus au spectre de B à la même résolution.
