# Pipeline CDISC d'un essai clinique en oncologie : SDTM → ADaM → TLF, avec double programmation R / SAS

Projet de démonstration de **programmation statistique clinique** : un essai de phase III
simulé de bout en bout, des données brutes de la base de données (EDC) jusqu'aux tables et figures du
rapport d'étude, en respectant les standards **CDISC SDTM** et **ADaM** exigés par la FDA et
l'EMA, avec une **double programmation indépendante** (validation par un second programme).

> Toutes les données sont **simulées**. Aucun patient réel, aucun médicament réel.

![Survie sans progression](output/figures/f_14_2_1_km_pfs.png)

[Courbe PFS en anglais](output/figures/f_14_2_1_km_pfs_en.png)

---

## L'essai simulé : SIM-ONC-301

| | |
|---|---|
| Design | Phase III, randomisé 1:1, double aveugle, multicentrique (8 centres, 5 pays) |
| Population | Cancer bronchique non à petites cellules avancé, 300 patients |
| Bras | SIMTAB 10 mg/j per os vs placebo, cycles de 21 jours |
| Critère principal | Survie sans progression (PFS, RECIST 1.1, évaluation toutes les 8 semaines) |
| Critère secondaire | Survie globale (OS) |
| Tolérance | Événements indésirables (MedDRA simplifié, grades CTCAE) |
| Gel des données | 31/12/2025 |

## Le pipeline

```mermaid
flowchart LR
  A[Données brutes EDC<br/>raw_*.csv] --> B[SDTM<br/>DM · EX · AE · DS · RS]
  B --> C[ADaM avec admiral<br/>ADSL · ADAE · ADTTE]
  C --> D[TLF<br/>tables + Kaplan-Meier]
  B --> E[QC indépendant<br/>R de base + SAS]
  C --> E
  E --> F[Rapport de concordance]
```

| Étape | Script | Contenu |
|---|---|---|
| 0 | `R/00_simulate_raw.R` | Simulation des données brutes : démographie, randomisation, exposition, EI, évaluations tumorales, fins d'étude |
| 1 | `R/01_sdtm.R` | Domaines **SDTM** (SDTMIG 3.4) : DM, EX, AE, DS, RS ; dates ISO 8601, clés `USUBJID`/`--SEQ`, contrôles de cohérence |
| 2 | `R/02_adsl.R` | **ADSL** avec `{admiral}` : traitements, dates de randomisation et d'exposition, populations ITT/tolérance, date de dernières nouvelles |
| 3 | `R/03_adae.R` | **ADAE** : dates d'analyse, jour d'étude, EI émergents (fenêtre de 30 jours), flag de 1re occurrence |
| 4 | `R/04_adtte.R` | **ADTTE** : PFS et OS via `derive_param_tte()`, règles d'événement et de censure explicites |
| 5 | `R/05_tlf.R` | **TLF** : démographie, EI par SOC/terme préféré, médianes KM, HR de Cox (brut et ajusté), test log-rank, vérification des risques proportionnels, courbes de Kaplan-Meier avec effectifs à risque |
| 6 | `R/06_qc_independent.R` | **Double programmation** de ADTTE sans `{admiral}`, à partir des fichiers XPT, comparaison enregistrement par enregistrement |
| — | `sas/qc_adtte.sas` | **Double programmation en SAS** : même re-dérivation, `PROC COMPARE`, `PROC LIFETEST`, `PROC PHREG` |

Les métadonnées (labels, ordre et type des variables, équivalent simplifié d'un `define.xml`) sont
centralisées dans `specs/variable_spec.csv` et `specs/dataset_spec.csv`. Chaque jeu est contrôlé
par rapport à la spécification avant export (`{xportr}`) au format **SAS Transport XPT v5**, celui
demandé pour les soumissions réglementaires.

## Résultats principaux

| Critère | Médiane placebo (mois) [IC95] | Médiane SIMTAB (mois) [IC95] | HR [IC95] (Cox) | p log-rank |
|---|---|---|---|---|
| PFS | 3,8 [3,7 ; 5,6] | 11,0 [8,6 ; 12,9] | 0,43 [0,33 ; 0,55] | < 0,0001 |
| OS | 14,2 [11,1 ; 17,2] | 20,5 [16,6 ; 25,4] | 0,65 [0,49 ; 0,87] | 0,0032 |

- Hypothèse des risques proportionnels vérifiée (résidus de Schoenfeld : p = 0,09 pour la PFS, p = 0,14 pour l'OS).
- HR ajustés sur l'âge et le sexe quasi identiques (0,44 et 0,66).
- Tolérance : 51 % de patients avec un EI de grade ≥ 3 sous SIMTAB contre 24 % sous placebo
  (neutropénies, diarrhées, éruptions cutanées).

Tables complètes : [`output/tables/`](output/tables) · Figures : [`output/figures/`](output/figures)

![Survie globale](output/figures/f_14_2_2_km_os.png)

## Validation : double programmation

Dans l'industrie, chaque jeu ADaM et chaque table est reprogrammé indépendamment par un second
programmeur, puis comparé à la production. Ce projet reproduit cette pratique :

- **En R** (`06_qc_independent.R`) : ADTTE est re-dérivé directement depuis les SDTM au format XPT,
  sans réutiliser le code de production ni `{admiral}`. Résultat : **600 enregistrements sur 600
  identiques** (dates, durées, censures), et mêmes médianes et HR
  ([rapport](output/qc/qc_adtte_report.txt)). Le QC vérifie l'unicité et l'alignement des clés
  `USUBJID`/`PARAMCD` et s'arrête explicitement si une date ou une durée dérivée est invalide.
- **En SAS** (`sas/qc_adtte.sas`) : même re-dérivation en `PROC SQL` + étape DATA, comparaison par
  `PROC COMPARE`, puis `PROC LIFETEST` (IC log-log) et `PROC PHREG` (méthode d'Efron) paramétrés
  pour reproduire exactement les options de `survival` en R.

## Exécution

```bash
# R >= 4.1
install.packages(c("admiral", "xportr", "dplyr", "tidyr", "survival", "ggplot2", "haven"))
Rscript run_all.R      # depuis la racine du projet : régénère data/ et output/
```

Le programme SAS se lance gratuitement sur **SAS OnDemand for Academics** : importer le dossier du
projet, adapter la macro-variable `root` en tête de `sas/qc_adtte.sas`, puis exécuter.

Testé avec R 4.3.3, admiral 1.2, xportr 0.6.1, survival 3.5-8, dplyr 1.1.4, ggplot2 3.4.4, haven 2.5.4.

## Structure

```
├── run_all.R              # orchestre tout le pipeline
├── R/                     # programmes de production + QC
├── sas/qc_adtte.sas       # double programmation SAS
├── specs/                 # métadonnées des variables et des jeux (générées par make_spec.py)
├── data/raw/              # données brutes simulées (CSV)
├── data/sdtm/             # SDTM (.xpt)
├── data/adam/             # ADaM (.xpt)
└── output/                # tables (.md, .csv), figures (.png), rapport de QC
```

## Limites assumées

- Données simulées ; dictionnaire MedDRA réduit à 10 termes ; pas de codage WHO-Drug.
- Les règles de censure de la PFS sont simplifiées : les évaluations manquées avant un événement
  (règle des deux évaluations manquantes de la FDA) ne sont pas prises en compte.
- Pas de `define.xml` complet ni de validation Pinnacle 21 : les métadonnées sont gérées dans un
  fichier de spécification simple.

## Compétences mises en œuvre

CDISC SDTM et ADaM · `{admiral}` (pharmaverse) · `{xportr}` · format XPT · analyse de survie
(Kaplan-Meier, Cox, log-rank, résidus de Schoenfeld) · TLF · double programmation et
`PROC COMPARE` · SAS (`PROC SQL`, `LIFETEST`, `PHREG`) · R / tidyverse.

---

Auteur : **Moubarak LASSISSI**, data analyst et biostatisticien ·
[LinkedIn](https://www.linkedin.com/in/moubarak-lassissi-specialist-data) ·
[Portfolio](https://lassissimoubarak.github.io)
