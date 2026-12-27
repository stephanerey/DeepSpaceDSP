# Tester DeepSpaceDSP en dix minutes

**A** montre les IQ reçus. **B** montre le canal extrait, après correction. La courbe donne la puissance par fréquence. Dans le waterfall, chaque ligne correspond à un intervalle de temps. La plus récente est en haut.

## 1. Vérifier le suivi sur une porteuse connue

1. Lancez **Simulation.cmd**, puis cliquez sur **Simulation** pour effacer une ancienne loi. Dans A, la porteuse part de +3 120 Hz et monte de 2 Hz par seconde. Le démarrage précalcule 24 secondes.
2. Dans B, cliquez sur **Cumul B**. La porteuse corrigée doit rester à **0 Hz**. La FFT dure 0,5 s et le pas vaut 2 Hz. Si la trace est hors cadre, cliquez sur **Cadrer**.
3. Dans **Loi et FFT**, gardez 3 120 Hz, mettez la dérive à **0** et validez. Le trait s’éloigne maintenant du zéro vers les fréquences positives. Remettez **+2 Hz/s** et vérifiez son retour. Chaque changement relance le cumul.
4. Cliquez sur **Réglages** dans B. Vérifiez le fond sombre, les libellés, les cases, les flèches et les onglets **Spectre** et **Waterfall**. Cliquez sur **Annuler**. **Figer** suspend le dessin de cette vue seulement.

## 2. Vérifier une capture et sa relecture

- En simulation, cliquez sur **Enregistrer**. Cochez **A** pour refaire les calculs, **B** pour conserver le signal corrigé et éventuellement **F** pour la voie filtrée à accord fixe. Validez, laissez passer 15 secondes puis cliquez sur **Clore la capture**. L’horizon affiché estime la place disque. Il ne programme aucun arrêt.
- Attendez **Clos**, puis cliquez sur **Revoir**. Essayez **Pause lecture**, puis **×1** et **×10**. Avec A, le signal doit revenir à zéro dans B sous la même loi. Pour comparer à F, utilisez **Relecture → Choisir la voie enregistrée A, F ou B**.
- Sélectionnez une ligne dans le waterfall B. Le repère doit retrouver le signal dans A. **Exporter** conserve la dernière FFT B d’intervalle affichée. Pour intégrer toute la session A, ouvrez **Analyses → Intégrer ou reprendre la session**.
- **Résultats attendus** · Pas de trou, de doublon ni d’écrêtage. Si un compteur de pertes monte, conservez la session et le journal. Essayez **Affichage → Débit soutenu**. Évitez tout cumul cohérent à travers une rupture.

## 3. Comprendre la marche à 200 MHz

Dans **Ouvrir**, choisissez le fichier local **sessions/20261227-145223-ae315f/session.json**. Cette capture réelle de 2,68632 s contient A seule. La relecture est rapide. Dans A, choisissez **Moyenne**, puis **Cadrer**. Le résultat reste affiché à la fin. L’origine des temps est celle du flux, environ 336 s au début du passage enregistré.

- À 2 Méch/s, la FFT A Hann de 2 000 points donne 1 kHz par bin. Le niveau passe de **−79,04 à −84,46 dBFS/Hz**, soit 5,42 dB entre les deux bandes. La plus forte chute entre bins se situe de +128 à +129 kHz. Aucune composante n’atteint la pleine échelle.
- Le bloc **DAB 8C** est centré à 199,360 MHz. Son bord supérieur vaut 199,360 + 0,768 = **200,128 MHz**. Son bord inférieur est hors écran. La présence de 27 périodes de 96 ms et des 76 intervalles de garde attendus par trame indique très fortement ce signal. On ne peut en déduire ni la station ni le codec. [Repère de l’Arcom](https://www.arcom.fr/radio-et-audio-numerique/radio-fm-dab/multiplex/bordeaux-33000) · [Paramètres du mode I, ETSI EN 300 401, tableau 43](https://www.etsi.org/deliver/etsi_en/300400_300499/300401/01.03.02_60/en_300401v010302p.pdf#page=169).
- Vérification facultative en direct, hors capture et avec un seul logiciel propriétaire du SDR. Sous **Sources → Récepteur, Bridge et Antrack**, choisissez **SoapySDR**. Gardez débit, bande et gain identiques. À **200,100 MHz**, recherchez la même marche vers **+28 kHz**. Si elle reste à +128 kHz, contrôlez la fréquence relue et la chaîne FI. Revenez ensuite à l’accord souhaité. Ce second accord n’a pas été effectué.
- Pour lire directement en MHz, activez **Réglages → Spectre → Axe RF ciel reconstitué** dans A, uniquement si les conversions sont connues. Ici, RF = 200 MHz + fréquence IQ. Pour des comparaisons de niveaux, préférez le gain fixe. L’AGC était actif sur cette capture.

[Voir la mesure agrandie](../../proof/spectre_8c.png) · [Consulter les chiffres](../../proof/diagnostic_8c.json). Le spectre de Welch recalculé et la moyenne affichée concordent à mieux que 5 × 10⁻¹⁴ dB. Le logiciel conserve la marche.

## 4. Régler la réception de Voyager 1

**Voyager1.cmd** ouvre un exercice de cinq minutes **simulées** en une dizaine de secondes, sans SDR ni téléchargement. Le profil de l’atelier est séparé. La porteuse injectée est volontairement plus facile à retrouver que celle de l’observation publique.

1. Laissez **Suivre la table** et **Cumul B** actifs jusqu’à la fin. Le zoom B montre ±25 Hz. Attendez environ **299,28 s utiles** pour 137 FFT complètes. Le maximum local est à **0 Hz**. La puissance de ce bin vaut environ **5,07 fois** la moyenne du fond.
2. Cliquez sur **Accord fixe**. Les mêmes IQ défilent à nouveau sans correction de dérive. La puissance au zéro descend à **0,94 fois** le fond. Le maximum se déplace. Cliquez sur **Suivre la table** pour recommencer.
3. Essayez ensuite **Loi et FFT**. Conservez **Table en cours**, changez uniquement la taille B de 4 096 à 2 048. Le pas passe de 0,458 à 0,916 Hz. **Suivre la table** restaure le réglage de départ.
4. Avec de vraies données, comparez aussi **Témoin RHCP** à la polarisation LHCP. Un maximum isolé ne suffit pas. Examinez deux intervalles séparés et la cohérence du résidu. La polarisation opposée provient du même pointage et ne remplace pas un témoin de ciel indépendant.

**Données réelles** · Utilisez **VoyagerATA.cmd** pour choisir explicitement un extrait du premier scan de Daniel Estévez. Le choix de 10 s teste l’import avec 76,8 Mo de transfert. Le choix de 300 s demande 2,304 Go pour les deux voies. Les sessions compactes sont réutilisées aux démarrages suivants. Ne saisissez pas la fréquence d’émission de la sonde comme fréquence d’accord du SDR. Les réglages, transformations et limites sont précisés dans la [fiche de l’atelier](VOYAGER.md).

## 5. Poursuivre les essais

**Analyses → Simulation DSN · deux heures** donne les témoins numériques. **Mesures** propose notamment les transits, la raie H I, les échos et le repliement d’un pulsar simulé. Le [parcours détaillé](DEMO.md) et la [recette](RECETTE.md) décrivent les tests disponibles et les points encore à qualifier.
