# Modèles linéaires mixtes : essai randomisé en cluster avec mesures répétées

Analyse de données **longitudinales et hiérarchiques** (visites < résidents < établissements)
par **modèles linéaires mixtes** et **modèle linéaire généralisé mixte (GLMM)**, en R
(`lme4`, `lmerTest`, `emmeans`) avec le programme SAS équivalent (`PROC MIXED`,
`PROC GLIMMIX`).

> Toutes les données sont **simulées**. Le scénario s'inspire des études de santé
> publique sur la perte d'autonomie des personnes âgées ; aucun patient réel.

![Trajectoires](output/figures/trajectoires.png)

---

## Scénario simulé

| | |
|---|---|
| Design | Essai randomisé **en cluster** : 24 EHPAD tirés au sort 1:1 |
| Bras | Intervention nutritionnelle vs soins usuels |
| Population | 361 résidents (10 à 20 par EHPAD), 75 ans et plus |
| Suivi | M0, M3, M6, M12 |
| Critère principal | Score d'autonomie fonctionnelle (0-100) |
| Critère secondaire | Dénutrition (oui / non) à chaque visite |
| Données manquantes | Sorties d'étude (décès, transferts) plus fréquentes quand l'autonomie est basse : mécanisme **MAR** ; environ 21 % de perdus à M12 (285 résidents sur 361) |

Les vrais paramètres sont connus : on peut vérifier que chaque modèle les retrouve.

## Pourquoi un modèle mixte ?

Les mesures d'un même résident se ressemblent, et les résidents d'un même EHPAD aussi. Une
régression ordinaire suppose des observations **indépendantes** : elle se trompe sur les
erreurs-types. Le modèle mixte combine :

- des **effets fixes** : ce qu'on veut estimer (bras, temps, interaction, âge, troubles cognitifs) ;
- des **effets aléatoires** : la variabilité propre à chaque EHPAD et à chaque résident.

```r
lmer(SCORE ~ BRAS * MOIS + AGE_C + DEMENCE + (1 | EHPAD) + (1 + MOIS | ID), data = d)
```

`(1 | EHPAD)` : un niveau de base propre à chaque établissement.
`(1 + MOIS | ID)` : chaque résident a son propre niveau de départ **et** sa propre vitesse de déclin.

## Démarche

| Étape | Contenu |
|---|---|
| 1 | Modèle naïf (MCO) pour comparaison |
| 2 | Construction pas à pas de la structure aléatoire, comparée par test du rapport de vraisemblance et AIC/BIC (estimation ML) |
| 3 | Modèle final en **REML** ; effets fixes avec ddl de **Satterthwaite** (IC en loi t correspondante) ; contraste à M12 avec `emmeans` |
| 4 | Composantes de variance avec IC par **profil de vraisemblance**, **ICC** et **effet de plan** |
| 5 | Données manquantes : modèle mixte vs analyse en **cas complets** |
| 6 | **GLMM logistique** (`glmer`, approximation de Laplace) pour la dénutrition |
| 7 | Diagnostics : résidus, QQ-plots des résidus et des effets aléatoires, BLUP des EHPAD |

## Résultats principaux

**Comparaison des structures aléatoires.** Ajouter l'effet résident améliore nettement le
modèle (χ² = 733,9 ; p < 0,0001), puis la pente aléatoire aussi (χ² = 10,5 ; 2 ddl ;
p = 0,005). Le modèle retenu est le plus complet.

**Effet de l'intervention.** Le déclin d'autonomie est de 0,91 point par mois sous soins
usuels ; l'intervention le ralentit de **0,37 point par mois** [0,22 ; 0,52] (valeur
simulée : 0,40). À 12 mois, l'écart entre bras est de **4,2 points** [1,6 ; 6,7], p = 0,002.

**Le modèle naïf se trompe sur l'incertitude**, dans les deux sens :

| Paramètre | ES modèle mixte | ES modèle naïf | Ratio |
|---|---|---|---|
| Effet bras (niveau EHPAD) | 1,09 | 0,82 | 1,34 : le naïf est **trop optimiste** |
| Âge, troubles cognitifs (niveau résident) | 0,10 ; 0,99 | 0,06 ; 0,58 | 1,7 : **trop optimiste** |
| Pente et interaction bras × temps | 0,06 ; 0,08 | 0,09 ; 0,13 | 0,6 : **trop prudent** |

Les variables mesurées au niveau du résident ou de l'EHPAD comptent en réalité moins
d'informations indépendantes que de lignes. À l'inverse, les effets **intra-résident**
(évolution dans le temps) sont estimés plus précisément quand on retire la variabilité
entre résidents.

**Composantes de variance.** L'écart-type résident (8,3 ; simulé 8), la pente (0,33 ; simulé
0,35) et la variance résiduelle (5,05 ; simulé 5) sont bien retrouvés. L'**ICC résident est
de 0,73** : 73 % de la variance d'une mesure tient au résident. La variance inter-EHPAD est
en revanche **mal estimée** (1,2 [0 ; 2,5] contre 4 simulé). Ce n'est pas un effet de
l'attrition : sur les données complètes (sans sorties d'étude), l'estimation est quasi
identique (1,3). Ce n'est pas non plus un simple manque de précision : en répétant 200 fois la
simulation (`R/02_simulation_variance.R`), l'estimation médiane est de 3,9 [2,2 ; 5,5] et
aucune simulation n'est tombée à 1,3 ou moins. Le jeu analysé est donc un **tirage atypique**
(les 24 effets EHPAD tirés ont un écart-type réalisé de 3,2, et le modèle en retrouve peu). Il
a été conservé tel quel, sans changer de graine. Avec seulement 24 clusters, une estimation de
cette variance reste toutefois très variable : c'est le **nombre de
clusters**, plus que leur taille, qui fixe sa précision. C'est un point
clé pour calculer la taille d'un essai en cluster.

![Simulation de la variance inter-EHPAD](output/figures/simulation_variance_ehpad.png)

**Données manquantes.** Les résidents sortis d'étude avaient une autonomie plus basse :

| Score moyen à M12 | Valeur réelle (tous les résidents) | Cas complets | Modèle mixte |
|---|---|---|---|
| Contrôle | 56,8 | 57,8 | 56,2 |
| Intervention | 59,6 | 61,5 | 59,8 |

L'analyse en cas complets **surestime** le score (jusqu'à 1,9 point). Le modèle mixte, qui
utilise toutes les mesures disponibles de chaque résident, reste proche de la vérité : il
est valide sous l'hypothèse **MAR** sans imputation, à condition que le modèle soit bien
spécifié. Ces valeurs viennent d'un seul jeu simulé.

**GLMM, dénutrition.** Le risque augmente avec le temps (OR = 1,05 par mois) et les troubles
cognitifs (OR = 2,07). L'intervention réduit cette augmentation (OR d'interaction = 0,93
par mois [0,88 ; 0,99], p = 0,02). Ces OR sont **conditionnels** (à effets aléatoires
fixés) ; un OR marginal (GEE) serait plus proche de 1. La dénutrition étant simulée à partir
du score d'autonomie, qui dépend lui-même du bras, une partie de l'effet de l'intervention
passe par l'autonomie : le modèle, non ajusté sur le score, estime l'effet total.

Le détail est dans [`output/rapport_resultats.txt`](output/rapport_resultats.txt) et les
tables dans [`output/tables/`](output/tables).

![Effets EHPAD](output/figures/effets_ehpad.png)
![Diagnostics](output/figures/diagnostics.png)

## Exécution

```bash
# R >= 4.1
install.packages(c("lme4", "lmerTest", "emmeans", "ggplot2"))
Rscript run_all.R      # simule les données puis lance toutes les analyses
```

Le programme `sas/modeles_mixtes.sas` reproduit les modèles avec `PROC MIXED`
(`random ... / subject=id(ehpad) type=un`, `ddfm=satterthwaite`) et `PROC GLIMMIX`
(`method=laplace`). Il se lance sur **SAS OnDemand for Academics** après avoir exécuté
`run_all.R`, qui crée le fichier `data/ehpad_longitudinal.csv`.

Testé avec R 4.3.3, lme4 1.1-35, lmerTest 3.1-3.

## Points d'attention

- Tester une variance nulle est un test **en bord d'espace** : la p-valeur du rapport de
  vraisemblance est conservatrice (mélange de χ²). La conclusion ne change pas ici.
- Comparaison de modèles : **ML** pour comparer des structures, **REML** pour estimer les
  variances du modèle final.
- Le programme SAS est fourni sans avoir été exécuté dans cet environnement.

---

Auteur : **Moubarak LASSISSI**, data analyst et biostatisticien ·
[LinkedIn](https://www.linkedin.com/in/moubarak-lassissi-specialist-data) ·
[Portfolio](https://lassissimoubarak.github.io)
