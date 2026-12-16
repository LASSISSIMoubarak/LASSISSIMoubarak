# Tarification automobile : du GLM actuariel au machine learning

Ce projet construit une **prime pure d'assurance automobile** à partir du portefeuille français freMTPL2. Il compare l'approche actuarielle de référence, un **GLM de Poisson pour la fréquence et un GLM Gamma pour le coût moyen**, à un modèle **XGBoost**, que l'on interprète ensuite avec **SHAP**.

![Courbes de Lorenz](figures/04_lorenz_prime_pure.png)

## Question métier

Combien faire payer chaque assuré, selon son profil (âge, bonus-malus, véhicule, zone), pour couvrir le coût attendu de ses sinistres, tout en gardant un tarif **explicable** ?

## Données

| Table | Contenu |
|---|---|
| `freMTPL2freq` | Contrats : exposition, nombre de sinistres, âge du conducteur, bonus-malus, véhicule, densité, région |
| `freMTPL2sev` | Sinistres avec montants individuels |

Source : package R [CASdatasets](https://github.com/dutangc/CASdatasets) (Dutang & Charpentier), également disponible sur OpenML (identifiants 41214 et 41215). Le notebook télécharge automatiquement les données depuis OpenML si le dossier `data/` est vide.

Les effectifs peuvent varier selon les fichiers locaux ou la version disponible sur OpenML. Le notebook affiche les volumes chargés et rapproche les nombres de sinistres par `IDpol`.

## Démarche

1. **Exploration** : fréquence de sinistres selon l'âge, le bonus-malus, le véhicule et la région ; distribution des montants.
2. **Fréquence** : GLM de Poisson avec offset log(exposition), puis lecture des **relativités tarifaires** avec leurs intervalles de confiance.
3. **Coût moyen** : GLM Gamma (lien log) sur les contrats sinistrés. Le seuil d'écrêtement des sinistres graves au quantile 99,5 % est calculé sur l'apprentissage puis appliqué au test.
4. **Prime pure** = fréquence × coût moyen ; calibration par décile.
5. **XGBoost** (pertes de Poisson et Gamma, exposition en `base_margin`, arrêt anticipé sur un jeu de validation interne).
6. **Interprétation SHAP** du modèle de fréquence.
7. **Comparaison** sur un jeu de test de 20 % : déviance, indice de Gini, équilibre global et calibration par décile pour les deux modèles. Des intervalles bootstrap complètent les métriques de prime.

## Résultats (jeu de test : 135 603 contrats)

| | GLM | XGBoost |
|---|---|---|
| Fréquence : déviance de Poisson (modèle nul : 0,3312) | 0,3158 | **0,3053** |
| Fréquence : Gini | 0,278 | **0,332** |
| Coût moyen : déviance Gamma (modèle nul : 1,1347) | 1,1332 | **1,1331** |
| Prime pure : Gini (IC bootstrap à 95 %) | 0,247 (0,212–0,279) | **0,308 (0,266–0,341)** |
| Primes prédites / charge observée (IC bootstrap à 95 %) | 1,322 (1,246–1,404) | 1,286 (1,212–1,365) |

Ces résultats correspondent aux données récupérées lors de l'exécution. Le rapprochement des tables a signalé 36 102 sinistres déclarés contre 26 639 montants individuels, avec un écart total de 9 463. Il faut vérifier la couverture et la version des données avant d'interpréter le coût moyen ou l'équilibre agrégé. Les intervalles bootstrap mesurent l'incertitude d'échantillonnage du jeu de test, conditionnellement aux modèles ajustés.

**Enseignements**

- Le **bonus-malus** est de loin la variable la plus discriminante. Au coefficient 50, on compte environ 5 sinistres pour 100 années d'assurance, contre plus de 35 au-delà de 100.
- **Effet de confusion âge / bonus-malus** : les 18-21 ans ont près de trois fois plus de sinistres en données brutes. À bonus-malus égal, l'écart tombe à environ 35 %, car leur malus porte déjà une partie du risque. Seul un modèle multivarié évite de compter ce risque deux fois.
- **XGBoost classe mieux les assurés** sur ce jeu de test, grâce au modèle de fréquence.
- **Le coût moyen est peu prédictible** avec ces variables : les deux modèles sont presque à égalité sur la déviance Gamma.
- L'équilibre agrégé reste à vérifier : les deux modèles prédisent une charge supérieure à celle observée, et les deux tables de sinistres ne se réconcilient pas parfaitement.

**Recommandation** : garder le **GLM comme référence interprétable** et utiliser **XGBoost et SHAP** pour repérer les non-linéarités. Avant de tirer une conclusion tarifaire sur ces résultats, vérifier la cohérence des deux tables et recalibrer l'équilibre agrégé.

## Figures

| | |
|---|---|
| ![](figures/01_exploration_frequence.png) | ![](figures/03_relativites_age.png) |
| ![](figures/05_calibration_deciles.png) | ![](figures/06_shap_frequence.png) |

## Reproduire

```bash
pip install -r requirements.txt
jupyter notebook tarification_auto_freMTPL2.ipynb
```

L'exécution complète prend quelques minutes sur un ordinateur portable.

## Outils

Python · pandas · statsmodels (GLM) · XGBoost · SHAP · scikit-learn · matplotlib

## Références

- Noll, A., Salzmann, R. & Wüthrich, M. V. (2018). *Case Study: French Motor Third-Party Liability Claims*. SSRN.
- Dutang, C. & Charpentier, A. *CASdatasets: Insurance datasets*.

---
Moubarak LASSISSI – ingénieur statisticien · [LinkedIn](https://www.linkedin.com/in/moubarak-lassissi-specialist-data) · [Portfolio](https://lassissimoubarak.github.io)
