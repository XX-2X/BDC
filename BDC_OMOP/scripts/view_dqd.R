# Open the baseline Data Quality Dashboard in a local browser.
# Run from the project root:
# "C:/Program Files/R/R-4.6.1/bin/Rscript.exe" scripts/view_dqd.R
# This reads documentation/dqd/dqd_results.json. It does not rerun the checks
# and it does not connect to PostgreSQL.

.libPaths(c(Sys.getenv("R_LIBS_USER"), .libPaths()))

jsonPath <- normalizePath(file.path("documentation", "dqd", "dqd_results.json"), winslash = "/")
if (!file.exists(jsonPath)) {
  stop("The baseline JSON is not at ", jsonPath)
}

library(DataQualityDashboard)
viewDqDashboard(jsonPath)
