/**
 * Hands-free listening: a simple voice-activity detector on the microphone.
 * Half-duplex by design. The app only listens while Nova is silent, so Nova never hears itself.
 *
 * Audio is processed locally; nothing is sent until an utterance ends, and then only
 * that utterance (as 16 kHz WAV) goes to the server for Azure speech-to-text.
 */
import { encodeWav, type MicError } from "./audio";

export interface ListenOptions {
  silenceMs?: number; // end of utterance after this much quiet
  noSpeechTimeoutMs?: number; // give up (and pause) if nobody speaks
  maxUtteranceMs?: number;
  onLevel?: (level: number) => void; // 0..1, for the meter
  onSpeechStart?: () => void;
  onSpeechDiscarded?: () => void; // a too-short noise was ignored; still listening
}

interface Active {
  resolve: (wav: Blob | null) => void;
  opts: Required<Omit<ListenOptions, "onLevel" | "onSpeechStart" | "onSpeechDiscarded">> &
    Pick<ListenOptions, "onLevel" | "onSpeechStart" | "onSpeechDiscarded">;
  preRoll: Float32Array[];
  chunks: Float32Array[];
  speaking: boolean;
  voiceFrames: number;
  firstVoiceAt: number;
  startedAt: number;
  speechStartAt: number;
  lastVoiceAt: number;
  timedOut: boolean;
}

const MIN_SPEECH_MS = 250; // shorter blips (a click, a tap on the desk) are ignored
const PRE_ROLL_MS = 500; // keep a little audio from before speech was detected

export class HandsFreeListener {
  private stream: MediaStream | null = null;
  private ctx: AudioContext | null = null;
  private source: MediaStreamAudioSourceNode | null = null;
  private processor: ScriptProcessorNode | null = null;
  private active: Active | null = null;
  private noiseFloor = 0.008;
  lastWasTimeout = false;

  get isOpen() {
    return !!this.ctx;
  }

  private opening: Promise<void> | null = null;
  private epoch = 0;

  /** Ask for the microphone once and keep it while hands-free is on. Safe to call repeatedly. */
  open(): Promise<void> {
    if (this.ctx) return Promise.resolve();
    if (!this.opening) this.opening = this.doOpen().finally(() => (this.opening = null));
    return this.opening;
  }

  private async doOpen(): Promise<void> {
    if (!navigator.mediaDevices?.getUserMedia) throw "unsupported" as MicError;
    const epoch = this.epoch;
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (err) {
      const name = (err as DOMException)?.name;
      if (name === "NotAllowedError" || name === "SecurityError") throw "denied" as MicError;
      if (name === "NotFoundError" || name === "OverconstrainedError") throw "no-device" as MicError;
      throw "failed" as MicError;
    }
    if (epoch !== this.epoch) {
      // close() was called while the permission prompt was open: release the mic immediately.
      stream.getTracks().forEach((t) => t.stop());
      throw "failed" as MicError;
    }
    this.stream = stream;
    this.ctx = new AudioContext();
    this.source = this.ctx.createMediaStreamSource(this.stream);
    // ScriptProcessorNode is deprecated but supported everywhere and fine for this prototype.
    this.processor = this.ctx.createScriptProcessor(2048, 1, 1);
    this.processor.onaudioprocess = (e) => this.onAudio(e.inputBuffer.getChannelData(0));
    this.source.connect(this.processor);
    this.processor.connect(this.ctx.destination); // outputs silence; needed for the callback to fire
  }

  /** True if the browser let the audio engine run (it may need a click first). */
  async resume(): Promise<boolean> {
    if (!this.ctx) return false;
    if (this.ctx.state === "suspended") {
      try {
        await this.ctx.resume();
      } catch {
        /* still suspended */
      }
    }
    return this.ctx.state === "running";
  }

  /** Resolve with a WAV blob when the learner finishes speaking, or null on timeout/cancel. */
  listen(options: ListenOptions = {}): Promise<Blob | null> {
    this.cancel();
    this.lastWasTimeout = false;
    return new Promise((resolve) => {
      const now = performance.now();
      this.active = {
        resolve,
        opts: {
          silenceMs: options.silenceMs ?? 1200,
          noSpeechTimeoutMs: options.noSpeechTimeoutMs ?? 20000,
          maxUtteranceMs: options.maxUtteranceMs ?? 60000,
          onLevel: options.onLevel,
          onSpeechStart: options.onSpeechStart,
          onSpeechDiscarded: options.onSpeechDiscarded,
        },
        preRoll: [],
        chunks: [],
        speaking: false,
        voiceFrames: 0,
        firstVoiceAt: 0,
        startedAt: now,
        speechStartAt: 0,
        lastVoiceAt: 0,
        timedOut: false,
      };
    });
  }

  cancel() {
    if (this.active) this.finish(false);
  }

  close() {
    this.epoch += 1;
    this.cancel();
    this.processor?.disconnect();
    this.source?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    void this.ctx?.close();
    this.processor = null;
    this.source = null;
    this.stream = null;
    this.ctx = null;
  }

  private onAudio(input: Float32Array) {
    const a = this.active;
    if (!a || !this.ctx) return;
    const buf = new Float32Array(input);
    let sum = 0;
    for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
    const rms = Math.sqrt(sum / buf.length);
    a.opts.onLevel?.(Math.min(1, rms * 12));
    const now = performance.now();
    const threshold = Math.max(0.018, this.noiseFloor * 3);

    if (!a.speaking) {
      a.preRoll.push(buf);
      const keep = Math.ceil((PRE_ROLL_MS / 1000) * this.ctx.sampleRate / buf.length);
      if (a.preRoll.length > keep) a.preRoll.shift();
      if (rms > threshold) {
        if (a.voiceFrames === 0) a.firstVoiceAt = now;
        a.voiceFrames += 1;
        if (a.voiceFrames >= 3) {
          a.speaking = true;
          a.chunks = [...a.preRoll];
          a.speechStartAt = a.firstVoiceAt; // measure from the first voiced frame
          a.lastVoiceAt = now;
          a.opts.onSpeechStart?.();
        }
      } else {
        a.voiceFrames = 0;
        this.noiseFloor = this.noiseFloor * 0.95 + rms * 0.05; // adapt to the room
        if (now - a.startedAt > a.opts.noSpeechTimeoutMs) {
          this.lastWasTimeout = true;
          this.finish(false);
        }
      }
      return;
    }

    a.chunks.push(buf);
    if (rms > threshold * 0.8) a.lastVoiceAt = now;
    const tooLong = now - a.speechStartAt > a.opts.maxUtteranceMs;
    if (now - a.lastVoiceAt > a.opts.silenceMs || tooLong) {
      if (!tooLong && a.lastVoiceAt - a.speechStartAt < MIN_SPEECH_MS) {
        // Just a blip: keep listening.
        a.speaking = false;
        a.chunks = [];
        a.voiceFrames = 0;
        a.opts.onSpeechDiscarded?.();
        return;
      }
      this.finish(true);
    }
  }

  private finish(withAudio: boolean) {
    const a = this.active;
    if (!a) return;
    this.active = null;
    if (!withAudio || !this.ctx) {
      a.resolve(null);
      return;
    }
    const total = a.chunks.reduce((n, c) => n + c.length, 0);
    const pcm = new Float32Array(total);
    let off = 0;
    for (const c of a.chunks) {
      pcm.set(c, off);
      off += c.length;
    }
    a.resolve(encodeWav(downsample(pcm, this.ctx.sampleRate, 16000), 16000));
  }
}

function downsample(input: Float32Array, inRate: number, outRate: number): Float32Array {
  if (inRate === outRate) return input;
  const ratio = inRate / outRate;
  const out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let s = 0;
    for (let j = start; j < end; j++) s += input[j];
    out[i] = s / Math.max(1, end - start);
  }
  return out;
}

/** Short spoken commands handled locally (no Claude call). */
export type VoiceCommand = "repeat" | "hint" | "skip" | "next" | "pause" | null;

export function voiceCommand(text: string): VoiceCommand {
  const t = text.toLowerCase().replace(/[^a-z\s]/g, "").replace(/\s+/g, " ").trim();
  const is = (...opts: string[]) => opts.includes(t);
  if (is("repeat", "repeat that", "say that again", "say it again", "repeat the question", "again")) return "repeat";
  if (is("hint", "give me a hint", "can i have a hint", "can i get a hint", "hint please")) return "hint";
  if (is("skip", "skip this", "skip it", "skip this one", "skip question", "skip the question")) return "skip";
  if (is("next", "next question", "next one")) return "next";
  if (is("stop listening", "pause", "pause listening", "stop")) return "pause";
  return null;
}
