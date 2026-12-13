import os
import numpy as np
import matplotlib.pyplot as plt

OUT_DIR = "docs/figures"
os.makedirs(OUT_DIR, exist_ok=True)

plt.rcParams.update({
    "font.size": 11,
    "axes.titlesize": 12,
    "axes.titleweight": "bold",
    "axes.labelsize": 11,
    "axes.grid": True,
    "grid.alpha": 0.3,
    "figure.dpi": 300,
})


def plot_exp1_scaling():
    nodes = np.array([1, 2, 4, 6])
    rps = np.array([107.37, 155.05, 364.20, 519.48])
    ideal_rps = rps[0] * nodes
    p50 = np.array([991.7, 408.5, 31.7, 31.3])
    p95 = np.array([1699.2, 1844.9, 1220.5, 1085.8])
    p99 = np.array([1912.6, 2209.6, 1676.9, 1735.8])

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.6))

    # Left: Throughput vs Ideal Linear
    ax1.plot(nodes, rps, marker="o", linewidth=2.5, color="#1f77b4", label="Measured AWS Throughput")
    ax1.plot(nodes, ideal_rps, linestyle="--", linewidth=1.8, color="#7f7f7f", label="Ideal Linear Scaling")
    for x, y in zip(nodes, rps):
        speedup = y / rps[0]
        ax1.annotate(f"{y:.1f} rps\n({speedup:.2f}x)", (x, y), textcoords="offset points",
                     xytext=(0, 10), ha="center", fontsize=9, fontweight="bold")
    ax1.set_title("Exp 1A: Horizontal Scaling Throughput (c=100)")
    ax1.set_xlabel("ECS Fargate Tasks (Edge + Worker Pairs)")
    ax1.set_ylabel("Throughput (Requests / sec)")
    ax1.set_xticks(nodes)
    ax1.set_ylim(0, 720)
    ax1.legend(loc="upper left")

    # Right: Latency Reduction
    ax2.plot(nodes, p50, marker="o", linewidth=2.5, color="#2ca02c", label="p50 (Median)")
    ax2.plot(nodes, p95, marker="s", linewidth=2.0, color="#ff7f0e", label="p95")
    ax2.plot(nodes, p99, marker="^", linewidth=2.0, color="#d62728", label="p99")
    for x, y in zip(nodes, p50):
        ax2.annotate(f"{y:.1f} ms", (x, y), textcoords="offset points",
                     xytext=(0, 8), ha="center", fontsize=9, color="#2ca02c", fontweight="bold")
    ax2.set_title("Exp 1B: Edge Ingestion Latency vs. Cluster Size")
    ax2.set_xlabel("ECS Fargate Tasks (Edge + Worker Pairs)")
    ax2.set_ylabel("Latency (ms)")
    ax2.set_xticks(nodes)
    ax2.set_ylim(0, 2500)
    ax2.legend(loc="upper right")

    fig.tight_layout()
    fig.savefig(f"{OUT_DIR}/fig1_horizontal_scaling.png", bbox_inches="tight")
    plt.close(fig)


def plot_exp2_sync_vs_async():
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.6))

    # Left: Normal 200ms SMTP Delay Comparison
    metrics = ["p50 Latency\n(ms)", "Throughput\n(req/s)"]
    async_vals = [67.5, 251.56]
    sync_vals = [232.5, 211.58]
    x = np.arange(len(metrics))
    w = 0.34

    b1 = ax1.bar(x - w / 2, async_vals, w, color="#1f77b4", label="Async Queued (SQS)")
    b2 = ax1.bar(x + w / 2, sync_vals, w, color="#d62728", label="Sync Direct Delivery")
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax1.annotate(f"{h:.1f}", (bar.get_x() + bar.get_width() / 2, h),
                         textcoords="offset points", xytext=(0, 4), ha="center", fontsize=9, fontweight="bold")
    ax1.set_title("Exp 2A: 200 ms Downstream Delay (N=2, c=50)")
    ax1.set_xticks(x)
    ax1.set_xticklabels(metrics)
    ax1.set_ylim(0, 300)
    ax1.legend()

    # Right: Pathological 1,200ms Stall (1s Client Timeout)
    categories = ["Client Success\nRate (%)", "Ghost Deliveries\n(% of Timeouts)"]
    async_stall = [99.92, 0.0]
    sync_stall = [0.0, 100.0]
    x2 = np.arange(len(categories))

    b3 = ax2.bar(x2 - w / 2, async_stall, w, color="#2ca02c", label="Async Queued (3,673 / 3,676)")
    b4 = ax2.bar(x2 + w / 2, sync_stall, w, color="#d62728", label="Sync Direct (0 / 750 OK, 750 Ghosts)")
    for bars in (b3, b4):
        for bar in bars:
            h = bar.get_height()
            ax2.annotate(f"{h:.1f}%", (bar.get_x() + bar.get_width() / 2, h),
                         textcoords="offset points", xytext=(0, 4), ha="center", fontsize=9, fontweight="bold")
    ax2.set_title("Exp 2B: 1,200 ms Stall vs. 1 s Client Timeout")
    ax2.set_xticks(x2)
    ax2.set_xticklabels(categories)
    ax2.set_ylabel("Percentage (%)")
    ax2.set_ylim(0, 118)
    ax2.legend(loc="upper center", fontsize=9)

    fig.tight_layout()
    fig.savefig(f"{OUT_DIR}/fig2_sync_vs_async.png", bbox_inches="tight")
    plt.close(fig)


def plot_exp3_chaos():
    labels = [
        "Accepted\n(HTTP 202)",
        "Unique\nDelivered",
        "Transient Retries\nAuto-Recovered",
        "DLQ Bounced\n(Max Retries)",
        "Duplicate\nDeliveries",
        "Silent\nMessage Loss",
    ]
    values = [500, 499, 45, 1, 0, 0]
    colors = ["#1f77b4", "#2ca02c", "#ff7f0e", "#9467bd", "#d62728", "#7f7f7f"]

    fig, ax = plt.subplots(figsize=(9.5, 4.6))
    bars = ax.bar(labels, values, color=colors, width=0.58)
    for bar, v in zip(bars, values):
        ax.annotate(f"{v}", (bar.get_x() + bar.get_width() / 2, v),
                    textcoords="offset points", xytext=(0, 5), ha="center", fontsize=10, fontweight="bold")

    ax.set_title("Exp 3: Chaos Recovery Under Live ECS Worker Kill + 10% Downstream Bounce (n=500)")
    ax.set_ylabel("Message Count")
    ax.set_ylim(0, 560)
    ax.annotate(
        "100% Causal Accounting (499 Delivered + 1 DLQ Bounced = 500)\n0 Duplicates | 0 Silent Losses",
        xy=(0.98, 0.88), xycoords="axes fraction", ha="right", va="top",
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#f0f8ff", edgecolor="#1f77b4"),
        fontsize=9.5,
    )

    fig.tight_layout()
    fig.savefig(f"{OUT_DIR}/fig3_chaos_recovery.png", bbox_inches="tight")
    plt.close(fig)


def plot_exp4_ai_circuit_breaker():
    scenarios = [
        "Tier-1 AI Healthy\n(0 ms delay)",
        "AI Service Down\n(0 tasks -> Breaker Open)",
        "Slow Tier-2 AI\n(300 ms > 200 ms Timeout)",
    ]
    drain_sec = [3.0, 2.0, 2.0]
    drain_rps = [300 / s for s in drain_sec]
    colors = ["#1f77b4", "#ff7f0e", "#2ca02c"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.4))

    b1 = ax1.bar(scenarios, drain_sec, color=colors, width=0.5)
    for bar, v in zip(b1, drain_sec):
        ax1.annotate(f"{v:.0f} s\n(300/300 OK)", (bar.get_x() + bar.get_width() / 2, v),
                     textcoords="offset points", xytext=(0, 5), ha="center", fontsize=9, fontweight="bold")
    ax1.set_title("Exp 4A: 300-Message Queue Drain Time")
    ax1.set_ylabel("Total Drain Time (seconds)")
    ax1.set_ylim(0, 4.2)

    b2 = ax2.bar(scenarios, drain_rps, color=colors, width=0.5)
    for bar, v in zip(b2, drain_rps):
        ax2.annotate(f"{v:.0f} msg/s\n(0 dupes)", (bar.get_x() + bar.get_width() / 2, v),
                     textcoords="offset points", xytext=(0, 5), ha="center", fontsize=9, fontweight="bold")
    ax2.set_title("Exp 4B: Effective Worker Drain Throughput")
    ax2.set_ylabel("Messages / sec")
    ax2.set_ylim(0, 195)

    fig.tight_layout()
    fig.savefig(f"{OUT_DIR}/fig4_ai_circuit_breaker.png", bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    plot_exp1_scaling()
    plot_exp2_sync_vs_async()
    plot_exp3_chaos()
    plot_exp4_ai_circuit_breaker()
    print(f"Saved 4 figures to {OUT_DIR}/:")
    for f in sorted(os.listdir(OUT_DIR)):
        print(f"  - {OUT_DIR}/{f}")
