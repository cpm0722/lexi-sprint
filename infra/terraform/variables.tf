variable "project_id" {
  description = "Google Cloud Project ID (use placeholder in public repos; never commit real prod IDs)."
  type        = string
}

variable "region" {
  description = "GCP region for Cloud Run and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "service_name" {
  description = "Cloud Run service name."
  type        = string
  default     = "lexisprint-agent"
}

variable "artifact_repo_id" {
  description = "Artifact Registry Docker repository ID."
  type        = string
  default     = "lexisprint-containers"
}

variable "container_image" {
  description = "Container image URI built via gcloud builds or agents-cli deploy."
  type        = string
}

variable "use_vertexai" {
  description = "Whether to invoke Gemini models via Vertex AI."
  type        = bool
  default     = true
}

variable "fast_model_name" {
  description = "Low-latency model for routing, ingestion, and review planning."
  type        = string
  default     = "gemini-3.8-flash"
}

variable "reasoning_model_name" {
  description = "High-reasoning model for quiz synthesis and subjective grading."
  type        = string
  default     = "gemini-4-neon"
}

variable "enable_cloud_dlp" {
  description = "Enable Google Cloud DLP API in addition to deterministic regex PII redaction."
  type        = bool
  default     = false
}
