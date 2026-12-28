import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// Fonts are bundled, not loaded from a CDN: the review screen makes no outside requests.
import "@fontsource/poppins/400.css";
import "@fontsource/poppins/500.css";
import "@fontsource/poppins/600.css";
import "@fontsource-variable/geist-mono/wght.css";
import "./styles.css";
import { App } from "./App";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
