// The public sign-in page. It loads Google's button, sends the ID token it returns to our server once,
// and the server sets an HttpOnly session cookie. Nothing here is secret: the app itself is only sent
// after sign-in.
(function () {
  const box = document.getElementById("signin");
  const error = document.getElementById("error");

  function fail(message) {
    error.textContent = message;
    error.hidden = false;
  }

  async function onCredential(response) {
    error.hidden = true;
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json", "X-VoxQuery": "1" },
        body: JSON.stringify({ credential: response.credential }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        fail(typeof data.detail === "string" ? data.detail : "Sign-in didn't work. Please try again.");
        return;
      }
      // Keep a deep link such as #/q/<id> that brought you here.
      window.location.replace("/" + (window.location.hash || ""));
    } catch {
      fail("Can't reach VoxQuery. Check your connection and try again.");
    }
  }

  // Resolves when Google's script (loaded by the page, in parallel) is ready.
  function googleReady() {
    return new Promise((resolve, reject) => {
      if (window.google && window.google.accounts) return resolve();
      const tag = document.getElementById("gsi");
      tag.addEventListener("load", () => resolve());
      tag.addEventListener("error", () => reject(new Error("blocked")));
    });
  }

  async function start() {
    const configLoad = fetch("/api/auth/config", { headers: { Accept: "application/json" } }).then((r) => r.json());
    let config;
    try {
      config = await configLoad;
    } catch {
      fail("Can't reach VoxQuery right now. Please try again in a minute.");
      return;
    }
    if (config.mode !== "google") {
      window.location.replace("/");
      return;
    }
    if (config.visitor_daily_questions) document.getElementById("limit").textContent = config.visitor_daily_questions;
    try {
      await googleReady();
    } catch {
      fail("Google sign-in didn't load. A browser extension may be blocking it.");
      return;
    }
    google.accounts.id.initialize({ client_id: config.client_id, callback: onCredential, ux_mode: "popup" });
    box.replaceChildren();
    google.accounts.id.renderButton(box, { theme: "filled_black", size: "large", shape: "pill", text: "signin_with", width: 280 });
  }

  start();
})();

// ---- The night city and the demo loop (decorative; the page's text tells the same story).
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.getElementById("city");
  const HALF_W = 40, HALF_H = 20, SIZE = 11;
  let seed = 7;
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const el = (tag, attrs, parent) => {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  };

  // Same drawing as the app's landing page (frontend/src/City.tsx).
  const roads = [];
  const towers = [];
  for (let i = 0; i < SIZE; i++) {
    for (let j = 0; j < SIZE; j++) {
      const x = 430 + (i - j) * HALF_W, y = 150 + (i + j) * HALF_H;
      if (i % 4 === 3 || j % 4 === 3) {
        roads.push(`M${x} ${y - HALF_H}L${x + HALF_W} ${y}L${x} ${y + HALF_H}L${x - HALF_W} ${y}Z`);
        continue;
      }
      const k = towers.length, h = 30 + Math.floor(random() * 5) * 14, w = HALF_W - 5, q = HALF_H - 2.5;
      const body = [
        `M${x - w} ${y - h}L${x} ${y + q - h}V${y + q}L${x - w} ${y}Z`,
        `M${x + w} ${y - h}L${x} ${y + q - h}V${y + q}L${x + w} ${y}Z`,
        `M${x} ${y - q - h}L${x + w} ${y - h}L${x} ${y + q - h}L${x - w} ${y - h}Z`,
      ];
      towers.push({ x, y, h, body, delay: (i + j) * 22,
        hits: [14, 24, 10, 18].map((share, n) => ((k * 37 + n * 11) * (k + 3)) % 101 < share) });
    }
  }
  el("path", { class: "road", d: roads.join("") }, svg);
  const drawBody = (g, d) => ["wall-l", "wall-r", "roof"].forEach((c, n) => el("path", { class: c, d: d[n] }, g));
  const groups = towers.map((t) => {
    const g = el("g", { class: "tower" }, svg);
    g.style.setProperty("--d", `${t.delay}ms`);
    drawBody(g, t.body);
    drawBody(el("g", { class: "tower-up" }, g), t.body);
    const pin = el("g", { class: "tower-pin" }, g);
    el("path", { d: `M${t.x} ${t.y - t.h - 4}c-9-12-13-17-13-24a13 13 0 0 1 26 0c0 7-4 12-13 24Z` }, pin);
    el("circle", { cx: t.x, cy: t.y - t.h - 28, r: 5 }, pin);
    return g;
  });
  const light = (pattern) => groups.forEach((g, k) => {
    g.classList.toggle("is-hit", pattern !== null && towers[k].hits[pattern]);
  });

  // The demo: a question types itself, the three steps light up, the matching homes rise.
  const QUESTIONS = [
    "3 BHK flats for sale in Pune under 1.5 crore",
    "मुंबई में 2 BHK किराये के फ्लैट",
    "Ready-to-move villas within 1 km of a metro",
    "Which localities have the best rental yield?",
  ];
  const text = document.getElementById("demo-text");
  const steps = Array.from(document.querySelectorAll("#demo-steps li"));
  steps[1].classList.add("you"); // the human step is marigold, like "your approval" in the app
  // Whole letters, so Hindi vowel signs never show up detached while typing.
  const segmenter = window.Intl && Intl.Segmenter ? new Intl.Segmenter(undefined, { granularity: "grapheme" }) : null;
  const graphemes = (s) => (segmenter ? Array.from(segmenter.segment(s), (g) => g.segment) : Array.from(s));
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");

  if (still.matches) { // no motion: one finished example, nothing moving
    text.textContent = QUESTIONS[0];
    steps.forEach((s) => s.classList.add("on"));
    light(0);
    return;
  }

  async function loop() {
    for (let n = 0; ; n = (n + 1) % QUESTIONS.length) {
      const chars = graphemes(QUESTIONS[n]);
      steps.forEach((s) => s.classList.remove("on"));
      light(null);
      text.textContent = "";
      await wait(500);
      for (let i = 1; i <= chars.length; i++) {
        text.textContent = chars.slice(0, i).join("");
        await wait(34);
      }
      for (const s of steps) {
        await wait(650);
        s.classList.add("on");
        if (s === steps[2]) light(n);
      }
      await wait(2600);
      if (document.hidden) await new Promise((r) => document.addEventListener("visibilitychange", r, { once: true }));
    }
  }
  setTimeout(loop, 700); // after the page has risen in
})();
