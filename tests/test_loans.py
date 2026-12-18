"""Synthetic catalogue pages only."""

import sys
from datetime import date, timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from bs4 import BeautifulSoup

sys.path.append(
    str(Path(__file__).resolve().parents[1] / "custom_components" / "leicestershire_libraries")
)
from client import Client, InvalidLogin, Unavailable, display_author, parse_dates
from model import grouped, reading

TODAY = date(2030, 12, 28)


def page(text):
    return BeautifulSoup(
        '<div class="arena-login-greeting">Signed in</div><div class="portlet-myLoans">'
        + text
        + "</div>",
        "html.parser",
    )


def table(value="28/12/30"):
    return page(f"""<table class="arena-renewal-table"><tr id="loan-row-id-1">
        <td class="arena-renewal-loan"><span class="arena-record-title"><a href="/results?session=discard">Example</a></span>
        <span class="arena-record-id">123</span></td>
        <td class="arena-renewal-date"><span class="arena-renewal-date-value">{value}</span></td></tr></table>""")


def item(offset, title="Example"):
    return dict(due_date=TODAY + timedelta(days=offset), title=title)


class Catalogue(TestCase):
    def test_record(self):
        record = parse_dates(table(), details=True)[0]
        self.assertEqual(record["title"], "Example")
        self.assertEqual(record["due_date"], TODAY)
        self.assertIsNone(record["author"])
        self.assertIsNone(record["author_raw"])
        self.assertNotIn("session", record["catalogue_url"])
        self.assertIn("123", record["catalogue_url"])

    def test_renewal_signals(self):
        for flag, message, expected in [
            ("", "", None),
            ("", "Check at desk", None),
            ("", "Renewable", True),
            ("", "Not renewable today", False),
            ("arena-renewal-true", "", True),
            ("arena-renewal-false", "", False),
            ("arena-renewal-true", "Not renewable", None),
            ("arena-renewal-false", "Renewable", None),
        ]:
            with self.subTest(flag=flag, message=message):
                p = table()
                p.tr["class"] = [flag]
                if message:
                    cell = p.new_tag("td", attrs={"class": "arena-renewal-status"})
                    cell.string = message
                    p.tr.append(cell)
                book = parse_dates(p, details=True)[0]
                self.assertIs(book["renewable"], expected)
                self.assertEqual(book["renewal_status"], message or None)

    def test_renewal_per_loan(self):
        p = table()
        p.tr.append(
            BeautifulSoup(
                '<td class="arena-renewal-status arena-renewal-false">'
                "<span>Not renewable</span> <span>today</span></td>",
                "html.parser",
            ).td
        )
        other = table().tr
        other["id"] = "loan-row-id-2"
        other["class"] = ["arena-renewal-true"]
        p.table.append(other)
        rows = parse_dates(p, details=True)
        for household in (False, True):
            for key in ("loans", "due_soon"):
                _, attrs = reading(key, {"A": rows}, TODAY, 7, household)
                first, second = attrs["books"]
                self.assertIs(first["renewable"], False)
                self.assertEqual(first["renewal_status"], "Not renewable today")
                self.assertIs(second["renewable"], True)
                self.assertIsNone(second["renewal_status"])

    def test_author_formats(self):
        for raw, expected in [
            ("Vale, Lee, artist.", "Lee Vale"),
            ("Hill, Beth, author.", "Beth Hill"),
            ("Author: Lake, Fern.", "Fern Lake"),
            ("North, Jane, 1980- author.", "Jane North"),
            ("West, Sam, 1910–1999, illustrator.", "Sam West"),
            ("O’Neil, A. B.", "A. B. O’Neil"),
            ("Jean-Luc River", "Jean-Luc River"),
            ("A Studio, Ltd.", "A Studio, Ltd"),
            ("North, A.; South, B.", "North, A.; South, B."),
            ("", None),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(display_author(raw), expected)

    def test_author_in_account_and_household(self):
        p = table()
        raw = "Vale, Lee, 1980- author."
        author = p.new_tag("span", attrs={"class": "arena-record-author"})
        author.string = raw
        p.td.append(author)
        rows = parse_dates(p, details=True)
        for household in (False, True):
            _, attrs = reading("loans", {"A": rows}, TODAY, 7, household)
            book = attrs["books"][0]
            self.assertEqual(book["author"], "Lee Vale")
            self.assertEqual(book["author_raw"], raw)

    def test_empty(self):
        p = page("<h2>My loans</h2>No loans available")
        self.assertEqual(parse_dates(p), ())
        p.div.decompose()
        with self.assertRaises(Unavailable):
            parse_dates(p)

    def test_incomplete(self):
        for p in (
            table("31/02/30"),
            table(""),
            page(""),
            page("Please sign in"),
            page("No loans available due to an outage"),
        ):
            with self.assertRaises(Unavailable):
                parse_dates(p, details=True)

    def test_missing_title(self):
        p = table()
        p.select_one(".arena-record-title").decompose()
        with self.assertRaises(Unavailable):
            parse_dates(p, details=True)

    def test_multiple_pages(self):
        p = table()
        p.select_one(".portlet-myLoans").append(p.new_tag("a", rel="next"))
        with self.assertRaises(Unavailable):
            parse_dates(p)

    def test_session(self):
        client = Client("example", "example")
        client.cookies = Mock()
        client.request = Mock(return_value=table())
        self.assertEqual(len(client.fetch()), 1)
        client.request.assert_called_once()

    def test_no_retry(self):
        client = Client("example", "example")
        client.form = Mock(return_value=("example", {}))
        client.request = Mock(return_value=page("Please sign in"))
        with self.assertRaises(InvalidLogin):
            client.fetch()
        client.form.assert_called_once()

    def test_external(self):
        with self.assertRaises(Unavailable):
            Client("", "").request("https://example.org/")


class Household(TestCase):
    accounts = {
        "First": [item(-1), item(0), item(7)],
        "Second": [item(7), item(8)],
        "Third": [],
    }

    def read(self, key, days=7):
        return reading(key, self.accounts, TODAY, days, True)

    def test_totals(self):
        count, attrs = self.read("loans")
        self.assertEqual(count, 5)
        self.assertEqual(attrs["accounts"], {"First": 3, "Second": 2, "Third": 0})

    def test_due(self):
        self.assertEqual(self.read("due_soon")[0], 3)
        self.assertEqual(self.read("due_soon", 1)[0], 1)
        self.assertEqual(self.read("overdue")[0], 1)

    def test_next(self):
        val, attrs = self.read("next_return")
        self.assertEqual(val, TODAY - timedelta(days=1))
        self.assertEqual(attrs["days_remaining"], -1)

    def test_empty(self):
        self.assertIsNone(reading("next_return", {"A": []}, TODAY, 7, False)[0])
        self.assertEqual(list(grouped({"A": []}, TODAY)), [])

    def test_calendar(self):
        events = list(grouped(self.accounts, TODAY))
        self.assertEqual(len(events), 4)
        self.assertEqual(events[2][1], "2 library books due")
        self.assertIn("First (1)", events[2][2])
        self.assertIn("Second (1)", events[2][2])

    def test_account(self):
        _, attrs = reading("loans", {"A": [item(2)]}, TODAY, 7, False)
        self.assertNotIn("account", attrs["books"][0])
