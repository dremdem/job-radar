"""Tests for job_radar.profile.skills: the dictionary file loads, finds what it should in
real wording and nothing in look-alikes, and the stack catalogue built from it is the one
the gap checks always had (docs/skills.md#the-dictionary).
"""

import paths
import pytest

import job_radar.profile.skills as profile_skills
import job_radar.profile.stack as profile_stack

# The catalogue as it was written in profile/stack.py before the dictionary: name,
# pattern, what the model is told, case-sensitive. The gap checks and /skills must keep
# giving the same answers, so this list changes only on purpose.
CATALOGUE = [
    ("Go", "\\bGo\\b(?![!-])|(?i:\\bgolang\\b)", "the Go / Golang programming language", True),
    ("Java", "\\bJava\\b(?!\\s*Script)", "the Java programming language", False),
    ("Kotlin", "(?<![\\w.])Kotlin(?![\\w#+])", "the Kotlin programming language", False),
    ("Scala", "(?<![\\w.])Scala(?![\\w#+])", "the Scala programming language", False),
    ("Rust", "\\bRust\\b", "the Rust programming language", True),
    ("C++", "(?<!\\w)C\\+\\+", "the C++ programming language", False),
    ("C#", "(?<!\\w)C#|\\.NET\\b", "the C# / .NET platform", False),
    ("Ruby", "\\bRuby\\b|\\bRails\\b", "the Ruby language / Ruby on Rails", False),
    ("PHP", "\\bPHP\\b", "the PHP language", False),
    ("Node.js", "\\bNode(\\.?js)?\\b", "Node.js on the backend", False),
    ("Elixir", "(?<![\\w.])Elixir(?![\\w#+])", "the Elixir language", False),
    ("Swift", "\\bSwift\\b|\\biOS\\b", "Swift / iOS development", False),
    ("Solidity", "(?<![\\w.])Solidity(?![\\w#+])", "Solidity smart contracts", False),
    ("Vue", "\\bVue(\\.?js)?\\b", "the Vue.js framework", False),
    ("Angular", "\\bAngular\\b", "the Angular framework", False),
    ("Redis", "(?<![\\w.])Redis(?![\\w#+])", "Redis", False),
    ("Cassandra", "(?<![\\w.])Cassandra(?![\\w#+])", "Apache Cassandra", False),
    ("DynamoDB", "(?<![\\w.])DynamoDB(?![\\w#+])", "Amazon DynamoDB", False),
    ("ClickHouse", "(?<![\\w.])ClickHouse(?![\\w#+])", "ClickHouse", False),
    ("Snowflake", "(?<![\\w.])Snowflake(?![\\w#+])", "the Snowflake data warehouse", False),
    ("BigQuery", "(?<![\\w.])BigQuery(?![\\w#+])", "Google BigQuery", False),
    ("Neo4j", "(?<![\\w.])Neo4j(?![\\w#+])", "the Neo4j graph database", False),
    ("Kafka", "(?<![\\w.])Kafka(?![\\w#+])", "Apache Kafka", False),
    ("RabbitMQ", "(?<![\\w.])RabbitMQ(?![\\w#+])", "RabbitMQ", False),
    ("gRPC", "(?<![\\w.])gRPC(?![\\w#+])", "gRPC", False),
    ("Azure", "(?<![\\w.])Azure(?![\\w#+])", "Microsoft Azure", False),
    ("Terraform", "(?<![\\w.])Terraform(?![\\w#+])", "HashiCorp Terraform", False),
    ("Ansible", "(?<![\\w.])Ansible(?![\\w#+])", "Ansible", False),
    ("Helm", "\\bHelm\\b", "Helm charts for Kubernetes", False),
    ("Istio", "(?<![\\w.])Istio(?![\\w#+])", "the Istio service mesh", False),
    ("Kubernetes", "\\bKubernetes\\b|\\bK8s\\b", "Kubernetes", False),
    ("Prometheus", "(?<![\\w.])Prometheus(?![\\w#+])", "Prometheus monitoring", False),
    ("Grafana", "(?<![\\w.])Grafana(?![\\w#+])", "Grafana", False),
    ("Datadog", "(?<![\\w.])Datadog(?![\\w#+])", "Datadog", False),
    ("OpenTelemetry", "(?<![\\w.])OpenTelemetry(?![\\w#+])", "OpenTelemetry", False),
    ("Spark", "\\b(Py)?Spark\\b", "Apache Spark / PySpark", False),
    ("Flink", "(?<![\\w.])Flink(?![\\w#+])", "Apache Flink", False),
    ("Databricks", "(?<![\\w.])Databricks(?![\\w#+])", "Databricks", False),
    ("dbt", "\\bdbt\\b", "the dbt data build tool", False),
    ("Hadoop", "(?<![\\w.])Hadoop(?![\\w#+])", "Hadoop", False),
    ("PyTorch", "(?<![\\w.])PyTorch(?![\\w#+])", "PyTorch", False),
    ("TensorFlow", "(?<![\\w.])TensorFlow(?![\\w#+])", "TensorFlow", False),
    ("CUDA", "(?<![\\w.])CUDA(?![\\w#+])", "CUDA / GPU programming", False),
]


def names(text: str) -> list[str]:
    return [skill.name for skill in profile_skills.mentioned(text)]


def test_the_stack_catalogue_is_the_gap_entries_and_did_not_change():
    assert [(t.name, t.pattern, t.what, t.case) for t in profile_stack.CATALOGUE] == CATALOGUE
    assert [s.name for s in profile_skills.DICTIONARY if s.gap] == [row[0] for row in CATALOGUE]


def test_the_basics_are_in_the_dictionary_but_not_in_the_catalogue():
    catalogue = {tech.name for tech in profile_stack.CATALOGUE}
    for name in ("Git", "SQL", "REST", "Linux", "Python", "Docker", "PostgreSQL"):
        assert profile_skills.by_name(name) is not None
        assert name not in catalogue


def test_every_category_has_entries_and_every_entry_a_known_one():
    used = {skill.category for skill in profile_skills.DICTIONARY}
    assert used == set(profile_skills.CATEGORIES)
    assert len({skill.name.lower() for skill in profile_skills.DICTIONARY}) == len(
        profile_skills.DICTIONARY
    )


def test_parents_are_entries_and_technologies_are_told_from_the_rest():
    fastapi = profile_skills.by_name("FastAPI")
    assert (fastapi.category, fastapi.parent, fastapi.technology) == ("framework", "Python", True)
    assert profile_skills.by_name(fastapi.parent).category == "language"
    assert not profile_skills.by_name("Communication").technology
    assert not profile_skills.by_name("Microservices").technology
    assert not profile_skills.by_name("Fintech").technology


def test_by_name_knows_aliases_in_any_case():
    assert profile_skills.by_name("postgres").name == "PostgreSQL"
    assert profile_skills.by_name(" DRF ").name == "Django REST Framework"
    assert profile_skills.by_name("Cobol") is None


@pytest.mark.parametrize(
    ("text", "found"),
    [
        (
            "Strong Python 3.12, FastAPI and Postgres; Docker, AWS (S3, Lambda), CI/CD.",
            ["Python", "FastAPI", "PostgreSQL", "Docker", "AWS", "S3", "AWS Lambda", "CI/CD"],
        ),
        (
            "JavaScript/TypeScript, React, Next.js; vue.js is a plus.",
            ["JavaScript", "TypeScript", "React", "Next.js", "Vue"],
        ),
        ("Experience with C/C++ or Rust; R, Python or SAS.", ["C", "C++", "Rust", "R", "Python"]),
        ("MySQL, NoSQL, MS SQL and plain SQL.", ["MySQL", "NoSQL", "SQL Server", "SQL"]),
        ("RESTful services and gRPC.", ["REST", "gRPC"]),
        ("Git, GitLab CI and Linux.", ["Git", "GitLab CI", "Linux"]),
        (
            "LLM apps with RAG, built on LangChain and Claude.",
            ["LLM", "RAG", "LangChain", "Anthropic"],
        ),
        ("ML models in production", ["Machine learning"]),
        ("unit tests with pytest, TDD", ["Unit testing", "pytest", "TDD"]),
        ("Kubernetes (K8s), Helm, Terraform", ["Kubernetes", "Helm", "Terraform"]),
        (
            "Микросервисы, высоконагруженные системы, код-ревью, очереди сообщений",
            ["Microservices", "High load", "Code review", "Message queues"],
        ),
        ("strong communication skills and ownership", ["Communication", "Ownership"]),
        ("a fintech building payment systems", ["Fintech", "Payments"]),
    ],
)
def test_real_wording_is_found(text, found):
    assert names(text) == found


@pytest.mark.parametrize(
    "text",
    [
        # words that are also names
        "We go the extra mile. Let's go! You react quickly and express yourself.",
        "Spring 2026 start. You excel at what you do. The rest of the team is in Berlin.",
        "Our R&D team and HR, see https://example.com/jobs for the rust belt office.",
        # a longer name is not the shorter one
        "GitHub profile, PostgreSQLish, Javanese, Pythonic",
        # the contract and the salary are not a domain
        "Payment in USD on a B2B contract",
        # how the team works is not how the code runs
        "We are an async-first company with an async culture",
    ],
)
def test_look_alikes_are_not_found(text):
    assert names(text) == []


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        (profile_skills.word_pattern("Kafka"), {"kafka"}),
        # the longest piece that must be there
        (r"\bSpring\s+Boot\b", {"spring"}),
        (r"Postgres(?:QL)?", {"postgres"}),
        (r"(?i:\bgolang\b)|\bGo\b", {"golang", "go"}),
        # one of the branches can be anything, or the piece is one letter
        (r"\bfoo\b|\d+", None),
        (r"(?<!\w)C(?=\+\+)", None),
        (r"\w+", None),
    ],
)
def test_anchors_are_pieces_every_match_contains(pattern, expected):
    assert profile_skills.anchors(pattern) == expected


def test_the_anchors_of_the_dictionary_hide_no_match():
    text = (paths.FIXTURES / "remoteok" / "api.json").read_text()
    lowered = text.lower()
    with_anchors = [skill for skill in profile_skills.DICTIONARY if skill.anchors]
    # nearly every entry has them: without, each description costs every pattern
    assert len(with_anchors) > len(profile_skills.DICTIONARY) * 0.95
    for skill in with_anchors:
        assert skill.possible(lowered) or not skill.search(text), skill.name
    assert not profile_skills.by_name("Kafka").possible("we use rabbitmq")


def test_mentions_come_in_the_order_of_the_text_and_once():
    text = "Kafka and Python. More Python, more Kafka, some Redis."
    assert names(text) == ["Kafka", "Python", "Redis"]
    only = [profile_skills.by_name("Redis"), profile_skills.by_name("Python")]
    assert [s.name for s in profile_skills.mentioned(text, only)] == ["Python", "Redis"]


def test_word_pattern_matches_whole_words_and_spaced_names():
    assert profile_skills.word_pattern("Kotlin") == r"(?<![\w.])Kotlin(?![\w#+])"
    power = profile_skills.by_name("Vertex AI")
    assert power.search("on Vertex  AI") and not power.search("VertexAI2")


def dictionary(tmp_path, text: str):
    path = tmp_path / "skills.yaml"
    path.write_text(text, encoding="utf-8")
    return profile_skills.load(path)


def test_load_reads_plain_names_and_mappings(tmp_path):
    skills = dictionary(
        tmp_path,
        "language:\n  - Python\n  - {name: Go, pattern: '\\bGo\\b', case: true, gap: true}\n"
        "framework:\n"
        "  - {name: FastAPI, aliases: [Fast API], parent: Python, what: a web framework}\n",
    )
    python, go, fastapi = skills
    assert (python.name, python.category, python.what, python.gap) == (
        "Python",
        "language",
        "Python",
        False,
    )
    assert (go.pattern, go.case, go.gap) == (r"\bGo\b", True, True)
    assert fastapi.aliases == ("Fast API",) and fastapi.search("we use fast api")
    assert fastapi.what == "a web framework"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("colour:\n  - Red\n", "unknown category 'colour'"),
        ("language:\n  - Python\n  - python\n", "'python' is in the dictionary twice"),
        (
            "language:\n  - Python\n  - {name: Py, aliases: [PYTHON]}\n",
            "is in the dictionary twice",
        ),
        ("framework:\n  - {name: FastAPI, parent: Python}\n", "FastAPI: unknown parent 'Python'"),
        ("language:\n  - {name: Go, pattern: '(Go'}\n", "Go: the pattern does not compile"),
        ("language:\n  - {name: Go, patern: 'Go'}\n", "Go: unknown field 'patern'"),
        ("language:\n  - {aliases: [Go]}\n", "language: an entry needs a name"),
    ],
)
def test_load_refuses_an_entry_it_cannot_use(tmp_path, text, message):
    with pytest.raises(profile_skills.DictionaryError, match=message):
        dictionary(tmp_path, text)
