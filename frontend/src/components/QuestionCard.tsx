import { ChevronRight, Eye, Lightbulb, MessageCircleQuestion, RotateCcw, SkipForward, Sparkles } from "lucide-react";
import type { Question, SessionInfo } from "../types";
import { GroundingBadge } from "./ui";

interface Props {
  question: Question;
  session: SessionInfo;
  hasMaterials: boolean;
  busy: boolean;
  onAction: (kind: "hint" | "skip" | "reveal" | "retry" | "next") => void;
}

const KIND_LABEL: Record<Question["kind"], string> = {
  question: "Question",
  python_exercise: "Python exercise",
  code_review_exercise: "Coding exercise",
};

export function QuestionCard({ question: q, session, hasMaterials, busy, onAction }: Props) {
  const isLast = session.questions_asked >= session.length;
  const open = q.status === "open";
  const hintsLeft = Math.max(0, q.hints_available - q.hints_used);
  const ex = q.exercise;

  return (
    <article className="question-card" aria-labelledby="question-title">
      <header className="question-head">
        <span className="question-count" id="question-title">
          {KIND_LABEL[q.kind]} {q.index} <span className="muted">of {session.length}</span>
        </span>
        <span className="question-badges">
          {q.topic && <span className="badge badge-soft">{q.topic}</span>}
          {(q.difficulty || session.difficulty) && <span className="badge badge-soft">{q.difficulty || session.difficulty}</span>}
          {q.kind === "code_review_exercise" && q.language && <span className="badge badge-soft">{q.language}</span>}
          {ex?.curated ? (
            <span className="badge badge-mint">Curated exercise</span>
          ) : (
            <GroundingBadge grounding={q.grounding} hasMaterials={hasMaterials} />
          )}
          {q.status !== "open" && <span className={`badge status-${q.status}`}>{q.status}</span>}
        </span>
      </header>

      {ex ? (
        <div className="exercise">
          <h2 className="question-prompt">{ex.title}</h2>
          <p className="prose">{ex.task}</p>
          {ex.requirements.length > 0 && (
            <>
              <h3 className="mini-title">Requirements</h3>
              <ul className="tight-list">
                {ex.requirements.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            </>
          )}
          {ex.examples.length > 0 && (
            <>
              <h3 className="mini-title">Examples</h3>
              <ul className="example-list">
                {ex.examples.map((e) => (
                  <li key={e.input}>
                    <code>{e.input}</code> <ChevronRight size={14} aria-label="returns" /> <code>{e.output}</code>
                  </li>
                ))}
              </ul>
            </>
          )}
          {ex.curated && <p className="muted small">Curated exercise · tests run in your browser with Pyodide.</p>}
        </div>
      ) : (
        <p className="question-prompt prose">{q.prompt}</p>
      )}

      {q.kind === "code_review_exercise" && (
        <p className="muted small">
          Nova reviews your code against the rubric. It is <strong>not executed</strong>.
        </p>
      )}

      {q.followup && open && (
        <div className="followup" role="note">
          <MessageCircleQuestion size={18} aria-hidden />
          <div>
            <span className="mini-title">Follow-up from Nova</span>
            <p>{q.followup}</p>
          </div>
        </div>
      )}

      {q.rubric.length > 0 && (
        <details className="rubric">
          <summary>How this is assessed</summary>
          <ul className="tight-list">
            {q.rubric.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </details>
      )}

      <div className="question-actions" role="group" aria-label="Question actions">
        {open && (
          <>
            <button type="button" className="button ghost" onClick={() => onAction("hint")} disabled={busy}>
              <Lightbulb size={16} aria-hidden /> Hint{q.hints_available ? ` (${hintsLeft} left)` : ""}
            </button>
            <button type="button" className="button ghost" onClick={() => onAction("skip")} disabled={busy}>
              <SkipForward size={16} aria-hidden /> Skip
            </button>
          </>
        )}
        {q.status !== "revealed" && (
          <button
            type="button"
            className="button ghost"
            onClick={() => onAction("reveal")}
            disabled={busy || !q.can_reveal}
            title={q.can_reveal ? undefined : "Available after your first attempt"}
          >
            <Eye size={16} aria-hidden /> Reveal solution
          </button>
        )}
        {q.status === "answered" && (
          <button type="button" className="button ghost" onClick={() => onAction("retry")} disabled={busy}>
            <RotateCcw size={16} aria-hidden /> Retry
          </button>
        )}
        {!open && session.status !== "complete" && (
          <button type="button" className="button primary" onClick={() => onAction("next")} disabled={busy}>
            {isLast ? (
              <>
                <Sparkles size={16} aria-hidden /> See my summary
              </>
            ) : (
              <>
                Next question <ChevronRight size={16} aria-hidden />
              </>
            )}
          </button>
        )}
      </div>
      {!q.can_reveal && open && <p className="muted small">Make an attempt to unlock the solution.</p>}
    </article>
  );
}
