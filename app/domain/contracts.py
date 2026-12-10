PROFILE = {
    "title": "折杉书社·合同版权引证答复",
    "summary": "折杉书社 7 人的发行与版权组回答有声版、外语版和地区经销请求。平铺合同容易误用已被换版的条款、漏掉国家附件、中国际发行窗口已结束仍引用通用授权。版本管理员整批发布条款，业务同事收到可复核或适当遮蔽的出处。",
    "direction": "合同问答、多维授权证据与分级引用失效",
    "object": "小型出版社图书合约的媒介、地区、语种版权条款",
    "outcome": "带当前条款引用或须版权岗复核的发行权限答复",
    "workflow": [
        "08:40 发行岗按 Maple Letter、英语、加拿大、有声版检索条款。",
        "08:55 同一个工作标题提问法国或其他语种时，先检查有没有适用附件。",
        "09:15 发行组读得见授权摘要，但报价原文留在版权岗引用权限内。",
        "10:00 版权管理员发布 MAP 合同第二版，加拿大有声改为保留。",
        "10:10 复查第一版引用时返回已失效状态；第二版答复引用新条款。",
        "10:20 发行同事把新答复交给经销编辑，保留旁证和明确区间。",
    ],
}

ALL = ["viewer", "editor", "publisher"]
LEGAL = ["publisher"]
MAPLE = {"id": "DOC-MAP", "kind": "contract", "work": "Maple Letter", "aliases": ["Maple Letters", "枫信"],
         "revision": 1, "version_day": 12, "edition": "standard"}
LANTERN = {"id": "DOC-LAN", "kind": "contract", "work": "Lantern Hours", "aliases": ["灯下数时"],
           "revision": 1, "version_day": 10, "edition": "standard"}
BASE = {"kind": "clause", "contract": "DOC-MAP", "version": 1, "language": "en", "format": "audio",
        "from_day": 12, "until_day": 365, "summary_roles": ALL, "quote_roles": ALL}
RECORDS = [
    MAPLE,
    LANTERN,
    {**BASE, "id": "DOC-MAP:v1:world", "territory": "WORLD", "effect": "allow", "locator": "3.1",
     "public_reason": "Publisher may distribute the English audio edition where no country schedule overrides it.",
     "excerpt": "A licence for the English audio edition applies worldwide subject to Annex B."},
    {**BASE, "id": "DOC-MAP:v1:canada", "territory": "CA", "effect": "allow", "locator": "B.2",
     "public_reason": "The Canadian audio schedule applies within the listed term.",
     "excerpt": "Annex B includes Canada and a redacted financial term for the English audio edition.", "quote_roles": LEGAL},
    {**BASE, "id": "DOC-MAP:v1:france", "territory": "FR", "effect": "reserve", "locator": "B.3",
     "public_reason": "The French market reservation applies to this media request.",
     "excerpt": "A prior arrangement reserves the French market for partner review.", "summary_roles": LEGAL, "quote_roles": LEGAL},
    {**BASE, "id": "DOC-MAP:v1:usprint", "territory": "US", "format": "print", "effect": "allow", "locator": "3.4",
     "public_reason": "A US print release is covered in the current term.",
     "excerpt": "The US hardback and softback remain with the originating imprint."},
    {**BASE, "id": "DOC-LAN:v1:canada", "contract": "DOC-LAN", "territory": "CA", "effect": "reserve", "locator": "4.3",
     "public_reason": "Canadian audio rights require a partner's countersignature.",
     "excerpt": "Canadian audio distribution is reserved until countersignature."},
]
POLICY = {"date": 90, "countries": ["CA", "FR", "US", "GB"], "languages": ["en", "fr", "zh"],
          "formats": {"audiobook": "audio", "audio": "audio", "print": "print", "paperback": "print", "ebook": "ebook"}}
OTHER_POLICY = {**POLICY, "date": 115}
PRIMARY = {"text": "Maple Letter", "territory": "CA", "language": "en", "format": "audiobook", "day": 90}
DEMOS = [
    (PRIMARY, "DOC-MAP:v1:canada"),
    ({**PRIMARY, "territory": "GB"}, "DOC-MAP:v1:world"),
    ({**PRIMARY, "language": "fr"}, None),
    ({**PRIMARY, "text": "Lantern Hours"}, "DOC-LAN:v1:canada"),
    ({**PRIMARY, "day": 365}, None),
    ({**PRIMARY, "citation": "DOC-MAP:v1:canada"}, "DOC-MAP:v1:canada"),
]
COMMANDS = {
    "verify_amendment": "核对拟上线的新版权条款是否可索引，并返回替换预检签章。",
    "publish_amendment": "在基准修订和预检签章一致时同时发布合同与新引用。",
}
PUBLISHER_COMMANDS = {"publish_amendment"}
