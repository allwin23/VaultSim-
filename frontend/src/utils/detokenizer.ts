/**
 * UNIVERSAL DETOKENIZER
 * 
 * Global utility for replacing tokens with decrypted values anywhere in the UI
 * 
 * Usage:
 * - Detect tokens in text
 * - Retrieve values from vault (without exposing token mapping)
 * - Replace tokens seamlessly in UI
 * 
 * Usable in:
 * - Chat UI
 * - Document viewer
 * - Table renderer
 * - Search results
 * - Notifications
 * - History timeline
 * - Any component rendering tokenized content
 * 
 * SECURITY: Never exposes token mappings or allows direct access to vault
 */

import { getVault } from './Vault';

interface DetokenizationResult {
  text: string;
  tokensFound: string[];
  tokensDetokenized: string[];
  tokensMissing: string[];
}

class Detokenizer {
  // Token pattern: TOKEN_<TYPE>_<HASH> or TOKEN_<identifier>
  private readonly tokenPattern = /TOKEN_[a-zA-Z0-9_]+/g;
  private readonly hasTokenPattern = /TOKEN_[a-zA-Z0-9_]+/;
  private readonly singleTokenPattern = /^TOKEN_[a-zA-Z0-9_]+$/;

  /**
   * Detect if text contains any tokens
   * SECURITY: Only returns boolean, not token list
   * 
   * @param text - Text to scan
   * @returns True if tokens present
   */
  hasTokens(text: string): boolean {
    return this.hasTokenPattern.test(text);
  }

  /**
   * Extract all unique tokens from text (without values)
   * SECURITY: Returns token list only, not mapping
   * Used for pre-loading cache
   * 
   * @param text - Text to scan
   * @returns Array of unique tokens found
   */
  extractTokens(text: string): string[] {
    const tokens = text.match(this.tokenPattern) || [];
    return [...new Set(tokens)]; // Remove duplicates
  }

  /**
   * Process text: replace all tokens with decrypted values
   * 
   * SECURITY:
   * - Detects tokens in text
   * - Retrieves values from vault individually
   * - Replaces tokens inline
   * - Never exposes token→value mapping
   * - Missing tokens left as-is (safe fallback)
   * - Errors don't expose token structure
   * 
   * @param text - Text containing tokens
   * @returns Text with tokens replaced by values
   */
  async process(text: string): Promise<string> {
    if (!text) return '';

    const vault = getVault();
    if (!vault.isReady()) {
      console.warn('[Detokenizer] Vault not ready - returning text with tokens visible');
      return text;
    }

    try {
      // Extract unique tokens
      const tokens = this.extractTokens(text);
      if (tokens.length === 0) {
        return text; // No tokens, return as-is
      }

      // SECURITY: Retrieve values for all tokens
      const values = await vault.retrieveBatch(tokens);

      // Replace tokens (including optional surrounding brackets) with decrypted values
      let processed = text;
      for (const token of tokens) {
        const value = values[token];
        if (value) {
          // SECURITY: Use literal replacement to prevent regex attacks
          processed = processed.split(`[${token}]`).join(value).split(token).join(value);
        }
        // Missing tokens left as-is (safe fallback)
      }

      return processed;
    } catch (error) {
      console.error('[Detokenizer] Processing failed, returning original text');
      return text; // Fail gracefully
    }
  }

  /**
   * Process array of texts in batch
   * More efficient than calling process() multiple times
   * 
   * @param texts - Array of texts to process
   * @returns Array of detokenized texts (same length and order)
   */
  async processArray(texts: string[]): Promise<string[]> {
    const results: string[] = [];

    // SECURITY: Process sequentially to avoid cache thrashing
    for (const text of texts) {
      results.push(await this.process(text));
    }

    return results;
  }

  /**
   * Process streaming chunks (for real-time chat, streaming responses)
   * Buffers and processes complete tokens only
   * 
   * @param chunk - New text chunk received
   * @param buffer - Previous incomplete buffer
   * @returns { processed: fully-processed text, buffer: remaining incomplete }
   */
  async processStream(
    chunk: string,
    buffer: string = ''
  ): Promise<{ processed: string; buffer: string }> {
    const combined = buffer + chunk;

    // Find last complete token boundary (closing bracket or whitespace)
    const lastBracket = combined.lastIndexOf(']');
    const lastSpace = combined.lastIndexOf(' ');
    const lastTokenMatch = Math.max(lastBracket, lastSpace);
    if (lastTokenMatch === -1) {
      // No complete token yet, buffer all
      return { processed: '', buffer: combined };
    }

    // Split at last token boundary
    const toProcess = combined.substring(0, lastTokenMatch + 1);
    const newBuffer = combined.substring(lastTokenMatch + 1);

    const processed = await this.process(toProcess);
    return { processed, buffer: newBuffer };
  }

  /**
   * Detailed detokenization with full reporting
   * SECURITY: Returns no token mappings, only status
   * 
   * @param text - Text to process
   * @returns Result object with text, token counts, status
   */
  async processDetailed(text: string): Promise<DetokenizationResult> {
    if (!text) {
      return {
        text: '',
        tokensFound: [],
        tokensDetokenized: [],
        tokensMissing: [],
      };
    }

    const vault = getVault();
    if (!vault.isReady()) {
      return {
        text,
        tokensFound: this.extractTokens(text),
        tokensDetokenized: [],
        tokensMissing: this.extractTokens(text),
      };
    }

    try {
      const tokensFound = this.extractTokens(text);
      const values = await vault.retrieveBatch(tokensFound);

      const tokensDetokenized: string[] = [];
      const tokensMissing: string[] = [];

      let processed = text;
      for (const token of tokensFound) {
        if (values[token]) {
          tokensDetokenized.push(token);
          processed = processed.split(`[${token}]`).join(values[token]).split(token).join(values[token]);
        } else {
          tokensMissing.push(token);
        }
      }

      return {
        text: processed,
        tokensFound,
        tokensDetokenized,
        tokensMissing,
      };
    } catch (error) {
      return {
        text,
        tokensFound: this.extractTokens(text),
        tokensDetokenized: [],
        tokensMissing: this.extractTokens(text),
      };
    }
  }

  /**
   * Validate token format without retrieving
   * Useful for input validation
   */
  isValidToken(token: string): boolean {
    return this.singleTokenPattern.test(token);
  }
}

/**
 * Global detokenizer singleton instance
 * Access via useDetokenizer() hook - never access directly
 */
let detokenizer: Detokenizer | null = null;

export function getDetokenizer(): Detokenizer {
  if (!detokenizer) {
    detokenizer = new Detokenizer();
  }
  return detokenizer;
}

export type { DetokenizationResult };
