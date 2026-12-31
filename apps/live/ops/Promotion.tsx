import { useRef, useState, type Ref } from "react";
import {
  ArrowUpRight,
  Copy,
  Download,
  Link2,
  Megaphone,
  Store,
} from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import {
  ApiError,
  post,
  publicServices,
  useAction,
  useData,
  type Service,
} from "../../../packages/ui/api";
import { Feedback, Loading, Modal } from "../../../packages/ui/common";
import {
  channels,
  guideUrl,
  tones,
  type Channel,
  type Listing,
} from "../Guide";
import "./promotion.css";

type Report = {
  hosts: string[];
  guides: Listing[];
  metrics: {
    service: string;
    channel: Channel;
    consultations: number;
    paid: number;
  }[];
};
function Poster({
  service,
  index,
  poster,
}: {
  service: Service;
  index: number;
  poster: Ref<SVGSVGElement>;
}) {
  const tone = tones[index];
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 1080 1440"
      width="1080"
      height="1440"
      aria-label={service.name + "材料清单海报"}
      role="img"
      ref={poster}
      className="campaign-art"
      fontFamily="'PingFang SC','Microsoft YaHei','Noto Sans CJK SC',sans-serif"
    >
      <defs>
        <linearGradient id="paper-glow" x1="0" x2=".7" y1="0" y2="1">
          <stop stopColor={tone} />
          <stop offset="1" stopColor="#14264b" />
        </linearGradient>
        <linearGradient id="card-edge" x2=".15" y2="1">
          <stop stopColor="#fafcff" />
          <stop offset="1" stopColor="#e7edff" />
        </linearGradient>
      </defs>
      <rect width="1080" height="1440" fill="url(#paper-glow)" />
      <g fill="none" stroke="white" strokeOpacity=".14" strokeWidth="2">
        {[242, 283, 324, 365, 406, 447].map((n) => (
          <circle key={n} cx="992" cy="100" r={n} />
        ))}
      </g>
      <g transform="translate(74 68) scale(1.55)">
        <rect x="1" y="1" width="40" height="40" rx="12" fill="#fff" />
        <path d="M20 6 8 25l12-2V6Z" fill={tone} />
        <path d="m23 11 10 12-10-1V11Z" fill="#65cab0" />
        <path d="M7 28c10-1 19-5 28-2l-6 7H13z" fill={tone} />
      </g>
      <g fill="#fff">
        <text x="157" y="117" fontWeight="700" fontSize="49">
          页舟
        </text>
        <text x="1000" y="114" textAnchor="end" fontSize="28" letterSpacing="5">
          办理指南　0{index + 1} / 05
        </text>
        <text
          x="73"
          y="280"
          fontWeight="700"
          fontSize={service.name.length > 10 ? "70" : "81"}
        >
          {service.name}
        </text>
        <text x="75" y="372" fontSize="47" fill="#e8eeff">
          办理之前，先准备好这三项
        </text>
      </g>
      <g transform="translate(763 385) rotate(-10)">
        <rect x="24" y="12" width="196" height="142" rx="16" fill="#9de3d0" />
        <rect width="196" height="148" rx="15" fill="url(#card-edge)" />
        <g stroke={tone} strokeWidth="9" strokeLinecap="round">
          <path d="M29 36h64" />
          <path opacity=".36" d="M29 63h133 M29 90h101" />
        </g>
        <circle cx="183" cy="101" r="49" fill="#ffcb74" />
        <path
          d="m160 100 17 17 30-34"
          stroke="#502e0b"
          strokeWidth="9"
          strokeLinecap="round"
          strokeLinejoin="round"
          fill="none"
        />
      </g>
      <rect x="50" y="503" width="980" height="886" rx="48" fill="#fff" />
      {service.materials.map((line, i) => (
        <g key={line} transform={`translate(0 ${i * 126})`}>
          <circle cx="150" cy="617" r="33" fill={tone} opacity=".1" />
          <text
            x="150"
            y="629"
            textAnchor="middle"
            fontSize="31"
            fontWeight="700"
            fill={tone}
          >
            0{i + 1}
          </text>
          <text x="219" y="632" fontWeight="600" fontSize="43" fill="#152445">
            {line}
          </text>
          <path d="M118 679h844" stroke="#dbe0ee" strokeWidth="2" />
        </g>
      ))}
      <text x="117" y="1010" fill={tone} fontSize="31" fontWeight="700">
        最终交付
      </text>
      <text x="117" y="1068" fontSize="39" fill="#20304d">
        {service.outcome}
      </text>
      <g fill="#1e2c47">
        <text x="117" y="1201" fontSize="46" fontWeight="700">
          扫码查看材料清单
        </text>
        <text x="117" y="1261" fontSize="30" fill="#596783">
          免费自查，不用上传文件
        </text>
        <text x="117" y="1311" fontSize="28" fill="#596783">
          {["works", "software"].includes(service.id)
            ? "登记结果以受理机构核发为准"
            : "具体交付范围以订单约定为准"}
        </text>
      </g>
      <QRCodeSVG
        value={guideUrl(service.id, "poster")}
        x={730}
        y={1112}
        size={230}
        marginSize={4}
        level="M"
        fgColor="#122143"
      />
    </svg>
  );
}
async function savePoster(svg: SVGSVGElement, name: string) {
  const source = new Blob([new XMLSerializer().serializeToString(svg)], {
    type: "image/svg+xml;charset=utf-8",
  });
  const url = URL.createObjectURL(source);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = 1080;
    canvas.height = 1440;
    const view = canvas.getContext("2d");
    if (!view) throw new ApiError(500, "当前浏览器无法导出海报。");
    view.drawImage(image, 0, 0, 1080, 1440);
    const file = await new Promise<Blob | null>((finish) =>
      canvas.toBlob(finish, "image/png"),
    );
    if (!file) throw new ApiError(500, "导出失败，请刷新后重试。");
    const link = document.createElement("a");
    link.download = "页舟-" + name + "-材料清单.png";
    link.href = URL.createObjectURL(file);
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  } finally {
    URL.revokeObjectURL(url);
  }
}

function ListingPanel({
  index,
  current,
  report,
  reload,
}: {
  index: number;
  current: Listing;
  report: Report;
  reload: () => Promise<void>;
}) {
  const service = publicServices[index];
  const art = useRef<SVGSVGElement>(null);
  const [editing, edit] = useState(false);
  const [channel, choose] = useState<Channel>("article");
  const action = useAction();
  const url = guideUrl(service.id, channel);
  const text =
    channel === "video"
      ? "开场　" +
        service.name +
        "要提前准备哪些材料？\n画面　" +
        service.materials.map((m, i) => i + 1 + ". " + m).join("　") +
        "\n说明　" +
        service.limitation +
        "\n结尾　查看清单，先完成三项自查。\n" +
        url
      : channel === "store"
        ? "您好，办理" +
          service.name +
          "前，请先备好" +
          service.materials.join("、") +
          "。\n" +
          service.limitation +
          "\n下单后从原订单会话领取服务码，凭码提交资料并查询进度。请勿发送账号密码或验证码。\n自查清单　" +
          url
        : service.name +
          "，下单前先核对三项材料\n\n" +
          service.materials.map((m, i) => i + 1 + ". " + m).join("\n") +
          "\n\n交付内容　" +
          service.outcome +
          "\n" +
          service.limitation +
          "\n材料自查　" +
          url;
  const samples = report.metrics.filter((row) => row.service === service.id);
  return (
    <div className="promotion-content enter">
      <div className="desk-panel stack promo-preview">
        <div className="between">
          <h2>扫码海报</h2>
          <small>1080 × 1440</small>
        </div>
        <Poster service={service} index={index} poster={art} />
        <button
          className="btn secondary"
          disabled={action.busy}
          onClick={() =>
            action.run(
              () => savePoster(art.current!, service.short),
              "海报已交给浏览器下载。",
            )
          }
        >
          <Download size={17} />
          下载海报
        </button>
        <small>二维码固定标记为海报渠道。内容只取自本站公开服务清单。</small>
      </div>
      <div className="stack">
        <article className="desk-panel stack">
          <div className="between">
            <h2>
              <Megaphone size={19} />
              渠道文案
            </h2>
            <a
              className="link"
              href={url}
              target="_blank"
              rel="noopener noreferrer"
            >
              打开服务页
              <ArrowUpRight size={15} />
            </a>
          </div>
          <div className="filters row">
            {(["article", "video", "store"] as const).map((c) => (
              <button
                key={c}
                onClick={() => {
                  choose(c);
                  action.setNotice("");
                }}
                aria-pressed={channel === c}
              >
                {channels[c]}
              </button>
            ))}
          </div>
          <div className="promo-text">{text}</div>
          <div className="row">
            <button
              className="btn primary"
              disabled={action.busy}
              onClick={() =>
                action.run(
                  () => navigator.clipboard.writeText(text),
                  "已复制，发布前请确认渠道规则和交付范围。",
                )
              }
            >
              <Copy size={17} />
              复制文案
            </button>
            <button
              className="btn secondary"
              disabled={action.busy}
              onClick={() =>
                action.run(
                  () => navigator.clipboard.writeText(url),
                  "已复制带渠道的公开地址。",
                )
              }
            >
              <Link2 size={17} />
              复制链接
            </button>
          </div>
          {!editing && <Feedback {...action} />}
        </article>
        <article className="desk-panel stack">
          <div className="between">
            <h2>
              <Store size={19} />
              店铺入口
            </h2>
            <button
              className="link"
              onClick={() => {
                edit(true);
                action.setError("");
              }}
            >
              设置商品链接
            </button>
          </div>
          {current.shop ? (
            <p>{current.shop}</p>
          ) : (
            <p className="muted">
              未配置商品链接。访客可自查并复制咨询内容，页面不跳转到店铺。
            </p>
          )}
          {!current.enabled && (
            <p className="feedback error">
              接单已暂停，前台已隐藏店铺入口和咨询号申请。
            </p>
          )}
        </article>
        <article className="desk-panel stack">
          <h2>近 7 天咨询转化</h2>
          <div className="promo-metrics">
            {Object.entries(channels).map(([key, title]) => {
              const s = samples.find((a) => a.channel === key);
              return (
                <div key={key}>
                  <small>{title}</small>
                  <strong>
                    {s?.consultations || 0} / {s?.paid || 0}
                  </strong>
                </div>
              );
            })}
          </div>
          <small>
            各渠道显示咨询号数 /
            已关联的有效付款单数。仅统计主动生成的咨询号，不含自用单和已退款成交。
          </small>
        </article>
      </div>
      {editing && (
        <Modal
          title="设置商品链接"
          close={() => {
            if (!action.busy) edit(false);
          }}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const form = new FormData(e.currentTarget);
              void action.run(async () => {
                await post("/ops/guides/" + service.id, {
                  shop: String(form.get("shop")).trim(),
                  verified: form.has("verified"),
                  reason: form.get("reason"),
                });
                await reload();
                edit(false);
              }, "商品链接已更新。");
            }}
          >
            <label>
              {service.name}
              <input
                name="shop"
                type="url"
                maxLength={360}
                defaultValue={current.shop}
                placeholder="HTTPS 公开商品地址，留空可下线"
              />
            </label>
            <small>
              只保留公开商品编号。允许的域名包括{" "}
              {report.hosts.join("、") || "暂无"}。
            </small>
            <label>
              变更原因
              <input name="reason" required minLength={2} maxLength={160} />
            </label>
            <label className="check">
              <input required name="verified" type="checkbox" />
              已核对店铺、商品、服务范围和公开展示权限。
            </label>
            <Feedback error={action.error} />
            <button className="btn primary" disabled={action.busy}>
              保存设置
            </button>
          </form>
        </Modal>
      )}
    </div>
  );
}

export function Promotion() {
  const data = useData<Report>("/ops/guides", 30000);
  const [index, change] = useState(0);
  const current = data.data?.guides.find(
    (g) => g.service === publicServices[index].id,
  );
  return (
    <section className="stack enter">
      <div>
        <h1>渠道与获客</h1>
        <p className="muted">
          选择一项服务，获取对应的图文、短视频脚本和海报。发布由运营确认。
        </p>
      </div>
      <div className="filters row">
        {publicServices.map((s, i) => (
          <button
            key={s.id}
            aria-pressed={index === i}
            onClick={() => change(i)}
          >
            {s.short}
          </button>
        ))}
      </div>
      <Feedback error={data.error} retry={() => data.reload()} />
      {data.data && current ? (
        <ListingPanel
          key={current.service}
          index={index}
          current={current}
          report={data.data}
          reload={data.reload}
        />
      ) : (
        data.loading && <Loading />
      )}
    </section>
  );
}
