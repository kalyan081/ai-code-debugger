# AI Code Debugger — VS Code Extension

> AI-powered Python code review using GPT-4o and AST analysis, directly
> inside VS Code.

## Features

| Feature | Description |
|---------|-------------|
| **Full-file review** | Analyse the entire active Python file |
| **Selection review** | Review only highlighted code |
| **Inline diagnostics** | Red / yellow squiggles on flagged lines |
| **WebView panel** | Colour-coded issue cards with fix suggestions |
| **Click-to-jump** | Click any card to navigate to that line |

## Prerequisites

- Node.js ≥ 18
- The AI Code Debugger **API** must be running (see root README)

## Installation (from source)

```bash
cd vscode-extension
npm install
npm run compile
```

Then press **F5** in VS Code to launch a new Extension Development Host
with the extension loaded.

### Package as VSIX

```bash
npm install -g @vscode/vsce
vsce package
code --install-extension ai-code-debugger-1.0.0.vsix
```

## Configuration

Open **Settings** → search for `AI Code Debugger`:

| Setting | Default | Description |
|---------|---------|-------------|
| `aiCodeDebugger.apiUrl` | `http://localhost:8000` | API base URL |
| `aiCodeDebugger.jwtToken` | *(empty)* | JWT Bearer token |

## Usage

1. Open a Python file.
2. Press **Ctrl+Shift+D** (or run *AI Code Debugger: Review This File*
   from the command palette).
3. View results in the WebView panel and inline diagnostics.

## Commands

| Command | Keybinding | Description |
|---------|------------|-------------|
| `AI Code Debugger: Review This File` | Ctrl+Shift+D | Review full file |
| `AI Code Debugger: Review Selected Code` | — | Review selection |
