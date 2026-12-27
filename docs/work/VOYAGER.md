# Voyager 1 · Atelier d’accord et de suivi

Commencez par le [guide de test](GUIDE_TEST.md). Les deux lanceurs s’ouvrent depuis le dossier DeepSpaceDSP, sans prendre la main sur le récepteur. **Voyager1.cmd** fonctionne hors ligne. **VoyagerATA.cmd** permet de choisir une durée avant tout transfert.

## Voir l’effet du Doppler

| Réglage | Avec suivi | Accord fixe |
|---|---:|---:|
| Fréquence dans la bande A réduite, à t = 0 en simulation | +367,532 Hz | +367,532 Hz |
| Pendant 5 min | Table courbe, jusqu’à environ +251 Hz | Constante |
| Cumul dans B, 137 fenêtres synthétiques | Maximum local à 0 Hz | Maximum local à −17,395 Hz |
| Puissance au bin zéro / moyenne du fond | 5,07 | 0,94 |

[Vue corrigée](../../proof/atelier_table.png) · [Vue à accord fixe](../../proof/atelier_fixe.png). Ces chiffres décrivent la simulation déterministe de cinq minutes, graine 20201114. Les valeurs d’un maximum hors cible dépendent du bruit. L’objectif est de retrouver l’énergie près de zéro après correction. La trace prévue superposée au waterfall A est une prédiction graphique. Elle n’est pas une détection.

1. Attendez la fin de la lecture à ×50. La première FFT B dure 2,185 s de temps du fichier. Gardez **Cumul B** coché et cliquez sur **Zoom B ±25 Hz**. **Cadrer** rétablit toute la bande. Si vous désactivez le cumul, adaptez l’échelle dans **Réglages** pour les pics instantanés.
2. Alternez **Accord fixe** et **Suivre la table**. Chaque essai repart du début et restaure le pas de référence. **Loi et FFT** conserve la **Table en cours** lors d’une modification des autres paramètres. La fréquence manuelle et la pente proposées sont celles du début de la loi.
3. Le rapport affiché divise la puissance cumulée au bin zéro par la moyenne linéaire des bins entre 100 et 500 Hz de chaque côté. Le maximum est recherché entre −25 et +25 Hz. Ce sont deux mesures différentes. Aucun seuil de fausse alarme de la campagne AC07 ne s’applique à cet exercice.

## Passer aux IQ de Daniel Estévez

Le [premier scan du 14 novembre 2020](https://zenodo.org/records/4521217) est publié par Daniel Estévez sous [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Le [récit de l’observation](https://destevez.net/2021/02/voyager-1-single-dish-detection-at-allen-telescope-array/) et le [carnet de réduction](https://github.com/daniestevez/ata_notebooks/blob/main/Voyager-1/Voyager-1%202020-11-14.ipynb) détaillent le traitement. Le lanceur utilise l’antenne **4g**, voies **1x et 1y**, et le début du scan 1.

- **Choix 1** · 10 secondes. Transfert nominal de 76,8 Mo. Contrôlez l’ouverture, le nombre de fenêtres, les polarités et la lecture. Cette durée sert à vérifier l’import.
- **Choix 2** · 300 secondes. Transfert nominal de 2,304 Go. Vous conservez environ 18 Mo d’IQ dérivés pour les deux polarisations. La réduction se fait en mémoire par blocs. Les originaux complets ne sont pas écrits.
- **Q** quitte le lanceur. Un extrait déjà préparé se rouvre localement. Un échec de réseau ne crée aucune observation simulée de substitution. Une session partielle n’est pas écrasée. Pour refaire un import dans un nouveau dossier, utilisez les commandes ci-dessous avec un nom disponible.

Le lanceur s’ouvre sur **ATA 4g LHCP**. Le bouton **Témoin RHCP** réapplique la même table à l’autre combinaison. **Suivre la table** rétablit LHCP. Un écart de l’éphéméride, du repère de fréquence ou de l’heure de capture peut décaler le pic de plusieurs bins. En cas d’absence de pic, laissez ce résultat visible. Ne corrigez pas la table en vous servant de tout l’enregistrement puis en présentant sa relecture comme une confirmation.

### Fichiers et reproductibilité

Les commandes suivantes depuis PowerShell à la racine illustrent un import de **10 s avec transfert réseau**, puis sa relecture.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m tools.voyager --zenodo 10 --output 'sessions\Voyager-essai-10'
& $python main.py --atelier 'sessions\Voyager-essai-10'
& $python -m tools.voyager --measure 'sessions\Voyager-essai-10'
```

Le manifeste **session.json** enregistre la provenance, la transformation et la loi. **atelier.json** contient les mesures descriptives. Chaque préfixe IQ reçoit une empreinte propre. Le SHA-512 de l’original entier ne peut pas valider un extrait. Le lanceur vérifie les en-têtes par SHA-256 et contrôle les bornes de chaque réponse HTTP. Il refuse une réponse complète à la place du préfixe demandé.

Si les fichiers complets sont déjà disponibles, **Ouvrir** accepte aussi le profil historique SigMF 0.0.2 ATA Voyager 1. Donnez aux fichiers .sigmf-meta et .sigmf-data le même nom de base sans deux-points sous Windows. L’ouverture vérifie l’empreinte fournie avant le premier bloc. Une seule voie ouverte directement ne reconstitue pas la polarisation circulaire.

### Réglages vérifiables

| Paramètre | Valeur |
|---|---|
| Originaux ATA | 960 000 paires/s, centre 8 419 700 000 Hz, I puis Q signés 16 bits, petit-boutiste |
| Origine de la loi | 14 novembre 2020, 18 h 48 min 36,372171 s d’après les deux en-têtes. Le nom de fichier indique une heure différente. Le fuseau absent est supposé UTC pour cet exercice. Les IQ restent en temps relatif. |
| Filtrage | Moyenne retirée par blocs complets de 524 288 IQ. Décimation 8 × 4, extraction fixe à −5 200 Hz, décimation 8. Retard des filtres compensé dans l’origine de la table. Le bloc final incomplet est écarté. |
| Polarisation | Normalisation par RMS de chaque voie sur l’extrait. LHCP = (X − Y × exp(−i 131,25°)) / √2, signe plus pour RHCP. Le facteur commun ne change pas les rapports de puissance. |
| A dans l’atelier | 3 750 paires/s. Centre 8 419 694 800 Hz, FFT Hann de 1 024 points. C’est une sous-bande et le Doppler reste à appliquer. |
| B | Décimation 2, 1 875 paires/s, FFT rectangulaire **boxcar** de 4 096 points sans recouvrement, pas et ENBW de 0,457763671875 Hz. Même pas que 2 097 152 points au débit d’origine. |

La table [JPL Horizons](https://ssd-api.jpl.nasa.gov/doc/horizons.html) de vitesses radiales est archivée dans [ata_20201114.csv](../../tools/ata_20201114.csv). La requête OBSERVER utilise la cible −31 depuis Hat Creek Observatory (Allen Array), du 14 novembre 2020 à 18 h 48 min 36 s à 19 h 20 UTC, 200 intervalles et la quantité 20. L’interpolation est linéaire, la phase est l’intégrale continue de la fréquence.

Le repère d’entraînement est la fréquence corrigée publiée de **8 420 430 170,730469 Hz**, connue à l’avance. La loi dans A vaut ce repère moins le centre de la sous-bande, moins 8 419 700 000 × vitesse radiale en km/s / 299 792,458. La solution Horizons consultée utilise une trajectoire révisée depuis les travaux de 2021. Une différence de résidu reste possible.

**Limites** · L’exercice ne reproduit ni l’étalonnage polynomial de bande, ni l’intégration des deux antennes et des quatre scans du carnet. La polarisation opposée n’est pas un pointage OFF. Pour évaluer une détection indépendante, figez les réglages sur un intervalle d’apprentissage, réservez des observations inédites, incluez les passages défavorables et comparez la réduction au carnet. La simulation, le contrôle du transfert et une observation de station sont des preuves distinctes.
