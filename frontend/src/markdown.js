/**
 * markdown.js
 * ===========
 *
 * A small, deliberately incomplete Markdown renderer for assistant replies.
 *
 * The chat view rendered replies with
 *
 *     bubble.innerHTML = escapeHtml(msg.content).replace(/\n/g, '<br>');
 *
 * so everything the model writes in Markdown reached the reader as literal
 * punctuation: `**Health warning:**` with the asterisks showing, bullet lists
 * as rows of hyphens, headings as rows of hashes. The health warning that the
 * backend prepends to a reply is itself Markdown, which meant the single most
 * safety-relevant line in the conversation was also the most mangled.
 *
 * SAFETY. The input is not trusted — it comes from a language model, and in
 * the case of a user's own turn, straight from a text box. The order here is
 * the whole security argument: **escape first, then insert only tags this file
 * writes itself**. No path ever passes source text into innerHTML, and no rule
 * reconstructs a `<` from the escaped text. Link hrefs are additionally checked
 * against an http/https allowlist, so `javascript:` and `data:` URLs cannot
 * survive.
 *
 * It is not a full CommonMark implementation and should not grow into one. It
 * covers what a dietitian's reply actually contains: emphasis, inline code,
 * fenced code, headings, bullet and numbered lists, links and paragraphs.
 */

const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

export function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ESCAPES[char]);
}

/** Only these schemes may appear in a rendered link. */
function safeHref(url) {
  const trimmed = String(url || '').trim();
  return /^https?:\/\//i.test(trimmed) ? trimmed : null;
}

/**
 * Inline rules, applied to already-escaped text.
 *
 * Code spans are extracted first and restored last, so `**` inside backticks
 * stays literal — which matters when the assistant is quoting a value.
 *
 * The `<<CODE0>>` placeholder is safe here precisely because this runs on text
 * that escapeHtml has already been through: a raw `<` cannot be present, so
 * the placeholder cannot collide with anything the source actually said.
 * Nothing between the two steps escapes, so it is written and matched in
 * exactly the same form.
 */
function renderInline(escaped) {
  const codeSpans = [];
  let text = escaped.replace(/`([^`]+)`/g, (_match, code) => {
    codeSpans.push(code);
    return `<<CODE${codeSpans.length - 1}>>`;
  });

  text = text.replace(
    /\[([^\]]+)\]\(([^)\s]+)\)/g,
    (match, label, url) => {
      const href = safeHref(url);
      // A link we will not open is shown as its own text, not dropped.
      return href
        ? `<a href="${href}" target="_blank" rel="noopener noreferrer">${label}</a>`
        : label;
    },
  );

  text = text
    .replace(/\*\*\*([^*]+)\*\*\*/g, '<strong><em>$1</em></strong>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g, '$1<em>$2</em>')
    .replace(/(^|[\s(])_([^_\n]+)_(?=[\s).,!?:;]|$)/g, '$1<em>$2</em>');

  return text.replace(/<<CODE(\d+)>>/g, (_m, index) => `<code>${codeSpans[index]}</code>`);
}

/**
 * Render a Markdown string to HTML that is safe to assign to innerHTML.
 */
export function renderMarkdown(source) {
  const escaped = escapeHtml(source).replace(/\r\n/g, '\n');
  const lines = escaped.split('\n');
  const html = [];

  let listType = null;      // 'ul' | 'ol' | null
  let paragraph = [];
  let fence = null;         // accumulating lines inside ``` ```

  const closeParagraph = () => {
    if (paragraph.length) {
      html.push(`<p>${renderInline(paragraph.join('<br>'))}</p>`);
      paragraph = [];
    }
  };
  const closeList = () => {
    if (listType) {
      html.push(`</${listType}>`);
      listType = null;
    }
  };
  const openList = (type) => {
    if (listType !== type) {
      closeList();
      html.push(`<${type}>`);
      listType = type;
    }
  };

  for (const line of lines) {
    if (/^\s*```/.test(line)) {
      if (fence === null) {
        closeParagraph();
        closeList();
        fence = [];
      } else {
        html.push(`<pre><code>${fence.join('\n')}</code></pre>`);
        fence = null;
      }
      continue;
    }
    if (fence !== null) {
      fence.push(line);
      continue;
    }

    if (!line.trim()) {
      closeParagraph();
      closeList();
      continue;
    }

    const heading = line.match(/^\s*(#{1,6})\s+(.*)$/);
    if (heading) {
      closeParagraph();
      closeList();
      // Demoted by one and capped at h6: these sit inside a chat bubble, not
      // at page level, so '#' renders as h2 and '###' as h4.
      const level = Math.min(heading[1].length + 1, 6);
      html.push(`<h${level}>${renderInline(heading[2])}</h${level}>`);
      continue;
    }

    if (/^\s*([-*+])\s+/.test(line)) {
      closeParagraph();
      openList('ul');
      html.push(`<li>${renderInline(line.replace(/^\s*([-*+])\s+/, ''))}</li>`);
      continue;
    }

    if (/^\s*\d+[.)]\s+/.test(line)) {
      closeParagraph();
      openList('ol');
      html.push(`<li>${renderInline(line.replace(/^\s*\d+[.)]\s+/, ''))}</li>`);
      continue;
    }

    if (/^\s*([-*_])\1{2,}\s*$/.test(line)) {
      closeParagraph();
      closeList();
      html.push('<hr>');
      continue;
    }

    closeList();
    paragraph.push(line.trim());
  }

  if (fence !== null) {
    // An unterminated fence: show what was inside rather than losing it.
    html.push(`<pre><code>${fence.join('\n')}</code></pre>`);
  }
  closeParagraph();
  closeList();

  return html.join('');
}
