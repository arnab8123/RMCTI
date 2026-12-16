import os
import uuid

from werkzeug.utils import secure_filename


def _r2_client(config=None):
    """S3-compatible Cloudflare R2 client. Configure credentials in deployment env."""
    import boto3
    account_id=os.getenv("R2_ACCOUNT_ID", "").strip()
    access_key=os.getenv("R2_ACCESS_KEY_ID", "").strip()
    secret_key=os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    bucket=os.getenv("R2_BUCKET_NAME", "").strip()
    if not all((account_id, access_key, secret_key, bucket)):
        raise RuntimeError("Cloudflare R2 is not configured. Set R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY and R2_BUCKET_NAME.")
    client=boto3.client("s3", endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com", aws_access_key_id=access_key, aws_secret_access_key=secret_key, region_name="auto", config=config)
    return client,bucket


def _r2_upload(data, filename, folder="rmcti/files", resource_type="auto", content_type=None):
    client,bucket=_r2_client()
    stem=secure_filename(os.path.basename(filename or "file")) or "file"
    key=f"{folder.strip('/').replace('..','')}/{uuid.uuid4().hex}-{stem}"
    client.put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type or "application/octet-stream")
    # Keep the bucket private: object keys are exposed only to authenticated
    # download endpoints, never as directly accessible public URLs.
    return None, key, "r2"

def _r2_delete(key, resource_type=None):
    if not key:return
    client,bucket=_r2_client()
    client.delete_object(Bucket=bucket, Key=key)


def read_r2(key, max_bytes):
    client, bucket = _r2_client()
    body = client.get_object(Bucket=bucket, Key=key)["Body"]
    try:
        return body.read(max_bytes + 1)
    finally:
        body.close()
