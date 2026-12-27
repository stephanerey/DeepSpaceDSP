# Pulsars connus · PS01 à PS05

## Relire le contrôle AC12

Depuis le dépôt, exécuter `.venv\Scripts\python.exe -m pytest -q tests/astro/test_pulsar.py`. Le test complet produit le [rapport](../../proof/ac12.json) et les [tableaux numériques](../../proof/ac12.npz). Dans l’application, choisir **Simulation · pulsar et contrôles** dans le menu des mesures. Les profils et les cartes sont en puissance relative. Aucune éphéméride de B0329+54 ni donnée de station ne participe à cet essai.

| Contrôle sur injection | Attendu | Résultat |
|---|---|---|
| Dispersion idéale des centres d’impulsion | Au plus 1 ms après correction | 15,886034 ms avant, 0,996227 ms après |
| Deux moitiés temporelles | Pics séparés d’au plus une case | 76 et 76 sur 256, indexation depuis zéro |
| Deux sous-bandes disjointes | Pic au même endroit | 76 et 76 |
| Modèle de période allongée de 5 µs | Environ −20,48 ms sur 4 096 tours | −20,504 ms par ajustement du décalage sur 32 sous-intégrations |
| Perte et parasite injectés | 1 s et un canal | [1 200, 1 201[ s, canal 73 détecté et exclu |
| Contrôle numérique indépendant | Même profil à 10⁻⁶ en norme L2 relative | Écart nul sur ce tirage |

L’impulsion a une largeur à mi-hauteur de 6 ms et son maximum est à la phase 0,30. La simulation représente 4 096 tours à 0,71452 s, 2 926 674 instants à un pas de 1 ms et 256 canaux de 1 300 à 1 500 MHz inclus. La graine NumPy est 26122612. Le fond est uniforme entre 0,85 et 1,15, l’excès au pic vaut 0,6 et le parasite ajoute 20 au même canal. Ce bruit pédagogique ne modélise aucune sensibilité de récepteur. Les 749 228 544 puissances sont générées par blocs de 16 384 lignes avec 16 lignes d’avance. Le SHA-256 est celui des puissances float32 avant masquage, temps en premier.

### Phase, retard et masquage

Le modèle de période utilise `Model(period_s, dm)` en phase relative par défaut. Pour une loi topocentrique datée, préciser `frame="topocentric"`, le site, la position, le nom, l’époque MJD, le domaine de validité MJD, la provenance et la dérivée de période. Le filtre doit alors fournir un instant MJD et le même site dans `series.meta["site"]`. La phase intègre l’inverse de la période linéaire. Les modèles absents, périmés et les périodes barycentriques sans prédiction apparente au site sont refusés. Aucun mouvement terrestre supplémentaire n’est appliqué.

Le retard utilise le coefficient 4 148,808 du chapitre 17 avec DM de 26 pc·cm⁻³, fréquences en MHz et référence au sommet de bande. Le calcul avance les basses fréquences du nombre entier de pas le plus proche, avec les demi-pas arrondis vers le haut. Un échantillon manquant est de poids nul, sans bouclage artificiel. Une seconde dédispersion est refusée. Le contrôle idéal compare les centroïdes des 256 canaux d’une impulsion isolée sans bruit. L’étalement maximal estimé dans un canal est de 0,0770 ms pour une largeur égale à l’espacement des centres.

Le canal perturbé est identifié sur les 4 096 premières lignes par l’excès de sa médiane par rapport aux médianes de bande. Le seuil vaut huit écarts robustes, estimés par 1,4826 fois l’écart absolu médian. Il s’agit du réglage de cette injection. Les instants de la perte sont explicitement masqués. Les 4 096 tours ont chacun une couverture au moins partielle. Le temps utile après correction vaut 2 925,690 s pour les instants ayant au moins un canal de poids positif. Aux bords de la perte les retards décalent les masques entre canaux. Les poids par phase et par canal restent nécessaires pour interpréter ce chiffre.

### Comparaison des réductions

La chaîne principale avance les puissances canal par canal, détermine les rotations en précision double, puis cumule par produits matriciels creux et histogrammes de phase. Pour isoler l’effet du modèle erroné, elle applique les deux périodes aux mêmes puissances corrigées. Le glissement est ajusté sur la différence des centroïdes dans la fenêtre de phase prédéfinie de 0,24 à 0,34 tour. Une période plus longue place progressivement les impulsions à des phases plus précoces.

La seconde implémentation dans `run_ac12` relit les mêmes puissances brutes. Elle forme directement les sommes pour les groupes de canaux à retard identique, calcule séparément les poids, puis utilise des phases entières exactes, 17 863/25 millisecondes par rotation. Elle n’appelle ni `dedisperse`, ni `Model.rotations`, ni le moteur de repliement. Cette comparaison porte sur la réduction des mêmes entrées. La confirmation temporelle repose sur deux moitiés disjointes à période fixée.

PRESTO, DSPSR et PSRCHIVE ne sont pas disponibles dans l’environnement vérifié. Il reste à comparer un même fichier avec une de ces chaînes en alignant le sens des canaux, le sommet de bande, l’arrondi du retard, les masques, la datation et l’origine de phase. Une comparaison station exige aussi la bande réellement exploitable, les références de temps et la prédiction du pulsar au site.

## Filtrer et replier ses propres données

```python
from deepspace.filterbank import read_fil
from deepspace.pulsar import Model, fold, refine_period

series = read_fil("observation.fil")
model = Model(period_s=0.71452, dm=26)
raw = fold(series, model, correct=False)
aligned = fold(series, model)
best, scores, confirmation = refine_period(
    series, model, [.714515, .714520, .714525], split=len(series.power)//2
)
```

Remplacer les valeurs pédagogiques par les paramètres de l’observation. La recherche locale sélectionne la période sur la première partie uniquement, puis replie la seconde avec le choix figé. La sélection se fait sur l’excès du maximum par rapport à la médiane des cases. Aucune probabilité globale de fausse alarme n’est associée à ce score.

Pour une entrée IQ, `channelize(frame, channels=256, average=1, rf=None)` calcule des FFT rectangulaires non recouvrantes sur la voie A avant le mélange des sondes. La somme des puissances par canal restitue la puissance moyenne de la fenêtre. La cadence est de `channels * average / fs` secondes. Utiliser `ChannelBank.push(frame)` pour préserver les résidus entre blocs. Les limites de continuité sont exposées par `bank.breaks`. Aucune fenêtre n’utilise des échantillons de part et d’autre d’une rupture. La simulation AC12 injecte directement les puissances, sans nécessiter un SDR de 200 MHz de bande.

Le profil SIGPROC est mono-IF à canaux régulièrement espacés. Il conserve le signe de `foff`, le centre du premier canal en MHz, la cadence en secondes et le MJD de début s’il est disponible. L’import accepte des valeurs 8 ou 16 bits non signées et 32 bits flottantes. L’export `write_fil(path, series)` écrit les puissances float32 et un fichier compagnon `.fil.weights.npz` lié par empreinte. Déplacer les deux fichiers ensemble. Un fichier externe sans ce compagnon a des poids unitaires et le champ `weights_provided` faux. Le test fournit aussi un en-tête construit indépendamment et un cas de fichier tronqué. La description du profil s’appuie sur [le code SIGPROC de PRESTO](https://github.com/scottransom/presto/blob/master/src/sigproc_fb.c) et [l’interface filterbank SIGPROC](https://github.com/SixByNine/sigproc/blob/master/src/sigproc/filfile.hpp). L’interopérabilité sur de véritables captures reste à éprouver.


## PS02 · Régularité, pertes et provenance temporelle

Pour un extrait A réparti entre plusieurs blocs, appeler `channelize_series(frames, channels=256, average=1, rf=None, mask_channels=())`. La première paire du premier bloc définit l’origine de la grille. Une perte interrompt la fenêtre courante. Chaque fenêtre qui contient au moins une paire manquante reçoit une puissance de remplissage nulle et un poids nul sur tous les canaux. Le traitement reprend à la prochaine frontière de cette grille. L’intervalle réellement absent reste inscrit dans `meta["gaps_iq"]`, en indices absolus semi-ouverts. Les changements de gain, de site ou d’horloge exigent des réductions séparées.

```python
from deepspace.filterbank import channelize_series, write_fil, read_fil
from deepspace.timeline import simulation

frames = simulation(seconds=1, block=997, gaps=[(4250, 4450)])
series = channelize_series(frames, channels=64, average=2, mask_channels=[7])
filtered = series.masked(gaps=[(40, 42)])
path = write_fil("controle-filtre.fil", filtered)
restored = read_fil(path)
assert restored.weights[40:42].sum() == 0
assert restored.weights[:, 7].sum() == 0
```

Le masque ajouté par `Series.masked` se superpose aux poids existants et conserve les puissances originales. Les intervalles sont exprimés en lignes de la série et les canaux sont indexés depuis zéro, dans l’ordre réel du fichier. `channelize_series` matérialise la matrice de l’extrait demandé. Pour un flux continu, `ChannelBank` conserve uniquement le résidu entre appels et signale les ruptures à l’appelant.

Le MJD correspond au centre du premier ensemble de paires moyennées, soit un retard de (N − 1)/(2 fₛ) secondes pour N paires. L’identifiant de site, le domaine temporel, la révision d’horloge et l’incertitude restent dans les métadonnées. Le profil externe sans fichier compagnon considère un MJD déclaré comme `file_utc`, à confirmer avant l’emploi d’une prédiction de site. Un fichier sans MJD reste relatif. L’import refuse les drapeaux de barycentrage, les données entières signées, les déclarations inconnues et les masques de dimensions étrangères. L’extrait `series.slice(a,b)` met à jour le MJD et les indices source.

## PS02 et PS05 · Comparaison indépendante avec sigpyproc

Le banc [check_filterbank.py](../../tools/check_filterbank.py) s’appuie sur [sigpyproc](https://github.com/FRBs/sigpyproc3) 2.0.0, installé dans un répertoire local distinct de l’environnement principal. Rejouer le test AC12 du début de cette fiche pour créer ses deux fichiers de référence s’ils ne sont pas présents. Depuis la racine du dépôt sous Windows 64 bits, initialiser les dépendances facultatives puis lancer le banc.

```powershell
uv pip install --quiet --link-mode copy --python .venv\Scripts\python.exe --target .local/psref --only-binary=:all: sigpyproc==2.0.0 numpy==2.1.3
.\.venv\Scripts\python.exe -m tools.check_filterbank
.\.venv\Scripts\python.exe -m pytest -q tests/astro/test_filterbank.py tests/astro/test_pulsar.py
```

- **Échanges de fichiers.** Le lecteur du projet retrouve les puissances d’en-têtes tiers de 8, 16 et 32 bits. Dans l’autre sens, `FilReader` restitue exactement 8 192 lignes de 16 canaux exportés en flottants 32 bits, avec un pas de −12,5 MHz et une cadence de 1/1 024 s. Les 8 177 lignes de dédispersion commune concordent exactement à DM 26. Sur un contrôle à DM nul de période 0,125 s, la méthode publique `FilReader.fold` retrouve exactement la carte phase × temps et le pic en case 31 dans les deux bandes et les deux moitiés. Ces essais de fichiers utilisent des séries synthétiques. Les masques compagnons restent propres au projet.
- **Injection AC12 intégrale.** Le générateur reproduit par blocs les 749 228 544 puissances non corrigées. Le SHA-256 concorde avec le rapport original. La référence externe calcule les retards entiers par `Header.get_dmdelays` avec une référence explicite à 1 500 MHz. Son noyau `sigpyproc.kernels.folding.fold` dédisperse et replie les puissances masquées, puis les poids séparément. Chaque sous-intégration utilise ses propres bornes. Les seize lignes d’avance nécessaires aux basses fréquences sont reportées entre les blocs. À la fin de l’observation, les points absents ont un poids nul.
- **Origine des cases.** Le noyau tiers arrondit à l’entier le plus proche. La réduction du projet regroupe par borne gauche. Pour éviter une dérive de période due aux arguments flottants 32 bits, la comparaison à accélération nulle emploie 25 unités par milliseconde et 17 863 par rotation. L’indice initial du noyau est décalé de 15 732 échantillons, suivi d’une rotation inverse de cinq cases modulo 256. Ce choix découle de la congruence `(15732 × 25 × 256) mod 17863 = 8932`, qui compense le demi-bin sur cette grille rationnelle. Il ne dépend pas de la position de l’impulsion observée. Le contrôle par la méthode publique sur la période de 0,125 s n’exige aucune adaptation.

| Grandeur AC12 | Comparaison au noyau tiers |
|---|---:|
| Retards des 256 canaux et couvertures par cellule | Identiques |
| Canal masqué et sous-intégration de couverture minimale | 73 et 13 |
| Pic des deux moitiés et des deux sous-bandes | Case 76 dans les quatre cas |
| Écart L2 relatif du profil moyen | 7,19 × 10⁻¹⁰ |
| Écart L2 relatif de la carte phase × temps | 2,84 × 10⁻⁹ |
| Écart L2 relatif de la carte phase × fréquence | 9,37 × 10⁻⁹ |
| Écarts L2 relatifs des moitiés et des sous-bandes | 8,64 × 10⁻¹⁰ et 8,54 × 10⁻¹⁰ |

Les cellules sans couverture sont comparées par leur masque de validité avant le calcul des écarts. La tolérance de 10⁻⁶ s’applique aux cellules valides. Voir le [rapport tiers](../../proof/filterbank_control.json), les [tableaux indépendants](../../proof/filterbank_control.npz) et les [essais de cadence et de masquage](../../tests/astro/test_filterbank.py). La comparaison porte sur la dédispersion, le repliement et les échanges SIGPROC. La canalisation de véritables IQ de station, le modèle topocentrique instrumental et la comparaison demandée à PRESTO ou DSPSR restent à effectuer.
