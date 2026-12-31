import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  ChevronRight,
  ClipboardCheck,
  Check as CheckIcon,
  ListChecks,
  PackageOpen,
  Route,
  MessagesSquare,
  ShoppingBag,
} from "lucide-react";
import {
  byId,
  post,
  publicServices,
  price,
  session,
  useAction,
  useData,
  type Service,
} from "../../packages/ui/api";
import { Feedback, Loading, Back } from "../../packages/ui/common";
import topics from "../../packages/contracts/topics.json";
import { Claim } from "./Customer";
import { Guides } from "./Guides";
import { queryId } from "./Home";

const requests = new Map<string, Promise<string>>();
window.addEventListener("session", () => {
  requests.clear();
  if (session()) return;
  for (const { id } of publicServices) {
    sessionStorage.removeItem("visitor." + id);
    sessionStorage.removeItem("visitor." + id + ".campaign");
  }
});
export function visit(service: string) {
  const incoming = new URLSearchParams(location.search).get("source");
  const campaign =
    service === queryId &&
    incoming &&
    /^(guide|direct|store|search|P-[0-9a-f]{20})$/.test(incoming)
      ? incoming
      : null;
  const key = "visitor." + service;
  const stored = sessionStorage.getItem(key);
  const previous = sessionStorage.getItem(key + ".campaign");
  const source = campaign || previous || "direct";
  const path =
    source.startsWith("P-") && session() ? "/me/visit" : "/public/visit";
  const reuse =
    stored && /^v-[a-f0-9]{20}$/.test(stored) && source === previous
      ? stored
      : undefined;
  if (!requests.has(key)) {
    const result = post<{ visitor: string }>(path, {
      service,
      campaign: source,
      visitor: reuse,
    })
      .then((r) => {
        if (requests.get(key) === result) {
          sessionStorage.setItem(key, r.visitor);
          sessionStorage.setItem(key + ".campaign", source);
        }
        return r.visitor;
      })
      .catch((error) => {
        if (requests.get(key) === result) requests.delete(key);
        throw error;
      });
    requests.set(key, result);
  }
  return requests.get(key)!;
}
async function track(service: string, action: string) {
  const visitor = await visit(service);
  await post("/public/track", { visitor, service, action });
  return visitor;
}
function Selector({
  service,
  change,
}: {
  service: Service;
  change: (v: string) => void;
}) {
  return (
    <label>
      服务类别
      <select value={service.id} onChange={(e) => change(e.target.value)}>
        {publicServices.map((s) => (
          <option key={s.id} value={s.id}>
            {s.name}
          </option>
        ))}
      </select>
    </label>
  );
}
interface Offer {
  id: string;
  price: number | null;
  shop: boolean;
}
interface Quote extends Offer {
  handoff: boolean;
  expires: number;
  materials: string[];
  outcome: string;
  name: string;
  limit: string;
}
function ShopLink() {
  const action = useAction();
  return (
    <>
      <Feedback {...action} />
      <button
        className="btn primary"
        disabled={action.busy}
        onClick={() =>
          action.run(async () => {
            await track("manual", "shop");
            location.assign("/shop");
          })
        }
      >
        前往演练店铺
        <ArrowRight size={18} />
      </button>
    </>
  );
}
function LocalCheck() {
  const [result, show] = useState("");
  const action = useAction();
  return (
    <div className="stack">
      <label>
        本地检查截图尺寸（可选）
        <small className="muted">
          小米手机需 4 至 5 张，华为手机 APK 需 3 至 5 张。双市场请准备 4 至 5
          张不同的竖图。
        </small>
        <input
          type="file"
          accept="image/png,image/jpeg"
          multiple
          onChange={(e) => {
            const files = Array.from(e.target.files ?? []);
            show("");
            if (!files.length) return;
            if (
              files.length > 5 ||
              files.some((f) => f.size > 12 * 1024 * 1024)
            ) {
              show("一次最多检查 5 张，每张原图最多 12 MB。");
              return;
            }
            action.run(async () => {
              const items = await Promise.all(
                files.map(async (f) => {
                  const img = await createImageBitmap(f);
                  const item = {
                    size: img.width + " × " + img.height,
                    problem:
                      img.width >= img.height
                        ? "需竖图"
                        : img.width < 320
                          ? "宽度不足 320 像素"
                          : "",
                  };
                  img.close();
                  return item;
                }),
              );
              const result = items.some((i) => i.problem)
                ? "请调整标记的画面。"
                : files.length < 3
                  ? "数量不足。"
                  : files.length === 3
                    ? "数量满足华为手机 APK，小米还需 1 张。"
                    : "数量和方向符合双市场要求。";
              show(
                "共 " +
                  files.length +
                  " 张。" +
                  result +
                  " " +
                  items
                    .map(
                      (item, i) => `图 ${i + 1}　${item.size} ${item.problem}`,
                    )
                    .join("、"),
              );
            });
          }}
        />
      </label>
      <Feedback {...action} />
      {result && <p role="status">{result}</p>}
    </div>
  );
}
export function Check() {
  const [id, choose] = useState(queryId);
  useEffect(() => {
    visit(id).catch(() => {});
  }, [id]);
  const list = useData<Offer[]>("/catalog");
  const s = byId(id);
  const [items, set] = useState<number[]>([]);
  const [result, show] = useState(false);
  const action = useAction();
  const missing = s.checks.filter((_, i) => !items.includes(i));
  const shop = list.data?.find((x) => x.id === id)?.shop;
  return (
    <main className="narrow">
      <Back href={"/?service=" + id}>服务大厅</Back>
      <section className="panel stack">
        <span className="symbol">
          <ClipboardCheck />
        </span>
        <h1>免费资料自查</h1>
        <p className="muted">勾选已准备好的项目。无需登录，不上传原件。</p>
        <Selector
          service={s}
          change={(v) => {
            choose(v);
            set([]);
            show(false);
          }}
        />
        <div className="check-list">
          {s.checks.map((c, i) => (
            <label key={c} className="check">
              <input
                type="checkbox"
                checked={items.includes(i)}
                onChange={(e) => {
                  set(
                    e.target.checked
                      ? [...items, i]
                      : items.filter((v) => v !== i),
                  );
                  show(false);
                }}
              />
              {c}
            </label>
          ))}
        </div>
        {s.id === "app" && <LocalCheck />}
        <Feedback {...action} />
        <Feedback error={list.error} retry={() => list.reload()} />
        {!result ? (
          <button
            className="btn primary"
            disabled={action.busy || list.loading}
            onClick={() =>
              action.run(async () => {
                await track(id, "check");
                show(true);
              })
            }
          >
            {action.busy ? "正在核对…" : "查看自查结果"}
            <ArrowRight size={18} />
          </button>
        ) : (
          <div className="summary-box stack enter" role="status">
            <h2>
              {missing.length
                ? "还有 " + missing.length + " 项需要准备"
                : "资料清单已齐备"}
            </h2>
            {missing.length > 0 ? (
              <ul className="plain-list">
                {missing.map((m) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
            ) : (
              <p>{s.outcome}</p>
            )}
            <p className="muted small">{s.limitation}</p>
            {!missing.length && shop ? (
              <ShopLink />
            ) : (
              <>
                <p>
                  {!shop
                    ? "该服务暂未开放购买，请先咨询。"
                    : "可以补齐后重新自查，或咨询所需资料。"}
                </p>
                <a className="btn secondary" href={"/consult?service=" + id}>
                  售前咨询
                  <ChevronRight size={17} />
                </a>
              </>
            )}
          </div>
        )}
      </section>
    </main>
  );
}

export function Shop() {
  const [order, set] = useState<{ code: string; child: string }>();
  const nonce = useRef(crypto.randomUUID());
  const action = useAction();
  const list = useData<Offer[]>("/catalog");
  const manual = list.data?.find((p) => p.id === "manual");
  return (
    <main className="narrow stack">
      <Back href="/check">返回自查</Back>
      <section className="panel stack">
        <span className="symbol">
          <ShoppingBag />
        </span>
        <h1>演练店铺</h1>
        <p className="note">
          仅模拟外部店铺的一笔已付款交易，无真实扣款和消息外发。
        </p>
        <h2>标准 Web 操作说明书</h2>
        <p>
          一个系统、一个使用角色。自有测试站采集三项操作，上传截图支持 1 至 8
          项。交付 DOCX 和 PDF。
        </p>
        <Feedback {...action} />
        <Feedback error={list.error} retry={() => list.reload()} />
        {order ? (
          <>
            <p className="small muted">合成子单　{order.child}</p>
            <p>服务码已填入下方，仅此处显示一次。</p>
          </>
        ) : manual?.shop ? (
          <button
            className="btn primary"
            disabled={action.busy}
            onClick={() =>
              action.run(async () => {
                const visitor = await track("manual", "shop");
                set(
                  await post("/demo/orders", { visitor, nonce: nonce.current }),
                );
              })
            }
          >
            {action.busy ? "正在核单…" : "模拟已付款并获取服务码"}
          </button>
        ) : list.loading ? (
          <Loading />
        ) : (
          <p>已暂停新单。</p>
        )}
      </section>
      {order && <Claim initial={order.code} />}
    </main>
  );
}

const topicIcons = { prepare: ListChecks, scope: PackageOpen, process: Route };
type Topic = keyof typeof topics;

export function Consult() {
  const [id, set] = useState(queryId);
  const [deadline, date] = useState("两周内");
  const [readiness, ready] = useState("齐全");
  const [freeText, ask] = useState("");
  const [topic, chooseTopic] = useState<Topic>();
  const question = topic ? topics[topic] : freeText;
  const [quote, show] = useState<Quote>();
  const result = useRef<HTMLHeadingElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const revisiting = useRef(false);
  const action = useAction();
  useEffect(() => {
    if (quote) result.current?.focus();
    else if (revisiting.current) input.current?.focus();
    revisiting.current = !!quote;
  }, [quote]);
  function submit(human = false) {
    action.run(async () => {
      const visitor = await visit(id);
      show(
        await post("/public/consult", {
          visitor,
          service: id,
          deadline,
          readiness,
          topic,
          question,
          human,
        }),
      );
    });
  }
  return (
    <main className="narrow">
      <Back href={"/?service=" + id}>服务大厅</Back>
      <section className="panel stack">
        <span className="symbol">
          <MessagesSquare />
        </span>
        <h1>售前咨询</h1>
        <p className="muted">
          查询套餐范围、演练报价和资料清单。请勿填写订单号、联系方式或原件内容。
        </p>
        {!quote ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            <fieldset className="consult-fields" disabled={action.busy}>
              <Selector service={byId(id)} change={set} />
              <label>
                期望截止时间
                <select value={deadline} onChange={(e) => date(e.target.value)}>
                  {["三天内", "两周内", "一个月内", "未确定"].map((i) => (
                    <option key={i}>{i}</option>
                  ))}
                </select>
              </label>
              <label>
                资料完整度
                <select
                  value={readiness}
                  onChange={(e) => ready(e.target.value)}
                >
                  {["齐全", "部分缺失", "不确定"].map((i) => (
                    <option key={i}>{i}</option>
                  ))}
                </select>
              </label>
              <div
                className="quick-questions"
                role="group"
                aria-label="常见问题"
              >
                <span>常见问题</span>
                <div>
                  {(Object.keys(topics) as Topic[]).map((key) => {
                    const Icon = topicIcons[key];
                    const selected = topic === key;
                    return (
                      <button
                        type="button"
                        key={key}
                        aria-pressed={selected}
                        onClick={() => chooseTopic(selected ? undefined : key)}
                      >
                        <Icon size={18} aria-hidden />
                        <span>{topics[key]}</span>
                        {selected && (
                          <CheckIcon className="enter" size={16} aria-hidden />
                        )}
                      </button>
                    );
                  })}
                </div>
                <small>
                  仅匿名统计提交的常见问题，用于准备服务指南。自由填写的内容不参与统计。
                </small>
              </div>
              <label>
                想了解什么（选填）
                <textarea
                  ref={input}
                  maxLength={180}
                  rows={2}
                  value={question}
                  onChange={(e) => {
                    chooseTopic(undefined);
                    ask(e.target.value);
                  }}
                  placeholder="例如 需要准备哪些资料？"
                />
              </label>
            </fieldset>
            <Feedback {...action} />
            <button disabled={action.busy} className="btn primary">
              {action.busy ? "正在查询…" : "查询套餐"}
            </button>
          </form>
        ) : (
          <div className="stack enter">
            <div className="summary-box stack">
              <h2 tabIndex={-1} ref={result}>
                {quote.name}
              </h2>
              <strong>演练报价　{price(quote.price)}</strong>
              {topic === "process" && (
                <section className="quick-answer">
                  <h3>购买后如何办理</h3>
                  <p>
                    用店铺服务码核销，填写资料并提交。在「我的需求」查看进度，按提示完成必要手续，办结后按套餐领取结果。
                  </p>
                </section>
              )}
              <div className={topic === "scope" ? "quick-answer" : ""}>
                <h3>办理结果</h3>
                <p>{quote.outcome}</p>
              </div>
              <div className={topic === "prepare" ? "quick-answer" : ""}>
                <h3>准备清单</h3>
                <ul className="plain-list">
                  {quote.materials.map((i) => (
                    <li key={i}>{i}</li>
                  ))}
                </ul>
              </div>
              <p className="muted small">{quote.limit}</p>
            </div>
            {quote.handoff ? (
              <p className="note" role="status">
                已转售前人工核对，咨询编号 {quote.id}
                。可凭编号在原店铺咨询。本地演练不外呼。
              </p>
            ) : (
              <>
                {quote.shop ? (
                  <ShopLink />
                ) : (
                  <p>当前仅供演练咨询，暂未开放购买。</p>
                )}
                <button
                  disabled={action.busy}
                  className="btn secondary"
                  onClick={() => submit(true)}
                >
                  转人工核对
                </button>
              </>
            )}
            <button
              className="link"
              disabled={action.busy}
              onClick={() => show(undefined)}
            >
              重新咨询
            </button>
            <Feedback {...action} />
          </div>
        )}
      </section>
    </main>
  );
}

export function Preferences() {
  const data = useData<Record<string, boolean>>("/me/consents");
  const action = useAction();
  const [pending, setPending] = useState<Record<string, boolean>>({});
  function update(key: string, allowed: boolean) {
    action.run(async () => {
      setPending({ [key]: allowed });
      try {
        await post("/me/consents", { purpose: key, allowed });
        await data.reload();
      } finally {
        setPending({});
      }
    }, "设置已保存");
  }
  return (
    <main className="narrow">
      <Back href="/me">我的需求</Back>
      <section className="panel stack">
        <h1>通知与营销许可</h1>
        <p>三项授权相互独立。撤回营销许可后，待发送的推广会被取消。</p>
        {data.data &&
          Object.entries({
            transaction: "办理通知",
            consult: "售前咨询跟进",
            marketing: "接收营销推广",
          }).map(([key, label]) => (
            <label className="check" key={key}>
              <input
                type="checkbox"
                disabled={action.busy}
                checked={pending[key] ?? !!data.data![key]}
                onChange={(e) => update(key, e.target.checked)}
              />
              {label}
              {key in pending && <small role="status">正在保存…</small>}
            </label>
          ))}
        <Feedback {...action} />
        <Feedback error={data.error} retry={() => data.reload()} />
        {data.data?.marketing && pending.marketing !== false && !data.error && (
          <Guides promotion />
        )}
      </section>
    </main>
  );
}
