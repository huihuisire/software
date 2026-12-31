import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  CalendarClock,
  Check,
  ChevronRight,
  CircleCheck,
  Clock3,
  Download,
  FileCheck2,
  FolderOpen,
  KeyRound,
  LockKeyhole,
  RefreshCw,
  ShieldCheck,
  Ticket,
  UploadCloud,
} from "lucide-react";
import {
  ApiError,
  base,
  live,
  logout,
  applicable,
  byId,
  download,
  operationList,
  post,
  stages,
  stamp,
  upload,
  useAction,
  useData,
  useSession,
  type Slot,
  type Value,
  type Values,
} from "../../packages/ui/api";
import { Back, Feedback, Loading, Modal } from "../../packages/ui/common";
import { FieldInput, OperationList, todayInChina } from "./Fields";
import { RegistrationFields } from "./RegistrationFields";
import { PilotQuote, exceptions, type Quote } from "./PilotQuote";

interface Summary {
  id: string;
  service: string;
  name: string;
  stage: string;
  updated: number;
  notice: string | null;
}
interface Draft {
  quote?: Quote;
  fields: Values;
  revision: number;
  files: { slot: string; name: string; size: number }[];
  markets: string[];
  agency: boolean;
}
interface Task {
  id: string;
  label: string;
  kind: string;
  content?: string;
  slot: string;
  due: number;
}
interface Result {
  id: string;
  name: string;
  kind: string;
  link?: string;
  expires: number;
}
interface Detail extends Summary {
  draft?: Draft;
  timeline: { stage: string; at: number }[];
  task?: Task;
  results?: Result[];
  markets?: { channel: string; state: string }[];
}

export function Claim({ initial = "" }: { initial?: string }) {
  const [code, setCode] = useState(initial);
  const [found, setFound] = useState<{
    service: string;
    name: string;
    expires: number;
  }>();
  const action = useAction();
  const user = useSession();
  function submit() {
    action.run(async () => {
      if (!code.trim()) throw new ApiError(422, "请输入店铺提供的服务码。");
      if (!found) {
        setFound(await post("/claims/check", { code: code.trim() }));
        setTimeout(() => document.getElementById("verified")?.focus(), 30);
      } else {
        const res = await post<{ id: string }>("/claims", {
          code: code.trim(),
        });
        location.assign("/me/" + res.id);
      }
    });
  }
  return (
    <section className="panel stack">
      <span className="symbol">
        <Ticket />
      </span>
      <h1>使用服务码</h1>
      {found ? (
        <div className="stack enter">
          <div className="summary-box" tabIndex={-1} id="verified">
            <h2>{found.name}</h2>
            <p>{byId(found.service).outcome}</p>
            <p className="muted small">
              此服务将绑定到账号 {user?.account}，请核对后继续。
            </p>
          </div>
          <Feedback {...action} />
          <div className="between">
            <button
              className="link"
              disabled={action.busy}
              onClick={() => {
                setFound(undefined);
                action.setError("");
              }}
            >
              返回修改
            </button>
            <button
              className="btn primary"
              disabled={action.busy}
              onClick={submit}
            >
              {action.busy ? "核销中…" : "确认使用"}
              <ArrowRight size={17} />
            </button>
          </div>
        </div>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <p>每个服务码对应一项服务，核销后可用同一账号在其他设备续填。</p>
          <label>
            店铺服务码
            <input
              autoFocus
              data-secret
              required
              type="text"
              value={code}
              readOnly={action.busy}
              onChange={(e) => {
                setCode(e.target.value);
                action.setError("");
              }}
              maxLength={80}
              placeholder="粘贴完整服务码"
              autoComplete="off"
              spellCheck={false}
              aria-invalid={!!action.error}
            />
          </label>
          <Feedback {...action} />
          <button className="btn primary" disabled={action.busy}>
            {action.busy ? "正在核对…" : "核对套餐"}
            <ArrowRight size={17} />
          </button>
          <a className="link" href="/check?service=manual">
            没有服务码？先做资料自查
          </a>
        </form>
      )}
    </section>
  );
}

const noticeKinds: Record<string, string> = {
  ...stages,
  task: "有一项本人待办",
  replaced: "最终结果已更新",
};
function Notices() {
  const feed = useData<
    { id: string; ref: string; kind: string; created: number }[]
  >("/me/inbox", 12000);
  return (
    <details className="notices">
      <summary>
        办理通知
        <span className="inline">
          {feed.data?.length ? "最近 " + feed.data.length + " 条" : "查看记录"}{" "}
          <ChevronRight size={16} />
        </span>
      </summary>
      <Feedback error={feed.error} retry={() => feed.reload()} />
      {feed.loading && !feed.data && <Loading />}
      {feed.data?.length === 0 && <p>暂时没有办理通知。</p>}
      {feed.data?.map((n) => (
        <a key={n.id} href={"/me/" + n.ref}>
          <span>
            <b>{noticeKinds[n.kind] ?? "办理进度已更新"}</b>
            <small>{n.ref}</small>
          </span>
          <time>{stamp(n.created)}</time>
          <ChevronRight size={16} />
        </a>
      ))}
      <p>这里记录通知发出时的状态。打开需求查看最新进度。</p>
    </details>
  );
}

export function MyRequests() {
  const list = useData<Summary[]>("/me/requests", 8000);
  const inbox = useData<{ id: string; service: string; created: number }[]>(
    "/me/dispatches",
    8000,
  );
  const [code, receive] = useState("");
  const read = useAction();
  return (
    <main className="medium stack">
      <div className="between">
        <h1>我的需求</h1>
        <a className="btn secondary" href="/claim">
          <KeyRound size={17} />
          使用服务码
        </a>
      </div>
      <Feedback error={list.error} retry={() => list.reload()} />
      {inbox.data?.map((d) => (
        <section className="panel between" key={d.id}>
          <span>
            {byId(d.service).name}　{stamp(d.created)}
          </span>
          <button
            className="btn primary"
            disabled={read.busy}
            onClick={() =>
              read.run(async () => {
                const data = await post<{ code: string }>(
                  "/me/dispatches/" + d.id + "/open",
                );
                receive(data.code);
                inbox.reload();
              })
            }
          >
            读取店铺服务码
          </button>
        </section>
      ))}
      {code && <Claim key={code} initial={code} />}
      <Feedback {...read} />
      <Feedback error={inbox.error} retry={() => inbox.reload()} />
      {list.loading && !list.data && <Loading />}
      {list.data && !list.data.length && (
        <section className="panel empty">
          <FolderOpen size={44} />
          <h2>还没有需求</h2>
          <p>核销店铺服务码后，草稿和进度会显示在这里。</p>
          <a className="btn primary" href="/claim">
            使用服务码
          </a>
        </section>
      )}
      {!!list.data?.length && (
        <div className="request-list">
          {list.data.map((r) => (
            <a key={r.id} href={"/me/" + r.id}>
              <div>
                <h2>{r.name}</h2>
                <span className="small muted">{r.id}</span>
              </div>
              <div className="list-meta">
                <div>
                  <Stage value={r.stage} />
                  <small className="muted">{stamp(r.updated)}</small>
                </div>
                <ChevronRight size={20} />
              </div>
            </a>
          ))}
        </div>
      )}
      <Notices />
      <a href="/preferences" className="link">
        通知与营销许可
      </a>
    </main>
  );
}

function Stage({ value }: { value: string }) {
  return (
    <span
      className={
        "tag " +
        ([
          "rejected",
          "refunded",
          "withdrawn",
          "expired",
          "draft_expired",
          "paused",
        ].includes(value)
          ? "warn"
          : ["ready", "issued"].includes(value)
            ? "ok"
            : "")
      }
    >
      {stages[value]}
    </span>
  );
}
function Upload({
  slot,
  name,
  description,
  error,
  disabled,
  onUpload,
}: {
  slot: Slot;
  name?: string;
  description?: string;
  error?: string;
  disabled: boolean;
  onUpload: (file: File) => Promise<void>;
}) {
  const op = useAction();
  const [retry, setRetry] = useState<File>();
  const send = (file: File) =>
    op.run(async () => {
      setRetry(file);
      await onUpload(file);
      setRetry(undefined);
    });
  return (
    <div className="upload">
      <label htmlFor={"file-" + slot.key}>
        {slot.label}
        {description && <span className="upload-action">{description}</span>}
        <small>
          {slot.types.join(" / ").toUpperCase()}，单个文件最多 12 MB
        </small>
      </label>
      <div className="file-area">
        <input
          id={"file-" + slot.key}
          aria-invalid={!!error}
          aria-describedby={error ? "issue-" + slot.key : undefined}
          type="file"
          disabled={disabled || op.busy}
          accept={slot.types.map((x) => "." + x).join(",")}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) send(file);
          }}
        />
        {name ? <FileCheck2 size={20} /> : <UploadCloud size={20} />}
        <span>{op.busy ? "正在上传并检查…" : name || "选择文件"}</span>
        {name && <small>重新选择</small>}
      </div>
      {error && (
        <div id={"issue-" + slot.key}>
          <Feedback error={error} />
        </div>
      )}
      <Feedback {...op} retry={retry ? () => send(retry) : undefined} />
    </div>
  );
}

function Form({
  rid,
  service,
  draft,
  done,
}: {
  rid: string;
  service: string;
  draft: Draft;
  done: () => void;
}) {
  const s = byId(service);
  const [v, set] = useState<Values>(draft.fields);
  const [step, next] = useState(0);
  const [files, setFiles] = useState(
    Object.fromEntries(draft.files.map((i) => [i.slot, i.name])),
  );
  const [invalid, errors] = useState<Record<string, string>>({});
  const [saving, saveStatus] = useState("已保存");
  const [saveError, saveFail] = useState("");
  const [conflicted, conflict] = useState(false);
  const [sending, sendStatus] = useState(0);
  const [fileIssue, markFile] = useState<{ slot: string; message: string }>();
  const [confirm, setConfirm] = useState(false);
  const [discard, setDiscard] = useState<{
    key: string;
    value: Value;
    title: string;
    attachments?: string;
    focus: string;
  }>();
  const action = useAction();
  const heading = useRef<HTMLHeadingElement>(null);
  const revision = useRef(draft.revision);
  const last = useRef(JSON.stringify(draft.fields));
  const pending = useRef(Promise.resolve());
  const queued = useRef(0);
  const editing = useRef(last.current);
  const timer = useRef<number | undefined>(undefined);
  const nextFocus = useRef("");
  const outOfScope = service === "pilot" ? exceptions(v) : [];
  const mi =
    service === "app" && draft.markets.includes(live ? "小米" : "小米演练");
  const description = Array.from(String(v.description || "").trim()).length;
  const fields = s.fields
    .filter((i) => applicable(i, v) && !(live && i.key === "source"))
    .map((i) =>
      i.key === "brief" && mi && description > 34
        ? { ...i, optional: false }
        : i,
    );
  const operations = operationList(s, v);
  const slots = operations.length
    ? operations.map((op) => op.slot)
    : s.uploads
        .filter((i) => applicable(i, v))
        .map((i) =>
          service === "app" && i.key === "screen4"
            ? { ...i, optional: !mi, label: i.label + (mi ? "" : "（可选）") }
            : i,
        );
  const remaining = operations.filter((op) => !files[op.slot.key]);
  const screenshots = slots.filter(
    (i) => i.key.startsWith("screen") && files[i.key],
  ).length;
  const locked = action.busy || sending > 0 || conflicted;
  function checkConflict(e: unknown) {
    if (
      e instanceof ApiError &&
      e.status === 409 &&
      e.message.includes("草稿已更新")
    ) {
      conflict(true);
      setConfirm(false);
      saveStatus("草稿有变化");
      saveFail(e.message);
    }
  }
  function persist(values: Values) {
    window.clearTimeout(timer.current);
    const serialized = JSON.stringify(values);
    const save = async () => {
      if (serialized === last.current) {
        saveStatus(serialized === editing.current ? "已保存" : "待保存");
        saveFail("");
        return;
      }
      saveStatus("正在保存…");
      try {
        const data = await post<{ revision: number }>(
          "/requests/" + rid + "/draft",
          { revision: revision.current, fields: values },
        );
        last.current = serialized;
        revision.current = data.revision;
        saveStatus(serialized === editing.current ? "已保存" : "待保存");
        saveFail("");
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) conflict(true);
        saveStatus("未保存");
        saveFail(
          e instanceof ApiError ? e.message : "网络中断，输入仍保留在本页。",
        );
        throw e;
      }
    };
    queued.current++;
    pending.current = pending.current.then(save, save).finally(() => {
      queued.current--;
    });
    return pending.current;
  }
  useEffect(() => {
    if (conflicted) return;
    editing.current = JSON.stringify(v);
    // An undo can match the last receipt while a different order is still in flight.
    if (editing.current === last.current && !queued.current) {
      saveStatus("已保存");
      saveFail("");
      return;
    }
    saveStatus("待保存");
    timer.current = window.setTimeout(() => persist(v).catch(() => {}), 500);
    return () => window.clearTimeout(timer.current);
  }, [v, conflicted]);
  useEffect(() => {
    const block = (e: BeforeUnloadEvent) => {
      if (JSON.stringify(v) !== last.current || queued.current) {
        e.preventDefault();
        e.returnValue = true;
      }
    };
    window.addEventListener("beforeunload", block);
    return () => window.removeEventListener("beforeunload", block);
  }, [v]);
  useEffect(() => {
    heading.current?.focus();
  }, [step]);
  useEffect(() => {
    if (!nextFocus.current || discard) return;
    document.getElementById(nextFocus.current)?.focus();
    nextFocus.current = "";
  }, [v, discard]);
  function change(key: string, value: Value, focus = "", confirmed = false) {
    const values = { ...v, [key]: value };
    for (const f of s.fields) if (!applicable(f, values)) delete values[f.key];
    const nextFiles = { ...files };
    for (const f of s.uploads)
      if (!applicable(f, values)) delete nextFiles[f.key];
    const nextOps = operationList(s, values);
    const removed = operations.filter(
      (op) => !nextOps.some((next) => next.id === op.id),
    );
    const attachments = s.uploads
      .filter((f) => files[f.key] && !nextFiles[f.key])
      .map((f) => f.label)
      .join("、");
    const hasFiles = !!attachments || removed.some((op) => files[op.slot.key]);
    if (
      !confirmed &&
      (hasFiles || removed.some((op) => op.fields.some((f) => v[f.key])))
    ) {
      setDiscard({
        key,
        value,
        focus,
        attachments,
        title:
          key === "source"
            ? "切换资料方式"
            : attachments
              ? "更改资料选项"
              : "删除操作 " + removed[0].number,
      });
      return;
    }
    if (!nextOps.length) delete values.stepOrder;
    const nextErrors = { ...invalid, [key]: "" };
    for (const op of removed) {
      for (const field of op.fields) {
        delete values[field.key];
        delete nextErrors[field.key];
      }
      delete nextFiles[op.slot.key];
    }
    if (key !== "consent" && values.consent) values.consent = false;
    const apply = () => {
      nextFocus.current = focus;
      setDiscard(undefined);
      setFiles(nextFiles);
      set(values);
      if (key === "description" && mi) delete nextErrors.brief;
      errors(nextErrors);
      action.setError("");
    };
    if (hasFiles) {
      // Commit a removed attachment before that stable key can be reused.
      action.run(async () => {
        await persist(values);
        apply();
      });
    } else apply();
  }
  function askQuote(intent: "request" | "cancel") {
    action.run(async () => {
      await persist(v);
      try {
        await post<Quote>("/requests/" + rid + "/quote", {
          revision: revision.current,
          action: intent,
          previous: draft.quote?.id,
        });
        done();
      } catch (e) {
        checkConflict(e);
        throw e;
      }
    });
  }
  function move(to: number) {
    const bad: Record<string, string> = {};
    if (to > step && step === 0) {
      for (const f of [...fields, ...operations.flatMap((op) => op.fields)]) {
        const val = v[f.key];
        if (f.optional && !val) continue;
        if (!val || (Array.isArray(val) && !val.length) || !String(val).trim())
          bad[f.key] = "请填写" + f.label;
        if (
          f.type === "number" &&
          (!Number.isInteger(Number(val)) ||
            Number(val) < 1 ||
            Number(val) > (f.max ?? 80))
        )
          bad[f.key] = "请输入 1 至 " + f.max + " 的整数";
        if (
          f.key === "package" &&
          !/^[a-zA-Z]\w*(\.[a-zA-Z]\w*)+$/.test(String(val))
        )
          bad[f.key] = "请填写正确的包名，例如 com.example.app";
        if (f.type === "date" && String(val) > todayInChina())
          bad[f.key] = "请选择实际日期";
        if (
          f.key === "alias" &&
          ["无", String(v.title).trim()].includes(String(val).trim())
        )
          bad.alias = "简称需与全称不同，没有简称请留空。";
        if (f.key === "sourceSize" && !/^[1-9][0-9]{0,9}$/.test(String(val)))
          bad.sourceSize = "请填写正整数。";
      }
      if (
        service === "manual" &&
        !live &&
        v.source === "自有测试站" &&
        v.role !== "项目管理员"
      )
        bad.role = "请填写项目管理员，或选择上传截图。";
      if (mi) {
        const units = Array.from(String(v.title || "")).reduce(
          (total, ch) => total + (ch.codePointAt(0)! <= 127 ? 1 : 2),
          0,
        );
        if (units > 30)
          bad.title =
            "小米应用名称最多 30 个英文字符，汉字按 2 个计算。请核对登记名称。";
        if (description < 20)
          bad.description = "请根据实际功能填写至少 20 个字符。";
        if (description > 34 && !String(v.brief || "").trim())
          bad.brief = "应用介绍超过 34 个字符，请另填一句话简介。";
      }
    }
    errors(bad);
    if (Object.keys(bad).length) {
      const input = document.getElementById("field-" + Object.keys(bad)[0]);
      const section = input?.closest("details");
      if (section) section.open = true;
      input?.focus();
      return;
    }
    if (to > step && step === 1) {
      const missing = slots.find((i) => !i.optional && !files[i.key]);
      function invalidFile(slot: string, message: string) {
        markFile({ slot, message });
        document.getElementById("file-" + slot)?.focus();
      }
      if (missing) return invalidFile(missing.key, "请上传" + missing.label);
      if (service === "app" && files.screen5 && !files.screen4)
        return invalidFile("screen4", "截图需要连续编号，请先上传竖屏截图 4。");
      if (
        service === "manual" &&
        slots.length &&
        !slots.some((i) => files[i.key])
      )
        return invalidFile(slots[0].key, "请至少上传一张截图。");
    }
    markFile(undefined);
    action.run(async () => {
      const returning = step === 2 && to < step && v.consent;
      const nextValues = returning ? { ...v, consent: false } : v;
      await persist(nextValues);
      if (returning) set(nextValues);
      next(to);
    });
  }
  function submit() {
    action.run(async () => {
      await persist(v);
      try {
        await post("/requests/" + rid + "/submit", {
          revision: revision.current,
        });
      } catch (e) {
        checkConflict(e);
        throw e;
      }
      setConfirm(false);
      done();
    });
  }
  return (
    <section className="panel stack form-panel">
      <div className="between">
        <span className="tag">{s.name}</span>
        <small className="muted" role="status">
          {saving}
        </small>
      </div>
      <ol className="steps">
        {["基本信息", "准备资料", "确认提交"].map((text, i) => (
          <li
            key={text}
            className={i <= step ? "reached" : ""}
            aria-current={i === step ? "step" : undefined}
          >
            <b>{i < step ? <Check size={15} /> : i + 1}</b>
            {text}
          </li>
        ))}
      </ol>
      <div className="stack enter" key={step}>
        <h1 ref={heading} tabIndex={-1}>
          {["填写基本信息", "准备办理资料", "确认本次需求"][step]}
        </h1>
        {draft.markets.length > 0 && (
          <p className="note">
            {draft.agency ? "代上架" : "材料套餐"}　{draft.markets.join("、")}
          </p>
        )}
        {step === 0 && (
          <>
            {service === "pilot" && (
              <p className="note">{s.limitation} 至少需要管理员和记录管理。</p>
            )}
            {service === "software" || service === "works" ? (
              <RegistrationFields
                service={service}
                fields={fields}
                values={v}
                change={change}
                errors={invalid}
              />
            ) : (
              <div className="form-grid">
                {fields.map((f) => (
                  <FieldInput
                    key={f.key}
                    field={f}
                    value={v[f.key]}
                    change={(value) => change(f.key, value)}
                    error={invalid[f.key]}
                  />
                ))}
              </div>
            )}
            {service === "pilot" && (
              <PilotQuote
                reasons={outOfScope}
                quote={draft.quote}
                locked={locked}
                act={askQuote}
              />
            )}
            {operations.length > 0 && s.operations && (
              <OperationList
                operations={operations}
                ids={s.operations.ids}
                values={v}
                files={files}
                errors={invalid}
                locked={locked}
                change={change}
                reorder={(keys, focus) => change("stepOrder", keys, focus)}
              />
            )}
            {!live && service === "manual" && v.source === "自有测试站" && (
              <p className="note">
                演练站点仅提供「项目管理员」角色，可新建项目、查询项目和查看统计。其他角色或软件请改用上传截图。
              </p>
            )}
          </>
        )}
        {step === 1 && (
          <>
            {slots.length > 0 ? (
              <>
                <p className="muted">
                  仅上传本单所需的脱敏材料。传输中断可重新选择原文件续传。
                </p>
                {service === "manual" && (
                  <div className="note upload-count" role="status">
                    <strong>
                      已上传 {operations.length - remaining.length} /{" "}
                      {operations.length} 张
                    </strong>
                    <span>
                      {remaining.length
                        ? "每项操作对应一张截图。至少上传一张，其余可按待办补充。"
                        : "截图已齐，请核对文件与操作是否对应。"}
                    </span>
                  </div>
                )}
                {service === "app" && (
                  <div role="status" className="note upload-count">
                    <strong>已上传 {screenshots} 张截图</strong>
                    <span>
                      {mi
                        ? "请按展示顺序上传 4 至 5 张不同的竖图。"
                        : "请按展示顺序上传 3 至 5 张不同的竖图。"}
                      请使用同一版本的真实画面，宽度至少 320 像素。
                    </span>
                  </div>
                )}
                {service === "software" && (
                  <p className="note">
                    请提供本次软件的程序正文和原始文档，保留已有目录与原始顺序。名称、版本和权属需与本单一致。请勿上传真实签章、证件或涉密资料。
                  </p>
                )}
                {service === "works" && (
                  <p className="note">
                    {v.category === "美术"
                      ? "按「01-作者署名.png」标注图集顺序与署名，多张原图合为 ZIP。"
                      : "原作需能核对名称、版本和作者，章节或场次按顺序编号。"}{" "}
                    {v.creation !== "独创" && (
                      <>
                        授权原件需能核对作品名称、作者署名、权利人。
                        {v.creation === "改编" && "改编还需标明原作来源。"}
                      </>
                    )}
                    请保持原件完整，无法核实时转人工。
                  </p>
                )}
                {service === "acceptance" && (
                  <>
                    <p className="note">
                      请按示例提供合同条款与证据。测试记录需列明环境、输入、预期和实际结果。涉及变更，请在证据的
                      against 字段写明变更后的条款编号与正文。
                    </p>
                    <div className="row">
                      <a
                        className="link"
                        download
                        href={base + "examples/contract.txt"}
                      >
                        下载合同条款示例
                      </a>
                      <a
                        className="link"
                        download
                        href={base + "examples/facts.json"}
                      >
                        下载证据清单示例
                      </a>
                    </div>
                  </>
                )}
                {slots.map((i, index) => (
                  <Upload
                    key={i.key}
                    slot={i}
                    error={
                      fileIssue?.slot === i.key ? fileIssue.message : undefined
                    }
                    description={
                      operations[index]?.title || operations[index]?.action
                    }
                    name={files[i.key]}
                    disabled={locked}
                    onUpload={async (file) => {
                      sendStatus((n) => n + 1);
                      try {
                        await persist(v);
                        const uploaded = await upload(
                          rid,
                          i.key,
                          file,
                          undefined,
                          revision.current,
                        );
                        if (uploaded.revision !== undefined)
                          revision.current = uploaded.revision;
                        setFiles((old) => ({ ...old, [i.key]: file.name }));
                        markFile(undefined);
                        action.setError("");
                      } catch (e) {
                        checkConflict(e);
                        throw e;
                      } finally {
                        sendStatus((n) => n - 1);
                      }
                    }}
                  />
                ))}
              </>
            ) : (
              <div className="summary-box stack">
                <ShieldCheck />
                <h2>
                  {live
                    ? "无需补充材料"
                    : service === "pilot"
                      ? "模板范围已确定"
                      : "使用自有测试站"}
                </h2>
                <p>
                  {service === "pilot"
                    ? "本次仅处理选定模块，无需提供外来代码。"
                    : live
                      ? "请核对后提交。"
                      : "将从演练站点采集三项操作，自动遮盖个人信息，无需额外上传。"}
                </p>
              </div>
            )}
          </>
        )}
        {step === 2 && (
          <>
            <dl className="review-lines">
              {fields
                .filter((f) => !f.optional || !!v[f.key])
                .map((f) => (
                  <div key={f.key}>
                    <dt>{f.label}</dt>
                    <dd>
                      {Array.isArray(v[f.key])
                        ? (v[f.key] as string[]).join("、")
                        : String(v[f.key])}
                    </dd>
                  </div>
                ))}
              {operations.map((op) => (
                <div key={op.id} className="operation-review">
                  <dt>操作 {op.number}</dt>
                  <dd>
                    {op.title && <strong>{op.title}</strong>}
                    <p>{op.action}</p>
                    {op.expected && (
                      <p className="small">预期结果　{op.expected}</p>
                    )}
                    <small
                      className={files[op.slot.key] ? "op-file" : "op-missing"}
                    >
                      {files[op.slot.key] || "未上传截图，提交后需按待办补充"}
                    </small>
                  </dd>
                </div>
              ))}
              {!operations.length &&
                slots
                  .filter((i) => files[i.key])
                  .map((i) => (
                    <div key={i.key}>
                      <dt>{i.label}</dt>
                      <dd>{files[i.key]}</dd>
                    </div>
                  ))}
              <div>
                <dt>交付内容</dt>
                <dd>{s.outcome}</dd>
              </div>
            </dl>
            <p className="note">
              {s.limitation} 提交后锁定本次范围，不能自行修改。文件保留 30 天。
              {live
                ? "请自行留存原件，已提交的资料仅用于本次办理。"
                : "结案后最迟 30 天清理表单。演练仅使用合成资料。"}
            </p>
            <label className="check">
              <input
                type="checkbox"
                checked={!!v.consent}
                onChange={(e) => change("consent", e.target.checked)}
              />
              我确认信息真实，并授权仅为本单办理处理上述资料。
            </label>
          </>
        )}
      </div>
      <Feedback
        error={saveError}
        retry={
          conflicted
            ? undefined
            : () => {
                action.setError("");
                persist(v).catch(() => {});
              }
        }
      />
      {conflicted && (
        <button
          type="button"
          className="link"
          onClick={() => location.reload()}
        >
          重新加载其他设备的草稿（本页未保存内容会丢失）
        </button>
      )}
      {!confirm && !saveError && <Feedback {...action} />}
      <div className="between">
        {step > 0 ? (
          <button
            className="btn secondary"
            disabled={locked}
            onClick={() => move(step - 1)}
          >
            上一步
          </button>
        ) : (
          <button
            className="link"
            disabled={locked}
            onClick={() =>
              action.run(async () => {
                await persist(v);
                if (live) await logout();
                else location.assign("/me");
              })
            }
          >
            保存并退出
          </button>
        )}
        {step < 2 ? (
          <button
            className="btn primary"
            disabled={locked || outOfScope.length > 0}
            onClick={() => move(step + 1)}
          >
            下一步
            <ArrowRight size={17} />
          </button>
        ) : (
          <button
            className="btn primary"
            disabled={locked || !v.consent}
            onClick={() => setConfirm(true)}
          >
            提交需求
          </button>
        )}
      </div>
      {discard && (
        <Modal
          title={discard.title}
          close={() => {
            if (!action.busy) setDiscard(undefined);
          }}
        >
          <div className="stack">
            <p>
              {discard.attachments
                ? "更改后会从草稿移除不再适用的" + discard.attachments + "。"
                : discard.key === "source"
                  ? "切换后会移除整份操作清单和已关联的截图。"
                  : "这项操作的文字和截图将从草稿移除，其他操作会按顺序重新编号。"}
              移除后无法撤销。
            </p>
            <Feedback {...action} />
            <div className="between">
              <button
                className="btn secondary"
                disabled={action.busy}
                onClick={() => setDiscard(undefined)}
              >
                保留内容
              </button>
              <button
                className="btn danger"
                disabled={locked}
                onClick={() =>
                  change(discard.key, discard.value, discard.focus, true)
                }
              >
                {action.busy ? "正在保存…" : "确认移除"}
              </button>
            </div>
          </div>
        </Modal>
      )}
      {confirm && (
        <Modal
          title="提交后将锁定需求"
          close={() => {
            if (!action.busy) setConfirm(false);
          }}
        >
          <div className="stack">
            <p>
              确认提交「{s.name}」？之后只能按指定待办补充材料或完成本人手续。
            </p>
            <Feedback {...action} />
            <div className="between">
              <button
                className="btn secondary"
                disabled={locked}
                onClick={() => setConfirm(false)}
              >
                返回核对
              </button>
              <button
                className="btn primary"
                disabled={locked}
                onClick={submit}
              >
                {action.busy ? "提交中…" : "确认提交"}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </section>
  );
}

function Pending({
  task,
  item,
  done,
}: {
  task: Task;
  item: Detail;
  done: () => void;
}) {
  const service = byId(item.service);
  const slot =
    task.slot && service.operations
      ? { ...service.operations.upload, key: task.slot }
      : service.uploads.find((i) => i.key === task.slot);
  const [confirmation, set] = useState(false);
  const [file, store] = useState<{ id: string; name: string }>();
  const action = useAction();
  return (
    <section className="task-box stack">
      <div className="between">
        <span className="tag warn">需要你办理</span>
        <small>
          <CalendarClock size={15} /> 北京时间 {stamp(task.due)} 前
        </small>
      </div>
      <h2>{task.label}</h2>
      {slot && task.content && <small className="muted">{task.content}</small>}
      {slot ? (
        <Upload
          slot={slot}
          name={file?.name}
          disabled={action.busy}
          onUpload={async (f) => {
            const res = await upload(item.id, task.slot, f, task.id);
            store({ id: res.file, name: f.name });
          }}
        />
      ) : (
        <>
          <p>{task.content}</p>
          <label className="check">
            <input
              type="checkbox"
              checked={confirmation}
              onChange={(e) => set(e.target.checked)}
            />
            已阅读并确认完成本项手续
          </label>
        </>
      )}
      <Feedback {...action} />
      <button
        className="btn primary"
        disabled={action.busy || (!file && !confirmation)}
        onClick={() =>
          action.run(async () => {
            await post(
              "/me/tasks/" + task.id + "/complete",
              slot ? { file: file?.id } : { confirmed: confirmation },
            );
            done();
          })
        }
      >
        {action.busy ? "提交中…" : slot ? "提交指定补件" : "确认已完成"}
      </button>
    </section>
  );
}

function Delivery({ results }: { results: Result[] }) {
  const action = useAction();
  return (
    <section className="delivery stack">
      <h2>
        <FileCheck2 size={22} /> 最终结果
      </h2>
      {results.map((r) => (
        <div className="between" key={r.id}>
          <div>
            <p>{r.name}</p>
            {r.expires && (
              <small className="muted">请于 {stamp(r.expires)} 前保存</small>
            )}
          </div>
          {r.link ? (
            <a href={r.link} className="btn primary">
              本人领取指引
              <ArrowUpRight size={16} />
            </a>
          ) : (
            <button
              className="btn primary"
              disabled={action.busy}
              onClick={() =>
                action.run(
                  () => download("/me/results/" + r.id + "/download", r.name),
                  "已交给浏览器下载，请检查下载记录。",
                )
              }
            >
              <Download size={16} />
              领取文件
            </button>
          )}
        </div>
      ))}
      <Feedback {...action} />
      <small className="muted">领取只记录本次下载，不会代你确认收货。</small>
    </section>
  );
}

export function RequestPage({ rid }: { rid: string }) {
  const req = useData<Detail>("/me/requests/" + rid, 5000);
  const item = req.data;
  const previous = useRef("");
  const [changed, mark] = useState("");
  useEffect(() => {
    if (!item) return;
    if (previous.current && previous.current !== item.stage) mark(item.stage);
    previous.current = item.stage;
  }, [item?.stage]);
  return (
    <main className="medium">
      {!live && <Back href="/me">我的需求</Back>}
      {req.error && <Feedback error={req.error} retry={() => req.reload()} />}
      {!item && req.loading && <Loading />}
      {item &&
        (item.draft ? (
          <Form
            rid={rid}
            service={item.service}
            draft={item.draft}
            done={() => req.reload()}
          />
        ) : (
          <section className="panel stack progress">
            <div className="between">
              <span className="small muted">需求单号　{item.id}</span>
              <button
                className="link"
                disabled={req.loading}
                onClick={() => req.reload()}
              >
                <RefreshCw size={16} />
                刷新进度
              </button>
            </div>
            <h1>{item.name}</h1>
            {!live && (
              <small className="muted">本机演练 · 仅展示合成办理记录</small>
            )}
            <div
              className={"current " + (changed === item.stage ? "enter" : "")}
              key={item.stage}
              role="status"
            >
              {item.results && !req.error ? <CircleCheck /> : <Clock3 />}
              <div>
                <h2>{req.error ? "等待重新核对进度" : stages[item.stage]}</h2>
                <p>
                  {req.error
                    ? "进度暂未更新，请重试后继续。"
                    : item.notice ||
                      (item.task
                        ? "请在下方完成本次待办。"
                        : item.results
                          ? "本单已完成，可领取最终结果。"
                          : "暂时无需操作，有新进展将在这里更新。")}
                </p>
              </div>
            </div>
            {!req.error && item.task && (
              <Pending
                key={item.task.id}
                item={item}
                task={item.task}
                done={() => req.reload()}
              />
            )}
            {!req.error && item.results && <Delivery results={item.results} />}
            {item.markets && (
              <section className="stack">
                <h2>所购市场</h2>
                {item.markets.map((m) => (
                  <div className="between" key={m.channel}>
                    <span>{m.channel}</span>
                    <span className="tag neutral">{m.state}</span>
                  </div>
                ))}
              </section>
            )}
            <h2>办理记录</h2>
            <ol className="timeline">
              {[...item.timeline].reverse().map((s) => (
                <li key={s.stage + s.at}>
                  <span>{stages[s.stage]}</span>
                  <time>{stamp(s.at)}</time>
                </li>
              ))}
            </ol>
            <small className="muted">
              <LockKeyhole size={15} />{" "}
              {item.stage === "draft_expired"
                ? "草稿内容已清理。"
                : "提交信息已锁定。"}
              交易及售后请联系原店铺。
            </small>
          </section>
        ))}
    </main>
  );
}
