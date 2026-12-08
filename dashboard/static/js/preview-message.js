/*
 * HTML documents shown in the preview pane in place of a rendered paper.
 * Everything that comes from the server or from a file is escaped, and the
 * pane shows these documents sandboxed, so their text can never run as script
 * in the dashboard's origin. Pure functions, also loaded by
 * tests/js/preview-message.test.js.
 */
(function (root) {
    'use strict';

    const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

    function escapeHtml(value) {
        return String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => ESCAPES[ch]);
    }

    function errorDocument(heading, message, note) {
        return `<!DOCTYPE html>
<html>
<head><meta charset="UTF-8"></head>
<body style="margin:0;">
<div style="display:flex; justify-content:center; align-items:center; min-height:100vh; box-sizing:border-box; font-family:sans-serif; color:#ef4444; background:#fef2f2; text-align:center; padding: 20px;">
    <div>
        <h2 style="margin-top:0;">${escapeHtml(heading)}</h2>
        <p style="white-space:pre-wrap;">${escapeHtml(message || 'Unknown error')}</p>
        ${note ? `<p style="font-size: 0.9em; color: #7f1d1d; margin-top: 10px;">${escapeHtml(note)}</p>` : ''}
    </div>
</div>
</body>
</html>`;
    }

    // Shown when Quarto is not installed: the source of the active file.
    function sourceDocument(source, note) {
        const titleMatch = String(source).match(/title:\s*"([^"]+)"/);
        const title = titleMatch ? titleMatch[1] : 'Untitled';
        return `<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <style>
        body { margin: 0; padding: 20px; background: #f5f5f5; }
        .container { background: white; padding: 40px; font-family: 'Times New Roman', serif; color: #000; max-width: 850px; margin: 0 auto; box-shadow: 0 0 15px rgba(0,0,0,0.1); }
        h1 { text-align: center; font-size: 24px; margin-bottom: 30px; font-weight: bold; }
        .note { text-align: center; margin-top: 40px; padding-top: 20px; border-top: 1px solid #ddd; color: #999; font-size: 12px; }
        pre { white-space: pre-wrap; font-size: 14px; line-height: 1.8; color: #333; overflow-x: auto; }
    </style>
</head>
<body>
    <div class="container">
        <h1>${escapeHtml(title)}</h1>
        <pre>${escapeHtml(source)}</pre>
        <div class="note">${escapeHtml(note)}</div>
    </div>
</body>
</html>`;
    }

    const api = { escapeHtml, errorDocument, sourceDocument };
    if (typeof module === 'object' && module.exports) {
        module.exports = api;
    } else {
        root.FOURD = root.FOURD || {};
        root.FOURD.previewMessage = api;
    }
})(typeof window !== 'undefined' ? window : globalThis);
