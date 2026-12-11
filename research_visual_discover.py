"""Retrieve a likely source image before exploring its documented relationships."""

import argparse
import base64
import json
from pathlib import Path

from research_visual import image_material, write_report

MAX_SIDE = 960
MAX_ITEMS = 32
MAX_EMBEDDED = 56 * 1024 * 1024
MIN_INLIERS = 10


def features(cv, np, sift, image):
    gray = cv.imdecode(np.frombuffer(base64.b64decode(image["data"]), dtype=np.uint8), cv.IMREAD_GRAYSCALE)
    if gray is None:
        raise ValueError(f"{image['file']}: 无法解码")
    height, width = gray.shape
    if max(height, width) > MAX_SIDE:
        ratio = MAX_SIDE / max(height, width)
        gray = cv.resize(gray, (max(1, round(width * ratio)), max(1, round(height * ratio))), interpolation=cv.INTER_AREA)
    points, descriptions = sift.detectAndCompute(gray, None)
    return gray.shape, points, descriptions


def correspondence(cv, np, matcher, query, target):
    (qh, qw), query_points, query_description = query
    (th, tw), target_points, target_description = target
    if query_description is None or target_description is None or len(target_description) < 2:
        return {"inliers": 0, "reason": "可用纹理不足"}
    neighbors = matcher.knnMatch(query_description, target_description, k=2)
    good = [pair[0] for pair in neighbors if len(pair) == 2 and pair[0].distance < .75 * pair[1].distance]
    if len(good) < MIN_INLIERS:
        return {"inliers": 0, "pairs": len(good), "reason": "具有辨识度的配对点不足"}
    origin = np.array([query_points[m.queryIdx].pt for m in good], dtype=np.float32)
    destination = np.array([target_points[m.trainIdx].pt for m in good], dtype=np.float32)
    matrix, mask = cv.findHomography(origin, destination, cv.RANSAC, 4)
    if matrix is None or mask is None:
        return {"inliers": 0, "pairs": len(good), "reason": "配对点无法形成一致的位置关系"}
    inliers = int(mask.sum())
    hull = cv.convexHull(origin[mask.ravel().astype(bool)])
    coverage = cv.contourArea(hull) / (qw * qh)
    result = {"inliers": inliers, "pairs": len(good), "coverage": round(coverage, 3)}
    if inliers < MIN_INLIERS or inliers / len(good) < .45 or coverage < .05:
        return {**result, "reason": "一致点不足或集中于很小的区域"}
    corners = np.float32([[[0, 0]], [[qw, 0]], [[qw, qh]], [[0, qh]]])
    outline = cv.perspectiveTransform(corners, matrix).reshape(4, 2)
    area = abs(cv.contourArea(outline)) / (tw * th)
    normal = outline / np.float32([tw, th])
    if (not np.all(np.isfinite(normal)) or not cv.isContourConvex(outline)
            or not .003 < area < 1.25 or not np.all((-.12 <= normal) & (normal <= 1.12))):
        return {**result, "reason": "投影区域超出可解释的边界"}
    return {**result, "position": normal.round(4).tolist()}


def associations(records, anchor):
    result = []
    for item in records:
        if item["id"] == anchor["id"]:
            continue
        if anchor.get("work") and item.get("work") == anchor["work"]:
            reason = "同一图式的馆藏印本"
        elif anchor.get("series") and item.get("series") == anchor["series"]:
            reason = "图像库记录为同一系列"
        elif anchor.get("motif") and item.get("motif") == anchor["motif"]:
            reason = "人工登记的创作问题：" + anchor["motif"]
        else:
            continue
        result.append({"id": item["id"], "basis": reason})
    return result


def run(query_path, manifest_path):
    try:
        import cv2 as cv
        import numpy as np
    except ImportError as error:
        raise ValueError("请先安装研究所需的可选依赖：opencv-python-headless 与 numpy") from error
    entries = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_ITEMS:
        raise ValueError(f"图像库需要 1 至 {MAX_ITEMS} 条记录")
    ids = [entry["id"] for entry in entries]
    if len(set(ids)) != len(ids) or any(not isinstance(x, str) or not x for x in ids):
        raise ValueError("图像库需要唯一的字符串 id")
    query = image_material(query_path, "输入局部", None)
    sift = cv.SIFT_create(nfeatures=2200)
    matcher = cv.BFMatcher(cv.NORM_L2)
    probe = features(cv, np, sift, query)
    images, matches = {}, []
    embedded_length = len(query["data"])
    for entry in entries:
        path = manifest_path.parent / entry["file"]
        original = image_material(path, entry["title"], entry.get("source"))
        embedded_length += len(original["data"])
        if embedded_length > MAX_EMBEDDED:
            raise ValueError("图像库图像总量过大，请选择本轮相关原件")
        if entry.get("sha256") and entry["sha256"] != original["sha256"]:
            raise ValueError(f"{path.name}: 原件摘要和图像库不符")
        images[entry["id"]] = {**original, **{k: entry[k] for k in ("artist", "date", "credit", "rights", "reading") if k in entry}}
        match = correspondence(cv, np, matcher, probe, features(cv, np, sift, original))
        matches.append({"id": entry["id"], "sha256": original["sha256"], **match})
    matches.sort(key=lambda match: ("position" in match, match["inliers"]), reverse=True)
    confirmed = next((match for match in matches if "position" in match), None)
    matched_ids = {match["id"] for match in matches if "position" in match}
    neighbors = {entry["id"]: associations(entries, entry) for entry in entries if entry["id"] in matched_ids}
    related = neighbors[confirmed["id"]] if confirmed else []
    proof = {
        "schema": "vu.visual-discovery.v1", "method": "OpenCV SIFT, BFMatcher, RANSAC homography",
        "opencv": cv.__version__, "query": {k: v for k, v in query.items() if k != "data"},
        "candidates": matches, "anchor": confirmed["id"] if confirmed else None, "related": related,
    }
    return proof, {**proof, "original": query, "images": images, "neighbors": neighbors}


def main(argv):
    parser = argparse.ArgumentParser(prog="research.py visual discover", description="从一张图像局部寻找可能的原作和有依据的创作参照。")
    parser.add_argument("image", type=Path)
    parser.add_argument("--library", required=True, type=Path, help="含本机原件路径的图像库 JSON")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.evidence and args.evidence.resolve() == args.output.resolve():
            raise ValueError("观察稿和证据需写入不同文件")
        for path in (args.output, args.evidence):
            if path and path.exists():
                raise ValueError(f"{path.name}: 输出已存在")
        proof, rendered = run(args.image, args.library)
        data = json.dumps(rendered, ensure_ascii=True).replace("<", "\\u003c")
        template = Path(__file__).with_name("research_visual_discover.html").read_text(encoding="utf-8")
        write_report(template.replace("<!--VU_DISCOVERY_INPUT-->", data), args.output)
        if args.evidence:
            write_report(json.dumps(proof, ensure_ascii=False, indent=2) + "\n", args.evidence)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        parser.exit(1, f"原件发现未生成：{error}\n")


if __name__ == "__main__":
    import sys

    main(sys.argv[1:])
