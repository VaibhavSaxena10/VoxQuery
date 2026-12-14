# VoxQuery design: simple for now

The review screen uses a deliberately plain, neutral style until the frontend is redesigned.
All styling lives in `frontend/src/styles.css`; class names are stable, so a restyle only touches that file.

- **Colours:** white panels on light grey (#F6F7F9), text #1F2328, muted #59636E, borders #D8DEE4, one blue accent (#2563EB) for the primary action and focus.
- **States:** yellow = awaiting you / customer data, green = ran, red = failed or reject.
- **Type:** system UI font; monospace only for SQL and column names.
- **Shapes:** 8px radius panels, pill-shaped status badges, no shadows or animation (apart from the loading spinner).
- **Layout:** request list on the left, work area on the right; on phones the list becomes a sideways strip.
