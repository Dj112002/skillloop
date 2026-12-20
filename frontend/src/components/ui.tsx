import { AlertTriangle, CheckCircle2, CircleDashed, HelpCircle, Info, Loader2, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import type { Grounding, Verdict } from "../types";

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="spinner" role="status">
      <Loader2 size={16} className="spin" aria-hidden />
      {label && <span>{label}</span>}
    </span>
  );
}

export function Notice({
  tone = "info",
  title,
  children,
  action,
}: {
  tone?: "info" | "warn" | "error" | "success";
  title?: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  const Icon = tone === "error" ? XCircle : tone === "warn" ? AlertTriangle : tone === "success" ? CheckCircle2 : Info;
  return (
    <div className={`notice notice-${tone}`} role={tone === "error" ? "alert" : "status"}>
      <Icon size={18} aria-hidden className="notice-icon" />
      <div className="notice-body">
        {title && <strong>{title}</strong>}
        <div>{children}</div>
      </div>
      {action && <div className="notice-action">{action}</div>}
    </div>
  );
}

const VERDICTS: Record<Verdict, { label: string; Icon: typeof CheckCircle2 }> = {
  correct: { label: "Correct", Icon: CheckCircle2 },
  partially_correct: { label: "Partly correct", Icon: CircleDashed },
  incorrect: { label: "Not quite", Icon: XCircle },
  not_verifiable: { label: "Can't verify", Icon: HelpCircle },
};

export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  const v = VERDICTS[verdict] ?? VERDICTS.not_verifiable;
  return (
    <span className={`badge verdict-${verdict}`}>
      <v.Icon size={14} aria-hidden /> {v.label}
    </span>
  );
}

export function GroundingBadge({ grounding, hasMaterials }: { grounding?: Grounding; hasMaterials: boolean }) {
  if (grounding === "source_supported") return <span className="badge badge-mint">From your materials</span>;
  if (grounding === "source_insufficient") return <span className="badge badge-amber">Sources insufficient</span>;
  return (
    <span className="badge badge-peri" title="Created by Nova, not drawn from uploaded files">
      AI-generated practice{hasMaterials ? " · not from your files" : ""}
    </span>
  );
}

export function Segmented<T extends string | number>({
  label,
  value,
  options,
  onChange,
  name,
}: {
  label: string;
  value: T;
  name: string;
  options: { value: T; label: string; icon?: ReactNode; hint?: string }[];
  onChange: (v: T) => void;
}) {
  return (
    <fieldset className="segmented">
      <legend>{label}</legend>
      <div className="segmented-track">
        {options.map((o) => (
          <label key={String(o.value)} className={`segmented-option ${value === o.value ? "is-active" : ""}`} title={o.hint}>
            <input
              type="radio"
              name={name}
              value={String(o.value)}
              checked={value === o.value}
              onChange={() => onChange(o.value)}
            />
            {o.icon}
            <span>{o.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
