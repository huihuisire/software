import { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { Menu, X, UserRound, Ticket } from "lucide-react";
import { Brand, Login, ShellError } from "../../packages/ui/common";
import { useSession, logout } from "../../packages/ui/api";
import { Home, queryId } from "./Home";
import { Claim, MyRequests, RequestPage } from "./Customer";
import { Check, Consult, Preferences, Shop, visit } from "./Growth";
import { Guide } from "./Guide";
import "../../packages/ui/style.css";
import "./web.css";

function Header() {
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState(queryId);
  useEffect(() => {
    if (location.pathname === "/") visit(current).catch(() => {});
  }, [current]);
  useEffect(() => {
    function update(e: Event) {
      setCurrent((e as CustomEvent<string>).detail);
    }
    window.addEventListener("service", update);
    return () => window.removeEventListener("service", update);
  }, []);
  const user = useSession();
  const path = location.pathname;
  return (
    <header className="top">
      <div className="container top-row">
        <Brand />
        <nav className={open ? "show" : ""} aria-label="主导航" id="top-menu">
          <a href="/" aria-current={path === "/" ? "page" : undefined}>
            服务大厅
          </a>
          <a
            href={"/check?service=" + current}
            aria-current={path === "/check" ? "page" : undefined}
          >
            资料自查
          </a>
          <a
            href={"/consult?service=" + current}
            aria-current={path === "/consult" ? "page" : undefined}
          >
            售前咨询
          </a>
          {user && (
            <button className="logout" onClick={() => void logout()}>
              退出账号 {user.account}
            </button>
          )}
        </nav>
        <div className="top-actions">
          <a href="/me" className="inline my-orders">
            <UserRound size={18} />
            {user ? user.account + " · " : ""}我的需求
          </a>
          <a href="/claim" className="btn primary">
            <Ticket size={18} />
            使用服务码
          </a>
          <button
            className="icon-button menu"
            aria-label={open ? "关闭菜单" : "打开菜单"}
            aria-expanded={open}
            aria-controls="top-menu"
            onClick={() => setOpen(!open)}
          >
            {open ? <X /> : <Menu />}
          </button>
        </div>
      </div>
    </header>
  );
}

function Body() {
  const user = useSession();
  const path = location.pathname;
  if (path === "/") return <Home />;
  if (path === "/check") return <Check />;
  if (path === "/consult") return <Consult />;
  if (!user)
    return (
      <main className="narrow">
        <Login />
      </main>
    );
  if (path === "/claim")
    return (
      <main className="narrow">
        <Claim />
      </main>
    );
  if (path === "/me") return <MyRequests />;
  if (/^\/guide\/D-[a-f0-9]+$/.test(path)) return <Guide id={path.slice(7)} />;
  if (path === "/shop") return <Shop />;
  if (path === "/preferences") return <Preferences />;
  if (/^\/me\/SR-[a-f0-9]+$/.test(path))
    return <RequestPage rid={path.slice(4)} />;
  return <ShellError />;
}
function App() {
  return (
    <>
      <Header />
      <Body />
      <footer className="site-footer">
        <div className="container between">
          <span>页舟　/　本地演练环境</span>
          <div className="row">
            <span>请勿上传真实客户资料</span>
            <a href="/ops/">运营入口</a>
          </div>
        </div>
      </footer>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
