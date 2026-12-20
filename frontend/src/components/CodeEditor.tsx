import { useRef, type KeyboardEvent } from "react";

interface Props {
  value: string;
  onChange: (v: string) => void;
  language: string;
  label: string;
  disabled?: boolean;
}

/** Accessible code input: a styled textarea with line numbers. Tab indents; press Esc, then Tab, to leave. */
export function CodeEditor({ value, onChange, language, label, disabled }: Props) {
  const escaped = useRef(false);
  const gutter = useRef<HTMLDivElement>(null);
  const lines = value.split("\n").length;

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    const el = e.currentTarget;
    if (e.key === "Escape") {
      escaped.current = true;
      return;
    }
    if (e.key === "Tab" && !escaped.current) {
      e.preventDefault();
      const { selectionStart: s, selectionEnd: end } = el;
      if (e.shiftKey) {
        const lineStart = value.lastIndexOf("\n", s - 1) + 1;
        if (value.slice(lineStart, lineStart + 4) === "    ") {
          const next = value.slice(0, lineStart) + value.slice(lineStart + 4);
          onChange(next);
          requestAnimationFrame(() => el.setSelectionRange(Math.max(lineStart, s - 4), Math.max(lineStart, end - 4)));
        }
        return;
      }
      const next = value.slice(0, s) + "    " + value.slice(end);
      onChange(next);
      requestAnimationFrame(() => el.setSelectionRange(s + 4, s + 4));
      return;
    }
    if (e.key === "Enter" && !e.shiftKey && !e.metaKey && !e.ctrlKey) {
      // Keep the current indentation (and indent after a colon in Python).
      e.preventDefault();
      const { selectionStart: s, selectionEnd: end } = el;
      const lineStart = value.lastIndexOf("\n", s - 1) + 1;
      const line = value.slice(lineStart, s);
      let indent = line.match(/^\s*/)?.[0] ?? "";
      if (language === "python" && line.trimEnd().endsWith(":")) indent += "    ";
      const next = value.slice(0, s) + "\n" + indent + value.slice(end);
      onChange(next);
      const pos = s + 1 + indent.length;
      requestAnimationFrame(() => el.setSelectionRange(pos, pos));
      return;
    }
    escaped.current = false;
  }

  return (
    <div className="code-editor">
      <div className="code-gutter" ref={gutter} aria-hidden>
        {Array.from({ length: lines }, (_, i) => (
          <span key={i}>{i + 1}</span>
        ))}
      </div>
      <textarea
        className="code-input"
        aria-label={label}
        aria-describedby="editor-help"
        spellCheck={false}
        autoCapitalize="off"
        autoComplete="off"
        autoCorrect="off"
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKeyDown}
        onScroll={(e) => {
          if (gutter.current) gutter.current.scrollTop = e.currentTarget.scrollTop;
        }}
        rows={Math.min(22, Math.max(10, lines + 2))}
      />
      <span id="editor-help" className="visually-hidden">
        Tab inserts four spaces. Press Escape, then Tab, to move focus out of the editor.
      </span>
    </div>
  );
}
