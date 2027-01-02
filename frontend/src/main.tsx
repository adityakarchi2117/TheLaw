import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { cache } from "./services/api";
import App from "./App";
import "@fontsource-variable/dm-sans/index.css";
import "@fontsource/source-serif-4/latin-400.css";
import "./styles/app.css";
createRoot(document.getElementById("root")!).render(
  <BrowserRouter>
    <QueryClientProvider client={cache}>
      <App />
    </QueryClientProvider>
  </BrowserRouter>,
);
