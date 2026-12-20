/** Custom SkillLoop mark: a bold practice loop with Nova's mint dot at its centre (clear at 16 px). */
export function BrandMark({ size = 32, title = "SkillLoop" }: { size?: number; title?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" role={title ? "img" : undefined} aria-label={title || undefined} aria-hidden={title ? undefined : true} className="brand-mark">
      <rect width="32" height="32" rx="8" fill="#2F4BD8" />
      <path d="M24.4 17.5A8.6 8.6 0 1 1 21.6 9.4" fill="none" stroke="#fff" strokeWidth="3.6" strokeLinecap="round" />
      <path d="M26.2 6.6 25.3 14.2 18.2 11.3Z" fill="#fff" stroke="#fff" strokeWidth="1.2" strokeLinejoin="round" />
      <circle cx="16" cy="16" r="3" fill="#7BE3B8" />
    </svg>
  );
}

export function Wordmark({ compact = false, onHome }: { compact?: boolean; onHome?: () => void }) {
  const inner = (
    <>
      <BrandMark size={compact ? 28 : 34} title="" />
      <span className="wordmark-text">
        <span className="wordmark-name">SkillLoop</span>
        {!compact && <span className="wordmark-tag">Practice. Improve. Repeat.</span>}
      </span>
    </>
  );
  if (!onHome) return <span className="wordmark">{inner}</span>;
  return (
    <a
      href="/"
      className="wordmark wordmark-link"
      aria-label="SkillLoop home"
      onClick={(e) => {
        e.preventDefault();
        onHome();
      }}
    >
      {inner}
    </a>
  );
}
