# VoxQuery design: the property signboard

The review screen borrows from Indian property boards: a deep green frame, marigold panels, heavy condensed lettering.
Each strong colour has one job, so the screen says who has to act and what the AI can't see.
Tokens and styles live in `frontend/src/styles.css`.

## Colour
- **Marigold `#FFC20E`: a person has to act.** The ask panel, the decision panel, the AI's question, "needs you" badges. Never decoration. (Two exceptions: the logo, and customer tables inside SQL.)
- **Green `#0E4D3A`: the frame, primary buttons, and anything already checked.** SQL sits on the deeper `#0A3A2C`.
- **Ink bar `#12211B`: hidden from the AI.** Redacted IDs, emails and phone numbers, and hidden columns.
- **Red `#B42318`: stopped.** Failures, rejection, high warnings, and the mic while listening.
- Customer data is an outlined tag with a lock. No status relies on colour alone.

## Type
- **Anek Latin and Anek Devanagari** for the interface, so English and Hindi questions match. Headings are heavy and slightly condensed.
- **Spline Sans Mono** only for SQL, table names and column names.
- Fonts are bundled. The screen makes no requests to other sites.

## Layout
- Desktop: green rail (navigation, requests, connection) and a white work area. In review, the decision panel stays in view beside the explanation, warnings and SQL.
- Order in review: explanation, warnings and assumptions, SQL, what was sent, decision.
- The five-step path (asked, SQL written, checks, approval, run) heads every request and shows recorded facts only.
- Under 1200px the decision follows the content. Under 900px the rail becomes a top bar and History replaces the request list. Under 640px history and column tables stack.

## Behaviour
- Approve stays locked until the box is ticked and, for customer data, a reason is given. The panel says what is missing.
- Edited SQL lines are marked, before and after the run.
- Motion is limited to hover, press, loading and the listening dot, and is off under reduced motion.
- Buttons name the action; errors say what happened and keep what was typed.
