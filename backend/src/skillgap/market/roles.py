"""Specific roles nested under the six families, assigned from posting titles (ADR 0002, D).

Title rules come first; JobBERT-v2 places the remaining titles by their nearest role
prototype, abstaining (the posting stays at family level) when the margin is small, when
the nearest prototype is a non-software title, or when the role would leave the family the
title rules chose. Families keep `title_rules_v1`; the frozen corpus is never edited.
Role labels are automatic and unverified until a reviewed sample is scored.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from typing import Any

from skillgap.market.corpus import digest_json

ROLE_ALGORITHM = "title-roles/v1"
# The JobBERT pilot's untuned abstention margin, reused rather than re-tuned on this corpus.
JOBBERT_MARGIN = 0.03
# Title rules admit manufacturing and lab QA into quality_assurance, and JobBERT maps those
# to software QA roles, so that family is placed by rules only.
JOBBERT_FAMILIES = frozenset({
    "software_engineering", "data_ai", "infrastructure", "cybersecurity", "mobile_development",
})
MIN_ROLE_POSTINGS = 100


@dataclass(frozen=True)
class Role:
    role_id: str
    family: str
    name: str
    # Whole-word phrases matched against the normalised title, most specific roles first.
    phrases: tuple[str, ...]
    # Example titles JobBERT compares against.
    prototypes: tuple[str, ...]


ROLES: tuple[Role, ...] = (
    # Software engineering
    Role("full_stack_engineer", "software_engineering", "Full-stack engineer",
         ("full stack", "fullstack"), ("Full Stack Software Engineer", "Full Stack Developer")),
    Role("frontend_engineer", "software_engineering", "Front-end engineer",
         ("front end", "frontend", "ui engineer", "ui developer", "react developer",
          "angular developer", "web developer"),
         ("Frontend Web Developer", "Front End Engineer")),
    Role("backend_engineer", "software_engineering", "Back-end engineer",
         ("back end", "backend", "api developer", "api engineer"),
         ("Backend Software Developer", "Back End Engineer")),
    Role("embedded_software_engineer", "software_engineering", "Embedded software engineer",
         ("embedded", "firmware"), ("Embedded Software Engineer", "Firmware Engineer")),
    Role("software_engineer", "software_engineering", "Software engineer",
         ("software engineer", "software developer", "software development engineer",
          "application developer", "applications developer", "programmer",
          # Last resort inside this family: "Java Developer", "Engineer II, Software".
          "developer", "software"),
         ("Software Engineer", "Application Software Developer")),
    # Data and AI
    Role("analytics_engineer", "data_ai", "Analytics engineer",
         ("analytics engineer",), ("Analytics Engineer",)),
    Role("machine_learning_engineer", "data_ai", "Machine learning engineer",
         ("machine learning engineer", "ml engineer", "ai ml engineer", "mlops engineer",
          "machine learning scientist"),
         ("Machine Learning Engineer", "MLOps Engineer")),
    Role("ai_engineer", "data_ai", "AI engineer",
         ("ai engineer", "generative ai engineer", "llm engineer", "applied ai engineer",
          "ai developer"),
         ("AI Engineer", "Generative AI Engineer")),
    Role("data_scientist", "data_ai", "Data scientist",
         ("data scientist",), ("Data Scientist",)),
    Role("bi_developer", "data_ai", "Business intelligence developer",
         ("business intelligence developer", "bi developer", "power bi developer",
          "business intelligence engineer", "bi engineer"),
         ("Business Intelligence Developer",)),
    Role("data_analyst", "data_ai", "Data analyst",
         ("data analyst", "business intelligence analyst", "bi analyst", "analytics analyst",
          "reporting analyst"),
         ("Data Analyst", "Business Intelligence Analyst")),
    Role("data_architect", "data_ai", "Data architect",
         ("data architect",), ("Data Architect",)),
    Role("data_engineer", "data_ai", "Data engineer",
         ("data engineer", "etl developer", "big data engineer", "etl engineer"),
         ("Data Engineer", "ETL Developer")),
    # Infrastructure
    Role("site_reliability_engineer", "infrastructure", "Site reliability engineer",
         ("site reliability", "sre"), ("Site Reliability Engineer",)),
    Role("devops_engineer", "infrastructure", "DevOps engineer",
         ("devops", "dev ops"), ("DevOps Engineer",)),
    Role("platform_engineer", "infrastructure", "Platform engineer",
         ("platform engineer",), ("Platform Engineer",)),
    Role("cloud_engineer", "infrastructure", "Cloud engineer",
         ("cloud engineer", "cloud infrastructure engineer", "cloud architect",
          "cloud platform engineer"),
         ("Cloud Platform Engineer", "Cloud Architect")),
    Role("network_engineer", "infrastructure", "Network engineer",
         ("network engineer", "network administrator", "network architect"),
         ("Network Engineer",)),
    Role("systems_administrator", "infrastructure", "Systems administrator",
         ("systems administrator", "system administrator", "sysadmin",
          "linux administrator", "windows administrator"),
         ("Systems Administrator",)),
    Role("systems_engineer", "infrastructure", "Systems engineer",
         ("systems engineer", "system engineer", "infrastructure engineer"),
         ("Systems Engineer", "Infrastructure Engineer")),
    # Cybersecurity
    Role("penetration_tester", "cybersecurity", "Penetration tester",
         ("penetration tester", "pentester", "pen tester", "ethical hacker",
          "offensive security", "red team"),
         ("Penetration Tester",)),
    Role("application_security_engineer", "cybersecurity", "Application security engineer",
         ("application security", "appsec", "product security"),
         ("Application Security Engineer",)),
    Role("security_architect", "cybersecurity", "Security architect",
         ("security architect",), ("Security Architect",)),
    Role("security_analyst", "cybersecurity", "Security analyst",
         ("security analyst", "soc analyst", "security operations analyst",
          "cyber analyst", "threat analyst"),
         ("Cybersecurity Analyst", "SOC Analyst")),
    Role("security_engineer", "cybersecurity", "Security engineer",
         ("security engineer", "cybersecurity engineer", "cyber engineer",
          "security operations engineer"),
         ("Security Engineer", "Security Operations Engineer")),
    # Quality assurance (software only; manufacturing QA titles stay at family level)
    Role("test_automation_engineer", "quality_assurance", "Test automation engineer",
         ("test automation", "automation test", "qa automation", "automation qa", "sdet",
          "software development engineer in test", "automation engineer"),
         ("Software Test Automation Engineer", "SDET Software Development Engineer in Test")),
    Role("qa_engineer", "quality_assurance", "QA engineer",
         ("qa engineer", "quality assurance engineer", "software test engineer",
          "software tester", "qa analyst", "test analyst", "software quality engineer",
          "software qa"),
         ("Software Quality Assurance Engineer", "QA Analyst")),
    # Mobile development
    Role("android_developer", "mobile_development", "Android developer",
         ("android",), ("Android Developer",)),
    Role("ios_developer", "mobile_development", "iOS developer",
         ("ios",), ("iOS Software Engineer",)),
    Role("mobile_developer", "mobile_development", "Mobile developer",
         ("mobile", "flutter", "react native"), ("Mobile Application Developer",)),
)
ROLE_BY_ID = {role.role_id: role for role in ROLES}
# Plausible non-software neighbours from the pilot: nearest one means "do not assign a role".
NON_SOFTWARE_PROTOTYPES = (
    "Food Safety Quality Assurance Technician", "Manufacturing Quality Assurance Manager",
    "Laboratory Quality Control Analyst", "Customer Service Quality Assurance Analyst",
    "Clinical Data Management Specialist", "Healthcare Performance Analyst",
    "Materials Application Engineer", "Electrical Power Systems Engineer",
    "Mechanical Design Engineer", "Data Center Facilities Operations Manager",
    "Sales Account Manager", "Marketing Director", "Registered Nurse", "Retail Store Supervisor",
)

# Checked in this order: "Associate Senior Analyst" is senior, "Senior Intern" an intern.
SENIORITY = (
    ("intern", ("intern", "internship", "trainee", "apprentice", "working student")),
    ("senior", ("senior", "sr", "lead", "staff", "principal", "head of", "chief", "director",
                "vice president", "vp", "manager", "distinguished")),
    ("entry", ("junior", "jr", "graduate", "grad", "entry level", "new grad", "associate")),
)
_LEVEL_WORDS = re.compile(
    r"\b(?:" + "|".join(sorted({re.escape(word) for _, words in SENIORITY for word in words},
                               key=len, reverse=True)) + r")\b"
)
_GRADE = re.compile(r"\b(?:i{1,3}|iv|v|[1-5])\b")


def role_version(model_revision: str | None) -> str:
    """Rules, prototypes, margin and model together: any change makes a new version."""
    definition = {
        "algorithm": ROLE_ALGORITHM, "roles": [asdict(role) for role in ROLES],
        "non_software": NON_SOFTWARE_PROTOTYPES, "margin": JOBBERT_MARGIN,
        "jobbert_families": sorted(JOBBERT_FAMILIES),
        "model_revision": model_revision,
    }
    return f"{ROLE_ALGORITHM}-{digest_json(definition)[:12]}"


def normalise_title(title: str) -> tuple[str, str]:
    """Lowercased words without seniority, grades or punctuation, and the seniority wording."""
    text = title.casefold()
    everything = " ".join(re.sub(r"[^\w+#]+", " ", text).split())
    seniority = next(
        (level for level, terms in SENIORITY
         if any(re.search(rf"\b{re.escape(term)}\b", everything) for term in terms)),
        "unspecified",
    )
    # Drop bracketed asides and anything after a dash or bar ("- AI Finance Agent"), unless
    # the first part was only seniority ("Internship – Data Engineer").
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", text)
    for part in re.split(r"\s[-–—|]\s", text):
        words = " ".join(re.sub(r"[^\w+#]+", " ", part).split())
        words = " ".join(_GRADE.sub(" ", _LEVEL_WORDS.sub(" ", words)).split())
        if words:
            return words, seniority
    return "", seniority


def rule_role(normalised: str, family: str) -> str | None:
    padded = f" {normalised} "
    for role in ROLES:
        if role.family == family and any(f" {phrase} " in padded for phrase in role.phrases):
            return role.role_id
    return None


Encoder = Callable[[list[str]], list[list[float]]]


def _unit(vector: list[float]) -> list[float]:
    norm = sum(value * value for value in vector) ** 0.5
    return [value / norm for value in vector] if norm else vector


def assign_roles(
    titles: Iterable[tuple[str, str]], encoder: Encoder | None,
) -> dict[tuple[str, str], dict[str, Any]]:
    """(title, family) -> {role_id, seniority, method, score}; role_id None means family only."""
    result: dict[tuple[str, str], dict[str, Any]] = {}
    pending: dict[tuple[str, str], str] = {}
    for title, family in set(titles):
        normalised, seniority = normalise_title(title)
        role = rule_role(normalised, family)
        result[(title, family)] = {"role_id": role, "seniority": seniority,
                                   "method": "rule" if role else "family", "score": None}
        if role is None and normalised and family in JOBBERT_FAMILIES:
            pending[(title, family)] = normalised
    if encoder is None or not pending:
        return result
    labels: list[tuple[str | None, str | None, str]] = [
        (role.role_id, role.family, text) for role in ROLES for text in role.prototypes
    ]
    labels += [(None, None, text) for text in NON_SOFTWARE_PROTOTYPES]
    prototypes = [_unit(vector) for vector in encoder([text for _, _, text in labels])]
    keys = list(pending)
    vectors = [_unit(vector) for vector in encoder([pending[key] for key in keys])]
    for key, vector in zip(keys, vectors, strict=True):
        family = key[1]
        scored = sorted(
            ((sum(a * b for a, b in zip(vector, prototype, strict=True)), role_id, role_family)
             for prototype, (role_id, role_family, _) in zip(prototypes, labels, strict=True)),
            key=lambda row: row[0], reverse=True,
        )
        best, best_role, best_family = scored[0]
        runner_up = next((score for score, role_id, _ in scored[1:] if role_id != best_role), 0.0)
        if best_role is not None and best_family == family and best - runner_up >= JOBBERT_MARGIN:
            result[key].update(role_id=best_role, method="jobbert", score=round(best, 4))
        else:
            result[key]["score"] = round(best, 4)
    return result
