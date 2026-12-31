import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronLeft,
  KeyRound,
  LockKeyhole,
  RefreshCw,
  X,
} from "lucide-react";
import { base, ops, post, setSession, useAction, type User } from "./api";

export function Brand() {
  return (
    <a
      className="brand"
      href={ops ? base + "ops/" : base}
      aria-label="页舟首页"
    >
      <img src={base + "brand.svg"} width="37" height="37" alt="" />
      页舟{ops && <span>运营工作台</span>}
    </a>
  );
}
export function Feedback({
  error,
  notice,
  retry,
}: {
  error?: string;
  notice?: string;
  retry?: () => void;
}) {
  if (error)
    return (
      <div className="feedback error" role="alert">
        <AlertCircle size={18} />
        <span>{error}</span>
        {retry && (
          <button className="link" onClick={retry} type="button">
            <RefreshCw size={15} />
            重试
          </button>
        )}
      </div>
    );
  return notice ? (
    <div role="status" className="feedback success">
      <CheckCircle2 size={18} />
      {notice}
    </div>
  ) : null;
}
export function Loading({ label = "正在加载…" }: { label?: string }) {
  return (
    <div className="loading" role="status">
      <span />
      {label}
    </div>
  );
}
export function Back({
  children,
  href,
}: {
  children: ReactNode;
  href: string;
}) {
  return (
    <a className="back" href={href}>
      <ChevronLeft size={17} />
      {children}
    </a>
  );
}
export function Modal({
  title,
  children,
  close,
  drawer = false,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
  drawer?: boolean;
}) {
  const el = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = el.current!;
    const before = document.activeElement as HTMLElement;
    const overflow = document.body.style.overflow;
    dialog.showModal();
    document.body.style.overflow = "hidden";
    return () => {
      dialog.close();
      document.body.style.overflow = overflow;
      before?.focus?.({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={el}
      className={drawer ? "drawer" : "modal"}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      aria-label={title}
      onClick={(e) => {
        if (e.target === el.current) {
          const r = el.current.getBoundingClientRect();
          if (
            e.clientX < r.left ||
            e.clientX > r.right ||
            e.clientY < r.top ||
            e.clientY > r.bottom
          )
            close();
        }
      }}
    >
      <div className="dialog-title">
        <h2>{title}</h2>
        <button
          type="button"
          aria-label="关闭"
          className="icon-button"
          onClick={close}
        >
          <X size={21} />
        </button>
      </div>
      <div className="dialog-body">{children}</div>
    </dialog>
  );
}

interface Challenge {
  challenge: string;
  demoOtp: string;
  demoFactor?: string;
}
export function Login() {
  const [account, change] = useState(ops ? "管理员" : "甲");
  const [challenge, setChallenge] = useState<Challenge>();
  const [otp, setOtp] = useState("");
  const [factor, setFactor] = useState("");
  const login = useAction();
  const prefix = ops ? "/ops/auth/" : "/auth/";
  function start() {
    login.run(async () => {
      const res = await post<Challenge>(prefix + "start", { account });
      setChallenge(res);
      setOtp("");
      setFactor("");
      setTimeout(() => document.getElementById("otp")?.focus(), 50);
    });
  }
  return (
    <section className="panel login">
      <span className="symbol">{ops ? <LockKeyhole /> : <KeyRound />}</span>
      <h1>{ops ? "登录运营工作台" : "登录客户中心"}</h1>
      <p className="muted">
        {ops
          ? "验证运营身份后可处理权限范围内的订单。"
          : "登录后可使用服务码、续填草稿或查看结果。"}
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!challenge) start();
          else
            login.run(async () =>
              setSession(
                await post<User>(prefix + "login", {
                  challenge: challenge.challenge,
                  otp,
                  factor,
                }),
              ),
            );
        }}
      >
        <label>
          演练账号
          <select
            value={account}
            onChange={(e) => {
              change(e.target.value);
              setChallenge(undefined);
              login.setError("");
            }}
          >
            {(ops
              ? ["管理员", "复核", "客服", "财务", "营销", "试点"]
              : ["甲", "乙"]
            ).map((a) => (
              <option key={a}>{a}</option>
            ))}
          </select>
        </label>
        {challenge && (
          <>
            <div className="demo-code">
              仅本机演练　验证码 <b>{challenge.demoOtp}</b>
              {ops && (
                <>
                  　动态口令 <b>{challenge.demoFactor}</b>
                </>
              )}
              <button
                className="link"
                type="button"
                onClick={() => {
                  setOtp(challenge.demoOtp);
                  setFactor(challenge.demoFactor ?? "");
                }}
              >
                填入演练凭据
              </button>
            </div>
            <label>
              一次性验证码
              <input
                id="otp"
                value={otp}
                inputMode="numeric"
                autoComplete="one-time-code"
                onChange={(e) => setOtp(e.target.value)}
                required
                pattern="[0-9]{6}"
                maxLength={6}
              />
            </label>
            {ops && (
              <label>
                二次验证口令
                <input
                  inputMode="numeric"
                  value={factor}
                  onChange={(e) => setFactor(e.target.value)}
                  required
                  pattern="[0-9]{6}"
                  maxLength={6}
                />
              </label>
            )}
          </>
        )}
        <Feedback {...login} />
        <button className="btn primary block" disabled={login.busy}>
          {login.busy ? "请稍候…" : challenge ? "验证并登录" : "获取验证码"}
          <ArrowRight size={17} />
        </button>
        {challenge && (
          <button
            className="link"
            type="button"
            onClick={start}
            disabled={login.busy}
          >
            重新获取
          </button>
        )}
      </form>
      <small className="muted">仅用于本地演练，请勿上传真实客户资料。</small>
    </section>
  );
}
export function ShellError() {
  return (
    <main className="narrow">
      <div className="panel">
        <h1>当前页面不存在</h1>
        <p>请检查链接，或从首页重新进入。</p>
        <a className="btn primary" href={ops ? base + "ops/" : base}>
          返回首页
        </a>
      </div>
    </main>
  );
}
