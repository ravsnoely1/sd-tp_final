import json
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "img"
FONT = "Helvetica, Arial, sans-serif"
INK, MUTED, GRID = "#191919", "#666666", "#e3e3e3"
SERIES = [("results/scalability", "Sem limite de CPU", "#257de0"), ("results/scalability-cpu", "0,25 CPU por réplica", "#f47230")]


def number(value):
    return f"{value:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")


def burst(folder, metric):
    result = []
    for replicas in (1, 2, 3):
        values = [metric(json.loads(path.read_text(encoding="utf-8"))) for path in sorted((ROOT / folder).glob(f"chat{replicas}-burst-run*.json"))]
        result.append((statistics.median(values), min(values), max(values)))
    return result


def panel(x0, title, unit, data, top, step):
    left, right, y_top, y_bottom = x0 + 62, x0 + 440, 92, 330
    xs = [left + 50 + i * (right - left - 100) / 2 for i in range(3)]

    def y(value):
        return y_bottom - (y_bottom - y_top) * value / top

    parts = [f'<text x="{x0 + 14}" y="34" font-size="16" font-weight="700" fill="{INK}">{title}</text>',
             f'<text x="{x0 + 14}" y="54" font-size="12" fill="{MUTED}">{unit}</text>']
    tick = 0
    while tick <= top:
        parts.append(f'<line x1="{left}" y1="{y(tick):.1f}" x2="{right}" y2="{y(tick):.1f}" stroke="{GRID}" stroke-width="1"/>')
        parts.append(f'<text x="{left - 8}" y="{y(tick) + 4:.1f}" font-size="11" fill="{MUTED}" text-anchor="end">{tick:,}'.replace(",", ".") + "</text>")
        tick += step
    for i, x in enumerate(xs):
        parts.append(f'<text x="{x:.1f}" y="{y_bottom + 20}" font-size="12" fill="{INK}" text-anchor="middle">{i + 1}</text>')
    parts.append(f'<text x="{(left + right) / 2:.1f}" y="{y_bottom + 40}" font-size="12" fill="{MUTED}" text-anchor="middle">Réplicas de chat</text>')
    for (_, _, color), points, above in zip(SERIES, data, (True, False) if data[0][0][0] > data[1][0][0] else (False, True)):
        for x, (_, low, high) in zip(xs, points):
            parts.append(f'<line x1="{x:.1f}" y1="{y(low):.1f}" x2="{x:.1f}" y2="{y(high):.1f}" stroke="{color}" stroke-width="6" stroke-opacity="0.25" stroke-linecap="round"/>')
        path = " ".join(f"{x:.1f},{y(median):.1f}" for x, (median, _, _) in zip(xs, points))
        parts.append(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="2"/>')
        for x, (median, _, _) in zip(xs, points):
            parts.append(f'<circle cx="{x:.1f}" cy="{y(median):.1f}" r="5" fill="{color}" stroke="#ffffff" stroke-width="2"/>')
            offset = -14 if above else 22
            parts.append(f'<text x="{x:.1f}" y="{y(median) + offset:.1f}" font-size="12" fill="{INK}" text-anchor="middle">{number(median)}</text>')
    return parts


def scalability():
    throughput = [burst(folder, lambda d: d["messages_sent"] / d["messaging_seconds"]) for folder, _, _ in SERIES]
    latency = [burst(folder, lambda d: d["latency_ms"]["p95"]) for folder, _, _ in SERIES]
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 410" width="960" height="410" font-family="{FONT}">',
             '<rect width="960" height="410" fill="#ffffff"/>']
    parts += panel(0, "Vazão em rajada", "mensagens por segundo; mais alto é melhor", throughput, 350, 50)
    parts += panel(480, "Latência de entrega em rajada (p95)", "milissegundos; mais baixo é melhor", latency, 4000, 500)
    x = 76
    for _, label, color in SERIES:
        parts.append(f'<line x1="{x}" y1="394" x2="{x + 22}" y2="394" stroke="{color}" stroke-width="2"/><circle cx="{x + 11}" cy="394" r="5" fill="{color}" stroke="#ffffff" stroke-width="2"/>')
        parts.append(f'<text x="{x + 30}" y="398" font-size="12" fill="{INK}">{label}</text>')
        x += 190
    parts.append(f'<text x="{x + 10}" y="398" font-size="12" fill="{MUTED}">Ponto: mediana de três execuções. Faixa: mínimo e máximo.</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def box(x, y, width, height, title, detail, fill="#ffffff", stroke="#9a9a9a"):
    lines = [f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>',
             f'<text x="{x + width / 2}" y="{y + height / 2 - (4 if detail else -5)}" font-size="14" font-weight="700" fill="{INK}" text-anchor="middle">{title}</text>']
    if detail:
        lines.append(f'<text x="{x + width / 2}" y="{y + height / 2 + 15}" font-size="11.5" fill="{MUTED}" text-anchor="middle">{detail}</text>')
    return lines


def arrow(x1, y1, x2, y2, label="", dx=0, dy=-7, both=False, dashed=False):
    start = ' marker-start="url(#tail)"' if both else ""
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    lines = [f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#4d4d4d" stroke-width="1.5" marker-end="url(#head)"{start}{dash}/>']
    if label:
        lines.append(f'<text x="{(x1 + x2) / 2 + dx}" y="{(y1 + y2) / 2 + dy}" font-size="11.5" fill="{MUTED}" text-anchor="middle">{label}</text>')
    return lines


def architecture():
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 400" width="960" height="400" font-family="{FONT}">',
             '<defs><marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#4d4d4d"/></marker>',
             '<marker id="tail" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M10,0 L0,5 L10,10 z" fill="#4d4d4d"/></marker></defs>',
             '<rect width="960" height="400" fill="#ffffff"/>',
             '<rect x="250" y="16" width="694" height="368" rx="12" fill="#f7f7f5" stroke="#cfcfcf" stroke-dasharray="6 5"/>',
             f'<text x="266" y="38" font-size="12" fill="{MUTED}">Docker Compose (rede interna); somente o Nginx publica porta</text>']
    parts += box(16, 160, 140, 80, "Navegadores", "HTML, CSS e JavaScript")
    parts += box(274, 150, 150, 100, "Nginx", "balanceamento e proxy", "#eaf2fd", "#257de0")
    parts += box(500, 62, 170, 56, "Autenticação 1", "aiohttp · porta 8001")
    parts += box(500, 126, 170, 56, "Autenticação 2", "aiohttp · porta 8001")
    parts += box(500, 232, 170, 56, "Chat 1", "aiohttp · WebSocket · 8002")
    parts += box(500, 296, 170, 56, "Chat N", "aiohttp · WebSocket · 8002")
    parts += box(752, 150, 180, 100, "PostgreSQL", "usuários, sessões, conversas,", "#fdf0e8", "#f47230")
    parts.append(f'<text x="842" y="231" font-size="11.5" fill="{MUTED}" text-anchor="middle">mensagens e log de eventos</text>')
    parts += arrow(158, 200, 272, 200, both=True)
    parts.append(f'<text x="215" y="176" font-size="11.5" fill="{MUTED}" text-anchor="middle">HTTP e</text>')
    parts.append(f'<text x="215" y="191" font-size="11.5" fill="{MUTED}" text-anchor="middle">WebSocket</text>')
    parts += arrow(424, 180, 498, 122, "/api/auth", dx=-26, dy=-8)
    parts += arrow(424, 220, 498, 290, "/ws e /api/chat", dx=-40, dy=22, both=True)
    parts += arrow(585, 230, 585, 184, "valida a sessão (HTTP)", dx=76, dy=4, dashed=True)
    parts += arrow(670, 122, 750, 176)
    parts += arrow(670, 290, 750, 228, both=True)
    parts.append(f'<text x="842" y="278" font-size="11.5" fill="{MUTED}" text-anchor="middle">cada chat grava mensagem e evento</text>')
    parts.append(f'<text x="842" y="293" font-size="11.5" fill="{MUTED}" text-anchor="middle">e lê o log a cada 80 ms</text>')
    parts.append("</svg>")
    return "\n".join(parts)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "escalabilidade.svg").write_text(scalability() + "\n", encoding="utf-8")
    (OUT / "arquitetura.svg").write_text(architecture() + "\n", encoding="utf-8")
    print("docs/img/escalabilidade.svg", "docs/img/arquitetura.svg")
