import { useEffect, useState } from "react";
import { api, tokenStore } from "./api";
import { Wordmark } from "./components/BrandMark";
import { Footer } from "./components/Footer";
import { SessionScreen } from "./components/SessionScreen";
import { StartScreen } from "./components/StartScreen";
import { Notice, Spinner } from "./components/ui";
import type { Health, Snapshot } from "./types";

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [restoring, setRestoring] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [startKey, setStartKey] = useState(0);
  const [view, setView] = useState<"home" | "session">("home");

  useEffect(() => {
    api.health().then(setHealth).catch((e) => setHealthError((e as Error).message));
    if (!tokenStore.get()) {
      setRestoring(false);
      return;
    }
    api
      .getSession()
      .then((s) => {
        if (s.session.status !== "setup") {
          setSnapshot({ ...s, new_messages: [] });
          setView("session");
        }
      })
      .catch(() => tokenStore.clear())
      .finally(() => setRestoring(false));
  }, []);

  function exit(message?: string) {
    tokenStore.clear();
    setSnapshot(null);
    setView("home");
    setNotice(message ?? null);
    setStartKey((k) => k + 1);
  }

  async function goHome() {
    // Keep the session so it can be resumed from the home page.
    try {
      const s = await api.getSession();
      setSnapshot({ ...s, new_messages: [] });
    } catch {
      /* keep what we have */
    }
    setNotice(null);
    setView("home");
    window.scrollTo(0, 0);
  }

  const inSession = view === "session" && !!snapshot;

  return (
    <div className="app">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      {!inSession && (
        <header className="site-header">
          <Wordmark onHome={() => window.scrollTo(0, 0)} />
          <span className="coach-pill">Nova, your practice coach</span>
        </header>
      )}
      {healthError && (
        <div className="container">
          <Notice tone="error" title="Can't reach the server">
            {healthError}
          </Notice>
        </div>
      )}
      {notice && !inSession && (
        <div className="container">
          <Notice tone="success" action={<button type="button" className="button ghost small" onClick={() => setNotice(null)}>Dismiss</button>}>
            {notice}
          </Notice>
        </div>
      )}
      {restoring ? (
        <div className="loading-screen">
          <Spinner label="Loading SkillLoop…" />
        </div>
      ) : inSession ? (
        <SessionScreen health={health} initial={snapshot!} onExit={exit} onHome={() => void goHome()} />
      ) : (
        <StartScreen
          key={startKey}
          health={health}
          activeSession={snapshot}
          onResume={() => setView("session")}
          onDiscarded={() => setSnapshot(null)}
          onStarted={(s) => {
            setSnapshot(s);
            setView("session");
          }}
        />
      )}
      <Footer />
    </div>
  );
}
