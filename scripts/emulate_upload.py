import base64
import json
import argparse
import requests

def send_mock_event(port: int, bucket: str, filename: str, content: str):
    """Constructs a mock GCS Pub/Sub message envelope and POSTs it to the local FastAPI app."""
    url = f"http://localhost:{port}/"
    
    # 1. Create simulated GCS object creation payload
    gcs_payload = {
        "kind": "storage#object",
        "name": filename,
        "bucket": bucket,
        "contentType": "text/plain",
        "timeCreated": "2026-05-31T18:00:00Z",
        "size": str(len(content))
    }
    
    # 2. Encode to base64
    payload_bytes = json.dumps(gcs_payload).encode("utf-8")
    base64_data = base64.b64encode(payload_bytes).decode("utf-8")
    
    # 3. Create Pub/Sub envelope
    envelope = {
        "message": {
            "attributes": {
                "eventType": "OBJECT_FINALIZE",
                "bucketId": bucket,
                "objectId": filename
            },
            "data": base64_data,
            "messageId": "1234567890",
            "publishTime": "2026-05-31T18:00:01Z"
        },
        "subscription": "projects/mock-project/subscriptions/mock-sub"
    }
    
    print(f"Sending mock Pub/Sub event for file 'gs://{bucket}/{filename}' to {url}...")
    try:
        response = requests.post(url, json=envelope)
        print(f"Status Code: {response.status_code}")
        print("Response Body:")
        print(json.dumps(response.json(), indent=2))
    except Exception as e:
        print(f"Error connecting to local server: {e}")
        print("Please ensure your FastAPI service is running (e.g. uvicorn src.main:app --port 8080)")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Simulate GCS upload Pub/Sub trigger locally")
    parser.add_argument("--port", type=int, default=8080, help="Port of local running FastAPI service")
    parser.add_argument("--bucket", type=str, default="my-mock-bucket", help="Name of simulated GCS bucket")
    parser.add_argument("--file", type=str, default="invoices/inv001.txt", help="Name of simulated uploaded file")
    
    args = parser.parse_args()
    
    # Simple simulated invoice contents
    mock_invoice_content = """
    INVOICE
    Invoice ID: INV-2026-992
    Date: 2026-05-31
    Client: Acme Corp
    
    Items:
    1. Cloud Consulting Services - $1500
    2. Document Extraction API License - $250
    
    Total Bill Due: $1750
    Payment Terms: Net 30
    Please process this payment immediately. CONFIDENTIAL.
    """
    
    send_mock_event(args.port, args.bucket, args.file, mock_invoice_content)
