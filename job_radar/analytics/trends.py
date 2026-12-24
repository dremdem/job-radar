"""When a share is rising or falling: one rule for every section that compares a period
with the ones before it.

``earlier`` gives the ``PREVIOUS`` periods before a period; ``compare`` takes the count of
one thing in the period, the size of the period and the same pair for each earlier period,
and gives a ``Trend``: the share in the period before, the average share over the earlier
periods that had anything to count, and whether the share now is rising or falling against
that average. Shares are compared, not counts, so an unfinished period can be read against
whole ones; ``MIN`` keeps a couple of vacancies from making a trend in either direction.
Used by Who is wanted (``analytics.titles``) and Technologies
(``analytics.technologies``). See docs/analytics.md#trend.

Usage:
    import job_radar.analytics.trends as analytics_trends
"""

import dataclasses
import statistics

import job_radar.analytics.periods as analytics_periods

# How many periods before this one the average is taken over.
PREVIOUS = 4
# Rising: the share is at least this many times the average before. Falling: at most the
# average divided by it.
FACTOR = 1.5
# Rising stands on at least this many vacancies of the period; falling needs the average
# share to stand for at least as many of them.
MIN = 3


@dataclasses.dataclass(frozen=True)
class Trend:
    """How the share of one thing stands against the periods before; shares in %."""

    # in the period before; ``None`` when it had nothing to take a share of
    before: float | None
    # over the earlier periods that had; ``None`` when none had
    average: float | None
    rising: bool
    falling: bool


def share(count: int, total: int) -> float:
    """``count`` in % of ``total``, to one decimal; 0 of nothing."""
    return round(100 * count / total, 1) if total else 0.0


def earlier(period: analytics_periods.Period) -> list[analytics_periods.Period]:
    """The ``PREVIOUS`` periods before this one, the nearest first; none for a run of days
    that is not a period of the settings."""
    length = analytics_periods.length_of(period)
    found: list[analytics_periods.Period] = []
    while length and len(found) < PREVIOUS:
        found.append(analytics_periods.previous(length, found[-1] if found else period))
    return found


def compare(count: int, total: int, before: list[tuple[int, int]]) -> Trend:
    """The trend of a thing counted ``count`` times among the ``total`` of the period.
    ``before`` is (count, total) per earlier period, the nearest first."""
    shares = [100 * n / size for n, size in before if size]
    if not shares:
        return Trend(None, None, False, False)
    average = statistics.fmean(shares)
    now = 100 * count / total if total else 0.0
    rising = count >= MIN and now >= FACTOR * average and now > average
    # what the average share would be in vacancies of this period
    expected = average * total / 100
    falling = expected >= MIN and now * FACTOR <= average
    last = share(*before[0]) if before[0][1] else None
    return Trend(last, round(average, 1), rising, falling)
