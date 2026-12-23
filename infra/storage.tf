resource "google_artifact_registry_repository" "images" {

  location      = var.region
  repository_id = "cabinet"
  format        = "DOCKER"
  docker_config { immutable_tags = true }
}

resource "google_storage_bucket" "prescriptions" {

  name                        = "${var.project}-cabinet-prescriptions"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  versioning { enabled = true }
}

resource "google_sql_database_instance" "postgres" {

  name                = "cabinet-postgres"
  region              = var.region
  database_version    = "POSTGRES_16"
  deletion_protection = true
  settings {
    edition                     = "ENTERPRISE"
    tier                        = "db-custom-1-3840"
    deletion_protection_enabled = true
    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
    }
    ip_configuration {
      ipv4_enabled = true
      ssl_mode     = "ENCRYPTED_ONLY"
    }
    connector_enforcement = "REQUIRED"
    database_flags {
      name  = "cloudsql.iam_authentication"
      value = "on"
    }
  }
}

resource "google_sql_database" "domain" {
  for_each = local.domains
  name     = each.key
  instance = google_sql_database_instance.postgres.name
}

# Les consommateurs privés et leurs identités sont activés par main.tf.
resource "google_cloud_tasks_queue" "domain" {
  for_each = google_sql_database.domain
  name     = "cabinet-${each.key}"
  location = var.region
  rate_limits {
    max_concurrent_dispatches = 4
    max_dispatches_per_second = 2
  }
  retry_config {
    max_attempts  = 5
    min_backoff   = "10s"
    max_backoff   = "300s"
    max_doublings = 4
  }
}
