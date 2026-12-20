export type PracticePath = "study" | "interview" | "exercises" | "general";
export type Mode = "chat" | "voice";
export type Difficulty = "beginner" | "intermediate" | "advanced";
export type Verdict = "correct" | "partially_correct" | "incorrect" | "not_verifiable";
export type Grounding = "source_supported" | "source_insufficient" | "ai_general";

export interface Capabilities {
  coach: { available: boolean; model: string | null; message: string | null };
  speech: { available: boolean; message: string | null };
  retrieval: { mode: string; label: string };
  limits: { max_questions: number; allowed_lengths: number[]; max_upload_mb: number; max_files: number; file_types: string[] };
}

export interface Health {
  ok: boolean;
  capabilities: Capabilities;
  material_roles: Record<string, string>;
}

export interface Citation {
  chunk_id: string;
  filename: string;
  role: string;
  page: number | null;
  heading: string | null;
  location: string;
  snippet: string;
}

export interface Material {
  id: string;
  filename: string;
  role: string;
  pages: number | null;
  chunk_count: number;
}

export interface TestCase {
  args: unknown[];
  expected: unknown;
  hidden?: boolean;
}

export interface Exercise {
  id: string;
  title: string;
  difficulty: string;
  topic: string;
  task: string;
  requirements: string[];
  examples: { input: string; output: string }[];
  function_name: string;
  starter_code: string;
  tests: TestCase[];
  hints: string[];
  rubric: string[];
  curated: boolean;
  solution?: string;
}

export interface Question {
  id: string;
  index: number;
  kind: "question" | "python_exercise" | "code_review_exercise";
  prompt: string;
  topic: string;
  difficulty: string;
  status: "open" | "answered" | "skipped" | "revealed";
  attempts: number;
  hints_available: number;
  hints_used: number;
  followup: string | null;
  citations: Citation[];
  grounding: Grounding;
  rubric: string[];
  language: string;
  starter_code: string;
  numeric: boolean;
  can_reveal: boolean;
  exercise?: Exercise;
  reference_answer?: string;
}

export interface Summary {
  overall: string;
  strengths: string[];
  gaps: string[];
  next_steps: string[];
}

export interface SessionInfo {
  status: "setup" | "active" | "complete";
  path: PracticePath;
  goal: string;
  difficulty: Difficulty;
  length: number;
  mode: Mode;
  questions_asked: number;
  answered: number;
  correct: number;
  summary: Summary | null;
  curated_python: boolean;
  queue: string[];
}

export interface MessageMeta {
  citations?: Citation[];
  grounding?: Grounding;
  retrieval?: { mode: string; label: string } | null;
  verdict?: Verdict;
  strengths?: string[];
  gaps?: string[];
  next_steps?: string[];
  tests?: { passed: number; total: number };
  basis?: string;
  numeric_check?: { verdict: string; note: string; expected: number | null; got: number | null };
  summary?: Summary;
  solution?: string;
  language?: string;
  prompt?: string;
  index?: number;
  item_kind?: string;
  hint_number?: number;
  hints_total?: number;
  label?: string;
  dropped_citations?: number;
  question_id?: string;
}

export interface ChatMessage {
  id: string;
  role: "learner" | "nova";
  kind: string;
  content: string;
  meta: MessageMeta;
  created_at: number;
  pending?: boolean;
}

export interface Snapshot {
  session: SessionInfo;
  question: Question | null;
  materials: Material[];
  new_messages: ChatMessage[];
  messages?: ChatMessage[];
}

export interface TestResult {
  index: number;
  passed: boolean;
  hidden: boolean;
  args: string;
  expected: string;
  got: string | null;
  error: string | null;
}

export interface RunResult {
  ok: boolean;
  stdout: string;
  error: string | null;
  tests: TestResult[];
  passed: number;
  total: number;
  timed_out?: boolean;
}
