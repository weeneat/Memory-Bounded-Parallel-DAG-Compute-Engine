"""A self-contained SVG timeline of coordinator wall time, one row per attempt."""

COLORS = {"committed": "#087e78", "killed": "#bd374d", "cancelled": "#b56812", "failed": "#863b95"}


def timeline(log):
    """Return SVG for the numeric attempt log from Run, even for an empty job."""
    zero = min((r[4] for r in log), default=0)
    span = max(max((r[5] for r in log), default=zero) - zero, 1e-9)
    height = 100 + 26 * len(log)
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 {height}" '
           f'width="1200" height="{height}" font-family="monospace" font-size="13" fill="#19354a">',
           '<rect width="100%" height="100%" fill="#f6fafc"/>',
           '<text x="20" y="32" font-size="19" font-weight="bold">dagrun / attempt timeline</text>',
           '<text x="20" y="65">STAGE.PART  TRY   PID</text>',
           '<text x="845" y="65">OUTCOME      ROWS    SHM B   RUNS   DISK B</text>']
    for i in range(5):
        x = 240 + 140 * i
        svg.append(f'<path stroke="#cddee7" d="M{x} 72 V{height - 12}"/>'
                   f'<text x="{x}" y="65" text-anchor="middle">{span * 250 * i:.1f} ms</text>')
    for i, (s, t, a, pid, start, end, stats, outcome) in enumerate(sorted(log, key=lambda r: r[4])):
        y = 94 + 26 * i
        x, width = 240 + 560 * (start - zero) / span, max(1, 560 * (end - start) / span)
        color = COLORS[outcome]
        svg.append(f'<text x="20" y="{y}">S{s}.P{t}</text><text x="114" y="{y}">{a}</text>'
                   f'<text x="160" y="{y}">{pid}</text><text x="845" y="{y}" fill="{color}">{outcome}</text>'
                   f'<rect x="{x:.2f}" y="{y - 12}" width="{width:.2f}" height="15" rx="2" fill="{color}">'
                   f'<title>Attempt {a} · {(end-start)*1000:.3f} ms</title></rect>')
        for key, right in zip(("records", "shared", "runs", "spilled"), (976, 1054, 1100, 1180)):
            svg.append(f'<text x="{right}" y="{y}" text-anchor="end">{stats.get(key, "–")}</text>')
    return "\n".join(svg + ["</svg>"])
