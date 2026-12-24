"""Tests for job_radar.profile.titles: the role, seniority and main language of real title
shapes from every source, and the checks of the rules file (docs/analytics.md#titles).
"""

import pytest

import job_radar.profile.titles as profile_titles


@pytest.mark.parametrize(
    ("title", "role", "seniority", "language"),
    [
        # alert mail and board shapes
        ("Senior Software Engineer", "software", "senior", None),
        ("Senior Backend Engineer (Python)", "backend", "senior", "Python"),
        ("Python Developer", "backend", None, "Python"),
        ("Senior Python Developer - Remote", "backend", "senior", "Python"),
        ("Backend Software Engineer, Payments", "backend", None, None),
        ("Software Engineer, Backend", "backend", None, None),
        ("Software Engineer - Python / Django", "backend", None, "Python"),
        ("Staff Software Engineer", "software", "staff", None),
        ("Principal Software Engineer (Go)", "software", "principal", "Go"),
        ("Software Engineer II", "software", "middle", None),
        ("Sr. Software Engineer", "software", "senior", None),
        ("Founding Engineer", "software", None, None),
        ("Product Engineer", "software", None, None),
        # the tail does not outvote the role phrase
        ("Senior Python Developer (AI agents)", "backend", "senior", "Python"),
        ("Senior Backend Engineer, AI Platform", "backend", "senior", None),
        ("Python Engineer | Data Platform | Remote", "backend", None, "Python"),
        # ... but names the role when the phrase is only "engineer"
        ("Software Engineer, AI", "ml_ai", None, None),
        ("Senior Software Engineer - Data Platform", "data_engineer", "senior", None),
        ("Software Engineer (Full Stack)", "fullstack", None, None),
        ("Remote: Senior Platform Engineer", "devops_platform", "senior", None),
        # the one that stands first
        ("AI Backend Engineer", "ml_ai", None, None),
        ("Backend AI Engineer", "backend", None, None),
        ("Full Stack AI Engineer", "fullstack", None, None),
        ("Python AI Engineer", "ml_ai", None, "Python"),
        ("Python Data Engineer", "data_engineer", None, "Python"),
        ("ML Engineer / Data Scientist", "ml_ai", None, None),
        # AI and data
        ("AI Engineer", "ml_ai", None, None),
        ("Senior AI/ML Engineer", "ml_ai", "senior", None),
        ("Applied AI Engineer", "ml_ai", None, None),
        ("Machine Learning Engineer", "ml_ai", None, None),
        ("Agentic AI Developer", "ml_ai", None, None),
        ("LLM Engineer", "ml_ai", None, None),
        ("GenAI Engineer", "ml_ai", None, None),
        ("Senior Data Engineer", "data_engineer", "senior", None),
        ("Analytics Engineer", "data_engineer", None, None),
        ("Data Scientist", "data_science", None, None),
        ("AI Research Engineer", "ml_ai", None, None),
        # strong rules win wherever they stand
        ("Forward Deployed Engineer", "forward_deployed", None, None),
        ("AI Forward Deployed Engineer", "forward_deployed", None, None),
        ("Senior Forward Deployed Engineer (FDE), AWS", "forward_deployed", "senior", None),
        ("AI Trainer - Python Coding Expert", "trainer", None, "Python"),
        ("Engineering Manager, Backend", "management", "lead", None),
        ("Head of Engineering", "management", "lead", None),
        ("Team Lead Python", "management", "lead", "Python"),
        ("Solutions Architect", "solutions", None, None),
        ("Senior Solutions Engineer", "solutions", "senior", None),
        ("Technical Product Manager", "product", "lead", None),
        # the other roles
        ("DevOps Engineer", "devops_platform", None, None),
        ("Site Reliability Engineer", "devops_platform", None, None),
        ("Senior Platform Engineer", "devops_platform", "senior", None),
        ("Cloud Engineer", "devops_platform", None, None),
        ("Security Engineer", "security", None, None),
        ("QA Automation Engineer", "qa", None, None),
        ("SDET", "qa", None, None),
        ("Automation Engineer", "automation", None, None),
        ("Integration Engineer", "automation", None, None),
        ("Fullstack Developer", "fullstack", None, None),
        ("Full-Stack Engineer (React + Python)", "fullstack", None, "JavaScript"),
        ("Frontend Developer", "frontend", None, None),
        ("React Developer", "frontend", None, "JavaScript"),
        # the skills dictionary reads iOS as Swift
        ("iOS Developer", "mobile", None, "Swift"),
        ("Software Architect", "architect", None, None),
        ("Data Analyst", "analyst", None, None),
        # seniority words
        ("Junior Python Developer", "backend", "junior", "Python"),
        ("Middle+ Python Developer", "backend", "middle", "Python"),
        ("Mid-Level Backend Engineer", "backend", "middle", None),
        ("Senior/Lead Python Developer", "backend", "lead", "Python"),
        ("Lead Python Developer", "backend", "lead", "Python"),
        ("Tech Lead (Python)", "backend", "lead", "Python"),
        ("Senior Staff Engineer", "software", "staff", None),
        ("Python Developer Intern", "backend", "intern", "Python"),
        # languages
        ("Golang Developer", "backend", None, "Go"),
        ("Java Developer", "backend", None, "Java"),
        ("Backend Engineer TypeScript/Python/C# Remote", "backend", None, "TypeScript"),
        ("Django Developer", "backend", None, "Python"),
        ("Senior FastAPI Engineer", "backend", "senior", "Python"),
        ("Data Engineer (SQL, Python)", "data_engineer", None, "Python"),
        # Russian titles
        ("Python-разработчик", "backend", None, "Python"),
        ("Python разработчик (Middle+)", "backend", "middle", "Python"),
        ("Ведущий разработчик Python", "backend", "lead", "Python"),
        ("Старший backend-разработчик", "backend", "senior", None),
        ("Бэкенд-разработчик", "backend", None, None),
        ("ML-инженер", "ml_ai", None, None),
        ("Инженер данных", "data_engineer", None, None),
        ("Разработчик ИИ-агентов", "ml_ai", None, None),
        ("Fullstack-разработчик", "fullstack", None, None),
        ("Программист", "software", None, None),
        ("Инженер по автоматизации", "automation", None, None),
        ("Руководитель разработки", "management", "lead", None),
        ("Системный аналитик", "analyst", None, None),
        # other languages of the boards
        ("Softwareentwickler Python (m/w/d)", "backend", None, "Python"),
        ("Desarrollador/a Backend", "backend", None, None),
        ("Développeur Python", "backend", None, "Python"),
        ("AIエンジニア", "software", None, None),
        # nothing a rule knows
        ("Specialist", "other", None, None),
        ("Member of Technical Staff", "other", "staff", None),
        ("", "other", None, None),
    ],
)
def test_real_title_shapes(title, role, seniority, language):
    assert profile_titles.parse(title) == profile_titles.Title(role, seniority, language)


def test_every_role_and_level_has_a_label():
    assert list(profile_titles.ROLES)[-1] == profile_titles.OTHER
    assert profile_titles.ROLES["ml_ai"] == "ML / AI Engineer"
    assert list(profile_titles.LEVELS) == [
        "intern",
        "junior",
        "middle",
        "senior",
        "lead",
        "staff",
        "principal",
    ]
    assert {rule.key for rule in profile_titles.RULES.rules} | {"other"} == set(
        profile_titles.ROLES
    )


def test_words_inside_other_words_are_not_roles():
    # "sre" and "lead" inside words, "ai" inside a name
    assert profile_titles.parse("Pressure Vessel Specialist").role == "other"
    assert profile_titles.parse("Misleading Claims Reviewer").seniority is None
    assert profile_titles.parse("Maintenance Specialist").role == "other"


RULES_FILE = """
roles: {backend: Backend, software: Software}
rules:
  - {role: backend, pattern: 'back[\\s-]?end'}
  - {role: software, strength: generic, pattern: 'engineer'}
seniority:
  - {key: senior, label: Senior, pattern: 'senior'}
"""


def test_load_reads_a_rules_file(tmp_path):
    path = tmp_path / "titles.yaml"
    path.write_text(RULES_FILE)
    rules = profile_titles.load(path)
    assert profile_titles.parse("Senior Backend Engineer", rules) == profile_titles.Title(
        "backend", "senior", None
    )
    assert profile_titles.parse("Engineer", rules).role == "software"
    assert profile_titles.parse("Painter", rules).role == "other"


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("role: backend, pattern", "role: frontend, pattern", "frontend: not one of the roles"),
        ("strength: generic", "strength: loud", "unknown strength 'loud'"),
        ("pattern: 'engineer'", "pattern: '('", "does not compile"),
        ("pattern: 'engineer'", "pattern: 'engineer', label: x", "unknown field 'label'"),
        ("software: Software}", "software: Software, qa: QA}", "qa: a role without a rule"),
        ("backend: Backend,", "other: Other, backend: Backend,", "'other' is the role"),
        (
            "seniority:\n",
            "seniority:\n  - {key: senior, label: S, pattern: 'sr'}\n",
            "senior: the seniority is listed twice",
        ),
        ("  - {role: backend, pattern: 'back[\\s-]?end'}", "  - {role: backend}", "needs 'role'"),
    ],
)
def test_load_refuses_a_file_it_cannot_use(tmp_path, old, new, message):
    assert old in RULES_FILE
    path = tmp_path / "titles.yaml"
    path.write_text(RULES_FILE.replace(old, new))
    with pytest.raises(profile_titles.TitleRulesError, match=message):
        profile_titles.load(path)
