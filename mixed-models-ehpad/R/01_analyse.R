# =============================================================================
# 01_analyse.R
# Analyse des données longitudinales en cluster par modèles linéaires mixtes
#   1. Pourquoi un modèle naïf (MCO) est faux : observations non indépendantes
#   2. Construction pas à pas du modèle mixte (intercepts puis pente aléatoires)
#   3. Effet de l'intervention (interaction bras x temps), contraste à M12
#   4. ICC et effet de plan (design effect)
#   5. Données manquantes : modèle mixte (MAR) vs analyse en cas complets
#   6. Critère binaire : modèle linéaire généralisé mixte (GLMM, logit)
#   7. Diagnostics et vérification des paramètres simulés
# =============================================================================

suppressPackageStartupMessages({
  library(lme4); library(lmerTest); library(emmeans); library(ggplot2)
})
emm_options(msg.interaction = FALSE)
ctrl <- lmerControl(optimizer = "bobyqa")

d <- read.csv("data/ehpad_longitudinal.csv", stringsAsFactors = FALSE)
d$BRAS    <- factor(d$BRAS, levels = c("Controle", "Intervention"))
d$AGE_C   <- d$AGE - 85                  # âge centré : intercept interprétable
d$DEMENCE <- factor(d$DEMENCE, labels = c("Non", "Oui"))
truth <- readRDS("data/truth.rds")$truth

out <- character()                        # rapport texte
say <- function(...) { line <- sprintf(...); out <<- c(out, line); cat(line, "\n") }
fmt_ci <- function(est, lo, hi, d = 2) sprintf(paste0("%.", d, "f [%.", d, "f ; %.", d, "f]"), est, lo, hi)

say("== Données : %d EHPAD, %d résidents, %d mesures ==",
    length(unique(d$EHPAD)), length(unique(d$ID)), nrow(d))

# ---------------------------------------------------------------------------
# 1. Modèle naïf : régression linéaire ordinaire (ignore la hiérarchie)
# ---------------------------------------------------------------------------
m_ols <- lm(SCORE ~ BRAS * MOIS + AGE_C + DEMENCE, data = d)

# ---------------------------------------------------------------------------
# 2. Modèles mixtes, du plus simple au plus complet (estimés en ML pour les
#    comparer par test du rapport de vraisemblance, effets fixes identiques)
# ---------------------------------------------------------------------------
f_fix <- SCORE ~ BRAS * MOIS + AGE_C + DEMENCE
m1 <- lmer(update(f_fix, . ~ . + (1 | EHPAD)),                 data = d, REML = FALSE, control = ctrl)
m2 <- lmer(update(f_fix, . ~ . + (1 | EHPAD) + (1 | ID)),      data = d, REML = FALSE, control = ctrl)
m3 <- lmer(update(f_fix, . ~ . + (1 | EHPAD) + (1 + MOIS | ID)), data = d, REML = FALSE, control = ctrl)

cmp <- anova(m1, m2, m3)
say("\n== Comparaison des structures aléatoires (ML) ==")
cmp_tab <- data.frame(
  Modele = c("EHPAD", "EHPAD + resident", "EHPAD + resident (intercept + pente)"),
  AIC = round(cmp$AIC, 1), BIC = round(cmp$BIC, 1), logLik = round(cmp$logLik, 1),
  Chi2 = round(cmp$Chisq, 1), ddl = cmp$Df, p = format.pval(cmp$`Pr(>Chisq)`, digits = 2, eps = 1e-4))
print(cmp_tab, row.names = FALSE)
out <- c(out, capture.output(print(cmp_tab, row.names = FALSE)))
# NB : tester une variance à 0 est un test en bord d'espace ; la p-valeur du
# rapport de vraisemblance est conservatrice (mélange de chi2), conclusion inchangée.

# Modèle final réestimé en REML (estimation non biaisée des variances)
m_fin <- lmer(SCORE ~ BRAS * MOIS + AGE_C + DEMENCE + (1 | EHPAD) + (1 + MOIS | ID),
              data = d, REML = TRUE, control = ctrl)

# ---------------------------------------------------------------------------
# 3. Effets fixes (ddl de Satterthwaite) et comparaison au modèle naïf
# ---------------------------------------------------------------------------
fe  <- summary(m_fin)$coefficients
ols <- summary(m_ols)$coefficients
key <- c("(Intercept)", "BRASIntervention", "MOIS", "AGE_C", "DEMENCEOui", "BRASIntervention:MOIS")
lab <- c("Intercept (contrôle, M0)", "Bras intervention (M0)", "Pente contrôle (/mois)",
         "Âge (/an au-delà de 85)", "Troubles cognitifs", "Différence de pente (/mois)")
vrai <- c(truth$b0, 0, truth$slope_ctl, truth$b_age, truth$b_demence, truth$slope_diff)
# IC fondés sur la loi t avec les ddl de Satterthwaite (cohérents avec les p-valeurs)
tq   <- qt(0.975, fe[key, 3])
ci_m <- cbind(fe[key, 1] - tq * fe[key, 2], fe[key, 1] + tq * fe[key, 2])
rownames(ci_m) <- key

t_fix <- data.frame(
  Parametre = lab, Valeur_simulee = vrai,
  Mixte_estimation_IC95 = fmt_ci(fe[key, 1], ci_m[key, 1], ci_m[key, 2]),
  Mixte_ES = round(fe[key, 2], 3),
  Naif_ES  = round(ols[key, 2], 3),
  Ratio_ES = round(fe[key, 2] / ols[key, 2], 2),
  p_mixte  = format.pval(fe[key, 5], digits = 2, eps = 1e-4),
  check.names = FALSE)
say("\n== Effets fixes : modèle mixte (REML) vs modèle naïf ==")
print(t_fix, row.names = FALSE)
out <- c(out, capture.output(print(t_fix, row.names = FALSE)))

# Contraste à 12 mois : différence de score intervention - contrôle
emm  <- emmeans(m_fin, ~ BRAS | MOIS, at = list(MOIS = c(0, 3, 6, 12)),
                lmer.df = "satterthwaite")
ctr  <- summary(contrast(emm, method = "revpairwise"), infer = TRUE)
c12  <- ctr[ctr$MOIS == 12, ]
say("\nDifférence de score à M12 (intervention - contrôle) : %s points, p = %s",
    fmt_ci(c12$estimate, c12$lower.CL, c12$upper.CL, 1), format.pval(c12$p.value, digits = 2))

# ---------------------------------------------------------------------------
# 4. Composantes de variance, ICC et effet de plan
# ---------------------------------------------------------------------------
vc <- as.data.frame(VarCorr(m_fin))
v_e  <- vc$vcov[vc$grp == "EHPAD"]
v_i  <- vc$vcov[vc$grp == "ID" & vc$var1 == "(Intercept)" & is.na(vc$var2)]
v_s  <- vc$vcov[vc$grp == "ID" & vc$var1 == "MOIS" & is.na(vc$var2)]
v_r  <- sigma(m_fin)^2
icc_ehpad <- v_e / (v_e + v_i + v_r)
icc_pat   <- (v_e + v_i) / (v_e + v_i + v_r)
m_bar     <- mean(table(d$EHPAD[d$MOIS == 0]))
deff      <- 1 + (m_bar - 1) * icc_ehpad
# IC à 95 % par profil de vraisemblance pour les écarts-types
# (profil calculé avec l'optimiseur par défaut, plus stable pour le profilage ;
#  contrôle : chaque estimation doit tomber dans son intervalle)
m_prof <- update(m_fin, control = lmerControl())
prof <- suppressWarnings(suppressMessages(
  confint(m_prof, parm = "theta_", oldNames = FALSE, method = "profile")))
rows <- c("sd_(Intercept)|EHPAD", "sd_(Intercept)|ID", "sd_MOIS|ID", "sigma")
t_var <- data.frame(
  Composante = c("EHPAD (intercept)", "Résident (intercept)", "Résident (pente)", "Résiduelle"),
  Ecart_type_estime_IC95 = fmt_ci(sqrt(c(v_e, v_i, v_s, v_r)), prof[rows, 1], prof[rows, 2]),
  Ecart_type_simule = c(truth$sd_ehpad, truth$sd_pat, truth$sd_slope, truth$sd_eps))
say("\n== Composantes de variance ==")
print(t_var, row.names = FALSE)
out <- c(out, capture.output(print(t_var, row.names = FALSE)))
say("ICC EHPAD (à M0) = %.3f ; ICC même résident (à M0) = %.3f", icc_ehpad, icc_pat)
say("Effet de plan = 1 + (m - 1) x ICC = 1 + (%.1f - 1) x %.3f = %.2f", m_bar, icc_ehpad, deff)
say("-> le nombre effectif de résidents indépendants est divisé par %.2f", deff)
say("Avec seulement 24 EHPAD, la variance inter-EHPAD est estimée de façon très imprécise (voir son IC) :")
say("c'est le nombre de clusters, plus que leur taille, qui détermine cette précision.")

# ---------------------------------------------------------------------------
# 5. Données manquantes : analyse en cas complets à M12 vs modèle mixte
# ---------------------------------------------------------------------------
cc   <- subset(d, MOIS == 12)
m_cc <- lm(SCORE ~ BRAS + AGE_C + DEMENCE, data = cc)
full <- readRDS("data/truth.rds")$complete
full$AGE_C <- full$AGE - 85
mean_obs  <- tapply(cc$SCORE, cc$BRAS, mean)
mean_true <- tapply(full$SCORE[full$MOIS == 12], full$BRAS[full$MOIS == 12], mean)
# Prédiction à M12 pour TOUS les résidents randomisés, y compris ceux sortis :
# les BLUP individuels exploitent leurs mesures antérieures (logique MAR).
nd <- subset(full, MOIS == 12)
nd$BRAS <- factor(nd$BRAS, levels = levels(d$BRAS))
nd$DEMENCE <- factor(nd$DEMENCE, levels = 0:1, labels = c("Non", "Oui"))
nd$pred <- predict(m_fin, newdata = nd, re.form = NULL, allow.new.levels = TRUE)
emm12 <- data.frame(emmean = tapply(nd$pred, nd$BRAS, mean))
say("\n== Données manquantes (sorties d'étude liées à l'autonomie : MAR) ==")
say("Score moyen à M12, contrôle : vrai (tous les résidents) %.1f | cas complets %.1f | modèle mixte %.1f",
    mean_true[["Controle"]], mean_obs[["Controle"]], emm12$emmean[1])
say("Score moyen à M12, intervention : vrai %.1f | cas complets %.1f | modèle mixte %.1f",
    mean_true[["Intervention"]], mean_obs[["Intervention"]], emm12$emmean[2])
say("-> les résidents sortis avaient une autonomie plus basse : les cas complets surestiment le score ;")
say("   le modèle mixte utilise toutes les mesures disponibles et reste valide sous l'hypothèse MAR.")

# ---------------------------------------------------------------------------
# 6. GLMM : dénutrition (binaire), intercepts aléatoires EHPAD et résident
# ---------------------------------------------------------------------------
g1 <- glmer(DENUTRITION ~ BRAS * MOIS + AGE_C + DEMENCE + (1 | EHPAD) + (1 | ID),
            data = d, family = binomial, nAGQ = 1,
            control = glmerControl(optimizer = "bobyqa"))
gfe <- summary(g1)$coefficients
gci <- confint(g1, parm = "beta_", method = "Wald")   # GLMM : pas de ddl, Wald (loi normale)
gk  <- c("BRASIntervention", "MOIS", "DEMENCEOui", "BRASIntervention:MOIS")
t_glmm <- data.frame(
  Terme = c("Bras intervention (M0)", "Temps (/mois)", "Troubles cognitifs", "Interaction bras x temps"),
  OR_IC95 = fmt_ci(exp(gfe[gk, 1]), exp(gci[gk, 1]), exp(gci[gk, 2])),
  p = format.pval(gfe[gk, 4], digits = 2, eps = 1e-4))
say("\n== GLMM logistique : dénutrition ==")
print(t_glmm, row.names = FALSE)
out <- c(out, capture.output(print(t_glmm, row.names = FALSE)))
say("Les OR sont conditionnels (à effets aléatoires fixés), plus éloignés de 1 qu'un OR marginal (GEE).")

# ---------------------------------------------------------------------------
# 7. Tables et figures
# ---------------------------------------------------------------------------
write.csv(cmp_tab, "output/tables/comparaison_modeles.csv", row.names = FALSE)
write.csv(t_fix,   "output/tables/effets_fixes_mixte_vs_naif.csv", row.names = FALSE)
write.csv(t_var,   "output/tables/composantes_variance.csv", row.names = FALSE)
write.csv(t_glmm,  "output/tables/glmm_denutrition.csv", row.names = FALSE)
writeLines(out, "output/rapport_resultats.txt")

cols <- c(Controle = "#7A7A7A", Intervention = "#1F5FA8")
labs_bras <- c(Controle = "Contrôle", Intervention = "Intervention")

# Figure 1 : trajectoires individuelles + moyennes prédites par le modèle
set.seed(1)
ids  <- unlist(lapply(split(unique(d[, c("ID", "BRAS")]), ~BRAS),
                      function(x) sample(x$ID, 25)))
pred <- as.data.frame(emm)
p1 <- ggplot() +
  geom_line(data = subset(d, ID %in% ids), aes(MOIS, SCORE, group = ID, colour = BRAS),
            alpha = .25, linewidth = .4) +
  geom_ribbon(data = pred, aes(MOIS, ymin = lower.CL, ymax = upper.CL, fill = BRAS), alpha = .2) +
  geom_line(data = pred, aes(MOIS, emmean, colour = BRAS), linewidth = 1.3) +
  scale_colour_manual(values = cols, labels = labs_bras, name = NULL) +
  scale_fill_manual(values = cols, labels = labs_bras, name = NULL) +
  scale_x_continuous(breaks = c(0, 3, 6, 12)) +
  labs(x = "Mois de suivi", y = "Score d'autonomie (0-100)",
       title = "Évolution de l'autonomie : trajectoires individuelles et moyennes du modèle mixte",
       subtitle = sprintf("25 résidents tirés au hasard par bras ; écart à M12 = %.1f points [%.1f ; %.1f]",
                          c12$estimate, c12$lower.CL, c12$upper.CL)) +
  theme_minimal(base_size = 11) + theme(legend.position = "top")
ggsave("output/figures/trajectoires.png", p1, width = 8.5, height = 5.2, dpi = 150)

# Figure 2 : effets aléatoires des EHPAD (BLUP) avec intervalles
re  <- ranef(m_fin, condVar = TRUE)$EHPAD
pv  <- attr(re, "postVar")[1, 1, ]
reb <- data.frame(EHPAD = rownames(re), u = re[, 1], se = sqrt(pv))
reb <- merge(reb, unique(d[, c("EHPAD", "BRAS")]))
reb$EHPAD <- factor(reb$EHPAD, levels = reb$EHPAD[order(reb$u)])
p2 <- ggplot(reb, aes(u, EHPAD, colour = BRAS)) +
  geom_vline(xintercept = 0, colour = "grey60") +
  geom_errorbarh(aes(xmin = u - 1.96 * se, xmax = u + 1.96 * se), height = 0) +
  geom_point(size = 2) +
  scale_colour_manual(values = cols, labels = labs_bras, name = NULL) +
  labs(x = "Écart de l'EHPAD au score moyen (points)", y = NULL,
       title = "Effets aléatoires des EHPAD (BLUP) et IC 95 %") +
  theme_minimal(base_size = 11) + theme(legend.position = "top")
ggsave("output/figures/effets_ehpad.png", p2, width = 7, height = 6, dpi = 150)

# Figure 3 : diagnostics (résidus vs ajustés, QQ des résidus et des effets résidents)
png("output/figures/diagnostics.png", width = 1500, height = 500, res = 130)
par(mfrow = c(1, 3), mar = c(4, 4, 2.5, 1))
plot(fitted(m_fin), resid(m_fin), pch = 16, cex = .4, col = "#1F5FA866",
     xlab = "Valeurs ajustées", ylab = "Résidus", main = "Résidus vs ajustés"); abline(h = 0, col = 2)
qqnorm(resid(m_fin), pch = 16, cex = .4, main = "QQ-plot des résidus"); qqline(resid(m_fin), col = 2)
qqnorm(ranef(m_fin)$ID[, 1], pch = 16, cex = .5, main = "QQ-plot des intercepts résidents")
qqline(ranef(m_fin)$ID[, 1], col = 2)
dev.off()

message("\nRésultats écrits dans output/")
