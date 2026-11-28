"""全局配置：指数清单、数据源模板、路径规则。

设计原则：
1. 所有路径基于本文件位置推导，本机与 GitHub Actions 上无需修改。
2. 指数代码不带市场后缀，市场信息单独保存；指数不做任何复权。
3. 历史数据量 3000 个交易日（约 12 年），满足至少 3 年的要求并留足回测空间。
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
INDICES_DIR = DATA_DIR / "indices"
META_DIR = DATA_DIR / "meta"
WEB_DIR = ROOT / "web"

HISTORY_DAYS = 3000  # 新浪 datalen 参数，实测可返回约 12 年日线

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

# code: 纯数字代码；sina/tencent: 各源使用的带市场前缀代码；em: 东方财富 secid
INDICES = [
    {"code": "000001", "sina": "sh000001", "tencent": "sh000001", "em": "1.000001",
     "name": "上证综合指数", "short": "上证指数", "type": "broad"},
    {"code": "000300", "sina": "sh000300", "tencent": "sh000300", "em": "1.000300",
     "name": "沪深300指数", "short": "沪深300", "type": "broad"},
    {"code": "000905", "sina": "sh000905", "tencent": "sh000905", "em": "1.000905",
     "name": "中证500指数", "short": "中证500", "type": "broad"},
    {"code": "000852", "sina": "sh000852", "tencent": "sh000852", "em": "1.000852",
     "name": "中证1000指数", "short": "中证1000", "type": "broad"},
    {"code": "399006", "sina": "sz399006", "tencent": "sz399006", "em": "0.399006",
     "name": "创业板指", "short": "创业板指", "type": "broad"},
    {"code": "000688", "sina": "sh000688", "tencent": "sh000688", "em": "1.000688",
     "name": "科创50指数", "short": "科创50", "type": "broad"},
]

# 统一 CSV 表头。amount 为空字符串表示数据源未提供，不允许填 0 冒充。
CSV_FIELDS = ["date", "open", "close", "high", "low", "volume", "amount", "pct_change", "source"]

# 成交量统一口径：股（share）。腾讯与东财返回"手"，需乘 100。
VOLUME_UNIT = "shares"
HANDS_PER_SHARE = 100

SOURCES = {
    "eastmoney_history": {
        "url": "https://push2his.eastmoney.com/api/qt/stock/kline/get",
        "note": "主源，含成交额；历史 K 线，指数 fqt=0 不复权",
    },
    "sina_history": {
        "url": "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData",
        "note": "备份源，OHLCV，不提供成交额",
    },
    "tencent_history": {
        "url": "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
        "note": "备份源，OHLCV，不提供成交额；单次最多约 640 根",
    },
    "eastmoney_quote": {
        "url": "https://push2.eastmoney.com/api/qt/ulist.np/get",
        "note": "实时快照交叉验证",
    },
    "tencent_quote": {
        "url": "https://qt.gtimg.cn/q=",
        "note": "实时快照交叉验证",
    },
    "sina_quote": {
        "url": "https://hq.sinajs.cn/list=",
        "note": "实时快照交叉验证",
    },
    "tencent_sw_board": {
        "url": "https://proxy.finance.qq.com/cgi/cgi-bin/rank/pt/getRank",
        "note": ("申万一级行业31个；实测含 zdf/zdf_d5/d20/d60 涨跌幅、"
                 "zljlr 主力净流入(万元)、zgb 板块内涨跌家数、turnover 成交额。"
                 "来自 2026-11-04 旧项目的 quotes-server.js，2026-11-28 复测可用"),
    },
}


def ensure_dirs():
    for d in (DATA_DIR, INDICES_DIR, META_DIR, WEB_DIR):
        d.mkdir(parents=True, exist_ok=True)
