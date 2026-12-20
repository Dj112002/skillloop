import { BookMarked, ChevronDown, FileText, Search } from "lucide-react";
import { useState } from "react";
import type { Citation, Material } from "../types";

interface Props {
  questionCitations: Citation[];
  feedbackCitations: Citation[];
  retrievalLabel: string | null;
  materials: Material[];
  roles: Record<string, string>;
}

function CitationList({ items }: { items: Citation[] }) {
  return (
    <ul className="citation-list">
      {items.map((c) => (
        <li key={c.chunk_id} className="citation">
          <span className="citation-head">
            <FileText size={14} aria-hidden />
            <span className="citation-file">{c.filename}</span>
            <span className="citation-loc">{c.location}</span>
          </span>
          <q className="citation-snippet">{c.snippet}</q>
        </li>
      ))}
    </ul>
  );
}

/** Compact panel on desktop; a collapsible section on mobile. */
export function SourcesPanel({ questionCitations, feedbackCitations, retrievalLabel, materials, roles }: Props) {
  const [open, setOpen] = useState(false);
  const total = questionCitations.length + feedbackCitations.length;
  return (
    <section className={`sources ${open ? "is-open" : ""}`} aria-labelledby="sources-title">
      <button type="button" className="sources-toggle" aria-expanded={open} aria-controls="sources-body" onClick={() => setOpen(!open)}>
        <BookMarked size={16} aria-hidden />
        <span id="sources-title">Sources {total ? `(${total})` : ""}</span>
        <ChevronDown size={16} aria-hidden className="chev" />
      </button>
      <div id="sources-body" className="sources-body">
        <h2 className="sources-heading">
          <BookMarked size={16} aria-hidden /> Sources
        </h2>
        {materials.length === 0 ? (
          <p className="muted small">
            No materials in this session, so there are no citations. Nova labels generated practice as AI-generated.
          </p>
        ) : (
          <>
            {questionCitations.length > 0 && (
              <>
                <h3 className="mini-title">This question</h3>
                <CitationList items={questionCitations} />
              </>
            )}
            {feedbackCitations.length > 0 && (
              <>
                <h3 className="mini-title">Latest feedback</h3>
                <CitationList items={feedbackCitations} />
              </>
            )}
            {total === 0 && (
              <p className="muted small">Nothing cited yet. When Nova uses your files, the passages appear here with page or heading.</p>
            )}
            {retrievalLabel && (
              <p className="retrieval-label">
                <Search size={13} aria-hidden /> {retrievalLabel}
              </p>
            )}
            <h3 className="mini-title">Your materials</h3>
            <ul className="material-mini">
              {materials.map((m) => (
                <li key={m.id}>
                  <FileText size={13} aria-hidden /> {m.filename} <span className="muted">· {roles[m.role] ?? m.role}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </section>
  );
}
