# walrus-fsspec

`walrus-fsspec` provides a small [fsspec](https://filesystem-spec.readthedocs.io/)
backend for Walrus blob storage. It exposes Walrus blobs through the
`walrus://` protocol and supports:

- direct blob-id reads through a configured Walrus aggregator
- logical path reads and writes backed by a local JSON metadata index
- `fsspec.open`, `fsspec.filesystem`, `cat_file`, `pipe_file`, `put_file`,
  `get_file`, `info`, `exists`, `ls`, `rm`, and `ukey`
- mocked HTTP tests that do not require live Walrus infrastructure

The project is MIT licensed.

## Install

```bash
pip install walrus-fsspec
```

For local development:

```bash
pip install -e .[dev]
python -m pytest
```

To run the live Walrus smoke test against real network endpoints:

```bash
WALRUS_FSSPEC_LIVE=1 python -m pytest tests/test_live_walrus.py
```

By default the live test uses the public Walrus testnet publisher and aggregator
endpoints. Override them with `WALRUS_PUBLISHER_URL` and
`WALRUS_AGGREGATOR_URL`. The live test writes a small unique blob and reads it
back through both the logical fsspec path and the direct blob-id path.

Live delete coverage is opt-in because public publishers may not expose a delete
route at the same base URL as writes. To include it, set a known-good delete
endpoint and enable the delete flag:

```bash
WALRUS_FSSPEC_LIVE=1 \
WALRUS_FSSPEC_LIVE_DELETE=1 \
WALRUS_DELETE_URL="https://delete.example.com/blob/{blobId}/object/{objectId}" \
python -m pytest tests/test_live_walrus.py
```

For the owner-signed Walrus CLI APIs, including real Testnet delete through
`walrus delete`, run the CLI integration test after configuring the Walrus and
Sui command-line tools with a funded Testnet wallet:

```bash
curl --create-dirs https://docs.wal.app/setup/client_config.yaml \
  -o ~/.config/walrus/client_config.yaml

curl -sSfL https://raw.githubusercontent.com/Mystenlabs/suiup/main/install.sh | sh
suiup install sui
suiup install walrus

# Initialize your Sui Testnet wallet directly in your terminal. Do not paste
# private keys or recovery phrases into chat.
sui client
walrus get-wal --context testnet

WALRUS_FSSPEC_LIVE_CLI=1 python -m pytest tests/test_walrus_cli_live.py
```

The CLI test stores a unique deletable blob with `walrus store`, reads it back
with `walrus read`, and deletes it with `walrus delete`. It skips cleanly when
the CLI, Walrus config, Sui wallet config, or explicit live flag are missing.

## fsspec Registration

The package registers the `walrus` protocol using the `fsspec.specs` entry point:

```toml
[project.entry-points."fsspec.specs"]
walrus = "walrus_fsspec:WalrusFileSystem"
```

It also registers on import for editable checkouts and direct source-tree tests:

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

Endpoint values may be base service URLs, URLs ending in `/v1/blobs`, or URL
templates containing `{blobId}` or `{blob_id}`. Delete URL templates may also
contain `{objectId}`, `{object_id}`, `{recordId}`, or `{record_id}`.

## Usage

```python
import fsspec
import walrus_fsspec  # noqa: F401; useful in source checkouts

fs = fsspec.filesystem(
    "walrus",
    publisher_url="https://publisher.example.com",
    aggregator_url="https://aggregator.example.com",
)

fs.pipe_file("walrus://datasets/example.txt", b"hello walrus")

with fsspec.open(
    "walrus://datasets/example.txt",
    "rb",
    aggregator_url="https://aggregator.example.com",
) as handle:
    data = handle.read()
```

When a logical path is written, the returned Walrus metadata is stored in a local
JSON index. By default the index lives at
`~/.cache/walrus_fsspec/index.json`; pass `index_path=` to isolate tests or
applications.

Direct blob-id reads do not need the local index:

```python
with fsspec.open(
    "walrus://0xabc123...",
    "rb",
    aggregator_url="https://aggregator.example.com",
) as handle:
    blob = handle.read()
```

## fsspec Implementation Notes

This backend follows the fsspec backend guidance:

- `WalrusFileSystem` subclasses `fsspec.asyn.AsyncFileSystem` and mirrors sync
  methods with `mirror_sync_methods`.
- `ls(..., detail=True)` and `info()` return dictionaries with the standard
  `name`, `size`, and `type` keys plus Walrus metadata.
- backend-specific constructor options pass through `fsspec.filesystem()` and
  `fsspec.open()` as storage options.
- async support is implementation-internal for fsspec compatibility; HTTP calls
  are synchronous via `httpx.Client` for a minimal dependency surface.

## Test Coverage

The test suite uses `httpx.MockTransport` so it can exercise end-to-end fsspec
behavior without live Walrus infrastructure. It covers:

- package entry-point discovery through `fsspec.get_filesystem_class("walrus")`
- `fsspec.filesystem`, `fsspec.open`, and `fsspec.open_files`
- environment-variable configuration through fsspec storage construction
- logical-path write/read/list/info/delete flows backed by the local index
- direct blob-id read/info/exists/ukey flows through an aggregator URL
- local `put_file` / `get_file` transfers
- mapper-style access through `fs.get_mapper`
- copy flows through fsspec's default `copy`/`cp` behavior
- HTTP range reads, content type propagation, bearer auth, storage flags, and
  delete URL templates
- Walrus HTTP API discovery at `/v1/api`, including public Redoc HTML responses
- Walrus read-by-object-ID and read consistency query options
- Walrus `send_object_to` publisher option
- create/exclusive mode conflict handling for existing logical paths
- Walrus response normalization, error extraction, and configuration failures
- an opt-in live network smoke test gated by `WALRUS_FSSPEC_LIVE=1`
- an opt-in Walrus CLI store/read/delete test gated by
  `WALRUS_FSSPEC_LIVE_CLI=1`
