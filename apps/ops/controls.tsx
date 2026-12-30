import { useState, type ReactNode } from "react";
import { RefreshCw, ShieldAlert } from "lucide-react";
import { Feedback, Modal } from "../../packages/ui/common";
import { useAction } from "../../packages/ui/api";

export type Update = () => unknown;
export const status: Record<string, string> = {
  draft: "草稿",
  queued: "排队",
  processing: "生产中",
  waiting: "待客户办理",
  case: "待核对回执",
  market_review: "待市场审核",
  exception: "异常",
  hold: "已接管",
  review: "待复核",
  released: "已放行",
  closed: "已关闭",
  working: "执行中",
  failed: "失败",
  succeeded: "成功",
  retry: "待重试",
  missing: "缺件",
  cancelled: "已取消",
  prepared: "已整理",
  approved: "已审核",
  listed: "已上线",
  rejected: "未通过",
  sent: "已发送",
  pending: "待处理",
  confirmed: "已确认",
  unknown: "回执未知",
  expired: "过期",
  done: "已完成",
  open: "待处理",
  resolved: "已结案",
  superseded: "已替换",
  blocked: "已阻止",
  scheduled: "已排期",
  export: "待导出",
  generated: "已生成",
  published: "已确认发布",
  withdrawn: "已撤回",
  available: "未核销",
  bound: "已绑定",
  frozen: "已冻结",
  void: "已作废",
  paid: "已付款",
  refunded: "已退款",
  active: "生效中",
  matched: "已匹配",
  interrupted: "执行中断",
};
export function Flag({ value }: { value: string }) {
  const mood = [
    "exception",
    "failed",
    "blocked",
    "unknown",
    "frozen",
    "rejected",
  ].includes(value)
    ? "bad"
    : [
          "waiting",
          "case",
          "hold",
          "missing",
          "pending",
          "review",
          "market_review",
        ].includes(value)
      ? "warn"
      : [
            "succeeded",
            "released",
            "prepared",
            "approved",
            "confirmed",
            "done",
            "published",
            "bound",
            "paid",
            "listed",
          ].includes(value)
        ? "ok"
        : "neutral";
  return <span className={"tag " + mood}>{status[value] ?? value}</span>;
}
export function Reload({ load, busy }: { load: Update; busy: boolean }) {
  return (
    <button className="btn secondary" disabled={busy} onClick={() => load()}>
      <RefreshCw size={16} />
      {busy ? "刷新中…" : "刷新"}
    </button>
  );
}
export function Empty({
  children = "暂无符合条件的记录",
}: {
  children?: ReactNode;
}) {
  return <div className="nothing">{children}</div>;
}
export function Reason({
  value,
  change,
}: {
  value: string;
  change: (v: string) => void;
}) {
  return (
    <label>
      操作原因
      <input
        required
        minLength={2}
        maxLength={160}
        value={value}
        placeholder="请简述核对依据，勿填敏感信息"
        onChange={(e) => change(e.target.value)}
      />
    </label>
  );
}
export function Approve({
  label,
  subject,
  impact,
  action,
  done,
  style = "secondary",
  disabled = false,
  children,
}: {
  label: string;
  subject: string;
  impact: string;
  action: (reason: string) => Promise<unknown>;
  done: Update;
  style?: string;
  disabled?: boolean;
  children?: ReactNode;
}) {
  const [show, open] = useState(false);
  const [reason, change] = useState("");
  const op = useAction();
  return (
    <>
      <button
        className={"btn " + style}
        disabled={disabled}
        type="button"
        onClick={() => {
          change("");
          op.setError("");
          open(true);
        }}
      >
        {label}
      </button>
      {show && (
        <Modal
          title={label}
          close={() => {
            if (!op.busy) open(false);
          }}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              op.run(async () => {
                await action(reason);
                open(false);
                done();
              });
            }}
          >
            <strong>{subject}</strong>
            <div className={"note " + (style === "danger" ? "caution" : "")}>
              <ShieldAlert size={18} />
              {impact}
            </div>
            {children}
            <Reason value={reason} change={change} />
            <Feedback {...op} />
            <div className="between">
              <button
                disabled={op.busy}
                className="btn secondary"
                type="button"
                onClick={() => open(false)}
              >
                取消
              </button>
              <button
                disabled={op.busy}
                className={"btn " + (style === "danger" ? "danger" : "primary")}
              >
                {op.busy ? "处理中…" : "确认" + label}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
