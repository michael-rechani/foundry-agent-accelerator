# Rebuilds social-preview.png (1280x640) from the recorded router comparison
# report shown on the Pages front page. Needs Pillow and the Segoe UI fonts (Windows).
import json
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.abspath(__file__))
REPORT = os.path.join(
    ROOT, "..", "..", "evaluations", "experiments", "reports",
    "router-pin-706-customer-support-escalation.json",
)
W, H = 1280, 640
BG, SURFACE, TEXT, MUTED = "#0f131b", "#1c2230", "#ffffff", "#a3acbf"
ACCENT, PLUM = "#479ef5", "#d486c9"

with open(REPORT, encoding="utf-8") as source:
    report = json.load(source)
results = {r["config_id"]: r for r in report["results"]}
pins = {c["id"]: (c.get("router") or {}).get("profile") for c in report["configs"]}
router = next(results[i] for i, pin in pins.items() if not pin)
challenger = next(results[i] for i, pin in pins.items() if pin == "pin:gpt-5.1")
lanes = [("Model router", router, ACCENT), ("GPT-5.1", challenger, PLUM)]
seconds = {
    name: sum(run["latency_s"] for run in r["case_measurements"]) for name, r, _ in lanes
}


def font(name, size):
    folder = r"C:\Windows\Fonts" if os.name == "nt" else "/usr/share/fonts/truetype/segoe"
    return ImageFont.truetype(os.path.join(folder, f"{name}.ttf"), size)


card = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(card)
d.text((72, 56), "Foundry Agent Lab", font=font("seguisb", 28), fill=MUTED)
d.text((72, 104), "Know which AI agent to ship,", font=font("segoeuib", 68), fill=TEXT)
d.text((72, 188), "and why.", font=font("segoeuib", 68), fill=ACCENT)

runs = len(router["case_measurements"])
d.text(
    (72, 308),
    f"One customer support agent, {report['dataset']['case_count']} tests, "
    f"{router['repeats']} runs each. Recorded {report['created_at'][:10]}.",
    font=font("segoeui", 22),
    fill=MUTED,
)
longest = max(seconds.values())
for index, (name, result, color) in enumerate(lanes):
    y = 360 + index * 84
    passed = round(result["pass_rate"]["mean"] * runs)
    d.text((72, y), name, font=font("segoeuib", 30), fill=TEXT)
    stats = (
        f"{passed}/{runs} passed   {result['latency_s']['p50']:.1f} s median   "
        f"est. ${result['cost_per_100_conversations_usd']:.2f} per 100 conversations"
    )
    d.text((W - 72, y + 6), stats, font=font("segoeui", 25), fill=TEXT, anchor="ra")
    d.rounded_rectangle((72, y + 50, W - 72, y + 62), 6, fill=SURFACE)
    end = 72 + (W - 144) * seconds[name] / longest
    d.rounded_rectangle((72, y + 50, end, y + 62), 6, fill=color)

small = font("segoeui", 20)
d.text(
    (72, 530),
    f"Bars: total time for {runs} runs, "
    + " and ".join(f"{seconds[name]:.0f} s" for name, _, _ in lanes)
    + ".",
    font=small,
    fill=MUTED,
)
d.text(
    (72, 576),
    "Open-source sample for Microsoft Foundry. Not an official Microsoft product.",
    font=small,
    fill=MUTED,
)
card.save(os.path.join(ROOT, "social-preview.png"), optimize=True)
print(card.size)
