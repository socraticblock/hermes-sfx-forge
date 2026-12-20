"""Loopback-only HTTP interface for the local request desk."""

from __future__ import annotations

from collections import OrderedDict
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.resources import files
import json
import re
import secrets

from .core import RequestRejected
from .paths import PathRejected, validate_name, workspace_root
from .request_workflow import describe_catalog, handle_request
from .studio_bundle import bundle_bytes
from .studio_space import room_impulse

_LOOPBACK = "127.0.0.1"
_MAX_BODY = 4096
_MAX_PREVIEW_PACKS = 4
_MAX_PREVIEW_BYTES = 180 * 1024  # Over 2 seconds of 44.1 kHz mono int16 WAV.
_AUDIO_PATH = re.compile(r"/audio/([0-9a-f]{32})/([a-z0-9][a-z0-9_-]{0,39})\.wav")
_BUNDLE_PATH = re.compile(r"/bundle/([0-9a-f]{32})(?:/(stone-corridor|vaulted-chamber))?\.zip")
_SPACE_PATH = re.compile(r"/space/(stone-corridor|vaulted-chamber)\.wav")
_BYTE_RANGE = re.compile(r"bytes=([0-9]{0,10})-([0-9]{0,10})")
_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")


# Fixed, unmodified CC0 recordings and effects; see SOUND_SOURCES.md.
# Keys are trusted local resource stems, not user-provided filenames.
_KENNEY_CLICKS = {
    "click-001": ("ea67c9d78750e5a356bf53ef8c2063b52cc3ccdae6ae8afeec87f97f79ae692d", 0.1146),
    "click-002": ("3ebdb096e13b11d2ff1383e035847acb6a70e159edfb06bc94d59cbe40b1b713", 0.0116),
    "click-003": ("b035afe3fe08b0fd3517c612bdfd362799bffe762d2cbf8f09e6a50322067358", 0.0189),
}
_DOORS = {
    "door-open": ("864dd8c1b216639d334847ceabcd16264e1a6ecacf6cc2353a14d458878eda56", 3.160875,
                  "Door creak (opening)", "creaking-door-2-s3205.html"),
    "door-close": ("fa56af8d79f381cff34312e9ef8617384478c258dd7937c5cef6fd67a87049b8", 2.4579375,
                   "Door creak (closing)", "creaking-door-8-s3211.html"),
}
_SOURCE_PATHS = {f"/source-previews/{key}.wav": key for key in (*_KENNEY_CLICKS, *_DOORS)}


def _source_metadata(key):
    if key in _DOORS:
        digest, seconds, label, page = _DOORS[key]
        return digest, seconds, label, "Joseph Sardin & Axeline T.", "https://bigsoundbank.com/" + page
    digest, seconds = _KENNEY_CLICKS[key]
    return digest, seconds, key.replace("-", " ").capitalize(), "Kenney", "https://kenney.nl/assets/interface-sounds"


def _source_preview(key):
    digest, *_ = _source_metadata(key)
    data = files("sfx_forge").joinpath("source_previews", key.replace("-", "_") + ".wav").read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Packaged preview does not match the indexed source.")
    return data


def _source_shortlist():
    items = []
    for url, key in _SOURCE_PATHS.items():
        try:
            _source_preview(key)
        except (OSError, ValueError):
            continue  # A missing or altered resource is never advertised as playable.
        _, seconds, label, creator, source_url = _source_metadata(key)
        items.append({"id": key, "label": label, "source_url": source_url,
                      "creator": creator, "license": "CC0-1.0",
                      "seconds": seconds, "audio_url": url})
    return {"items": items}


def _desk_html():
    return files("sfx_forge").joinpath("request_desk.html").read_text(encoding="utf-8")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _parse_range(value, size):
    """Return an inclusive byte interval, or None for invalid/unsupported input."""
    match = _BYTE_RANGE.fullmatch(value)
    if not match:
        return None
    start, end = match.groups()
    if not start:
        length = int(end) if end else 0
        return (max(0, size - length), size - 1) if length else None
    first = int(start)
    last = min(size - 1, int(end)) if end else size - 1
    return (first, last) if first <= last else None


class _StudioServer(HTTPServer):
    def get_request(self):
        client, address = super().get_request()
        client.settimeout(5)
        return client, address

    def remember_previews(self, result):
        prepared = result.pop("_prepared")
        takes = result["manifest"]["takes"]
        if not isinstance(takes, list) or not 1 <= len(takes) <= 6:
            raise RequestRejected("invalid preview set")
        opaque = secrets.token_hex(16)
        preview = {}
        for take in takes:
            ident = validate_name(take["id"])
            filename = f"{ident}.wav"
            digest = take["sha256"]
            if (take["file"] != filename or ident in preview or not isinstance(digest, str)
                    or not _HEX_SHA256.fullmatch(digest)):
                raise RequestRejected("invalid preview take")
            data = prepared[2][filename]
            if (not data or len(data) > _MAX_PREVIEW_BYTES
                    or hashlib.sha256(data).hexdigest() != digest):
                raise RequestRejected("preview bytes did not verify")
            preview[ident] = data
        # Fingerprint the verified recipe and manifest before adding ephemeral URLs.
        result["preview_fingerprint"] = hashlib.sha256(
            prepared[0] + json.dumps(prepared[1], sort_keys=True, ensure_ascii=True).encode("ascii")
        ).hexdigest()
        result["manifest"] = {**result["manifest"], "takes": [dict(take) for take in takes]}
        for take in result["manifest"]["takes"]:
            take["preview_url"] = f"/audio/{opaque}/{take['id']}.wav"
        result["bundle_url"] = f"/bundle/{opaque}.zip"
        self.previews[opaque] = (preview, prepared, validate_name(result["selected"]["id"]))
        while len(self.previews) > _MAX_PREVIEW_PACKS:
            self.previews.popitem(last=False)


class _StudioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *_):
        # No request paths, tokens or descriptions in the terminal output.
        pass

    def _exact(self, header, expected):
        return self.headers.get_all(header, []) == [expected]

    def _send(self, status, body, content_type, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "connect-src 'self'; media-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        for key, value in extra:
            self.send_header(key, value)
        try:
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (ConnectionError, TimeoutError):
            # Browsers often cancel a media probe after selecting another take.
            pass

    def _json(self, status, result):
        self._send(status, json.dumps(result, allow_nan=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _error(self, status, message):
        self._json(status, {"error": message})

    def send_error(self, code, message=None, explain=None):
        # For malformed requests/unsupported methods, keep the same response policy,
        # and do not reflect the request line in a stock HTML error.
        self._error(code, "Unsupported or malformed HTTP request.")

    def _valid_host(self):
        if not self._exact("Host", self.server.host_header):
            self._error(403, "Invalid loopback Host.")
            return False
        return True

    def do_GET(self):
        if not self._valid_host():
            return
        if self.path == "/":
            self._send(200, self.server.html, "text/html; charset=utf-8")
            return
        if self.path == "/api/source-shortlist":
            if not self._exact("X-Studio-Token", self.server.token):
                self._error(403, "Open the local Studio page to browse sources.")
                return
            self._json(200, _source_shortlist())
            return
        key = _SOURCE_PATHS.get(self.path)
        if key is not None:
            try:
                data = _source_preview(key)
            except (OSError, ValueError):
                self._error(404, "Verified source preview is unavailable.")
                return
            self._send_wav(data)
            return
        if self.path == "/api/catalog":
            if not self._exact("X-Studio-Token", self.server.token):
                self._error(403, "Open the local Studio page to read its catalog.")
                return
            try:
                catalog = describe_catalog(self.server.library, self.server.root)
            except (OSError, ValueError):
                self._error(404, "No readable local request catalog. Check the Studio setup.")
                return
            self._json(200, catalog)
            return
        response = _SPACE_PATH.fullmatch(self.path)
        if response:
            self._send(200, room_impulse(response[1]), "audio/wav")
            return
        bundle = _BUNDLE_PATH.fullmatch(self.path)
        if bundle:
            pack = self.server.previews.get(bundle[1])
            if pack is None:
                self._error(404, "Preview expired. Run the request again.")
                return
            _, prepared, event = pack
            room = bundle[2]
            try:
                zipped = bundle_bytes(prepared, space=room or "dry")
            except RequestRejected:
                self._error(422, "The saved sound could not be packed with that space.")
                return
            if room:
                event = f"{event}-{room}"
            self._send(200, zipped, "application/zip",
                       [("Content-Disposition", f'attachment; filename="{event}.zip"')])
            return
        match = _AUDIO_PATH.fullmatch(self.path)
        if not match:
            self._error(404, "Not found.")
            return
        opaque, ident = match.groups()
        pack = self.server.previews.get(opaque)
        data = pack[0].get(ident) if pack else None
        if data is None:
            self._error(404, "Preview is not available in this session.")
            return
        self._send_wav(data)

    def _send_wav(self, data):
        ranges = self.headers.get_all("Range", [])
        headers = [("Accept-Ranges", "bytes")]
        if not ranges:
            self._send(200, data, "audio/wav", headers)
            return
        interval = _parse_range(ranges[0], len(data)) if len(ranges) == 1 else None
        if interval is None:
            self._send(416, b"", "audio/wav", headers + [("Content-Range", f"bytes */{len(data)}")])
            return
        start, end = interval
        self._send(206, data[start:end + 1], "audio/wav",
                   headers + [("Content-Range", f"bytes {start}-{end}/{len(data)}")])

    do_HEAD = do_GET

    def do_POST(self):
        if not self._valid_host():
            return
        if self.path != "/api/request":
            self._error(404, "Not found.")
            return
        tokens = self.headers.get_all("X-Studio-Token", [])
        if (not self._exact("Origin", self.server.origin) or len(tokens) != 1
                or not re.fullmatch(r"[0-9a-f]{64}", tokens[0])
                or not secrets.compare_digest(tokens[0], self.server.token)):
            self._error(403, "Open the local studio page and try again.")
            return
        if self.headers.get_all("Transfer-Encoding", []):
            self._error(400, "Use a fixed-length JSON body.")
            return
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]):
            self._error(400, "A valid Content-Length is required.")
            return
        length = int(lengths[0]) if len(lengths[0]) <= 4 else _MAX_BODY + 1
        if length > _MAX_BODY:
            self._error(413, "Request body exceeds 4 KiB.")
            return
        types = self.headers.get_all("Content-Type", [])
        if len(types) != 1 or types[0].split(";", 1)[0].strip().lower() != "application/json":
            self._error(415, "Use application/json.")
            return
        try:
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError("truncated request")
            payload = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
        except (ValueError, RecursionError):
            self._error(400, "Invalid JSON body.")
            return
        if (not isinstance(payload, dict) or set(payload) != {"description", "render"}
                or not isinstance(payload["description"], str) or type(payload["render"]) is not bool):
            self._error(400, "Provide a description string and a render boolean only.")
            return
        try:
            result = handle_request(payload["description"], library=self.server.library,
                                    root=self.server.root, audition=payload["render"])
        except (PathRejected, RequestRejected, OSError):
            self._error(422, "The configured library or output could not be read or rendered.")
            return
        if result["status"] == "rendered":
            try:
                self.server.remember_previews(result)
            except (PathRejected, RequestRejected, OSError, KeyError, TypeError):
                self._error(500, "Rendered preview bytes could not be verified.")
                return
        self._json(200, result)


def _make_server(*, root=None, library, port=0):
    library = validate_name(library)
    root = workspace_root(root)
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("port must be an integer in 0–65535")
    token = secrets.token_hex(32)
    html = _desk_html().replace("__STUDIO_TOKEN__", token).encode("utf-8")
    server = _StudioServer((_LOOPBACK, port), _StudioHandler)
    server.token = token
    server.host_header = f"{_LOOPBACK}:{server.server_port}"
    server.origin = f"http://{server.host_header}"
    server.html = html
    server.root = root
    server.library = library
    server.previews = OrderedDict()
    return server


def serve_studio(*, root=None, library, port=0):
    """Serve the local desk until interrupted; never bind to a public interface."""
    with _make_server(root=root, library=library, port=port) as server:
        print(f"{server.origin}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
