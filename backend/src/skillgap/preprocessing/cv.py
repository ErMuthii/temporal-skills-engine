"""Prepare CV text and preserve offsets while excluding headings and contact details.

No stop-word removal, stemming or lemmatisation: they shift character offsets and damage
skill names ("Go", "R", "pandas"). The dictionary matcher does its own case and space folding.
"""

import re
from dataclasses import dataclass

LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
# Bullet and separator glyphs become spaces; zero-width characters disappear.
BULLETS = re.compile("[•▪●◦‣∙·■□▫➢➤►▶✓✔]")
INVISIBLE = re.compile("[​‌‍⁠﻿­]")
# "Kuber-\nnetes": join only when a lowercase letter continues the word on the next line.
LINE_HYPHEN = re.compile(r"(?<=[A-Za-z])-[ \t]*\n[ \t]*(?=[a-z])")

SECTION_HEADINGS: dict[str, tuple[str, ...]] = {
    "summary": ("summary", "profile", "professional summary", "personal profile", "about me",
                "objective", "career objective", "personal statement"),
    "skills": ("skills", "technical skills", "key skills", "core skills", "skills summary",
               "technologies", "tools", "tools and technologies", "tech stack", "competencies",
               "core competencies", "technical proficiencies", "skills and tools"),
    "experience": ("experience", "experience and leadership", "work and leadership experience",
                   "work experience", "professional experience", "employment",
                   "employment history", "work history", "internships", "internship",
                   "relevant experience", "career history"),
    "projects": ("projects", "personal projects", "academic projects", "key projects",
                 "selected projects", "project experience"),
    "education": ("education", "academic background", "qualifications", "education and training",
                  "coursework", "relevant coursework", "academic qualifications"),
    "certifications": ("certifications", "certificates", "certification", "licenses",
                       "licences", "licenses and certifications", "licences and certifications",
                       "certifications and licenses", "courses and certifications"),
    "interests": ("interests", "hobbies", "hobbies and interests", "interests and hobbies",
                  "activities", "extracurricular activities", "leadership", "volunteering"),
}
HEADING_LOOKUP = {
    heading: section for section, headings in SECTION_HEADINGS.items() for heading in headings
}
SECTIONS = ("other", *SECTION_HEADINGS)
CONTACT = re.compile(
    r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b"
    r"|\b(?:(?:https?://|www\.)[^\s|<>]+|"
    r"(?:github\.com|linkedin\.com)/[^\s|<>]+)"
    r"|(?<!\w)\+\d{1,3}(?:[ .-]?\d){7,12}\b"
)
SKILL_LIST_LABEL = re.compile(
    r"\b(?:programming(?: languages)?|tools?|frameworks|hardware|cybersecurity|"
    r"cloud(?: platforms)?|operating systems|databases)\s*:", re.IGNORECASE
)


def repair_layout(text: str) -> str:
    for ligature, letters in LIGATURES.items():
        text = text.replace(ligature, letters)
    text = INVISIBLE.sub("", text.replace(" ", " ").replace("\r\n", "\n").replace("\r", "\n"))
    text = BULLETS.sub(" ", text)
    return LINE_HYPHEN.sub("", text)


@dataclass(frozen=True)
class Section:
    name: str
    start: int
    end: int
    content_start: int


def _heading_key(value: str) -> str:
    words = re.sub(r"[^\w&/ ]", " ", value).replace("&", " and ").replace("/", " and ")
    return " ".join(words.casefold().split())


def _heading(line: str) -> tuple[str, int] | None:
    """A line that is only a heading, or starts with one before a colon ("Skills: Python")."""
    key = _heading_key(line)
    if 0 < len(key) <= 40 and key in HEADING_LOOKUP:
        return HEADING_LOOKUP[key], len(line)
    label, colon, _ = line.partition(":")
    if colon and len(label) <= 40 and (name := HEADING_LOOKUP.get(_heading_key(label))):
        return name, len(label) + 1
    return None


def split_sections(text: str) -> list[Section]:
    """Contiguous labelled spans covering the whole text; text before any heading is "other"."""
    sections: list[Section] = []
    current, start, content_start = "other", 0, 0
    for line in re.finditer(r"[^\n]*", text):
        heading = _heading(line.group())
        if heading is None:
            continue
        if line.start() > start:
            sections.append(Section(current, start, line.start(), content_start))
        current, prefix_end = heading
        start = line.start()
        content_start = start + prefix_end
    if len(text) > start or not sections:
        sections.append(Section(current, start, len(text), content_start))
    return sections


def mask_cv_text(text: str, sections: list[Section]) -> str:
    """Keep offsets stable and stop a match from spanning an excluded region."""
    masked = list(text)
    excluded = [(section.start, section.content_start) for section in sections]
    excluded.extend(match.span() for match in CONTACT.finditer(text))
    for section in sections:
        if section.name == "skills":
            excluded.extend(
                match.span() for match in SKILL_LIST_LABEL.finditer(
                    text, section.content_start, section.end
                )
            )
    for start, end in excluded:
        masked[start:end] = "\x00" * (end - start)
    return "".join(masked)


def section_at(sections: list[Section], offset: int) -> str:
    for section in sections:
        if section.start <= offset < section.end:
            return section.name
    return sections[-1].name if sections else "other"
