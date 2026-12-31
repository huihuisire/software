import { useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowRight,
  ChevronRight,
  CircleGauge,
  ClipboardList,
  KeyRound,
  LockKeyhole,
  LogOut,
  Megaphone,
  RefreshCw,
  Search,
  ShieldCheck,
  TicketCheck,
} from "lucide-react";
import { Brand, Feedback, Loading, Modal } from "../../../packages/ui/common";
import {
  byId,
  logout,
  post,
  price,
  setSession,
  stamp,
  stages,
  useAction,
  useData,
  useSession,
  type User,
} from "../../../packages/ui/api";
import { Case, states, type Summary } from "./Case";
import { Orders } from "./Orders";
import "../../../packages/ui/style.css";
import "../../ops/ops.css";
import "./desk.css";
import { Promotion } from "./Promotion";

interface Pack {
  id: string;
  issue: number;
  deliver: number;
  daily: number;
  valid_until: number;
}
interface Status {
  ok: boolean;
  version: string;
  freeMiB: number;
  workerAt: number;
  backupAt: number;
  failed: number;
  pending: number;
  processing: number;
  issues: number;
  sales: number;
  orders: number;
  collected: number;
  packages: Pack[];
}
interface Ticket {
  id: string;
  ref: string;
  kind: string;
  state: string;
  created: number;
}
function Login() {
  const action = useAction();
  function enter(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const credentials = Object.fromEntries(new FormData(e.currentTarget));
    action.run(async () => {
      setSession(await post<User>("/ops/auth/login", credentials));
    });
  }
  return (
    <main className="staff-gate">
      <div className="staff-card">
        <aside>
          <Brand />
          <div>
            <ShieldCheck size={38} />
            <h1>办理工作台</h1>
            <p>
              核对订单与凭据，跟进待办，
              <br />
              确认每一份交付文件。
            </p>
          </div>
          <small>仅限已授权的运营人员</small>
        </aside>
        <form onSubmit={enter}>
          <h2>运营登录</h2>
          <label>
            账号
            <input
              name="account"
              autoComplete="username"
              required
              placeholder="运营账号"
              maxLength={32}
            />
          </label>
          <label>
            密码
            <input
              name="password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={128}
            />
          </label>
          <label>
            动态口令
            <input
              name="factor"
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9]{6}"
              required
              maxLength={6}
              placeholder="验证器中的 6 位数字"
            />
          </label>
          <Feedback {...action} />
          <button className="btn primary" disabled={action.busy}>
            {action.busy ? "正在验证…" : "登录工作台"}
            <ArrowRight size={17} />
          </button>
        </form>
      </div>
    </main>
  );
}
function Queue({ open }: { open: (rid: string) => void }) {
  const entries = useData<Summary[]>("/ops/requests", 8000);
  const [query, search] = useState("");
  const [selection, pick] = useState("全部");
  const data = entries.data || [];
  const buckets: Record<string, string[]> = {
    需处理: ["review", "case", "hold", "exception"],
    办理中: ["queued", "processing", "waiting"],
    待填写: ["draft"],
    已结束: ["closed", "released"],
  };
  const filter = (r: Summary, k: string) =>
    k === "全部" || buckets[k].includes(r.state);
  const list = data.filter(
    (r) =>
      filter(r, selection) &&
      [r.id, byId(r.service).name]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  return (
    <section className="stack enter">
      <div className="between">
        <div>
          <h1>办理队列</h1>
          <p>按办理时限查看需求，异常和临期事项优先。</p>
        </div>
        <button
          className="btn secondary"
          disabled={entries.loading}
          onClick={() => entries.reload()}
        >
          <RefreshCw size={16} />
          刷新
        </button>
      </div>
      <div className="between">
        <div className="filters">
          {["全部", ...Object.keys(buckets)].map((k) => (
            <button
              key={k}
              onClick={() => pick(k)}
              aria-pressed={k === selection}
            >
              {k} <span>{data.filter((r) => filter(r, k)).length}</span>
            </button>
          ))}
        </div>
        <label className="filter-box">
          <Search size={17} />
          <input
            aria-label="搜索需求"
            type="search"
            placeholder="输入需求单号或服务"
            value={query}
            onChange={(e) => search(e.target.value)}
          />
        </label>
      </div>
      <Feedback error={entries.error} retry={() => entries.reload()} />
      {!entries.data && entries.loading && <Loading />}
      {entries.data && !list.length && (
        <div className="blank">
          <ClipboardList />
          <h3>此处暂无需求</h3>
          <p>服务码核销后，需求单会自动出现在这里。</p>
        </div>
      )}
      <div className="ops-list">
        {list.map((item) => (
          <button
            key={item.id}
            className="desk-row"
            onClick={() => open(item.id)}
          >
            <div>
              <h3>{byId(item.service).name}</h3>
              <small>{item.id}</small>
            </div>
            <div>
              <strong>{stages[item.stage]}</strong>
              <small>{stamp(item.updated)} 更新</small>
            </div>
            <span
              className={
                "tag " +
                (item.state === "released"
                  ? "ok"
                  : item.state === "exception"
                    ? "bad"
                    : filter(item, "需处理")
                      ? "warn"
                      : "neutral")
              }
            >
              {states[item.state] ?? item.state}
            </span>
            <div className="row">
              {item.incidents > 0 && (
                <span className="tag bad">{item.incidents} 待处理</span>
              )}
              <ChevronRight size={18} />
            </div>
          </button>
        ))}
      </div>
    </section>
  );
}
function Password({ close }: { close: () => void }) {
  const action = useAction();
  return (
    <Modal title="修改登录密码" close={close}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const body = Object.fromEntries(new FormData(e.currentTarget));
          action.run(async () => {
            await post("/ops/auth/password", body);
            setSession(null);
          });
        }}
      >
        <label>
          原密码
          <input
            name="current"
            type="password"
            autoComplete="current-password"
            required
          />
        </label>
        <label>
          新密码
          <input
            name="password"
            type="password"
            minLength={10}
            maxLength={128}
            autoComplete="new-password"
            required
            placeholder="至少 10 位，避免重复字符"
          />
        </label>
        <Feedback {...action} />
        <button className="btn primary" disabled={action.busy}>
          更新并退出全部设备
        </button>
      </form>
    </Modal>
  );
}
function System({ status, changed }: { status: Status; changed: () => void }) {
  const tickets = useData<Ticket[]>("/ops/tickets", 30000);
  const events = useData<{ id: string; kind: string; status: string }[]>(
    "/ops/events",
    30000,
  );
  const [change, choose] = useState<Pack>();
  const [ticket, resolve] = useState<Ticket>();
  const action = useAction();
  const pending = tickets.data?.filter((t) => t.state === "open");
  return (
    <section className="stack enter">
      <div>
        <h1>运行与管控</h1>
        <p>
          版本 {status.version} · 上次工作进程心跳 {stamp(status.workerAt)}
        </p>
      </div>
      <div className="desk-panel stack">
        <h2>
          <Activity size={18} />
          运行状态
        </h2>
        <div className="row">
          <span>
            恢复检查 {status.backupAt ? stamp(status.backupAt) : "等待首次备份"}
          </span>
          <span>待处理事件 {status.pending}</span>
          <span>失败事件 {status.failed}</span>
          <span>剩余空间 {(status.freeMiB / 1024).toFixed(1)} GiB</span>
          <span>已领取 {status.collected} 单（含自用）</span>
        </div>
        {events.data
          ?.filter((t) => t.status === "failed")
          .map((t) => (
            <div className="between" key={t.id}>
              {t.kind}
              <button
                className="link"
                onClick={() =>
                  action.run(async () => {
                    await post("/ops/events/" + t.id + "/redeliver", {
                      reason: "已检查故障并重新投递",
                    });
                    await events.reload();
                    changed();
                  })
                }
              >
                重新投递
              </button>
            </div>
          ))}
        <Feedback
          error={
            events.error ||
            tickets.error ||
            (!change && !ticket ? action.error : "")
          }
        />
      </div>
      <article className="desk-panel stack">
        <h2>待处理事项</h2>
        {pending?.length === 0 && <p>暂无待处理事项。</p>}
        {pending?.map((t) => (
          <div key={t.id} className="between">
            <div>
              {t.kind}
              <small>
                {t.ref} · {stamp(t.created)}
              </small>
            </div>
            <button
              className="btn secondary"
              onClick={() => {
                action.setError("");
                resolve(t);
              }}
            >
              记录处理结果
            </button>
          </div>
        ))}
      </article>
      <div className="desk-panel stack">
        <h2>服务开关</h2>
        {status.packages.map((p) => (
          <div key={p.id} className="between">
            <div>
              <strong>{byId(p.id).name}</strong>
              <small>
                每日最多 {p.daily} 单 · 有效至 {stamp(p.valid_until)}
              </small>
            </div>
            <div className="row">
              <span className={"tag " + (p.issue ? "ok" : "bad")}>
                {p.issue ? "可发码" : "发码暂停"}
              </span>
              <span className={"tag " + (p.deliver ? "ok" : "bad")}>
                {p.deliver ? "可领取" : "领取暂停"}
              </span>
              <button
                className="btn secondary"
                onClick={() => {
                  action.setError("");
                  choose(p);
                }}
              >
                管理
              </button>
            </div>
          </div>
        ))}
      </div>
      {(change || ticket) && (
        <Modal
          title={change ? byId(change.id).name : "记录处理结果"}
          close={() => {
            choose(undefined);
            resolve(undefined);
          }}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const data = new FormData(e.currentTarget);
              action.run(async () => {
                const reason = data.get("reason");
                if (change)
                  await post("/ops/packages/" + change.id, {
                    issue: data.has("issue"),
                    deliver: data.has("deliver"),
                    reason,
                  });
                if (ticket)
                  await post("/ops/tickets/" + ticket.id + "/resolve", {
                    reason,
                  });
                choose(undefined);
                resolve(undefined);
                void tickets.reload();
                changed();
              });
            }}
          >
            {change && (
              <>
                <label className="check">
                  <input
                    type="checkbox"
                    name="issue"
                    defaultChecked={!!change.issue}
                  />
                  接受新订单并允许发码
                </label>
                <label className="check">
                  <input
                    type="checkbox"
                    name="deliver"
                    defaultChecked={!!change.deliver}
                  />
                  允许客户领取已放行结果
                </label>
              </>
            )}
            <label>
              {change ? "变更原因" : "处理结果"}
              <input name="reason" required minLength={2} maxLength={160} />
            </label>
            <Feedback {...action} />
            <button className="btn primary" disabled={action.busy}>
              提交记录
            </button>
          </form>
        </Modal>
      )}
    </section>
  );
}
const tabs = [
  { name: "办理队列", icon: ClipboardList },
  { name: "订单与发码", icon: TicketCheck },
  { name: "运行与管控", icon: CircleGauge },
  { name: "渠道与获客", icon: Megaphone },
];
function Desk({ account }: { account: string }) {
  const status = useData<Status>("/ops/status", 15000);
  const [tab, pick] = useState(0);
  const [rid, open] = useState("");
  const [change, edit] = useState(false);
  const data = status.data;
  const update = () => void status.reload(true);
  const action = useAction();
  const go = (index: number) => {
    pick(index);
    open("");
    window.scrollTo(0, 0);
  };
  return (
    <div className="desk">
      <header>
        <div className="desk-limit between">
          <Brand />
          <div className="row">
            <span className="staff-name">{account}</span>
            <button className="link" onClick={() => edit(true)}>
              <KeyRound size={16} />
              改密
            </button>
            <button className="link" onClick={() => action.run(logout)}>
              <LogOut size={16} />
              退出
            </button>
          </div>
        </div>
      </header>
      <main className="desk-limit">
        <div className="desk-navigation">
          <nav>
            {tabs.map(({ name, icon: Icon }, i) => (
              <button key={name} aria-pressed={i === tab} onClick={() => go(i)}>
                <Icon size={19} />
                {name}
              </button>
            ))}
          </nav>
          <span
            className={"tag " + (data?.ok && !status.error ? "ok" : "warn")}
          >
            <LockKeyhole size={13} />
            {status.error
              ? "连接中断"
              : !data
                ? "读取中"
                : data.ok
                  ? "服务正常"
                  : "检查服务"}
          </span>
        </div>
        <Feedback error={status.error} retry={() => status.reload()} />
        {!rid && data && (
          <div className="summary-strip">
            {[
              ["有效外部订单", data.orders],
              ["已核实收款", price(data.sales)],
              ["处理任务", data.processing],
              ["待处理事项", data.issues],
            ].map(([label, value]) => (
              <div key={label}>
                <small>{label}</small>
                <strong>{value}</strong>
              </div>
            ))}
          </div>
        )}
        {rid ? (
          <Case rid={rid} key={rid} changed={update} back={() => go(tab)} />
        ) : tab === 0 ? (
          <Queue open={open} />
        ) : tab === 1 ? (
          <Orders open={open} changed={update} />
        ) : tab === 3 ? (
          <Promotion />
        ) : data ? (
          <System status={data} changed={update} />
        ) : (
          <Loading />
        )}
      </main>
      {change && <Password close={() => edit(false)} />}
    </div>
  );
}
function App() {
  const user = useSession();
  return user ? <Desk account={user.account} /> : <Login />;
}
createRoot(document.getElementById("root")!).render(<App />);
