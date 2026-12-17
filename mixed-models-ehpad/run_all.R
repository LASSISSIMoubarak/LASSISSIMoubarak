# Exécute le projet de bout en bout (depuis la racine du projet) : Rscript run_all.R
invisible(Sys.setlocale("LC_CTYPE", "C.UTF-8"))
for (s in c("R/00_simulate.R", "R/01_analyse.R", "R/02_simulation_variance.R")) {
  message("\n== ", s, " ==")
  sys.source(s, envir = new.env(parent = globalenv()), keep.source = FALSE)
}
