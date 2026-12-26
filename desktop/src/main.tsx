import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import ErrorBoundary from "./ErrorBoundary";
import Compact from "./views/Compact";
import ConfirmPill from "./views/ConfirmPill";
import Overlay from "./views/Overlay";
import "./styles.css";
import "./motion.css";
import { applyAppearance } from "./theme";
import { handleLinks } from "./links";

applyAppearance();  // the saved theme, before the first paint
handleLinks();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      {location.hash === "#overlay" ? <Overlay /> : location.hash === "#pill" ? <ConfirmPill /> : location.hash === "#compact" ? <Compact /> : <App />}
    </ErrorBoundary>
  </StrictMode>,
);
