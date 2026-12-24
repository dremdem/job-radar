"""Tests for the CV read by code: the file and its version, the rules of the check on the
Profile page and the comparison with the profile (docs/cv.md). Every CV here is invented.
"""

import re

import job_radar.config as config
import job_radar.profile.cv as profile_cv
import job_radar.profile.stack as profile_stack
import job_radar.web.context as web_context

GOOD = """# Alex Example

## Summary

Backend developer, eight years with Python.

## Experience

### Senior Developer, Acme (Mar 2021 - present)

- Cut the build from 40 to 6 minutes with a cache of Docker layers.
- Moved 12 services to Kubernetes, with no downtime.
- Mentored the new people of the team.

### Developer, Initech (Jan 2018 - Feb 2021)

- Wrote the billing API in FastAPI, 300 requests a second.
- Kept PostgreSQL queries under 50 ms.

## Skills

- Python, FastAPI, Postgres, Docker, Redis

## Education

- MSc, Example University (2012 - 2017)
"""


def finding(text: str, key: str) -> profile_cv.Finding:
    return next(one for one in profile_cv.check(text) if one.key == key)


def test_load_reads_the_file_with_its_version(tmp_path):
    path = tmp_path / "cv.md"
    assert profile_cv.load(None) is None
    assert profile_cv.load(path) is None
    path.write_text(GOOD)
    cv = profile_cv.load(path)
    assert cv is not None and cv.text == GOOD and cv.path == path
    assert len(cv.digest) == 12
    # the same text is the same version, another text is another one
    assert profile_cv.load(path).digest == cv.digest
    path.write_text(GOOD + "\n- One more line.\n")
    assert profile_cv.load(path).digest != cv.digest


def test_load_expands_the_home_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "cv.md").write_text(GOOD)
    cv = profile_cv.load(profile_cv.pathlib.Path("~/cv.md"))
    assert cv is not None and cv.text == GOOD


def test_a_good_cv_passes_every_rule():
    text = GOOD + "\n" + "word " * 200
    found = profile_cv.check(text)
    assert [one.key for one in found] == ["length", "sections", "dates", "numbers", "repetition"]
    assert all(one.ok for one in found), [one.text for one in found if not one.ok]


def test_words_leave_out_links_and_marks():
    text = "# Title\n\n**Bold** word, [a link](https://example.com/some/long/path) and C++.\n"
    assert profile_cv.words(text) == 7


def test_length_names_a_short_and_a_long_cv():
    short = finding(GOOD, "length")
    assert not short.ok and "under 250" in short.text
    long = finding(GOOD + "word " * 1000, "length")
    assert not long.ok and "over 900" in long.text
    fine = finding(GOOD + "word " * 300, "length")
    assert fine.ok and fine.text.startswith(f"{profile_cv.words(GOOD) + 300} words")


def test_sections_are_read_from_headings():
    kinds = [heading.kind for heading in profile_cv.headings(GOOD)]
    # the name, the two jobs: headings of no kind
    assert kinds == [None, "summary", "experience", None, None, "skills", "education"]
    assert finding(GOOD, "sections").ok


def test_sections_name_what_is_missing():
    text = GOOD.replace("## Education", "## Other").replace("## Skills", "## Things")
    found = finding(text, "sections")
    assert not found.ok and found.text == "No heading for: skills, education."
    # a summary is only noted
    noted = finding(GOOD.replace("## Summary", "## Hello"), "sections")
    assert noted.ok and "No summary" in noted.text
    none = finding("Just a paragraph of text.", "sections")
    assert not none.ok and "No headings" in none.text


def test_a_bold_line_and_other_words_are_headings_too():
    text = "**Work history**\n\n- Did a thing\n\n__Technologies:__\n\nPython\n\n# Образование\n"
    kinds = [heading.kind for heading in profile_cv.headings(text)]
    assert kinds == ["experience", "skills", "education"]


def test_a_long_heading_with_a_section_word_has_no_kind():
    text = "## Experience\n\n### Lead of the developer tools team at Acme\n\n- Did a thing\n"
    assert [heading.kind for heading in profile_cv.headings(text)] == ["experience", None]
    # ... so its bullets still belong to the experience
    assert profile_cv.bullets(text) == ["Did a thing"]


def test_bullets_of_the_experience_only():
    found = profile_cv.bullets(GOOD)
    assert len(found) == 5
    assert found[0].startswith("Cut the build") and found[-1].startswith("Kept PostgreSQL")


def test_a_heading_of_the_same_level_ends_the_experience():
    text = (
        "## Experience\n\n### Developer, Acme\n\n- Built a thing\n\n"
        "## Projects\n\n- A side project\n\n## Experience abroad\n\n- Worked in Spain\n"
    )
    assert profile_cv.bullets(text) == ["Built a thing", "Worked in Spain"]
    # jobs written as bold lines stay inside an experience opened by a bold line
    bold = "**Experience**\n\n**Developer, Acme**\n\n- Built a thing\n\n**Skills**\n\n- Python\n"
    assert profile_cv.bullets(bold) == ["Built a thing"]


def test_bullets_join_their_continuation_lines_and_fall_back_to_the_whole_file():
    text = "- First line\n  goes on here\n- Second\n\nA paragraph.\n* Third\n"
    assert profile_cv.bullets(text) == ["First line goes on here", "Second", "Third"]


def test_dates_are_read_as_ranges():
    found = profile_cv.ranges(GOOD)
    assert [(one.start, one.end) for one in found] == [
        ((2021, 3), None),
        ((2018, 1), (2021, 2)),
        ((2012, None), (2017, None)),
    ]
    more = profile_cv.ranges("03/2019 \u2013 11/2020, 2015 to 2016, June 2010 \u2014 now")
    assert [(one.start, one.end) for one in more] == [
        ((2019, 3), (2020, 11)),
        ((2015, None), (2016, None)),
        ((2010, 6), None),
    ]


def test_dates_rule():
    assert not finding("## Experience\n\nNo dates at all.", "dates").ok
    one_way = "Acme (Mar 2021 - present)\nInitech (Jan 2018 - Feb 2021)\n"
    found = finding(one_way, "dates")
    assert found.ok and found.text == "2 date ranges in the experience, written one way."
    mixed = finding(one_way + "Globex (2015 - 2017)\n", "dates")
    assert not mixed.ok and "2 with a month, 1 with years only" in mixed.text
    backwards = finding("Acme (Mar 2021 - Jan 2020)\n", "dates")
    assert not backwards.ok and backwards.examples == ("Mar 2021 - Jan 2020",)


def test_dates_rule_reads_the_experience_only():
    # the education usually has years only: that is no second way of writing dates
    assert finding(GOOD, "dates").ok
    assert len(profile_cv.ranges(profile_cv.experience(GOOD))) == 2


def test_numbers_in_bullets():
    assert profile_cv.has_number("Cut the build from 40 to 6 minutes")
    assert profile_cv.has_number("Saved $2M a year") and profile_cv.has_number("3x faster")
    assert profile_cv.has_number("Raised coverage to 85%")
    # a digit of a name, or a year, is no number
    assert not profile_cv.has_number("Moved the files to S3 and EC2 with k8s")
    assert not profile_cv.has_number("Joined in 2021")
    assert not profile_cv.has_number("Mentored the new people")


def test_numbers_rule_lists_the_bullets_without_one():
    found = finding(GOOD, "numbers")
    assert found.ok and found.text == "4 of 5 bullets of the experience have a number."
    assert found.examples == ("Mentored the new people of the team.",)
    text = "## Experience\n\n- Built things\n- Fixed things\n- Cut costs by 30%\n"
    low = finding(text, "numbers")
    assert not low.ok and low.text == "1 of 3 bullets of the experience has a number."
    assert low.examples == ("Built things", "Fixed things")
    nothing = finding("## Experience\n\nA paragraph.\n", "numbers")
    assert nothing.ok and "No bullets" in nothing.text


def test_a_long_example_is_cut():
    text = "## Experience\n\n- " + "word " * 60 + "\n"
    (example,) = finding(text, "numbers").examples
    assert len(example) <= profile_cv.EXAMPLE_LENGTH and example.endswith("...")


def test_repetition_rule():
    assert finding(GOOD, "repetition").ok
    text = (
        "## Experience\n\n- Developed a thing\n- developed another\n- Developed a third\n"
        "- Led a team\n- Led a project\n"
    )
    found = finding(text, "repetition")
    assert not found.ok and found.text == "Bullets start with the same word: Developed (3)."


def test_names_looks_as_the_dictionary_does():
    # an alias of the dictionary entry counts
    assert profile_cv.names(GOOD, "PostgreSQL") and profile_cv.names(GOOD, "Postgres")
    assert profile_cv.names(GOOD, "python") and not profile_cv.names(GOOD, "Kafka")
    # a name the dictionary does not have: a whole word, in any case
    assert profile_cv.names(GOOD, "billing api") and not profile_cv.names(GOOD, "bill")


def test_against_the_profile():
    profile = profile_stack.Profile(
        known=["Python", "Postgres", "Kafka", "Team leadership"],
        learnable=["Kubernetes"],
    )
    found = profile_cv.against_profile(GOOD, profile)
    assert found.missing == ["Kafka", "Team leadership"]
    # technologies of the stack catalogue the CV names and the profile does not call known;
    # Docker is in the dictionary and not in the catalogue, so it costs nothing
    assert found.unlisted == [("Kubernetes", "learnable"), ("Redis", "unknown")]


def test_against_the_profile_leaves_out_what_the_stack_check_never_asks():
    # Git is in the dictionary and not in the catalogue: no gap, nothing to list
    found = profile_cv.against_profile("Python, Git and Redis.", profile_stack.Profile())
    assert found.unlisted == [("Redis", "unknown")]
    # ... unless the profile itself lists it as learnable or as a blocker
    profile = profile_stack.Profile(blockers=["Git"])
    assert profile_cv.against_profile("Python and Git.", profile).unlisted == [("Git", "blocker")]


def block(page: str) -> str:
    return re.search(r'<section id="cv-check".*?</section>', page, re.DOTALL)[0]


def test_profile_page_says_when_no_cv_is_set_or_found(client, cv_path, tmp_path):
    # the path of the settings names a file that is not there
    found = block(client.get("/profile").text)
    assert 'id="cv-missing"' in found and str(cv_path) in found
    assert 'id="cv-rules"' not in found
    # no path at all
    settings = config.Settings(profile=tmp_path / "profile.yaml", cv_path=None)
    assert web_context.cv_context(settings) == {"configured": False}


def test_profile_page_shows_the_check(client, cv_path):
    cv_path.write_text(GOOD)
    found = block(client.get("/profile").text)
    assert 'id="cv-missing"' not in found
    assert str(cv_path) in found and profile_cv.load(cv_path).digest in found
    assert f"{profile_cv.words(GOOD)} words" in found
    rules = re.findall(r'data-rule="(\w+)" data-ok="(\w+)"', found)
    assert rules == [
        ("length", "no"),
        ("sections", "yes"),
        ("dates", "yes"),
        ("numbers", "yes"),
        ("repetition", "yes"),
    ]
    # the bullet without a number is listed under its rule
    assert "Mentored the new people of the team." in found
    # no profile yet: nothing to compare with
    assert 'id="cv-no-profile"' in found and 'id="cv-known-missing"' not in found


def test_profile_page_compares_the_cv_with_the_profile(client, cv_path, profile_path):
    cv_path.write_text(GOOD)
    profile_path.write_text("known: [Python, Kafka]\nlearnable: [Kubernetes]\n")
    found = block(client.get("/profile").text)
    missing = re.search(r'id="cv-known-missing".*?</p>', found, re.DOTALL)[0]
    assert "Kafka" in missing and "Python" not in missing
    unlisted = re.search(r'id="cv-unlisted".*?</p>', found, re.DOTALL)[0]
    assert "Kubernetes" in unlisted and "learnable" in unlisted
    assert "Redis" in unlisted and "FastAPI" not in unlisted


def test_profile_page_shows_the_check_after_a_save_too(client, cv_path):
    cv_path.write_text(GOOD)
    page = client.post("/profile", data={"known": "Python\nKafka"}).text
    found = block(page)
    assert "Kafka" in re.search(r'id="cv-known-missing".*?</p>', found, re.DOTALL)[0]


def test_an_agreeing_cv_and_profile_say_so(client, cv_path, profile_path):
    cv_path.write_text("# Alex\n\nPython and FastAPI.\n")
    profile_path.write_text("known: [Python, FastAPI]\n")
    found = block(client.get("/profile").text)
    assert 'id="cv-agrees"' in found
    assert 'id="cv-known-missing"' not in found and 'id="cv-unlisted"' not in found
