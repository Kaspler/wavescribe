// A guide drawn from its Markdown tree (markdown.ts): headings one level under the page's own,
// with the anchors the contents use; links as links.ts says (Help, plain text, or the internet in
// a new tab, marked); code with a Copy button; tables that scroll sideways on a phone.
import { Fragment, type ReactNode } from "react";
import { Icon } from "../components/Icon";
import { Button, toast } from "../components/ui";
import { type Block, type Inline } from "./markdown";
import { type GuideInfo, imageSrc, linkTarget } from "./links";

/** The DOM id of a guide's heading: prefixed, so a heading called "main" can't take the page's. */
export const headingDomId = (anchor: string) => `g-${anchor}`;

export type DocCtx = { here: string; guides: GuideInfo[]; anchors: Map<Block, string> };

export const WEB_HINT = "On the internet: opens in a new tab, and needs a connection";

export function Blocks({
  blocks,
  ctx,
  tight = false,
}: {
  blocks: Block[];
  ctx: DocCtx;
  tight?: boolean;
}) {
  return (
    <>
      {blocks.map((b, k) => (
        <BlockView key={k} b={b} ctx={ctx} tight={tight} />
      ))}
    </>
  );
}

function BlockView({ b, ctx, tight }: { b: Block; ctx: DocCtx; tight: boolean }) {
  switch (b.t) {
    case "h": {
      const Tag = `h${Math.min(b.level + 1, 6)}` as "h2";
      const anchor = ctx.anchors.get(b) ?? b.id;
      return (
        <Tag
          id={headingDomId(anchor)}
          data-anchor={anchor}
          tabIndex={-1}
          className={`help-h help-h${b.level}`}
        >
          <Inlines c={b.c} ctx={ctx} />
        </Tag>
      );
    }
    case "p":
      return tight ? (
        <>
          <Inlines c={b.c} ctx={ctx} />{" "}
        </>
      ) : (
        <p>
          <Inlines c={b.c} ctx={ctx} />
        </p>
      );
    case "code":
      return <Code v={b.v} lang={b.lang} />;
    case "quote":
      return (
        <blockquote>
          <Blocks blocks={b.c} ctx={ctx} />
        </blockquote>
      );
    case "list": {
      const items = b.items.map((it, k) => (
        <li key={k}>
          <Blocks blocks={it} ctx={ctx} tight={!b.loose} />
        </li>
      ));
      return b.ordered ? (
        <ol start={b.start === 1 ? undefined : b.start}>{items}</ol>
      ) : (
        <ul>{items}</ul>
      );
    }
    case "table":
      return (
        <div className="help-table" tabIndex={0}>
          <table>
            <thead>
              <tr>
                {b.head.map((c, k) => (
                  <th key={k} style={b.align[k] ? { textAlign: b.align[k]! } : undefined}>
                    <Inlines c={c} ctx={ctx} />
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {b.rows.map((r, j) => (
                <tr key={j}>
                  {r.map((c, k) => (
                    <td key={k} style={b.align[k] ? { textAlign: b.align[k]! } : undefined}>
                      <Inlines c={c} ctx={ctx} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "hr":
      return <hr />;
  }
}

function Code({ v, lang }: { v: string; lang: string }) {
  const copy = () => {
    const done = () => toast("Copied");
    const failed = () => toast("Couldn't copy: select it and copy by hand", true);
    if (navigator.clipboard) navigator.clipboard.writeText(v).then(done, failed);
    else failed();
  };
  return (
    <div className="help-code">
      <pre data-lang={lang || undefined}>
        <code>{v}</code>
      </pre>
      <Button size="sm" variant="ghost" icon="copy" className="help-copy" onClick={copy}>
        Copy
      </Button>
    </div>
  );
}

export function Inlines({
  c,
  ctx,
  inLink = false,
}: {
  c: Inline[];
  ctx: DocCtx;
  inLink?: boolean;
}) {
  return (
    <>
      {c.map((x, k) => (
        <Fragment key={k}>{inlineView(x, ctx, inLink)}</Fragment>
      ))}
    </>
  );
}

function inlineView(x: Inline, ctx: DocCtx, inLink: boolean): ReactNode {
  switch (x.t) {
    case "text":
      return x.v;
    case "code":
      return <code>{x.v}</code>;
    case "em":
      return (
        <em>
          <Inlines c={x.c} ctx={ctx} inLink={inLink} />
        </em>
      );
    case "strong":
      return (
        <strong>
          <Inlines c={x.c} ctx={ctx} inLink={inLink} />
        </strong>
      );
    case "del":
      return (
        <del>
          <Inlines c={x.c} ctx={ctx} inLink={inLink} />
        </del>
      );
    case "br":
      return <br />;
    case "img": {
      const src = imageSrc(x.src, ctx.here);
      if (src)
        return <img className="help-img" src={src} alt={x.alt} title={x.title} loading="lazy" />;
      return x.alt ? (
        <Link href={x.src} ctx={ctx} inLink={inLink}>
          {x.alt}
        </Link>
      ) : null;
    }
    case "link":
      return (
        <Link href={x.href} title={x.title} ctx={ctx} inLink={inLink}>
          <Inlines c={x.c} ctx={ctx} inLink />
        </Link>
      );
  }
}

function Link({
  href,
  title,
  ctx,
  inLink,
  children,
}: {
  href: string;
  title?: string;
  ctx: DocCtx;
  inLink: boolean;
  children: ReactNode;
}) {
  if (inLink) return <>{children}</>; // a link inside a link reads as its words
  const to = linkTarget(href, ctx.here, ctx.guides);
  switch (to.kind) {
    case "page":
      return (
        <a href={to.hash} title={title}>
          {children}
        </a>
      );
    case "machine":
      return (
        <a href={to.url} title={title} target="_blank" rel="noreferrer">
          {children}
        </a>
      );
    case "web":
      return (
        <a className="help-web" href={to.url} title={WEB_HINT} target="_blank" rel="noreferrer">
          {/* the mark leads, so a line never breaks between it and the words after the link */}
          <Icon name="globe" />
          {children}
          <span className="sr-only"> (on the internet, opens in a new tab)</span>
        </a>
      );
    case "none":
      return <>{children}</>;
  }
}
