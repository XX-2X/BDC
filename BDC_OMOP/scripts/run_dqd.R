# Data Quality Dashboard for BDC_OMOP.
# The password comes from the environment and is not stored in this file.
# Pass an output folder and a results table name to keep each execution separate.
# The baseline folder documentation/dqd and results.dqdashboard_results are protected.
#
# Required environment variables: PGHOST, PGPORT, PGUSER, PGPASSWORD.
# R packages: DatabaseConnector, SqlRender, DataQualityDashboard, ParallelLogger.
# R is installed but not on PATH. Use R 4.6.1:
# C:/Program Files/R/R-4.6.1/bin/Rscript.exe
# Packages are installed in the user library when the system library is not writable.
.libPaths(c(Sys.getenv("R_LIBS_USER"), .libPaths()))

Sys.setenv(DATABASECONNECTOR_JAR_FOLDER = file.path(getwd(), "database", "jdbc"))

required <- c("PGHOST", "PGPORT", "PGUSER", "PGPASSWORD")
missing <- required[!nzchar(Sys.getenv(required))]
if (length(missing) > 0) {
  stop("Missing connection environment variables: ", paste(missing, collapse = ", "))
}

packages <- c("DatabaseConnector", "SqlRender", "DataQualityDashboard", "ParallelLogger")
absent <- packages[!vapply(packages, requireNamespace, logical(1), quietly = TRUE)]
if (length(absent) > 0) {
  stop("R packages are not installed: ", paste(absent, collapse = ", "))
}

library(DatabaseConnector)
library(DataQualityDashboard)

args <- commandArgs(trailingOnly = TRUE)
outputFolder <- if (length(args) >= 1) args[[1]] else file.path("documentation", "dqd", "technical_rerun")
writeTableName <- if (length(args) >= 2) args[[2]] else "dqdashboard_results_technical"
outputFolder <- normalizePath(outputFolder, winslash = "/", mustWork = FALSE)
baselineFolder <- normalizePath(file.path("documentation", "dqd"), winslash = "/", mustWork = TRUE)

if (outputFolder == baselineFolder) {
  stop("Refusing to write into the baseline folder: ", baselineFolder)
}
if (writeTableName == "dqdashboard_results") {
  stop("Refusing to overwrite results.dqdashboard_results. Choose another results table.")
}
if (file.exists(file.path(outputFolder, "dqd_results.json"))) {
  stop("Refusing to overwrite an existing DQD JSON: ", file.path(outputFolder, "dqd_results.json"))
}
dir.create(outputFolder, recursive = TRUE, showWarnings = FALSE)

connectionDetails <- DatabaseConnector::createConnectionDetails(
  dbms = "postgresql",
  server = paste0(Sys.getenv("PGHOST"), "/", "bdc_omop"),
  port = as.integer(Sys.getenv("PGPORT")),
  user = Sys.getenv("PGUSER"),
  password = Sys.getenv("PGPASSWORD")
)

# Default thresholds stay in place. No check is removed to improve the score.
# OBSERVATION_PERIOD is empty because that table was not part of the ETL.
# DQD checks on that table are expected to fail and must stay in the result.
DataQualityDashboard::executeDqChecks(
  connectionDetails = connectionDetails,
  cdmDatabaseSchema = "omop",
  resultsDatabaseSchema = "results",
  cdmSourceName = "BDC_OMOP",
  numThreads = 1,
  outputFolder = outputFolder,
  outputFile = "dqd_results.json",
  verboseMode = TRUE,
  writeToTable = TRUE,
  writeTableName = writeTableName,
  writeToCsv = TRUE,
  # executeDqChecks joins this name to outputFolder. A path here is written twice.
  csvFile = "dqd_results.csv",
  checkLevels = c("TABLE", "FIELD", "CONCEPT"),
  cdmVersion = "5.4"
)
