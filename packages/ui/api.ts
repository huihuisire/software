import { useCallback, useEffect, useRef, useState } from "react";
import catalog from "../contracts/catalog.json";
import status from "../contracts/status.json";

export type Value = string | string[] | boolean;
export type Values = Record<string, Value>;
export interface Field {
  key: string;
  label: string;
  placeholder?: string;
  choices?: string[];
  when?: Record<string, string | string[] | undefined>;
  type?: string;
  max?: number;
  optional?: boolean;
  group?: string;
}
export interface Slot extends Field {
  types: string[];
}
export interface Service {
  id: string;
  name: string;
  short: string;
  description: string;
  materials: string[];
  outcome: string;
  limitation: string;
  fields: Field[];
  uploads: Slot[];
  operations?: {
    ids: string[];
    initial: string[];
    fields: Field[];
    upload: Slot;
  };
  sku: string;
  price: number;
  checks: string[];
}
export const live = import.meta.env.MODE === "live";
export const base = import.meta.env.BASE_URL;
export const services: Service[] = catalog;
export const publicServices = services.filter((s) => s.id !== "pilot");
export const byId = (id: string) => services.find((s) => s.id === id)!;
export const stages: Record<string, string> = status;
export const roleNames: Record<string, string> = {
  customer: "客户",
  admin: "管理员",
  marketing: "营销",
  support: "客服",
  reviewer: "复核员",
  finance: "财务",
  pilot: "试点复核",
};
export function applicable(i: Field, values: Values) {
  return Object.entries(i.when ?? {}).every(([key, v]) =>
    (Array.isArray(v) ? v : [v]).includes(String(values[key])),
  );
}
export function operationList(service: Service, values: Values) {
  const spec = service.operations;
  if (!spec || values.source !== "上传截图") return [];
  const order = Array.isArray(values.stepOrder)
    ? values.stepOrder
    : spec.initial;
  return order.map((id, i) => ({
    id,
    number: i + 1,
    fields: spec.fields.map((field) => ({ ...field, key: field.key + id })),
    slot: {
      ...spec.upload,
      key: spec.upload.key + id,
      label: `操作 ${i + 1} 的${spec.upload.label}`,
    },
    title: String(values["heading" + id] || "").trim(),
    action: String(values["step" + id] || "").trim(),
    expected: String(values["expected" + id] || "").trim(),
  }));
}
export type Operation = ReturnType<typeof operationList>[number];
const dateFormat = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
export const stamp = (date?: number | null) =>
  date ? dateFormat.format(date) : "—";
export const price = (n?: number | null) =>
  n == null
    ? "暂未报价"
    : "¥" + (n / 100).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
export interface User {
  token: string;
  role: string;
  account: string;
  request?: string;
}
export const ops = location.pathname.startsWith(base + "ops");
let active: User | null = null;
const key = ops ? "yezhou.ops" : "yezhou.web";
export function session(): User | null {
  if (live) return active;
  return JSON.parse(sessionStorage.getItem(key) ?? "null");
}
export function setSession(u: User | null) {
  if (live) active = u;
  else if (u) sessionStorage.setItem(key, JSON.stringify(u));
  else sessionStorage.removeItem(key);
  window.dispatchEvent(new Event("session"));
}
export function useSession() {
  const [user, setUser] = useState(session);
  useEffect(() => {
    const handler = () => setUser(session());
    window.addEventListener("session", handler);
    return () => window.removeEventListener("session", handler);
  }, []);
  return user;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}
export const message = (e: unknown) =>
  e instanceof ApiError ? e.message : "连接中断，请检查网络后重试。";
export async function request(path: string, init: RequestInit = {}) {
  const token = session()?.token;
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", "Bearer " + token);
  const res = await fetch(base + "api" + path, {
    credentials: "omit",
    redirect: "error",
    ...init,
    headers,
    signal: init.signal ?? AbortSignal.timeout(30000),
    cache: "no-store",
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    if (
      res.status === 401 &&
      !path.includes("/auth/") &&
      session()?.token === token
    )
      setSession(null);
    throw new ApiError(
      res.status,
      typeof body.detail === "string"
        ? body.detail
        : "暂时无法完成，请稍后重试。",
    );
  }
  return res;
}
export async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  return (await request(path, { signal })).json();
}
export function json(body: unknown) {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}
export async function post<T = unknown>(
  path: string,
  body: unknown = {},
): Promise<T> {
  return (await request(path, json(body))).json();
}
export async function logout() {
  try {
    await post("/auth/logout");
  } finally {
    setSession(null);
  }
}
export async function download(path: string, name: string, body?: object) {
  const res = await request(path, body ? json(body) : {});
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
export async function upload(
  rid: string,
  slot: string,
  file: File,
  task?: string,
  revision?: number,
) {
  if (!file.size || file.size > 12 * 1024 * 1024)
    throw new ApiError(422, "文件应为 12 MB 以内的非空文件。");
  const digest = await crypto.subtle.digest(
    "SHA-256",
    await file.arrayBuffer(),
  );
  const sha256 = Array.from(new Uint8Array(digest))
    .map((v) => v.toString(16).padStart(2, "0"))
    .join("");
  const u = await post<{ id: string; offset: number; chunk: number }>(
    "/requests/" + rid + "/uploads",
    { slot, name: file.name, size: file.size, sha256, task, revision },
  );
  for (let p = u.offset; p < file.size; p += u.chunk) {
    await request("/uploads/" + u.id + "?offset=" + p, {
      method: "PUT",
      body: file.slice(p, p + u.chunk),
      headers: { "Content-Type": "application/octet-stream" },
    });
  }
  return post<{ file: string; revision?: number }>(
    "/uploads/" + u.id + "/finish",
  );
}

export function useData<T>(path: string | null, poll = 0) {
  const [state, setState] = useState<{
    path: string | null;
    data?: T;
    error?: string;
    loading: boolean;
  }>({ path, loading: true });
  const seq = useRef(0);
  const current = useRef<AbortController | null>(null);
  const load = useCallback(
    async (silent = false) => {
      if (!path || (silent && current.current)) return;
      current.current?.abort();
      const controller = new AbortController();
      current.current = controller;
      const id = ++seq.current;
      if (!silent) setState((prev) => ({ ...prev, loading: true }));
      try {
        const data = await get<T>(
          path,
          AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]),
        );
        if (seq.current === id) setState({ path, data, loading: false });
      } catch (e) {
        const clear =
          e instanceof ApiError && [401, 403, 404, 410].includes(e.status);
        if (seq.current === id)
          setState((prev) => ({
            path,
            data: !clear && prev.path === path ? prev.data : undefined,
            error: message(e),
            loading: false,
          }));
      } finally {
        if (current.current === controller) current.current = null;
      }
    },
    [path],
  );
  useEffect(() => {
    void load();
    const timer = poll
      ? setInterval(() => {
          if (!document.hidden) void load(true);
        }, poll)
      : undefined;
    const resume = () => {
      if (poll && !document.hidden) void load(true);
    };
    document.addEventListener("visibilitychange", resume);
    return () => {
      seq.current++;
      current.current?.abort();
      current.current = null;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [load, poll]);
  return {
    ...(state.path === path
      ? state
      : { loading: true, data: undefined, error: undefined }),
    reload: load,
  };
}
export function useAction() {
  const pending = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const run = async (fn: () => Promise<unknown>, success = "") => {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
      setNotice(success);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
      pending.current = false;
    }
  };
  return { busy, error, notice, run, setError, setNotice };
}
