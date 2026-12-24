"""Who the user is: where they live and what they know.

``home`` reads the home country and its regions, ``stack`` holds the technology
catalogue and the user's ``Profile`` (data/profile.yaml), ``skills`` the dictionary of
everything a vacancy can ask for (skills.yaml), which the catalogue is a part of.
Scoring, the local model and Claude's prompt read the user from here. See
docs/settings.md and docs/skills.md.

Usage:
    import job_radar.profile as profile
"""
