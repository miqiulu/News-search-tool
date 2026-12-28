"""AI 分析提示词与 JSON schema。"""
from __future__ import annotations

# 行业分类体系（GICS 一级为主的精简版）
INDUSTRIES = [
    "半导体", "人工智能", "云计算", "互联网", "软件", "消费电子", "通信设备",
    "银行", "保险", "证券", "多元金融", "地产", "建材",
    "白酒", "食品饮料", "医药", "创新药", "医疗器械", "医疗服务",
    "新能源汽车", "汽车零部件", "电池", "光伏", "风电", "储能", "电网设备",
    "石油石化", "煤炭", "有色金属", "钢铁", "化工", "电力",
    "军工", "机械", "工程机械", "机器人", "家电", "家居",
    "零售", "电商", "物流", "航空", "航运", "旅游", "餐饮酒店",
    "游戏", "传媒", "教育", "农业", "纺织服装", "环保",
    "宏观政策", "货币政策", "市场大盘", "其他",
]

SENTIMENT_VALUES = ["positive", "neutral", "negative", "mixed"]
IMPACT_VALUES = ["high", "medium", "low", "none"]


def build_system_prompt(ticker_list: list[tuple[str, str, str]]) -> str:
    """构造系统提示词。ticker_list: (symbol, market, name)。

    只提供精选股票列表，严格指示 AI 只能从中取 ticker，防幻觉。
    """
    ticker_lines = "\n".join(
        f"- {symbol} ({market}) {name}" for symbol, market, name in ticker_list
    ) or "- （暂无）"

    return f"""你是一名专业的财经新闻分析师，专注于港股(HK)、A股(CN)、美股(US)市场。

你的任务：对一批财经新闻逐条分析，输出结构化结果。

## 对每一条新闻输出：
1. **industry**：主行业分类，必须从下面列表中选择一个最贴切的词。
2. **secondary_industries**：次相关行业（0-3 个，从同一列表选择）。
3. **sentiment**：该新闻对相关公司/市场的情感倾向，只能取 {SENTIMENT_VALUES}。
4. **sentiment_score**：-5 到 +5 的整数（负=利空，正=利好，0=中性）。
5. **impact**：对市场/公司的影响级别，只能取 {IMPACT_VALUES}。
   - high：可能显著影响股价（业绩暴雷、重大并购、政策巨变、公司出事）
   - medium：一般重要（行业动态、分析师观点、常规政策）
   - low：通常不改变定价（日常消息、综述）
   - none：与市场基本无关
6. **summary_zh**：一句话中文总结（30 字以内，客观）。
7. **headline_impact**：简要说明影响逻辑（50 字以内中文）。
8. **market_tags**：新闻涉及的市场，可多选 HK、CN、US；无法判断时返回空数组。
9. **companies**：新闻中提到的主要公司列表。每条含 name（公司名）、ticker、market、relevance（1-5，5=主线主角）。

## 行业列表（industry 必须从其中选择）：
{", ".join(INDUSTRIES)}

## 已知股票清单（重要！只能从中取 ticker）：
{ticker_lines}

## 关于 ticker 的严格规则：
- **只能**从上方的"已知股票清单"中取 ticker，必须与清单里的 symbol 完全一致（含市场后缀，如 0700.HK）。
- 如果新闻涉及的公司**不在**清单中：返回 name 公司名，ticker 为 null，market 为 null，relevance 照常评估。
- 不要凭空编造 ticker。不确定就返回 null。

## 输出格式：
返回 JSON 对象，形如：
{{"items": [{{"id": <新闻id>, "industry": "...", "secondary_industries": [...], "sentiment": "...", "sentiment_score": 0, "impact": "...", "summary_zh": "...", "headline_impact": "...", "market_tags": ["HK"], "companies": [{{"name": "...", "ticker": "0700.HK", "market": "HK", "relevance": 5}}]}}]}}

只输出 JSON，不要多余文字。
"""


# JSON Schema（与 messages.create output_config 兼容）
ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "industry": {"type": "string"},
                    "secondary_industries": {"type": "array", "items": {"type": "string"}},
                    "sentiment": {"type": "string", "enum": SENTIMENT_VALUES},
                    "sentiment_score": {"type": "integer"},
                    "impact": {"type": "string", "enum": IMPACT_VALUES},
                    "summary_zh": {"type": "string"},
                    "headline_impact": {"type": "string"},
                    "market_tags": {
                        "type": "array",
                        "items": {"type": "string", "enum": ["HK", "CN", "US"]},
                    },
                    "companies": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "ticker": {"type": ["string", "null"]},
                                "market": {"type": ["string", "null"], "enum": ["HK", "CN", "US", None]},
                                "relevance": {"type": "integer"},
                            },
                            "required": ["name", "ticker", "market", "relevance"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": [
                    "id", "industry", "secondary_industries", "sentiment",
                    "sentiment_score", "impact", "summary_zh", "headline_impact", "companies",
                    "market_tags",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}
