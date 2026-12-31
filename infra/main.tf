# Application privée. Le provisionnement seul ne lance aucun conteneur.
locals {
  domains = toset(["dispatch"])
  active  = var.runtime != null
  enabled = local.active ? 1 : 0
  service_secrets = {
    "webhook" = {
      "VERIFY_TOKEN"             = "VERIFY_TOKEN",
      "META_APP_SECRET"          = "META_APP_SECRET",
      "WHATSAPP_PHONE_NUMBER_ID" = "LINE",
      "DISPATCH_DSN"             = "INBOX_DSN",
      "NVIDIA_API_KEY"           = "NVIDIA_API_KEY"
    },
    "dispatch" = {
      "DISPATCH_DSN"             = "WORK_DSN",
      "WHATSAPP_TOKEN"           = "WHATSAPP_TOKEN",
      "WHATSAPP_PHONE_NUMBER_ID" = "LINE",
      "NVIDIA_API_KEY"           = "NVIDIA_API_KEY"
    },
    "publisher" = {
      "DISPATCH_DSN" = "PUBLISH_DSN"
    },
    "portal" = {
      "DISPATCH_DSN"             = "ADMIN_DSN",
      "WHATSAPP_PHONE_NUMBER_ID" = "LINE",
      "NVIDIA_API_KEY"           = "NVIDIA_API_KEY"
    }
  }
  secret_names = toset(flatten([for bindings in values(local.service_secrets) : values(bindings)]))
  services     = local.active ? toset(keys(local.service_secrets)) : toset([])
  roles        = local.active ? setunion(local.services, toset(["call-dispatch", "timer"])) : toset([])
  grants       = merge([for role in local.services : { for name in values(local.service_secrets[role]) : "${role}-${name}" => { role = role, name = name } }]...)
  connection   = google_sql_database_instance.postgres.connection_name
}

resource "google_secret_manager_secret" "runtime" {
  for_each  = local.secret_names
  secret_id = "cabinet-${lower(replace(each.key, "_", "-"))}"
  replication {
    user_managed {
      replicas { location = var.region }
    }
  }
}

resource "google_service_account" "component" {
  for_each   = local.roles
  account_id = "cabinet-${each.key}"
}

resource "google_secret_manager_secret_iam_member" "component" {
  for_each  = local.grants
  secret_id = google_secret_manager_secret.runtime[each.value.name].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.component[each.value.role].email}"
}

resource "google_project_iam_member" "sql" {
  for_each = local.services
  project  = var.project
  role     = "roles/cloudsql.client"
  member   = "serviceAccount:${google_service_account.component[each.key].email}"
}

resource "google_storage_bucket_iam_member" "documents" {
  for_each = local.active ? { portal = "roles/storage.objectCreator", dispatch = "roles/storage.objectViewer" } : {}
  bucket   = google_storage_bucket.prescriptions.name
  role     = each.value
  member   = "serviceAccount:${google_service_account.component[each.key].email}"
}

resource "google_cloud_run_v2_service" "component" {
  for_each   = setsubtract(local.services, toset(["publisher"]))
  name       = "cabinet-${each.key}"
  location   = var.region
  depends_on = [google_secret_manager_secret_iam_member.component, google_project_iam_member.sql, google_sql_database.domain]
  template {
    service_account                  = google_service_account.component[each.key].email
    max_instance_request_concurrency = 4
    scaling {
      min_instance_count = 0
      max_instance_count = 2
    }
    volumes {
      name = "sql"
      cloud_sql_instance { instances = [local.connection] }
    }
    containers {
      image   = var.image
      args    = [each.key == "webhook" ? "cloud.api:webhook" : each.key == "portal" ? "cloud.dashboard:app" : "cloud.api:worker", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
      command = ["uvicorn"]
      volume_mounts {
        name       = "sql"
        mount_path = "/cloudsql"
      }
      dynamic "env" {
        for_each = merge(
          {
            SQL_CONNECTION = local.connection
            DOMAIN         = each.key
            GRAPH_VERSION  = var.graph_version
            AI_ENABLED     = var.ai_enabled
            AI_PROVIDER    = var.ai_provider
            AI_MODEL       = var.ai_model
            AI_AUTONOMOUS  = var.ai_autonomous
          },
          each.key == "webhook" ? {} : { RX_BUCKET = google_storage_bucket.prescriptions.name }
        )
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.service_secrets[each.key]
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.runtime[env.value].secret_id
              version = lookup(var.runtime.secret_versions, env.value, "1")
            }
          }
        }
      }
    }
  }
}

resource "google_cloud_run_v2_service" "publisher" {
  count      = local.enabled
  name       = "cabinet-publisher"
  location   = var.region
  depends_on = [google_secret_manager_secret_iam_member.component, google_project_iam_member.sql, google_sql_database.domain]
  template {
    service_account = google_service_account.component["publisher"].email
    timeout         = "300s"
    scaling { max_instance_count = 1 }
    volumes {
      name = "sql"
      cloud_sql_instance { instances = [local.connection] }
    }
    containers {
      image   = var.image
      command = ["uvicorn"]
      args    = ["cloud.api:publisher", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
      volume_mounts {
        name       = "sql"
        mount_path = "/cloudsql"
      }
      dynamic "env" {
        for_each = merge({ SQL_CONNECTION = local.connection, QUEUE_ROOT = "projects/${var.project}/locations/${var.region}" },
          { for d in local.domains : "${upper(d)}_URL" => google_cloud_run_v2_service.component[d].uri },
        { for d in local.domains : "${upper(d)}_CALLER" => google_service_account.component["call-${d}"].email })
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.service_secrets.publisher
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.runtime[env.value].secret_id
              version = lookup(var.runtime.secret_versions, env.value, "1")
            }
          }
        }
      }
    }
  }
}

resource "google_cloud_run_v2_service_iam_member" "relay" {
  count    = local.enabled
  name     = google_cloud_run_v2_service.component["webhook"].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${var.runtime.relay_account}"
}

resource "google_cloud_run_v2_service_iam_member" "doctor" {
  for_each = local.active ? var.runtime.doctors : toset([])
  name     = google_cloud_run_v2_service.component["portal"].name
  location = var.region
  role     = "roles/run.invoker"
  member   = each.key
}

resource "google_cloud_run_v2_service_iam_member" "worker" {
  for_each = local.active ? local.domains : toset([])
  name     = google_cloud_run_v2_service.component[each.key].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.component["call-${each.key}"].email}"
}

resource "google_cloud_tasks_queue_iam_member" "submit" {
  for_each = local.active ? local.domains : toset([])
  name     = google_cloud_tasks_queue.domain[each.key].name
  location = var.region
  role     = "roles/cloudtasks.enqueuer"
  member   = "serviceAccount:${google_service_account.component["publisher"].email}"
}

resource "google_service_account_iam_member" "delegate" {
  for_each           = local.active ? local.domains : toset([])
  service_account_id = google_service_account.component["call-${each.key}"].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.component["publisher"].email}"
}

resource "google_cloud_run_v2_service_iam_member" "timer" {
  count    = local.enabled
  name     = google_cloud_run_v2_service.publisher[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.component["timer"].email}"
}

resource "google_cloud_scheduler_job" "publish" {
  count            = local.enabled
  name             = "cabinet-outbox"
  region           = var.region
  schedule         = "* * * * *"
  time_zone        = "Etc/UTC"
  attempt_deadline = "300s"
  depends_on       = [google_cloud_run_v2_service_iam_member.timer, google_cloud_run_v2_service_iam_member.worker, google_cloud_tasks_queue_iam_member.submit, google_service_account_iam_member.delegate]
  http_target {
    uri         = "${google_cloud_run_v2_service.publisher[0].uri}/publish"
    http_method = "POST"
    oidc_token {
      service_account_email = google_service_account.component["timer"].email
      audience              = google_cloud_run_v2_service.publisher[0].uri
    }
  }
}

resource "google_monitoring_alert_policy" "incident" {
  count                 = local.enabled
  display_name          = "Cabinet · erreurs de service ou traitement bloqué"
  combiner              = "OR"
  notification_channels = var.runtime.notification_channels
  conditions {
    display_name = "Erreur HTTP ou attente supérieure à dix minutes"
    condition_matched_log {
      filter = "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=~\"^cabinet-(webhook|publisher|dispatch|portal)$\" AND (httpRequest.status>=500 OR jsonPayload.event=\"outbox_stalled\" OR jsonPayload.event=\"delivery_error\" OR jsonPayload.event=\"task_error\")"
    }
  }
  alert_strategy {
    notification_rate_limit { period = "600s" }
    auto_close = "1800s"
  }
}
