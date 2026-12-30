import { useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  BookOpenText,
  Check,
  ChevronRight,
  CodeXml,
  FileBox,
  FolderCheck,
  GalleryVerticalEnd,
  Layers3,
  ListChecks,
  MessageSquareText,
  Smartphone,
  TicketCheck,
} from "lucide-react";
import { publicServices } from "../../packages/ui/api";
import { Illustration } from "./Illustration";
import { Guides } from "./Guides";

export const icons = [
  BookOpenText,
  CodeXml,
  GalleryVerticalEnd,
  FolderCheck,
  Smartphone,
];
export const queryId =
  publicServices.find(
    (s) => s.id === new URLSearchParams(location.search).get("service"),
  )?.id ?? "manual";
export function Home() {
  const [index, setIndex] = useState(
    Math.max(
      publicServices.findIndex((s) => s.id === queryId),
      0,
    ),
  );
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const service = publicServices[index];
  function change(n: number) {
    setIndex(n);
    history.replaceState(null, "", "/?service=" + publicServices[n].id);
    window.dispatchEvent(
      new CustomEvent("service", { detail: publicServices[n].id }),
    );
  }
  return (
    <main className="home">
      <section className="hero" aria-label="服务介绍">
        <div className="container">
          <div
            className="hero-body"
            id="service"
            role="tabpanel"
            aria-labelledby={"tab" + index}
          >
            <div className="hero-copy">
              <div className="eyebrow">
                <Layers3 size={19} />
                文档与登记服务
                <span />0{index + 1} / 05
              </div>
              <div className="intro enter" key={index} aria-live="polite">
                <h1>{service.name}</h1>
                <p>{service.description}</p>
              </div>
              <div className="row">
                <a
                  className="btn primary"
                  href={"/check?service=" + service.id}
                >
                  免费资料自查
                  <ArrowRight size={19} />
                </a>
                <a
                  className="btn secondary"
                  href={"/consult?service=" + service.id}
                >
                  <MessageSquareText size={18} />
                  售前咨询
                </a>
              </div>
            </div>
            <div className="art enter" key={"art" + index}>
              <Illustration index={index} />
            </div>
          </div>
        </div>
      </section>
      <div className="service-strip">
        <div
          className="container service-tabs"
          role="tablist"
          aria-label="选择服务"
        >
          {publicServices.map((s, i) => {
            const Icon = icons[i];
            return (
              <button
                key={s.id}
                role="tab"
                id={"tab" + i}
                aria-controls="service"
                aria-selected={i === index}
                ref={(el) => {
                  refs.current[i] = el;
                }}
                tabIndex={index === i ? 0 : -1}
                onClick={() => change(i)}
                onKeyDown={(e) => {
                  const n = (
                    {
                      ArrowRight: (i + 1) % 5,
                      ArrowLeft: (i + 4) % 5,
                      Home: 0,
                      End: 4,
                    } as Record<string, number>
                  )[e.key];
                  if (n != null) {
                    e.preventDefault();
                    change(n);
                    refs.current[n]?.focus();
                  }
                }}
              >
                <Icon strokeWidth={1.8} />
                {s.short}
              </button>
            );
          })}
        </div>
      </div>
      <section
        className="container requirements enter"
        key={"detail" + index}
        aria-label="服务内容"
      >
        <div>
          <h2>
            <ListChecks />
            需要准备什么
          </h2>
          <ul>
            {service.materials.map((m) => (
              <li key={m}>
                <Check size={17} />
                {m}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h2>
            <FileBox />
            你将获得
          </h2>
          <p>{service.outcome}</p>
          <p className="muted">{service.limitation}</p>
        </div>
      </section>
      <section className="container start">
        <div className="row">
          <span className="symbol">
            <TicketCheck />
          </span>
          <div>
            <h2>已在店铺购买？</h2>
            <p>登录后使用店铺发来的服务码，就能提交需求。</p>
          </div>
        </div>
        <a href="/claim" className="link">
          使用服务码
          <ArrowUpRight size={18} />
        </a>
      </section>
      <Guides />
      <section className="container faq">
        <h2>办理须知</h2>
        {[
          [
            "在哪里购买服务？",
            "交易和售后均由原店铺处理。当前仅开放本地演练，自查后可以体验说明书下单流程。",
          ],
          [
            "可以换设备继续填写吗？",
            "可以。用同一账号登录，在「我的需求」中打开已保存的草稿。提交后需求会锁定。",
          ],
          [
            "如何查询进度和领取结果？",
            "登录「我的需求」即可查看办理节点。如需补件或本人签署，按指定待办完成即可。结果放行后会显示领取入口。",
          ],
        ].map(([q, a]) => (
          <details key={q}>
            <summary>
              {q}
              <ChevronRight size={19} />
            </summary>
            <p>{a}</p>
          </details>
        ))}
      </section>
    </main>
  );
}
