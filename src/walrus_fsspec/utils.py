"""Small fsspec helper functions used by the Walrus backend."""

from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping, Optional, Union


def protocol_list(protocols: Union[str, Iterable[str]]) -> list[str]:
    if isinstance(protocols, str):
        return [protocols]
    return [protocol for protocol in protocols if protocol]


def strip_protocol(path: Any, protocols: Union[str, Iterable[str]]) -> Any:
    if isinstance(path, (list, tuple)):
        return type(path)(strip_protocol(item, protocols) for item in path)
    if not isinstance(path, str):
        return path

    for protocol in protocol_list(protocols):
        prefix = f"{protocol}://"
        if path.startswith(prefix):
            return path[len(prefix) :]
    return path


def ensure_protocol(
    path: str,
    protocol: str,
    known_protocols: Optional[Union[str, Iterable[str]]] = None,
) -> str:
    protocols = protocol_list(known_protocols or protocol)
    if any(path.startswith(f"{candidate}://") for candidate in protocols):
        return path
    return f"{protocol}://{path.lstrip('/')}"


def normalize_protocol_path(
    path: Any,
    protocol: str,
    known_protocols: Optional[Union[str, Iterable[str]]] = None,
) -> Any:
    if isinstance(path, (list, tuple)):
        return type(path)(normalize_protocol_path(item, protocol, known_protocols) for item in path)
    if not isinstance(path, str):
        return path
    stripped = strip_protocol(path, known_protocols or protocol).lstrip("/")
    return f"{protocol}://{stripped}" if stripped else f"{protocol}://"


def normalize_metadata(*metadata: Optional[Mapping[str, Any]], include_none: bool = False, **overrides: Any) -> Dict[str, Any]:
    merged: Dict[str, Any] = {}
    for payload in metadata:
        if not payload:
            continue
        for key, value in payload.items():
            if value is None and not include_none:
                continue
            merged[str(key)] = value
    for key, value in overrides.items():
        if value is None and not include_none:
            continue
        merged[str(key)] = value
    return merged


def standard_file_info(
    name: str,
    *,
    protocol: Optional[str] = None,
    size: Any = 0,
    type: str = "file",
    metadata: Optional[Mapping[str, Any]] = None,
    **extra: Any,
) -> Dict[str, Any]:
    display_name = ensure_protocol(name, protocol) if protocol else name
    info = normalize_metadata(metadata, extra)
    info["name"] = display_name
    info["type"] = type
    if size is not None:
        try:
            info["size"] = int(size)
        except (TypeError, ValueError):
            info["size"] = size
    else:
        info["size"] = None
    return info


def backend_capabilities(
    backend: str,
    *,
    protocol: Optional[str] = None,
    readable: bool = True,
    writable: bool = True,
    delete: bool = False,
    list: bool = True,
    local_index: bool = False,
    content_addressed: bool = True,
    mutable_paths: bool = False,
    **extra: Any,
) -> Dict[str, Any]:
    report = normalize_metadata(extra)
    report.update(
        {
            "backend": backend,
            "protocol": protocol or backend,
            "readable": bool(readable),
            "writable": bool(writable),
            "delete": bool(delete),
            "list": bool(list),
            "local_index": bool(local_index),
            "content_addressed": bool(content_addressed),
            "mutable_paths": bool(mutable_paths),
        }
    )
    return report
