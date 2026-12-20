import type { RunResult, TestCase } from "../types";

export type RunnerStatus = "idle" | "loading" | "ready" | "running" | "error";
const RUN_TIMEOUT_MS = 5000;
const LOAD_TIMEOUT_MS = 90000;

type Pending = { resolve: (v: unknown) => void; reject: (e: Error) => void; timer: number };

/** Owns the Pyodide worker. Never runs code on the server. */
export class PythonRunner {
  private worker: Worker | null = null;
  private seq = 0;
  private pending = new Map<number, Pending>();
  private readyPromise: Promise<void> | null = null;
  onStatus: (s: RunnerStatus, detail?: string) => void = () => {};

  private spawn() {
    this.worker = new Worker(new URL("../workers/pyodide.worker.ts", import.meta.url), { type: "module" });
    this.worker.onmessage = (e: MessageEvent) => {
      const { id, type, result, error } = e.data;
      const p = this.pending.get(id);
      if (!p) return;
      this.pending.delete(id);
      window.clearTimeout(p.timer);
      if (type === "error") p.reject(new Error(error));
      else p.resolve(result ?? true);
    };
    this.worker.onerror = () => {
      this.failAll(new Error("The Python worker crashed."));
      this.reset();
    };
  }

  private send(msg: Record<string, unknown>, timeoutMs: number, onTimeout: () => void): Promise<unknown> {
    if (!this.worker) this.spawn();
    const id = ++this.seq;
    return new Promise((resolve, reject) => {
      const timer = window.setTimeout(() => {
        this.pending.delete(id);
        onTimeout();
        reject(new Error("timeout"));
      }, timeoutMs);
      this.pending.set(id, { resolve, reject, timer });
      this.worker!.postMessage({ id, ...msg });
    });
  }

  ready(): Promise<void> {
    if (!this.readyPromise) {
      this.onStatus("loading");
      this.readyPromise = this.send({ type: "init" }, LOAD_TIMEOUT_MS, () => this.reset())
        .then(() => this.onStatus("ready"))
        .catch((err: Error) => {
          this.readyPromise = null;
          const msg =
            err.message === "timeout"
              ? "Python took too long to load. Check your connection and try again."
              : "Python couldn't load in this browser. Check your connection (Pyodide loads from a CDN).";
          this.onStatus("error", msg);
          throw new Error(msg);
        });
    }
    return this.readyPromise;
  }

  async run(code: string, functionName: string, tests: TestCase[]): Promise<RunResult> {
    await this.ready();
    this.onStatus("running");
    try {
      const result = (await this.send({ type: "run", code, functionName, tests }, RUN_TIMEOUT_MS, () =>
        this.reset(),
      )) as RunResult;
      this.onStatus("ready");
      return result;
    } catch (err) {
      if ((err as Error).message === "timeout") {
        // Worker was terminated; a fresh one loads on the next run.
        this.onStatus("idle");
        return {
          ok: false,
          stdout: "",
          error: `Stopped after ${RUN_TIMEOUT_MS / 1000} seconds. Check for an infinite loop, then run again.`,
          tests: [],
          passed: 0,
          total: tests.length,
          timed_out: true,
        };
      }
      this.onStatus("ready");
      throw err;
    }
  }

  private failAll(err: Error) {
    this.pending.forEach((p) => {
      window.clearTimeout(p.timer);
      p.reject(err);
    });
    this.pending.clear();
  }

  reset() {
    this.worker?.terminate();
    this.worker = null;
    this.readyPromise = null;
  }

  dispose() {
    this.failAll(new Error("disposed"));
    this.reset();
  }
}
