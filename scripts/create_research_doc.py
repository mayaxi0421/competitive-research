#!/usr/bin/env python3
"""
Create a competitive research Feishu document.

MODE: detail (default)
  每页一行，左=截图，右=分析。支持 --pages-per-row N，每行并排 N 组截图+分析。
  Usage:
    python create_research_doc.py \\
      --title "竞品调研 - Linear - 2026-04-10" \\
      --pages '[{"name":"Home","url":"...","screenshot":"linear_home.png","analysis":"..."}]' \\
      --pages-per-row 2

MODE: comparison
  多竞品横向对比。生成截图画廊 + 维度对比表。
  Usage:
    python create_research_doc.py \\
      --mode comparison \\
      --title "竞品对比 - 项目管理工具 - 2026-04-10" \\
      --competitors '[{"name":"Linear","url":"...","pages":[{"name":"Home","screenshot":"linear_home.png"}],"analysis":"## 功能分析\\n..."}]'
"""

import json
import subprocess
import sys
import argparse
import os
import re
import time
import tempfile
from pathlib import Path
from math import ceil

try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

SCREENSHOTS_DIR = Path(os.path.expanduser("~/competitive-research/output"))
MAX_UPLOAD_SIZE = 900 * 1024  # 900KB — safe limit for upload_all API

DIMENSIONS = ["功能分析", "交互分析", "视觉/UI 分析", "设计亮点与不足"]


# ─────────────────────────────────────────────
# Core helpers
# ─────────────────────────────────────────────

def run_cli(*args, cwd=None, retries=2):
    cmd = ["lark-cli"] + list(args)
    for attempt in range(retries + 1):
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
        out, err = result.stdout.strip(), result.stderr.strip()
        try:
            parsed = json.loads(out)
        except Exception:
            try:
                parsed = json.loads(err)
            except Exception:
                parsed = {}
        if not parsed:
            parsed = {"_raw": out, "_stderr": err, "_rc": result.returncode}

        err_type = (parsed.get("error") or {}).get("type", "")
        if err_type == "network" and attempt < retries:
            print(f"  ⚠️  网络错误，重试 {attempt+2}/{retries+1}...")
            time.sleep(2)
            continue
        return parsed
    return parsed


def optimize_image(image_path):
    """Resize if over MAX_UPLOAD_SIZE. Returns (path, is_temp)."""
    image_path = Path(image_path)
    if image_path.stat().st_size <= MAX_UPLOAD_SIZE:
        return image_path, False
    if not PIL_AVAILABLE:
        print(f"  ⚠️  PIL 未安装，无法压缩 {image_path.name}")
        return image_path, False
    img = Image.open(image_path)
    w, h = img.size
    for scale in [0.75, 0.5, 0.4, 0.3]:
        nw, nh = int(w * scale), int(h * scale)
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False,
                                          prefix=f"{image_path.stem}_opt_")
        img.resize((nw, nh), Image.LANCZOS).save(tmp.name, optimize=True)
        tmp.close()
        if Path(tmp.name).stat().st_size <= MAX_UPLOAD_SIZE:
            print(f"  📐 压缩: {image_path.name} → {int(scale*100)}% "
                  f"({Path(tmp.name).stat().st_size//1024}KB)")
            return Path(tmp.name), True
        os.unlink(tmp.name)
    return image_path, False


def create_feishu_doc(title, markdown_content):
    """Create a new Feishu doc, return (doc_id, doc_url)."""
    r = run_cli("docs", "+create", "--title", title, "--markdown", markdown_content)
    data = r.get("data", {})
    doc_id = data.get("doc_id") or data.get("document", {}).get("document_id") or ""
    doc_url = (data.get("doc_url") or data.get("url")
               or data.get("document", {}).get("url") or "")
    if not doc_id:
        raise RuntimeError(f"文档创建失败: {r}")
    if not doc_url:
        doc_url = f"https://www.feishu.cn/docx/{doc_id}"
    print(f"✅ 文档: {doc_id}  {doc_url}")
    return doc_id, doc_url


def get_all_cells(doc_id, table_index=0):
    """Return flat ordered list of cell block_ids for the Nth table (0-indexed)."""
    r = run_cli("api", "GET",
                f"/open-apis/docx/v1/documents/{doc_id}/blocks",
                "--params", json.dumps({"page_size": 200}))
    items = r.get("data", {}).get("items", [])
    tables = [b for b in items if b.get("block_type") == 31]
    if table_index >= len(tables):
        raise RuntimeError(f"找不到第 {table_index} 个表格（共 {len(tables)} 个）")
    table_id = tables[table_index]["block_id"]
    return [b["block_id"] for b in items
            if b.get("block_type") == 32 and b.get("parent_id") == table_id]


def embed_image_in_cell(doc_id, cell_id, image_path):
    """Upload and embed screenshot into a specific table cell."""
    image_path = Path(image_path)
    if not image_path.exists():
        raise FileNotFoundError(f"截图不存在: {image_path}")
    upload_path, is_temp = optimize_image(image_path)
    size = upload_path.stat().st_size
    try:
        # Step 1: create empty image block in cell
        r = run_cli("api", "POST",
                    f"/open-apis/docx/v1/documents/{doc_id}/blocks/{cell_id}/children",
                    "--data", json.dumps({
                        "children": [{"block_type": 27, "image": {}}],
                        "index": 0
                    }))
        if r.get("code") != 0:
            raise RuntimeError(f"创建图片块失败: {r}")
        img_block_id = r["data"]["children"][0]["block_id"]

        # Step 2: upload with parent_node = that image block
        file_token = None
        for attempt in range(3):
            r = run_cli("api", "POST", "/open-apis/drive/v1/medias/upload_all",
                        "--data", json.dumps({
                            "file_name": upload_path.name,
                            "parent_type": "docx_image",
                            "parent_node": img_block_id,
                            "size": size
                        }),
                        "--file", f"./{upload_path.name}",
                        cwd=str(upload_path.parent))
            if r.get("code") == 0:
                file_token = r["data"]["file_token"]
                break
            if (r.get("error") or {}).get("type") == "network" and attempt < 2:
                print(f"  ⚠️  上传重试 {attempt+2}/3...")
                time.sleep(2)
            else:
                raise RuntimeError(f"上传失败: {r}")

        # Step 3: bind token to image block
        r = run_cli("api", "PATCH",
                    f"/open-apis/docx/v1/documents/{doc_id}/blocks/batch_update",
                    "--data", json.dumps({
                        "requests": [{"block_id": img_block_id,
                                      "replace_image": {"token": file_token}}]
                    }))
        if r.get("code") != 0:
            raise RuntimeError(f"绑定 token 失败: {r}")
        print(f"  ✅ 截图: {image_path.name}")
    finally:
        if is_temp:
            try:
                os.unlink(str(upload_path))
            except Exception:
                pass


def write_text_to_cell(doc_id, cell_id, blocks, clear=True):
    """Write a list of block dicts to a cell, optionally clearing existing content."""
    if clear:
        r = run_cli("api", "GET",
                    f"/open-apis/docx/v1/documents/{doc_id}/blocks/{cell_id}/children",
                    "--params", json.dumps({"page_size": 50}))
        old = [b["block_id"] for b in r.get("data", {}).get("items", [])]
        if old:
            run_cli("api", "DELETE",
                    f"/open-apis/docx/v1/documents/{doc_id}/blocks/batch_delete",
                    "--data", json.dumps({"block_ids": old}))
    for i in range(0, len(blocks), 50):
        batch = blocks[i:i+50]
        r = run_cli("api", "POST",
                    f"/open-apis/docx/v1/documents/{doc_id}/blocks/{cell_id}/children",
                    "--data", json.dumps({"children": batch, "index": i}))
        if r.get("code") != 0:
            print(f"  ⚠️  写入部分内容失败: {str(r)[:80]}")


def markdown_to_blocks(text):
    """Convert Markdown text to Feishu block dicts."""
    blocks = []
    for line in text.strip().split("\n"):
        line = line.rstrip()
        if not line:
            blocks.append({"block_type": 2,
                            "text": {"elements": [{"text_run": {"content": ""}}], "style": {}}})
        elif line.startswith("## "):
            blocks.append({"block_type": 4,
                            "heading2": {"elements": [{"text_run": {"content": line[3:]}}], "style": {}}})
        elif line.startswith("### "):
            blocks.append({"block_type": 5,
                            "heading3": {"elements": [{"text_run": {"content": line[4:]}}], "style": {}}})
        elif line.startswith("- ") or line.startswith("* "):
            blocks.append({"block_type": 12,
                            "bullet": {"elements": [{"text_run": {"content": line[2:]}}], "style": {}}})
        else:
            blocks.append({"block_type": 2,
                            "text": {"elements": [{"text_run": {"content": line}}], "style": {}}})
    return blocks


def parse_dimension(analysis_text, dimension):
    """Extract one dimension section from a full analysis markdown."""
    pattern = rf"##\s*{re.escape(dimension)}\s*\n(.*?)(?=\n##\s|\Z)"
    m = re.search(pattern, analysis_text, re.DOTALL)
    return m.group(1).strip() if m else ""


# ─────────────────────────────────────────────
# MODE A: detail  (1 or N pages per row)
# ─────────────────────────────────────────────

def run_detail_mode(title, pages, pages_per_row, screenshots_dir):
    n = pages_per_row
    cols = n * 2  # screenshot + analysis per group
    total_rows = ceil(len(pages) / n)

    # Build skeleton markdown table
    header_cols = " | ".join(["截图 | 分析"] * n)
    sep_cols = " | ".join(["------|------"] * n)
    md_rows = [f"| {header_cols} |", f"|{sep_cols}|"]
    for row_i in range(total_rows):
        row_pages = pages[row_i * n: (row_i + 1) * n]
        cells_md = []
        for p in row_pages:
            cells_md += ["—", f"**{p['name']}**"]
        # pad if last row is short
        while len(cells_md) < cols:
            cells_md += [" ", " "]
        md_rows.append("| " + " | ".join(cells_md) + " |")

    full_md = f"# {title}\n\n" + "\n".join(md_rows)
    doc_id, doc_url = create_feishu_doc(title, full_md)

    all_cells = get_all_cells(doc_id)
    # Skip header row (cols cells)
    data_cells = all_cells[cols:]

    for row_i in range(total_rows):
        row_pages = pages[row_i * n: (row_i + 1) * n]
        row_cells = data_cells[row_i * cols: (row_i + 1) * cols]
        for col_i, page in enumerate(row_pages):
            img_cell = row_cells[col_i * 2]
            txt_cell = row_cells[col_i * 2 + 1]
            print(f"\n📋 [{row_i+1}/{total_rows}, {col_i+1}/{n}] {page['name']}")
            try:
                embed_image_in_cell(doc_id, img_cell, screenshots_dir / page["screenshot"])
            except Exception as e:
                print(f"  ❌ 截图失败: {e}")
            header_blocks = [
                {"block_type": 4,
                 "heading2": {"elements": [{"text_run": {"content": page["name"]}}], "style": {}}},
                {"block_type": 2,
                 "text": {"elements": [{"text_run": {"content": page.get("url", ""),
                                                      "text_element_style": {"inline_code": True}}}],
                          "style": {}}}
            ]
            analysis_blocks = markdown_to_blocks(page.get("analysis", "（暂无分析）"))
            try:
                write_text_to_cell(doc_id, txt_cell, header_blocks + analysis_blocks)
                print(f"  ✅ 分析写入")
            except Exception as e:
                print(f"  ❌ 分析写入失败: {e}")

    return doc_id, doc_url


# ─────────────────────────────────────────────
# MODE B: comparison  (multi-competitor tables)
# ─────────────────────────────────────────────

def run_comparison_mode(title, competitors, screenshots_dir):
    n = len(competitors)  # number of competitors

    # Collect all unique page names in order
    all_page_names = []
    seen = set()
    for comp in competitors:
        for p in comp.get("pages", []):
            pname = p["name"]
            if pname not in seen:
                all_page_names.append(pname)
                seen.add(pname)

    # ── Build skeleton markdown ──────────────────────────────
    comp_names = [c["name"] for c in competitors]

    # Table 1: screenshot gallery
    #   Row 0 (header): 页面 | C1 | C2 | ...
    #   Row i: page_name | img_placeholder | ...
    t1_header = "| 页面 | " + " | ".join(comp_names) + " |"
    t1_sep    = "|------|" + "|".join(["------"] * n) + "|"
    t1_rows   = [t1_header, t1_sep]
    for pname in all_page_names:
        t1_rows.append("| " + pname + " | " + " | ".join(["—"] * n) + " |")

    # Table 2: dimension comparison
    #   Row 0 (header): 分析维度 | C1 | C2 | ...
    #   Row i: dimension | text | ...
    t2_header = "| 分析维度 | " + " | ".join(comp_names) + " |"
    t2_sep    = "|------|" + "|".join(["------"] * n) + "|"
    t2_rows   = [t2_header, t2_sep]
    for dim in DIMENSIONS:
        t2_rows.append("| " + dim + " | " + " | ".join(["…"] * n) + " |")

    full_md = (f"# {title}\n\n"
               f"## 截图画廊\n\n" + "\n".join(t1_rows) + "\n\n"
               f"## 维度对比\n\n" + "\n".join(t2_rows))

    doc_id, doc_url = create_feishu_doc(title, full_md)

    # ── Gallery table (table index 0) ────────────────────────
    gallery_cells = get_all_cells(doc_id, table_index=0)
    # Skip header row: (1 + n) cols
    gallery_cols = 1 + n
    gallery_data = gallery_cells[gallery_cols:]

    for row_i, pname in enumerate(all_page_names):
        row_cells = gallery_data[row_i * gallery_cols: (row_i + 1) * gallery_cols]
        # row_cells[0] = page name cell (already has text from markdown)
        print(f"\n🖼  画廊行 [{row_i+1}/{len(all_page_names)}] {pname}")
        for col_i, comp in enumerate(competitors):
            cell_id = row_cells[1 + col_i]
            page_match = next((p for p in comp.get("pages", []) if p["name"] == pname), None)
            if page_match:
                try:
                    embed_image_in_cell(doc_id, cell_id,
                                        screenshots_dir / page_match["screenshot"])
                except Exception as e:
                    print(f"  ❌ {comp['name']} 截图失败: {e}")
            else:
                # Clear placeholder for missing competitor page
                write_text_to_cell(doc_id, cell_id,
                                   [{"block_type": 2,
                                     "text": {"elements": [{"text_run": {"content": "—"}}],
                                              "style": {}}}])

    # ── Dimension table (table index 1) ──────────────────────
    dim_cells = get_all_cells(doc_id, table_index=1)
    dim_cols = 1 + n
    dim_data = dim_cells[dim_cols:]  # skip header row

    for row_i, dim in enumerate(DIMENSIONS):
        row_cells = dim_data[row_i * dim_cols: (row_i + 1) * dim_cols]
        # row_cells[0] = dimension name cell (already set)
        print(f"\n📝 维度 [{row_i+1}/{len(DIMENSIONS)}] {dim}")
        for col_i, comp in enumerate(competitors):
            cell_id = row_cells[1 + col_i]
            dim_text = parse_dimension(comp.get("analysis", ""), dim)
            if not dim_text:
                dim_text = comp.get("analysis", "（暂无分析）")
            blocks = [
                {"block_type": 4,
                 "heading2": {"elements": [{"text_run": {"content": comp["name"]}}], "style": {}}},
            ] + markdown_to_blocks(dim_text)
            try:
                write_text_to_cell(doc_id, cell_id, blocks)
                print(f"  ✅ {comp['name']}")
            except Exception as e:
                print(f"  ❌ {comp['name']} 写入失败: {e}")

    return doc_id, doc_url


# ─────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="竞品调研文档生成器")
    parser.add_argument("--title", required=True)
    parser.add_argument("--mode", default="detail", choices=["detail", "comparison"],
                        help="detail=单竞品多页面, comparison=多竞品对比")
    # detail mode
    parser.add_argument("--pages", help="JSON array [{name,url,screenshot,analysis}]")
    parser.add_argument("--pages-per-row", type=int, default=1,
                        help="每行并排几组截图+分析（detail模式，默认1）")
    # comparison mode
    parser.add_argument("--competitors",
                        help="JSON array [{name,url,pages:[{name,screenshot}],analysis}]")
    parser.add_argument("--screenshots-dir", default=str(SCREENSHOTS_DIR))
    args = parser.parse_args()

    screenshots_dir = Path(os.path.expanduser(args.screenshots_dir))
    print(f"\n🚀 模式: {args.mode}  标题: {args.title}")

    if args.mode == "detail":
        if not args.pages:
            parser.error("--pages 在 detail 模式下必填")
        pages = json.loads(args.pages)
        print(f"📄 {len(pages)} 个页面, {args.pages_per_row} 列/行\n")
        doc_id, doc_url = run_detail_mode(args.title, pages, args.pages_per_row, screenshots_dir)

    else:  # comparison
        if not args.competitors:
            parser.error("--competitors 在 comparison 模式下必填")
        competitors = json.loads(args.competitors)
        print(f"🏢 {len(competitors)} 个竞品\n")
        doc_id, doc_url = run_comparison_mode(args.title, competitors, screenshots_dir)

    print(f"\n✅ 文档生成完成!")
    print(f"🔗 {doc_url}")
    print(json.dumps({"ok": True, "doc_id": doc_id, "doc_url": doc_url}, ensure_ascii=False))


if __name__ == "__main__":
    main()
