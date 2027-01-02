export type User = { user_id: string; email: string; role: string };
export type Doc = {
  document_id: string;
  filename: string;
  created_at: string;
  size_bytes: number;
  sha256: string;
};
export type Clause = {
  index: number;
  heading: string;
  text: string;
  type: string;
  risk_level: string;
  risk_score: number;
  confidence: number;
  summary?: string;
  negotiation_tip?: string;
};
export type Meta = {
  processing_time_ms: number;
  pdf?: string;
  flags: string[];
  security: {
    pii_counts: Record<string, number>;
    truncated: boolean;
    injection_detected: boolean;
    sha256_prefix?: string;
  };
};
export type Analysis = Meta & {
  raw_text: string;
  is_legal: boolean;
  legal_confidence: number;
  legal_explanation: string;
  detected_terms: string[];
  risk_analysis: string;
  simplified_text: string;
  clauses?: Clause[];
  chunk_count: number;
};
export type Research = Meta & {
  case_description: string;
  case_analysis: string;
  retrieved_laws: Record<string, string | number>[];
};
export type Comparison = Meta & {
  changes: {
    original: string;
    revised: string;
    similarity: number;
    status: string;
  }[];
  summary: string;
  risk_delta: {
    direction: string;
    original_avg_score: number;
    revised_avg_score: number;
    new_high_risk: number;
  };
};
export type Answer = Meta & {
  answer: string;
  valid: string[];
  invalid: string[];
};
export type Options = {
  models: Record<string, string[]>;
  model: string;
  provider: string;
  mock: boolean;
  limit: number;
  chars: number;
};
