"""Sending a version to the Microsoft Store: `store/submit.py` and `.github/workflows/store.yml`. GitHub, Entra ID, the Store
and its storage are stand-ins that write down every call; nothing here can reach the network."""

import ast
import base64
import copy
import importlib.util
import io
import re
import sys
import urllib.parse
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
STORE_YML = (ROOT / ".github" / "workflows" / "store.yml").read_text(encoding="utf-8")

spec = importlib.util.spec_from_file_location("store_submit", ROOT / "store" / "submit.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

TENANT, CLIENT = "0b9c4e7a-1d2f-4a6b-8c3d-5e7f9a1b2c3d", "F1E2D3C4-B5A6-4978-8A9B-0C1D2E3F4A5B"
SECRETS = ("request-SECRET-1", "oidc-SECRET-2", "store-SECRET-3", "grant%2FSECRET-4", TENANT, CLIENT)
OIDC = "https://oidc.example/token"
TOKEN = f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token"
BLOB = "https://blob.example/upload/0b9c4e7a-1d2f-4a6b-8c3d-5e7f9a1b2c3d"
LAST, NEW, WAITING = (f"{tool.API}/submissions/{n}" for n in ("111", "222", "333"))


class Store:
    """Stands in for `request()`: answers by (method, address without its query)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self.answers: dict[tuple[str, str], object] = {
            ("GET", OIDC): {"value": "oidc-SECRET-2"}, ("POST", TOKEN): {"access_token": "store-SECRET-3"},
            ("GET", tool.API): {"lastPublishedApplicationSubmission": {"id": "111"}},
            ("GET", LAST): submission("111", "0.1.12.0"),
            ("POST", f"{tool.API}/submissions"): {**submission("222", "0.1.12.0"),
                                                  "fileUploadUrl": f"{BLOB}?sv=2020&sig=a+b{SECRETS[3]}"},
            ("PUT", BLOB): None, ("PUT", NEW): {}, ("POST", f"{NEW}/commit"): {"status": "CommitStarted"},
            ("GET", f"{NEW}/status"): [{"status": "CommitStarted"}, {"status": "PreProcessing"}], ("DELETE", NEW): None}

    def __call__(self, method, url, **more):
        parts = urllib.parse.urlsplit(url)
        address = f"{parts.scheme}://{parts.netloc}{parts.path}"
        self.calls.append((method, address, {**copy.deepcopy(more), "query": parts.query}))
        assert (method, address) in self.answers, f"unexpected call: {method} {address}"
        answer = self.answers[method, address]
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, BaseException):
            raise answer
        return copy.deepcopy(answer)

    def made(self, method: str, address: str) -> list[dict]:
        return [more for m, a, more in self.calls if (m, a) == (method, address)]


def submission(number: str, version: str) -> dict:
    listing = {"description": "old", "shortDescription": "old", "releaseNotes": "old", "features": ["old"], "keywords": ["old"],
               "title": "Grooveborn", "images": [{"fileName": "a.png", "imageType": "Screenshot", "fileStatus": "Uploaded"},
                                                 {"fileName": "logo.png", "imageType": "Icon", "fileStatus": "Uploaded"}]}
    return {"id": number, "status": "Published", "applicationCategory": "Music",
            "applicationPackages": [{"fileName": "old.msix", "fileStatus": "Uploaded", "version": version}],
            "listings": {code: {"baseListing": copy.deepcopy(listing)} for code in ("en-US", "ru-ru", "hy-am")}}


@pytest.fixture
def store(monkeypatch, tmp_path):
    fake = Store()
    monkeypatch.setattr(tool, "request", fake)
    monkeypatch.setattr(tool.OPENER, "open", lambda *_a, **_k: pytest.fail("a real call"))
    monkeypatch.setattr(tool.time, "sleep", lambda _s: None)
    monkeypatch.setattr(tool.submit, "__defaults__", (lambda _s: None, iter(range(0, 10**6, 100)).__next__))
    fake.package = tmp_path / "Grooveborn-0.2.1.0-x64.msix"
    fake.package.write_bytes(bytes(range(256)) * 40_000)  # 10 MB: three blocks
    for name, value in {"GITHUB_REF_NAME": "v0.2.1", "ENTRA_TENANT_ID": TENANT, "ENTRA_CLIENT_ID": CLIENT,
                        "ACTIONS_ID_TOKEN_REQUEST_URL": f"{OIDC}?v=2", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": SECRETS[0]}.items():
        monkeypatch.setenv(name, value)
    return fake


def _run(store) -> int:
    return tool.main(["--package", str(store.package)])


# ---- sending ---------------------------------------------------------------------------------------------------------
def test_a_version_is_sent_from_end_to_end(store, capsys):
    assert _run(store) == 0
    [put] = store.made("PUT", NEW)
    sent = put["body"]
    assert [(p["fileName"], p["fileStatus"]) for p in sent["applicationPackages"]] == [
        ("old.msix", "PendingDelete"), (store.package.name, "PendingUpload")]
    assert "fileUploadUrl" not in sent and sent["applicationCategory"] == "Music"  # the rest stays as it is
    texts = tool.read_listing(tool.LISTING.read_text(encoding="utf-8"))
    for code, listing in sent["listings"].items():
        base = listing["baseListing"]
        assert base["releaseNotes"] == tool.paragraphs(texts[code.lower()]["news"]) and base["title"] == "Grooveborn"
        assert len(base["features"]) > 10 and "old" not in str([base["description"], base["keywords"], base["features"]])
        kinds = [(i["imageType"], i["fileStatus"]) for i in base["images"]]
        assert kinds == [("Screenshot", "PendingDelete"), ("Icon", "Uploaded"), *[("Screenshot", "PendingUpload")] * 4]
    order = [(m, a) for m, a, _ in store.calls]
    assert order.index(("PUT", BLOB)) < order.index(("PUT", NEW)) < order.index(("POST", f"{NEW}/commit"))
    out = capsys.readouterr().out
    assert "is submitted to the Microsoft Store (status: PreProcessing)" in out and not any(s in out for s in SECRETS)


def test_the_files_arrive_whole(store):
    """The package is 470 MB: one piece is more than Azure takes from every client."""
    assert _run(store) == 0
    *blocks, last = store.made("PUT", BLOB)
    assert len(blocks) >= 3 and all(len(b["data"]) <= tool.BLOCK for b in blocks)
    named = {urllib.parse.parse_qs(b["query"])["blockid"][0]: b["data"] for b in blocks}
    listed = re.findall(r"<Latest>(.+?)</Latest>", last["data"].decode())
    assert last["query"].endswith("&comp=blocklist") and len(set(map(len, listed))) == 1  # Azure wants ids of one length
    assert all(base64.b64decode(x) for x in listed) and "sig=a%2Bb" in last["query"]
    with zipfile.ZipFile(io.BytesIO(b"".join(named[x] for x in listed))) as z:
        assert z.read(store.package.name) == store.package.read_bytes()
        assert len([n for n in z.namelist() if n.endswith(".png")]) == 12 and "ru-ru/03-mixer.png" in z.namelist()


def test_each_token_goes_only_where_it_belongs(store):
    assert _run(store) == 0
    for _method, address, more in store.calls:
        assert more.get("token") == ("store-SECRET-3" if address.startswith(tool.API) else None), address
    [ask] = store.made("GET", OIDC)
    assert ask["headers"] == {"Authorization": f"bearer {SECRETS[0]}"} and "audience=api%3A%2F%2FAzureAD" in ask["query"]
    [form] = store.made("POST", TOKEN)
    assert form["form"]["client_assertion"] == "oidc-SECRET-2" and form["form"]["client_id"] == CLIENT


def test_a_block_is_tried_again(store):
    store.answers["PUT", BLOB] = [tool.SubmitError("connection reset"), tool.ApiError("PUT", BLOB, 503, "busy"), None]
    assert _run(store) == 0
    ids = [urllib.parse.parse_qs(c["query"]).get("blockid") for c in store.made("PUT", BLOB)]
    assert ids[0] == ids[1] == ids[2] != ids[3]


# ---- not sending -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("offered", ["0.2.1.0", "0.2.10.0", "1.0.0.0"])
def test_what_the_store_has_isnt_sent_again(store, capsys, offered):
    store.answers["GET", LAST] = submission("111", offered)
    assert _run(store) == 0 and "already offers" in capsys.readouterr().out
    assert not store.made("POST", f"{tool.API}/submissions")


def _waiting(store, version: str, status: str) -> None:
    store.answers["GET", tool.API]["pendingApplicationSubmission"] = {"id": "333"}
    store.answers["GET", WAITING] = {**submission("333", version), "status": status}


@pytest.mark.parametrize("version", ["0.2.1", "0.2.2"])
def test_a_submission_of_this_version_or_a_later_one_goes_on(store, capsys, version):
    """Two tags in a row: the first one's job said "delete it", and would then have sent the older version."""
    _waiting(store, f"{version}.0", "Certification")
    assert _run(store) == 0 and f"already holds {version}" in capsys.readouterr().out


def test_a_refused_sign_in_doesnt_name_the_owners_directory(store, capsys):
    store.answers["POST", TOKEN] = tool.ApiError("POST", TOKEN, 400, '{"error_description": "AADSTS700016: Application was '
                                                 'not found in the directory \'Somebody Private\'. Trace"}')
    assert _run(store) == 1
    out = capsys.readouterr().out
    assert "HTTP 400, AADSTS700016" in out and "Private" not in out and "directory" not in out


@pytest.mark.parametrize("private", ["someone@example.com", "someone%40example.com", "someone\\u0040example.com",
                                     "x.onmicrosoft.com", TENANT, TENANT.replace("-", ""), "sig=a%2Fb%3D", "eyJhbGci.eyJzdWIi.c2ln"])
def test_what_is_private_is_hidden_in_other_peoples_words(private):
    assert tool.shown(f"before {private} after") == "before [hidden] after"


@pytest.mark.parametrize(("version", "status"), [("0.2.0.0", "Certification"), ("0.2.1.0", "CertificationFailed"),
                                                 ("0.2.1.0", "PendingCommit"), ("0.2.0.0", "PendingCommit")])
def test_somebody_elses_submission_is_never_touched(store, capsys, version, status):
    """It may be the owner's work in Partner Center."""
    _waiting(store, version, status)
    assert _run(store) == 1 and "start this job again" in capsys.readouterr().out
    assert {m for m, a, _ in store.calls if a.startswith(tool.API)} == {"GET"}


@pytest.mark.parametrize("broken", [("PUT", BLOB), ("PUT", NEW), ("POST", f"{NEW}/commit")])
def test_what_couldnt_be_finished_is_deleted(store, capsys, broken):
    store.answers[broken] = tool.ApiError(*broken, 400, f"no: {TENANT} someone@example.com")
    assert _run(store) == 1 and len(store.made("DELETE", NEW)) == 1
    out = capsys.readouterr().out
    assert "[hidden]" in out and "example.com" not in out and not any(s in out for s in SECRETS)


def test_a_refused_submission_says_why_and_is_deleted(store, capsys):
    store.answers["GET", f"{NEW}/status"] = {"status": "PreProcessingFailed", "statusDetails": {"errors": [
        {"code": "InvalidPackage", "details": "::set-output x\nthe version is too low"}]}}
    assert _run(store) == 1 and store.made("DELETE", NEW)
    out = capsys.readouterr().out
    assert "InvalidPackage: : :set-output x the version is too low" in out


def test_a_status_that_fails_is_asked_again(store, capsys):
    """One lost answer made a submission that was on its way look like a failure."""
    store.answers["GET", f"{NEW}/status"] = [tool.SubmitError("connection reset"), tool.ApiError("GET", NEW, 503, ""),
                                             {"status": "CommitStarted"}, {"status": "Certification"}]
    assert _run(store) == 0 and not store.made("DELETE", NEW) and "status: Certification" in capsys.readouterr().out
    store.answers["GET", f"{NEW}/status"] = tool.SubmitError("connection reset")
    assert _run(store) == 0 and not store.made("DELETE", NEW)


def test_a_run_that_is_stopped_after_the_commit_leaves_the_submission(store):
    store.answers["GET", f"{NEW}/status"] = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        _run(store)
    assert not store.made("DELETE", NEW)


@pytest.mark.parametrize(("status", "code"), [("PreProcessing", 0), ("PendingCommit", 1)])
def test_a_commit_without_an_answer_is_looked_up(store, status, code):
    store.answers["POST", f"{NEW}/commit"] = tool.SubmitError("timed out")
    store.answers["GET", f"{NEW}/status"] = {"status": status}
    assert _run(store) == code and bool(store.made("DELETE", NEW)) == bool(code)


def test_a_package_that_the_store_hasnt_opened_yet_is_known_by_its_name(store, capsys):
    _waiting(store, "0.2.0.0", "PreProcessing")
    store.answers["GET", WAITING]["applicationPackages"] = [
        {"fileName": "old.msix", "fileStatus": "PendingDelete", "version": "0.1.12.0"},
        {"fileName": store.package.name, "fileStatus": "Uploaded", "version": None}]
    assert _run(store) == 0 and "already holds 0.2.1" in capsys.readouterr().out


@pytest.mark.parametrize(("name", "value"), [
    ("GITHUB_REF_NAME", "v0.2.0"), ("GITHUB_REF_NAME", "main"), ("ENTRA_TENANT_ID", ""), ("ENTRA_CLIENT_ID", "../x"),
    ("ACTIONS_ID_TOKEN_REQUEST_URL", "")])
def test_a_wrong_run_stops_before_the_store_is_asked(store, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    assert _run(store) == 1 and not [a for _m, a, _ in store.calls if a.startswith(tool.API)]


def test_only_https_and_no_redirects(monkeypatch):
    with pytest.raises(tool.SubmitError, match="HTTPS"):
        tool.request("GET", "http://example.com/x")
    assert tool._NoRedirect().redirect_request(None, None, 302, "", {}, "https://elsewhere.example") is None


# ---- which version goes to the Store ---------------------------------------------------------------------------------
@pytest.mark.parametrize(("tag", "answer"), [("v9999.0.0", "store=false"), (None, "store=true")])
def test_whats_new_decides(tmp_path, monkeypatch, tag, answer):
    news = tool.news_version(tool.LISTING.read_text(encoding="utf-8"))
    monkeypatch.setenv("GITHUB_REF_NAME", tag or f"v{news}")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    assert tool.main(["--gate"]) == 0 and (tmp_path / "output").read_text(encoding="utf-8") == f"{answer}\n"


@pytest.mark.parametrize("tag", ["v0.0.1", "main", "v1.2", "v01.2.3"])
def test_an_odd_tag_stops_the_run(tmp_path, monkeypatch, tag):
    monkeypatch.setenv("GITHUB_REF_NAME", tag)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    assert tool.main(["--gate"]) == 1 and not (tmp_path / "output").exists()


def test_every_language_speaks_of_the_same_version():
    text = tool.LISTING.read_text(encoding="utf-8")
    news = tool.news_version(text)
    with pytest.raises(tool.SubmitError, match="different versions"):
        tool.news_version(text[::-1].replace(news[::-1], "9.9.9", 1)[::-1])


def test_the_listing_can_be_sent():
    contents = tool.whole_listing()
    assert set(contents) == set(tool.LANGUAGES)
    assert len({(len(texts["features"]), len(texts["keywords"]), len(pictures)) for texts, pictures in contents.values()}) == 1
    manifest = (ROOT / "packaging" / "windows" / "AppxManifest.xml").read_text(encoding="utf-8")
    assert tuple(re.findall(r'<Resource Language="(.+?)"', manifest)) == tool.LANGUAGES


@pytest.mark.parametrize(("label", "text"), [("news", ""), ("news", "x" * 1501), ("features", "x" * 201), ("features", "x\n" * 21),
                                             ("keywords", ""), ("short", "zero\u200bwidth")])
def test_a_text_that_the_store_would_refuse_stops_the_run(label, text):
    good = tool.read_listing(tool.LISTING.read_text(encoding="utf-8"))["en-us"]
    with pytest.raises(tool.SubmitError):
        tool.texts_of({**good, label: text})


# ---- the workflow ----------------------------------------------------------------------------------------------------
def _job(name: str) -> str:
    return re.search(rf"^  {name}:\n(.+?)(?=^  \w+:\n|\Z)", STORE_YML, re.MULTILINE | re.DOTALL)[1]


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_action_is_pinned_and_every_job_ends(path):
    text = path.read_text(encoding="utf-8")
    assert re.findall(r"uses: (.+)", text) and all(
        re.fullmatch(r"[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", use) for use in re.findall(r"uses: (.+)", text))
    assert text.count("timeout-minutes:") == text.count("runs-on:")
    assert "persist-credentials: false" in text and "pull_request_target" not in text


def test_only_the_submit_job_can_sign_in_to_the_store():
    assert [n for n in ("gate", "build", "submit") if "id-token: write" in _job(n)] == ["submit"]
    assert [n for n in ("gate", "build", "submit") if "secrets.ENTRA_" in _job(n)] == ["submit"]
    assert "environment: store-submit\n" in _job("submit") and "if: needs.gate.outputs.store == 'true'" in _job("submit")
    assert re.findall(r"run: (.+)", _job("submit")) == [
        '/usr/bin/python3 -I -S store/submit.py --package "$RUNNER_TEMP"/msix/Grooveborn-*-x64.msix']  # nothing installed


def test_what_builds_the_package_is_locked():
    """A bad release of uv or of a build tool would be in the package of all users an hour later."""
    build = _job("build")
    assert re.search(r'^ +version: "\d+\.\d+\.\d+" .*\n +checksum: [0-9a-f]{64} ', build, re.MULTILINE)
    assert "require-checksums: true" in build and "enable-cache: false" in build
    assert 'UV_LOCKED: "1"' in build and 'UV_MANAGED_PYTHON: "1"' in build
    steps = ("uv sync --no-install-project", "uv sync --offline", "./packaging/windows/build_msix.ps1")
    assert [build.index(step) for step in steps] == sorted(build.index(step) for step in steps)
    assert "smoke_test.py (Get-Item dist/*.msix)" in build  # the package that is sent, not the folder it was made from


def test_the_script_runs_on_the_runners_python():
    """The parser finds most newer syntax, not all of it (quotes inside an f-string, 3.12)."""
    source = (ROOT / "store" / "submit.py").read_text(encoding="utf-8")
    tree = ast.parse(source, feature_version=(3, 10))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names <= sys.stdlib_module_names


def test_a_tag_is_the_only_way_to_the_store():
    head = STORE_YML.split("jobs:")[0]
    assert 'tags: ["v*"]' in head and "branches" not in head and "pull_request" not in head
    assert 'if [ "$GITHUB_REF_TYPE" != "tag" ]' in _job("gate") and "--workflow ci.yml" in _job("gate")
    assert "&& 'store' || 'store-test'" in _job("build") and "-SkipTests" in _job("build")
    assert "--workflow ci.yml --event push" in _job("gate")  # not a pull request's run, which may have changed the tests
    # no value of GitHub's is pasted into a script, where a crafted name would run
    for block in re.findall(r"run: \|\n((?: {10}.*\n|\n)+)", STORE_YML):
        assert "${{" not in block
