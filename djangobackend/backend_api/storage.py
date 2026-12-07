"""Event image storage in Supabase Storage.

Django receives the upload (so it can check who's asking and what the file
is), then puts it in a public bucket using the project's secret key. The
database only keeps the object path; `public_url` builds the link from it.
Render's disk is wiped on every deploy, so files can't live there.
"""
import uuid

import requests
from django.conf import settings

MAX_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}

_bucket_ready = False


class StorageError(Exception):
    pass


def _base():
    return f"{settings.SUPABASE_URL}/storage/v1"


def _headers():
    if not settings.SUPABASE_SECRET_KEY:
        raise StorageError("Image storage isn't configured (SUPABASE_SECRET_KEY).")
    # Secret keys (sb_secret_...) aren't JWTs; they go in `apikey` only.
    return {"apikey": settings.SUPABASE_SECRET_KEY}


def _ensure_bucket():
    """Create the public bucket on first use so there's no dashboard setup."""
    global _bucket_ready
    if _bucket_ready:
        return
    response = requests.post(
        f"{_base()}/bucket",
        headers=_headers(),
        json={
            "id": settings.SUPABASE_STORAGE_BUCKET,
            "name": settings.SUPABASE_STORAGE_BUCKET,  # required by the API
            "public": True,
        },
        timeout=10,
    )
    # An existing bucket is the normal case after the first call. Supabase
    # reports it as 409 (sometimes a 400 with "already exists" in the body).
    already_exists = response.status_code == 409 or "already exists" in response.text.lower()
    if response.status_code >= 400 and not already_exists:
        raise StorageError(f"Could not create storage bucket: {response.text}")
    _bucket_ready = True


def public_url(path):
    return f"{_base()}/object/public/{settings.SUPABASE_STORAGE_BUCKET}/{path}"


def upload(prefix, file):
    """Store `file` (an UploadedFile) under `prefix/` and return its path."""
    _ensure_bucket()
    path = f"{prefix}/{uuid.uuid4().hex}.{ALLOWED_TYPES[file.content_type]}"
    response = requests.post(
        f"{_base()}/object/{settings.SUPABASE_STORAGE_BUCKET}/{path}",
        headers={**_headers(), "Content-Type": file.content_type},
        data=file.read(),
        timeout=30,
    )
    if response.status_code >= 400:
        raise StorageError(f"Upload failed: {response.text}")
    return path


def delete(path):
    """Best-effort removal; an orphaned file isn't worth failing a request."""
    try:
        requests.delete(
            f"{_base()}/object/{settings.SUPABASE_STORAGE_BUCKET}/{path}",
            headers=_headers(),
            timeout=10,
        )
    except (requests.RequestException, StorageError):
        pass
