# =============================================================================
# 06_qc_independent.R
# Double programmation (QC) de ADTTE, indépendante de {admiral} :
#   - relecture des SDTM au format XPT (fichiers réglementaires, via haven)
#   - re-dérivation PFS / OS en R de base + dplyr à partir des règles du SAP
#   - comparaison enregistrement par enregistrement avec la production
#   - comparaison des résultats d'analyse (médianes KM, HR)
# =============================================================================

suppressPackageStartupMessages({
  library(dplyr); library(haven); library(survival)
})

rx <- function(f) read_xpt(file.path("data/sdtm", f)) |> zap_label() |> zap_labels()
dm <- rx("dm.xpt"); ds <- rx("ds.xpt"); rs <- rx("rs.xpt"); ex <- rx("ex.xpt")

min_date <- function(x, y = NULL) {
  if (is.null(y)) {
    if (all(is.na(x))) return(as.Date(NA))
    return(min(x, na.rm = TRUE))
  }
  replace <- is.na(x) | (!is.na(y) & y < x)
  x[replace] <- y[replace]
  x
}

max_date <- function(x, y = NULL) {
  if (is.null(y)) {
    if (all(is.na(x))) return(as.Date(NA))
    return(max(x, na.rm = TRUE))
  }
  replace <- is.na(x) | (!is.na(y) & y > x)
  x[replace] <- y[replace]
  x
}

# --- Règles du SAP (re-codées sans réutiliser le code de production) ---------
base <- dm |>
  transmute(USUBJID, TRT01P = ARM, DTHDT = as.Date(na_if(DTHDTC, "")),
            RFPENDT = as.Date(RFPENDTC)) |>
  left_join(ds |> filter(DSDECOD == "RANDOMIZED") |>
              transmute(USUBJID, RANDDT = as.Date(DSSTDTC)), by = "USUBJID") |>
  left_join(ex |> group_by(USUBJID) |>
              summarise(LASTEX = max_date(as.Date(EXENDTC)), .groups = "drop"), by = "USUBJID")

rs_d <- rs |> filter(RSTESTCD == "OVRLRESP") |> mutate(ADT = as.Date(RSDTC))
first_pd <- rs_d |> filter(RSSTRESC == "PD") |> group_by(USUBJID) |>
  summarise(PDDT = min_date(ADT), .groups = "drop")
last_ok  <- rs_d |> filter(RSSTRESC %in% c("CR", "PR", "SD")) |> group_by(USUBJID) |>
  summarise(LADT = max_date(ADT), .groups = "drop")

qc_pfs <- base |>
  left_join(first_pd, by = "USUBJID") |> left_join(last_ok, by = "USUBJID") |>
  mutate(EVTDT = min_date(PDDT, DTHDT),
         CNSR  = ifelse(is.na(EVTDT), 1L, 0L),
         ADT   = case_when(CNSR == 0 ~ EVTDT,
                           !is.na(LADT) ~ LADT,
                           TRUE ~ RANDDT),
         PARAMCD = "PFS")

qc_os <- base |>
  mutate(CNSR = ifelse(is.na(DTHDT), 1L, 0L),
         ADT  = if_else(CNSR == 0, DTHDT, max_date(RFPENDT, LASTEX)),
         PARAMCD = "OS")

qc <- bind_rows(qc_pfs, qc_os) |>
  mutate(AVAL = round((as.numeric(ADT - RANDDT) + 1) / 30.4375, 4)) |>
  select(USUBJID, PARAMCD, TRT01P, ADT, AVAL, CNSR) |>
  arrange(USUBJID, PARAMCD)
if (anyNA(qc$ADT) || any(!is.finite(qc$AVAL))) {
  stop("ADTTE QC contient une date ADT ou une durée AVAL manquante/invalide.")
}

# --- Production, relue depuis le XPT ----------------------------------------
prod <- read_xpt("data/adam/adtte.xpt") |> zap_label() |> zap_labels() |>
  mutate(ADT = as.Date(ADT)) |>
  select(USUBJID, PARAMCD, TRT01P, ADT, AVAL, CNSR) |>
  arrange(USUBJID, PARAMCD)

# --- Comparaison (équivalent de PROC COMPARE) --------------------------------
key_vars <- c("USUBJID", "PARAMCD")
if (anyDuplicated(prod[key_vars]) || anyDuplicated(qc[key_vars])) {
  stop("ADTTE PROD/QC contient des clés USUBJID + PARAMCD dupliquées.")
}
if (!identical(prod$USUBJID, qc$USUBJID) ||
    !identical(prod$PARAMCD, qc$PARAMCD)) {
  stop("Les clés USUBJID + PARAMCD d'ADTTE PROD et QC ne correspondent pas.")
}
diffs <- lapply(c("TRT01P", "ADT", "AVAL", "CNSR"), function(v) {
  p <- prod[[v]]; q <- qc[[v]]
  bad <- if (is.numeric(p)) abs(p - q) > 1e-8 else p != q
  bad[is.na(bad)] <- !(is.na(p) & is.na(q))[is.na(bad)]
  if (any(bad)) data.frame(VAR = v, USUBJID = prod$USUBJID[bad], PARAMCD = prod$PARAMCD[bad],
                           PROD = as.character(p[bad]), QC = as.character(q[bad]))
})
diffs <- bind_rows(diffs)

# --- Comparaison des résultats d'analyse ------------------------------------
stat <- function(d, pcd) {
  d <- filter(d, PARAMCD == pcd) |> mutate(TRT01P = factor(TRT01P, c("Placebo", "SIMTAB 10 mg")))
  km <- summary(survfit(Surv(AVAL, 1 - CNSR) ~ TRT01P, data = d))$table[, "median"]
  hr <- exp(coef(coxph(Surv(AVAL, 1 - CNSR) ~ TRT01P, data = d)))
  round(c(med_pbo = km[[1]], med_trt = km[[2]], hr = hr[[1]]), 6)
}
res_cmp <- rbind(
  data.frame(PARAMCD = "PFS", SOURCE = c("PROD", "QC"), rbind(stat(prod, "PFS"), stat(qc, "PFS"))),
  data.frame(PARAMCD = "OS",  SOURCE = c("PROD", "QC"), rbind(stat(prod, "OS"),  stat(qc, "OS"))))

# --- Rapport -------------------------------------------------------------------
dir.create("output/qc", showWarnings = FALSE, recursive = TRUE)
status <- if (nrow(diffs) == 0) "CONCORDANCE TOTALE" else sprintf("%d DIFFÉRENCES", nrow(diffs))
report <- c(
  "RAPPORT DE DOUBLE PROGRAMMATION - ADTTE (SIM-ONC-301)",
  sprintf("Date d'exécution : %s", Sys.Date()),
  sprintf("Enregistrements comparés : %d (PFS + OS) ; variables : TRT01P, ADT, AVAL, CNSR", nrow(prod)),
  sprintf("Résultat : %s", status), "",
  "Comparaison des résultats d'analyse (médianes KM en mois, HR de Cox) :",
  capture.output(print(res_cmp, row.names = FALSE))
)
if (nrow(diffs) > 0) report <- c(report, "", "Différences :", capture.output(print(diffs)))
writeLines(report, "output/qc/qc_adtte_report.txt")
cat(report, sep = "\n")
if (nrow(diffs) > 0) quit(status = 1)
