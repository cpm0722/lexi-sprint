terraform {
  required_version = ">= 1.6.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  required_apis = toset([
    "run.googleapis.com",
    "artifactregistry.googleapis.com",
    "secretmanager.googleapis.com",
    "cloudtrace.googleapis.com",
    "logging.googleapis.com",
    "aiplatform.googleapis.com",
    "dlp.googleapis.com",
  ])
}

resource "google_project_service" "enabled_apis" {
  for_each           = local.required_apis
  service            = each.key
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "lexisprint_repo" {
  location      = var.region
  repository_id = var.artifact_repo_id
  description   = "Container repository for LexiSprint ADK 2.0 Agent"
  format        = "DOCKER"
  depends_on    = [google_project_service.enabled_apis]
}

resource "google_service_account" "agent_sa" {
  account_id   = "lexisprint-agent-sa"
  display_name = "LexiSprint ADK Agent Runtime Service Account"
}

resource "google_secret_manager_secret" "google_api_key" {
  secret_id = "google-api-key"
  replication {
    auto {}
  }
  depends_on = [google_project_service.enabled_apis]
}

resource "google_project_iam_member" "agent_roles" {
  for_each = toset([
    "roles/secretmanager.secretAccessor",
    "roles/cloudtrace.agent",
    "roles/logging.logWriter",
    "roles/aiplatform.user",
    "roles/dlp.user",
  ])
  project = var.project_id
  role    = each.key
  member  = "serviceAccount:${google_service_account.agent_sa.email}"
}

resource "google_cloud_run_v2_service" "lexisprint_service" {
  name     = var.service_name
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.agent_sa.email

    scaling {
      min_instance_count = 0
      max_instance_count = 5
    }

    containers {
      image = var.container_image

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
      }

      env {
        name  = "APP_ENV"
        value = "production"
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = "global"
      }
      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = tostring(var.use_vertexai)
      }
      env {
        name  = "FAST_MODEL_NAME"
        value = var.fast_model_name
      }
      env {
        name  = "REASONING_MODEL_NAME"
        value = var.reasoning_model_name
      }
      env {
        name  = "ENABLE_CLOUD_SECRET_MANAGER"
        value = "true"
      }
      env {
        name  = "ENABLE_CLOUD_DLP"
        value = tostring(var.enable_cloud_dlp)
      }
      env {
        name  = "OTEL_EXPORTER_TYPE"
        value = "cloud_trace"
      }
      # Only mount GOOGLE_API_KEY from Secret Manager when NOT using Vertex AI IAM/ADC
      dynamic "env" {
        for_each = var.use_vertexai ? [] : [1]
        content {
          name = "GOOGLE_API_KEY"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.google_api_key.secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }

  depends_on = [
    google_project_service.enabled_apis,
    google_project_iam_member.agent_roles,
  ]
}
