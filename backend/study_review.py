"""生成离线人工阅读页，不执行模型文本，不推断人工评分。"""
import argparse
import json
from html import escape
from pathlib import Path

from study_audit import audit

STYLE = """
:root{font:16px/1.7 system-ui;color:#182e40;background:#f2f5f7}
body{max-width:1180px;margin:0 auto;padding:2vw}
article,header{background:white;border:1px solid #d9e1e7;border-radius:12px;padding:1.5em;margin:1em 0}
h1,h2,h3{line-height:1.35;margin:.3em 0 .6em}h3,a,summary{color:#05665d}
nav{display:flex;flex-wrap:wrap;gap:.4em}nav a{background:#eaf4f2;padding:.2em .6em;border-radius:5px}
summary{cursor:pointer;font-weight:600}details{padding:1em 0}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:1em}
pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere;margin:0}
aside{border-left:4px solid #12847e;padding:.5em 1em;background:#eff8f6}
@media print{article{break-before:page}nav{display:none}}
"""
LABELS = {"booking": "设备预约", "market": "二手交易", "grades": "成绩管理",
          "requirements": "需求", "planning": "规划"}


def display(data: dict) -> str:
    """结构化结果中的所有自由文本仅作为纯文本展示。"""
    if "items" in data:
        text = "\n\n".join(f"{item['id']}　{item['text']}" for item in data["items"])
    else:
        text = json.dumps(data, ensure_ascii=False, indent=2)
    return "<pre>" + escape(text) + "</pre>"


def render(rows: dict, rubric: str, complete: bool) -> str:
    """每组先核对最终结果，再逐条查看同源原稿及复核依据。"""
    criteria = {}
    for line in rubric.splitlines():
        if line.startswith("| ") and "/" in line.split("|")[1]:
            key, *items = (c.strip() for c in line.strip("|").split("|"))
            criteria[key] = "".join(f"<li>R{i}　{escape(v)}</li>" for i, v in enumerate(items, 1))
    links, cards = [], []
    for i, (key, row) in enumerate(sorted(rows.items()), 1):
        case, task, n, group = key.split("/")
        title = f"{LABELS[case]} · {LABELS[task]} {n} · {group}"
        links.append(f'<a href="#r{i}">{title}</a>')
        extra = ""
        if row["review"]:
            extra = ("<details><summary>第二步　展开原稿与复核意见</summary><section>"
                     f'<div><h3>共享原稿</h3>{display(row["draft"])}</div>'
                     f'<div><h3>复核意见</h3>{display(row["review"])}</div></section></details>')
        cards.append(f'''<article id="r{i}"><a href="#index">返回索引</a>
<h2>{title}</h2><small>{escape(key)}</small><aside>{escape(row["input"])}</aside>
<section><div><h3>必需条目</h3><ul>{criteria[case+"/"+task]}</ul></div>
<div><h3>最终结果</h3>{display(row["final"])}</div></section>{extra}</article>''')
    status = "完整批次 · 在 checks.json 逐项填写" if complete else "阶段材料 · 批次尚未完成"
    rules = rubric.split("已知风险", 1)[1]
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>8.6 人工核验</title><style>{STYLE}</style><body><header id="index">
<h1>8.6 人工核验 · {len(rows)} 份有效结果</h1><b>{status}</b>
<p>先核对每组 R1～R5，再展开原稿与意见。A 为原稿，B 为同角色自审，C 为跨角色复核。
本页仅供阅读，不保存评分。失败和未完成的结果不在此页打分。</p>
<details><summary>缺陷、误报与编辑时间的判定</summary><pre>已知风险{escape(rules)}</pre></details>
<nav>{"".join(links)}</nav></header>{"".join(cards)}</body></html>
'''


def main(folder: Path) -> None:
    rows = {}
    result = audit(folder, reviewed=rows)
    count = result["physical"]["attempts"]
    html = render(rows, (folder / "rubric.md").read_text(), result["finished_pairs"] == 18)
    with (folder / f"review-{count}.html").open("x", encoding="utf-8") as stream:
        stream.write(html)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    main(parser.parse_args().folder)
