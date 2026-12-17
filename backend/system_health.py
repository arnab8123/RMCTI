"""On-demand connection checks for the authenticated admin health page."""
import logging
import os
from concurrent.futures import ThreadPoolExecutor, wait
from time import monotonic

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .database import db
from .storage import _r2_client

log = logging.getLogger(__name__)
# Bound total external work even when a provider hangs beyond its socket timeout.
_probes = ThreadPoolExecutor(max_workers=4, thread_name_prefix="health")
_external_timeout = 10


def result(status, message):
    return {"status": status, "message": message}


def check_r2():
    keys = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME")
    missing = [key for key in keys if not os.getenv(key, "").strip()]
    if missing:
        return result("not_configured", "Missing on the API server: " + ", ".join(missing) + ".")
    if any(c in os.environ["R2_BUCKET_NAME"].strip() for c in "/: "):
        return result("error", "Set R2_BUCKET_NAME to the bucket name only, without a URL or folder.")
    if any(c in os.environ["R2_ACCOUNT_ID"].strip() for c in "/:. "):
        return result("error", "Set R2_ACCOUNT_ID to the Cloudflare account ID only, without the endpoint URL.")
    try:
        client, bucket = _r2_client(Config(connect_timeout=3, read_timeout=4, retries={"total_max_attempts": 1}))
        try:
            client.list_objects_v2(Bucket=bucket, MaxKeys=1)
        finally:
            client.close()
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code")
        status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code in {"InvalidAccessKeyId", "SignatureDoesNotMatch"}:
            return result("error", "R2 rejected the key pair. Use the access key ID and secret from the same R2 token.")
        if code in {"AccessDenied", "403"} or status == 403:
            return result("error", "R2 denied access. Check that the token has Object Read & Write access to this bucket.")
        if code in {"NoSuchBucket", "404"} or status == 404:
            return result("error", "Bucket not found. Check R2_BUCKET_NAME and R2_ACCOUNT_ID against the same Cloudflare account.")
        return result("error", "R2 returned an error when listing the bucket.")
    except (BotoCoreError, OSError, ValueError, RuntimeError):
        return result("error", "Could not reach the configured R2 bucket.")
    return result("ok", "Connected. The private bucket responded to a read-only check.")


def check_gemini():
    from .assistant import GeminiError, gemini_generate

    if not os.getenv("GEMINI_API_KEY", "").strip():
        return result("not_configured", "The Gemini API key is missing.")
    try:
        reply = gemini_generate(
            [{"role": "user", "parts": [{"text": "Reply with OK."}]}],
            "This is a connectivity test. Reply only with OK.",
            deadline=monotonic() + 8,
            generation_options={"maxOutputTokens": 64},
        )
    except GeminiError as error:
        if error.status == 429:
            return result("error", "Gemini is reachable, but its quota or rate limit was reached.")
        if error.status in {401, 403, 404}:
            return result("error", "Gemini rejected the request. Check the API key and model.")
        return result("error", "Gemini could not complete the test request.")
    except (ValueError, TypeError):
        return result("error", "Gemini returned a response the app could not read.")
    if not any(str(part.get("text") or "").strip() for candidate in reply.get("candidates", [])
               for part in candidate.get("content", {}).get("parts", []) if not part.get("thought")):
        return result("error", "Gemini responded without generating an answer.")
    return result("ok", "Connected. The configured Gemini model generated a test reply.")


def check_database():
    try:
        db.session.execute(text("SELECT 1")).scalar_one()
        return result("ok", "Connected. MySQL answered a test query.")
    except SQLAlchemyError:
        return result("error", "MySQL could not answer a test query.")
    finally:
        # Release the read-only auth/check transaction before waiting on providers.
        db.session.remove()


def _run_probe(name, probe):
    start = monotonic()
    try:
        outcome = probe()
    except Exception as error:
        # Never forward provider payloads, connection strings or exception text.
        log.warning("Health check for %s failed (%s)", name, type(error).__name__)
        outcome = result("unknown", "The check could not finish. Try again or check the API logs.")
    return {**outcome, "duration_ms": round((monotonic() - start) * 1000)}


def check_services():
    jobs = {name: _probes.submit(_run_probe, name, probe)
            for name, probe in (("r2", check_r2), ("gemini", check_gemini))}
    results = {"database": _run_probe("database", check_database)}
    done, pending = wait(jobs.values(), timeout=_external_timeout)
    for job in pending:
        job.cancel()
    for name, job in jobs.items():
        results[name] = job.result() if job in done else result("unknown", "The check timed out. Try again.")
    return results
