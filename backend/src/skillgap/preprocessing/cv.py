"""CV text preparation: undo PDF layout damage and label sections, never drop words.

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
    "experience": ("experience", "work experience", "professional experience", "employment",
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
                  "activities", "extracurricular activities"),
}
HEADING_LOOKUP = {
    heading: section for section, headings in SECTION_HEADINGS.items() for heading in headings
}
SECTIONS = ("other", *SECTION_HEADINGS)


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


def _heading_key(value: str) -> str:
    words = re.sub(r"[^\w&/ ]", " ", value).replace("&", " and ").replace("/", " and ")
    return " ".join(words.casefold().split())


def _heading(line: str) -> str | None:
    """A line that is only a heading, or starts with one before a colon ("Skills: Python")."""
    key = _heading_key(line)
    if 0 < len(key) <= 40 and key in HEADING_LOOKUP:
        return HEADING_LOOKUP[key]
    label, colon, rest = line.partition(":")
    if colon and rest.strip() and len(label) <= 40:
        return HEADING_LOOKUP.get(_heading_key(label))
    return None


def split_sections(text: str) -> list[Section]:
    """Contiguous labelled spans covering the whole text; text before any heading is "other"."""
    sections: list[Section] = []
    current, start = "other", 0
    for line in re.finditer(r"[^\n]*", text):
        name = _heading(line.group())
        if name is None:
            continue
        if line.start() > start:
            sections.append(Section(current, start, line.start()))
        current, start = name, line.start()
    if len(text) > start or not sections:
        sections.append(Section(current, start, len(text)))
    return sections


def section_at(sections: list[Section], offset: int) -> str:
    for section in sections:
        if section.start <= offset < section.end:
            return section.name
    return sections[-1].name if sections else "other"
