# =============================================================================
# 01_sdtm.R
# Données brutes (EDC) -> domaines SDTM (SDTMIG 3.4) : DM, EX, AE, DS, RS
# =============================================================================

source("R/utils.R")

rd <- function(f) read.csv(file.path("data/raw", f), colClasses = c(SUBJID = "character"),
                           stringsAsFactors = FALSE)
raw_dm <- rd("raw_dm.csv"); raw_ex <- rd("raw_ex.csv"); raw_ae <- rd("raw_ae.csv")
raw_tu <- rd("raw_tu.csv"); raw_ds <- rd("raw_ds.csv")

usubjid <- function(siteid, subjid) paste(STUDYID, siteid, subjid, sep = "-")
site_of <- raw_dm |> select(SUBJID, SITEID)

# Ajoute STUDYID / DOMAIN / USUBJID et numérote --SEQ par patient
add_keys <- function(df, domain, seq_var, order_by) {
  df |>
    left_join(site_of, by = "SUBJID") |>
    mutate(STUDYID = STUDYID, DOMAIN = domain, USUBJID = usubjid(SITEID, SUBJID)) |>
    arrange(USUBJID, {{ order_by }}) |>
    group_by(USUBJID) |>
    mutate("{seq_var}" := row_number()) |>
    ungroup()
}

# --- EX : exposition ---------------------------------------------------------
ex <- raw_ex |>
  left_join(raw_dm |> select(SUBJID, ARM), by = "SUBJID") |>
  add_keys("EX", "EXSEQ", EXSTDT) |>
  transmute(STUDYID, DOMAIN, USUBJID, EXSEQ,
            EXTRT    = ifelse(ARM == "Placebo", "PLACEBO", "SIMTAB"),
            EXDOSE   = DOSE, EXDOSU = "mg", EXDOSFRM = "TABLET", EXDOSFRQ = "QD",
            EXROUTE  = "ORAL",
            VISIT    = paste("CYCLE", CYCLE),
            EXSTDTC  = to_dtc(EXSTDT), EXENDTC = to_dtc(EXENDT))

# --- DS : disposition --------------------------------------------------------
# Trois catégories : consentement (protocol milestone), randomisation, fin d'étude
ds <- bind_rows(
  raw_dm |> transmute(SUBJID, DSTERM = "INFORMED CONSENT OBTAINED",
                      DSDECOD = "INFORMED CONSENT OBTAINED", DSCAT = "PROTOCOL MILESTONE",
                      DSSTDT = as.Date(ICDT)),
  raw_dm |> transmute(SUBJID, DSTERM = "RANDOMIZED", DSDECOD = "RANDOMIZED",
                      DSCAT = "PROTOCOL MILESTONE", DSSTDT = as.Date(RANDDT)),
  raw_ds |> filter(STATUS != "ONGOING") |>
    transmute(SUBJID, DSTERM = STATUS, DSDECOD = STATUS,
              DSCAT = "DISPOSITION EVENT", DSSTDT = as.Date(DSDT))
) |>
  add_keys("DS", "DSSEQ", DSSTDT) |>
  transmute(STUDYID, DOMAIN, USUBJID, DSSEQ, DSTERM, DSDECOD, DSCAT,
            DSSTDTC = to_dtc(DSSTDT))

# --- AE : événements indésirables (dictionnaire MedDRA simplifié) ------------
ae <- raw_ae |>
  add_keys("AE", "AESEQ", as.Date(AESTDT)) |>
  transmute(STUDYID, DOMAIN, USUBJID, AESEQ, AETERM, AEDECOD, AEBODSYS,
            AESEV   = c("MILD", "MODERATE", "SEVERE", "SEVERE")[AETOXGR],
            AETOXGR = as.character(AETOXGR), AESER, AEREL,
            AESTDTC = to_dtc(AESTDT), AEENDTC = to_dtc(AEENDT))

# --- RS : réponse tumorale globale RECIST 1.1 --------------------------------
rs <- raw_tu |>
  add_keys("RS", "RSSEQ", as.Date(TUDT)) |>
  transmute(STUDYID, DOMAIN, USUBJID, RSSEQ,
            RSTESTCD = "OVRLRESP", RSTEST = "Overall Response",
            RSCAT = "RECIST 1.1", RSORRES = OVRLRESP, RSSTRESC = OVRLRESP,
            RSEVAL = "INVESTIGATOR", VISIT, RSDTC = to_dtc(TUDT))

# --- DM : démographie --------------------------------------------------------
ex_rng <- raw_ex |> group_by(SUBJID) |>
  summarise(RFXST = min(as.Date(EXSTDT)), RFXEN = max(as.Date(EXENDT)), .groups = "drop")

dm <- raw_dm |>
  left_join(ex_rng, by = "SUBJID") |>
  left_join(raw_ds, by = "SUBJID") |>
  mutate(STUDYID = STUDYID, DOMAIN = "DM", USUBJID = usubjid(SITEID, SUBJID),
         ARMCD = ifelse(ARM == "Placebo", "PBO", "SIM10")) |>
  transmute(STUDYID, DOMAIN, USUBJID, SUBJID,
            RFSTDTC  = to_dtc(RFXST), RFENDTC = to_dtc(RFXEN),
            RFXSTDTC = to_dtc(RFXST), RFXENDTC = to_dtc(RFXEN),
            RFICDTC  = to_dtc(ICDT),
            RFPENDTC = to_dtc(as.Date(LASTCONTDT)),
            DTHDTC   = ifelse(STATUS == "DEATH", to_dtc(as.Date(DSDT)), ""),
            DTHFL    = ifelse(STATUS == "DEATH", "Y", ""),
            SITEID, AGE, AGEU = "YEARS", SEX, RACE, COUNTRY,
            ARMCD, ARM, ACTARMCD = ARMCD, ACTARM = ARM) |>
  arrange(USUBJID)

# --- Contrôles de cohérence simples -----------------------------------------
stopifnot(
  !anyDuplicated(dm$USUBJID),
  all(ex$USUBJID %in% dm$USUBJID),
  all(ae$USUBJID %in% dm$USUBJID),
  all(ae$AESTDTC >= dm$RFSTDTC[match(ae$USUBJID, dm$USUBJID)]),
  all(dm$DTHDTC == "" | dm$DTHDTC >= dm$RFSTDTC)
)

dir.create("data/sdtm", showWarnings = FALSE, recursive = TRUE)
for (d in list(list(dm, "DM"), list(ex, "EX"), list(ae, "AE"), list(ds, "DS"), list(rs, "RS")))
  write_cdisc(d[[1]], d[[2]], "data/sdtm")

message(sprintf("SDTM : DM=%d, EX=%d, AE=%d, DS=%d, RS=%d enregistrements",
                nrow(dm), nrow(ex), nrow(ae), nrow(ds), nrow(rs)))
