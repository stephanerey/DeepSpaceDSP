# DSN · Recherche résiduelle et contrôles

Le moteur [search.py](../../deepspace/search.py) traite des IQ complexes contigus de la voie B. L’appelant découpe les segments aux pertes et aux changements de configuration. Les interfaces [FFT](../../deepspace/dsp.py), [Law](../../deepspace/model.py), [générateur de référence](../../deepspace/scenario.py), [qualification](../../deepspace/qualification.py), [candidat](../../deepspace/candidate.py) et [présentation](../../deepspace/research_ui.py) ont été examinées pour l’intégration.

## Carte et lecture de la mesure

Dans **Analyses**, ouvrir la recherche sur un extrait A. La branche de sélection corrige les données puis appelle `search` sur B. Les témoins utilisent les mêmes IQ d’entrée et la même configuration FFT. Le calcul à point fixé sur la portion réservée conserve l’hypothèse choisie sur la première partie. Le meilleur score d’une carte quelconque ne dispose d’aucun seuil global implicite.

Exemple numérique autonome depuis la racine du dépôt, avec l’interpréteur de projet.

```python
import numpy as np
from deepspace.search import search, interference, slope_step

fs, n = 64., 128
t = np.arange(4096) / fs
rng = np.random.default_rng(301)
x = (rng.normal(size=t.size) + 1j*rng.normal(size=t.size)) / np.sqrt(2.)
x += .4*np.exp(2j*np.pi*.01*t*t)
step = slope_step(fs, n, len(t)/fs)
slopes = np.linspace(-.02, .02, 9)
assert slopes[1]-slopes[0] <= step
result = search(x, fs, n, slopes, span_hz=8., noise_psd=1/fs)
print(result.best_hz, result.best_slope, result.measurement)
flags = interference(x, fs, n)
alternative = search(x, fs, n, slopes, span_hz=8., mask=flags.mask, noise_psd=1/fs)
```

- **F04 et D07**. Les fréquences sont les bins FFT dans une demi-largeur `span_hz`, les pentes triées incluent toujours zéro. Une pente positive est retirée avec une phase négative. L’origine `t0` vaut zéro par défaut au début de l’extrait. Le calcul s’effectue par blocs d’au plus 262 144 points ou une FFT entière si elle est plus longue. Les fenêtres complètes, sans recouvrement, sont sommées en puissance linéaire avant toute sélection. Une trajectoire sortant de la bande devient indisponible. `power` contient la densité moyenne par bin et pente, `count` ses effectifs. Les cartes de score par largeur sont ordonnées par pente, largeur, fréquence. `tests` compte les scores finis et `fft_cost` les FFT de recherche et de vérification de la mesure, cette dernière étant estimée à une passe complète. La grille proposée limite le déplacement résiduel à un demi-bin en fin de séquence lorsque la pente la plus proche reste à un demi-pas.
- **D09**. Une densité de bruit indépendante peut être fournie en FS/Hz. À défaut, le moteur estime le fond par moyenne arithmétique sur deux bandes latérales de 32 bins hors de la bande testée, avec une garde supplémentaire de trois bins. La moyenne arithmétique d’un ensemble fixé est sans biais pour du bruit blanc stationnaire, quel que soit le nombre de fenêtres. La sélection adaptative des témoins, le fenêtrage et les masques limitent cette interprétation. Les raies dépassant six fois la médiane des puissances cumulées et leurs voisins sont exclus du fond. Ce repérage de lobes proches est heuristique. L’absence de quatre bins par côté laisse les mesures de niveau indisponibles. Le maximum descriptif de la carte peut alors utiliser une échelle moyenne globale de secours.
- La puissance nette est la somme des densités diminuées du fond, multipliée par le pas fréquentiel. Les valeurs négatives sont conservées. Pour C et N₀ positifs, le C/N₀ en dB-Hz vaut 10 log₁₀(C/N₀). Le S/B en dB retranche 10 log₁₀(B) avec B égal au nombre de bins multiplié par le pas en Hz. Cette puissance est celle de la bande demandée. Utiliser une bande suffisante pour englober le lobe d’une porteuse décentrée ou apodisée. L’incertitude indiquée est l’erreur type empirique des puissances nettes par fenêtre, sous hypothèse d’indépendance. Elle ne corrige ni le choix du maximum, ni les erreurs instrumentales.
- Le score local d’une largeur sommée tient compte des corrélations entre bins de bruit blanc induites par la fenêtre via la transformée des poids au carré. Avec des effectifs inégaux, le minimum d’effectifs du groupe sert d’approximation. Une carte masquée ou un bruit estimé demande une nouvelle qualification statistique. `global_p` reste indisponible.
- **D10**. Le diagnostic optionnel conserve l’occupation de chaque bin et le plancher par fenêtre. Il propose des exclusions pour les impulsions, les variations de plancher et les raies persistantes. Le résidu nul est protégé par défaut. Les masques fixes sont déplacés à l’époque centrale de la FFT lors de la compensation. Les deux bins voisins sont écartés pour un décalage fractionnaire. Une raie balayant de nombreux bins au sein d’une FFT demande un masque plus large défini par l’opérateur. Les IQ originaux ne sont jamais modifiés.

## Poursuite et corrélations

**D08**. La classe indépendante `Tracker` détecte des pics visibles au-dessus d’un seuil fourni en puissance, estime leur fréquence par interpolation parabolique et leur largeur à mi-proéminence. L’association à coût minimal utilise la fréquence prédite avec une porte en Hz. Les positions aux croisements non résolus sont marquées ambiguës, puis les pistes manquantes passent par recherche et perte. Cette poursuite n’intervient pas dans la sélection de la carte.

**C01**. `replica` renvoie une projection complexe normalisée par la somme des poids. À fréquence de bin, sa puissance vaut la densité après mélange multipliée par l’ENBW. Une origine temporelle non nulle donne un facteur de phase connu. Le test d’un demi-bin sur 128 points rectangulaires a donné −3,92218 dB dans le bin central, conformément au noyau de Dirichlet.

**C02**. `spectral_shift` calcule le coefficient de Pearson par retard sur les paires non masquées avec recentrage propre à chaque chevauchement. Le signe positif correspond au déplacement du second spectre vers les hautes fréquences. Le résultat fournit la largeur à mi-hauteur, les effectifs et un drapeau d’ambiguïté. Ce drapeau signale un maximum en bord, une corrélation faible ou un autre maximum proche. Les deux translations injectées de −3,5 et +2,5 Hz ont été retrouvées sur des réalisations distinctes. Un motif périodique signale une ambiguïté.

## D11 · Qualification indépendante de la procédure à deux étapes

Le plan figé `MultiPlan()` utilise 512 IQ à 32 éch/s, un bruit complexe circulaire blanc de puissance connue 1, des FFT rectangulaires de 32 et 64 points, les pentes −0,03, 0 et +0,03 Hz/s, les résidus de −4 à +4 Hz au pas natif, les largeurs de 1 et 3 bins et aucun masque. Les 156 scores initiaux proviennent de la somme des puissances sur les trajectoires arrondies au bin le plus proche à mi-fenêtre. Plusieurs trajectoires peuvent coïncider à basse résolution. En cas d’égalité, le premier élément dans l’ordre pente, fréquence, largeur est retenu.

À chaque résolution, la meilleure trajectoire est reprise sur les IQ aux fréquences et pentes voisines par demi-pas. Les neuf positions sont calculées et seules celles dans le domaine prévu contribuent au maximum. La statistique finale inclut les scores initiaux et les affinages des deux résolutions. Le coût est de 240 FFT par réalisation, sans arrêt précoce. Le profil de la carte interactive est différent et doit conserver son statut exploratoire.

| Contrôle sur bruit seul | Valeur |
|---|---:|
| Calibration, 10 000 réalisations, graine PCG64 2026122691 | quantile 99,5 % par rang supérieur |
| Quantile au seul point fixé, zéro et FFT 32 | 2,974373 |
| Seuil figé du maximum de toute la procédure D11 | 5,617660 |
| Validation, 10 000 réalisations, graine PCG64 2026122692 | 47 dépassements stricts |
| Fréquence et intervalle de Wilson bilatéral à 95 % | 0,47 % [0,354 % à 0,624 %] |

Cette validation respecte la borne supérieure de 1 % sur ce plan exclusivement. Toute modification du bruit, du nombre de points, des durées, des masques, du domaine ou de la sélection exige de rejouer la procédure complète sur des données de qualification neuves. L’essai strict AC07 à 330 hypothèses conserve son propre seuil.

## Reproduction

```powershell
.\.venv\Scripts\python.exe -m deepspace.search
.\.venv\Scripts\python.exe -m pytest -q tests/dsn/test_search.py --capture=tee-sys
```

Les [14 tests ciblés](../../tests/dsn/test_search.py) ont réussi au premier passage sur Python 3.12.8 64 bits, NumPy 2.1.3 et SciPy 1.15.2. Ils comparent notamment les 165 scores de la carte à durée fixe au calcul indépendant AC07 sur trois injections de pentes distinctes. Le scénario D07 de 2 000 FFT synthétiques retrouve le résidu et la pente nuls malgré une première FFT dominée par un autre pic. Le test D10 retrouve le zéro après exclusion d’une raie fixe à +4 Hz et d’une impulsion. Le test D08 expose le croisement et les deux pertes.

[Paramètres, empreintes et intervalles D11](../../proof/d11.json) · [Statistiques par tirage](../../proof/d11.npz). Aucune validation sur capture de ciel réel ni en station. L’interface de recherche utilise la carte à une résolution. Les contrôles de poursuite, de corrélation, de masquage et le plan étendu sont accessibles par l’API Python et les tests.

## M02 · Témoins disjoints et repères de fréquence

La fonction `examine` accepte les paramètres facultatifs `off` pour les IQ A d’un pointage témoin et `off_rf` pour sa chaîne de conversion. Les entrées numériques, la fréquence centrale et le gain sont attachés à chaque `Frame`. Lorsqu’ils sont connus, déclarer la cible dans `frame.meta["target"]`, la polarisation dans `frame.meta["polarization"]` et la chaîne dans `RF`. Une désignation de pointage ne certifie pas la direction réelle de l’antenne.

```python
from dataclasses import replace
from deepspace.candidate import examine
from deepspace.dsp import Config
from deepspace.model import RF
from deepspace.timeline import simulation

on = next(simulation(seconds=8, block=160000, seed=351, session="on"))
off = next(simulation(seconds=4, block=80000, seed=352, session="off", amplitude=0.))
on = replace(on, meta={**on.meta, "target": "ON"})
off = replace(off, meta={**off.meta, "target": "OFF"})
rf = RF(on.center)
settings, report, data = examine(on, Config(), rf, [-2., 0., 2.], 100.,
                                  holdout=True, off=off, off_rf=rf)
print(report["qualification"], report["control_status"], report["off"])
```

La première moitié ON sélectionne le résidu et la dérive. L’analyse conserve ces valeurs et l’époque du premier centre du filtre. La seconde moitié ON est analysée après fixation de ce couple, sans nouvelle recherche. Son maximum local reste descriptif. Une reprise des mêmes indices, une copie intégrale des IQ de sélection sous d’autres indices ou une configuration incompatible rendent le contrôle irrecevable. Les branches active, fixe et à pente opposée partagent le même prétraitement protégé au zéro de A. La confirmation et le pointage OFF appliquent la même politique sur leurs propres IQ. Si la prédiction est une constante, la pente témoin décrit un balayage de deux bins sur la durée de sélection.

Le calcul OFF utilise autant de paires que la sélection ON et conserve les indices réels du témoin dans le rapport. Il applique la loi ON au même temps écoulé, indépendamment de la date civile du témoin. Il s’agit d’un test de présence sur la trajectoire instrumentale. Il ne prédit pas une trajectoire céleste à un autre instant. Les fenêtres, poids, exclusions et résolutions coïncident. `data["off"]` et `data["on_minus_off"]` sont des densités linéaires sur `data["hz"]`. `on_locked` et `off_locked` donnent les spectres supplémentaires après retrait du couple résiduel choisi sur ON. Leurs bins centraux fournissent les deux mesures au point figé. La différence signée reste disponible même négative.

Les contrôles de [controls.py](../../deepspace/controls.py) refusent une plage commune de la même acquisition, un chevauchement de simulation avec la même graine, un partage de mémoire ou une copie intégrale de la sélection ou de la moitié réservée. Ils comparent le débit, le centre, la voie, la source, le gain et les réglages déclarés, ainsi que les signes et OL lorsque la chaîne OFF est fournie. Une cible déclarée identique est rejetée. Les informations inconnues sont signalées sous `report["off"]["limitations"]`. Ces vérifications dépendent de la provenance disponible. Elles ne démontrent pas l’indépendance statistique de captures arbitraires. Le rapport conserve l’empreinte SHA-256 du flux témoin normalisé en complexe 64 bits, les indices, les références de session et les réglages nécessaires pour retrouver le fichier OFF d’origine.

La trace FI du maximum de A vaut `centre + σ × (f_A + u)`. L’inversion de chaque conversion de fréquence fournit sa trace RF. `data["if_hz"]` et `data["rf_hz"]` utilisent la branche corrigée. Les traces `fixed_if_hz` et `fixed_rf_hz` utilisent le maximum de l’extraction fixe. L’étendue de ces dernières est conservée avec la fiche. Si le centre est inconnu, seules les coordonnées relatives restent disponibles. La série `zero_psd` pour M03 donne la densité de chaque fenêtre au zéro corrigé, distincte du maximum.

**Interprétation.** L’indice descriptif de présence OFF compare la densité au point figé à vingt fois la médiane des autres bins hors ±3 bins. Il reste indisponible si le fond ne peut pas être estimé. Une contrepartie OFF signale une ambiguïté. Une étendue en FI inférieure ou égale à un bin appelle une vérification instrumentale. Aucun de ces indices ne suffit à attribuer un parasite. L’absence de contrepartie ne garantit aucune détection. La carte libre reste exploratoire. La compatibilité avec une sonde exige un critère global qualifié pour la procédure exacte, une confirmation indépendante et des contrôles instrumentaux.

### Banc ciblé

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/dsn/test_candidate.py tests/dsn/test_controls.py --tb=short --capture=tee-sys
```

Les [injections et cas négatifs](../../tests/dsn/test_controls.py) utilisent 64 paires/s, des FFT rectangulaires de 128 points et une grille de pentes de −0,01 à +0,01 Hz/s. Les 19 tests ciblés réussissent après correction de la sérialisation des traces de test pour une console CP1252.

| Épreuve synthétique | Résultat observé |
|---|---|
| Porteuse ON à 4 Hz, dérive +0,25 Hz/s, bruit indépendant OFF, graines 351 et 352 | Couple résiduel nul. Après pondération et exclusion, 15 FFT et 30 s utiles. Densités au point figé de 0,07976504 FS/Hz en ON et 0,00000787045 FS/Hz en OFF. |
| OL haut 8,5 GHz, σ = −1, déplacement amont +3 Hz | À 16 s, FI de 99 999 989 Hz et RF de 8 400 000 011 Hz. Les deux séries et les témoins sont retrouvés à la réouverture. |
| Parasite synthétique commun au zéro de A, graines 401 et 402 | Retrait de continu inhibé. Densité OFF de 0,07977719 FS/Hz, FI fixe, classement ambigu. |
| Décalage de +2 Hz sur la moitié réservée et de +3 Hz en OFF | Les maxima se déplacent. Le couple testé sur les deux témoins reste celui choisi sur ON. |
| Réemploi, cible identique, configuration, réglage ou durée incompatible | Refus explicite. Une copie de la première moitié ON sous de nouveaux indices est également refusée. |

Ces mesures sont limitées aux injections numériques. Aucun pointage ni parasite de station n’a été vérifié.
