/**
 * Tests for the chat Markdown renderer (audit item 16).
 *
 * The repository has no JavaScript test tooling, so these run on Node's
 * built-in runner with nothing to install:
 *
 *     node --test frontend/src/markdown.test.mjs
 *
 * The safety cases are the point. This renderer is handed text written by a
 * language model and text typed by the user, and its output goes straight into
 * innerHTML.
 */
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { renderMarkdown, escapeHtml } from './markdown.js';

// ── The defect ───────────────────────────────────────────────────────────────

test('the health warning is bold, not literal asterisks', () => {
  const html = renderMarkdown('**Health warning:** Involve your clinician.');
  assert.match(html, /<strong>Health warning:<\/strong>/);
  assert.ok(!html.includes('**'), `asterisks survived: ${html}`);
});

test('bullet lists become lists, not rows of hyphens', () => {
  const html = renderMarkdown('Try:\n\n- Dal and rice\n- Two phulkas');
  assert.match(html, /<ul><li>Dal and rice<\/li><li>Two phulkas<\/li><\/ul>/);
  assert.ok(!/(^|\s)- /.test(html.replace(/<[^>]+>/g, '')), 'hyphens still visible');
});

test('numbered lists become ordered lists', () => {
  const html = renderMarkdown('1. Soak the dal\n2. Heat the oil');
  assert.match(html, /<ol><li>Soak the dal<\/li><li>Heat the oil<\/li><\/ol>/);
});

test('headings become headings', () => {
  assert.match(renderMarkdown('### Breakfast'), /<h4>Breakfast<\/h4>/);
});

test('paragraphs are separated and single newlines break lines', () => {
  const html = renderMarkdown('First line\nsecond line\n\nNew paragraph');
  assert.match(html, /<p>First line<br>second line<\/p>/);
  assert.match(html, /<p>New paragraph<\/p>/);
});

// ── Safety ───────────────────────────────────────────────────────────────────

test('script tags cannot survive', () => {
  const html = renderMarkdown('<script>alert(1)</script>');
  assert.ok(!html.includes('<script'), html);
  assert.match(html, /&lt;script&gt;/);
});

test('an img onerror payload cannot survive', () => {
  const html = renderMarkdown('<img src=x onerror="alert(1)">');
  // The words survive as visible text, which is correct -- what must not
  // survive is a tag. Nothing here is parsed as markup.
  assert.ok(!html.includes('<img'), html);
  assert.match(html, /&lt;img src=x onerror=&quot;alert\(1\)&quot;&gt;/);
});

test('javascript: links are rendered as plain text', () => {
  const html = renderMarkdown('[click me](javascript:alert(1))');
  assert.ok(!html.includes('javascript:'), html);
  assert.ok(!html.includes('<a '), html);
  assert.match(html, /click me/);
});

test('data: links are rendered as plain text', () => {
  const html = renderMarkdown('[x](data:text/html;base64,PHNjcmlwdD4=)');
  assert.ok(!html.includes('<a '), html);
});

test('https links are kept, and cannot reach the opener', () => {
  const html = renderMarkdown('[ICMR](https://www.nin.res.in/)');
  assert.match(html, /<a href="https:\/\/www\.nin\.res\.in\/" target="_blank" rel="noopener noreferrer">ICMR<\/a>/);
});

test('a quote character cannot break out of an attribute', () => {
  const html = renderMarkdown('[x](https://e.com/" onmouseover="alert(1))');
  // Two independent defences, and this exercises both: the URL pattern stops
  // at whitespace so no link is built at all, and every quote in the source
  // was escaped before any rule ran.
  assert.ok(!html.includes('<a '), html);
  assert.ok(!/["']\s*onmouseover/.test(html), html);
});

test('every angle bracket in the source is escaped', () => {
  const html = renderMarkdown('5 < 6 and 7 > 6 & "quoted"');
  assert.ok(!/<(?!\/?(p|br|strong|em|code|pre|ul|ol|li|h[1-6]|hr|a)\b)/.test(html), html);
});

// ── Inline rules ─────────────────────────────────────────────────────────────

test('code spans are literal inside backticks', () => {
  const html = renderMarkdown('Use `**not bold**` here');
  assert.match(html, /<code>\*\*not bold\*\*<\/code>/);
});

test('fenced code blocks are preserved', () => {
  const html = renderMarkdown('```\nline one\nline two\n```');
  assert.match(html, /<pre><code>line one\nline two<\/code><\/pre>/);
});

test('an unterminated fence still shows its contents', () => {
  assert.match(renderMarkdown('```\nhalf a block'), /<pre><code>half a block<\/code><\/pre>/);
});

test('underscores inside a word are left alone', () => {
  const html = renderMarkdown('the field is user_id_value here');
  assert.match(html, /user_id_value/);
  assert.ok(!html.includes('<em>'), html);
});

test('a lone asterisk is not emphasis', () => {
  assert.ok(!renderMarkdown('2 * 3 = 6').includes('<em>'));
});

// ── Degenerate input ─────────────────────────────────────────────────────────

test('empty and null input produce nothing rather than throwing', () => {
  assert.equal(renderMarkdown(''), '');
  assert.equal(renderMarkdown(null), '');
  assert.equal(renderMarkdown(undefined), '');
});

test('escapeHtml handles every character it claims to', () => {
  assert.equal(escapeHtml(`&<>"'`), '&amp;&lt;&gt;&quot;&#39;');
});
