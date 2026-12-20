import { Flag, Home, Keyboard, Mic, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { micErrorMessage, type MicError } from "../lib/audio";
import { HandsFreeListener, voiceCommand } from "../lib/handsfree";
import type { ChatMessage, Health, Mode, RunResult, Snapshot } from "../types";
import { Wordmark } from "./BrandMark";
import { CodeWorkspace } from "./CodeWorkspace";
import { Composer } from "./Composer";
import { HandsFreePanel, SEND_DELAY_MS, type HFState } from "./HandsFreePanel";
import { Conversation } from "./Conversation";
import { QuestionCard } from "./QuestionCard";
import { SourcesPanel } from "./SourcesPanel";
import { SummaryCard } from "./SummaryCard";
import { Notice } from "./ui";

interface Props {
  health: Health | null;
  initial: Snapshot;
  onExit: (notice?: string) => void;
  onHome: () => void;
}

const HF_KEY = "skillloop.handsfree";

function speakable(msgs: ChatMessage[]): string {
  return msgs
    .filter((m) => m.role === "nova")
    .map((m) => (m.kind === "question" && m.meta?.prompt ? `${m.content} ${m.meta.prompt}` : m.content))
    .join(" ")
    .slice(0, 1200);
}

export function SessionScreen({ health, initial, onExit, onHome }: Props) {
  const [snap, setSnap] = useState<Snapshot>(initial);
  const [messages, setMessages] = useState<ChatMessage[]>(initial.messages ?? []);
  const [mode, setMode] = useState<Mode>(initial.session.mode);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [speaking, setSpeaking] = useState(false);
  const [speechError, setSpeechError] = useState<string | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  const lastSpoken = useRef<string>("");
  const modeRef = useRef(mode);
  modeRef.current = mode;

  const caps = health?.capabilities;
  const speechOk = !!caps?.speech.available;
  const roles = health?.material_roles ?? {};
  const { session, question, materials } = snap;

  const speakGen = useRef(0);
  const stopSpeaking = useCallback(() => {
    speakGen.current += 1;
    audio.current?.pause();
    audio.current = null;
    setSpeaking(false);
  }, []);

  const speak = useCallback(
    async (text: string) => {
      if (!text.trim() || !speechOk) return;
      stopSpeaking();
      const gen = speakGen.current;
      lastSpoken.current = text;
      setSpeechError(null);
      setSpeaking(true); // set before fetching so hands-free never listens over Nova
      try {
        const blob = await api.tts(text);
        if (gen !== speakGen.current) return;
        if (modeRef.current !== "voice") {
          setSpeaking(false);
          return;
        }
        const url = URL.createObjectURL(blob);
        const el = new Audio(url);
        audio.current = el;
        el.onended = () => {
          URL.revokeObjectURL(url);
          if (audio.current === el) {
            audio.current = null;
            setSpeaking(false);
          }
        };
        await el.play();
      } catch (e) {
        if (gen !== speakGen.current) return;
        audio.current = null;
        setSpeaking(false);
        setSpeechError(
          (e as Error).name === "NotAllowedError"
            ? "Your browser blocked audio playback. Press Replay to hear Nova."
            : (e as Error).message,
        );
      }
    },
    [speechOk, stopSpeaking],
  );

  const spokeInitial = useRef(false);
  useEffect(() => {
    if (mode === "voice" && !spokeInitial.current) {
      spokeInitial.current = true; // StrictMode runs effects twice in dev
      void speak(speakable(initial.new_messages));
    }
    return () => stopSpeaking();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---------------- hands-free voice (half-duplex turn-taking) ----------------
  const [handsFree, setHandsFree] = useState(() => localStorage.getItem(HF_KEY) === "1");
  const [hf, setHf] = useState<HFState>({ phase: "off" });
  const [inject, setInject] = useState<{ text: string; nonce: number } | null>(null);
  const listener = useRef<HandsFreeListener | null>(null);
  const hfGen = useRef(0);
  const sendTimer = useRef<number | null>(null);
  const levelRef = useRef<HTMLSpanElement>(null);
  const hfWanted = mode === "voice" && handsFree && speechOk;
  const complete = session.status === "complete";
  const codingOpen = !!question && question.status === "open" && question.kind !== "question" && !complete;

  function clearSendTimer() {
    if (sendTimer.current) window.clearTimeout(sendTimer.current);
    sendTimer.current = null;
  }

  function invalidate() {
    hfGen.current += 1;
    clearSendTimer();
    listener.current?.cancel();
  }

  function pauseHF(reason?: string) {
    invalidate();
    setHf({ phase: "paused", reason });
  }

  async function startHF() {
    invalidate();
    const gen = hfGen.current;
    setHf({ phase: "starting" });
    const l = (listener.current ??= new HandsFreeListener());
    try {
      await l.open();
      const running = await l.resume();
      if (gen !== hfGen.current) return; // superseded by a newer start/stop
      setHf(running ? { phase: "ready" } : { phase: "paused", reason: "Your browser needs a tap before the mic can listen. Tap Resume." });
    } catch (err) {
      if (gen !== hfGen.current) return;
      l.close();
      if (listener.current === l) listener.current = null;
      setHf({ phase: "paused", reason: micErrorMessage(err as MicError) });
    }
  }

  function stopHF() {
    invalidate();
    listener.current?.close();
    listener.current = null;
    setHf({ phase: "off" });
  }

  async function resumeHF() {
    if (!listener.current?.isOpen) return startHF();
    const running = await listener.current.resume();
    setHf(running ? { phase: "ready" } : { phase: "paused", reason: "The microphone couldn't start. Tap Resume to try again." });
  }

  function toggleHandsFree(on: boolean) {
    setHandsFree(on);
    localStorage.setItem(HF_KEY, on ? "1" : "0");
  }

  // Turn the mic on/off with the setting, the mode and speech availability.
  useEffect(() => {
    if (hfWanted && hf.phase === "off") void startHF();
    if (!hfWanted && hf.phase !== "off") stopHF();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hfWanted]);

  useEffect(
    () => () => {
      hfGen.current += 1;
      listener.current?.close();
      listener.current = null;
    },
    [],
  );

  // The loop: whenever Nova is idle and silent, listen.
  useEffect(() => {
    if (hf.phase !== "ready" || busy || speaking) return;
    if (complete) {
      setHf({ phase: "paused", reason: "Session complete. Ask Nova about it, or start a new loop." });
      return;
    }
    if (codingOpen) {
      setHf({ phase: "paused", reason: "coding" });
      return;
    }
    void listenOnce();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hf.phase, busy, speaking, complete, codingOpen]);

  // Leave the coding pause automatically once the next item isn't code.
  useEffect(() => {
    if (hf.phase === "paused" && hf.reason === "coding" && !codingOpen && !complete) setHf({ phase: "ready" });
  }, [hf, codingOpen, complete]);

  // If the learner types and sends while listening (or while editing), stop listening; resume after Nova replies.
  useEffect(() => {
    if (!busy) return;
    if (hf.phase === "listening" || hf.phase === "hearing" || hf.phase === "editing") {
      invalidate();
      setHf({ phase: "ready" });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy]);

  async function listenOnce() {
    const l = listener.current;
    if (!l) return;
    const gen = ++hfGen.current;
    setHf({ phase: "listening" });
    const wav = await l.listen({
      onLevel: (v) => levelRef.current?.style.setProperty("--level", v.toFixed(3)),
      onSpeechStart: () => gen === hfGen.current && setHf({ phase: "hearing" }),
      onSpeechDiscarded: () => gen === hfGen.current && setHf({ phase: "listening" }),
    });
    levelRef.current?.style.setProperty("--level", "0");
    if (gen !== hfGen.current) return;
    if (!wav) {
      setHf(l.lastWasTimeout ? { phase: "paused", reason: "I didn't hear anything, so I've paused listening. Tap Resume when you're ready." } : { phase: "ready" });
      return;
    }
    setHf({ phase: "transcribing" });
    let text = "";
    try {
      text = (await api.stt(wav)).trim();
    } catch (e) {
      if (gen !== hfGen.current) return;
      if ((e as ApiError).status === 422) setHf({ phase: "ready" }); // no words recognised: just listen again
      else setHf({ phase: "paused", reason: (e as Error).message });
      return;
    }
    if (gen !== hfGen.current) return;
    if (!text) {
      setHf({ phase: "ready" });
      return;
    }
    const q = question;
    switch (voiceCommand(text)) {
      case "repeat":
        setHf({ phase: "ready" });
        void speak(lastSpoken.current || speakable(lastNova ? [lastNova] : []));
        return;
      case "pause":
        pauseHF("Paused. Tap Resume when you're ready.");
        return;
      case "hint":
        if (q?.status === "open") {
          setHf({ phase: "ready" });
          void act({ kind: "hint" }, "Finding a hint…");
          return;
        }
        break;
      case "skip":
        if (q?.status === "open") {
          setHf({ phase: "ready" });
          void act({ kind: "skip" }, "Nova is preparing the next item…");
          return;
        }
        break;
      case "next":
        if (q && q.status !== "open") {
          setHf({ phase: "ready" });
          void act({ kind: "next" }, "Nova is preparing the next item…");
          return;
        }
        break;
    }
    setHf({ phase: "heard", text });
    sendTimer.current = window.setTimeout(() => sendHeard(text, gen), SEND_DELAY_MS);
  }

  function sendHeard(text: string, gen: number) {
    if (gen !== hfGen.current) return;
    clearSendTimer();
    setHf({ phase: "ready" });
    void act({ kind: "message", text }, "Nova is thinking…", text);
  }

  async function refreshMessages() {
    try {
      const s = await api.getSession();
      setSnap(s);
      setMessages(s.messages ?? []);
    } catch {
      /* keep current view */
    }
  }

  async function act(body: Parameters<typeof api.turn>[0], label: string, optimistic?: string): Promise<boolean> {
    setBusy(label);
    setError(null);
    if (optimistic) {
      setMessages((m) => [
        ...m,
        { id: `pending-${Date.now()}`, role: "learner", kind: body.kind === "code" ? "code" : "chat", content: optimistic, meta: {}, created_at: Date.now() / 1000, pending: true },
      ]);
    }
    try {
      const s = await api.turn(body);
      setSnap(s);
      setMessages(s.messages ?? []);
      if (modeRef.current === "voice") void speak(speakable(s.new_messages));
      return true;
    } catch (e) {
      const err = e as Error & { status?: number };
      if (err.status === 401) {
        onExit("Your session expired or was cleared. Start a new one.");
        return false;
      }
      setError(err.message);
      await refreshMessages();
      return false;
    } finally {
      setBusy(null);
    }
  }

  async function switchMode(next: Mode) {
    if (next === mode) return;
    setMode(next);
    if (next === "chat") stopSpeaking();
    try {
      await api.configure({ mode: next });
    } catch {
      /* the view still switches; the server keeps the last saved mode */
    }
  }

  async function clearAll() {
    if (!window.confirm("Clear this session and delete your uploaded materials, answers and feedback? This can't be undone.")) return;
    stopSpeaking();
    setBusy("Deleting…");
    try {
      await api.clear();
      onExit("Session cleared. Your materials, answers and feedback were deleted.");
    } catch (e) {
      setError(`Couldn't clear the session: ${(e as Error).message}`);
      setBusy(null);
      window.scrollTo(0, 0);
    }
  }

  async function newLoop() {
    stopSpeaking();
    try {
      await api.clear();
    } catch {
      /* best effort */
    }
    onExit();
  }

  const feedbackCitations = useMemo(() => {
    const m = [...messages].reverse().find((x) => x.role === "nova" && x.kind === "feedback");
    return m?.meta?.citations ?? [];
  }, [messages]);
  const retrievalLabel = useMemo(() => {
    const m = [...messages].reverse().find((x) => x.meta?.retrieval?.label);
    return m?.meta?.retrieval?.label ?? null;
  }, [messages]);
  const lastNova = [...messages].reverse().find((m) => m.role === "nova");

  const isCoding = question && question.kind !== "question" && !complete;
  const canAnswer = !!question && question.status === "open" && question.kind === "question" && !complete;
  const progress = Math.min(100, Math.round(((complete ? session.length : Math.max(0, session.questions_asked - (question?.status === "open" ? 1 : 0))) / session.length) * 100));

  return (
    <div className="session">
      <header className="session-top">
        <Wordmark compact onHome={onHome} />
        <div className="session-title">
          <span className="muted small">Practising</span>
          <strong title={session.goal}>{session.goal || (session.curated_python ? "Curated Python exercises" : "Your materials")}</strong>
        </div>
        <div className="progress" aria-label={`Progress: ${session.questions_asked} of ${session.length} items`}>
          <span className="small">
            {complete ? "Complete" : `Item ${Math.max(1, session.questions_asked)} of ${session.length}`}
          </span>
          <span className="progress-track">
            <span className="progress-fill" style={{ width: `${progress}%` }} />
          </span>
        </div>
        <div className="mode-switch" role="radiogroup" aria-label="Practice mode">
          {(["chat", "voice"] as Mode[]).map((m) => (
            <button key={m} type="button" role="radio" aria-checked={mode === m} className={mode === m ? "is-active" : ""} onClick={() => void switchMode(m)}>
              {m === "chat" ? <Keyboard size={15} aria-hidden /> : <Mic size={15} aria-hidden />}
              {m === "chat" ? "Chat" : "Voice"}
            </button>
          ))}
        </div>
        <div className="top-actions">
          <button type="button" className="button ghost small" onClick={onHome}>
            <Home size={15} aria-hidden /> Home
          </button>
          {!complete && (
            <button type="button" className="button ghost small" onClick={() => void act({ kind: "end" }, "Wrapping up your session…")} disabled={!!busy}>
              <Flag size={15} aria-hidden /> End session
            </button>
          )}
          <button type="button" className="button danger-ghost small" onClick={() => void clearAll()} disabled={busy === "Deleting…"}>
            <Trash2 size={15} aria-hidden /> Clear session and delete my materials
          </button>
        </div>
      </header>

      <main className="session-grid" id="main">
        <div className="session-main">
          {error && (
            <Notice tone="error" action={<button type="button" className="button ghost small" onClick={() => setError(null)}>Dismiss</button>}>
              {error}
            </Notice>
          )}
          {caps && !caps.coach.available && !session.curated_python && <Notice tone="warn">{caps.coach.message}</Notice>}
          {complete ? (
            <SummaryCard session={session} onNew={() => void newLoop()} />
          ) : question ? (
            <QuestionCard
              question={question}
              session={session}
              hasMaterials={materials.length > 0}
              busy={!!busy}
              onAction={(kind) =>
                void act(
                  { kind },
                  kind === "next" || kind === "skip" ? "Nova is preparing the next item…" : kind === "hint" ? "Finding a hint…" : "One moment…",
                )
              }
            />
          ) : (
            <div className="question-card empty">
              {lastNova?.kind === "clarify" ? (
                <p>Nova asked a quick question to tailor your session. Reply below and your first question will follow.</p>
              ) : (
                <>
                  <p>No question yet.</p>
                  <button type="button" className="button primary" onClick={() => void act({ kind: "next" }, "Nova is preparing a question…")} disabled={!!busy}>
                    Get my first question
                  </button>
                </>
              )}
            </div>
          )}

          <div className="aside-inline">
            <SourcesPanel questionCitations={question?.citations ?? []} feedbackCitations={feedbackCitations} retrievalLabel={retrievalLabel} materials={materials} roles={roles} />
          </div>

          {isCoding && question && (
            <CodeWorkspace
              key={question.id}
              question={question}
              busy={!!busy}
              onSubmit={(code: string, run?: RunResult) =>
                act({ kind: "code", code, run }, run ? "Nova is reviewing your test results…" : "Nova is reviewing your code…", code)
              }
            />
          )}

          {mode === "voice" && speechError && <Notice tone="warn">{speechError}</Notice>}

          <Conversation messages={messages} thinking={busy} />

          <Composer
            mode={mode}
            busy={!!busy}
            canAnswer={canAnswer}
            speechAvailable={speechOk}
            speechMessage={caps?.speech.message ?? null}
            speaking={speaking}
            onStopSpeaking={stopSpeaking}
            onReplay={() => void speak(lastSpoken.current || speakable(lastNova ? [lastNova] : []))}
            placeholder={canAnswer ? "Type your answer, or ask Nova anything…" : "Ask Nova a question, request an exercise, or say what's next…"}
            onSend={(text, asAnswer) => act({ kind: asAnswer ? "answer" : "message", text }, "Nova is thinking…", text)}
            handsFree={handsFree}
            onToggleHandsFree={toggleHandsFree}
            inject={inject}
            handsFreePanel={
              <HandsFreePanel
                state={hf}
                busy={!!busy}
                speaking={speaking}
                levelRef={levelRef}
                onSendNow={() => hf.text && sendHeard(hf.text, hfGen.current)}
                onEdit={() => {
                  const t = hf.text ?? "";
                  invalidate();
                  setHf({ phase: "editing" });
                  setInject({ text: t, nonce: Date.now() });
                }}
                onDiscard={() => {
                  invalidate();
                  setHf({ phase: "ready" });
                }}
                onPause={() => pauseHF("Paused. Tap Resume when you're ready.")}
                onResume={() => void resumeHF()}
                onStopSpeaking={stopSpeaking}
                onReplay={() => {
                  invalidate();
                  setHf({ phase: "ready" });
                  void speak(lastSpoken.current || speakable(lastNova ? [lastNova] : []));
                }}
              />
            }
          />
        </div>

        <aside className="session-aside" aria-label="Sources">
          <SourcesPanel questionCitations={question?.citations ?? []} feedbackCitations={feedbackCitations} retrievalLabel={retrievalLabel} materials={materials} roles={roles} />
        </aside>
      </main>
    </div>
  );
}
