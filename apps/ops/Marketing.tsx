import { useEffect, useRef, useState } from "react";
import { CalendarClock, Download } from "lucide-react";
import {
  byId,
  download,
  post,
  publicServices,
  stamp,
  useAction,
  useData,
} from "../../packages/ui/api";
import topics from "../../packages/contracts/topics.json";
import { Topics, type TopicFilter, type TopicReport } from "./Topics";
import { Feedback, Loading } from "../../packages/ui/common";
import { Approve, Empty, Flag, Reload, type Update } from "./controls";

interface Material {
  id: string;
  kind: string;
  title: string;
  body: string;
  basis: string;
  status: string;
  approved_by?: string;
  expires: number;
  template: string;
  interest_count: number | null;
}
interface Publication {
  id: string;
  title: string;
  material: string;
  kind: string;
  channel: string;
  target: string;
  zone: string;
  due: number;
  state: string;
  receipt?: string;
  error?: string;
}
interface Channel {
  id: string;
  enabled: number;
  permitted: string;
  expires: number;
  zone: string;
}
interface Lead {
  id: string;
  deadline: string;
  service: string;
  readiness: string;
  basis: string;
  created: number;
  state: string;
  conversions: number;
  ticket?: string;
}

function ExportButton({ id }: { id: string }) {
  const op = useAction();
  return (
    <>
      <button
        className="btn secondary"
        disabled={op.busy}
        onClick={() =>
          op.run(
            () => download("/ops/materials/" + id + "/export", id + ".json"),
            "素材已导出",
          )
        }
      >
        <Download size={16} />
        导出
      </button>
      <Feedback {...op} />
    </>
  );
}
function Plan({ item, done }: { item: Material; done: Update }) {
  const [channel, choose] = useState("本站");
  const [due, set] = useState("");
  const [target, pick] = useState("甲");
  return (
    <Approve
      label="计划发布"
      subject={item.title}
      impact="本站按北京时间发布。外部渠道未授权时只生成待导出清单。可在发布日历中撤回。"
      done={done}
      action={(reason) =>
        post("/ops/publications", {
          material: item.id,
          reason,
          channel,
          target: channel === "站内营销" ? target : "",
          due: due ? Date.parse(due + ":00+08:00") : Date.now(),
        })
      }
    >
      <label>
        发布渠道
        <select value={channel} onChange={(e) => choose(e.target.value)}>
          {["本站", "站内营销", "图文平台", "短视频平台"].map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
      </label>
      {channel === "站内营销" && (
        <label>
          已同意的演练对象
          <select value={target} onChange={(e) => pick(e.target.value)}>
            <option>甲</option>
            <option>乙</option>
          </select>
        </label>
      )}
      <label>
        北京时间（留空立即排期）
        <input
          type="datetime-local"
          value={due}
          onChange={(e) => set(e.target.value)}
        />
      </label>
    </Approve>
  );
}
function ReceiptReview({ item, done }: { item: Publication; done: Update }) {
  const [state, choose] = useState("");
  const [receipt, fill] = useState("");
  const [lookup, confirm] = useState(false);
  return (
    <Approve
      label="核对发布回执"
      subject={item.title + " / " + item.channel}
      impact="仅登记已查询的演练渠道结果。确认发布需核对回执号。未查询到明确结果时，保持回执未知，禁止重发。"
      action={(reason) =>
        post("/ops/publications/" + item.id + "/receipt", {
          reason,
          state,
          lookup,
          receipt: state === "published" ? receipt : null,
        })
      }
      done={done}
    >
      <label>
        发布结果
        <select required value={state} onChange={(e) => choose(e.target.value)}>
          <option value="">请选择核对结果</option>
          <option value="unknown">回执未知</option>
          <option value="sent">已发送</option>
          <option value="published">已确认发布</option>
          <option value="failed">未发布</option>
        </select>
      </label>
      {state === "published" && (
        <label>
          演练回执号
          <input
            required
            pattern="DEMO-[a-zA-Z0-9_\-]{3,64}"
            value={receipt}
            placeholder="DEMO-…"
            onChange={(e) => fill(e.target.value)}
          />
        </label>
      )}
      <label className="check">
        <input
          type="checkbox"
          checked={lookup}
          required
          onChange={(e) => confirm(e.target.checked)}
        />
        已按原记录查询演练渠道
      </label>
    </Approve>
  );
}
export function Marketing() {
  const [tab, go] = useState("素材库");
  const [id, pick] = useState("manual");
  const [source, set] = useState("prepare");
  const [filter, setFilter] = useState<TopicFilter>();
  const narrowed = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (filter) narrowed.current?.focus();
  }, [filter]);
  const materials = useData<Material[]>(
    filter
      ? "/ops/materials?service=" + filter.service + "&topic=" + filter.topic
      : "/ops/materials",
    tab === "素材库" ? 8000 : 0,
  );
  const report = useData<TopicReport>(
    tab === "咨询选题" ? "/ops/topics" : null,
    6000,
  );
  const pubs = useData<Publication[]>("/ops/publications", 8000);
  const channels = useData<Channel[]>("/ops/channels");
  const leads = useData<Lead[]>("/ops/leads", 12000);
  const data = (
    {
      素材库: materials,
      咨询选题: report,
      发布日历: pubs,
      渠道权限: channels,
      售前转接: leads,
    } as const
  )[tab as "素材库" | "咨询选题" | "发布日历" | "渠道权限" | "售前转接"];
  return (
    <>
      <div className="page-title between">
        <div>
          <h1>内容与渠道</h1>
          <p>仅用已批准的套餐信息和匿名问题</p>
        </div>
        <Reload load={data.reload} busy={data.loading} />
      </div>
      <section className="sheet">
        <div className="row filters scopes">
          {["素材库", "咨询选题", "发布日历", "渠道权限", "售前转接"].map(
            (k) => (
              <button
                key={k}
                aria-pressed={k === tab}
                onClick={() => {
                  setFilter(undefined);
                  go(k);
                }}
              >
                {k}
              </button>
            ),
          )}
        </div>
        <Feedback error={data.error} retry={() => data.reload()} />
        {tab === "咨询选题" && report.data && (
          <Topics
            report={report.data}
            reload={report.reload}
            view={(selection) => {
              setFilter(selection);
              go("素材库");
            }}
          />
        )}
        {tab === "素材库" && (
          <>
            {filter ? (
              <div className="entry between enter">
                <h3 ref={narrowed} tabIndex={-1}>
                  {byId(filter.service).short} · {topics[filter.topic]}
                </h3>
                <button className="link" onClick={() => setFilter(undefined)}>
                  全部素材
                </button>
              </div>
            ) : (
              <div className="entry row creation">
                <label>
                  依据套餐
                  <select value={id} onChange={(e) => pick(e.target.value)}>
                    {publicServices.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.short}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  匿名选题
                  <select value={source} onChange={(e) => set(e.target.value)}>
                    {Object.entries(topics).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <Approve
                  label="生成三类素材"
                  subject={byId(id).name}
                  impact="生成待审核的指南、图文文案和短视频脚本，不自动发布。"
                  style="primary"
                  action={(reason) =>
                    post("/ops/materials", { service: id, source, reason })
                  }
                  done={materials.reload}
                />
              </div>
            )}
            {materials.data?.map((m) => (
              <article className="entry stack" key={m.id}>
                <div className="between">
                  <h3>
                    {m.kind}　{m.title}
                  </h3>
                  <Flag value={m.status} />
                </div>
                {m.interest_count != null && (
                  <p className="auto-topic">
                    自动拟稿 · 生成时收到 {m.interest_count} 次匿名选择
                  </p>
                )}
                <p className="material-details">
                  <span>{m.basis}</span>
                  <span>模板 {m.template}</span>
                  <span>
                    {m.approved_by ? "审批人 " + m.approved_by : "待审核"}
                  </span>
                  <span>{stamp(m.expires)} 到期</span>
                </p>
                <div className="copy">{m.body}</div>
                <div className="row">
                  {m.status === "generated" && (
                    <Approve
                      label="内容预审"
                      subject={m.title}
                      impact="请核对依据、承诺、时效与标识。通过后可排期或导出。"
                      action={(reason) =>
                        post("/ops/materials/" + m.id + "/approve", { reason })
                      }
                      done={materials.reload}
                    />
                  )}
                  {m.status === "approved" && (
                    <>
                      <Plan
                        item={m}
                        done={() => {
                          go("发布日历");
                          pubs.reload();
                        }}
                      />
                      <ExportButton id={m.id} />
                    </>
                  )}
                </div>
              </article>
            ))}
          </>
        )}
        {tab === "发布日历" &&
          pubs.data?.map((p) => (
            <article className="entry stack" key={p.id}>
              <div className="between">
                <h3>
                  <CalendarClock size={18} /> {stamp(p.due)}　{p.channel}{" "}
                  {p.target}
                </h3>
                <Flag value={p.state} />
              </div>
              <div>
                <b>
                  {p.kind}　{p.title}
                </b>
                <p>
                  {p.zone}　回执 {p.receipt || "尚无"}　{p.error}
                </p>
              </div>
              <div className="row">
                {p.state === "export" && <ExportButton id={p.material} />}
                {["sent", "unknown"].includes(p.state) &&
                  channels.data?.some(
                    (c) =>
                      c.id === p.channel && c.enabled && c.expires > Date.now(),
                  ) && <ReceiptReview item={p} done={pubs.reload} />}
                {(["scheduled", "export"].includes(p.state) ||
                  (p.state === "published" &&
                    ["本站", "站内营销"].includes(p.channel))) && (
                  <Approve
                    label="撤回"
                    subject={p.title}
                    impact="本站内容下架或取消本次待发布任务。已导出的副本无法收回。"
                    action={(reason) =>
                      post("/ops/publications/" + p.id + "/withdraw", {
                        reason,
                      })
                    }
                    done={pubs.reload}
                  />
                )}
              </div>
            </article>
          ))}
        {tab === "渠道权限" &&
          channels.data?.map((c) => (
            <div className="entry between" key={c.id}>
              <b>{c.id}</b>
              <span>
                {c.zone}　
                {c.enabled && c.expires > Date.now()
                  ? "本机演练，至 " + stamp(c.expires)
                  : "未授权，仅导出"}
              </span>
            </div>
          ))}
        {tab === "售前转接" &&
          leads.data?.map((l) => (
            <div className="entry between" key={l.id}>
              <div>
                <b>
                  {byId(l.service).short}　{l.deadline}　{l.readiness}
                </b>
                <p className="lead-time">
                  <span>{l.id}</span>
                  <span>{stamp(l.created)}</span>
                </p>
                <small>
                  {l.basis}
                  {l.service !== "pilot" && <>　匹配付款 {l.conversions} 笔</>}
                </small>
              </div>
              <div className="row">
                {l.state === "pending"
                  ? "待人工核对"
                  : l.state === "resolved"
                    ? "人工已核对"
                    : l.state === "cancelled"
                      ? "核价已停止"
                      : "套餐已答复"}
                {l.ticket && (
                  <Approve
                    label="结束核对"
                    subject={l.id}
                    impact="请先在原店铺核对售前范围。结案会同步关闭关联工单，不会外呼或发送消息。"
                    action={(reason) =>
                      post("/ops/tickets/" + l.ticket + "/resolve", { reason })
                    }
                    done={leads.reload}
                  />
                )}
              </div>
            </div>
          ))}
        {data.loading && !data.data ? (
          <Loading />
        ) : (
          Array.isArray(data.data) && !data.data.length && <Empty />
        )}
      </section>
    </>
  );
}

const steps = {
  visit: "访问",
  check: "自查",
  consult: "咨询",
  shop: "进店",
  paid: "已付款",
  claimed: "已核销",
  collected: "已领取",
  repeat: "复购",
} as const;
type FunnelRow = Record<keyof typeof steps, number> & {
  campaign: string;
  publication?: Pick<Publication, "title" | "channel" | "state" | "kind"> & {
    live: boolean;
  };
};
const names: Record<string, string> = {
  direct: "直接访问",
  unknown: "未知来源",
  store: "店铺",
  guide: "指南",
  search: "搜索",
  inbox: "站内营销",
};
export function Funnel() {
  const list = useData<FunnelRow[]>("/ops/funnel");
  return (
    <>
      <div className="page-title between">
        <div>
          <h1>获客漏斗</h1>
          <p>
            访问到进店按访客和服务去重，成交后按付费权益去重。撤回后保留历史数据。仅含本机演练。
          </p>
        </div>
        <Reload load={list.reload} busy={list.loading} />
      </div>
      <Feedback error={list.error} retry={() => list.reload()} />
      {list.data?.map((row) => (
        <section className="sheet entry stack" key={row.campaign}>
          {row.publication ? (
            <div className="funnel-source">
              <div className="between">
                <h2>{row.publication.title}</h2>
                <Flag value={row.publication.state} />
              </div>
              <p className="lead-time">
                <span>
                  {row.publication.channel} · {row.publication.kind}
                </span>
                <span>{row.campaign}</span>
                {!row.publication.live && <span>已停止新增归因</span>}
              </p>
            </div>
          ) : (
            <h2>{names[row.campaign] ?? row.campaign}</h2>
          )}
          <dl className="funnel">
            {(Object.keys(steps) as (keyof typeof steps)[]).map((k) => (
              <div key={k}>
                <dt>{steps[k]}</dt>
                <dd>{row[k]}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
      {list.loading && !list.data ? (
        <Loading />
      ) : (
        !list.error && !list.data?.length && <Empty />
      )}
    </>
  );
}
