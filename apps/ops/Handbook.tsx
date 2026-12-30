import { ArrowUpRight } from "lucide-react";
import { useState } from "react";
import guides from "../../packages/contracts/runbook.json";
import { useSession } from "../../packages/ui/api";
import { Empty } from "./controls";

export function Handbook() {
  const me = useSession()!;
  const [query, filter] = useState("");
  const topics = guides.filter(
    (g) =>
      (me.role === "admin" || g.roles.includes(me.role)) &&
      [g.title, g.place, g.stop, ...g.steps].join(" ").includes(query.trim()),
  );
  return (
    <>
      <div className="page-title">
        <h1>处理指引</h1>
        <p>按当前账号显示可办理的事项。仅使用本机合成数据。</p>
      </div>
      <section className="sheet">
        <div className="filters">
          <input
            aria-label="搜索指引"
            type="search"
            value={query}
            placeholder="输入补件、退款、任务失败等"
            onChange={(e) => filter(e.target.value)}
          />
        </div>
        {!topics.length && <Empty>没有匹配的处理指引，请更换关键词。</Empty>}
        {topics.map((t) => (
          <details key={t.title} className="entry guide-topic">
            <summary>{t.title}</summary>
            <div className="stack">
              <ol>
                {t.steps.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ol>
              <p className="note caution">{t.stop}</p>
              <a className="link" href={"/ops/" + t.path}>
                打开{t.place}
                <ArrowUpRight size={16} />
              </a>
            </div>
          </details>
        ))}
      </section>
    </>
  );
}
