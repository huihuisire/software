import { useState } from "react";
import { Clipboard, FilePlus2 } from "lucide-react";
import { Feedback, Modal, Loading } from "../../packages/ui/common";
import {
  ApiError,
  byId,
  post,
  price,
  services,
  stamp,
  useData,
  useAction,
} from "../../packages/ui/api";
import { Approve, Empty, Flag, Reload, Reason, type Update } from "./controls";
import { Costs, Reconcile } from "./Business";

interface Order {
  id: string;
  child: string;
  shop: string;
  service: string;
  amount: number;
  paid: number;
  status: string;
  entitlement?: string;
  request_id?: string;
  unit?: number;
  owner?: string;
  state: string;
  dispatch?: string;
  receipt?: string;
  expires?: number;
}
type Code = { code: string; unit: number; order: string };
function Importer({
  close,
  done,
}: {
  close: () => void;
  done: (codes: Code[]) => void;
}) {
  const [reason, set] = useState("");
  const [id, pick] = useState("manual");
  const [qty, count] = useState(1);
  const [child, change] = useState(
    () => "TEST-" + crypto.randomUUID().slice(0, 12),
  );
  const [visitor, attribute] = useState("");
  const [buyer, bind] = useState("");
  const [agency, agencySet] = useState(false);
  const [markets, configure] = useState("both");
  const [mode, select] = useState("single");
  const [file, choose] = useState<File>();
  const service = byId(id);
  const op = useAction();
  return (
    <Modal
      title="导入已核实订单"
      close={() => {
        if (!op.busy) close();
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          op.run(async () => {
            const managed = agency && id === "app";
            let orders: unknown = [
              {
                child,
                event: "paid-" + child,
                sku: managed ? "APP-AGENCY" : service.sku,
                shop: "demo-shop",
                amount: (managed ? 49900 : service.price) * qty,
                units: qty,
                buyer: buyer || null,
                attribution: visitor || null,
                agency: managed,
                markets: id === "app" && markets !== "both" ? [markets] : null,
              },
            ];
            if (mode === "batch") {
              if (!file || file.size > 1000000)
                throw new ApiError(422, "请选择 1 MB 以内的订单 JSON 文件");
              try {
                orders = JSON.parse(await file.text());
              } catch {
                throw new ApiError(422, "请检查 JSON 数组格式");
              }
            }
            const result = await post<{ items: Code[] }[]>(
              "/ops/orders/import",
              { orders, reason },
            );
            done(result.flatMap((i) => i.items));
          });
        }}
      >
        <p className="note">
          仅限演练店铺 demo-shop。每件生成独立服务码，重复导入不会再次显示明码。
        </p>
        <label>
          录入方式
          <select value={mode} onChange={(e) => select(e.target.value)}>
            <option value="single">单笔核单</option>
            <option value="batch">批量导入 JSON</option>
          </select>
        </label>
        {mode === "single" ? (
          <>
            <label>
              外部子单号
              <input
                required
                value={child}
                onChange={(e) => change(e.target.value)}
                pattern="[A-Za-z0-9_\-]{2,64}"
              />
            </label>
            <label>
              已付款套餐
              <select value={id} onChange={(e) => pick(e.target.value)}>
                {services.map((s) => (
                  <option value={s.id} key={s.id}>
                    {s.name}　{price(s.price)}
                  </option>
                ))}
              </select>
            </label>
            <div className="pair">
              <label>
                购买件数
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={qty}
                  required
                  onChange={(e) => count(Number(e.target.value))}
                />
              </label>
              <label>
                交易对象
                <select value={buyer} onChange={(e) => bind(e.target.value)}>
                  <option value="">凭码绑定</option>
                  <option>甲</option>
                  <option>乙</option>
                </select>
              </label>
            </div>
            <label>
              来源标识（选填）
              <input
                value={visitor}
                onChange={(e) => attribute(e.target.value)}
                placeholder="自查跳转时留存的标识"
              />
            </label>
            {id === "app" && (
              <>
                <label>
                  所购市场
                  <select
                    value={markets}
                    onChange={(e) => configure(e.target.value)}
                  >
                    <option value="both">小米和华为演练</option>
                    <option>小米演练</option>
                    <option>华为演练</option>
                  </select>
                </label>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={agency}
                    onChange={(e) => agencySet(e.target.checked)}
                  />
                  已另购代上架服务（含材料，演练价 ¥499）
                </label>
              </>
            )}
            <strong>
              应核实实收　
              {price(qty * (agency && id === "app" ? 49900 : service.price))}
            </strong>
          </>
        ) : (
          <>
            <a href="/examples/orders.json" className="link" download>
              下载合成订单示例
            </a>
            <label>
              订单清单
              <input
                required
                type="file"
                accept=".json"
                onChange={(e) => choose(e.target.files?.[0])}
              />
            </label>
          </>
        )}
        <Reason value={reason} change={set} />
        <Feedback {...op} />
        <button disabled={op.busy} className="btn primary">
          {op.busy ? "正在核对…" : "确认核单并生成服务码"}
        </button>
      </form>
    </Modal>
  );
}

function Dispatch({ order, done }: { order: Order; done: Update }) {
  const [status, choose] = useState("");
  const [receipt, set] = useState("");
  const [queried, record] = useState(false);
  return (
    <Approve
      label="核对发码回执"
      subject={order.child + " / 第 " + order.unit + " 件"}
      impact="请先查询原发送记录。确认失败会使旧码失效，核实交易后可重发。未查明时保留未知状态。"
      action={(reason) =>
        post("/ops/dispatches/" + order.entitlement + "/verify", {
          status,
          receipt: status === "confirmed" ? receipt : null,
          lookup: queried,
          reason,
        })
      }
      done={done}
    >
      <label>
        原发送结果
        <select
          required
          value={status}
          onChange={(e) => choose(e.target.value)}
        >
          <option value="">请选择核对结果</option>
          <option value="unknown">仍不明确</option>
          <option value="confirmed">确认送达</option>
          <option value="failed">确认失败</option>
        </select>
      </label>
      {status === "confirmed" && (
        <label>
          演练回执号
          <input
            required
            pattern="DEMO-[a-zA-Z0-9_\-]{3,72}"
            value={receipt}
            placeholder="DEMO-…"
            onChange={(e) => set(e.target.value)}
          />
        </label>
      )}
      <label className="check">
        <input
          type="checkbox"
          required
          checked={queried}
          onChange={(e) => record(e.target.checked)}
        />
        已核对原渠道的本次发送记录
      </label>
    </Approve>
  );
}

export function Orders() {
  const list = useData<Order[]>("/ops/orders", 10000);
  const [show, open] = useState(false);
  const [codes, set] = useState<Code[] | null>(null);
  const [search, filter] = useState(
    () => new URLSearchParams(location.search).get("request") || "",
  );
  const copy = useAction();
  const rows = list.data?.filter((o) =>
    [o.child, o.id, o.owner, o.request_id, o.entitlement]
      .join(" ")
      .toLowerCase()
      .includes(search.toLowerCase()),
  );
  return (
    <>
      <div className="page-title between">
        <div>
          <h1>交易与权益</h1>
          <p>按店铺、子单和件序核对交易</p>
        </div>
        <div className="row">
          <Reload load={list.reload} busy={list.loading} />
          <button className="btn primary" onClick={() => open(true)}>
            <FilePlus2 size={16} />
            导入订单
          </button>
        </div>
      </div>
      <section className="sheet">
        <div className="filters">
          <input
            aria-label="搜索子单"
            placeholder="子单号、交易号、需求号或账号"
            value={search}
            onChange={(e) => filter(e.target.value)}
          />
        </div>
        <Feedback error={list.error} retry={() => list.reload()} />
        {list.loading && !list.data ? <Loading /> : !rows?.length && <Empty />}
        {rows?.map((o) => (
          <article key={o.entitlement || o.id} className="ledger">
            <div>
              <b>{o.child}</b>
              <code>{o.id}</code>
              {o.request_id && <code>{o.request_id}</code>}
              <small>
                {stamp(o.paid)}　{price(o.amount)}
              </small>
            </div>
            <div>
              <h3>
                {byId(o.service).short}　
                {o.unit ? "第 " + o.unit + " 件" : "未发码"}
              </h3>
              <p className="small">
                {o.owner ? "绑定账号 " + o.owner : "未绑定"}　
                {o.expires ? "到期 " + stamp(o.expires) : ""}
              </p>
            </div>
            <div className="row">
              <Flag value={o.status} />
              {o.state && <Flag value={o.state} />}
              {o.dispatch && (
                <span className="small">
                  发码 <Flag value={o.dispatch} />
                </span>
              )}
              {o.receipt && <small>回执 {o.receipt}</small>}
            </div>
            <div className="row actions">
              {o.entitlement && (
                <Costs right={o.entitlement} done={list.reload} />
              )}
              {o.state === "available" &&
                o.dispatch &&
                ["unknown", "sending", "pending"].includes(o.dispatch) && (
                  <Dispatch order={o} done={list.reload} />
                )}
              {o.state === "available" &&
                !(
                  o.dispatch && ["unknown", "sending"].includes(o.dispatch)
                ) && (
                  <Approve
                    label="作废"
                    subject={o.child + " / 第 " + o.unit + " 件"}
                    impact="旧服务码立即失效，之后可重发。"
                    done={list.reload}
                    action={(reason) =>
                      post("/ops/rights/" + o.entitlement + "/void", { reason })
                    }
                  />
                )}
              {["available", "void"].includes(o.state) &&
                !(
                  o.dispatch && ["unknown", "sending"].includes(o.dispatch)
                ) && (
                  <Approve
                    label="重发"
                    subject={o.child + " / 第 " + o.unit + " 件"}
                    impact="旧码立即失效。新码仅显示一次，需交给已核实的交易对象。"
                    done={list.reload}
                    action={async (reason) => {
                      const res = await post<{ code: string }>(
                        "/ops/rights/" + o.entitlement + "/reissue",
                        { reason },
                      );
                      set([{ code: res.code, order: o.id, unit: o.unit! }]);
                    }}
                  />
                )}
              {o.status !== "refunded" && (
                <Approve
                  label="退款冻结"
                  style="danger"
                  subject={o.child + " / 整笔子单"}
                  impact="确认原店铺已全额退款。该子单下所有权益将冻结，停止在途生产和新领取，不能由旧付款事件恢复。已下载文件无法收回。"
                  done={list.reload}
                  action={(reason) =>
                    post("/ops/orders/" + o.id + "/refund", { reason })
                  }
                />
              )}
            </div>
          </article>
        ))}
      </section>
      <Reconcile />
      {show && (
        <Importer
          close={() => open(false)}
          done={(items) => {
            open(false);
            set(items);
            void list.reload();
          }}
        />
      )}
      {codes && (
        <Modal
          title={codes.length ? "服务码已生成" : "订单已核对"}
          close={() => set(null)}
        >
          <div className="stack">
            <p>
              {codes.length
                ? "仅本次显示，请核对交易对象后保存。"
                : "本次没有新增权益，原有绑定和服务码保持不变。"}
            </p>
            {codes.map((c) => (
              <div className="code-box" key={c.code}>
                <small>
                  {c.order}　第 {c.unit} 件
                </small>
                <code data-secret>{c.code}</code>
                <button
                  className="link"
                  onClick={() =>
                    copy.run(
                      () => navigator.clipboard.writeText(c.code),
                      "已复制本件服务码",
                    )
                  }
                >
                  <Clipboard size={16} />
                  复制服务码
                </button>
              </div>
            ))}
            <Feedback {...copy} />
            <button className="btn primary" onClick={() => set(null)}>
              完成
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
