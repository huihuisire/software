import { useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  Check,
  ChevronDown,
  Eye,
  EyeOff,
  FileText,
  Fingerprint,
  FolderCheck,
  Headphones,
  KeyRound,
  LockKeyhole,
  LogOut,
  PackageCheck,
  ShieldCheck,
  Smartphone,
  TicketCheck,
} from "lucide-react";
import { Brand, Feedback, Modal } from "../../packages/ui/common";
import {
  ApiError,
  base,
  logout,
  post,
  publicServices,
  setSession,
  useAction,
  useSession,
  type User,
} from "../../packages/ui/api";
import { RequestPage } from "../web/Customer";
import { Illustration } from "../web/Illustration";
import "../../packages/ui/style.css";
import "../web/web.css";
import "./live.css";
import { Guide, guideUrl } from "./Guide";

const categories = [FileText, BadgeCheck, Fingerprint, FolderCheck, Smartphone];
const help = [
  [
    "在哪里获取服务码？",
    "在原店铺下单后，通过订单会话获取以 YZ- 开头的完整服务码。一个服务码只能绑定一笔需求，请妥善保管。",
  ],
  [
    "换设备后如何查看进度？",
    "选择「查询进度」，输入原服务码和首次核销时设置的查询密码。页面仅显示这一笔需求，结果就绪后可直接下载。",
  ],
  [
    "忘记查询密码怎么办？",
    "请在原订单会话中联系店铺核实身份，拿到有效期为 15 分钟的重置码。选择「查询进度」下方的「忘记查询密码」，用原服务码和重置码设置新密码。店铺无需知道你的查询密码。",
  ],
  [
    "提交后还能修改资料吗？",
    "提交前可以保存草稿。提交后需求锁定，如需补充材料或完成本人手续，办理页会列出具体待办。",
  ],
  [
    "去哪里处理退款或领取问题？",
    "请通过原交易平台联系店铺。请勿将查询密码、动态验证码或完整证件发送给他人。",
  ],
];
function Access() {
  const [activate, mode] = useState(true);
  const [reset, recover] = useState(false);
  const setting = activate || reset;
  const [visible, reveal] = useState(false);
  const action = useAction();
  const password = useRef<HTMLInputElement>(null);
  function enter(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const values = new FormData(e.currentTarget);
    action.run(async () => {
      const code = String(values.get("code")).trim();
      const secret = String(values.get("password"));
      if (!/^YZ-[a-zA-Z0-9_-]{32}$/.test(code))
        throw new ApiError(422, "请粘贴店铺发来的完整服务码，包含开头的 YZ-。");
      if (secret.trim() !== secret || new Set(secret).size < 5)
        throw new ApiError(422, "请避免重复字符和首尾空格。");
      if (setting && values.get("repeat") !== secret) {
        password.current?.focus();
        throw new ApiError(422, "两次输入的查询密码不一致。");
      }
      const user = reset
        ? await post<User>("/auth/customer/reset", {
            code,
            reset: String(values.get("reset")).trim(),
            password: secret,
          })
        : await post<User>("/auth/customer", {
            code,
            password: secret,
            action: activate ? "activate" : "login",
          });
      setSession(user);
      window.scrollTo(0, 0);
    });
  }
  return (
    <section id="access" className="gate" aria-label="服务入口">
      <div className="switcher" data-active={activate ? "first" : "last"}>
        {["首次核销", "查询进度"].map((title, i) => (
          <button
            type="button"
            key={title}
            aria-pressed={activate === (i === 0)}
            disabled={action.busy}
            onClick={() => {
              mode(i === 0);
              recover(false);
              reveal(false);
              action.setError("");
            }}
          >
            {title}
          </button>
        ))}
      </div>
      <form onSubmit={enter}>
        {reset && (
          <p className="reset-guide enter">
            在原订单会话中向店铺申请重置码。重置后本单的其他设备将退出，办理进度和结果不受影响。
          </p>
        )}
        <label>
          服务码
          <span className="field-wrap">
            <TicketCheck size={20} />
            <input
              name="code"
              placeholder="粘贴以 YZ- 开头的服务码"
              required
              maxLength={80}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
            />
          </span>
        </label>
        {reset && (
          <label className="enter">
            限时重置码
            <span className="field-wrap">
              <BadgeCheck size={19} />
              <input
                name="reset"
                autoComplete="off"
                autoCapitalize="off"
                spellCheck={false}
                maxLength={80}
                required
                placeholder="粘贴以 YR- 开头的重置码"
              />
            </span>
          </label>
        )}
        <label>
          {reset ? "设置新查询密码" : activate ? "设置查询密码" : "查询密码"}
          <span className="field-wrap">
            <KeyRound size={19} />
            <input
              key={reset ? "reset" : activate ? "first" : "query"}
              name="password"
              ref={password}
              required
              type={visible ? "text" : "password"}
              placeholder={
                setting ? "至少 10 位，请妥善保管" : "输入本单查询密码"
              }
              minLength={10}
              maxLength={128}
              autoComplete={setting ? "new-password" : "current-password"}
            />
            <button
              type="button"
              className="icon-button"
              aria-label={visible ? "隐藏密码" : "显示密码"}
              onClick={() => reveal(!visible)}
            >
              {visible ? <EyeOff size={18} /> : <Eye size={18} />}
            </button>
          </span>
        </label>
        {setting && (
          <label className="enter">
            再次输入密码
            <span className="field-wrap">
              <LockKeyhole size={19} />
              <input
                name="repeat"
                type="password"
                required
                autoComplete="new-password"
                placeholder="确认查询密码"
                minLength={10}
                maxLength={128}
              />
            </span>
          </label>
        )}
        <Feedback {...action} />
        <button
          className="btn primary block gate-submit"
          disabled={action.busy}
        >
          {action.busy
            ? "正在验证…"
            : reset
              ? "重置密码并查看本单"
              : activate
                ? "核销并填写需求"
                : "查看我的需求"}
          <ArrowRight size={19} />
        </button>
      </form>
      {!activate && (
        <button
          type="button"
          className="link reset-link"
          disabled={action.busy}
          onClick={() => {
            recover(!reset);
            reveal(false);
            action.setError("");
          }}
        >
          {reset ? "返回密码查询" : "忘记查询密码"}
        </button>
      )}
      <p className="login-caption">
        <ShieldCheck size={16} />{" "}
        {activate
          ? "核销后请保留服务码和密码，用于查询和领取。"
          : reset
            ? "重置码 15 分钟内有效，仅能使用一次。"
            : "仅可查看本服务码对应的办理记录。"}
      </p>
    </section>
  );
}
function Info() {
  const [selected, pick] = useState(0);
  const item = publicServices[selected];
  return (
    <section id="services" className="guide-list">
      <div className="guide-heading">
        <h2>办理前，准备这些资料</h2>
        <p>按所购服务查看材料与交付内容</p>
      </div>
      <div className="guide-choices">
        {publicServices.map((entry, index) => {
          const Icon = categories[index];
          return (
            <button
              key={entry.id}
              onClick={() => pick(index)}
              aria-pressed={selected === index}
            >
              <Icon size={20} />
              {entry.short}
            </button>
          );
        })}
      </div>
      <div key={item.id} className="service-sheet enter">
        <div>
          <h3>{item.name}</h3>
          <p>{item.description}</p>
          <ul>
            {item.materials.map((value) => (
              <li key={value}>
                <Check size={15} />
                {value}
              </li>
            ))}
          </ul>
          <a className="link guide-route" href={guideUrl(item.id)}>
            开始材料自查 <ArrowUpRight size={16} />
          </a>
        </div>
        <div className="service-result">
          <PackageCheck size={23} />
          <div>
            <h3>{item.outcome}</h3>
            <p>{item.limitation}</p>
          </div>
        </div>
      </div>
    </section>
  );
}
function Portal() {
  const [policy, open] = useState(false);
  const user = useSession();
  const sessionAction = useAction();
  const rid = user?.request;
  return (
    <div className="live">
      <header className="mast">
        <div className="container between">
          {rid ? (
            <span className="brand">
              <img
                width="36"
                height="36"
                alt=""
                src={import.meta.env.BASE_URL + "brand.svg"}
              />
              页舟
            </span>
          ) : (
            <Brand />
          )}
          {rid ? (
            <button
              className="link"
              disabled={sessionAction.busy}
              onClick={() => sessionAction.run(logout)}
            >
              <LogOut size={17} />
              退出
            </button>
          ) : (
            <nav>
              <a href="#services">材料清单</a>
              <a href="#help">常见问题</a>
              <a className="entry-link" href="#access">
                办理入口
                <ArrowUpRight size={16} />
              </a>
            </nav>
          )}
        </div>
      </header>
      {rid ? (
        <RequestPage key={rid} rid={rid} />
      ) : (
        <main className="container">
          <div className="landing">
            <div className="intro-live">
              <div className="overline">
                <span />
                文档与登记服务
              </div>
              <h1>
                凭码提交需求
                <br />
                <em>随时查进度</em>
              </h1>
              <p>
                在店铺下单后，用服务码填写资料。
                <br />
                办理完成，回到这里领取结果。
              </p>
              <div className="boat-art">
                <Illustration index={0} />
              </div>
            </div>
            <Access />
          </div>
          <Info />
          <section className="questions" id="help">
            <div>
              <Headphones size={26} />
              <h2>常见问题</h2>
            </div>
            <div>
              {help.map(([q, a]) => (
                <details key={q}>
                  <summary>
                    {q}
                    <ChevronDown size={18} />
                  </summary>
                  <p>{a}</p>
                </details>
              ))}
            </div>
          </section>
        </main>
      )}
      <footer className="live-foot container between">
        <span>页舟 · 文档与登记服务</span>
        <button className="link" onClick={() => open(true)}>
          资料与隐私说明
        </button>
      </footer>
      {policy && (
        <Modal title="资料与隐私说明" close={() => open(false)}>
          <div className="stack">
            <p>
              我们处理本单对应的服务码校验信息、需求资料、指定附件及必要的操作记录，仅用于身份校验、办理、复核与交付。
            </p>
            <p>
              售前自查的勾选内容只留在当前页面。主动生成匿名咨询号后，系统记录编号摘要、服务、渠道和时间，7
              天内可与对应店铺订单关联，过期后清理。
            </p>
            <p>
              请只上传有权使用且本单需要的材料，遮盖无关个人信息。无需在此提供支付密码、短信验证码或站点登录凭据。
            </p>
            <p>
              材料和交付文件加密保存，文件自写入起保留 30
              天。请保留原件，并在页面提示的截止时间前保存结果。连续 30
              天未更新的草稿会被清理。
            </p>
            <p>
              登记结论以受理机构为准。涉及官方签署、实名或支付时，请在机构指定渠道办理。撤回授权、查询资料或处理售后，请通过原订单联系店铺。
            </p>
            <button className="btn primary" onClick={() => open(false)}>
              知道了
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
const guide = publicServices.find(
  (service) => location.pathname === base + "guide/" + service.id + "/",
);
createRoot(document.getElementById("root")!).render(
  guide ? <Guide item={guide} /> : <Portal />,
);
