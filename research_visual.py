"""Create an offline observation sheet from two local raster originals."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from research import write_report

LIMIT = 10 * 1024 * 1024


def image_material(path, label, source):
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError(f"{path.name}: 单张图片最多 10 MiB")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        media = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        media = "image/jpeg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        media = "image/webp"
    else:
        raise ValueError(f"{path.name}: 需要 PNG、JPEG 或 WebP 原件")
    if source:
        parsed = urlsplit(source)
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("原件入口需要不含账号凭据的 HTTPS URL")
    return {
        "file": path.name, "label": label or path.name, "source": source,
        "sha256": hashlib.sha256(data).hexdigest(), "media": media,
        "data": base64.b64encode(data).decode("ascii"),
    }


def verified_material(path, entry):
    image = image_material(path, entry["label"], entry["source"])
    if image["sha256"] != entry["sha256"]:
        raise ValueError(f"{path.name}: 原件字节与观察记录不一致")
    return image


def render(record, images):
    data = json.dumps({**record, "images": images}, ensure_ascii=True).replace("<", "\\u003c")
    template = Path(__file__).with_name("research_visual.html").read_text(encoding="utf-8")
    return template.replace("<!--VU_VISUAL_INPUT-->", data)


def main(argv):
    if argv[:1] == ["discover"]:
        from research_visual_discover import main as discover_command

        return discover_command(argv[1:])
    parser = argparse.ArgumentParser(prog="research.py visual", description="在本机并置或同坐标观察两份视觉材料。")
    parser.add_argument("left", type=Path)
    parser.add_argument("right", type=Path)
    parser.add_argument("--title", default="视觉观察")
    parser.add_argument("--left-label")
    parser.add_argument("--right-label")
    parser.add_argument("--left-source")
    parser.add_argument("--right-source")
    parser.add_argument("--intent", help="本次想观察的差异")
    parser.add_argument("--aligned", help="两张图共用坐标的依据，留空则并置")
    parser.add_argument("--reopen", type=Path, help="恢复浏览器导出的视觉观察 JSON，原件须通过摘要核对")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.reopen:
            record = json.loads(args.reopen.read_text(encoding="utf-8-sig"))
            if record["schema"] != "vu.visual.v1" or len(record["originals"]) != 2:
                raise ValueError("观察记录格式无效")
            images = [verified_material(path, entry)
                      for path, entry in zip((args.left, args.right), record["originals"])]
        else:
            images = [
                image_material(args.left, args.left_label, args.left_source),
                image_material(args.right, args.right_label, args.right_source),
            ]
            record = {"schema": "vu.visual.v1", "title": args.title, "intent": args.intent,
                      "alignment_reason": args.aligned, "view": "split", "percent": 50, "note": ""}
        record["originals"] = [{k: v for k, v in image.items() if k != "data"} for image in images]
        document = render(record, images)
        write_report(document, args.output)
    except (OSError, TypeError, ValueError, KeyError, AttributeError) as error:
        parser.exit(1, f"视觉观察无法生成：{error}\n")


if __name__ == "__main__":
    import sys

    main(sys.argv[1:])
