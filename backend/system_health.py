"""On-demand connection checks for the authenticated admin health page."""
import os
from concurrent.futures import ThreadPoolExecutor
from time import monotonic

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .database import db
from .storage import _r2_client


def result(status, message):
    return {"status": status, "message": message}


def check_r2():
    keys = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME")
    if not all(os.getenv(key, "").strip() for key in keys):
        return result("not_configured", "R2 credentials or the bucket name are missing.")
    try:
        client, bucket = _r2_client(Config(connect_timeout=3, read_timeout=4, retries={"total_max_attempts": 1}))
        try:
            client.list_objects_v2(Bucket=bucket, MaxKeys=1)
        finally:
            client.close()
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code")
        if code in {"AccessDenied", "InvalidAccessKeyId", "SignatureDoesNotMatch", "403"}:
            return result("error", "R2 rejected the credentials or denied bucket access.")
        if code in {"NoSuchBucket", "404"}:
            return result("error", "The configured R2 bucket could not be found.")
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
    if not any(candidate.get("content", {}).get("parts") for candidate in reply.get("candidates", [])):
        return result("error", "Gemini responded without generating an answer.")
    return result("ok", "Connected. The configured Gemini model generated a test reply.")


def check_services():
    with ThreadPoolExecutor(max_workers=2) as pool:
        r2 = pool.submit(check_r2)
        gemini = pool.submit(check_gemini)
        try:
            db.session.execute(text("SELECT 1")).scalar_one()
            database = result("ok", "Connected. MySQL answered a test query.")
        except SQLAlchemyError:
            db.session.rollback()
            database = result("error", "MySQL could not answer a test query.")
        return {"database": database, "r2": r2.result(), "gemini": gemini.result()}
