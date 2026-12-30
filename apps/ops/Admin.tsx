import { useState } from "react";
import {
  post,
  roleNames,
  stamp,
  useData,
  useSession,
} from "../../packages/ui/api";
import { Feedback } from "../../packages/ui/common";
import { Approve, Empty, Reload, type Update } from "./controls";

type Package = {
  id: string;
  name: string;
  sku: string;
  issue: number;
  deliver: number;
  dispatch: number;
  daily: number;
  mode: string;
  allowlist: string;
  template: string;
  workflow: string;
  max_cost: number;
  max_steps: number;
  max_seconds: number;
};
const modes: Record<string, string> = {
  paused: "暂停新单",
  limited: "限量演练",
  internal: "内部演练",
};
function Configuration({ item, done }: { item: Package; done: Update }) {
  const [p, set] = useState({
    ...item,
    allowlist: JSON.parse(item.allowlist) as string[],
  });
  const change = (k: string, v: unknown) =>
    set((prev) => ({ ...prev, [k]: v }));
  return (
    <article className="entry stack">
      <div className="between">
        <h3>
          {p.name}　<code>{p.sku}</code>
        </h3>
        <span className="tag neutral">{modes[item.mode]}</span>
      </div>
      <div className="settings-grid">
        <label>
          开放方式
          <select
            value={p.mode}
            onChange={(e) => change("mode", e.target.value)}
          >
            {Object.entries(modes).map(([k, v]) => (
              <option value={k} key={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        {(["daily", "max_cost", "max_steps", "max_seconds"] as const).map(
          (k, i) => (
            <label key={k}>
              {["每日上限", "费用上限（分）", "步骤上限", "时长上限（秒）"][i]}
              <input
                type="number"
                min={0}
                value={p[k]}
                onChange={(e) => change(k, Number(e.target.value))}
              />
            </label>
          ),
        )}
        <label>
          模板版本
          <select
            value={p.template}
            onChange={(e) => change("template", e.target.value)}
          >
            <option>page-1</option>
            <option>page-2</option>
          </select>
        </label>
        <label>
          流程版本
          <select
            value={p.workflow}
            onChange={(e) => change("workflow", e.target.value)}
          >
            <option>flow-1</option>
            <option>flow-2</option>
          </select>
        </label>
      </div>
      {p.mode === "limited" && (
        <div className="row">
          演练名单
          {["甲", "乙"].map((a) => (
            <label className="check" key={a}>
              <input
                type="checkbox"
                checked={p.allowlist.includes(a)}
                onChange={(e) =>
                  change(
                    "allowlist",
                    e.target.checked
                      ? [...p.allowlist, a]
                      : p.allowlist.filter((x) => x !== a),
                  )
                }
              />
              {a}
            </label>
          ))}
        </div>
      )}
      <div className="between">
        <div className="row">
          {(["issue", "dispatch", "deliver"] as const).map((k, i) => (
            <label className="check" key={k}>
              <input
                type="checkbox"
                checked={!!p[k]}
                onChange={(e) => change(k, +e.target.checked)}
              />
              {["允许发码", "演练回调发码", "允许领取"][i]}
            </label>
          ))}
        </div>
        <Approve
          label="保存配置"
          subject={p.name}
          impact={
            (!p.deliver ? "在途和已放行订单将暂停领取。" : "") +
            (p.mode === "paused"
              ? "暂停接收新单，原订单可查。"
              : "新权益使用此配置。") +
            "可重新选择原版本恢复，新配置不会覆盖已锁定输入。"
          }
          done={done}
          action={(reason) =>
            post("/ops/packages/" + p.id, {
              reason,
              mode: p.mode,
              daily: p.daily,
              issue: !!p.issue,
              deliver: !!p.deliver,
              dispatch: !!p.dispatch,
              allowlist: p.mode === "limited" ? p.allowlist : [],
              template: p.template,
              workflow: p.workflow,
              max_cost: p.max_cost,
              max_seconds: p.max_seconds,
              max_steps: p.max_steps,
            })
          }
        />
      </div>
    </article>
  );
}

export function Settings() {
  const packages = useData<Package[]>("/ops/packages");
  const users =
    useData<{ id: string; role: string; enabled: number }[]>("/ops/accounts");
  const me = useSession();
  return (
    <>
      <div className="page-title between">
        <div>
          <h1>权限与开关</h1>
          <p>仅作用于本地演练，真实渠道和自动放量未开放。</p>
        </div>
        <Reload busy={packages.loading} load={packages.reload} />
      </div>
      <Feedback error={packages.error} retry={() => packages.reload()} />
      <section className="sheet">
        {packages.data?.map((p) => (
          <Configuration
            key={JSON.stringify(p)}
            item={p}
            done={packages.reload}
          />
        ))}
      </section>
      <section className="sheet">
        <h2 className="entry">演练账号</h2>
        <Feedback error={users.error} retry={() => users.reload()} />
        {users.data?.map((u) => (
          <div className="entry between" key={u.id}>
            <b>
              {u.id}　{roleNames[u.role]}
            </b>
            <div className="row">
              <span>{u.enabled ? "已启用" : "已禁用"}</span>
              <Approve
                subject={u.id}
                label={u.enabled ? "撤销权限" : "恢复权限"}
                disabled={u.id === me?.account}
                style={u.enabled ? "danger" : "secondary"}
                impact="现有会话会立即失效。恢复权限后，账号需要重新登录。"
                action={(reason) =>
                  post("/ops/accounts/" + u.id, { reason, enabled: !u.enabled })
                }
                done={users.reload}
              />
            </div>
          </div>
        ))}
      </section>
    </>
  );
}

interface Health {
  pending: number;
  failed: number;
  oldest: number;
  leases: number;
  tickets: number;
  cost: number;
  audit: {
    ref: string;
    actor: string;
    at: number;
    action: string;
    reason: string;
  }[];
}
export function Monitor() {
  const h = useData<Health>("/ops/health", 15000);
  const list = useData<
    {
      id: string;
      ref: string;
      kind: string;
      status: string;
      tries: number;
      error?: string;
      created: number;
    }[]
  >("/ops/events", 15000);
  return (
    <>
      <div className="page-title between">
        <h1>运行与审计</h1>
        <Reload
          load={() => {
            h.reload();
            list.reload();
          }}
          busy={h.loading || list.loading}
        />
      </div>
      <Feedback
        error={h.error ?? list.error}
        retry={() => {
          h.reload();
          list.reload();
        }}
      />
      {h.data && (
        <section className="sheet entry">
          <dl className="funnel metrics">
            {Object.entries({
              待投递: h.data.pending,
              投递失败: h.data.failed,
              过期租约: h.data.leases,
              未结工单: h.data.tickets,
              "模型费用（分）": h.data.cost,
              最早积压: stamp(h.data.oldest),
            }).map(([name, n]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{n}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}
      <section className="sheet">
        <h2 className="entry">异常投递</h2>
        {list.data
          ?.filter((e) => e.status === "failed")
          .map((e) => (
            <div key={e.id} className="entry between">
              <span>
                {e.ref}　{e.kind}　{e.error}
              </span>
              <Approve
                label="重新投递"
                subject={e.id}
                impact="按原事件编号补投，已确认的处理不会重复执行。"
                action={(reason) =>
                  post("/ops/events/" + e.id + "/redeliver", { reason })
                }
                done={list.reload}
              />
            </div>
          ))}
        {list.data && !list.data.some((e) => e.status === "failed") && (
          <Empty>暂无失败投递</Empty>
        )}
      </section>
      <section className="sheet">
        <h2 className="entry">最近审计记录</h2>
        {h.data?.audit.map((e, i) => (
          <div className="entry between" key={i}>
            <div>
              <b>
                {e.actor}　{e.action}
              </b>
              <p>{e.reason}</p>
              <code>{e.ref}</code>
            </div>
            <span>{stamp(e.at)}</span>
          </div>
        ))}
      </section>
    </>
  );
}
