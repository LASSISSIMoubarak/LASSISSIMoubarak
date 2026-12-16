# =============================================================================
# 00_simulate_raw.R
# Simulation des données brutes (type export EDC) d'un essai fictif :
#   SIM-ONC-301 : essai de phase III randomisé, en double aveugle,
#   SIMTAB 10 mg vs placebo, cancer bronchique non à petites cellules avancé.
# Critère principal : survie sans progression (PFS) ; secondaire : survie globale (OS).
# Toutes les données sont SIMULÉES : aucun patient réel.
# =============================================================================

suppressPackageStartupMessages({
  library(dplyr)
})

set.seed(20261216)

n          <- 300
study_id   <- "SIM-ONC-301"
cutoff_dt  <- as.Date("2025-12-31")     # date de gel des données
cycle_len  <- 21                         # cycle de 21 jours
assess_int <- 56                         # évaluation tumorale toutes les 8 semaines

# --- Démographie et randomisation --------------------------------------------
sites <- data.frame(
  SITEID  = sprintf("%03d", 101:108),
  COUNTRY = c("FRA", "FRA", "FRA", "BEL", "DEU", "DEU", "ESP", "ITA")
)

raw_dm <- data.frame(
  SUBJID = sprintf("%04d", seq_len(n)),
  SITEID = sample(sites$SITEID, n, replace = TRUE, prob = c(.18, .14, .12, .1, .14, .1, .12, .1)),
  SEX    = sample(c("M", "F"), n, replace = TRUE, prob = c(.58, .42)),
  AGE    = pmin(pmax(round(rnorm(n, 63, 9)), 32), 85),
  RACE   = sample(c("WHITE", "BLACK OR AFRICAN AMERICAN", "ASIAN", "OTHER"),
                  n, replace = TRUE, prob = c(.86, .06, .05, .03)),
  ECOG   = sample(c(0, 1), n, replace = TRUE, prob = c(.45, .55))
) |>
  left_join(sites, by = "SITEID")

# Consentement puis randomisation 1:1 entre janvier 2023 et juin 2024
raw_dm$ICDT   <- as.Date("2023-01-02") + sort(sample(0:545, n, replace = TRUE))
raw_dm$RANDDT <- raw_dm$ICDT + sample(3:21, n, replace = TRUE)
raw_dm$ARM    <- sample(rep(c("SIMTAB 10 mg", "Placebo"), each = n / 2))

# --- Temps d'événement latents (en jours) ------------------------------------
# PFS médiane : placebo 6 mois, SIMTAB 9,5 mois (HR ~ 0,63)
# Effets de l'ECOG et de l'âge pour avoir des covariables pronostiques réalistes
med_pfs <- ifelse(raw_dm$ARM == "Placebo", 6, 9.5) * 30.4375
lp      <- 0.35 * raw_dm$ECOG + 0.012 * (raw_dm$AGE - 63)
t_prog  <- rexp(n, rate = log(2) / med_pfs * exp(lp))
# Survie après progression : médiane 8 mois (même distribution dans les 2 bras)
t_death <- t_prog + rexp(n, rate = log(2) / (8 * 30.4375))
# Quelques décès sans progression documentée (~6 %)
death_first <- runif(n) < 0.06
t_death[death_first] <- t_prog[death_first] * runif(sum(death_first), 0.5, 0.95)

# Sortie d'étude (perdu de vue / retrait de consentement)
t_drop <- rexp(n, rate = 1 / (150 * 30.4375))

# --- Évaluations tumorales (RECIST 1.1, réponse globale) ---------------------
raw_tu <- list()
raw_ds <- list()
raw_ex <- list()

for (i in seq_len(n)) {
  rand  <- raw_dm$RANDDT[i]
  admin <- as.numeric(cutoff_dt - rand)                 # suivi administratif max
  death <- t_death[i]
  drop  <- t_drop[i]
  end_fu <- min(death, drop, admin)                     # fin du suivi

  # Calendrier d'évaluations jusqu'à la fin du suivi
  sched <- if (end_fu >= assess_int) seq(assess_int, end_fu, by = assess_int) else numeric(0)
  sched <- sched + sample(-4:4, length(sched), replace = TRUE)
  sched <- sched[sched > 0 & sched <= end_fu]

  # La progression est constatée à la première évaluation après t_prog
  pd_idx <- which(sched >= t_prog[i])[1]
  if (!is.na(pd_idx)) sched <- sched[seq_len(pd_idx)]

  if (length(sched) > 0) {
    resp <- rep("SD", length(sched))
    # Quelques réponses partielles, plus fréquentes sous SIMTAB
    p_pr <- ifelse(raw_dm$ARM[i] == "Placebo", .10, .28)
    if (runif(1) < p_pr && length(sched) >= 2) resp[1:(length(sched) - 1)] <- "PR"
    if (!is.na(pd_idx)) resp[length(sched)] <- "PD"
    raw_tu[[i]] <- data.frame(SUBJID = raw_dm$SUBJID[i],
                              VISIT  = paste("SEMAINE", round(seq_along(sched) * 8)),
                              TUDT   = rand + round(sched),
                              OVRLRESP = resp)
  }

  # Traitement : J1 = randomisation + 1 à 3 jours, jusqu'à progression,
  # toxicité (arrêt prématuré ~12 %) ou fin de suivi
  trt_start <- rand + sample(1:3, 1)
  stop_day  <- min(ifelse(is.na(pd_idx), end_fu, sched[pd_idx]), end_fu)
  if (runif(1) < .12) stop_day <- stop_day * runif(1, .2, .8)
  n_cyc <- max(1, floor(stop_day / cycle_len))
  cyc_start <- trt_start + (seq_len(n_cyc) - 1) * cycle_len
  raw_ex[[i]] <- data.frame(SUBJID = raw_dm$SUBJID[i],
                            CYCLE  = seq_len(n_cyc),
                            EXSTDT = cyc_start,
                            EXENDT = cyc_start + cycle_len - 1,
                            DOSE   = ifelse(raw_dm$ARM[i] == "Placebo", 0, 10))

  # Statut de fin d'étude
  if (death <= min(drop, admin)) {
    status <- "DEATH"; dsdt <- rand + round(death)
  } else if (drop <= admin) {
    status <- "LOST TO FOLLOW-UP"; dsdt <- rand + round(drop)
  } else {
    status <- "ONGOING"; dsdt <- cutoff_dt
  }
  raw_ds[[i]] <- data.frame(SUBJID = raw_dm$SUBJID[i], STATUS = status, DSDT = dsdt,
                            LASTCONTDT = rand + round(end_fu))
}

raw_tu <- bind_rows(raw_tu)
raw_ds <- bind_rows(raw_ds)
raw_ex <- bind_rows(raw_ex)
# Les expositions ne peuvent pas dépasser la date de fin de suivi
raw_ex <- raw_ex |>
  left_join(raw_ds |> select(SUBJID, LASTCONTDT), by = "SUBJID") |>
  filter(EXSTDT <= LASTCONTDT) |>
  mutate(EXENDT = pmin(EXENDT, LASTCONTDT)) |>
  select(-LASTCONTDT)

# --- Effets indésirables -----------------------------------------------------
ae_dict <- data.frame(
  # Termes verbatim saisis par l'investigateur (ASCII, requis par le format XPT v5)
  AETERM   = c("NAUSEA", "TIREDNESS", "DIARRHEA", "SKIN RASH", "LOW NEUTROPHIL COUNT",
               "ANEMIA", "HIGH BLOOD PRESSURE", "HEADACHE", "COUGH", "PNEUMONIA"),
  AEDECOD  = c("Nausea", "Fatigue", "Diarrhoea", "Rash", "Neutropenia",
               "Anaemia", "Hypertension", "Headache", "Cough", "Pneumonia"),
  AEBODSYS = c("Gastrointestinal disorders", "General disorders and administration site conditions",
               "Gastrointestinal disorders", "Skin and subcutaneous tissue disorders",
               "Blood and lymphatic system disorders", "Blood and lymphatic system disorders",
               "Vascular disorders", "Nervous system disorders",
               "Respiratory, thoracic and mediastinal disorders", "Infections and infestations"),
  p_pbo    = c(.15, .25, .10, .05, .03, .12, .06, .12, .15, .06),
  p_trt    = c(.32, .38, .30, .26, .18, .20, .17, .13, .15, .09)
)

raw_ae <- list()
for (i in seq_len(n)) {
  ex_i <- raw_ex[raw_ex$SUBJID == raw_dm$SUBJID[i], ]
  if (nrow(ex_i) == 0) next
  t0 <- min(ex_i$EXSTDT); t1 <- max(ex_i$EXENDT)
  p  <- if (raw_dm$ARM[i] == "Placebo") ae_dict$p_pbo else ae_dict$p_trt
  hit <- which(runif(nrow(ae_dict)) < pmin(1, p * (1 + as.numeric(t1 - t0) / 365)))
  if (length(hit) == 0) next
  onset <- t0 + round(runif(length(hit), 0, as.numeric(t1 - t0) + 30))
  grade <- sample(1:4, length(hit), replace = TRUE, prob = c(.5, .3, .15, .05))
  raw_ae[[i]] <- data.frame(
    SUBJID = raw_dm$SUBJID[i],
    AETERM = ae_dict$AETERM[hit], AEDECOD = ae_dict$AEDECOD[hit],
    AEBODSYS = ae_dict$AEBODSYS[hit],
    AESTDT = onset,
    AEENDT = onset + sample(2:40, length(hit), replace = TRUE),
    AETOXGR = grade,
    AESER  = ifelse(grade >= 3 & runif(length(hit)) < .5, "Y", "N"),
    AEREL  = ifelse(raw_dm$ARM[i] == "Placebo",
                    sample(c("NOT RELATED", "POSSIBLY RELATED"), length(hit), TRUE, c(.7, .3)),
                    sample(c("NOT RELATED", "POSSIBLY RELATED", "RELATED"), length(hit), TRUE, c(.3, .35, .35)))
  )
}
raw_ae <- bind_rows(raw_ae)
# Pas d'EI enregistré après la fin du suivi
raw_ae <- raw_ae |>
  left_join(raw_ds |> select(SUBJID, LASTCONTDT), by = "SUBJID") |>
  filter(AESTDT <= LASTCONTDT) |>
  mutate(AEENDT = if_else(AEENDT > LASTCONTDT, as.Date(NA), AEENDT)) |>
  select(-LASTCONTDT)

# --- Écriture -----------------------------------------------------------------
dir.create("data/raw", recursive = TRUE, showWarnings = FALSE)
write.csv(raw_dm, "data/raw/raw_dm.csv", row.names = FALSE)
write.csv(raw_ex, "data/raw/raw_ex.csv", row.names = FALSE)
write.csv(raw_ae, "data/raw/raw_ae.csv", row.names = FALSE)
write.csv(raw_tu, "data/raw/raw_tu.csv", row.names = FALSE)
write.csv(raw_ds, "data/raw/raw_ds.csv", row.names = FALSE)

message(sprintf("Données brutes : %d patients, %d expositions, %d EI, %d évaluations tumorales",
                nrow(raw_dm), nrow(raw_ex), nrow(raw_ae), nrow(raw_tu)))
