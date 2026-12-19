"""Run a sample-schema SQL generation from the command line."""

import argparse
import sys

from .config import load_config
from .clarification import process_question
from .errors import DataError
from .sql_generator import GenerationError, SAMPLE_SALES_SCHEMA


def main() -> int:
    parser = argparse.ArgumentParser(description="根据样例销售表结构将中文问题转换为 SQL")
    parser.add_argument("question", help="中文数据分析问题")
    args = parser.parse_args()
    try:
        config = load_config()
        answers = {}
        while True:
            result = process_question(
                args.question, SAMPLE_SALES_SCHEMA, answers=answers,
                endpoint=config["DATATALK_LLM_ENDPOINT"],
                model=config["DATATALK_LLM_MODEL"],
                api_key=config["DATATALK_LLM_API_KEY"],
            )
            if result["status"] != "clarification_required":
                break
            print(result["question"])
            options = list(result["options"].items())
            for number, (_, label) in enumerate(options, 1):
                print(f"{number}. {label}")
            while True:
                choice = input("请输入选项编号：").strip()
                if choice.isdigit() and 1 <= int(choice) <= len(options):
                    answers[result["id"]] = options[int(choice) - 1][0]
                    break
                print("选项无效，请重新输入。")
    except (DataError, GenerationError, ValueError, OSError, UnicodeError) as exc:
        print(f"生成失败：{exc}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\n已取消。", file=sys.stderr)
        return 1
    print("生成的 SQL（执行前必须经过安全校验）：")
    print(result["sql"])
    if result["message"]:
        print(f"说明：{result['message']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
