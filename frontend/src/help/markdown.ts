// The guides' Markdown, read into a tree the help page draws (Doc.tsx): CommonMark's blocks and
// inlines with GitHub's tables, strikethrough and bare web addresses, and GitHub's heading anchors,
// so a link written for the repository lands on the same heading here. Raw HTML is shown as text,
// never run. Pure: no imports, so the tests read it as it is.

export type Inline =
  | { t: "text"; v: string }
  | { t: "code"; v: string }
  | { t: "em" | "strong" | "del"; c: Inline[] }
  | { t: "link"; href: string; title?: string; c: Inline[] }
  | { t: "img"; src: string; alt: string; title?: string }
  | { t: "br" };

export type Align = "left" | "center" | "right" | null;

export type Block =
  | { t: "h"; level: number; c: Inline[]; text: string; id: string }
  | { t: "p"; c: Inline[] }
  | { t: "code"; lang: string; v: string }
  | { t: "quote"; c: Block[] }
  | { t: "list"; ordered: boolean; start: number; loose: boolean; items: Block[][] }
  | { t: "table"; align: Align[]; head: Inline[][]; rows: Inline[][][] }
  | { t: "hr" };

/** A guide: its blocks, every heading with its anchor (GitHub's, numbered when repeated). */
export function parseMarkdown(src: string): Block[] {
  const lines = src.replace(/\r\n?/g, "\n").split("\n").map(untab);
  const blocks = parseBlocks(lines);
  const slug = slugger();
  const walk = (bs: Block[]) => {
    for (const b of bs) {
      if (b.t === "h") b.id = slug(b.text);
      else if (b.t === "quote") walk(b.c);
      else if (b.t === "list") b.items.forEach(walk);
    }
  };
  walk(blocks);
  return blocks;
}

/** GitHub's anchors: lower case, punctuation and symbols dropped, each space a hyphen; a repeat
 * gets -1, -2… */
export function slugger(): (text: string) => string {
  const seen = new Map<string, number>();
  return (text) => {
    const base = text
      .toLowerCase()
      .replace(/[^\p{L}\p{M}\p{N}\p{Pc} -]/gu, "")
      .replace(/ /g, "-");
    let s = base;
    while (seen.has(s)) {
      const n = (seen.get(base) ?? 0) + 1;
      seen.set(base, n);
      s = `${base}-${n}`;
    }
    seen.set(s, 0);
    return s;
  };
}

/** The words of some inlines, without their marks: a heading's for its anchor, an image's alt. */
export function plainText(c: Inline[]): string {
  return c
    .map((x) =>
      x.t === "text" || x.t === "code"
        ? x.v
        : x.t === "br"
          ? " "
          : x.t === "img"
            ? x.alt
            : plainText(x.c),
    )
    .join("");
}

/** Every heading, in order, at every depth (inside quotes and lists too). */
export function headings(blocks: Block[]): Extract<Block, { t: "h" }>[] {
  const out: Extract<Block, { t: "h" }>[] = [];
  const walk = (bs: Block[]) => {
    for (const b of bs) {
      if (b.t === "h") out.push(b);
      else if (b.t === "quote") walk(b.c);
      else if (b.t === "list") b.items.forEach(walk);
    }
  };
  walk(blocks);
  return out;
}

// ---- blocks

const FENCE = /^( {0,3})(`{3,}|~{3,})(.*)$/;
const ATX = /^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$/;
const HR = /^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$/;
const QUOTE = /^ {0,3}> ?/;
const SETEXT = /^ {0,3}(=+|-+)[ \t]*$/;
const DELIM_ROW = /^ {0,3}\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$/;

const blank = (l: string) => /^[ \t]*$/.test(l);
const indentOf = (l: string) => l.length - l.trimStart().length;
/** Tabs at the start of a line as spaces, to the next multiple of four. */
function untab(l: string): string {
  const m = /^[ \t]*/.exec(l)![0];
  if (!m.includes("\t")) return l;
  let col = 0;
  for (const ch of m) col = ch === "\t" ? col + 4 - (col % 4) : col + 1;
  return " ".repeat(col) + l.slice(m.length);
}

type Marker = {
  ordered: boolean;
  ch: string;
  start: number;
  col: number;
  rest: string;
  empty: boolean;
};
function marker(l: string): Marker | null {
  const m = /^( {0,3})([-+*]|(\d{1,9})([.)]))(?:([ \t]+)(.*)|$)/.exec(l);
  if (!m) return null;
  const lead = m[1].length,
    width = m[2].length,
    gap = m[5]?.length ?? 0;
  const rest = m[6] ?? "";
  const col = lead + width + (gap === 0 || gap > 4 || !rest ? 1 : gap);
  return {
    ordered: !!m[3],
    ch: m[4] ?? m[2],
    start: m[3] ? Number(m[3]) : 1,
    col,
    rest: gap > 4 ? " ".repeat(gap - 1) + rest : rest,
    empty: !rest.trim(),
  };
}

function fenceOpen(l: string): { ind: number; fence: string; lang: string } | null {
  const m = FENCE.exec(l);
  if (!m || (m[2][0] === "`" && m[3].includes("`"))) return null;
  return { ind: m[1].length, fence: m[2], lang: m[3].trim().split(/\s+/)[0] ?? "" };
}

/** Whether a line starts a block that ends a paragraph before it. */
function interrupts(lines: string[], i: number): boolean {
  const l = lines[i];
  if (fenceOpen(l) || ATX.test(l) || HR.test(l) || QUOTE.test(l)) return true;
  const mk = marker(l);
  if (mk && !mk.empty && (!mk.ordered || mk.start === 1)) return true;
  return (
    l.includes("|") &&
    i + 1 < lines.length &&
    DELIM_ROW.test(lines[i + 1]) &&
    isTableStart(lines, i)
  );
}

function isTableStart(lines: string[], i: number): boolean {
  return (
    lines[i].includes("|") &&
    i + 1 < lines.length &&
    DELIM_ROW.test(lines[i + 1]) &&
    cells(lines[i]).length === cells(lines[i + 1]).length
  );
}

/** A table row's cells: split at the pipes that aren't escaped, the outer ones dropped. */
function cells(l: string): string[] {
  let s = l.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
  const out: string[] = [];
  let cur = "";
  for (let k = 0; k < s.length; k++) {
    if (s[k] === "\\" && s[k + 1] === "|") {
      cur += "\\|";
      k++;
    } // the inline pass keeps the pipe
    else if (s[k] === "|") {
      out.push(cur.trim());
      cur = "";
    } else cur += s[k];
  }
  out.push(cur.trim());
  return out;
}

function parseBlocks(lines: string[]): Block[] {
  const out: Block[] = [];
  let i = 0;
  const n = lines.length;
  while (i < n) {
    const line = lines[i];
    if (blank(line)) {
      i++;
      continue;
    }
    const f = fenceOpen(line);
    if (f) {
      const body: string[] = [];
      i++;
      while (i < n) {
        const c = /^ {0,3}(`{3,}|~{3,})[ \t]*$/.exec(lines[i]);
        if (c && c[1][0] === f.fence[0] && c[1].length >= f.fence.length) {
          i++;
          break;
        }
        body.push(lines[i].slice(Math.min(f.ind, indentOf(lines[i]))));
        i++;
      }
      out.push({ t: "code", lang: f.lang, v: body.join("\n") });
      continue;
    }
    // a block that is only an HTML comment, on one line or several, is a note for whoever edits
    // the file: it isn't shown (any other raw HTML is shown as text)
    if (/^ {0,3}<!--/.test(line)) {
      let j = i;
      while (j < n && !lines[j].includes("-->")) j++;
      if (j < n && /^\s*<!--[\s\S]*?-->\s*$/.test(lines.slice(i, j + 1).join("\n"))) {
        i = j + 1;
        continue;
      }
    }
    let m = ATX.exec(line);
    if (m) {
      out.push(heading(m[1].length, m[2] ?? ""));
      i++;
      continue;
    }
    if (HR.test(line)) {
      out.push({ t: "hr" });
      i++;
      continue;
    }
    if (QUOTE.test(line)) {
      const body: string[] = [];
      while (i < n) {
        const l = lines[i];
        if (QUOTE.test(l)) body.push(l.replace(QUOTE, ""));
        else if (!blank(l) && body.length && !blank(body[body.length - 1]) && !interrupts(lines, i))
          body.push(l); // a lazy line
        else break;
        i++;
      }
      out.push({ t: "quote", c: parseBlocks(body) });
      continue;
    }
    const first = marker(line);
    if (first) {
      const items: Block[][] = [];
      let loose = false;
      while (i < n) {
        const mk = marker(lines[i]);
        if (!mk || mk.ordered !== first.ordered || mk.ch !== first.ch || HR.test(lines[i])) break;
        const body = [mk.rest];
        i++;
        while (i < n) {
          const l = lines[i];
          if (blank(l)) {
            body.push("");
            i++;
            continue;
          }
          if (indentOf(l) >= mk.col) {
            body.push(l.slice(mk.col));
            i++;
            continue;
          }
          const prev = body[body.length - 1];
          const inFence = body.filter((b) => fenceOpen(b)).length % 2 === 1;
          if (prev !== "" && !inFence && !interrupts(lines, i) && !marker(l)) {
            body.push(l.trim());
            i++;
            continue;
          }
          break;
        }
        let trailing = 0;
        while (body.length > 1 && body[body.length - 1] === "") {
          body.pop();
          trailing++;
        }
        if (looseInside(body)) loose = true;
        items.push(parseBlocks(body));
        const next = i < n ? marker(lines[i]) : null;
        const more =
          !!next && next.ordered === first.ordered && next.ch === first.ch && !HR.test(lines[i]);
        if (trailing && more) loose = true;
        if (!more) break;
      }
      out.push({ t: "list", ordered: first.ordered, start: first.start, loose, items });
      continue;
    }
    if (indentOf(line) >= 4) {
      const body: string[] = [];
      while (i < n && (blank(lines[i]) || indentOf(lines[i]) >= 4)) {
        body.push(lines[i].slice(4));
        i++;
      }
      while (body.length && blank(body[body.length - 1])) body.pop();
      out.push({ t: "code", lang: "", v: body.join("\n") });
      continue;
    }
    if (isTableStart(lines, i)) {
      const head = cells(line);
      const align: Align[] = cells(lines[i + 1]).map((c) => {
        const l = c.startsWith(":"),
          r = c.endsWith(":");
        return l && r ? "center" : r ? "right" : l ? "left" : null;
      });
      i += 2;
      const rows: Inline[][][] = [];
      while (
        i < n &&
        !blank(lines[i]) &&
        !(fenceOpen(lines[i]) || ATX.test(lines[i]) || HR.test(lines[i]) || QUOTE.test(lines[i]))
      ) {
        const row = cells(lines[i]).slice(0, head.length);
        while (row.length < head.length) row.push("");
        rows.push(row.map(inline));
        i++;
      }
      out.push({ t: "table", align, head: head.map(inline), rows });
      continue;
    }
    const para = [line];
    i++;
    let setext = 0;
    while (i < n && !blank(lines[i])) {
      if (SETEXT.test(lines[i])) {
        setext = lines[i].trim()[0] === "=" ? 1 : 2;
        i++;
        break;
      }
      if (interrupts(lines, i)) break;
      para.push(lines[i]);
      i++;
    }
    const text = para
      .map((l) => l.trimStart())
      .join("\n")
      .replace(/[ \t]+$/, "");
    out.push(setext ? heading(setext, text) : { t: "p", c: inline(text) });
  }
  return out;
}

/** Whether an item holds two blocks with a blank line between them (which makes its list loose):
 * a blank line followed by more of the item's own text, not by a list inside it. */
function looseInside(body: string[]): boolean {
  let fence = false;
  for (let k = 1; k < body.length; k++) {
    if (fenceOpen(body[k - 1])) fence = !fence;
    if (
      !fence &&
      body[k - 1] === "" &&
      body[k] !== "" &&
      indentOf(body[k]) === 0 &&
      !marker(body[k])
    )
      return true;
  }
  return false;
}

function heading(level: number, raw: string): Block {
  const c = inline(raw.trim());
  return { t: "h", level, c, text: plainText(c).trim(), id: "" };
}

// ---- inlines

type Delim = { t: "delim"; ch: string; n: number; orig: number; open: boolean; close: boolean };
type Bracket = { t: "bracket"; image: boolean; active: boolean };
type Node = Inline | Delim | Bracket;

const ESCAPABLE = /[!-/:-@[-`{-~]/;
const ENTITIES: Record<string, string> = {
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
  nbsp: " ",
  mdash: "—",
  ndash: "–",
  hellip: "…",
  copy: "©",
  reg: "®",
  trade: "™",
  times: "×",
  middot: "·",
  rarr: "→",
  larr: "←",
  deg: "°",
  euro: "€",
};
const isSpace = (ch: string | undefined) => !ch || /\s/u.test(ch);
const isPunct = (ch: string | undefined) => !!ch && /[\p{P}\p{S}]/u.test(ch);

export function inline(src: string): Inline[] {
  const nodes: Node[] = [];
  let text = "";
  const flush = () => {
    if (text) nodes.push({ t: "text", v: text });
    text = "";
  };
  let i = 0;
  while (i < src.length) {
    const c = src[i];
    if (c === "\\") {
      const nx = src[i + 1];
      if (nx === "\n") {
        flush();
        nodes.push({ t: "br" });
        i += 2;
        continue;
      }
      if (nx && ESCAPABLE.test(nx)) {
        text += nx;
        i += 2;
        continue;
      }
      text += c;
      i++;
      continue;
    }
    if (c === "`") {
      const run = /^`+/.exec(src.slice(i))![0];
      const close = findRun(src, i + run.length, run.length);
      if (close < 0) {
        text += run;
        i += run.length;
        continue;
      }
      let v = src.slice(i + run.length, close).replace(/\n/g, " ");
      if (v.length > 1 && v.startsWith(" ") && v.endsWith(" ") && v.trim()) v = v.slice(1, -1);
      flush();
      nodes.push({ t: "code", v });
      i = close + run.length;
      continue;
    }
    if (c === "<") {
      const rest = src.slice(i);
      const auto =
        /^<([a-zA-Z][a-zA-Z0-9+.-]{1,31}:[^\s<>]*)>/.exec(rest) ??
        /^<([^\s@<>\\]+@[a-zA-Z0-9.-]+)>/.exec(rest);
      if (auto) {
        flush();
        const href = auto[1].includes(":") ? auto[1] : `mailto:${auto[1]}`;
        nodes.push({ t: "link", href, c: [{ t: "text", v: auto[1] }] });
        i += auto[0].length;
        continue;
      }
      text += c; // raw HTML stays as text: the page never runs a guide's markup
      i++;
      continue;
    }
    if (c === "&") {
      const ent = /^&(#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});/.exec(
        src.slice(i),
      );
      if (ent) {
        const name = ent[1];
        const code =
          name[0] === "#"
            ? name[1] === "x" || name[1] === "X"
              ? parseInt(name.slice(2), 16)
              : parseInt(name.slice(1), 10)
            : -1;
        const ch =
          code >= 0
            ? code > 0 && code <= 0x10ffff
              ? String.fromCodePoint(code)
              : "�"
            : ENTITIES[name];
        if (ch !== undefined) {
          text += ch;
          i += ent[0].length;
          continue;
        }
      }
      text += c;
      i++;
      continue;
    }
    if (c === "*" || c === "_" || c === "~") {
      const run = new RegExp(`^\\${c}+`).exec(src.slice(i))![0];
      if (c === "~" && run.length > 2) {
        text += run;
        i += run.length;
        continue;
      }
      const prev = src[i - 1],
        next = src[i + run.length];
      const left = !isSpace(next) && (!isPunct(next) || isSpace(prev) || isPunct(prev));
      const right = !isSpace(prev) && (!isPunct(prev) || isSpace(next) || isPunct(next));
      const open = c === "_" ? left && (!right || isPunct(prev)) : left;
      const close = c === "_" ? right && (!left || isPunct(next)) : right;
      flush();
      nodes.push({ t: "delim", ch: c, n: run.length, orig: run.length, open, close });
      i += run.length;
      continue;
    }
    if (c === "!" && src[i + 1] === "[") {
      flush();
      nodes.push({ t: "bracket", image: true, active: true });
      i += 2;
      continue;
    }
    if (c === "[") {
      flush();
      nodes.push({ t: "bracket", image: false, active: true });
      i++;
      continue;
    }
    if (c === "]") {
      flush();
      let b = -1;
      for (let k = nodes.length - 1; k >= 0; k--)
        if (nodes[k].t === "bracket") {
          b = k;
          break;
        }
      const br = b >= 0 ? (nodes[b] as Bracket) : null;
      const tail = br?.active && src[i + 1] === "(" ? linkTail(src, i + 1) : null;
      if (!br || !tail) {
        if (br) nodes.splice(b, 1, { t: "text", v: br.image ? "![" : "[" });
        text += "]";
        i++;
        continue;
      }
      const kids = nodes.splice(b + 1);
      nodes.pop(); // the bracket
      emphasis(kids);
      const c2 = finish(kids);
      if (br.image)
        nodes.push({
          t: "img",
          src: tail.href,
          alt: plainText(c2),
          ...(tail.title ? { title: tail.title } : {}),
        });
      else {
        nodes.push({
          t: "link",
          href: tail.href,
          ...(tail.title ? { title: tail.title } : {}),
          c: c2,
        });
        for (const x of nodes) if (x.t === "bracket" && !x.image) x.active = false; // no link inside a link
      }
      i = tail.end;
      continue;
    }
    if (c === "\n") {
      const hard = / {2,}$/.test(text);
      text = text.replace(/ +$/, "");
      if (hard) {
        flush();
        nodes.push({ t: "br" });
      } else text += " ";
      i++;
      while (src[i] === " ") i++;
      continue;
    }
    if ((c === "h" || c === "w") && (i === 0 || /[\s*_~(]/.test(src[i - 1]))) {
      const m = /^(?:https?:\/\/|www\.)[^\s<]+/.exec(src.slice(i));
      if (m) {
        let url = m[0].replace(/[?!.,:*_~'"]+$/, "");
        while (
          url.endsWith(")") &&
          (url.match(/\(/g)?.length ?? 0) < (url.match(/\)/g)?.length ?? 0)
        )
          url = url.slice(0, -1).replace(/[?!.,:*_~'"]+$/, "");
        if (url.length > 7 && /[a-z0-9]/i.test(url.replace(/^(?:https?:\/\/|www\.)/, ""))) {
          flush();
          nodes.push({
            t: "link",
            href: url.startsWith("www.") ? `http://${url}` : url,
            c: [{ t: "text", v: url }],
          });
          i += url.length;
          continue;
        }
      }
    }
    text += c;
    i++;
  }
  flush();
  emphasis(nodes);
  return finish(nodes);
}

/** Where a run of exactly `n` backticks starts at or after `from`, or -1. */
function findRun(src: string, from: number, n: number): number {
  for (let k = from; k < src.length; k++) {
    if (src[k] !== "`") continue;
    let e = k;
    while (src[e] === "`") e++;
    if (e - k === n) return k;
    k = e;
  }
  return -1;
}

/** An inline link's `(destination "title")` starting at `(`, or null. */
function linkTail(src: string, at: number): { href: string; title?: string; end: number } | null {
  let k = at + 1;
  const ws = () => {
    while (k < src.length && /[ \t\n]/.test(src[k])) k++;
  };
  ws();
  let href = "";
  if (src[k] === "<") {
    const e = src.indexOf(">", k);
    if (e < 0 || src.slice(k + 1, e).includes("\n")) return null;
    href = src.slice(k + 1, e);
    k = e + 1;
  } else {
    let depth = 0;
    const s = k;
    while (k < src.length && !/[\s]/.test(src[k])) {
      if (src[k] === "\\" && k + 1 < src.length) {
        k += 2;
        continue;
      }
      if (src[k] === "(") depth++;
      else if (src[k] === ")") {
        if (depth === 0) break;
        depth--;
      }
      k++;
    }
    href = src.slice(s, k);
  }
  const before = k;
  ws();
  let title: string | undefined;
  const q = src[k];
  if (k > before && (q === '"' || q === "'" || q === "(")) {
    const close = q === "(" ? ")" : q;
    const e = src.indexOf(close, k + 1);
    if (e < 0) return null;
    title = src.slice(k + 1, e);
    k = e + 1;
    ws();
  }
  if (src[k] !== ")") return null;
  return { href: unescape(href), title: title && unescape(title), end: k + 1 };
}

const unescape = (s: string) => s.replace(/\\([!-/:-@[-`{-~])/g, "$1");

/** CommonMark's emphasis: each closer, left to right, takes the nearest opener of its kind. */
function emphasis(nodes: Node[]): void {
  let from = 0;
  for (;;) {
    let closer = -1;
    for (let k = from; k < nodes.length; k++) {
      const d = nodes[k];
      if (d.t === "delim" && d.close && d.n > 0) {
        closer = k;
        break;
      }
    }
    if (closer < 0) return;
    const cd = nodes[closer] as Delim;
    let opener = -1;
    for (let k = closer - 1; k >= 0; k--) {
      const d = nodes[k];
      if (d.t !== "delim" || d.ch !== cd.ch || !d.open || d.n === 0) continue;
      if (cd.ch === "~") {
        if (d.n === cd.n) {
          opener = k;
          break;
        }
        continue;
      }
      if (
        (d.close || cd.open) &&
        (d.orig + cd.orig) % 3 === 0 &&
        !(d.orig % 3 === 0 && cd.orig % 3 === 0)
      )
        continue;
      opener = k;
      break;
    }
    if (opener < 0) {
      cd.close = false;
      from = closer + 1;
      continue;
    }
    const od = nodes[opener] as Delim;
    const use = cd.ch === "~" ? cd.n : od.n >= 2 && cd.n >= 2 ? 2 : 1;
    const inner = nodes.splice(opener + 1, closer - opener - 1);
    nodes.splice(opener + 1, 0, {
      t: cd.ch === "~" ? "del" : use === 2 ? "strong" : "em",
      c: finish(inner),
    });
    od.n -= use;
    cd.n -= use;
    let at = opener + 2; // the closer, now
    if (od.n === 0) {
      nodes.splice(opener, 1);
      at--;
    }
    if (cd.n === 0) nodes.splice(at, 1);
    from = at;
  }
}

/** The tree's inlines: delimiters and brackets left unmatched read as their characters. */
function finish(nodes: Node[]): Inline[] {
  const out: Inline[] = [];
  for (const x of nodes) {
    const v =
      x.t === "delim" ? x.ch.repeat(x.n) : x.t === "bracket" ? (x.image ? "![" : "[") : null;
    const node: Inline | null = v === null ? (x as Inline) : v ? { t: "text", v } : null;
    if (!node) continue;
    const last = out[out.length - 1];
    if (node.t === "text" && last?.t === "text")
      out[out.length - 1] = { t: "text", v: last.v + node.v };
    else out.push(node);
  }
  return out;
}
