# =============================================================================
# 02_simulation_variance.R
# La variance inter-EHPAD estimée (1,2) est-elle compatible avec la vraie valeur (4) ?
# On répète 200 fois la simulation (mêmes paramètres, données complètes pour
# isoler l'effet du nombre de clusters) et on regarde la distribution de l'estimation.
# =============================================================================

suppressPackageStartupMessages({ library(lme4); library(ggplot2) })
set.seed(2026)

truth <- readRDS("data/truth.rds")$truth
visits <- c(0, 3, 6, 12)
n_rep <- 200

one_rep <- function() {
  n_e <- 24
  ehpad <- data.frame(EHPAD = 1:n_e, trt = sample(rep(0:1, each = n_e / 2)),
                      u0 = rnorm(n_e, 0, truth$sd_ehpad), n = sample(10:20, n_e, TRUE))
  res <- ehpad[rep(seq_len(n_e), ehpad$n), ]
  res$ID <- seq_len(nrow(res))
  res$AGE_C <- round(pmin(pmax(rnorm(nrow(res), 86, 5), 75), 101)) - 85
  res$DEM <- rbinom(nrow(res), 1, .35)
  res$v0 <- rnorm(nrow(res), 0, truth$sd_pat)
  res$v1 <- rnorm(nrow(res), 0, truth$sd_slope)
  d <- res[rep(seq_len(nrow(res)), each = 4), ]
  d$MOIS <- rep(visits, times = nrow(res))
  d$SCORE <- truth$b0 + d$u0 + d$v0 +
    (truth$slope_ctl + truth$slope_diff * d$trt + d$v1) * d$MOIS +
    truth$b_age * d$AGE_C + truth$b_demence * d$DEM + rnorm(nrow(d), 0, truth$sd_eps)
  m <- suppressMessages(lmer(SCORE ~ trt * MOIS + AGE_C + DEM + (1 | EHPAD) + (1 + MOIS | ID),
                             data = d, REML = TRUE, control = lmerControl(optimizer = "bobyqa")))
  c(sd_ehpad = attr(VarCorr(m)$EHPAD, "stddev")[[1]], sd_realise = sd(ehpad$u0))
}

est <- as.data.frame(t(replicate(n_rep, one_rep())))
cat(sprintf("Écart-type EHPAD estimé : médiane %.2f, 2,5 %%-97,5 %% = [%.2f ; %.2f] (vrai : %.1f)\n",
            median(est$sd_ehpad), quantile(est$sd_ehpad, .025), quantile(est$sd_ehpad, .975), truth$sd_ehpad))
cat(sprintf("Proportion d'estimations <= 1,3 (valeur observée) : %.1f %%\n", 100 * mean(est$sd_ehpad <= 1.3)))
cat(sprintf("Estimations à la borne (< 0,05) : %.1f %%\n", 100 * mean(est$sd_ehpad < 0.05)))
write.csv(est, "output/tables/simulation_variance_ehpad.csv", row.names = FALSE)

p <- ggplot(est, aes(sd_ehpad)) +
  geom_histogram(bins = 30, fill = "#1F5FA8", colour = "white") +
  geom_vline(xintercept = truth$sd_ehpad, colour = "red", linewidth = 1) +
  geom_vline(xintercept = 1.22, colour = "grey30", linetype = 2, linewidth = 1) +
  labs(x = "Écart-type inter-EHPAD estimé", y = "Nombre de simulations",
       title = "200 simulations : estimation de l'écart-type inter-EHPAD (24 clusters)",
       subtitle = "Rouge : vraie valeur (4) ; pointillé : valeur observée dans le jeu analysé (1,22)") +
  theme_minimal(base_size = 11)
ggsave("output/figures/simulation_variance_ehpad.png", p, width = 7.5, height = 4.5, dpi = 150, bg = "white")
