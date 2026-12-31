"""Fixed local inputs for browser and disaster-recovery rehearsals."""

import io

from PIL import Image, ImageDraw

from services.config import ROOT


def picture(i, *, width=640, height=400):
    color = ("#303f9f", "#227459", "#984923", "#45338a")[i % 4]
    im = Image.new("RGB", (width, height), "#f1f4fa")
    draw = ImageDraw.Draw(im)
    draw.rectangle((0, 0, width, 76), fill=color)
    draw.ellipse((24, 20, 60, 56), fill="white")
    draw.rectangle((84, 28, width // 2, 46), fill="#eceff4")
    for y in range(105, height - 58, 76):
        draw.rounded_rectangle((26, y, width - 26, y + 60), radius=9, fill="white")
        draw.rectangle((42, y + 20, width // 2 + i * 11, y + 35), fill=color)
        draw.ellipse((width - 70, y + 17, width - 45, y + 42), fill=color)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def manual(source="上传截图"):
    f = {
        "title": "青竹项目管理与任务协作平台",
        "version": "V1.0",
        "role": "项目管理员",
        "source": source,
        "consent": True,
    }
    if source == "自有测试站":
        return f, {}
    f.update(
        step1="选择项目导航，查看所有进行中的项目。",
        step2="打开待办清单，核对待处理的记录。",
        step3="选择团队统计，查看完成情况。",
    )
    return f, {f"screen{i}": (f"操作{i}.png", picture(i)) for i in range(1, 4)}


def registration(category="软件", self_collect=False):
    fields = {
        "title": "青竹",
        "owner": "青竹工作室",
        "version": "V1.0",
        "finished": "2025-01-20",
        "published": "尚未发表",
        "ai": "未使用",
        "description": "演练样本，原始材料由工作室独立完成。",
        "authorization": "代办，本人领取" if self_collect else "代办并代领",
        "truthful": "可以",
        "consent": True,
    }
    header = "名称：青竹\n版本：V1.0\n权利人：青竹工作室\n"
    files = {"rights": ("权属.txt", (header + "演练授权文件").encode())}
    if category == "软件":
        fields.update(development="独立开发")
        files.update(
            program=("程序.txt", (header + "\n".join(f"row_{n} = {n}" for n in range(120))).encode()),
            document=("原始材料.txt", (header + "本人原始说明。").encode()),
        )
    else:
        fields.update(category=category, author="青竹", creation="独创", count="1")
        files["draft"] = ("初稿.txt", "本人创作过程记录".encode())
        if category == "美术":
            files["original"] = ("01-青竹.png", picture(1))
        else:
            unit = "章" if category == "小说" else "场"
            files["original"] = (
                "原作.txt",
                (header + f"作者：青竹\n第1{unit} 青竹\n春回大地，竹叶摇曳。").encode(),
            )
    return fields, files


def acceptance():
    root = ROOT / "apps/public/examples"
    return (
        {
            "title": "青竹项目",
            "version": "V1.0",
            "description": "项目术语与合同一致，部署信息待核对。",
            "chapters": ["需求", "设计", "数据库", "接口", "部署", "使用", "测试", "验收"],
            "consent": True,
        },
        {
            name: (name + "." + ext, (root / (name + "." + ext)).read_bytes())
            for name, ext in (("facts", "json"), ("contract", "txt"))
        },
    )


def market():
    return (
        {
            "title": "青竹协作",
            "version": "V2.0",
            "package": "cn.example.qingzhu",
            "description": "查看项目进度与待办任务，按团队统计完成情况并跟踪近期日程。",
            "changes": "新增团队统计",
            "path": "打开项目概览，依次切换我的任务、团队统计和近期日程。",
            "permissions": "无",
            "sdks": "无",
            "consent": True,
        },
        {
            "icon": ("图标.png", picture(0, width=512, height=512)),
            **{f"screen{i}": (f"界面{i}.png", picture(i, width=720, height=1280)) for i in range(1, 5)},
        },
    )


def pilot(domain="任务看板"):
    return (
        {
            "title": "青竹工作台",
            "domain": domain,
            "direction": "内部协作",
            "style": {"库存管理": "海蓝", "客户跟进": "松绿", "任务看板": "暖橙"}[domain],
            "roles": ["管理员", "只读成员"],
            "modules": ["记录管理", "关键词搜索", "状态统计"],
            "delivery": "Web 源码与部署包",
            "rights": "已确认约定",
            "consent": True,
        },
        {},
    )
