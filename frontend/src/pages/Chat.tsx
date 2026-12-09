import { useState, useRef, useEffect } from 'react';
import { useSession } from '../contexts/SessionContext';
import { useVault } from '../hooks/useVault';
import { useDetokenizer } from '../hooks/useDetokenizer';
import type {
  AgentTraceEntry,
  ClassificationSummary,
  HarnessProtectionStatus,
} from '../utils/types';

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  detokenized?: string;
  timestamp: Date;
  tokensStored?: string[];
  agentTrace?: AgentTraceEntry[];
  protection?: HarnessProtectionStatus;
  documents?: Array<{
    file_id: string;
    filename: string;
    source_format: string;
    detected_style: string;
    classification: ClassificationSummary;
    token_count: number;
  }>;
  latencyMs?: number;
  usedFallback?: boolean;
  engine?: string;
  externalApiUsed?: boolean;
  blockedAttempts?: number;
  toolAuditCount?: number;
  writtenArtifact?: string | null;
}

export function Chat() {
  const { session, isSessionValid } = useSession();
  const { vault, ready: vaultReady } = useVault();
  const { detokenize } = useDetokenizer();
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const [mode, setMode] = useState<'courtroom' | 'computer'>('computer');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [caseDocument, setCaseDocument] = useState('');
  const [workspaceSubdir, setWorkspaceSubdir] = useState('.');
  const [shellCommand, setShellCommand] = useState('ls -la');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  if (!session.isActive || !isSessionValid()) {
    return (
      <div className="text-center py-12">
        <h2 className="text-2xl font-bold text-gray-900 mb-4">Authentication Required</h2>
        <p className="text-gray-600 mb-8">Please start a session to access the encrypted agent.</p>
        <button
          onClick={() => (window.location.href = '/test')}
          className="px-4 py-2 bg-indigo-600 text-white rounded-md hover:bg-indigo-700"
        >
          Start Session
        </button>
      </div>
    );
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!input.trim() || loading || !vaultReady || !vault) {
      return;
    }

    const userMessage: ChatMessage = {
      id: `msg_${Date.now()}_user`,
      role: 'user',
      content: input.trim(),
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMessage]);
    setInput('');
    setLoading(true);
    setError(null);

    try {
      const endpoint = mode === 'computer' ? '/api/computer/execute' : '/api/chat';
      const bodyPayload =
        mode === 'computer'
          ? {
              task: userMessage.content,
              workspace_subdir: workspaceSubdir.trim() || '.',
              shell_command: shellCommand.trim() || null,
              write_report: false,
            }
          : {
              message: userMessage.content,
              conversation_history: messages.map((msg) => ({
                role: msg.role,
                content: msg.content,
              })),
              documents: caseDocument.trim()
                ? [{ filename: 'submitted_filing.txt', text: caseDocument.trim() }]
                : [],
            };

      const response = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Session-ID': session.id!,
          'X-Processing-ID': `agent_${Date.now()}`,
        },
        body: JSON.stringify(bodyPayload),
      });

      if (!response.ok) {
        throw new Error(`Agent execution failed (${response.status}): ${response.statusText}`);
      }

      const data = await response.json();

      const tokensStored: string[] = [];
      if (data.tokens && Object.keys(data.tokens).length > 0) {
        await vault.storeFromTokenMap(data.tokens);
        tokensStored.push(...Object.keys(data.tokens));
      }

      const tokenizedOutput: string =
        data.sanitized_response || data.verdict || data.response || 'No response received';
      const detokenizedText = await detokenize(tokenizedOutput);

      const assistantMessage: ChatMessage = {
        id: `msg_${Date.now()}_assistant`,
        role: 'assistant',
        content: tokenizedOutput,
        detokenized: detokenizedText,
        timestamp: new Date(),
        tokensStored,
        agentTrace: data.agent_trace,
        protection: data.protection,
        documents: data.documents,
        latencyMs: data.latency_ms,
        usedFallback: data.used_fallback,
        engine: data.engine,
        externalApiUsed: data.external_api_used,
        blockedAttempts: Array.isArray(data.blocked_access_attempts)
          ? data.blocked_access_attempts.length
          : undefined,
        toolAuditCount: Array.isArray(data.tool_audit_log) ? data.tool_audit_log.length : undefined,
        writtenArtifact: data.written_artifact,
      };

      setMessages((prev) => [...prev, assistantMessage]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Agent execution failed');
    } finally {
      setLoading(false);
    }
  };

  const clearChat = () => {
    setMessages([]);
    setError(null);
  };

  const formatTime = (date: Date) => {
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  };

  return (
    <div className="h-[calc(100vh-10rem)] flex flex-col">
      {/* Header */}
      <div className="bg-white border-b border-gray-200 px-6 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold text-gray-900">
              Encrypted Computer & Courtroom Agent
            </h1>
            <p className="text-sm text-gray-600">
              Zero-API local execution powered by LangChain + LangGraph and fine-tuned PyTorch SLM
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setMode('computer')}
              className={`px-3 py-1.5 text-xs font-semibold rounded-md border ${
                mode === 'computer'
                  ? 'bg-indigo-600 text-white border-indigo-600'
                  : 'bg-white text-gray-700 border-gray-300'
              }`}
            >
              Computer Agent
            </button>
            <button
              type="button"
              onClick={() => setMode('courtroom')}
              className={`px-3 py-1.5 text-xs font-semibold rounded-md border ${
                mode === 'courtroom'
                  ? 'bg-indigo-600 text-white border-indigo-600'
                  : 'bg-white text-gray-700 border-gray-300'
              }`}
            >
              Courtroom Panel
            </button>
            <button
              onClick={clearChat}
              className="px-3 py-1.5 text-xs font-medium text-gray-700 bg-white border border-gray-300 rounded-md hover:bg-gray-50"
            >
              Clear
            </button>
          </div>
        </div>

        {mode === 'computer' ? (
          <div className="mt-3 grid grid-cols-1 md:grid-cols-2 gap-3">
            <input
              type="text"
              value={workspaceSubdir}
              onChange={(e) => setWorkspaceSubdir(e.target.value)}
              placeholder="Workspace subdir (e.g. . or evals/datasets)"
              className="px-3 py-1.5 text-xs border border-gray-300 rounded-md"
              disabled={loading}
            />
            <input
              type="text"
              value={shellCommand}
              onChange={(e) => setShellCommand(e.target.value)}
              placeholder="Allowlisted inspection command (e.g. ls -la)"
              className="px-3 py-1.5 text-xs border border-gray-300 rounded-md"
              disabled={loading}
            />
          </div>
        ) : (
          <div className="mt-3">
            <textarea
              value={caseDocument}
              onChange={(e) => setCaseDocument(e.target.value)}
              rows={2}
              placeholder="Optional: Paste a legal filing, contract, or motion for the encrypted harness..."
              className="w-full px-3 py-2 text-xs border border-gray-300 rounded-md focus:outline-none focus:ring-1 focus:ring-indigo-500"
              disabled={loading}
            />
          </div>
        )}
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto px-6 py-4 space-y-4">
        {messages.length === 0 ? (
          <div className="text-center py-8">
            <h3 className="text-lg font-medium text-gray-900 mb-2">
              {mode === 'computer'
                ? 'Encrypted Entire-Computer Agent Ready'
                : 'Courtroom Reasoning Panel Ready'}
            </h3>
            <p className="text-gray-600 text-sm max-w-xl mx-auto">
              All filesystem reads, grep hits, shell outputs, and multi-agent deliberations pass
              through the fine-tuned PyTorch encryption boundary with zero external API calls.
            </p>
          </div>
        ) : (
          messages.map((message) => (
            <div
              key={message.id}
              className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}
            >
              <div
                className={`max-w-3xl px-4 py-3 rounded-lg ${
                  message.role === 'user'
                    ? 'bg-indigo-600 text-white'
                    : 'bg-gray-100 text-gray-900'
                }`}
              >
                <div className="flex flex-wrap items-center gap-2 mb-2">
                  <span className="text-sm font-medium">
                    {message.role === 'user' ? 'You' : 'Encrypted Agent Panel'}
                  </span>
                  <span className="text-xs opacity-70">{formatTime(message.timestamp)}</span>
                  {message.externalApiUsed === false && (
                    <span className="text-xs px-2 py-0.5 rounded bg-indigo-100 text-indigo-800 font-medium">
                      Local Zero-API
                    </span>
                  )}
                  {message.latencyMs !== undefined && (
                    <span className="text-xs px-2 py-0.5 rounded bg-white text-gray-700 border">
                      {message.latencyMs} ms
                    </span>
                  )}
                  {message.protection && (
                    <span
                      className={`text-xs px-2 py-0.5 rounded font-medium ${
                        message.protection.protected
                          ? 'bg-green-100 text-green-800'
                          : 'bg-red-100 text-red-800'
                      }`}
                    >
                      {message.protection.protected
                        ? `Shielded ${message.protection.protection_rate_pct}% (${message.protection.entities_shielded} entities)`
                        : `Leak Alert (${message.protection.leaks_detected})`}
                    </span>
                  )}
                  {message.toolAuditCount !== undefined && (
                    <span className="text-xs px-2 py-0.5 rounded bg-gray-200 text-gray-800">
                      {message.toolAuditCount} tools audited
                    </span>
                  )}
                  {message.blockedAttempts !== undefined && message.blockedAttempts > 0 && (
                    <span className="text-xs px-2 py-0.5 rounded bg-yellow-100 text-yellow-800">
                      {message.blockedAttempts} restricted paths blocked
                    </span>
                  )}
                </div>

                <div className="text-sm whitespace-pre-wrap">{message.content}</div>

                {message.documents && message.documents.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {message.documents.map((doc) => (
                      <span
                        key={doc.file_id}
                        className="text-xs px-2 py-1 rounded bg-indigo-50 text-indigo-800 border border-indigo-200"
                      >
                        {doc.filename}: {doc.classification.label} ({doc.classification.sensitivity_tier})
                      </span>
                    ))}
                  </div>
                )}

                {message.agentTrace && message.agentTrace.length > 0 && (
                  <details className="mt-3 text-xs">
                    <summary className="cursor-pointer font-semibold text-gray-700 hover:text-gray-900">
                      View Multi-Agent Trace ({message.agentTrace.length} agents)
                    </summary>
                    <div className="mt-2 space-y-2">
                      {message.agentTrace.map((step) => (
                        <div key={step.agent} className="p-2.5 bg-white rounded border border-gray-200">
                          <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
                            <span className="font-semibold text-gray-900">
                              {step.role} (v{step.version})
                            </span>
                            <div className="flex items-center gap-2">
                              <span className="text-gray-500">{step.latency_ms} ms</span>
                              <span
                                className={`px-1.5 py-0.5 rounded ${
                                  step.leak_check.protected
                                    ? 'bg-green-100 text-green-800'
                                    : 'bg-red-100 text-red-800'
                                }`}
                              >
                                {step.leak_check.protected ? '0 leaks' : 'blocked'}
                              </span>
                            </div>
                          </div>
                          <div className="text-[11px] text-gray-500 mb-1">
                            Tools: {step.tools_used.join(', ')}
                          </div>
                          <p className="text-gray-800 whitespace-pre-wrap">{step.output}</p>
                        </div>
                      ))}
                    </div>
                  </details>
                )}

                {message.role === 'assistant' && message.detokenized && (
                  <details className="mt-2 text-xs">
                    <summary className="cursor-pointer font-medium text-indigo-600 hover:text-indigo-800">
                      Rehydrate locally from client Vault
                    </summary>
                    <div className="mt-2 p-2.5 bg-white rounded border border-indigo-200 whitespace-pre-wrap">
                      {message.detokenized}
                    </div>
                  </details>
                )}

                {message.tokensStored && message.tokensStored.length > 0 && (
                  <div className="mt-2 text-xs">
                    <span className="inline-flex items-center px-2 py-0.5 rounded-full bg-green-100 text-green-800">
                      {message.tokensStored.length} tokens secured in Vault
                    </span>
                  </div>
                )}
              </div>
            </div>
          ))
        )}

        {error && (
          <div className="bg-red-50 border border-red-200 rounded-lg p-4 mx-auto max-w-2xl">
            <p className="text-red-700 text-sm">{error}</p>
          </div>
        )}

        {loading && (
          <div className="flex justify-start">
            <div className="bg-gray-100 text-gray-900 max-w-2xl px-4 py-3 rounded-lg">
              <div className="flex items-center">
                <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-gray-600 mr-2"></div>
                <span className="text-sm">Encrypted computer & courtroom agents running locally...</span>
              </div>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Input Area */}
      <div className="bg-white border-t border-gray-200 px-6 py-4">
        <form onSubmit={handleSubmit} className="flex space-x-4">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={
              mode === 'computer'
                ? 'Give the encrypted computer agent a workspace inspection/analysis task...'
                : 'Ask the courtroom panel a legal question...'
            }
            className="flex-1 px-4 py-2 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-transparent"
            disabled={loading || !vaultReady}
          />
          <button
            type="submit"
            disabled={!input.trim() || loading || !vaultReady}
            className="px-6 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:bg-gray-400 disabled:cursor-not-allowed"
          >
            Execute
          </button>
        </form>

        <div className="flex items-center justify-between mt-2 text-xs text-gray-500">
          <span>Vault Status: {vaultReady ? 'Ready (AES-256-GCM)' : 'Not Ready'}</span>
          <span>Mode: {mode === 'computer' ? 'Entire Computer Harness' : 'Courtroom Panel'}</span>
        </div>
      </div>
    </div>
  );
}
