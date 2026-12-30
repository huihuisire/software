import { useData } from "../../packages/ui/api";
import { Feedback } from "../../packages/ui/common";
interface Guide {
  id: string;
  service: string;
  kind: string;
  title: string;
  body: string;
}
export function Guides({ promotion = false }: { promotion?: boolean }) {
  const feed = useData<Guide[]>(
    promotion ? "/me/promotions" : "/public/guides",
  );
  if (feed.error)
    return <Feedback error={feed.error} retry={() => feed.reload()} />;
  if (!feed.data?.length) return null;
  return (
    <section className={promotion ? "stack" : "container guides"}>
      <h2>{promotion ? "已订阅的推广" : "服务指南"}</h2>
      {feed.data.map((m) => (
        <details key={m.id}>
          <summary>
            {m.title}　{m.kind}
          </summary>
          <p>{m.body}</p>
          <a
            className="link"
            href={"/check?service=" + m.service + "&source=" + m.id}
          >
            去做资料自查
          </a>
        </details>
      ))}
    </section>
  );
}
