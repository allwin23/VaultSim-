/**
 * Type definitions for VaultSim frontend
 */

export interface VaultStats {
  tokenCount: number;
  sessionId: string;
  cacheSize: number;
  encryptedSize: string;
  isReady: boolean;
}

export interface SessionCreateResponse {
  session_id: string;
  challenge: string;
  expires_in: number;
}

export interface ParsedDocumentMetadata {
  filename: string;
  source_format: string;
  detected_style: string;
  page_count: number;
  char_count: number;
  sections: Array<{ heading: string; content: string }>;
  metadata: {
    title?: string;
    case_number?: string | null;
    parties?: string[];
    dates?: string[];
    section_count?: number;
  };
}

export interface ClassificationSummary {
  label: string;
  confidence: number;
  sensitivity_tier: string;
  scores: Record<string, number>;
  engine: string;
}

export interface LeakScanSummary {
  leaks: Array<{ category: string; length: number; masked_preview: string }>;
  leak_count: number;
  protected: boolean;
  protection_rate_pct: number;
}

export interface AgentTraceEntry {
  agent: string;
  role: string;
  version: string;
  tools_used: string[];
  output: string;
  latency_ms: number;
  leak_check: LeakScanSummary;
}

export interface HarnessProtectionStatus {
  protected: boolean;
  protection_rate_pct: number;
  entities_shielded: number;
  leaks_detected: number;
  encrypted_vault_active: boolean;
  policy_version: string;
}

export interface SLMModelMetadata {
  loaded: boolean;
  model_version?: string;
  training_stage?: string;
  parameter_count?: number;
  eval_metrics?: {
    base_test?: { precision_pct?: number; recall_pct?: number; f1_pct?: number };
    finetuned_test?: { precision_pct?: number; recall_pct?: number; f1_pct?: number };
  };
}

export interface PipelineMetricsResponse {
  timestamp: string;
  pipeline: {
    pipeline_version: string;
    prompts: Record<string, string>;
    models: Record<string, { name: string; version: string; provider: string }>;
    agents: Record<string, string>;
    harness_policy: {
      policy_id: string;
      version: string;
      allow_raw_file_read: boolean;
      allow_raw_shell_output?: boolean;
    };
  };
  slm_model?: SLMModelMetadata;
  metrics: {
    overall: {
      total_operations: number;
      total_errors: number;
      total_fallbacks: number;
      p50_ms: number;
      p95_ms: number;
      entities_shielded: number;
      leaks_detected: number;
      protection_rate_pct: number;
      last_error: string | null;
    };
    stages: Record<
      string,
      {
        count: number;
        errors: number;
        fallbacks: number;
        p50_ms: number;
        p95_ms: number;
      }
    >;
  };
}
