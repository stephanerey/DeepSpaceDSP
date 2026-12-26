# Exemple autonome · Signal de contrôle

Ce cas analytique ne fait intervenir ni matériel ni bruit. Les fichiers sont de petites données de spécification, sans code à exécuter. Ils permettent de vérifier d’abord un signe, une échelle, un index et une relecture. Le scénario de sonde bruitée et dérivante du chapitre 10 est distinct.

## Parcours des fichiers

1. Lire [session.json](cas_01/session.json) et le [registre des parties](cas_01/parts.jsonl). Vérifier que le premier index absolu 9007199254740993 est préservé exactement, y compris au-delà de 2⁵³. Les index internes en JSON sont des chaînes décimales. Dans le fichier SigMF, la capture commence à l’index de jeu de données 0.
2. Examiner les [métadonnées SigMF](cas_01/A-0001.sigmf-meta) et les [4 000 paires CF32](cas_01/A-0001.sigmf-data). Le motif I + jQ est 0,5, +0,5j, −0,5 et −0,5j, répété 1 000 fois. La taille attendue est de 32 000 octets. Vérifier le SHA-256 des données dans le registre et le SHA-512 dans les métadonnées.
3. À 2 000 éch/s, A présente un ton à +500 Hz. Avec OL bas à 8 300 MHz, centre SDR à 100 MHz et spectre direct, la RF synthétique vaut 8 400 000 500 Hz. La [translation](cas_01/analyses/CONF-A/analysis.json) à +500 Hz avec signe de mélange négatif le ramène à zéro. Laisser le retrait de continu désactivé.
4. Comparer au [résultat analytique attendu](cas_01/results/RES-A/measurement.json). Puissance normalisée de 0,25 soit −6,0206 dBFS, ENBW 0,5 Hz, durée 2 s. Aucune revendication d’UTC matériel, de C/N₀ ou de validation du logiciel. Le [journal](cas_01/events.jsonl) porte des temps relatifs.
5. Le [ReferenceEvent](ReferenceEvent.json) indépendant illustre une information de maintien autonome. L’heure de réception ne remplace jamais l’instant physique absent. Aucun appariement avec les données relatives n’est justifié.

## Cas négatifs à dériver sur des copies

Tronquer une paire, inverser I et Q, convertir un index en flottant, changer la version majeure, substituer une empreinte erronée puis simuler une date UTC manquante. Les incohérences doivent être explicites. Une absence d’UTC laisse la relecture relative possible et interdit toute prétention de synchronisation absolue.
