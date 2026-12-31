import { BookMarked, CalendarDays, ChevronRight, FileKey2 } from "lucide-react";
import {
  live,
  type Field,
  type Values,
  type Value,
} from "../../packages/ui/api";
import { FieldInput } from "./Fields";

const dates = new Set([
  "finished",
  "creationPlace",
  "published",
  "publishDate",
  "publishPlace",
]);
const rights = new Set([
  "owner",
  "rightsScope",
  "rightsItems",
  "acquisition",
  "authorization",
  "truthful",
  "ai",
]);

export function RegistrationFields({
  service,
  fields,
  values,
  change,
  errors,
}: {
  service: "software" | "works";
  fields: Field[];
  values: Values;
  change: (key: string, value: Value) => void;
  errors: Record<string, string>;
}) {
  const software = service === "software";
  const technical = fields.filter((f) => f.group === "technology");
  const core = fields.filter(
    (f) => !f.group && !dates.has(f.key) && !rights.has(f.key),
  );
  function group(items: Field[]) {
    return (
      <div className="form-grid">
        {items.map((f) => (
          <FieldInput
            key={f.key}
            field={f}
            value={values[f.key]}
            change={(value) => change(f.key, value)}
            error={errors[f.key]}
          />
        ))}
      </div>
    );
  }
  const entered = technical.filter(({ key }) =>
    String(values[key] || "").trim(),
  ).length;
  return (
    <div className="registry">
      <section>
        <h2>
          <BookMarked size={18} aria-hidden />
          {software ? "软件与开发情况" : "作品与创作情况"}
        </h2>
        {group(core)}
        {technical.length > 0 && (
          <details className="tech-fields">
            <summary>
              <span>补充技术信息</span>
              <small>
                {entered
                  ? "已填 " + entered + " 项"
                  : live
                    ? "选填"
                    : "演练选填"}
              </small>
              <ChevronRight size={18} aria-hidden />
            </summary>
            <div className="enter">
              <p>
                请按本版本的实际情况填写。不确定的项目可以留空，办理时需核实。
              </p>
              {group(technical)}
            </div>
          </details>
        )}
      </section>
      <section>
        <h2>
          <CalendarDays size={18} aria-hidden />
          完成与发表
        </h2>
        {group(fields.filter((f) => dates.has(f.key)))}
        {values.published === "已发表" &&
          !!values.publishDate &&
          !!values.finished &&
          String(values.publishDate) < String(values.finished) && (
            <p role="status" className="note">
              首次发表日期早于完成日期，请核对是否为同一版本。
            </p>
          )}
      </section>
      <section>
        <h2>
          <FileKey2 size={18} aria-hidden />
          权利与委托范围
        </h2>
        {group(fields.filter((f) => rights.has(f.key)))}
        <p className="small muted">
          请区分实际享有的权利与本次委托事项。本人手续按受理通知办理。
        </p>
      </section>
    </div>
  );
}
