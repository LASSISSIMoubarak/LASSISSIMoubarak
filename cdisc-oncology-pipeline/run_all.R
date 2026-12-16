# =============================================================================
# run_all.R : exécute tout le pipeline, des données brutes aux TLF et au QC
# Usage (depuis la racine du projet) : Rscript run_all.R
# =============================================================================

steps <- c(
  "R/00_simulate_raw.R",     # données brutes simulées (EDC)
  "R/01_sdtm.R",             # SDTM : DM, EX, AE, DS, RS
  "R/02_adsl.R",             # ADaM : ADSL
  "R/03_adae.R",             # ADaM : ADAE
  "R/04_adtte.R",            # ADaM : ADTTE (PFS, OS)
  "R/05_tlf.R",              # tables et figures
  "R/06_qc_independent.R"    # double programmation de ADTTE
)

# Accents (labels des tables / figures) : forcer l'UTF-8 quelle que soit la locale
invisible(Sys.setlocale("LC_CTYPE", "C.UTF-8"))

options(xportr.order_verbose = "none", xportr.label_verbose = "none")

for (s in steps) {
  message("\n== ", s, " ==")
  # environnement neuf à chaque étape : chaque script est autonome
  sys.source(s, envir = new.env(parent = globalenv()), keep.source = FALSE)
}
message("\nPipeline terminé.")
