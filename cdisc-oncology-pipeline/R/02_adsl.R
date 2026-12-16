# =============================================================================
# 02_adsl.R
# ADSL (Subject-Level Analysis Dataset) avec {admiral}
# Sources : DM, EX, DS
# =============================================================================

source("R/utils.R")
suppressPackageStartupMessages(library(admiral))

dm <- readRDS("data/sdtm/dm.rds")
ex <- readRDS("data/sdtm/ex.rds")
ds <- readRDS("data/sdtm/ds.rds")

# Dates numériques à partir des --DTC (pas d'imputation : dates complètes)
ex_ext <- ex |>
  derive_vars_dt(new_vars_prefix = "EXST", dtc = EXSTDTC) |>
  derive_vars_dt(new_vars_prefix = "EXEN", dtc = EXENDTC)
ds_ext <- ds |> derive_vars_dt(new_vars_prefix = "DSST", dtc = DSSTDTC)

adsl <- dm |>
  # Traitement planifié / réel
  mutate(TRT01P = ARM, TRT01A = ACTARM,
         TRT01PN = ifelse(TRT01P == "Placebo", 1L, 2L),
         TRT01AN = ifelse(TRT01A == "Placebo", 1L, 2L)) |>
  # Date de randomisation (DS)
  derive_vars_merged(dataset_add = ds_ext, by_vars = exprs(STUDYID, USUBJID),
                     filter_add = DSDECOD == "RANDOMIZED",
                     new_vars = exprs(RANDDT = DSSTDT)) |>
  # Première / dernière exposition (EX)
  derive_vars_merged(dataset_add = ex_ext, by_vars = exprs(STUDYID, USUBJID),
                     order = exprs(EXSTDT, EXSEQ), mode = "first",
                     new_vars = exprs(TRTSDT = EXSTDT)) |>
  derive_vars_merged(dataset_add = ex_ext, by_vars = exprs(STUDYID, USUBJID),
                     order = exprs(EXENDT, EXSEQ), mode = "last",
                     new_vars = exprs(TRTEDT = EXENDT)) |>
  derive_var_trtdurd() |>
  # Statut de fin d'étude
  derive_vars_merged(dataset_add = ds_ext, by_vars = exprs(STUDYID, USUBJID),
                     filter_add = DSCAT == "DISPOSITION EVENT",
                     new_vars = exprs(EOSSTT = DSDECOD),
                     missing_values = exprs(EOSSTT = "ONGOING")) |>
  mutate(EOSSTT = case_when(EOSSTT == "ONGOING" ~ "ONGOING",
                            TRUE ~ "DISCONTINUED")) |>
  # Décès
  derive_vars_dt(new_vars_prefix = "DTH", dtc = DTHDTC) |>
  # Date de dernières nouvelles : max des dates connues du patient vivant
  derive_vars_extreme_event(
    by_vars = exprs(STUDYID, USUBJID),
    events = list(
      event(dataset_name = "dm", condition = DTHFL != "Y",
            set_values_to = exprs(LSTALVDT = convert_dtc_to_dt(RFPENDTC))),
      event(dataset_name = "dm", condition = DTHFL == "Y",
            set_values_to = exprs(LSTALVDT = DTHDT)),
      event(dataset_name = "ex", condition = !is.na(EXENDT),
            set_values_to = exprs(LSTALVDT = EXENDT))
    ),
    source_datasets = list(dm = dm |> derive_vars_dt(new_vars_prefix = "DTH", dtc = DTHDTC),
                           ex = ex_ext),
    order = exprs(LSTALVDT),
    mode = "last",
    new_vars = exprs(LSTALVDT),
    check_type = "none"   # égalités de dates entre sources attendues, sans impact
  ) |>
  # Populations et groupes d'âge
  mutate(ITTFL  = ifelse(!is.na(RANDDT), "Y", "N"),
         SAFFL  = ifelse(!is.na(TRTSDT), "Y", "N"),
         AGEGR1 = ifelse(AGE < 65, "<65", ">=65")) |>
  select(STUDYID, USUBJID, SUBJID, SITEID, COUNTRY, AGE, AGEU, AGEGR1, SEX, RACE,
         ARM, ACTARM, TRT01P, TRT01PN, TRT01A, TRT01AN, RANDDT, TRTSDT, TRTEDT, TRTDURD,
         ITTFL, SAFFL, EOSSTT, DTHDT, DTHFL, LSTALVDT)

stopifnot(nrow(adsl) == nrow(dm), all(adsl$TRTSDT >= adsl$RANDDT),
          all(is.na(adsl$DTHDT) | adsl$LSTALVDT == adsl$DTHDT))

dir.create("data/adam", showWarnings = FALSE, recursive = TRUE)
write_cdisc(adsl, "ADSL", "data/adam")
message(sprintf("ADSL : %d patients (ITT = %d, Safety = %d, décès = %d)",
                nrow(adsl), sum(adsl$ITTFL == "Y"), sum(adsl$SAFFL == "Y"),
                sum(adsl$DTHFL == "Y")))
