variable "project_id" {
  type        = string
  description = "The Google Cloud Platform project ID"
}

variable "region" {
  type        = string
  default     = "us-central1"
  description = "The region to deploy resources to"
}

variable "bucket_name" {
  type        = string
  description = "The globally unique name of the Cloud Storage bucket for document uploads"
}

variable "dataset_id" {
  type        = string
  default     = "document_pipeline"
  description = "The BigQuery dataset ID for extracted metadata"
}

variable "table_id" {
  type        = string
  default     = "extracted_metadata"
  description = "The BigQuery table ID for extracted metadata"
}

variable "pubsub_topic_name" {
  type        = string
  default     = "document-uploads-topic"
  description = "The Pub/Sub topic to send storage events to"
}

variable "pubsub_subscription_name" {
  type        = string
  default     = "document-processor-subscription"
  description = "The Pub/Sub push subscription pointing to Cloud Run"
}

variable "cloud_run_service_name" {
  type        = string
  default     = "document-processor"
  description = "The name of the Cloud Run processor service"
}

variable "container_image" {
  type        = string
  default     = "gcr.io/cloudrun/placeholder"
  description = "The Docker image URI to deploy to Cloud Run"
}
