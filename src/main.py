import base64
import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException, Request
from google.cloud import bigquery, storage
from google.api_core.exceptions import NotFound
from pydantic import BaseModel

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Event-Driven Document Processor")

# Global GCP Clients (initialized lazily or at startup)
storage_client = None
bq_client = None

def get_storage_client():
    global storage_client
    if storage_client is None:
        storage_client = storage.Client()
    return storage_client

def get_bq_client():
    global bq_client
    if bq_client is None:
        bq_client = bigquery.Client()
    return bq_client


# Pydantic models for incoming Pub/Sub push requests
class PubSubMessage(BaseModel):
    attributes: Dict[str, Any] = {}
    data: str
    messageId: str
    publishTime: str

class PubSubEnvelope(BaseModel):
    message: PubSubMessage
    subscription: str


def ensure_bigquery_resources(dataset_id: str, table_id: str):
    """Ensures that the target BigQuery dataset and table exist with the required schema."""
    client = get_bq_client()
    project = client.project
    
    # 1. Ensure Dataset exists
    dataset_ref = bigquery.DatasetReference(project, dataset_id)
    try:
        client.get_dataset(dataset_ref)
        logger.info(f"Dataset '{dataset_id}' already exists.")
    except NotFound:
        logger.info(f"Dataset '{dataset_id}' not found. Creating dataset...")
        dataset = bigquery.Dataset(dataset_ref)
        dataset.location = "US"  # Default location
        client.create_dataset(dataset, timeout=30)
        logger.info(f"Dataset '{dataset_id}' created successfully.")

    # 2. Ensure Table exists
    table_ref = dataset_ref.table(table_id)
    schema = [
        bigquery.SchemaField("filename", "STRING", mode="REQUIRED"),
        bigquery.SchemaField("date", "TIMESTAMP", mode="REQUIRED"),
        bigquery.SchemaField("tags", "STRING", mode="REPEATED"),
        bigquery.SchemaField("word_count", "INTEGER", mode="REQUIRED"),
    ]
    
    try:
        client.get_table(table_ref)
        logger.info(f"Table '{table_id}' already exists.")
    except NotFound:
        logger.info(f"Table '{table_id}' not found. Creating table...")
        table = bigquery.Table(table_ref, schema=schema)
        client.create_table(table, timeout=30)
        logger.info(f"Table '{table_id}' created successfully.")


def perform_simulated_ocr(content: str) -> Dict[str, Any]:
    """Simulates OCR parsing on document content and extracts metadata."""
    # Count words
    words = content.split()
    word_count = len(words)
    
    # Simple rule-based tag extraction
    tags = []
    content_lower = content.lower()
    
    if "invoice" in content_lower or "bill" in content_lower or "payment" in content_lower:
        tags.append("invoice")
    if "receipt" in content_lower or "purchase" in content_lower:
        tags.append("receipt")
    if "contract" in content_lower or "agreement" in content_lower or "terms" in content_lower:
        tags.append("contract")
    if "report" in content_lower or "annual" in content_lower or "summary" in content_lower:
        tags.append("report")
    if "confidential" in content_lower or "private" in content_lower:
        tags.append("confidential")
        
    # Default tag if none found
    if not tags:
        tags.append("document")
        
    return {
        "tags": tags,
        "word_count": word_count
    }


@app.post("/")
async def handle_pubsub_message(envelope: PubSubEnvelope):
    """Processes Pub/Sub push notification triggered on GCS file upload."""
    try:
        # Decode base64 payload from Pub/Sub
        data_str = base64.b64decode(envelope.message.data).decode("utf-8")
        event_data = json.loads(data_str)
    except Exception as e:
        logger.error(f"Failed to parse Pub/Sub payload: {e}")
        raise HTTPException(status_code=400, detail="Invalid Pub/Sub payload format")

    logger.info(f"Received GCS Notification: {json.dumps(event_data)}")

    # Extract bucket and object names
    bucket_name = event_data.get("bucket")
    object_name = event_data.get("name")
    
    if not bucket_name or not object_name:
        logger.warning("Notification is not a standard GCS object creation event or is missing bucket/name.")
        return {"status": "ignored", "reason": "Missing bucket or object name in GCS payload"}

    # Ignore folder creation placeholder objects (usually end with '/')
    if object_name.endswith("/"):
        logger.info(f"Skipping directory placeholder object: {object_name}")
        return {"status": "ignored", "reason": "Directory placeholder"}

    # Local emulation bypass
    is_local = os.environ.get("LOCAL_ONLY", "true").lower() in ("true", "1", "yes")

    try:
        if is_local:
            logger.info("[LOCAL MODE] Bypassing GCS download and using mock invoice text.")
            file_content = """
            INVOICE
            Invoice ID: INV-2026-992
            Date: 2026-05-31
            Client: Acme Corp
            Total Bill Due: $1750
            Payment Terms: Net 30. CONFIDENTIAL.
            """
        else:
            # Read file from Cloud Storage
            storage_c = get_storage_client()
            bucket = storage_c.bucket(bucket_name)
            blob = bucket.blob(object_name)
            
            # Download as string (handling text decode; fallback to raw byte representation for binary files)
            try:
                file_bytes = blob.download_as_bytes()
                file_content = file_bytes.decode("utf-8", errors="replace")
            except NotFound:
                logger.error(f"File gs://{bucket_name}/{object_name} not found in GCS.")
                raise HTTPException(status_code=404, detail="GCS File not found")
        
        # Perform simulated OCR & metadata extraction
        ocr_result = perform_simulated_ocr(file_content)
        
        metadata = {
            "filename": object_name,
            "date": datetime.utcnow().isoformat() + "Z",
            "tags": ocr_result["tags"],
            "word_count": ocr_result["word_count"]
        }
        
        logger.info(f"Extracted metadata: {metadata}")
        
        if is_local:
            logger.info(f"[LOCAL MODE] Bypassing BigQuery insert. Extracted rows: {metadata}")
            return {
                "status": "success", 
                "mode": "LOCAL_EMULATION", 
                "file": object_name, 
                "metadata": metadata
            }

        # Stream metadata into BigQuery
        dataset_id = os.environ.get("BQ_DATASET", "document_pipeline")
        table_id = os.environ.get("BQ_TABLE", "extracted_metadata")
        
        # Auto-ensure Dataset and Table exist
        ensure_bigquery_resources(dataset_id, table_id)
        
        bq_c = get_bq_client()
        table_ref = bq_c.dataset(dataset_id).table(table_id)
        
        errors = bq_c.insert_rows_json(table_ref, [metadata])
        if errors:
            logger.error(f"Failed to stream rows to BigQuery: {errors}")
            raise HTTPException(status_code=500, detail=f"BigQuery streaming errors: {errors}")
            
        logger.info("Successfully streamed metadata to BigQuery.")
        return {"status": "success", "file": object_name, "metadata": metadata}
        
    except Exception as e:
        logger.exception(f"Unexpected error processing document: {e}")
        raise HTTPException(status_code=500, detail=str(e))



@app.get("/health")
def health_check():
    return {"status": "healthy"}
