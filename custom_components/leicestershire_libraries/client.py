"""Read-only Arena client. Only login may POST."""

import re
from datetime import datetime
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    Request,
    build_opener,
)

from bs4 import BeautifulSoup

BASE = "https://leicestershire.arena.axiell.com"
ACCOUNT = BASE + "/protected/my-account/overview"


class InvalidLogin(Exception):
    pass


class Unavailable(Exception):
    pass


def display_author(raw: str | None) -> str | None:
    """Format a single inverted catalogue credit, keeping ambiguous credits intact."""
    if not raw:
        return None
    name = re.sub(r"^(?:author|by|creator|artist)\s*:\s*", "", raw.strip(), flags=re.I)
    if re.search(r"[;&/]|\s+and\s+", name, re.I):
        return name
    # A role can follow a date without a comma, e.g. "1980- author."
    name = re.sub(
        r"(?:,\s*|(?<=[\d–—-])\s+)(?:author|artist|illustrator|editor|translator|writer|creator)\.?$",
        "",
        name,
        flags=re.I,
    )
    name = re.sub(r",\s*(?:\d{4}\s*[-–—]\s*(?:\d{4})?|[-–—]\s*\d{4})\.?$", "", name)
    name = re.sub(r"(?<=[^\W\d_][^\W\d_])\.$", "", name).strip()
    if name.count(",") == 1 and not re.search(r"[\d()]", name):
        family, given = (part.strip() for part in name.split(","))
        if (
            family
            and given
            and given.casefold().rstrip(".")
            not in {
                "jr",
                "sr",
                "ltd",
                "inc",
                "llc",
                "ii",
                "iii",
                "iv",
                "the",
            }
        ):
            return f"{given} {family}"
    return name or None


def renewal_info(row):
    """Read the loan's status without inferring eligibility from its due date."""
    cell = row.select_one(".arena-renewal-status")
    status = " ".join(cell.stripped_strings) if cell else ""
    flags = set(row.get("class", ()))
    for element in row.select(".arena-renewal-true, .arena-renewal-false"):
        flags.update(element["class"])
    label = status.casefold().rstrip(".")
    negative = "arena-renewal-false" in flags or label.startswith("not renewable")
    positive = "arena-renewal-true" in flags or label == "renewable"
    return (positive if positive != negative else None), status or None


def parse_dates(page, *, details=False):
    area = page.select_one(".portlet-myLoans, [id^='p_p_id_loansWicket']")
    if not area:
        raise Unavailable("Missing loans section")
    table = area.select_one("table.arena-renewal-table")
    if table is None:
        message = " ".join(area.stripped_strings).casefold().strip().rstrip(".")
        if message in (
            "my loans no loans available",
            "no loans available",
        ) and page.select_one(".arena-login-greeting"):
            return ()
        raise Unavailable("Unrecognised loans section")
    rows = table.select("tr[id^='loan-row-id'], tr:has(td.arena-renewal-loan)")
    if not rows or area.select_one("a[rel=next], .arena-paging-next a"):
        raise Unavailable("Missing rows or multiple pages")
    if len(rows) != len(
        table.select("tr:has(td.arena-renewal-date), tr:has(.arena-renewal-date-value)")
    ):
        raise Unavailable("Incomplete loan rows")
    dates = []
    books = []
    for row in rows:
        cell = row.select_one(".arena-renewal-date-value, td.arena-renewal-date")
        value = cell.get_text(" ", strip=True) if cell else ""
        match = re.search(
            r"\b(?:\d{4}-\d\d-\d\d|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{1,2} [A-Za-z]+ \d{4})\b",
            value,
        )
        if not match:
            raise Unavailable("Missing due date")
        for fmt in (
            "%d/%m/%Y",
            "%d/%m/%y",
            "%Y-%m-%d",
            "%d-%m-%Y",
            "%d %b %Y",
            "%d %B %Y",
        ):
            try:
                dates.append(datetime.strptime(match[0].replace(".", "/"), fmt).date())
                break
            except ValueError:
                continue
        else:
            raise Unavailable("Invalid due date")
        if details:

            def field(selector, row=row):
                el = row.select_one(selector)
                if not el:
                    return None
                val = el.select_one(".arena-value") or el
                return val.get_text(" ", strip=True) or None

            title = field(".arena-record-title a span") or field(".arena-record-title")
            if not title:
                raise Unavailable("Missing book title")
            record = field(".arena-record-id")
            link = row.select_one(".arena-record-title a[href]")
            url = None
            if link:
                parsed = urlsplit(urljoin(BASE, link["href"]))
                path = parsed.path.split(";")[0]
                if (
                    parsed[:2] == urlsplit(BASE)[:2]
                    and re.fullmatch(
                        r"/(?:web/arena/)?(?:results|catalogue|search)[\w/%.~-]*", path
                    )
                    and record
                    and record in path
                ):
                    url = BASE + path
            if not url and record and re.fullmatch(r"[\w-]{1,64}", record):
                url = (
                    BASE
                    + "/results?p_p_id=crDetailWicket_WAR_arenaportlet&p_p_lifecycle=1&p_p_state=normal&p_r_p_arena_urn%3Aarena_search_item_id="
                    + quote(record)
                    + "&p_r_p_arena_urn%3Aarena_agency_name=AUKEMLIBS"
                )
            raw = field(".arena-record-author")
            renewable, renewal_status = renewal_info(row)
            books.append(
                dict(
                    title=title,
                    author=display_author(raw),
                    author_raw=raw,
                    renewable=renewable,
                    renewal_status=renewal_status,
                    media_type=field(".arena-record-media"),
                    branch=field(".arena-renewal-branch"),
                    record_id=record,
                    catalogue_url=url,
                    due_date=dates[-1],
                )
            )
    return tuple(books) if details else tuple(sorted(dates))


class LocalRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl)[:2] != urlsplit(BASE)[:2] or (req.data and code in (307, 308)):
            raise Unavailable("Unexpected redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Client:
    def __init__(self, card, pin):
        self.card = card
        self.pin = pin
        self.cookies = CookieJar()
        self.session = None

    def request(self, url, data=None):
        if urlsplit(url)[:2] != urlsplit(BASE)[:2]:
            raise Unavailable("Unexpected host")
        if self.session is None:
            self.session = build_opener(LocalRedirect(), HTTPCookieProcessor(self.cookies))
        req = Request(
            url,
            urlencode(data).encode() if data else None,
            headers={
                "User-Agent": "LeicestershireLibraryReader/0.1",
                "Referer": BASE + "/",
            },
        )
        try:
            with self.session.open(req, timeout=15) as response:
                return BeautifulSoup(response.read(), "html.parser")
        except HTTPError as err:
            raise Unavailable(f"Catalogue returned HTTP {err.code}") from None
        except OSError:
            raise Unavailable("Catalogue request failed") from None

    def form(self):
        page = self.request(BASE + "/")
        form = page.select_one('form[action*="patronLogin"]')
        if not form or form.get("method", "").lower() != "post":
            raise Unavailable("Missing login form")
        fields = {el["name"]: el.get("value", "") for el in form.select("input[name]")}
        user = next((key for key in fields if key.endswith("openTextUsername")), None)
        if not user or "textPassword" not in fields:
            raise Unavailable("Missing login fields")
        fields[user] = self.card
        fields["textPassword"] = self.pin
        return urljoin(BASE + "/", form["action"]), fields

    def overview(self):
        if self.cookies:
            page = self.request(ACCOUNT)
            area = page.select_one(".portlet-myLoans, [id^='p_p_id_loansWicket']")
            if area and "please sign in" not in area.get_text(" ", strip=True).lower():
                return page
            if not area and not page.select_one('form[action*="patronLogin"]'):
                raise Unavailable("Missing loans section")
        self.cookies.clear()
        response = self.request(*self.form())
        page = self.request(ACCOUNT)
        area = page.select_one(".portlet-myLoans, [id^='p_p_id_loansWicket']")
        if area and "please sign in" in area.get_text(" ", strip=True).lower():
            feedback = " ".join(
                el.get_text(" ", strip=True).lower()
                for el in response.select(".arena-feedback, .feedbackPanel")
            )
            if any(word in feedback for word in ("incorrect", "invalid", "wrong")):
                raise InvalidLogin("Catalogue reported invalid sign-in details.")
            if any(word in feedback for word in ("blocked", "locked", "too many")):
                raise InvalidLogin("Catalogue reported an account restriction.")
            raise InvalidLogin("Loans still show the signed-out message.")
        if not area and page.select_one('form[action*="patronLogin"]'):
            raise InvalidLogin("Account page unavailable after sign-in.")
        return page

    def fetch(self):
        return parse_dates(self.overview(), details=True)
