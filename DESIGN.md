# VoxQuery design: the night survey

A property map after dark. The city is quiet green, and marigold lights up where something matches or where a person has to act.
Each strong colour has one job, so the screen says who has to act and what the AI can't see.
Tokens and styles live in `frontend/src/styles.css`.

## Colour
- **Ground `#131209`,** panels `#1F1F1F`, lines `#313131`. Backgrounds are flat.
- **Marigold `#FFC20E`: a person has to act.** The frame round the question box, the decision panel, the AI's question, "needs you" badges. Also the logo, matching towers in the city, the selected step or part, customer tables inside SQL, and the "you" panels.
- **Green: checked, and the SQL.** Buttons and ticks `#1A6049`, SQL on `#0A3A2C`, links and focus `#7FD0A3`.
- **Light bar: hidden from the AI.** Redacted IDs, emails and phone numbers, and hidden columns.
- **Red `#B42318`: stopped.** Failures, rejection, refused SQL, high warnings, and the mic while listening. Red text is `#FF9D90`.
- The question box and marigold panels redefine the tokens with light values, so anything placed inside them stays readable.
- Customer data is an outlined tag with a lock. No status relies on colour alone.

## Type
- **Poppins** for the interface: one family with Latin and Devanagari, so English and Hindi questions match. Weights 400, 500 and 600. No italics.
- **Geist Mono** only for SQL, table names and column names.
- Sizes follow the Tailwind scale and are used through the named styles in `:root` (`--heading-4`, `--body-6`, `--button-md`).
- The Ask heading is the only gradient, white to `#9B9B9B`, on text only.
- Fonts are bundled. The screen makes no requests to other sites.

## Spacing, shape, icons
- Spacing uses only the `--s-*` tokens: 2, 4, 8, 12, 16, 24, 32, 40, 48, 64, 80, 96.
- Radius 8, 12, 16 or 24. A shape inside another takes the outer radius minus the gap.
- Borders go all the way round a card or not at all. Icons are Phosphor.

## Layout
- A floating bar holds navigation, the number waiting for you, and the connection. Under 640px it opens a full height menu.
- In review, the decision panel stays in view beside the explanation, warnings and SQL.
- Order in review: explanation, warnings and assumptions, SQL, what was sent, decision.
- The Ask screen tells the story in seven parts: question box and city, replay, try to break it, who sees what, the promise, how it is built, limits. Requests waiting for you come straight after the question box.
- In the replay an auto rickshaw carries the question between the AI, your computer and BigQuery. The gate before BigQuery lifts only after the sample is approved. On narrow screens the view follows the auto.
- The replay is sample data, says so, and never calls the server. "Try to break it" uses the real guard and redactor through `/api/try`.
- The test counts under "How it is built" are typed into `Story.tsx`. Update them when the tests change.
- The five-step path (asked, SQL written, checks, approval, run) heads every request and shows recorded facts only.
- Under 1200px the decision follows the content. Under 900px the city moves above the question. Under 640px history and column tables stack.

## Behaviour
- Each finished step in a request opens a panel with what happened in it: time, model, tokens, cost, checks and decisions. Only recorded facts are shown, and older requests say when something wasn't recorded.
- The city is decoration. Its lit towers are a pattern that changes as you type or point at an example, never a query result.
- Approve stays locked until the box is ticked and, for customer data, a reason is given. The panel says what is missing.
- Edited SQL lines are marked, before and after the run.
- Motion uses one curve, `cubic-bezier(0.22, 1, 0.36, 1)`, on transform, opacity and colour. Sections reveal once; the tagline lights up word by word. The replay uses GSAP, eased to match. Reduced motion shows everything at once.
- When BigQuery is not connected, the setup card says what to change. The raw error sits under "Error details".
- Buttons name the action; errors say what happened and keep what was typed.
