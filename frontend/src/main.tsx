import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// Fonts are bundled, not loaded from a CDN: the review screen makes no outside requests.
import "@fontsource-variable/anek-latin/wdth.css";
import "@fontsource-variable/anek-devanagari/wght.css";
import "@fontsource-variable/spline-sans-mono/wght.css";
import "./styles.css";
import { App } from "./App";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
