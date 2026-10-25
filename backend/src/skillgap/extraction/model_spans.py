"""Turning model spans into candidate skill names: pure helpers shared by the vocabulary
harvest and the CV model, kept free of heavy imports so the API can use them."""

import re
from typing import Any

WINDOW_WORDS = 120


def windowed(predict: Any, words_per_window: int = WINDOW_WORDS) -> Any:
    """Run a predictor over shorter word windows and shift its offsets back into the chunk."""

    def run(chunk: str) -> list[dict[str, Any]]:
        words = list(re.finditer(r"\S+", chunk))
        rows: list[dict[str, Any]] = []
        for index in range(0, len(words), words_per_window):
            part = words[index:index + words_per_window]
            start, end = part[0].start(), part[-1].end()
            for entity in predict(chunk[start:end]):
                rows.append({**entity, "start": entity["start"] + start,
                             "end": entity["end"] + start})
        return rows

    return run


# Never skills on their own, whatever a model proposed; Groq triage judges everything else.
GENERIC = frozenset({
    "ability", "analysis", "analytics", "application", "applications", "architecture",
    "automation", "cloud", "code", "coding", "computer science", "data", "design",
    "development", "engineering", "experience", "information technology", "infrastructure",
    "integration", "it", "knowledge", "management", "operations", "performance", "platform",
    "platforms", "programming", "security", "services", "skills", "software", "solutions",
    "support", "system", "systems", "technologies", "technology", "testing", "tools",
})
ROLE_WORDS = frozenset({
    "administrator", "administrators", "analyst", "analysts", "architect", "architects",
    "consultant", "consultants", "designer", "designers", "developer", "developers",
    "director", "engineer", "engineers", "intern", "lead", "manager", "managers", "officer",
    "scientist", "scientists", "specialist", "specialists", "technician", "technicians",
})
STRIP = " \t\n.,;:()[]{}\"'*•"
# Requirement phrasing ("hands-on experience", "strong skills") rather than a named skill.
PHRASING = frozenset({
    "ability", "abilities", "bachelor", "bachelor's", "bachelor’s", "clearance", "deep",
    "degree", "degrees", "excellent", "experience", "expertise", "hands", "knowledge", "master",
    "master's", "master’s", "phd", "preferred", "proficiency", "proven", "qualification",
    "qualifications", "skill", "skills", "strong", "understanding", "working", "years",
})


def clean_surface(surface: str) -> str | None:
    """A model or label surface worth counting, or None for shapes that are never terms."""
    text = " ".join(surface.split()).strip(STRIP)
    words = text.split()
    if not 2 <= len(text) <= 50 or not words or len(words) > 5:
        return None
    if not re.search(r"[A-Za-z]", text) or text.casefold() in GENERIC:
        return None
    if words[-1].casefold() in ROLE_WORDS and not re.search(r"\d", text):
        return None
    if any(word in PHRASING for word in re.split(r"[\s-]+", text.casefold())):
        return None
    return text


def group_key(surface: str) -> str:
    return " ".join(re.sub(r"[-_]+", " ", surface.casefold()).split())


def distinctive(surface: str) -> bool:
    """One-word names need a capital, digit or symbol somewhere to count as a name."""
    return len(re.split(r"[\s-]+", surface)) > 1 or bool(re.search(r"[A-Z0-9+#./]", surface))
