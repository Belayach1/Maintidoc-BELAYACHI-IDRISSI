# MaintiDoc — Livrable 1 : Cadrage, Corpus et Architecture

**Module** : IA Générative Multimodale — EMSI-2026  
**Enseignante** : Prof-MariamCHERRABI  
**Équipe** : `BELAYACHI-IDRISSI`  
* Membre 1 : **Belayachi** (Lead Architecture, Sécurité & Workflow Agentique)  
* Membre 2 : **Idrissi** (Lead Modélisation, RAG & Évaluation)

## 1. Objectif du projet
MaintiDoc est un assistant documentaire multimodal et agentique conçu pour assister les techniciens de maintenance industrielle sur les lignes de conditionnement. Face à une alarme ou un voyant, l'opérateur transmet une question et une photo de terrain. L'assistant interroge un corpus technique via un RAG multimodal (BGE-M3, CLIP, Qdrant, VLM Qwen2.5-VL 4-bit) et produit des réponses sourcées avec citations exactes (document, page, figure). Il s'appuie sur LangGraph et le protocole MCP pour consulter l'historique et préparer des tickets avec validation humaine obligatoire (Human-in-the-Loop).

## 2. Structure du dépôt GitHub
maintidoc/
├── README.md
├── .gitignore
├── docs/
│   ├── diagrammes/                               # Schémas PNG et sources Mermaid (.mmd)
│   └── L1_MaintiDoc_BELAYACHI-IDRISSI_Rapport.pdf # Rapport complet de 10 pages
└── corpus/
    ├── inventaire.csv                            # Registre de 32 documents (20 colonnes)
    ├── prompts_corpus.md                         # Traçabilité des prompts P01 à P30
    ├── documents/
    │   ├── famille_1/                            # 13 PDF : Imprimantes CIJ et TTO
    │   └── famille_2/                            # 13 PDF : Étiqueteuses rotatives et linéaires
    └── images/                                   # 6 photographies industrielles PNG

## 3. Livrable 2 : système fonctionnel

Le Livrable 2 ajoute l'ingestion, l'indexation texte et images dans Qdrant, la recherche textuelle/visuelle/multimodale, le contrôle d'accès et l'évaluation sur 20 questions. La génération par modèle vision-langage n'est pas incluse dans ce livrable.

### Reproduire les tests et l'évaluation

Depuis le conteneur applicatif :

```bash
python -m pytest -q
python scripts/evaluer_recherche.py
```

La suite vérifiée contient 39 tests. L'évaluation corrigée écrit `eval/resultats_evaluation_corriges.csv` et `eval/metriques_corrigees.json` sans écraser les résultats bruts historiques.

Le rapport L2 est disponible dans `docs/L2_MaintiDoc_BELAYACHI-IDRISSI_Rapport.pdf` et sa source Markdown dans le même dossier. Les résultats, le benchmark des outils et la veille sont conservés dans `eval/` et `docs/veille/`.
