Generated with the built-in image-generation tool. Model selection is not exposed by this tool.

Use case: infographic-diagram.
Create a polished, publication-ready high-level SYSTEM ARCHITECTURE diagram for a university thesis and presentation. Landscape 16:9, large high-resolution image, pure white background, abundant whitespace, crisp readable sans-serif text, thin charcoal arrows, clean recognizable technology logos with short labels. Visual language like a simple white architecture diagram featuring Flutter/FastAPI/Firebase logos, but use ONLY this project's correct stack below. No decorative illustration, gradients, 3D, dark grid or tiny paragraphs.

Title at top: "System Architecture"
Small subtitle: "Temporal Skills Analysis"

Two clearly separated horizontal areas with very light gray outlines and small section labels. Upper area "Interactive application"; lower area "Offline data preparation". External Clerk must be OUTSIDE the application's boundary (at upper right), not presented as internally hosted.

UPPER AREA: left-to-right readable flow:
1. simple person/laptop icon labelled "Students"
2. React atom logo labelled "React frontend", smaller line "Skills · CV upload · Gap report"
3. FastAPI teal logo labelled "FastAPI backend", smaller two lines "CV skill extraction · Gap analysis" and "Pathway ranking · PDF reports"
4. PostgreSQL elephant logo/cylinder labelled "PostgreSQL", smaller line "Postings · Skills · Profiles · Reports"
Connections: Students ↔ React frontend; React frontend ↔ FastAPI backend, short label "HTTPS / API"; FastAPI backend ↔ PostgreSQL, short label "Read / write".
Above the React/backend portion, external Clerk logo/wordmark labelled "Clerk" and smaller "Authentication". A clear line from React to Clerk labelled "Sign in"; a distinct line from backend to Clerk labelled "Verify session". Route both neatly without crossing other elements. Clerk is external; do not add Firebase.
Backend is ONE application, not multiple independent microservices. The backend contains its CV inference and stored pathway model; no external online Qwen service.

LOWER AREA: clean left-to-right pipeline of five evenly spaced simple icon-and-label blocks:
"Job posting archive" with document stack icon and smaller "OpenJobData"
→ "CPU screening" with CPU/scikit-learn style icon and smaller "TF-IDF + Logistic Regression"
→ "LLM extraction" with simple neural-network/GPU icon and smaller "Qwen · ChatGPT · Groq"
→ "Merge and curate" with merge icon and smaller "Accepted outputs + baseline"
→ "Publish reports" with database/upload icon.
Arrow from "Publish reports" up to PostgreSQL, label "Completed reporting batch"; route to the database at far right, avoiding upper flow arrows.
A small supplemental box below "Merge and curate" labelled "Baseline dictionary extraction", with a single upward arrow feeding the merge stage.
A restrained footnote at bottom: "Large-scale extraction runs offline; user requests use published results."

Keep all labels exactly spelled, concise and legible. Logos are visual aids with text labels; do not invent additional products. Do not show deployment providers, GPU rental pricing, counts, JSON properties, SQL statements, code, network ports or detailed method names. Clear visual hierarchy, centered title, consistent icon sizes, uncluttered arrows and generous margins. This is a high-level architecture view, not a detailed UML component diagram.
