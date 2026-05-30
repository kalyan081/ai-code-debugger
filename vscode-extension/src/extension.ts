/**
 * extension.ts — AI Code Debugger VSCode Extension
 *
 * Provides two commands:
 *   1. "AI Code Debugger: Review This File"   (Ctrl+Shift+D)
 *   2. "AI Code Debugger: Review Selected Code"
 *
 * Results are displayed in:
 *   • A colour-coded WebView panel (right side)
 *   • Inline diagnostics (squiggles) on flagged lines
 */

import * as vscode from "vscode";

// ── types ───────────────────────────────────────────────────────────

interface ReviewComment {
  line_number: number | null;
  severity: "Critical" | "Warning" | "Info";
  issue: string;
  explanation: string;
  fix_suggestion: string;
}

interface SeverityBreakdown {
  critical: number;
  warning: number;
  info: number;
}

interface ReviewResponse {
  filename: string;
  total_issues: number;
  severity_breakdown: SeverityBreakdown;
  comments: ReviewComment[];
}

// ── constants ───────────────────────────────────────────────────────

const DIAGNOSTIC_SOURCE = "AI Code Debugger";

// Map severity → DiagnosticSeverity
const SEVERITY_MAP: Record<string, vscode.DiagnosticSeverity> = {
  Critical: vscode.DiagnosticSeverity.Error,
  Warning: vscode.DiagnosticSeverity.Warning,
  Info: vscode.DiagnosticSeverity.Information,
};

// ── diagnostics collection ──────────────────────────────────────────

let diagnosticCollection: vscode.DiagnosticCollection;

// ── activation ──────────────────────────────────────────────────────

export function activate(context: vscode.ExtensionContext): void {
  diagnosticCollection =
    vscode.languages.createDiagnosticCollection("aiCodeDebugger");
  context.subscriptions.push(diagnosticCollection);

  // Command: review entire file
  context.subscriptions.push(
    vscode.commands.registerCommand(
      "aiCodeDebugger.reviewFile",
      () => runReview(false)
    )
  );

  // Command: review selected code
  context.subscriptions.push(
    vscode.commands.registerCommand(
      "aiCodeDebugger.reviewSelection",
      () => runReview(true)
    )
  );
}

export function deactivate(): void {
  diagnosticCollection?.dispose();
}

// ── core review flow ────────────────────────────────────────────────

async function runReview(selectionOnly: boolean): Promise<void> {
  const editor = vscode.window.activeTextEditor;
  if (!editor) {
    vscode.window.showErrorMessage("No active editor — open a Python file first.");
    return;
  }

  const config = vscode.workspace.getConfiguration("aiCodeDebugger");
  const apiUrl: string = config.get("apiUrl", "http://localhost:8000");
  const jwtToken: string = config.get("jwtToken", "");

  if (!jwtToken) {
    vscode.window.showErrorMessage(
      'Set "aiCodeDebugger.jwtToken" in Settings before reviewing.'
    );
    return;
  }

  // Get code to review
  let code: string;
  if (selectionOnly) {
    const selection = editor.selection;
    if (selection.isEmpty) {
      vscode.window.showWarningMessage("No code selected.");
      return;
    }
    code = editor.document.getText(selection);
  } else {
    code = editor.document.getText();
  }

  const filename = editor.document.fileName.split(/[\\/]/).pop() || "untitled.py";

  // Call API
  const result = await vscode.window.withProgress(
    {
      location: vscode.ProgressLocation.Notification,
      title: "AI Code Debugger: Analyzing your code…",
      cancellable: false,
    },
    async () => {
      try {
        return await callReviewApi(apiUrl, jwtToken, code, filename);
      } catch (err: any) {
        vscode.window.showErrorMessage(
          `AI Code Debugger API error: ${err.message ?? err}`
        );
        return null;
      }
    }
  );

  if (!result) {
    return;
  }

  // Apply diagnostics
  applyDiagnostics(editor.document, result);

  // Show WebView panel
  showResultsPanel(result, editor);
}

// ── API call ────────────────────────────────────────────────────────

async function callReviewApi(
  baseUrl: string,
  token: string,
  code: string,
  filename: string
): Promise<ReviewResponse> {
  // Use dynamic import for node-fetch (CommonJS compat)
  const fetch = (await import("node-fetch")).default as any;

  const url = `${baseUrl.replace(/\/+$/, "")}/review`;
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ code, filename }),
  });

  if (!resp.ok) {
    const body = await resp.text();
    if (resp.status === 401) {
      throw new Error("Authentication failed — check your JWT token in settings.");
    }
    if (resp.status === 429) {
      throw new Error("Rate limit exceeded — wait a moment and try again.");
    }
    throw new Error(`API returned ${resp.status}: ${body}`);
  }

  return (await resp.json()) as ReviewResponse;
}

// ── inline diagnostics ─────────────────────────────────────────────

function applyDiagnostics(
  doc: vscode.TextDocument,
  result: ReviewResponse
): void {
  const diags: vscode.Diagnostic[] = [];

  for (const c of result.comments) {
    const line = (c.line_number ?? 1) - 1; // VS Code is 0-indexed
    const safeLineNumber = Math.max(0, Math.min(line, doc.lineCount - 1));
    const range = doc.lineAt(safeLineNumber).range;

    const diag = new vscode.Diagnostic(
      range,
      `${c.issue}: ${c.explanation}`,
      SEVERITY_MAP[c.severity] ?? vscode.DiagnosticSeverity.Information
    );
    diag.source = DIAGNOSTIC_SOURCE;
    diags.push(diag);
  }

  diagnosticCollection.set(doc.uri, diags);
}

// ── WebView results panel ───────────────────────────────────────────

function showResultsPanel(
  result: ReviewResponse,
  editor: vscode.TextEditor
): void {
  const panel = vscode.window.createWebviewPanel(
    "aiCodeDebuggerResults",
    `🐛 Review: ${result.filename}`,
    vscode.ViewColumn.Beside,
    { enableScripts: true }
  );

  panel.webview.html = buildWebViewHtml(result);

  // Handle messages from the WebView (jump-to-line)
  panel.webview.onDidReceiveMessage((msg) => {
    if (msg.command === "jumpToLine" && typeof msg.line === "number") {
      const line = Math.max(0, msg.line - 1);
      const safeLineNumber = Math.min(line, editor.document.lineCount - 1);
      const range = editor.document.lineAt(safeLineNumber).range;
      editor.selection = new vscode.Selection(range.start, range.start);
      editor.revealRange(range, vscode.TextEditorRevealType.InCenter);
      vscode.window.showTextDocument(editor.document, editor.viewColumn);
    }
  });
}

// ── WebView HTML ────────────────────────────────────────────────────

function buildWebViewHtml(result: ReviewResponse): string {
  const { total_issues, severity_breakdown: sb, comments } = result;

  const issueCards = comments
    .map((c, i) => {
      const sevClass = c.severity.toLowerCase();
      const icon =
        c.severity === "Critical"
          ? "🔴"
          : c.severity === "Warning"
          ? "🟡"
          : "🔵";
      const fixBlock = c.fix_suggestion
        ? `<div class="fix-label">💡 Suggested Fix</div>
           <pre class="fix-code"><code>${escapeHtml(c.fix_suggestion)}</code></pre>`
        : "";

      return `
        <div class="card ${sevClass}" onclick="jumpTo(${c.line_number ?? 1})">
          <div class="card-header">
            <span class="icon">${icon}</span>
            <span class="badge ${sevClass}">${c.severity}</span>
            <span class="line-label">Line ${c.line_number ?? "?"}</span>
          </div>
          <div class="card-title">${escapeHtml(c.issue)}</div>
          <div class="card-body">${escapeHtml(c.explanation)}</div>
          ${fixBlock}
        </div>`;
    })
    .join("\n");

  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>AI Code Debugger Results</title>
<style>
  :root {
    --bg: #1e1e2e;
    --card-bg: #282840;
    --text: #cdd6f4;
    --muted: #6c7086;
    --critical: #f38ba8;
    --warning: #fab387;
    --info: #89b4fa;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
    background: var(--bg);
    color: var(--text);
    padding: 20px;
    line-height: 1.55;
  }
  h1 { font-size: 1.4rem; margin-bottom: 16px; }

  /* summary bar */
  .summary {
    display: flex; gap: 12px; margin-bottom: 24px; flex-wrap: wrap;
  }
  .summary-box {
    flex: 1; min-width: 100px;
    border-radius: 10px; padding: 14px; text-align: center;
    font-weight: 700; font-size: 1.6rem;
  }
  .summary-box small { display: block; font-size: 0.75rem; font-weight: 400; opacity: .8; }
  .sb-total    { background: #45475a; }
  .sb-critical { background: rgba(243,139,168,.25); color: var(--critical); }
  .sb-warning  { background: rgba(250,179,135,.20); color: var(--warning); }
  .sb-info     { background: rgba(137,180,250,.20); color: var(--info); }

  /* cards */
  .card {
    background: var(--card-bg);
    border-left: 4px solid var(--muted);
    border-radius: 8px;
    padding: 14px 18px;
    margin-bottom: 12px;
    cursor: pointer;
    transition: transform .12s, box-shadow .12s;
  }
  .card:hover { transform: translateX(4px); box-shadow: 0 2px 12px rgba(0,0,0,.3); }
  .card.critical { border-color: var(--critical); }
  .card.warning  { border-color: var(--warning); }
  .card.info     { border-color: var(--info); }

  .card-header { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
  .badge {
    padding: 2px 10px; border-radius: 10px; font-size: .72rem;
    font-weight: 600; color: #fff;
  }
  .badge.critical { background: var(--critical); color: #1e1e2e; }
  .badge.warning  { background: var(--warning); color: #1e1e2e; }
  .badge.info     { background: var(--info); color: #1e1e2e; }

  .line-label { font-size: .78rem; color: var(--muted); margin-left: auto; }
  .card-title { font-weight: 600; margin-bottom: 4px; }
  .card-body  { font-size: .88rem; color: #a6adc8; }

  .fix-label { margin-top: 10px; font-size: .82rem; font-weight: 600; color: #a6e3a1; }
  .fix-code {
    background: #181825; border-radius: 6px; padding: 10px 14px;
    margin-top: 4px; overflow-x: auto; font-size: .82rem;
    font-family: 'Cascadia Code', 'Fira Code', monospace;
    color: #cdd6f4;
  }

  .empty { text-align: center; padding: 40px; color: #a6e3a1; font-size: 1.1rem; }
</style>
</head>
<body>
  <h1>🐛 AI Code Debugger — ${escapeHtml(result.filename)}</h1>

  <div class="summary">
    <div class="summary-box sb-total">${total_issues}<small>Total</small></div>
    <div class="summary-box sb-critical">${sb.critical}<small>Critical</small></div>
    <div class="summary-box sb-warning">${sb.warning}<small>Warning</small></div>
    <div class="summary-box sb-info">${sb.info}<small>Info</small></div>
  </div>

  ${comments.length === 0 ? '<div class="empty">🎉 No issues found!</div>' : issueCards}

  <script>
    const vscode = acquireVsCodeApi();
    function jumpTo(line) {
      vscode.postMessage({ command: 'jumpToLine', line: line });
    }
  </script>
</body>
</html>`;
}

// ── helpers ─────────────────────────────────────────────────────────

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
