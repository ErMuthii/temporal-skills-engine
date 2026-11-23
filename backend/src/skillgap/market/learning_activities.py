"""Reusable activities with explicit skill binding and bounded wording patterns."""

import re
from dataclasses import dataclass

# Prefer an honest empty result for umbrella terms and credentials.
DOMAIN_NAMES = frozenset(
    {
        "cybersecurity",
        "cyber security",
        "data science",
        "software engineering",
        "software development",
        "web development",
        "mobile development",
        "cloud computing",
        "information technology",
        "quality assurance",
        "artificial intelligence",
        "machine learning",
    }
)
CYBERSECURITY_NAMES = frozenset({"cybersecurity", "cyber security"})


def normalized_name(value: str) -> str:
    return re.sub(r"[\s-]+", " ", value.casefold()).strip()


@dataclass(frozen=True)
class Activity:
    id: str
    title: str
    practice: str
    action: re.Pattern[str]
    purpose: re.Pattern[str]


def _activity(
    code: str,
    title: str,
    practice: str,
    verbs: str,
    objects: str,
    purposes: str,
    connector: str = r"using|with|in|on",
) -> Activity:
    # One short clause. A delimiter or another tool clause ends the match.
    modifier = r"(?!(?:and|or|but|while|using|with|in|on)\b)[\w/-]+\s+"
    object_phrase = rf"(?:{modifier}){{0,2}}(?:{objects})"
    return Activity(
        code,
        title,
        practice,
        re.compile(rf"\b(?:{verbs})\s+{object_phrase}\s+(?:{connector})\s*$", re.I),
        re.compile(
            rf"^\s+(?:(?:tools?|systems?|platforms?)\s+)?"
            rf"(?:to\s+(?:{verbs})\s+{object_phrase}|for\s+(?:{purposes}))\b",
            re.I,
        ),
    )


ACTIVITIES = (
    _activity(
        "ui",
        "Build user interfaces",
        "Build a small form with validation and an empty state.",
        r"build|develop\w*|creat\w*|implement\w*",
        r"(?:user interfaces?|UI components?|frontend components?)",
        r"UI development|building user interfaces",
    ),
    _activity(
        "mobile-ui",
        "Build mobile screens",
        "Build a two-screen app with a list and a detail view.",
        r"build|develop\w*|creat\w*|implement\w*",
        r"(?:mobile (?:apps?|applications?|screens?)|(?:iOS|Android) (?:apps?|applications?))",
        r"(?:mobile|iOS|Android) app development|building mobile apps",
    ),
    _activity(
        "mobile-state",
        "Manage app state",
        "Build a screen that handles loading, error and successful data states.",
        r"manag\w*|implement\w*|handl\w*",
        r"(?:(?:app|application) state|state management)",
        r"(?:app|application) state management|managing app state",
    ),
    _activity(
        "api",
        "Build APIs",
        "Build a small API with input validation and tests.",
        r"build|develop\w*|creat\w*|implement\w*|maintain\w*",
        r"(?:(?:REST(?:ful)?|HTTP|GraphQL)\s+)?APIs?",
        r"(?:REST(?:ful)? )?API development|building (?:REST )?APIs",
    ),
    _activity(
        "queries",
        "Write database queries",
        "Join two tables and verify the result against a small set of records.",
        r"writ\w*|optimi[sz]\w*|develop\w*",
        r"(?:(?:database|SQL)\s+)?quer(?:y|ies)",
        r"(?:database|SQL) queries|query optimi[sz]ation",
    ),
    _activity(
        "dashboards",
        "Build dashboards",
        "Build a dashboard that answers one measurable question.",
        r"build|develop\w*|creat\w*|design\w*|maintain\w*",
        r"dashboards?",
        r"(?:building|creating) dashboards|dashboard development",
    ),
    _activity(
        "data-transform",
        "Clean and transform data",
        "Clean a dataset and track which records were changed or rejected.",
        r"clean\w*|transform\w*|validat\w*|preprocess\w*",
        r"(?:data|datasets?|records)",
        r"data (?:cleaning|transformation|validation|preprocessing)",
    ),
    _activity(
        "data-pipeline",
        "Build data pipelines",
        "Build a pipeline that reads, validates and loads a small dataset.",
        r"build|develop\w*|design\w*|maintain\w*|implement\w*",
        r"(?:ETL|ELT|data) pipelines?",
        r"(?:ETL|ELT|data) pipelines?",
    ),
    _activity(
        "models",
        "Train and evaluate models",
        "Train a small baseline model and compare its results on a held-out set.",
        r"train\w*|evaluat\w*|build|develop\w*",
        r"(?:machine learning |predictive )?models?",
        r"(?:machine learning )?model training|training (?:machine learning )?models",
    ),
    _activity(
        "delivery",
        "Set up delivery pipelines",
        "Build a pipeline that runs tests before deploying a sample app.",
        r"build|design\w*|develop\w*|configur\w*|automat\w*|maintain\w*|implement\w*",
        r"(?:CI/CD|deployment|delivery|release) pipelines?",
        r"CI/CD automation|(?:CI/CD|deployment|delivery|release) pipelines?",
    ),
    _activity(
        "provisioning",
        "Provision infrastructure",
        "Describe a small environment as code and review the proposed changes.",
        r"provision\w*|automat\w*|manag\w*",
        r"(?:cloud infrastructure|infrastructure provisioning|infrastructure)",
        r"infrastructure provisioning|provisioning (?:cloud )?infrastructure",
    ),
    _activity(
        "containers",
        "Package or deploy containers",
        "Package a small service and check that it starts and responds in a test environment.",
        r"deploy\w*|build|packag\w*|manag\w*",
        r"(?:application )?containers?",
        r"container (?:deployment|management)|containeri[sz]ation",
    ),
    _activity(
        "monitoring",
        "Monitor app or infrastructure health",
        "Make a dashboard for a sample service and define an alert for an unhealthy state.",
        r"monitor\w*|observ\w*",
        r"(?:workloads?|applications?|services?|infrastructure)",
        r"(?:application|infrastructure|service) monitoring|observability",
    ),
    _activity(
        "testing",
        "Automate software tests",
        "Automate a test for one success case and one failure case in a sample app.",
        r"automat\w*|writ\w*|build|develop\w*|run\w*|implement\w*",
        r"(?:(?:unit|regression|integration|end-to-end|UI|API|automated) )tests?",
        r"test automation|automated testing|(?:unit|integration|regression|end-to-end|API) testing",
    ),
    _activity(
        "alert-triage",
        "Triage security alerts",
        "Review synthetic alert records and document which ones warrant follow-up.",
        r"triag\w*|investigat\w*|review\w*|monitor\w*",
        r"(?:security|SOC|SIEM) alerts?",
        r"(?:security alert|SOC) triage|security monitoring",
        connector=r"using|with|in|from|via|across",
    ),
    _activity(
        "incident-response",
        "Document and respond to security incidents",
        "Use a simulated incident to practise writing a timeline and an escalation summary.",
        r"investigat\w*|document\w*|triag\w*|respond\w*\s+to",
        r"(?:security|cybersecurity) incidents?",
        r"(?:security )?incident response",
    ),
)


def activities_at_mention(excerpt: str, start: int, end: int) -> tuple[Activity, ...]:
    """Match only when the activity directly binds to the verified skill span."""
    before, after = excerpt[:start], excerpt[end:]
    # A slash right after a name may introduce a competing tool.
    # A continuation of a hyphenated or dotted name can be a different skill.
    if re.match(r"\s*/|[-.][\w]", after) or before.endswith(("/", "-")):
        return ()
    return tuple(
        activity
        for activity in ACTIVITIES
        if activity.action.search(before) or activity.purpose.search(after)
    )
