import { useState, type ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Check, Copy, FileCode, ArrowSquareOut } from '@phosphor-icons/react';

interface MarkdownViewProps {
  content: string;
  compact?: boolean;
  onCopyPath?: (localPath: string) => void;
}

function decodeFileUrl(href: string): string {
  try {
    let raw = href.replace(/^file:\/+/i, '');
    // Restore Windows drive letter (e:/foo -> E:\foo) or POSIX leading slash
    raw = decodeURIComponent(raw);
    if (/^[a-zA-Z]:\//.test(raw)) {
      return raw.replace(/\//g, '\\');
    }
    if (!raw.startsWith('/')) raw = '/' + raw;
    return raw;
  } catch {
    return href;
  }
}

function CodeBlock({ language, code }: { language: string; code: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // ignore
    }
  };

  return (
    <div className="my-3 rounded-xl overflow-hidden border border-[var(--border-subtle)] bg-[#0f172a] text-slate-100 shadow-2xs">
      <div className="px-3.5 py-1.5 bg-white/[0.05] border-b border-white/[0.08] flex items-center justify-between text-[11px] font-mono text-slate-400">
        <span className="lowercase">{language || 'code'}</span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md hover:bg-white/10 text-slate-300 hover:text-white transition"
        >
          {copied ? <Check size={12} className="text-emerald-400" /> : <Copy size={12} />}
          <span>{copied ? '已复制' : '复制'}</span>
        </button>
      </div>
      <pre className="p-3.5 overflow-x-auto text-[12.5px] leading-[1.6] font-mono text-slate-100 m-0">
        <code>{code}</code>
      </pre>
    </div>
  );
}

function FileChip({
  href,
  children,
  onCopyPath,
}: {
  href: string;
  children: ReactNode;
  onCopyPath?: (localPath: string) => void;
}) {
  const [copied, setCopied] = useState(false);
  const localPath = decodeFileUrl(href);

  const handleClick = async (e: React.MouseEvent) => {
    e.preventDefault();
    try {
      await navigator.clipboard.writeText(localPath);
      setCopied(true);
      onCopyPath?.(localPath);
      setTimeout(() => setCopied(false), 1400);
    } catch {
      // ignore
    }
  };

  return (
    <button
      type="button"
      onClick={handleClick}
      title={`点击复制路径：${localPath}`}
      className="inline-flex items-center gap-1 px-1.5 py-0.5 mx-0.5 rounded-md align-baseline font-mono text-[12px] bg-sky-500/10 text-sky-700 dark:text-sky-300 border border-sky-500/20 hover:bg-sky-500/18 hover:border-sky-500/35 transition cursor-pointer"
    >
      {copied ? (
        <Check size={11} className="text-emerald-500 shrink-0" />
      ) : (
        <FileCode size={11} weight="duotone" className="shrink-0 opacity-85" />
      )}
      <span className="truncate max-w-[340px]">{children}</span>
    </button>
  );
}

function cleanTranscriptText(raw: string): string {
  let s = String(raw || '').trim();
  // Strip raw Antigravity wrapper tags if present in older logs
  const userReqMatch = s.match(/<USER_REQUEST>\s*([\s\S]*?)\s*<\/USER_REQUEST>/);
  if (userReqMatch) {
    s = userReqMatch[1].trim();
  }
  s = s.replace(/<ADDITIONAL_METADATA>[\s\S]*?<\/ADDITIONAL_METADATA>/g, '').trim();
  return s;
}

export function MarkdownView({ content, compact = false, onCopyPath }: MarkdownViewProps) {
  const cleaned = cleanTranscriptText(content);
  if (!cleaned) return null;

  return (
    <div
      className={`harness-md max-w-none break-words text-[var(--ink-primary)] ${
        compact ? 'text-[12.5px] leading-[1.65]' : 'text-[13.5px] leading-[1.72]'
      }`}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        urlTransform={(url) => url}
        components={{
          h1: ({ children }) => (
            <h1 className="text-[17px] font-bold tracking-tight text-[var(--ink-primary)] mt-5 mb-2.5 pb-1.5 border-b border-[var(--border-subtle)] first:mt-0">
              {children}
            </h1>
          ),
          h2: ({ children }) => (
            <h2 className="text-[15.5px] font-bold tracking-tight text-[var(--ink-primary)] mt-5 mb-2 pb-1 border-b border-[var(--border-subtle)]/70 first:mt-0">
              {children}
            </h2>
          ),
          h3: ({ children }) => (
            <h3 className="text-[14px] font-semibold tracking-tight text-[var(--ink-primary)] mt-4 mb-1.5 first:mt-0">
              {children}
            </h3>
          ),
          h4: ({ children }) => (
            <h4 className="text-[13px] font-semibold text-[var(--ink-secondary)] mt-3 mb-1 first:mt-0">
              {children}
            </h4>
          ),
          p: ({ children }) => <p className="my-2 first:mt-0 last:mb-0">{children}</p>,
          ul: ({ children }) => (
            <ul className="my-2 pl-5 list-disc space-y-1 marker:text-[var(--ink-muted)]">{children}</ul>
          ),
          ol: ({ children }) => (
            <ol className="my-2 pl-5 list-decimal space-y-1 marker:text-[var(--ink-muted)] marker:font-mono marker:text-[12px]">
              {children}
            </ol>
          ),
          li: ({ children }) => <li className="pl-0.5">{children}</li>,
          blockquote: ({ children }) => (
            <blockquote className="my-3 pl-3.5 pr-3 py-2 rounded-r-xl border-l-[3px] border-sky-500/60 bg-[var(--bg-subtle)]/65 text-[var(--ink-secondary)] text-[13px]">
              {children}
            </blockquote>
          ),
          hr: () => <hr className="my-4 border-[var(--border-subtle)]" />,
          strong: ({ children }) => <strong className="font-semibold text-[var(--ink-primary)]">{children}</strong>,
          em: ({ children }) => <em className="italic text-[var(--ink-secondary)]">{children}</em>,
          del: ({ children }) => <del className="line-through text-[var(--ink-muted)]">{children}</del>,
          table: ({ children }) => (
            <div className="my-3 overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
              <table className="w-full border-collapse text-left text-[12.5px]">{children}</table>
            </div>
          ),
          thead: ({ children }) => (
            <thead className="bg-[var(--bg-subtle)]/80 border-b border-[var(--border-subtle)] text-[11.5px] font-semibold text-[var(--ink-secondary)]">
              {children}
            </thead>
          ),
          tbody: ({ children }) => <tbody className="divide-y divide-[var(--border-subtle)]/70">{children}</tbody>,
          tr: ({ children }) => <tr className="hover:bg-[var(--bg-subtle)]/35 transition-colors">{children}</tr>,
          th: ({ children }) => <th className="px-3 py-2 font-semibold whitespace-nowrap">{children}</th>,
          td: ({ children }) => <td className="px-3 py-2 align-top leading-relaxed">{children}</td>,
          a: ({ href, children }) => {
            const url = String(href || '');
            if (/^file:/i.test(url)) {
              return (
                <FileChip href={url} onCopyPath={onCopyPath}>
                  {children}
                </FileChip>
              );
            }
            if (/^https?:\/\//i.test(url)) {
              return (
                <a
                  href={url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-0.5 text-sky-600 dark:text-sky-400 hover:underline break-all"
                >
                  <span>{children}</span>
                  <ArrowSquareOut size={11} className="shrink-0 opacity-75" />
                </a>
              );
            }
            return <span className="text-sky-600 dark:text-sky-400">{children}</span>;
          },
          pre: ({ children }) => <>{children}</>,
          code: ({ className, children, ...rest }) => {
            const match = /language-([\w+-]+)/.exec(className || '');
            const text = String(children ?? '').replace(/\n$/, '');
            const isBlock = Boolean(match) || text.includes('\n');
            if (isBlock) {
              return <CodeBlock language={match?.[1] || ''} code={text} />;
            }
            return (
              <code
                {...rest}
                className="px-1.5 py-0.5 mx-0.5 rounded-md bg-[var(--bg-subtle)] border border-[var(--border-subtle)]/80 font-mono text-[12px] text-[var(--ink-primary)]"
              >
                {children}
              </code>
            );
          },
        }}
      >
        {cleaned}
      </ReactMarkdown>
    </div>
  );
}
