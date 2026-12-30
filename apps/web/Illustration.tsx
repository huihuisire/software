import { useId } from "react";

export function Illustration({ index }: { index: number }) {
  const id = useId().replace(/:/g, "");
  const fill = (key: string) => "url(#" + id + key + ")";
  const theme = [
    ["#6177fa", "#3044c8"],
    ["#168f83", "#08665d"],
    ["#966fdf", "#693fb8"],
    ["#e18944", "#ad4b12"],
    ["#387dde", "#175499"],
  ][index];
  const accent = ["#ffb756", "#9b89f2", "#ff995c", "#5374de", "#43bb91"][index];
  return (
    <svg viewBox="0 0 560 400" className="illustration" aria-hidden="true">
      <defs>
        <linearGradient id={id + "cover"} x2=".82" y2="1">
          <stop stopColor={theme[0]} />
          <stop offset="1" stopColor={theme[1]} />
        </linearGradient>
        <linearGradient id={id + "paper"} x1=".3" x2="1" y2="1">
          <stop stopColor="#fff" />
          <stop offset="1" stopColor="#e8ebfa" />
        </linearGradient>
        <linearGradient id={id + "edge"} x2="1" y2=".1">
          <stop stopColor="#939dd1" />
          <stop offset=".19" stopColor="#eef1ff" />
          <stop offset="1" stopColor="#bdc7e3" />
        </linearGradient>
        <filter id={id + "shade"} x="-.45" y="-.45" width="2" height="2">
          <feDropShadow
            dx="0"
            dy="17"
            stdDeviation="17"
            floodColor="#222c62"
            floodOpacity=".22"
          />
        </filter>
        <filter id={id + "lift"} x="-.45" y="-.45" width="2" height="2">
          <feDropShadow
            dx="1"
            dy="5"
            stdDeviation="5"
            floodColor="#142259"
            floodOpacity=".2"
          />
        </filter>
        <pattern
          id={id + "dot"}
          width="14"
          height="14"
          patternUnits="userSpaceOnUse"
        >
          <circle cx="3" cy="3" r="1.15" fill="#9ba7ce" opacity=".58" />
        </pattern>
      </defs>
      <path fill={fill("dot")} d="M36 66h143v160H36zM355 167h170v171H355z" />
      <path
        d="M70 306C-18 237 89 73 229 56S533 70 511 193 318 360 172 337"
        stroke="#acb7dc"
        strokeWidth="1.3"
        strokeDasharray="5 7"
        fill="none"
      />
      <g
        transform="translate(118 65) rotate(-10 153 130)"
        filter={fill("shade")}
      >
        <path
          d="M0 28Q0 8 20 8h94l26 26h148q22 0 22 22v203q0 18-18 18H17Q0 277 0 260Z"
          fill={theme[1]}
        />
        <path
          d="M2 21Q2 2 19 2h95l27 26h148q21 0 21 22v203q0 17-18 17H19Q2 270 2 253Z"
          fill={fill("cover")}
        />
        <path
          d="M20 16h68"
          stroke="white"
          strokeOpacity=".65"
          strokeWidth="4"
          strokeLinecap="round"
        />
        <path d="M32 30H262Q273 30 273 41V249H32Z" fill="#c1cfef" />
        {[0, 1, 2].map((n) => (
          <g
            key={n}
            transform={"translate(" + (30 + n * 5) + " " + (29 - n * 4) + ")"}
          >
            <rect width="232" height="232" rx="8" fill={fill("edge")} />
            <rect width="232" height="228" rx="8" fill="#fff" />
          </g>
        ))}
      </g>
      <g transform="translate(188 41) rotate(7 126 150)" filter={fill("lift")}>
        {[0, 1, 2].map((n) => (
          <path
            key={n}
            d="M10 3H199L242 44V284Q242 296 230 296H10Q0 296 0 285V14Q0 3 10 3Z"
            fill={fill("edge")}
            transform={"translate(" + (-7 + n * 3) + " " + (12 - n * 3) + ")"}
          />
        ))}
        <path
          d="M10 0H200L242 42V281Q242 293 230 293H10Q0 293 0 282V11Q0 0 10 0Z"
          fill={fill("paper")}
        />
        <path
          d="M200 0V33Q200 42 209 42H242"
          fill="#cbd4f1"
          filter={fill("lift")}
        />
        <rect x="25" y="29" width="50" height="7" rx="3.5" fill={theme[0]} />
        <rect x="25" y="51" width="141" height="13" rx="3" fill="#283352" />
        <rect x="25" y="74" width="89" height="6" rx="3" fill="#acb9d2" />
        <g transform="translate(25 102)">
          <rect width="192" height="102" rx="6" fill="#e0e6f7" />
          {index === 0 ? (
            <g>
              <rect x="13" y="13" width="166" height="76" rx="4" fill="white" />
              <path d="M13 26h166V17q0-4-4-4H17q-4 0-4 4Z" fill="#394b79" />
              {[0, 1, 2].map((n) => (
                <circle key={n} cx={20 + 6 * n} cy="20" r="1.7" fill="#fff" />
              ))}
              <rect
                x="20"
                y="33"
                width="38"
                height="49"
                rx="2"
                fill="#dde3f6"
              />
              <path
                d="M69 40h60M69 51h92M69 60h76"
                stroke="#b4c0de"
                strokeWidth="4"
                strokeLinecap="round"
              />
              <rect
                x="69"
                y="69"
                width="43"
                height="12"
                rx="3"
                fill={theme[0]}
              />
              <path
                d="m100 72 18 11-8 1-3 7Z"
                stroke="#fff"
                strokeWidth="1.2"
                fill="#19264a"
              />
            </g>
          ) : index === 1 ? (
            <path
              d="M65 29 40 51l25 22m59-44 25 22-25 22M106 18 83 84"
              stroke={theme[1]}
              strokeWidth="9"
              fill="none"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          ) : index === 2 ? (
            <>
              <circle cx="135" cy="31" r="16" fill={accent} />
              <path d="m12 90 53-65 33 35 20-10 60 40z" fill={theme[0]} />
              <path d="M12 90h166l-39-34-44 18-32-14z" fill={theme[1]} />
            </>
          ) : index === 3 ? (
            <>
              {[0, 1, 2].map((n) => (
                <g key={n} transform={"translate(18 " + (17 + n * 27) + ")"}>
                  <rect width="16" height="16" rx="4" fill={theme[0]} />
                  <path
                    d="m4 7 4 4 5-6"
                    stroke="white"
                    strokeWidth="2"
                    fill="none"
                  />
                  <path
                    d="M30 7h116"
                    stroke="#8698b8"
                    strokeWidth="5"
                    strokeLinecap="round"
                  />
                </g>
              ))}
            </>
          ) : (
            <>
              {[0, 1, 2].map((n) => (
                <g key={n} transform={"translate(" + (26 + 52 * n) + " 9)"}>
                  <rect width="38" height="82" rx="6" fill="#26355b" />
                  <rect
                    x="3"
                    y="6"
                    width="32"
                    height="68"
                    rx="3"
                    fill={[theme[0], accent, "#fab951"][n]}
                  />
                  <rect
                    x="8"
                    y="16"
                    width="22"
                    height="13"
                    fill="white"
                    opacity=".8"
                    rx="2"
                  />
                  <path stroke="white" strokeWidth="2" d="M8 37h20M8 43h14" />
                </g>
              ))}
            </>
          )}
        </g>
        {[0, 1, 2, 3].map((n) => (
          <rect
            key={n}
            x="25"
            y={223 + 11 * n}
            width={[161, 183, 136, 83][n]}
            height="5"
            rx="2.5"
            fill="#c4cde2"
          />
        ))}
      </g>
      <g transform="translate(64 229) rotate(-12)" filter={fill("lift")}>
        <rect width="132" height="88" rx="12" fill={theme[1]} />
        <rect width="132" height="82" rx="11" fill={fill("cover")} />
        <path
          d="M14 17h25m6 0h9"
          stroke="white"
          strokeOpacity=".66"
          strokeWidth="3"
          strokeLinecap="round"
        />
        <text
          x="14"
          y="57"
          fill="#fff"
          fontFamily="Arial,Microsoft YaHei,sans-serif"
          fontSize="26"
          fontWeight="700"
        >
          {["DOCX", "CODE", "ART", "DOCS", "APP"][index]}
        </text>
        <path
          d="M111 13v55"
          stroke="#fff"
          strokeOpacity=".4"
          strokeDasharray="3 4"
        />
      </g>
      <g transform="translate(395 258) rotate(12 42 42)" filter={fill("lift")}>
        <circle cx="43" cy="46" r="42" fill="#17765b" />
        <circle cx="43" cy="42" r="42" fill="#77dcb9" />
        <circle
          cx="43"
          cy="42"
          r="34"
          stroke="#b2f2da"
          strokeWidth="1.4"
          fill="none"
        />
        <path
          d="m27 42 11 11 21-22"
          stroke="#104f48"
          strokeWidth="7"
          fill="none"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </g>
      <g transform="translate(433 100) rotate(19)" filter={fill("lift")}>
        <rect width="29" height="137" rx="6" fill={accent} />
        <path
          d="M6 10v110"
          stroke="white"
          strokeOpacity=".52"
          strokeWidth="5"
          strokeLinecap="round"
        />
        <path d="M0 130h29l-14 38Z" fill="#ffd4aa" />
        <path d="M10 156h10l-5 12Z" fill="#243359" />
        <path d="M0 24h29" stroke="#344778" strokeWidth="9" />
      </g>
      <path
        d="M65 120h23m-11-11v22M458 42h19m-9-9v18M312 367h15m-7-7v15"
        stroke={theme[0]}
        strokeWidth="3"
        strokeLinecap="round"
      />
      <circle cx="109" cy="339" r="6" fill={accent} />
      <circle cx="341" cy="25" r="4" fill="#69c8a1" />
    </svg>
  );
}
