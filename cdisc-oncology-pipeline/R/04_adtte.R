# =============================================================================
# 04_adtte.R
# ADTTE (Basic Data Structure, time-to-event) avec {admiral}
# Paramètres : PFS (survie sans progression, RECIST 1.1) et OS (survie globale)
# Origine : date de randomisation (population ITT)
# Sources : ADSL, RS
# =============================================================================

source("R/utils.R")
suppressPackageStartupMessages(library(admiral))

adsl <- readRDS("data/adam/adsl.rds")
rs   <- readRDS("data/sdtm/rs.rds") |>
  derive_vars_dt(new_vars_prefix = "A", dtc = RSDTC)

# --- Définition des événements et censures ----------------------------------
pd_event <- event_source(
  dataset_name = "rs", filter = RSTESTCD == "OVRLRESP" & RSSTRESC == "PD", date = ADT,
  set_values_to = exprs(EVNTDESC = "DISEASE PROGRESSION", SRCDOM = "RS", SRCSEQ = RSSEQ))

death_event <- event_source(
  dataset_name = "adsl", filter = DTHFL == "Y", date = DTHDT,
  set_values_to = exprs(EVNTDESC = "DEATH", SRCDOM = "ADSL", SRCSEQ = NA_integer_))

last_assess_censor <- censor_source(
  dataset_name = "rs", filter = RSTESTCD == "OVRLRESP" & RSSTRESC %in% c("CR", "PR", "SD"),
  date = ADT, censor = 1,
  set_values_to = exprs(EVNTDESC = "LAST ADEQUATE TUMOR ASSESSMENT", SRCDOM = "RS",
                        SRCSEQ = RSSEQ))

rand_censor <- censor_source(
  dataset_name = "adsl", date = RANDDT, censor = 1,
  set_values_to = exprs(EVNTDESC = "RANDOMIZATION (NO POST-BASELINE ASSESSMENT)",
                        SRCDOM = "ADSL", SRCSEQ = NA_integer_))

alive_censor <- censor_source(
  dataset_name = "adsl", filter = DTHFL != "Y", date = LSTALVDT, censor = 1,
  set_values_to = exprs(EVNTDESC = "LAST KNOWN ALIVE", SRCDOM = "ADSL", SRCSEQ = NA_integer_))

src <- list(adsl = adsl, rs = rs)

# --- PFS : 1er événement parmi progression ou décès --------------------------
adtte <- derive_param_tte(
  dataset_adsl = adsl, source_datasets = src, start_date = RANDDT,
  event_conditions  = list(pd_event, death_event),
  censor_conditions = list(last_assess_censor, rand_censor),
  set_values_to = exprs(PARAMCD = "PFS", PARAM = "Progression-Free Survival (months)")
) |>
  # --- OS : décès toutes causes ---------------------------------------------
  derive_param_tte(
    dataset_adsl = adsl, source_datasets = src, start_date = RANDDT,
    event_conditions  = list(death_event),
    censor_conditions = list(alive_censor),
    set_values_to = exprs(PARAMCD = "OS", PARAM = "Overall Survival (months)")
  ) |>
  # Durée en jours (J1 = randomisation) puis en mois
  derive_vars_duration(new_var = ADURD, start_date = STARTDT, end_date = ADT,
                       out_unit = "days", add_one = TRUE) |>
  mutate(AVAL = round(ADURD / 30.4375, 4), AVALU = "MONTHS") |>
  derive_vars_merged(dataset_add = adsl, by_vars = exprs(STUDYID, USUBJID),
                     new_vars = exprs(TRT01P, TRT01PN, AGE, SEX, ITTFL)) |>
  select(STUDYID, USUBJID, PARAMCD, PARAM, TRT01P, TRT01PN, AGE, SEX, ITTFL,
         STARTDT, ADT, AVAL, AVALU, CNSR, EVNTDESC, SRCDOM, SRCSEQ) |>
  arrange(USUBJID, PARAMCD)

# --- Contrôles ---------------------------------------------------------------
stopifnot(
  nrow(adtte) == 2 * nrow(adsl),
  all(adtte$AVAL > 0),
  # PFS ne peut pas dépasser OS pour un même patient
  with(tidyr::pivot_wider(adtte, id_cols = USUBJID, names_from = PARAMCD, values_from = AVAL),
       all(PFS <= OS + 1e-8))
)

write_cdisc(adtte, "ADTTE", "data/adam")
ev <- adtte |> group_by(PARAMCD) |> summarise(n_evt = sum(CNSR == 0), .groups = "drop")
message(sprintf("ADTTE : %s", paste(ev$PARAMCD, ev$n_evt, "événements", collapse = " ; ")))
