# Veille RAG : bonnes pratiques pour MaintiDoc

## 1. Objectif de la veille

Un système RAG ne se limite pas à placer des documents dans une base vectorielle. Il faut garantir que le bon contenu est retrouvé, que les droits d'accès sont appliqués avant la restitution et que la réponse future pourra être reliée à des sources précises. Cette veille synthétise les pratiques directement utiles à MaintiDoc : préparation du corpus, recherche hybride et multimodale, filtrage par métadonnées, évaluation et maîtrise du contexte transmis au modèle.

## 2. Architecture RAG et séparation des responsabilités

Le principe RAG consiste à associer une mémoire documentaire externe au modèle génératif. Le retriever sélectionne les passages pertinents, puis le générateur utilise ce contexte pour produire une réponse. Le papier fondateur de Lewis et al. distingue notamment la mémoire paramétrique du modèle et une mémoire non paramétrique indexée, ce qui rend possible la mise à jour du corpus sans réentraîner entièrement le modèle.

Pour MaintiDoc, cette séparation conduit à trois responsabilités distinctes :

1. l'ingestion transforme les PDF et images en unités traçables ;
2. la recherche renvoie des documents, pages et figures autorisés ;
3. la génération future répondra à partir de ces résultats et devra citer leurs identifiants.

Cette séparation facilite les tests. Une erreur de réponse peut être attribuée soit à une absence de récupération, soit à un mauvais classement, soit à la génération. Le Livrable 2 mesure volontairement la récupération et ne prétend pas évaluer encore la qualité d'une réponse générée.

## 3. Découpage, métadonnées et traçabilité

Le découpage doit conserver assez de contexte pour rendre un passage compréhensible, sans créer des blocs trop longs qui diluent le signal. Les frontières naturelles d'un manuel sont importantes : titre de section, numéro de page, tableau, légende et procédure complète. Pour les documents industriels, la page est une unité de citation indispensable, car une réponse doit permettre à un technicien de revenir à la source.

Les métadonnées ne sont pas accessoires. Un passage devrait conserver au minimum `document_id`, page, type d'élément, famille d'équipement, version, groupe d'accès et identifiant de chunk. Les images doivent aussi distinguer une photographie fournie par l'utilisateur d'une figure extraite d'un manuel. Cette distinction évite de considérer par erreur la photo de la requête comme une réponse documentaire.

MaintiDoc applique cette logique avec un inventaire centralisé, des identifiants documentaires stables et une conservation des pages dans les résultats. Les annotations d'évaluation utilisent ensuite les mêmes identifiants que l'index, ce qui rend la comparaison reproductible.

## 4. Filtrage de sécurité avant la recherche

Le contrôle d'accès doit être traité comme une contrainte de recherche et non comme un filtre appliqué après coup. Qdrant documente les filtres de payload et les clauses `must`, `should` et `must_not`. Les champs filtrés fréquemment doivent disposer d'index de payload afin que le filtrage reste efficace.

Dans MaintiDoc, les groupes de l'utilisateur sont résolus avant l'appel de recherche et transmis au moteur. La recherche ne doit donc pas récupérer un document interdit pour ensuite le masquer dans l'interface. Cette règle réduit le risque de fuite indirecte par les scores, les titres ou les temps de réponse.

Les tests doivent couvrir au moins : un utilisateur autorisé à une famille, un utilisateur autorisé à plusieurs familles et un utilisateur sans droit sur la famille demandée. Les tests d'API complètent les tests unitaires pour vérifier que la protection reste active à la frontière du service.

## 5. Recherche hybride et multimodale

La recherche dense est utile pour la paraphrase et les formulations variées, mais elle peut manquer des identifiants exacts, des codes d'alarme ou des références de procédure. Une recherche hybride combinant signaux lexicaux et vectoriels est souvent préférable pour les corpus techniques. Les résultats doivent ensuite être fusionnés avec une règle documentée et stable, par exemple une fusion de rangs.

La recherche multimodale ajoute un second risque : la similarité visuelle peut favoriser une photographie qui ressemble à l'image de requête sans apporter l'information technique demandée. Il est donc nécessaire de distinguer trois objets : l'image d'entrée, les figures du corpus et les passages textuels associés aux pages. Une image retrouvée peut être utile pour confirmer un équipement, mais elle ne doit pas automatiquement compter comme une réponse.

Pour MaintiDoc, l'évaluation séparée text-only/multimodale permet d'observer ce compromis. Le mode multimodal peut aider sur des requêtes photographiques, mais il doit être jugé sur la récupération des manuels et procédures attendus, pas sur la récupération de la photo elle-même.

## 6. Évaluation : mesurer la récupération avant la génération

Une évaluation fiable doit définir les cibles avant l'exécution. Pour une question simple, une page peut suffire. Pour une question de comparaison, toutes les pages nécessaires doivent être retrouvées. Une métrique qui compte une seule cible sur quatre comme un succès surestime la qualité du système.

MaintiDoc utilise donc :

- Strict Success@5 et Strict Success@10, qui exigent toutes les cibles techniques ;
- Target Coverage@5, qui mesure la couverture de l'ensemble des pages attendues ;
- MRR@10, calculé sur le premier résultat technique pertinent ;
- l'exclusion explicite des photos de requête.

Cette approche est cohérente avec les recommandations générales des benchmarks de recherche : comparer plusieurs requêtes et plusieurs types de difficultés, plutôt qu'une seule moyenne de similarité. Le benchmark BEIR montre notamment l'intérêt de tester des systèmes sur des domaines et tâches hétérogènes. Pour un corpus industriel plus petit, un jeu de 20 questions annotées est utile à condition de documenter les cibles, les alternatives et les cas multi-documents.

## 7. Contexte transmis au modèle et suite du projet

La génération n'est pas encore évaluée dans ce livrable. Lorsqu'elle sera ajoutée, il faudra limiter le contexte aux passages autorisés et pertinents, conserver les pages et demander des citations. Les résultats longs doivent être organisés afin que les informations importantes ne soient pas noyées dans un contexte excessif. Les travaux sur le phénomène « lost in the middle » rappellent qu'un modèle peut moins bien utiliser une information placée au milieu d'un long contexte.

La prochaine évaluation devra donc séparer au moins :

1. la qualité de récupération des documents ;
2. la fidélité de la réponse aux passages récupérés ;
3. la présence et l'exactitude des citations ;
4. le respect des permissions ;
5. le temps de réponse après échauffement des modèles.

## 8. Recommandations pour MaintiDoc

Les actions prioritaires sont les suivantes :

1. conserver les métadonnées de page et de version dans chaque résultat ;
2. indexer les champs utilisés par les filtres de groupes ;
3. maintenir une séparation explicite entre photos de requête et documents-réponses ;
4. conserver un jeu de questions annotées versionné avec le code d'évaluation ;
5. publier les résultats bruts et corrigés sans les confondre ;
6. mesurer les timings après warm-up séparément de la qualité de recherche ;
7. ajouter la génération VLM seulement après stabilisation de la récupération.

## Sources

Les références détaillées et leurs URL sont versionnées dans `docs/veille/sources_veille.csv`.

1. Lewis et al. (2020), *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks*, https://arxiv.org/abs/2005.11401
2. Qdrant, *Filtering*, documentation officielle, https://qdrant.tech/documentation/search/filtering/
3. Qdrant, *Indexing*, documentation officielle, https://qdrant.tech/documentation/manage-data/indexing/
4. Thakur et al. (2021), *BEIR: A Heterogeneous Benchmark for Zero-shot Evaluation of Information Retrieval Models*, https://arxiv.org/abs/2104.08663
5. Liu et al. (2023), *Lost in the Middle: How Language Models Use Long Contexts*, https://arxiv.org/abs/2307.03172
