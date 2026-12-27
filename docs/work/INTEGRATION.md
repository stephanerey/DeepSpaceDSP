# Intégration DSN et reprise

## Reproduire AC06 et AC08

Depuis la racine du dépôt, exécuter `.venv\Scripts\python.exe -m pytest -q tests/dsn/test_integration.py`. Le test de deux heures utilise des IQ synthétiques en fichiers temporaires, indépendamment de la vitesse réelle d’acquisition. Le [journal numérique](../../proof/integration.json) conserve les empreintes des données, les six mesures de bruit et un point de convergence à zéro par minute. La version utilisée du modèle est documentée dans `deepspace/scenario.py`.

| Fenêtre de 2 s | ENBW en Hz | Puissance moyenne à 0 % / 50 % | Nombre effectif à 0 % / 50 % | Variance observée / prédite à 0 % / 50 % |
|---|---:|---:|---:|---:|
| Rectangulaire | 0,500000 | 0,999930 / 0,999928 | 1 000 / 666,89 | 1,008 / 1,020 |
| Hann périodique | 0,750000 | 1,000065 / 0,999904 | 1 000 / 947,42 | 0,998 / 1,072 |
| Blackman périodique | 0,863379 | 1,000152 / 0,999869 | 1 000 / 984,20 | 0,995 / 1,069 |

AC06 utilise 1 000 fenêtres par configuration. L’oracle temporel est la somme des puissances IQ pondérées par le carré de la fenêtre, divisée par la somme des poids. L’écart relatif maximal de Parseval vaut 1,09 × 10⁻¹⁵, pour une tolérance de 10⁻⁶. Toutes les puissances intégrées sont à moins de 1 % de l’unité. Doubler uniquement la FFT laisse l’ENBW inchangée. À 50 % de recouvrement, la durée de l’union est de 1 001 s. L’estimateur empirique de variance est la variance des moyennes sur les bins de la grille naturelle. Les bins voisins peuvent être corrélés, en particulier avec Hann et Blackman.

AC08 utilise le tirage du chapitre 10, à 2 kéch/s, corrigé en phase. L’arrêt à l’indice 7 201 234 laisse une fenêtre incomplète. Le moteur repart au dernier état durable, à 7 200 000. Sur 3 600 fenêtres entières, l’écart L2 relatif au calcul NumPy direct vaut 1,12 × 10⁻¹¹ pour le spectre et 5,96 × 10⁻¹² pour la convergence à zéro. L’exclusion de [3 600, 3 660[ s laisse 3 570 fenêtres et 7 140 s. Les deux résultats publiés, la filiation et les deux jeux de poids sont relus. Un contrôle séparé simule un point de reprise tronqué en cours de décimation par dix, avec des FFT de 321 points et un recouvrement de 100 points. Reprise au bloc précédent à 28 006, puis relecture de 44 spectres identiques à la chaîne continue.

## Exploiter une capture

Le code suivant convient à une capture A de la démonstration par défaut ayant au moins deux secondes. L’appel à `save` ajoute une analyse à une session locale close. La première exécution crée le dossier des états de calcul. La suivante vérifie et réutilise les états compatibles.

```python
from pathlib import Path
from deepspace.storage import Reader
from deepspace.dsp import Config
from deepspace.integration import reduce_session

reader = Reader(Path("chemin_vers_ma_session"))
cfg = Config.load(reader.context["processing"])
job = reduce_session(reader, cfg, Path("travail/etats"))
print(job.resumed_at, job.cursor, job.warnings)
total = job.reduce()
print(total.count, total.useful_s, total.rejected_s)
for c in total.chunks:
    print(c.number, c.t0, c.t1, c.noise, c.quality)
original = job.save(reader)
job.save(reader, parent=original, weights={0: .5})
```

Le lecteur vérifie les empreintes IQ. Le cache est indexé par session, parties et empreintes, version, paramètres DSP, durée des tronçons et taille de lecture. Chaque bloc publie d’abord une archive numérique, puis le manifeste de bloc avec sa somme SHA-256. Un état incomplet laisse disponibles les blocs antérieurs. Les données archivées comprennent la phase de décimation via le prochain centre, les mémoires FIR, les FFT partielles, les indices des fenêtres, leurs puissances et la somme initiale à poids unitaires. La primitive du NCO est reconstruite à partir de la loi, de l’origine et de l’indice absolu. Les poids et masques modifiés sont ensuite recalculés sur ces puissances, dans une nouvelle analyse. Une modification de loi ou de filtre sélectionne un autre cache.

## Interpréter le cumul

- `integrate(rows, fft=cfg.b)` accepte des objets `Spectrum` d’un même segment et d’une même grille. Une fenêtre dupliquée à l’identique compte une fois. Toute contradiction est refusée. La fenêtre appartient au premier tronçon qui contient sa fin. Une exclusion `excluded=[(a,b)]` porte sur les indices sources absolus. Elle élimine toutes les fenêtres touchées, y compris les contributions du filtre.
- `weights={numéro: poids}` applique des poids de tronçon. Un tableau unidimensionnel accepte des poids par fenêtre. Dans `mask`, une valeur vraie exclut le bin considéré. Sans poids restant, la PSD vaut NaN. Le spectre de chaque tronçon reste consultable avant la pondération, avec sa médiane descriptive, ses événements et la dernière qualité de pointage disponible. Cette médiane seule ne qualifie aucun seuil de détection.
- Les modes `instant`, `sliding` avec `size`, `exponential` avec `tau` en secondes et `cumulative` agissent sur les puissances linéaires. L’exponentielle initialise chaque bin à sa première valeur valable et utilise 1 − exp(−Δt/τ) après chaque intervalle depuis la dernière valeur valide, lacune comprise. La moyenne glissante conserve les dernières fenêtres éligibles. Pour ce mode, la courbe fournie porte uniquement sur la tranche retenue.
- Pour chaque bin, le dénominateur de M_eff est Σa² + 2Σ aᵢaⱼρᵢⱼ² sur les paires distinctes i < j. Le coefficient ρ est le produit scalaire des fenêtres décalées, normalisé par l’énergie de la fenêtre. Le numérateur est (Σa)². Sous bruit complexe blanc circulaire, à poids et masques fixés, l’écart type estimé vaut PSD / √M_eff. Cette formule ne mesure ni incertitude de calibration ni taux global de fausse alarme. Utiliser `white_noise=False` pour désactiver ces estimations en l’absence de justification. En cas de recouvrement sans fenêtre connue, elles restent indisponibles.

La reprise persistante opère sur une session A de même époque et de même gain. Isoler les changements RF avant calcul. Le travail de cette passe conserve les contributions par fenêtre en mémoire pendant la réduction et sur disque pour la reprise. Le coût des PSD en float64 vaut environ 115 Mo par copie pour les 3 600 FFT de 4 000 points du protocole. Les comparaisons réalisées ici sont simulées, sans mesure de stabilité du récepteur.

## M03 · Superposer les événements à la reprise

Dans **Analyses**, ouvrir une fiche de recherche ou choisir **Intégrer ou reprendre la session**. Les onglets **Trajectoire**, **Résidu**, **Niveaux** et **Contrôle** datent chaque FFT à son milieu. **Convergence** date la contribution du cumul à sa clôture. Les deux dates proviennent des mêmes indices source avant et après reprise. L’onglet **Chronologie** expose les indices IQ et le temps relatif, y compris les motifs d’association refusée.

- Un trait ambre indique un gain, une zone rose une lacune de durée connue et un trait vert la fin de l’état durable retrouvé. Les courbes s’interrompent aux lacunes. Une perte de durée inconnue reçoit un trait sans largeur temporelle. Le journal de transport peut signaler le début du trou et l’écrivain sa fin. Le regroupement de ces deux déclarations évite le double comptage.
- Les erreurs en azimut et élévation restent des observations ponctuelles sur un second graphique dont le zoom temporel suit le premier. Un point manuel exige un indice IQ avec des erreurs angulaires explicites. Une publication Antrack exige une association enregistrée à cet indice, une horloge IQ qualifiée, le même identifiant de session Antrack, la même séquence et la même cible. Les états âgés ou signalés invalides restent des indications de suivi. Aucune mesure angulaire n’est interpolée ou empruntée à une source active.
- **Contrôle** compare le rapport maximum sur bruit au score local estimé par FFT au résidu zéro. Pour une FFT, le score vaut P(0) / bruit estimé − 1. Le bruit utilise la médiane des bins divisée par ln(2). Ce diagnostic dépend du modèle et du fond choisi. Il ne qualifie aucun seuil global. Les anciennes fiches sans puissance au zéro conservent uniquement leur diagnostic disponible.
- Dans une fiche, **RF et FI** exprime en hertz les écarts aux fréquences initiales de la branche corrigée. La branche d’extraction fixe utilise les mêmes références, indiquées sous le tracé. Cette convention préserve les écarts initiaux entre les deux branches. Une référence absente reste signalée inconnue. Les événements limités à la portion de confirmation ne sont pas projetés sur la sélection.
- L’[association temporelle](../../deepspace/history_plot.py) soustrait d’abord les indices entiers puis divise par le débit source. Elle écarte les produits secondaires, les autres époques ou segments, les temps d’écriture des fichiers et les événements sans segment lorsque plusieurs époques se recouvrent. Deux parties de même nom de segment avec des époques ou des origines incompatibles interdisent la superposition. Un repère de gain ne permet pas de cumuler des réglages incompatibles.

### Contrôle M03 sur données synthétiques

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_QPA_FONTDIR = "$env:SystemRoot\Fonts"
.\.venv\Scripts\python.exe -m pytest -q tests/dsn/test_history.py
```

[Six contrôles](../../tests/dsn/test_history.py) réussis en 2,09 s. À 512 éch/s, l’origine dépasse 2⁵³ et la capture débute à 4 s. La sélection conserve 39 fenêtres de Hann de 128 points. La lacune de 128 paires est visible de 6,5 à 6,75 s. L’interruption à 79 paires après 8 s impose de repartir de 8 s. Le calcul repris et le calcul continu rendent les neuf tableaux exactement égaux et les cinq événements aux mêmes dates. La [preuve numérique](../../proof/m03.json) conserve les indices et les empreintes des tableaux. La [capture hors écran](../../proof/m03.png) ajoute le repère de reprise aux événements.

Le premier contrôle de la fiche RF et FI avait soustrait une origine distincte pour chaque branche dans l’oracle. Cela annulait l’écart initial de 0,125 Hz du témoin. Une correction groupée a vérifié la restitution exacte des quatre séries absolues à partir des deux références imprimées et renforcé le contraste de la légende. Aucune tolérance élargie. Les contrôles portent sur le journal et l’affichage simulés. Ils ne mesurent ni la stabilité du récepteur ni la précision physique du pointage.
