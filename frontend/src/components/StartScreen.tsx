import {
  ArrowRight,
  BookOpen,
  PlayCircle,
  Briefcase,
  Code2,
  FileText,
  Keyboard,
  Mic,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { useRef, useState, type DragEvent, type KeyboardEvent } from "react";
import { api, tokenStore } from "../api";
import type { Difficulty, Health, Material, Mode, PracticePath, Snapshot } from "../types";
import { Notice, Segmented, Spinner } from "./ui";

const PATHS: {
  id: PracticePath;
  title: string;
  blurb: string;
  uses: string;
  Icon: typeof BookOpen;
  roles: string[];
}[] = [
  {
    id: "study",
    title: "Study and test practice",
    blurb: "Practise from your own notes, syllabus or test topics. Nova grades against your answer key or rubric when you add one.",
    uses: "Notes · syllabus · test topics · answer keys · rubrics",
    Icon: BookOpen,
    roles: ["material", "syllabus", "answer_key", "rubric"],
  },
  {
    id: "interview",
    title: "Interview and project practice",
    blurb: "Rehearse realistic questions drawn from your resume, projects and the role you're aiming for, with rubric feedback.",
    uses: "Resume · project docs · job description · interview instructions",
    Icon: Briefcase,
    roles: ["resume", "job_description", "project_notes", "instructions"],
  },
  {
    id: "exercises",
    title: "Exercises and skills practice",
    blurb: "Get exercises for any topic, skill, language or framework at your level. Python runs right in your browser.",
    uses: "A topic · skill · language · framework · requirements",
    Icon: Code2,
    roles: ["instructions", "material", "rubric"],
  },
];

const EXAMPLES = [
  "Quiz me on this material",
  "Help me prepare for this test",
  "Create exercises for [topic] at [level]",
  "Mock interview for [role] using my resume",
  "Give me [number] exercises mixing [skill] and [skill]",
  "Explain and test me on [concept], one question at a time",
];

interface Props {
  health: Health | null;
  onStarted: (s: Snapshot) => void;
  activeSession?: Snapshot | null;
  onResume?: () => void;
  onDiscarded?: () => void;
}

export function StartScreen({ health, onStarted, activeSession, onResume, onDiscarded }: Props) {
  const caps = health?.capabilities;
  const roles = health?.material_roles ?? {};
  const [path, setPath] = useState<PracticePath | null>(null);
  const [goal, setGoal] = useState("");
  const [requirements, setRequirements] = useState("");
  const [showReq, setShowReq] = useState(false);
  const [difficulty, setDifficulty] = useState<Difficulty>("intermediate");
  const [length, setLength] = useState<5 | 10>(5);
  const [mode, setMode] = useState<Mode>("chat");
  const [curated, setCurated] = useState(false);
  const [role, setRole] = useState("material");
  const [materials, setMaterials] = useState<Material[]>([]);
  const [uploading, setUploading] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const goalRef = useRef<HTMLTextAreaElement>(null);

  const coachOffline = caps && !caps.coach.available;
  const activePath = PATHS.find((p) => p.id === path);
  const roleOptions = (activePath?.roles ?? Object.keys(roles)).filter((r) => roles[r]);

  const [discarding, setDiscarding] = useState(false);

  async function discardActive() {
    // A new session replaces the old one, whose data is deleted (as the banner says).
    try {
      await api.clear();
    } catch {
      tokenStore.clear();
    }
    onDiscarded?.();
  }

  async function ensureSession() {
    if (activeSession) await discardActive();
    if (!tokenStore.get()) await api.createSession();
  }

  async function clearActive() {
    if (!window.confirm("Delete your session in progress, including its materials, answers and feedback?")) return;
    setDiscarding(true);
    await discardActive();
    setDiscarding(false);
  }

  function choosePath(p: PracticePath) {
    setPath(p);
    const first = PATHS.find((x) => x.id === p)?.roles[0];
    if (first) setRole(first);
    if (p !== "exercises") setCurated(false);
  }

  function onPathKey(e: KeyboardEvent<HTMLDivElement>) {
    const idx = PATHS.findIndex((p) => p.id === path);
    if (e.key === "ArrowRight" || e.key === "ArrowDown") {
      e.preventDefault();
      const next = PATHS[(idx + 1) % PATHS.length];
      choosePath(next.id);
      document.getElementById(`path-${next.id}`)?.focus();
    } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
      e.preventDefault();
      const prev = PATHS[(idx - 1 + PATHS.length) % PATHS.length];
      choosePath(prev.id);
      document.getElementById(`path-${prev.id}`)?.focus();
    }
  }

  function applyExample(text: string) {
    setGoal(text);
    requestAnimationFrame(() => {
      const el = goalRef.current;
      if (!el) return;
      el.focus();
      const start = text.indexOf("[");
      if (start >= 0) el.setSelectionRange(start, text.indexOf("]", start) + 1);
    });
  }

  async function handleFiles(files: FileList | null) {
    if (!files?.length) return;
    setUploadError(null);
    try {
      await ensureSession();
      for (const file of Array.from(files)) {
        setUploading(file.name);
        const res = await api.upload(file, role);
        setMaterials(res.materials);
      }
    } catch (e) {
      setUploadError((e as Error).message);
    } finally {
      setUploading(null);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function removeMaterial(id: string) {
    try {
      const res = await api.removeMaterial(id);
      setMaterials(res.materials);
    } catch (e) {
      setUploadError((e as Error).message);
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    void handleFiles(e.dataTransfer.files);
  }

  async function start() {
    setError(null);
    if (!goal.trim() && !materials.length && !curated) {
      setError("Tell Nova what you'd like to practise, or add some material first.");
      goalRef.current?.focus();
      return;
    }
    setStarting(true);
    try {
      await ensureSession();
      await api.configure({
        path: path ?? "general",
        goal: goal.trim(),
        requirements: requirements.trim(),
        difficulty,
        length,
        mode,
        curated_python: curated,
      });
      const snap = await api.start();
      onStarted(snap);
    } catch (e) {
      setError((e as Error).message);
      setStarting(false);
    }
  }

  return (
    <main className="start" id="main">
      <section className="hero">
        <p className="eyebrow">
          <Sparkles size={15} aria-hidden /> Nova, your practice coach
        </p>
        <h1>What would you like to practise?</h1>
        <p className="lede">
          Describe your goal in your own words, add materials if you have them, and Nova will coach you one question at a
          time, by chat or by voice.
        </p>
      </section>

      {activeSession && (
        <Notice
          tone="info"
          title="You have a session in progress"
          action={
            <span className="resume-actions">
              <button type="button" className="button primary small" onClick={onResume}>
                <PlayCircle size={16} aria-hidden /> Continue
              </button>
              <button type="button" className="button danger-ghost small" onClick={() => void clearActive()} disabled={discarding}>
                <Trash2 size={15} aria-hidden /> Clear it
              </button>
            </span>
          }
        >
          {activeSession.session.goal || "Your practice session"} ·{" "}
          {activeSession.session.status === "complete"
            ? "complete"
            : `item ${Math.max(1, activeSession.session.questions_asked)} of ${activeSession.session.length}`}
          . Starting a new session or adding files here will delete it.
        </Notice>
      )}

      {coachOffline && (
        <Notice tone="warn" title="AI coaching is offline">
          {caps!.coach.message}
        </Notice>
      )}

      <section aria-labelledby="paths-heading" className="block">
        <h2 id="paths-heading" className="block-title">
          Choose a starting path <span className="optional">(optional)</span>
        </h2>
        <div className="path-grid" role="radiogroup" aria-labelledby="paths-heading" onKeyDown={onPathKey}>
          {PATHS.map((p, i) => {
            const selected = path === p.id;
            return (
              <button
                key={p.id}
                id={`path-${p.id}`}
                type="button"
                role="radio"
                aria-checked={selected}
                tabIndex={selected || (!path && i === 0) ? 0 : -1}
                className={`path-card ${selected ? "is-selected" : ""}`}
                onClick={() => (selected ? setPath(null) : choosePath(p.id))}
              >
                <span className={`path-icon path-icon-${p.id}`}>
                  <p.Icon size={22} aria-hidden />
                </span>
                <span className="path-title">{p.title}</span>
                <span className="path-blurb">{p.blurb}</span>
                <span className="path-uses">{p.uses}</span>
              </button>
            );
          })}
        </div>
      </section>

      <section className="block card composer-card" aria-labelledby="goal-label">
        <label id="goal-label" htmlFor="goal" className="block-title">
          What would you like to practise?
        </label>
        <textarea
          id="goal"
          ref={goalRef}
          className="goal-input"
          rows={3}
          maxLength={2000}
          placeholder="e.g. Create exercises for [topic] at [level], or Quiz me on this material"
          value={goal}
          onChange={(e) => setGoal(e.target.value)}
        />
        <div className="examples" aria-label="Example requests">
          {EXAMPLES.map((ex) => (
            <button key={ex} type="button" className="chip" onClick={() => applyExample(ex)}>
              {ex}
            </button>
          ))}
        </div>
        <p className="help">
          Replace anything in [brackets]. If something important is missing, Nova may ask one short follow-up.
        </p>

        {!showReq ? (
          <button type="button" className="link-button" onClick={() => setShowReq(true)}>
            + Paste instructions, requirements or a rubric
          </button>
        ) : (
          <div className="field">
            <label htmlFor="requirements">Instructions, requirements or rubric (optional)</label>
            <textarea
              id="requirements"
              rows={4}
              maxLength={6000}
              placeholder="Paste test requirements, a job description, a marking rubric or exercise instructions."
              value={requirements}
              onChange={(e) => setRequirements(e.target.value)}
            />
          </div>
        )}
      </section>

      <section className="block card" aria-labelledby="materials-heading">
        <div className="block-head">
          <h2 id="materials-heading" className="block-title">
            Add materials <span className="optional">(optional)</span>
          </h2>
          <span className="muted small">
            PDF, TXT or Markdown · up to {caps?.limits.max_upload_mb ?? 5} MB · {caps?.limits.max_files ?? 5} files
          </span>
        </div>
        <div className="upload-row">
          <div className="field compact">
            <label htmlFor="role">This file is</label>
            <select id="role" value={role} onChange={(e) => setRole(e.target.value)}>
              {roleOptions.map((r) => (
                <option key={r} value={r}>
                  {roles[r]}
                </option>
              ))}
            </select>
          </div>
          <div
            className={`dropzone ${dragging ? "is-dragging" : ""}`}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
          >
            <Upload size={20} aria-hidden />
            <span>
              Drag a file here or{" "}
              <button type="button" className="link-button" onClick={() => fileInput.current?.click()}>
                browse
              </button>
            </span>
            <input
              ref={fileInput}
              type="file"
              accept=".pdf,.txt,.md,.markdown,application/pdf,text/plain,text/markdown"
              multiple
              className="visually-hidden"
              aria-label="Upload materials"
              onChange={(e) => void handleFiles(e.target.files)}
            />
          </div>
        </div>
        {uploading && <Spinner label={`Reading ${uploading}…`} />}
        {uploadError && <Notice tone="error">{uploadError}</Notice>}
        {materials.length > 0 ? (
          <ul className="material-list">
            {materials.map((m) => (
              <li key={m.id}>
                <FileText size={16} aria-hidden />
                <span className="material-name">{m.filename}</span>
                <span className="badge badge-soft">{roles[m.role] ?? m.role}</span>
                <span className="muted small">
                  {m.pages ? `${m.pages} pages · ` : ""}
                  {m.chunk_count} passages
                </span>
                <button type="button" className="icon-button" onClick={() => void removeMaterial(m.id)} aria-label={`Remove ${m.filename}`}>
                  <Trash2 size={16} aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted small empty-hint">
            No files yet. That's fine: without materials Nova creates <strong>AI-generated practice</strong> and labels it
            clearly.
          </p>
        )}
      </section>

      <section className="block card settings" aria-label="Session settings">
        <Segmented
          name="mode"
          label="How do you want to practise?"
          value={mode}
          onChange={setMode}
          options={[
            { value: "chat", label: "Chat", icon: <Keyboard size={16} aria-hidden />, hint: "Type with Nova" },
            { value: "voice", label: "Voice", icon: <Mic size={16} aria-hidden />, hint: "Push-to-talk with Nova" },
          ]}
        />
        <Segmented
          name="difficulty"
          label="Difficulty"
          value={difficulty}
          onChange={setDifficulty}
          options={[
            { value: "beginner", label: "Beginner" },
            { value: "intermediate", label: "Intermediate" },
            { value: "advanced", label: "Advanced" },
          ]}
        />
        <Segmented
          name="length"
          label="Session length"
          value={length}
          onChange={setLength}
          options={[
            { value: 5, label: "5 questions" },
            { value: 10, label: "10 questions" },
          ]}
        />
        {mode === "voice" && caps && !caps.speech.available && (
          <Notice tone="warn">{caps.speech.message} You can switch to voice later once it's configured.</Notice>
        )}
        {(path === "exercises" || coachOffline) && (
          <label className="check">
            <input type="checkbox" checked={curated} onChange={(e) => setCurated(e.target.checked)} />
            <span>
              Use the curated Python exercise set <span className="muted">(dependable, works without AI)</span>
            </span>
          </label>
        )}
      </section>

      {error && <Notice tone="error">{error}</Notice>}

      <div className="start-actions">
        <button type="button" className="button primary large" onClick={() => void start()} disabled={starting || !!uploading}>
          {starting ? <Spinner label="Nova is preparing your first question…" /> : <>Start practising <ArrowRight size={18} aria-hidden /></>}
        </button>
        <p className="privacy-note">
          <ShieldCheck size={16} aria-hidden />
          Portfolio demo: please don't upload sensitive or personal material. Files are used only for this session, and you
          can delete everything at any time.
        </p>
      </div>
    </main>
  );
}
