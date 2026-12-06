import argparse
import asyncio
import json
from pathlib import Path

from app.core.config import get_settings
from app.evaluation.metrics import summarize
from app.evaluation.models import EvaluationSample
from app.evaluation.runner import Variant, run_sample


def load_samples(path: Path) -> list[EvaluationSample]:
    samples = []
    for line_number, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            samples.append(EvaluationSample.model_validate_json(line))
        except Exception as exc:
            raise ValueError(f"Invalid sample at line {line_number}: {exc}") from exc
    return samples


async def execute(dataset: Path, output: Path, variant: Variant) -> None:
    samples = load_samples(dataset)
    settings = get_settings()
    results = []
    for sample in samples:
        results.append(await run_sample(sample=sample, variant=variant, settings=settings))
    summary = summarize(variant=variant, samples=samples, results=results)
    payload = {
        "summary": summary.model_dump(mode="json"),
        "results": [result.model_dump(mode="json") for result in results],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run CareerTrace offline evaluation")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--variant",
        choices=["single", "three_agent", "four_agent"],
        required=True,
    )
    args = parser.parse_args()
    asyncio.run(execute(args.dataset, args.output, args.variant))


if __name__ == "__main__":
    main()
