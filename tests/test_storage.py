import json

import httpx
import pytest

from walrus_fsspec import (
    WALRUS_INDEX_SCHEMA,
    WalrusBlobInfo,
    WalrusConfigurationError,
    WalrusMetadataIndex,
    WalrusStorageClient,
)


@pytest.fixture(autouse=True)
def clear_walrus_env(monkeypatch):
    for name in (
        "WALRUS_PUBLISHER_URL",
        "WALRUS_AGGREGATOR_URL",
        "WALRUS_DELETE_URL",
        "WALRUS_CLIENT_TOKEN",
        "WALRUS_EPOCHS",
        "WALRUS_DELETABLE",
        "WALRUS_INDEX_PATH",
    ):
        monkeypatch.delenv(name, raising=False)


def test_resolves_urls_with_query_flags_and_templates():
    client = WalrusStorageClient(
        publisher_url="https://publisher.test",
        aggregator_url="https://aggregator.test/api",
        delete_url="https://delete.test/blob/{blobId}/object/{objectId}/record/{recordId}",
        epochs=5,
        deletable=True,
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
    )

    assert client.resolve_publisher_blob_url() == "https://publisher.test/v1/blobs?epochs=5&deletable=true"
    assert (
        client.resolve_publisher_blob_url(epochs=2, deletable=False, permanent=True)
        == "https://publisher.test/v1/blobs?epochs=2&deletable=false&permanent=true"
    )
    assert client.resolve_aggregator_blob_url("blob/id") == "https://aggregator.test/api/v1/blobs/blob%2Fid"
    assert (
        client.resolve_aggregator_object_url("0xabc/123")
        == "https://aggregator.test/api/v1/blobs/by-object-id/0xabc%2F123"
    )
    assert client.resolve_api_spec_url("aggregator") == "https://aggregator.test/api/v1/api"
    assert client.resolve_api_spec_url("publisher") == "https://publisher.test/v1/api"
    assert client.resolve_api_spec_url("https://custom.test/v1") == "https://custom.test/v1/api"
    assert (
        client.resolve_delete_url("blob-id", object_id="object-id", record_id="record-id")
        == "https://delete.test/blob/blob-id/object/object-id/record/record-id"
    )


def test_environment_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("WALRUS_PUBLISHER_URL", "https://publisher.test")
    monkeypatch.setenv("WALRUS_AGGREGATOR_URL", "https://aggregator.test")
    monkeypatch.setenv("WALRUS_DELETE_URL", "https://delete.test")
    monkeypatch.setenv("WALRUS_CLIENT_TOKEN", "secret")
    monkeypatch.setenv("WALRUS_EPOCHS", "7")
    monkeypatch.setenv("WALRUS_DELETABLE", "false")
    monkeypatch.setenv("WALRUS_INDEX_PATH", str(tmp_path / "index.json"))

    client = WalrusStorageClient(transport=httpx.MockTransport(lambda request: httpx.Response(500)))

    assert client.publisher_url == "https://publisher.test"
    assert client.aggregator_url == "https://aggregator.test"
    assert client.delete_url == "https://delete.test"
    assert client.client_token == "secret"
    assert client.epochs == 7
    assert client.deletable is False
    assert client.status()["auth_configured"] is True
    assert client.index.path == tmp_path / "index.json"


def test_upload_retrieve_head_and_delete_use_mocked_http():
    requests = []

    def handler(request):
        requests.append(request)
        if request.method == "PUT":
            assert request.url == (
                "https://publisher.test/v1/blobs?epochs=3&deletable=true&send_object_to=0xrecipient"
            )
            assert request.headers["authorization"] == "Bearer token"
            assert request.headers["content-type"] == "text/plain"
            assert request.content == b"hello"
            return httpx.Response(
                200,
                json={
                    "newlyCreated": {
                        "blobObject": {
                            "blobId": "blob-123",
                            "id": "object-123",
                            "storage": {"endEpoch": 9},
                            "size": 5,
                        },
                        "event": {"txDigest": "tx-123"},
                        "cost": 42,
                    }
                },
            )
        if request.method == "GET":
            if "/by-object-id/" in str(request.url):
                assert request.url == (
                    "https://aggregator.test/v1/blobs/by-object-id/object-123?skip_consistency_check=true"
                )
                return httpx.Response(200, content=b"hello-by-object")
            if str(request.url).endswith("/v1/api"):
                return httpx.Response(200, json={"openapi": "3.0.0", "info": {"title": "Walrus"}})
            assert request.url == "https://aggregator.test/v1/blobs/blob-123?strict_consistency_check=true"
            assert request.headers["range"] == "bytes=1-3"
            return httpx.Response(206, content=b"ell")
        if request.method == "HEAD":
            assert request.url == "https://aggregator.test/v1/blobs/blob-123"
            return httpx.Response(200, headers={"content-length": "5", "content-type": "text/plain"})
        if request.method == "DELETE":
            assert request.url == "https://delete.test/v1/blobs/blob-123?objectId=object-123"
            return httpx.Response(200, json={"deleted": True})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    client = WalrusStorageClient(
        publisher_url="https://publisher.test",
        aggregator_url="https://aggregator.test",
        delete_url="https://delete.test",
        client_token="token",
        epochs=3,
        deletable=True,
        transport=httpx.MockTransport(handler),
    )

    info = client.put_blob(b"hello", content_type="text/plain", send_object_to="0xrecipient")
    assert info.blob_id == "blob-123"
    assert info.object_id == "object-123"
    assert info.tx_digest == "tx-123"
    assert info.end_epoch == 9
    assert info.cost == 42
    assert info.size == 5
    assert client.get_blob("blob-123", start=1, end=4, strict_consistency_check=True) == b"ell"
    assert client.get_blob_by_object_id("object-123", skip_consistency_check=True) == b"hello-by-object"
    assert client.get_api_spec("aggregator")["openapi"] == "3.0.0"
    assert client.head_blob("blob-123")["content_length"] == 5
    assert client.delete_blob("blob-123", object_id="object-123") == {
        "success": True,
        "status_code": 200,
        "deleted": True,
    }
    assert [request.method for request in requests] == ["PUT", "GET", "GET", "GET", "HEAD", "DELETE"]


def test_normalizes_common_walrus_response_shapes():
    top = WalrusStorageClient.normalize_response(
        {
            "blobId": "blob-top",
            "blobObjectId": "object-top",
            "txDigest": "tx-top",
            "storage": {"end_epoch": "11"},
            "storageCost": "99",
            "blobSize": "100",
            "gatewayUrl": "https://gateway.test/v1/blobs/blob-top",
        }
    )
    assert top.blob_id == "blob-top"
    assert top.object_id == "object-top"
    assert top.tx_digest == "tx-top"
    assert top.end_epoch == 11
    assert top.cost == 99
    assert top.size == 100
    assert top.gateway_url == "https://gateway.test/v1/blobs/blob-top"

    snake = WalrusStorageClient.normalize_response(
        {
            "newlyCreated": {
                "blob_object": {
                    "blob_id": "blob-new",
                    "object_id": "object-new",
                    "storage": {"end_epoch": 12},
                    "size": "6",
                },
                "event": {"tx_digest": "tx-new"},
                "cost": "77",
            }
        }
    )
    assert snake.blob_id == "blob-new"
    assert snake.object_id == "object-new"
    assert snake.tx_digest == "tx-new"
    assert snake.end_epoch == 12
    assert snake.cost == 77
    assert snake.size == 6

    certified = WalrusStorageClient.normalize_response(
        {
            "alreadyCertified": {
                "blob_id": "blob-certified",
                "blob_object_id": "object-certified",
                "event": {"txDigest": "tx-certified"},
                "storage": {"endEpoch": 13},
                "cost": 3,
                "size": 4,
            }
        }
    )
    assert certified.blob_id == "blob-certified"
    assert certified.object_id == "object-certified"
    assert certified.tx_digest == "tx-certified"
    assert certified.end_epoch == 13
    assert certified.cost == 3
    assert certified.size == 4


def test_missing_operation_urls_raise_clear_errors():
    client = WalrusStorageClient(transport=httpx.MockTransport(lambda request: httpx.Response(500)))

    with pytest.raises(WalrusConfigurationError, match="publisher URL"):
        client.resolve_publisher_blob_url()
    with pytest.raises(WalrusConfigurationError, match="aggregator URL"):
        client.resolve_aggregator_blob_url("blob-id")
    with pytest.raises(WalrusConfigurationError, match="delete URL"):
        client.resolve_delete_url("blob-id")


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(400, text="plain failure"), "plain failure"),
        (httpx.Response(400, json={"message": "message failure"}), "message failure"),
        (httpx.Response(400, json={"error": "error failure"}), "error failure"),
        (httpx.Response(400, json={"error": {"message": "nested failure"}}), "nested failure"),
    ],
)
def test_extracts_error_messages_from_walrus_responses(response, expected):
    assert WalrusStorageClient.extract_error_message(response) == expected


def test_http_errors_include_extracted_walrus_message():
    client = WalrusStorageClient(
        publisher_url="https://publisher.test",
        transport=httpx.MockTransport(lambda request: httpx.Response(400, json={"error": {"message": "insufficient storage budget"}})),
    )

    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        client.put_blob(b"payload")
    assert exc_info.value.response.status_code == 400
    assert "insufficient storage budget" in str(exc_info.value)


def test_metadata_index_defaults_to_cache_path(monkeypatch, tmp_path):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)

    index = WalrusMetadataIndex()

    assert index.path == tmp_path / ".cache" / "walrus_fsspec" / "index.json"
    assert index.load() == {"schema": WALRUS_INDEX_SCHEMA, "items": {}}


def test_metadata_index_update_load_get_and_remove_are_atomic(tmp_path):
    index_path = tmp_path / "walrus" / "index.json"
    index = WalrusMetadataIndex(index_path)

    entry = index.update(
        "walrus://datasets/example.txt",
        WalrusBlobInfo(
            blob_id="blob-123",
            object_id="object-123",
            tx_digest="tx-123",
            end_epoch=9,
            cost=42,
            size=5,
            gateway_url="https://aggregator.test/v1/blobs/blob-123",
        ),
        content_type="text/plain",
    )

    assert entry["name"] == "datasets/example.txt"
    assert entry["blob_id"] == "blob-123"
    assert entry["object_id"] == "object-123"
    assert entry["tx_digest"] == "tx-123"
    assert entry["end_epoch"] == 9
    assert entry["cost"] == 42
    assert entry["size"] == 5
    assert entry["content_type"] == "text/plain"
    assert entry["gateway_url"] == "https://aggregator.test/v1/blobs/blob-123"
    assert entry["created_at"].endswith("Z")

    assert json.loads(index_path.read_text(encoding="utf-8")) == {
        "schema": WALRUS_INDEX_SCHEMA,
        "items": {"datasets/example.txt": entry},
    }
    assert index.get("/datasets/example.txt") == entry
    assert index.list_items() == {"datasets/example.txt": entry}
    assert list(index_path.parent.glob("*.tmp")) == []
    assert index.remove("datasets/example.txt") == entry
    assert index.load() == {"schema": WALRUS_INDEX_SCHEMA, "items": {}}


def test_metadata_index_preserves_supplied_created_at_and_custom_fields(tmp_path):
    entry = WalrusMetadataIndex(tmp_path / "index.json").update(
        "name.bin",
        {
            "blob_id": "blob-abc",
            "content_type": "application/octet-stream",
            "created_at": "2026-06-13T00:00:00Z",
            "ignored": "value",
        },
    )

    assert entry == {
        "name": "name.bin",
        "created_at": "2026-06-13T00:00:00Z",
        "blob_id": "blob-abc",
        "content_type": "application/octet-stream",
    }


def test_storage_client_exposes_metadata_index_operations(tmp_path):
    client = WalrusStorageClient(
        index_path=tmp_path / "walrus-index.json",
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
    )

    entry = client.update_index("logical/path.txt", {"blob_id": "blob-path", "size": 12}, content_type="text/plain")

    assert client.status()["index_path"] == str(tmp_path / "walrus-index.json")
    assert client.load_index()["items"] == {"logical/path.txt": entry}
    assert client.get_index_entry("walrus://logical/path.txt") == entry
    assert client.remove_index_entry("logical/path.txt") == entry
    assert client.get_index_entry("logical/path.txt") is None
