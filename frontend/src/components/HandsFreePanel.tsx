import { Code2, Ear, Loader2, Mic, MicOff, Pause, Play, Send, Pencil, Trash2, Volume2, VolumeX } from "lucide-react";
import type { RefObject } from "react";

export type HFPhase =
  | "off"
  | "starting"
  | "ready"
  | "listening"
  | "hearing"
  | "transcribing"
  | "heard"
  | "editing"
  | "paused";

export interface HFState {
  phase: HFPhase;
  text?: string;
  reason?: string;
}

export const SEND_DELAY_MS = 2500;

interface Props {
  state: HFState;
  busy: boolean;
  speaking: boolean;
  levelRef: RefObject<HTMLSpanElement>;
  onSendNow: () => void;
  onEdit: () => void;
  onDiscard: () => void;
  onPause: () => void;
  onResume: () => void;
  onStopSpeaking: () => void;
  onReplay: () => void;
}

function describe(s: HFState, busy: boolean, speaking: boolean): { title: string; sub: string } {
  switch (s.phase) {
    case "starting":
      return { title: "Turning on the microphone…", sub: "Allow microphone access if your browser asks." };
    case "ready":
      if (busy) return { title: "Nova is thinking…", sub: "I'll listen again after Nova replies." };
      if (speaking)
        return { title: "Nova is speaking", sub: "I'll listen when Nova finishes. Tap Stop Nova to answer straight away." };
      return { title: "Getting ready to listen…", sub: "" };
    case "listening":
      return {
        title: "Listening. Speak whenever you're ready",
        sub: "Pause for a second when you're done. You can say “repeat”, “hint”, “skip” or “pause”.",
      };
    case "hearing":
      return { title: "Hearing you…", sub: "Pause for a second when you've finished." };
    case "transcribing":
      return { title: "Transcribing…", sub: "" };
    case "heard":
      return { title: "Sending in a moment", sub: "Not quite right? Edit or discard it." };
    case "editing":
      return { title: "Edit your answer below, then send it", sub: "Hands-free picks up again after Nova replies." };
    case "paused":
      if (s.reason === "coding")
        return {
          title: "Paused for coding",
          sub: "Write your code in the editor and press Submit. Hands-free resumes on the next item.",
        };
      return { title: "Hands-free is paused", sub: s.reason ?? "Tap Resume when you're ready." };
    default:
      return { title: "", sub: "" };
  }
}

export function HandsFreePanel(p: Props) {
  const { phase } = p.state;
  const { title, sub } = describe(p.state, p.busy, p.speaking);
  const micLive = phase === "listening" || phase === "hearing";
  const OrbIcon =
    phase === "paused"
      ? p.state.reason === "coding"
        ? Code2
        : MicOff
      : phase === "starting" || phase === "transcribing" || (phase === "ready" && p.busy)
        ? Loader2
        : phase === "ready" && p.speaking
          ? Volume2
          : phase === "hearing"
            ? Ear
            : Mic;
  const spinning = OrbIcon === Loader2;

  return (
    <div className={`hf hf-${phase} ${micLive ? "is-live" : ""} ${p.speaking ? "is-speaking" : ""}`}>
      <div className="hf-orb" aria-hidden>
        <span className="hf-level" ref={p.levelRef} />
        <OrbIcon size={26} className={spinning ? "spin" : undefined} />
      </div>

      <div className="hf-body">
        <div aria-live="polite">
          <strong className="hf-title">{title}</strong>
          {sub && <span className="muted small hf-sub">{sub}</span>}
        </div>
        {phase === "heard" && p.state.text && (
          <>
            <blockquote className="hf-transcript">{p.state.text}</blockquote>
            <span className="hf-countdown" key={p.state.text} style={{ animationDuration: `${SEND_DELAY_MS}ms` }} />
            <div className="hf-actions">
              <button type="button" className="button primary small" onClick={p.onSendNow}>
                <Send size={15} aria-hidden /> Send now
              </button>
              <button type="button" className="button ghost small" onClick={p.onEdit}>
                <Pencil size={15} aria-hidden /> Edit
              </button>
              <button type="button" className="button ghost small" onClick={p.onDiscard}>
                <Trash2 size={15} aria-hidden /> Discard
              </button>
            </div>
          </>
        )}
      </div>

      <div className="hf-controls">
        {micLive && (
          <span className="mic-pill">
            <span className="rec-dot" aria-hidden /> Mic on
          </span>
        )}
        {phase === "paused" ? (
          <button type="button" className="button primary small" onClick={p.onResume} disabled={p.state.reason === "coding"}>
            <Play size={15} aria-hidden /> Resume
          </button>
        ) : (
          <button type="button" className="button ghost small" onClick={p.onPause} disabled={phase === "starting"}>
            <Pause size={15} aria-hidden /> Pause
          </button>
        )}
        {p.speaking ? (
          <button type="button" className="button ghost small" onClick={p.onStopSpeaking}>
            <VolumeX size={15} aria-hidden /> Stop Nova
          </button>
        ) : (
          <button type="button" className="button ghost small" onClick={p.onReplay} disabled={p.busy}>
            <Volume2 size={15} aria-hidden /> Replay
          </button>
        )}
      </div>
    </div>
  );
}
