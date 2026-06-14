import os
from uuid import uuid4

import fsspec
import pytest

import walrus_fsspec  # noqa: F401


DEFAULT_TESTNET_PUBLISHER_URL = "https://publisher.walrus-testnet.walrus.space"
DEFAULT_TESTNET_AGGREGATOR_URL = "https://aggregator.walrus-testnet.walrus.space"


def _live_enabled():
    return os.getenv("WALRUS_FSSPEC_LIVE") in {"1", "true", "TRUE", "yes", "on"}


def _live_delete_enabled():
    return os.getenv("WALRUS_FSSPEC_LIVE_DELETE") in {"1", "true", "TRUE", "yes", "on"}


pytestmark = pytest.mark.live


@pytest.mark.skipif(not _live_enabled(), reason="set WALRUS_FSSPEC_LIVE=1 to run live Walrus tests")
def test_live_walrus_testnet_write_read_info_and_fsspec_open(tmp_path):
    publisher_url = os.getenv("WALRUS_PUBLISHER_URL", DEFAULT_TESTNET_PUBLISHER_URL)
    aggregator_url = os.getenv("WALRUS_AGGREGATOR_URL", DEFAULT_TESTNET_AGGREGATOR_URL)
    delete_url = os.getenv("WALRUS_DELETE_URL") if _live_delete_enabled() else None
    if _live_delete_enabled() and not delete_url:
        pytest.skip("set WALRUS_DELETE_URL to include live delete coverage")

    client_token = os.getenv("WALRUS_CLIENT_TOKEN")
    epochs = int(os.getenv("WALRUS_EPOCHS", "1"))
    deletable = os.getenv("WALRUS_DELETABLE", "false").strip().lower() in {"1", "true", "yes", "on"}
    index_path = tmp_path / "live-index.json"
    logical_path = f"walrus://live/{uuid4().hex}.txt"
    payload = f"walrus-fsspec live smoke {uuid4().hex}\n".encode()

    storage_options = {
        "publisher_url": publisher_url,
        "aggregator_url": aggregator_url,
        "delete_url": delete_url,
        "client_token": client_token,
        "epochs": epochs,
        "deletable": deletable,
        "index_path": index_path,
        "skip_instance_cache": True,
        "timeout": 120.0,
    }

    fs = fsspec.filesystem("walrus", **storage_options)
    assert fs.client.get_api_spec("aggregator")
    assert fs.client.get_api_spec("publisher")

    entry = fs.pipe_file(logical_path, payload, content_type="text/plain")

    assert entry["blob_id"]
    assert fs.exists(logical_path) is True
    assert fs.ukey(logical_path) == entry["blob_id"]
    assert fs.info(logical_path)["size"] == len(payload)
    assert fs.cat_file(logical_path) == payload

    with fsspec.open(logical_path, "rb", **storage_options) as handle:
        assert handle.read() == payload

    with fsspec.open(f"walrus://{entry['blob_id']}", "rb", **storage_options) as handle:
        assert handle.read() == payload

    if entry.get("object_id"):
        assert fs.client.get_blob_by_object_id(entry["object_id"]) == payload

    if _live_delete_enabled():
        fs.rm(logical_path)
        assert fs.exists(logical_path) is False