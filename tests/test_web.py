"""The website (GB-3): Cloudflare serves `web/public/` as it is (Workers static assets, `web/wrangler.json`).

Checked offline, without Wrangler: the security headers; that the pages run no script and load nothing from
elsewhere; that each language has the same page with the same structure; that every link inside the site leads
to a file; that Wrangler, the one tool the site needs, is pinned and comes from the npm registry only; and that
the privacy policy stays true: it names every http(s) address in the app's code and every setting the app keeps,
and the app has no networking code.
"""

from __future__ import annotations

import ast
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytest

import grooveborn

ROOT = Path(__file__).parents[1]
SRC = ROOT / "src" / "grooveborn"
WEB = ROOT / "web"
PUBLIC = WEB / "public"
PAGES = sorted(PUBLIC.rglob("*.html"))
SITE = "https://grooveborn.cholakhyanerik.workers.dev"
PREFIXES = {"en": "/", "hy": "/hy/", "ru": "/ru/"}  # each language's URL prefix, in the language bar's order
PRIVACY = {lang: f"{prefix}privacy/" for lang, prefix in PREFIXES.items()}
# The only tags a page may use: plain text, links and the icon. Anything else (script, iframe, form, style,
# svg, meta refresh…) needs a reviewed change here first.
ALLOWED_TAGS = {
    "html", "head", "meta", "title", "link", "body", "header", "nav", "main", "footer",
    "h1", "h2", "h3", "p", "ul", "ol", "li", "a", "img", "strong", "em", "span", "br", "code",
}
# The app's page in the Microsoft Store. Each policy page links it in its own language. Armenian needs the country,
# too: without `gl` the Store shows English instead, whatever `hl` or the browser asks for.
STORE_URL = "https://apps.microsoft.com/detail/9PN2BQL0TGLS"
STORE_LINKS = {
    "en": f"{STORE_URL}?hl=en-us",
    "hy": f"{STORE_URL}?hl=hy-am&gl=AM",
    "ru": f"{STORE_URL}?hl=ru-ru",
}
# Where else a link may lead outside the site: the project on GitHub and Cloudflare's privacy policy, each with the
# pages below it. Of the Store only STORE_LINKS are allowed, exactly as they are.
OUTSIDE_LINKS = (grooveborn.REPO_URL, "https://www.cloudflare.com/privacypolicy/")
# Every file the site publishes. Anything else put into web/public/ would go online with the next deploy.
PUBLIC_FILES = {
    "_headers", "_redirects", "404.html", "style.css", "favicon.svg", "favicon-32.png",
    "privacy/index.html", "hy/privacy/index.html", "ru/privacy/index.html",
}
# Python modules and Qt parts that talk to the network: the policy says the app makes no network connections.
NETWORK_MODULES = {
    "socket", "socketserver", "ssl", "urllib.request", "urllib.robotparser", "http.client", "http.server",
    "ftplib", "smtplib", "imaplib", "poplib", "xmlrpc.client", "xmlrpc.server", "wsgiref",
    "multiprocessing.connection", "requests", "httpx", "aiohttp", "urllib3", "websockets",
    "PySide6.QtNetwork", "PySide6.QtNetworkAuth", "PySide6.QtHttpServer", "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtWebSockets", "PySide6.QtWebView",
    "PySide6.QtWebChannel", "PySide6.QtRemoteObjects",
}
NETWORK_DLLS = ("ws2_32", "winhttp", "wininet", "urlmon")  # what a ctypes load of them would reach
# Every QSettings key the app uses, as the policy's "Settings" item describes them. A new key fails
# `test_the_privacy_policy_covers_every_setting` until the policy (all three languages) says what it keeps.
SETTINGS_IN_POLICY = {
    "ui/language", "audio/asio", "audio/block", "audio/sr", "audio/input", "audio/output", "audio/click",
    "audio/count_in",
    "midi/input", "export/format", "export/sr",
    "window/geometry", "window/state", "view/follow", "browser/folders", "dirs/projects", "dirs/samples",
    "dirs/export", "recent", "session/clean", "session/seen_demo",
}


def _outside_link_allowed(url: str) -> bool:
    """`url` is one of STORE_LINKS, or an OUTSIDE_LINKS entry or a page below one, written plainly.

    A bare prefix would let `…/grooveborn-fork` through, a browser resolves dot segments (`grooveborn/../..`)
    and reads `\\` as `/`, and a percent-encoded `?` or `#` (`x%3F/../..`) hides dot segments from a check
    that decodes first. So: only plain URL characters, no query or fragment, no dot segment at all.
    """
    if url in STORE_LINKS.values():
        return True
    if not re.fullmatch(r"https://[A-Za-z0-9._~/-]+", url):
        return False
    parts = urlsplit(url)
    if {".", ".."} & set(parts.path.split("/")) or parts.query or parts.fragment:
        return False
    return any(url == link or url.startswith(link.rstrip("/") + "/") for link in OUTSIDE_LINKS)


class Page(HTMLParser):
    """The start tags of a page, with their attributes, in order. A repeated attribute is an error: browsers use
    the first `href`, a dict would keep the last, so `<a href="https://evil" HREF="/privacy/">` would pass."""

    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        names = [name for name, _ in attrs]
        assert len(names) == len(set(names)), f"<{tag}> repeats an attribute: {names}"
        self.tags.append((tag, {name: value or "" for name, value in attrs}))

    def find(self, tag: str, **attrs: str) -> list[dict[str, str]]:
        return [a for t, a in self.tags if t == tag and all(a.get(k) == v for k, v in attrs.items())]


def _page(path: Path) -> Page:
    return Page(path.read_text(encoding="utf-8"))


def _site_path(url: str) -> bool:
    """A link inside the site, written plainly: `/` and plain characters only. A browser reads `/\\host` or
    `/<tab>/host` as `//host`, another site."""
    return bool(re.fullmatch(r"/[A-Za-z0-9._~/-]*", url)) and not url.startswith("//") and not (
        {".", ".."} & set(url.split("/")))


def _file(url: str) -> Path:
    """The file Cloudflare serves for a site path (`html_handling: auto-trailing-slash`), inside web/public."""
    assert _site_path(url), url
    path = PUBLIC / url.lstrip("/")
    path = path / "index.html" if url.endswith("/") else path
    assert path.resolve().is_relative_to(PUBLIC.resolve()), url
    return path


def _name(path: Path) -> str:
    return path.relative_to(PUBLIC).as_posix()


def _headers() -> dict[str, dict[str, str]]:
    """`_headers`: a path pattern at the line start, then its indented `Name: value` lines."""
    rules: dict[str, dict[str, str]] = {}
    current: dict[str, str] = {}
    for line in (PUBLIC / "_headers").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            if line[0].isspace():
                name, value = line.strip().split(":", 1)
                current[name.lower()] = value.strip()
            else:
                current = rules.setdefault(line.strip(), {})
    return rules


def test_the_site_publishes_exactly_its_files():
    assert {_name(path) for path in PUBLIC.rglob("*") if path.is_file()} == PUBLIC_FILES
    assert {_name(_file(url)) for url in PRIVACY.values()} | {"404.html"} <= {_name(page) for page in PAGES}


def test_every_response_gets_the_security_headers():
    assert set(_headers()) == {"/*"}  # one rule for everything: a path rule could add or override headers
    headers = _headers()["/*"]
    parts = [part.split() for part in headers["content-security-policy"].split(";") if part.strip()]
    # Exactly these: anything else (script-src-elem, connect-src, object-src…) would open a door default-src shut.
    assert {part[0]: part[1:] for part in parts} == {
        "default-src": ["'none'"],  # no script-src: no script runs, not even an inline one
        "style-src": ["'self'"],
        "img-src": ["'self'"],
        "base-uri": ["'none'"],
        "form-action": ["'none'"],
        "frame-ancestors": ["'none'"],
    }
    assert int(re.search(r"max-age=(\d+)", headers["strict-transport-security"])[1]) >= 31_536_000
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["cross-origin-opener-policy"] == "same-origin"
    assert {"camera=()", "microphone=()", "midi=()"} <= {p.strip() for p in headers["permissions-policy"].split(",")}


@pytest.mark.parametrize("page", PAGES, ids=_name)
def test_pages_run_no_script_and_load_nothing_from_elsewhere(page):
    tags = _page(page).tags
    assert not {tag for tag, _ in tags} - ALLOWED_TAGS
    for tag, attrs in tags:
        # `http-equiv`: a meta refresh would send the reader elsewhere, and the CSP doesn't stop it.
        forbidden = {"style", "srcset", "srcdoc", "http-equiv"}
        assert not [name for name in attrs if name.startswith("on") or name in forbidden], tag
        for name, url in attrs.items():
            if not name.endswith(("src", "href")):  # also xlink:href, data-src…
                continue
            if tag == "a" and name == "href" and not url.startswith("/"):
                assert _outside_link_allowed(url), url
            else:  # what the browser loads by itself: the site's own files only
                assert _site_path(url), url


def test_the_favicon_is_a_plain_picture():
    """make_assets.py writes it from draw_logo(); opened on its own it must not run or load anything."""
    svg = (PUBLIC / "favicon.svg").read_text(encoding="utf-8")
    assert svg.lstrip().startswith("<?xml") and "<svg" in svg
    assert not re.search(r"<script|<foreignObject|\bon\w+\s*=|href\s*=\s*[\"'](?!#)", svg, re.IGNORECASE)
    assert (PUBLIC / "favicon-32.png").read_bytes().startswith(b"\x89PNG")


@pytest.mark.parametrize("url", [
    *OUTSIDE_LINKS,
    *STORE_LINKS.values(),
    f"{grooveborn.REPO_URL}/issues",
    f"{grooveborn.REPO_URL}/commits/main/web/public",
])
def test_the_real_outside_links_are_allowed(url):
    assert _outside_link_allowed(url)


@pytest.mark.parametrize("url", [
    "https://github.com/cholakhyanerik/grooveborn-fork",
    "https://apps.microsoft.com/detail/9PN2BQL0TGLS",  # without its language
    "https://apps.microsoft.com/detail/9PN2BQL0TGLS?hl=hy-am",  # shows English
    "https://apps.microsoft.com/detail/9PN2BQL0TGLSX",
    "https://apps.microsoft.com/detail/9PN2BQL0TGLS/9NBLGGH4NNS1",
    "https://apps.microsoft.com/detail/9NBLGGH4NNS1",
    "https://apps.microsoft.com/detail/9PN2BQL0TGLS?hl=ru-ru&x=1",
    "https://apps.microsoft.com/detail/9PN2BQL0TGLS?x=/../../9NBLGGH4NNS1",
    "https://github.com/cholakhyanerik/grooveborn/../../someone-else/grooveborn",
    "https://github.com/cholakhyanerik/grooveborn/%2e%2e/%2E%2E/someone-else/grooveborn",
    "https://github.com/cholakhyanerik/grooveborn\\..\\..\\someone-else\\grooveborn",
    "https://github.com/cholakhyanerik/grooveborn/./../someone-else",
    "https://www.cloudflare.com/privacypolicy/../anything",
    "https://evil.example/https://github.com/cholakhyanerik/grooveborn",
    "http://github.com/cholakhyanerik/grooveborn",
    "https://github.com/cholakhyanerik/grooveborn/x%3F/../../../someone-else/grooveborn",  # %3F stays in the path
    "https://github.com/cholakhyanerik/grooveborn/x%23/../../../someone-else/grooveborn",
    "https://www.cloudflare.com/privacypolicy/x%3F/../../anything",
    "https://github.com/cholakhyanerik/grooveborn?x=/../../someone-else",
    "https://github.com/cholakhyanerik/grooveborn#/../someone-else",
    "https://github.com/cholakhyanerik/grooveborn/\tissues",
])
def test_outside_links_cannot_lead_elsewhere(url):
    assert not _outside_link_allowed(url)


@pytest.mark.parametrize("url", ["/\\evil.example", "/\t/evil.example", "//evil.example", "/../../CLAUDE.md", "/a/./b"])
def test_site_links_cannot_leave_the_site(url):
    assert not _site_path(url)


def test_a_repeated_attribute_is_refused():
    with pytest.raises(AssertionError):
        Page('<a href="https://evil.example/" HREF="/privacy/">x</a>')


@pytest.mark.parametrize("page", PAGES, ids=_name)
def test_every_page_has_its_head(page):
    html = _page(page)
    assert html.tags[0][0] == "html" and html.tags[0][1].get("lang") in PREFIXES
    assert html.find("meta", charset="utf-8")
    assert html.find("meta", name="viewport")
    assert html.find("title")
    assert html.find("link", rel="icon", href="/favicon.svg", type="image/svg+xml")
    assert html.find("link", rel="icon", href="/favicon-32.png", type="image/png")
    assert html.find("link", rel="stylesheet", href="/style.css")


@pytest.mark.parametrize("page", PAGES, ids=_name)
def test_links_inside_the_site_lead_to_a_file(page):
    tags = _page(page).tags
    urls = {attrs[name] for _, attrs in tags for name in ("src", "href") if attrs.get(name, "").startswith("/")}
    assert urls
    missing = [url for url in urls if not _file(url).is_file()]
    assert not missing


@pytest.mark.parametrize("lang", PREFIXES)
def test_the_privacy_policy_is_in_every_language(lang):
    html = _page(_file(PRIVACY[lang]))
    assert html.tags[0][1]["lang"] == lang
    assert html.find("a", **{"class": "brand", "href": PRIVACY[lang]})
    bar = [(attrs["hreflang"], attrs["href"], "aria-current" in attrs)
           for tag, attrs in html.tags if tag == "a" and "hreflang" in attrs]
    assert bar == [(other, PRIVACY[other], other == lang) for other in PREFIXES]
    store = {attrs["href"] for attrs in html.find("a") if attrs["href"].startswith(STORE_URL)}
    assert store == {STORE_LINKS[lang]}  # `_shape` doesn't see a Store link in another language


@pytest.mark.parametrize("lang", PREFIXES)
def test_the_footer_links_the_store_first(lang):
    """The way to the app under each policy: the Store page in the same language, then the project on GitHub."""
    tags = _page(_file(PRIVACY[lang])).tags
    start = next(i for i, (tag, _) in enumerate(tags) if tag == "footer")
    assert [attrs["href"] for tag, attrs in tags[start:] if tag == "a"] == [
        STORE_LINKS[lang], grooveborn.REPO_URL]


def _shape(page: Page) -> list[tuple[str, str]]:
    """The tags in order, with the link of each `<a>` that leaves the language's own pages (without the query:
    only STORE_LINKS have one, the language)."""
    return [(tag, attrs["href"].partition("?")[0]
             if tag == "a" and attrs.get("href", "").startswith("https://") else "")
            for tag, attrs in page.tags]


@pytest.mark.parametrize("lang", ["hy", "ru"])
def test_translations_keep_the_english_structure(lang):
    """The same sections, lists, emphasis and outside links as the English source, in the same order."""
    assert _shape(_page(_file(PRIVACY[lang]))) == _shape(_page(_file(PRIVACY["en"])))


def test_redirects_lead_to_pages():
    for line in (PUBLIC / "_redirects").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        source, target, status = line.split()
        assert source.startswith("/") and status == "302", line  # 302: the root may get a page of its own later
        assert _file(target).is_file(), line


def test_wrangler_serves_static_files_only():
    config = json.loads((WEB / "wrangler.json").read_text(encoding="utf-8"))
    assert config["name"] == urlsplit(SITE).hostname.split(".")[0]
    assert "main" not in config  # no Worker script: `_headers` applies to every response
    assert config["assets"]["directory"] == "./public"
    assert config["assets"]["not_found_handling"] == "404-page"
    assert config["assets"]["html_handling"] == "auto-trailing-slash"  # what `_file()` assumes
    assert config["workers_dev"] is True and config["preview_urls"] is False
    # The privacy policy says the site keeps nothing: no request logs, no telemetry from Wrangler.
    assert config["observability"] == {"enabled": False} and config["send_metrics"] is False
    assert not {"vars", "kv_namespaces", "d1_databases", "r2_buckets", "services", "logpush", "tail_consumers"} & (
        config.keys()
    )


def test_wrangler_is_pinned_and_comes_from_npm_only():
    package = json.loads((WEB / "package.json").read_text(encoding="utf-8"))
    assert package["private"] is True and "dependencies" not in package
    assert set(package["devDependencies"]) == {"wrangler"}
    version = package["devDependencies"]["wrangler"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), "pin the exact version (`npm install --save-exact`)"
    lock = json.loads((WEB / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["lockfileVersion"] >= 3
    assert lock["packages"]["node_modules/wrangler"]["version"] == version
    for name, entry in lock["packages"].items():
        if name:  # "" is the project itself
            assert entry["resolved"].startswith("https://registry.npmjs.org/"), name
            assert entry["integrity"].startswith("sha512-"), name


def test_npm_never_runs_install_scripts():
    """A static deploy needs no package's install script (esbuild, workerd…); `web/.npmrc` makes even a bare
    `npm ci` skip them."""
    assert "ignore-scripts=true" in (WEB / ".npmrc").read_text(encoding="utf-8").split()


def _modules() -> dict[str, ast.Module]:
    return {path.relative_to(SRC).as_posix(): ast.parse(path.read_text(encoding="utf-8")) for path in SRC.rglob("*.py")}


def _docstrings(tree: ast.Module) -> set[int]:
    """ids of the string nodes that are docstrings (text for readers, never a URL the app opens)."""
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    nodes = [tree, *(n for n in ast.walk(tree) if isinstance(n, kinds))]
    return {id(n.body[0].value) for n in nodes if n.body and isinstance(n.body[0], ast.Expr)}


def _app_urls() -> set[str]:
    """Every web address written in the app's code (string literals; docstrings and comments don't count)."""
    urls: set[str] = set()
    for tree in _modules().values():
        skip = _docstrings(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
                urls |= set(re.findall(r"https?://[^\s\"'<>]+", node.value))
    return urls


def test_the_app_code_has_no_networking():
    """The policy says the app makes no network connections: no module of it may import a networking library,
    import something by a computed name, load a Windows networking DLL or build a web address at run time.

    A tripwire, not a proof: what a file the user opens can make the app reach is checked where files are loaded
    (`local_file_path`, the scanned-plug-in lookup)."""
    found = []
    for name, tree in _modules().items():
        for node in ast.walk(tree):
            imported = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and node.module:
                imported = [node.module, *(f"{node.module}.{a.name}" for a in node.names)]
            found += [(name, m) for m in imported if m in NETWORK_MODULES or m.split(".")[0] in NETWORK_MODULES]
            if isinstance(node, ast.Call) and ast.unparse(node.func) in {"importlib.import_module", "__import__"}:
                found.append((name, ast.unparse(node)))
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found += [(name, dll) for dll in NETWORK_DLLS if dll in node.value.lower()]
            if isinstance(node, ast.JoinedStr) and "://" in "".join(
                    v.value for v in node.values if isinstance(v, ast.Constant)):
                found.append((name, ast.unparse(node)))
    assert not found


@pytest.mark.parametrize("lang", PREFIXES)
def test_the_privacy_policy_names_every_page_the_app_opens(lang):
    """A new link in the code fails here until every policy page names it (`.claude/rules/web.md`)."""
    urls = _app_urls()
    assert {grooveborn.SPONSORS_URL, grooveborn.REPO_URL} <= urls
    text = _file(PRIVACY[lang]).read_text(encoding="utf-8")
    named = [url.split("://", 1)[1].rstrip("/") for url in urls]
    # the whole address, not a part of a longer one: `github.com` alone doesn't name the Sponsors page
    assert not [u for u in named if not re.search(r"(?<![\w/.-])" + re.escape(u) + r"(?![\w/.-])", text)]


def _setting_keys() -> set[str]:
    """The key of every `.value("…")` / `.setValue("…")` call in the app's code: QSettings is the only API it
    calls that way (also through short names such as `s = ctx.settings`)."""
    keys: set[str] = set()
    for tree in _modules().values():
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"value", "setValue"} and node.args
                    and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                keys.add(node.args[0].value)
    return keys


def test_the_privacy_policy_covers_every_setting():
    """A new setting fails here until the policy's "Settings" item (en, hy, ru) covers it; then add it above."""
    assert _setting_keys() == SETTINGS_IN_POLICY


def test_the_readme_links_the_store():
    assert f"({STORE_URL})" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_the_store_listing_names_the_policy():
    assert f"{SITE}/privacy/" in (ROOT / "store" / "listing.md").read_text(encoding="utf-8")
