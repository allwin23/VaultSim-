/**
 * TEST SECURITY VAULT PAGE - Inline Styling
 */

import { useState } from 'react';
import { useVault } from '../hooks/useVault';
import { useDetokenizer } from '../hooks/useDetokenizer';
import { getApiClient, generateProcessingId } from '../utils/api';
import type { VaultStats } from '../utils/types';

interface TestState {
  sessionId: string | null;
  challenge: string | null;
  lastError: string | null;
  lastSuccess: string | null;
}

interface TextTestResult {
  original: string;
  sanitized: string;
  detokenized: string;
  tokenCount: number;
}

interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  detokenized?: string;
}

export function TestSecurityVaultPage() {
  const { vault, ready: vaultReady, initialize: initVault, wipe: wipeVault } = useVault();
  const { detokenize } = useDetokenizer();
  const apiClient = getApiClient();

  const [testState, setTestState] = useState<TestState>({
    sessionId: null,
    challenge: null,
    lastError: null,
    lastSuccess: null,
  });

  const [vaultStats, setVaultStats] = useState<VaultStats | null>(null);
  const [textTestResult, setTextTestResult] = useState<TextTestResult | null>(null);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([]);
  const [chatInput, setChatInput] = useState('');
  const [loading, setLoading] = useState(false);

  const handleInitializeSession = async () => {
    setLoading(true);
    try {
      console.log('Starting session creation...');
      const sessionResponse = await apiClient.createSession();
      console.log('Session response received:', sessionResponse);
      
      console.log('Initializing vault with:', {
        sessionId: sessionResponse.session_id,
        challenge: sessionResponse.challenge
      });
      await initVault(sessionResponse.session_id, sessionResponse.challenge);
      console.log('Vault initialized successfully');

      setTestState({
        sessionId: sessionResponse.session_id,
        challenge: sessionResponse.challenge,
        lastSuccess: `Session created: ${sessionResponse.session_id.substring(0, 8)}...`,
        lastError: null,
      });
    } catch (error) {
      console.error('Session creation error:', error);
      const message = error instanceof Error ? error.message : String(error);
      setTestState((prev) => ({
        ...prev,
        lastError: `Session creation failed: ${message}`,
        lastSuccess: null,
      }));
    } finally {
      setLoading(false);
    }
  };

  const handleTextSanitization = async (inputText: string) => {
    if (!testState.sessionId) {
      setTestState((prev) => ({ ...prev, lastError: 'Session not initialized' }));
      return;
    }

    setLoading(true);
    try {
      const processingId = generateProcessingId();
      const response = await apiClient.sanitizeText(testState.sessionId, processingId, inputText);
      const detokenizedText = await detokenize(response.sanitized_text);

      setTextTestResult({
        original: inputText,
        sanitized: response.sanitized_text,
        detokenized: detokenizedText,
        tokenCount: Object.keys(response.tokens).length,
      });

      if (vault) {
        const stats = await vault.getStats();
        setVaultStats(stats);
      }

      setTestState((prev) => ({
        ...prev,
        lastSuccess: `Text sanitized: ${Object.keys(response.tokens).length} tokens created`,
        lastError: null,
      }));
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setTestState((prev) => ({ ...prev, lastError: `Text sanitization failed: ${message}`, lastSuccess: null }));
    } finally {
      setLoading(false);
    }
  };

  const handleSendChatMessage = async () => {
    if (!chatInput.trim() || !testState.sessionId) return;

    setLoading(true);
    try {
      const processingId = generateProcessingId();
      setChatMessages((prev) => [...prev, { role: 'user', content: chatInput }]);

      const response = await apiClient.sanitizeText(testState.sessionId, processingId, chatInput);
      const assistantResponse = `You said: ${response.sanitized_text}. I acknowledge this message.`;
      const detokenizedAssistant = await detokenize(assistantResponse);

      setChatMessages((prev) => [
        ...prev,
        { role: 'assistant', content: assistantResponse, detokenized: detokenizedAssistant },
      ]);

      if (vault) {
        const stats = await vault.getStats();
        setVaultStats(stats);
      }

      setChatInput('');

      setTestState((prev) => ({ ...prev, lastSuccess: `Chat message processed`, lastError: null }));
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setTestState((prev) => ({ ...prev, lastError: `Chat failed: ${message}`, lastSuccess: null }));
    } finally {
      setLoading(false);
    }
  };

  const handleUpdateVaultStats = async () => {
    if (vault) {
      const stats = await vault.getStats();
      setVaultStats(stats);
    }
  };

  const handleWipeVault = async () => {
    if (!window.confirm('Wipe all vault data?')) return;

    setLoading(true);
    try {
      await wipeVault();
      setVaultStats(null);
      setTextTestResult(null);
      setChatMessages([]);
      setTestState((prev) => ({
        ...prev,
        sessionId: null,
        challenge: null,
        lastSuccess: 'Vault wiped',
        lastError: null,
      }));
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setTestState((prev) => ({ ...prev, lastError: `Wipe failed: ${message}` }));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ minHeight: '100vh', background: 'linear-gradient(to bottom right, #0f172a, #1e293b)', padding: '1.5rem' }}>
      <div style={{ maxWidth: '1200px', margin: '0 auto', display: 'grid', gridTemplateColumns: '2fr 1fr', gap: '1.5rem' }}>
        <div>
          <div style={{ marginBottom: '2rem' }}>
            <h1 style={{ fontSize: '2.25rem', fontWeight: 'bold', color: 'white', marginBottom: '0.5rem' }}>
              VaultSim Security Test
            </h1>
            <p style={{ color: '#cbd5e1' }}>AES-256-GCM Encrypted Vault & Detokenization System</p>
            <p style={{ fontSize: '0.875rem', color: '#94a3b8', marginTop: '0.5rem' }}>
              Status: {vaultReady ? '✓ Vault Ready' : '○ Not Initialized'} |
              {testState.sessionId ? ` Session: ${testState.sessionId.substring(0, 8)}...` : ' No Session'}
            </p>
          </div>

          {testState.lastSuccess && (
            <div style={{ marginBottom: '1.5rem', padding: '1rem', background: 'rgba(20, 83, 45, 0.4)', border: '1px solid rgba(34, 197, 94, 0.5)', borderRadius: '0.375rem', color: '#86efac' }}>
              ✓ {testState.lastSuccess}
            </div>
          )}
          {testState.lastError && (
            <div style={{ marginBottom: '1.5rem', padding: '1rem', background: 'rgba(127, 29, 29, 0.4)', border: '1px solid rgba(239, 68, 68, 0.5)', borderRadius: '0.375rem', color: '#fca5a5' }}>
              ✗ {testState.lastError}
            </div>
          )}

          <div style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: '0.5rem', padding: '1.5rem', marginBottom: '1.5rem' }}>
            <h2 style={{ fontSize: '1.25rem', fontWeight: 'bold', color: 'white', marginBottom: '1rem' }}>1. Session Initialization</h2>
            <p style={{ color: '#cbd5e1', fontSize: '0.875rem', marginBottom: '1rem' }}>Start session and derive encryption key</p>
            <button
              onClick={handleInitializeSession}
              disabled={loading || vaultReady}
              style={{
                width: '100%',
                padding: '0.5rem 1rem',
                borderRadius: '0.375rem',
                fontWeight: '600',
                border: 'none',
                cursor: loading || vaultReady ? 'not-allowed' : 'pointer',
                background: vaultReady ? '#475569' : '#2563eb',
                color: vaultReady ? '#94a3b8' : 'white',
                opacity: loading || vaultReady ? 0.5 : 1,
              }}
            >
              {loading ? 'Initializing...' : vaultReady ? 'Session Active' : 'Initialize Session'}
            </button>
          </div>

          <div style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: '0.5rem', padding: '1.5rem', marginBottom: '1.5rem' }}>
            <h2 style={{ fontSize: '1.25rem', fontWeight: 'bold', color: 'white', marginBottom: '1rem' }}>2. Text Sanitization</h2>
            <p style={{ color: '#cbd5e1', fontSize: '0.875rem', marginBottom: '1rem' }}>Sanitize text containing PII</p>
            <textarea
              placeholder="Enter text with sensitive information"
              style={{
                width: '100%',
                height: '6rem',
                padding: '0.75rem',
                background: '#0f172a',
                color: 'white',
                border: '1px solid #334155',
                borderRadius: '0.375rem',
                marginBottom: '0.75rem',
                fontSize: '0.875rem',
                fontFamily: 'monospace',
                boxSizing: 'border-box',
              }}
              defaultValue="My name is John Doe and my email is john@example.com. Call me at (555) 123-4567."
              id="textInput"
            />
            <button
              onClick={() => {
                const textarea = document.getElementById('textInput') as HTMLTextAreaElement;
                handleTextSanitization(textarea.value);
              }}
              disabled={loading || !vaultReady}
              style={{
                width: '100%',
                padding: '0.5rem 1rem',
                borderRadius: '0.375rem',
                fontWeight: '600',
                border: 'none',
                cursor: loading || !vaultReady ? 'not-allowed' : 'pointer',
                background: vaultReady ? '#16a34a' : '#475569',
                color: 'white',
                opacity: loading || !vaultReady ? 0.5 : 1,
              }}
            >
              {loading ? 'Processing...' : 'Sanitize Text'}
            </button>

            {textTestResult && (
              <div style={{ marginTop: '1rem', display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                <div>
                  <label style={{ color: '#94a3b8', fontSize: '0.875rem', marginBottom: '0.25rem' }}>Original</label>
                  <div style={{ padding: '0.75rem', background: '#0f172a', borderRadius: '0.375rem', color: '#cbd5e1', fontSize: '0.875rem', wordBreak: 'break-word' }}>
                    {textTestResult.original}
                  </div>
                </div>
                <div>
                  <label style={{ color: '#94a3b8', fontSize: '0.875rem', marginBottom: '0.25rem' }}>
                    Sanitized ({textTestResult.tokenCount} tokens)
                  </label>
                  <div style={{ padding: '0.75rem', background: '#0f172a', borderRadius: '0.375rem', color: '#cbd5e1', fontSize: '0.875rem', wordBreak: 'break-word' }}>
                    {textTestResult.sanitized}
                  </div>
                </div>
                <div>
                  <label style={{ color: '#94a3b8', fontSize: '0.875rem', marginBottom: '0.25rem' }}>Detokenized</label>
                  <div style={{ padding: '0.75rem', background: 'rgba(20, 83, 45, 0.2)', borderRadius: '0.375rem', color: '#86efac', fontSize: '0.875rem', wordBreak: 'break-word', border: '1px solid #16a34a' }}>
                    {textTestResult.detokenized}
                  </div>
                </div>
              </div>
            )}
          </div>

          <div style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: '0.5rem', padding: '1.5rem' }}>
            <h2 style={{ fontSize: '1.25rem', fontWeight: 'bold', color: 'white', marginBottom: '1rem' }}>3. Chat Simulation</h2>
            <p style={{ color: '#cbd5e1', fontSize: '0.875rem', marginBottom: '1rem' }}>Send messages with PII for tokenization</p>

            <div style={{ background: '#0f172a', borderRadius: '0.375rem', padding: '0.75rem', height: '12rem', overflowY: 'auto', marginBottom: '0.75rem', border: '1px solid #334155' }}>
              {chatMessages.length === 0 ? (
                <div style={{ color: '#64748b', fontSize: '0.875rem' }}>No messages yet...</div>
              ) : (
                chatMessages.map((msg, idx) => (
                  <div key={idx} style={{ marginBottom: '0.5rem' }}>
                    <div style={{ fontSize: '0.75rem', fontWeight: '600', color: '#94a3b8', marginBottom: '0.25rem' }}>
                      {msg.role === 'user' ? 'YOU' : 'ASSISTANT'}
                    </div>
                    {msg.role === 'user' ? (
                      <div style={{ padding: '0.5rem', background: 'rgba(37, 99, 235, 0.2)', borderRadius: '0.25rem', color: '#93c5fd', fontSize: '0.875rem' }}>
                        {msg.content}
                      </div>
                    ) : (
                      <div>
                        <div style={{ padding: '0.5rem', background: 'rgba(51, 65, 85, 0.4)', borderRadius: '0.25rem', color: '#cbd5e1', fontSize: '0.875rem', marginBottom: '0.25rem' }}>
                          Tokenized: {msg.content.substring(0, 50)}...
                        </div>
                        {msg.detokenized && (
                          <div style={{ padding: '0.5rem', background: 'rgba(20, 83, 45, 0.2)', borderRadius: '0.25rem', color: '#86efac', fontSize: '0.875rem' }}>
                            Detokenized: {msg.detokenized.substring(0, 50)}...
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>

            <div style={{ display: 'flex', gap: '0.5rem' }}>
              <input
                type="text"
                placeholder="Type a message with PII..."
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                onKeyPress={(e) => e.key === 'Enter' && handleSendChatMessage()}
                disabled={!vaultReady}
                style={{
                  flex: 1,
                  padding: '0.5rem',
                  background: '#0f172a',
                  color: 'white',
                  border: '1px solid #334155',
                  borderRadius: '0.375rem',
                  fontSize: '0.875rem',
                  opacity: vaultReady ? 1 : 0.5,
                  boxSizing: 'border-box',
                }}
              />
              <button
                onClick={handleSendChatMessage}
                disabled={loading || !vaultReady || !chatInput.trim()}
                style={{
                  padding: '0.5rem 1rem',
                  borderRadius: '0.375rem',
                  fontWeight: '600',
                  border: 'none',
                  cursor: loading || !vaultReady || !chatInput.trim() ? 'not-allowed' : 'pointer',
                  background: vaultReady ? '#2563eb' : '#475569',
                  color: 'white',
                  opacity: loading || !vaultReady || !chatInput.trim() ? 0.5 : 1,
                }}
              >
                Send
              </button>
            </div>
          </div>
        </div>

        <div style={{ position: 'sticky', top: '1.5rem' }}>
          <div style={{ background: '#1e293b', border: '1px solid #334155', borderRadius: '0.5rem', padding: '1.5rem' }}>
            <h2 style={{ fontSize: '1.25rem', fontWeight: 'bold', color: 'white', marginBottom: '1rem' }}>Vault Debug Panel</h2>
            <p style={{ color: '#cbd5e1', fontSize: '0.75rem', marginBottom: '1rem' }}>⚠️ No values exposed</p>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              <div>
                <label style={{ color: '#94a3b8', fontSize: '0.75rem', fontWeight: '600' }}>Vault Status</label>
                <div style={{ ...{ fontSize: '0.875rem', marginTop: '0.25rem' }, color: vaultReady ? '#4ade80' : '#facc15', fontWeight: 'bold' }}>
                  {vaultReady ? '✓ Ready' : '○ Not Ready'}
                </div>
              </div>

              {vaultStats && (
                <>
                  <div>
                    <label style={{ color: '#94a3b8', fontSize: '0.75rem', fontWeight: '600' }}>Token Count</label>
                    <div style={{ fontSize: '1.125rem', color: '#22d3ee', fontWeight: 'bold', marginTop: '0.25rem' }}>
                      {vaultStats.tokenCount}
                    </div>
                  </div>

                  <div>
                    <label style={{ color: '#94a3b8', fontSize: '0.75rem', fontWeight: '600' }}>Cache Size</label>
                    <div style={{ fontSize: '0.875rem', color: '#cbd5e1', marginTop: '0.25rem' }}>{vaultStats.cacheSize} values</div>
                  </div>
                </>
              )}

              <button
                onClick={handleUpdateVaultStats}
                disabled={!vaultReady || loading}
                style={{
                  padding: '0.5rem 1rem',
                  borderRadius: '0.375rem',
                  fontWeight: '600',
                  fontSize: '0.75rem',
                  border: 'none',
                  cursor: !vaultReady || loading ? 'not-allowed' : 'pointer',
                  background: '#334155',
                  color: '#cbd5e1',
                  opacity: !vaultReady || loading ? 0.5 : 1,
                  marginTop: '0.5rem',
                }}
              >
                {loading ? 'Updating...' : 'Update Stats'}
              </button>

              <button
                onClick={handleWipeVault}
                disabled={!vaultReady || loading}
                style={{
                  padding: '0.5rem 1rem',
                  borderRadius: '0.375rem',
                  fontWeight: '600',
                  fontSize: '0.75rem',
                  border: 'none',
                  cursor: !vaultReady || loading ? 'not-allowed' : 'pointer',
                  background: '#7f1d1d',
                  color: '#fca5a5',
                  opacity: !vaultReady || loading ? 0.5 : 1,
                }}
              >
                {loading ? 'Wiping...' : 'Wipe Vault'}
              </button>

              <div style={{ padding: '0.75rem', background: '#0f172a', borderRadius: '0.375rem', color: '#94a3b8', fontSize: '0.75rem', marginTop: '0.75rem', border: '1px solid #334155' }}>
                <div style={{ fontWeight: '600', marginBottom: '0.5rem' }}>Encryption Details:</div>
                <ul style={{ listStyle: 'disc', paddingLeft: '1rem', lineHeight: '1.5' }}>
                  <li>AES-256-GCM</li>
                  <li>PBKDF2 SHA-256</li>
                  <li>100k+ iterations</li>
                  <li>IndexedDB encrypted</li>
                  <li>Memory-only cache</li>
                </ul>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
