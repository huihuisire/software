import { BookOpenCheck, ChevronRight } from "lucide-react";
import { byId, post } from "../../packages/ui/api";
import topics from "../../packages/contracts/topics.json";
import { Approve, type Update } from "./controls";

type Question = keyof typeof topics;
export interface TopicFilter {
  service: string;
  topic: Question;
}
export interface TopicReport {
  days: number;
  threshold: number;
  services: {
    service: string;
    enabled: boolean;
    active: boolean;
    items: {
      topic: Question;
      count: number;
      available: number;
      blocked: boolean;
    }[];
  }[];
}

export function Topics({
  report,
  view,
  reload,
}: {
  report: TopicReport;
  view: (filter: TopicFilter) => void;
  reload: Update;
}) {
  return (
    <div className="topic-report enter">
      <div className="topic-help">
        <BookOpenCheck size={23} aria-hidden />
        <div>
          <h3>从常见问题到待审稿</h3>
          <p>
            近 {report.days} 天，同一套餐的同一问题有 {report.threshold}{" "}
            个不同的匿名访问提交，就会生成指南、图文文案和短视频脚本。已有有效素材时跳过。
          </p>
          <p>只统计主动选择，按匿名访问去重。拟稿后须单独预审和排期。</p>
        </div>
      </div>
      {report.services.map(({ service, active, enabled, items }) => (
        <section
          key={service}
          className="entry topic-service"
          aria-label={byId(service).name}
        >
          <div className="between">
            <div className="row">
              <h3>{byId(service).short}</h3>
              <span className={"tag " + (active && enabled ? "ok" : "neutral")}>
                {!active ? "套餐停用" : enabled ? "已开启拟稿" : "已暂停拟稿"}
              </span>
            </div>
            <Approve
              label={enabled ? "暂停拟稿" : "恢复拟稿"}
              subject={byId(service).name}
              impact={
                enabled
                  ? "停止为此套餐自动生成新稿。已有素材及发布日历保持不变。"
                  : "恢复后会核对近期匿名选择，仅为达到门槛且没有有效素材的问题生成待审稿。"
              }
              action={(reason) =>
                post("/ops/topics/" + service, { enabled: !enabled, reason })
              }
              done={reload}
            />
          </div>
          <ul className="topic-list">
            {items.map(({ topic, count, available, blocked }) => (
              <li key={topic}>
                <span className="topic-name">{topics[topic]}</span>
                <div className="topic-measure">
                  <div className="topic-bar" aria-hidden>
                    <span
                      style={{
                        width:
                          Math.min(100, (100 * count) / report.threshold) + "%",
                      }}
                    />
                  </div>
                  <span>
                    <b>{count}</b> 次
                  </span>
                </div>
                {available ? (
                  <button
                    className="link"
                    onClick={() => view({ service, topic })}
                  >
                    查看 {available} 份素材{" "}
                    <ChevronRight size={14} aria-hidden />
                  </button>
                ) : (
                  <span className="topic-state">
                    {blocked
                      ? "需核对异常工单"
                      : !active || !enabled
                        ? "暂停生成"
                        : count >= report.threshold
                          ? "等待拟稿"
                          : "还需 " + (report.threshold - count) + " 次"}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
