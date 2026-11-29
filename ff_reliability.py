from pathlib import Path

def render(metrics):
    bins=metrics["reliability"]
    parts=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 480" role="img" aria-label="Reliability diagram">','<rect width="480" height="480" fill="white"/>','<path d="M60 40 V400 H420 M60 400 L420 40" fill="none" stroke="#888"/>']
    for b in bins:
        x=60+360*b["predicted"]
        y=400-360*b["observed"]
        lo,hi=b["observed_ci95"]
        parts.append(f'<path d="M{x} {400-360*lo} V{400-360*hi}" stroke="#2563eb"/>')
        parts.append(f'<circle cx="{x}" cy="{y}" r="5" fill="#2563eb"><title>n={int(b["count"])}</title></circle>')
    for i in range(6):
        v=i/5
        parts.append(f'<text x="{60+360*v}" y="420" text-anchor="middle" font-size="12">{v:.1f}</text><text x="48" y="{404-360*v}" text-anchor="end" font-size="12">{v:.1f}</text>')
    parts.append('<text x="240" y="450" text-anchor="middle">Predicted probability</text><text x="18" y="220" transform="rotate(-90 18 220)" text-anchor="middle">Observed frequency</text></svg>')
    return "".join(parts)

def export(report, directory):
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    outputs={}
    calibration=report.get("calibration",{})
    for key in ("calibration_metrics","calibrated_in_sample_metrics"):
        if calibration.get(key):
            outputs[key]=render(calibration[key])
    holdout=report.get("holdout",{})
    if holdout.get("status")=="complete_pending_external_audit" and holdout.get("verified")==100:
        for key in ("raw","calibrated"):
            outputs["holdout_"+key]=render(holdout["metrics"][key])
    for key,svg in outputs.items():
        (directory/(key+".svg")).write_text(svg)
    return sorted(outputs)
