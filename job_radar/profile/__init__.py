"""Who the user is: where they live and what they know.

``home`` reads the home country and its regions, ``stack`` holds the technology
catalogue and the user's ``Profile`` (data/profile.yaml), ``skills`` the dictionary of
everything a vacancy can ask for (skills.yaml), which the catalogue is a part of,
``titles`` the rules that read a vacancy title into role, seniority and language
(titles.yaml). Scoring, the local model and Claude's prompt read the user from here.
See docs/settings.md, docs/skills.md and docs/analytics.md#titles.

Usage:
    import job_radar.profile as profile
"""
