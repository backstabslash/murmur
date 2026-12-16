import gzip
import json
import zlib

from .library import GROUPS
from .text import Passage

ANY = object()


class SyncError(Exception):
    pass


class Conflict(SyncError):
    """Another computer changed the reading between our list and our upload."""

    def __init__(self):
        super().__init__("Another computer kept changing the library. Try again in a moment.")


class Bucket:
    """murmur's folder in an S3 or S3-compatible bucket, as an AWS profile reaches it."""

    def __init__(self, bucket, folder="murmur", profile="", endpoint="", attempts=3):
        try:
            import boto3
            from botocore.config import Config
            from botocore.exceptions import BotoCoreError, ClientError
        except ImportError:
            raise SyncError("Cloud sync needs murmur installed with the sync extra, see the README.") from None
        self.errors = (BotoCoreError, ClientError)
        self.ClientError = ClientError
        # Backblaze B2 may refuse conditional uploads, so after the first refusal they go unconditionally
        self.conditional = True
        self.bucket = bucket
        self.folder = folder.strip("/") + "/" if folder.strip("/") else ""
        try:
            self.client = boto3.Session(profile_name=profile or None).client(
                "s3", endpoint_url=endpoint or None,
                config=Config(connect_timeout=5, read_timeout=15, retries={"total_max_attempts": attempts}))
        except self.errors as error:
            raise SyncError(str(error)) from None

    def _call(self, method, **kw):
        try:
            return getattr(self.client, method)(Bucket=self.bucket, **kw)
        except self.errors as error:
            raise SyncError(str(error)) from None

    def list(self):
        names, token = {}, {}
        while True:
            page = self._call("list_objects_v2", Prefix=self.folder, **token)
            names |= {item["Key"][len(self.folder):]: item["ETag"] for item in page.get("Contents", ())}
            if not page.get("IsTruncated"):
                return names
            token = {"ContinuationToken": page["NextContinuationToken"]}

    def get(self, name):
        try:
            return self.client.get_object(Bucket=self.bucket, Key=self.folder + name)["Body"].read()
        except self.errors as error:
            raise SyncError(str(error)) from None

    def put(self, name, data, current=ANY):
        """Upload only if the object still has the ETag current, or doesn't exist yet when current is None."""
        condition = {} if current is ANY else {"IfNoneMatch": "*"} if current is None else {"IfMatch": current}
        if condition and self.conditional:
            try:
                return self.client.put_object(Bucket=self.bucket, Key=self.folder + name, Body=data, **condition)["ETag"]
            except self.ClientError as error:
                response = error.response
                status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
                if status == 412 or response.get("Error", {}).get("Code") == "ConditionalRequestConflict":
                    raise Conflict() from None
                if status not in (400, 501):
                    raise SyncError(str(error)) from None
                self.conditional = False
            except self.errors as error:
                raise SyncError(str(error)) from None
        return self._call("put_object", Key=self.folder + name, Body=data)["ETag"]

    def delete(self, name):
        self._call("delete_object", Key=self.folder + name)


def _changed(group, a, b):
    return any(a.get(field) != b.get(field) for field in group)


def merge(base, local, remote):
    """A change made on one computer since the last sync is kept. If both changed the same thing, the later wins."""
    if local is None:
        return remote
    later = remote if remote["updated"] > local["updated"] else local
    if base is None or base.get("deleted") or local.get("deleted") or remote.get("deleted"):
        if base is not None:
            if local.get("deleted") == base.get("deleted") and not any(_changed(g, local, base) for g in GROUPS):
                return remote
            if remote.get("deleted") == base.get("deleted") and not any(_changed(g, remote, base) for g in GROUPS):
                return local
        return later
    merged = {"updated": later["updated"]}
    for group in GROUPS:
        mine, theirs = _changed(group, local, base), _changed(group, remote, base)
        side = later if mine and theirs else local if mine else remote
        merged |= {field: side.get(field) for field in group}
    return merged


def _load(bucket, name, gzipped=False):
    try:
        data = bucket.get(name)
        value = json.loads(gzip.decompress(data) if gzipped else data)
    except (ValueError, OSError, EOFError, zlib.error) as error:
        raise SyncError(f"{name} in the bucket is damaged ({error}). Delete it there to sync again.") from None
    if not isinstance(value, dict):
        raise SyncError(f"{name} in the bucket is damaged. Delete it there to sync again.")
    return value


def _state(bucket, key):
    state = _load(bucket, f"readings/{key}/state.json")
    if not isinstance(state.get("updated"), (int, float)):
        raise SyncError(f"readings/{key}/state.json in the bucket is damaged. Delete it there to sync again.")
    return state


def _passage(bucket, key):
    body = _load(bucket, f"readings/{key}/body.json.gz", gzipped=True)
    try:
        passage = Passage(body["text"], tuple(map(tuple, body["styles"])), body["source"], body["is_pdf"])
    except (KeyError, TypeError):
        return None
    return passage if passage.key == key else None


def run(library, bucket, tries=3):
    """Two-way sync of saved readings, merging both sides' changes since the last sync."""
    for _ in range(tries - 1):
        try:
            return _run(library, bucket)
        except Conflict:
            pass
    return _run(library, bucket)


def _run(library, bucket):
    remote = bucket.list()
    states, bodies = {}, set()
    for name, etag in remote.items():
        parts = name.split("/")
        if len(parts) == 3 and parts[0] == "readings":
            if parts[2] == "state.json":
                states[parts[1]] = etag
            elif parts[2] == "body.json.gz":
                bodies.add(parts[1])

    seen = library.seen()
    for key, etag in states.items():
        known, base = seen.get(key, (None, None))
        if known != etag:
            remote = _state(bucket, key)
            local = library.state(key)
            merged = merge(base, local, remote)
            if merged != remote:
                # stamped past the bucket's copy so it uploads, and so a retry treats only our own edits as ours
                merged = merged | {"updated": max(merged["updated"], remote["updated"] + 0.001)}
            if merged != local:
                passage = None
                if not merged.get("deleted") and not library.has(key):
                    if key not in bodies or not (passage := _passage(bucket, key)):
                        continue
                library.merge(key, merged, passage)
            library.mark(key, etag, remote)
            base = remote
        if base is None:
            continue
        # finish what an interrupted upload left: a removed reading's text, or a saved one's missing text
        if base.get("deleted") and key in bodies:
            bucket.delete(f"readings/{key}/body.json.gz")
            bodies.discard(key)
        elif not base.get("deleted") and key not in bodies and (body := library.body(key)) is not None:
            bucket.put(f"readings/{key}/body.json.gz", gzip.compress(json.dumps(body).encode()))
            bodies.add(key)

    library.forget([key for key, (etag, _) in seen.items() if etag is not None and key not in states])
    for state in library.outgoing():
        key = state.pop("id")
        if state.get("deleted") and key not in states:
            library.mark(key, None, state)
        else:
            _upload(library, bucket, key, state, states.get(key), key in bodies)


def push(library, bucket):
    """Upload local changes without pulling, stopping at the first reading another computer changed."""
    seen = library.seen()
    try:
        for state in library.outgoing():
            key = state.pop("id")
            etag = seen.get(key, (None, None))[0]
            if etag is not None or not state.get("deleted"):
                _upload(library, bucket, key, state, etag, etag is not None)
    except Conflict:
        pass


def _upload(library, bucket, key, state, etag, has_body):
    if not state.get("deleted") and not has_body:
        # removed here while this sync was running
        if (body := library.body(key)) is None:
            return
        bucket.put(f"readings/{key}/body.json.gz", gzip.compress(json.dumps(body).encode()))
    etag = bucket.put(f"readings/{key}/state.json", json.dumps(state).encode(), current=etag)
    if state.get("deleted") and has_body:
        bucket.delete(f"readings/{key}/body.json.gz")
    library.mark(key, etag, state)
