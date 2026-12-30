"""
AI新闻聚合 - Day 3: LLM总结层
把fetch_sources.py抓到的内容,逐条丢给Gemini生成中文摘要
运行: pip install google-genai --break-system-packages
      python summarize.py

需要在.env里配置:
GEMINI_API_KEY=你的key (在 https://aistudio.google.com/app/apikey 免费获取)
"""

import os
import json
import time
from dotenv import load_dotenv
from google import genai
from google.genai import types

from article import get_body
from fetch_sources import collect_all

load_dotenv()

# 免费层实测限速是每分钟5次(比官方文档写的更严格),按这个来算安全间隔
SECONDS_BETWEEN_CALLS = 13

# 处理全部条目,不再限制测试数量(缓存机制会避免重复消耗配额)
MODEL = "gemini-3.1-flash-lite"  # 摘要这种提取型任务用不着3.5 Flash,3.1-flash-lite便宜6倍且是当前世代(新账号能用)

CACHE_PATH = "summary_cache.json"
OUTPUT_PATH = "summarized_news.json"

# 单次请求最多等60秒。不设超时的话,对方不响应时程序会一直卡住
client = genai.Client(http_options=types.HttpOptions(timeout=60_000))  # 自动从环境变量GEMINI_API_KEY读取


def select_daily_picks(news: list, max_items: int = 15) -> list:
    """
    Gemini免费层每天只有20次请求的硬上限,所以不能全量总结172条。
    改成每个来源挑几条,凑成一份"每日精选",这也更符合日报产品的形态
    (没人想看172条新闻,想看的是当天最重要的十几条)。
    """
    by_source = {}
    for item in news:
        by_source.setdefault(item["source"], []).append(item)

    picks = []
    sources = list(by_source.keys())
    per_source_cap = max(1, max_items // len(sources)) if sources else 0

    for source in sources:
        # HN按score排序取最热的,RSS按原顺序(通常是最新的)取前几条
        items = sorted(by_source[source], key=lambda x: x.get("score", 0), reverse=True)
        # 按顺序往下找，直到这个来源凑够几条"读得到正文"的新闻
        taken = 0
        for item in items:
            if taken >= per_source_cap:
                break
            item["body"] = get_body(item)
            if not item["body"]:
                print(f"  跳过（读不到正文）: {item['title'][:50]}")
                continue
            picks.append(item)
            taken += 1

    return picks[:max_items]


def load_cache() -> dict:
    """缓存以url为key,存过的url不再重复调用API,避免每次跑demo都重新烧配额"""
    if os.path.exists(CACHE_PATH):
        with open(CACHE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_cache(cache: dict):
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


def build_prompt(item: dict) -> str:
    return f"""你是一个AI科技新闻编辑,请用简体中文把下面这条新闻总结成2-3句话,
要求: 说清楚"发生了什么"和"为什么值得关注",语气客观简洁,不要用"本文/该文章"这类翻译腔。
重要: 只能使用下面给出的标题和正文里的信息。不要补充你记得的背景、公司动态、产品名、版本号、日期或数字。
如果正文和标题说的不是一回事,或正文只是报错、登录、订阅提示,只回复: SKIP

标题: {item["title"]}

正文: {item["body"]}
"""


def summarize_item(item: dict, retry: bool = True) -> str | None:
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=build_prompt(item),
        )
        return response.text.strip()
    except Exception as e:
        if retry:
            print(f"  请求失败({e}),等20秒后重试一次...")
            time.sleep(20)
            return summarize_item(item, retry=False)
        print(f"  总结失败: {e}")
        return None


def main():
    print("抓取原始数据...")
    news = collect_all()
    print(f"共抓到 {len(news)} 条\n")

    cache = load_cache()

    # 免费层每天20次请求硬上限,只精选一批做总结(15条,留点余量)
    daily_picks = select_daily_picks(news, max_items=15)
    print(f"本次精选 {len(daily_picks)} 条进行总结(免费层每日限额20次)\n")

    new_count = 0
    failures = 0  # 连续失败次数
    for i, item in enumerate(daily_picks, 1):
        url = "v2:" + item["url"]  # v2: 旧缓存里有只凭标题写出来的摘要，不能再用
        if url in cache:
            item["summary_zh"] = cache[url]
            continue

        new_count += 1
        print(f"[{i}/{len(daily_picks)}] 新条目,总结中: {item['title'][:50]}...")
        summary = summarize_item(item)
        if summary is None:
            failures += 1
            if failures >= 3:
                print("  连续3条失败,配额可能已耗尽,今天先跑到这里")
                break
            continue
        failures = 0
        item["summary_zh"] = summary
        cache[url] = summary
        save_cache(cache)  # 每条都存一次,中途中断也不丢进度
        time.sleep(SECONDS_BETWEEN_CALLS)

    # 模型判断正文不可用的、以及没总结成功的，都不发布
    daily_picks = [i for i in daily_picks if i.get("summary_zh") and not i["summary_zh"].startswith("SKIP")]
    for item in daily_picks:
        item.pop("body", None)

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(daily_picks, f, ensure_ascii=False, indent=2)

    print(f"\n完成: 本次新总结 {new_count} 条,发布 {len(daily_picks)} 条")
    print(f"结果存到 {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
    