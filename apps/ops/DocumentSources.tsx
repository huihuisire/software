import { ArrowUpRight, BookOpenCheck, FileText } from "lucide-react";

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

function sourceLink(value: string) {
  try {
    const url = new URL(value);
    if (url.protocol === "https:" && !url.username && !url.password)
      return url.href;
  } catch {
    // A historic caption remains readable even if its URL cannot be used.
  }
}

export function DocumentSources({ reference }: { reference: Reference }) {
  const entries = Object.entries(reference.sources).sort(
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
      <ul>
        {entries.map(([key, entry]) => {
          const url = sourceLink(entry.url);
          return (
            <li
              key={key}
              className={entry.type === "公开案例" ? "case-source" : ""}
            >
              <div>
                <span>{entry.type}</span>
                {entry.date && <time>{entry.date}</time>}
              </div>
              {url ? (
                <a
                  href={url}
                  target="_blank"
                  rel="noopener noreferrer"
                  referrerPolicy="no-referrer"
                >
                  {entry.name}
                  <ArrowUpRight size={16} aria-label="在新窗口打开" />
                </a>
              ) : (
                <strong>{entry.name}</strong>
              )}
              <p>{entry.note}</p>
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
