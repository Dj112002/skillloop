/// <reference lib="webworker" />
/**
 * Module Web Worker that runs learner Python with Pyodide, entirely in the browser.
 * The main thread terminates and recreates this worker if a run exceeds its timeout.
 */
import harnessSource from "./harness.py?raw";

export const PYODIDE_VERSION = "0.27.7"; // pinned stable release
const INDEX_URL = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;

type PyProxyFn = ((...args: unknown[]) => string) & { destroy(): void };
interface Pyodide {
  runPython(code: string): unknown;
  globals: { get(name: string): PyProxyFn };
}

let pyodidePromise: Promise<Pyodide> | null = null;

function getPyodide(): Promise<Pyodide> {
  if (!pyodidePromise) {
    pyodidePromise = (async () => {
      const mod = await import(/* @vite-ignore */ `${INDEX_URL}pyodide.mjs`);
      const py: Pyodide = await mod.loadPyodide({ indexURL: INDEX_URL });
      py.runPython(harnessSource);
      return py;
    })();
    pyodidePromise.catch(() => {
      pyodidePromise = null;
    });
  }
  return pyodidePromise;
}

self.onmessage = async (event: MessageEvent) => {
  const { id, type, code, functionName, tests } = event.data ?? {};
  try {
    const py = await getPyodide();
    if (type === "init") {
      self.postMessage({ id, type: "ready" });
      return;
    }
    const runTests = py.globals.get("run_tests");
    try {
      const out = runTests(code, functionName, JSON.stringify(tests));
      self.postMessage({ id, type: "result", result: JSON.parse(out) });
    } finally {
      runTests.destroy();
    }
  } catch (err) {
    self.postMessage({ id, type: "error", error: err instanceof Error ? err.message : String(err) });
  }
};
