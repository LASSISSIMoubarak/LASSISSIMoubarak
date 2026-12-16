# =============================================================================
# 05_tlf.R
# Tables, listings et figures (TLF) à partir des jeux ADaM
#   T-14.1.1  Caractéristiques démographiques (ITT)
#   T-14.3.1  EI émergents par SOC / terme préféré (population de tolérance)
#   T-14.2.1  Analyse de survie : médianes KM, HR de Cox (PFS, OS)
#   F-14.2.1  Courbes de Kaplan-Meier PFS et OS avec effectifs à risque
# =============================================================================

suppressPackageStartupMessages({
  library(dplyr); library(tidyr); library(survival); library(ggplot2)
})

adsl  <- readRDS("data/adam/adsl.rds")
adae  <- readRDS("data/adam/adae.rds")
adtte <- readRDS("data/adam/adtte.rds")

dir.create("output/tables",  showWarnings = FALSE, recursive = TRUE)
dir.create("output/figures", showWarnings = FALSE, recursive = TRUE)

arms <- c("Placebo", "SIMTAB 10 mg")
itt  <- adsl |> filter(ITTFL == "Y") |> mutate(TRT01P = factor(TRT01P, arms))
N    <- table(itt$TRT01P)
col_names <- c(sprintf("%s (N=%d)", arms, N), sprintf("Total (N=%d)", sum(N)))

write_md <- function(df, path, title, note = NULL) {
  hdr <- paste0("| ", paste(names(df), collapse = " | "), " |")
  sep <- paste0("|", paste(rep("---", ncol(df)), collapse = "|"), "|")
  rows <- apply(df, 1, function(r) paste0("| ", paste(r, collapse = " | "), " |"))
  writeLines(c(paste("###", title), "", hdr, sep, rows, "", note), path)
}
pct <- function(n, d) sprintf("%d (%.1f%%)", n, 100 * n / d)

# --- T-14.1.1 Démographie ----------------------------------------------------
demo_cont <- function(x, g) {
  f <- function(v) c(sprintf("%.1f (%.1f)", mean(v), sd(v)),
                     sprintf("%.0f", median(v)), sprintf("%.0f ; %.0f", min(v), max(v)))
  m <- cbind(sapply(arms, function(a) f(x[g == a])), f(x))
  out <- data.frame(c("Âge (ans) - moyenne (ET)", "  médiane", "  min ; max"), m)
  setNames(out, c("Variable", col_names))
}
demo_cat <- function(x, g, label) {
  lv <- sort(unique(x))
  m <- sapply(c(arms, "Total"), function(a) {
    sel <- if (a == "Total") rep(TRUE, length(x)) else g == a
    sapply(lv, function(l) pct(sum(x[sel] == l), sum(sel)))
  })
  out <- data.frame(c(label, paste0("  ", lv)), rbind(rep("", 3), matrix(m, ncol = 3)))
  setNames(out, c("Variable", col_names))
}
t_demo <- bind_rows(
  demo_cont(itt$AGE, itt$TRT01P),
  demo_cat(itt$AGEGR1, itt$TRT01P, "Classe d'âge, n (%)"),
  demo_cat(itt$SEX, itt$TRT01P, "Sexe, n (%)"),
  demo_cat(itt$RACE, itt$TRT01P, "Origine, n (%)"),
  demo_cat(itt$COUNTRY, itt$TRT01P, "Pays, n (%)")
)
names(t_demo) <- c("Variable", col_names)
write.csv(t_demo, "output/tables/t_14_1_1_demographie.csv", row.names = FALSE)
write_md(t_demo, "output/tables/t_14_1_1_demographie.md",
         "Tableau 14.1.1 - Caractéristiques démographiques (population ITT)")

# --- T-14.3.1 EI émergents ---------------------------------------------------
saf  <- adsl |> filter(SAFFL == "Y")
Ns   <- table(factor(saf$TRT01A, arms))
teae <- adae |> filter(TRTEMFL == "Y", SAFFL == "Y") |> mutate(TRT01A = factor(TRT01A, arms))

count_subj <- function(d) sapply(arms, function(a)
  pct(n_distinct(d$USUBJID[d$TRT01A == a]), Ns[[a]]))

t_ae <- bind_rows(
  data.frame(Terme = "Au moins un EI émergent", t(count_subj(teae)), check.names = FALSE),
  data.frame(Terme = "Au moins un EI de grade >= 3", t(count_subj(filter(teae, ATOXGRN >= 3))),
             check.names = FALSE),
  data.frame(Terme = "Au moins un EI grave", t(count_subj(filter(teae, AESER == "Y"))),
             check.names = FALSE),
  data.frame(Terme = "Au moins un EI lié au traitement",
             t(count_subj(filter(teae, AEREL %in% c("POSSIBLY RELATED", "RELATED")))),
             check.names = FALSE),
  bind_rows(lapply(sort(unique(teae$AEBODSYS)), function(soc) {
    d <- filter(teae, AEBODSYS == soc)
    pts <- sort(unique(d$AEDECOD))
    bind_rows(
      data.frame(Terme = soc, t(count_subj(d)), check.names = FALSE),
      bind_rows(lapply(pts, function(p)
        data.frame(Terme = paste0("  ", p), t(count_subj(filter(d, AEDECOD == p))),
                   check.names = FALSE))))
  }))
)
names(t_ae) <- c("SOC / terme préféré (MedDRA)", sprintf("%s (N=%d)", arms, Ns))
write.csv(t_ae, "output/tables/t_14_3_1_ei.csv", row.names = FALSE)
write_md(t_ae, "output/tables/t_14_3_1_ei.md",
         "Tableau 14.3.1 - Patients avec EI émergents, n (%) (population de tolérance)",
         "Un patient est compté une fois par ligne. EI émergent : début entre J1 et 30 jours après la dernière prise.")

# --- T-14.2.1 Survie : médianes KM et HR de Cox -----------------------------
surv_summary <- function(pcd) {
  d   <- adtte |> filter(PARAMCD == pcd, ITTFL == "Y") |>
    mutate(TRT01P = factor(TRT01P, arms), EVENT = 1 - CNSR)
  km  <- survfit(Surv(AVAL, EVENT) ~ TRT01P, data = d, conf.type = "log-log")  # = défaut SAS LIFETEST
  tb  <- summary(km)$table
  cox <- coxph(Surv(AVAL, EVENT) ~ TRT01P, data = d)
  coxa <- coxph(Surv(AVAL, EVENT) ~ TRT01P + AGE + SEX, data = d)
  lr  <- survdiff(Surv(AVAL, EVENT) ~ TRT01P, data = d)
  ci  <- function(m) sprintf("%.2f [%.2f ; %.2f]", exp(coef(m))[1],
                             exp(confint(m))[1, 1], exp(confint(m))[1, 2])
  med <- function(i) sprintf("%.1f [%.1f ; %s]", tb[i, "median"], tb[i, "0.95LCL"],
                             ifelse(is.na(tb[i, "0.95UCL"]), "NA", sprintf("%.1f", tb[i, "0.95UCL"])))
  list(km = km, data = d, cox = cox,
       row = data.frame(
         `Critère` = pcd,
         `Événements Placebo` = pct(tb[1, "events"], tb[1, "n.start"]),
         `Événements SIMTAB` = pct(tb[2, "events"], tb[2, "n.start"]),
         `Médiane Placebo (mois) [IC95]` = med(1),
         `Médiane SIMTAB (mois) [IC95]` = med(2),
         `HR [IC95] (Cox)` = ci(cox),
         `HR ajusté âge + sexe [IC95]` = ci(coxa),
         `p log-rank` = format.pval(1 - pchisq(lr$chisq, 1), digits = 2, eps = 1e-4),
         check.names = FALSE))
}
res <- list(PFS = surv_summary("PFS"), OS = surv_summary("OS"))
t_surv <- bind_rows(res$PFS$row, res$OS$row)
write.csv(t_surv, "output/tables/t_14_2_1_survie.csv", row.names = FALSE)
write_md(t_surv, "output/tables/t_14_2_1_survie.md",
         "Tableau 14.2.1 - Survie sans progression et survie globale (population ITT)",
         "HR < 1 en faveur de SIMTAB 10 mg. Médianes de Kaplan-Meier, IC à 95 % (log-log).")

# Test de l'hypothèse des risques proportionnels (Schoenfeld)
ph <- sapply(res, function(r) cox.zph(r$cox)$table["GLOBAL", "p"])
writeLines(sprintf("%s : p (Schoenfeld, global) = %.3f", names(ph), ph),
           "output/tables/check_proportional_hazards.txt")

# --- F-14.2.1 Courbes de Kaplan-Meier ----------------------------------------
km_plot <- function(r, title, english = FALSE) {
  s <- summary(r$km, times = seq(0, max(r$data$AVAL), by = 0.25), extend = TRUE)
  curve <- data.frame(time = s$time, surv = s$surv, strata = sub("TRT01P=", "", s$strata))
  # vraie fonction en escalier à partir de l'objet survfit
  st <- data.frame(time = r$km$time, surv = r$km$surv, n.censor = r$km$n.censor,
                   strata = rep(sub("TRT01P=", "", names(r$km$strata)), r$km$strata))
  st <- bind_rows(data.frame(time = 0, surv = 1, n.censor = 0, strata = arms), st)
  risk_t <- seq(0, floor(max(r$data$AVAL) / 6) * 6, by = 6)
  sr <- summary(r$km, times = risk_t, extend = TRUE)
  risk <- data.frame(time = sr$time, n = sr$n.risk, strata = sub("TRT01P=", "", sr$strata))
  hr <- exp(coef(r$cox)); hci <- exp(confint(r$cox))
  cols <- c("Placebo" = "#7A7A7A", "SIMTAB 10 mg" = "#1F5FA8")

  ggplot(st, aes(time, surv, colour = strata)) +
    geom_step(linewidth = 0.8) +
    geom_point(data = filter(st, n.censor > 0), shape = 3, size = 1.6) +
    geom_text(data = risk, aes(x = time, y = ifelse(strata == "Placebo", -0.13, -0.20), label = n),
              size = 3, show.legend = FALSE) +
    annotate("text", x = -Inf, y = c(-0.13, -0.20), label = c("Placebo", "SIMTAB"),
             hjust = 1.05, size = 3, colour = cols) +
    annotate("text", x = max(st$time) * 0.98, y = 0.95, hjust = 1, size = 3.6,
             label = sprintf(if (english) "HR = %.2f [95%% CI %.2f ; %.2f]" else
                               "HR = %.2f [IC95 %.2f ; %.2f]", hr, hci[1], hci[2])) +
    scale_colour_manual(values = cols, name = NULL) +
    scale_x_continuous(breaks = risk_t, name = if (english) "Months since randomization" else
                         "Mois depuis la randomisation") +
    scale_y_continuous(labels = scales::percent, breaks = seq(0, 1, .25),
                       name = if (english) "Survival probability" else "Probabilité de survie") +
    coord_cartesian(ylim = c(-0.22, 1), clip = "off") +
    geom_hline(yintercept = -0.06, colour = "grey85") +
    labs(title = title, subtitle = if (english) "ITT population - numbers at risk below the axis" else
           "Population ITT - effectifs à risque sous l'axe") +
    theme_minimal(base_size = 11) +
    theme(legend.position = c(0.82, 0.78), panel.grid.minor = element_blank(),
          plot.margin = margin(10, 15, 10, 55))
}
ggsave("output/figures/f_14_2_1_km_pfs.png",
       km_plot(res$PFS, "Survie sans progression (RECIST 1.1)"),
       width = 8, height = 5.5, dpi = 150, bg = "white")
ggsave("output/figures/f_14_2_1_km_pfs_en.png",
       km_plot(res$PFS, "Progression-free survival (RECIST 1.1)", english = TRUE),
       width = 8, height = 5.5, dpi = 150, bg = "white")
ggsave("output/figures/f_14_2_2_km_os.png",
       km_plot(res$OS, "Survie globale"),
       width = 8, height = 5.5, dpi = 150, bg = "white")

saveRDS(t_surv, "output/tables/t_14_2_1_survie.rds")
message("TLF produits dans output/")
print(t_surv[, c(1, 4, 5, 6, 8)], row.names = FALSE)
