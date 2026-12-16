# =============================================================================
# utils.R : fonctions communes
# =============================================================================

suppressPackageStartupMessages({
  library(dplyr)
  library(xportr)
})

STUDYID <- "SIM-ONC-301"

# Spécifications des variables (équivalent simplifié d'un define.xml)
var_spec <- read.csv("specs/variable_spec.csv", stringsAsFactors = FALSE)
ds_spec  <- read.csv("specs/dataset_spec.csv",  stringsAsFactors = FALSE)

#' Date R -> chaîne ISO 8601 (--DTC), NA conservé en chaîne vide
to_dtc <- function(x) ifelse(is.na(x), "", format(as.Date(x), "%Y-%m-%d"))

#' Contrôle par rapport à la spécification, labels, ordre, puis export XPT v5
#' @param df     data frame à exporter
#' @param domain nom du jeu (ex. "DM", "ADSL")
#' @param dir    répertoire de sortie
write_cdisc <- function(df, domain, dir) {
  spec <- var_spec |> filter(dataset == domain)
  missing_in_df   <- setdiff(spec$variable, names(df))
  missing_in_spec <- setdiff(names(df), spec$variable)
  if (length(missing_in_df))
    stop(domain, " : variables de la spec absentes : ", paste(missing_in_df, collapse = ", "))
  if (length(missing_in_spec))
    stop(domain, " : variables hors spec : ", paste(missing_in_spec, collapse = ", "))

  out <- df |>
    xportr_metadata(spec, domain = domain, verbose = "none") |>
    xportr_label() |>
    xportr_order() |>
    xportr_df_label(ds_spec)

  # Sauvegarde R native (garde les dates en type Date) + XPT réglementaire
  saveRDS(out, file.path(dir, paste0(tolower(domain), ".rds")))
  xportr_write(out, file.path(dir, paste0(tolower(domain), ".xpt")))
  invisible(out)
}
