import json
import os
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest


def _enabled():
    return os.getenv("WALRUS_FSSPEC_LIVE_CLI") in {"1", "true", "TRUE", "yes", "on"}


def _run(command, **kwargs):
    return subprocess.run(command, check=True, capture_output=True, text=True, **kwargs)


def _json_command(base_command):
    executable, *arguments = base_command
    for candidate in (
        [executable, "--json", *arguments],
        [*base_command, "--json"],
        [*base_command, "--format", "json"],
    ):
        result = subprocess.run(candidate, capture_output=True, text=True)
        if result.returncode == 0:
            try:
                return json.loads(result.stdout), candidate
            except json.JSONDecodeError:
                continue
    return None, None


def _extract_blob_ids(payload):
    if isinstance(payload, dict):
        blob_id = (
            payload.get("blobId")
            or payload.get("blob_id")
            or payload.get("walrusBlobId")
            or payload.get("walrus_blob_id")
        )
        object_id = payload.get("objectId") or payload.get("object_id") or payload.get("blobObjectId")
        newly_created = payload.get("newlyCreated") or payload.get("newly_created") or {}
        already_certified = payload.get("alreadyCertified") or payload.get("already_certified") or {}
        blob_object = newly_created.get("blobObject") or newly_created.get("blob_object") or {}
        if not blob_id:
            blob_id = blob_object.get("blobId") or blob_object.get("blob_id")
        if not object_id:
            object_id = blob_object.get("id") or blob_object.get("objectId") or blob_object.get("object_id")
        if not blob_id:
            blob_id = already_certified.get("blobId") or already_certified.get("blob_id")
        if not object_id:
            object_id = already_certified.get("objectId") or already_certified.get("object_id")
        if blob_id:
            return str(blob_id), str(object_id) if object_id else None
        for value in payload.values():
            found = _extract_blob_ids(value)
            if found[0]:
                return found
    if isinstance(payload, list):
        for value in payload:
            found = _extract_blob_ids(value)
            if found[0]:
                return found
    return None, None


pytestmark = [pytest.mark.live, pytest.mark.cli]


@pytest.mark.skipif(not _enabled(), reason="set WALRUS_FSSPEC_LIVE_CLI=1 to run Walrus CLI tests")
def test_walrus_cli_testnet_store_read_and_delete(tmp_path):
    if not shutil.which("walrus"):
        pytest.skip("walrus CLI is not installed")
    if not (Path.home() / ".config" / "walrus" / "client_config.yaml").exists():
        pytest.skip("Walrus client config is not installed")
    if not (Path.home() / ".sui" / "sui_config" / "client.yaml").exists():
        pytest.skip("Sui wallet config is not installed")

    context = os.getenv("WALRUS_CONTEXT", "testnet")
    source = tmp_path / "walrus-cli-live.txt"
    restored = tmp_path / "walrus-cli-restored.txt"
    payload = f"walrus-fsspec cli live {uuid4().hex}\n"
    source.write_text(payload, encoding="utf-8")

    _run(["walrus", "info", "--context", context])
    store_payload, store_command = _json_command(
        ["walrus", "store", str(source), "--epochs", "1", "--deletable", "--context", context]
    )
    if store_payload is None:
        pytest.skip("walrus store does not support a recognized JSON output flag in this CLI version")

    blob_id, object_id = _extract_blob_ids(store_payload)
    assert blob_id

    _run(["walrus", "read", blob_id, "--out", str(restored), "--context", context])
    assert restored.read_text(encoding="utf-8") == payload

    delete_command = ["walrus", "delete", "--blob-id", blob_id, "--context", context, "--yes"]
    try:
        _run(delete_command)
    except subprocess.CalledProcessError:
        if object_id:
            _run(["walrus", "delete", "--object-id", object_id, "--context", context, "--yes"])
        else:
            raise

    assert store_command is not None