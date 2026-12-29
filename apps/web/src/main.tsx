import { StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";
import { Providers } from "./app/Providers";
import { router } from "./app/router";
import "./styles/index.css";
import "./app/native";
import "./app/systemBars";
import { watchIconScale } from "./app/iconScale";
import { watchKeyboard } from "./app/keyboard";
import { applySavedTheme } from "./app/theme";

applySavedTheme();
watchKeyboard();
watchIconScale();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Providers>
      <Suspense fallback={<main role="status" aria-live="polite" style={{ padding: 24 }}>화면을 불러오고 있어요.</main>}>
        <RouterProvider router={router} />
      </Suspense>
    </Providers>
  </StrictMode>,
);
