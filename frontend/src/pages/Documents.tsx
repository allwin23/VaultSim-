import { useState, useRef } from 'react';
import { useSession } from '../contexts/SessionContext';
import { useVault } from '../hooks/useVault';
import { generateProcessingId } from '../utils/api';
import type {
  ClassificationSummary,
  LeakScanSummary,
  ParsedDocumentMetadata,
} from '../utils/types';

interface DocumentResultState {
  filename: string;
  size: number;
  type: string;
  processingId: string;
  tokens?: Record<string, string>;
  sanitized_text?: string;
  sanitizedPdf?: Blob;
  pages?: number;
  processing_time_sec?: number;
  gemini_calls?: number;
  parsed?: ParsedDocumentMetadata;
  classification?: ClassificationSummary;
  leak_scan?: LeakScanSummary;
  pipeline_version?: string;
}

function safeJsonHeader<T>(raw: string | null): T | undefined {
  if (!raw) return undefined;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return undefined;
  }
}

export function Documents() {
  const { session, isSessionValid } = useSession();
  const { vault, ready: vaultReady } = useVault();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [processing, setProcessing] = useState(false);
  const [result, setResult] = useState<DocumentResultState | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (!session.isActive || !isSessionValid()) {
    return (
      <div className="text-center py-12">
        <h2 className="text-2xl font-bold text-gray-900 mb-4">Authentication Required</h2>
        <p className="text-gray-600 mb-8">Please start a session to access document processing.</p>
        <button
          onClick={() => (window.location.href = '/test')}
          className="px-4 py-2 bg-indigo-600 text-white rounded-md hover:bg-indigo-700"
        >
          Start Session
        </button>
      </div>
    );
  }

  const handleFileSelect = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    const lower = file.name.toLowerCase();
    const validExt =
      lower.endsWith('.pdf') ||
      lower.endsWith('.txt') ||
      lower.endsWith('.md') ||
      lower.endsWith('.json') ||
      file.type.includes('pdf') ||
      file.type.includes('text') ||
      file.type.includes('json');

    if (!validExt) {
      setError('Supported formats: PDF, TXT, Markdown (.md), and JSON');
      return;
    }

    if (file.size > 10 * 1024 * 1024) {
      setError('File size must be less than 10MB');
      return;
    }

    setSelectedFile(file);
    setError(null);
    setResult(null);
  };

  const handleUpload = async () => {
    if (!selectedFile || !vaultReady || !vault) {
      return;
    }

    setProcessing(true);
    setError(null);
    setResult(null);

    try {
      const formData = new FormData();
      formData.append('file', selectedFile);

      const processingId = generateProcessingId();
      const response = await fetch('/api/sanitize/pdf', {
        method: 'POST',
        body: formData,
        headers: {
          'X-Session-ID': session.id!,
          'X-Processing-ID': processingId,
        },
      });

      if (!response.ok) {
        throw new Error(`Upload failed (${response.status}): ${response.statusText}`);
      }

      const contentType = response.headers.get('content-type') || '';

      if (contentType.includes('application/json')) {
        const jsonData = await response.json();
        if (jsonData.tokens && Object.keys(jsonData.tokens).length > 0) {
          await vault.storeFromTokenMap(jsonData.tokens);
        }

        setResult({
          filename: selectedFile.name,
          size: selectedFile.size,
          type: selectedFile.type || 'text/plain',
          processingId,
          ...jsonData,
        });
      } else if (contentType.includes('application/pdf')) {
        const blob = await response.blob();
        const tokenMap = safeJsonHeader<Record<string, string>>(response.headers.get('X-Tokens')) || {};
        if (Object.keys(tokenMap).length > 0) {
          await vault.storeFromTokenMap(tokenMap);
        }

        const pagesHeader = response.headers.get('X-Pages');
        const timeHeader = response.headers.get('X-Processing-Time');
        const geminiCallsHeader = response.headers.get('X-Gemini-Calls');

        setResult({
          filename: selectedFile.name,
          size: selectedFile.size,
          type: selectedFile.type || 'application/pdf',
          processingId,
          tokens: tokenMap,
          sanitizedPdf: blob,
          pages: pagesHeader ? parseInt(pagesHeader, 10) : undefined,
          processing_time_sec: timeHeader ? parseFloat(timeHeader) : undefined,
          gemini_calls: geminiCallsHeader ? parseInt(geminiCallsHeader, 10) : 0,
          classification: safeJsonHeader<ClassificationSummary>(
            response.headers.get('X-Classification')
          ),
          parsed: safeJsonHeader<ParsedDocumentMetadata>(response.headers.get('X-Parsed-Meta')),
          leak_scan: safeJsonHeader<LeakScanSummary>(response.headers.get('X-Leak-Scan')),
          pipeline_version: response.headers.get('X-Pipeline-Version') || undefined,
        });
      } else {
        throw new Error(`Unexpected response type: ${contentType}`);
      }

      setSelectedFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setProcessing(false);
    }
  };

  const formatFileSize = (bytes: number) => {
    if (bytes === 0) return '0 Bytes';
    const k = 1024;
    const sizes = ['Bytes', 'KB', 'MB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
  };

  return (
    <div>
      <div className="mb-8">
        <h1 className="text-3xl font-bold text-gray-900">Document Processing</h1>
        <p className="mt-2 text-gray-600">
          Multi-style legal parsing, classification, and encrypted harness tokenization
        </p>
      </div>

      {/* Upload Section */}
      <div className="bg-white p-6 rounded-lg shadow mb-8">
        <h2 className="text-xl font-bold text-gray-900 mb-4">Upload Legal Document</h2>

        <div className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Select File (PDF, TXT, Markdown, or JSON, max 10MB)
            </label>
            <input
              ref={fileInputRef}
              type="file"
              onChange={handleFileSelect}
              accept=".pdf,.txt,.text,.md,.json"
              className="block w-full text-sm text-gray-900 border border-gray-300 rounded-lg cursor-pointer bg-gray-50 focus:outline-none focus:border-blue-500"
              disabled={processing}
            />
          </div>

          {selectedFile && (
            <div className="p-4 bg-gray-50 rounded-lg">
              <div className="flex items-center justify-between">
                <div>
                  <p className="font-medium text-gray-900">{selectedFile.name}</p>
                  <p className="text-sm text-gray-500">
                    {formatFileSize(selectedFile.size)} • {selectedFile.type || 'document'}
                  </p>
                </div>
                <button
                  onClick={() => {
                    setSelectedFile(null);
                    if (fileInputRef.current) fileInputRef.current.value = '';
                  }}
                  className="text-red-600 hover:text-red-800"
                  disabled={processing}
                >
                  Remove
                </button>
              </div>
            </div>
          )}

          {error && (
            <div className="p-4 bg-red-50 border border-red-200 rounded-lg">
              <p className="text-red-700 text-sm">{error}</p>
            </div>
          )}

          <button
            onClick={handleUpload}
            disabled={!selectedFile || processing || !vaultReady}
            className="w-full px-4 py-3 bg-indigo-600 text-white rounded-md hover:bg-indigo-700 disabled:bg-gray-400 disabled:cursor-not-allowed"
          >
            {processing ? (
              <div className="flex items-center justify-center">
                <div className="animate-spin rounded-full h-5 w-5 border-b-2 border-white mr-2"></div>
                Parsing, Classifying & Shielding...
              </div>
            ) : (
              'Upload & Process'
            )}
          </button>
        </div>
      </div>

      {/* Results Section */}
      {result && (
        <div className="bg-white p-6 rounded-lg shadow mb-8 space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-xl font-bold text-gray-900">Processing & Observability Results</h2>
            {result.leak_scan && (
              <span
                className={`px-3 py-1 rounded-full text-xs font-semibold ${
                  result.leak_scan.protected
                    ? 'bg-green-100 text-green-800'
                    : 'bg-red-100 text-red-800'
                }`}
              >
                {result.leak_scan.protected
                  ? `Harness Protected (${result.leak_scan.protection_rate_pct}%)`
                  : `Leak Warning (${result.leak_scan.leak_count} detected)`}
              </span>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            {/* File & Runtime Info */}
            <div className="p-4 bg-gray-50 rounded-lg">
              <h3 className="text-sm font-semibold text-gray-900 uppercase tracking-wide mb-3">
                Runtime & File
              </h3>
              <div className="space-y-1.5 text-sm">
                <div><span className="font-medium">Name:</span> {result.filename}</div>
                <div><span className="font-medium">Size:</span> {formatFileSize(result.size)}</div>
                <div><span className="font-medium">Pages:</span> {result.pages ?? 'N/A'}</div>
                <div>
                  <span className="font-medium">Latency:</span>{' '}
                  {result.processing_time_sec !== undefined ? `${result.processing_time_sec}s` : 'N/A'}
                </div>
                <div>
                  <span className="font-medium">Pipeline:</span>{' '}
                  {result.pipeline_version || '2.1.0'}
                </div>
              </div>
            </div>

            {/* Parsed Structure */}
            <div className="p-4 bg-gray-50 rounded-lg">
              <h3 className="text-sm font-semibold text-gray-900 uppercase tracking-wide mb-3">
                Parsed Document
              </h3>
              {result.parsed ? (
                <div className="space-y-1.5 text-sm">
                  <div><span className="font-medium">Format:</span> {result.parsed.source_format}</div>
                  <div><span className="font-medium">Style:</span> {result.parsed.detected_style}</div>
                  <div>
                    <span className="font-medium">Case No:</span>{' '}
                    {result.parsed.metadata?.case_number || 'None detected'}
                  </div>
                  <div>
                    <span className="font-medium">Sections:</span>{' '}
                    {result.parsed.metadata?.section_count ?? result.parsed.sections?.length ?? 0}
                  </div>
                </div>
              ) : (
                <p className="text-sm text-gray-500">No parser metadata returned.</p>
              )}
            </div>

            {/* Legal Text Classification */}
            <div className="p-4 bg-gray-50 rounded-lg">
              <h3 className="text-sm font-semibold text-gray-900 uppercase tracking-wide mb-3">
                Legal Classification
              </h3>
              {result.classification ? (
                <div className="space-y-1.5 text-sm">
                  <div>
                    <span className="font-medium">Class:</span>{' '}
                    <span className="px-2 py-0.5 rounded bg-indigo-100 text-indigo-800 font-medium">
                      {result.classification.label}
                    </span>
                  </div>
                  <div>
                    <span className="font-medium">Confidence:</span>{' '}
                    {(result.classification.confidence * 100).toFixed(1)}%
                  </div>
                  <div>
                    <span className="font-medium">Sensitivity:</span>{' '}
                    {result.classification.sensitivity_tier}
                  </div>
                  <div>
                    <span className="font-medium">Tokens Shielded:</span>{' '}
                    {Object.keys(result.tokens || {}).length}
                  </div>
                </div>
              ) : (
                <p className="text-sm text-gray-500">No classification metadata returned.</p>
              )}
            </div>
          </div>

          {result.sanitized_text && (
            <div>
              <h3 className="text-sm font-semibold text-gray-900 mb-2">
                Tokenized Preview (Sensitive Content Shielded)
              </h3>
              <pre className="p-4 bg-gray-900 text-green-300 rounded-md text-xs overflow-x-auto whitespace-pre-wrap">
                {result.sanitized_text}
              </pre>
            </div>
          )}

          {result.tokens && Object.keys(result.tokens).length > 0 && (
            <div className="p-3 bg-green-50 border border-green-200 rounded-md">
              <p className="text-green-700 text-sm">
                {Object.keys(result.tokens).length} sensitive entity tokens were isolated and stored in your encrypted client vault.
              </p>
            </div>
          )}

          {result.sanitizedPdf && (
            <div>
              <button
                onClick={() => {
                  const url = URL.createObjectURL(result.sanitizedPdf!);
                  const a = document.createElement('a');
                  a.href = url;
                  a.download = `sanitized_${result.filename}`;
                  a.click();
                  URL.revokeObjectURL(url);
                }}
                className="px-4 py-2 bg-green-600 text-white rounded-md hover:bg-green-700"
              >
                Download Sanitized PDF
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
