import { useState, type CSSProperties } from "react";
import {
  ArrowUpRight,
  Check,
  ClipboardCopy,
  FileCheck2,
  PackageCheck,
  ShieldCheck,
} from "lucide-react";
import { Brand, Feedback } from "../../packages/ui/common";
import {
  base,
  post,
  publicServices,
  stamp,
  useAction,
  useData,
  type Service,
} from "../../packages/ui/api";
import { Illustration } from "../web/Illustration";
import "./guide.css";

export const channels = {
  site: "本站",
  article: "图文",
  poster: "海报",
  video: "短视频",
  store: "店铺",
};
export type Channel = keyof typeof channels;
export const tones = ["#3548ca", "#067360", "#7643b8", "#9b5018", "#2059a8"];
export function guideUrl(key: string, channel: Channel = "site") {
  return (
    location.origin +
    base +
    "guide/" +
    key +
    "/" +
    (channel === "site" ? "" : "?from=" + channel)
  );
}
export type Listing = { service: string; enabled: boolean; shop: string };

const questions: Record<string, string[]> = {
  manual: [
    "涉及多个使用角色时，如何划分说明书范围？",
    "操作步骤和预期结果需要写到什么程度？",
    "每一步的截图该保留哪些内容、遮盖哪些信息？",
  ],
  software: [
    "程序和文档要准备哪个版本？",
    "怎样说明权利归属和 AI 参与情况？",
    "哪些材料需要本人确认或签署？",
  ],
  works: [
    "作品版本和署名怎么核对？",
    "创作过程需要保留哪些材料？",
    "合作或改编的作品需要哪些授权？",
  ],
  acceptance: [
    "项目版本和变更条款如何对应？",
    "可以按合同约定选择哪些文档？",
    "缺少实测证据的条款怎样记录？",
  ],
  app: [
    "同一版本的图标和截图有什么要求？",
    "所选市场需要哪些测试路径？",
    "怎样列出权限、SDK 和数据用途？",
  ],
};

export function Guide({ item }: { item: Service }) {
  const index = publicServices.indexOf(item);
  const channel = new URLSearchParams(location.search).get("from") as Channel;
  const [ready, mark] = useState<number[]>([]);
  const listing = useData<Listing>("/public/guides/" + item.id, 60000);
  const [inquiry, save] = useState<{ code: string; expires: number }>();
  const action = useAction();
  const missing = questions[item.id].filter((_, i) => !ready.includes(i));
  const shop = listing.data?.shop;
  const brief =
    "您好，我想咨询" +
    item.name +
    "。" +
    (missing.length ? missing.join("") : "我已按清单自查，想确认办理条件。") +
    "我希望了解的交付内容是" +
    item.outcome +
    "。" +
    (inquiry ? " 咨询号 " + inquiry.code : "");
  return (
    <div
      className="live pre-sale"
      style={{ "--tone": tones[index] } as CSSProperties}
    >
      <header className="mast">
        <div className="container between">
          <Brand />
          <a className="link" href={base + "#access"}>
            已有服务码，去办理
            <ArrowUpRight size={18} />
          </a>
        </div>
      </header>
      <main className="container">
        <section className="guide-intro enter">
          <div>
            <div className="overline">
              <span />
              办理前自查
            </div>
            <h1>{item.name}</h1>
            <p>{item.description}</p>
          </div>
          <div className="guide-art">
            <Illustration index={index} />
          </div>
        </section>
        <div className="guide-layout">
          <section className="pre-check">
            <div className="between">
              <h2>资料准备好了吗？</h2>
              <strong aria-live="polite">
                {ready.length} / {item.checks.length}
              </strong>
            </div>
            <div className="pre-meter" aria-hidden="true">
              <span
                style={{
                  transform:
                    "scaleX(" + ready.length / item.checks.length + ")",
                }}
              />
            </div>
            <p className="muted">勾选已经完成的项目，只在当前页面保存。</p>
            <fieldset aria-label="资料自查">
              {item.checks.map((q, i) => (
                <label key={q}>
                  <input
                    type="checkbox"
                    checked={ready.includes(i)}
                    onChange={(e) =>
                      mark(
                        e.target.checked
                          ? [...ready, i]
                          : ready.filter((n) => n !== i),
                      )
                    }
                  />
                  <span>{q}</span>
                </label>
              ))}
            </fieldset>
            <div className="check-note" aria-live="polite">
              <FileCheck2 size={20} />
              {!missing.length
                ? "三项已自查。具体办理条件请向店铺核实。"
                : !ready.length
                  ? "不确定的项目可以留空，咨询时会列出来。"
                  : "还有 " +
                    missing.length +
                    " 项需要核实。可以一并向店铺咨询。"}
            </div>
          </section>
          <aside className="pre-details">
            <h2>需要提供</h2>
            <ul>
              {item.materials.map((m) => (
                <li key={m}>
                  <Check size={17} />
                  {m}
                </li>
              ))}
            </ul>
            <div className="pre-output">
              <h3>
                <PackageCheck size={20} />
                最终交付
              </h3>
              <strong>{item.outcome}</strong>
              <p>{item.limitation}</p>
            </div>
          </aside>
        </div>
        <section className="pre-contact stack">
          <h2>下单前，先问清楚</h2>
          <p className="muted">
            可把下面的咨询内容复制到原店铺会话。无需在这里上传文件或留下联系方式。
          </p>
          <p className="brief">{brief}</p>
          {inquiry && (
            <p role="status">
              咨询号有效至 {stamp(inquiry.expires)}
              ，请自行保存。它不能用于核销或领取结果。
            </p>
          )}
          <div className="row">
            <button
              className="btn primary"
              disabled={action.busy}
              onClick={() =>
                action.run(
                  () => navigator.clipboard.writeText(brief),
                  "咨询内容已复制，请粘贴到原店铺会话。",
                )
              }
            >
              <ClipboardCopy size={17} />
              复制咨询内容
            </button>
            {listing.data?.enabled && !inquiry && (
              <button
                className="btn secondary"
                disabled={action.busy}
                onClick={() =>
                  action.run(async () =>
                    save(
                      await post("/public/guides/" + item.id + "/inquiries", {
                        channel: Object.hasOwn(channels, channel)
                          ? channel
                          : "site",
                        consent: true,
                      }),
                    ),
                  )
                }
              >
                生成匿名咨询号
              </button>
            )}
            {shop && (
              <a
                className="link"
                target="_blank"
                rel="noreferrer noopener"
                href={shop}
              >
                前往店铺 · {new URL(shop).hostname} <ArrowUpRight size={16} />
              </a>
            )}
          </div>
          <Feedback
            {...action}
            error={action.error || listing.error}
            retry={listing.error ? () => listing.reload() : undefined}
          />
          {listing.data && !listing.data.enabled && (
            <p className="feedback">
              这项服务暂缓新接单，已有服务码可回首页查询。
            </p>
          )}
          <small>
            <ShieldCheck size={16} />
            仅在生成咨询号时记录服务、渠道和时间，7
            天内可用于原订单关联。不会发送勾选内容或替你下单。
          </small>
        </section>
        <nav className="pre-links" aria-label="查看其他服务">
          <strong>其他服务</strong>
          {publicServices
            .filter((s) => s.id !== item.id)
            .map((s) => (
              <a href={guideUrl(s.id)} key={s.id}>
                {s.short}
                <ArrowUpRight size={15} />
              </a>
            ))}
        </nav>
      </main>
    </div>
  );
}
