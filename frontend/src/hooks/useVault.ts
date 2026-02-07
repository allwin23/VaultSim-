/**
 * useVault Hook
 * 
 * React hook for vault lifecycle management and access
 * 
 * Usage:
 * const { vault, ready, error, initialize, wipe } = useVault();
 * 
 * Provides:
 * - Vault initialization with session credentials
 * - Ready state management
 * - Error handling
 * - Session lifecycle control
 * - Cleanup on component unmount
 */

import { useEffect, useState, useRef } from 'react';
import { Vault, getVault } from '../utils/Vault';

interface UseVaultResult {
  vault: Vault | null;
  ready: boolean;
  error: Error | null;
  initialize: (sessionId: string, challenge: string) => Promise<void>;
  wipe: () => Promise<void>;
  getStats: () => Promise<any>;
}

export function useVault(): UseVaultResult {
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const vaultRef = useRef<Vault | null>(null);

  // Initialize vault on mount or when requested
  const initialize = async (sessionId: string, challenge: string) => {
    try {
      setError(null);

      // Get or create vault instance
      let vault = vaultRef.current;
      if (!vault) {
        vault = getVault();
        vaultRef.current = vault;
      }

      // Initialize vault with session credentials
      await vault.initialize(sessionId, challenge);
      setReady(true);
    } catch (err) {
      const error = err instanceof Error ? err : new Error(String(err));
      setError(error);
      setReady(false);
      throw error;
    }
  };

  // Wipe vault on demand
  const wipe = async () => {
    try {
      setError(null);

      if (vaultRef.current) {
        await vaultRef.current.wipe();
      }

      setReady(false);
    } catch (err) {
      const error = err instanceof Error ? err : new Error(String(err));
      setError(error);
      throw error;
    }
  };

  // Get vault statistics
  const getStats = async () => {
    if (!vaultRef.current) {
      throw new Error('Vault not initialized');
    }
    return await vaultRef.current.getStats();
  };

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      // Do not wipe on unmount - session persists across navigation
      // Only wipe on explicit logout/termination
    };
  }, []);

  return {
    vault: vaultRef.current,
    ready,
    error,
    initialize,
    wipe,
    getStats,
  };
}
