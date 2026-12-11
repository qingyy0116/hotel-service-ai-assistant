"""用 cases_input.xlsx 的 G 列参考答案评测本地语音识别准确度。

    python -m test.asr_accuracy --limit 3
    python -m test.asr_accuracy --xlsx 语音识别测试用/request_texts.xlsx \
      --wav-dir 语音识别测试用/request_texts_wav --wav-pattern "{idx:03d}_text.wav" \
      --id-col 0 --text-col 1 --source-col 0 --case-col 0 --action-col 0

默认只评测自然语言行（跳过 G 为 JSON 的动作输入），输出控制台汇总与逐条 CSV。
测试数据放在 `语音识别测试用/`，不随仓库提交。
"""
from __future__ import annotations

import argparse
import csv
import statistics
import sys
import time
import unicodedata
from pathlib import Path

import openpyxl

from backend.asr import Qwen3Asr
from backend.service.constants import ROOT

DEFAULT_CONFIG = ROOT / "config.yaml"

DEFAULT_XLSX = ROOT / "语音识别测试用" / "cases_input.xlsx"
DEFAULT_WAV_DIR = ROOT / "语音识别测试用" / "cases_input_wav"
DEFAULT_MODEL = ROOT.parent / "models" / "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25"


def normalize(text: str) -> str:
    """NFKC + 去空白/标点/符号 + 小写，保留字母、数字与中日韩字符。"""
    text = unicodedata.normalize("NFKC", text)
    out = []
    for ch in text:
        if unicodedata.category(ch)[0] in ("Z", "P", "S"):
            continue
        out.append(ch.lower())
    return "".join(out)


def edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb))
            )
        previous = current
    return previous[-1]


def cell(row: tuple, column: int) -> str:
    """读取 1 基列号；0 表示无此列。"""
    if column <= 0 or column > len(row):
        return ""
    value = row[column - 1]
    return "" if value is None else str(value).strip()


def load_cases(xlsx: Path, include_json: bool, args: argparse.Namespace) -> list[dict]:
    workbook = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    sheet = workbook[workbook.sheetnames[0]]
    cases = []
    order = 0
    for row in sheet.iter_rows(min_row=2, values_only=True):
        if not row or all(value is None for value in row):
            continue
        order += 1
        reference = cell(row, args.text_col)
        if not reference:
            continue
        if not include_json and reference.startswith("{"):
            continue
        idx = int(cell(row, args.id_col) or order) if args.id_col else order
        cases.append(
            {
                "idx": idx,
                "source": cell(row, args.source_col).removesuffix(".jsonl"),
                "case_id": cell(row, args.case_col),
                "action": cell(row, args.action_col),
                "reference": reference,
            }
        )
    return cases


def build_engine(args: argparse.Namespace):
    """按 --engine 构建识别器；远程模式不启用本地回退。"""
    if args.engine == "remote":
        from backend.asr import RemoteQwen3Asr
        from backend.config import asr_api_key, load_dotenv_file, load_settings

        load_dotenv_file()
        settings = load_settings(args.config)
        key = asr_api_key(settings)
        if not key:
            raise SystemExit("未找到远程 API Key：请在 .env 中设置 SILICONFLOW_API_KEY")
        remote = settings["asr"]["remote"]
        engine = RemoteQwen3Asr(
            key,
            url=remote["url"],
            model=remote["model"],
            timeout=float(remote["timeout"]),
        )
        return engine, f"remote:{remote['model']}"
    engine = Qwen3Asr(args.model, provider=args.provider, num_threads=args.threads)
    return engine, f"local:{args.provider}"


def run(args: argparse.Namespace) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cases = load_cases(args.xlsx, args.include_json, args)
    if args.limit:
        cases = cases[: args.limit]
    if not cases:
        raise SystemExit("没有可评测的行")

    engine, label = build_engine(args)
    started = time.time()
    provider = engine.warmup()
    print(
        f"引擎 {label} 就绪（provider={provider}，{time.time() - started:.1f}s），共 {len(cases)} 条",
        flush=True,
    )

    results = []
    reference_chars = 0
    total_edits = 0
    exact_matches = 0
    for number, case in enumerate(cases, 1):
        path = args.wav_dir / args.wav_pattern.format(idx=case["idx"])
        hypothesis = ""
        error = ""
        case_started = time.time()
        if not path.exists():
            error = "缺少音频文件"
        else:
            try:
                hypothesis = engine.transcribe(path.read_bytes())
            except Exception as exc:  # noqa: BLE001 - 单条失败不中断评测
                error = str(exc) or type(exc).__name__
        elapsed = time.time() - case_started
        reference = normalize(case["reference"])
        guess = normalize(hypothesis) if not error else ""
        distance = edit_distance(reference, guess) if not error else len(reference)
        cer = distance / max(1, len(reference))
        exact = not error and reference == guess
        reference_chars += len(reference)
        total_edits += distance
        exact_matches += int(exact)
        results.append(
            {
                **case,
                "hypothesis": hypothesis,
                "error": error,
                "distance": distance,
                "reference_len": len(reference),
                "cer": cer,
                "exact": exact,
                "elapsed": elapsed,
            }
        )
        mark = "OK " if exact else "ERR"
        print(
            f"[{number:3d}/{len(cases)}] #{case['idx']:3d} {mark} CER={cer:.3f} {elapsed:.2f}s 参考={case['reference']!r} 识别={(hypothesis or error)!r}",
            flush=True,
        )

    micro_cer = total_edits / max(1, reference_chars)
    macro_cer = statistics.mean(r["cer"] for r in results)
    print("\n=== 汇总 ===")
    print(f"总数 {len(results)}，完全匹配 {exact_matches}（{exact_matches / len(results):.1%}）")
    print(f"CER（字符级，合计）{micro_cer:.3f}；CER（逐条平均）{macro_cer:.3f}")
    latencies = [r["elapsed"] for r in results]
    print(f"单条耗时 平均 {statistics.mean(latencies):.2f}s，最大 {max(latencies):.2f}s")
    print(f"总耗时 {time.time() - started:.1f}s（音频合计 {sum(r['reference_len'] for r in results)} 参考字符）")

    by_source: dict[str, list[dict]] = {}
    for item in results:
        by_source.setdefault(item["source"] or "全部", []).append(item)
    print("\n按来源：")
    print(f"{'来源':<10}{'条数':>6}{'完全匹配':>10}{'CER':>8}")
    for source, items in sorted(by_source.items()):
        edits = sum(i["distance"] for i in items)
        chars = sum(i["reference_len"] for i in items)
        exact = sum(int(i["exact"]) for i in items)
        print(f"{source:<10}{len(items):>6}{exact / len(items):>10.1%}{edits / max(1, chars):>8.3f}")

    print("\n最差 10 条：")
    for item in sorted(results, key=lambda r: r["cer"], reverse=True)[:10]:
        print(
            f"  #{item['idx']} [{item['source']}] CER={item['cer']:.3f} 参考={item['reference']!r} 识别={(item['hypothesis'] or item['error'])!r}"
        )

    if args.csv:
        with open(args.csv, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                ["序号", "来源", "case_id", "动作", "参考文本", "识别文本", "错误", "编辑距离", "参考长度", "CER", "耗时(秒)", "完全匹配"]
            )
            for item in results:
                writer.writerow(
                    [
                        item["idx"],
                        item["source"],
                        item["case_id"],
                        item["action"],
                        item["reference"],
                        item["hypothesis"],
                        item["error"],
                        item["distance"],
                        item["reference_len"],
                        f"{item['cer']:.4f}",
                        f"{item['elapsed']:.2f}",
                        int(item["exact"]),
                    ]
                )
        print(f"\n逐条结果已写入 {args.csv}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX)
    parser.add_argument("--wav-dir", type=Path, default=DEFAULT_WAV_DIR)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--engine", choices=("local", "remote"), default="local", help="识别引擎；remote 读取 config.yaml 与 .env")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="远程模式使用的配置文件")
    parser.add_argument("--provider", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--limit", type=int, default=0, help="只评测前 N 条（0 表示全部）")
    parser.add_argument("--include-json", action="store_true", help="同时评测 G 为 JSON 的动作输入")
    parser.add_argument("--csv", type=Path, default=ROOT / "asr_eval_report.csv")
    parser.add_argument("--no-csv", dest="csv", action="store_const", const=None)
    parser.add_argument(
        "--wav-pattern",
        default="{idx:03d}_input_值.wav",
        help="音频文件名模板，可用 {idx} 占位",
    )
    parser.add_argument("--id-col", type=int, default=1, help="序号列（1 基，0=按行序）")
    parser.add_argument("--text-col", type=int, default=7, help="参考文本列（1 基）")
    parser.add_argument("--source-col", type=int, default=2, help="来源列（0=无）")
    parser.add_argument("--case-col", type=int, default=4, help="case_id 列（0=无）")
    parser.add_argument("--action-col", type=int, default=6, help="动作列（0=无）")
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
