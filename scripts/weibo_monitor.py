#!/usr/bin/env python3

"""

Weibo Monitor - Fetches latest posts from Weibo bloggers via weibo.com AJAX API.



Uses the WEIBO_COOKIE (weibo.com login cookie, set as a GitHub Actions secret) to

call https://weibo.com/ajax/statuses/mymblog, which returns the blogger's posts.



CRITICAL: For long posts, the list API may truncate or mark isLongText=True.

We use the /ajax/statuses/longtext endpoint to fetch the FULL text for EVERY

post when needed, ensuring the complete content is preserved even if the

blogger deletes it later.



Requires WEIBO_COOKIE environment variable (GitHub Actions secret).

Get the cookie from weibo.com (desktop) Chrome DevTools after logging in.



First run: saves the latest 1 post per blogger.

Subsequent runs: saves only new posts (detected by link comparison).

"""



import os

import re

import sys

import time

import json

from datetime import datetime, timedelta, timezone

from html import unescape



import requests



# ============================================================

# Bloggers — only need UID

# ============================================================

BLOGGERS = [

    {

        "name": "岚论",

        "uid": "1657450041",

        "url": "https://weibo.com/u/1657450041",

        "dir": "weibo_岚论",

    },

    {

        "name": "菩提树下那道光",

        "uid": "1002568141",

        "url": "https://weibo.com/u/1002568141",

        "dir": "weibo_菩提树下那道光",

    },

    {

        "name": "岚skl",

        "uid": "8018491606",

        "url": "https://weibo.com/u/8018491606",

        "dir": "weibo_岚skl",

    },

    {

        "name": "朋局",

        "uid": "7670330100",

        "url": "https://weibo.com/u/7670330100",

        "dir": "weibo_朋局",

    },

    {

        "name": "用户8019050753",

        "uid": "8019050753",

        "url": "https://weibo.com/u/8019050753",

        "dir": "weibo_8019050753",

    },
]



WEIBO_COOKIE = os.environ.get("WEIBO_COOKIE", "")



DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"

MOBILE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"





def strip_html(text):

    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", text, flags=re.DOTALL | re.IGNORECASE)

    text = re.sub(r"<[^>]+>", "", text)

    text = unescape(text)

    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()





def get_existing_links(blogger_dir):

    links = set()

    if not os.path.exists(blogger_dir):

        return links

    for filename in sorted(os.listdir(blogger_dir)):

        if not filename.endswith(".md"):

            continue

        filepath = os.path.join(blogger_dir, filename)

        try:

            with open(filepath, "r", encoding="utf-8") as f:

                content = f.read()

            found = re.findall(r"https?://[^\s\)\]\|]+", content)

            for url in found:

                if "weibo.com" not in url:

                    continue

                if "/u/" in url:

                    continue

                links.add(url)

        except Exception as e:

            print(f"  Warning: Could not read {filepath}: {e}")

    return links





def _extract_xsrf():

    """Extract XSRF-TOKEN value from the WEIBO_COOKIE string (weibo.com cookie)."""

    for part in WEIBO_COOKIE.split(";"):

        part = part.strip()

        if part.startswith("XSRF-TOKEN="):

            return part.split("=", 1)[1]

    return None





def make_session():

    """Build an authenticated requests.Session for the weibo.com AJAX API.



    We use the weibo.com cookie directly (no m.weibo.cn SSO needed). The cookie

    already carries the weibo.com SUB/SUBP and the XSRF-TOKEN required for the

    x-xsrf-token header. m.weibo.cn's JSON getIndex API is now WAF-blocked

    (HTTP 403), so we switched to weibo.com's own AJAX endpoint.

    """

    if not WEIBO_COOKIE:

        return None



    session = requests.Session()

    session.headers.update({

        "User-Agent": DESKTOP_UA,

        "Accept": "application/json, text/plain, */*",

        "Accept-Language": "zh-CN,zh;q=0.9",

        "Referer": "https://weibo.com/",

        "X-Requested-With": "XMLHttpRequest",

        "Cookie": WEIBO_COOKIE,

    })

    xsrf = _extract_xsrf()

    if xsrf:

        session.headers["x-xsrf-token"] = xsrf

    return session





def fetch_post_full_text(post_id, session, list_len=0):

    """Fetch the FULL text of a single post via weibo.com longtext API.



    Long posts in the myblog list may be truncated or marked isLongText=True.

    This endpoint returns the complete long text content.



    Returns the full text string, or None on failure.

    """

    url = f"https://weibo.com/ajax/statuses/longtext?id={post_id}"

    try:

        resp = session.get(url, timeout=15)

        if resp.status_code != 200:

            return None

        data = resp.json()

        if data.get("ok") != 1:

            return None

        long_text = data.get("data", {}).get("longTextContent", "")

        if long_text:

            full = strip_html(long_text)

            if list_len:

                print(f"    ✓ Full text: {len(full)} chars (vs list: {list_len} chars)")

            else:

                print(f"    ✓ Full text: {len(full)} chars")

            return full

        else:

            print(f"    ⚠ longtext API returned ok but no longTextContent")

    except Exception as e:

        print(f"    ⚠ Full text fetch error for {post_id}: {e}")

    return None





def fetch_weibo_posts(uid, session):

    """Fetch posts from weibo.com AJAX API (mymblog). Returns list of post dicts."""

    url = "https://weibo.com/ajax/statuses/mymblog"

    all_posts = []



    for page in range(1, 4):  # up to 3 pages (~30-45 posts)

        try:

            if page > 1:

                time.sleep(2)

            params = {"uid": uid, "page": page, "feature": 0}

            resp = session.get(url, params=params, timeout=30)
            print(f"  [diag] page {page} -> HTTP {resp.status_code}, body_len={len(resp.text)}")



            if resp.status_code != 200:

                print(f"  ⚠ HTTP {resp.status_code} on page {page}")

                break



            try:
                data = resp.json()
            except Exception as je:
                print(f"  [JSON parse failed] page {page}: {je}")
                print(f"  [body500] {resp.text[:500]}")
                break

            if data.get("ok") != 1:

                print(f"  [API error] page {page}: ok={data.get('ok')!r} msg={data.get('msg', 'MISSING')!r}")
                print(f"  [body600] {resp.text[:600]}")

                break



            posts_list = data.get("data", {}).get("list", [])

            if not posts_list:

                break



            for mblog in posts_list:

                post = parse_weibo_post(mblog, uid)

                if post:

                    all_posts.append(post)



            # Stop if fewer than a full page was returned

            if len(posts_list) < 10:

                break



        except Exception as e:

            print(f"  ⚠ Error on page {page}: {type(e).__name__}: {e}")

            break



    if all_posts:

        print(f"  ✓ Got {len(all_posts)} posts")

    return all_posts if all_posts else None





def parse_weibo_post(mblog, uid):

    """Parse a weibo.com myblog post dict into a post dict.

    Fetches full text for long posts later (in enrich)."""

    try:

        pid = str(mblog.get("id", "") or mblog.get("mid", ""))

        mblogid = mblog.get("mblogid", "") or mblog.get("bid", "")

        if pid:

            link = f"https://weibo.com/{uid}/{pid}"

        elif mblogid:

            link = f"https://weibo.com/{uid}/{mblogid}"

        else:

            return None



        raw_text = mblog.get("text", "")

        text = strip_html(raw_text)

        is_long = mblog.get("isLongText", False)



        # weibo.com myblog usually includes full longTextContent for long posts

        if is_long:

            long_text = mblog.get("longTextContent", "")

            if long_text:

                text = strip_html(long_text)

                is_long = False  # already got full text



        post = {

            "title": text[:50] + ("..." if len(text) > 50 else ""),

            "link": link,

            "description": text,

            "published": mblog.get("created_at", ""),

            "_id": pid,

            "_is_long": is_long,

            "_mblog": mblog,  # keep raw data for enrichment

        }

        return post

    except Exception as e:

        print(f"  ⚠ Parse error: {e}")

        return None





def enrich_post_full_text(post, session):

    """Fetch and update full text for a single post. Handles both the main post

    and any retweeted post's full text."""

    if not post.get("_is_long") or not post.get("_id"):

        return



    # Fetch full text for the main post

    cur_len = len(post.get("description", ""))

    full = fetch_post_full_text(post["_id"], session, list_len=cur_len)

    if full:

        post["description"] = full

        post["title"] = full[:50] + ("..." if len(full) > 50 else "")



    # Also fetch full text for retweeted posts if needed

    mblog = post.get("_mblog", {})

    retweeted = mblog.get("retweeted_status") or {}

    if retweeted and retweeted.get("isLongText"):

        retweet_id = retweeted.get("id", "")

        if retweet_id:

            retweet_full = fetch_post_full_text(retweet_id, session)

            if retweet_full:

                retweeted["_full_text"] = retweet_full





def finalize_post_content(post):

    """After enrichment, finalize the post content with retweets and images."""

    text = post.get("description", "")

    mblog = post.pop("_mblog", {})

    post.pop("_id", None)

    post.pop("_is_long", None)



    # Handle retweet

    retweeted = mblog.get("retweeted_status") or {}

    if retweeted:

        retweet_text = retweeted.get("_full_text", "")

        if not retweet_text:

            retweet_text = strip_html(retweeted.get("text", ""))

        retweet_user = (retweeted.get("user") or {}).get("screen_name", "")

        text += f"\n\n🔁 转发 @{retweet_user}:\n{retweet_text}"



    # Handle images

    pics = mblog.get("pics") or []

    if pics:

        urls = []

        for p in pics:

            large = (p.get("large") or {}).get("url") if isinstance(p, dict) else None

            url = large or (p.get("url") if isinstance(p, dict) else None) or ""

            if url:

                urls.append(url)

        pic_urls = [u for u in urls if u]

        if pic_urls:

            text += "\n\n📷 图片:\n" + "\n".join(pic_urls)



    post["description"] = text

    # Update title from potentially longer text

    post["title"] = text[:50] + ("..." if len(text) > 50 else "")



    return post





def enrich_all_posts(posts, session):

    """Fetch full text for all long posts and finalize content."""

    long_count = sum(1 for p in posts if p.get("_is_long"))

    if long_count > 0:

        print(f"  Fetching full text for {long_count} long post(s)...")

        for post in posts:

            enrich_post_full_text(post, session)

            finalize_post_content(post)

    else:

        for post in posts:

            finalize_post_content(post)





# ============================================================

# 目录置顶索引

# GitHub 网页单个目录最多只显示 1000 项，超出部分不显示。

# 生成 00_最新.md（文件名以 0 开头，字典序一定排在 2026-xx.md 之前），

# 让最新 N 条博文恒在目录第一屏，被截掉的只会是更早的归档。

# ============================================================

INDEX_FILENAME = "00_最新.md"

INDEX_LIMIT = 120

INDEX_TITLE_MAX = 40

CST = timezone(timedelta(hours=8))

# 链接存活检测：博文被博主删除后，索引里给对应条目加「原帖已删」标记。

# 结果缓存在 .link_status.json，每轮运行只探测有限条数，避免触发风控。

LINK_STATUS_FILE = ".link_status.json"

LINK_CHECK_BUDGET = 25

RECHECK_DAYS = 7

_link_status_cache = None

_check_budget = LINK_CHECK_BUDGET

def get_link_status():

    global _link_status_cache

    if _link_status_cache is None:

        try:

            with open(LINK_STATUS_FILE, "r", encoding="utf-8") as f:

                _link_status_cache = json.load(f)

        except Exception:

            _link_status_cache = {}

    return _link_status_cache

def save_link_status(status):

    try:

        with open(LINK_STATUS_FILE, "w", encoding="utf-8") as f:

            json.dump(status, f, ensure_ascii=False, indent=0, sort_keys=True)

            f.write("\n")

    except Exception as e:

        print(f"  Warning: Could not write {LINK_STATUS_FILE}: {e}")

def _mid_of(link):

    return link.rstrip("/").split("/")[-1]

def _needs_check(mid, status):

    entry = status.get(mid)

    if not entry or "s" not in entry:

        return True

    try:

        age = (datetime.now() - datetime.strptime(entry.get("t", ""), "%Y-%m-%d")).days

        return age >= RECHECK_DAYS

    except Exception:

        return True

def probe_link_status(mid, session):

    """'alive' / 'deleted' / 'hidden'；None 表示接口异常，留待下次重试。"""

    try:

        resp = session.get("https://weibo.com/ajax/statuses/show", params={"id": mid}, timeout=15)

        if resp.status_code != 200:

            return None

        data = resp.json()

    except Exception:

        return None

    if data.get("ok") == 1:

        return "alive"

    if data.get("error_code") == 20101:

        return "deleted"

    msg = str(data.get("message") or "")

    if "不存在" in msg or "删除" in msg:

        return "deleted"

    return "hidden"

def check_links(links, session, status):

    """按顺序探测需要复检的链接，受全局预算约束。返回本次得到的有效结果条数。"""

    global _check_budget

    checked = 0

    fails = 0

    for link in links:

        if _check_budget <= 0:

            break

        mid = _mid_of(link)

        if not mid.isdigit() or not _needs_check(mid, status):

            continue

        _check_budget -= 1

        state = probe_link_status(mid, session)

        if state is None:

            fails += 1

            if fails >= 3:

                print("  Warning: status API not responding, pause checking")

                break

            continue

        fails = 0

        status[mid] = {"s": state, "t": datetime.now().strftime("%Y-%m-%d")}

        checked += 1

        time.sleep(0.4)

    return checked

def _link_cell(link, status):

    state = (status.get(_mid_of(link)) or {}).get("s")

    if state == "deleted":

        return f"[微博]({link}) · **原帖已删**"

    if state == "hidden":

        return f"[微博]({link}) · 不可见"

    return f"[微博]({link})"

def sweep_link_status(session):

    """每轮运行补齐索引内链接的存活状态；有新增结果时刷新索引。"""

    status = get_link_status()

    checked = 0

    for blogger in BLOGGERS:

        index_path = os.path.join(blogger["dir"], INDEX_FILENAME)

        if not os.path.exists(index_path):

            continue

        try:

            with open(index_path, "r", encoding="utf-8") as f:

                lines = f.read().splitlines()

        except Exception:

            continue

        links = re.findall(r"\[微博\]\((https://weibo\.com/\d+/\d+)\)", "\n".join(lines))

        checked += check_links(links, session, status)

        if _check_budget <= 0:

            break

    if not checked:

        print("  Link status: nothing to check")

        return 0

    save_link_status(status)

    print(f"  Link status updated: {checked} checked, {len(status)} cached total")

    for blogger in BLOGGERS:

        rebuild_index(blogger, session)

    return checked

def _parse_pub_time(text):

    """'Mon Nov 30 09:59:18 +0800 2026' / '2026-11-30 09:59:18' -> naive UTC+8 datetime."""

    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d %H:%M:%S"):

        try:

            dt = datetime.strptime(text, fmt)

            if dt.tzinfo is not None:

                dt = dt.astimezone(CST).replace(tzinfo=None)

            return dt

        except ValueError:

            continue

    return None

def _fallback_dt_from_name(name):

    """Archive file YYYY-MM-DD_HH-MM.md -> datetime (used when 发布时间 is missing)."""

    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})\.md$", name)

    if not m:

        return None

    try:

        return datetime(*[int(x) for x in m.groups()])

    except ValueError:

        return None

def _parse_archive_file(filepath, fallback_dt):

    """Extract (published_dt, title, link, filename) entries from one archive file."""

    entries = []

    basename = os.path.basename(filepath)

    try:

        with open(filepath, "r", encoding="utf-8") as f:

            lines = f.read().splitlines()

    except Exception as e:

        print(f"  Warning: Could not read {filepath}: {e}")

        return entries

    state = {"title": None, "link": None, "published": None}

    def flush():

        if state["title"] and state["link"]:

            entries.append((state["published"] or fallback_dt, state["title"], state["link"], basename))

    for line in lines:

        s = line.strip()

        m = re.match(r"^###\s*\d+\.\s*(.*)$", s)

        if m:

            flush()

            state["title"] = m.group(1).strip()

            state["link"] = None

            state["published"] = None

            continue

        m = re.match(r"^\*\*链接\*\*:\s*(\S+)", s)

        if m and state["title"]:

            state["link"] = m.group(1)

            continue

        m = re.match(r"^\*\*发布时间\*\*:\s*(.+)$", s)

        if m and state["title"]:

            state["published"] = _parse_pub_time(m.group(1).strip())

    flush()

    return entries

def _md_safe(text):

    """Make text safe for a markdown table cell and cap its length."""

    text = re.sub(r"[\u200b-\u200f\ufeff\u2060]", "", text)

    text = " ".join(text.split()).replace("|", "｜")

    if len(text) > INDEX_TITLE_MAX:

        text = text[:INDEX_TITLE_MAX] + "…"

    return text or "（无标题）"

def rebuild_index(blogger, session=None):

    """Rebuild <dir>/00_最新.md. Returns True only when the file content actually changed."""

    blogger_dir = blogger.get("dir")

    if not blogger_dir or not os.path.isdir(blogger_dir):

        return False

    index_path = os.path.join(blogger_dir, INDEX_FILENAME)

    archives = sorted(

        f for f in os.listdir(blogger_dir)

        if f.endswith(".md") and f != INDEX_FILENAME

    )

    if not archives:

        return False

    collected = []

    for name in reversed(archives):

        fallback = _fallback_dt_from_name(name)

        collected.extend(_parse_archive_file(os.path.join(blogger_dir, name), fallback))

        if len(collected) >= INDEX_LIMIT * 2:

            break

    seen = set()

    rows = []

    for published, title, link, name in collected:

        if link in seen:

            continue

        seen.add(link)

        rows.append((published, title, link, name))

    rows.sort(key=lambda r: r[0] or datetime.min, reverse=True)

    rows = rows[:INDEX_LIMIT]

    if not rows:

        return False

    status = get_link_status()

    if session is not None and check_links([r[2] for r in rows], session, status):

        save_link_status(status)

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    out = [f"# {blogger.get('name', '')} · 最新博文", ""]

    out.append("> 本文件在每次抓到新博文后由脚本自动重建，文件名以 `0` 开头，恒排在目录最前。"

               "GitHub 网页单个目录最多显示 1000 项，显示不出来的只是更早的归档，最新内容始终在这里。")

    out.append("")

    out.append(f"> 更新时间：{now_str}　｜　收录最近 {len(rows)} 条（按发布时间倒序）　｜　归档文件 {len(archives)} 个")

    deleted = sum(1 for r in rows if (status.get(_mid_of(r[2])) or {}).get("s") == "deleted")

    checked = sum(1 for r in rows if (status.get(_mid_of(r[2])) or {}).get("s"))

    out.append("")

    out.append(f"> 链接校验：已检测 {checked}/{len(rows)} 条　｜　原帖已删 {deleted} 条（链接失效，正文仍可从存档 md 查看）")

    out.append("")

    out.append("| # | 发布时间 | 标题 | 原文 | 存档 |")

    out.append("|---|----------|------|------|------|")

    for i, (published, title, link, name) in enumerate(rows, 1):

        when = published.strftime("%m-%d %H:%M") if published else "—"

        out.append(f"| {i} | {when} | {_md_safe(title)} | {_link_cell(link, status)} | [md]({name}) |")

    out.append("")

    out.append("> 数据来源：weibo.com AJAX API（全文抓取）　｜　由 scripts/weibo_monitor.py 自动生成，请勿手动编辑")

    content = "\n".join(out) + "\n"

    old = ""

    if os.path.exists(index_path):

        try:

            with open(index_path, "r", encoding="utf-8") as f:

                old = f.read()

        except Exception:

            old = ""

    if old == content:

        return False

    try:

        with open(index_path, "w", encoding="utf-8") as f:

            f.write(content)

        print(f"  Index rebuilt: {index_path} ({len(rows)} entries)")

        return True

    except Exception as e:

        print(f"  Warning: Could not write index {index_path}: {e}")

        return False

def process_blogger(blogger, session):

    blogger_dir = blogger["dir"]

    os.makedirs(blogger_dir, exist_ok=True)



    print(f"  Fetching posts for UID: {blogger['uid']}")

    posts = fetch_weibo_posts(blogger["uid"], session)



    if posts is None:

        print(f"  Failed to fetch posts for {blogger['name']}")

        return "failed"



    if not posts:

        print(f"  No posts returned for {blogger['name']}")

        return "none"



    print(f"  Total posts fetched: {len(posts)}")



    # Enrich with full text for long posts

    enrich_all_posts(posts, session)



    existing_links = get_existing_links(blogger_dir)

    print(f"  Existing links recorded: {len(existing_links)}")



    md_files = [f for f in os.listdir(blogger_dir) if f.endswith(".md") and f != INDEX_FILENAME]

    is_first_run = len(md_files) == 0



    if is_first_run:

        print(f"  First run: saving only the latest 1 post")

        posts_to_save = [posts[0]] if posts else []

    else:

        posts_to_save = [p for p in posts if p["link"] not in existing_links]

        print(f"  New posts found: {len(posts_to_save)}")



    if not posts_to_save:

        print(f"  No new posts - skipping")

        return "none"



    now_dt = datetime.now()

    now_str = now_dt.strftime("%Y-%m-%d_%H-%M")

    now_full = now_dt.strftime("%Y-%m-%d %H:%M:%S")



    md_content = f"# 微博博主「{blogger['name']}」发文记录\n\n"

    md_content += f"| 项目 | 内容 |\n|------|------|\n"

    md_content += f"| 博主名称 | {blogger['name']} |\n"

    md_content += f"| 微博主页 | {blogger['url']} |\n"

    md_content += f"| 抓取时间 | {now_full} |\n"

    md_content += f"| 本次抓取条数 | {len(posts_to_save)} |\n"

    md_content += f"| 数据来源 | weibo.com AJAX API (全文抓取) |\n\n---\n\n"



    for i, post in enumerate(posts_to_save, 1):

        title = post["title"] or "无标题"

        md_content += f"### {i}. {title}\n\n"

        md_content += f"**链接**: {post['link']}\n\n"

        if post["published"]:

            md_content += f"**发布时间**: {post['published']}\n\n"

        desc = post["description"]

        md_content += f"**正文 (全文)**:\n\n{desc}\n\n---\n\n"



    md_content += f"\n> 数据来源: weibo.com AJAX API (全文抓取)\n"



    filename = f"{now_str}.md"

    filepath = os.path.join(blogger_dir, filename)

    try:

        with open(filepath, "w", encoding="utf-8") as f:

            f.write(md_content)

        print(f"  Saved {len(posts_to_save)} posts to {filepath}")

        rebuild_index(blogger, session)

        return "saved"

    except Exception as e:

        print(f"  Error saving: {e}")

        return False





def main():

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print(f"{'=' * 60}")

    print(f"  Weibo Monitor - Started at {now_str}")

    if WEIBO_COOKIE:

        print(f"  Cookie: configured ({len(WEIBO_COOKIE)} chars)")

        has_sub = "SUB=" in WEIBO_COOKIE

        print(f"  Has SUB: {has_sub}")

        has_xsrf = "XSRF-TOKEN=" in WEIBO_COOKIE

        print(f"  Has XSRF-TOKEN: {has_xsrf}")

    else:

        print("  ⚠ No WEIBO_COOKIE set!")

    print(f"{'=' * 60}")



    print("\n  Building weibo.com session...")

    session = make_session()

    if session is None:

        print("  No cookie, cannot login")

        return



    any_saved = False
    any_failed = False

    for blogger in BLOGGERS:

        print(f"\nProcessing: {blogger['name']} (UID: {blogger['uid']})")

        print(f"{'- ' * 30}")

        r = process_blogger(blogger, session)
        if r == "saved":
            any_saved = True
        elif r == "failed":
            any_failed = True



    # 补建缺失的置顶索引（首次启用或新增博主时生效）

    for blogger in BLOGGERS:

        if not os.path.exists(os.path.join(blogger["dir"], INDEX_FILENAME)):

            rebuild_index(blogger, session)

    # 每轮补检若干条链接，供索引显示「原帖已删」

    sweep_link_status(session)

    print(f"\n{'=' * 60}")

    print(f"  Finished at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    if any_saved:

        print("  New posts were saved!")

    else:

        print("  No new posts found.")
    if any_failed and not any_saved:
        print("  ALL FETCHES FAILED - cookie likely expired or API blocked. Exiting 1.")
        sys.exit(1)

    print(f"{'=' * 60}")





if __name__ == "__main__":

    main()

