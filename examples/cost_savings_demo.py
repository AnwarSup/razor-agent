"""Cost-savings demonstration example."""
import os
from razor.observability.bench import RazorBench

BASE_URL = os.environ.get("RAZOR_BASE_URL", "http://127.0.0.1:8787")


def main() -> None:
    bench = RazorBench()
    # rank providers for summarization tasks
    ranks = bench.rank(task_type="summarization", limit=5)
    print("Top providers for summarization:")
    for r in ranks:
        print(f"  {r['provider']}/{r['model']} "
              f"success={r['success_rate']:.0%} "
              f"cost=${r['avg_cost']:.4f} "
              f"latency={r['avg_latency']:.0f}ms")


if __name__ == "__main__":
    main()
