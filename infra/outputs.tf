output "services" {
  description = "Points d’entrée privés, avec authentification IAM."
  value       = { for name, service in google_cloud_run_v2_service.component : name => service.uri }
}
output "repository" { value = google_artifact_registry_repository.images.id }
output "sql_connection" { value = google_sql_database_instance.postgres.connection_name }
output "identities" {
  value = { for role, account in google_service_account.component : role => account.email }
}
