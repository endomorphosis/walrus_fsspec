# walrus-fsspec

`walrus-fsspec` is an MIT-licensed [fsspec](https://filesystem-spec.readthedocs.io/)
backend for [Walrus](https://www.walrus.xyz/) blob storage. It exposes Walrus
storage through the `walrus://` protocol so Python tools that already speak
fsspec can store and read Walrus blobs with familiar filesystem operations.

The package is intentionally small. It uses the public Walrus HTTP publisher and
aggregator APIs for normal fsspec reads and writes, and it keeps logical names in
a local JSON metadata index. Owner-signed Sui/Walrus operations such as deletion
are covered by an opt-in Walrus CLI integration test.

## Status

This repository has been validated with:

- mocked fsspec end-to-end tests using `httpx.MockTransport`
- live HTTP publisher and aggregator tests on Walrus Testnet
- live fsspec filesystem operations on Walrus Testnet
- live owner-signed Walrus CLI `store`, `read`, and `delete` on Testnet
- Python packaging checks with wheel build and `twine check`

The live Testnet validation covered `pipe_file`, `open`, `fsspec.open`,
`open_files`, `cat_file`, byte ranges, `info`, `exists`, `ls`, `copy`,
`put_file`, `get_file`, mapper access, direct blob-id reads, read-by-object-id,
exclusive create mode, and CLI cleanup of owned deletable blob objects.

## Features

- fsspec protocol: `walrus://`
- package entry point under `fsspec.specs`
- import-time registration for source checkouts
- direct blob-id reads through a Walrus aggregator
- logical path reads and writes backed by a local JSON metadata index
- public HTTP publisher writes with `epochs`, `deletable`, `permanent`, and
  `send_object_to` query options
- public HTTP aggregator reads, range reads, `HEAD` metadata, API discovery, and
  read-by-object-id
- optional HTTP delete URL template support for deployments that expose one
- owner-signed Walrus CLI live test for `store`, `read`, and `delete`
- fsspec mapper support via `fs.get_mapper(...)`
- local file transfer helpers through `put_file` and `get_file`
- Python 3.9+ support

## Install

From PyPI, once published:

```bash
pip install walrus-fsspec
```

For local development:

```bash
git clone https://github.com/endomorphosis/walrus_fsspec.git
cd walrus_fsspec
python -m venv .venv
. .venv/bin/activate
pip install -e .[dev]
python -m pytest
```

Runtime dependencies are deliberately minimal:

- `fsspec>=2023.10.0`
- `httpx>=0.24.0`

Developer dependencies are declared in `.[dev]` and include `pytest`, `ruff`,
`build`, and `twine`.

## Quick Start

```python
import fsspec
import walrus_fsspec  # Ensures registration in source checkouts.

fs = fsspec.filesystem(
    "walrus",
    publisher_url="https://publisher.walrus-testnet.walrus.space",
    aggregator_url="https://aggregator.walrus-testnet.walrus.space",
    epochs=1,
)

entry = fs.pipe_file("walrus://examples/hello.txt", b"hello walrus\n")
print(entry["blob_id"])

assert fs.exists("walrus://examples/hello.txt")
assert fs.cat_file("walrus://examples/hello.txt") == b"hello walrus\n"

with fsspec.open(
    "walrus://examples/hello.txt",
    "rb",
    aggregator_url="https://aggregator.walrus-testnet.walrus.space",
) as handle:
    print(handle.read())
```

When a logical path is written, the returned Walrus metadata is stored in a local
JSON index. By default the index lives at:

```text
~/.cache/walrus_fsspec/index.json
```

Pass `index_path=` to isolate applications or tests.

## fsspec Registration

The package registers the `walrus` protocol using the `fsspec.specs` entry
point:

```toml
[project.entry-points."fsspec.specs"]
walrus = "walrus_fsspec:WalrusFileSystem"
```

Installed packages can use:

```python
import fsspec

fs = fsspec.filesystem("walrus", publisher_url="...", aggregator_url="...")
```

Editable source checkouts can also import the package to force registration:

```python
import walrus_fsspec
```

## Configuration

Configure endpoints with constructor arguments or environment variables.

| Purpose | Constructor argument | Environment variable |
| --- | --- | --- |
| Publisher writes | `publisher_url` | `WALRUS_PUBLISHER_URL` |
| Aggregator reads | `aggregator_url` | `WALRUS_AGGREGATOR_URL` |
| Deletes | `delete_url` | `WALRUS_DELETE_URL` |
| Bearer token | `client_token` | `WALRUS_CLIENT_TOKEN` |
| Storage epochs | `epochs` | `WALRUS_EPOCHS` |
| Deletable writes | `deletable` | `WALRUS_DELETABLE` |
| Local index | `index_path` | `WALRUS_INDEX_PATH` |

Endpoint values may be base service URLs or URLs ending in `/v1/blobs`.
Templates may include `{blobId}` or `{blob_id}`. Delete URL templates may also
include `{objectId}`, `{object_id}`, `{recordId}`, or `{record_id}`.

Public Walrus Testnet defaults used by the live tests are:

```bash
export WALRUS_PUBLISHER_URL="https://publisher.walrus-testnet.walrus.space"
export WALRUS_AGGREGATOR_URL="https://aggregator.walrus-testnet.walrus.space"
```

## Supported fsspec Operations

The backend supports the common file operations expected by fsspec users:

| Operation | Notes |
| --- | --- |
| `fsspec.filesystem("walrus")` | Creates a `WalrusFileSystem` instance. |
| `fsspec.open("walrus://path", "rb")` | Reads logical paths or direct blob IDs. |
| `fs.open(path, "wb")` | Buffers bytes and uploads on close. |
| `fs.open(path, "xb")` | Creates a new logical path and rejects existing paths. |
| `fs.pipe_file(path, data)` | Uploads bytes and updates the local index. |
| `fs.cat_file(path, start=..., end=...)` | Reads full blobs or HTTP byte ranges. |
| `fs.put_file(local, remote)` | Uploads a local file. |
| `fs.get_file(remote, local)` | Downloads to a local file. |
| `fs.info(path)` | Returns standard fsspec info plus Walrus metadata. |
| `fs.exists(path)` | Checks root, indexed paths, or direct blob IDs. |
| `fs.ls(prefix)` | Lists logical paths from the local index. |
| `fs.copy(src, dst)` | Reads source bytes and stores destination bytes. |
| `fs.get_mapper(prefix)` | Provides mutable mapping-style access over logical paths. |
| `fs.ukey(path)` | Returns the resolved Walrus blob ID. |
| `fs.rm(path)` | Uses configured HTTP delete URL when available. |

`ls` is local-index based. Walrus is content-addressed and does not provide a
global mutable directory tree, so logical names are a client-side convenience.

## Logical Paths and Direct Blob Reads

Logical paths are names recorded in the local index:

```python
fs.pipe_file("walrus://datasets/example.txt", b"payload")
fs.cat_file("walrus://datasets/example.txt")
```

Direct blob-id reads bypass the local index and only require an aggregator URL:

```python
with fsspec.open(
    "walrus://<blob-id>",
    "rb",
    aggregator_url="https://aggregator.walrus-testnet.walrus.space",
) as handle:
    data = handle.read()
```

If a publisher response includes an object ID, the storage client can also read
by object ID:

```python
data = fs.client.get_blob_by_object_id(object_id)
```

## Content-Addressed Copy Semantics

Walrus blob IDs identify content. Copying a logical path with identical bytes may
therefore produce the same `blob_id` while creating or returning a different
Walrus object ID. This is expected. Tests should verify the destination content
and logical metadata instead of requiring a different blob ID for identical
payloads.

## Deletes and Cleanup

There are two delete paths:

1. `fs.rm(...)` calls an HTTP delete URL when `delete_url` or `WALRUS_DELETE_URL`
   is configured. This is useful for custom publisher/delete deployments.
2. Public Walrus Testnet owner-signed delete is performed through the Walrus CLI
   with a funded Sui wallet. This path is covered by
   `tests/test_walrus_cli_live.py`.

The public Testnet publisher and aggregator endpoints support store and read.
They do not behave as a simple unauthenticated HTTP delete endpoint. For live
cleanup of owned deletable objects, use the owner-signed CLI path:

```bash
walrus delete --context testnet --object-ids <object-id> --yes --no-status-check
```

For live fsspec experiments where you want to clean up via the CLI, write with
`deletable=True` and send blob object ownership to your active Sui address:

```python
active_address = "0x..."

entry = fs.pipe_file(
    "walrus://scratch/example.txt",
    b"payload",
    content_type="text/plain",
    send_object_to=active_address,
    deletable=True,
    epochs=1,
)
```

Then delete `entry["object_id"]` with `walrus delete --object-ids`.

## Live Walrus HTTP Smoke Test

The live HTTP smoke test writes a unique small blob through the public Testnet
publisher, reads it through the logical fsspec path, reads it through the direct
blob-id path, checks API discovery, and reads by object ID when present.

```bash
WALRUS_FSSPEC_LIVE=1 python -m pytest tests/test_live_walrus.py -q -s
```

Optional environment variables:

```bash
export WALRUS_PUBLISHER_URL="https://publisher.walrus-testnet.walrus.space"
export WALRUS_AGGREGATOR_URL="https://aggregator.walrus-testnet.walrus.space"
export WALRUS_EPOCHS=1
export WALRUS_DELETABLE=true
```

Live HTTP delete coverage is deliberately separate because public Testnet delete
is owner-signed through Sui/Walrus, not a generic publisher URL:

```bash
WALRUS_FSSPEC_LIVE=1 \
WALRUS_FSSPEC_LIVE_DELETE=1 \
WALRUS_DELETE_URL="https://delete.example.com/blob/{blobId}/object/{objectId}" \
python -m pytest tests/test_live_walrus.py -q -s
```

## Live Walrus CLI Test

The CLI test covers owner-signed `walrus store`, `walrus read`, and
`walrus delete`. It is skipped unless explicitly enabled.

Install the public Walrus config and CLIs:

```bash
curl --create-dirs https://docs.wal.app/setup/client_config.yaml \
  -o ~/.config/walrus/client_config.yaml

curl -sSfL https://raw.githubusercontent.com/Mystenlabs/suiup/main/install.sh | sh
suiup install sui
suiup install walrus
```

Some `suiup` versions install versioned binaries without setting them as the
default. If `sui` or `walrus` are not on `PATH`, locate the binaries and add
user-local symlinks:

```bash
find ~/.local/share/suiup/binaries -maxdepth 8 -type f -perm -111 -print
ln -sfn ~/.local/share/suiup/binaries/testnet/sui-v1.73.1 ~/.local/bin/sui
ln -sfn ~/.local/share/suiup/binaries/testnet/walrus-v1.50.0 ~/.local/bin/walrus
```

Initialize and fund a Sui Testnet wallet directly in your terminal. Do not paste
private keys or recovery phrases into issue trackers, pull requests, chat, or
logs:

```bash
sui client
sui client faucet
sui client balance
walrus get-wal --context testnet
walrus info --context testnet
```

If the CLI faucet prints a web URL, open it and request Testnet SUI for your
active address:

```bash
sui client active-address
```

Run the CLI test:

```bash
WALRUS_FSSPEC_LIVE_CLI=1 python -m pytest tests/test_walrus_cli_live.py -q -s
```

The test skips cleanly when the live flag, `walrus` CLI, Walrus config, or Sui
wallet config is missing.

## Manual Live fsspec End-to-End Check

This short script exercises the public fsspec surface against live Walrus
Testnet. It writes tiny one-epoch blobs, sends object ownership to your active
Sui address, and uses the CLI to clean them up.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import subprocess

import fsspec
import walrus_fsspec  # noqa: F401

publisher = "https://publisher.walrus-testnet.walrus.space"
aggregator = "https://aggregator.walrus-testnet.walrus.space"
address = subprocess.check_output(["sui", "client", "active-address"], text=True).strip()

with TemporaryDirectory() as tmp:
    index_path = Path(tmp) / "index.json"
    fs = fsspec.filesystem(
        "walrus",
        publisher_url=publisher,
        aggregator_url=aggregator,
        epochs=1,
        deletable=True,
        index_path=index_path,
        skip_instance_cache=True,
        timeout=180.0,
    )

    path = f"walrus://fsspec-e2e/{uuid4().hex}/hello.txt"
    entry = fs.pipe_file(
        path,
        b"hello live walrus\n",
        content_type="text/plain",
        send_object_to=address,
    )
    assert fs.exists(path)
    assert fs.cat_file(path) == b"hello live walrus\n"

    with fsspec.open(path, "rb", aggregator_url=aggregator, index_path=index_path) as handle:
        assert handle.read() == b"hello live walrus\n"

    subprocess.run(
        [
            "walrus",
            "delete",
            "--context",
            "testnet",
            "--object-ids",
            entry["object_id"],
            "--yes",
            "--no-status-check",
        ],
        check=True,
    )
```

## Test Coverage

The default suite is offline and uses `httpx.MockTransport`. It covers:

- package entry-point discovery through `fsspec.get_filesystem_class("walrus")`
- `fsspec.filesystem`, `fsspec.open`, and `fsspec.open_files`
- environment-variable configuration through fsspec storage construction
- logical-path write/read/list/info/delete flows backed by the local index
- direct blob-id read/info/exists/ukey flows through an aggregator URL
- local `put_file` and `get_file` transfers
- mapper-style access through `fs.get_mapper`
- copy flows through fsspec's public `copy` behavior
- HTTP range reads
- content type propagation
- bearer auth header configuration
- storage flags: `epochs`, `deletable`, `permanent`, `send_object_to`
- delete URL templates
- Walrus HTTP API discovery at `/v1/api`, including public Redoc HTML responses
- Walrus read-by-object-ID and read consistency query options
- create/exclusive mode conflict handling for existing logical paths
- Walrus response normalization, error extraction, and configuration failures

Run the offline checks:

```bash
python -m compileall src tests
python -m ruff check .
python -m pytest -q
```

Run packaging checks:

```bash
python -m build --wheel
python -m twine check dist/*
```

## Validation Record

The current implementation has been exercised with the following live Testnet
checks:

```text
python -m pytest -q
WALRUS_FSSPEC_LIVE=1 python -m pytest tests/test_live_walrus.py -q -s
WALRUS_FSSPEC_LIVE_CLI=1 python -m pytest tests/test_walrus_cli_live.py -q -s
```

Additional manual fsspec Testnet coverage verified:

- `pipe_file`, `exists`, `info`, `cat_file`, and range reads
- `fs.open(..., "wb")` and `fsspec.open(..., "rb")`
- `copy` with content-addressed blob semantics
- `put_file` and `get_file`
- mapper set/get/key listing
- `ls` over the local index
- direct blob-id reads
- read by object ID
- `open_files`
- exclusive create mode with expected `FileExistsError`
- owner-signed cleanup using `walrus delete --object-ids`

## Implementation Notes for fsspec Reviewers

- `WalrusFileSystem` subclasses `fsspec.asyn.AsyncFileSystem`.
- Sync methods are mirrored with `fsspec.asyn.mirror_sync_methods`.
- The implementation keeps HTTP calls synchronous through `httpx.Client` to keep
  dependencies and control flow simple.
- `info()` and `ls()` return protocol-less names, which matches fsspec mapper
  expectations.
- `ls()` is intentionally local-index based. It is not a remote global Walrus
  listing operation.
- Logical paths are mutable aliases in the local index. Blob IDs are immutable
  content addresses.
- `get_backend_status()` reports capability flags and configured endpoints.
- Public HTTP delete is optional and deployment-specific; owner-signed delete is
  validated through the Walrus CLI.

## Known Limitations

- The local metadata index is not a distributed catalog. Use an application-level
  index if multiple machines need to share logical names.
- Public Walrus Testnet data has no production availability or persistence
  guarantee.
- Public Testnet publisher/aggregator endpoints support store/read, but generic
  HTTP delete is not available at the publisher base URL.
- Wallet setup may print recovery material. Use disposable Testnet wallets for
  testing and never expose secrets in logs or support channels.
- `append` mode is accepted by fsspec's write path but creates a new blob from
  the buffer contents; Walrus blobs themselves are immutable.

## License

This project is distributed under the MIT license. See [LICENSE](LICENSE).
