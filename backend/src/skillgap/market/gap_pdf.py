"""The skills gap report as an A4 PDF, rendered on the server from the gap report's data.

Every figure is copied from the report body (no new arithmetic beyond rounding), so the same
report inputs always produce the same document. Sentences are fixed templates filled with
those figures. Uses the standard PDF fonts, which draw Windows-1252 text only; other characters
in posting titles are dropped rather than drawn as empty boxes.
"""

import io
import re
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

INK = colors.HexColor("#172438")
SECONDARY = colors.HexColor("#3f5069")
MUTED = colors.HexColor("#53627a")
COBALT = colors.HexColor("#245ad1")
COBALT_SOFT = colors.HexColor("#dce9f8")
RULE = colors.HexColor("#e6edf6")
SURFACE = colors.HexColor("#f6f8fc")
SUCCESS = colors.HexColor("#126546")

MARGIN = 18 * mm
WIDTH = A4[0] - 2 * MARGIN

KIND_NAMES = {
    "tool": "Tool or platform", "language": "Language", "framework": "Framework or library",
    "skill": "Skill area", "concept": "Concept or principle", "methodology": "Methodology",
    "certification": "Certification",
}
PATHWAY_NAMES = {
    "software_engineering": "Software engineering", "data_ai": "Data & AI",
    "infrastructure": "Cloud & infrastructure", "cybersecurity": "Cybersecurity",
    "quality_assurance": "Quality assurance", "mobile_development": "Mobile development",
}


def _style(name: str, **values: Any) -> ParagraphStyle:
    base = {"fontName": "Helvetica", "fontSize": 9.5, "leading": 13.5, "textColor": INK,
            "alignment": TA_LEFT}
    return ParagraphStyle(name, **{**base, **values})


TITLE = _style("title", fontName="Times-Bold", fontSize=26, leading=30)
SUBTITLE = _style("subtitle", fontSize=11, leading=15, textColor=SECONDARY)
HEADING = _style("heading", fontName="Times-Bold", fontSize=15, leading=19, spaceBefore=14,
                 spaceAfter=4)
BODY = _style("body")
SMALL = _style("small", fontSize=8, leading=11, textColor=MUTED)
CELL = _style("cell", fontSize=8.5, leading=11.5)
CELL_MUTED = _style("cell_muted", fontSize=8, leading=11, textColor=MUTED)
CELL_HEAD = _style("cell_head", fontName="Helvetica-Bold", fontSize=8, leading=11,
                   textColor=SECONDARY)
FIGURE = _style("figure", fontName="Helvetica-Bold", fontSize=20, leading=24)
FIGURE_LABEL = _style("figure_label", fontSize=8, leading=11, textColor=SECONDARY)


def drawable(text: str) -> str:
    """Only characters the standard fonts' Windows-1252 encoding can draw."""
    return text.encode("cp1252", "ignore").decode("cp1252")


def clean(value: Any) -> str:
    """Text the standard fonts can draw, escaped for ReportLab's paragraph markup."""
    text = str(value)
    # Drop a bracketed tag that would lose its letters, e.g. "[인재풀] Engineer".
    text = re.sub(r"\[[^\]]*\]", lambda match: match.group()
                  if drawable(match.group()) == match.group() else " ", text)
    return escape(" ".join(drawable(text).split()))


def share(value: float | None) -> str:
    if value is None:
        return "-"
    rounded = round(value, 1)
    return f"{rounded:.0f}%" if rounded == int(rounded) else f"{rounded:.1f}%"


def month_range(window: dict[str, Any]) -> str:
    start, end = window.get("start"), window.get("end")
    if not start or not end:
        return "the chosen months"
    first = date.fromisoformat(f"{start}-01")
    last = date.fromisoformat(f"{end}-01")
    if first.year == last.year:
        return f"{first:%B}\u2013{last:%B %Y}" if first != last else f"{last:%B %Y}"
    return f"{first:%B %Y}\u2013{last:%B %Y}"


def day(value: date, month: str = "%b") -> str:
    """"2 Sep 2026": portable, unlike strftime's platform-specific "%-d"."""
    return f"{value.day} {value.strftime(month)} {value.year}"


def change(value: dict[str, Any] | None) -> str:
    if not value:
        return "-"
    points = round(value["points"], 1)
    month = date.fromisoformat(f"{value['period']}-01").strftime("%b")
    if points == 0:
        return f"unchanged in {month}"
    return f"{'up' if points > 0 else 'down'} {abs(points):.1f} pts in {month}"


class CoverageBar(Flowable):
    def __init__(self, fraction: float, width: float = WIDTH, height: float = 7) -> None:
        super().__init__()
        self.fraction = max(0.0, min(1.0, fraction))
        self.width, self.height = width, height

    def wrap(self, *_: Any) -> tuple[float, float]:
        return self.width, self.height

    def draw(self) -> None:
        canvas = self.canv
        canvas.setFillColor(COBALT_SOFT)
        canvas.roundRect(0, 0, self.width, self.height, self.height / 2, stroke=0, fill=1)
        if self.fraction:
            canvas.setFillColor(COBALT)
            canvas.roundRect(0, 0, max(self.height, self.width * self.fraction), self.height,
                             self.height / 2, stroke=0, fill=1)


def _table(rows: list[list[Any]], widths: list[float], *, zebra: bool = True) -> Table:
    table = Table(rows, colWidths=widths, repeatRows=1)
    style = TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, SECONDARY),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ])
    if zebra:
        for row in range(2, len(rows), 2):
            style.add("BACKGROUND", (0, row), (-1, row), SURFACE)
    table.setStyle(style)
    return table


def _figures(items: list[tuple[str, str]]) -> Table:
    cells = [[Paragraph(clean(value), FIGURE), Paragraph(clean(label), FIGURE_LABEL)]
             for value, label in items]
    table = Table([cells], colWidths=[WIDTH / len(items)] * len(items))
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
        ("LINEAFTER", (0, 0), (-2, -1), 3, colors.white),
        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return table


class NumberedCanvas(Canvas):
    """Draws the running header and "Page n of m" footer once every page is known."""

    def __init__(self, *args: Any, footer: str = "", header: str = "", **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._pages: list[dict[str, Any]] = []
        self._footer, self._header = footer, header

    def showPage(self) -> None:  # noqa: N802 (ReportLab's name)
        self._pages.append(dict(self.__dict__))
        # ReportLab omits this private pagination hook from its public type stubs.
        self._startPage()  # type: ignore[attr-defined]

    def save(self) -> None:
        total = len(self._pages)
        for page in self._pages:
            self.__dict__.update(page)
            self.setStrokeColor(RULE)
            self.setLineWidth(0.6)
            self.line(MARGIN, A4[1] - 12 * mm, A4[0] - MARGIN, A4[1] - 12 * mm)
            self.line(MARGIN, 12 * mm, A4[0] - MARGIN, 12 * mm)
            self.setFont("Helvetica", 7.5)
            self.setFillColor(MUTED)
            self.drawString(MARGIN, A4[1] - 10 * mm, self._header)
            self.drawString(MARGIN, 8 * mm, self._footer)
            self.drawRightString(A4[0] - MARGIN, 8 * mm, f"Page {self.getPageNumber()} of {total}")
            super().showPage()
        super().save()


def _summary(gap: dict[str, Any], target: str) -> str:
    coverage = gap["coverage"]
    gaps = gap["gaps"][:3]
    lead = (f"You have marked {coverage['covered']} of the {coverage['top_n']} skills that "
            f"{clean(target.lower())} postings name most often. Weighted by how often each is "
            f"named, that is {share(coverage['share_weighted_pct'])} coverage.")
    if coverage.get("via_related"):
        lead += (f" Counting {coverage['via_related']} broader skills that a skill you marked "
                 f"belongs to, it would be {share(coverage['with_related_share_weighted_pct'])}; "
                 "those still appear below as gaps.")
    if not gaps:
        return lead + " You already have every one of them."
    named = ", ".join(f"{clean(item['name'])} ({share(item['share_pct'])} of postings)"
                      for item in gaps)
    return f"{lead} The most named skills not yet on your list are {named}."


def render_gap_pdf(gap: dict[str, Any], nearest: dict[str, Any] | None = None) -> bytes:
    """A4 PDF bytes for a complete gap report (coverage must be measured)."""
    if gap.get("coverage") is None:
        raise ValueError("This comparison has no measured coverage to report")
    filters, profile, provenance = gap["filters"], gap["profile"], gap["provenance"]
    pathway = PATHWAY_NAMES.get(filters["role"], filters["role_label"])
    target = filters.get("target_role_label") or pathway
    months = month_range(profile["window"])
    place = filters.get("country") or "every location"
    generated = datetime.fromisoformat(gap["generated_at"]).astimezone(UTC)
    story: list[Any] = [
        Paragraph("SKILLS GAP REPORT", _style("eyebrow", fontName="Helvetica-Bold", fontSize=8,
                                              textColor=COBALT, leading=11)),
        Spacer(1, 4),
        Paragraph(clean(target), TITLE),
        Paragraph(
            clean(f"{pathway} pathway" if filters.get("target_role_label") else "Whole pathway")
            + f" &middot; {clean(place)} &middot; postings from {clean(months)}", SUBTITLE),
        Spacer(1, 12),
        _figures([
            (f"{gap['coverage']['covered']} of {gap['coverage']['top_n']}",
             "most named skills on your list"),
            (share(gap["coverage"]["share_weighted_pct"]), "coverage, weighted by how often named"),
            (f"{profile['total_postings']:,}", f"postings analysed, {months}"),
        ]),
        Spacer(1, 10),
        CoverageBar((gap["coverage"]["share_weighted_pct"] or 0) / 100),
        Spacer(1, 10),
        Paragraph(_summary(gap, target), BODY),
    ]

    covered = [item for item in gap["top_skills"] if item["known"]]
    if covered:
        story += [Paragraph("Skills you already have", HEADING),
                  Paragraph("Among the skills these postings name most often.", SMALL),
                  Spacer(1, 4)]
        rows = [[Paragraph(text, CELL_HEAD) for text in ("Skill", "Type", "Share of postings")]]
        rows += [[Paragraph(clean(item["name"]), CELL),
                  Paragraph(KIND_NAMES.get(item.get("kind") or "", "-"), CELL_MUTED),
                  Paragraph(f"{share(item['share_pct'])} ({item['postings']:,})", CELL)]
                 for item in covered]
        story.append(_table(rows, [WIDTH * 0.45, WIDTH * 0.3, WIDTH * 0.25]))

    if gap["gaps"]:
        story += [CondPageBreak(60 * mm), Paragraph("Your biggest gaps", HEADING),
                  Paragraph("Skills not on your list, ranked by the share of "
                            f"{clean(target.lower())} "
                            f"postings that name them ({months} combined). The monthly change is "
                            "context only.", SMALL), Spacer(1, 4)]
        rows = [[Paragraph(text, CELL_HEAD) for text in
                 ("#", "Skill", "Type", "Share of postings", "Postings", "Latest month")]]
        rows += [[Paragraph(str(index), CELL_MUTED), Paragraph(clean(item["name"]), CELL),
                  Paragraph(KIND_NAMES.get(item.get("kind") or "", "-"), CELL_MUTED),
                  Paragraph(share(item["share_pct"]), CELL),
                  Paragraph(f"{item['postings']:,}", CELL),
                  Paragraph(change(item.get("latest_change")), CELL_MUTED)]
                 for index, item in enumerate(gap["gaps"], start=1)]
        story.append(_table(rows, [WIDTH * w for w in (0.06, 0.3, 0.22, 0.14, 0.12, 0.16)]))

    learning = gap.get("learning_tasks") or []
    learning_preparing = gap.get("learning_tasks_preparing", False)
    if learning or learning_preparing:
        story += [
            CondPageBreak(50 * mm),
            Paragraph("What to learn next", HEADING),
            Paragraph("Tasks explicitly described in postings for your top gaps.", SMALL),
        ]
        if learning_preparing:
            story.append(Paragraph(
                "Some evidence is still being prepared. Reopen the web report for those tasks.",
                SMALL,
            ))
        for item in learning:
            example: dict[str, Any] = next(iter(item["examples"]), {})
            title = clean(example.get("title", ""))
            url = example.get("source_url") or ""
            try:
                parts = urlsplit(url)
                if parts.scheme in {"http", "https"} and parts.netloc:
                    href = escape(url, {'"': "&quot;"})
                    title = f'<link href="{href}">{title}</link>'
            except ValueError:
                pass
            task_story = [
                Spacer(1, 6),
                Paragraph(f"<b>{clean(item['title'])}</b>", CELL),
                Paragraph(f"{item['postings']:,} of {item['matching_postings']:,} postings "
                          f"naming {clean(item['skill_name'])} support this task.", SMALL),
                Paragraph(f"<b>Practice suggestion</b> {clean(item['practice'])}", CELL),
            ]
            if example:
                task_story.append(Paragraph(f'"{clean(example["excerpt"])}" ({title})', SMALL))
            story.append(KeepTogether(task_story))

    alongside = (gap.get("alongside") or {}).get("items") or []
    if alongside:
        rows = [[Paragraph(text, CELL_HEAD) for text in
                 ("Skill", "Named alongside", "In those postings", "Overall")]]
        rows += [[Paragraph(clean(item["name"]), CELL), Paragraph(clean(item["with_skill"]), CELL),
                  Paragraph(f"{share(item['conditional_pct'])} ({item['both_postings']:,} of "
                            f"{item['with_postings']:,})", CELL),
                  Paragraph(share(item["share_pct"]), CELL_MUTED)] for item in alongside]
        story.append(KeepTogether([
            Paragraph("Often named alongside your skills", HEADING),
            Paragraph("Skills that postings naming one of yours also name, more often than they "
                      "appear overall. This describes postings; it is not a learning order.",
                      SMALL),
            Spacer(1, 4),
            _table(rows, [WIDTH * 0.28, WIDTH * 0.24, WIDTH * 0.3, WIDTH * 0.18]),
        ]))

    match = gap.get("posting_match")
    if match:
        story += [CondPageBreak(70 * mm), Paragraph("Postings you already mostly match", HEADING),
                  Paragraph(f"Of {match['postings_with_tracked_skills']:,} postings that name at "
                            "least one tracked skill, the share whose named skills are mostly on "
                            "your list.", SMALL), Spacer(1, 6),
                  _figures([(share(band["share_pct"]),
                             f"of postings where you have at least {band['at_least_pct']}% of the "
                             f"named skills ({band['postings']:,})")
                            for band in match["thresholds"]])]
        if match["examples"]:
            rows = [[Paragraph(text, CELL_HEAD) for text in
                     ("Posting", "You cover", "Missing")]]
            for example in match["examples"]:
                posted = day(datetime.fromisoformat(example["posted_at"]))
                rows.append([
                    Paragraph(f"<b>{clean(example['title'])}</b><br/><font color='#53627a'>"
                              + (f"{clean(example['company'])} &middot; "
                                 if clean(example["company"]) else "")
                              + f"posted {posted}; may be closed</font>", CELL),
                    Paragraph(f"{share(example['covered_pct'])} of {example['named_skills']} "
                              "named skills", CELL),
                    Paragraph(clean(", ".join(example["missing"]) or "none"), CELL_MUTED),
                ])
            story += [Spacer(1, 8), Paragraph(clean(match["example_rule"]), SMALL), Spacer(1, 4),
                      _table(rows, [WIDTH * 0.5, WIDTH * 0.2, WIDTH * 0.3])]

    classifier = (nearest or {}).get("classifier") or {}
    targets = (nearest or {}).get("targets") or []
    if classifier.get("state") == "ready":
        rows = [[Paragraph(text, CELL_HEAD) for text in
                 ("Pathway", "Model score", "Because you marked")]]
        for item in classifier["pathways"][:3]:
            reasons = ", ".join(skill["name"] for skill in item["supporting"]) or "none"
            if item["opposing"]:
                reasons += "; pulled away by " + ", ".join(
                    skill["name"] for skill in item["opposing"])
            rows.append([Paragraph(clean(PATHWAY_NAMES.get(item["family"], item["label"])), CELL),
                         Paragraph(f"{item['score_pct']:.0f} of 100", CELL),
                         Paragraph(clean(reasons), CELL_MUTED)])
        story.append(KeepTogether([
            Paragraph("Closest pathways", HEADING),
            Paragraph(clean(classifier["method"]), SMALL),
            Spacer(1, 4),
            _table(rows, [WIDTH * 0.3, WIDTH * 0.16, WIDTH * 0.54]),
        ]))
        targets = [item for item in targets if item["kind"] == "role"]
    roles_only = classifier.get("state") == "ready"
    if targets:
        rows = [[Paragraph(text, CELL_HEAD) for text in
                 ("Role" if roles_only else "Pathway or role", "Similarity", "Shared skills")]]
        for item in targets[:5]:
            label = (PATHWAY_NAMES.get(item["family"], item["label"]) + " (pathway)"
                     if item["kind"] == "pathway"
                     else f"{item['label']} ({PATHWAY_NAMES.get(item['family'], '')})")
            rows.append([Paragraph(clean(label), CELL),
                         Paragraph(f"{item['similarity']:.2f}", CELL),
                         Paragraph(clean(", ".join(item["shared_skills"])), CELL_MUTED)])
        story.append(KeepTogether([
            Paragraph("Closest roles" if roles_only else "Closest pathways and roles", HEADING),
            Paragraph("Whose postings name your marked skills most often (cosine similarity, "
                      "0 to 1). This says which postings your skills resemble, not which career "
                      "fits you.", SMALL),
            Spacer(1, 4),
            _table(rows, [WIDTH * 0.42, WIDTH * 0.14, WIDTH * 0.44]),
        ]))

    if gap["other_known"]:
        names = ", ".join(
            clean(item["name"]) + (f" ({share(item['share_pct'])})" if item["share_pct"] else
                                   " (not named here)")
            for item in gap["other_known"])
        story += [Paragraph("Your other marked skills", HEADING), Paragraph(names, BODY)]

    story += [PageBreak(), Paragraph("Method and sources", HEADING)]
    for text in [
        f"<b>What is counted.</b> {clean(profile['percentage_definition'])}. A posting counts once "
        "however often it names a skill; postings that name no tracked skill stay in the "
        "denominators.",
        f"<b>Window.</b> {clean(months)}, pooled. Months are not reweighted, so larger months "
        "count for more. Figures are withheld unless extraction finished for every month and "
        f"at least {profile['minimum_sample']} postings are in the filter.",
        "<b>Coverage.</b> The share of the 30 most named skills that you marked, and the same "
        "weighted by how often each is named. It compares your list with what postings name; it "
        "does not measure readiness or competence.",
        "<b>Your skills.</b> Skills you marked by hand or confirmed from a CV. Nothing else about "
        "you is used, and no CV is stored.",
    ]:
        story += [Paragraph(text, BODY), Spacer(1, 5)]
    story += [Paragraph("Limits", HEADING)]
    for text in [*gap["caveats"], *gap["limitations"]]:
        story += [Paragraph(f"&bull; {clean(text)}", BODY), Spacer(1, 3)]
    details = [
        ("Dataset", f"{provenance['source_url']} (revision {provenance['source_version']})"),
        ("Postings dated",
         f"{provenance['data_start']} to before {provenance['data_end_exclusive']}"),
        ("Skill vocabulary", provenance.get("taxonomy_version") or "unknown"),
        ("Extraction", f"{provenance.get('extraction_method') or 'unknown'} matching, batch "
                       f"{provenance['batch_id'][:12]}"),
        *([("Role labels", f"{filters['role_version']} (automatic, not yet reviewed)")]
          if filters.get("target_role") else []),
        ("Report", f"{gap['gap_id']}, {gap['version']}, generated {day(generated, '%B')} "
                   f"{generated:%H:%M} UTC"),
    ]
    rows = [[Paragraph(clean(label), CELL_MUTED), Paragraph(clean(value), CELL)]
            for label, value in details]
    story += [Paragraph("Provenance", HEADING),
              _table([[Paragraph("Item", CELL_HEAD), Paragraph("Value", CELL_HEAD)], *rows],
                     [WIDTH * 0.24, WIDTH * 0.76], zebra=False)]

    buffer = io.BytesIO()
    document = BaseDocTemplate(
        buffer, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=20 * mm,
        bottomMargin=18 * mm, title=f"Skills gap report: {target}",
        author="Temporal Skills Engine", subject=f"{target}, {months}",
        creator="Temporal Skills Engine", invariant=True,
    )
    document.addPageTemplates([PageTemplate(id="page", frames=[Frame(
        MARGIN, 18 * mm, WIDTH, A4[1] - 38 * mm, id="body", leftPadding=0, rightPadding=0,
        topPadding=0, bottomPadding=0)])])
    header = drawable(f"Temporal Skills  |  Skills gap report: {target}")
    footer = f"Report {gap['gap_id']}  |  {months}  |  generated {day(generated)}"
    document.build(story, canvasmaker=lambda *args, **kwargs: NumberedCanvas(
        *args, header=header, footer=drawable(footer), **kwargs))
    return buffer.getvalue()
