/**
 * useDetokenizer Hook
 * 
 * React hook for using the universal detokenizer in any component
 * 
 * Usage:
 * const { detokenize, detokenizeArray, hasTokens, loading, error } = useDetokenizer();
 * const result = await detokenize(tokenizedText);
 * 
 * Provides:
 * - Async detokenization with loading state
 * - Error handling
 * - Token detection without processing
 * - Array processing for batch operations
 * 
 * SECURITY: Never exposes vault or token mappings
 */

import { useState } from 'react';
import { getDetokenizer, DetokenizationResult } from '../utils/detokenizer';
import { getVault } from '../utils/Vault';

interface UseDetokenizerResult {
  detokenize: (text: string) => Promise<string>;
  detokenizeArray: (texts: string[]) => Promise<string[]>;
  processDetailed: (text: string) => Promise<DetokenizationResult>;
  hasTokens: (text: string) => boolean;
  extractTokens: (text: string) => string[];
  loading: boolean;
  error: Error | null;
}

export function useDetokenizer(): UseDetokenizerResult {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  const detokenizer = getDetokenizer();
  const vault = getVault();

  const detokenize = async (text: string): Promise<string> => {
    try {
      setLoading(true);
      setError(null);

      if (!vault.isReady()) {
        // SECURITY: Return text with tokens if vault not ready
        // This is safe fallback state
        console.warn('[useDetokenizer] Vault not ready for detokenization');
        return text;
      }

      const result = await detokenizer.process(text);
      return result;
    } catch (err) {
      const error = err instanceof Error ? err : new Error(String(err));
      setError(error);
      // SECURITY: Return original text on error (never throw/expose tokens)
      return text;
    } finally {
      setLoading(false);
    }
  };

  const detokenizeArray = async (texts: string[]): Promise<string[]> => {
    try {
      setLoading(true);
      setError(null);

      if (!vault.isReady()) {
        console.warn('[useDetokenizer] Vault not ready for detokenization');
        return texts;
      }

      const results = await detokenizer.processArray(texts);
      return results;
    } catch (err) {
      const error = err instanceof Error ? err : new Error(String(err));
      setError(error);
      return texts;
    } finally {
      setLoading(false);
    }
  };

  const processDetailed = async (text: string): Promise<DetokenizationResult> => {
    try {
      setLoading(true);
      setError(null);

      const result = await detokenizer.processDetailed(text);
      return result;
    } catch (err) {
      const error = err instanceof Error ? err : new Error(String(err));
      setError(error);
      // Return original text with all tokens marked as missing
      return {
        text,
        tokensFound: detokenizer.extractTokens(text),
        tokensDetokenized: [],
        tokensMissing: detokenizer.extractTokens(text),
      };
    } finally {
      setLoading(false);
    }
  };

  const hasTokens = (text: string): boolean => {
    return detokenizer.hasTokens(text);
  };

  const extractTokens = (text: string): string[] => {
    return detokenizer.extractTokens(text);
  };

  return {
    detokenize,
    detokenizeArray,
    processDetailed,
    hasTokens,
    extractTokens,
    loading,
    error,
  };
}
