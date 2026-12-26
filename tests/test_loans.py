"""Synthetic catalogue pages only."""

import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

from bs4 import BeautifulSoup

sys.path.append(
    str(Path(__file__).resolve().parents[1] / "custom_components" / "leicestershire_libraries")
)
from client import (
    ACCOUNT,
    Client,
    InvalidLogin,
    Unavailable,
    display_author,
    failure_reason,
    parse_dates,
    renewal_terms,
    renewal_url,
)
from model import POLL_HOURS, grouped, poll_hours, reading, scheduled_hour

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


class Schedule(TestCase):
    def test_legacy_options_round_up(self):
        for value in range(1, 25):
            expected = min(h for h in POLL_HOURS if h >= value)
            self.assertEqual(poll_hours(value), expected)
            self.assertEqual(poll_hours(str(value)), expected)

    def test_midnight_alignment_in_winter_and_summer(self):
        for month, offset in ((1, 0), (7, 1)):
            for hours in POLL_HOURS:
                start = datetime(2027, month, 2, tzinfo=UTC) - timedelta(hours=offset)
                slots = [
                    i for i in range(1440) if scheduled_hour(start + timedelta(minutes=i), hours)
                ]
                expected = [h * 60 for h in range(0, 24, hours) if h not in (3, 4, 5)]
                self.assertEqual(slots, expected)

    def test_clock_changes(self):
        for month, day, length in ((3, 28, 23), (10, 31, 25)):
            start = datetime(2027, month, day, tzinfo=UTC) - timedelta(hours=int(month == 10))
            times = [start + timedelta(hours=h) for h in range(length)]
            self.assertEqual(sum(scheduled_hour(t, 1) for t in times), length - 3)
            self.assertEqual(sum(scheduled_hour(t, 2) for t in times), 11)
            self.assertEqual(sum(scheduled_hour(t, 24) for t in times), 1)


class Catalogue(TestCase):
    def test_safe_failure_categories(self):
        client = Client("example", "example")
        client.session = Mock()
        for error, reason in [
            (HTTPError(ACCOUNT, 503, "private", {}, None), "http_503"),
            (URLError(TimeoutError("private")), "timeout"),
            (TimeoutError("private"), "timeout"),
            (URLError("private"), "connection_error"),
        ]:
            with self.subTest(reason=reason):
                client.session.open.side_effect = error
                with self.assertRaises(Unavailable) as caught:
                    client.request(ACCOUNT)
                self.assertEqual(failure_reason(caught.exception), reason)
        self.assertEqual(failure_reason(InvalidLogin("private")), "sign_in_required")
        self.assertEqual(failure_reason(Unavailable("private")), "unexpected_catalogue_response")
        self.assertEqual(failure_reason(ValueError("private")), "unexpected_error")

    def test_decisions(self):
        for flag, msg, expected in [
            ("true", "Remaining renewals 5 Renewal charge £0.00", ("renewable", "free")),
            (
                "true",
                "Remaining renewals 5 Renewal charge £1.00",
                ("needs_checking", "charge_applies"),
            ),
            ("true", "Remaining renewals 5", ("needs_checking", "missing_terms")),
            ("false", "Not renewable Renewed today", ("temporary", "renewed_today")),
            ("false", "Not renewable Loaned today", ("temporary", "loaned_today")),
            ("false", "Not renewable Reserved by another borrower", ("must_return", "reserved")),
            ("false", "Remaining renewals 0", ("must_return", "limit_reached")),
            (
                "true",
                "Remaining renewals 0 Renewal charge £0.00",
                ("needs_checking", "conflicting_status"),
            ),
            ("false", "Not renewable", ("needs_checking", "unconfirmed_restriction")),
        ]:
            with self.subTest(msg=msg):
                p = table()
                p.tr["class"] = ["arena-renewal-" + flag]
                cell = p.new_tag("td", attrs={"class": "arena-renewal-status"})
                cell.string = msg
                p.tr.append(cell)
                b = parse_dates(p, details=True)[0]
                self.assertEqual((b["renewal_decision"], b["renewal_reason"]), expected)

    def test_only_individual_link(self):
        p = table()
        button = p.new_tag("input", attrs={"type": "submit", "value": "Renew"})
        p.tr.append(button)
        path = "?wicket%3Ainterface=loansCheckboxGroup%3A0%3ArenewLoan"
        for bad in (
            "https://example.org/" + path,
            path.replace("renewLoan", "renewAll"),
            "/invalid" + path,
        ):
            button["onclick"] = f"window.location.href='{bad}'; return false;"
            with self.assertRaises(Unavailable):
                renewal_url(p, 0)
        button["onclick"] = f"window.location.href='{path}'; return false;"
        self.assertEqual(renewal_url(p, 0), ACCOUNT + path)
        client = Client("example", "example")
        client.request = Mock(side_effect=[TimeoutError(), p])
        self.assertIs(client.renew_one(p, 0), p)
        self.assertEqual(client.request.call_count, 2)
        client.request.assert_called_with(ACCOUNT)
        other = table().tr
        other.append(BeautifulSoup(str(button), "html.parser").input)
        p.table.append(other)
        with self.assertRaises(Unavailable):
            renewal_url(p, 0)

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

    def test_renewal_terms(self):
        for message, expected in [
            (None, (None, None)),
            ("Not renewable Renewed today", (None, None)),
            ("Remaining renewals 5 Renewal charge                £0.00", (5, 0.0)),
            ("Renewal charge: £1.25 Remaining renewals: 0", (0, 1.25)),
            ("Remaining renewals 4", (4, None)),
            ("Renewal charge £\xa00.50", (None, 0.50)),
            ("Remaining renewals 1 Renewal charge unavailable", (1, None)),
            ("Renewal charge £0.001", (None, None)),
            ("Renewal charge £0.00 Renewal charge £2.00", (None, None)),
            ("Remaining renewals 3 Remaining renewals 2", (None, None)),
        ]:
            with self.subTest(message=message):
                self.assertEqual(renewal_terms(message), expected)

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
        other.append(
            BeautifulSoup(
                '<td class="arena-renewal-status"><span>Remaining renewals 4</span>'
                '<span class="arena-renewal-status-charge">Renewal charge £0.00</span></td>',
                "html.parser",
            ).td
        )
        p.table.append(other)
        rows = parse_dates(p, details=True)
        for household in (False, True):
            for key in ("loans", "due_soon"):
                _, attrs = reading(key, {"A": rows}, TODAY, 7, household)
                first, second = attrs["books"]
                self.assertIs(first["renewable"], False)
                self.assertEqual(first["renewal_status"], "Not renewable today")
                self.assertIs(second["renewable"], True)
                self.assertIsNone(first["renewals_remaining"])
                self.assertIsNone(first["renewal_charge"])
                self.assertEqual(
                    second["renewal_status"], "Remaining renewals 4 Renewal charge £0.00"
                )
                self.assertEqual(second["renewals_remaining"], 4)
                self.assertEqual(second["renewal_charge"], 0.0)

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
