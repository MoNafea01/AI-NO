"""What the window shows while AI-NO starts and closes: light that runs along the logo's cable."""

import json

PASS_SECONDS = 1.2  # of the light, from one end to the other

# The logo of favicon.svg with a longer cable, from the edge of one ring to that of the other.
_CABLE = "M12 23C32 23 32 9 52 9"
_RINGS = [(8, 23), (56, 9)]


def _logo(backwards: bool) -> str:
    rings = _RINGS[::-1] if backwards else _RINGS
    direction = ' keyPoints="1;0" keyTimes="0;1" calcMode="linear"' if backwards else ""
    timing = f'dur="{PASS_SECONDS}s" repeatCount="indefinite"'
    points = "".join(
        f'<circle data-moving r="{size}" style="fill:light-dark(#137f93,#8fe9f7)" opacity="0">'
        f'<animateMotion path="{_CABLE}" begin="{delay}s" {timing}{direction}/>'
        f'<animate attributeName="opacity" values="0;1;1;0" begin="{delay}s" {timing}/></circle>'
        for size, delay in ((1.7, 0), (1.3, 0.1), (0.9, 0.2))
    )
    # Each ring lights up as the points leave it, or reach it.
    lights = "".join(
        f'<circle data-moving cx="{x}" cy="{y}" r="{size}" fill="#39b3c8" {look} opacity="0">'
        f'<animate attributeName="opacity" values="{values}" {timing}/></circle>'
        for (x, y), values in zip(rings, ("1;.1;0;1", "0;.1;1;0"), strict=True)
        for size, look in ((6, 'filter="url(#glow)"'), (2.6, ""))
    )
    outlines = "".join(
        f'<circle cx="{x}" cy="{y}" r="4" fill="none" stroke="currentColor" stroke-width="2"/>'
        for x, y in rings
    )
    return (
        '<svg viewBox="0 0 64 32" width="256" height="128" overflow="visible" aria-hidden="true">'
        '<filter id="glow" x="-1" y="-1" width="3" height="3"><feGaussianBlur stdDeviation="2"/></filter>'
        f'<path d="{_CABLE}" fill="none" stroke="#39b3c8" stroke-width="1.6" opacity=".5"/>'
        f"{lights}{points}{outlines}</svg>"
    )


_STILL = (
    "if (matchMedia('(prefers-reduced-motion: reduce)').matches)"
    " document.querySelectorAll('[data-moving]').forEach((part) => part.remove());"
)

STARTING = f"""<!DOCTYPE html><meta charset="utf-8"><style>
  :root {{ color-scheme: light dark }}
  body {{ display: grid; place-content: center; justify-items: center; height: 95vh; font: 16px system-ui }}
  p {{ margin: 0 }}
</style>{_logo(backwards=False)}<p role="status">Starting AI-NO…</p><script>{_STILL}</script>"""

# Put over the page, which may be gone from the server by now, and in its colours.
CLOSING_SCRIPT = f"""(() => {{
  const cover = document.createElement("div");
  const looks = [document.body, document.documentElement].map((part) => getComputedStyle(part));
  const {{ color, colorScheme }} = looks[0];
  const seen = looks.map((look) => look.backgroundColor).find((it) => it !== "rgba(0, 0, 0, 0)");
  Object.assign(cover.style, {{
    position: "fixed", inset: 0, zIndex: 2147483647, display: "grid", placeContent: "center",
    justifyItems: "center", font: "16px system-ui", background: seen ?? "Canvas", color, colorScheme,
  }});
  cover.innerHTML = {json.dumps(_logo(backwards=True) + '<p role="status" style="margin:0">Closing AI-NO…</p>')};
  document.body.append(cover);
  cover.animate({{ opacity: [0, 1] }}, 200);
  {_STILL}
}})()"""
