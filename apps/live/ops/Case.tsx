import { useState, type FormEvent } from "react";
import {
  ArrowLeft,
  CheckCheck,
  ClipboardCheck,
  Download,
  History,
  RefreshCw,
} from "lucide-react";
import {
  ApiError,
  byId,
  download,
  operationList,
  post,
  request,
  stamp,
  stages,
  useAction,
  useData,
  type Values,
} from "../../../packages/ui/api";
import { Feedback, Loading, Modal } from "../../../packages/ui/common";
import {
  DocumentSources,
  type Reference,
  type Topics,
} from "../../ops/DocumentSources";

export interface Summary {
  id: string;
  service: string;
  stage: string;
  state: string;
  updated: number;
  created: number;
  due: number;
  incidents: number;
  task_due: number | null;
}
interface Detail extends Summary {
  fields: Values;
  authority: number;
  version: number;
  digest?: string;
  policy?: { reference?: Reference };
  referenceTopics?: Record<string, Topics>;
  files: {
    id: string;
    name: string;
    digest: string;
    area: string;
    slot: string;
    size: number;
    expires: number;
  }[];
  candidates: { blob_id: string; name: string; size: number; digest: string }[];
  reviewToken?: string;
  reviewDownloads: Record<string, number | null>;
  tasks: { id: string; label: string; state: string; due: number }[];
  options: { key: string; label: string }[];
  markets: { channel: string; state: string }[];
  audit: { at: number; actor: string; action: string; reason: string }[];
  receipts: {
    id: string;
    kind: string;
    at: number;
    channel: string;
    case_no: string;
  }[];
  runs: {
    id: string;
    state: string;
    channel: string;
    error: string;
    started: number;
    finished: number;
    attempts: number;
  }[];
}
export const states: Record<string, string> = {
  draft: "待填写",
  queued: "排队中",
  processing: "自动处理中",
  review: "待复核",
  case: "待核实办件",
  waiting: "待本人办理",
  exception: "需处理",
  hold: "已接管",
  released: "已放行",
  closed: "已关闭",
  succeeded: "已完成",
  failed: "未完成",
  working: "执行中",
  retry: "等待重试",
  cancelled: "已取消",
  missing: "需补件",
  done: "完成",
  pending: "待办",
  expired: "逾期",
};
const receipts: Record<string, string> = {
  submitted: "提交凭据",
  accepted: "受理凭据",
  issued: "核发原件",
  correction: "补正通知",
  rejected: "不予登记通知",
};
const steps: Record<string, string[]> = {
  processing: ["submitted", "rejected"],
  submitted: ["accepted", "correction", "rejected"],
  accepted: ["issued", "correction", "rejected"],
};
const actions: Record<string, string> = {
  release: "核对并放行",
  retry: "重新处理",
  takeover: "暂停并接管",
  revoke: "撤回授权",
  rebuild: "重新排版",
  tasks: "指定待办",
  receipts: "登记机构凭据",
};
const reasons: Record<string, string> = {
  release: "已逐件核对当前版本、授权与交付范围",
  retry: "已查明原因并重新处理",
  takeover: "需要人工核实资料",
  rebuild: "按锁定资料重新排版",
  receipts: "已通过受理机构核验原件和授权",
  tasks: "请本人补充指定资料",
};
const kb = (n: number) =>
  n >= 1048576
    ? (n / 1048576).toFixed(1) + " MB"
    : Math.max(1, Math.ceil(n / 1024)) + " KB";
const base = (r: Detail) => "/ops/requests/" + r.id;
function Handle({
  order,
  verb,
  close,
  updated,
}: {
  order: Detail;
  verb: string;
  close: () => void;
  updated: () => void;
}) {
  const action = useAction();
  const [kind, choose] = useState(
    verb === "receipts" ? steps[order.stage]?.[0] : "file",
  );
  const reg = ["works", "software"].includes(order.service);
  const last = order.receipts[0];
  const options = (
    <label>
      指定材料
      <select name="slot" required>
        {order.options.map((o) => (
          <option key={o.key} value={o.key}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
  function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    action.run(async () => {
      const body: Record<string, unknown> = { reason: data.get("reason") };
      if (verb === "release") body.expected = order.reviewToken;
      if (verb === "retry" && order.service === "app")
        body.channel = data.get("channel");
      if (verb === "tasks") {
        Object.assign(body, {
          kind,
          hours: Number(data.get("hours")),
          slot: data.get("slot") || "",
        });
      }
      if (verb === "receipts") {
        const file = data.get("original") as File;
        const ext = file.name.split(".").pop()?.toLowerCase();
        if (
          !ext ||
          !["pdf", "png", "jpg", "jpeg"].includes(ext) ||
          !file.size ||
          file.size > 12 * 1024 * 1024
        )
          throw new ApiError(422, "请提交 12 MB 以内的 PDF 或静态图片。");
        const upload = await request(base(order) + "/original?ext=" + ext, {
          method: "POST",
          body: file,
          headers: { "Content-Type": "application/octet-stream" },
        });
        const original = await upload.json();
        Object.assign(body, original, {
          kind,
          verified: data.has("verified"),
          at: Date.parse(String(data.get("at")) + "+08:00"),
          ...Object.fromEntries(
            ["channel", "caseNo", "title", "owner", "version"].map((k) => [
              k,
              data.get(k),
            ]),
          ),
        });
        if (kind === "correction")
          Object.assign(body, {
            slot: data.get("slot"),
            due: Date.parse(String(data.get("due")) + "+08:00"),
          });
      }
      await post(base(order) + "/" + verb, body);
      updated();
    });
  }
  return (
    <Modal
      title={actions[verb]}
      close={() => {
        if (!action.busy) close();
      }}
    >
      <form onSubmit={send}>
        {verb === "release" && (
          <>
            <p>
              请确认已下载、打开并逐一核对本版文件。放行后客户可以直接领取。
            </p>
            {order.candidates.map((f) => (
              <strong key={f.blob_id}>
                {f.name} · {kb(f.size)}
              </strong>
            ))}
            <label className="check">
              <input required type="checkbox" />
              文件、权属和授权范围均已核对，本次可以交付。
            </label>
          </>
        )}
        {verb === "revoke" && (
          <p>
            本单将停止处理，已放行的文件也会停止领取。涉及已提交的办件，还需联系受理机构。
          </p>
        )}
        {verb === "retry" && order.service === "app" && (
          <label>
            目标市场
            <select name="channel">
              {order.markets.map((m) => (
                <option key={m.channel}>{m.channel}</option>
              ))}
            </select>
          </label>
        )}
        {verb === "tasks" && (
          <>
            <label>
              待办类型
              <select value={kind} onChange={(e) => choose(e.target.value)}>
                <option value="file">补充指定材料</option>
                {reg && (
                  <>
                    <option value="identity">本人实名核验</option>
                    <option value="sign">本人签署</option>
                    <option value="authorize">本人授权</option>
                  </>
                )}
              </select>
            </label>
            {kind === "file" && options}
            <label>
              预计完成时限（小时）
              <input
                type="number"
                name="hours"
                min={1}
                max={168}
                defaultValue={72}
                required
              />
            </label>
          </>
        )}
        {verb === "receipts" && (
          <>
            <p className="note">
              先下载核对本版登记包。请按机构原件逐项录入，系统不代替机构验签。代领证书须上传核发的
              PDF 原件。
            </p>
            <label>
              凭据类型
              <select value={kind} onChange={(e) => choose(e.target.value)}>
                {steps[order.stage]?.map((k) => (
                  <option key={k} value={k}>
                    {receipts[k]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              受理机构
              <input
                name="channel"
                defaultValue={last?.channel}
                required
                minLength={3}
              />
            </label>
            <label>
              办件号
              <input
                name="caseNo"
                defaultValue={last?.case_no}
                required
                minLength={3}
              />
            </label>
            <label>
              原件上的名称
              <input name="title" required />
            </label>
            <label>
              版本
              <input name="version" required />
            </label>
            <label>
              权利人
              <input name="owner" required />
            </label>
            <label>
              发生时间（北京时间）
              <input type="datetime-local" name="at" required />
            </label>
            {kind === "correction" && (
              <>
                {options}
                <label>
                  补正截止（北京时间）
                  <input type="datetime-local" name="due" required />
                </label>
              </>
            )}
            <label>
              机构原件
              <input
                name="original"
                type="file"
                accept=".pdf,.png,.jpg,.jpeg"
                required
              />
            </label>
            <label className="check">
              <input type="checkbox" name="verified" required />
              已在官方渠道核对原件、办理状态、签章及本单授权。
            </label>
          </>
        )}
        <label>
          操作依据
          <input
            name="reason"
            required
            minLength={2}
            maxLength={160}
            defaultValue={reasons[verb]}
            placeholder="请简述依据，勿含个人信息"
          />
        </label>
        <Feedback {...action} />
        <button
          className={"btn " + (verb === "revoke" ? "danger" : "primary")}
          disabled={action.busy}
        >
          {action.busy ? "处理中…" : "确认" + actions[verb]}
        </button>
      </form>
    </Modal>
  );
}
export function Case({
  rid,
  back,
  changed,
}: {
  rid: string;
  back: () => void;
  changed: () => void;
}) {
  const remote = useData<Detail>("/ops/requests/" + rid, 7000);
  const [editing, set] = useState<{ order: Detail; verb: string }>();
  const action = useAction();
  const item = remote.data;
  if (!item)
    return (
      <div className="stack">
        <button className="link" onClick={back}>
          <ArrowLeft size={16} />
          返回
        </button>
        <Feedback error={remote.error} retry={() => remote.reload()} />
        {remote.loading && <Loading />}
      </div>
    );
  const service = byId(item.service);
  const ready = item.state === "review";
  const downloads = item.reviewDownloads ?? {};
  const required = Object.keys(downloads).length;
  const remaining = Object.values(downloads).filter((at) => !at).length;
  const needsDownload = !required || remaining > 0;
  const canAct = !["draft", "closed", "released", "waiting"].includes(
    item.state,
  );
  const values = [
    ...service.fields,
    ...operationList(service, item.fields).flatMap((op) =>
      op.fields.map((f) => ({
        ...f,
        label: "操作 " + op.number + " · " + f.label,
      })),
    ),
  ];
  const files = item.files.filter(
    (b) => !item.candidates.some((c) => c.blob_id === b.id),
  );
  function file(key: string, name: string, size: number, digest: string) {
    return (
      <button
        className="inspect"
        key={key}
        disabled={action.busy}
        onClick={() =>
          action.run(async () => {
            await download("/ops/requests/" + rid + "/files/" + key, name, {
              reason: "逐件核对本单资料与版本",
            });
            await remote.reload();
          }, "已交给浏览器下载，请打开文件核对。")
        }
      >
        <span>
          {name}
          <small>
            {kb(size)} · SHA-256 {digest.slice(0, 12)}…
          </small>
          {key in downloads && (
            <small className={downloads[key] ? "review-done" : "review-todo"}>
              {downloads[key]
                ? "本账号已下载　" + stamp(downloads[key])
                : "待下载核对"}
            </small>
          )}
        </span>
        <Download size={18} />
      </button>
    );
  }
  function button(verb: string, featured = false) {
    return (
      <button
        className={"btn " + (featured ? "primary" : "secondary")}
        disabled={action.busy || (featured && needsDownload)}
        onClick={() => set({ order: item!, verb })}
      >
        {featured && <ClipboardCheck size={17} />}
        {actions[verb]}
      </button>
    );
  }
  return (
    <section className="stack enter">
      <div className="between">
        <button className="link" onClick={back}>
          <ArrowLeft size={17} />
          返回列表
        </button>
        <button
          className="link"
          disabled={remote.loading}
          onClick={() => remote.reload()}
        >
          <RefreshCw size={16} />
          刷新
        </button>
      </div>
      <Feedback error={remote.error} retry={() => remote.reload()} />
      <div className="between">
        <div>
          <h1>{service.name}</h1>
          <small>
            {item.id} · 输入版本 {item.version}
          </small>
        </div>
        <span className="tag">{states[item.state]}</span>
      </div>
      <div className="case-grid">
        <div className="stack">
          <article className="desk-panel stack">
            <div className="between">
              <h2>办理资料</h2>
              <small>客户节点 · {stages[item.stage]}</small>
            </div>
            {!Object.keys(item.fields).length ? (
              <p className="muted">暂无可核对的锁定资料。</p>
            ) : (
              <dl className="values">
                {values
                  .filter(
                    (f) =>
                      item.fields[f.key] != null && item.fields[f.key] !== "",
                  )
                  .map((f) => (
                    <div key={f.key}>
                      <dt>{f.label}</dt>
                      <dd>
                        {Array.isArray(item.fields[f.key])
                          ? (item.fields[f.key] as string[]).join("、")
                          : String(item.fields[f.key])}
                      </dd>
                    </div>
                  ))}
              </dl>
            )}
            {!!item.tasks.length && (
              <>
                <h3>本人待办</h3>
                {item.tasks.map((t) => (
                  <p key={t.id}>
                    {t.label} · {states[t.state] ?? t.state} · {stamp(t.due)}
                  </p>
                ))}
              </>
            )}
          </article>
          {item.policy?.reference && (
            <details className="desk-panel fold" open={false}>
              <summary>本单文档规范与公开案例</summary>
              <DocumentSources
                reference={item.policy.reference}
                topics={item.referenceTopics}
              />
            </details>
          )}
          <details className="desk-panel fold">
            <summary>操作与审计记录</summary>
            <div className="stack">
              {item.audit.map((a, i) => (
                <div key={i}>
                  <p>{a.action}</p>
                  <small>
                    {stamp(a.at)} · {a.actor} {a.reason}
                  </small>
                </div>
              ))}
            </div>
          </details>
        </div>
        <div className="stack">
          <article className="desk-panel stack">
            <h2>
              <CheckCheck size={20} />
              复核与交付
            </h2>
            {item.candidates.length ? (
              item.candidates.map((f) =>
                file(f.blob_id, f.name, f.size, f.digest),
              )
            ) : (
              <p className="muted">
                {item.state === "released"
                  ? "当前版本已放行。"
                  : "暂无待放行文件。"}
              </p>
            )}
            <Feedback {...action} />
            {(ready || item.state === "case") && (
              <p className="muted small" role="status">
                {!required
                  ? "未找到当前版本的复核文件，请先检查处理记录。"
                  : remaining
                    ? `请用本账号下载并核对${ready ? "上方文件" : "下方的登记核对包"}，还差 ${remaining} 件。下载记录 24 小时内有效。`
                    : "已下载本版所需文件。请打开文件核实内容后再确认。"}
              </p>
            )}
            {ready && button("release", true)}
            {item.state === "case" && button("receipts", true)}
            {canAct && (
              <div className="row">
                {[
                  "review",
                  "processing",
                  "queued",
                  "case",
                  "exception",
                ].includes(item.state) && button("takeover")}
                {["exception", "hold", "review", "case"].includes(item.state) &&
                  button("retry")}
                {!["submitted", "accepted"].includes(item.stage) &&
                  (!["works", "software"].includes(item.service) || !ready) &&
                  button("tasks")}
              </div>
            )}
            {item.service === "manual" &&
              item.state === "released" &&
              button("rebuild")}
            {item.authority === 1 &&
              item.state !== "closed" &&
              item.state !== "draft" && (
                <button
                  className="link danger-text"
                  onClick={() => set({ order: item, verb: "revoke" })}
                >
                  撤回授权并停止办理
                </button>
              )}
          </article>
          {!!files.length && item.authority === 1 && (
            <article className="desk-panel stack">
              <h2>原件与内部材料</h2>
              {files.map((f) => file(f.id, f.name, f.size, f.digest))}
            </article>
          )}
          {!!item.receipts.length && (
            <article className="desk-panel stack">
              <h2>机构回执</h2>
              {item.receipts.map((r) => (
                <div key={r.id}>
                  {receipts[r.kind]} · {r.channel}
                  <small>
                    {r.case_no} · {stamp(r.at)}
                  </small>
                </div>
              ))}
            </article>
          )}
          <article className="desk-panel stack">
            <h2>
              <History size={18} />
              处理记录
            </h2>
            {!item.runs.length && <small>需求锁定后将自动开始处理。</small>}
            {item.runs.map((r) => (
              <div key={r.id}>
                <p>
                  {r.channel} {states[r.state] ?? r.state} · 第 {r.attempts} 次
                </p>
                <small>
                  {stamp(r.started)} {r.error}
                </small>
              </div>
            ))}
          </article>
        </div>
      </div>
      {editing && (
        <Handle
          {...editing}
          close={() => set(undefined)}
          updated={() => {
            set(undefined);
            action.setNotice("操作已记录。");
            void remote.reload();
            changed();
          }}
        />
      )}
    </section>
  );
}
