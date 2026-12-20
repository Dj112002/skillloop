import { RefreshCw, Sparkles, Trophy } from "lucide-react";
import type { SessionInfo } from "../types";

export function SummaryCard({ session, onNew }: { session: SessionInfo; onNew: () => void }) {
  const s = session.summary;
  return (
    <article className="summary-card" aria-labelledby="summary-title">
      <div className="summary-head">
        <span className="summary-icon">
          <Trophy size={22} aria-hidden />
        </span>
        <div>
          <h2 id="summary-title">Loop complete</h2>
          <p className="muted">
            {session.answered} answered · {session.correct} correct · {session.questions_asked} of {session.length} items
          </p>
        </div>
      </div>
      {s ? (
        <>
          <p className="prose">{s.overall}</p>
          <div className="fb-grid">
            {[
              ["Strengths", s.strengths, "good"],
              ["To work on", s.gaps, "gap"],
              ["Next steps", s.next_steps, "next"],
            ].map(([title, items, tone]) =>
              (items as string[]).length ? (
                <div key={title as string} className={`fb-list fb-${tone}`}>
                  <span className="mini-title">{title as string}</span>
                  <ul>
                    {(items as string[]).map((i) => (
                      <li key={i}>{i}</li>
                    ))}
                  </ul>
                </div>
              ) : null,
            )}
          </div>
        </>
      ) : (
        <p className="muted">No summary is available.</p>
      )}
      <div className="summary-actions">
        <button type="button" className="button primary" onClick={onNew}>
          <RefreshCw size={16} aria-hidden /> Start a new loop
        </button>
        <span className="muted small">
          <Sparkles size={13} aria-hidden /> You can still ask Nova about this session below.
        </span>
      </div>
    </article>
  );
}
