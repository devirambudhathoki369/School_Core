"""Days for licensing: stored as AD dates, spoken in BS.

A school's year, its fees and its licence are all BS, so the API takes and
gives "2083-08-22"; the database keeps real dates so it can compare them and
refuse overlaps.
"""

import re
from datetime import date, timedelta

from nepali_datetime import date as ndate

from main.methods.nepaliDatetime import days_in_bs_month, npt_now

_BS = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$")


class BadDate(ValueError):
    pass


def today():
    """Today by Nepal's clock, as an AD date (the server runs in UTC)."""
    return npt_now().date()


def to_ad(value):
    """A BS "YYYY-MM-DD" as an AD date. BadDate if it is not one."""
    match = _BS.match(str(value or ""))
    if not match:
        raise BadDate(f"{value!r} is not a BS date (YYYY-MM-DD).")
    try:
        return ndate(*(int(part) for part in match.groups())).to_datetime_date()
    except (ValueError, OverflowError, KeyError, IndexError):
        raise BadDate(f"{value} is not a day of the BS calendar.")


def to_bs(value):
    """An AD date as BS "YYYY-MM-DD"; None stays None."""
    if value is None:
        return None
    return str(ndate.from_datetime_date(value))


def term_end(starts_on, months):
    """The last day of a term of `months` BS months that starts on `starts_on`
    (AD): the same day of the month `months` on, less a day. Baisakh 1 for 12
    months ends on the last of Chaitra; Jestha 32 for one month ends on the
    last of Asar, whichever length that year gives it."""
    start = ndate.from_datetime_date(starts_on)
    month0 = start.month - 1 + months
    year, month = start.year + month0 // 12, month0 % 12 + 1
    try:
        length = days_in_bs_month(year, month)
        if start.day > length:  # that month has no such day: it ends on its last
            return ndate(year, month, length).to_datetime_date()
        return ndate(year, month, start.day).to_datetime_date() - timedelta(days=1)
    except (ValueError, OverflowError, KeyError, IndexError):
        raise BadDate("That term runs past the BS calendar this server knows.")


def trial_end(starts_on, days):
    return starts_on + timedelta(days=days - 1)


def day_after(value: date):
    return value + timedelta(days=1)
