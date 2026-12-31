import { useRef, useState } from "react";
import {
  ArrowUpRight,
  BookOpenCheck,
  ChevronRight,
  FileText,
  Search,
  X,
} from "lucide-react";

interface Source {
  name: string;
  type: string;
  date: string | null;
  note: string;
  url: string;
}
export interface Reference {
  version: string;
  checked: string;
  sources: Record<string, Source>;
}
export interface Topics {
  labels: string[];
  tip?: string;
  files?: string[];
}

function sourceLink(value: string) {
  try {
    const url = new URL(value);
    if (url.protocol === "https:" && !url.username && !url.password)
      return url.href;
  } catch {
    // A historic caption remains readable even if its URL cannot be used.
  }
}

function highlight(text: string, term: string) {
  const index = term ? text.toLowerCase().indexOf(term) : -1;
  if (index < 0) return text;
  return (
    <>
      {text.slice(0, index)}
      <mark>{text.slice(index, index + term.length)}</mark>
      {text.slice(index + term.length)}
    </>
  );
}

function within(topics: Topics | undefined, term: string) {
  return (
    !!term &&
    !!topics &&
    [...topics.labels, topics.tip, ...(topics.files ?? [])].some((value) =>
      value?.toLowerCase().includes(term),
    )
  );
}

function SourceDetails({ topics, term }: { topics: Topics; term: string }) {
  return (
    <details key={term} className="source-details" open={within(topics, term)}>
      <summary>
        <ChevronRight size={16} aria-hidden />
        核对范围 · {topics.labels.length} 个段落
        {topics.files && ` · ${topics.files.length} 份附件`}
      </summary>
      <div>
        {topics.labels.map((label) => (
          <p key={label}>{highlight(label, term)}</p>
        ))}
        {topics.tip && (
          <p className="topic-tip">{highlight(topics.tip, term)}</p>
        )}
        {topics.files && (
          <p className="topic-files">
            官网附件　{highlight(topics.files.join("、"), term)}
          </p>
        )}
      </div>
    </details>
  );
}

export function DocumentSources({
  reference,
  topics,
}: {
  reference: Reference;
  topics?: Record<string, Topics>;
}) {
  const [query, setQuery] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const term = query.trim().toLowerCase();
  const entries = Object.entries(reference.sources)
    .filter(
      ([key, entry]) =>
        !term ||
        within(topics?.[key], term) ||
        [entry.name, entry.date, entry.type, entry.note].some((value) =>
          value?.toLowerCase().includes(term),
        ),
    )
    .sort(
      ([, a], [, b]) =>
        Number(a.type === "公开案例") - Number(b.type === "公开案例"),
    );
  return (
    <section className="document-sources" aria-label="本单文档依据">
      <div className="reference-date">
        <BookOpenCheck size={18} aria-hidden />
        <span>
          核对于 <time>{reference.checked}</time>
        </span>
        <code>{reference.version}</code>
      </div>
      <div className="reference-filter">
        <Search size={17} aria-hidden />
        <input
          ref={input}
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={topics ? "查条款、关键词或日期" : "查标题、关键词或日期"}
          aria-label="检索本单依据"
          autoComplete="off"
        />
        {query && (
          <button
            type="button"
            aria-label="清空依据检索"
            onClick={() => {
              setQuery("");
              input.current?.focus();
            }}
          >
            <X size={17} aria-hidden />
          </button>
        )}
        <output aria-live="polite">{entries.length} 条来源</output>
      </div>
      {!topics && (
        <p className="reference-tip">
          本单没有匹配的分段索引，请按锁定版本核对原文。
        </p>
      )}
      {!entries.length && (
        <p className="reference-empty">本单依据中没有匹配项，请更换关键词。</p>
      )}
      <ul>
        {entries.map(([key, entry]) => {
          const url = sourceLink(entry.url);
          const item = topics?.[key];
          return (
            <li
              key={key}
              className={entry.type === "公开案例" ? "case-source" : ""}
            >
              <div>
                <span>{highlight(entry.type, term)}</span>
                {entry.date && (
                  <time dateTime={entry.date}>
                    {highlight(entry.date, term)}
                  </time>
                )}
              </div>
              {url ? (
                <a
                  href={url}
                  target="_blank"
                  rel="noopener noreferrer"
                  referrerPolicy="no-referrer"
                >
                  {highlight(entry.name, term)}
                  <ArrowUpRight size={16} aria-label="在新窗口打开" />
                </a>
              ) : (
                <strong>{highlight(entry.name, term)}</strong>
              )}
              <p>{highlight(entry.note, term)}</p>
              {item && <SourceDetails topics={item} term={term} />}
            </li>
          );
        })}
      </ul>
      <p className="reference-tip">
        <FileText size={16} aria-hidden />
        公开案例仅供对照。办理前请核实当前受理要求和本单授权。
      </p>
    </section>
  );
}
