terraform {
  required_version = ">= 1.3.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

# ----------------------------------------------------------------------------------
# 1. Cloud Storage Bucket (Ingestion)
# ----------------------------------------------------------------------------------
resource "google_storage_bucket" "ingest_bucket" {
  name                        = var.bucket_name
  location                    = var.region
  force_destroy               = true
  uniform_bucket_level_access = true

  lifecycle_rules {
    condition {
      age = 30
    }
    action {
      type = "Delete"
    }
  }
}

# ----------------------------------------------------------------------------------
# 2. Pub/Sub Topic & Storage Notifications (Trigger)
# ----------------------------------------------------------------------------------
resource "google_pubsub_topic" "uploads_topic" {
  name = var.pubsub_topic_name
}

# Grant Pub/Sub permissions to Cloud Storage service account to publish to the topic
data "google_storage_project_service_account" "gcs_sa" {}

resource "google_pubsub_topic_iam_member" "gcs_publisher" {
  topic  = google_pubsub_topic.uploads_topic.name
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:${data.google_storage_project_service_account.gcs_sa.email_address}"
}

# Set up bucket notification to publish events to Pub/Sub on upload (OBJECT_FINALIZE)
resource "google_storage_notification" "gcs_notification" {
  bucket         = google_storage_bucket.ingest_bucket.name
  payload_format = "JSON_API_V1"
  topic          = google_pubsub_topic.uploads_topic.id
  event_types    = ["OBJECT_FINALIZE"]

  depends_on = [google_pubsub_topic_iam_member.gcs_publisher]
}

# ----------------------------------------------------------------------------------
# 3. BigQuery Dataset & Table (Storage)
# ----------------------------------------------------------------------------------
resource "google_bigquery_dataset" "dataset" {
  dataset_id                  = var.dataset_id
  location                    = var.region
  description                 = "Dataset for storing extracted document processing metadata"
  delete_contents_on_destroy = true
}

resource "google_bigquery_table" "metadata_table" {
  dataset_id = google_bigquery_dataset.dataset.dataset_id
  table_id   = var.table_id

  time_partitioning {
    type  = "DAY"
    field = "date"
  }

  schema = <<EOF
[
  {
    "name": "filename",
    "type": "STRING",
    "mode": "REQUIRED",
    "description": "The GCS object path of the processed document"
  },
  {
    "name": "date",
    "type": "TIMESTAMP",
    "mode": "REQUIRED",
    "description": "Timestamp when the document was processed"
  },
  {
    "name": "tags",
    "type": "STRING",
    "mode": "REPEATED",
    "description": "Keywords or labels extracted from simulated OCR"
  },
  {
    "name": "word_count",
    "type": "INTEGER",
    "mode": "REQUIRED",
    "description": "Total words found in the parsed document"
  }
]
EOF

  deletion_protection = false
}

# ----------------------------------------------------------------------------------
# 4. Identity and Access Management (IAM) & Service Accounts
# ----------------------------------------------------------------------------------
# Dedicated Service Account for the Cloud Run Processor
resource "google_service_account" "cloud_run_sa" {
  account_id   = "doc-processor-sa"
  display_name = "Cloud Run Document Processor Service Account"
}

# Grant Cloud Run service account access to read from the Storage bucket
resource "google_storage_bucket_iam_member" "gcs_viewer" {
  bucket = google_storage_bucket.ingest_bucket.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.cloud_run_sa.email}"
}

# Grant Cloud Run service account access to write data to the BigQuery table
resource "google_bigquery_dataset_iam_member" "bq_editor" {
  dataset_id = google_bigquery_dataset.dataset.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.cloud_run_sa.email}"
}

# Grant Cloud Run service account general metadata access to the BigQuery project/dataset
resource "google_project_iam_member" "bq_metadata_viewer" {
  project = var.project_id
  role    = "roles/bigquery.metadataViewer"
  member  = "serviceAccount:${google_service_account.cloud_run_sa.email}"
}

# ----------------------------------------------------------------------------------
# 5. Cloud Run Service (Processor)
# ----------------------------------------------------------------------------------
resource "google_cloud_run_v2_service" "processor_service" {
  name     = var.cloud_run_service_name
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.cloud_run_sa.email

    containers {
      image = var.container_image

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
      }

      ports {
        container_port = 8080
      }

      env {
        name  = "LOCAL_ONLY"
        value = "false"
      }
      env {
        name  = "BQ_DATASET"
        value = google_bigquery_dataset.dataset.dataset_id
      }
      env {
        name  = "BQ_TABLE"
        value = google_bigquery_table.metadata_table.table_id
      }
    }
  }

  traffic {
    type    = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
    percent = 100
  }
}

# Allow service account used by Pub/Sub to invoke Cloud Run
resource "google_service_account" "pubsub_invoker_sa" {
  account_id   = "pubsub-invoker-sa"
  display_name = "Pub/Sub Invoker Service Account"
}

resource "google_cloud_run_v2_service_iam_member" "pubsub_run_invoker" {
  name     = google_cloud_run_v2_service.processor_service.name
  location = google_cloud_run_v2_service.processor_service.location
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.pubsub_invoker_sa.email}"
}

# ----------------------------------------------------------------------------------
# 6. Pub/Sub Push Subscription
# ----------------------------------------------------------------------------------
resource "google_pubsub_subscription" "run_subscription" {
  name  = var.pubsub_subscription_name
  topic = google_pubsub_topic.uploads_topic.name

  push_config {
    push_endpoint = google_cloud_run_v2_service.processor_service.uri
    oidc_token {
      service_account_email = google_service_account.pubsub_invoker_sa.email
      audience              = google_cloud_run_v2_service.processor_service.uri
    }
  }

  # Retries with exponential backoff on processing failure
  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }

  depends_on = [
    google_cloud_run_v2_service_iam_member.pubsub_run_invoker
  ]
}
