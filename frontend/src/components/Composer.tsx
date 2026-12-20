import { CornerDownLeft, Loader2, Mic, Send, Square, Volume2, VolumeX } from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { api } from "../api";
import { Recorder, micErrorMessage, type MicError } from "../lib/audio";
import type { Mode } from "../types";
import { Notice } from "./ui";

interface Props {
  mode: Mode;
  busy: boolean;
  canAnswer: boolean;
  speechAvailable: boolean;
  speechMessage: string | null;
  speaking: boolean;
  onStopSpeaking: () => void;
  onReplay: () => void;
  onSend: (text: string, asAnswer: boolean) => Promise<boolean>;
  placeholder: string;
  handsFree: boolean;
  onToggleHandsFree: (on: boolean) => void;
  handsFreePanel: ReactNode;
  inject: { text: string; nonce: number } | null;
}

type VoiceState = "idle" | "requesting" | "recording" | "transcribing";
const MAX_RECORD_MS = 60000;

export function Composer(p: Props) {
  const [text, setText] = useState("");
  const [voice, setVoice] = useState<VoiceState>("idle");
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [fromVoice, setFromVoice] = useState(false);
  const recorder = useRef<Recorder | null>(null);
  const timer = useRef<number | null>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!p.inject) return;
    setText(p.inject.text);
    setFromVoice(true);
    requestAnimationFrame(() => {
      const el = textRef.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(el.value.length, el.value.length);
    });
  }, [p.inject]);

  useEffect(() => {
    if (p.handsFree) {
      recorder.current?.cancel();
      recorder.current = null;
      if (timer.current) window.clearInterval(timer.current);
      setVoice("idle");
    }
  }, [p.handsFree]);

  useEffect(
    () => () => {
      recorder.current?.cancel();
      if (timer.current) window.clearInterval(timer.current);
    },
    [],
  );

  async function send(asAnswer: boolean) {
    const t = text.trim();
    if (!t || p.busy) return;
    const ok = await p.onSend(t, asAnswer);
    if (ok) {
      setText("");
      setFromVoice(false);
    }
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send(false);
    }
  }

  async function startRecording() {
    if (voice !== "idle" || p.busy) return;
    setVoiceError(null);
    p.onStopSpeaking();
    setVoice("requesting");
    const rec = new Recorder();
    try {
      await rec.start();
    } catch (err) {
      setVoice("idle");
      setVoiceError(micErrorMessage(err as MicError));
      return;
    }
    recorder.current = rec;
    setVoice("recording");
    setElapsed(0);
    const started = Date.now();
    timer.current = window.setInterval(() => {
      const ms = Date.now() - started;
      setElapsed(ms);
      if (ms >= MAX_RECORD_MS) void stopRecording();
    }, 250);
  }

  async function stopRecording() {
    const rec = recorder.current;
    if (!rec) return;
    recorder.current = null;
    if (timer.current) window.clearInterval(timer.current);
    timer.current = null;
    setVoice("transcribing");
    try {
      const wav = await rec.stop();
      const transcript = await api.stt(wav);
      if (transcript) {
        setText((prev) => (prev ? `${prev} ${transcript}` : transcript));
        setFromVoice(true);
        requestAnimationFrame(() => textRef.current?.focus());
      } else {
        setVoiceError("I couldn't make out any words. Try again a little closer to the microphone.");
      }
    } catch (err) {
      setVoiceError(typeof err === "string" ? micErrorMessage(err as MicError) : (err as Error).message);
    } finally {
      setVoice("idle");
    }
  }

  const isVoice = p.mode === "voice";
  const recording = voice === "recording";

  return (
    <div className={`composer ${isVoice ? "is-voice" : ""}`}>
      {isVoice && (
        <div className="voice-panel">
          {!p.speechAvailable ? (
            <Notice tone="warn" title="Voice unavailable">
              {p.speechMessage ?? "Azure Speech isn't configured."} You can keep practising by typing below.
            </Notice>
          ) : (
            <>
              <div className="voice-modebar">
                <label className="switch">
                  <input
                    type="checkbox"
                    role="switch"
                    checked={p.handsFree}
                    aria-checked={p.handsFree}
                    onChange={(e) => p.onToggleHandsFree(e.target.checked)}
                  />
                  <span className="switch-track" aria-hidden>
                    <span className="switch-thumb" />
                  </span>
                  <span className="switch-label">Hands-free</span>
                </label>
                <span className="muted small">
                  {p.handsFree
                    ? "Nova listens automatically after speaking, and the mic is off while Nova talks."
                    : "Push-to-talk: tap the mic, speak, tap again."}
                </span>
              </div>
              {p.handsFree ? (
                p.handsFreePanel
              ) : (
              <div className="ptt-row">
              <button
                type="button"
                className={`ptt ${recording ? "is-recording" : ""}`}
                aria-pressed={recording}
                disabled={p.busy || voice === "requesting" || voice === "transcribing"}
                onClick={() => (recording ? void stopRecording() : void startRecording())}
              >
                {voice === "transcribing" || voice === "requesting" ? (
                  <Loader2 size={26} className="spin" aria-hidden />
                ) : recording ? (
                  <Square size={24} aria-hidden />
                ) : (
                  <Mic size={26} aria-hidden />
                )}
                <span className="visually-hidden">{recording ? "Stop recording" : "Start recording your answer"}</span>
              </button>
              <div className="voice-status" aria-live="polite">
                {voice === "idle" && <strong>Tap to talk</strong>}
                {voice === "requesting" && <strong>Waiting for microphone permission…</strong>}
                {recording && (
                  <strong className="rec">
                    <span className="rec-dot" aria-hidden /> Recording {Math.floor(elapsed / 1000)}s · tap to stop
                  </strong>
                )}
                {voice === "transcribing" && <strong>Transcribing…</strong>}
                <span className="muted small">
                  Your transcript appears below so you can edit it before sending. Max 60 seconds.
                </span>
              </div>
              <div className="voice-playback">
                {p.speaking ? (
                  <button type="button" className="button ghost small" onClick={p.onStopSpeaking}>
                    <VolumeX size={16} aria-hidden /> Stop Nova
                  </button>
                ) : (
                  <button type="button" className="button ghost small" onClick={p.onReplay} disabled={p.busy}>
                    <Volume2 size={16} aria-hidden /> Replay
                  </button>
                )}
              </div>
              </div>
              )}
            </>
          )}
          {voiceError && <Notice tone="error">{voiceError}</Notice>}
        </div>
      )}

      <div className="composer-box">
        <label htmlFor="composer-input" className="visually-hidden">
          Message Nova
        </label>
        <textarea
          id="composer-input"
          ref={textRef}
          rows={isVoice ? 2 : 3}
          value={text}
          maxLength={6000}
          placeholder={isVoice ? "Your transcript appears here. You can also type." : p.placeholder}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
          disabled={voice === "transcribing"}
        />
        {fromVoice && <span className="transcript-tag">Transcript, edit before sending</span>}
        <div className="composer-actions">
          <span className="muted small kbd-hint">
            <CornerDownLeft size={13} aria-hidden /> Enter to send · Shift+Enter for a new line
          </span>
          {p.canAnswer && (
            <button type="button" className="button secondary" onClick={() => void send(true)} disabled={p.busy || !text.trim()}>
              Submit answer
            </button>
          )}
          <button type="button" className="button primary" onClick={() => void send(false)} disabled={p.busy || !text.trim()}>
            <Send size={16} aria-hidden /> Send
          </button>
        </div>
      </div>
    </div>
  );
}
