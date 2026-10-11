# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

The capstone developer reviews private university job-alert emails, prepares
training data, and demonstrates the extraction workflow to project assessors.

## Product Purpose

Temporal Skills Engine supports evidence-based temporal skill-gap analysis for
the Kenyan technology labour market. This dashboard is the private development
workbench, not the eventual public career-guidance interface.

## Operating Context

React/Vite frontend, FastAPI backend, PostgreSQL application persistence, and
private local annotation files. Email boundary review precedes technical-skill
annotation. Development and training queues have separate labels.

## Capabilities and Constraints

Existing workflows: email review, skill annotation, skill curation, extraction
with dictionary/pretrained GLiNER/hybrid methods, and saved extraction history.
Fine-tuning and temporal analytics are not yet implemented dashboard features.
The holdout must remain hidden from routine review. Source evidence, character
offsets, timestamps, and saved labels must survive frontend changes unchanged.

## Brand Commitments

The user selected the official shadcn sidebar-03 example: persistent grouped
navigation with submenus, breadcrumbs, dark neutral surfaces, and a clear active
page. The redesign covers the shell and existing workspaces.

## Product Principles

- Make the next review action findable without returning to a landing screen.
- Clearly distinguish automatic predictions from verified human annotations.
- Show live evidence and unavailable states; never fabricate progress.
- Protect unsaved work and maintain development/training separation.

## Accessibility & Inclusion

Keyboard-operable navigation and forms, visible focus, readable contrast, and
mobile navigation with an accessible close action.
