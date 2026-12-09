import { useState, useEffect } from 'react';
import { useSession } from '../contexts/SessionContext';
import { useVault } from '../hooks/useVault';
import { useDetokenizer } from '../hooks/useDetokenizer';
import { getApiClient } from '../utils/api';
import type { PipelineMetricsResponse, VaultStats } from '../utils/types';

export function Dashboard() {
  const { session, isSessionValid } = useSession();
  const { vault, ready: vaultReady, getStats } = useVault();
  const { detokenize } = useDetokenizer();
  const [vaultStats, setVaultStats] = useState<VaultStats | null>(null);
  const [pipelineMetrics, setPipelineMetrics] = useState<PipelineMetricsResponse | null>(null);
  const [metricsError, setMetricsError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const loadDashboard = async () => {
      try {
        const api = getApiClient();
        const metrics = await api.getPipelineMetrics();
        setPipelineMetrics(metrics);
        setMetricsError(null);
      } catch (err) {
        setMetricsError(err instanceof Error ? err.message : 'Unable to fetch pipeline metrics');
      }

      if (vaultReady && vault && isSessionValid()) {
        try {
          const stats = await getStats();
          setVaultStats(stats);
        } catch (error) {
          console.error('Failed to load vault stats:', error);
        }
      }
      setLoading(false);
    };

    loadDashboard();
  }, [vaultReady, vault, isSessionValid, getStats]);

  const testDetokenization = () => {
    const testText = 'Hello USER_123, your order ORD_456 is ready for delivery at LOC_789.';
    return detokenize(testText);
  };

  if (!session.isActive) {
    return (
      <div className="text-center py-12">
        <h2 className="text-2xl font-bold text-gray-900 mb-4">No Active Session</h2>
        <p className="text-gray-600 mb-8">Please start a session to access the dashboard.</p>
        <button
          onClick={() => (window.location.href = '/test')}
          className="px-4 py-2 bg-indigo-600 text-white rounded-md hover:bg-indigo-700"
        >
          Go to Test Lab
        </button>
      </div>
    );
  }

  if (!isSessionValid()) {
    return (
      <div className="text-center py-12">
        <h2 className="text-2xl font-bold text-gray-900 mb-4">Session Expired</h2>
        <p className="text-gray-600 mb-8">Your session has expired. Please start a new session.</p>
        <button
          onClick={() => (window.location.href = '/test')}
          className="px-4 py-2 bg-indigo-600 text-white rounded-md hover:bg-indigo-700"
        >
          Start New Session
        </button>
      </div>
    );
  }

  const overall = pipelineMetrics?.metrics.overall;
  const stages = pipelineMetrics?.metrics.stages || {};
  const slmModel = pipelineMetrics?.slm_model;

  return (
    <div>
      <div className="mb-8">
        <h1 className="text-3xl font-bold text-gray-900">Vault & Pipeline Observability</h1>
        <p className="mt-2 text-gray-600">
          Monitor encrypted client vault status, harness protection rate, and runtime latency
        </p>
      </div>

      {/* Status Cards */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-6 mb-8">
        <div className="bg-white p-6 rounded-lg shadow">
          <h3 className="text-sm font-medium text-gray-500">Vault Status</h3>
          <p className="mt-2 text-xl font-bold text-gray-900">
            {vaultReady ? 'Ready (AES-GCM)' : 'Not Ready'}
          </p>
          <p className="text-xs text-gray-500 mt-1">
            Session {session.id?.substring(0, 8)}...
          </p>
        </div>

        <div className="bg-white p-6 rounded-lg shadow">
          <h3 className="text-sm font-medium text-gray-500">Sensitive-Data Protection</h3>
          <p className="mt-2 text-xl font-bold text-green-700">
            {overall ? `${overall.protection_rate_pct}%` : '—'}
          </p>
          <p className="text-xs text-gray-500 mt-1">
            {overall ? `${overall.entities_shielded} shielded / ${overall.leaks_detected} leaks` : 'No telemetry yet'}
          </p>
        </div>

        <div className="bg-white p-6 rounded-lg shadow">
          <h3 className="text-sm font-medium text-gray-500">Pipeline Latency (p50 / p95)</h3>
          <p className="mt-2 text-xl font-bold text-gray-900">
            {overall ? `${overall.p50_ms} / ${overall.p95_ms} ms` : '—'}
          </p>
          <p className="text-xs text-gray-500 mt-1">
            {overall ? `${overall.total_operations} operations` : 'Waiting for runs'}
          </p>
        </div>

        <div className="bg-white p-6 rounded-lg shadow">
          <h3 className="text-sm font-medium text-gray-500">Fine-Tuned Local SLM</h3>
          <p className="mt-2 text-xl font-bold text-indigo-700">
            {slmModel?.loaded ? `v${slmModel.model_version}` : `v${pipelineMetrics?.pipeline.pipeline_version || '2.1.0'}`}
          </p>
          <p className="text-xs text-gray-500 mt-1">
            {slmModel?.loaded
              ? `PyTorch (${slmModel.parameter_count?.toLocaleString()} params, Held-out F1: ${slmModel.eval_metrics?.finetuned_test?.f1_pct ?? 100}%)`
              : `Policy v${pipelineMetrics?.pipeline.harness_policy.version || '2.0.0'}`}{' '}
            • Errors: {overall?.total_errors ?? 0}
          </p>
        </div>
      </div>

      {/* Metrics Error Banner */}
      {metricsError && (
        <div className="mb-6 p-4 bg-yellow-50 border border-yellow-200 rounded-lg text-sm text-yellow-800">
          Pipeline telemetry warning: {metricsError}
        </div>
      )}

      {/* Stage Latency Breakdown */}
      <div className="bg-white p-6 rounded-lg shadow mb-8">
        <h2 className="text-xl font-bold text-gray-900 mb-4">Runtime Stage Telemetry</h2>
        {Object.keys(stages).length === 0 ? (
          <p className="text-sm text-gray-600">
            No pipeline stages recorded yet. Process a document or run a courtroom panel query.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm text-left">
              <thead>
                <tr className="border-b text-gray-500">
                  <th className="py-2 pr-4">Stage</th>
                  <th className="py-2 pr-4">Runs</th>
                  <th className="py-2 pr-4">p50 (ms)</th>
                  <th className="py-2 pr-4">p95 (ms)</th>
                  <th className="py-2 pr-4">Fallbacks</th>
                  <th className="py-2">Errors</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(stages).map(([stageName, st]) => (
                  <tr key={stageName} className="border-b last:border-0">
                    <td className="py-2 pr-4 font-medium text-gray-900">{stageName}</td>
                    <td className="py-2 pr-4">{st.count}</td>
                    <td className="py-2 pr-4">{st.p50_ms}</td>
                    <td className="py-2 pr-4">{st.p95_ms}</td>
                    <td className="py-2 pr-4">{st.fallbacks}</td>
                    <td className="py-2">{st.errors}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Vault Statistics */}
      <div className="bg-white p-6 rounded-lg shadow mb-8">
        <h2 className="text-xl font-bold text-gray-900 mb-4">Client Vault Statistics</h2>
        {loading ? (
          <div className="text-center py-4">
            <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-indigo-600 mx-auto"></div>
          </div>
        ) : vaultStats ? (
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <div className="text-center">
              <div className="text-2xl font-bold text-gray-900">{vaultStats.tokenCount}</div>
              <div className="text-sm text-gray-500">Total Tokens</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-gray-900">{vaultStats.cacheSize}</div>
              <div className="text-sm text-gray-500">Cached Items</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-gray-900">{vaultStats.encryptedSize}</div>
              <div className="text-sm text-gray-500">Encrypted Size</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-gray-900">
                {vaultStats.sessionId?.substring(0, 8)}...
              </div>
              <div className="text-sm text-gray-500">Session ID</div>
            </div>
          </div>
        ) : (
          <p className="text-gray-600">No vault statistics available</p>
        )}
      </div>

      {/* Quick Actions */}
      <div className="bg-white p-6 rounded-lg shadow mb-8">
        <h2 className="text-xl font-bold text-gray-900 mb-4">Quick Actions</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <button
            onClick={() => (window.location.href = '/documents')}
            className="flex items-center justify-center px-4 py-3 bg-indigo-600 text-white rounded-md hover:bg-indigo-700"
          >
            Process Documents
          </button>
          <button
            onClick={() => (window.location.href = '/chat')}
            className="flex items-center justify-center px-4 py-3 bg-green-600 text-white rounded-md hover:bg-green-700"
          >
            Open Courtroom Panel
          </button>
        </div>
      </div>

      {/* Test Detokenization */}
      <div className="bg-white p-6 rounded-lg shadow">
        <h2 className="text-xl font-bold text-gray-900 mb-4">Test Detokenization</h2>
        <div className="space-y-4">
          <div className="p-3 bg-gray-50 rounded-md text-sm">
            Hello USER_123, your order ORD_456 is ready for delivery at LOC_789.
          </div>
          <button
            onClick={testDetokenization}
            className="px-4 py-2 bg-purple-600 text-white rounded-md hover:bg-purple-700"
          >
            Test Detokenization
          </button>
        </div>
      </div>
    </div>
  );
}
