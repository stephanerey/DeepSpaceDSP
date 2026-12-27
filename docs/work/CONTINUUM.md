# Continuum · Mesures sur la voie A

Les traitements [continuum.py](../../deepspace/continuum.py) reçoivent les données d’entrée avant décimation. Interfaces examinées pour l’intégration, [Frame](../../deepspace/model.py), [FFT](../../deepspace/dsp.py), [PointingHistory](../../deepspace/telemetry.py), [persistance](../../deepspace/storage.py) et [présentation des mesures](../../deepspace/astro_ui.py). Les résultats ci-dessous concernent des injections synthétiques.

## Depuis une sélection IQ

Dans le waterfall, délimiter une séquence contenant deux plateaux ON encadrant un plateau OFF. Dans **Mesures**, ouvrir **Puissance A et plateaux ON – OFF – ON**. Placer les trois zones dans l’ordre du temps, à l’écart des mouvements et des phases de stabilisation. La commande de mesure enregistre le rapport et le profil dans une session d’extrait. Le menu **Simulation · continuum, transits et carte** affiche les jeux calculés de la recette.

- **M04**. La fonction `power_series` travaille sur un bloc continu d’entrée. L’appelant isole les segments et protège les frontières RF et de calibration. Le paramètre `seconds` est arrondi au nombre de points le plus proche. Seuls les intervalles complets sont retenus. Par défaut, la puissance pleine bande vaut la moyenne de |I+jQ|². Le paramètre `band_hz` accepte une ou plusieurs paires de bornes IQ semi-ouvertes en Hz. Une valeur vraie dans `mask` exclut le canal correspondant sur chaque intervalle. Les puissances de ces bandes sont intégrées par somme des densités bilatérales de la FFT rectangulaire multipliée par le pas fréquentiel. L’incertitude par intervalle est l’approximation idéale du radiomètre à bruit blanc.
- Les exclusions conservent les puissances d’origine. Elles couvrent l’écrêtage déclaré ou détecté sur les composantes normalisées à pleine échelle, les mouvements, la stabilisation, les éléments invalides et les zones hors plateau. Pour `on_off_on`, les étiquettes valent 1 pour ON, 0 pour OFF et −1 ailleurs. Les séries importées peuvent décrire chaque intervalle par des vecteurs de gains, de révisions RF, de centre, de configuration AGC, de bande ou de masque dans `Series.metadata`. Une différence entre plateaux ou un AGC actif invalide la comparaison. Un gain inconnu garde le résultat relatif avec `gain_verified=false`.
- Les deux moyennes ON sont interpolées à la date moyenne de OFF. L’erreur type des trois moyennes est propagée dans le rapport en supposant des sous-intervalles indépendants. Si un plateau ne contient qu’un point, son incertitude déclarée est utilisée lorsqu’elle existe. Une référence OFF non positive ne donne aucun rapport.

## Étalonnage et stabilité

**M05**. La fonction `level` rend le niveau de bande en dBFS et la densité moyenne en dBFS/Hz. Une référence de puissance connue permet de renseigner la correspondance avec les dBm et dBm/Hz. L’application du profil demande une chaîne et un gain identiques, l’AGC explicitement désactivé, la même largeur de bande, toute la plage centrée dans le domaine fréquentiel et une date comprise dans l’intervalle de validité. Une condition manquante maintient l’échelle relative. Le profil dispose d’un schéma JSON `level/1.0`.

```python
from deepspace.continuum import Calibration, level

ref = Calibration(chain="TEST", gain_db=10., low_hz=1.e6, high_hz=2.e6,
                  bandwidth_hz=100., start_s=10., stop_s=20., reference_fs=.01,
                  reference_dbm=-80., uncertainty_db=.3, source="injection simulée")
ref.save("niveau_test.json")
print(level(.1, 100., calibration=Calibration.load("niveau_test.json"),
            chain="TEST", gain_db=10., center_hz=1.5e6, at_s=15., agc=False))
```

**M06**. `stability` soustrait l’unité à la puissance divisée par sa moyenne valide. Pour chaque facteur entier, elle forme des blocs contigus disjoints à l’intérieur de chaque séquence valide. Une lacune réinitialise ce découpage. La variance d’Allan vaut la moitié de la moyenne des carrés des différences de moyennes adjacentes. Le fichier numérique conserve la dispersion, les effectifs de paires, la variance et le modèle idéal 1/√(Bτ). Une absence de paire donne une valeur indisponible. Ce calcul caractérise les variations de puissance. La stabilité fréquentielle des oscillateurs reste à qualifier séparément.

**M07**. `hot_cold` utilise les températures effectives des deux états, calcule Y et la température de bruit du récepteur. Les incertitudes indépendantes des puissances et des températures des charges sont propagées et restituées séparément. Le moteur rejette Y ≤ 1, Y − 1 inférieur ou égal à trois fois son incertitude et les températures incompatibles. L’ENR éventuel et les métadonnées de chaîne sont conservés. Une diode requiert des températures effectives calculées préalablement selon sa caractérisation, son adaptation et ses pertes.

## Transit et cartographie

**M10**. La fonction `contamination` compare au moins trois passages alignés, au même angle. Elle repère les écarts à la médiane des passages au moyen d’un seuil robuste de huit dispersions MAD mises à l’échelle. Ce détecteur vise les anomalies propres à un passage. La fonction `transit` reçoit le masque d’exclusion séparément. Elle calcule une moyenne par angle et initialise le fond affine à l’aide des deux régions externes ou de la sélection explicite `off_source`. Un ajustement conjoint du fond et de la gaussienne, pondéré par le nombre de points retenus, corrige l’effet des ailes sur la première estimation. Les incertitudes statistiques à un écart-type proviennent de la covariance ajustée. Un centre non résolu ou un bruit corrélé demande un contrôle supplémentaire.

Pour la projection, `Pointing.from_antrack` demande une origine UTC qualifiée pour les temps relatifs des IQ, un nom de cible et un mode réel ou simulé. Il conserve le retour azimut/élévation de l’antenne connu à chaque instant et rejette les états absents ou trop anciens. Le pointage reçu n’est testé ici qu’avec des trames simulées. Les coordonnées de commande ne remplacent jamais le retour. Pour les données déjà alignées temporellement, `Pointing` accepte des positions en degrés. `map_series` interpole uniquement entre observations valides de même génération, dans une durée bornée, sans extrapolation. Il faut dérouler l’azimut avant interpolation si la coupe franchit 360°.

La projection rectangulaire locale donne pour chaque cellule la moyenne, le nombre de mesures, la durée utile et le maximum entre l’incertitude propagée et l’erreur type observée. La coupe se lit directement dans les lignes ou colonnes de la matrice. Une cellule vide garde son masque, un compteur nul et des valeurs NaN de niveau, durée et incertitude. Le même regroupement accepte une série de puissances de raie déjà intégrées.

## Contrôles AC09 et AC10

```powershell
.\.venv\Scripts\python.exe -m deepspace.continuum
.\.venv\Scripts\python.exe -m pytest -q tests/astro/test_continuum.py --capture=tee-sys
```

Les [14 tests ciblés](../../tests/astro/test_continuum.py) ont réussi au premier passage sur Python 3.12.8 64 bits, NumPy 2.1.3 et SciPy 1.15.2. La graine PCG64 vaut 2026122695. Le [rapport JSON](../../proof/continuum.json) conserve les empreintes des IQ synthétiques et des passages bruités. Les [tableaux NPZ](../../proof/continuum.npz) conservent les puissances, masques, ajustements, résidus et cartes, lisibles avec `np.load(..., allow_pickle=False)`.

| Cas simulé | Résultat observé |
|---|---|
| ON–OFF–ON à gain fixe | 90 s utiles, 10 s de mouvements exclues, Y = 1,02 à mieux que 10⁻⁶, excès 2 %, +0,0860 dB |
| Changements de gain, bande, fréquence et masque | Comparaisons incompatibles refusées. Intervalle écrêté exclu, IQ d’origine intacts |
| Charges 300 K et 100 K | Y = 2, T_rx = 100 K à mieux que 0,01 K. Incertitude propagée de 0,50 K pour les incertitudes d’entrée déclarées |
| Stabilité sur 16 384 s, B = 10 kHz, trou de 10 s | Minimum de la variance d’Allan à 64 s pour le gain dérivant de +25 %. À 1 024 s, variance 1 772 fois celle du témoin stationnaire |
| Trois passages de −3° à +3° par 0,01° | Centre idéal +0,20°, hauteur 0,0200 et largeur 1,00°. Tolérances ±0,01° et ±2 % respectées |
| Passage contaminé en simulation bruitée | 50 exclusions détectées sur 50, aucun autre point écarté sur ce tirage |
| Trois passages avec bruit de dispersion 0,0008 | Centre 0,20086 ± 0,00171°, largeur 0,99810 ± 0,00427°, hauteur 0,019973 ± 0,000075, résidu RMS 0,000472 |
| Deux passages propres avec bruit | Centre 0,19983 ± 0,00203°, largeur 0,99847 ± 0,00515°, résidu RMS 0,000573 |
| Carte indépendante à trois observations par cellule visitée | 150 cellules vides sur 2 501, 7 053 s utiles. Test séparé de l’ordre des dates, des changements de génération et des lacunes |

L’outil interactif expose les sélections pleine bande et les sorties de simulation. Le choix de plusieurs bandes, les calibrations par profil et les nouvelles cartes passent par l’API Python. Le menu Mesures accepte également un transit CSV, une mesure de stabilité et des charges chaudes et froides. Les essais de station, les températures effectives de référence et la vérification d’une chronologie réelle de pointage restent ouverts.
