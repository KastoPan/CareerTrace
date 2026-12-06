import argparse
import asyncio
from pathlib import Path

from app.core.config import get_settings
from app.evaluation.cli import load_samples
from app.evaluation.metrics import summarize
from app.evaluation.models import EvaluationResult
from app.evaluation.reporting import write_comparison_outputs
from app.evaluation.runner import run_sample

VARIANTS = ("single", "four_agent")


async def execute(dataset: Path, output_dir: Path, limit: int | None = None) -> None:
    samples = load_samples(dataset)
    if limit is not None:
        samples = samples[:limit]
    if not samples:
        raise ValueError("Evaluation dataset is empty")

    settings = get_settings()
    results: dict[str, list[EvaluationResult]] = {variant: [] for variant in VARIANTS}
    total_runs = len(samples) * len(VARIANTS)
    completed_runs = 0

    for sample in samples:
        for variant in VARIANTS:
            completed_runs += 1
            print(
                f"[{completed_runs}/{total_runs}] {sample.sample_id} -> {variant}",
                flush=True,
            )
            result = await run_sample(sample=sample, variant=variant, settings=settings)
            results[variant].append(result)
            if result.status == "failed":
                print(f"  failed: {result.error}", flush=True)

    summaries = {
        variant: summarize(variant=variant, samples=samples, results=variant_results)
        for variant, variant_results in results.items()
    }
    write_comparison_outputs(
        output_dir=output_dir,
        samples=samples,
        results=results,
        summaries=summaries,
    )
    print(f"Done. Open {output_dir / 'comparison.md'}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare the Single-Agent baseline with the full Multi-Agent system"
    )
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Only run the first N samples (useful for a paid smoke test)",
    )
    args = parser.parse_args()
    asyncio.run(execute(args.dataset, args.output_dir, args.limit))


if __name__ == "__main__":
    main()
