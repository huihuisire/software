import { useEffect, useRef } from "react";
import { ClipboardList, Clock3, CircleCheck, ArrowRight } from "lucide-react";
import type { Values } from "../../packages/ui/api";

export interface Quote {
  id: string;
  scope: string;
  state: "pending" | "resolved" | "cancelled";
}

const messages = {
  角色: "角色需包含管理员",
  业务模块: "业务模块需包含记录管理",
  权属: "委托与交付权属需确认",
  交付形态: "交付形态超出 Web 源码与部署包范围",
};
type Category = keyof typeof messages;

export function exceptions(v: Values) {
  const reasons: Category[] = [];
  if (Array.isArray(v.roles) && v.roles.length && !v.roles.includes("管理员"))
    reasons.push("角色");
  if (
    Array.isArray(v.modules) &&
    v.modules.length &&
    !v.modules.includes("记录管理")
  )
    reasons.push("业务模块");
  if (v.rights === "需另行商议") reasons.push("权属");
  if (v.delivery === "其他交付形态，需核价") reasons.push("交付形态");
  return reasons;
}

export function PilotQuote({
  reasons,
  quote,
  locked,
  act,
}: {
  reasons: Category[];
  quote?: Quote;
  locked: boolean;
  act: (action: "request" | "cancel") => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const previous = useRef(quote?.state);
  useEffect(() => {
    if (quote?.state !== previous.current) {
      previous.current = quote?.state;
      // Don't seize focus when an operator resolves the lead during editing.
      if (quote?.state !== "resolved") heading.current?.focus();
    }
  }, [quote?.state]);
  if (!reasons.length && !quote) return null;
  const pending = quote?.state === "pending";
  const resolved = quote?.state === "resolved";
  const changed = (pending || resolved) && quote.scope !== reasons.join("、");
  const Icon = pending ? Clock3 : resolved ? CircleCheck : ClipboardList;
  const title = pending
    ? "已转售前，等待核价"
    : resolved
      ? "售前已核对范围"
      : quote
        ? "已撤回核价"
        : "当前选项需要另行核价";
  return (
    <section
      aria-labelledby="scope-heading"
      className="scope-box enter"
      data-state={quote?.state}
    >
      <span className="scope-icon">
        <Icon size={20} aria-hidden />
      </span>
      <div>
        <div role="status">
          <h2 id="scope-heading" tabIndex={-1} ref={heading}>
            {title}
          </h2>
          {quote && (
            <div className="scope-code">
              核价编号　<code>{quote.id}</code>
              <div>申请时的类别　{quote.scope}</div>
            </div>
          )}
        </div>
        {reasons.length > 0 && changed && (
          <p>
            草稿选项已变化，
            {pending ? "请撤回后再按新类别申请。" : "可按新类别重新申请。"}
          </p>
        )}
        {reasons.length > 0 && (
          <ul>
            {reasons.map((reason) => (
              <li key={reason}>{messages[reason]}</li>
            ))}
          </ul>
        )}
        {pending || resolved ? (
          <p>
            请凭编号在原店铺确认范围与费用。
            {reasons.length
              ? "只有套餐范围内的需求可以提交。"
              : pending
                ? "按当前选项提交套餐需求时，将停止本次核价。"
                : "可按当前选项提交套餐需求。"}
          </p>
        ) : reasons.length > 0 ? (
          <p>
            可以调整选项，或申请核价。售前只会收到核价编号、套餐和待核类别。项目内容留在草稿中，不会开通营销通知。
          </p>
        ) : null}
        {pending ? (
          <button
            type="button"
            className="link"
            disabled={locked}
            onClick={() => act("cancel")}
          >
            撤回核价
          </button>
        ) : (!resolved || changed) && reasons.length > 0 ? (
          <button
            type="button"
            className="btn secondary"
            disabled={locked}
            onClick={() => act("request")}
          >
            申请售前核价
            <ArrowRight size={16} />
          </button>
        ) : null}
      </div>
    </section>
  );
}
