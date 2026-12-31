import { useState, type FormEvent } from "react";
import { Check, Copy, KeyRound, Plus, Search, TicketCheck } from "lucide-react";
import { Feedback, Loading, Modal } from "../../../packages/ui/common";
import {
  ApiError,
  byId,
  post,
  price,
  publicServices,
  stamp,
  stages,
  useAction,
  useData,
} from "../../../packages/ui/api";

interface Order {
  id: string;
  child: string;
  shop: string;
  service: string;
  source: string;
  state: string;
  status: string;
  right_id: string;
  created: number;
  expires: number;
  amount: number;
  request_id: string | null;
  stage: string;
  can_reset: number;
}
type Issued = { code: string; expires?: number };
function Reveal({ result, close }: { result: Issued; close: () => void }) {
  const action = useAction();
  const reset = result.code.startsWith("YR-");
  const kind = reset ? "重置码" : "服务码";
  return (
    <Modal close={close} title={kind + "已生成"}>
      <div className="stack">
        <p>明文只显示这一次。请在原订单会话中交给购买人，切勿发至公共渠道。</p>
        <code className="issued-code">{result.code}</code>
        {reset && (
          <p>
            请购买人在「查询进度 → 忘记查询密码」中配合原服务码使用。15
            分钟内有效，重新签发会使上一枚重置码失效。
          </p>
        )}
        {result.expires && (
          <small>
            请在 {stamp(result.expires)} 前{reset ? "使用" : "核销"}。
          </small>
        )}
        <Feedback {...action} />
        <button
          className="btn primary"
          onClick={() =>
            action.run(
              () => navigator.clipboard.writeText(result.code),
              kind + "已复制，请核对接收人。",
            )
          }
        >
          {action.notice ? <Check size={18} /> : <Copy size={18} />}复制{kind}
        </button>
        <button className="btn secondary" onClick={close}>
          已保存，关闭
        </button>
      </div>
    </Modal>
  );
}
function Create({
  close,
  issued,
}: {
  close: () => void;
  issued: (info: Issued) => void;
}) {
  const [source, change] = useState("external");
  const [service, select] = useState("manual");
  const internal = source === "internal";
  const action = useAction();
  function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    action.run(async () => {
      const value = String(data.get("amount") || "0");
      if (
        !internal &&
        (!/^\d{1,7}(\.\d{1,2})?$/.test(value) || Number(value) <= 0)
      )
        throw new ApiError(422, "请填写实收金额，最多保留两位小数。");
      const markets = data.getAll("market");
      if (service === "app" && !markets.length)
        throw new ApiError(422, "请至少选择一个目标市场。");
      issued(
        await post<Issued>("/ops/orders", {
          source,
          service,
          child: data.get("child"),
          shop: data.get("shop"),
          amount: internal ? 0 : Math.round(Number(value) * 100),
          verified: data.has("verified"),
          inquiry: internal
            ? ""
            : String(data.get("inquiry") ?? "")
                .trim()
                .toUpperCase(),
          markets,
        }),
      );
    });
  }
  return (
    <Modal
      title="登记订单并发码"
      close={() => {
        if (!action.busy) close();
      }}
    >
      <form onSubmit={send}>
        <label>
          订单来源
          <select value={source} onChange={(e) => change(e.target.value)}>
            <option value="external">外部店铺 · 人工核款</option>
            <option value="internal">内部自用 · 不记收入</option>
          </select>
        </label>
        <label>
          办理服务
          <select value={service} onChange={(e) => select(e.target.value)}>
            {publicServices.map((s) => (
              <option value={s.id} key={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        {service === "app" && (
          <div className="row">
            <strong>所购市场</strong>
            {["小米", "华为"].map((m) => (
              <label key={m} className="check">
                <input type="checkbox" name="market" value={m} />
                {m}
              </label>
            ))}
          </div>
        )}
        <label>
          {internal ? "使用部门" : "店铺名称"}
          <input
            name="shop"
            required
            minLength={2}
            maxLength={40}
            placeholder={
              internal ? "自用项目或部门" : "同一店铺请使用一致的名称"
            }
          />
        </label>
        <label>
          {internal ? "委托编号" : "外部子订单号"}
          <input
            name="child"
            required
            pattern="[A-Za-z0-9_\-]{3,64}"
            placeholder="3 至 64 位字母、数字、下划线或短横线"
          />
        </label>
        {!internal && (
          <label>
            实收金额（元）
            <input
              name="amount"
              inputMode="decimal"
              required
              placeholder="按实际付款填写"
            />
          </label>
        )}
        {!internal && (
          <label>
            匿名咨询号（选填）
            <input
              name="inquiry"
              autoComplete="off"
              maxLength={17}
              pattern="YQ-[A-Fa-f0-9]{14}"
              placeholder="购买人提供的 YQ- 编号，可留空"
            />
          </label>
        )}
        <label className="check" key={source + service}>
          <input name="verified" type="checkbox" required />
          {internal
            ? "确认用于本方业务，不产生付款或收入。"
            : "已在原店铺核实子单、商品和实收款项。"}
        </label>
        <Feedback {...action} />
        <button className="btn primary" disabled={action.busy}>
          <KeyRound size={18} />
          生成唯一服务码
        </button>
      </form>
    </Modal>
  );
}
const codes: Record<string, string> = {
  available: "待核销",
  bound: "已核销",
  frozen: "已冻结",
  void: "已作废",
};
export function Orders({
  open,
  changed,
}: {
  open: (rid: string) => void;
  changed: () => void;
}) {
  const list = useData<Order[]>("/ops/orders", 18000);
  const [query, search] = useState("");
  const [create, show] = useState(false);
  const [result, reveal] = useState<Issued>();
  const [choice, choose] = useState<{
    item: Order;
    action: "reissue" | "void" | "refund" | "reset";
  }>();
  const action = useAction();
  const data = list.data?.filter((o) =>
    [o.id, o.child, o.shop, byId(o.service).name, o.request_id]
      .join(" ")
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  function refresh(info?: Issued) {
    show(false);
    choose(undefined);
    reveal(info);
    void list.reload();
    changed();
  }
  const names = {
    reissue: "重新发码",
    void: "作废服务码",
    refund: "登记已退款",
    reset: "签发重置码",
  };
  return (
    <section className="stack enter">
      <div className="between">
        <div>
          <h1>订单与发码</h1>
          <p className="muted">外部交易按子单登记，核销后可进入办理详情。</p>
        </div>
        <button className="btn primary" onClick={() => show(true)}>
          <Plus size={18} />
          登记订单
        </button>
      </div>
      <label className="filter-box">
        <Search size={17} />
        <input
          type="search"
          aria-label="搜索订单"
          placeholder="搜索店铺、子单号或需求单号"
          value={query}
          onChange={(e) => search(e.target.value)}
        />
      </label>
      <Feedback error={list.error} retry={() => list.reload()} />
      {!data && list.loading && <Loading />}
      {data && !data.length && (
        <div className="blank">
          <TicketCheck />
          <h3>{query ? "未找到匹配的订单" : "暂时没有订单"}</h3>
          <p>核实交易后，登记订单即可生成服务码。</p>
        </div>
      )}
      <div className="ops-list">
        {data?.map((o) => (
          <article key={o.id} className="desk-row">
            <div>
              <h3>{byId(o.service).name}</h3>
              <small>
                {o.shop} · {o.child}
              </small>
            </div>
            <div>
              <strong>
                {o.source === "internal" ? "自用" : price(o.amount)}
              </strong>
              <small>{stamp(o.created)}</small>
            </div>
            <span className={"tag " + (o.state === "bound" ? "ok" : "neutral")}>
              {o.state === "available" && o.expires < Date.now()
                ? "已过期"
                : codes[o.state]}
            </span>
            <div className="row">
              {o.request_id && (
                <button className="link" onClick={() => open(o.request_id!)}>
                  {stages[o.stage]} ›
                </button>
              )}
              {(["reissue", "void", "reset", "refund"] as const).map((a) => {
                if (
                  a === "reset"
                    ? !o.can_reset
                    : a === "refund"
                      ? o.source !== "external" || o.status === "refunded"
                      : a === "void"
                        ? o.state !== "available"
                        : !["available", "void"].includes(o.state)
                )
                  return null;
                return (
                  <button
                    key={a}
                    className={
                      "link " +
                      (a === "reissue" || a === "reset" ? "" : "danger-text")
                    }
                    onClick={() => {
                      action.setError("");
                      choose({ item: o, action: a });
                    }}
                  >
                    {names[a]}
                  </button>
                );
              })}
            </div>
          </article>
        ))}
      </div>
      {create && <Create close={() => show(false)} issued={refresh} />}
      {result && <Reveal result={result} close={() => reveal(undefined)} />}
      {choice && (
        <Modal
          title={names[choice.action]}
          close={() => {
            if (!action.busy) choose(undefined);
          }}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const fields = new FormData(e.currentTarget);
              const reason = fields.get("reason");
              action.run(async () => {
                const target =
                  choice.action === "refund"
                    ? "orders/" + choice.item.id
                    : "rights/" + choice.item.right_id;
                const res = await post<Issued>(
                  "/ops/" + target + "/" + choice.action,
                  choice.action === "reset"
                    ? {
                        reason,
                        child: fields.get("child"),
                        verified: fields.has("verified"),
                      }
                    : { reason },
                );
                refresh(res.code ? res : undefined);
              });
            }}
          >
            <p>
              {choice.item.shop} · {choice.item.child}
            </p>
            <p>
              {choice.action === "refund"
                ? "仅在已从原平台退款后登记。将停止办理并关闭领取，本操作不会发起退款。"
                : choice.action === "reset"
                  ? "请先在原订单会话核对购买人。仅限本人忘记查询密码时使用，不要向客户索取原密码或验证码。"
                  : "原服务码将立即失效。请先核对购买人和订单信息。"}
            </p>
            {choice.action === "reset" && (
              <>
                <label>
                  重新输入原订单编号
                  <input
                    name="child"
                    required
                    maxLength={64}
                    autoComplete="off"
                    placeholder="核对上方店铺与编号"
                  />
                </label>
                <label className="check">
                  <input type="checkbox" name="verified" required />
                  已通过原订单核实购买人，仅在原会话中交付。
                </label>
              </>
            )}
            <label>
              操作原因
              <input name="reason" minLength={2} maxLength={160} required />
            </label>
            <Feedback {...action} />
            <button className="btn primary" disabled={action.busy}>
              确认{names[choice.action]}
            </button>
          </form>
        </Modal>
      )}
    </section>
  );
}
