"""Analytics: numbers about the search, one report per period.

``periods`` holds the calendar periods and the period setting, ``reports`` the registry
of sections and the stored reports, ``totals`` what happened in a period, ``dynamics``
the same numbers over the last periods, ``vacancies`` how far its vacancies went,
``sources`` the same per source, ``ignore_reasons`` why they were dropped,
``applications`` what became of its applications, ``calibration`` whether the scores
predicted it, ``titles`` who is wanted, by what the titles of its vacancies say,
``technologies`` what their descriptions ask for and ``learning`` what of it is worth
learning, with ``advice``, the conclusion Claude writes on it once a period is over,
and ``cv`` what of it the text of the CV does not name, with ``cv_advice``, what Claude
would change in the CV; ``trends`` is the rule of a rising and a falling share. See
docs/analytics.md.

Usage:
    import job_radar.analytics as analytics
"""
