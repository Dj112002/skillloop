import { BookMarked, FlaskConical, Lightbulb, Sparkles } from "lucide-react";
import { useEffect, useRef } from "react";
import type { ChatMessage, Citation } from "../types";
import { BrandMark } from "./BrandMark";
import { VerdictBadge } from "./ui";

function CiteChips({ items }: { items?: Citation[] }) {
  if (!items?.length) return null;
  return (
    <span className="cite-chips" aria-label="Sources">
      {items.map((c) => (
        <span key={c.chunk_id} className="cite-chip" title={c.snippet}>
          <BookMarked size={12} aria-hidden /> {c.filename} · {c.location}
        </span>
      ))}
    </span>
  );
}

function List({ title, items, tone }: { title: string; items?: string[]; tone: string }) {
  if (!items?.length) return null;
  return (
    <div className={`fb-list fb-${tone}`}>
      <span className="mini-title">{title}</span>
      <ul>
        {items.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ul>
    </div>
  );
}

function basisLabel(basis?: string) {
  if (basis === "browser_tests") return "Tests ran in your browser";
  if (basis === "ai_rubric_review_not_executed") return "AI review against the rubric, code not executed";
  return null;
}

function NovaBody({ m }: { m: ChatMessage }) {
  const meta = m.meta || {};
  switch (m.kind) {
    case "question":
      return (
        <>
          {m.content && <p>{m.content}</p>}
          {meta.prompt && (
            <div className="q-quote">
              <span className="mini-title">
                {meta.item_kind === "question" || !meta.item_kind ? "Question" : "Exercise"} {meta.index}
              </span>
              <p>{meta.prompt}</p>
            </div>
          )}
          <CiteChips items={meta.citations} />
        </>
      );
    case "feedback": {
      const basis = basisLabel(meta.basis);
      return (
        <>
          <div className="fb-head">
            {meta.verdict && <VerdictBadge verdict={meta.verdict} />}
            {meta.tests && (
              <span className="badge badge-soft">
                <FlaskConical size={13} aria-hidden /> {meta.tests.passed}/{meta.tests.total} tests
              </span>
            )}
            {basis && <span className="muted small">{basis}</span>}
          </div>
          <p className="prose">{m.content}</p>
          <div className="fb-grid">
            <List title="Strengths" items={meta.strengths} tone="good" />
            <List title="Gaps" items={meta.gaps} tone="gap" />
            <List title="Next steps" items={meta.next_steps} tone="next" />
          </div>
          <CiteChips items={meta.citations} />
        </>
      );
    }
    case "hint":
      return (
        <p className="with-icon">
          <Lightbulb size={16} aria-hidden /> {m.content}
        </p>
      );
    case "solution":
      return (
        <>
          <p>{m.content}</p>
          {meta.solution && (
            <pre className="code-block">
              <code>{meta.solution}</code>
            </pre>
          )}
          <CiteChips items={meta.citations} />
        </>
      );
    case "summary":
      return (
        <p className="with-icon">
          <Sparkles size={16} aria-hidden /> {m.content}
        </p>
      );
    default:
      return (
        <>
          <p className="prose">{m.content}</p>
          <CiteChips items={meta.citations} />
        </>
      );
  }
}

function LearnerBody({ m }: { m: ChatMessage }) {
  if (m.kind === "code")
    return (
      <pre className="code-block small">
        <code>{m.content}</code>
      </pre>
    );
  return <p className="prose">{m.content}</p>;
}

const KIND_TAG: Record<string, string> = {
  answer: "Answer",
  followup: "Follow-up",
  clarify: "Quick question",
  hint: "Hint",
  solution: "Solution",
  summary: "Summary",
  system: "Notice",
};

export function Conversation({ messages, thinking }: { messages: ChatMessage[]; thinking: string | null }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    end.current?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "nearest" });
  }, [messages.length, thinking]);

  const lastNova = [...messages].reverse().find((m) => m.role === "nova");

  return (
    <section className="conversation" aria-label="Conversation with Nova">
      {messages.length === 0 && !thinking && (
        <div className="empty-state">
          <BrandMark size={40} />
          <p>Your conversation with Nova will appear here.</p>
        </div>
      )}
      <ol className="thread">
        {messages.map((m) => (
          <li key={m.id} className={`msg msg-${m.role} kind-${m.kind} ${m.pending ? "is-pending" : ""}`}>
            {m.role === "nova" && (
              <span className="avatar" aria-hidden>
                <BrandMark size={28} />
              </span>
            )}
            <div className="bubble">
              <span className="msg-meta">
                <span className="who">{m.role === "nova" ? "Nova" : "You"}</span>
                {KIND_TAG[m.kind] && <span className="kind-tag">{KIND_TAG[m.kind]}</span>}
              </span>
              {m.role === "nova" ? <NovaBody m={m} /> : <LearnerBody m={m} />}
            </div>
          </li>
        ))}
        {thinking && (
          <li className="msg msg-nova is-thinking">
            <span className="avatar" aria-hidden>
              <BrandMark size={28} />
            </span>
            <div className="bubble">
              <span className="typing" aria-hidden>
                <i />
                <i />
                <i />
              </span>
              <span className="muted small">{thinking}</span>
            </div>
          </li>
        )}
      </ol>
      <div ref={end} />
      <div className="visually-hidden" aria-live="polite">
        {lastNova ? `Nova: ${lastNova.content} ${lastNova.meta?.prompt ?? ""}` : ""}
      </div>
    </section>
  );
}
