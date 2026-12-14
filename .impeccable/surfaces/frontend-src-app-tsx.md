---
version: 1
slug: "frontend-src-app-tsx"
primary_target: "frontend/src/App.tsx"
related_targets: []
---

# Review screen (frontend/)

Mode: operate. Audience: the builder, non-technical analysts, SQL-literate reviewers, demo viewers; desktop and phone.
Job: ask a question in English, review the AI's SQL, approve or reject, read results.

## Direction contract

THESIS: Every query carries a mandatory disclosure strip, like the RERA strip on an Indian site hoarding: what the AI saw, tables, scan, guard. Refuses the grey chat-left/SQL-right SaaS default.

OWN-WORLD: Hoarding green #0E4D3A shell and primary actions; caution yellow #FFC20E with black for attention and sensitive data; concrete grey #D9D8D3 ground; black #141414 rail; white boards. Saira Condensed for numbers and labels, Noto Sans body, JetBrains Mono SQL. Square corners, flat colour, no gradients or glows.

STORY: The reviewer sees exactly what the AI was given and what the SQL will do, confirms it matches, and only then runs it; results stay with them.

FIRST VIEWPORT: Green top bar (name, Review/History/What the AI sees, read-only badge). Black request rail left with VQ numbers and statuses. Centre: ask bar, the open request board (VQ number, condensed title, explanation, table chips, English/SQL toggle, SQL editor), disclosure strip pinned under it; right column: huge scan figure against the 200 MB cap, warnings on a fixed H/M/L ramp. Foot: caution-striped approve bar (confirm checkbox, reason when sensitive, Reject, Approve & run).

FORM: Site Hoarding, candidate 7 of my ordered list (re-roll 1), seed:7bf584de96c80724. Raises: hierarchy by scale; fixed severity ramp; strict VQ numbering; honest English/SQL toggle; fixed colour per table.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
