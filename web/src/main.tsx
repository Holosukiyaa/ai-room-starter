import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "@/app/root";
import "./styles/tokens.css";
import "./styles/base.css";

const root = document.getElementById("root");
if (!root) {
  throw new Error("index.html 里缺少 #root");
}
createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
