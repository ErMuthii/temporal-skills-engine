---
name: Temporal Skills Engine
description: Distinct dark administrator workbench and light student evidence guide.
colors:
  background: "#101011"
  foreground: "#eeeeef"
  card: "#19191b"
  card-foreground: "#eeeeef"
  popover: "#202023"
  popover-foreground: "#eeeeef"
  primary: "#abc5ff"
  primary-foreground: "#10264c"
  secondary: "#29292c"
  secondary-foreground: "#eeeeef"
  muted: "#212124"
  muted-foreground: "#aaaab3"
  accent: "#2b2b30"
  accent-foreground: "#ffffff"
  destructive: "#ffaca3"
  border: "#333338"
  input: "#414149"
  ring: "#abc5ff"
  sidebar: "#18181a"
  sidebar-foreground: "#dfdfe4"
  sidebar-primary: "#abc5ff"
  sidebar-primary-foreground: "#10264c"
  sidebar-accent: "#2c2c30"
  sidebar-accent-foreground: "#ffffff"
  sidebar-border: "#303034"
  sidebar-ring: "#abc5ff"
  success: "#a4d9b5"
  success-surface: "#1b3025"
  warning: "#e5c58a"
  warning-surface: "#30291d"
  student-background: "#f5f7fb"
  student-foreground: "#172438"
  student-card: "#ffffff"
  student-primary: "#245ad1"
  student-primary-foreground: "#ffffff"
  student-secondary: "#e7edf8"
  student-muted-foreground: "#53627a"
  student-accent: "#edf3ff"
  student-border: "#dce4ef"
  student-border-strong: "#cbd7e8"
  student-rule: "#e6edf6"
  student-input: "#bac7d9"
  student-ink-secondary: "#3f5069"
  student-primary-ink: "#173f8c"
  student-primary-soft: "#a9c3f5"
  student-border-accent: "#7fa6e3"
  student-surface-sunken: "#f6f8fc"
  student-mark: "#dfeaff"
typography:
  headline:
    fontFamily: '"Geist Variable", ui-sans-serif, system-ui, sans-serif'
    fontSize: "1.5rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "-0.02em"
  title:
    fontFamily: '"Geist Variable", ui-sans-serif, system-ui, sans-serif'
    fontSize: "1.1875rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "-0.012em"
  subtitle:
    fontFamily: '"Geist Variable", ui-sans-serif, system-ui, sans-serif'
    fontSize: "1rem"
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontFamily: '"Geist Variable", ui-sans-serif, system-ui, sans-serif'
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.6
  label:
    fontFamily: '"Geist Variable", ui-sans-serif, system-ui, sans-serif'
    fontSize: "0.875rem"
    fontWeight: 500
    lineHeight: "1.25rem"
  caption:
    fontFamily: '"Geist Variable", ui-sans-serif, system-ui, sans-serif'
    fontSize: "0.8125rem"
    fontWeight: 400
    lineHeight: "1.25rem"
  data:
    fontFamily: '"Geist Mono Variable", ui-monospace, SFMono-Regular, Menlo, monospace'
    fontSize: "0.75rem"
    fontWeight: 500
    letterSpacing: "0.02em"
  source:
    fontFamily: '"Geist Mono Variable", ui-monospace, SFMono-Regular, Menlo, monospace'
    fontSize: "0.8125rem"
    lineHeight: 1.65
  student-body:
    fontFamily: '"Geist Variable", ui-sans-serif, system-ui, sans-serif'
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: 1.6
  student-display:
    fontFamily: '"Newsreader Variable", "Iowan Old Style", Georgia, serif'
    fontSize: "clamp(1.875rem, 1.5rem + 1vw, 2.25rem)"
    fontWeight: 450
    lineHeight: 1.08
    letterSpacing: "-0.015em"
rounded:
  sm: "4px"
  md: "6px"
  lg: "0.5rem"
  xl: "12px"
  panel: "0.75rem"
  mark: "3px"
  pill: "999px"
spacing:
  unit: "0.25rem"
  xs: "0.5rem"
  sm: "0.75rem"
  md: "1rem"
  lg: "1.25rem"
  xl: "1.5rem"
  page: "1.75rem"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.primary-foreground}"
    typography: "{typography.label}"
    rounded: "{rounded.lg}"
    padding: "0 0.625rem"
    height: "2rem"
  button-outline:
    backgroundColor: "color-mix(in oklab, #414149 30%, transparent)"
    textColor: "{colors.foreground}"
    typography: "{typography.label}"
    rounded: "{rounded.lg}"
    padding: "0 0.625rem"
    height: "2rem"
  button-secondary:
    backgroundColor: "{colors.secondary}"
    textColor: "{colors.secondary-foreground}"
    typography: "{typography.label}"
    rounded: "{rounded.lg}"
    padding: "0 0.625rem"
    height: "2rem"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.foreground}"
    typography: "{typography.label}"
    rounded: "{rounded.lg}"
    padding: "0 0.625rem"
    height: "2rem"
  button-destructive:
    backgroundColor: "color-mix(in oklab, #ffaca3 20%, transparent)"
    textColor: "{colors.destructive}"
    typography: "{typography.label}"
    rounded: "{rounded.lg}"
    padding: "0 0.625rem"
    height: "2rem"
  button-link:
    backgroundColor: "transparent"
    textColor: "{colors.primary}"
    typography: "{typography.label}"
    rounded: "{rounded.lg}"
    padding: "0 0.625rem"
    height: "2rem"
  input:
    backgroundColor: "color-mix(in oklab, #414149 30%, transparent)"
    textColor: "{colors.foreground}"
    rounded: "{rounded.lg}"
    padding: "0.25rem 0.625rem"
    height: "36px"
    width: "100%"
  navigation-active:
    backgroundColor: "{colors.sidebar-accent}"
    textColor: "{colors.sidebar-accent-foreground}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    padding: "0.5rem"
    height: "2rem"
  badge-secondary:
    backgroundColor: "{colors.secondary}"
    textColor: "{colors.secondary-foreground}"
    typography: "{typography.caption}"
    rounded: "{rounded.pill}"
    padding: "0.125rem 0.5rem"
    height: "1.25rem"
  source-card:
    backgroundColor: "{colors.card}"
    textColor: "{colors.card-foreground}"
    rounded: "{rounded.panel}"
    width: "100%"
  student-primary-button:
    backgroundColor: "{colors.student-primary}"
    textColor: "{colors.student-primary-foreground}"
    rounded: "{rounded.lg}"
    height: "36px"
  student-panel:
    backgroundColor: "{colors.student-card}"
    textColor: "{colors.student-foreground}"
    rounded: "{rounded.panel}"
    width: "100%"
---

# Design System: Temporal Skills Engine

## Overview

**Creative North Star: "Two Modes of Evidence"**

The administrator's user-pinned shadcn sidebar-03 example remains the authority for its development workbench: dark neutral surfaces, persistent grouped navigation, breadcrumbs and a clear active page. This is an Operate interface. Its character is quiet, precise and evidence-led; the work remains more prominent than the shell.

The signed-in student explorer is a separate light Operate surface. Its Career Dreamer-inspired ease becomes an evidence field guide: porcelain ground, deep ink, confident cobalt selection, and editorial Newsreader page titles. Geist interface text, Geist Mono data and source-backed language connect the two surfaces, but the student tokens are scoped to `.career-shell` and `.career-auth-screen`; they must not be applied to the administrator's dark shell.

**Key Characteristics:**

- Dark neutral shell with gently lighter working surfaces.
- Grouped workflow navigation and compact, readable controls.
- Pale blue actions; explicit semantic status text.
- Evidence-first source/editor panels and restrained borders.
- A bright student pathway and market explorer with selected data synchronized to its timeline and source excerpts.

This document captures the implemented systems, not a seed. Values come from `frontend/src/index.css`, `frontend/src/components/ui`, the dashboard/workspace components, and `frontend/src/CareerApp.tsx`. Unprefixed frontmatter tokens describe the administrator's dark defaults; `student-*` tokens describe the scoped student overrides. The frontmatter is normative; the sidecar extends it with previews, motion and responsive metadata.

## Colors

The administrator's palette is charcoal and chalk with a restrained pale-blue action accent. The student palette is porcelain and ink with a stronger cobalt selection accent. Canonical values remain the implemented hex strings; status colors are functional, not decorative.

### Primary

- **Pale Action Blue** (`primary`, `sidebar-primary`): primary actions, brand symbol, selectable-source hints and selected extraction evidence.
- **Deep Blue Ink** (`primary-foreground`, `sidebar-primary-foreground`): text and icons on the blue fill.
- **Focus Blue** (`ring`, `sidebar-ring`): visible keyboard focus, not a substitute for an active navigation state.

### Neutral

- **Workbench Charcoal** (`background`): the page and source-reading surface.
- **Panel Charcoal** (`card`): working cards, sticky editor headers and actions.
- **Popover Charcoal** (`popover`): transient dialogs and overlays.
- **Sidebar Charcoal** (`sidebar`): the persistent navigation surface.
- **Chalk** (`foreground`, `card-foreground`, `popover-foreground`, `secondary-foreground`): primary reading and control text.
- **Sidebar Chalk** (`sidebar-foreground`): ordinary navigation and shell text.
- **Quiet Ash** (`muted-foreground`): helper text, metadata, captions and connection checking.
- **Muted Charcoal** (`muted`): subdued regions and control hover layers.
- **Secondary Charcoal** (`secondary`): secondary actions and pending-count badges.
- **Interaction Charcoal** (`accent`): selected extraction rows and interactive source-line hover.
- **Navigation Charcoal** (`sidebar-accent`): hover and current-page fill.
- **White Interaction Ink** (`accent-foreground`, `sidebar-accent-foreground`): strong interaction-state text.
- **Quiet Stroke** (`border`), **Field Stroke** (`input`) and **Sidebar Stroke** (`sidebar-border`): panel, field and navigation separators respectively.

### Semantic status

- **Soft Coral** (`destructive`): unavailable API, errors and the discard-draft action.
- **Sage** (`success`): connected API and successful review notices.
- **Warm Sand** (`warning`): queue-unavailable messages.
- `success-surface` and `warning-surface` are declared support surfaces; current connection/queue states primarily use text rather than filled alerts.

### Student surface

- **Porcelain Canvas** (`student-background`) and **White Paper** (`student-card`): the student page and its flat report panels.
- **Deep Ink** (`student-foreground`) and **Readable Slate** (`student-muted-foreground`): primary findings and secondary coverage or method text.
- **Evidence Cobalt** (`student-primary`): selected pathway, active ranked bar, monthly observation, links and visible focus. **White Ink** (`student-primary-foreground`) sits on its filled controls.
- **Quiet Blue Wash** (`student-accent`, `student-secondary`): selected rows, hovered tiles and secondary actions. **Mark Blue** (`student-mark`) highlights the matched skill inside an excerpt.
- **Cobalt Ink** (`student-primary-ink`): links and emphasis set on white. **Soft Cobalt** (`student-primary-soft`) fills chart points and related coverage; **Accent Border** (`student-border-accent`) outlines a hovered tile.
- **Supporting Slate** (`student-ink-secondary`): copy that supports a finding without being the finding.
- **Graphite Rules** (`student-border`, `student-border-strong`, `student-rule`, `student-input`): panel edges, chip edges, row dividers inside a panel, and fields. No elevation.
- **Sunken Paper** (`student-surface-sunken`): quotes, tiles and the bubble field set inside a white panel.
- **Change colours:** bubbles that rose are green (`data-rising`), fell are red (`data-falling`), held steady are blue (`data-steady`), and have no comparison stay grey (`data-unknown`); each tone has a matching stroke. Written changes use `change-up` green and `change-down` red, always with a ▲ or ▼ arrow and the words "up" or "down", so colour is never the only signal.

Student colours are defined once as custom properties on `.career-shell` in `frontend/src/styles/career.css`; component rules reference those properties, never raw hex values.

**The Scoped Palette Rule.** Student colors live inside the career shell and auth screen; the dark admin tokens and sidebar are unchanged.

**The Evidence Rule.** Use color with an explicit status label or explanation. A prediction is never styled or described as a verified human annotation.

## Typography

Three voices, each with one job, all imported locally as variable fonts:

- **Interface — Geist Variable:** controls, navigation, prose and headings on both surfaces.
- **Data — Geist Mono Variable:** numbered email lines, chart axis ticks, monthly observation tiles, list values, review progress and version strings. Large headline numbers stay in Geist with tabular numerals, because mono looks heavy above about 20px.
- **Display — Newsreader Variable (student surface only):** page titles and the sign-in heading. Its optical-size axis keeps it crisp at 32px and refined at 44px. The administrator workbench never uses the serif.

Sizes come from one nine-step scale in `frontend/src/styles/tokens.css` (`--type-micro` 12px, `--type-small` 13px, `--type-body` 14px, `--type-body-lg` 15px, `--type-subheading` 16px, `--type-heading` 19px, `--type-title` 24px, `--type-metric` 28px, `--type-display` 30–36px). Weights are 400, 500 and 600; the serif display uses 450. Tracking tightens as size grows (−0.015em serif display, −0.02em titles, −0.012em headings) and opens slightly for 12px mono labels (+0.02em). Bubble labels inside the landscape chart are the one exception at 11px, sized to fit the smallest circles.

### Hierarchy

- **Headline:** admin page heading at the title step (24px), semibold, −0.02em. No oversized marketing display scale.
- **Title / Subtitle:** section headings (19px) and working-card headings (16px).
- **Body:** 14px on the workbench, 15px on the student surface. Introductory descriptions stop at (72ch); action descriptions at (66ch).
- **Label / Caption:** controls and navigation at 14px; metadata, helper text and captions at 13px.
- **Data / Source:** 12px mono for labels and ticks; 13px mono for numbered email lines, which preserve whitespace and wrap long content. Skill prose stays Geist at (14px/1.8).
- Review progress reads "12 / 240" in the data voice above a thin progress line (shared `ReviewProgress` component); the overview queue table uses the same line. Character offsets are set in mono.

Student page titles use the serif display step with balanced wrapping; section and card headings stay in Geist. Posting counts, percentages and monthly observations use tabular numerals. Skill labels and evidence excerpts stay readable before any decorative treatment.

**The Readability Rule.** Keep helper text legible with the muted-foreground token; do not lower its opacity into decorative grey.

## Layout

The desktop shell is a full-height flex layout with an off-canvas-capable sidebar (16rem), a main inset and a breadcrumb header (minimum 65px). Content is centered, fluid, capped at (1700px), and padded by (1.75rem). The sidebar's mobile sheet is (18rem); its icon-width primitive exists in the library but the shipped shell uses off-canvas collapse.

Review and extraction pair source evidence with an editor/results panel in a (1.1fr / 1fr) grid with (1.25rem) gaps. Toolbars use (1fr / 1.2fr / auto); the skill toolbar uses (2fr / auto / 1fr). Fields have zero-minimum columns and long evidence wraps instead of widening the viewport.

At widths at or below (1100px), source/editor and extraction pairs stack; review headings stack too. Below (768px), navigation becomes a sheet, content padding becomes (1.25rem 1rem), header padding becomes (0.75rem 1rem), toolbars become one column and overview actions stack. The queue table becomes a sequence of vertically grouped rows with its header hidden; role boundary fields become one column. The header connection indicator hides on mobile, but its sidebar-footer status remains available.

Desktop source reading is capped at (64vh), extraction source at (60vh), and the editor at (min(78vh, 1000px)). Below (768px), source caps become (50vh) and the editor cap (78vh). Editor headers and bottom actions remain sticky within the editor's scroll area. Mobile editor action buttons have a minimum height of (40px).

The student page uses a white top bar and a centered main canvas capped at (1380px). Below (760px) the links collapse behind a **Menu** button (44px) while the account menu stays visible beside it; links are 44px tall in the open panel. The landing page (Explore) starts from the student's own skills: the "Start from your CV" panel, then the pathway chips ("Which pathway are you aiming for?"), then the skills those postings name most often across every month combined (ranked rows with a bar and an "On your list" badge), with a smaller "Movement in" month panel of Rising and Falling skills below as context (one column on narrow screens). Interest, location and period are one shared choice across pages. Every student page opens with a compact head: a serif title, one line of context and a fact strip (postings in the month, skills observed, months covered) in the data voice. On the Skills and My skills pages the filters collapse to a one-line summary ("Showing All digital tech · All locations · Jun–Sep 2026 combined") that sticks to the top while the page scrolls; **Edit filters** opens the controls inline and **Reset my choices** sits beside it rather than in the navigation. The Skills page (which replaced the separate landscape and trends pages) opens on a ranked list pooled over every month (rank, bar, exact share, latest monthly change, a sparkline of every month), with one detail panel sticky beside it: the pooled headline, the monthly chart, the checked summary for the latest complete month and source evidence (three excerpts, the rest behind **Show more**). Choosing a month in the chart or the Period control switches the page to that month. The bubble overview is one click away, shows the 24 most common skills, and shares the same detail panel. My gap report is a preview with the PDF download as its main action. Below (900px) these side panels stack and stop sticking. These are student breakpoints, not replacements for the admin sidebar behavior.

## Elevation & Depth

Working surfaces are flat: tonal separation and single-pixel borders establish hierarchy. Do not add floating-card shadows to resting workspace panels. The mobile sheet uses the existing library shadow; confirmation dialogs use a fine foreground ring instead of an ambient card shadow.

- **Sheet elevation:** `0 10px 15px -3px rgb(0 0 0 / 0.1), 0 4px 6px -4px rgb(0 0 0 / 0.1)`.
- **Control focus:** a (3px) half-strength focus-blue ring and focus-border change; global keyboard outlines are (2px) with (3px) offset.
- **Sidebar focus:** a (2px) sidebar-ring treatment.
- **Dialog boundary:** a (1px) foreground ring at (10%) opacity.
- Modal backdrops use black at (10%) with a small backdrop blur when supported.

**The Flat Work Rule.** Reserve elevation for transient layers and focus. Resting evidence, editor and results cards stay flat.

The student report follows the same flat-at-rest principle with white panels, pale blue insight fill and fine graphite rules. Cobalt marks active data, not depth; no ambient card shadow is needed to make the evidence hierarchy clear.

## Shapes

Three radii do the work. Controls use the base radius (0.5rem), which also drives the library's small (4px), medium (6px), large (8px) and extra-large (12px) steps; navigation rows use the medium step. Panels and working cards use the panel radius (0.75rem). Highlights and measurement bars use the mark radius (3px). Only chips and count badges are pills.

Most separators and card boundaries are (1px). Source/card overflow is clipped at the card edge while reading areas handle their own scrolling. Extraction highlights use the mark radius; these are evidence marks, not pills.

Student panels share the panel radius; tiles and quotes nested inside a panel step down to the control radius. Coverage and ranked bars use the mark radius so their lengths read as measurements rather than pills. Optional focus chips are pills and show their active state with cobalt fill.

## Components

### Buttons

Compact and restrained. The default button is (32px) high with (10px) horizontal padding, (14px) medium text and (16px) icons. Small buttons are (28px); large are (36px); icon buttons are square variants. Do not treat library button heights as a universal mobile touch-target claim: editor actions receive the explicit mobile (40px) minimum.

- **Primary:** pale-blue fill and blue-ink text; hover reduces fill to (80%).
- **Outline:** field-stroke border and (30%) field-stroke background in the shipped dark theme; hover reaches (50%).
- **Secondary:** secondary-charcoal fill; hover mixes (5%) foreground into it in OKLCH.
- **Ghost:** transparent at rest; dark-theme hover uses muted fill at (50%).
- **Destructive:** coral text over coral at (20%); hover reaches (30%). Reserved for the explicit discard-draft choice.
- **Link:** pale-blue text; hover adds an underline with (4px) offset.
- Focus changes border and adds the focus ring. Disabled controls become non-interactive and (50%) opaque. Non-popup buttons scale to (0.97) while pressed and ease back in (120ms).

### Badges

Compact count or state capsules, not large promotional chips. Secondary badges show pending counts; outline badges show unsaved changes. They use (20px) height, (12px) medium text and (8px) horizontal padding.

### Cards / Containers

Source and editor cards use card charcoal, a single quiet border and the panel radius. Headers use (1.1rem 1.25rem) padding and a lower divider. Source reading is background charcoal. Label cards keep headers and action strips sticky; role/mention rows use dividers rather than another nested card shell.

### Inputs / Fields

Dark fields use a field-stroke border, its (30%) fill, the base radius and (10px) horizontal padding. The global field override establishes a minimum (36px) height for inputs and native selects. Text inputs use (16px) text on mobile and (14px) at the (768px) breakpoint. Labels sit above inputs, with a (0.4rem) gap and (1.5) line-height; radio labels stay inline.

Focus uses the shared ring. Invalid fields use coral borders and a coral ring; disabled fields lower opacity and prevent interaction. Native selects retain native option behavior and show a small chevron. The skill picker is a labeled select-plus-input composition, not a custom faux combobox.

### Navigation

Persistent grouped sidebar-03 navigation uses standard shadcn/Base UI primitives, compact line icons, readable labels and indented submenus with a left border. Hover, press and active use navigation charcoal; the active root item gains medium weight. Current links carry `aria-current="page"`. Breadcrumbs describe the selected workspace.

The mobile sheet has an explicitly labeled close control; choosing a destination closes it. The shell offers a keyboard skip link and a sidebar toggle. The implemented shortcut is Command/Ctrl+B.

### Evidence and state patterns

Numbered email lines can become selectable for boundary picking; hover fill is only enabled in selection mode. Skill source prose preserves text selection. Extraction mention buttons use the accent fill on hover and `aria-pressed="true"`; the selected source span uses primary fill and primary-foreground ink.

Loading uses static skeletons (no pulse) or explicit loading text; on the student surface the content that replaces them fades in over (180ms). Errors and unavailable states explain the cause and recovery action without inventing counts. Success notices and progress statuses are announced by existing status/alert semantics. Unsaved drafts are visibly flagged and require an explicit keep-editing or discard decision before navigation.

Training email review includes an outline **Prefill proposed boundaries** action
inside the editor. Loaded proposals remain editable, explicitly unverified drafts.
Relevance, market evidence and dates are never inferred by this control. An inline
confirmation field precedes the sticky save actions; role edits clear confirmation.
Development email review keeps proposals hidden for independent evaluation.

Motion is short, grounded and has a reason. Every transition names its properties (never `all`) and uses the tokens in `tokens.css`: `--ease-out` (`cubic-bezier(0.23, 1, 0.32, 1)`), `--ease-in-out`, and `--duration-fast` 120ms, `--duration-base` 180ms, `--duration-slow` 240ms. These tokens also back Tailwind's `ease-out` and `ease-in-out` utilities. No linear easing on interface elements. Exits are faster than entrances.

- **Controls:** colour changes (150–180ms); press scale (120ms). Badges change colour only.
- **Sidebar:** slides over (200ms) with ease-out when clicked. ⌘B / Ctrl+B toggles land at once, because keyboard actions repeat too often to animate.
- **Mobile sheet:** enters over (240ms), leaves over (160ms); backdrop (150ms) in, (100ms) out. Confirmation dialog (100ms).
- **Student menu (≤760px):** fades down over (180ms), leaves over (120ms).
- **Disclosures:** `<details>` reveal their height over (180ms) and close over (120ms) where the browser supports `::details-content`; elsewhere they open instantly.
- **Bubble landscape:** the force layout settles in about a second rather than drifting; bubble radii ease (240ms) when the measure or filters change. The first tooltip fades and scales in from its anchor (120ms); moving straight to a neighbouring bubble shows the next tooltip at once.
- **Trend chart:** one halo slides to the selected month (180ms); the selected point's radius eases with it.
- **Curriculum coverage bar:** segments ease to their new proportions (240ms).
- **Skills views:** switching between the ranked list and bubbles fades the new view in (180ms); ranked bars ease to new lengths (240ms) when filters change; a newly selected skill's panel fades in. The filter panel fades down when opened.
- **My skills:** marking a skill shows it at once (the save confirms or reverts it), and the new row fades in (180ms).
- **Not animated, on purpose:** counting numbers, route changes, and staggered list entry when filters change.

Reduced-motion preference brings animations and transitions to (0.01ms), disables smooth scrolling, and makes the bubble layout appear already settled.

### Student pathway and evidence patterns

The career top bar is horizontal and simple, not the administrator's sidebar, and carries a serif wordmark instead of an icon. Movers read one line per skill: name, share and a compact change (▲ 1.3) in mono, with the typical move beside the Rising and Falling headings. The focus chips are optional filters that save as they are chosen; no pathway is required and there is no setup form. The landing page leads with the student's skills and the pooled ranking; the month panel below is context: a skill counts as a mover only when its month-on-month comparison is valid and at least 30 postings mention it, and the panel says how far a typical skill moved so small changes are not over-read. Marking known skills by hand lives on My skills, which follows the chosen pathway but looks up names from an unfiltered report so a marked skill never disappears.

The bubble landscape is an interactive overview: area approximates the chosen measure, color distinguishes the direction of month-on-month change, and position carries no meaning. The chart is a single tab stop; arrow keys move between bubbles in list order. Bubbles carry a ▲ or ▼ beside their share when the skill moved. Exact percentages and counts are repeated in the ranked list and the detail panel. Selecting a skill shows the monthly chart, a short plain-language summary (every number re-checked against the data), then source excerpts.

**One vocabulary.** Say "postings", never "posts" or "mentions"; say "up 1.3 points" or "down 1.3 points", never "-1.3 pp", and define points once under each page's filters. Describe what a mention is once, in "About these numbers", instead of repeating disclaimers.

**Evidence excerpts** start and end on word boundaries, highlight the matched skill, use ellipses where the text continues, and show dates in UTC in an unambiguous format. Source links say they open a new tab. The Skills page always shows a skill (the top one until another is chosen), and its summary and excerpts load without a click.

**Accessibility floor.** Links and buttons are at least 24px tall (44px on touch screens), every student control has a solid 2px focus ring, loading states stay light, and the account menu is never hidden inside a collapsed menu.

**The Source-Backed Finding Rule.** A prominent student percentage must be paired with its posting count, period and coverage context; color or chart height alone is never the claim.

## Do's and Don'ts

### Do:

- Do use the three shipped voices for their jobs (Geist for interface, Geist Mono for data, Newsreader for student titles) and the scale, radius and colour tokens rather than raw values.
- Do preserve the dark neutral sidebar-03 shell, quiet borders and explicit active navigation for the administrator.
- Do keep the student's porcelain-and-cobalt system scoped to its own shell and auth screen.
- Do show counts, coverage, dates and source excerpts beside student trend claims.
- Do pair semantic color with readable status text and honest unavailable states.
- Do wrap long evidence and stack workspaces at the implemented responsive thresholds.
- Do preserve visible keyboard focus, native fields and the mobile close action.
- Do keep source evidence visually separate from deliberate human annotations.

### Don't:

- Don't introduce decorative dashboard graphics, gradients or promotional hero treatments into the admin workbench.
- Don't apply the administrator's charcoal palette to the student explorer, or the student's light overrides to the administrator.
- Don't add ambient shadows to resting workspace cards.
- Don't lower helper-text contrast or remove keyboard focus.
- Don't fabricate queue totals, model quality claims or successful backend states.
- Don't turn automatic suggestions into verified-label styling.
- Don't expose the protected holdout as a navigation destination.
