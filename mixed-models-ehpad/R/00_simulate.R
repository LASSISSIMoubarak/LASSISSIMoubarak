# =============================================================================
# 00_simulate.R
# Simulation d'un essai randomisé en cluster, avec mesures répétées :
#   - 24 EHPAD tirés au sort (1:1) : intervention nutritionnelle vs soins usuels
#   - résidents de 75 ans et plus, suivis à M0, M3, M6 et M12
#   - critère principal : score d'autonomie fonctionnelle (0-100, plus haut = mieux)
#   - critère secondaire : dénutrition (oui / non) à chaque visite
# Structure hiérarchique : visites < résidents < EHPAD
# Toutes les données sont SIMULÉES.
# =============================================================================

set.seed(20261216)

n_ehpad <- 24
visits  <- c(0, 3, 6, 12)                      # mois

# ---- Vrais paramètres (pour vérifier que les modèles les retrouvent) --------
truth <- list(
  b0         = 70,     # score moyen à M0 (groupe contrôle, covariables centrées)
  slope_ctl  = -1.00,  # perte d'autonomie par mois, soins usuels
  slope_diff = 0.40,   # gain de pente par mois avec l'intervention
  b_age      = -0.50,  # par année au-delà de 85 ans
  b_demence  = -8.0,   # troubles cognitifs à l'inclusion
  sd_ehpad   = 4,      # effet aléatoire EHPAD (intercept)
  sd_pat     = 8,      # effet aléatoire résident (intercept)
  sd_slope   = 0.35,   # effet aléatoire résident (pente)
  sd_eps     = 5       # erreur résiduelle
)

# ---- Niveau EHPAD (randomisation en cluster) --------------------------------
ehpad <- data.frame(
  EHPAD = sprintf("E%02d", 1:n_ehpad),
  BRAS  = sample(rep(c("Intervention", "Controle"), each = n_ehpad / 2)),
  u0    = rnorm(n_ehpad, 0, truth$sd_ehpad),
  n_res = sample(10:20, n_ehpad, replace = TRUE)
)

# ---- Niveau résident --------------------------------------------------------
res <- do.call(rbind, lapply(seq_len(n_ehpad), function(j) {
  n <- ehpad$n_res[j]
  data.frame(EHPAD = ehpad$EHPAD[j], BRAS = ehpad$BRAS[j], u0 = ehpad$u0[j],
             AGE = round(pmin(pmax(rnorm(n, 86, 5), 75), 101)),
             SEXE = sample(c("F", "H"), n, TRUE, c(.72, .28)),
             DEMENCE = rbinom(n, 1, .35),
             v0 = rnorm(n, 0, truth$sd_pat),
             v1 = rnorm(n, 0, truth$sd_slope))
}))
res$ID <- sprintf("%s-R%02d", res$EHPAD, ave(seq_len(nrow(res)), res$EHPAD, FUN = seq_along))

# ---- Niveau visite ----------------------------------------------------------
long <- res[rep(seq_len(nrow(res)), each = length(visits)), ]
long$MOIS <- rep(visits, times = nrow(res))
trt <- as.numeric(long$BRAS == "Intervention")

mu <- truth$b0 + long$u0 + long$v0 +
  (truth$slope_ctl + truth$slope_diff * trt + long$v1) * long$MOIS +
  truth$b_age * (long$AGE - 85) + truth$b_demence * long$DEMENCE
long$SCORE <- round(pmin(pmax(mu + rnorm(nrow(long), 0, truth$sd_eps), 0), 100), 1)

# Dénutrition : plus probable quand l'autonomie baisse (lien logit)
# L'intervention nutritionnelle réduit aussi directement le risque au fil du temps
p_den <- plogis(-1.2 - 0.06 * (long$SCORE - 60) + 0.4 * long$DEMENCE - 0.05 * trt * long$MOIS)
long$DENUTRITION <- rbinom(nrow(long), 1, p_den)

# ---- Sorties d'étude (décès, transferts) : données manquantes MAR -----------
# La probabilité de sortie dépend du score OBSERVÉ à la visite précédente
# (plus l'autonomie est basse, plus le risque est élevé) -> MAR, pas MCAR.
long <- long[order(long$ID, long$MOIS), ]
long$OBS <- 1L
for (id in unique(long$ID)) {
  idx <- which(long$ID == id)
  for (k in 2:length(idx)) {
    if (long$OBS[idx[k - 1]] == 0L) { long$OBS[idx[k]] <- 0L; next }
    p_drop <- plogis(-2.5 - 0.07 * (long$SCORE[idx[k - 1]] - 60))
    if (runif(1) < p_drop) long$OBS[idx[k:length(idx)]] <- 0L
  }
}

# Jeu complet (inobservable en pratique) et jeu observé (analysé)
complete <- long[, c("EHPAD", "BRAS", "ID", "AGE", "SEXE", "DEMENCE", "MOIS",
                     "SCORE", "DENUTRITION")]
observed <- complete[long$OBS == 1L, ]

dir.create("data", showWarnings = FALSE)
write.csv(observed, "data/ehpad_longitudinal.csv", row.names = FALSE)
saveRDS(list(truth = truth, complete = complete), "data/truth.rds")

message(sprintf("%d EHPAD, %d résidents, %d mesures observées (%.0f %% des mesures prévues)",
                n_ehpad, nrow(res), nrow(observed), 100 * nrow(observed) / nrow(complete)))
print(with(observed, table(MOIS, BRAS)))
