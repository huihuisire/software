import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronRight, Search, TriangleAlert } from "lucide-react";
import {
  byId,
  download,
  operationList,
  post,
  services,
  stages,
  stamp,
  useData,
  useSession,
  type Slot,
  type Values,
} from "../../packages/ui/api";
import { Feedback, Loading, Modal } from "../../packages/ui/common";
import { Approve, Empty, Flag, Reload, status, type Update } from "./controls";
import {
  DocumentSources,
  type Reference,
  type Topics,
} from "./DocumentSources";
import { CasePanel } from "./CasePanel";
import { MarketComparison, MarketReview } from "./MarketReview";
import { EvidenceLinks } from "./Business";

interface Row {
  id: string;
  service: string;
  stage: string;
  state: string;
  handler?: string;
  created: number;
  updated: number;
  due: number;
  task_due?: number;
  incidents: number;
}
interface Artifact {
  id: string;
  name: string;
  slot: string;
  digest: string;
  size: number;
  area: string;
  expires: number;
}
export type Reflow =
  | { reason: string }
  | {
      total: number;
      selected: number;
      nonempty: number;
      pages: { page: number; from: number; to: number; nonempty: number }[];
    };
interface Proof {
  filing?: { missing: string[]; notes: string[]; checks: string[] };
  rule?: {
    width: number;
    height: number;
    icon: number;
    count: number;
    maxImageBytes?: number;
    maxIconBytes?: number;
    version: string;
  };
  comparison?: { verified: boolean; basis: string };
  checklist?: { members: number; package: string; icon: string };
  collation?: {
    profile: string;
    documents: {
      kind: string;
      lines: number;
      perPage: number;
      total: number;
      selected: number;
      ranges: [number, number][];
      attention?: { page: number; lines: number; nonempty: number }[];
      reflow?: Reflow;
    }[];
  };
  steps?: {
    index: number;
    title: string;
    digest: string;
    source: string;
    expected: string;
  }[];
  checks?: string[];
  artifacts: { file: string; name: string }[];
  matrix?: {
    id: string;
    requirement: string;
    status: string;
    source: string;
  }[];
  [key: string]: unknown;
}
interface Run {
  id: string;
  state: string;
  attempts: number;
  generation: number;
  version: number;
  channel: string;
  started: number;
  finished?: number;
  cost: number;
  steps: number;
  versions: {
    model: string;
    tool: string;
    rule: string;
    template: string;
    workflow: string;
  };
  evidence?: Proof;
  error?: string;
  history: { attempt: number; status: string; error?: string }[];
}
export interface CaseRow extends Row {
  referenceTopics?: Record<string, Topics>;
  replacing?: boolean;
  reviewToken?: string;
  taskBlocked?: boolean;
  fields?: Values;
  version: number;
  right_id: string;
  authority: number;
  options: Slot[];
  submitted: number;
  runs?: Run[];
  files?: Artifact[];
  candidates?: {
    name: string;
    blob_id: string;
    digest: string;
    kind: string;
    channel: string;
  }[];
  tasks: { id: string; label: string; due: number; state: string }[];
  tickets: { id: string; kind: string; state: string; owner: string }[];
  receipts?: {
    id: string;
    channel: string;
    case_no: string;
    kind: string;
    at: number;
    actor: string;
    status: string;
    comparison?: string;
    source: string;
  }[];
  markets?: {
    channel: string;
    state: string;
    receipt?: string;
    generation: number;
  }[];
  timeline: { stage: string; at: number }[];
  audit?: {
    action: string;
    reason: string;
    actor: string;
    at: number;
    trace?: string;
  }[];
  events?: {
    id: string;
    kind: string;
    status: string;
    tries: number;
    error: string;
    created: number;
  }[];
  policy?: {
    reference?: Reference;
    rule?: {
      agency: string;
      version: string;
      valid_until: number;
      checklist: string;
    };
    agency?: boolean;
  };
}

function Entries({
  title,
  children,
  open = false,
}: {
  title: string;
  children: ReactNode;
  open?: boolean;
}) {
  return (
    <details className="section" open={open}>
      <summary>
        {title}
        <ChevronRight size={18} />
      </summary>
      <div className="stack">{children}</div>
    </details>
  );
}

function Tasks({ item, done }: { item: CaseRow; done: Update }) {
  const reg = ["works", "software"].includes(item.service);
  const sent = reg && ["submitted", "accepted"].includes(item.stage);
  const [choice, choose] = useState("");
  const [hours, set] = useState(72);
  const list = [
    ...(sent ? [] : item.options.map((s) => [s.key, s.label])),
    ...(reg
      ? [
          ["sign", "本人签署"],
          ["identity", "本人实名核验"],
          ["authorize", "办理授权"],
        ]
      : []),
  ];
  if (!list.length) return null;
  return (
    <Approve
      subject={item.id}
      label="发起待办"
      impact={
        sent
          ? "已送办。补正请由复核人员在「登记办件」按原件记录，其他本人手续可在此发起。"
          : "仅允许补充指定材料或完成必要手续。待办期间暂停生产，完成后恢复。"
      }
      done={done}
      action={(reason) => {
        const file = item.options.some((i) => i.key === choice);
        return post("/ops/requests/" + item.id + "/tasks", {
          kind: file ? "file" : choice,
          slot: file ? choice : "",
          hours,
          reason,
        });
      }}
    >
      <label>
        指定事项
        <select
          value={choice}
          required
          onChange={(e) => choose(e.target.value)}
        >
          <option value="">请选择</option>
          {list.map(([v, label]) => (
            <option key={v} value={v}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label>
        办理时限（小时）
        <input
          type="number"
          min={1}
          max={168}
          required
          value={hours}
          onChange={(e) => set(Number(e.target.value))}
        />
      </label>
    </Approve>
  );
}

function Evidence({ run }: { run: Run }) {
  const ev = run.evidence;
  return (
    <article className="trace stack">
      <div className="between">
        <code>{run.id}</code>
        <Flag value={run.state} />
      </div>
      <div className="small muted">
        输入 v{run.version}　{run.channel}　尝试 {run.attempts} 次　{run.steps}{" "}
        步　费用 {run.cost} 分<br />
        {run.versions.workflow}　{run.versions.template}　{run.versions.tool}　
        {run.versions.rule}　
        {run.versions.model === "disabled" ? "未调用模型" : run.versions.model}
      </div>
      {run.error && <p className="danger-text">{run.error}</p>}
      {run.history.map((h) => (
        <div key={h.attempt} className="small">
          第 {h.attempt} 次　{status[h.status] ?? h.status}　{h.error}
        </div>
      ))}
      {ev?.steps?.map((step) => (
        <div className="small" key={step.index}>
          {step.index}. {step.title}　{step.expected}　{step.source}
          <code>{step.digest}</code>
        </div>
      ))}
      {ev?.matrix?.map((c) => (
        <div key={c.id} className="small">
          <strong>
            {c.id}　{c.requirement}
          </strong>
          <p>
            {c.status}　{c.source}
          </p>
        </div>
      ))}
      {ev?.checks && <p className="small">{ev.checks.join("、")}</p>}
      {ev && (
        <details>
          <summary>查看核对记录</summary>
          <pre>{JSON.stringify(ev, null, 2)}</pre>
        </details>
      )}
    </article>
  );
}

function Drawer({
  id,
  close,
  update,
}: {
  id: string;
  close: () => void;
  update: Update;
}) {
  const data = useData<CaseRow>("/ops/requests/" + id, 6500);
  const item = data.data;
  const staff = useSession();
  const done = () => {
    void data.reload();
    update();
  };
  const review = staff?.role !== "support";
  const path = "/ops/requests/" + id;
  const s = item && byId(item.service);
  const operations = s && item.fields ? operationList(s, item.fields) : [];
  const frozenCase = item?.receipts?.some(
    (r) =>
      r.status === "unknown" ||
      (r.kind === "issued" && r.status === "confirmed"),
  );
  const active =
    item &&
    !frozenCase &&
    !["draft", "closed", "waiting", "released"].includes(item.state);
  return (
    <Modal title="需求详情" drawer close={close}>
      <Feedback error={data.error} retry={() => data.reload()} />
      {!item && data.loading && <Loading />}
      {item && s && (
        <div className="case-body">
          <div className="between">
            <h2>{s.name}</h2>
            <Flag value={item.state} />
          </div>
          <p className="small muted">{item.id}</p>
          <dl className="facts">
            <div>
              <dt>客户节点</dt>
              <dd>{stages[item.stage]}</dd>
            </div>
            <div>
              <dt>办理时限</dt>
              <dd>{stamp(item.due)}</dd>
            </div>
            <div>
              <dt>输入版本</dt>
              <dd>v{item.version}</dd>
            </div>
            <div>
              <dt>接管人</dt>
              <dd>{item.handler || "未接管"}</dd>
            </div>
          </dl>
          {item.tickets
            .filter((t) => t.state === "open")
            .map((t) => (
              <div className="feedback error" key={t.id}>
                <TriangleAlert size={17} />
                {t.kind}
              </div>
            ))}
          {item.tasks.map((t) => (
            <div className="between line" key={t.id}>
              <span>
                {t.label}　{stamp(t.due)}
              </span>
              <Flag value={t.state} />
            </div>
          ))}
          {review &&
            item.service === "app" &&
            !!item.markets?.length &&
            item.state !== "closed" && <MarketComparison item={item} />}
          {!!item.candidates?.length && (
            <div className="stack candidate">
              <h3>待放行清单</h3>
              {item.candidates.map((c) => (
                <div key={c.name}>
                  <b>{c.name}</b>
                  <code>{c.digest || "本人领取指引"}</code>
                </div>
              ))}
            </div>
          )}
          {item.markets?.map((m) => (
            <div key={m.channel} className="between line">
              <span>
                {m.channel}　<Flag value={m.state} />
              </span>
              {item.state === "market_review" && m.state === "prepared" && (
                <MarketReview id={id} channel={m.channel} done={done} />
              )}
              {["queued", "failed", "prepared"].includes(m.state) &&
                ["hold", "exception", "review"].includes(item.state) && (
                  <Approve
                    label={"重跑" + m.channel}
                    subject={id}
                    done={done}
                    action={(reason) =>
                      post(path + "/retry", { reason, channel: m.channel })
                    }
                    impact="只替换该市场的待审核材料，其他市场保持原状。"
                  />
                )}
            </div>
          ))}
          {review && item.fields && Object.keys(item.fields).length > 0 && (
            <Entries
              title="锁定信息与权属"
              open={item.service === "software" || item.service === "works"}
            >
              {s.fields
                .filter((f) => item.fields?.[f.key] != null)
                .map((f) => (
                  <div key={f.key} className="kv">
                    <span>{f.label}</span>
                    <span>{String(item.fields![f.key])}</span>
                  </div>
                ))}
              {operations.map((op) => (
                <div key={op.id} className="kv">
                  <span>操作 {op.number}</span>
                  <div>
                    {op.title && <strong>{op.title}</strong>}
                    <p>{op.action}</p>
                    {op.expected && <p>预期结果　{op.expected}</p>}
                    <small className="muted">
                      {item.files?.find(
                        (file) =>
                          file.area === "original" && file.slot === op.slot.key,
                      )?.name || "待补充截图"}
                    </small>
                  </div>
                </div>
              ))}
            </Entries>
          )}
          {review && item.policy?.reference && (
            <Entries title="文档依据与公开案例">
              <DocumentSources
                key={item.id}
                reference={item.policy.reference}
                topics={item.referenceTopics}
              />
            </Entries>
          )}
          {review && item.policy?.rule && <CasePanel item={item} done={done} />}
          {review &&
            item.service === "acceptance" &&
            item.state === "review" && (
              <EvidenceLinks
                key={item.version}
                version={item.version}
                rid={id}
                done={done}
              />
            )}
          {!!item.runs?.length && (
            <Entries
              title={"生产执行 · " + item.runs.length}
              open={item.state === "exception"}
            >
              {item.runs.map((r) => (
                <Evidence key={r.id} run={r} />
              ))}
            </Entries>
          )}
          {!!item.files?.length && (
            <Entries title={"原件与内部核验文件 · " + item.files.length}>
              {item.files.map((f) => (
                <div key={f.id} className="file-line">
                  <div>
                    <strong>{f.name}</strong>
                    <p className="small">
                      {f.area === "original" ? "原件" : "内部材料"}　
                      {Math.ceil(f.size / 1024)} KB
                    </p>
                    <code>{f.digest}</code>
                  </div>
                  {!!item.authority && (
                    <Approve
                      label="核验文件"
                      subject={f.name}
                      done={done}
                      impact="本次原件或内部文件读取将留痕。仅用于本单核对，使用后及时清理。"
                      action={(reason) =>
                        download(path + "/files/" + f.id, f.name, { reason })
                      }
                    />
                  )}
                </div>
              ))}
            </Entries>
          )}
          <Entries title="公开时间线">
            {item.timeline.map((e) => (
              <div className="between" key={e.stage + e.at}>
                {stages[e.stage]}
                <span>{stamp(e.at)}</span>
              </div>
            ))}
          </Entries>
          {!!item.audit?.length && (
            <Entries title="操作记录">
              {item.audit.map((e, i) => (
                <div key={i} className="small">
                  <b>
                    {e.actor}　{e.action}
                  </b>
                  　{stamp(e.at)}
                  <p>{e.reason}</p>
                  {e.trace && <code>{e.trace}</code>}
                </div>
              ))}
            </Entries>
          )}
          {!!item.events?.length && (
            <Entries title="事件投递">
              {item.events.map((e) => (
                <div key={e.id} className="between small">
                  <span>
                    {e.kind}　尝试 {e.tries} 次
                  </span>
                  <Flag value={e.status} />
                </div>
              ))}
            </Entries>
          )}
          <div className="tools row">
            {active && !item.replacing && !item.taskBlocked && (
              <Tasks item={item} done={done} />
            )}
            {review &&
              active &&
              item.state !== "hold" &&
              (item.service !== "app" ||
                item.markets?.some((m) => !m.receipt)) && (
                <Approve
                  label="暂停接管"
                  subject={id}
                  done={done}
                  action={(reason) => post(path + "/takeover", { reason })}
                  impact="停止本单内部执行并由你接管。确认原因后可重跑，已提交的外部申请不受影响。"
                />
              )}
            {review &&
              item.service === "manual" &&
              item.state === "released" && (
                <Approve
                  label="重新生成说明书"
                  subject={id}
                  done={done}
                  action={(reason) => post(path + "/rebuild", { reason })}
                  impact="沿用锁定资料重新生成文件。当前版本仍可领取，新版本需另行复核放行。"
                />
              )}
            {review &&
              !frozenCase &&
              item.service !== "app" &&
              ["hold", "exception", "review", "case"].includes(item.state) && (
                <Approve
                  label="重跑任务"
                  subject={id}
                  done={done}
                  action={(reason) => post(path + "/retry", { reason })}
                  impact="沿用锁定输入生成新的内部版本，旧候选将失效。不会再次提交外部申请。"
                />
              )}
            {review && item.submitted != null && !!item.authority && (
              <Approve
                label="撤回授权"
                style="danger"
                subject={id}
                done={done}
                action={(reason) => post(path + "/revoke", { reason })}
                impact="停止本单办理和领取，无法自动恢复。已外送的办件需另行核实撤回。"
              />
            )}
            {review && item.state === "review" && item.reviewToken && (
              <Approve
                key={item.reviewToken}
                label="质检放行"
                style="primary"
                subject={id}
                done={done}
                action={(reason) =>
                  post(path + "/release", {
                    reason,
                    expected: item.reviewToken,
                  })
                }
                impact={
                  item.replacing
                    ? "复核新版图文后，整套替换当前文件。旧下载入口立即失效，已下载副本无法收回。"
                    : "请确认逐项核验原件、截图脱敏和交付清单。放行后本人可领取，已下载副本无法收回。"
                }
              />
            )}
            <button className="btn secondary" onClick={close}>
              关闭详情
            </button>
          </div>
        </div>
      )}
    </Modal>
  );
}

function OrderRow({ row, show }: { row: Row; show: () => void }) {
  const ref = useRef<HTMLButtonElement>(null);
  const signature = [row.state, row.stage, row.handler, row.incidents].join(
    "/",
  );
  const prev = useRef(signature);
  useEffect(() => {
    if (
      prev.current !== signature &&
      !matchMedia("(prefers-reduced-motion: reduce)").matches
    ) {
      ref.current?.animate(
        [{ backgroundColor: "#e4edff" }, { backgroundColor: "transparent" }],
        { duration: 700 },
      );
    }
    prev.current = signature;
  }, [signature]);
  const due = row.task_due || row.due;
  const urgent =
    due < Date.now() + 86400000 &&
    !["released", "closed", "draft"].includes(row.state);
  return (
    <button
      ref={ref}
      className="queue-row"
      onClick={show}
      aria-label={"查看 " + row.id}
    >
      <span>
        <strong>{byId(row.service).name}</strong>
        <code>{row.id}</code>
      </span>
      <span>
        <Flag value={row.state} />
        {row.incidents > 0 && (
          <span className="incident">{row.incidents} 项异常</span>
        )}
      </span>
      <span className="public-node">{stages[row.stage]}</span>
      <span className={urgent ? "danger-text" : ""}>
        {stamp(due)}
        {urgent && <small>{due < Date.now() ? "已超时" : "24 小时内"}</small>}
      </span>
      <span>{row.handler || "—"}</span>
      <ChevronRight size={18} />
    </button>
  );
}

export function Queue() {
  const list = useData<Row[]>("/ops/requests", 5000);
  const [id, open] = useState(
    new URLSearchParams(location.search).get("request") || "",
  );
  const [search, filter] = useState("");
  const [scope, choose] = useState("all");
  const [service, pick] = useState("");
  const frozen = useRef<Row[]>([]);
  const data = list.data ?? [];
  if (!id || !frozen.current.length) frozen.current = data;
  const groups: Record<string, (r: Row) => boolean> = {
    all: () => true,
    alert: (r) => r.state === "exception" || r.incidents > 0,
    review: (r) => r.state === "review",
    waiting: (r) => r.state === "waiting",
    working: (r) => !["draft", "closed", "released"].includes(r.state),
  };
  const rows = frozen.current.filter(
    (r) =>
      groups[scope](r) &&
      (!service || r.service === service) &&
      (r.id.toLowerCase().includes(search.toLowerCase().trim()) ||
        byId(r.service).name.includes(search.trim())),
  );
  return (
    <>
      <div className="page-title between">
        <div>
          <h1>办理队列</h1>
          <p>异常与临期优先，时间按北京时间显示</p>
        </div>
        <Reload load={list.reload} busy={list.loading} />
      </div>
      <section className="sheet">
        <div className="filters between">
          <div className="row scopes">
            {Object.entries({
              all: "全部",
              alert: "异常",
              review: "待复核",
              waiting: "待客户",
              working: "在办",
            }).map(([k, v]) => (
              <button
                key={k}
                aria-pressed={scope === k}
                onClick={() => choose(k)}
              >
                {v} <b>{data.filter(groups[k]).length}</b>
              </button>
            ))}
          </div>
          <div className="row find">
            <select
              aria-label="选择套餐"
              value={service}
              onChange={(e) => pick(e.target.value)}
            >
              <option value="">全部套餐</option>
              {services.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.short}
                </option>
              ))}
            </select>
            <label>
              <Search size={16} />
              <input
                aria-label="搜索需求"
                value={search}
                placeholder="需求单号或服务名称"
                onChange={(e) => filter(e.target.value)}
              />
            </label>
          </div>
        </div>
        <Feedback error={list.error} retry={() => list.reload()} />
        <div className="queue-row queue-head">
          <span>服务与单号</span>
          <span>内部状态</span>
          <span>客户进度</span>
          <span>办理时限</span>
          <span>接管人</span>
        </div>
        {rows.map((r) => (
          <OrderRow key={r.id} row={r} show={() => open(r.id)} />
        ))}
        {!list.data && list.loading ? (
          <Loading />
        ) : (
          !rows.length && (
            <Empty>没有匹配的需求。核销后，需求会自动出现在这里。</Empty>
          )
        )}
      </section>
      {id && (
        <Drawer
          id={id}
          update={list.reload}
          close={() => {
            open("");
            history.replaceState(null, "", "/ops/");
          }}
        />
      )}
    </>
  );
}
