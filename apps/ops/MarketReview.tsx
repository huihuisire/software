import { useState } from "react";
import { post } from "../../packages/ui/api";
import { Approve, type Update } from "./controls";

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
