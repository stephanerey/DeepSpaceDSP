# DeepSpaceDSP — Logiciels de référence et compléments radioastronomie

**Note de conception du 26 décembre 2026 · Complément à [l’inventaire v1.0](../specs/FONCTIONNALITES.md)**

**Décision de conception.** Conserver l’acquisition IQ et les deux ensembles spectre/waterfall A et B. Prélever aussi les données large bande, avant la décimation destinée aux sondes, pour alimenter la radiométrie et l’analyse des pulsars. Le choix du mode détermine ce que l’on intègre et ce qu’il faut enregistrer.

| Observation | Grandeur recherchée | Vue complémentaire la plus utile |
|---|---|---|
| Sonde spatiale | Énergie le long d’une trajectoire en fréquence | Carte décalage × dérive résiduelle et résultat avec/sans compensation |
| Écho EME | Puissance répartie sur la largeur de l’écho | Spectre centré sur l’écho prédit, largeur attendue et mesurée |
| Quasar radio-brillant, radiogalaxie | Faible excès de puissance large bande lors du passage dans le faisceau | Puissance en fonction de l’écart angulaire, passages superposés et référence OFF |
| Raie H I | Profil spectral corrigé de la réponse instrumentale | Température en fonction de la fréquence ou de la vitesse, avec spectre de référence |
| Pulsar connu | Excès périodique de puissance à une phase de rotation donnée | Profil intégré, phase × temps et phase × fréquence |

## 1. Écrans à examiner en premier

Chaque lien donne accès à un écran ou à une documentation du projet concerné. Les transpositions à droite sont des propositions pour DeepSpaceDSP. La comparaison repose sur les documents, figures et exemples publiés, sans essai comparatif sur le matériel du club.

| Référence et aperçu | Fonction observée | Transposition proposée |
|---|---|---|
| [SDR Console Analyser](https://www.sdr-radio.com/analyser) | Navigation dans une longue capture, historique, annotations et synchronisation de la lecture par clic. | Depuis un candidat dans B, retrouver l’instant et la fréquence d’origine dans A, puis relire les IQ autour de l’événement. Conserver un aperçu pour les sessions de plusieurs heures. **V08, I05, M01** |
| [Linrad · Wide Graph](https://www.sm5bsz.com/linuxdsp/run/widegr.htm) | Sélection à la souris et waterfall pouvant utiliser une FFT plus fine que le spectre principal. | Régler séparément la résolution des deux vues. Montrer sur chaque vue l’étape DSP, la durée de fenêtre et la durée couverte par une ligne. **V01–V06** |
| [MitraSETI · comparaison ON/OFF](https://github.com/deepfieldlabs/MitraSETI/blob/main/screenshots/waterfall_viewer.png) · [fonctions du bureau](https://github.com/deepfieldlabs/MitraSETI#desktop-app) | Waterfalls côte à côte, lignes de dérive, galerie de candidats. | Ajouter un mode de contrôle ON/OFF avec échelle commune. Le distinguer de la comparaison brut/traité sur les mêmes IQ. Chaque vignette ouvre les données sources. **V07, M01–M02** |
| [SDRangel · radiomètre](https://github.com/f4exb/sdrangel/blob/master/doc/img/RadioAstronomy_RadiometerGaussian.png) · [module Radio Astronomy](https://github.com/f4exb/sdrangel/blob/master/plugins/channelrx/radioastronomy/readme.md) | Ajustement sur un passage, mesures calibrées, spectromètre, cartes et suivi de capteurs. | Superposer le transit mesuré, le modèle et les résidus. Corréler une dérive du niveau avec la température du LNA, le gain et le pointage. **M04–M08, M10** |
| [PRESTO · résultat réel de Stockert, figure 2, page 3](https://astropeiler.de/wp-content/uploads/2017/12/Part3_3-Meter_Dish_Astropeiler_Stockert_Pulsar_Observations.pdf#page=3) · [PSRCHIVE, pdmp](https://psrchive.sourceforge.net/manuals/pdmp.html) | Profil replié, évolution par intervalle et sous-bande, optimisation des paramètres. | Afficher ensemble le profil et les deux cartes de phase. Une pente au fil du temps suggère une erreur de période. Un décalage dépendant de la fréquence invite à vérifier la dispersion. **PS01 à PS05** |

## 2. Méthodes de traitement à retenir

| Référence | Ce qu’on peut en tirer pour le projet |
|---|---|
| [turboSETI · exemple Voyager 1](https://github.com/UCBerkeleySETI/turbo_seti) · [analyse des séquences ON/OFF](https://turbo-seti.readthedocs.io/en/stable/find_event.html) | Après correction géométrique Antrack sur les IQ, chercher plusieurs pentes résiduelles dans les puissances temps-fréquence. Revenir aux IQ pour affiner les meilleurs candidats. **Conserver la pente résiduelle nulle** après compensation, même si un filtre de recherche SETI peut la rejeter dans un autre contexte. |
| [Daniel Estévez · Voyager 1 à l’Allen Telescope Array](https://destevez.net/2021/02/voyager-1-single-dish-detection-at-allen-telescope-array/) | Comparer les résultats par scan et par polarisation, puis avec et sans compensation. La publication renvoie au notebook et aux données. C’est un cas de validation du traitement sur IQ, complémentaire de l’exemple de recherche sur spectrogramme de turboSETI. |
| [setigen · injections](https://setigen.readthedocs.io/en/main/getting_started.html) | Ajouter des traces contrôlées dans un spectrogramme réel pour tester la détection. Prévoir aussi des injections dans une copie des IQ pour tester les filtres, la phase et la décimation en amont. **D13** |
| [WSJT-X · Echo Graph, figure 2](https://wsjt.sourceforge.io/Echo_Mode_in_WSJT-X_2.6.0.pdf) | Mesurer l’énergie sur la largeur attendue de l’écho, indiquer l’écart de fréquence et la bande de référence du S/B. Conserver le spectre et l’évolution par cycle. **M09** |
| [DSPSR](https://dspsr.readthedocs.io/en/latest/manuals/dspsr.html) · [PSRCHIVE, pazi](https://psrchive.sourceforge.net/manuals/pazi/) | Prévoir des profils repliés à partir d’une prédiction temporelle, des exclusions réversibles par canal et intervalle, et des échanges PSRFITS. Le format SIGPROC filterbank facilite les comparaisons avec PRESTO. |
| [Murmur d’I0NAA · mode pulsar, page 12](https://dses.science/wp-content/uploads/Science/Training/MurmurManual.pdf#page=12) | Préparer dans StationOps une liste de cibles selon gain, bruit, bande exploitable, durée et visibilité. DeepSpaceDSP renvoie le niveau obtenu, la bande effectivement utilisée et la durée valide. |
| [Virgo · exemple de rapport](https://github.com/0xCoto/Virgo) | Générer en fin de session une planche avec spectre moyen, spectre calibré, waterfall, puissance temporelle et distribution des niveaux. **E04, E06** |

## 3. Fonctions de radioastronomie retenues dans la v1.0

### Pulsars connus

1. **Conserver la résolution temporelle.** Former des canaux fréquentiels, calculer la puissance de chacun et conserver une série horodatée à cadence rapide. Les horodatages et masques de pertes restent valables à travers les fichiers. Le waterfall graphique peut être beaucoup plus lent.
2. **Prédire la phase de rotation au site.** Utiliser les paramètres datés de la source, la position de la station et l’époque des échantillons. Corriger l’effet du mouvement terrestre par un modèle de phase ou une conversion au barycentre. Éviter de compter le Doppler deux fois.
3. **Compenser la dispersion.** Aligner temporellement les canaux selon la mesure de dispersion (DM) avant de les sommer. Commencer par la dédispersion incohérente. Garder les IQ pour une correction cohérente ultérieure si la bande et la résolution le justifient.
4. **Replier et contrôler.** Cumuler les puissances de même phase de rotation, conserver des sous-intégrations, essayer une petite plage de périodes autour de la prédiction et contrôler sur des données séparées. Comparer les sous-bandes, les périodes voisines et le repliement sur deux tours. Une autocorrélation seule ne fournit pas ces contrôles.

**Premier essai proposé — B0329+54 à proximité de 1,4 GHz.** Sa période nominale est d’environ [714,52 ms](https://academic.oup.com/view-large/561191208). Sur deux heures, une erreur constante de 1 µs par tour décale le profil d’environ 10 ms. C’est davantage que la largeur à mi-hauteur d’environ 6 ms rapportée à [Stockert](https://astropeiler.de/wp-content/uploads/2017/12/Part3_3-Meter_Dish_Astropeiler_Stockert_Pulsar_Observations.pdf#page=7). Cette équipe a réussi plusieurs observations avec 3 m, une bande filtrée d’environ 50 MHz et une résolution de 218 µs. La dispersion était peu discriminante dans ce cas. La faisabilité avec une parabole de 4,3 m dépendra du bruit système, des interférences et de la bande réellement exploitable.

**Exemple de stockage.** Avec 256 canaux de puissance en float32 toutes les millisecondes, deux heures occupent 7,37 Go par polarisation hors métadonnées. C’est une option pour rejouer le repliement et la dédispersion incohérente. Cette réduction supprime la phase RF. Conserver aussi des extraits IQ pour contrôler le traitement initial.

### Quasars et autres sources de continuum

Les fonctions M04 à M07 et M10 couvrent déjà la majeure partie de l’acquisition et des mesures. Ajouter des [balayages croisés](https://ned.ipac.caltech.edu/level5/March01/Andernach/Ander2.html), l’ajustement du fond hors source, la superposition des passages en coordonnées angulaires ou en temps sidéral et une incertitude sur le pic. Convertir en janskys seulement avec une calibration appropriée de la sensibilité de la station. Garder la puissance relative accessible.

**Essai progressif avec la parabole de 4,3 m.** Vérifier le traitement sur une source intense comme [Cygnus A](https://radio-science-institute.eu/radio_astronomy/continuum_observations/objects/cygnus_a.html), puis évaluer [3C 273](https://www.qsl.net/ct1dmk/raobs.html). Sur cette dernière, CT1DMK rapporte une variation de moins de 0,01 dB à 21 cm dans son installation. Le fond de ciel, les sources voisines, le gain et l’élévation devront être suivis à chaque passage.

## 4. Priorités proposées

- **Dès le socle** — prévoir une sortie large bande horodatée, la conservation des indices, une sélection temps-fréquence réversible et des masques d’interférences partagés. Préserver les deux affichages A et B demandés.
- **Premier complément radioastronomie** — radiométrie de transit et comparaison des passages, puis repliement d’un pulsar connu sur fichier avant l’essai en direct.
- **Après validation** — recherche aveugle de périodicités, dédispersion cohérente, transitoires isolés et traitement de deux polarisations synchronisées.


Le [PRD 1.0](../product/PRD.md) et la [matrice](../verification/MATRICE.csv) définissent le périmètre retenu et les réserves. Les liens externes ci-dessus ne sont pas requis pour travailler sur les données simulées.
