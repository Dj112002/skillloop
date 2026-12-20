import { CheckCircle2, CircleSlash, Play, RotateCcw, Send, Terminal, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { PythonRunner, type RunnerStatus } from "../lib/pyRunner";
import type { Question, RunResult } from "../types";
import { CodeEditor } from "./CodeEditor";
import { Notice, Spinner } from "./ui";

interface Props {
  question: Question;
  busy: boolean;
  onSubmit: (code: string, run?: RunResult) => Promise<boolean>;
}

const storeKey = (id: string) => `skillloop.code.${id}`;

export function CodeWorkspace({ question: q, busy, onSubmit }: Props) {
  const isPython = q.kind === "python_exercise" && !!q.exercise;
  const starter = isPython ? q.exercise!.starter_code : q.starter_code || "";
  const [code, setCode] = useState(() => sessionStorage.getItem(storeKey(q.id)) ?? starter);
  const [status, setStatus] = useState<RunnerStatus>("idle");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [result, setResult] = useState<RunResult | null>(null);
  const [resultKind, setResultKind] = useState<"run" | "submit" | null>(null);
  const [tab, setTab] = useState<"tests" | "output">("tests");
  const runner = useRef<PythonRunner | null>(null);

  useEffect(() => {
    setCode(sessionStorage.getItem(storeKey(q.id)) ?? starter);
    setResult(null);
    setResultKind(null);
  }, [q.id, starter]);

  useEffect(() => {
    sessionStorage.setItem(storeKey(q.id), code);
  }, [q.id, code]);

  useEffect(() => {
    if (!isPython) return;
    const r = new PythonRunner();
    r.onStatus = (s, detail) => {
      setStatus(s);
      setStatusMsg(detail ?? null);
    };
    runner.current = r;
    r.ready().catch(() => undefined); // warm up Pyodide in the background
    return () => r.dispose();
  }, [isPython]);

  async function execute(kind: "run" | "submit") {
    if (!runner.current || !q.exercise) return;
    const tests = kind === "run" ? q.exercise.tests.filter((t) => !t.hidden) : q.exercise.tests;
    try {
      const res = await runner.current.run(code, q.exercise.function_name, tests);
      setResult(res);
      setResultKind(kind);
      setTab(res.error && !res.tests.length ? "output" : "tests");
      if (kind === "submit") await onSubmit(code, res);
    } catch (err) {
      setStatusMsg((err as Error).message);
    }
  }

  const open = q.status === "open";
  const running = status === "running" || status === "loading";

  return (
    <section className="workspace" aria-label="Code workspace">
      <div className="workspace-bar">
        <span className="lang-pill">
          <Terminal size={14} aria-hidden /> {isPython ? "Python · runs in your browser" : `${q.language || "Code"} · AI review, not executed`}
        </span>
        <span className="workspace-actions">
          <button type="button" className="button ghost small" onClick={() => setCode(starter)} disabled={busy}>
            <RotateCcw size={15} aria-hidden /> Reset
          </button>
          {isPython && (
            <button type="button" className="button secondary small" onClick={() => void execute("run")} disabled={busy || running}>
              <Play size={15} aria-hidden /> Run
            </button>
          )}
          <button
            type="button"
            className="button primary small"
            disabled={busy || running || !open || !code.trim()}
            onClick={() => (isPython ? void execute("submit") : void onSubmit(code))}
          >
            <Send size={15} aria-hidden /> {isPython ? "Submit" : "Submit for review"}
          </button>
        </span>
      </div>

      <CodeEditor value={code} onChange={setCode} language={isPython ? "python" : q.language.toLowerCase()} label="Code editor" />

      {isPython && (
        <div className="runner-status" aria-live="polite">
          {status === "loading" && <Spinner label="Loading Python (first time takes a few seconds)…" />}
          {status === "running" && <Spinner label="Running your code…" />}
          {status === "error" && <Notice tone="error">{statusMsg}</Notice>}
          {status === "ready" && !result && <span className="muted small">Python is ready. Run checks the visible examples; Submit runs every test.</span>}
        </div>
      )}

      {isPython && result && (
        <div className="output">
          <div className="tabs" role="tablist" aria-label="Results">
            <button role="tab" type="button" aria-selected={tab === "tests"} className={tab === "tests" ? "is-active" : ""} onClick={() => setTab("tests")}>
              Tests {result.total ? `${result.passed}/${result.total}` : ""}
            </button>
            <button role="tab" type="button" aria-selected={tab === "output"} className={tab === "output" ? "is-active" : ""} onClick={() => setTab("output")}>
              Output
            </button>
          </div>
          <div role="tabpanel" className="tab-panel" aria-live="polite">
            {result.timed_out && <Notice tone="warn">{result.error}</Notice>}
            {tab === "tests" ? (
              result.error && !result.tests.length ? (
                !result.timed_out && <Notice tone="error">{result.error}</Notice>
              ) : (
                <ul className="test-list">
                  {result.tests.map((t) => (
                    <li key={t.index} className={t.passed ? "pass" : "fail"}>
                      {t.passed ? <CheckCircle2 size={16} aria-label="passed" /> : t.error ? <CircleSlash size={16} aria-label="error" /> : <XCircle size={16} aria-label="failed" />}
                      {t.hidden ? (
                        <span>Hidden test {t.index + 1}</span>
                      ) : (
                        <span className="test-detail">
                          <code>
                            {q.exercise!.function_name}({t.args.replace(/^\[|\]$/g, "")})
                          </code>
                          {!t.passed && (
                            <span className="small">
                              expected <code>{t.expected}</code>
                              {t.error ? (
                                <>
                                  , raised <code>{t.error}</code>
                                </>
                              ) : (
                                <>
                                  , got <code>{t.got}</code>
                                </>
                              )}
                            </span>
                          )}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              )
            ) : (
              <pre className="console">
                {result.stdout || (result.error ? result.error : "No printed output.")}
              </pre>
            )}
            {resultKind === "run" && result.ok && (
              <p className="muted small">That was a practice run on the visible examples. Submit to run all tests and get Nova's feedback.</p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
