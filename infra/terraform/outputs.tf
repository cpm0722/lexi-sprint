output "cloud_run_url" {
  description = "Deployed Cloud Run service URL."
  value       = google_cloud_run_v2_service.lexisprint_service.uri
}

output "service_account_email" {
  description = "Runtime service account email."
  value       = google_service_account.agent_sa.email
}

output "artifact_registry_repository" {
  description = "Artifact Registry repository path."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.lexisprint_repo.repository_id}"
}
