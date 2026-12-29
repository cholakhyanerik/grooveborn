"""Sends a version's MSIX to the Microsoft Store as a new submission and commits it for certification.

`.github/workflows/store.yml` runs it with the Ubuntu runner's own Python (`/usr/bin/python3 -I -S`): the standard library
only, nothing installed, and code that runs on Python 3.10.

    submit.py --gate                  is this tag's version for the Store? (job `gate`)
    submit.py --package <file.msix>   send it (job `submit`)

There is no password anywhere. GitHub signs a token for the job (OIDC, environment `store-submit`, which only `v*` tags may
use), and Entra ID, which trusts exactly that environment of this repository, exchanges it for a token of the app that
Partner Center knows as a developer. The two ids are secrets of the environment only because the tenant names the owner's
mailbox. The log is public: no token, no upload address (whoever has it may write), no id and no mail address is printed.

A version the Store has already is skipped, so a run may be started again. A submission that this run made and couldn't
finish is deleted. One that somebody began in Partner Center is never touched: the run stops.
"""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
LISTING = HERE / "listing.md"
SCREENSHOTS = HERE / "screenshots"
LANGUAGES = ("en-us", "ru-ru", "hy-am")  # the package's resource languages (AppxManifest.xml)

APP_ID = "9PN2BQL0TGLS"  # the Store ID, public in the address of the Store page
API = f"https://manage.devcenter.microsoft.com/v1.0/my/applications/{APP_ID}"
API_SCOPE = "https://manage.devcenter.microsoft.com/.default"
TOKEN_URL = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
OIDC_AUDIENCE = "api://AzureADTokenExchange"  # what Entra ID expects in GitHub's token
JWT_BEARER = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
USER_AGENT = "grooveborn-store-submit"

GUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
_PART = r"(0|[1-9][0-9]{0,4})"
VERSION = re.compile(rf"{_PART}\.{_PART}\.{_PART}")
PACKAGE = re.compile(rf"Grooveborn-({VERSION.pattern})\.0-x64\.msix")
SUBMISSION_ID = re.compile(r"[0-9A-Za-z-]{1,64}")
PRIVATE = re.compile(
    r"[0-9a-fA-F]{8}-?(?:[0-9a-fA-F]{4}-?){3}[0-9a-fA-F]{12}"  # an id, with or without dashes
    r"|[\w.-]+\.onmicrosoft\.com|[\w.+-]+(?:@|%40|\\u0040)[\w-]+(?:\.[\w-]+)+"  # a tenant's domain, a mail address
    r"|\bsig=[^&\s\"'<]+|\beyJ[\w-]+\.[\w.-]+",  # the signature of an upload address, a token
    re.IGNORECASE)

LABELS = ("name", "short", "description", "features", "keywords", "news")  # the bold labels of a language, in order
MAX_FEATURES, MAX_KEYWORDS = 20, 7
TEXTS = {"short": ("shortDescription", 1000), "description": ("description", 10_000), "news": ("releaseNotes", 1500)}
LISTS = {"features": ("features", MAX_FEATURES, 200), "keywords": ("keywords", MAX_KEYWORDS, 40)}  # the API's names
UNSEEN = ("Cc", "Cf", "Co", "Cs", "Zl", "Zp")  # characters that nobody would see in a text
PNG = b"\x89PNG\r\n\x1a\n"
DEAD = ("PendingCommit", "Canceled")  # a submission in these never reaches users, nor one whose status ends in "Failed"

BLOCK = 4 << 20  # bytes: every version of Azure's storage takes blocks of this size, but not one piece of 470 MB
TRIES = 4  # for a block of the upload
HTTP_TIMEOUT_S, BLOCK_TIMEOUT_S = 30, 120
CHANGE_TIMEOUT_S = 120  # to make, fill in and commit a submission: one that was made unnoticed blocks the next run
STATUS_EVERY_S, STATUS_FOR_S = 15, 600  # certification takes hours; this only waits until the package is taken in
MAX_ANSWER_BYTES = 4_000_000
SHOWN_MAX = 400  # characters of somebody else's words in the log


class SubmitError(Exception):
    """Something the log says in one line; the run fails."""


class FailedStatus(SubmitError):
    """The Store refused the submission: it is dead, and only blocks the next one."""


class ApiError(SubmitError):
    def __init__(self, method: str, url: str, status: int, body: str) -> None:
        super().__init__(f"{method} {shown(urllib.parse.urlsplit(url).path)}: HTTP {status} {shown(body)}")
        self.status, self.body = status, body


def shown(text: object) -> str:
    """Somebody else's words as one short line that can't be a command to GitHub (`::`), without ids and addresses."""
    line = " ".join("".join(c if c.isprintable() else " " for c in str(text)).split()).replace("::", ": :")
    line = PRIVATE.sub("[hidden]", line)
    return line if len(line) <= SHOWN_MAX else line[:SHOWN_MAX - 1] + "…"


# ---- what to send ----------------------------------------------------------------------------------------------------
def paragraphs(text: str) -> str:
    """The text without the line breaks that only keep listing.md narrow: blank lines and bullets start new lines."""
    out: list[str] = []
    for line in (raw.strip() for raw in text.strip().splitlines()):
        if out and line and out[-1] and not line.startswith("•"):
            out[-1] += " " + line
        else:
            out.append(line)
    return "\n".join(out)


def _sections(markdown: str) -> dict[str, tuple[list[str], list[str]]]:
    """Language code -> the bold labels of its section, and the texts after them."""
    found = {}
    for section in re.split(r"^## ", markdown, flags=re.MULTILINE)[1:]:
        head, _, body = section.partition("\n")
        code = re.search(r"\((\w+-\w+)\)\s*$", head)
        if code is None:
            continue
        parts = re.split(r"^\*\*(.+?)\*\*", body.replace("\n---", ""), flags=re.MULTILINE)[1:]
        labels, texts = parts[::2], [text.strip() for text in parts[1::2]]
        if len(labels) != len(LABELS):
            raise ValueError(f"{head}: {len(labels)} labels instead of {len(LABELS)}")
        found[code[1]] = (labels, texts)
    return found


def read_listing(markdown: str) -> dict[str, dict[str, str]]:
    """Language code -> the texts of its section, by `LABELS`."""
    return {code: dict(zip(LABELS, texts)) for code, (_labels, texts) in _sections(markdown).items()}


def news_version(markdown: str) -> str:
    """The version that "What's new in X.Y.Z" speaks of: the same in every language."""
    versions = {code: VERSION.search(labels[-1]) for code, (labels, _texts) in _sections(markdown).items()}
    found = {match[0] if match else "none" for match in versions.values()}
    if len(found) != 1 or None in versions.values():
        raise SubmitError(f"\"What's new\" names different versions: {', '.join(sorted(found))}")
    return found.pop()


def texts_of(section: dict[str, str]) -> dict[str, str | list[str]]:
    """A language's texts by their names in the Store's API. Nothing in the Store is ever blanked or cut: a text that is
    empty or too long stops the run."""
    out: dict[str, str | list[str]] = {}
    for label, (name, most) in TEXTS.items():
        text = paragraphs(section[label])
        if not 0 < len(text) <= most:
            raise SubmitError(f"listing.md: '{label}' must have 1 to {most} characters")
        out[name] = text
    items = {"features": section["features"].splitlines(), "keywords": section["keywords"].split(",")}
    for label, (name, most, longest) in LISTS.items():
        values = [item.strip() for item in items[label] if item.strip()]
        if not 0 < len(values) <= most or any(len(value) > longest for value in values):
            raise SubmitError(f"listing.md: '{label}' must have 1 to {most} items of at most {longest} characters")
        out[name] = values
    if any(c != "\n" and unicodedata.category(c) in UNSEEN for text in out.values() for c in "".join(text)):
        raise SubmitError("listing.md holds a character that nobody would see")
    return out


def pictures_of(language: str, folder: Path = SCREENSHOTS) -> list[Path]:
    pictures = sorted((folder / language.split("-")[0]).glob("*.png"))
    for path in pictures:  # they go out as they are: never a link, which could name any file of the computer
        if path.is_symlink() or path.read_bytes()[:len(PNG)] != PNG:
            raise SubmitError(f"{path.name} is a link or no picture")
    if not pictures:
        raise SubmitError(f"no screenshots for {language}")
    return pictures


Contents = dict[str, tuple[dict[str, str | list[str]], list[Path]]]  # language -> its texts by the API's names, its pictures


def whole_listing() -> Contents:
    """Language -> its texts and pictures; every language of the package, or the run stops."""
    sections = read_listing(LISTING.read_text(encoding="utf-8"))
    if set(sections) != set(LANGUAGES):
        raise SubmitError(f"listing.md has {', '.join(sorted(sections))}, the package {', '.join(sorted(LANGUAGES))}")
    return {code: (texts_of(sections[code]), pictures_of(code)) for code in LANGUAGES}


def numbers(version: str) -> tuple[int, int, int]:
    match = VERSION.fullmatch(version)
    if not match:
        raise SubmitError(f"not a version: {shown(version)}")
    return int(match[1]), int(match[2]), int(match[3])


# ---- HTTPS -----------------------------------------------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """None of these calls is ever redirected: urllib would take the token along to wherever it is sent."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # the answer then counts as an error


OPENER = urllib.request.build_opener(_NoRedirect)


def request(method: str, url: str, *, token: str | None = None, body: object = None, form: dict | None = None,
            data: bytes | None = None, headers: dict | None = None, timeout: float = HTTP_TIMEOUT_S) -> object:
    """One call; the answer's JSON, None when it is empty."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https":
        raise SubmitError(f"{method}: the address isn't HTTPS")
    head = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
    if token:
        head["Authorization"] = f"Bearer {token}"
    if body is not None:
        data, head["Content-Type"] = json.dumps(body).encode(), "application/json"
    elif form is not None:
        data, head["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, headers=head, method=method)
    try:
        with OPENER.open(req, timeout=timeout) as reply:
            raw = reply.read(MAX_ANSWER_BYTES + 1)
    except urllib.error.HTTPError as exc:
        try:
            said = exc.read(4000).decode("utf-8", "replace")
        except (OSError, ValueError, http.client.HTTPException):
            said = ""
        raise ApiError(method, url, exc.code, said) from exc
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise SubmitError(f"{method} {shown(parts.path)}: {error_words(exc)}") from exc
    if len(raw) > MAX_ANSWER_BYTES:
        raise SubmitError(f"{method} {shown(parts.path)}: the answer is too big")
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise SubmitError(f"{method} {shown(parts.path)}: the answer isn't JSON") from exc


def error_words(exc: BaseException) -> str:
    """The kind of error and the system's words for it. The exception's own text may repeat a token or the address."""
    reason = exc.reason if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, BaseException) else exc
    words = reason.strerror if isinstance(reason, OSError) else None
    return type(reason).__name__ + (f" ({shown(words)})" if isinstance(words, str) and words else "")


def field(answer: object, name: str) -> str | None:
    value = answer.get(name) if isinstance(answer, dict) else None
    return value if isinstance(value, str) and value else None


def github_token() -> str:
    """The job's OIDC token: GitHub signs that this is environment `store-submit` of this repository."""
    url, bearer = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"), os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not bearer:
        raise SubmitError("no OIDC token: the job needs `permissions: id-token: write`")
    answer = request("GET", f"{url}&audience={urllib.parse.quote(OIDC_AUDIENCE, safe='')}",
                     headers={"Authorization": f"bearer {bearer}"})
    if (value := field(answer, "value")) is None:
        raise SubmitError("GitHub gave no OIDC token")
    return value


def store_token(tenant: str, client: str, assertion: str) -> str:
    try:
        answer = request("POST", TOKEN_URL.format(tenant=tenant), form={
            "client_id": client, "scope": API_SCOPE, "grant_type": "client_credentials",
            "client_assertion_type": JWT_BEARER, "client_assertion": assertion})
    except ApiError as exc:  # Entra's own words may name the directory, which is the owner's: only their number is shown
        codes = ", ".join(dict.fromkeys(re.findall(r"AADSTS\d+", exc.body))) or "no code"
        raise SubmitError(f"Entra ID refused the sign-in: HTTP {exc.status}, {codes}") from None
    if (value := field(answer, "access_token")) is None:
        raise SubmitError("Entra ID gave no access token")
    return value


# ---- the submission --------------------------------------------------------------------------------------------------
def checked_id(answer: object) -> str:
    """A submission's id, fit for an address (never `../`)."""
    value = field(answer, "id")
    if value is None or not SUBMISSION_ID.fullmatch(value):
        raise SubmitError("the Store's answer has no submission id")
    return value


def packaged_versions(submission: object) -> set[tuple[int, int, int]]:
    """The versions of the packages that a submission offers, not of those it takes away."""
    packages = submission.get("applicationPackages") if isinstance(submission, dict) else None
    versions = set()
    for package in packages if isinstance(packages, list) else []:
        if isinstance(package, dict) and package.get("fileStatus") != "PendingDelete":
            match = (re.fullmatch(rf"({VERSION.pattern})\.[0-9]+", str(package.get("version")))
                     or PACKAGE.fullmatch(str(package.get("fileName"))))  # the Store may not have looked inside yet
            if match:
                versions.add(numbers(match[1]))
    return versions


def already_there(token: str, version: tuple[int, int, int]) -> str | None:
    """Why there is nothing to do, or None."""
    app = request("GET", API, token=token)
    if not isinstance(app, dict):
        raise SubmitError("the Store's answer about the app isn't an object")
    published, pending = app.get("lastPublishedApplicationSubmission"), app.get("pendingApplicationSubmission")
    if isinstance(published, dict):
        last = request("GET", f"{API}/submissions/{checked_id(published)}", token=token)
        newest = max(packaged_versions(last), default=None)
        if newest and newest >= version:
            return f"the Store already offers {'.'.join(map(str, newest))}"
    if isinstance(pending, dict):
        number = checked_id(pending)
        held = request("GET", f"{API}/submissions/{number}", token=token)
        status = field(held, "status") or ""
        if status.endswith("Failed") or status in DEAD:
            raise SubmitError(f"submission {number} has the status {shown(status)}: delete it in Partner Center, then "
                              "start this job again")
        newest = max(packaged_versions(held), default=None)
        if newest and newest >= version:
            return f"a submission on its way already holds {'.'.join(map(str, newest))}"
        raise SubmitError(f"submission {number} is still on its way: wait until the Store offers it (or delete it in Partner "
                          "Center), then start this job again")
    return None


def base_listing(submission: dict, language: str) -> dict:
    listings = submission.get("listings")
    for code, listing in listings.items() if isinstance(listings, dict) else ():
        if code.lower() == language and isinstance(listing, dict) and isinstance(listing.get("baseListing"), dict):
            return listing["baseListing"]
    raise SubmitError(f"the submission has no {language} listing: add the language in Partner Center first")


def _lines(text: object) -> object:
    """A text without the line ends and blanks that the Store may give back differently."""
    return [line.rstrip() for line in text.strip().splitlines()] if isinstance(text, str) else text


def same(theirs: object, ours: str | list[str]) -> bool:
    if isinstance(ours, str):
        return _lines(theirs) == _lines(ours)
    return isinstance(theirs, list) and [_lines(item) for item in theirs] == [_lines(item) for item in ours]


def prepare(submission: dict, package: Path, listing: Contents) -> dict[str, Path]:
    """Put this version's package, pictures and changed texts into the submission. Returns the files to send by name."""
    packages = submission.get("applicationPackages")
    if not isinstance(packages, list):
        raise SubmitError("the submission has no list of packages")
    for old in packages:
        old["fileStatus"] = "PendingDelete"
    packages.append({"fileName": package.name, "fileStatus": "PendingUpload"})
    files, changes = {package.name: package}, []
    for language, (texts, pictures) in listing.items():
        base = base_listing(submission, language)
        new = {name: ours for name, ours in texts.items() if not same(base.get(name), ours)}
        base.update(new)
        changes += [f"{language} ({', '.join(new)})"] if new else []
        images = base["images"] if isinstance(base.get("images"), list) else []
        for old in images:
            if old.get("imageType") == "Screenshot":  # the logos stay
                old["fileStatus"] = "PendingDelete"
        for path in pictures:
            name = f"{language}/{path.name}"
            images.append({"fileName": name, "fileStatus": "PendingUpload", "imageType": "Screenshot"})
            files[name] = path
        base["images"] = images
    print(f"New texts: {', '.join(changes) or 'none'}.", flush=True)
    return files


def upload(url: str, files: dict[str, Path], sleep: Callable[[float], None] = time.sleep) -> None:
    """Send the files as one zip to the address that came with the submission, in blocks."""
    url = url.replace("+", "%2B")  # a bare + in the signature would be read as a space
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / "submission.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as z:  # an MSIX and pictures are packed already
            for name, path in files.items():
                z.write(path, name)
        print(f"Sending {archive.stat().st_size / 1e6:.0f} MB…", flush=True)
        blocks = []
        with archive.open("rb") as f:
            while data := f.read(BLOCK):
                blocks.append(base64.b64encode(f"{len(blocks):08d}".encode()).decode())
                _put(f"{url}&comp=block&blockid={urllib.parse.quote(blocks[-1], safe='')}", data, sleep)
        order = "".join(f"<Latest>{block}</Latest>" for block in blocks)
        _put(f"{url}&comp=blocklist", f'<?xml version="1.0" encoding="utf-8"?><BlockList>{order}</BlockList>'.encode(), sleep)


def _put(url: str, data: bytes, sleep: Callable[[float], None]) -> None:
    """Send a piece of the upload, a few times if the connection or the storage fails."""
    for left in reversed(range(TRIES)):
        try:
            request("PUT", url, data=data, timeout=BLOCK_TIMEOUT_S, headers={"Content-Type": "application/octet-stream"})
            return
        except SubmitError as exc:
            refused = isinstance(exc, ApiError) and 400 <= exc.status < 500 and exc.status not in (408, 429)
            if refused or not left:
                raise
            sleep(5.0 * (TRIES - left))


def follow(token: str, number: str, sleep: Callable[[float], None], clock: Callable[[], float]) -> str:
    """Ask for the status until the Store has taken the package in, or the time is up. A question that fails is asked
    again: the submission is on its way whether we hear of it or not."""
    deadline, status = clock() + STATUS_FOR_S, "unknown"
    while True:
        try:
            answer = request("GET", f"{API}/submissions/{number}/status", token=token)
            status = field(answer, "status") or status
        except SubmitError as exc:
            answer = None
            print(f"The Store didn't tell the status: {exc}", flush=True)
        if status.endswith("Failed"):
            details = answer.get("statusDetails") if isinstance(answer, dict) else None
            errors = details.get("errors") if isinstance(details, dict) else None
            for error in errors if isinstance(errors, list) else []:
                print(f"::error::{shown(field(error, 'code'))}: {shown(field(error, 'details'))}")
            raise FailedStatus(f"the Store refused the submission: {shown(status)}")
        if status not in ("CommitStarted", "PendingCommit", "unknown") or clock() >= deadline:
            return shown(status)
        sleep(STATUS_EVERY_S)


def discard(token: str, number: str) -> None:
    """Delete a submission that this run made and couldn't finish: it would block the next one."""
    try:
        request("DELETE", f"{API}/submissions/{number}", token=token)
        print(f"Deleted the unfinished submission {number}.")
    except SubmitError as exc:
        print(f"::warning::The unfinished submission {number} couldn't be deleted: {exc}")


def submit(token: str, package: Path, listing: Contents, sleep: Callable[[float], None] = time.sleep,
           clock: Callable[[], float] = time.monotonic) -> str:
    submission = request("POST", f"{API}/submissions", token=token, timeout=CHANGE_TIMEOUT_S)  # a copy of the last one
    number = checked_id(submission)
    try:
        address = submission.pop("fileUploadUrl", None)
        if not isinstance(address, str):
            raise SubmitError("the submission has no address for its files")
        upload(address, prepare(submission, package, listing), sleep)
        request("PUT", f"{API}/submissions/{number}", token=token, body=submission, timeout=CHANGE_TIMEOUT_S)
        commit(token, number)
    except BaseException:
        discard(token, number)
        raise
    try:
        status = follow(token, number, sleep, clock)
        if status == "PendingCommit":
            raise FailedStatus("the Store never took the submission")
        return status
    except FailedStatus:  # only then: whatever else ends this run now, the submission is on its way
        discard(token, number)
        raise


def commit(token: str, number: str) -> None:
    try:
        request("POST", f"{API}/submissions/{number}/commit", token=token, timeout=CHANGE_TIMEOUT_S)
        print(f"Submission {number} is committed.", flush=True)
    except ApiError:
        raise
    except SubmitError as exc:  # no answer: the status will tell whether it arrived
        print(f"::warning::No answer to the commit of submission {number}: {exc}", flush=True)


# ---- the two jobs ----------------------------------------------------------------------------------------------------
def gate(tag: str) -> bool:
    """Is this tag's version for the Store? It is when "What's new in X.Y.Z" speaks of it: versions that only change
    documents or tools keep the text of the last one that reached users."""
    version, news = numbers(tag.removeprefix("v")), news_version(LISTING.read_text(encoding="utf-8"))
    if numbers(news) > version:
        raise SubmitError(f"\"What's new\" speaks of {news}, a later version than {shown(tag)}")
    if numbers(news) < version:
        print(f"::notice::\"What's new\" in store/listing.md speaks of {news}: {shown(tag)} doesn't go to the Store.")
        return False
    whole_listing()  # now, not after the build
    return True


def send(package: Path) -> None:
    tag, match = os.environ.get("GITHUB_REF_NAME", ""), PACKAGE.fullmatch(package.name)
    if not match or tag != f"v{match[1]}" or not package.is_file():
        raise SubmitError(f"{shown(package.name)} isn't the package of {shown(tag) or 'a tag'}")
    tenant, client = os.environ.get("ENTRA_TENANT_ID", ""), os.environ.get("ENTRA_CLIENT_ID", "")
    if not GUID.fullmatch(tenant) or not GUID.fullmatch(client):
        raise SubmitError("ENTRA_TENANT_ID and ENTRA_CLIENT_ID must be ids (secrets of environment store-submit)")
    listing = whole_listing()  # checked before anything is sent
    token = store_token(tenant, client, github_token())
    if reason := already_there(token, numbers(match[1])):
        print(f"::notice::Nothing to submit: {reason}.")
        return
    status = submit(token, package, listing)
    print(f"::notice::{package.name} is submitted to the Microsoft Store (status: {status}). Certification takes hours; "
          "then the Store updates the app on its users' computers by itself.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--gate", action="store_true", help="write store=true or store=false for the tag to GITHUB_OUTPUT")
    what.add_argument("--package", type=Path, help="the version's Grooveborn-X.Y.Z.0-x64.msix")
    args = parser.parse_args(argv)
    try:
        if args.gate:
            answer = "true" if gate(os.environ.get("GITHUB_REF_NAME", "")) else "false"
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write(f"store={answer}\n")
        else:
            send(args.package)
    except (SubmitError, ValueError) as exc:
        print(f"::error::{shown(exc)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
