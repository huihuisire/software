import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import type { Field, Operation, Value, Values } from "../../packages/ui/api";

export function todayInChina() {
  return new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
}

export function FieldInput({
  field,
  value,
  change,
  error,
  operation,
}: {
  field: Field;
  value?: Value;
  change: (v: Value) => void;
  error?: string;
  operation?: number;
}) {
  const id = "field-" + field.key;
  const actionField = operation && field.type === "textarea";
  const props = {
    id,
    "aria-label": operation ? `操作 ${operation} 的${field.label}` : undefined,
    "aria-invalid": !!error,
    "aria-describedby": error ? id + "-error" : undefined,
    value: String(value ?? ""),
    onChange: (e: { target: { value: string } }) => change(e.target.value),
  };
  const choices = field.choices;
  const selected = Array.isArray(value) ? value : [];
  return (
    <div
      className={
        field.type === "textarea" || field.type === "multi" ? "span-all" : ""
      }
    >
      {field.type === "multi" ? (
        <fieldset id={id} tabIndex={-1}>
          <legend>{field.label}</legend>
          <div className="row choices">
            {choices?.map((c) => (
              <label className="check" key={c}>
                <input
                  type="checkbox"
                  checked={selected.includes(c)}
                  onChange={(e) =>
                    change(
                      e.target.checked
                        ? [...selected, c]
                        : selected.filter((i) => i !== c),
                    )
                  }
                />
                {c}
              </label>
            ))}
          </div>
        </fieldset>
      ) : (
        <label>
          {!actionField && field.label}
          {field.optional && <span className="muted small">（选填）</span>}
          {choices ? (
            <select {...props}>
              <option value="">请选择</option>
              {choices.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          ) : field.type === "textarea" ? (
            <textarea
              {...props}
              rows={actionField ? 2 : 3}
              maxLength={field.max}
              placeholder={field.placeholder}
            />
          ) : (
            <input
              {...props}
              maxLength={field.type === "number" ? 3 : (field.max ?? 64)}
              type={field.type ?? "text"}
              inputMode={field.key === "sourceSize" ? "numeric" : undefined}
              min={field.type === "number" ? 1 : undefined}
              max={
                field.type === "number"
                  ? field.max
                  : field.type === "date"
                    ? todayInChina()
                    : undefined
              }
              placeholder={field.placeholder}
            />
          )}
        </label>
      )}
      {error && (
        <div className="hint-error" id={id + "-error"} role="alert">
          {error}
        </div>
      )}
    </div>
  );
}

export function OperationList({
  operations,
  ids,
  values,
  files,
  errors,
  locked,
  change,
  reorder,
}: {
  operations: Operation[];
  ids: string[];
  values: Values;
  files: Record<string, string>;
  errors: Record<string, string>;
  locked: boolean;
  change: (key: string, value: Value) => void;
  reorder: (keys: string[], focus: string) => void;
}) {
  const order = operations.map((op) => op.id);
  const spare = ids.find((id) => !order.includes(id));
  const complete = operations.filter((op) => op.action).length;
  const shift = (i: number, delta: number) => {
    const keys = order.slice();
    const [key] = keys.splice(i, 1);
    keys.splice(i + delta, 0, key);
    reorder(keys, "operation-" + key);
  };
  return (
    <section className="operation-list" aria-labelledby="operations-title">
      <div className="between">
        <h2 id="operations-title">操作清单</h2>
        <small className="muted" role="status">
          已填写 {complete} / {order.length} 项
        </small>
      </div>
      <p className="small">
        按使用顺序写下 1 至 {ids.length}{" "}
        项操作，下一步逐项上传截图。调整顺序时，截图会随操作一起移动。
      </p>
      <ol>
        {operations.map((op, i) => (
          <li
            key={op.id}
            className="operation"
            id={"operation-" + op.id}
            tabIndex={-1}
            aria-labelledby={"op-label-" + op.id}
          >
            <div className="between op-row">
              <h3 id={"op-label-" + op.id}>
                <span>{String(op.number).padStart(2, "0")}</span>
                操作说明
              </h3>
              <div className="op-controls">
                <button
                  type="button"
                  title="上移"
                  aria-label={"上移操作 " + op.number}
                  className="icon-button"
                  disabled={locked || i === 0}
                  onClick={() => shift(i, -1)}
                >
                  <ArrowUp size={17} />
                </button>
                <button
                  type="button"
                  title="下移"
                  aria-label={"下移操作 " + op.number}
                  className="icon-button"
                  disabled={locked || i === order.length - 1}
                  onClick={() => shift(i, 1)}
                >
                  <ArrowDown size={17} />
                </button>
                <button
                  type="button"
                  title="删除"
                  aria-label={"删除操作 " + op.number}
                  className="icon-button remove-operation"
                  disabled={locked || order.length === 1}
                  onClick={() =>
                    reorder(
                      order.filter((id) => id !== op.id),
                      "operation-" + (order[i + 1] ?? order[i - 1]),
                    )
                  }
                >
                  <Trash2 size={16} />
                </button>
              </div>
            </div>
            <div className="form-grid">
              {op.fields.map((field) => (
                <FieldInput
                  key={field.key}
                  field={field}
                  operation={op.number}
                  value={values[field.key]}
                  change={(v) => change(field.key, v)}
                  error={errors[field.key]}
                />
              ))}
            </div>
            {files[op.slot.key] && (
              <small className="op-file">
                已关联截图　{files[op.slot.key]}
              </small>
            )}
          </li>
        ))}
      </ol>
      <button
        type="button"
        className="btn secondary add-operation"
        disabled={!spare || locked}
        onClick={() =>
          spare && reorder([...order, spare], "field-step" + spare)
        }
      >
        {spare ? (
          <>
            <Plus size={17} />
            添加操作
          </>
        ) : (
          "已达到 " + ids.length + " 项上限"
        )}
      </button>
    </section>
  );
}
