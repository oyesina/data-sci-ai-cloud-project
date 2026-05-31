output "ingestion_bucket_uri" {
  description = "The URI of the Cloud Storage bucket for uploading documents"
  value       = google_storage_bucket.ingest_bucket.url
}

output "pubsub_topic_id" {
  description = "The ID of the Pub/Sub topic created for file upload notifications"
  value       = google_pubsub_topic.uploads_topic.id
}

output "cloud_run_service_url" {
  description = "The public endpoint URL of the Cloud Run processor service"
  value       = google_cloud_run_v2_service.processor_service.uri
}

output "bigquery_table_id" {
  description = "The fully qualified BigQuery table ID where metadata is streamed"
  value       = "${google_bigquery_dataset.dataset.project}:${google_bigquery_dataset.dataset.dataset_id}.${google_bigquery_table.metadata_table.table_id}"
}
