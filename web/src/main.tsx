import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { Safety } from "./Safety";
import "./index.css";

const root = document.getElementById("root");
if (!root) throw new Error("The page is missing its root element.");
createRoot(root).render(
  <StrictMode>
    <Safety>
      <App />
    </Safety>
  </StrictMode>,
);
