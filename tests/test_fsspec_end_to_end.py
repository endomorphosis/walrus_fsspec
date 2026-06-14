import json
from importlib.metadata import entry_points, version

import fsspec
import httpx
import pytest

import walrus_fsspec


class MockWalrusService:
    def __init__(self):
        self.blobs = {}
        self.requests = []
        self.deleted = []

    def transport(self):
        return httpx.MockTransport(self.handle)

    def handle(self, request):
        self.requests.append(request)
        blob_id = str(request.url).rsplit("/", 1)[-1].split("?", 1)[0]
        if request.method == "PUT":
            blob_id = f"blob-{len(self.blobs) + 1}"
            self.blobs[blob_id] = {
                "content": request.content,
                "content_type": request.headers.get("content-type"),
            }
            return httpx.Response(
                200,
                json={
                    "newlyCreated": {
                        "blobObject": {
                            "blobId": blob_id,
                            "id": f"object-{blob_id}",
                            "size": len(request.content),
                            "storage": {"endEpoch": 42},
                        },
                        "event": {"txDigest": f"tx-{blob_id}"},
                        "cost": 7,
                    },
                    "gatewayUrl": f"https://aggregator.test/v1/blobs/{blob_id}",
                },
            )
        if request.method == "GET":
            payload = self.blobs[blob_id]["content"]
            range_header = request.headers.get("range")
            if range_header:
                first, last = range_header.removeprefix("bytes=").split("-", 1)
                start = int(first) if first else 0
                end = int(last) + 1 if last else len(payload)
                return httpx.Response(206, content=payload[start:end])
            return httpx.Response(200, content=payload)
        if request.method == "HEAD":
            if blob_id not in self.blobs:
                return httpx.Response(404, json={"error": {"message": "blob not found"}})
            payload = self.blobs[blob_id]
            headers = {"content-length": str(len(payload["content"]))}
            if payload["content_type"]:
                headers["content-type"] = payload["content_type"]
            return httpx.Response(200, headers=headers)
        if request.method == "DELETE":
            self.deleted.append(str(request.url))
            self.blobs.pop(blob_id, None)
            return httpx.Response(200, json={"deleted": True})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")


def test_distribution_registers_walrus_protocol_entry_point():
    cls = fsspec.get_filesystem_class("walrus")
    eps = entry_points(group="fsspec.specs")

    assert version("walrus-fsspec") == "0.1.0"
    assert cls is walrus_fsspec.WalrusFileSystem
    assert ("walrus", "walrus_fsspec:WalrusFileSystem") in {
        (entry_point.name, entry_point.value) for entry_point in eps
    }


def test_fsspec_open_write_read_and_open_files_round_trip(tmp_path):
    index_path = tmp_path / "index.json"
    blobs = {}
    requests = []

    def handler(request):
        requests.append((request.method, str(request.url)))
        if request.method == "PUT":
            blob_id = f"blob-{len(blobs) + 1}"
            blobs[blob_id] = request.content
            return httpx.Response(
                200,
                json={"blobId": blob_id, "blobObjectId": f"object-{blob_id}", "blobSize": len(request.content)},
            )
        if request.method == "GET":
            blob_id = str(request.url).rsplit("/", 1)[-1]
            return httpx.Response(200, content=blobs[blob_id])
        if request.method == "HEAD":
            blob_id = str(request.url).rsplit("/", 1)[-1]
            return httpx.Response(200, headers={"content-length": str(len(blobs[blob_id]))})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    storage_options = {
        "publisher_url": "https://publisher.test",
        "aggregator_url": "https://aggregator.test",
        "index_path": index_path,
        "transport": httpx.MockTransport(handler),
        "skip_instance_cache": True,
    }

    with fsspec.open("walrus://e2e/one.txt", "wb", **storage_options) as handle:
        handle.write(b"one")
    with fsspec.open("walrus://e2e/two.txt", "wb", **storage_options) as handle:
        handle.write(b"two")

    with fsspec.open("walrus://e2e/one.txt", "rb", **storage_options) as handle:
        assert handle.read() == b"one"

    files = fsspec.open_files(
        ["walrus://e2e/one.txt", "walrus://e2e/two.txt"],
        "rb",
        **storage_options,
    )
    with files as handles:
        assert [handle.read() for handle in handles] == [b"one", b"two"]

    index = json.loads(index_path.read_text(encoding="utf-8"))
    assert sorted(index["items"]) == ["e2e/one.txt", "e2e/two.txt"]
    assert [method for method, _url in requests].count("PUT") == 2
    assert [method for method, _url in requests].count("GET") == 3


def test_fsspec_mapper_uses_logical_paths(tmp_path):
    index_path = tmp_path / "index.json"
    blobs = {}

    def handler(request):
        if request.method == "PUT":
            blob_id = f"blob-{len(blobs) + 1}"
            blobs[blob_id] = request.content
            return httpx.Response(200, json={"blobId": blob_id, "blobSize": len(request.content)})
        if request.method == "GET":
            blob_id = str(request.url).rsplit("/", 1)[-1]
            return httpx.Response(200, content=blobs[blob_id])
        if request.method == "DELETE":
            blob_id = str(request.url).rsplit("/", 1)[-1].split("?", 1)[0]
            blobs.pop(blob_id, None)
            return httpx.Response(200, json={"deleted": True})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    fs = fsspec.filesystem(
        "walrus",
        publisher_url="https://publisher.test",
        aggregator_url="https://aggregator.test",
        delete_url="https://delete.test",
        index_path=index_path,
        transport=httpx.MockTransport(handler),
        skip_instance_cache=True,
    )
    mapper = fs.get_mapper("walrus://mapper", check=False, create=False)

    mapper["alpha.bin"] = b"alpha"
    mapper["nested/beta.bin"] = b"beta"

    assert mapper["alpha.bin"] == b"alpha"
    assert mapper["nested/beta.bin"] == b"beta"
    assert sorted(mapper.keys()) == ["alpha.bin", "nested/beta.bin"]

    del mapper["alpha.bin"]
    assert sorted(mapper.keys()) == ["nested/beta.bin"]


def test_fsspec_copy_reads_source_and_writes_destination(tmp_path):
    index_path = tmp_path / "index.json"
    blobs = {}

    def handler(request):
        if request.method == "PUT":
            blob_id = f"blob-{len(blobs) + 1}"
            blobs[blob_id] = request.content
            return httpx.Response(200, json={"blobId": blob_id, "blobSize": len(request.content)})
        if request.method == "GET":
            blob_id = str(request.url).rsplit("/", 1)[-1]
            return httpx.Response(200, content=blobs[blob_id])
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    fs = fsspec.filesystem(
        "walrus",
        publisher_url="https://publisher.test",
        aggregator_url="https://aggregator.test",
        index_path=index_path,
        transport=httpx.MockTransport(handler),
        skip_instance_cache=True,
    )

    fs.pipe_file("walrus://copy/source.txt", b"copy me")
    fs.copy("walrus://copy/source.txt", "walrus://copy/dest.txt")

    assert fs.cat_file("walrus://copy/dest.txt") == b"copy me"
    assert fs.info("walrus://copy/source.txt")["blob_id"] != fs.info("walrus://copy/dest.txt")["blob_id"]


def test_fsspec_full_logical_path_lifecycle_with_env_config(monkeypatch, tmp_path):
    index_path = tmp_path / "index.json"
    download_path = tmp_path / "downloaded.txt"
    upload_path = tmp_path / "upload.txt"
    upload_path.write_bytes(b"uploaded from disk")
    service = MockWalrusService()

    monkeypatch.setenv("WALRUS_PUBLISHER_URL", "https://publisher.test")
    monkeypatch.setenv("WALRUS_AGGREGATOR_URL", "https://aggregator.test")
    monkeypatch.setenv("WALRUS_DELETE_URL", "https://delete.test/blob/{blobId}/object/{objectId}/record/{recordId}")
    monkeypatch.setenv("WALRUS_CLIENT_TOKEN", "secret-token")
    monkeypatch.setenv("WALRUS_EPOCHS", "9")
    monkeypatch.setenv("WALRUS_DELETABLE", "true")
    monkeypatch.setenv("WALRUS_INDEX_PATH", str(index_path))

    fs = fsspec.filesystem("walrus", transport=service.transport(), skip_instance_cache=True)

    entry = fs.pipe_file(
        "walrus://team/report.txt",
        b"hello walrus lifecycle",
        content_type="text/plain",
        permanent=True,
    )

    assert entry["blob_id"] == "blob-1"
    assert entry["object_id"] == "object-blob-1"
    assert entry["tx_digest"] == "tx-blob-1"
    assert entry["end_epoch"] == 42
    assert entry["cost"] == 7
    assert entry["size"] == 22
    assert entry["content_type"] == "text/plain"

    put_request = service.requests[0]
    assert put_request.url == "https://publisher.test/v1/blobs?epochs=9&deletable=true&permanent=true"
    assert put_request.headers["authorization"] == "Bearer secret-token"
    assert put_request.headers["content-type"] == "text/plain"

    assert fs.exists("walrus://") is True
    assert fs.info("walrus://") == {"name": "", "type": "directory", "size": 0}
    assert fs.exists("walrus://team/report.txt") is True
    assert fs.info("walrus://team/report.txt")["blob_id"] == "blob-1"
    assert fs.ukey("walrus://team/report.txt") == "blob-1"
    assert fs.ls("walrus://team", detail=False) == ["team/report.txt"]
    assert fs.cat_file("walrus://team/report.txt", start=6, end=12) == b"walrus"

    fs.put_file(str(upload_path), "walrus://team/upload.txt", content_type="text/plain")
    fs.get_file("walrus://team/upload.txt", str(download_path))
    assert download_path.read_bytes() == b"uploaded from disk"
    assert sorted(fs.ls("walrus://team", detail=False)) == ["team/report.txt", "team/upload.txt"]

    with pytest.raises(FileExistsError):
        fs.pipe_file("walrus://team/report.txt", b"replace blocked", mode="create")
    with pytest.raises(FileExistsError):
        fs.open("walrus://team/report.txt", "xb").close()

    fs.rm("walrus://team/report.txt", record_id="record-1")
    assert fs.exists("walrus://team/report.txt") is False
    assert service.deleted == ["https://delete.test/blob/blob-1/object/object-blob-1/record/record-1"]
    assert "team/report.txt" not in json.loads(index_path.read_text(encoding="utf-8"))["items"]


def test_fsspec_direct_blob_id_read_info_and_missing_exists(tmp_path):
    service = MockWalrusService()
    service.blobs["blob-direct"] = {
        "content": b"direct walrus blob",
        "content_type": "application/octet-stream",
    }
    storage_options = {
        "aggregator_url": "https://aggregator.test/v1/blobs",
        "index_path": tmp_path / "index.json",
        "transport": service.transport(),
        "skip_instance_cache": True,
    }

    with fsspec.open("walrus://blob-direct", "rb", **storage_options) as handle:
        assert handle.read() == b"direct walrus blob"

    fs = fsspec.filesystem("walrus", **storage_options)

    assert fs.info("walrus://blob-direct") == {
        "name": "blob-direct",
        "type": "file",
        "size": 18,
        "blob_id": "blob-direct",
        "content_type": "application/octet-stream",
    }
    assert fs.exists("walrus://blob-direct") is True
    assert fs.ukey("walrus://blob-direct") == "blob-direct"
    assert fs.exists("walrus://missing-blob") is False
    assert fs.ls("walrus://", detail=False) == []