# Conservation et relecture des IQ

## Profils de fichiers

Les fonctions du module `deepspace.formats` reçoivent des chemins locaux. Une paire interne contient I + jQ. Les bornes absolues sont des entiers en mémoire, des chaînes de chiffres dans le manifeste. Une paire CS16 se normalise par 32 768. La sortie entière refuse le dépassement de gamme. Utiliser CF32 pour les données simulées non bornées.

| Format | Lecture et écriture vérifiées | Limites |
|---|---|---|
| SigMF | v1.2.6, une voie complexe, `cf32_le`, `ci16_le`. Le jeu de données commence à zéro. `iter_sigmf` parcourt les captures successives par blocs. Les annotations sont accessibles dans `frame.meta["sigmf"]`. | Les fichiers de session ont une capture par partie. Pas de jeu externe ni d’en-tête intercalé. |
| HDSDR | Profil RIFF stéréo, PCM signé 16 ou flottant 32, I à gauche et Q à droite. Bloc binaire `auxi` de 164 octets. Centre entier sur 32 bits. | Une date SYSTEMTIME sans fuseau reste informative. Les autres variantes `auxi` et RF64 sont refusées. |
| SDR++ | Même encodage stéréo, centre tiré du champ entier suivi de Hz dans le nom `baseband_…`. Le lecteur accepte un nom libre si la variante est déclarée. | Sans fréquence dans le nom, le centre reste inconnu. La date du nom ne garantit aucun fuseau. |
| Brut | `read_raw(path, fmt="CS16", order="IQ", endian="little", fs=2000)`. CF32, QI et big endian également admis. Le format déclaré est archivé dans `meta["declaration"]`. | Lecture d’extraits en mémoire, débit obligatoire. Centre et UTC facultatifs. |

Le profil binaire retenu pour les essais HDSDR suit la [structure publiée par SDRangel](https://github.com/f4exb/sdrangel/blob/master/sdrbase/dsp/wavfilerecord.h). La convention par nom suit [l’enregistreur SDR++](https://github.com/AlexandreRouma/SDRPlusPlus/blob/master/misc_modules/recorder/src/main.cpp) et [son lecteur](https://github.com/AlexandreRouma/SDRPlusPlus/blob/master/source_modules/file_source/src/main.cpp). Les tests WAV comparent les exports à SciPy et contrôlent les entrées avec `wave`, `struct` et libsndfile. La qualification croisée ci-dessous distingue les profils de fichiers des applications de bureau. Les limites de ce profil s’appliquent aux choix d’export. La taille maximale de partie RIFF par défaut est 2³¹ − 1 octets. La fonction renvoie tous les chemins produits.

Les lectures `iter_wav(path, variant=None, block=65536, start=0, stop=None)` et `iter_sigmf(path, block=65536)` livrent des blocs IQ sur la grille source. Les bornes WAV sont semi-ouvertes. Un RIFF trop long pour son champ de taille de 32 bits est refusé avec un diagnostic de découpage à la source. `frame.meta["missing"]` indique l’absence du centre ou de l’UTC. Le domaine `file_utc` signifie qu’une date a été déclarée dans le fichier ou à l’import. Sa précision instrumentale reste inconnue. Une sélection SigMF déplace l’ancre temporelle sur la première paire conservée et recadre les annotations à l’intersection des intervalles. Les annotations ponctuelles situées exactement à la borne finale sont exclues.

## Enregistrer deux produits et naviguer

Dans le répertoire du projet, enregistrer le code suivant dans un script de travail puis l’exécuter avec l’interpréteur du projet. Le nom de session doit être libre à chaque exécution.

```python
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from deepspace.dsp import Config, Engine
from deepspace.timeline import simulation
from deepspace.storage import Writer, Reader, Replay, estimate
from deepspace.formats import write_wav

path = Path("sessions") / uuid4().hex
config = Config()
engine = Engine(config)
context = dict(provenance="simulation", processing=asdict(config))
print(estimate(5, {"A": (20000, 8), "B": (2000, 8)}, free=10_000_000))
with Writer(path, context, rotate_s=2) as writer:
    for frame in simulation(seconds=5):
        writer.write(frame)
        _, _, narrow = engine.process(frame)
        if narrow is not None:
            writer.write(narrow, "B", config.factor)

reader = Reader(path)
print(reader.context, reader.events)
iq = reader.extract(39000, 41000)
player = Replay(reader, 39000, 41000, speed=4, loop=True)
first = player.poll()
print(write_wav(path/"extrait.wav", first, "SDR++", "cf32_le"))
player.close()
```

La fonction `estimate` renvoie les débits et volumes IQ par produit, le total en octets, le besoin majoré de 10 % et l’espace restant après cette marge. Chaque volume est arrondi à la paire entière supérieure. La durée disponible est indicative. Les journaux et tableaux de résultats ne sont pas inclus. À 2 Méch/s en CS16 et 2 kéch/s en CF32 pendant 8 h, les IQ représentent 230 860 800 000 octets, soit 253 946 880 000 octets avec marge. Les avertissements de capacité et d’absence de A se cumulent.

Les indices de `Reader.frames`, `Reader.extract` et `frame.first` restent sur la grille de A, même pour B. Pour B, utiliser `frame.meta["stride"]` et la durée `frame.count / frame.fs`. L’instant d’une paire d’indice source i est `(i - frame.origin) / (stride * frame.fs)`. Le rayon de filtre et la loi de translation figurent dans les métadonnées des sorties de `Channel`. Les données de la voie B seule ne permettent pas de reconstituer le spectre large bande ou de choisir une sous-bande hors du champ conservé.

Le lecteur par blocs conserve la configuration historique. Les changements de pointage se trouvent dans `events.jsonl` et sont restitués à l’indice correspondant, sans connexion au serveur courant. Les événements de qualité et les références supplémentaires peuvent être consignés avec `writer.event(indice, type_evenement, **champs)`. Pour une visualisation en boucle, appeler régulièrement `player.poll()` et contrôler `player.paused`. Après un saut par `player.seek(indice)` ou un retour au début, `player.generation` change. Le consommateur doit alors réinitialiser son cumul. Une extraction exige une plage continue et une identité unique. Passer `segment=` si plusieurs époques réutilisent des indices.

## Intégrité et reprise

Le manifeste initial reste dans l’état d’écriture jusqu’à la fermeture normale. Chaque partie est synchronisée avant publication de sa fiche SigMF puis de son entrée dans `parts.jsonl`. Une rotation ne réinitialise aucun consommateur. Les empreintes SHA-256 et SHA-512 des données sont recalculées à l’ouverture. Ce contrôle complet peut prendre du temps sur une capture longue. Les fonctions `extract`, `read_wav`, `read_sigmf` et `read_raw` matérialisent l’extrait demandé en mémoire. Pour l’IQ long, utiliser `Reader.frames`, `iter_wav` ou `iter_sigmf`.

Avant une sélection, `reader.availability(début, fin, produit, segment=...)` retourne un booléen et le motif éventuel. Le contrôle rapide porte sur les bornes, la continuité, l’identité et les attributs des fichiers concernés, taille, instant de modification et numéro de fichier. La lecture refait ce contrôle au début de chaque partie. Une autre partie intacte reste consultable après suppression de la première pendant la session. À la réouverture, `Reader` conserve le contrôle intégral des empreintes. En l’absence des IQ, `Catalog(path)` permet toujours de consulter le contexte, les annotations de `events` et les résultats de `results()` si ces fichiers restent présents. Ce catalogue en lecture seule n’atteste aucune intégrité des IQ.

Après interruption, `Reader(path, recover=True)` permet de consulter exclusivement les parties déjà closes et valides et le diagnostic `reader.warnings`. Une dernière ligne incomplète du journal est ignorée. La queue de données non publiée reste sur le disque. Toute partie publiée altérée reste une erreur. La dernière paire durable par produit est disponible dans `writer.last_durable`. Si le volume ne permet plus aucune écriture, le manifeste initial reste récupérable et le journal des parties fait foi. Reprendre dans une nouvelle session. Un résultat modifié s’ajoute à une session close avec `reader.save_analysis(settings, result, arrays, parent=identifiant)`. Conserver les paramètres complets, les poids et les exclusions et décrire les plages effectivement utilisées dans `settings["used"]`. La sérialisation des données numériques interdit les tableaux d’objets.

## Preuves

Les tests de `tests/rx/test_storage.py` exercent le cas analytique du PRD, les altérations de copies, le calcul du volume, les deux produits simultanés, la reprise après saturation de disque injectée, les limites de sélection et les exports. `tests/rx/test_chain.py` fait traverser la chaîne DSP aux fichiers segmentés et compare les captures en présence ou absence de consommation graphique. Aucun de ces tests ne requiert un récepteur.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/rx/test_storage.py tests/rx/test_interop.py tests/rx/test_chain.py
```


### I02 · Qualification croisée facultative

Le banc `tools/check_interop.py` utilise le [contrat des blocs de libsndfile](https://github.com/libsndfile/libsndfile/blob/master/include/sndfile.h) et la [bibliothèque SigMF de référence](https://github.com/sigmf/sigmf-python). Ces outils de qualification restent séparés de l’environnement d’exécution. Sous Windows 64 bits, depuis la racine du dépôt, initialiser une fois le répertoire local puis lancer la comparaison.

```powershell
uv pip install --quiet --link-mode copy --python .venv\Scripts\python.exe --target .local/i02ref --only-binary=:all: sigmf==1.2.6 soundfile==0.13.1 numpy==2.1.3
.\.venv\Scripts\python.exe -m tools.check_interop
```

Le rapport JSON sépare les signaux fabriqués sous `synthetic` des fichiers fournis en lecture seule sous `local_files`. Pour comparer une capture locale au lecteur tiers, ajouter `--wav <chemin>` pour chaque fichier. Le rapport ne contient ni chemin, ni nom, ni fréquence centrale, ni date d’acquisition, ni échantillons. Le condensat des canaux normalisés porte sur les valeurs flottantes 32 bits entrelacées I puis Q en petit-boutiste.

| Contrôle indépendant sur signaux synthétiques | Résultat observé |
|---|---|
| SoundFile 0.13.1, libsndfile 1.2.2, HDSDR PCM16 et float32 | 2 000 paires identiques par format dans chaque sens, bloc `auxi` de 164 octets contrôlé intégralement avec `sf_set_chunk` et `sf_get_chunk_data`. |
| Même référence, SDR++ PCM16 et float32 | 2 000 paires identiques par format dans chaque sens, débit, profondeur et fréquence nominale dans le nom contrôlés. |
| sigmf-python 1.2.6, `ci16_le` et `cf32_le` | 2 000 paires en entrée, 1 303 en sortie, égalité exacte, SHA-512 relu, annotation recadrée et UTC décalée de 2 ms. |

Le paquet Python 1.2.6 déclare la spécification embarquée 1.2.3 et remplace `core:version` en mémoire à la lecture. Le banc contrôle directement le JSON enregistré en 1.2.6 avant de confier la lecture des données à `fromfile`. La vérification du schéma concerne les champs communs gérés par ce paquet. Elle ne constitue pas une certification générale de SigMF 1.2.6.

**Contrôle distinct sur fichiers locaux existants.** Un WAV stéréo PCM16 à 500 000 paires/s, compatible avec la convention SDR++, contient 68 060 000 paires. Les deux canaux comparés par blocs à libsndfile sont strictement identiques sur la totalité du fichier. Le centre concorde avec le champ en Hz du nom. Le SHA-256 des canaux normalisés est `f0f804fecbde33b3964ad00c4d31de99a960a74b07d6374296e0f385484523e2`. Un second fichier RIFF dépassant la taille codable sur 32 bits a été refusé avant lecture des échantillons. Aucun de ces fichiers ni aucun extrait n’a été copié dans le dépôt.

La convention de nom et la structure RIFF ne prouvent ni le logiciel d’origine ni les conditions de réception. Aucune capture attribuable de façon vérifiable à HDSDR n’était disponible. La lecture des exports dans les applications de bureau SDR++ et HDSDR reste à observer sur les versions déployées.

## Contrôle du découpage du WAV local

La commande python -m tools.check_replay --wav <source> ouvre le fichier deux fois, en blocs de 65 536 puis de 20 003 paires. [Contrôle des 68 fenêtres](../../proof/rejeu_wav.json) après décimation de 500 kéch/s à 2 kéch/s, FFT Hann de 4 000 points. Les 1 039 et 3 403 blocs donnent les mêmes indices, dates et fréquences, avec écart spectral relatif nul. Chaque somme spectrale est aussi comparée aux puissances temporelles pondérées, écart maximal 5,29 × 10⁻¹⁶. Les empreintes normalisées concordent avec le [lecteur tiers](../../proof/interop.json). Aucune puissance publiée ne permet d’attribuer l’observation à une sonde ou à du ciel froid.
