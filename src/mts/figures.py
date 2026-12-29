"""Static figures for the README."""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.patches import Patch

INK, MUTED, FAINT, U5 = "#191919", "#666666", "#f1f1ef", "#b36b00"
STEPS = [1, 10, 25, 50, 100]  # thousand residents
GAIN = ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
LOSS = ["#fbd9d6", "#f3a39d", "#e4645f", "#bf3437", "#7d1a20"]
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "text.color": INK, "axes.edgecolor": MUTED})


def project(web, lat, lon):
    u, v = np.asarray(lon, float) - 11.55, np.asarray(lat, float) - 48.14
    m = np.stack([np.ones_like(u), u, v, u * u, u * v, v * v], -1)
    return m @ np.array(web["fit"][0]), m @ np.array(web["fit"][1])


def bin_labels():
    return [f"{a}–{b}" for a, b in zip(STEPS, STEPS[1:])] + [f"over {STEPS[-1]}"]


def panel(ax, web, change, ramp, title, extent):
    z = web["zones"]
    x, y = np.array(z["x"]) * 200, np.array(z["y"]) * 200
    k = np.digitize(np.abs(change), STEPS) - 1
    colour = np.where(k < 0, FAINT, np.array(ramp)[k.clip(0)])
    sq = np.array([[0, 0], [200, 0], [200, 200], [0, 200]])
    ax.add_collection(PolyCollection(np.stack([x, y], -1)[:, None] + sq, facecolors=colour, edgecolors="none", antialiased=False))
    for kind, col, w in (("T", "#c9c9c6", 0.4), ("S", "#8a8a86", 0.8), ("U", "#8a8a86", 0.8)):
        s = np.array(web["lines"][kind])
        a, b = project(web, s[:, 0], s[:, 1]), project(web, s[:, 2], s[:, 3])
        ax.add_collection(LineCollection(np.stack([np.stack(a, -1), np.stack(b, -1)], 1), colors=col, linewidths=w))
    c = np.array(web["city"])
    ax.plot(*project(web, c[:, 0], c[:, 1]), color=MUTED, lw=0.9)
    st = web["stations"]
    px, py = project(web, [web["terminus"][0]] + [s[1] for s in st], [web["terminus"][1]] + [s[2] for s in st])
    ax.plot(px, py, color=U5, lw=2.6, solid_capstyle="round")
    ax.plot(px[1:], py[1:], "o", ms=5, mfc="white", mec=U5, mew=1.6)
    ax.set(xlim=extent[:2], ylim=extent[2:], aspect="equal", xticks=[], yticks=[])
    ax.set_title(title, loc="left", fontsize=11.5, fontweight="bold")
    for s in ax.spines.values():
        s.set_visible(False)


def draw(web: dict, summary: dict, out: Path) -> None:
    i = web["budgets"].index(summary["main_budget"])
    r = {k: np.array(v[i]) / 10 for k, v in web["zones"]["reach"].items()}  # thousand residents
    cx, cy = project(web, *np.array(web["city"]).T)
    ext = (cx.min() - 2500, cx.max() + 700, cy.min() - 500, cy.max() + 500)
    note = f"Residents within {summary['main_budget']} minutes, door to door. 13 January 2027, leaving 07:30 to 08:25. Own model; data: MVV, Zensus 2022, OpenStreetMap."

    fig, ax = plt.subplots(1, 2, figsize=(12, 5.5), dpi=150)
    panel(ax[0], web, r["u5"] - r["today"], GAIN, "Gain from the U5 extension on a normal day", ext)
    panel(ax[1], web, r["closed_u5"] - r["closed"], GAIN, "Gain while the S-Bahn trunk line is closed", ext)
    fig.legend(handles=[Patch(color=FAINT, label="under 1")] + [Patch(color=c, label=t) for c, t in zip(GAIN, bin_labels())], loc="lower center", ncol=6, frameon=False,
               title="More residents in reach (thousands)", bbox_to_anchor=(0.5, 0.035))
    fig.text(0.02, 0.012, note, fontsize=8, color=MUTED)
    fig.subplots_adjust(0.01, 0.14, 0.99, 0.95, 0.02)
    fig.savefig(out / "u5_gain.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 6.0), dpi=150)
    panel(ax, web, r["closed"] - r["today"], LOSS, "Loss when the S-Bahn trunk line is closed (without the U5 extension)", ext)
    fig.legend(handles=[Patch(color=FAINT, label="under 1")] + [Patch(color=c, label=t) for c, t in zip(LOSS, bin_labels())], loc="lower center", ncol=6, frameon=False,
               title="Fewer residents in reach (thousands)", bbox_to_anchor=(0.5, 0.03), fontsize=9)
    fig.subplots_adjust(0.01, 0.13, 0.99, 0.95)
    fig.savefig(out / "closure_loss.png")
    plt.close(fig)
