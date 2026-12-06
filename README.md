# Mieux choisir : des alternatives plus saines, dans le même rayon

Vous achetez une pâte à tartiner notée E ? L'application propose des **produits du même rayon avec un meilleur Nutri-Score**, classés par ressemblance (ingrédients, nom) et par notoriété, en montrant ce qui change : sucres, sel, graisses saturées.

Les données viennent d'**Open Food Facts** : l'export complet (7,8 Go en Parquet, 4,8 millions de produits du monde entier) est traité par un **job Spark** qui nettoie les 1,1 million de produits vendus en France, compare **34 millions de paires** de produits et publie les meilleures alternatives dans **MongoDB**, servies par une API FastAPI et une interface React.

![Fiche produit et alternatives](docs/produit.png)

## Résultats

| Pipeline (8 cœurs, 6 Go pour Spark) | |
|---|---|
| Entrée | 4,8 M produits, 7,8 Go, 111 colonnes |
| Produits vendus en France après nettoyage | **1 122 550** |
| Paires comparées | **34,4 M** |
| Produits avec des alternatives | **310 128**, soit 90,6 % des produits notés C, D ou E d'un rayon comparable |
| Durée | environ 8 min pour le job Spark, 30 s pour le chargement dans MongoDB |

### Évaluation des classements

Cinq stratégies sont calculées pour chaque produit et comparées par [evals/run.py](evals/run.py) (rapport complet : [evals/results/report.md](evals/results/report.md)).

**Gain santé**, mesuré sur les 3 premières alternatives de *tous* les produits :

| Stratégie | Principe | Nutri-Score gagné | Moins sucré | Moins salé | Moins de graisses saturées | Scans médians |
|---|---|---|---|---|---|---|
| **balanced** (servie) | nom 45 %, ingrédients 30 %, popularité 15 %, gain 10 % | +1,43 niveau | 63 % | 66 % | 64 % | 3 |
| similar | nom et ingrédients | +1,25 | 63 % | 65 % | 63 % | 1 |
| healthiest | le mieux noté du rayon | +1,99 | 69 % | 70 % | 70 % | 2 |
| random | au hasard dans le rayon | +1,29 | 63 % | 66 % | 63 % | 1 |

**Pertinence**, sur 80 produits populaires notés D ou E (un par rayon). Un LLM (`command-a`) juge si chaque alternative peut remplacer le produit pour le même usage. Les propositions des stratégies sont mélangées, et le juge ne sait pas laquelle a proposé quoi.

| Stratégie | Alternatives pertinentes (top 3) | 1re alternative pertinente | Au moins une pertinente |
|---|---|---|---|
| **balanced** (servie) | **74 %** | 74 % | **89 %** |
| similar | 77 % | 82 % | 91 % |
| healthiest | 61 % | 65 % | 84 % |
| random | 62 % | 62 % | 79 % |

**Ce que montrent les chiffres**
- **Proposer le mieux noté du rayon est la mauvaise idée intuitive** : c'est le plus grand gain santé, mais la pertinence ne vaut pas mieux que le hasard (un Monster Mango Loco remplacé par un yaourt à boire Yop, là où `balanced` propose le Monster Zero Sugar).
- **Les classements par ressemblance gagnent 12 à 15 points de pertinence** sur le hasard. `balanced` reste à quelques points de `similar`, dans la marge de bruit du juge, et propose des produits plus connus avec un meilleur gain de Nutri-Score.
- **Ce qui a été essayé sans succès.** Une première version (`balanced_v1`, toujours calculée) a servi à analyser les verdicts : la ressemblance des noms est de loin le meilleur indicateur. Avec 30 % de mots communs ou plus, 80 à 100 % des alternatives sont pertinentes ; sans aucun mot commun, 49 %. J'ai essayé deux pistes à partir de là. La similarité des catégories complètes n'a rien apporté (les hiérarchies partagent trop de catégories génériques). Donner plus de poids au nom n'a pas fait mieux non plus : sur un **nouvel échantillon** de 80 produits, qui n'avait pas servi à choisir les poids, on obtient 74 % contre 75 %. La limite vient des rayons eux-mêmes : quand un rayon ne contient aucun produit comparable mieux noté, aucune formule ne peut en inventer un.
- **Fiches incohérentes écartées.** Sans filtre, une barre chocolatée saisie « par barre » (99 kcal, donc un faux Nutri-Score A) était proposée à la place d'un Kinder Bueno. Le contrôle de plausibilité écarte 12 % des produits notés comme alternatives possibles.

![Contrôles qualité](docs/donnees.png)

## Architecture

```mermaid
flowchart LR
    OFF[(Open Food Facts<br/>food.parquet 7,8 Go)] --> S1
    subgraph Spark["Job Spark (batch)"]
        S1[Nettoyage<br/>France, codes-barres,<br/>nutriments, catégories] --> SV[(silver/products<br/>1,1 M produits)]
        SV --> S2[Paires même rayon,<br/>Nutri-Score meilleur<br/>34 M paires]
        S2 --> S3[Classement top 5<br/>4 stratégies]
        S3 --> Q{Contrôles<br/>qualité}
    end
    Q -- bloquants OK --> G[(gold/<br/>alternatives, catégories,<br/>rapport qualité)]
    G --> L[Chargement<br/>MongoDB] --> M[(MongoDB)]
    M --> A[API FastAPI] --> W[Interface React]
```

| Étape | Ce qui est fait | Pourquoi |
|---|---|---|
| Lecture | Seules 17 des 111 colonnes sont lues dans le Parquet | 7,8 Go en entrée, quelques centaines de Mo réellement utiles |
| Nettoyage | Codes-barres valides (8 à 14 chiffres), doublons (dernière modification gardée), nom en français, nutriments pour 100 g bornés (sucres ≤ 100 g, énergie ≤ 900 kcal), Nutri-Score A à E | Les fiches sont saisies par des bénévoles : valeurs aberrantes, champs vides, doublons |
| Rayon | `compared_to_category`, la catégorie qu'Open Food Facts utilise pour comparer, sauf les catégories trop larges (« Épicerie », « Boissons ») | Comparer une pâte à tartiner à d'autres pâtes à tartiner, pas à de l'huile d'olive |
| Fiches fiables | Une alternative ne doit avoir ni erreur de qualité signalée par Open Food Facts, ni une énergie incohérente avec son rayon (hors de 0,4 à 2,5 fois la médiane) | Écarte par exemple une barre chocolatée saisie « par barre » (99 kcal) qui obtiendrait un faux Nutri-Score A |
| Paires | Jointure sur le rayon, Nutri-Score strictement meilleur, même produit saisi deux fois exclu | 34 M paires au lieu de 10¹² en comparant tout à tout |
| Classement | Mots du nom en commun (Jaccard), ingrédients en commun, popularité dans le rayon (scans), gain de Nutri-Score ; 5 stratégies calculées et comparées | Proposer un produit que l'on achèterait vraiment à la place |
| Qualité | 5 contrôles bloquants (aucune alternative moins bien notée, d'un autre rayon, etc.) et des indicateurs suivis | Rien n'est publié si une règle métier est violée |
| Service | Chargement dans une collection temporaire, index plein texte en français, puis renommage atomique | L'API continue de servir l'ancienne version pendant le rechargement |

## Démarrage

Prérequis : Docker, environ 10 Go de disque libre et 8 Go de mémoire.

```bash
scripts/fetch_data.sh                                       # télécharge l'export Open Food Facts (7,8 Go)
docker compose run --rm spark                               # job Spark : environ 8 min sur 8 cœurs
docker compose up -d --build                                # MongoDB, API, interface
docker compose run --rm api python -m app.load /data        # publie les résultats dans MongoDB (30 s)
```

Ouvrir http://localhost:3001. Documentation de l'API : http://localhost:8001/docs.

## Tests et qualité

```bash
uv sync
uv run pytest                     # transformations Spark (Java 17+) et API sur MongoDB (docker compose up -d mongo)
scripts/test_pipeline.sh          # tests Spark dans l'image Spark, sans Java installé
uv run ruff check pipeline api evals
```

- **Tests Spark** sur de petits jeux de données construits à la main : filtrage France, doublons, nutriments aberrants, catégories trop larges, URL des photos, plausibilité, règles des alternatives, contrôles qualité qui détectent une erreur.
- **Tests de l'API** sur un vrai MongoDB : chargement, recherche par mots et par code-barres, alternatives et écarts nutritionnels, erreurs.
- **CI GitHub Actions** : lint, tests Python (avec Java et MongoDB), compilation du frontend, construction des images.

## Structure

```text
├── pipeline/
│   ├── foodalt/
│   │   ├── clean.py          # Parquet brut -> produits propres (France), plausibilité
│   │   ├── alternatives.py   # paires, similarités, 5 stratégies de classement, top 5
│   │   └── quality.py        # contrôles bloquants et indicateurs
│   ├── job.py                # orchestration : raw -> silver -> gold, rapport qualité
│   └── tests/
├── api/app/
│   ├── load.py               # gold -> MongoDB (collection temporaire puis renommage)
│   └── main.py               # recherche, fiche produit + alternatives, statistiques
├── web/                      # React + TypeScript (Vite), servi par nginx
├── evals/run.py              # gain santé + pertinence jugée par un LLM, par stratégie
└── scripts/                  # téléchargement des données, tests Spark sans Java
```

## Limites

- **Les fiches Open Food Facts sont saisies par des bénévoles** : malgré les filtres, une alternative peut reposer sur des valeurs fausses. L'application renvoie vers l'étiquette.
- **Seuls 39 % des produits ont un Nutri-Score** : les autres n'ont pas assez d'informations nutritionnelles pour être comparés.
- **Le rayon vient d'Open Food Facts** : le Nutella le plus scanné est rangé dans « Confectionary based spreads », avec des confitures, qui lui sont donc proposées. Un produit dont le rayon ne contient rien de mieux noté ne reçoit aucune alternative. Prochaine étape : un seuil de ressemblance minimal, pour ne rien proposer plutôt qu'un produit sans rapport.
- **Traitement batch** : les données sont à jour à la date de l'export ; il faut relancer le job pour les rafraîchir (l'export est publié chaque jour).
- **Le juge LLM de l'évaluation n'a pas été validé** par une annotation humaine : ses chiffres comparent les stratégies entre elles, ils ne donnent pas une pertinence absolue. D'un passage à l'autre, sur les mêmes alternatives, ses scores varient d'environ 2 à 3 points.
