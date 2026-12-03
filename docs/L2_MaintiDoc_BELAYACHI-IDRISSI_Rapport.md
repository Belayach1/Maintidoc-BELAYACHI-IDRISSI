# MaintiDoc — Livrable 2

## Système fonctionnel de recherche documentaire multimodale

**Équipe : BELAYACHI-IDRISSI**  
**Projet : MaintiDoc**  
**Périmètre : ingestion, indexation, recherche, contrôle d'accès et évaluation**

## 1. Introduction

Le Livrable 2 transforme le corpus et l'architecture du Livrable 1 en un premier système fonctionnel. Les documents sont ingérés, découpés et enrichis avec leurs métadonnées. Les contenus textuels et visuels sont indexés dans Qdrant. Une question peut ensuite être traitée par recherche textuelle, recherche visuelle ou recherche multimodale avec fusion des résultats.

La génération d'une réponse par un modèle vision-langage n'est pas incluse dans ce livrable. Elle est prévue pour la semaine suivante.

## 2. Ingestion des documents

Le corpus est organisé par familles d'équipements et comprend des manuels, procédures, fiches de sécurité, historiques, schémas et photographies. L'inventaire fournit notamment l'identifiant documentaire, le chemin, le type, la version, le nombre de pages, la famille d'accès et les éléments techniques attendus.

Le pipeline d'ingestion réalise les étapes suivantes :

1. lecture des documents PDF et des images ;
2. extraction du texte et des informations de page ;
3. OCR ou traitement adapté pour les documents numérisés ;
4. découpage en unités de recherche ;
5. extraction des éléments visuels indexables ;
6. ajout des métadonnées issues de l'inventaire ;
7. production des artefacts intermédiaires utilisés pour l'indexation.

Les identifiants `document_id` et les numéros de page sont conservés afin de permettre une évaluation précise des résultats et une restitution traçable.

## 3. Indexation texte et images

Les passages textuels et les éléments visuels sont indexés dans Qdrant. Les métadonnées associées permettent de filtrer les résultats selon les groupes autorisés et de distinguer les passages textuels, les figures, les tableaux et les photographies originales.

L'indexation sépare les collections textuelles et visuelles, puis conserve les informations nécessaires à la fusion et à l'interprétation des résultats : identifiant documentaire, page, type d'élément, collection, source et scores vectoriels.

Un benchmark des outils non imposés est conservé dans `eval/benchmark_outils.csv`. Il documente le choix de l'encodeur visuel et les éléments comparés.

## 4. Recherche multimodale

Le système expose trois parcours de recherche :

- recherche textuelle à partir de la question ;
- recherche visuelle à partir d'une image ;
- recherche multimodale combinant question et photographie lorsque celle-ci est disponible.

Les résultats sont fusionnés afin de produire une liste ordonnée. Le moteur reçoit également le contexte utilisateur et ne recherche que dans les groupes documentaires autorisés.

La recherche d'une photographie de requête ne constitue pas une réponse technique. Cette distinction est importante pour les questions Q14 à Q19 : l'image fournie peut être retrouvée, mais elle ne remplace pas le manuel ou la procédure demandés.

## 5. Contrôle d'accès

Le contexte utilisateur est chargé à partir de la configuration des utilisateurs et de leurs groupes. Les recherches reçoivent les groupes autorisés comme filtre. Les tests couvrent notamment la résolution du contexte, l'accès autorisé et le refus d'accès lorsque le groupe ne correspond pas.

Le dépôt contient des tests d'accès unitaires et des tests d'API. La suite complète exécutée dans le conteneur applicatif comporte 39 tests réussis.

## 6. Évaluation sur 20 questions

### 6.1 Méthode

L'évaluation utilise les 20 questions de `eval/questions_test.csv`. Chaque question est exécutée en text-only et en multimodal, avec jusqu'à 10 résultats conservés.

Les photographies d'entrée ne sont pas des cibles de réponse. Elles sont exclues de Strict Success, Target Coverage et MRR. Les questions multi-cibles ne sont considérées comme réussies que si toutes leurs pages techniques attendues sont retrouvées.

Le jeu d'annotations contient 27 cibles techniques : documents et pages attendus, hors photographies de requête.

### 6.2 Définitions

- **Strict Success@5** : toutes les cibles techniques d'une question sont présentes dans les cinq premiers résultats.
- **Strict Success@10** : toutes les cibles techniques d'une question sont présentes dans les dix premiers résultats.
- **Target Coverage@5** : nombre de cibles techniques retrouvées dans le top 5 divisé par le nombre total de cibles techniques.
- **MRR@10** : moyenne de l'inverse du rang du premier résultat technique pertinent dans le top 10 ; une absence contribue zéro.

### 6.3 Résultats

| Métrique | Text-only | Multimodal |
|---|---:|---:|
| Strict Success@5 | 17/20 = **0.850** | 10/20 = **0.500** |
| Strict Success@10 | 19/20 = **0.950** | 16/20 = **0.800** |
| Target Coverage@5 | 24/27 = **0.888889** | 16/27 = **0.592593** |
| MRR@10 | **0.784722** | **0.418452** |

Le text-only obtient de meilleurs résultats sur ce jeu de test, aussi bien pour la complétude des réponses que pour le rang du premier document pertinent. Le multimodal reste utile pour certaines requêtes photographiques, mais il retrouve parfois la photo elle-même ou des éléments visuels qui ne suffisent pas à fournir la documentation technique attendue.

### 6.4 Cas Q04

Q04 exige quatre cibles : les pages 2 et 3 des procédures TTO v1 et v2. En text-only, trois cibles apparaissent dans le top 5. La page `proc_nettoyage_tto_v1:3` apparaît au rang 10.

La question est donc correctement évaluée comme réussie en Strict Success@10, mais non réussie en Strict Success@5. Le rang 10 est conservé dans `eval/resultats_evaluation_corriges.csv` et dans le champ `top_results_json`.

### 6.5 Cas photographiques et multi-cibles

Les résultats montrent pourquoi il faut exclure les photos de requête : une photographie peut apparaître au rang 1 en multimodal alors que le manuel attendu est absent. De même, une question de comparaison comme Q04, Q06 ou Q18 ne doit pas être considérée comme réussie lorsqu'une seule des pages attendues est retrouvée.

## 7. Reproductibilité et artefacts

La commande suivante reproduit l'évaluation dans le conteneur applicatif :

```bash
python scripts/evaluer_recherche.py
```

Les résultats corrigés sont écrits séparément :

- `eval/resultats_evaluation_corriges.csv` ;
- `eval/metriques_corrigees.json`.

Les fichiers bruts historiques `eval/resultats_evaluation.csv` et `eval/metriques.json` ne sont pas écrasés par défaut.

La suite de tests peut être exécutée avec :

```bash
python -m pytest -q
```

Résultat vérifié : **39 tests réussis**.

## 8. Limites et suite du projet

Les temps présents dans les métriques sont indicatifs. Les premières requêtes peuvent inclure le chargement des modèles et les effets de démarrage à froid. Ils ne doivent pas être présentés comme un benchmark final de performance.

La suite du projet pourra ajouter la génération de réponses par modèle vision-langage, une mesure de latence avec échauffement contrôlé et des évaluations complémentaires de la qualité des réponses générées.

## 9. Fichiers principaux

- `scripts/ingest.py` : ingestion et préparation des documents ;
- `scripts/indexer.py` : indexation dans Qdrant ;
- `src/recherche/` : recherche textuelle, visuelle et fusion ;
- `src/acces/` : contrôle d'accès ;
- `eval/questions_test.csv` : jeu de 20 questions ;
- `eval/resultats_evaluation_corriges.csv` : résultats détaillés corrigés ;
- `eval/metriques_corrigees.json` : métriques corrigées ;
- `docs/veille/veille_rag.md` : document de veille ;
- `L1_MaintiDoc_BELAYACHI-IDRISSI_LienGitHub.txt` : lien du dépôt GitHub.
