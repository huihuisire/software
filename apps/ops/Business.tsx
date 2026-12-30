import { useState } from "react";
import {
  byId,
  post,
  price,
  stamp,
  useData,
  useSession,
} from "../../packages/ui/api";
import { Feedback, Loading } from "../../packages/ui/common";
import { Approve, Empty, Flag, Reload, type Update } from "./controls";

type Stats = {
  service: string;
  count: number;
  paid: number;
  refund: number;
  refunded: number;
  unfinished: number;
  delivered: number;
  unattended: number;
  unattendedRate: number;
  firstPassRate: number | null;
  costs: Record<string, number>;
  unknownCosts: number;
  manualMinutes: number | null;
  netPerOrder: number | null;
  p50: number | null;
  p95: number | null;
  customerWait: number;
  supplements: number;
  alerts: string[];
};
const charges: Record<string, string> = {
  model: "模型",
  compute: "算力",
  channel: "渠道",
  marketing: "营销",
  labor: "人工",
};
function percent(v: number | null) {
  return v == null ? "样本不足" : (v * 100).toFixed(1) + "%";
}
function time(v: number | null) {
  return v == null ? "样本不足" : v.toFixed(2) + " 秒";
}

export function Business() {
  const staff = useSession();
  const [test, show] = useState(false);
  const [since, start] = useState("");
  const [until, end] = useState("");
  const [cutoff, observe] = useState("");
  const [params, apply] = useState("");
  const result = useData<{ rows: Stats[]; cutoff: number; test: boolean }>(
    "/ops/business?test=" + test + params,
  );
  return (
    <>
      <div className="page-title between">
        <div>
          <h1>经营分析</h1>
          <p>
            同批次的全部付费权益，含退款和未结单。处理中位数和 P95
            仅计执行时间。
          </p>
        </div>
        <Reload busy={result.loading} load={result.reload} />
      </div>
      <section className="sheet">
        <form
          className="entry row creation"
          onSubmit={(e) => {
            e.preventDefault();
            let query = "";
            for (const [k, v] of Object.entries({ since, until, cutoff }))
              if (v) query += "&" + k + "=" + Date.parse(v + ":00+08:00");
            apply(query);
          }}
        >
          <label>
            付款开始
            <input
              type="datetime-local"
              value={since}
              onChange={(e) => start(e.target.value)}
            />
          </label>
          <label>
            付款结束
            <input
              type="datetime-local"
              value={until}
              onChange={(e) => end(e.target.value)}
            />
          </label>
          <label>
            观察截止
            <input
              type="datetime-local"
              value={cutoff}
              onChange={(e) => observe(e.target.value)}
            />
          </label>
          <button className="btn secondary">应用时间范围</button>
        </form>
        <div className="entry between">
          <label className="check">
            <input
              type="checkbox"
              checked={test}
              onChange={(e) => show(e.target.checked)}
            />
            仅看演练数据
          </label>
          <small>
            {test ? "合成订单，不能作为放量依据" : "已剔除演练数据"}　
            {stamp(result.data?.cutoff)}
          </small>
        </div>
      </section>
      <Feedback error={result.error} retry={() => result.reload()} />
      {result.loading && !result.data ? (
        <Loading />
      ) : (
        !result.data?.rows.length && <Empty>没有匹配的付费样本</Empty>
      )}
      {result.data?.rows.map((r) => (
        <section key={r.service} className="sheet entry stack">
          <div className="between">
            <h2>{byId(r.service).name}</h2>
            {!!r.unknownCosts && (
              <span className="tag warn">{r.unknownCosts} 笔成本未齐</span>
            )}
          </div>
          <dl className="funnel metrics">
            {Object.entries({
              付费权益: r.count,
              退款: r.refunded,
              未结单: r.unfinished,
              已交付: r.delivered,
              实收: price(r.paid),
              退款率: percent(r.refunded / r.count),
              无人交付率: percent(r.unattendedRate),
              首次自动通过: percent(r.firstPassRate),
              执行中位数: time(r.p50),
              "执行 P95": time(r.p95),
              单均客户等待: r.customerWait + " 分钟",
              补件次数: r.supplements,
              单均人工:
                r.manualMinutes == null ? "未核实" : r.manualMinutes + " 分钟",
              单均净贡献:
                r.netPerOrder == null ? "成本未齐" : price(r.netPerOrder),
            }).map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          <p>
            已记账费用　
            {Object.keys(charges)
              .map((k) => charges[k] + " " + price(r.costs[k]))
              .join("　")}
          </p>
          {!!r.alerts.length && (
            <div className="row">
              异常定位　
              {r.alerts.map((id) => (
                <a
                  key={id}
                  className="link"
                  href={
                    (staff?.role === "finance"
                      ? "/ops/orders?request="
                      : "/ops/?request=") + id
                  }
                >
                  {id}
                </a>
              ))}
            </div>
          )}
        </section>
      ))}
    </>
  );
}

export function Costs({ right, done }: { right: string; done: Update }) {
  const [id, enter] = useState<string>(() => crypto.randomUUID());
  const [kind, choose] = useState("model");
  const [cents, change] = useState(0);
  const [seconds, time] = useState(0);
  return (
    <Approve
      label="记费用"
      subject={right}
      impact="同一费用事件编号只入账一次。请按权益分摊到分，无费用的类别也要按零确认。"
      action={(reason) =>
        post("/ops/rights/" + right + "/costs", {
          id,
          kind,
          cents,
          seconds: kind === "labor" ? seconds : 0,
          reason,
        })
      }
      done={() => {
        enter(crypto.randomUUID());
        change(0);
        time(0);
        done();
      }}
    >
      <label>
        计费事件号
        <input value={id} onChange={(e) => enter(e.target.value)} required />
      </label>
      <label>
        类别
        <select value={kind} onChange={(e) => choose(e.target.value)}>
          {Object.entries(charges).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </label>
      <label>
        金额（分）
        <input
          type="number"
          min={0}
          required
          value={cents}
          onChange={(e) => change(Number(e.target.value))}
        />
      </label>
      {kind === "labor" && (
        <label>
          人工时长（秒）
          <input
            type="number"
            min={0}
            required
            value={seconds}
            onChange={(e) => time(Number(e.target.value))}
          />
        </label>
      )}
    </Approve>
  );
}

interface Reconciliation {
  orders: number;
  mismatches: number;
  records: {
    id: string;
    child: string;
    status: string;
    rights_count: number;
    claimed: number;
    released: number;
    collected: number;
    frozen: number;
    issue: string;
  }[];
}
export function Reconcile() {
  const [result, show] = useState<Reconciliation>();
  return (
    <section className="sheet">
      <div className="entry between">
        <h2>逐单对账</h2>
        <Approve
          label="执行对账"
          subject="当前演练店铺"
          impact="重新核对付款、权益、领取与退款，发现差异将为财务生成工单。"
          action={async (reason) =>
            show(await post("/ops/reconcile", { reason }))
          }
          done={() => {}}
        />
      </div>
      {result && (
        <div className="entry stack">
          <strong>
            共 {result.orders} 笔，差异 {result.mismatches} 笔
          </strong>
          {result.records.map((r) => (
            <div key={r.id} className="between">
              <span>
                {r.child}　<Flag value={r.status} />
              </span>
              <p>
                权益 {r.rights_count}　核销 {r.claimed}　放行 {r.released}　领取{" "}
                {r.collected}　冻结 {r.frozen}
              </p>
              {r.issue && <strong className="danger-text">{r.issue}</strong>}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export function EvidenceLinks({
  rid,
  version,
  done,
}: {
  rid: string;
  version: number;
  done: Update;
}) {
  const facts = useData<
    { id: string; key: string; valid: number; chapters: string[] }[]
  >("/ops/requests/" + rid + "/facts");
  return (
    <section className="stack">
      <h3>证据与引用章节</h3>
      <Feedback error={facts.error} retry={() => facts.reload()} />
      {facts.data?.map((f) => (
        <div className="between" key={f.id}>
          <span>
            {f.key}　{f.chapters.join("、")}
          </span>
          {f.valid ? (
            <Approve
              label="标记变更"
              subject={f.key + " / v" + version}
              impact="引用该证据的章节将失效，放行会被阻止。请指定客户补充证据后重新生成。"
              action={(reason) =>
                post(
                  "/ops/requests/" + rid + "/facts/" + f.id + "/invalidate",
                  { reason },
                )
              }
              done={() => {
                facts.reload();
                done();
              }}
            />
          ) : (
            <span className="tag bad">待重新核实</span>
          )}
        </div>
      ))}
    </section>
  );
}
