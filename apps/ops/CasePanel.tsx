import { useRef, useState } from "react";
import { ChevronRight } from "lucide-react";
import { Feedback } from "../../packages/ui/common";
import {
  download,
  post,
  stamp,
  useAction,
  useData,
} from "../../packages/ui/api";
import { Approve, Flag, Reason, Reload, type Update } from "./controls";
import type { CaseRow, Reflow } from "./Queue";

const receiptNames: Record<string, string> = {
  unknown: "回执不明",
  submitted: "已提交",
  accepted: "已受理",
  correction: "要求补正",
  issued: "核发记录",
  rejected: "最终未通过",
};
const labels: Record<string, string> = {
  title: "名称",
  version: "版本",
  owner: "权利人",
  request: "需求编号",
  channel: "受理机构",
  caseNo: "办件号",
  kind: "事件",
};

function ReflowDetails({ kind, plan }: { kind: string; plan: Reflow }) {
  const rows = useRef<HTMLDivElement>(null);
  if ("reason" in plan)
    return (
      <p>
        {kind}未另行试排。{plan.reason}
      </p>
    );
  const gap = plan.pages.findIndex(
    (p, i, pages) => i > 0 && p.page !== pages[i - 1].page + 1,
  );
  function showJoin() {
    const box = rows.current;
    const start = box?.querySelector("tr.after-gap");
    const head = box?.querySelector("thead");
    if (!box || !start || !head) return;
    const top =
      start.getBoundingClientRect().top - box.getBoundingClientRect().top;
    const offset =
      head.getBoundingClientRect().height +
      (start.previousElementSibling?.getBoundingClientRect().height ?? 0) * 2;
    box.focus({ preventScroll: true });
    box.scrollTo({ top: box.scrollTop + top - offset });
  }
  return (
    <div>
      <p>
        <strong>{kind}</strong>　{kind === "文档" ? "从目录起" : "全文"}非空{" "}
        <span className="reflow-value">{plan.nonempty} 行</span>，
        <span className="reflow-value">试排 {plan.total} 页</span>，
        {plan.selected === plan.total ? "全部选取" : "首尾各选 30 页"}。
      </p>
      {gap > 0 && (
        <div className="join-link">
          <span>
            未选试排第 {plan.pages[gap - 1].page + 1}
            {plan.pages[gap].page > plan.pages[gap - 1].page + 2 &&
              "–" + (plan.pages[gap].page - 1)}{" "}
            页
          </span>
          <button
            type="button"
            aria-label={kind + "定位首尾衔接处"}
            onClick={showJoin}
          >
            定位衔接处
          </button>
        </div>
      )}
      <div
        className="reflow-rows"
        ref={rows}
        tabIndex={plan.selected > 5 ? 0 : undefined}
        role="region"
        aria-label={kind + "试排页序"}
      >
        <table aria-label={kind + "试排与原行对照"}>
          <thead>
            <tr>
              <th>PDF 页</th>
              <th>试排页</th>
              <th>原文行号</th>
              <th>非空行</th>
            </tr>
          </thead>
          <tbody>
            {plan.pages.map((p, i) => (
              <tr key={p.page} className={i === gap ? "after-gap" : undefined}>
                <th scope="row">{i + 1}</th>
                <td>{p.page}</td>
                <td>
                  {p.from}–<wbr />
                  {p.to}
                </td>
                <td>{p.nonempty}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Collation({ item, done }: { item: CaseRow; done: Update }) {
  const artifact = item.files?.find((file) => file.slot === "collation");
  if (!artifact) return null;
  const run = item.runs?.find(
    (r) =>
      r.version === item.version &&
      r.state === "succeeded" &&
      r.evidence?.artifacts.some((f) => f.file === artifact.id),
  );
  const copy = run?.evidence?.collation;
  const trials = copy?.documents.flatMap((d) =>
    d.reflow ? [{ kind: d.kind, plan: d.reflow }] : [],
  );
  const filing = run?.evidence?.filing;
  if (!copy && !filing) return null;
  const available =
    !!item.authority &&
    item.state !== "closed" &&
    artifact.expires > Date.now();
  return (
    <section className="collation" aria-labelledby="collation-heading">
      <div className="between">
        <h4 id="collation-heading">
          {copy ? "登记材料核对稿" : "作品登记核对包"}
        </h4>
        <span className="tag">输入 v{item.version}</span>
      </div>
      {copy && (
        <dl>
          {copy.documents.map((doc) => (
            <div key={doc.kind}>
              <dt>
                {doc.kind}
                <small>{doc.lines} 行</small>
              </dt>
              <dd>
                <span>
                  选取 <strong>{doc.selected}</strong> / {doc.total} 页
                </span>
                <small>
                  {doc.selected === doc.total
                    ? "全部原页"
                    : "原页 " +
                      doc.ranges
                        .map(([first, last]) =>
                          first === last ? String(first) : first + "–" + last,
                        )
                        .join("、")}{" "}
                  · 每 {doc.perPage} 行分页
                </small>
                {!!doc.attention?.length && (
                  <small className="line-attention">
                    待核对 ·{" "}
                    {doc.attention
                      .slice(0, 3)
                      .map((p) => `原页 ${p.page} 非空 ${p.nonempty} 行`)
                      .join("、")}
                    {doc.attention.length > 3 &&
                      ` 等 ${doc.attention.length} 页`}
                  </small>
                )}
              </dd>
            </div>
          ))}
        </dl>
      )}
      <p className="small">
        仅供内部演练核对。
        {copy ? "包内含 PDF、逐页原文和来源索引。" : "包内含原作及来源索引。"}
        {copy?.documents.some((d) => d.attention?.length) &&
          "短页及空白行已列入清单，请按原件核实适用情形。"}
      </p>
      {trials && trials.length > 0 && (
        <details className="reflow">
          <summary>
            <span>非空行试排</span>
            <small className="when-closed">
              {trials.some((t) => "pages" in t.plan) ? "查看页序" : "查看原因"}
            </small>
            <small className="when-open">收起</small>
            <ChevronRight size={16} aria-hidden="true" />
          </summary>
          <div className="enter">
            {trials.map(({ kind, plan }) => (
              <ReflowDetails key={kind} kind={kind} plan={plan} />
            ))}
            <p>试排保留空行和原行号。原稿待核项仍需逐项确认。</p>
          </div>
        </details>
      )}
      {filing && (
        <details className="filing">
          <summary>
            <span>填表对照与签章核对</span>
            {filing.missing.length > 0 && (
              <small>{filing.missing.length} 项待补核</small>
            )}
          </summary>
          <div className="enter">
            {filing.missing.length > 0 && (
              <p>
                <strong>演练未填</strong>　{filing.missing.join("、")}。
              </p>
            )}
            <ul>
              {[...filing.notes, ...filing.checks].map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
            <p>
              以当日受理机关和通知为准。内部对照仅用于核实，不代替官网表单。
            </p>
          </div>
        </details>
      )}
      {available ? (
        <Approve
          label="下载核对包"
          subject={item.id + " · 输入 v" + item.version}
          impact="包内含委托人原始资料，仅限本单复核。下载会记录操作者与原因，使用后请清理。"
          action={(reason) =>
            download(
              "/ops/requests/" + item.id + "/files/" + artifact.id,
              artifact.name,
              { reason },
            )
          }
          done={done}
        />
      ) : (
        <small className="muted">当前核对包已不可领取</small>
      )}
    </section>
  );
}

export function CasePanel({ item, done }: { item: CaseRow; done: Update }) {
  const [caseNo, setNo] = useState(
    item.receipts?.find(
      (r) => r.status === "confirmed" || r.status === "unknown",
    )?.case_no || "DEMO-" + item.id.slice(-10),
  );
  const [event, choose] = useState("");
  const [slot, select] = useState("");
  const [until, setUntil] = useState("");
  const [raw, write] = useState("");
  const [reason, change] = useState("");
  const [verified, check] = useState(false);
  const action = useAction();
  const unknown = !!item.receipts?.some((r) => r.status === "unknown");
  const rule = item.policy?.rule;
  const deadline =
    event === "correction" && until ? until + "+08:00" : undefined;
  const rows = deadline
    ? { ...labels, slot: "补正材料", deadline: "截止时间" }
    : labels;
  const expected: Record<string, unknown> = {
    demo: true,
    title: item.fields?.title,
    version: item.fields?.version,
    owner: item.fields?.owner,
    request: item.id,
    channel: rule?.agency,
    caseNo,
    kind: event,
    ...(deadline ? { slot, deadline } : {}),
  };
  const next: Record<string, string[]> = {
    processing: ["submitted", "rejected"],
    submitted: ["accepted", "correction", "rejected"],
    accepted: ["correction", "issued", "rejected"],
  };
  let source: Record<string, unknown> = {};
  let parseError = false;
  try {
    source = JSON.parse(raw || "{}");
    if (typeof source !== "object" || !source) throw new Error();
  } catch {
    parseError = true;
    source = {};
  }
  const mismatch = Object.keys(expected).some((k) => source[k] !== expected[k]);
  const sample = () => {
    write(JSON.stringify(expected, null, 2));
    check(false);
  };
  return (
    <section className="case-panel stack">
      <h3>登记办件</h3>
      <Collation item={item} done={done} />
      {rule && (
        <div className="small muted">
          {rule.agency}　{rule.version}　有效至 {stamp(rule.valid_until)}
          <p>{JSON.parse(rule.checklist).join("、")}</p>
        </div>
      )}
      {item.receipts?.map((r) => (
        <div key={r.id} className="case-event small">
          <div className="between">
            <b>
              {receiptNames[r.kind]}　{r.case_no}
            </b>
            <Flag value={r.status} />
          </div>
          <p>
            {stamp(r.at)}　{r.actor}　{r.source}
          </p>
          {r.comparison && (
            <span className="danger-text">
              {Object.entries(JSON.parse(r.comparison))
                .filter(([, ok]) => !ok)
                .map(([k]) => k + "不一致")
                .join("、")}
            </span>
          )}
        </div>
      ))}
      {item.state === "case" && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            action.run(async () => {
              await post("/ops/requests/" + item.id + "/receipts", {
                event: "evt-" + crypto.randomUUID(),
                channel: rule?.agency,
                kind: event,
                case_no: caseNo,
                at: Date.now(),
                reason,
                verified,
                original: event === "unknown" ? null : raw,
                lookup: unknown,
                slot: event === "correction" ? slot : "",
                deadline,
              });
              choose("");
              select("");
              setUntil("");
              write("");
              change("");
              check(false);
              done();
            }, "回执已记录");
          }}
        >
          {unknown && (
            <div className="feedback error">
              上次操作结果不明，只能先查询已有回执，禁止重复提交。
            </div>
          )}
          <label>
            演练办件号
            <input
              value={caseNo}
              readOnly={
                unknown || item.receipts?.some((r) => r.status === "confirmed")
              }
              required
              onChange={(e) => {
                setNo(e.target.value);
                check(false);
              }}
            />
          </label>
          <label>
            {unknown ? "查询到的回执" : "办理事件"}
            <select
              required
              value={event}
              onChange={(e) => {
                choose(e.target.value);
                select("");
                setUntil("");
                write("");
                check(false);
                action.setNotice("");
              }}
            >
              <option value="">请选择</option>
              {[
                ...(next[item.stage] ?? []),
                ...(!unknown ? ["unknown"] : []),
              ].map((k) => (
                <option key={k} value={k}>
                  {receiptNames[k]}
                </option>
              ))}
            </select>
          </label>
          {event === "correction" && (
            <div className="stack correction-notice enter">
              <label>
                指定补正材料
                <select
                  value={slot}
                  onChange={(e) => {
                    select(e.target.value);
                    check(false);
                  }}
                  required
                >
                  <option value="">请选择</option>
                  {item.options.map((f) => (
                    <option key={f.key} value={f.key}>
                      {f.label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                通知截止时间（北京时间）
                <input
                  type="datetime-local"
                  value={until}
                  aria-describedby="correction-help"
                  onChange={(e) => {
                    setUntil(e.target.value);
                    check(false);
                  }}
                />
              </label>
              <small className="muted" id="correction-help">
                {item.referenceTopics?.[
                  item.service === "software" ? "r11-notes" : "work-notes"
                ]?.tip ??
                  (item.service === "software"
                    ? "软件登记请核对补正通知发出日。"
                    : "作品登记请核对收到补正通知的日期。")}
                {deadline
                  ? "请按原件核对截止时间和指定材料。"
                  : "留空仅按演练待办的 72 小时计时，不能用作机构期限。"}
              </small>
            </div>
          )}
          {event && event !== "unknown" && (
            <>
              <label>
                演练回执原件（JSON）
                <input
                  type="file"
                  accept=".json"
                  onChange={async (e) => {
                    const file = e.target.files?.[0];
                    if (file) {
                      if (file.size > 50000) {
                        action.setError("文件过大");
                        return;
                      }
                      write(await file.text());
                      check(false);
                    }
                  }}
                />
              </label>
              <button type="button" className="link" onClick={sample}>
                载入本机合成样例
              </button>
              <label>
                核验内容
                <textarea
                  required
                  rows={5}
                  spellCheck={false}
                  value={raw}
                  onChange={(e) => {
                    write(e.target.value);
                    check(false);
                  }}
                />
              </label>
              {raw && (
                <div className="comparison">
                  <div>
                    <b>字段</b>
                    <b>锁定信息</b>
                    <b>回执内容</b>
                  </div>
                  {Object.entries(rows).map(([k, v]) => (
                    <div key={k}>
                      <span>{v}</span>
                      <span>{String(expected[k])}</span>
                      <span
                        className={
                          expected[k] !== source[k] ? "danger-text" : ""
                        }
                      >
                        {String(source[k] ?? "缺少")}
                        {expected[k] !== source[k] ? "（不符）" : ""}
                      </span>
                    </div>
                  ))}
                </div>
              )}
              {parseError ? (
                <p className="danger-text">原件无法解析，请核对 JSON 文件。</p>
              ) : raw && mismatch ? (
                <p className="danger-text">
                  字段不匹配，将阻止此回执并留存冲突记录。
                </p>
              ) : null}
              <label className="check">
                <input
                  type="checkbox"
                  required
                  checked={verified}
                  onChange={(e) => check(e.target.checked)}
                />
                已核对原件、来源、身份及授权。演练不会发起正式申请。
              </label>
            </>
          )}
          <Reason value={reason} change={change} />
          <Feedback {...action} />
          <button
            className="btn primary"
            disabled={!event || parseError || action.busy}
          >
            {unknown ? "记录查询结果" : "核验并记录回执"}
          </button>
        </form>
      )}
    </section>
  );
}

interface Rule {
  category: string;
  agency: string;
  authorization: string;
  id: string;
  checklist: string;
  version: string;
  valid_until: number;
}
export function Rules() {
  const list = useData<Rule[]>("/ops/rules");
  const [category, pick] = useState("软件");
  const [version, set] = useState("");
  const [authorization, choose] = useState("代办并代领/代办，本人领取");
  const [checklist, input] = useState("");
  const [expires, date] = useState("");
  return (
    <>
      <div className="page-title between">
        <h1>机构规则版本</h1>
        <Reload load={list.reload} busy={list.loading} />
      </div>
      <section className="sheet">
        <div className="entry stack">
          <p>
            演练受理处的规则供本地校验。新版本只用于后续提交，在途单进入复核。
          </p>
          <div className="pair">
            <label>
              类型
              <select value={category} onChange={(e) => pick(e.target.value)}>
                {["软件", "美术", "小说", "剧本"].map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
            </label>
            <label>
              版本标识
              <input
                placeholder="demo-2"
                value={version}
                onChange={(e) => set(e.target.value)}
              />
            </label>
            <label>
              授权范围
              <select
                value={authorization}
                onChange={(e) => choose(e.target.value)}
              >
                {[
                  "代办并代领/代办，本人领取",
                  "代办并代领",
                  "代办，本人领取",
                ].map((a) => (
                  <option key={a}>{a}</option>
                ))}
              </select>
            </label>
            <label>
              有效期至
              <input
                type="date"
                value={expires}
                onChange={(e) => date(e.target.value)}
              />
            </label>
          </div>
          <label>
            资料清单（每行一项）
            <textarea
              value={checklist}
              onChange={(e) => input(e.target.value)}
            />
          </label>
          <Approve
            label="新增规则版本"
            style="primary"
            disabled={!version || !checklist.trim() || !expires}
            subject={category + " " + version}
            done={list.reload}
            impact="原版本保留，存量订单会生成复核工单。可通过新增经核实的版本切换规则。"
            action={(reason) =>
              post("/ops/rules", {
                category,
                version,
                authorization,
                valid_until: Date.parse(expires + "T23:59:59+08:00"),
                checklist: checklist.trim().split("\n"),
                reason,
              })
            }
          />
        </div>
        <Feedback error={list.error} retry={() => list.reload()} />
        {list.data?.map((r) => (
          <div className="entry" key={r.id}>
            <div className="between">
              <strong>
                {r.category}　{r.version}
              </strong>
              <span>
                {r.agency}　{stamp(r.valid_until)} 到期
              </span>
            </div>
            <p>
              {r.authorization}　{JSON.parse(r.checklist).join("、")}
            </p>
          </div>
        ))}
      </section>
    </>
  );
}
