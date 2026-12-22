"""PNG con curva di energia e candidati sovrapposti (e la verità, se c'è)."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

COLORI = {"silenzio": "#1f77b4", "calo": "#17becf", "rientro": "#2ca02c",
          "climax_colpo": "#d62728", "climax_onda": "#ff7f0e", "salita": "#e377c2",
          "sezione": "#7f7f7f"}


def salva_png(risultato, titolo, percorso, verita=None):
    cv = risultato["_curve"]
    fig, (ax, ax2) = plt.subplots(2, 1, figsize=(16, 6.5), sharex=True,
                                  gridspec_kw={"height_ratios": [3, 1]})
    ax.plot(cv["t"], cv["fine"], color="#cccccc", lw=0.6, label="energia 0,1 s")
    ax.plot(cv["t"], cv["lento"], color="black", lw=1.2, label="energia 1 s")
    ax.axhline(cv["soglia_silenzio"], color="#1f77b4", ls=":", lw=0.8, label="soglia silenzio")
    basso, alto = ax.get_ylim()
    for c in risultato["candidati"]:
        col = COLORI.get(c["tipo"], "purple")
        ax.axvline(c["tempo"], color=col, lw=1.4, alpha=0.4 + 0.6 * c["confidenza"])
        ax.text(c["tempo"], alto, f' {c["nome"]} {c["tempo"]:.1f}', rotation=90, va="top",
                ha="left", fontsize=7, color=col)
        if c["loop_da"] is not None:
            ax.axvspan(c["loop_da"], c["tempo"], color=col, alpha=0.08)
    for v in verita or []:
        ax.plot([v["tempo"]], [basso + 1], marker="^", color="green", ms=9)
        ax.text(v["tempo"], basso + 2.5, v["nome"], fontsize=7, color="green", ha="center")
    ax.set_ylabel("dB")
    ax.set_title(titolo)
    ax.legend(loc="lower right", fontsize=7)
    ax2.plot(cv["t_nov"], cv["novita"], color="#7f7f7f", lw=0.8, label="novità (sezioni)")
    ax2.plot(cv["t"], cv["flux"] / (cv["flux"].max() + 1e-9) * cv["novita"].max(),
             color="#9467bd", lw=0.4, alpha=0.6, label="spectral flux")
    ax2.legend(loc="upper right", fontsize=7)
    ax2.set_xlabel("secondi dall'inizio del file")
    passo = 10 if risultato["durata"] < 400 else 30
    inizio = int(cv["t"][0])  # > 0 se di un video lungo si è analizzato solo un tratto
    ax2.set_xticks(range(inizio, inizio + int(risultato["durata"]) + 1, passo))
    ax.grid(alpha=0.2)
    ax2.grid(alpha=0.2)
    fig.tight_layout()
    fig.savefig(percorso, dpi=110)
    plt.close(fig)
