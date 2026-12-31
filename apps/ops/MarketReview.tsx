import { useState } from "react";
import { post } from "../../packages/ui/api";
import type { CaseRow } from "./Queue";
import { Approve, Flag, type Update } from "./controls";

export function MarketReview({
  id,
  channel,
  done,
}: {
  id: string;
  channel: string;
  done: Update;
}) {
  const [state, set] = useState("approved");
  const [receipt, enter] = useState("");
  const [link, update] = useState("");
  return (
    <Approve
      label="核实审核结果"
      subject={channel + " / " + id}
      done={done}
      impact="仅在已核实授权范围和市场回执后记录。所有市场均有结果后方可放行。"
      action={(reason) =>
        post("/ops/requests/" + id + "/markets", {
          channel,
          reason,
          status: state,
          receipt,
          link: state === "listed" ? link : null,
        })
      }
    >
      <label>
        结论
        <select value={state} onChange={(e) => set(e.target.value)}>
          <option value="approved">审核通过</option>
          <option value="listed">已上线</option>
          <option value="rejected">审核未通过</option>
        </select>
      </label>
      <label>
        演练回执号
        <input
          required
          placeholder="DEMO-001"
          value={receipt}
          onChange={(e) => enter(e.target.value)}
        />
      </label>
      {state === "listed" && (
        <label>
          演练上线链接
          <input
            type="url"
            required
            placeholder="https://demo.invalid/market/app"
            value={link}
            onChange={(e) => update(e.target.value)}
          />
        </label>
      )}
    </Approve>
  );
}

export function MarketComparison({ item }: { item: CaseRow }) {
  const channels = item.markets?.map((market) => {
    const run = item.runs?.find(
      (r) =>
        r.channel === market.channel &&
        r.generation === market.generation &&
        r.version === item.version &&
        r.state === "succeeded",
    );
    const proof = run?.evidence;
    return { market, proof, rule: proof?.rule };
  });
  if (!channels?.length) return null;
  const proofs = channels.filter(({ proof }) => proof?.comparison);
  const compared = proofs.every(({ proof }) => proof?.comparison?.verified);
  return (
    <section className="market-comparison" aria-labelledby="market-heading">
      <div className="between">
        <h3 id="market-heading">市场材料核对</h3>
        <span className="tag">
          {item.policy?.agency ? "含代上架" : "仅交材料"}
        </span>
      </div>
      <table aria-label="按市场对照已生成的材料规格">
        <thead>
          <tr>
            <th scope="col">已购市场</th>
            {channels.map(({ market }) => (
              <th scope="col" key={market.channel}>
                {market.channel}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row">进度</th>
            {channels.map(({ market }) => (
              <td key={market.channel}>
                <Flag value={market.state} />
              </td>
            ))}
          </tr>
          <tr>
            <th scope="row">截图</th>
            {channels.map(({ market, rule }) => (
              <td key={market.channel}>
                {rule ? (
                  <>
                    <strong>
                      {rule.width} × {rule.height}
                    </strong>
                    <small>{rule.count} 张 PNG</small>
                    {rule.maxImageBytes && (
                      <small>单张 ≤ {rule.maxImageBytes / 1000000} MB</small>
                    )}
                  </>
                ) : (
                  "—"
                )}
              </td>
            ))}
          </tr>
          <tr>
            <th scope="row">图标</th>
            {channels.map(({ market, rule }) => (
              <td key={market.channel}>
                <span>{rule ? rule.icon + " × " + rule.icon : "—"}</span>
                {rule?.maxIconBytes && (
                  <small>≤ {rule.maxIconBytes / 1000000} MB</small>
                )}
              </td>
            ))}
          </tr>
          <tr>
            <th scope="row">规则</th>
            {channels.map(({ market, rule }) => (
              <td key={market.channel}>{rule?.version ?? "—"}</td>
            ))}
          </tr>
          <tr>
            <th scope="row">生成核对</th>
            {channels.map(({ market, proof }) => (
              <td key={market.channel}>
                {proof?.checklist
                  ? "已逐项核对"
                  : proof
                    ? "历史记录"
                    : "待核对"}
              </td>
            ))}
          </tr>
        </tbody>
      </table>
      <p className="small">
        <b>权限与 SDK　</b>
        {!proofs.length
          ? "等待本次材料检查。"
          : compared
            ? "所附清单与客户声明的标识一致，未验证实际运行行为。"
            : "仅有客户声明，缺少包信息，未验证实际运行行为。"}
      </p>
    </section>
  );
}
