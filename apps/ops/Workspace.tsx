import { useState } from "react";
import {
  ClipboardList,
  ReceiptText,
  Menu,
  X,
  LogOut,
  TriangleAlert,
  BookOpenText,
} from "lucide-react";
import { Brand, Login, Feedback } from "../../packages/ui/common";
import {
  logout,
  post,
  roleNames,
  stamp,
  useData,
  useSession,
} from "../../packages/ui/api";
import { Queue } from "./Queue";
import { Handbook } from "./Handbook";
import { Orders } from "./Orders";
import { Rules } from "./CasePanel";
import { Marketing, Funnel } from "./Marketing";
import { Business } from "./Business";
import { Settings, Monitor } from "./Admin";
import { Gauge, SlidersHorizontal, ChartLine } from "lucide-react";
import { ChartNoAxesColumn, CalendarClock } from "lucide-react";
import { BookCheck } from "lucide-react";
import { Approve, Empty, Flag, Reload } from "./controls";
import "./ops.css";

function Tickets() {
  const staff = useSession();
  const list = useData<
    {
      id: string;
      ref: string;
      kind: string;
      state: string;
      owner: string;
      created: number;
      resolution?: string;
    }[]
  >("/ops/tickets", 12000);
  return (
    <>
      <div className="page-title between">
        <h1>异常工单</h1>
        <Reload load={list.reload} busy={list.loading} />
      </div>
      <section className="sheet">
        <Feedback error={list.error} retry={() => list.reload()} />
        {list.data?.map((t) => (
          <div className="entry between" key={t.id}>
            <div>
              <b>{t.kind}</b>
              <p>
                {roleNames[t.owner]}　{stamp(t.created)}　
                {t.ref.startsWith("SR-") ? (
                  <a
                    className="link"
                    href={
                      (staff?.role === "finance"
                        ? "/ops/orders?request="
                        : "/ops/?request=") + t.ref
                    }
                  >
                    {t.ref}
                  </a>
                ) : (
                  t.ref
                )}
              </p>
              <small>{t.resolution}</small>
            </div>
            <div className="row">
              <Flag value={t.state} />
              {t.state === "open" && (
                <Approve
                  label="处理结案"
                  subject={t.ref}
                  impact="结案将保留处理记录。请先确认原因已排除，结案不会代替重跑或外部操作。"
                  action={(reason) =>
                    post("/ops/tickets/" + t.id + "/resolve", { reason })
                  }
                  done={list.reload}
                />
              )}
            </div>
          </div>
        ))}
        {!list.data?.length && <Empty>暂无工单</Empty>}
      </section>
    </>
  );
}

const nav = [
  {
    key: "",
    label: "办理队列",
    icon: ClipboardList,
    roles: ["reviewer", "support", "pilot"],
    body: Queue,
  },
  {
    key: "orders",
    label: "交易与权益",
    icon: ReceiptText,
    roles: ["finance"],
    body: Orders,
  },
  {
    key: "rules",
    label: "机构规则",
    icon: BookCheck,
    roles: [] as string[],
    body: Rules,
  },
  {
    key: "campaigns",
    label: "内容与渠道",
    icon: CalendarClock,
    roles: ["marketing"],
    body: Marketing,
  },
  {
    key: "funnel",
    label: "获客漏斗",
    icon: ChartNoAxesColumn,
    roles: ["marketing"],
    body: Funnel,
  },
  {
    key: "business",
    label: "经营分析",
    icon: ChartLine,
    roles: ["finance"],
    body: Business,
  },
  {
    key: "monitor",
    label: "运行与审计",
    icon: Gauge,
    roles: [],
    body: Monitor,
  },
  {
    key: "settings",
    label: "权限与开关",
    icon: SlidersHorizontal,
    roles: [],
    body: Settings,
  },
  {
    key: "tickets",
    label: "异常工单",
    icon: TriangleAlert,
    roles: ["reviewer", "support", "finance", "marketing", "pilot"],
    body: Tickets,
  },
  {
    key: "help",
    label: "处理指引",
    icon: BookOpenText,
    roles: ["reviewer", "support", "finance", "marketing", "pilot"],
    body: Handbook,
  },
];

export function Workspace() {
  const staff = useSession();
  const [menu, show] = useState(false);
  if (!staff)
    return (
      <>
        <header className="ops-top">
          <Brand />
          <a className="link" href="/">
            返回官网
          </a>
        </header>
        <main className="narrow">
          <Login />
        </main>
      </>
    );
  const items = nav.filter(
    (i) => staff.role === "admin" || i.roles.includes(staff.role),
  );
  const current =
    items.find((i) => "/ops/" + i.key === location.pathname) ?? items[0];
  return (
    <div className="ops">
      <header className="ops-top">
        <Brand />
        <div className="row">
          <span className="small muted" title={`当前账号 ${staff.account}`}>
            {roleNames[staff.role]} · 演练
          </span>
          <button
            className="icon-button"
            aria-label="退出登录"
            onClick={() => void logout()}
          >
            <LogOut size={18} />
          </button>
          <button
            className="icon-button ops-menu"
            aria-label="切换导航"
            aria-expanded={menu}
            onClick={() => show(!menu)}
          >
            {menu ? <X /> : <Menu />}
          </button>
        </div>
      </header>
      <aside className={"rail " + (menu ? "show" : "")}>
        <nav aria-label="运营导航">
          {items.map(({ key, label, icon: Icon }) => (
            <a
              key={key}
              href={"/ops/" + key}
              aria-current={key === current.key ? "page" : undefined}
            >
              <Icon size={19} />
              {label}
            </a>
          ))}
        </nav>
        <div className="rail-end">
          <a href="/">返回服务大厅</a>
          <small>本机演练 · 外发关闭</small>
        </div>
      </aside>
      <main className="desk">
        <current.body />
      </main>
    </div>
  );
}
