import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router";

import { shouldRetry } from "@/api/client";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { AppShell } from "@/components/layout/AppShell";
import { pageTitle } from "@/components/layout/nav";
import { RequireAuth } from "@/components/RequireAuth";
import { AuthProvider } from "@/lib/auth";
import { JobsPage } from "@/pages/JobsPage";
import { LoginPage } from "@/pages/LoginPage";
import { CheckPage } from "@/pages/CheckPage";
import { ClaudePage } from "@/pages/ClaudePage";
import { HomePage } from "@/pages/HomePage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { PlaceholderPage } from "@/pages/PlaceholderPage";
import { PolaczClaudePage } from "@/pages/PolaczClaudePage";
import { PowiatyPage } from "@/pages/PowiatyPage";
import { RtbPage } from "@/pages/RtbPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { StacjePage } from "@/pages/StacjePage";
import { SprawdzDzialkePage } from "@/pages/SprawdzDzialkePage";
import { SiteCardPage } from "@/pages/SiteCardPage";
import { ZgloszeniaPage } from "@/pages/ZgloszeniaPage";

/** Keeps the tab title in step with the route, so browser history and tab lists name the screen. */
function TitleSync() {
  const { pathname } = useLocation();
  useEffect(() => {
    document.title = pageTitle(pathname);
  }, [pathname]);
  return null;
}

export function AppRoutes() {
  const { pathname } = useLocation();
  return (
    <ErrorBoundary resetKey={pathname}>
    <TitleSync />
    <Routes>
      <Route path="logowanie" element={<LoginPage />} />
      <Route element={<RequireAuth />}>
      <Route path="polacz-claude" element={<PolaczClaudePage />} />
      {/* Outside the app shell: the annex is printed, so it carries no navigation. */}
      <Route path="lokalizacje/:siteId/rtb" element={<RtbPage />} />
      <Route element={<AppShell />}>
        <Route index element={<HomePage />} />
        <Route
          path="nowosci"
          element={
            <PlaceholderPage
              title="Nowości"
              phase={5}
              description="Co się zmieniło od zeszłego tygodnia."
              bullets={[
                "Nowe lokalizacje i zmiany punktacji o co najmniej 10 pkt",
                "Nowe strefy MPZP / planu ogólnego i procedury w toku",
                "Zmiany dostępnej mocy w GPZ, nowe wpisy PSE",
                "Nowe oferty gruntów (KOWR, gminy, SSE)",
                "Obserwowane lokalizacje, gminy i GPZ; cotygodniowy e-mail",
              ]}
            />
          }
        />
        <Route path="sprawdz-dzialke" element={<SprawdzDzialkePage />} />
        <Route path="sprawdz-dzialke/:checkId" element={<CheckPage />} />
        <Route
          path="projekty"
          element={
            <PlaceholderPage
              title="Moje projekty"
              phase={4}
              description="Lejek transakcji w formie tablicy kanban."
              bullets={[
                "Kolumny: Nowe, Obserwuję, Analiza, Kontakt z właścicielem, Negocjacje, Odrzucone, Kupione/Zabezpieczone",
                "Przeciąganie kart, liczba lokalizacji i suma hektarów w kolumnie",
                "Notatki i historia działań",
              ]}
            />
          }
        />
        <Route
          path="eksport"
          element={
            <PlaceholderPage
              title="Eksport"
              phase={4}
              description="Materiały do wysłania partnerom."
              bullets={["XLSX z bieżącego widoku listy", "Jednostronicowy PDF dla lokalizacji: mapa, punktacja, kluczowe fakty, następne kroki, źródła"]}
            />
          }
        />
        <Route path="lokalizacje/:siteId" element={<SiteCardPage />} />
        <Route path="kolejka" element={<PowiatyPage />} />
        <Route path="stacje" element={<StacjePage />} />
        <Route path="claude" element={<Navigate to="/ustawienia/claude" replace />} />
        <Route path="powiaty" element={<Navigate to="/kolejka" replace />} />
        <Route path="zrodla" element={<Navigate to="/ustawienia" replace />} />
        <Route path="zgloszenia" element={<ZgloszeniaPage />} />
        <Route path="zadania" element={<JobsPage />} />
        <Route path="ustawienia" element={<SettingsPage />} />
        <Route path="ustawienia/claude" element={<ClaudePage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
      </Route>
    </Routes>
    </ErrorBoundary>
  );
}

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 60_000, refetchOnWindowFocus: false, retry: shouldRetry } },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
