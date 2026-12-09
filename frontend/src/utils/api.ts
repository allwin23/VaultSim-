/**
 * API Client Layer
 * 
 * Implements backend API contracts exactly as specified
 * Automatically stores tokens from responses via vault.storeFromTokenMap()
 * 
 * Contracts:
 * - POST /api/auth/session - Create new session
 * - GET /api/auth/session - Get session status
 * - DELETE /api/auth/session - Terminate session
 * - POST /api/sanitize/text - Sanitize text
 * - POST /api/sanitize/pdf - Sanitize PDF
 * - GET /api/sanitize/outputs - Get outputs
 * - GET /api/health - Health check
 */

import { getVault } from '../utils/Vault';
import { createProcessingId } from './generateProcessingId';
import type {
  AgentTraceEntry,
  ClassificationSummary,
  HarnessProtectionStatus,
  ParsedDocumentMetadata,
  PipelineMetricsResponse,
} from './types';

// ============ Type Definitions ============

export interface SessionCreateResponse {
  session_id: string;
  challenge: string;
  expires_in: number;
}

export interface SessionStatusResponse {
  session_id: string;
  session_data: {
    created_at: string;
    last_active: string;
    requests: number;
  };
  pipeline_status: 'idle' | 'running' | 'error';
  ttl_seconds: number;
  active: boolean;
}

export interface SanitizeTextRequest {
  text: string;
}

export interface SanitizeTextResponse {
  sanitized_text: string;
  tokens: Record<string, string>;
  engine: string;
}

export interface SanitizePdfResponse {
  pdf_bytes: ArrayBuffer;
  tokens: Record<string, string>;
  pages: number;
  processing_time_sec: number;
  gemini_calls: number;
}

export interface SanitizedOutput {
  session_id: string;
  input_type: 'text' | 'pdf';
  tokenized_content: string;
  engine: string;
  created_at: string;
}

export interface ChatRequest {
  message: string;
}

export interface ChatResponse {
  response: string;
  sanitized_response?: string;
  verdict?: string;
  tokens: Record<string, string>;
  engine: string;
  agent_trace?: AgentTraceEntry[];
  documents?: Array<{
    file_id: string;
    filename: string;
    source_format: string;
    detected_style: string;
    classification: ClassificationSummary;
    token_count: number;
  }>;
  protection?: HarnessProtectionStatus;
  latency_ms?: number;
  used_fallback?: boolean;
}

export interface HealthCheckResponse {
  status: 'ok' | 'healthy' | 'degraded' | 'error';
  service?: string;
  version?: string;
  policy_version?: string;
  timestamp?: string;
}

export type { ParsedDocumentMetadata, PipelineMetricsResponse };

// ============ API Client ============

class ApiClient {
  private apiUrl: string;

  constructor() {
    // Smart URL resolution without duplicating /api prefix (endpoints already start with /api)
    if (import.meta.env.VITE_API_URL) {
      this.apiUrl = String(import.meta.env.VITE_API_URL).replace(/\/+$/, '').replace(/\/api$/, '');
    } else if (import.meta.env.PROD) {
      this.apiUrl = ''; // Production: relative to current host (/api/* proxied by nginx)
    } else {
      this.apiUrl = 'http://localhost:8000'; // Development: direct to backend
    }
  }

  /**
   * Helper: Make API request with proper error handling
   */
  private async request<T>(
    method: string,
    endpoint: string,
    options?: {
      body?: Record<string, unknown> | FormData;
      headers?: Record<string, string>;
      sessionId?: string;
      processingId?: string;
    }
  ): Promise<T> {
    const url = `${this.apiUrl}${endpoint}`;
    const headers: Record<string, string> = options?.headers || {};

    // Add session ID if provided
    if (options?.sessionId) {
      headers['X-Session-ID'] = options.sessionId;
    }

    // Add processing ID if provided
    if (options?.processingId) {
      headers['X-Processing-ID'] = options.processingId;
    }

    // Set content type if not FormData
    if (options?.body && !(options.body instanceof FormData)) {
      headers['Content-Type'] = 'application/json';
    }

    const fetchOptions: RequestInit = {
      method,
      headers,
    };

    if (options?.body) {
      if (options.body instanceof FormData) {
        fetchOptions.body = options.body;
      } else {
        fetchOptions.body = JSON.stringify(options.body);
      }
    }

    const response = await fetch(url, fetchOptions);

    if (!response.ok) {
      throw new Error(`API Error: ${response.status} ${response.statusText}`);
    }

    // Special handling for PDF responses
    if (endpoint.includes('/sanitize/pdf')) {
      return response.arrayBuffer() as Promise<T>;
    }

    return response.json() as Promise<T>;
  }

  /**
   * Create new session
   * Returns session ID and challenge for key derivation
   * 
   * CRITICAL: Frontend must:
   * 1. Receive sessionId + challenge
   * 2. Initialize vault with these credentials
   * 3. Vault derives encryption key deterministically
   * 4. All subsequent token storage uses this key
   */
  async createSession(): Promise<SessionCreateResponse> {
    const response = await this.request<SessionCreateResponse>(
      'POST',
      '/api/auth/session'
    );

    console.log('[API] Session created:', {
      sessionId: response.session_id,
      expiresIn: response.expires_in,
    });

    return response;
  }

  /**
   * Get current session status
   */
  async getSessionStatus(sessionId: string): Promise<SessionStatusResponse> {
    return this.request<SessionStatusResponse>(
      'GET',
      `/api/auth/session/${encodeURIComponent(sessionId)}`,
      { sessionId }
    );
  }

  /**
   * Terminate session
   * SECURITY: Frontend should call vault.wipe() before this
   */
  async terminateSession(sessionId: string): Promise<void> {
    await this.request<{ message: string }>(
      'DELETE',
      `/api/auth/session/${encodeURIComponent(sessionId)}`,
      { sessionId }
    );
  }

  /**
   * Sanitize raw text
   * 
   * SECURITY CRITICAL:
   * 1. Backend detects PII and generates tokens
   * 2. Returns sanitized text + token map
   * 3. Frontend MUST immediately call vault.storeFromTokenMap(tokens)
   * 4. Only then render the sanitized text
   * 
   * @param sessionId - Active session ID
   * @param processingId - Unique ID for this operation
   * @param text - Text to sanitize
   */
  async sanitizeText(
    sessionId: string,
    processingId: string,
    text: string
  ): Promise<SanitizeTextResponse> {
    const response = await this.request<SanitizeTextResponse>(
      'POST',
      '/api/sanitize/text',
      {
        body: { text },
        sessionId,
        processingId,
      }
    );

    // SECURITY: Immediately store tokens in vault
    if (response.tokens && Object.keys(response.tokens).length > 0) {
      const vault = getVault();
      if (vault.isReady()) {
        try {
          await vault.storeFromTokenMap(response.tokens);
          console.log(`[API] Stored ${Object.keys(response.tokens).length} tokens from text sanitization`);
        } catch (error) {
          console.error('[API] Token storage failed:', error);
          throw new Error('Failed to secure tokens');
        }
      }
    }

    return response;
  }

  /**
   * Sanitize PDF document
   * 
   * SECURITY CRITICAL:
   * 1. Streams PDF file to backend
   * 2. Backend extracts text, tokenizes, redacts PDF
   * 3. Returns redacted PDF + token map in headers
   * 4. Frontend MUST store tokens before processing PDF
   * 
   * @param sessionId - Active session ID
   * @param processingId - Unique ID for this operation
   * @param file - PDF file to sanitize
   */
  async sanitizePdf(
    sessionId: string,
    processingId: string,
    file: File
  ): Promise<SanitizePdfResponse> {
    const formData = new FormData();
    formData.append('file', file);

    const url = `${this.apiUrl}/api/sanitize/pdf`;
    const headers: Record<string, string> = {
      'X-Session-ID': sessionId,
      'X-Processing-ID': processingId,
    };

    const response = await fetch(url, {
      method: 'POST',
      headers,
      body: formData,
    });

    if (!response.ok) {
      throw new Error(`PDF sanitization failed: ${response.status}`);
    }

    const pdfBytes = await response.arrayBuffer();

    // Extract token metadata from headers
    const tokensHeader = response.headers.get('X-Tokens') || '';
    const pages = parseInt(response.headers.get('X-Pages') || '0', 10);
    const processingTime = parseFloat(response.headers.get('X-Processing-Time') || '0');
    const geminiCalls = parseInt(response.headers.get('X-Gemini-Calls') || '0', 10);

    // Parse token map from JSON header (falling back safely if comma-separated)
    let tokens: Record<string, string> = {};
    if (tokensHeader) {
      try {
        const parsed = JSON.parse(tokensHeader);
        if (parsed && typeof parsed === 'object') {
          tokens = parsed as Record<string, string>;
        }
      } catch {
        for (const tokenId of tokensHeader.split(',').filter(Boolean)) {
          tokens[tokenId.trim()] = '[VALUE_SECURED_IN_VAULT]';
        }
      }
    }

    const vault = getVault();
    if (vault.isReady() && Object.keys(tokens).length > 0) {
      await vault.storeFromTokenMap(tokens);
    }
    console.log(`[API] PDF processing: ${pages} pages, ${Object.keys(tokens).length} tokens, ${geminiCalls} LLM calls`);

    return {
      pdf_bytes: pdfBytes,
      tokens,
      pages,
      processing_time_sec: processingTime,
      gemini_calls: geminiCalls,
    };
  }

  /**
   * Get sanitized outputs by processing ID
   */
  async getSanitizedOutputsByProcessingId(
    processingId: string,
    sessionId?: string
  ): Promise<{ processing_id: string; outputs: SanitizedOutput[] }> {
    return this.request(
      'GET',
      `/api/sanitize/outputs/${processingId}`,
      { sessionId }
    );
  }

  /**
   * Get all sanitized outputs for session
   */
  async getSanitizedOutputsBySession(
    sessionId: string
  ): Promise<{ session_id: string; outputs: SanitizedOutput[] }> {
    return this.request(
      'GET',
      `/api/sanitize/outputs/session/${encodeURIComponent(sessionId)}`,
      { sessionId }
    );
  }

  /**
   * Send chat message with PII detection and tokenization
   * 
   * SECURITY CRITICAL:
   * 1. Backend detects PII in chat messages
   * 2. Returns tokenized response + token map
   * 3. Frontend MUST immediately call vault.storeFromTokenMap(tokens)
   * 4. Only then render the detokenized response
   * 
   * @param sessionId - Active session ID
   * @param processingId - Unique ID for this operation
   * @param message - Chat message to send
   */
  async sendChat(
    sessionId: string,
    processingId: string,
    message: string
  ): Promise<ChatResponse> {
    const response = await this.request<ChatResponse>(
      'POST',
      '/api/chat',
      {
        body: { message },
        sessionId,
        processingId,
      }
    );

    // SECURITY: Immediately store tokens in vault
    if (response.tokens && Object.keys(response.tokens).length > 0) {
      const vault = getVault();
      if (vault.isReady()) {
        try {
          await vault.storeFromTokenMap(response.tokens);
          console.log(`[API] Stored ${Object.keys(response.tokens).length} tokens from chat response`);
        } catch (error) {
          console.error('[API] Token storage failed:', error);
          throw new Error('Failed to secure chat tokens');
        }
      }
    }

    return response;
  }

  /**
   * Health check
   */
  async healthCheck(): Promise<HealthCheckResponse> {
    return this.request<HealthCheckResponse>(
      'GET',
      '/api/health'
    );
  }

  /**
   * Pipeline observability metrics and version metadata
   */
  async getPipelineMetrics(): Promise<PipelineMetricsResponse> {
    return this.request<PipelineMetricsResponse>(
      'GET',
      '/api/metrics'
    );
  }
}

/**
 * Global API client singleton
 */
let apiClient: ApiClient | null = null;

export function getApiClient(): ApiClient {
  if (!apiClient) {
    apiClient = new ApiClient();
  }
  return apiClient;
}

/**
 * Generate unique processing ID for tracking operations
 * Re-export from centralized utility for backward compatibility
 * 
 * @deprecated Use createProcessingId() from generateProcessingId.ts instead
 */
export function generateProcessingId(): string {
  return createProcessingId();
}
