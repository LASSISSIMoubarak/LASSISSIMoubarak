# =============================================================================
# 03_adae.R
# ADAE (Occurrence Data Structure) avec {admiral}
# Sources : AE, ADSL
# =============================================================================

source("R/utils.R")
suppressPackageStartupMessages(library(admiral))

ae   <- readRDS("data/sdtm/ae.rds")
adsl <- readRDS("data/adam/adsl.rds")

adae <- ae |>
  derive_vars_merged(dataset_add = adsl, by_vars = exprs(STUDYID, USUBJID),
                     new_vars = exprs(TRT01A, TRT01AN, SAFFL, TRTSDT, TRTEDT)) |>
  derive_vars_dt(new_vars_prefix = "AST", dtc = AESTDTC) |>
  derive_vars_dt(new_vars_prefix = "AEN", dtc = AEENDTC) |>
  derive_vars_dy(reference_date = TRTSDT, source_vars = exprs(ASTDT)) |>
  # Émergent sous traitement : début entre J1 et 30 jours après la dernière prise
  derive_var_trtemfl(start_date = ASTDT, end_date = AENDT,
                     trt_start_date = TRTSDT, trt_end_date = TRTEDT,
                     end_window = 30) |>
  mutate(ATOXGRN = as.integer(AETOXGR)) |>
  # 1re occurrence de chaque terme préféré par patient (pour les tables d'incidence)
  restrict_derivation(
    derivation = derive_var_extreme_flag,
    args = params(by_vars = exprs(USUBJID, AEDECOD),
                  order = exprs(ASTDT, AESEQ),
                  new_var = AOCCPFL, mode = "first"),
    filter = TRTEMFL == "Y"
  ) |>
  select(STUDYID, USUBJID, AESEQ, TRT01A, TRT01AN, SAFFL, AETERM, AEDECOD, AEBODSYS,
         AESEV, AETOXGR, ATOXGRN, AESER, AEREL, ASTDT, AENDT, ASTDY, TRTEMFL, AOCCPFL)

write_cdisc(adae, "ADAE", "data/adam")
message(sprintf("ADAE : %d EI, dont %d émergents sous traitement",
                nrow(adae), sum(adae$TRTEMFL == "Y", na.rm = TRUE)))
